"""Read-only project/BOM demand and stock availability calculations."""
from __future__ import annotations

import uuid
from typing import Any, Callable


def calculate_project_demand(connect: Callable[..., Any], project_id: uuid.UUID) -> dict[str, Any] | None:
    """Calculate approved BOM demand without changing stock, reservations or procurement."""
    with connect() as conn:
        project = conn.execute(
            "SELECT id,project_code,name,status FROM qr_sklad.projects WHERE id=%s",
            (project_id,),
        ).fetchone()
        if project is None:
            return None
        rows = conn.execute(
            """WITH active_bom AS (
                   SELECT id,plan_version_id,version_no,title
                   FROM qr_sklad.bom_versions
                   WHERE project_id=%s AND status='approved'
               ),
               demand AS (
                   SELECT bl.product_id,
                          sum(bl.required_quantity) AS required_quantity,
                          jsonb_agg(jsonb_build_object(
                              'bom_line_id',bl.id::text,
                              'line_no',bl.line_no,
                              'stage_key',bl.stage_key,
                              'stage_title',pi.title,
                              'planned_start',pi.planned_start::text,
                              'planned_finish',pi.planned_finish::text,
                              'required_quantity',bl.required_quantity::text,
                              'notes',bl.notes
                          ) ORDER BY coalesce(pi.planned_start,pi.planned_finish,date '9999-12-31'),
                                     bl.line_no) AS requirements
                   FROM active_bom ab
                   JOIN qr_sklad.bom_lines bl ON bl.bom_version_id=ab.id
                   LEFT JOIN qr_sklad.project_plan_items pi
                     ON pi.plan_version_id=ab.plan_version_id AND pi.stage_key=bl.stage_key
                   GROUP BY bl.product_id
               ),
               stock AS (
                   SELECT b.product_id,
                          sum(b.quantity) AS physical_good_quantity,
                          sum(b.reserved_quantity) AS reserved_quantity,
                          sum(coalesce(h.held_quantity,0)) AS held_quantity,
                          sum(b.quantity-b.reserved_quantity-coalesce(h.held_quantity,0)) AS unreserved_good_quantity,
                          sum(CASE WHEN pb.id IS NULL THEN b.quantity-b.reserved_quantity-coalesce(h.held_quantity,0) ELSE 0 END) AS unassigned_free_quantity,
                          sum(CASE WHEN pb.id IS NOT NULL THEN b.quantity-b.reserved_quantity-coalesce(h.held_quantity,0) ELSE 0 END) AS project_box_unreserved_quantity,
                          coalesce(jsonb_agg(jsonb_build_object(
                              'project_id',pb.project_id::text,'project_code',box_project.project_code,
                              'project_name',box_project.name,'location_id',b.location_id::text,
                              'location',l.address,
                              'quantity',(b.quantity-b.reserved_quantity-coalesce(h.held_quantity,0))::text
                          ) ORDER BY box_project.project_code,l.address)
                          FILTER (WHERE pb.id IS NOT NULL AND b.quantity-b.reserved_quantity-coalesce(h.held_quantity,0)>0),
                          '[]'::jsonb) AS project_box_sources
                   FROM qr_sklad.stock_balances b
                   JOIN qr_sklad.locations l ON l.id=b.location_id
                   LEFT JOIN qr_sklad.project_stock_boxes pb ON pb.location_id=b.location_id AND pb.status='active'
                   LEFT JOIN qr_sklad.projects box_project ON box_project.id=pb.project_id
                   LEFT JOIN LATERAL (
                       SELECT sum(sh.quantity) AS held_quantity
                       FROM qr_sklad.stock_holds sh
                       WHERE sh.stock_balance_id=b.id AND sh.status IN ('active','rejected')
                   ) h ON true
                   WHERE b.quality_status='good' AND l.location_type<>'transit'
                   GROUP BY b.product_id
               ),
               project_reserved AS (
                   SELECT rl.product_id,sum(rl.remaining_quantity) AS quantity
                   FROM qr_sklad.reservation_lines rl
                   JOIN qr_sklad.reservations r ON r.id=rl.reservation_id
                   WHERE r.status IN ('active','partially_fulfilled') AND r.purpose_type='project'
                     AND r.purpose_ref=%s AND rl.remaining_quantity>0
                   GROUP BY rl.product_id
               ),
               other_reserved_by_project AS (
                   SELECT rl.product_id,p.id AS project_id,p.project_code,p.name,
                          sum(rl.remaining_quantity) AS quantity
                   FROM qr_sklad.reservation_lines rl
                   JOIN qr_sklad.reservations r ON r.id=rl.reservation_id
                   JOIN qr_sklad.projects p ON p.id::text=r.purpose_ref
                   WHERE r.status IN ('active','partially_fulfilled') AND r.purpose_type='project'
                     AND p.id<>%s AND rl.remaining_quantity>0
                   GROUP BY rl.product_id,p.id,p.project_code,p.name
               ),
               other_project_reserved AS (
                   SELECT product_id,sum(quantity) AS quantity,
                          jsonb_agg(jsonb_build_object('project_id',project_id::text,
                              'project_code',project_code,'project_name',name,
                              'quantity',quantity::text) ORDER BY project_code) AS projects
                   FROM other_reserved_by_project GROUP BY product_id
               ),
               expected AS (
                   SELECT pol.product_id,
                          sum(pol.ordered_quantity-pol.received_quantity) AS quantity
                   FROM qr_sklad.purchase_order_lines pol
                   JOIN qr_sklad.purchase_orders po ON po.id=pol.order_id
                   JOIN qr_sklad.purchase_requests pr ON pr.id=po.request_id
                   WHERE pr.project_id=%s AND po.status IN ('approved','partially_received')
                     AND pol.ordered_quantity>pol.received_quantity
                   GROUP BY pol.product_id
               ),
               claims AS (
                   SELECT pol.product_id,
                          sum(rl.quantity_received-rl.quantity_accepted) AS quantity
                   FROM qr_sklad.purchase_claims c
                   JOIN qr_sklad.purchase_receipt_lines rl ON rl.id=c.receipt_line_id
                   JOIN qr_sklad.purchase_order_lines pol ON pol.id=rl.order_line_id
                   JOIN qr_sklad.purchase_receipts rec ON rec.id=rl.receipt_id
                   WHERE c.status IN ('open','investigating') AND rec.order_id IS NOT NULL
                     AND EXISTS (
                       SELECT 1 FROM qr_sklad.purchase_orders po
                       JOIN qr_sklad.purchase_requests pr ON pr.id=po.request_id
                       WHERE po.id=rec.order_id AND pr.project_id=%s
                     )
                   GROUP BY pol.product_id
               )
               SELECT d.product_id,p.internal_code,p.name,p.base_unit,d.required_quantity,
                      coalesce(s.physical_good_quantity,0),coalesce(s.reserved_quantity,0),
                      coalesce(s.held_quantity,0),coalesce(s.unreserved_good_quantity,0),
                      coalesce(s.unassigned_free_quantity,0)::numeric(20,6),coalesce(s.project_box_unreserved_quantity,0)::numeric(20,6),
                      coalesce(s.project_box_sources,'[]'::jsonb),coalesce(r.quantity,0),
                      coalesce(op.quantity,0)::numeric(20,6),coalesce(op.projects,'[]'::jsonb),
                      coalesce(e.quantity,0),coalesce(c.quantity,0),d.requirements,
                      ab.id,ab.version_no,ab.title
               FROM demand d
               JOIN qr_sklad.products p ON p.id=d.product_id
               CROSS JOIN active_bom ab
               LEFT JOIN stock s ON s.product_id=d.product_id
               LEFT JOIN project_reserved r ON r.product_id=d.product_id
               LEFT JOIN other_project_reserved op ON op.product_id=d.product_id
               LEFT JOIN expected e ON e.product_id=d.product_id
               LEFT JOIN claims c ON c.product_id=d.product_id
               ORDER BY p.internal_code,p.name,d.product_id""",
            (project_id, str(project_id), project_id, project_id, project_id),
        ).fetchall()
    bom = None
    items = []
    if rows:
        bom = {"id":str(rows[0][18]),"version_no":rows[0][19],"title":rows[0][20],"status":"approved"}
    for row in rows:
        (required, physical, reserved, held, free, unassigned_free, project_box_free,
         project_box_sources, project_reserved, other_reserved, other_projects, expected, disputed) = row[4:17]
        shortage = max(required-project_reserved-unassigned_free-project_box_free, 0)
        items.append({
            "product_id":str(row[0]),"internal_code":row[1],"product":row[2],"base_unit":row[3],
            "required_quantity":format(required,"f"),
            "physical_good_quantity":format(physical,"f"),
            "reserved_quantity":format(reserved,"f"),
            "held_quantity":format(held,"f"),
            "unassigned_free_quantity":format(unassigned_free,"f"),
            "project_box_unreserved_quantity":format(project_box_free,"f"),
            "project_box_sources":project_box_sources,
            "project_reserved_quantity":format(project_reserved,"f"),
            "other_project_reserved_quantity":format(other_reserved,"f"),
            "other_project_reservations":other_projects,
            "unreserved_good_quantity":format(free,"f"),
            "expected_open_purchase_quantity":format(expected,"f"),
            "open_disputed_receipt_quantity":format(disputed,"f"),
            "shortage_before_expected_receipts":format(shortage,"f"),
            "uncovered_after_expected_receipts":format(max(shortage-expected,0),"f"),
            "requirements":row[17],
        })
    return {
        "mode":"read_only_project_demand",
        "stock_mutated":False,
        "reservations_mutated":False,
        "as_of":"database transaction snapshot",
        "project":{"id":str(project[0]),"project_code":project[1],"name":project[2],"status":project[3]},
        "approved_bom":bom,
        "items":items,
        "notes":[
            "Only the currently approved BOM is included.",
            "Quarantine and non-good quality balances are excluded; active and rejected partial holds are subtracted from free stock.",
            "Open purchase quantities are expectations, not physical stock.",
            "Expected deliveries are shown separately and do not erase current shortages.",
            "Source order is unassigned free good stock first, then unreserved stock in assigned project boxes; other-project reservations are displayed separately and are not treated as free stock.",
            "Stock is aggregated once per product; stage requirements remain separately visible.",
        ],
    }
