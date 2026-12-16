import os
import uuid
from decimal import Decimal
import psycopg
import pytest
DSN = os.environ.get("QR_SKLAD_TEST_DSN")

pytestmark = pytest.mark.skipif(not DSN, reason="QR_SKLAD_TEST_DSN is not configured")


def seed_transfer():
    user, product = uuid.uuid4(), uuid.uuid4()
    source_loc, transit_loc, dest_loc = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    source, transit, dest = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    transfer, line = uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute("INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES (%s,%s,'Transfer test')", (user, f"transfer-{user}"))
        conn.execute("INSERT INTO qr_sklad.products(id,name,base_unit) VALUES (%s,%s,'pcs')", (product, f"Transfer {product}"))
        for loc, typ in [(source_loc,"receiving"),(transit_loc,"transit"),(dest_loc,"bin")]:
            conn.execute("INSERT INTO qr_sklad.locations(id,location_type,address,qr_id,system_key) VALUES (%s,%s,%s,%s,%s)",
                         (loc,typ,f"LOC-{loc}",uuid.uuid4() if typ=="bin" else None,f"TRANSIT:{loc}" if typ=="transit" else None))
        for bal,loc,qty in [(source,source_loc,10),(transit,transit_loc,0),(dest,dest_loc,0)]:
            conn.execute("INSERT INTO qr_sklad.stock_balances(id,product_id,location_id,quantity) VALUES (%s,%s,%s,%s)",(bal,product,loc,qty))
        event=uuid.uuid4()
        conn.execute("INSERT INTO qr_sklad.stock_events(id,event_type,actor_user_id) VALUES (%s,'receipt',%s)",(event,user))
        conn.execute("INSERT INTO qr_sklad.transfers(id,source_location_id,destination_location_id,transit_location_id,created_by,created_event_id) VALUES (%s,%s,%s,%s,%s,%s)",(transfer,source_loc,dest_loc,transit_loc,user,event))
        conn.execute("INSERT INTO qr_sklad.transfer_lines(id,transfer_id,line_no,product_id,source_balance_id,transit_balance_id,destination_balance_id,planned_quantity) VALUES (%s,%s,1,%s,%s,%s,%s,6)",(line,transfer,product,source,transit,dest))
    return transfer,line,user,source,transit,dest


def test_transfer_partial_and_final_receipt():
    transfer,line,user,source,transit,dest=seed_transfer()
    with psycopg.connect(DSN) as conn:
        conn.execute("SELECT qr_sklad.dispatch_transfer(%s,%s)",(transfer,user))
    with psycopg.connect(DSN) as conn:
        assert conn.execute("SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s",(source,)).fetchone()[0]==Decimal("4")
        assert conn.execute("SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s",(transit,)).fetchone()[0]==Decimal("6")
        conn.execute("SELECT qr_sklad.receive_transfer_lines(%s,%s::jsonb,%s)",(transfer,f'[{{"line_id":"{line}","quantity":"2"}}]',user))
    with psycopg.connect(DSN) as conn:
        status=conn.execute("SELECT status FROM qr_sklad.transfers WHERE id=%s",(transfer,)).fetchone()[0]
        assert status=="partially_received"
        conn.execute("SELECT qr_sklad.receive_transfer_lines(%s,%s::jsonb,%s)",(transfer,f'[{{"line_id":"{line}","quantity":"4"}}]',user))
    with psycopg.connect(DSN) as conn:
        assert conn.execute("SELECT status FROM qr_sklad.transfers WHERE id=%s",(transfer,)).fetchone()[0]=="received"
        assert conn.execute("SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s",(transit,)).fetchone()[0]==0
        assert conn.execute("SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s",(dest,)).fetchone()[0]==6


def test_multiline_dispatch_is_all_or_nothing():
    transfer,line,user,source,transit,dest=seed_transfer()
    product2=uuid.uuid4(); bals=[uuid.uuid4() for _ in range(3)]; line2=uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute("INSERT INTO qr_sklad.products(id,name,base_unit) VALUES (%s,%s,'pcs')",(product2,f"Second {product2}"))
        locs=[conn.execute("SELECT location_id FROM qr_sklad.stock_balances WHERE id=%s",(bal,)).fetchone()[0] for bal in (source,transit,dest)]
        for bal,loc,qty in zip(bals,locs,[1,0,0]):
            conn.execute("INSERT INTO qr_sklad.stock_balances(id,product_id,location_id,quantity) VALUES (%s,%s,%s,%s)",(bal,product2,loc,qty))
        conn.execute("INSERT INTO qr_sklad.transfer_lines(id,transfer_id,line_no,product_id,source_balance_id,transit_balance_id,destination_balance_id,planned_quantity) VALUES (%s,%s,2,%s,%s,%s,%s,5)",(line2,transfer,product2,*bals))
        with pytest.raises(psycopg.errors.RaiseException):
            conn.execute("SELECT qr_sklad.dispatch_transfer(%s,%s)",(transfer,user))
    with psycopg.connect(DSN) as conn:
        assert conn.execute("SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s",(source,)).fetchone()[0]==10
        assert conn.execute("SELECT quantity FROM qr_sklad.stock_balances WHERE id=%s",(transit,)).fetchone()[0]==0
        assert conn.execute("SELECT status FROM qr_sklad.transfers WHERE id=%s",(transfer,)).fetchone()[0]=="draft"



def test_transfer_dispatch_cannot_consume_quantity_in_disputed_hold():
    transfer, line, user, source, transit, dest = seed_transfer()
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "SELECT qr_sklad.create_stock_hold(%s,%s,%s,%s,%s,%s)",
            (source, Decimal("5"), "damage", "TRANSFER-HOLD-GUARD",
             "Five units are disputed and unavailable for transfer", user),
        )
    with psycopg.connect(DSN) as conn:
        with pytest.raises(psycopg.errors.CheckViolation, match="reservations plus disputed holds"):
            conn.execute("SELECT qr_sklad.dispatch_transfer(%s,%s)", (transfer, user))
    with psycopg.connect(DSN) as conn:
        source_quantity, transit_quantity = conn.execute(
            "SELECT s.quantity,t.quantity FROM qr_sklad.stock_balances s "
            "CROSS JOIN qr_sklad.stock_balances t WHERE s.id=%s AND t.id=%s",
            (source, transit),
        ).fetchone()
        status = conn.execute(
            "SELECT status FROM qr_sklad.transfers WHERE id=%s", (transfer,)
        ).fetchone()[0]
        held = conn.execute(
            "SELECT coalesce(sum(quantity),0) FROM qr_sklad.stock_holds "
            "WHERE stock_balance_id=%s AND status IN ('active','rejected')",
            (source,),
        ).fetchone()[0]
    assert source_quantity == Decimal("10")
    assert transit_quantity == Decimal("0")
    assert status == "draft"
    assert held == Decimal("5.000000")

def test_transfer_rejects_receipt_above_dispatched():
    transfer,line,user,*_=seed_transfer()
    with psycopg.connect(DSN) as conn:
        conn.execute("SELECT qr_sklad.dispatch_transfer(%s,%s)",(transfer,user))
    with psycopg.connect(DSN) as conn:
        with pytest.raises(psycopg.errors.InvalidParameterValue):
            conn.execute("SELECT qr_sklad.receive_transfer_lines(%s,%s::jsonb,%s)",(transfer,f'[{{"line_id":"{line}","quantity":"7"}}]',user))
