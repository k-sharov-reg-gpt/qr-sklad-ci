import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import psycopg
import pytest

from qr_sklad_runtime.commands import (
    cancel_draft_transfer, close_custody, count_inventory_line, create_custody, create_draft_transfer, dispatch_transfer,
    extend_custody, mark_custody_overdue,
    fulfil_reservation, post_inventory_session, receive_stock, review_inventory_session,
    receive_transfer, release_reservation, reserve_stock, return_custody_line,
    reverse_transfer_line, start_inventory_session,
)

DSN = os.environ.get("QR_SKLAD_TEST_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="QR_SKLAD_TEST_DSN is not configured")


def connect_factory(**kwargs):
    return psycopg.connect(DSN, **kwargs)


def seed_receipt():
    user, product, location = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute("INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES (%s,%s,'Command test')",
                     (user, f"command-{user}"))
        conn.execute("INSERT INTO qr_sklad.products(id,name,base_unit,quantity_precision) VALUES (%s,%s,'pcs',0)",
                     (product, f"Command product {product}"))
        conn.execute("INSERT INTO qr_sklad.locations(id,location_type,address) VALUES (%s,'receiving',%s)",
                     (location, f"RECV-{location}"))
    return user, product, location


def seed_transfer():
    user, product = uuid.uuid4(), uuid.uuid4()
    source_loc, transit_loc, dest_loc = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    source, transit, dest = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    transfer, line, created_event = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute("INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES (%s,%s,'Transfer command test')",
                     (user, f"transfer-command-{user}"))
        conn.execute("INSERT INTO qr_sklad.products(id,name,base_unit,quantity_precision) VALUES (%s,%s,'pcs',0)",
                     (product, f"Transfer command product {product}"))
        conn.execute("INSERT INTO qr_sklad.locations(id,location_type,address,system_key) VALUES (%s,'receiving',%s,NULL)",
                     (source_loc, f"SRC-{source_loc}"))
        conn.execute("INSERT INTO qr_sklad.locations(id,location_type,address,system_key) VALUES (%s,'transit',%s,%s)",
                     (transit_loc, f"TRN-{transit_loc}", f"TRANSIT:{transit_loc}"))
        conn.execute("INSERT INTO qr_sklad.locations(id,location_type,address,qr_id) VALUES (%s,'bin',%s,%s)",
                     (dest_loc, f"DST-{dest_loc}", uuid.uuid4()))
        for balance_id, location_id, quantity in (
            (source, source_loc, 10), (transit, transit_loc, 0), (dest, dest_loc, 0)
        ):
            conn.execute(
                "INSERT INTO qr_sklad.stock_balances(id,product_id,location_id,quantity) VALUES (%s,%s,%s,%s)",
                (balance_id, product, location_id, quantity),
            )
        conn.execute("INSERT INTO qr_sklad.stock_events(id,event_type,actor_user_id) VALUES (%s,'receipt',%s)",
                     (created_event, user))
        conn.execute(
            """INSERT INTO qr_sklad.transfers
                 (id,source_location_id,destination_location_id,transit_location_id,created_by,created_event_id)
               VALUES (%s,%s,%s,%s,%s,%s)""",
            (transfer, source_loc, dest_loc, transit_loc, user, created_event),
        )
        conn.execute(
            """INSERT INTO qr_sklad.transfer_lines
                 (id,transfer_id,line_no,product_id,source_balance_id,transit_balance_id,
                  destination_balance_id,planned_quantity)
               VALUES (%s,%s,1,%s,%s,%s,%s,6)""",
            (line, transfer, product, source, transit, dest),
        )
    return user, transfer, line, source, transit, dest


def test_receive_stock_is_idempotent_and_writes_ledger_and_audit():
    user, product, location = seed_receipt()
    payload = {"product_id": str(product), "location_id": str(location), "quantity": "7"}
    first = receive_stock(connect_factory, scope=f"user:{user}", idempotency_key="receipt-1",
                          payload=payload, actor_user_id=user)
    replay = receive_stock(connect_factory, scope=f"user:{user}", idempotency_key="receipt-1",
                           payload=payload, actor_user_id=user)
    assert first.replayed is False
    assert replay.replayed is True
    assert replay.event_id == first.event_id
    with psycopg.connect(DSN) as conn:
        assert conn.execute("SELECT quantity FROM qr_sklad.stock_balances WHERE product_id=%s",
                            (product,)).fetchone()[0] == Decimal("7")
        assert conn.execute("SELECT count(*) FROM qr_sklad.stock_events WHERE id=%s",
                            (first.event_id,)).fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM qr_sklad.stock_movements WHERE event_id=%s",
                            (first.event_id,)).fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM qr_sklad.audit_log WHERE event_id=%s",
                            (first.event_id,)).fetchone()[0] == 1


def test_receive_stock_rejects_negative_quantity_without_writes():
    user, product, location = seed_receipt()
    payload = {"product_id": str(product), "location_id": str(location), "quantity": "-1"}
    with pytest.raises(ValueError, match="positive"):
        receive_stock(connect_factory, scope=f"user:{user}", idempotency_key="receipt-negative",
                      payload=payload, actor_user_id=user)
    with psycopg.connect(DSN) as conn:
        assert conn.execute("SELECT count(*) FROM qr_sklad.stock_balances WHERE product_id=%s",
                            (product,)).fetchone()[0] == 0


def test_reserve_stock_is_idempotent_and_updates_reservation_ledger():
    user, product, location = seed_receipt()
    balance = uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.stock_balances(id,product_id,location_id,quantity) VALUES (%s,%s,%s,9)",
            (balance, product, location),
        )
    first = reserve_stock(connect_factory, scope=f"user:{user}", idempotency_key="reserve-1",
                          stock_balance_id=balance, quantity="3", actor_user_id=user,
                          purpose_type="production", purpose_ref="WO-42")
    replay = reserve_stock(connect_factory, scope=f"user:{user}", idempotency_key="reserve-1",
                           stock_balance_id=balance, quantity="3", actor_user_id=user,
                           purpose_type="production", purpose_ref="WO-42")
    assert not first.replayed and replay.replayed
    assert replay.event_id == first.event_id
    with psycopg.connect(DSN) as conn:
        assert conn.execute("SELECT reserved_quantity FROM qr_sklad.stock_balances WHERE id=%s",
                            (balance,)).fetchone()[0] == Decimal("3")
        assert conn.execute("SELECT count(*) FROM qr_sklad.reservations WHERE id=%s",
                            (first.response["reservation_id"],)).fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM qr_sklad.audit_log WHERE event_id=%s",
                            (first.event_id,)).fetchone()[0] == 1


def test_dispatch_transfer_is_idempotent_and_moves_stock_once():
    user, transfer, _line, source, transit, _dest = seed_transfer()
    first = dispatch_transfer(connect_factory, scope=f"user:{user}", idempotency_key="dispatch-1",
                              transfer_id=transfer, actor_user_id=user)
    replay = dispatch_transfer(connect_factory, scope=f"user:{user}", idempotency_key="dispatch-1",
                                transfer_id=transfer, actor_user_id=user)
    assert not first.replayed and replay.replayed
    assert replay.event_id == first.event_id
    with psycopg.connect(DSN) as conn:
        assert conn.execute("SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s",
                            (source,)).fetchone()[0] == Decimal("4")
        assert conn.execute("SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s",
                            (transit,)).fetchone()[0] == Decimal("6")
        assert conn.execute("SELECT count(*) FROM qr_sklad.audit_log WHERE event_id=%s",
                            (first.event_id,)).fetchone()[0] == 1


def test_cancel_draft_transfer_does_not_change_physical_balances():
    user, transfer, _line, source, transit, dest = seed_transfer()
    result = cancel_draft_transfer(connect_factory, scope=f"user:{user}", idempotency_key="cancel-draft",
        transfer_id=transfer, reason="Wrong destination selected", actor_user_id=user)
    replay = cancel_draft_transfer(connect_factory, scope=f"user:{user}", idempotency_key="cancel-draft",
        transfer_id=transfer, reason="Wrong destination selected", actor_user_id=user)
    assert not result.replayed and replay.replayed
    with psycopg.connect(DSN) as conn:
        assert conn.execute("SELECT status FROM qr_sklad.transfers WHERE id=%s",(transfer,)).fetchone()[0] == "cancelled"
        assert conn.execute("SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s",(source,)).fetchone()[0] == Decimal("10")
        assert conn.execute("SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s",(transit,)).fetchone()[0] == Decimal("0")
        assert conn.execute("SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s",(dest,)).fetchone()[0] == Decimal("0")


def test_received_transfer_can_be_physically_reversed_once():
    user, transfer, line, source, transit, dest = seed_transfer()
    dispatch_transfer(connect_factory, scope=f"user:{user}", idempotency_key="reverse-dispatch",
                      transfer_id=transfer, actor_user_id=user)
    receive_transfer(connect_factory, scope=f"user:{user}", idempotency_key="reverse-receive",
                     transfer_id=transfer, receipts=[{"line_id":str(line),"quantity":"4"}],
                     actor_user_id=user)
    first = reverse_transfer_line(connect_factory, scope=f"user:{user}", idempotency_key="reverse-physical",
        transfer_id=transfer, line_id=line, quantity="2", reason="Return moved stock to source",
        actor_user_id=user)
    replay = reverse_transfer_line(connect_factory, scope=f"user:{user}", idempotency_key="reverse-physical",
        transfer_id=transfer, line_id=line, quantity="2", reason="Return moved stock to source",
        actor_user_id=user)
    assert not first.replayed and replay.replayed and replay.event_id == first.event_id
    with psycopg.connect(DSN) as conn:
        assert conn.execute("SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s",(source,)).fetchone()[0] == Decimal("6")
        assert conn.execute("SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s",(transit,)).fetchone()[0] == Decimal("2")
        assert conn.execute("SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s",(dest,)).fetchone()[0] == Decimal("2")
        assert conn.execute("SELECT quantity_reversed FROM qr_sklad.transfer_lines WHERE id=%s",(line,)).fetchone()[0] == Decimal("2")



def test_partial_receipt_reverse_then_receive_remaining_transit_is_consistent():
    user, transfer, line, source, transit, dest = seed_transfer()
    dispatch_transfer(
        connect_factory, scope=f"user:{user}", idempotency_key="reverse-flow-dispatch",
        transfer_id=transfer, actor_user_id=user,
    )
    receive_transfer(
        connect_factory, scope=f"user:{user}", idempotency_key="reverse-flow-receive-first",
        transfer_id=transfer, receipts=[{"line_id": str(line), "quantity": "4"}],
        actor_user_id=user,
    )
    reversed_result = reverse_transfer_line(
        connect_factory, scope=f"user:{user}", idempotency_key="reverse-flow-reverse",
        transfer_id=transfer, line_id=line, quantity="2",
        reason="Return two units before receiving the transit remainder", actor_user_id=user,
    )
    receive_transfer(
        connect_factory, scope=f"user:{user}", idempotency_key="reverse-flow-receive-final",
        transfer_id=transfer, receipts=[{"line_id": str(line), "quantity": "2"}],
        actor_user_id=user,
    )

    with psycopg.connect(DSN) as conn:
        source_quantity = conn.execute(
            "SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s", (source,)
        ).fetchone()[0]
        transit_quantity = conn.execute(
            "SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s", (transit,)
        ).fetchone()[0]
        destination_quantity = conn.execute(
            "SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s", (dest,)
        ).fetchone()[0]
        received, reversed_quantity = conn.execute(
            "SELECT quantity_received,quantity_reversed FROM qr_sklad.transfer_lines WHERE id=%s",
            (line,),
        ).fetchone()
        status = conn.execute(
            "SELECT status FROM qr_sklad.transfers WHERE id=%s", (transfer,)
        ).fetchone()[0]
        reverse_event = conn.execute(
            "SELECT id FROM qr_sklad.stock_events WHERE id=%s AND payload->>'direction'='reverse_to_source'",
            (reversed_result.event_id,),
        ).fetchone()
        movement = conn.execute(
            """SELECT from_balance_id,to_balance_id,quantity FROM qr_sklad.stock_movements
               WHERE event_id=%s""",
            (reversed_result.event_id,),
        ).fetchone()
        audit_count = conn.execute(
            "SELECT count(*) FROM qr_sklad.audit_log WHERE event_id=%s AND action='transfer.physical_reversal'",
            (reversed_result.event_id,),
        ).fetchone()[0]

    assert source_quantity == Decimal("6")
    assert transit_quantity == Decimal("0")
    assert destination_quantity == Decimal("4")
    assert received == Decimal("6")
    assert reversed_quantity == Decimal("2")
    assert status == "received"
    assert reverse_event is not None
    assert movement == (dest, source, Decimal("2"))
    assert audit_count == 1


def test_concurrent_transfer_reversals_cannot_reverse_same_received_quantity_twice():
    user, transfer, line, source, _transit, dest = seed_transfer()
    dispatch_transfer(
        connect_factory, scope=f"user:{user}", idempotency_key="reverse-race-dispatch",
        transfer_id=transfer, actor_user_id=user,
    )
    receive_transfer(
        connect_factory, scope=f"user:{user}", idempotency_key="reverse-race-receive",
        transfer_id=transfer, receipts=[{"line_id": str(line), "quantity": "6"}],
        actor_user_id=user,
    )

    def reverse(key):
        try:
            return reverse_transfer_line(
                connect_factory, scope=f"user:{user}", idempotency_key=key,
                transfer_id=transfer, line_id=line, quantity="4",
                reason="Concurrent reverse regression test", actor_user_id=user,
            )
        except (ValueError, psycopg.Error):
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(reverse, ("reverse-race-a", "reverse-race-b")))

    accepted = [result for result in results if result is not None]
    assert len(accepted) == 1
    with psycopg.connect(DSN) as conn:
        reversed_quantity = conn.execute(
            "SELECT quantity_reversed FROM qr_sklad.transfer_lines WHERE id=%s", (line,)
        ).fetchone()[0]
        source_quantity = conn.execute(
            "SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s", (source,)
        ).fetchone()[0]
        destination_quantity = conn.execute(
            "SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s", (dest,)
        ).fetchone()[0]
        reverse_events = conn.execute(
            """SELECT count(*) FROM qr_sklad.stock_events
               WHERE payload->>'transfer_id'=%s AND payload->>'direction'='reverse_to_source'""",
            (str(transfer),),
        ).fetchone()[0]
    assert reversed_quantity == Decimal("4")
    assert source_quantity == Decimal("8")
    assert destination_quantity == Decimal("2")
    assert reverse_events == 1


def test_partial_transfer_receipt_is_idempotent_and_updates_status():
    user, transfer, line, _source, transit, dest = seed_transfer()
    dispatch_transfer(connect_factory, scope=f"user:{user}", idempotency_key="dispatch-before-receipt",
                      transfer_id=transfer, actor_user_id=user)
    receipts = [{"line_id": str(line), "quantity": "2"}]
    first = receive_transfer(connect_factory, scope=f"user:{user}", idempotency_key="receive-1",
                             transfer_id=transfer, receipts=receipts, actor_user_id=user)
    replay = receive_transfer(connect_factory, scope=f"user:{user}", idempotency_key="receive-1",
                              transfer_id=transfer, receipts=receipts, actor_user_id=user)
    assert not first.replayed and replay.replayed
    with psycopg.connect(DSN) as conn:
        assert conn.execute("SELECT status FROM qr_sklad.transfers WHERE id=%s",
                            (transfer,)).fetchone()[0] == "partially_received"
        assert conn.execute("SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s",
                            (transit,)).fetchone()[0] == Decimal("4")
        assert conn.execute("SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s",
                            (dest,)).fetchone()[0] == Decimal("2")
        assert conn.execute("SELECT count(*) FROM qr_sklad.audit_log WHERE event_id=%s",
                            (first.event_id,)).fetchone()[0] == 1


def test_reserve_stock_rejects_quantity_beyond_product_precision():
    user, product, location = seed_receipt()
    balance = uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.stock_balances(id,product_id,location_id,quantity) VALUES (%s,%s,%s,9)",
            (balance, product, location),
        )
    with pytest.raises(ValueError, match="precision"):
        reserve_stock(connect_factory, scope=f"user:{user}", idempotency_key="reserve-fraction",
                      stock_balance_id=balance, quantity="1.5", actor_user_id=user,
                      purpose_type="production")
    with psycopg.connect(DSN) as conn:
        assert conn.execute("SELECT reserved_quantity FROM qr_sklad.stock_balances WHERE id=%s",
                            (balance,)).fetchone()[0] == Decimal("0")
        assert conn.execute(
            "SELECT count(*) FROM qr_sklad.reservation_lines WHERE stock_balance_id=%s", (balance,)
        ).fetchone()[0] == 0


def test_receipt_rejects_inactive_actor():
    user, product, location = seed_receipt()
    with psycopg.connect(DSN) as conn:
        conn.execute("UPDATE qr_sklad.app_users SET is_active=false WHERE id=%s", (user,))
    with pytest.raises(ValueError, match="actor"):
        receive_stock(connect_factory, scope=f"user:{user}", idempotency_key="inactive-actor",
                      payload={"product_id": str(product), "location_id": str(location), "quantity": "1"},
                      actor_user_id=user)
    with psycopg.connect(DSN) as conn:
        assert conn.execute("SELECT count(*) FROM qr_sklad.stock_balances WHERE product_id=%s",
                            (product,)).fetchone()[0] == 0


def test_concurrent_first_receipts_preserve_correct_before_after_audit():
    from concurrent.futures import ThreadPoolExecutor

    user, product, location = seed_receipt()
    payload = {"product_id": str(product), "location_id": str(location), "quantity": "5"}
    def receive(key):
        return receive_stock(connect_factory, scope=f"user:{user}", idempotency_key=key,
                             payload=payload, actor_user_id=user)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(receive, ("concurrent-receipt-a", "concurrent-receipt-b")))
    assert all(not result.replayed for result in results)
    with psycopg.connect(DSN) as conn:
        assert conn.execute(
            "SELECT quantity FROM qr_sklad.stock_balances WHERE product_id=%s", (product,)
        ).fetchone()[0] == Decimal("10")
        before_values = conn.execute(
            """SELECT details->>'quantity_before' FROM qr_sklad.audit_log
               WHERE action='stock.received' AND entity_id IN
                 (SELECT id FROM qr_sklad.stock_balances WHERE product_id=%s)
               ORDER BY details->>'quantity_before'""",
            (product,),
        ).fetchall()
        assert sorted(Decimal(value[0]) for value in before_values) == [Decimal("0"), Decimal("5")]


def test_reservation_release_and_fulfil_are_atomic_and_partial():
    user, product, location = seed_receipt()
    balance = uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.stock_balances(id,product_id,location_id,quantity) VALUES (%s,%s,%s,8)",
            (balance, product, location),
        )
    reserved = reserve_stock(connect_factory, scope=f"user:{user}", idempotency_key="reserve-lifecycle",
                             stock_balance_id=balance, quantity="5", actor_user_id=user,
                             purpose_type="production")
    reservation_id = uuid.UUID(reserved.response["reservation_id"])
    line_id = uuid.UUID(reserved.response["reservation_line_id"])
    released = release_reservation(connect_factory, scope=f"user:{user}", idempotency_key="release-1",
                                   reservation_id=reservation_id, line_id=line_id,
                                   quantity="1", actor_user_id=user)
    replay = release_reservation(connect_factory, scope=f"user:{user}", idempotency_key="release-1",
                                 reservation_id=reservation_id, line_id=line_id,
                                 quantity="1", actor_user_id=user)
    assert not released.replayed and replay.replayed
    fulfilled = fulfil_reservation(connect_factory, scope=f"user:{user}", idempotency_key="fulfil-1",
                                   reservation_id=reservation_id, line_id=line_id,
                                   quantity="2", actor_user_id=user)
    assert not fulfilled.replayed
    with psycopg.connect(DSN) as conn:
        assert conn.execute(
            "SELECT quantity,reserved_quantity FROM qr_sklad.stock_balances WHERE id=%s", (balance,)
        ).fetchone() == (Decimal("6"), Decimal("2"))
        assert conn.execute(
            "SELECT remaining_quantity FROM qr_sklad.reservation_lines WHERE id=%s", (line_id,)
        ).fetchone()[0] == Decimal("2")
    final = fulfil_reservation(connect_factory, scope=f"user:{user}", idempotency_key="fulfil-2",
                               reservation_id=reservation_id, line_id=line_id,
                               quantity="2", actor_user_id=user)
    assert final.response["status"] == "fulfilled"
    with psycopg.connect(DSN) as conn:
        assert conn.execute(
            "SELECT quantity,reserved_quantity FROM qr_sklad.stock_balances WHERE id=%s", (balance,)
        ).fetchone() == (Decimal("4"), Decimal("0"))


def test_create_draft_transfer_then_dispatch_uses_domain_event_and_replay():
    user, product, source_location = seed_receipt()
    source_balance = uuid.uuid4()
    transit_location, destination_location = uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.stock_balances(id,product_id,location_id,quantity) VALUES (%s,%s,%s,9)",
            (source_balance, product, source_location),
        )
        conn.execute(
            "INSERT INTO qr_sklad.locations(id,location_type,address,system_key) VALUES (%s,'transit',%s,%s)",
            (transit_location, f"TRN-{transit_location}", f"TRANSIT:{transit_location}"),
        )
        conn.execute(
            "INSERT INTO qr_sklad.locations(id,location_type,address,qr_id) VALUES (%s,'bin',%s,%s)",
            (destination_location, f"DST-{destination_location}", uuid.uuid4()),
        )
    lines = [{"product_id": str(product), "source_balance_id": str(source_balance), "quantity": "4"}]
    created = create_draft_transfer(
        connect_factory, scope=f"user:{user}", idempotency_key="draft-transfer-1",
        source_location_id=source_location, destination_location_id=destination_location,
        transit_location_id=transit_location, lines=lines, actor_user_id=user,
    )
    replay = create_draft_transfer(
        connect_factory, scope=f"user:{user}", idempotency_key="draft-transfer-1",
        source_location_id=source_location, destination_location_id=destination_location,
        transit_location_id=transit_location, lines=lines, actor_user_id=user,
    )
    assert not created.replayed and replay.replayed
    transfer_id = uuid.UUID(created.response["transfer_id"])
    with psycopg.connect(DSN) as conn:
        event_type = conn.execute(
            "SELECT e.event_type FROM qr_sklad.transfers t JOIN qr_sklad.stock_events e ON e.id=t.created_event_id WHERE t.id=%s",
            (transfer_id,),
        ).fetchone()[0]
        assert event_type == "transfer_created"
        assert conn.execute(
            "SELECT count(*) FROM qr_sklad.transfer_lines WHERE transfer_id=%s", (transfer_id,)
        ).fetchone()[0] == 1
    result = dispatch_transfer(connect_factory, scope=f"user:{user}", idempotency_key="dispatch-created-draft",
                               transfer_id=transfer_id, actor_user_id=user)
    assert result.response["status"] == "dispatched"
    with psycopg.connect(DSN) as conn:
        assert conn.execute(
            "SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s", (source_balance,)
        ).fetchone()[0] == Decimal("5")


def test_custody_handover_partial_return_damage_and_loss_are_idempotent():
    user, product, location = seed_receipt()
    balance = uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.stock_balances(id,product_id,location_id,quantity) VALUES (%s,%s,%s,10)",
            (balance, product, location),
        )
    lines = [{"product_id": str(product), "source_balance_id": str(balance), "quantity": "5"}]
    first = create_custody(connect_factory, scope=f"user:{user}", idempotency_key="custody-handover",
                           recipient_type="employee", recipient_ref="EMP-42", purpose_type="project",
                           purpose_ref="P-42", expected_return_at=None, lines=lines, actor_user_id=user)
    replay = create_custody(connect_factory, scope=f"user:{user}", idempotency_key="custody-handover",
                            recipient_type="employee", recipient_ref="EMP-42", purpose_type="project",
                            purpose_ref="P-42", expected_return_at=None, lines=lines, actor_user_id=user)
    assert not first.replayed and replay.replayed
    custody_id = uuid.UUID(first.response["custody_id"])
    with psycopg.connect(DSN) as conn:
        line_id = conn.execute(
            "SELECT id FROM qr_sklad.custody_lines WHERE custody_id=%s", (custody_id,)
        ).fetchone()[0]
        assert conn.execute(
            "SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s", (balance,)
        ).fetchone()[0] == Decimal("5")
    returned = return_custody_line(connect_factory, scope=f"user:{user}", idempotency_key="custody-good",
                                   custody_id=custody_id, line_id=line_id, quantity="2",
                                   condition="good", actor_user_id=user)
    returned_replay = return_custody_line(connect_factory, scope=f"user:{user}", idempotency_key="custody-good",
                                          custody_id=custody_id, line_id=line_id, quantity="2",
                                          condition="good", actor_user_id=user)
    assert not returned.replayed and returned_replay.replayed
    return_custody_line(connect_factory, scope=f"user:{user}", idempotency_key="custody-damaged",
                        custody_id=custody_id, line_id=line_id, quantity="1",
                        condition="damaged", actor_user_id=user)
    return_custody_line(connect_factory, scope=f"user:{user}", idempotency_key="custody-lost",
                        custody_id=custody_id, line_id=line_id, quantity="1",
                        condition="lost", actor_user_id=user)
    with psycopg.connect(DSN) as conn:
        assert conn.execute(
            "SELECT status FROM qr_sklad.custody_records WHERE id=%s", (custody_id,)
        ).fetchone()[0] == "partially_returned"
        assert conn.execute(
            "SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s", (balance,)
        ).fetchone()[0] == Decimal("7")
        assert conn.execute(
            "SELECT sum(quantity) FROM qr_sklad.stock_balances WHERE product_id=%s AND quality_status='defective'",
            (product,),
        ).fetchone()[0] == Decimal("1")
    return_custody_line(connect_factory, scope=f"user:{user}", idempotency_key="custody-last",
                        custody_id=custody_id, line_id=line_id, quantity="1",
                        condition="good", actor_user_id=user)
    with psycopg.connect(DSN) as conn:
        assert conn.execute(
            "SELECT status FROM qr_sklad.custody_records WHERE id=%s", (custody_id,)
        ).fetchone()[0] == "returned"


def test_inventory_count_review_and_post_are_idempotent_and_audited():
    user, product, location = seed_receipt()
    reviewer = uuid.uuid4()
    balance = uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute("INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES (%s,%s,'Inventory reviewer')",
                     (reviewer, f"inventory-reviewer-{reviewer}"))
        conn.execute(
            "INSERT INTO qr_sklad.stock_balances(id,product_id,location_id,quantity) VALUES (%s,%s,%s,10)",
            (balance, product, location),
        )
    started = start_inventory_session(connect_factory, scope=f"user:{user}", idempotency_key="inventory-start",
                                       location_id=location, actor_user_id=user, notes="cycle count")
    session_id = uuid.UUID(started.response["session_id"])
    with psycopg.connect(DSN) as conn:
        line_id = conn.execute(
            "SELECT id FROM qr_sklad.inventory_lines WHERE session_id=%s", (session_id,)
        ).fetchone()[0]
    count_inventory_line(connect_factory, scope=f"user:{user}", idempotency_key="inventory-count",
                         session_id=session_id, line_id=line_id, counted_quantity="8", actor_user_id=user)
    review_inventory_session(connect_factory, scope=f"user:{reviewer}", idempotency_key="inventory-review",
                             session_id=session_id, actor_user_id=reviewer)
    posted = post_inventory_session(connect_factory, scope=f"user:{reviewer}", idempotency_key="inventory-post",
                                     session_id=session_id, actor_user_id=reviewer)
    replay = post_inventory_session(connect_factory, scope=f"user:{reviewer}", idempotency_key="inventory-post",
                                     session_id=session_id, actor_user_id=reviewer)
    assert not posted.replayed and replay.replayed
    with psycopg.connect(DSN) as conn:
        assert conn.execute(
            "SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s", (balance,)
        ).fetchone()[0] == Decimal("8")
        assert conn.execute(
            "SELECT status FROM qr_sklad.inventory_sessions WHERE id=%s", (session_id,)
        ).fetchone()[0] == "posted"
        assert conn.execute(
            "SELECT count(*) FROM qr_sklad.stock_movements WHERE event_id=%s", (posted.event_id,)
        ).fetchone()[0] == 1



def test_inventory_recount_requires_reason_and_audits_previous_and_new_quantities():
    user, product, location = seed_receipt()
    second_product = uuid.uuid4()
    first_balance, second_balance = uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.products(id,name,base_unit,quantity_precision) VALUES (%s,%s,'pcs',0)",
            (second_product, f"Inventory recount product {second_product}"),
        )
        for balance_id, product_id, quantity in (
            (first_balance, product, 10), (second_balance, second_product, 5)
        ):
            conn.execute(
                "INSERT INTO qr_sklad.stock_balances(id,product_id,location_id,quantity) VALUES (%s,%s,%s,%s)",
                (balance_id, product_id, location, quantity),
            )

    started = start_inventory_session(
        connect_factory, scope=f"user:{user}", idempotency_key="inventory-recount-start",
        location_id=location, actor_user_id=user,
    )
    session_id = uuid.UUID(started.response["session_id"])
    with psycopg.connect(DSN) as conn:
        lines = conn.execute(
            "SELECT id,stock_balance_id FROM qr_sklad.inventory_lines WHERE session_id=%s ORDER BY line_no",
            (session_id,),
        ).fetchall()
    line_by_balance = {balance_id: line_id for line_id, balance_id in lines}
    first_line, second_line = line_by_balance[first_balance], line_by_balance[second_balance]

    count_inventory_line(
        connect_factory, scope=f"user:{user}", idempotency_key="inventory-recount-first",
        session_id=session_id, line_id=first_line, counted_quantity="8",
        actor_user_id=user, reason="Initial physical count",
    )
    with pytest.raises(ValueError, match="reason is required when recounting"):
        count_inventory_line(
            connect_factory, scope=f"user:{user}", idempotency_key="inventory-recount-no-reason",
            session_id=session_id, line_id=first_line, counted_quantity="7", actor_user_id=user,
        )
    recounted = count_inventory_line(
        connect_factory, scope=f"user:{user}", idempotency_key="inventory-recount-with-reason",
        session_id=session_id, line_id=first_line, counted_quantity="7",
        actor_user_id=user, reason="Second physical check confirmed one fewer unit",
    )
    assert recounted.response["previous_counted_quantity"] == "8.000000"

    count_inventory_line(
        connect_factory, scope=f"user:{user}", idempotency_key="inventory-recount-second-line",
        session_id=session_id, line_id=second_line, counted_quantity="5", actor_user_id=user,
    )

    with psycopg.connect(DSN) as conn:
        history = conn.execute(
            """SELECT details FROM qr_sklad.audit_log
               WHERE action='inventory.line_counted' AND entity_id=%s AND details->>'line_id'=%s
               ORDER BY occurred_at,id""",
            (session_id, str(first_line)),
        ).fetchall()
        status = conn.execute(
            "SELECT status FROM qr_sklad.inventory_sessions WHERE id=%s", (session_id,)
        ).fetchone()[0]

    assert len(history) == 2
    first, second = [row[0] for row in history]
    assert first["previous_counted_quantity"] is None
    assert first["counted_quantity"] == "8"
    assert first["reason"] == "Initial physical count"
    assert second["previous_counted_quantity"] == "8.000000"
    assert second["counted_quantity"] == "7"
    assert second["reason"] == "Second physical check confirmed one fewer unit"
    assert status == "counted"


def test_inventory_zero_variance_can_be_self_confirmed():
    user, product, location = seed_receipt()
    balance = uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute("INSERT INTO qr_sklad.stock_balances(id,product_id,location_id,quantity) VALUES (%s,%s,%s,5)",
                     (balance, product, location))
    started = start_inventory_session(connect_factory, scope=f"user:{user}", idempotency_key="inventory-self-start",
                                       location_id=location, actor_user_id=user)
    session_id = uuid.UUID(started.response["session_id"])
    with psycopg.connect(DSN) as conn:
        line_id = conn.execute("SELECT id FROM qr_sklad.inventory_lines WHERE session_id=%s",
                               (session_id,)).fetchone()[0]
    count_inventory_line(connect_factory, scope=f"user:{user}", idempotency_key="inventory-self-count",
                         session_id=session_id, line_id=line_id, counted_quantity="5", actor_user_id=user)
    posted = post_inventory_session(connect_factory, scope=f"user:{user}", idempotency_key="inventory-self-post",
                                     session_id=session_id, actor_user_id=user)
    assert posted.response["status"] == "posted"


def test_inventory_review_and_post_require_independent_counter_and_reviewer():
    starter, product, location = seed_receipt()
    counter, reviewer = uuid.uuid4(), uuid.uuid4()
    balance = uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        for user_id, label in ((counter, "counter"), (reviewer, "reviewer")):
            conn.execute(
                "INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES (%s,%s,%s)",
                (user_id, f"inventory-{label}-{user_id}", label),
            )
        conn.execute(
            "INSERT INTO qr_sklad.stock_balances(id,product_id,location_id,quantity) VALUES (%s,%s,%s,5)",
            (balance, product, location),
        )
    started = start_inventory_session(
        connect_factory, scope=f"user:{starter}", idempotency_key="inventory-sod-start",
        location_id=location, actor_user_id=starter,
    )
    session_id = uuid.UUID(started.response["session_id"])
    with psycopg.connect(DSN) as conn:
        line_id = conn.execute(
            "SELECT id FROM qr_sklad.inventory_lines WHERE session_id=%s", (session_id,)
        ).fetchone()[0]
    count_inventory_line(
        connect_factory, scope=f"user:{counter}", idempotency_key="inventory-sod-count",
        session_id=session_id, line_id=line_id, counted_quantity="4", actor_user_id=counter,
    )
    with pytest.raises(psycopg.Error, match="distinct from starter and all counters"):
        review_inventory_session(
            connect_factory, scope=f"user:{counter}", idempotency_key="inventory-sod-invalid-review",
            session_id=session_id, actor_user_id=counter,
        )
    review_inventory_session(
        connect_factory, scope=f"user:{reviewer}", idempotency_key="inventory-sod-review",
        session_id=session_id, actor_user_id=reviewer,
    )
    with pytest.raises(psycopg.Error, match="only the independent reviewer may post"):
        post_inventory_session(
            connect_factory, scope=f"user:{counter}", idempotency_key="inventory-sod-invalid-post",
            session_id=session_id, actor_user_id=counter,
        )
    posted = post_inventory_session(
        connect_factory, scope=f"user:{reviewer}", idempotency_key="inventory-sod-post",
        session_id=session_id, actor_user_id=reviewer,
    )
    assert posted.response["status"] == "posted"


def test_empty_inventory_session_can_be_reviewed_and_posted():
    starter, _, _ = seed_receipt()
    empty_location, reviewer = uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES (%s,%s,'Empty inventory reviewer')",
            (reviewer, f"empty-inventory-reviewer-{reviewer}"),
        )
        conn.execute(
            "INSERT INTO qr_sklad.locations(id,location_type,address) VALUES (%s,'bin',%s)",
            (empty_location, f"EMPTY-{empty_location}"),
        )
    started = start_inventory_session(
        connect_factory, scope=f"user:{starter}", idempotency_key="inventory-empty-start",
        location_id=empty_location, actor_user_id=starter,
    )
    assert started.response["status"] == "counted"
    session_id = uuid.UUID(started.response["session_id"])
    review_inventory_session(
        connect_factory, scope=f"user:{reviewer}", idempotency_key="inventory-empty-review",
        session_id=session_id, actor_user_id=reviewer,
    )
    posted = post_inventory_session(
        connect_factory, scope=f"user:{reviewer}", idempotency_key="inventory-empty-post",
        session_id=session_id, actor_user_id=reviewer,
    )
    assert posted.response["status"] == "posted"
    with psycopg.connect(DSN) as conn:
        assert conn.execute(
            "SELECT count(*) FROM qr_sklad.inventory_lines WHERE session_id=%s", (session_id,)
        ).fetchone()[0] == 0


def test_custody_overdue_extension_close_and_replay():
    user, product, location = seed_receipt()
    balance = uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.stock_balances(id,product_id,location_id,quantity) VALUES (%s,%s,%s,5)",
            (balance, product, location),
        )
    due = datetime.now(timezone.utc) + timedelta(days=1)
    created = create_custody(
        connect_factory, scope=f"user:{user}", idempotency_key="custody-lifecycle-create",
        recipient_type="employee", recipient_ref="EMP-LIFECYCLE", purpose_type="project",
        purpose_ref="PROJECT-1", expected_return_at=due.isoformat(),
        lines=[{"product_id": str(product), "source_balance_id": str(balance), "quantity": "5"}],
        actor_user_id=user,
    )
    custody_id = uuid.UUID(created.response["custody_id"])
    with psycopg.connect(DSN) as conn:
        line_id = conn.execute(
            "SELECT id FROM qr_sklad.custody_lines WHERE custody_id=%s", (custody_id,)
        ).fetchone()[0]
        conn.execute(
            "UPDATE qr_sklad.custody_records SET expected_return_at=now()-interval '1 minute' WHERE id=%s",
            (custody_id,),
        )
    overdue = mark_custody_overdue(
        connect_factory, scope=f"user:{user}", idempotency_key="custody-lifecycle-overdue",
        custody_id=custody_id, actor_user_id=user,
    )
    assert overdue.response["status"] == "overdue" and overdue.response["changed"]
    overdue_replay = mark_custody_overdue(
        connect_factory, scope=f"user:{user}", idempotency_key="custody-lifecycle-overdue",
        custody_id=custody_id, actor_user_id=user,
    )
    assert overdue_replay.replayed
    with pytest.raises(psycopg.Error, match="cannot be closed while quantities remain outstanding"):
        close_custody(
            connect_factory, scope=f"user:{user}", idempotency_key="custody-lifecycle-premature-close",
            custody_id=custody_id, actor_user_id=user,
        )
    extended_until = datetime.now(timezone.utc) + timedelta(days=7)
    extended = extend_custody(
        connect_factory, scope=f"user:{user}", idempotency_key="custody-lifecycle-extend",
        custody_id=custody_id, expected_return_at=extended_until, actor_user_id=user,
    )
    assert extended.response["status"] == "active"
    returned = return_custody_line(
        connect_factory, scope=f"user:{user}", idempotency_key="custody-lifecycle-return",
        custody_id=custody_id, line_id=line_id, quantity="5", condition="good", actor_user_id=user,
    )
    assert returned.response["status"] == "returned"
    closed = close_custody(
        connect_factory, scope=f"user:{user}", idempotency_key="custody-lifecycle-close",
        custody_id=custody_id, actor_user_id=user,
    )
    assert closed.response["status"] == "closed"
    closed_replay = close_custody(
        connect_factory, scope=f"user:{user}", idempotency_key="custody-lifecycle-close",
        custody_id=custody_id, actor_user_id=user,
    )
    assert closed_replay.replayed


def test_inventory_post_rejects_new_balance_created_after_snapshot():
    starter, product, location = seed_receipt()
    reviewer = uuid.uuid4()
    original_balance, late_balance = uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES (%s,%s,'Late balance reviewer')",
            (reviewer, f"late-balance-reviewer-{reviewer}"),
        )
        conn.execute(
            "INSERT INTO qr_sklad.stock_balances(id,product_id,location_id,quantity) VALUES (%s,%s,%s,10)",
            (original_balance, product, location),
        )
    started = start_inventory_session(
        connect_factory, scope=f"user:{starter}", idempotency_key="inventory-late-start",
        location_id=location, actor_user_id=starter,
    )
    session_id = uuid.UUID(started.response["session_id"])
    with psycopg.connect(DSN) as conn:
        line_id = conn.execute(
            "SELECT id FROM qr_sklad.inventory_lines WHERE session_id=%s", (session_id,)
        ).fetchone()[0]
    count_inventory_line(
        connect_factory, scope=f"user:{starter}", idempotency_key="inventory-late-count",
        session_id=session_id, line_id=line_id, counted_quantity="10", actor_user_id=starter,
    )
    review_inventory_session(
        connect_factory, scope=f"user:{reviewer}", idempotency_key="inventory-late-review",
        session_id=session_id, actor_user_id=reviewer,
    )
    with psycopg.connect(DSN) as conn:
        conn.execute(
            """INSERT INTO qr_sklad.stock_balances
                 (id,product_id,location_id,section_code,quantity)
               VALUES (%s,%s,%s,'late-created-section',3)""",
            (late_balance, product, location),
        )
    with pytest.raises(psycopg.Error, match="new stock balance appeared after count started"):
        post_inventory_session(
            connect_factory, scope=f"user:{reviewer}", idempotency_key="inventory-late-post",
            session_id=session_id, actor_user_id=reviewer,
        )
    with psycopg.connect(DSN) as conn:
        assert conn.execute(
            "SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s", (original_balance,)
        ).fetchone()[0] == Decimal("10")
        assert conn.execute(
            "SELECT status FROM qr_sklad.inventory_sessions WHERE id=%s", (session_id,)
        ).fetchone()[0] == "reviewed"
        assert conn.execute(
            "SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s", (late_balance,)
        ).fetchone()[0] == Decimal("3")


def test_transfer_reversal_cannot_consume_quantity_in_disputed_hold():
    user, transfer, line, source, transit, dest = seed_transfer()
    dispatch_transfer(
        connect_factory, scope=f"user:{user}", idempotency_key="reverse-hold-dispatch",
        transfer_id=transfer, actor_user_id=user,
    )
    receive_transfer(
        connect_factory, scope=f"user:{user}", idempotency_key="reverse-hold-receive",
        transfer_id=transfer, receipts=[{"line_id": str(line), "quantity": "4"}],
        actor_user_id=user,
    )
    with psycopg.connect(DSN) as conn:
        hold_id = conn.execute(
            "SELECT qr_sklad.create_stock_hold(%s,%s,%s,%s,%s,%s)",
            (dest, Decimal("3"), "damage", "TRANSFER-REVERSAL-HOLD",
             "Three units are disputed and unavailable", user),
        ).fetchone()[0]

    # The reversal's legacy pre-check sees enough unreserved stock (4 >= 2),
    # but the balance trigger must also preserve the separate disputed hold (3).
    with pytest.raises(psycopg.errors.CheckViolation, match="reservations plus disputed holds"):
        with psycopg.connect(DSN) as conn:
            conn.execute(
                "SELECT qr_sklad.reverse_transfer_line(%s,%s,%s,%s,%s)",
                (transfer, line, Decimal("2"), user, "Attempted reversal through disputed stock"),
            )

    with psycopg.connect(DSN) as conn:
        assert conn.execute(
            "SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s", (source,)
        ).fetchone()[0] == Decimal("4")
        assert conn.execute(
            "SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s", (transit,)
        ).fetchone()[0] == Decimal("2")
        assert conn.execute(
            "SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s", (dest,)
        ).fetchone()[0] == Decimal("4")
        assert conn.execute(
            "SELECT quantity_reversed FROM qr_sklad.transfer_lines WHERE id=%s", (line,)
        ).fetchone()[0] == Decimal("0")
        assert conn.execute(
            "SELECT status,quantity FROM qr_sklad.stock_holds WHERE id=%s", (hold_id,)
        ).fetchone() == ("active", Decimal("3"))
        assert conn.execute(
            "SELECT count(*) FROM qr_sklad.stock_events WHERE event_type='movement' "
            "AND payload->>'direction'='reverse_to_source' AND payload->>'transfer_id'=%s",
            (str(transfer),),
        ).fetchone()[0] == 0


def test_custody_handover_cannot_consume_quantity_in_disputed_hold():
    user, product, location = seed_receipt()
    balance = uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.stock_balances(id,product_id,location_id,quantity) VALUES (%s,%s,%s,10)",
            (balance, product, location),
        )
        hold_id = conn.execute(
            "SELECT qr_sklad.create_stock_hold(%s,%s,%s,%s,%s,%s)",
            (balance, Decimal("4"), "damage", "CUSTODY-HANDOVER-HOLD",
             "Four units are disputed and unavailable", user),
        ).fetchone()[0]

    # The custody pre-check accounts for reservations; the balance guard must
    # additionally preserve the active disputed hold.
    with pytest.raises(psycopg.errors.CheckViolation, match="reservations plus disputed holds"):
        create_custody(
            connect_factory, scope=f"user:{user}", idempotency_key="custody-disputed-hold",
            recipient_type="employee", recipient_ref="EMP-HOLD", purpose_type="project",
            purpose_ref="P-HOLD", expected_return_at=None,
            lines=[{"product_id": str(product), "source_balance_id": str(balance), "quantity": "7"}],
            actor_user_id=user,
        )

    with psycopg.connect(DSN) as conn:
        assert conn.execute(
            "SELECT quantity,reserved_quantity FROM qr_sklad.stock_balances WHERE id=%s", (balance,)
        ).fetchone() == (Decimal("10"), Decimal("0"))
        assert conn.execute(
            "SELECT status,quantity FROM qr_sklad.stock_holds WHERE id=%s", (hold_id,)
        ).fetchone() == ("active", Decimal("4"))
        assert conn.execute(
            "SELECT count(*) FROM qr_sklad.custody_records WHERE recipient_ref='EMP-HOLD'"
        ).fetchone()[0] == 0
        assert conn.execute(
            "SELECT count(*) FROM qr_sklad.stock_events WHERE event_type='custody_handover' "
            "AND payload->>'recipient_ref'='EMP-HOLD'"
        ).fetchone()[0] == 0

def test_custody_return_sql_enforces_integer_product_precision():
    user, product, location = seed_receipt()
    balance = uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.stock_balances(id,product_id,location_id,quantity) VALUES (%s,%s,%s,8)",
            (balance, product, location),
        )
    created = create_custody(
        connect_factory, scope=f"user:{user}", idempotency_key="custody-precision-create",
        recipient_type="employee", recipient_ref="EMP-PRECISION", purpose_type="project",
        purpose_ref="P-PRECISION", expected_return_at=None,
        lines=[{"product_id": str(product), "source_balance_id": str(balance), "quantity": "5"}],
        actor_user_id=user,
    )
    custody_id = uuid.UUID(created.response["custody_id"])
    with psycopg.connect(DSN) as conn:
        line_id = conn.execute(
            "SELECT id FROM qr_sklad.custody_lines WHERE custody_id=%s", (custody_id,)
        ).fetchone()[0]

    # Call the SQL function directly: Python validation alone is not a DB invariant.
    with psycopg.connect(DSN) as conn:
        with pytest.raises(psycopg.errors.InvalidParameterValue, match="precision mismatch"):
            conn.execute(
                "SELECT qr_sklad.return_custody_line(%s,%s,%s,'good',%s)",
                (custody_id, line_id, Decimal("0.5"), user),
            )

    with psycopg.connect(DSN) as conn:
        assert conn.execute(
            "SELECT quantity_returned,quantity_damaged,quantity_lost "
            "FROM qr_sklad.custody_lines WHERE id=%s", (line_id,)
        ).fetchone() == (Decimal("0"), Decimal("0"), Decimal("0"))
        assert conn.execute(
            "SELECT count(*) FROM qr_sklad.stock_events WHERE event_type='custody_return' "
            "AND payload->>'custody_id'=%s", (str(custody_id),)
        ).fetchone()[0] == 0
        assert conn.execute(
            "SELECT count(*) FROM qr_sklad.stock_movements sm JOIN qr_sklad.stock_events se "
            "ON se.id=sm.event_id WHERE se.event_type='custody_return' "
            "AND se.payload->>'custody_id'=%s", (str(custody_id),)
        ).fetchone()[0] == 0


def test_concurrent_custody_returns_cannot_overreturn_line():
    user, product, location = seed_receipt()
    balance = uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.stock_balances(id,product_id,location_id,quantity) VALUES (%s,%s,%s,8)",
            (balance, product, location),
        )
    created = create_custody(
        connect_factory, scope=f"user:{user}", idempotency_key="custody-concurrent-create",
        recipient_type="employee", recipient_ref="EMP-CONCURRENT", purpose_type="project",
        purpose_ref="P-CONCURRENT", expected_return_at=None,
        lines=[{"product_id": str(product), "source_balance_id": str(balance), "quantity": "5"}],
        actor_user_id=user,
    )
    custody_id = uuid.UUID(created.response["custody_id"])
    with psycopg.connect(DSN) as conn:
        line_id = conn.execute(
            "SELECT id FROM qr_sklad.custody_lines WHERE custody_id=%s", (custody_id,)
        ).fetchone()[0]

    barrier = threading.Barrier(2)

    def attempt(index):
        barrier.wait(timeout=10)
        try:
            return return_custody_line(
                connect_factory, scope=f"user:{user}", idempotency_key=f"custody-concurrent-{index}",
                custody_id=custody_id, line_id=line_id, quantity="3", condition="good",
                actor_user_id=user,
            )
        except (psycopg.Error, ValueError):
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, (1, 2)))

    assert sum(result is not None for result in results) == 1
    with psycopg.connect(DSN) as conn:
        assert conn.execute(
            "SELECT quantity_returned,quantity_damaged,quantity_lost "
            "FROM qr_sklad.custody_lines WHERE id=%s", (line_id,)
        ).fetchone() == (Decimal("3"), Decimal("0"), Decimal("0"))
        assert conn.execute(
            "SELECT status FROM qr_sklad.custody_records WHERE id=%s", (custody_id,)
        ).fetchone()[0] == "partially_returned"
        assert conn.execute(
            "SELECT count(*),coalesce(sum((payload->>'quantity')::numeric),0) "
            "FROM qr_sklad.stock_events WHERE event_type='custody_return' "
            "AND payload->>'custody_id'=%s", (str(custody_id),)
        ).fetchone() == (1, Decimal("3"))


def test_concurrent_reservations_cannot_overreserve_one_balance():
    user, product, location = seed_receipt()
    balance = uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.stock_balances(id,product_id,location_id,quantity) VALUES (%s,%s,%s,5)",
            (balance, product, location),
        )

    def reserve(key):
        try:
            return reserve_stock(
                connect_factory, scope=f"user:{user}", idempotency_key=key,
                stock_balance_id=balance, quantity="4", actor_user_id=user,
                purpose_type="production",
            )
        except ValueError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(reserve, ("reserve-race-a", "reserve-race-b")))

    accepted = [result for result in results if result is not None]
    assert len(accepted) == 1
    with psycopg.connect(DSN) as conn:
        quantity, reserved = conn.execute(
            "SELECT quantity,reserved_quantity FROM qr_sklad.stock_balances WHERE id=%s",
            (balance,),
        ).fetchone()
        reservations = conn.execute(
            "SELECT count(*) FROM qr_sklad.reservation_lines WHERE stock_balance_id=%s",
            (balance,),
        ).fetchone()[0]
    assert quantity == Decimal("5")
    assert reserved == Decimal("4")
    assert reservations == 1


def test_concurrent_transfer_receipts_cannot_receive_more_than_dispatched():
    user, transfer, line, _source, transit, dest = seed_transfer()
    dispatch_transfer(
        connect_factory, scope=f"user:{user}", idempotency_key="dispatch-before-race",
        transfer_id=transfer, actor_user_id=user,
    )

    def receive(key):
        try:
            return receive_transfer(
                connect_factory, scope=f"user:{user}", idempotency_key=key,
                transfer_id=transfer, receipts=[{"line_id": str(line), "quantity": "4"}],
                actor_user_id=user,
            )
        except (ValueError, psycopg.Error):
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(receive, ("receive-race-a", "receive-race-b")))

    accepted = [result for result in results if result is not None]
    assert len(accepted) == 1
    with psycopg.connect(DSN) as conn:
        received = conn.execute(
            "SELECT quantity_received FROM qr_sklad.transfer_lines WHERE id=%s", (line,)
        ).fetchone()[0]
        transit_quantity = conn.execute(
            "SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s", (transit,)
        ).fetchone()[0]
        destination_quantity = conn.execute(
            "SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s", (dest,)
        ).fetchone()[0]
        status = conn.execute(
            "SELECT status FROM qr_sklad.transfers WHERE id=%s", (transfer,)
        ).fetchone()[0]
    assert received == Decimal("4")
    assert transit_quantity == Decimal("2")
    assert destination_quantity == Decimal("4")
    assert status == "partially_received"


def test_reservation_cannot_release_more_than_remaining_quantity():
    user, product, location = seed_receipt()
    balance = uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.stock_balances(id,product_id,location_id,quantity) VALUES (%s,%s,%s,8)",
            (balance, product, location),
        )
    reserved = reserve_stock(
        connect_factory, scope=f"user:{user}", idempotency_key="reserve-overrelease",
        stock_balance_id=balance, quantity="5", actor_user_id=user, purpose_type="production",
    )
    reservation_id = uuid.UUID(reserved.response["reservation_id"])
    line_id = uuid.UUID(reserved.response["reservation_line_id"])

    with pytest.raises((ValueError, psycopg.Error)):
        release_reservation(
            connect_factory, scope=f"user:{user}", idempotency_key="release-too-much",
            reservation_id=reservation_id, line_id=line_id, quantity="6", actor_user_id=user,
        )

    with psycopg.connect(DSN) as conn:
        assert conn.execute(
            "SELECT quantity,reserved_quantity FROM qr_sklad.stock_balances WHERE id=%s",
            (balance,),
        ).fetchone() == (Decimal("8"), Decimal("5"))
        assert conn.execute(
            "SELECT remaining_quantity FROM qr_sklad.reservation_lines WHERE id=%s",
            (line_id,),
        ).fetchone()[0] == Decimal("5")
        assert conn.execute(
            "SELECT count(*) FROM qr_sklad.stock_events WHERE event_type IN ('reservation_released','reservation_fulfilled') "
            "AND payload->>'reservation_id'=%s",
            (str(reservation_id),),
        ).fetchone()[0] == 0


def test_concurrent_reservation_release_and_fulfil_cannot_overconsume_line():
    user, product, location = seed_receipt()
    balance = uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.stock_balances(id,product_id,location_id,quantity) VALUES (%s,%s,%s,8)",
            (balance, product, location),
        )
    reserved = reserve_stock(
        connect_factory, scope=f"user:{user}", idempotency_key="reserve-release-fulfil-race",
        stock_balance_id=balance, quantity="5", actor_user_id=user, purpose_type="production",
    )
    reservation_id = uuid.UUID(reserved.response["reservation_id"])
    line_id = uuid.UUID(reserved.response["reservation_line_id"])

    def release():
        try:
            return release_reservation(
                connect_factory, scope=f"user:{user}", idempotency_key="release-race",
                reservation_id=reservation_id, line_id=line_id, quantity="4", actor_user_id=user,
            )
        except (ValueError, psycopg.Error):
            return None

    def fulfil():
        try:
            return fulfil_reservation(
                connect_factory, scope=f"user:{user}", idempotency_key="fulfil-race",
                reservation_id=reservation_id, line_id=line_id, quantity="4", actor_user_id=user,
            )
        except (ValueError, psycopg.Error):
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda fn: fn(), (release, fulfil)))

    assert sum(result is not None for result in results) == 1
    with psycopg.connect(DSN) as conn:
        quantity, reserved_quantity = conn.execute(
            "SELECT quantity,reserved_quantity FROM qr_sklad.stock_balances WHERE id=%s",
            (balance,),
        ).fetchone()
        remaining = conn.execute(
            "SELECT remaining_quantity FROM qr_sklad.reservation_lines WHERE id=%s",
            (line_id,),
        ).fetchone()[0]
    assert reserved_quantity == Decimal("1")
    assert remaining == Decimal("1")
    assert quantity in {Decimal("8"), Decimal("4")}


def test_transfer_receipt_rejects_duplicate_line_ids_and_allows_corrected_retry():
    user, transfer, line, _source, transit, dest = seed_transfer()
    dispatch_transfer(
        connect_factory, scope=f"user:{user}", idempotency_key="dispatch-duplicate-receipt",
        transfer_id=transfer, actor_user_id=user,
    )
    duplicate = [
        {"line_id": str(line), "quantity": "1"},
        {"line_id": str(line), "quantity": "1"},
    ]
    with pytest.raises(ValueError, match="duplicate transfer line"):
        receive_transfer(
            connect_factory, scope=f"user:{user}", idempotency_key="receipt-duplicate-line",
            transfer_id=transfer, receipts=duplicate, actor_user_id=user,
        )

    corrected = receive_transfer(
        connect_factory, scope=f"user:{user}", idempotency_key="receipt-duplicate-line",
        transfer_id=transfer, receipts=[{"line_id": str(line), "quantity": "2"}],
        actor_user_id=user,
    )
    assert corrected.response["status"] == "partially_received"
    with psycopg.connect(DSN) as conn:
        assert conn.execute(
            "SELECT quantity_received FROM qr_sklad.transfer_lines WHERE id=%s", (line,)
        ).fetchone()[0] == Decimal("2")
        assert conn.execute(
            "SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s", (transit,)
        ).fetchone()[0] == Decimal("4")
        assert conn.execute(
            "SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s", (dest,)
        ).fetchone()[0] == Decimal("2")


def test_transfer_cannot_be_dispatched_twice_with_a_new_idempotency_key():
    user, transfer, _line, source, transit, _dest = seed_transfer()
    dispatch_transfer(
        connect_factory, scope=f"user:{user}", idempotency_key="dispatch-once",
        transfer_id=transfer, actor_user_id=user,
    )
    with pytest.raises((ValueError, psycopg.Error)):
        dispatch_transfer(
            connect_factory, scope=f"user:{user}", idempotency_key="dispatch-again-new-key",
            transfer_id=transfer, actor_user_id=user,
        )
    with psycopg.connect(DSN) as conn:
        assert conn.execute(
            "SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s", (source,)
        ).fetchone()[0] == Decimal("4")
        assert conn.execute(
            "SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s", (transit,)
        ).fetchone()[0] == Decimal("6")
