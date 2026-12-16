"""Exact reconciliation tests for late-entered emergency paper records."""
import json
import os
import uuid
from datetime import datetime, timezone

import psycopg
import pytest

from qr_sklad_runtime.commands import receive_stock_operation

DSN = os.environ.get("QR_SKLAD_TEST_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="QR_SKLAD_TEST_DSN is not configured")


def seed_receipt_event():
    actor, product, location = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES(%s,%s,'Paper register test')",
            (actor, f"paper-{actor}"),
        )
        conn.execute(
            "INSERT INTO qr_sklad.products(id,name,base_unit,quantity_precision) VALUES(%s,%s,'pcs',0)",
            (product, f"Paper product {product}"),
        )
        conn.execute(
            "INSERT INTO qr_sklad.locations(id,location_type,address) VALUES(%s,'receiving',%s)",
            (location, f"PAPER-{location}"),
        )
        _, event = receive_stock_operation(
            conn,
            payload={"product_id": str(product), "location_id": str(location),
                     "quantity": "5", "quality_status": "good"},
            actor_user_id=actor,
        )
    return actor, product, location, event


def issue_form(conn, actor):
    return conn.execute(
        "SELECT qr_sklad.issue_emergency_paper_form(%s,%s,%s)",
        (actor, "System unavailable during physical receipt", actor),
    ).fetchone()[0]


def register_entry(conn, actor, product, location, event, lines):
    form = issue_form(conn, actor)
    return conn.execute(
        """SELECT qr_sklad.register_emergency_paper_entry(
             %s,%s,'receipt',%s,%s,NULL,%s,%s,%s,%s,%s::jsonb,%s
           )""",
        (form, event, datetime.now(timezone.utc), actor,
         "Routine replenishment", "Supplier delivery note 42",
         datetime.now(timezone.utc), f"paper-{uuid.uuid4()}",
         json.dumps(lines), actor),
    ).fetchone()[0]


def test_paper_entry_accepts_exactly_matching_ledger_line():
    actor, product, location, event = seed_receipt_event()
    with psycopg.connect(DSN) as conn:
        entry = register_entry(conn, actor, product, location, event, [
            {"product_id": str(product), "quantity": "5", "to_location_id": str(location)},
        ])
        conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
        assert conn.execute(
            "SELECT count(*) FROM qr_sklad.emergency_paper_entry_lines WHERE entry_id=%s",
            (entry,),
        ).fetchone()[0] == 1


def test_paper_entry_rejects_reusing_one_movement_twice():
    actor, product, location, event = seed_receipt_event()
    with psycopg.connect(DSN) as conn:
        register_entry(conn, actor, product, location, event, [
            {"product_id": str(product), "quantity": "5", "to_location_id": str(location)},
            {"product_id": str(product), "quantity": "5", "to_location_id": str(location)},
        ])
        with pytest.raises(psycopg.errors.CheckViolation, match="exactly reconcile"):
            conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
