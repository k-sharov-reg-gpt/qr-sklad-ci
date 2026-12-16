import os
import uuid
from decimal import Decimal

import psycopg
import pytest

from qr_sklad_runtime.reconciliation import run_location_reconciliation

DSN = os.environ.get("QR_SKLAD_TEST_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="QR_SKLAD_TEST_DSN is not configured")


def test_location_tree_reconciliation_distinguishes_stale_and_never_counted():
    user_id, product_id, root_id, child_id, other_id, counted_balance, uncounted_balance = [
        uuid.uuid4() for _ in range(7)
    ]
    session_id, event_id = uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES (%s,%s,%s)",
            (user_id, f"reconcile-{user_id}", "Reconciliation test"),
        )
        conn.execute(
            "INSERT INTO qr_sklad.products(id,name,base_unit,quantity_precision) VALUES (%s,%s,'pcs',0)",
            (product_id, f"Reconciliation product {product_id}"),
        )
        conn.execute(
            """INSERT INTO qr_sklad.locations(id,location_type,address)
               VALUES (%s,'warehouse',%s),(%s,'bin',%s),(%s,'warehouse',%s)""",
            (root_id, f"ROOT-{root_id}", child_id, f"CHILD-{child_id}",
             other_id, f"OTHER-{other_id}"),
        )
        conn.execute(
            "UPDATE qr_sklad.locations SET parent_location_id=%s WHERE id=%s",
            (root_id, child_id),
        )
        conn.execute(
            """INSERT INTO qr_sklad.stock_balances
               (id,product_id,location_id,quantity)
               VALUES (%s,%s,%s,10),(%s,%s,%s,4)""",
            (counted_balance, product_id, child_id,
             uncounted_balance, product_id, other_id),
        )
        conn.execute(
            """INSERT INTO qr_sklad.inventory_sessions
               (id,status,started_by,started_at,completed_at,location_id)
               VALUES (%s,'posted',%s,now(),now(),%s)""",
            (session_id, user_id, child_id),
        )
        conn.execute(
            """INSERT INTO qr_sklad.inventory_lines
               (session_id,line_no,stock_balance_id,system_quantity,counted_quantity,
                counted_by,counted_at)
               VALUES (%s,1,%s,10,9,%s,now())""",
            (session_id, counted_balance, user_id),
        )
        conn.execute(
            """INSERT INTO qr_sklad.stock_events(id,event_type,actor_user_id,recorded_at,payload)
               VALUES (%s,'correction',%s,now(),%s::jsonb)""",
            (event_id, user_id, '{"inventory_session_id":"' + str(session_id) + '"}'),
        )
        conn.execute(
            "UPDATE qr_sklad.stock_balances SET updated_at=now()+interval '1 second' WHERE id=%s",
            (counted_balance,),
        )

    report = run_location_reconciliation(
        lambda **kwargs: psycopg.connect(DSN, **kwargs), location_id=root_id, sample_limit=20
    )
    assert report["mode"] == "read_only_location_tree"
    assert report["returned"] == 1
    item = report["items"][0]
    assert item["balance_id"] == str(counted_balance)
    assert item["book_quantity"] == "10.000000"
    assert item["last_counted_quantity"] == "9.000000"
    assert item["count_state"] == "stale_count"
    assert item["net_book_change_since_count"] == "1.000000"
    assert report["sample_count_coverage"] == {
        "never_counted": 0, "stale_count": 1, "current_at_last_count": 0
    }

    truncated = run_location_reconciliation(
        lambda **kwargs: psycopg.connect(DSN, **kwargs), sample_limit=1
    )
    assert truncated["returned"] == 1
    assert truncated["has_more"] is True

    all_roots = run_location_reconciliation(
        lambda **kwargs: psycopg.connect(DSN, **kwargs), sample_limit=500
    )
    assert all_roots["scope_location_id"] is None
    assert all_roots["returned"] >= 2
    all_root_location_ids = {item["location_id"] for item in all_roots["items"]}
    assert {str(child_id), str(other_id)}.issubset(all_root_location_ids)
    assert all_roots["sample_count_coverage"]["never_counted"] >= 1
    assert all_roots["sample_count_coverage"]["stale_count"] >= 1

    with psycopg.connect(DSN) as conn:
        assert conn.execute(
            "SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s", (counted_balance,)
        ).fetchone()[0] == Decimal("10")


def test_location_reconciliation_validates_limit_and_location_uuid():
    with pytest.raises(ValueError, match="sample_limit"):
        run_location_reconciliation(lambda **kwargs: None, sample_limit=0)
    with pytest.raises(ValueError, match="location_id"):
        run_location_reconciliation(lambda **kwargs: None, location_id="not-a-uuid")
