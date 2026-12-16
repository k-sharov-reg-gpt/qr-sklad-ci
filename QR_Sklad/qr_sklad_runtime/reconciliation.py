"""Read-only warehouse/integration reconciliation checks."""
from __future__ import annotations

from typing import Any, Callable


def run_reconciliation(connect: Callable[..., Any], *, sample_limit: int = 50) -> dict[str, Any]:
    if not 1 <= sample_limit <= 500:
        raise ValueError("sample_limit must be between 1 and 500")
    with connect() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        reservation_rows = conn.execute(
            """SELECT b.id,b.reserved_quantity,COALESCE(sum(rl.remaining_quantity),0) AS line_total
               FROM qr_sklad.stock_balances b
               LEFT JOIN qr_sklad.reservation_lines rl ON rl.stock_balance_id=b.id
               GROUP BY b.id,b.reserved_quantity
               HAVING b.reserved_quantity<>COALESCE(sum(rl.remaining_quantity),0)
               ORDER BY b.id LIMIT %s""", (sample_limit,)).fetchall()
        custody_rows = conn.execute(
            """SELECT c.id,c.status,COALESCE(sum(
                    cl.quantity_handed_over-cl.quantity_returned-cl.quantity_damaged-cl.quantity_lost
                  ),0) AS outstanding
               FROM qr_sklad.custody_records c
               LEFT JOIN qr_sklad.custody_lines cl ON cl.custody_id=c.id
               GROUP BY c.id,c.status
               HAVING (c.status IN ('returned','closed') AND
                       COALESCE(sum(cl.quantity_handed_over-cl.quantity_returned-cl.quantity_damaged-cl.quantity_lost),0)>0)
                   OR (c.status IN ('active','partially_returned','overdue') AND
                       COALESCE(sum(cl.quantity_handed_over-cl.quantity_returned-cl.quantity_damaged-cl.quantity_lost),0)=0)
               ORDER BY c.id LIMIT %s""", (sample_limit,)).fetchall()
        overdue_rows = conn.execute(
            """SELECT c.id,c.status,c.expected_return_at FROM qr_sklad.custody_records c
               WHERE c.status IN ('active','partially_returned')
                 AND c.expected_return_at<=now()
                 AND EXISTS (SELECT 1 FROM qr_sklad.custody_lines cl WHERE cl.custody_id=c.id
                   AND cl.quantity_returned+cl.quantity_damaged+cl.quantity_lost<cl.quantity_handed_over)
               ORDER BY c.expected_return_at,c.id LIMIT %s""", (sample_limit,)).fetchall()
        inbox_leases = conn.execute(
            "SELECT id,provider,status,lease_until FROM qr_sklad.integration_inbox WHERE status='processing' AND lease_until<=now() ORDER BY lease_until,id LIMIT %s",
            (sample_limit,)).fetchall()
        outbox_leases = conn.execute(
            "SELECT id,provider,status,lease_until FROM qr_sklad.integration_outbox WHERE status='processing' AND lease_until<=now() ORDER BY lease_until,id LIMIT %s",
            (sample_limit,)).fetchall()
        dead_inbox = conn.execute(
            "SELECT id,provider,request_id FROM qr_sklad.integration_inbox WHERE status='dead_letter' ORDER BY received_at,id LIMIT %s",
            (sample_limit,)).fetchall()
        dead_outbox = conn.execute(
            "SELECT id,provider,message_type FROM qr_sklad.integration_outbox WHERE status='dead_letter' ORDER BY created_at,id LIMIT %s",
            (sample_limit,)).fetchall()
    return {
        "reservation_balance_mismatches": [
            {"balance_id":str(x[0]),"reserved_quantity":format(x[1],"f"),
             "reservation_lines_total":format(x[2],"f")} for x in reservation_rows],
        "custody_status_mismatches": [
            {"custody_id":str(x[0]),"status":x[1],"outstanding":format(x[2],"f")}
            for x in custody_rows],
        "unmarked_overdue_custody": [
            {"custody_id":str(x[0]),"status":x[1],"expected_return_at":x[2].isoformat()}
            for x in overdue_rows],
        "expired_inbox_leases": [
            {"id":str(x[0]),"provider":x[1],"status":x[2],"lease_until":x[3].isoformat()}
            for x in inbox_leases],
        "expired_outbox_leases": [
            {"id":str(x[0]),"provider":x[1],"status":x[2],"lease_until":x[3].isoformat()}
            for x in outbox_leases],
        "dead_letter_inbox": [
            {"id":str(x[0]),"provider":x[1],"request_id":x[2]} for x in dead_inbox],
        "dead_letter_outbox": [
            {"id":str(x[0]),"provider":x[1],"message_type":x[2]} for x in dead_outbox],
    }


def issue_count(report: dict[str, Any]) -> int:
    return sum(len(value) for value in report.values() if isinstance(value, list))


def main() -> None:
    import json
    import os
    import sys
    import psycopg
    dsn = os.environ.get("QR_SKLAD_DSN")
    if not dsn:
        sys.exit("QR_SKLAD_DSN is required")
    connect = lambda **kwargs: psycopg.connect(dsn, **kwargs)
    report = run_reconciliation(connect)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if issue_count(report):
        sys.exit(1)


if __name__ == "__main__":
    main()


def run_location_reconciliation(
    connect: Callable[..., Any], *, location_id: Any = None, sample_limit: int = 200
) -> dict[str, Any]:
    """Read-only, repeatable-read book/count comparison for a location tree.

    A posted inventory count is evidence only for the balances included in that
    session. A later balance update makes that count stale; the reported delta
    is net ledger movement since posting, never a claim about current physical
    stock. No balance, event, reservation or inventory record is changed.
    """
    import uuid

    if not 1 <= sample_limit <= 500:
        raise ValueError("sample_limit must be between 1 and 500")
    if location_id is not None:
        try:
            location_id = uuid.UUID(str(location_id))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("location_id must be a UUID") from exc

    with connect() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        rows = conn.execute(
            """WITH RECURSIVE location_scope AS (
                 SELECT id,parent_location_id,location_type,address,display_name
                 FROM qr_sklad.locations
                 WHERE (%s::uuid IS NULL AND parent_location_id IS NULL) OR id=%s
                 UNION
                 SELECT child.id,child.parent_location_id,child.location_type,
                        child.address,child.display_name
                 FROM qr_sklad.locations child
                 JOIN location_scope parent ON child.parent_location_id=parent.id
               ),
               latest_count AS (
                 SELECT DISTINCT ON (il.stock_balance_id)
                        il.stock_balance_id,il.counted_quantity,se.recorded_at AS posted_at,
                        s.id AS session_id
                 FROM qr_sklad.inventory_lines il
                 JOIN qr_sklad.inventory_sessions s
                   ON s.id=il.session_id AND s.status='posted'
                 JOIN qr_sklad.stock_events se
                   ON se.event_type='correction'
                  AND se.payload->>'inventory_session_id'=s.id::text
                 WHERE il.counted_quantity IS NOT NULL
                 ORDER BY il.stock_balance_id,se.recorded_at DESC,se.id DESC
               )
               SELECT b.id,b.product_id,p.internal_code,p.name,b.location_id,
                      l.address,l.display_name,l.location_type,b.lot_id,b.quality_status,
                      b.section_code,b.quantity,b.reserved_quantity,b.updated_at,
                      lc.counted_quantity,lc.posted_at,lc.session_id,
                      CASE WHEN lc.posted_at IS NULL THEN 'never_counted'
                           WHEN b.updated_at>lc.posted_at THEN 'stale_count'
                           ELSE 'current_at_last_count' END AS count_state,
                      CASE WHEN lc.posted_at IS NOT NULL
                           THEN b.quantity-lc.counted_quantity ELSE NULL END AS net_book_change
               FROM qr_sklad.stock_balances b
               JOIN location_scope l ON l.id=b.location_id
               JOIN qr_sklad.products p ON p.id=b.product_id
               LEFT JOIN latest_count lc ON lc.stock_balance_id=b.id
               ORDER BY l.address,p.name,b.quality_status,b.section_code,b.id
               LIMIT %s""",
            (location_id,location_id,sample_limit+1),
        ).fetchall()
    has_more = len(rows) > sample_limit
    rows = rows[:sample_limit]
    items = []
    for x in rows:
        items.append({
            "balance_id": str(x[0]), "product_id": str(x[1]),
            "internal_code": x[2], "product": x[3],
            "location_id": str(x[4]), "location": x[5],
            "location_name": x[6], "location_type": x[7],
            "lot_id": str(x[8]) if x[8] else None,
            "quality_status": x[9], "section_code": x[10],
            "book_quantity": format(x[11], "f"),
            "reserved_quantity": format(x[12], "f"),
            "available_quantity": format(x[11]-x[12], "f"),
            "balance_updated_at": x[13].isoformat(),
            "last_counted_quantity": format(x[14], "f") if x[14] is not None else None,
            "last_count_posted_at": x[15].isoformat() if x[15] else None,
            "last_inventory_session_id": str(x[16]) if x[16] else None,
            "count_state": x[17],
            "net_book_change_since_count": format(x[18], "f") if x[18] is not None else None,
        })
    states = {key: sum(1 for item in items if item["count_state"] == key)
              for key in ("never_counted", "stale_count", "current_at_last_count")}
    return {
        "mode": "read_only_location_tree",
        "scope_location_id": str(location_id) if location_id else None,
        "sample_limit": sample_limit,
        "returned": len(items),
        "has_more": has_more,
        "sample_count_coverage": states,
        "items": items,
        "interpretation": {
            "book_quantity": "Current PostgreSQL stock_balances quantity.",
            "last_counted_quantity": "Last posted inventory count for this exact balance, if any.",
            "net_book_change_since_count": "Current book quantity minus the last posted count; ledger movement since count, not a physical discrepancy.",
            "never_counted": "No posted inventory count exists for this balance.",
            "stale_count": "The balance changed after the last posted count; current physical quantity is unknown until recounted.",
            "current_at_last_count": "No later balance update is recorded after the last posted count; this is not a live sensor reading.",
        },
    }
