-- DBA-run least-privilege template. Current branch baseline: migrations 0001-0035.
-- Apply only after all migrations through 0035 have been reviewed and applied sequentially.
-- The two login roles must be dedicated, non-owner, non-superuser DB accounts.
-- Set psql variables api_login_role and worker_login_role to existing login roles.
DO $$
BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='qr_sklad_api') THEN
  CREATE ROLE qr_sklad_api NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOINHERIT;
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='qr_sklad_worker') THEN
  CREATE ROLE qr_sklad_worker NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOINHERIT;
 END IF;
END $$;

GRANT USAGE ON SCHEMA qr_sklad TO qr_sklad_api,qr_sklad_worker;

-- API reads only the operational and authorization records needed by its routes.
GRANT SELECT ON qr_sklad.app_users,qr_sklad.roles,qr_sklad.permissions,
 qr_sklad.role_permissions,qr_sklad.user_roles,qr_sklad.auth_sessions,
 qr_sklad.login_throttles,qr_sklad.security_audit,qr_sklad.products,
 qr_sklad.locations,qr_sklad.lots,qr_sklad.stock_balances,qr_sklad.stock_events,
 qr_sklad.stock_movements,qr_sklad.audit_log,qr_sklad.stock_holds,qr_sklad.project_stock_boxes,qr_sklad.business_calendar,qr_sklad.project_replenishment_obligations,qr_sklad.project_replenishment_fulfilments,qr_sklad.emergency_paper_forms,qr_sklad.emergency_paper_entries,qr_sklad.emergency_paper_entry_lines,qr_sklad.reservations,
 qr_sklad.reservation_lines,qr_sklad.transfers,qr_sklad.transfer_lines,
 qr_sklad.custody_records,qr_sklad.custody_lines,qr_sklad.inventory_sessions,
 qr_sklad.inventory_lines,qr_sklad.idempotency_keys,qr_sklad.integration_inbox,
 qr_sklad.integration_outbox,qr_sklad.job_positions,qr_sklad.functional_groups,
 qr_sklad.position_permissions,qr_sklad.functional_group_permissions,
 qr_sklad.user_position_assignments,qr_sklad.user_functional_groups,
 qr_sklad.user_permission_overrides,qr_sklad.projects,qr_sklad.project_plan_versions,qr_sklad.project_plan_items,
 qr_sklad.bom_versions,qr_sklad.bom_lines,
 qr_sklad.inventory_risk_profiles,qr_sklad.inventory_risk_profile_versions,
 qr_sklad.inventory_review_criteria,qr_sklad.inventory_line_count_history,
 qr_sklad.inventory_review_decisions,qr_sklad.inventory_session_guards,
 qr_sklad.inventory_risk_rules,qr_sklad.inventory_risk_profile_publications TO qr_sklad_api;

GRANT USAGE,SELECT ON SEQUENCE qr_sklad.inventory_line_count_history_id_seq TO qr_sklad_api;

GRANT INSERT ON qr_sklad.app_users,qr_sklad.user_roles,qr_sklad.auth_sessions,
 qr_sklad.login_throttles,qr_sklad.security_audit,qr_sklad.stock_balances,
 qr_sklad.stock_events,qr_sklad.stock_movements,qr_sklad.audit_log,
 qr_sklad.reservations,qr_sklad.reservation_lines,qr_sklad.transfers,
 qr_sklad.transfer_lines,qr_sklad.custody_records,qr_sklad.custody_lines,
 qr_sklad.inventory_sessions,qr_sklad.inventory_lines,qr_sklad.idempotency_keys,
 qr_sklad.integration_inbox,qr_sklad.job_positions,qr_sklad.functional_groups,
 qr_sklad.user_position_assignments,qr_sklad.user_functional_groups,
 qr_sklad.user_permission_overrides,qr_sklad.projects,qr_sklad.project_plan_versions,
 qr_sklad.project_plan_items,qr_sklad.bom_versions,qr_sklad.bom_lines,
 qr_sklad.inventory_review_criteria,qr_sklad.inventory_line_count_history,
 qr_sklad.inventory_review_decisions,qr_sklad.inventory_session_guards TO qr_sklad_api;
GRANT UPDATE ON qr_sklad.app_users,qr_sklad.auth_sessions,qr_sklad.login_throttles,
 qr_sklad.stock_balances,qr_sklad.reservations,qr_sklad.reservation_lines,
 qr_sklad.transfers,qr_sklad.transfer_lines,qr_sklad.custody_records,
 qr_sklad.custody_lines,qr_sklad.inventory_sessions,qr_sklad.inventory_lines,
 qr_sklad.idempotency_keys,qr_sklad.integration_inbox,qr_sklad.integration_outbox,
 qr_sklad.job_positions,qr_sklad.functional_groups,qr_sklad.user_position_assignments,
 qr_sklad.user_functional_groups,qr_sklad.user_permission_overrides,
 qr_sklad.project_plan_versions,qr_sklad.bom_versions,qr_sklad.inventory_session_guards TO qr_sklad_api;
GRANT INSERT,DELETE ON qr_sklad.position_permissions,qr_sklad.functional_group_permissions TO qr_sklad_api;
GRANT DELETE ON qr_sklad.user_roles TO qr_sklad_api;
-- Role-assignment history is append-only for the API: no SELECT/UPDATE/DELETE grant.
GRANT INSERT ON qr_sklad.user_role_events TO qr_sklad_api;
GRANT SELECT ON qr_sklad.suppliers,qr_sklad.purchase_requests,qr_sklad.purchase_request_lines,
 qr_sklad.purchase_orders,qr_sklad.purchase_order_lines,qr_sklad.purchase_receipts,
 qr_sklad.purchase_receipt_lines,qr_sklad.purchase_claims TO qr_sklad_api;
GRANT INSERT ON qr_sklad.suppliers,qr_sklad.purchase_requests,qr_sklad.purchase_request_lines,
 qr_sklad.purchase_orders,qr_sklad.purchase_order_lines,qr_sklad.purchase_receipts,qr_sklad.purchase_receipt_lines,
 qr_sklad.purchase_claims TO qr_sklad_api;
GRANT UPDATE ON qr_sklad.purchase_requests,qr_sklad.purchase_orders,
 qr_sklad.purchase_order_lines,qr_sklad.purchase_claims TO qr_sklad_api;

-- Worker has no product/user administration or general stock-write access.
GRANT SELECT ON qr_sklad.app_users,qr_sklad.custody_records,qr_sklad.custody_lines,
 qr_sklad.integration_inbox,qr_sklad.integration_outbox TO qr_sklad_worker;
GRANT INSERT ON qr_sklad.stock_events,qr_sklad.audit_log,qr_sklad.integration_outbox
 TO qr_sklad_worker;
GRANT UPDATE ON qr_sklad.custody_records,qr_sklad.integration_inbox,
 qr_sklad.integration_outbox TO qr_sklad_worker;

-- Revoke implicit PUBLIC function execution, then grant only runtime entry points.
REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA qr_sklad FROM PUBLIC;

GRANT EXECUTE ON FUNCTION qr_sklad.try_reserve_stock(uuid,numeric) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.dispatch_transfer(uuid,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.receive_transfer_lines(uuid,jsonb,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.begin_idempotent_request(text,text,character) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.complete_idempotent_request(text,text,character,jsonb,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.apply_reservation_line(uuid,uuid,numeric,uuid,text) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.create_draft_transfer(uuid,uuid,uuid,jsonb,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.create_custody(text,text,text,text,timestamptz,jsonb,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.return_custody_line(uuid,uuid,numeric,text,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.start_inventory_session(uuid,uuid,text) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.count_inventory_line(uuid,uuid,numeric,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.review_inventory_session(uuid,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.post_inventory_session(uuid,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.create_inventory_risk_profile(text,text,text,numeric,numeric,boolean,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.add_inventory_risk_profile_version(uuid,text,text,numeric,numeric,boolean,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.activate_inventory_risk_profile(uuid,integer,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.record_inventory_review_decision(uuid,text,text,uuid,uuid,jsonb) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.cancel_inventory_session(uuid,text,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.takeover_inventory_session_guard(uuid,uuid,text) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.add_inventory_risk_rule(uuid,integer,text,text,uuid,uuid,numeric,numeric,text,text,integer,boolean,boolean,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.extend_custody(uuid,timestamptz,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.mark_custody_overdue(uuid,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.close_custody(uuid,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.revoke_user_sessions(uuid,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.replay_inbox_dead_letter(uuid,uuid,text) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.replay_outbox_dead_letter(uuid,uuid,text) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.cancel_draft_transfer(uuid,uuid,text) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.reverse_transfer_line(uuid,uuid,numeric,uuid,text) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.create_project(text,text,text,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.create_project_plan_version(uuid,text,text,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.add_project_plan_item(uuid,integer,text,text,text,integer,date,date,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.update_project_plan_item(uuid,integer,text,text,text,integer,date,date,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.delete_project_plan_item(uuid,text,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.submit_project_plan(uuid,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.review_project_plan(uuid,boolean,text,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.approve_project_plan(uuid,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.create_bom_version(uuid,uuid,text,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.add_bom_line(uuid,integer,uuid,text,numeric,text,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.update_bom_line(uuid,integer,uuid,text,numeric,text,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.delete_bom_line(uuid,text,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.submit_bom_version(uuid,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.review_bom_version(uuid,boolean,text,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.approve_bom_version(uuid,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.create_stock_hold(uuid,numeric,text,text,text,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.inspect_stock_hold(uuid,text,text,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.dispose_rejected_stock_hold(uuid,text,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.assign_project_stock_box(uuid,uuid,text,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.release_project_stock_box(uuid,text,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.set_business_calendar_day(date,boolean,text,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.create_project_reserve_borrowing(uuid,uuid,uuid,numeric,text,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.record_project_replenishment_fulfilment(uuid,uuid,numeric,uuid,uuid,uuid,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.issue_emergency_paper_form(uuid,text,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.void_emergency_paper_form(uuid,text,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.register_emergency_paper_entry(uuid,uuid,text,timestamptz,uuid,uuid,text,text,timestamptz,text,jsonb,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.create_supplier(text,text,text,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.set_supplier_active(uuid,boolean,text,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.create_purchase_request(text,text,uuid,text,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.add_purchase_request_line(uuid,integer,uuid,numeric,text,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.submit_purchase_request(uuid,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.review_purchase_request(uuid,boolean,text,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.create_purchase_order(text,uuid,uuid,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.approve_purchase_order(uuid,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.create_purchase_receipt(text,uuid,text,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.record_purchase_receipt_line(uuid,uuid,numeric,numeric,uuid,text,uuid) TO qr_sklad_api;
GRANT EXECUTE ON FUNCTION qr_sklad.resolve_purchase_claim(uuid,text,text,uuid) TO qr_sklad_api;


GRANT EXECUTE ON FUNCTION qr_sklad.mark_custody_overdue(uuid,uuid) TO qr_sklad_worker;
GRANT EXECUTE ON FUNCTION qr_sklad.claim_inbox(uuid,integer,interval,text) TO qr_sklad_worker;
GRANT EXECUTE ON FUNCTION qr_sklad.finish_inbox(uuid,uuid,boolean,text,timestamptz) TO qr_sklad_worker;
GRANT EXECUTE ON FUNCTION qr_sklad.claim_outbox(uuid,integer,interval,text) TO qr_sklad_worker;
GRANT EXECUTE ON FUNCTION qr_sklad.finish_outbox(uuid,uuid,boolean,text,timestamptz) TO qr_sklad_worker;

\if :{?api_login_role}
GRANT qr_sklad_api TO :"api_login_role";
\endif
\if :{?worker_login_role}
GRANT qr_sklad_worker TO :"worker_login_role";
\endif

-- Do not grant table ownership, schema CREATE, BYPASSRLS, superuser or migration
-- privileges. Review new SQL objects and repeat grants explicitly for each release.
