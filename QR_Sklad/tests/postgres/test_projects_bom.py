from __future__ import annotations

import json
import os
import uuid
from datetime import date
from decimal import Decimal
from concurrent.futures import ThreadPoolExecutor

from qr_sklad_runtime.commands import reserve_stock, fulfil_reservation, receive_stock_operation
from qr_sklad_runtime.planning import calculate_project_demand

import psycopg
import pytest

DSN = os.environ.get("QR_SKLAD_TEST_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="QR_SKLAD_TEST_DSN is not configured")


def _seed():
    actor, product = uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute("INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES(%s,%s,'Project/BOM test')",
                     (actor, f"project-bom-{actor}"))
        conn.execute("INSERT INTO qr_sklad.products(id,name,base_unit,quantity_precision) VALUES(%s,%s,'pcs',2)",
                     (product, f"Project BOM product {product}"))
    return actor, product


def test_project_plan_and_bom_versions_require_review_and_preserve_approved_history():
    actor, product = _seed()
    with psycopg.connect(DSN) as conn:
        project = conn.execute("SELECT qr_sklad.create_project(%s,%s,%s,%s)",
                               (f"PRJ-{uuid.uuid4()}", "Versioned project", "CI test", actor)).fetchone()[0]
        plan_v1 = conn.execute("SELECT qr_sklad.create_project_plan_version(%s,%s,%s,%s)",
                               (project, "Plan v1", "Initial plan", actor)).fetchone()[0]
        conn.execute("SELECT qr_sklad.add_project_plan_item(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                     (plan_v1, 1, "design", "Design", "", 1, date(2026,1,1), date(2026,1,10), actor))
        conn.execute("SELECT qr_sklad.submit_project_plan(%s,%s)", (plan_v1, actor))
        conn.execute("SELECT qr_sklad.review_project_plan(%s,%s,%s,%s)", (plan_v1, True, "Technically checked", actor))
        conn.execute("SELECT qr_sklad.approve_project_plan(%s,%s)", (plan_v1, actor))
        bom_v1 = conn.execute("SELECT qr_sklad.create_bom_version(%s,%s,%s,%s)",
                              (project, plan_v1, "BOM v1", actor)).fetchone()[0]
        conn.execute("SELECT qr_sklad.add_bom_line(%s,%s,%s,%s,%s,%s,%s)",
                     (bom_v1, 1, product, "design", Decimal("2.50"), "Initial quantity", actor))
        conn.execute("SELECT qr_sklad.submit_bom_version(%s,%s)", (bom_v1, actor))
        conn.execute("SELECT qr_sklad.review_bom_version(%s,%s,%s,%s)", (bom_v1, True, "BOM checked", actor))
        conn.execute("SELECT qr_sklad.approve_bom_version(%s,%s)", (bom_v1, actor))

    with pytest.raises(psycopg.errors.ObjectNotInPrerequisiteState):
        with psycopg.connect(DSN) as conn:
            conn.execute("UPDATE qr_sklad.project_plan_items SET title='Tampered' WHERE plan_version_id=%s", (plan_v1,))
    with pytest.raises(psycopg.errors.ObjectNotInPrerequisiteState):
        with psycopg.connect(DSN) as conn:
            conn.execute("UPDATE qr_sklad.bom_lines SET required_quantity=3 WHERE bom_version_id=%s", (bom_v1,))

    with psycopg.connect(DSN) as conn:
        plan_v2 = conn.execute("SELECT qr_sklad.create_project_plan_version(%s,%s,%s,%s)",
                               (project, "Plan v2", "Revised plan", actor)).fetchone()[0]
        source = conn.execute("SELECT source_version_id FROM qr_sklad.project_plan_versions WHERE id=%s",
                              (plan_v2,)).fetchone()[0]
        assert source == plan_v1
        conn.execute("SELECT qr_sklad.add_project_plan_item(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                     (plan_v2, 1, "design", "Design revision", "", 1, date(2026,1,2), date(2026,1,12), actor))
        conn.execute("SELECT qr_sklad.submit_project_plan(%s,%s)", (plan_v2, actor))
        conn.execute("SELECT qr_sklad.review_project_plan(%s,%s,%s,%s)", (plan_v2, True, "Reviewed", actor))
        conn.execute("SELECT qr_sklad.approve_project_plan(%s,%s)", (plan_v2, actor))
        statuses = conn.execute("SELECT version_no,status FROM qr_sklad.project_plan_versions WHERE project_id=%s ORDER BY version_no",
                                (project,)).fetchall()
        bom_status = conn.execute("SELECT status FROM qr_sklad.bom_versions WHERE id=%s", (bom_v1,)).fetchone()[0]
        assert statuses == [(1, "superseded"), (2, "approved")]
        assert bom_status == "approved"
        audit_count = conn.execute(
            "SELECT count(*) FROM qr_sklad.audit_log WHERE entity_id IN (%s,%s,%s)",
            (project, plan_v1, bom_v1)).fetchone()[0]
        assert audit_count >= 8


def test_bom_cannot_be_created_from_unapproved_plan():
    actor, _ = _seed()
    with psycopg.connect(DSN) as conn:
        project = conn.execute("SELECT qr_sklad.create_project(%s,%s,%s,%s)",
                               (f"PRJ-{uuid.uuid4()}", "Unapproved plan project", "", actor)).fetchone()[0]
        plan = conn.execute("SELECT qr_sklad.create_project_plan_version(%s,%s,%s,%s)",
                            (project, "Draft plan", "", actor)).fetchone()[0]
    with pytest.raises(psycopg.errors.RaiseException, match="approved plan"):
        with psycopg.connect(DSN) as conn:
            conn.execute("SELECT qr_sklad.create_bom_version(%s,%s,%s,%s)",
                         (project, plan, "Invalid BOM", actor))


def test_project_plan_rejection_requires_reason_and_cannot_be_approved():
    actor, _ = _seed()
    with psycopg.connect(DSN) as conn:
        project = conn.execute("SELECT qr_sklad.create_project(%s,%s,%s,%s)",
                               (f"PRJ-{uuid.uuid4()}", "Rejected plan project", "", actor)).fetchone()[0]
        plan = conn.execute("SELECT qr_sklad.create_project_plan_version(%s,%s,%s,%s)",
                            (project, "Plan", "", actor)).fetchone()[0]
        conn.execute("SELECT qr_sklad.add_project_plan_item(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                     (plan, 1, "stage_a", "Stage A", "", 1, None, None, actor))
        conn.execute("SELECT qr_sklad.submit_project_plan(%s,%s)", (plan, actor))
    with pytest.raises(psycopg.errors.InvalidParameterValue, match="rejection reason"):
        with psycopg.connect(DSN) as conn:
            conn.execute("SELECT qr_sklad.review_project_plan(%s,%s,%s,%s)", (plan, False, "", actor))
    with psycopg.connect(DSN) as conn:
        conn.execute("SELECT qr_sklad.review_project_plan(%s,%s,%s,%s)", (plan, False, "Missing estimate", actor))
    with pytest.raises(psycopg.errors.RaiseException, match="technically approved"):
        with psycopg.connect(DSN) as conn:
            conn.execute("SELECT qr_sklad.approve_project_plan(%s,%s)", (plan, actor))


def test_supplier_procurement_partial_receipts_and_claims_are_audited():
    actor, product = uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute("INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES(%s,%s,'Procurement test')",
                     (actor, f"procurement-{actor}"))
        conn.execute("INSERT INTO qr_sklad.products(id,name,base_unit,quantity_precision) VALUES(%s,%s,'pcs',2)",
                     (product, f"Procurement product {product}"))
        supplier = conn.execute("SELECT qr_sklad.create_supplier(%s,%s,%s,%s)",
                                (f"SUP-{uuid.uuid4()}", "CI Supplier", "No commercial terms", actor)).fetchone()[0]
        request = conn.execute("SELECT qr_sklad.create_purchase_request(%s,%s,%s,%s,%s)",
                               (f"REQ-{uuid.uuid4()}", "CI purchase request", None, "", actor)).fetchone()[0]
        conn.execute("SELECT qr_sklad.add_purchase_request_line(%s,%s,%s,%s,%s,%s)",
                     (request, 1, product, Decimal("10.00"), "", actor))
        conn.execute("SELECT qr_sklad.submit_purchase_request(%s,%s)", (request, actor))
        conn.execute("SELECT qr_sklad.review_purchase_request(%s,%s,%s,%s)",
                     (request, True, "Approved for test", actor))
        order = conn.execute("SELECT qr_sklad.create_purchase_order(%s,%s,%s,%s)",
                             (f"PO-{uuid.uuid4()}", request, supplier, actor)).fetchone()[0]
        conn.execute("SELECT qr_sklad.approve_purchase_order(%s,%s)", (order, actor))
        order_line = conn.execute("SELECT id FROM qr_sklad.purchase_order_lines WHERE order_id=%s", (order,)).fetchone()[0]
        receipt1 = conn.execute("SELECT qr_sklad.create_purchase_receipt(%s,%s,%s,%s)",
                                (f"RCV-{uuid.uuid4()}", order, "supplier note 1", actor)).fetchone()[0]
        event1 = uuid.uuid4()
        conn.execute("INSERT INTO qr_sklad.stock_events(id,event_type,actor_user_id,payload) VALUES(%s,'receipt',%s,%s::jsonb)",
                     (event1, actor, json.dumps({"product_id":str(product),"quantity":"4.00"})))
        conn.execute("SELECT qr_sklad.record_purchase_receipt_line(%s,%s,%s,%s,%s,%s,%s)",
                     (receipt1, order_line, Decimal("4.00"), Decimal("4.00"), event1, "", actor))
        receipt2 = conn.execute("SELECT qr_sklad.create_purchase_receipt(%s,%s,%s,%s)",
                                (f"RCV-{uuid.uuid4()}", order, "supplier note 2", actor)).fetchone()[0]
        event2 = uuid.uuid4()
        conn.execute("INSERT INTO qr_sklad.stock_events(id,event_type,actor_user_id,payload) VALUES(%s,'receipt',%s,%s::jsonb)",
                     (event2, actor, json.dumps({"product_id":str(product),"quantity":"5.00"})))
        conn.execute("SELECT qr_sklad.record_purchase_receipt_line(%s,%s,%s,%s,%s,%s,%s)",
                     (receipt2, order_line, Decimal("6.00"), Decimal("5.00"), event2, "One unit missing", actor))
        status, received = conn.execute(
            "SELECT o.status,l.received_quantity FROM qr_sklad.purchase_orders o JOIN qr_sklad.purchase_order_lines l ON l.order_id=o.id WHERE o.id=%s",
            (order,)).fetchone()
        claim = conn.execute("SELECT status,reason FROM qr_sklad.purchase_claims c JOIN qr_sklad.purchase_receipt_lines l ON l.id=c.receipt_line_id WHERE l.receipt_id=%s",
                             (receipt2,)).fetchone()
        assert (status, received) == ("received", Decimal("10.00"))
        assert claim == ("open", "One unit missing")
        assert conn.execute("SELECT count(*) FROM qr_sklad.audit_log WHERE entity_id IN (%s,%s,%s)",
                            (supplier, request, order)).fetchone()[0] >= 5


def test_project_demand_aggregates_same_product_and_separates_project_reserve():
    actor, product, location = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute("INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES(%s,%s,'Demand test')",
                     (actor, f"demand-{actor}"))
        conn.execute("INSERT INTO qr_sklad.products(id,name,base_unit,quantity_precision) VALUES(%s,%s,'pcs',0)",
                     (product, f"Demand product {product}"))
        conn.execute("INSERT INTO qr_sklad.locations(id,location_type,address,qr_id) VALUES(%s,'bin',%s,%s)",
                     (location, f"DEMAND-{location}", uuid.uuid4()))
        project = conn.execute("SELECT qr_sklad.create_project(%s,%s,%s,%s)",
                               (f"DEM-{uuid.uuid4()}", "Demand project", "", actor)).fetchone()[0]
        foreign_project = conn.execute("SELECT qr_sklad.create_project(%s,%s,%s,%s)",
                                        (f"DEM-{uuid.uuid4()}", "Foreign reservation project", "", actor)).fetchone()[0]
        plan = conn.execute("SELECT qr_sklad.create_project_plan_version(%s,%s,%s,%s)",
                            (project, "Demand plan", "", actor)).fetchone()[0]
        conn.execute("SELECT qr_sklad.add_project_plan_item(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                     (plan, 1, "design", "Design", "", 1, date(2026,1,1), date(2026,1,10), actor))
        conn.execute("SELECT qr_sklad.add_project_plan_item(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                     (plan, 2, "assembly", "Assembly", "", 2, date(2026,1,11), date(2026,1,20), actor))
        conn.execute("SELECT qr_sklad.submit_project_plan(%s,%s)", (plan, actor))
        conn.execute("SELECT qr_sklad.review_project_plan(%s,%s,%s,%s)", (plan, True, "Reviewed", actor))
        conn.execute("SELECT qr_sklad.approve_project_plan(%s,%s)", (plan, actor))
        bom = conn.execute("SELECT qr_sklad.create_bom_version(%s,%s,%s,%s)",
                           (project, plan, "Demand BOM", actor)).fetchone()[0]
        conn.execute("SELECT qr_sklad.add_bom_line(%s,%s,%s,%s,%s,%s,%s)",
                     (bom, 1, product, "design", Decimal("6"), "", actor))
        conn.execute("SELECT qr_sklad.add_bom_line(%s,%s,%s,%s,%s,%s,%s)",
                     (bom, 2, product, "assembly", Decimal("6"), "", actor))
        conn.execute("SELECT qr_sklad.submit_bom_version(%s,%s)", (bom, actor))
        conn.execute("SELECT qr_sklad.review_bom_version(%s,%s,%s,%s)", (bom, True, "Reviewed", actor))
        conn.execute("SELECT qr_sklad.approve_bom_version(%s,%s)", (bom, actor))
        balance = conn.execute(
            """INSERT INTO qr_sklad.stock_balances(product_id,location_id,quality_status,quantity)
               VALUES(%s,%s,'good',7) RETURNING id""", (product, location)).fetchone()[0]

    def connect_factory(**kwargs):
        return psycopg.connect(DSN, **kwargs)
    reserve_stock(connect_factory, scope=f"user:{actor}", idempotency_key=f"demand-reserve-{uuid.uuid4()}",
                  stock_balance_id=balance, quantity=Decimal("2"), actor_user_id=actor,
                  purpose_type="project", purpose_ref=str(project))
    foreign_reservation = reserve_stock(
        connect_factory, scope=f"user:{actor}", idempotency_key=f"foreign-demand-reserve-{uuid.uuid4()}",
        stock_balance_id=balance, quantity=Decimal("2"), actor_user_id=actor,
        purpose_type="project", purpose_ref=str(foreign_project))
    fulfil_reservation(
        connect_factory, scope=f"user:{actor}", idempotency_key=f"foreign-demand-fulfil-{uuid.uuid4()}",
        reservation_id=uuid.UUID(foreign_reservation.response["reservation_id"]),
        line_id=uuid.UUID(foreign_reservation.response["reservation_line_id"]),
        quantity=Decimal("1"), actor_user_id=actor)
    with psycopg.connect(DSN) as conn:
        conn.execute("SELECT qr_sklad.create_stock_hold(%s,%s,%s,%s,%s,%s)",
                     (balance, Decimal("2"), "inventory", "DEMAND-COUNT", "Two units under count review", actor))
        box = conn.execute("SELECT qr_sklad.assign_project_stock_box(%s,%s,%s,%s)",
                           (project,location,"Project storage box",actor)).fetchone()[0]
    report = calculate_project_demand(connect_factory, project)
    item = report["items"][0]
    assert report["mode"] == "read_only_project_demand"
    assert report["stock_mutated"] is False and report["reservations_mutated"] is False
    assert item["required_quantity"] == "12.000000"
    assert item["physical_good_quantity"] == "6.000000"
    assert item["reserved_quantity"] == "3.000000"
    assert item["project_reserved_quantity"] == "2.000000"
    assert item["other_project_reserved_quantity"] == "1.000000"
    assert len(item["other_project_reservations"]) == 1
    assert item["other_project_reservations"][0]["project_id"] == str(foreign_project)
    assert item["other_project_reservations"][0]["project_name"] == "Foreign reservation project"
    assert item["other_project_reservations"][0]["quantity"] == "1.000000"
    assert item["held_quantity"] == "2.000000"
    assert item["unreserved_good_quantity"] == "1.000000"
    assert item["unassigned_free_quantity"] == "0.000000"
    assert item["project_box_unreserved_quantity"] == "1.000000"
    assert item["project_box_sources"][0]["project_id"] == str(project)
    assert item["shortage_before_expected_receipts"] == "9.000000"
    assert item["uncovered_after_expected_receipts"] == "9.000000"
    assert len(item["requirements"]) == 2
    with psycopg.connect(DSN) as conn:
        conn.execute("SELECT qr_sklad.release_project_stock_box(%s,%s,%s)",
                     (box,"Project box released after demand review",actor))
    released_report = calculate_project_demand(connect_factory, project)
    released_item = released_report["items"][0]
    assert released_item["unassigned_free_quantity"] == "1.000000"
    assert released_item["project_box_unreserved_quantity"] == "0.000000"


def test_concurrent_partial_receipts_cannot_exceed_purchase_order_quantity():
    actor, product = uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute("INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES(%s,%s,'Concurrent buyer')",
                     (actor, f"concurrent-buy-{actor}"))
        conn.execute("INSERT INTO qr_sklad.products(id,name,base_unit,quantity_precision) VALUES(%s,%s,'pcs',0)",
                     (product, f"Concurrent product {product}"))
        supplier = conn.execute("SELECT qr_sklad.create_supplier(%s,%s,%s,%s)",
                                (f"SUP-{uuid.uuid4()}", "Concurrent supplier", "", actor)).fetchone()[0]
        request = conn.execute("SELECT qr_sklad.create_purchase_request(%s,%s,%s,%s,%s)",
                               (f"REQ-{uuid.uuid4()}", "Concurrent request", None, "", actor)).fetchone()[0]
        conn.execute("SELECT qr_sklad.add_purchase_request_line(%s,%s,%s,%s,%s,%s)",
                     (request, 1, product, Decimal("10"), "", actor))
        conn.execute("SELECT qr_sklad.submit_purchase_request(%s,%s)", (request, actor))
        conn.execute("SELECT qr_sklad.review_purchase_request(%s,%s,%s,%s)",
                     (request, True, "Approved", actor))
        order = conn.execute("SELECT qr_sklad.create_purchase_order(%s,%s,%s,%s)",
                             (f"PO-{uuid.uuid4()}", request, supplier, actor)).fetchone()[0]
        conn.execute("SELECT qr_sklad.approve_purchase_order(%s,%s)", (order, actor))
        order_line = conn.execute("SELECT id FROM qr_sklad.purchase_order_lines WHERE order_id=%s",
                                  (order,)).fetchone()[0]
        receipts = [
            conn.execute("SELECT qr_sklad.create_purchase_receipt(%s,%s,%s,%s)",
                         (f"RCV-{uuid.uuid4()}", order, f"concurrent note {i}", actor)).fetchone()[0]
            for i in range(2)
        ]
        events = []
        for _ in range(2):
            event = uuid.uuid4()
            conn.execute("INSERT INTO qr_sklad.stock_events(id,event_type,actor_user_id,payload) VALUES(%s,'receipt',%s,%s::jsonb)",
                         (event, actor, json.dumps({"product_id":str(product),"quantity":"6"})))
            events.append(event)

    def record(receipt, event):
        try:
            with psycopg.connect(DSN) as conn:
                line = conn.execute(
                    "SELECT qr_sklad.record_purchase_receipt_line(%s,%s,%s,%s,%s,%s,%s)",
                    (receipt, order_line, Decimal("6"), Decimal("6"), event, "", actor),
                ).fetchone()[0]
            return ("accepted", line)
        except psycopg.errors.InvalidParameterValue:
            return ("rejected", None)

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda pair: record(*pair), zip(receipts, events)))
    assert sorted(result[0] for result in outcomes) == ["accepted", "rejected"]
    with psycopg.connect(DSN) as conn:
        received, order_status, receipt_lines = conn.execute(
            """SELECT l.received_quantity,o.status,
                      (SELECT count(*) FROM qr_sklad.purchase_receipt_lines rl
                       WHERE rl.order_line_id=l.id)
               FROM qr_sklad.purchase_order_lines l
               JOIN qr_sklad.purchase_orders o ON o.id=l.order_id
               WHERE l.id=%s""", (order_line,)).fetchone()
    assert received == Decimal("6.000000")
    assert order_status == "partially_received"
    assert receipt_lines == 1


def test_over_receipt_rolls_back_stock_movement_and_receipt_record_together():
    actor, product, location = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute("INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES(%s,%s,'Atomic receipt')",
                     (actor, f"atomic-receipt-{actor}"))
        conn.execute("INSERT INTO qr_sklad.products(id,name,base_unit,quantity_precision) VALUES(%s,%s,'pcs',0)",
                     (product, f"Atomic product {product}"))
        conn.execute("INSERT INTO qr_sklad.locations(id,location_type,address,qr_id) VALUES(%s,'bin',%s,%s)",
                     (location, f"ATOMIC-{location}", uuid.uuid4()))
        supplier = conn.execute("SELECT qr_sklad.create_supplier(%s,%s,%s,%s)",
                                (f"SUP-{uuid.uuid4()}", "Atomic supplier", "", actor)).fetchone()[0]
        request = conn.execute("SELECT qr_sklad.create_purchase_request(%s,%s,%s,%s,%s)",
                               (f"REQ-{uuid.uuid4()}", "Atomic request", None, "", actor)).fetchone()[0]
        conn.execute("SELECT qr_sklad.add_purchase_request_line(%s,%s,%s,%s,%s,%s)",
                     (request, 1, product, Decimal("2"), "", actor))
        conn.execute("SELECT qr_sklad.submit_purchase_request(%s,%s)", (request, actor))
        conn.execute("SELECT qr_sklad.review_purchase_request(%s,%s,%s,%s)",
                     (request, True, "Approved", actor))
        order = conn.execute("SELECT qr_sklad.create_purchase_order(%s,%s,%s,%s)",
                             (f"PO-{uuid.uuid4()}", request, supplier, actor)).fetchone()[0]
        conn.execute("SELECT qr_sklad.approve_purchase_order(%s,%s)", (order, actor))
        order_line = conn.execute("SELECT id FROM qr_sklad.purchase_order_lines WHERE order_id=%s",
                                  (order,)).fetchone()[0]
        receipt = conn.execute("SELECT qr_sklad.create_purchase_receipt(%s,%s,%s,%s)",
                               (f"RCV-{uuid.uuid4()}", order, "over-receipt attempt", actor)).fetchone()[0]
    with pytest.raises(psycopg.errors.InvalidParameterValue):
        with psycopg.connect(DSN) as conn:
            _, event_id = receive_stock_operation(
                conn,
                payload={"product_id":str(product),"location_id":str(location),
                         "quantity":"3","quality_status":"good","section_code":""},
                actor_user_id=actor,
            )
            conn.execute(
                "SELECT qr_sklad.record_purchase_receipt_line(%s,%s,%s,%s,%s,%s,%s)",
                (receipt, order_line, Decimal("3"), Decimal("3"), event_id, "", actor),
            )
    with psycopg.connect(DSN) as conn:
        balance_count = conn.execute(
            "SELECT count(*) FROM qr_sklad.stock_balances WHERE product_id=%s AND location_id=%s",
            (product,location)).fetchone()[0]
        event_count = conn.execute(
            "SELECT count(*) FROM qr_sklad.stock_events WHERE payload->>'product_id'=%s",
            (str(product),)).fetchone()[0]
        received, order_status, receipt_line_count = conn.execute(
            """SELECT l.received_quantity,o.status,
                      (SELECT count(*) FROM qr_sklad.purchase_receipt_lines rl WHERE rl.receipt_id=%s)
               FROM qr_sklad.purchase_order_lines l JOIN qr_sklad.purchase_orders o ON o.id=l.order_id
               WHERE l.id=%s""",(receipt,order_line)).fetchone()
    assert balance_count == 0 and event_count == 0
    assert received == Decimal("0.000000") and order_status == "approved" and receipt_line_count == 0


def test_project_reserve_borrowing_creates_three_working_day_replenishment_and_can_be_fulfilled():
    actor, product, location = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute("INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES(%s,%s,'Reserve borrower')",
                     (actor, f"reserve-borrower-{actor}"))
        conn.execute("INSERT INTO qr_sklad.products(id,name,base_unit,quantity_precision) VALUES(%s,%s,'pcs',0)",
                     (product, f"Borrow product {product}"))
        conn.execute("INSERT INTO qr_sklad.locations(id,location_type,address,qr_id) VALUES(%s,'bin',%s,%s)",
                     (location, f"BORROW-{location}", uuid.uuid4()))
        balance = conn.execute(
            """INSERT INTO qr_sklad.stock_balances(product_id,location_id,quality_status,quantity)
               VALUES(%s,%s,'good',10) RETURNING id""",(product,location)).fetchone()[0]
        lender = conn.execute("SELECT qr_sklad.create_project(%s,%s,%s,%s)",
                              (f"LEND-{uuid.uuid4()}","Lender project","",actor)).fetchone()[0]
        borrower = conn.execute("SELECT qr_sklad.create_project(%s,%s,%s,%s)",
                                (f"BORR-{uuid.uuid4()}","Borrower project","",actor)).fetchone()[0]
    def connect_factory(**kwargs):
        return psycopg.connect(DSN, **kwargs)
    source_reservation = reserve_stock(
        connect_factory,scope=f"user:{actor}",idempotency_key=f"lender-reserve-{uuid.uuid4()}",
        stock_balance_id=balance,quantity=Decimal("5"),actor_user_id=actor,
        purpose_type="project",purpose_ref=str(lender))
    reservation_id=uuid.UUID(source_reservation.response["reservation_id"])
    reservation_line_id=uuid.UUID(source_reservation.response["reservation_line_id"])
    with psycopg.connect(DSN) as conn:
        conn.execute("SELECT qr_sklad.set_business_calendar_day(%s,%s,%s,%s)",
                     (date(2030,1,7),False,"Test-only configured holiday",actor))
        calendar_due=conn.execute("SELECT qr_sklad.add_business_days(%s,%s)",
                                  (date(2030,1,4),3)).fetchone()[0]
        obligation=conn.execute(
            "SELECT qr_sklad.create_project_reserve_borrowing(%s,%s,%s,%s,%s,%s)",
            (reservation_id,reservation_line_id,borrower,Decimal("3"),
             "Emergency use of lender reserve",actor)).fetchone()[0]
        due_date=conn.execute("SELECT due_date FROM qr_sklad.project_replenishment_obligations WHERE id=%s",
                              (obligation,)).fetchone()[0]
        balance_after_borrow=conn.execute(
            "SELECT quantity,reserved_quantity FROM qr_sklad.stock_balances WHERE id=%s",
            (balance,)).fetchone()
    assert calendar_due==date(2030,1,10)
    assert balance_after_borrow==(Decimal("7.000000"),Decimal("2.000000"))
    with psycopg.connect(DSN) as conn:
        expected_due=conn.execute("SELECT qr_sklad.add_business_days(current_date,3)").fetchone()[0]
        assert due_date==expected_due
        with pytest.raises(psycopg.errors.InvalidParameterValue,match="borrow quantity"):
            conn.execute("SELECT qr_sklad.create_project_reserve_borrowing(%s,%s,%s,%s,%s,%s)",
                         (reservation_id,reservation_line_id,borrower,Decimal("3"),"Overborrow",actor))
    replenishment_reservation=reserve_stock(
        connect_factory,scope=f"user:{actor}",idempotency_key=f"lender-replenish-{uuid.uuid4()}",
        stock_balance_id=balance,quantity=Decimal("3"),actor_user_id=actor,
        purpose_type="project",purpose_ref=str(lender))
    with psycopg.connect(DSN) as conn:
        fulfilment=conn.execute(
            "SELECT qr_sklad.record_project_replenishment_fulfilment(%s,%s,%s,%s,%s,%s,%s)",
            (obligation,balance,Decimal("3"),
             uuid.UUID(replenishment_reservation.response["reservation_id"]),
             uuid.UUID(replenishment_reservation.response["reservation_line_id"]),
             replenishment_reservation.event_id,actor)).fetchone()[0]
        status,fulfilled=conn.execute(
            "SELECT status,fulfilled_quantity FROM qr_sklad.project_replenishment_obligations WHERE id=%s",
            (obligation,)).fetchone()
        fulfilment_count=conn.execute(
            "SELECT count(*) FROM qr_sklad.project_replenishment_fulfilments WHERE obligation_id=%s",
            (obligation,)).fetchone()[0]
        final_balance=conn.execute(
            "SELECT quantity,reserved_quantity FROM qr_sklad.stock_balances WHERE id=%s",
            (balance,)).fetchone()
    assert status=="fulfilled" and fulfilled==Decimal("3.000000")
    assert fulfilment_count==1
    assert final_balance==(Decimal("7.000000"),Decimal("5.000000"))


def test_project_plan_and_bom_draft_lines_can_be_edited_and_deleted_with_audit():
    actor,product=_seed()
    with psycopg.connect(DSN) as conn:
        project=conn.execute("SELECT qr_sklad.create_project(%s,%s,%s,%s)",
            (f"EDIT-{uuid.uuid4()}","Editable project","Draft edit test",actor)).fetchone()[0]
        plan=conn.execute("SELECT qr_sklad.create_project_plan_version(%s,%s,%s,%s)",
            (project,"Plan draft","Before edit",actor)).fetchone()[0]
        item_keep=conn.execute("SELECT qr_sklad.add_project_plan_item(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (plan,1,"design","Design","Old description",1,date(2026,2,1),date(2026,2,5),actor)).fetchone()[0]
        item_remove=conn.execute("SELECT qr_sklad.add_project_plan_item(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (plan,2,"build","Build","Remove duplicate stage",2,None,None,actor)).fetchone()[0]
        conn.execute("SELECT qr_sklad.update_project_plan_item(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (item_keep,3,"architecture","Architecture","Revised description",4,
             date(2026,2,2),date(2026,2,8),actor))
        conn.execute("SELECT qr_sklad.delete_project_plan_item(%s,%s,%s)",
            (item_remove,"Duplicate stage removed from draft",actor))
        item=conn.execute("SELECT line_no,stage_key,title,description,sequence_no,planned_start,planned_finish "
                          "FROM qr_sklad.project_plan_items WHERE id=%s",(item_keep,)).fetchone()
        conn.execute("SELECT qr_sklad.submit_project_plan(%s,%s)",(plan,actor))
        conn.execute("SELECT qr_sklad.review_project_plan(%s,%s,%s,%s)",
                     (plan,True,"Revised plan checked",actor))
        conn.execute("SELECT qr_sklad.approve_project_plan(%s,%s)",(plan,actor))
        bom=conn.execute("SELECT qr_sklad.create_bom_version(%s,%s,%s,%s)",
                         (project,plan,"Editable BOM",actor)).fetchone()[0]
        line_keep=conn.execute("SELECT qr_sklad.add_bom_line(%s,%s,%s,%s,%s,%s,%s)",
            (bom,1,product,"architecture",Decimal("2.50"),"Original quantity",actor)).fetchone()[0]
        line_remove=conn.execute("SELECT qr_sklad.add_bom_line(%s,%s,%s,%s,%s,%s,%s)",
            (bom,2,product,"architecture",Decimal("1.00"),"Duplicate",actor)).fetchone()[0]
        conn.execute("SELECT qr_sklad.update_bom_line(%s,%s,%s,%s,%s,%s,%s)",
            (line_keep,3,product,"architecture",Decimal("3.75"),"Revised quantity",actor))
        conn.execute("SELECT qr_sklad.delete_bom_line(%s,%s,%s)",
            (line_remove,"Duplicate BOM row removed",actor))
        line=conn.execute("SELECT line_no,product_id,stage_key,required_quantity,notes "
                          "FROM qr_sklad.bom_lines WHERE id=%s",(line_keep,)).fetchone()
        conn.execute("SELECT qr_sklad.submit_bom_version(%s,%s)",(bom,actor))
    with psycopg.connect(DSN) as conn:
        with pytest.raises(psycopg.errors.RaiseException,match="BOM lines can only change while version is draft"):
            conn.execute("SELECT qr_sklad.update_bom_line(%s,%s,%s,%s,%s,%s,%s)",
                (line_keep,3,product,"architecture",Decimal("4.00"),"Too late",actor))
    with psycopg.connect(DSN) as conn:
        audit_actions=conn.execute(
            """SELECT action FROM qr_sklad.audit_log
               WHERE actor_user_id=%s AND entity_id IN (%s,%s,%s,%s)
               """,(actor,item_keep,item_remove,line_keep,line_remove)
        ).fetchall()
    assert item==(3,"architecture","Architecture","Revised description",4,
                  date(2026,2,2),date(2026,2,8))
    assert line==(3,product,"architecture",Decimal("3.750000"),"Revised quantity")
    assert {"project.plan_item_updated","project.plan_item_deleted",
        "project.bom_line_updated","project.bom_line_deleted"} <= {row[0] for row in audit_actions}
