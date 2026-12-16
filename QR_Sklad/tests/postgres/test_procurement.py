"""End-to-end PostgreSQL tests for supplier procurement and physical receipts."""
import os
import uuid
import io
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from decimal import Decimal

import psycopg
import pytest

from qr_sklad_runtime.commands import receive_stock_operation
from qr_sklad_runtime.api import QRSkaldAPI

DSN = os.environ.get("QR_SKLAD_TEST_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="QR_SKLAD_TEST_DSN is not configured")



def post_receipt_api(app, order, key, payload):
    environ = {
        "REQUEST_METHOD": "POST",
        "PATH_INFO": f"/v1/purchase-orders/{order}/receipts",
        "QUERY_STRING": "",
        "wsgi.url_scheme": "https",
        "wsgi.input": io.BytesIO(json.dumps(payload).encode()),
        "CONTENT_LENGTH": str(len(json.dumps(payload).encode())),
        "REMOTE_ADDR": "127.0.0.1",
        "HTTP_IDEMPOTENCY_KEY": key,
    }
    captured = {}

    def start_response(status, headers):
        captured["status"] = status

    body = b"".join(app(environ, start_response))
    return captured["status"], json.loads(body)


def procurement_api(actor):
    app = QRSkaldAPI(lambda **kwargs: psycopg.connect(DSN, **kwargs))
    app._auth = lambda environ, ip: {
        "permissions": {"procurement.receive"},
        "user_id": str(actor),
    }
    return app


def create_approved_order(*, requested="10", two_lines=False):
    actor, product, location = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES(%s,%s,'Procurement test')",
            (actor, f"procurement-{actor}"),
        )
        conn.execute(
            """INSERT INTO qr_sklad.products(id,name,base_unit,quantity_precision)
               VALUES(%s,%s,'pcs',0)""",
            (product, f"Procurement product {product}"),
        )
        conn.execute(
            "INSERT INTO qr_sklad.locations(id,location_type,address) VALUES(%s,'receiving',%s)",
            (location, f"PROC-{location}"),
        )
        supplier = conn.execute(
            "SELECT qr_sklad.create_supplier(%s,%s,%s,%s)",
            (f"SUP-{uuid.uuid4()}", "Test supplier", "No commercial terms stored", actor),
        ).fetchone()[0]
        request = conn.execute(
            "SELECT qr_sklad.create_purchase_request(%s,%s,%s,%s,%s)",
            (f"REQ-{uuid.uuid4()}", "Test replenishment", None, "Approved test request", actor),
        ).fetchone()[0]
        request_line = conn.execute(
            "SELECT qr_sklad.add_purchase_request_line(%s,%s,%s,%s,%s,%s)",
            (request, 1, product, Decimal(requested), "", actor),
        ).fetchone()[0]
        if two_lines:
            conn.execute(
                "SELECT qr_sklad.add_purchase_request_line(%s,%s,%s,%s,%s,%s)",
                (request, 2, product, Decimal("5"), "Second line for concurrency test", actor),
            )
        conn.execute("SELECT qr_sklad.submit_purchase_request(%s,%s)", (request, actor))
        conn.execute(
            "SELECT qr_sklad.review_purchase_request(%s,%s,%s,%s)",
            (request, True, "Approved for test", actor),
        )
        order = conn.execute(
            "SELECT qr_sklad.create_purchase_order(%s,%s,%s,%s)",
            (f"PO-{uuid.uuid4()}", request, supplier, actor),
        ).fetchone()[0]
        conn.execute("SELECT qr_sklad.approve_purchase_order(%s,%s)", (order, actor))
        order_line = conn.execute(
            "SELECT id FROM qr_sklad.purchase_order_lines WHERE order_id=%s AND request_line_id=%s",
            (order, request_line),
        ).fetchone()[0]
    return actor, product, location, supplier, request, order, order_line



def test_concurrent_supplier_deactivation_and_new_order_creation_are_serialized():
    actor, product, supplier, request = [uuid.uuid4() for _ in range(4)]
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES(%s,%s,'Supplier lifecycle race')",
            (actor, f"supplier-race-{actor}"),
        )
        conn.execute(
            "INSERT INTO qr_sklad.products(id,name,base_unit,quantity_precision) VALUES(%s,%s,'pcs',0)",
            (product, f"Supplier race product {product}"),
        )
        supplier = conn.execute(
            "SELECT qr_sklad.create_supplier(%s,%s,%s,%s)",
            (f"SUP-RACE-{uuid.uuid4()}", "Supplier lifecycle race", "", actor),
        ).fetchone()[0]
        request = conn.execute(
            "SELECT qr_sklad.create_purchase_request(%s,%s,%s,%s,%s)",
            (f"REQ-RACE-{uuid.uuid4()}", "Supplier race request", None, "", actor),
        ).fetchone()[0]
        conn.execute(
            "SELECT qr_sklad.add_purchase_request_line(%s,%s,%s,%s,%s,%s)",
            (request, 1, product, Decimal("2"), "", actor),
        )
        conn.execute("SELECT qr_sklad.submit_purchase_request(%s,%s)", (request, actor))
        conn.execute(
            "SELECT qr_sklad.review_purchase_request(%s,%s,%s,%s)",
            (request, True, "Approved before supplier deactivation", actor),
        )

    barrier = Barrier(2)
    def create_order():
        try:
            with psycopg.connect(DSN) as conn:
                barrier.wait(timeout=10)
                order_id = conn.execute(
                    "SELECT qr_sklad.create_purchase_order(%s,%s,%s,%s)",
                    (f"PO-RACE-{uuid.uuid4()}", request, supplier, actor),
                ).fetchone()[0]
            return order_id
        except psycopg.Error:
            return None

    def deactivate_supplier():
        with psycopg.connect(DSN) as conn:
            barrier.wait(timeout=10)
            conn.execute(
                "SELECT qr_sklad.set_supplier_active(%s,%s,%s,%s)",
                (supplier, False, "Supplier relationship paused", actor),
            )
        return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        order_future = pool.submit(create_order)
        deactivate_future = pool.submit(deactivate_supplier)
        order_id = order_future.result(timeout=30)
        assert deactivate_future.result(timeout=30) is True

    with psycopg.connect(DSN) as conn:
        active = conn.execute(
            "SELECT is_active FROM qr_sklad.suppliers WHERE id=%s",
            (supplier,),
        ).fetchone()[0]
        orders = conn.execute(
            "SELECT id,created_at FROM qr_sklad.purchase_orders WHERE supplier_id=%s",
            (supplier,),
        ).fetchall()
    assert active is False
    assert len(orders) in (0, 1)
    assert (order_id is None and len(orders) == 0) or (
        order_id is not None and len(orders) == 1 and orders[0][0] == order_id
    )

def test_procurement_partial_receipt_tracks_discrepancy_and_only_accepts_physical_quantity():
    actor, product, location, supplier, request, order, order_line = create_approved_order()
    with psycopg.connect(DSN) as conn:
        receipt = conn.execute(
            "SELECT qr_sklad.create_purchase_receipt(%s,%s,%s,%s)",
            (f"GRN-{uuid.uuid4()}", order, "Supplier delivery note", actor),
        ).fetchone()[0]
        _, stock_event = receive_stock_operation(
            conn,
            payload={"product_id": str(product), "location_id": str(location),
                     "quantity": "7", "quality_status": "good"},
            actor_user_id=actor,
        )
        receipt_line = conn.execute(
            "SELECT qr_sklad.record_purchase_receipt_line(%s,%s,%s,%s,%s,%s,%s)",
            (receipt, order_line, Decimal("8"), Decimal("7"), stock_event,
             "One unit damaged on arrival", actor),
        ).fetchone()[0]
        claim = conn.execute(
            "SELECT id,status,reason FROM qr_sklad.purchase_claims WHERE receipt_line_id=%s",
            (receipt_line,),
        ).fetchone()
        order_status, received = conn.execute(
            "SELECT po.status,l.received_quantity FROM qr_sklad.purchase_orders po "
            "JOIN qr_sklad.purchase_order_lines l ON l.order_id=po.id WHERE po.id=%s",
            (order,),
        ).fetchone()
        balance_quantity = conn.execute(
            "SELECT quantity FROM qr_sklad.stock_balances WHERE product_id=%s AND location_id=%s",
            (product, location),
        ).fetchone()[0]
    assert claim[1:] == ("open", "One unit damaged on arrival")
    assert order_status == "partially_received"
    assert received == Decimal("8.000000")
    assert balance_quantity == Decimal("7.000000")

    with psycopg.connect(DSN) as conn:
        over_receipt = conn.execute(
            "SELECT qr_sklad.create_purchase_receipt(%s,%s,%s,%s)",
            (f"GRN-{uuid.uuid4()}", order, "Excess delivery", actor),
        ).fetchone()[0]
        _, excess_event = receive_stock_operation(
            conn, payload={"product_id": str(product), "location_id": str(location),
                           "quantity": "3"}, actor_user_id=actor,
        )
        with pytest.raises(psycopg.errors.InvalidParameterValue, match="receipt quantities"):
            conn.execute(
                "SELECT qr_sklad.record_purchase_receipt_line(%s,%s,%s,%s,%s,%s,%s)",
                (over_receipt, order_line, Decimal("3"), Decimal("3"), excess_event, "", actor),
            )

    with psycopg.connect(DSN) as conn:
        final_receipt = conn.execute(
            "SELECT qr_sklad.create_purchase_receipt(%s,%s,%s,%s)",
            (f"GRN-{uuid.uuid4()}", order, "Final delivery", actor),
        ).fetchone()[0]
        _, final_event = receive_stock_operation(
            conn, payload={"product_id": str(product), "location_id": str(location),
                           "quantity": "2"}, actor_user_id=actor,
        )
        conn.execute(
            "SELECT qr_sklad.record_purchase_receipt_line(%s,%s,%s,%s,%s,%s,%s)",
            (final_receipt, order_line, Decimal("2"), Decimal("2"), final_event, "", actor),
        )
        conn.execute(
            "SELECT qr_sklad.resolve_purchase_claim(%s,%s,%s,%s)",
            (claim[0], "resolved", "Supplier credited the damaged unit", actor),
        )
        order_status, received = conn.execute(
            "SELECT po.status,l.received_quantity FROM qr_sklad.purchase_orders po "
            "JOIN qr_sklad.purchase_order_lines l ON l.order_id=po.id WHERE po.id=%s",
            (order,),
        ).fetchone()
        claim_status = conn.execute(
            "SELECT status,resolution_notes FROM qr_sklad.purchase_claims WHERE id=%s",
            (claim[0],),
        ).fetchone()
        final_stock = conn.execute(
            "SELECT quantity FROM qr_sklad.stock_balances WHERE product_id=%s AND location_id=%s",
            (product, location),
        ).fetchone()[0]
    assert order_status == "received"
    assert received == Decimal("10.000000")
    assert claim_status == ("resolved", "Supplier credited the damaged unit")
    assert final_stock == Decimal("9.000000")


def test_fully_rejected_receipt_creates_claim_without_adding_stock():
    actor, product, location, supplier, request, order, order_line = create_approved_order(requested="5")
    with psycopg.connect(DSN) as conn:
        receipt = conn.execute(
            "SELECT qr_sklad.create_purchase_receipt(%s,%s,%s,%s)",
            (f"GRN-{uuid.uuid4()}", order, "Rejected delivery", actor),
        ).fetchone()[0]
        receipt_line = conn.execute(
            "SELECT qr_sklad.record_purchase_receipt_line(%s,%s,%s,%s,%s,%s,%s)",
            (receipt, order_line, Decimal("5"), Decimal("0"), None,
             "Entire delivery rejected during inspection", actor),
        ).fetchone()[0]
        claim = conn.execute(
            "SELECT status,reason FROM qr_sklad.purchase_claims WHERE receipt_line_id=%s",
            (receipt_line,),
        ).fetchone()
        balance_count = conn.execute(
            "SELECT count(*) FROM qr_sklad.stock_balances WHERE product_id=%s",
            (product,),
        ).fetchone()[0]
        order_status = conn.execute(
            "SELECT status FROM qr_sklad.purchase_orders WHERE id=%s", (order,),
        ).fetchone()[0]
    assert claim == ("open", "Entire delivery rejected during inspection")
    assert balance_count == 0
    assert order_status == "received"


def test_supplier_can_be_deactivated_and_reactivated_without_losing_history():
    actor, product, location, supplier, request, order, order_line = create_approved_order()
    with psycopg.connect(DSN) as conn:
        conn.execute("SELECT qr_sklad.set_supplier_active(%s,%s,%s,%s)",
                     (supplier,False,"Supplier temporarily suspended",actor))
        assert conn.execute("SELECT is_active FROM qr_sklad.suppliers WHERE id=%s",
                            (supplier,)).fetchone()[0] is False
    with psycopg.connect(DSN) as conn:
        with pytest.raises(psycopg.errors.RaiseException,match="supplier not found or inactive"):
            conn.execute("SELECT qr_sklad.create_purchase_order(%s,%s,%s,%s)",
                         (f"PO-INACTIVE-{uuid.uuid4()}",request,supplier,actor))
    with psycopg.connect(DSN) as conn:
        conn.execute("SELECT qr_sklad.set_supplier_active(%s,%s,%s,%s)",
                     (supplier,True,"Supplier requalified",actor))
        request_again=conn.execute(
            "SELECT qr_sklad.create_purchase_request(%s,%s,%s,%s,%s)",
            (f"REQ-REOPEN-{uuid.uuid4()}","Second approved request",None,"After supplier requalification",actor)
        ).fetchone()[0]
        conn.execute("SELECT qr_sklad.add_purchase_request_line(%s,%s,%s,%s,%s,%s)",
                     (request_again,1,product,Decimal("2"),"",actor))
        conn.execute("SELECT qr_sklad.submit_purchase_request(%s,%s)",(request_again,actor))
        conn.execute("SELECT qr_sklad.review_purchase_request(%s,%s,%s,%s)",
                     (request_again,True,"Approved after requalification",actor))
        reopened=conn.execute("SELECT qr_sklad.create_purchase_order(%s,%s,%s,%s)",
                              (f"PO-REOPEN-{uuid.uuid4()}",request_again,supplier,actor)).fetchone()[0]
        assert conn.execute("SELECT is_active FROM qr_sklad.suppliers WHERE id=%s",
                            (supplier,)).fetchone()[0] is True
        assert conn.execute("SELECT status FROM qr_sklad.purchase_orders WHERE id=%s",
                            (order,)).fetchone()[0]=="approved"
        assert conn.execute("SELECT count(*) FROM qr_sklad.audit_log WHERE entity_type='supplier' AND entity_id=%s",
                            (supplier,)).fetchone()[0]==3
    assert reopened is not None


def test_concurrent_partial_receipts_on_different_lines_leave_order_fully_received():
    actor, product, location, supplier, request, order, _ = create_approved_order(
        requested="5", two_lines=True
    )
    receipts_and_events = []
    with psycopg.connect(DSN) as conn:
        order_lines = conn.execute(
            "SELECT id FROM qr_sklad.purchase_order_lines WHERE order_id=%s ORDER BY line_no",
            (order,),
        ).fetchall()
        assert len(order_lines) == 2
        for index, (order_line,) in enumerate(order_lines, start=1):
            receipt = conn.execute(
                "SELECT qr_sklad.create_purchase_receipt(%s,%s,%s,%s)",
                (f"GRN-CONCURRENT-{uuid.uuid4()}", order, f"Concurrent delivery {index}", actor),
            ).fetchone()[0]
            receipts_and_events.append((receipt, order_line))
    for index in range(2):
        with psycopg.connect(DSN) as conn:
            _balance, event = receive_stock_operation(
                conn,
                payload={"product_id": str(product), "location_id": str(location),
                         "quantity": "5", "quality_status": "good"},
                actor_user_id=actor,
            )
            receipts_and_events[index] = (*receipts_and_events[index], event)

    barrier = Barrier(2)

    def record_one(receipt, order_line, event):
        with psycopg.connect(DSN) as conn:
            barrier.wait(timeout=10)
            return conn.execute(
                "SELECT qr_sklad.record_purchase_receipt_line(%s,%s,%s,%s,%s,%s,%s)",
                (receipt, order_line, Decimal("5"), Decimal("5"), event, "", actor),
            ).fetchone()[0]

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(record_one, *item) for item in receipts_and_events]
        receipt_line_ids = [future.result(timeout=30) for future in futures]

    with psycopg.connect(DSN) as conn:
        status, total_received = conn.execute(
            "SELECT po.status,sum(pol.received_quantity) "
            "FROM qr_sklad.purchase_orders po "
            "JOIN qr_sklad.purchase_order_lines pol ON pol.order_id=po.id "
            "WHERE po.id=%s GROUP BY po.status",
            (order,),
        ).fetchone()
        receipt_line_count = conn.execute(
            "SELECT count(*) FROM qr_sklad.purchase_receipt_lines WHERE id=ANY(%s)",
            (receipt_line_ids,),
        ).fetchone()[0]
    assert status == "received"
    assert total_received == Decimal("10.000000")
    assert receipt_line_count == 2



def test_purchase_receipt_rejects_reusing_one_stock_event_for_two_lines():
    actor, product, location, supplier, request, order, _ = create_approved_order(
        requested="5", two_lines=True
    )
    with psycopg.connect(DSN) as conn:
        lines = conn.execute(
            "SELECT id FROM qr_sklad.purchase_order_lines WHERE order_id=%s ORDER BY line_no",
            (order,),
        ).fetchall()
        receipt = conn.execute(
            "SELECT qr_sklad.create_purchase_receipt(%s,%s,%s,%s)",
            (f"GRN-DUP-EVENT-{uuid.uuid4()}", order, "Single physical movement", actor),
        ).fetchone()[0]
        _, event = receive_stock_operation(
            conn,
            payload={"product_id": str(product), "location_id": str(location),
                     "quantity": "5", "quality_status": "good"},
            actor_user_id=actor,
        )
        conn.execute(
            "SELECT qr_sklad.record_purchase_receipt_line(%s,%s,%s,%s,%s,%s,%s)",
            (receipt, lines[0][0], Decimal("5"), Decimal("5"), event, "", actor),
        )

    with psycopg.connect(DSN) as conn:
        with pytest.raises(psycopg.errors.UniqueViolation):
            conn.execute(
                "SELECT qr_sklad.record_purchase_receipt_line(%s,%s,%s,%s,%s,%s,%s)",
                (receipt, lines[1][0], Decimal("5"), Decimal("5"), event, "", actor),
            )

    with psycopg.connect(DSN) as conn:
        line_count, linked_event_count = conn.execute(
            "SELECT count(*),count(stock_event_id) FROM qr_sklad.purchase_receipt_lines "
            "WHERE receipt_id=%s",
            (receipt,),
        ).fetchone()
        received = conn.execute(
            "SELECT received_quantity FROM qr_sklad.purchase_order_lines WHERE id=%s",
            (lines[1][0],),
        ).fetchone()[0]
        balance = conn.execute(
            "SELECT quantity FROM qr_sklad.stock_balances WHERE product_id=%s AND location_id=%s",
            (product, location),
        ).fetchone()[0]
    assert line_count == linked_event_count == 1
    assert received == Decimal("0.000000")
    assert balance == Decimal("5.000000")


@pytest.mark.parametrize("mismatch", ["product", "quantity"])
def test_purchase_receipt_rejects_stock_event_with_mismatched_product_or_quantity(mismatch):
    actor, product, location, supplier, request, order, order_line = create_approved_order(requested="5")
    event_product = product
    event_quantity = "5"
    if mismatch == "product":
        event_product = uuid.uuid4()
        with psycopg.connect(DSN) as conn:
            conn.execute(
                "INSERT INTO qr_sklad.products(id,name,base_unit,quantity_precision) VALUES(%s,%s,'pcs',0)",
                (event_product, f"Mismatched product {event_product}"),
            )
    else:
        event_quantity = "4"

    with psycopg.connect(DSN) as conn:
        receipt = conn.execute(
            "SELECT qr_sklad.create_purchase_receipt(%s,%s,%s,%s)",
            (f"GRN-MISMATCH-{uuid.uuid4()}", order, "Mismatch validation", actor),
        ).fetchone()[0]
        _, event = receive_stock_operation(
            conn,
            payload={"product_id": str(event_product), "location_id": str(location),
                     "quantity": event_quantity, "quality_status": "good"},
            actor_user_id=actor,
        )

    with psycopg.connect(DSN) as conn:
        with pytest.raises(psycopg.errors.InvalidParameterValue, match="stock event does not match"):
            conn.execute(
                "SELECT qr_sklad.record_purchase_receipt_line(%s,%s,%s,%s,%s,%s,%s)",
                (receipt, order_line, Decimal("5"), Decimal("5"), event, "", actor),
            )

    with psycopg.connect(DSN) as conn:
        received = conn.execute(
            "SELECT received_quantity FROM qr_sklad.purchase_order_lines WHERE id=%s",
            (order_line,),
        ).fetchone()[0]
        assert received == Decimal("0.000000")
        assert conn.execute(
            "SELECT count(*) FROM qr_sklad.purchase_receipt_lines WHERE receipt_id=%s",
            (receipt,),
        ).fetchone()[0] == 0

def test_purchase_receipt_api_replays_same_request_and_rejects_key_payload_conflict():
    actor, product, location, supplier, request, order, order_line = create_approved_order(requested="5")
    app = procurement_api(actor)
    key = f"receipt-idempotency-{uuid.uuid4()}"
    payload = {
        "receipt_code": f"GRN-API-{uuid.uuid4()}",
        "source_reference": "Supplier delivery note",
        "lines": [{
            "order_line_id": str(order_line),
            "quantity_received": "5",
            "quantity_accepted": "5",
            "location_id": str(location),
        }],
    }

    first_status, first = post_receipt_api(app, order, key, payload)
    replay_status, replay = post_receipt_api(app, order, key, payload)
    changed_payload = json.loads(json.dumps(payload))
    changed_payload["lines"][0]["quantity_received"] = "4"
    changed_payload["lines"][0]["quantity_accepted"] = "4"
    conflict_status, conflict = post_receipt_api(app, order, key, changed_payload)

    assert first_status.startswith("200")
    assert first["replayed"] is False
    assert replay_status.startswith("200")
    assert replay["replayed"] is True
    assert replay["result"] == first["result"]
    assert conflict_status.startswith("409")
    assert conflict["error"] == "operation_conflict"

    with psycopg.connect(DSN) as conn:
        receipt_count = conn.execute(
            "SELECT count(*) FROM qr_sklad.purchase_receipts WHERE receipt_code=%s",
            (payload["receipt_code"],),
        ).fetchone()[0]
        receipt_lines = conn.execute(
            "SELECT count(*) FROM qr_sklad.purchase_receipt_lines rl "
            "JOIN qr_sklad.purchase_receipts r ON r.id=rl.receipt_id WHERE r.receipt_code=%s",
            (payload["receipt_code"],),
        ).fetchone()[0]
        event_rows = conn.execute(
            "SELECT e.payload->>'product_id',e.payload->>'location_id',e.payload->>'quantity' "
            "FROM qr_sklad.purchase_receipt_lines rl "
            "JOIN qr_sklad.purchase_receipts r ON r.id=rl.receipt_id "
            "JOIN qr_sklad.stock_events e ON e.id=rl.stock_event_id "
            "WHERE r.receipt_code=%s",
            (payload["receipt_code"],),
        ).fetchall()
    assert receipt_count == 1
    assert receipt_lines == 1
    assert event_rows == [(str(product), str(location), "5")]



def test_purchase_receipt_api_concurrent_same_key_creates_one_receipt_and_stock_event():
    actor, product, location, supplier, request, order, order_line = create_approved_order(requested="5")
    app = procurement_api(actor)
    key = f"receipt-concurrent-{uuid.uuid4()}"
    payload = {
        "receipt_code": f"GRN-CONCURRENT-API-{uuid.uuid4()}",
        "source_reference": "Concurrent retry delivery",
        "lines": [{
            "order_line_id": str(order_line),
            "quantity_received": "5",
            "quantity_accepted": "5",
            "location_id": str(location),
        }],
    }
    barrier = Barrier(2)

    def submit():
        barrier.wait(timeout=10)
        return post_receipt_api(app, order, key, payload)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(submit) for _ in range(2)]
        responses = [future.result(timeout=30) for future in futures]

    assert all(status.startswith("200") for status, _ in responses)
    assert sorted(body["replayed"] for _, body in responses) == [False, True]
    assert responses[0][1]["result"] == responses[1][1]["result"]

    with psycopg.connect(DSN) as conn:
        receipt_count = conn.execute(
            "SELECT count(*) FROM qr_sklad.purchase_receipts WHERE receipt_code=%s",
            (payload["receipt_code"],),
        ).fetchone()[0]
        receipt_line_count = conn.execute(
            "SELECT count(*) FROM qr_sklad.purchase_receipt_lines rl "
            "JOIN qr_sklad.purchase_receipts r ON r.id=rl.receipt_id WHERE r.receipt_code=%s",
            (payload["receipt_code"],),
        ).fetchone()[0]
        linked_event_count = conn.execute(
            "SELECT count(*) FROM qr_sklad.purchase_receipt_lines rl "
            "JOIN qr_sklad.purchase_receipts r ON r.id=rl.receipt_id "
            "WHERE r.receipt_code=%s AND rl.stock_event_id IS NOT NULL",
            (payload["receipt_code"],),
        ).fetchone()[0]
        balance = conn.execute(
            "SELECT quantity FROM qr_sklad.stock_balances WHERE product_id=%s AND location_id=%s",
            (product, location),
        ).fetchone()[0]
    assert receipt_count == receipt_line_count == linked_event_count == 1
    assert balance == Decimal("5.000000")


def test_purchase_receipt_api_distinct_idempotency_keys_cannot_overreceive_order_line():
    actor, product, location, supplier, request, order, order_line = create_approved_order(requested="5")
    app = procurement_api(actor)
    barrier = Barrier(2)

    def submit(index):
        payload = {
            "receipt_code": f"GRN-OVERRECEIPT-{uuid.uuid4()}",
            "source_reference": f"Concurrent independent delivery {index}",
            "lines": [{
                "order_line_id": str(order_line),
                "quantity_received": "5",
                "quantity_accepted": "5",
                "location_id": str(location),
            }],
        }
        barrier.wait(timeout=10)
        return post_receipt_api(app, order, f"distinct-receipt-key-{uuid.uuid4()}", payload)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(submit, index) for index in (1, 2)]
        responses = [future.result(timeout=30) for future in futures]

    assert sum(status.startswith("200") for status, _ in responses) == 1
    assert sum(status.startswith("409") for status, _ in responses) == 1
    with psycopg.connect(DSN) as conn:
        received, order_status = conn.execute(
            "SELECT l.received_quantity,o.status FROM qr_sklad.purchase_order_lines l "
            "JOIN qr_sklad.purchase_orders o ON o.id=l.order_id WHERE l.id=%s",
            (order_line,),
        ).fetchone()
        receipt_count = conn.execute(
            "SELECT count(*) FROM qr_sklad.purchase_receipts WHERE order_id=%s",
            (order,),
        ).fetchone()[0]
        receipt_line_count, linked_events = conn.execute(
            "SELECT count(*),count(stock_event_id) FROM qr_sklad.purchase_receipt_lines rl "
            "JOIN qr_sklad.purchase_receipts r ON r.id=rl.receipt_id WHERE r.order_id=%s",
            (order,),
        ).fetchone()
        balance = conn.execute(
            "SELECT quantity FROM qr_sklad.stock_balances WHERE product_id=%s AND location_id=%s",
            (product, location),
        ).fetchone()[0]
    assert received == Decimal("5.000000")
    assert order_status == "received"
    assert receipt_count == receipt_line_count == linked_events == 1
    assert balance == Decimal("5.000000")

def test_purchase_receipt_api_rolls_back_all_lines_and_allows_retry_after_validation_failure():
    actor, product, location, supplier, request, order, first_line = create_approved_order(
        requested="5", two_lines=True
    )
    with psycopg.connect(DSN) as conn:
        order_lines = conn.execute(
            "SELECT id FROM qr_sklad.purchase_order_lines WHERE order_id=%s ORDER BY line_no",
            (order,),
        ).fetchall()
    assert len(order_lines) == 2
    first_line, second_line = [row[0] for row in order_lines]
    receipt_code = f"GRN-ROLLBACK-{uuid.uuid4()}"
    key = f"receipt-rollback-{uuid.uuid4()}"
    app = procurement_api(actor)
    invalid_payload = {
        "receipt_code": receipt_code,
        "source_reference": "Two-line delivery",
        "lines": [
            {"order_line_id": str(first_line), "quantity_received": "5",
             "quantity_accepted": "5", "location_id": str(location)},
            {"order_line_id": str(uuid.uuid4()), "quantity_received": "5",
             "quantity_accepted": "5", "location_id": str(location)},
        ],
    }

    failed_status, failed = post_receipt_api(app, order, key, invalid_payload)
    assert failed_status.startswith("422")
    assert failed["error"] == "validation_error"

    with psycopg.connect(DSN) as conn:
        assert conn.execute(
            "SELECT count(*) FROM qr_sklad.purchase_receipts WHERE receipt_code=%s",
            (receipt_code,),
        ).fetchone()[0] == 0
        assert conn.execute(
            "SELECT count(*) FROM qr_sklad.stock_balances WHERE product_id=%s AND location_id=%s",
            (product, location),
        ).fetchone()[0] == 0
        assert conn.execute(
            "SELECT count(*) FROM qr_sklad.purchase_receipt_lines rl "
            "JOIN qr_sklad.purchase_receipts r ON r.id=rl.receipt_id WHERE r.receipt_code=%s",
            (receipt_code,),
        ).fetchone()[0] == 0

    corrected_payload = {
        "receipt_code": receipt_code,
        "source_reference": "Two-line delivery",
        "lines": [
            {"order_line_id": str(first_line), "quantity_received": "5",
             "quantity_accepted": "5", "location_id": str(location)},
            {"order_line_id": str(second_line), "quantity_received": "5",
             "quantity_accepted": "5", "location_id": str(location)},
        ],
    }
    retry_status, retry = post_receipt_api(app, order, key, corrected_payload)
    assert retry_status.startswith("200")
    assert retry["replayed"] is False
    assert len(retry["result"]["receipt_line_ids"]) == 2
    assert len(retry["result"]["stock_event_ids"]) == 2

    with psycopg.connect(DSN) as conn:
        received, status = conn.execute(
            "SELECT sum(l.received_quantity),o.status FROM qr_sklad.purchase_order_lines l "
            "JOIN qr_sklad.purchase_orders o ON o.id=l.order_id WHERE o.id=%s GROUP BY o.status",
            (order,),
        ).fetchone()
        balance = conn.execute(
            "SELECT quantity FROM qr_sklad.stock_balances WHERE product_id=%s AND location_id=%s",
            (product, location),
        ).fetchone()[0]
        event_rows = conn.execute(
            "SELECT payload->>'product_id',payload->>'location_id',payload->>'quantity' "
            "FROM qr_sklad.stock_events WHERE id=ANY(%s) ORDER BY payload->>'quantity'",
            (retry["result"]["stock_event_ids"],),
        ).fetchall()
    assert status == "received"
    assert received == Decimal("10.000000")
    assert balance == Decimal("10.000000")
    assert len(event_rows) == 2
    assert all(row[0] == str(product) and row[1] == str(location) and row[2] == "5" for row in event_rows)
