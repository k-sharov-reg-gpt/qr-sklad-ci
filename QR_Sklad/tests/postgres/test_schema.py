import json
import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from datetime import datetime, timezone

import psycopg
import pytest

from qr_sklad_runtime.commands import CommandValidationError, reserve_stock, receive_stock

DSN = os.environ.get("QR_SKLAD_TEST_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="QR_SKLAD_TEST_DSN is not configured")


def seed_balance(location_type="bin", quantity="10", quality="good"):
    user_id, product_id, location_id, balance_id = [uuid.uuid4() for _ in range(4)]
    qr_id = uuid.uuid4() if location_type == "bin" else None
    address = f"TEST-{uuid.uuid4()}"
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES (%s,%s,%s)",
            (user_id, f"u-{user_id}", "CI test user"),
        )
        conn.execute(
            "INSERT INTO qr_sklad.products(id,name,base_unit,quantity_precision) VALUES (%s,%s,'pcs',0)",
            (product_id, f"Product {product_id}"),
        )
        conn.execute(
            """INSERT INTO qr_sklad.locations(id,location_type,address,qr_id,system_key)
               VALUES (%s,%s,%s,%s,%s)""",
            (location_id, location_type, address, qr_id,
             f"TRANSIT:{uuid.uuid4()}" if location_type == "transit" else None),
        )
        conn.execute(
            """INSERT INTO qr_sklad.stock_balances(id,product_id,location_id,quality_status,quantity)
               VALUES (%s,%s,%s,%s,%s)""",
            (balance_id, product_id, location_id, quality, Decimal(quantity)),
        )
    return balance_id, location_id


def test_schema_tables_exist():
    with psycopg.connect(DSN) as conn:
        names = {r[0] for r in conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema='qr_sklad'"
        ).fetchall()}
    assert {"products","locations","stock_balances","stock_events","stock_movements",
            "reservations","reservation_lines","transfers","transfer_lines",
            "idempotency_keys","integration_inbox","integration_outbox","audit_log",
            "roles","permissions","role_permissions","user_roles","auth_sessions","login_throttles","security_audit","suppliers","purchase_requests","purchase_request_lines","purchase_orders","purchase_order_lines","purchase_receipts","purchase_receipt_lines","purchase_claims","stock_holds","emergency_paper_forms","emergency_paper_entries","emergency_paper_entry_lines","project_stock_boxes","business_calendar","project_replenishment_obligations","project_replenishment_fulfilments",
            "inventory_risk_profiles","inventory_risk_profile_versions","inventory_review_criteria",
            "inventory_line_count_history","inventory_review_decisions","inventory_session_guards"} <= names


def test_balance_checks_reject_negative_and_over_reserved():
    balance_id, _ = seed_balance()
    with psycopg.connect(DSN) as conn:
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("UPDATE qr_sklad.stock_balances SET quantity=-1 WHERE id=%s", (balance_id,))
    with psycopg.connect(DSN) as conn:
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("UPDATE qr_sklad.stock_balances SET reserved_quantity=11 WHERE id=%s", (balance_id,))


def test_qr_id_is_unique():
    _, location_id = seed_balance()
    with psycopg.connect(DSN) as conn:
        qr_id = conn.execute("SELECT qr_id FROM qr_sklad.locations WHERE id=%s", (location_id,)).fetchone()[0]
        with pytest.raises(psycopg.errors.UniqueViolation):
            conn.execute(
                "INSERT INTO qr_sklad.locations(location_type,address,qr_id) VALUES ('bin',%s,%s)",
                (f"DUP-{uuid.uuid4()}", qr_id),
            )


def test_ledger_is_append_only():
    user_id, event_id = uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES (%s,%s,%s)",
            (user_id, f"ledger-{user_id}", "Ledger test"),
        )
        conn.execute(
            "INSERT INTO qr_sklad.stock_events(id,event_type,actor_user_id) VALUES (%s,'receipt',%s)",
            (event_id, user_id),
        )
    with psycopg.connect(DSN) as conn:
        with pytest.raises(psycopg.errors.ObjectNotInPrerequisiteState):
            conn.execute("UPDATE qr_sklad.stock_events SET payload='{}'::jsonb WHERE id=%s", (event_id,))


def test_reservation_function_rejects_transit():
    balance_id, _ = seed_balance(location_type="transit")
    with psycopg.connect(DSN) as conn:
        with pytest.raises(psycopg.errors.RaiseException):
            conn.execute("SELECT qr_sklad.try_reserve_stock(%s,%s)", (balance_id, Decimal("1")))


def test_concurrent_reservations_cannot_overreserve():
    balance_id, _ = seed_balance(quantity="10")
    barrier = threading.Barrier(2)

    def attempt():
        try:
            with psycopg.connect(DSN) as conn:
                barrier.wait(timeout=10)
                conn.execute(
                    "SELECT qr_sklad.try_reserve_stock(%s,%s)",
                    (balance_id, Decimal("6")),
                ).fetchone()
            return True
        except psycopg.Error:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: attempt(), range(2)))

    assert sum(results) == 1
    with psycopg.connect(DSN) as conn:
        quantity, reserved = conn.execute(
            "SELECT quantity,reserved_quantity FROM qr_sklad.stock_balances WHERE id=%s",
            (balance_id,),
        ).fetchone()
    assert quantity == Decimal("10")
    assert reserved == Decimal("6")


def test_partial_stock_hold_blocks_only_disputed_quantity_and_inspection_controls_release():
    balance_id, _ = seed_balance(quantity="10")
    actor = uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        product_id = conn.execute("SELECT product_id FROM qr_sklad.stock_balances WHERE id=%s",
                                   (balance_id,)).fetchone()[0]
        conn.execute("INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES(%s,%s,'Hold test')",
                     (actor, f"hold-{actor}"))
    def connect_factory(**kwargs):
        return psycopg.connect(DSN, **kwargs)

    reserve_stock(connect_factory, scope=f"user:{actor}", idempotency_key=f"hold-pre-reserve-{uuid.uuid4()}",
                  stock_balance_id=balance_id, quantity=Decimal("2"), actor_user_id=actor,
                  purpose_type="other")
    with psycopg.connect(DSN) as conn:
        hold = conn.execute(
            "SELECT qr_sklad.create_stock_hold(%s,%s,%s,%s,%s,%s)",
            (balance_id, Decimal("3"), "inventory", "COUNT-77", "Count discrepancy pending review", actor),
        ).fetchone()[0]
        quantity, reserved = conn.execute(
            "SELECT quantity,reserved_quantity FROM qr_sklad.stock_balances WHERE id=%s",
            (balance_id,)).fetchone()
    assert (quantity, reserved) == (Decimal("10"), Decimal("2"))
    with pytest.raises(CommandValidationError, match="disputed holds"):
        reserve_stock(connect_factory, scope=f"user:{actor}", idempotency_key=f"hold-blocked-{uuid.uuid4()}",
                      stock_balance_id=balance_id, quantity=Decimal("6"), actor_user_id=actor,
                      purpose_type="other")
    with psycopg.connect(DSN) as conn:
        with pytest.raises(psycopg.errors.InvalidParameterValue, match="hold quantity"):
            conn.execute("SELECT qr_sklad.create_stock_hold(%s,%s,%s,%s,%s,%s)",
                         (balance_id, Decimal("6"), "inventory", "COUNT-78", "Too much to hold", actor))
    with psycopg.connect(DSN) as conn:
        conn.execute("SELECT qr_sklad.inspect_stock_hold(%s,%s,%s,%s)",
                     (hold, "release", "Independent check confirms the stock is usable", actor))
        status = conn.execute("SELECT status FROM qr_sklad.stock_holds WHERE id=%s", (hold,)).fetchone()[0]
    assert status == "released"
    reserve_stock(connect_factory, scope=f"user:{actor}", idempotency_key=f"hold-after-release-{uuid.uuid4()}",
                  stock_balance_id=balance_id, quantity=Decimal("6"), actor_user_id=actor,
                  purpose_type="other")
    with psycopg.connect(DSN) as conn:
        rejected = conn.execute(
            "SELECT qr_sklad.create_stock_hold(%s,%s,%s,%s,%s,%s)",
            (balance_id, Decimal("2"), "quality_review", "QC-9", "Condition not yet confirmed", actor),
        ).fetchone()[0]
        conn.execute("SELECT qr_sklad.inspect_stock_hold(%s,%s,%s,%s)",
                     (rejected, "reject", "Inspection rejects this quantity; keep it unavailable", actor))
    with psycopg.connect(DSN) as conn:
        with pytest.raises(psycopg.errors.CheckViolation, match="reservations plus disputed holds"):
            conn.execute("UPDATE qr_sklad.stock_balances SET quantity=9 WHERE id=%s", (balance_id,))
    with psycopg.connect(DSN) as conn:
        quantity, reserved = conn.execute(
            "SELECT quantity,reserved_quantity FROM qr_sklad.stock_balances WHERE id=%s",
            (balance_id,)).fetchone()
    assert (quantity, reserved) == (Decimal("10"), Decimal("8"))



def test_concurrent_reservation_and_disputed_hold_cannot_overcommit_same_balance():
    balance_id, _ = seed_balance(quantity="10")
    actor = uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES(%s,%s,'Concurrent hold test')",
            (actor, f"concurrent-hold-{actor}"),
        )
    barrier = threading.Barrier(2)

    def reserve_six():
        try:
            with psycopg.connect(DSN) as conn:
                barrier.wait(timeout=10)
                conn.execute("SELECT qr_sklad.try_reserve_stock(%s,%s)",
                             (balance_id, Decimal("6")))
            return "reservation"
        except psycopg.Error:
            return None

    def hold_six():
        try:
            with psycopg.connect(DSN) as conn:
                barrier.wait(timeout=10)
                conn.execute(
                    "SELECT qr_sklad.create_stock_hold(%s,%s,%s,%s,%s,%s)",
                    (balance_id, Decimal("6"), "damage", "CONCURRENT-6",
                     "Concurrent disputed quantity", actor),
                )
            return "hold"
        except psycopg.Error:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(reserve_six), pool.submit(hold_six)]
        outcomes = [future.result(timeout=30) for future in futures]

    assert sorted(value for value in outcomes if value is not None) in (["hold"], ["reservation"])
    with psycopg.connect(DSN) as conn:
        quantity, reserved = conn.execute(
            "SELECT quantity,reserved_quantity FROM qr_sklad.stock_balances WHERE id=%s",
            (balance_id,),
        ).fetchone()
        held = conn.execute(
            "SELECT coalesce(sum(quantity),0) FROM qr_sklad.stock_holds "
            "WHERE stock_balance_id=%s AND status IN ('active','rejected')",
            (balance_id,),
        ).fetchone()[0]
        assert conn.execute(
            "SELECT count(*) FROM qr_sklad.stock_events WHERE actor_user_id=%s "
            "AND event_type='stock_hold_created'",
            (actor,),
        ).fetchone()[0] == (1 if "hold" in outcomes else 0)
    assert quantity == Decimal("10")
    assert reserved + held == Decimal("6")


def test_concurrent_hold_inspection_and_disposition_are_single_use():
    balance_id, _ = seed_balance(quantity="10")
    actor = uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES(%s,%s,'Hold lifecycle concurrency')",
            (actor, f"hold-lifecycle-{actor}"),
        )
        release_hold = conn.execute(
            "SELECT qr_sklad.create_stock_hold(%s,%s,%s,%s,%s,%s)",
            (balance_id, Decimal("2"), "damage", "DOUBLE-RELEASE",
             "Inspect once only", actor),
        ).fetchone()[0]

    def concurrent_pair(operation):
        barrier = threading.Barrier(2)
        def run():
            try:
                with psycopg.connect(DSN) as conn:
                    barrier.wait(timeout=10)
                    operation(conn)
                return True
            except psycopg.Error:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            return [future.result(timeout=30) for future in
                    [pool.submit(run), pool.submit(run)]]

    outcomes = concurrent_pair(lambda conn: conn.execute(
        "SELECT qr_sklad.inspect_stock_hold(%s,%s,%s,%s)",
        (release_hold, "release", "Independent inspection releases this quantity", actor),
    ))
    assert sorted(outcomes) == [False, True]

    with psycopg.connect(DSN) as conn:
        status = conn.execute(
            "SELECT status FROM qr_sklad.stock_holds WHERE id=%s", (release_hold,)
        ).fetchone()[0]
        release_events = conn.execute(
            "SELECT count(*) FROM qr_sklad.stock_events "
            "WHERE event_type='stock_hold_released' AND payload->>'stock_hold_id'=%s",
            (str(release_hold),),
        ).fetchone()[0]
        dispose_hold = conn.execute(
            "SELECT qr_sklad.create_stock_hold(%s,%s,%s,%s,%s,%s)",
            (balance_id, Decimal("3"), "damage", "DOUBLE-DISPOSITION",
             "Reject and dispose once only", actor),
        ).fetchone()[0]
        conn.execute(
            "SELECT qr_sklad.inspect_stock_hold(%s,%s,%s,%s)",
            (dispose_hold, "reject", "Inspection rejects damaged quantity", actor),
        )
    assert status == "released"
    assert release_events == 1

    dispositions = concurrent_pair(lambda conn: conn.execute(
        "SELECT qr_sklad.dispose_rejected_stock_hold(%s,%s,%s)",
        (dispose_hold, "Physical damage confirmed", actor),
    ))
    assert sorted(dispositions) == [False, True]
    with psycopg.connect(DSN) as conn:
        quantity = conn.execute(
            "SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s", (balance_id,)
        ).fetchone()[0]
        hold = conn.execute(
            "SELECT status,disposition_event_id FROM qr_sklad.stock_holds WHERE id=%s",
            (dispose_hold,),
        ).fetchone()
        write_offs = conn.execute(
            "SELECT count(*) FROM qr_sklad.stock_events "
            "WHERE event_type='write_off' AND payload->>'stock_hold_id'=%s",
            (str(dispose_hold),),
        ).fetchone()[0]
        movement_quantity = conn.execute(
            "SELECT coalesce(sum(quantity),0) FROM qr_sklad.stock_movements WHERE event_id=%s",
            (hold[1],),
        ).fetchone()[0]
    assert quantity == Decimal("7.000000")
    assert hold[0] == "disposed"
    assert write_offs == 1
    assert movement_quantity == Decimal("3.000000")


def test_concurrent_reservation_and_rejected_hold_disposition_preserve_both_claims():
    balance_id, _ = seed_balance(quantity="10")
    actor = uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES(%s,%s,'Disposition reservation race')",
            (actor, f"dispose-reserve-race-{actor}"),
        )
        hold_id = conn.execute(
            "SELECT qr_sklad.create_stock_hold(%s,%s,%s,%s,%s,%s)",
            (balance_id, Decimal("4"), "damage", "DISPOSITION-RESERVATION-RACE",
             "Four units rejected by inspection", actor),
        ).fetchone()[0]
        conn.execute(
            "SELECT qr_sklad.inspect_stock_hold(%s,%s,%s,%s)",
            (hold_id, "reject", "Physical inspection rejects four units", actor),
        )

    barrier = threading.Barrier(2)
    def reserve_six():
        with psycopg.connect(DSN) as conn:
            barrier.wait(timeout=10)
            conn.execute("SELECT qr_sklad.try_reserve_stock(%s,%s)",
                         (balance_id, Decimal("6")))
        return "reserved"

    def dispose_four():
        with psycopg.connect(DSN) as conn:
            barrier.wait(timeout=10)
            conn.execute(
                "SELECT qr_sklad.dispose_rejected_stock_hold(%s,%s,%s)",
                (hold_id, "Rejected quantity physically written off", actor),
            )
        return "disposed"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = [pool.submit(reserve_six), pool.submit(dispose_four)]
        assert sorted(future.result(timeout=30) for future in outcomes) == ["disposed", "reserved"]

    with psycopg.connect(DSN) as conn:
        quantity, reserved = conn.execute(
            "SELECT quantity,reserved_quantity FROM qr_sklad.stock_balances WHERE id=%s",
            (balance_id,),
        ).fetchone()
        status, disposition_event = conn.execute(
            "SELECT status,disposition_event_id FROM qr_sklad.stock_holds WHERE id=%s",
            (hold_id,),
        ).fetchone()
        movement_quantity = conn.execute(
            "SELECT coalesce(sum(quantity),0) FROM qr_sklad.stock_movements WHERE event_id=%s",
            (disposition_event,),
        ).fetchone()[0]
        active_holds = conn.execute(
            "SELECT coalesce(sum(quantity),0) FROM qr_sklad.stock_holds "
            "WHERE stock_balance_id=%s AND status IN ('active','rejected')",
            (balance_id,),
        ).fetchone()[0]
    assert quantity == Decimal("6.000000")
    assert reserved == Decimal("6.000000")
    assert status == "disposed"
    assert movement_quantity == Decimal("4.000000")
    assert active_holds == Decimal("0")


def test_concurrent_quality_quarantine_and_partial_hold_cannot_bypass_each_other():
    balance_id, _ = seed_balance(quantity="10")
    actor = uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES(%s,%s,'Quality hold race')",
            (actor, f"quality-hold-race-{actor}"),
        )

    barrier = threading.Barrier(2)
    def quarantine_balance():
        try:
            with psycopg.connect(DSN) as conn:
                barrier.wait(timeout=10)
                conn.execute(
                    "UPDATE qr_sklad.stock_balances SET quality_status='quarantine' WHERE id=%s",
                    (balance_id,),
                )
            return "quarantined"
        except psycopg.Error:
            return "rejected"

    def create_hold():
        try:
            with psycopg.connect(DSN) as conn:
                barrier.wait(timeout=10)
                conn.execute(
                    "SELECT qr_sklad.create_stock_hold(%s,%s,%s,%s,%s,%s)",
                    (balance_id, Decimal("3"), "quality_review", "QUALITY-HOLD-RACE",
                     "Concurrent quality quarantine review", actor),
                )
            return "held"
        except psycopg.Error:
            return "rejected"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = [pool.submit(quarantine_balance), pool.submit(create_hold)]
        results = [future.result(timeout=30) for future in outcomes]
    assert sorted(result for result in results if result != "rejected") in (
        ["held"], ["quarantined"]
    )
    with psycopg.connect(DSN) as conn:
        quality, held = conn.execute(
            "SELECT b.quality_status,coalesce(sum(h.quantity),0) "
            "FROM qr_sklad.stock_balances b LEFT JOIN qr_sklad.stock_holds h "
            "ON h.stock_balance_id=b.id AND h.status IN ('active','rejected') "
            "WHERE b.id=%s GROUP BY b.id",
            (balance_id,),
        ).fetchone()
    assert (quality == "quarantine" and held == Decimal("0")) or (
        quality == "good" and held == Decimal("3.000000")
    )


def test_inventory_post_cannot_reduce_balance_below_active_disputed_hold():
    balance_id, location_id = seed_balance(quantity="10")
    starter, reviewer = uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        for user_id, label in ((starter, "Inventory hold counter"), (reviewer, "Independent inventory reviewer")):
            conn.execute(
                "INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES(%s,%s,%s)",
                (user_id, f"inventory-hold-{user_id}", label),
            )
        conn.execute(
            "SELECT qr_sklad.create_stock_hold(%s,%s,%s,%s,%s,%s)",
            (balance_id, Decimal("4"), "inventory", "INVENTORY-HOLD-GUARD",
             "Four units remain physically present but unavailable", starter),
        )
        session_id = conn.execute(
            "SELECT qr_sklad.start_inventory_session(%s,%s,%s)",
            (location_id, starter, "Verify hold-aware physical count posting"),
        ).fetchone()[0]
        line_id = conn.execute(
            "SELECT id FROM qr_sklad.inventory_lines WHERE session_id=%s AND stock_balance_id=%s",
            (session_id, balance_id),
        ).fetchone()[0]
        conn.execute(
            "SELECT qr_sklad.count_inventory_line(%s,%s,%s,%s)",
            (session_id, line_id, Decimal("2"), starter),
        )
        conn.execute("SELECT qr_sklad.review_inventory_session(%s,%s)", (session_id, reviewer))

    with psycopg.connect(DSN) as conn:
        with pytest.raises(psycopg.errors.CheckViolation, match="reservations plus disputed holds"):
            conn.execute("SELECT qr_sklad.post_inventory_session(%s,%s)", (session_id, reviewer))

    with psycopg.connect(DSN) as conn:
        quantity, reserved, status = conn.execute(
            "SELECT b.quantity,b.reserved_quantity,s.status "
            "FROM qr_sklad.stock_balances b CROSS JOIN qr_sklad.inventory_sessions s "
            "WHERE b.id=%s AND s.id=%s",
            (balance_id, session_id),
        ).fetchone()
        held = conn.execute(
            "SELECT coalesce(sum(quantity),0) FROM qr_sklad.stock_holds "
            "WHERE stock_balance_id=%s AND status IN ('active','rejected')",
            (balance_id,),
        ).fetchone()[0]
    assert quantity == Decimal("10")
    assert reserved == Decimal("0")
    assert held == Decimal("4.000000")
    assert status == "reviewed"

def test_numbered_emergency_paper_form_preserves_actual_and_registration_times():
    balance_id, location_id = seed_balance(quantity="1")
    actor, recipient = uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        product_id = conn.execute("SELECT product_id FROM qr_sklad.stock_balances WHERE id=%s",
                                   (balance_id,)).fetchone()[0]
        conn.execute("INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES(%s,%s,'Paper operator')",
                     (actor, f"paper-actor-{actor}"))
        conn.execute("INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES(%s,%s,'Paper recipient')",
                     (recipient, f"paper-recipient-{recipient}"))
    def connect_factory(**kwargs):
        return psycopg.connect(DSN, **kwargs)
    receipt = receive_stock(
        connect_factory, scope=f"user:{actor}", idempotency_key=f"paper-receipt-{uuid.uuid4()}",
        payload={"product_id":str(product_id),"location_id":str(location_id),
                 "quantity":"2","quality_status":"good","section_code":""},
        actor_user_id=actor,
    )
    event_id = receipt.event_id
    occurred_at = datetime(2026,12,1,9,30,tzinfo=timezone.utc)
    confirmed_at = datetime(2026,12,1,9,35,tzinfo=timezone.utc)
    with psycopg.connect(DSN) as conn:
        form = conn.execute("SELECT qr_sklad.issue_emergency_paper_form(%s,%s,%s)",
                            (actor,"QR-Sklad outage; use pre-numbered emergency sheet",actor)).fetchone()[0]
        form_number = conn.execute("SELECT form_number FROM qr_sklad.emergency_paper_forms WHERE id=%s",
                                   (form,)).fetchone()[0]
        before = conn.execute("SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s",
                              (balance_id,)).fetchone()[0]
        lines = json.dumps([{"product_id":str(product_id),"quantity":"2",
                             "from_location_id":None,"to_location_id":str(location_id),
                             "notes":"Emergency receipt documented on paper"}])
        entry = conn.execute(
            """SELECT qr_sklad.register_emergency_paper_entry(
                 %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s)""",
            (form,event_id,"receipt",occurred_at,recipient,None,"Urgent project receipt",
             "Paper delivery note signed by recipient",confirmed_at,"paper-log-2026-0001",lines,actor),
        ).fetchone()[0]
        after = conn.execute("SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s",
                             (balance_id,)).fetchone()[0]
        status = conn.execute("SELECT status FROM qr_sklad.emergency_paper_forms WHERE id=%s",
                              (form,)).fetchone()[0]
        entry_row = conn.execute(
            """SELECT occurred_at,registered_at,source_reference,recipient_confirmed_at,stock_event_id
               FROM qr_sklad.emergency_paper_entries WHERE id=%s""",(entry,)).fetchone()
        line_count = conn.execute("SELECT count(*) FROM qr_sklad.emergency_paper_entry_lines WHERE entry_id=%s",
                                  (entry,)).fetchone()[0]
        void_form = conn.execute("SELECT qr_sklad.issue_emergency_paper_form(%s,%s,%s)",
                                 (actor,"Unused contingency form",actor)).fetchone()[0]
        void_number = conn.execute("SELECT form_number FROM qr_sklad.emergency_paper_forms WHERE id=%s",
                                   (void_form,)).fetchone()[0]
        conn.execute("SELECT qr_sklad.void_emergency_paper_form(%s,%s,%s)",
                     (void_form,"Not required during this outage",actor))
        void_status = conn.execute("SELECT status FROM qr_sklad.emergency_paper_forms WHERE id=%s",
                                   (void_form,)).fetchone()[0]
    assert form_number < void_number
    assert status == "used" and void_status == "void"
    assert entry_row[0] == occurred_at and entry_row[2] == "paper-log-2026-0001"
    assert entry_row[1] >= occurred_at and entry_row[3] == confirmed_at and entry_row[4] == event_id
    assert line_count == 1
    assert after == before


def test_rejected_hold_disposition_writes_off_only_the_held_quantity():
    balance_id, _ = seed_balance(quantity="10")
    actor = uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute("INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES(%s,%s,'Hold disposer')",
                     (actor, f"hold-disposer-{actor}"))
        product = conn.execute("SELECT product_id FROM qr_sklad.stock_balances WHERE id=%s",
                               (balance_id,)).fetchone()[0]
    def connect_factory(**kwargs):
        return psycopg.connect(DSN, **kwargs)
    reserve_stock(connect_factory, scope=f"user:{actor}", idempotency_key=f"dispose-reserve-{uuid.uuid4()}",
                  stock_balance_id=balance_id, quantity=Decimal("2"), actor_user_id=actor,
                  purpose_type="other")
    with psycopg.connect(DSN) as conn:
        hold = conn.execute("SELECT qr_sklad.create_stock_hold(%s,%s,%s,%s,%s,%s)",
                            (balance_id,Decimal("3"),"quality_review","QC-DISPOSE",
                             "Damaged quantity pending disposition",actor)).fetchone()[0]
        conn.execute("SELECT qr_sklad.inspect_stock_hold(%s,%s,%s,%s)",
                     (hold,"reject","Independent inspection rejects the held quantity",actor))
        event = conn.execute("SELECT qr_sklad.dispose_rejected_stock_hold(%s,%s,%s)",
                             (hold,"Physically damaged; approved write-off",actor)).fetchone()[0]
        quantity,reserved = conn.execute(
            "SELECT quantity,reserved_quantity FROM qr_sklad.stock_balances WHERE id=%s",
            (balance_id,)).fetchone()
        hold_row = conn.execute(
            "SELECT status,disposed_by,disposition_reason,disposition_event_id FROM qr_sklad.stock_holds WHERE id=%s",
            (hold,)).fetchone()
        movement = conn.execute(
            "SELECT product_id,from_balance_id,to_balance_id,quantity FROM qr_sklad.stock_movements WHERE event_id=%s",
            (event,)).fetchone()
        event_type = conn.execute("SELECT event_type FROM qr_sklad.stock_events WHERE id=%s",
                                  (event,)).fetchone()[0]
    assert (quantity,reserved)==(Decimal("7.000000"),Decimal("2.000000"))
    assert hold_row[0]=="disposed" and hold_row[1]==actor
    assert hold_row[2]=="Physically damaged; approved write-off" and hold_row[3]==event
    assert movement==(product,balance_id,None,Decimal("3.000000"))
    assert event_type=="write_off"
    with pytest.raises(CommandValidationError,match="insufficient available stock"):
        reserve_stock(connect_factory,scope=f"user:{actor}",idempotency_key=f"dispose-too-much-{uuid.uuid4()}",
                      stock_balance_id=balance_id,quantity=Decimal("6"),actor_user_id=actor,purpose_type="other")
    reserve_stock(connect_factory,scope=f"user:{actor}",idempotency_key=f"dispose-remaining-{uuid.uuid4()}",
                  stock_balance_id=balance_id,quantity=Decimal("5"),actor_user_id=actor,purpose_type="other")


def test_inventory_risk_snapshot_history_decision_and_guard_lifecycle():
    balance_id, location_id = seed_balance(quantity="10")
    starter, reviewer = uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute("INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES(%s,%s,'Inventory starter')",
                     (starter, f"inv-starter-{starter}"))
        conn.execute("INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES(%s,%s,'Inventory reviewer')",
                     (reviewer, f"inv-reviewer-{reviewer}"))
        session_id = conn.execute(
            "SELECT qr_sklad.start_inventory_session(%s,%s,%s)",
            (location_id, starter, "risk profile integration test")).fetchone()[0]
        session = conn.execute(
            "SELECT risk_profile_id,risk_profile_version,risk_policy_snapshot,status FROM qr_sklad.inventory_sessions WHERE id=%s",
            (session_id,)).fetchone()
        line_id = conn.execute(
            "SELECT id FROM qr_sklad.inventory_lines WHERE session_id=%s", (session_id,)).fetchone()[0]
        assert session[0] is not None and session[1] == 1
        assert session[2]["percentage_threshold"] == 0
        assert session[3] == "in_progress"
        guard_before = conn.execute(
            "SELECT lease_owner,lease_until FROM qr_sklad.inventory_session_guards WHERE session_id=%s AND released_at IS NULL",
            (session_id,)).fetchone()
        assert guard_before[0] == starter and guard_before[1] is not None
        conn.execute("SELECT qr_sklad.count_inventory_line(%s,%s,%s,%s)",
                     (session_id, line_id, Decimal("12"), starter))
        first_revision = conn.execute(
            "SELECT count_revision,risk_percentage,requires_independent_review FROM qr_sklad.inventory_lines WHERE id=%s",
            (line_id,)).fetchone()
        assert first_revision == (1, Decimal("20.000000"), True)
        conn.execute(
            "SELECT qr_sklad.record_inventory_review_decision(%s,'recount',%s,%s,%s,'{}'::jsonb)",
            (session_id, "Independent reviewer requested a second count", reviewer, line_id))
        assert conn.execute("SELECT status FROM qr_sklad.inventory_sessions WHERE id=%s",
                            (session_id,)).fetchone()[0] == "in_progress"
        conn.execute("SELECT qr_sklad.count_inventory_line(%s,%s,%s,%s)",
                     (session_id, line_id, Decimal("11"), starter))
        history = conn.execute(
            "SELECT revision,previous_quantity,counted_quantity,actor_user_id FROM qr_sklad.inventory_line_count_history WHERE line_id=%s ORDER BY revision",
            (line_id,)).fetchall()
        assert history == [
            (1, None, Decimal("12.000000"), starter),
            (2, Decimal("12.000000"), Decimal("11.000000"), starter),
        ]
        # Lease expiry does not release a guard; an audited takeover reassigns it.
        conn.execute("UPDATE qr_sklad.inventory_session_guards SET lease_until=now()-interval '1 second' WHERE session_id=%s",
                     (session_id,))
        taken_over = conn.execute(
            "SELECT qr_sklad.takeover_inventory_session_guard(%s,%s,%s)",
            (session_id, reviewer, "Shift handover after expired lease")).fetchone()[0]
        assert taken_over == 1
        lease_after = conn.execute(
            "SELECT lease_owner,takeover_count,lease_until FROM qr_sklad.inventory_session_guards WHERE session_id=%s",
            (session_id,)).fetchone()
        assert lease_after[0] == reviewer and lease_after[1] == 1 and lease_after[2] is not None
        decision_id = conn.execute(
            "SELECT qr_sklad.record_inventory_review_decision(%s,'approve',%s,%s,%s,'{}'::jsonb)",
            (session_id, "Current count revision approved", reviewer, line_id)).fetchone()[0]
        assert decision_id is not None
        status = conn.execute("SELECT status FROM qr_sklad.inventory_sessions WHERE id=%s",
                              (session_id,)).fetchone()[0]
        assert status == "reviewed"
        event_id = conn.execute("SELECT qr_sklad.post_inventory_session(%s,%s)",
                                (session_id, reviewer)).fetchone()[0]
        quantity = conn.execute("SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s",
                                (balance_id,)).fetchone()[0]
        guard = conn.execute(
            "SELECT released_at,released_reason,released_by FROM qr_sklad.inventory_session_guards WHERE session_id=%s",
            (session_id,)).fetchone()
        assert quantity == Decimal("11.000000")
        assert event_id is not None and guard[0] is not None and guard[1] == "session_posted" and guard[2] == reviewer


def test_inventory_zero_system_stock_uses_absolute_threshold():
    _, location_id = seed_balance(quantity="0")
    starter, reviewer = uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute("INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES(%s,%s,'Zero stock counter')",
                     (starter, f"zero-counter-{starter}"))
        conn.execute("INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES(%s,%s,'Zero stock reviewer')",
                     (reviewer, f"zero-reviewer-{reviewer}"))
        session_id = conn.execute("SELECT qr_sklad.start_inventory_session(%s,%s,NULL)",
                                  (location_id, starter)).fetchone()[0]
        line_id = conn.execute("SELECT id FROM qr_sklad.inventory_lines WHERE session_id=%s",
                               (session_id,)).fetchone()[0]
        conn.execute("SELECT qr_sklad.count_inventory_line(%s,%s,%s,%s)",
                     (session_id, line_id, Decimal("1"), starter))
        row = conn.execute(
            "SELECT risk_percentage,requires_independent_review FROM qr_sklad.inventory_lines WHERE id=%s",
            (line_id,)).fetchone()
        assert row == (None, True)
        with pytest.raises(psycopg.errors.UniqueViolation):
            conn.execute("SELECT qr_sklad.start_inventory_session(%s,%s,NULL)", (location_id, reviewer))


def test_inventory_risk_policy_versions_are_immutable():
    with psycopg.connect(DSN) as conn:
        profile_id = conn.execute(
            "SELECT id FROM qr_sklad.inventory_risk_profiles WHERE profile_key='default'").fetchone()[0]
    with psycopg.connect(DSN) as conn:
        with pytest.raises(psycopg.errors.ObjectNotInPrerequisiteState):
            conn.execute(
                "UPDATE qr_sklad.inventory_risk_profile_versions SET percentage_threshold=5 WHERE profile_id=%s AND version=1",
                (profile_id,))


def test_inventory_cancellation_releases_guard_with_cancelling_actor():
    _, location_id = seed_balance(quantity="3")
    starter = uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute("INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES(%s,%s,'Inventory canceller')",
                     (starter, f"inventory-canceller-{starter}"))
        session_id = conn.execute("SELECT qr_sklad.start_inventory_session(%s,%s,NULL)",
                                  (location_id, starter)).fetchone()[0]
        conn.execute("SELECT qr_sklad.cancel_inventory_session(%s,%s,%s)",
                     (session_id, "Count session cancelled due to an operational interruption", starter))
        session = conn.execute(
            "SELECT status,cancelled_by,cancellation_reason FROM qr_sklad.inventory_sessions WHERE id=%s",
            (session_id,)).fetchone()
        guard = conn.execute(
            "SELECT released_at,released_reason,released_by FROM qr_sklad.inventory_session_guards WHERE session_id=%s",
            (session_id,)).fetchone()
        assert session == ("cancelled", starter, "Count session cancelled due to an operational interruption")
        assert guard[0] is not None and guard[1] == "session_cancelled" and guard[2] == starter


def test_api_role_has_explicit_inventory_risk_privileges_only():
    with psycopg.connect(DSN) as conn:
        checks = conn.execute(
            """SELECT
                 has_table_privilege('qr_sklad_api','qr_sklad.inventory_risk_profiles','SELECT'),
                 has_table_privilege('qr_sklad_api','qr_sklad.inventory_risk_profile_versions','SELECT'),
                 has_table_privilege('qr_sklad_api','qr_sklad.inventory_review_decisions','SELECT'),
                 has_table_privilege('qr_sklad_api','qr_sklad.inventory_review_decisions','INSERT'),
                 has_table_privilege('qr_sklad_api','qr_sklad.inventory_review_decisions','UPDATE'),
                 has_table_privilege('qr_sklad_api','qr_sklad.inventory_line_count_history','INSERT'),
                 has_table_privilege('qr_sklad_api','qr_sklad.inventory_line_count_history','UPDATE'),
                 has_table_privilege('qr_sklad_api','qr_sklad.inventory_session_guards','INSERT'),
                 has_table_privilege('qr_sklad_api','qr_sklad.inventory_session_guards','UPDATE'),
                 has_sequence_privilege('qr_sklad_api','qr_sklad.inventory_line_count_history_id_seq','USAGE'),
                 has_function_privilege('qr_sklad_api',
                   'qr_sklad.create_inventory_risk_profile(text,text,text,numeric,numeric,boolean,uuid)','EXECUTE'),
                 has_function_privilege('qr_sklad_api',
                   'qr_sklad.record_inventory_review_decision(uuid,text,text,uuid,uuid,jsonb)','EXECUTE'),
                 has_function_privilege('qr_sklad_api',
                   'qr_sklad.takeover_inventory_session_guard(uuid,uuid,text)','EXECUTE'),
                 has_table_privilege('qr_sklad_api','qr_sklad.inventory_risk_rules','SELECT'),
                 has_table_privilege('qr_sklad_api','qr_sklad.inventory_risk_profile_publications','SELECT'),
                 has_function_privilege('qr_sklad_api',
                   'qr_sklad.add_inventory_risk_rule(uuid,integer,text,text,uuid,uuid,numeric,numeric,text,text,integer,boolean,boolean,uuid)','EXECUTE')
            """
        ).fetchone()
        assert checks == (True, True, True, True, False, True, False, True, True, True, True, True, True,
                          True, True, True)


def test_scoped_inventory_risk_rule_overrides_threshold_and_requires_evidence():
    balance_id, location_id = seed_balance(quantity="10")
    starter, reviewer = uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute("INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES(%s,%s,'Rule counter')",
                     (starter, f"rule-counter-{starter}"))
        conn.execute("INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES(%s,%s,'Rule reviewer')",
                     (reviewer, f"rule-reviewer-{reviewer}"))
        product_id = conn.execute("SELECT product_id FROM qr_sklad.stock_balances WHERE id=%s",
                                  (balance_id,)).fetchone()[0]
        profile_id = conn.execute(
            "SELECT qr_sklad.create_inventory_risk_profile(%s,%s,%s,%s,%s,%s,%s)",
            (f"scoped-{starter.hex[:12]}", "Scoped rule test", "", Decimal("50"), Decimal("5"), False, starter)
        ).fetchone()[0]
        rule_id = conn.execute(
            """SELECT qr_sklad.add_inventory_risk_rule(
                 %s,1,%s,'product',%s,NULL,%s,%s,'critical','shortage',100,true,true,%s)""",
            (profile_id, "product-shortage", product_id, Decimal("5"), Decimal("1"), starter)
        ).fetchone()[0]
        assert rule_id is not None
        conn.execute("SELECT qr_sklad.activate_inventory_risk_profile(%s,1,%s)", (profile_id, starter))
        session_id = conn.execute("SELECT qr_sklad.start_inventory_session(%s,%s,NULL)",
                                  (location_id, starter)).fetchone()[0]
        line_id = conn.execute("SELECT id FROM qr_sklad.inventory_lines WHERE session_id=%s",
                               (session_id,)).fetchone()[0]
        conn.execute("SELECT qr_sklad.count_inventory_line(%s,%s,%s,%s)",
                     (session_id, line_id, Decimal("9"), starter))
        risk = conn.execute(
            """SELECT risk_rule_id,risk_percentage,requires_independent_review,risk_severity,requires_evidence
               FROM qr_sklad.inventory_lines WHERE id=%s""", (line_id,)).fetchone()
        assert risk == (rule_id, Decimal("10.000000"), True, "critical", True)
        with pytest.raises(psycopg.errors.CheckViolation):
            with conn.transaction():
                conn.execute(
                    "SELECT qr_sklad.record_inventory_review_decision(%s,'approve',%s,%s,%s,'{}'::jsonb)",
                    (session_id, "Approval without required evidence", reviewer, line_id))
        with pytest.raises(psycopg.errors.ObjectNotInPrerequisiteState):
            with conn.transaction():
                conn.execute(
                    """SELECT qr_sklad.add_inventory_risk_rule(
                         %s,1,'late-rule','global',NULL,NULL,0,0,'warning','any',1,true,false,%s)""",
                    (profile_id, starter))
        conn.execute(
            """SELECT qr_sklad.record_inventory_review_decision(%s,'approve',%s,%s,%s,%s::jsonb)""",
            (session_id, "Approved with evidence metadata", reviewer, line_id,
             json.dumps({"attachment_ref":"evidence://inventory/line-1","sha256":"test-digest"})))
        conn.execute("SELECT qr_sklad.post_inventory_session(%s,%s)", (session_id, reviewer))
        default_profile = conn.execute(
            "SELECT id FROM qr_sklad.inventory_risk_profiles WHERE profile_key='default'").fetchone()[0]
        conn.execute("SELECT qr_sklad.activate_inventory_risk_profile(%s,1,%s)", (default_profile, starter))
