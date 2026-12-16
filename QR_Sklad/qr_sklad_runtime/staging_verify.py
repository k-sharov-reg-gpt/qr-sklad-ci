"""Direct-login staging verification for QR-Sklad API and worker DB roles.

Run with QR_SKLAD_STAGING_API_DSN and QR_SKLAD_STAGING_WORKER_DSN supplied
from the approved secret manager. This module never prints connection strings.
"""
from __future__ import annotations

import json
import os
import sys
from typing import Any

import psycopg
from psycopg.conninfo import conninfo_to_dict


class VerificationError(RuntimeError):
    """A staging role did not meet the documented least-privilege contract."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise VerificationError(message)


def _verify_one(role_label: str, dsn: str, expected_group: str) -> dict[str, Any]:
    options = conninfo_to_dict(dsn)
    _require(
        options.get("sslmode") == "verify-full",
        f"{role_label}: DSN must explicitly require sslmode=verify-full",
    )

    try:
        conn = psycopg.connect(
            dsn,
            connect_timeout=10,
            application_name=f"qr-sklad-staging-role-verification-{role_label}",
        )
    except Exception as exc:
        # Do not print exception text: some drivers/providers may echo connection
        # details. The operator can inspect the secret manager / DB logs safely.
        raise VerificationError(
            f"{role_label}: connection failed ({type(exc).__name__}); details redacted"
        ) from None

    with conn:
        conn.execute("SET TRANSACTION READ ONLY")
        (current_user, session_user, database, server_address, server_port,
         version_num, ssl_active) = conn.execute(
            """
            SELECT current_user, session_user, current_database(),
                   inet_server_addr()::text, inet_server_port(),
                   current_setting('server_version_num')::integer,
                   COALESCE((SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()), false)
            """
        ).fetchone()
        _require(current_user == session_user, f"{role_label}: current_user differs from session_user")
        _require(version_num // 10000 == 16, f"{role_label}: PostgreSQL major version is not 16")
        _require(ssl_active is True, f"{role_label}: database connection is not using TLS")

        role = conn.execute(
            """
            SELECT r.rolcanlogin, r.rolinherit, r.rolsuper, r.rolcreatedb,
                   r.rolcreaterole, r.rolreplication, r.rolbypassrls,
                   EXISTS (SELECT 1 FROM pg_namespace n WHERE n.nspowner=r.oid),
                   EXISTS (SELECT 1 FROM pg_class c WHERE c.relowner=r.oid),
                   EXISTS (SELECT 1 FROM pg_proc p WHERE p.proowner=r.oid),
                   EXISTS (SELECT 1 FROM pg_database d
                           WHERE d.datname=current_database() AND d.datdba=r.oid)
            FROM pg_roles r WHERE r.rolname=session_user
            """
        ).fetchone()
        _require(role is not None, f"{role_label}: connected role is absent from pg_roles")
        _require(
            role == (True, True, False, False, False, False, False,
                     False, False, False, False),
            f"{role_label}: login role attributes or object ownership are unsafe",
        )

        memberships = conn.execute(
            """
            SELECT granted.rolname
            FROM pg_auth_members m
            JOIN pg_roles member ON member.oid=m.member
            JOIN pg_roles granted ON granted.oid=m.roleid
            WHERE member.rolname=session_user
            ORDER BY granted.rolname
            """
        ).fetchall()
        _require(
            memberships == [(expected_group,)],
            f"{role_label}: direct memberships do not match the single expected runtime group",
        )

        group = conn.execute(
            """
            SELECT rolcanlogin, rolinherit, rolsuper, rolcreatedb, rolcreaterole,
                   rolreplication, rolbypassrls,
                   EXISTS (SELECT 1 FROM pg_namespace n WHERE n.nspowner=r.oid),
                   EXISTS (SELECT 1 FROM pg_class c WHERE c.relowner=r.oid),
                   EXISTS (SELECT 1 FROM pg_proc p WHERE p.proowner=r.oid),
                   EXISTS (SELECT 1 FROM pg_database d
                           WHERE d.datname=current_database() AND d.datdba=r.oid)
            FROM pg_roles r WHERE r.rolname=%s
            """,
            (expected_group,),
        ).fetchone()
        _require(
            group == (False, False, False, False, False, False, False,
                      False, False, False, False),
            f"{role_label}: runtime group role attributes or object ownership are unsafe",
        )
        group_members = conn.execute(
            """
            SELECT member.rolname
            FROM pg_auth_members m
            JOIN pg_roles member ON member.oid=m.member
            JOIN pg_roles granted ON granted.oid=m.roleid
            WHERE granted.rolname=%s
            ORDER BY member.rolname
            """,
            (expected_group,),
        ).fetchall()
        _require(
            group_members == [(session_user,)],
            f"{role_label}: runtime group has unexpected or missing login members",
        )

        actual = conn.execute(
            """
            SELECT
              has_schema_privilege(current_user, 'qr_sklad', 'USAGE'),
              has_schema_privilege(current_user, 'qr_sklad', 'CREATE'),
              has_table_privilege(current_user, 'qr_sklad.stock_balances', 'SELECT'),
              has_table_privilege(current_user, 'qr_sklad.stock_balances', 'UPDATE'),
              has_table_privilege(current_user, 'qr_sklad.stock_events', 'INSERT'),
              has_table_privilege(current_user, 'qr_sklad.stock_events', 'UPDATE'),
              has_table_privilege(current_user, 'qr_sklad.stock_events', 'DELETE'),
              has_table_privilege(current_user, 'qr_sklad.audit_log', 'UPDATE'),
              has_table_privilege(current_user, 'qr_sklad.products', 'SELECT'),
              has_function_privilege(current_user,
                'qr_sklad.claim_inbox(uuid,integer,interval,text)', 'EXECUTE'),
              has_function_privilege(current_user,
                'qr_sklad.claim_outbox(uuid,integer,interval,text)', 'EXECUTE'),
              has_function_privilege(current_user,
                'qr_sklad.try_reserve_stock(uuid,numeric)', 'EXECUTE'),
              has_table_privilege(current_user, 'qr_sklad.job_positions', 'SELECT'),
              has_table_privilege(current_user, 'qr_sklad.functional_groups', 'SELECT'),
              has_table_privilege(current_user, 'qr_sklad.position_permissions', 'SELECT'),
              has_table_privilege(current_user, 'qr_sklad.functional_group_permissions', 'SELECT'),
              has_table_privilege(current_user, 'qr_sklad.user_position_assignments', 'SELECT'),
              has_table_privilege(current_user, 'qr_sklad.user_position_assignments', 'INSERT'),
              has_table_privilege(current_user, 'qr_sklad.user_position_assignments', 'UPDATE'),
              has_table_privilege(current_user, 'qr_sklad.user_functional_groups', 'SELECT'),
              has_table_privilege(current_user, 'qr_sklad.user_functional_groups', 'INSERT'),
              has_table_privilege(current_user, 'qr_sklad.user_functional_groups', 'UPDATE'),
              has_table_privilege(current_user, 'qr_sklad.user_permission_overrides', 'SELECT'),
              has_table_privilege(current_user, 'qr_sklad.user_permission_overrides', 'INSERT'),
              has_table_privilege(current_user, 'qr_sklad.user_permission_overrides', 'UPDATE'),
              has_table_privilege(current_user, 'qr_sklad.job_positions', 'UPDATE'),
              has_table_privilege(current_user, 'qr_sklad.functional_groups', 'UPDATE'),
              has_table_privilege(current_user, 'qr_sklad.position_permissions', 'INSERT'),
              has_table_privilege(current_user, 'qr_sklad.position_permissions', 'DELETE'),
              has_table_privilege(current_user, 'qr_sklad.functional_group_permissions', 'INSERT'),
              has_table_privilege(current_user, 'qr_sklad.functional_group_permissions', 'DELETE'),              
                                has_table_privilege(current_user, 'qr_sklad.projects', 'SELECT'),
                                has_table_privilege(current_user, 'qr_sklad.project_plan_versions', 'SELECT'),
                                has_table_privilege(current_user, 'qr_sklad.project_plan_items', 'SELECT'),
                                has_table_privilege(current_user, 'qr_sklad.bom_versions', 'SELECT'),
                                has_table_privilege(current_user, 'qr_sklad.bom_lines', 'SELECT'),
                                has_table_privilege(current_user, 'qr_sklad.projects', 'INSERT'),
                                has_table_privilege(current_user, 'qr_sklad.project_plan_versions', 'INSERT'),
                                has_table_privilege(current_user, 'qr_sklad.project_plan_items', 'INSERT'),
                                has_table_privilege(current_user, 'qr_sklad.bom_versions', 'INSERT'),
                                has_table_privilege(current_user, 'qr_sklad.bom_lines', 'INSERT'),
                                has_table_privilege(current_user, 'qr_sklad.project_plan_versions', 'UPDATE'),
                                has_table_privilege(current_user, 'qr_sklad.bom_versions', 'UPDATE'),
                                has_function_privilege(current_user, 'qr_sklad.create_project(text,text,text,uuid)', 'EXECUTE'),
                                has_function_privilege(current_user, 'qr_sklad.create_project_plan_version(uuid,text,text,uuid)', 'EXECUTE'),
                                has_function_privilege(current_user, 'qr_sklad.add_project_plan_item(uuid,integer,text,text,text,integer,date,date,uuid)', 'EXECUTE'),
                                has_function_privilege(current_user, 'qr_sklad.submit_project_plan(uuid,uuid)', 'EXECUTE'),
                                has_function_privilege(current_user, 'qr_sklad.review_project_plan(uuid,boolean,text,uuid)', 'EXECUTE'),
                                has_function_privilege(current_user, 'qr_sklad.approve_project_plan(uuid,uuid)', 'EXECUTE'),
                                has_function_privilege(current_user, 'qr_sklad.create_bom_version(uuid,uuid,text,uuid)', 'EXECUTE'),
                                has_function_privilege(current_user, 'qr_sklad.add_bom_line(uuid,integer,uuid,text,numeric,text,uuid)', 'EXECUTE'),
                                has_function_privilege(current_user, 'qr_sklad.submit_bom_version(uuid,uuid)', 'EXECUTE'),
                                has_function_privilege(current_user, 'qr_sklad.review_bom_version(uuid,boolean,text,uuid)', 'EXECUTE'),
                                has_function_privilege(current_user, 'qr_sklad.approve_bom_version(uuid,uuid)', 'EXECUTE')
            """
        ).fetchone()

        if expected_group == "qr_sklad_api":
            expected = (True, False, True, True, True, False, False, False,
                        True, False, False, True, True, True, True, True, True, True, True, True, True, True, True, True, True, True, True, True, True, True, True, True, True, True, True, True, True, True, True, True, True, True, True, True, True, True, True, True, True, True, True, True, True, True)
        else:
            expected = (True, False, False, False, True, False, False, False,
                        False, True, True, False, False, False, False, False, False, False, False, False, False, False, False, False, False, False, False, False, False, False, False, False, False, False, False, False, False, False, False, False, False, False, False, False, False, False, False, False, False, False, False, False, False, False)
        _require(
            actual == expected,
            f"{role_label}: effective privilege matrix differs from the approved {expected_group} contract",
        )

        role_history_access = conn.execute(
            """SELECT
                 has_table_privilege(current_user,'qr_sklad.user_role_events','INSERT'),
                 has_table_privilege(current_user,'qr_sklad.user_role_events','SELECT'),
                 has_table_privilege(current_user,'qr_sklad.user_role_events','UPDATE'),
                 has_table_privilege(current_user,'qr_sklad.user_role_events','DELETE')"""
        ).fetchone()
        expected_role_history_access = (
            (True, False, False, False)
            if expected_group == "qr_sklad_api"
            else (False, False, False, False)
        )
        _require(
            role_history_access == expected_role_history_access,
            f"{role_label}: role-assignment history must be API insert-only and unavailable to worker",
        )

    procurement_tables = (
        "suppliers", "purchase_requests", "purchase_request_lines", "purchase_orders",
        "purchase_order_lines", "purchase_receipts", "purchase_receipt_lines", "purchase_claims",
    )
    procurement_functions = (
        "qr_sklad.create_supplier(text,text,text,uuid)",
        "qr_sklad.create_purchase_request(text,text,uuid,text,uuid)",
        "qr_sklad.add_purchase_request_line(uuid,integer,uuid,numeric,text,uuid)",
        "qr_sklad.submit_purchase_request(uuid,uuid)",
        "qr_sklad.review_purchase_request(uuid,boolean,text,uuid)",
        "qr_sklad.create_purchase_order(text,uuid,uuid,uuid)",
        "qr_sklad.approve_purchase_order(uuid,uuid)",
        "qr_sklad.create_purchase_receipt(text,uuid,text,uuid)",
        "qr_sklad.record_purchase_receipt_line(uuid,uuid,numeric,numeric,uuid,text,uuid)",
        "qr_sklad.resolve_purchase_claim(uuid,text,text,uuid)",
    )
    with psycopg.connect(dsn) as conn:
        table_access = conn.execute(
            "SELECT " + ",".join("has_table_privilege(current_user,%s,'SELECT')" for _ in procurement_tables),
            tuple("qr_sklad." + name for name in procurement_tables),
        ).fetchone()
        function_access = conn.execute(
            "SELECT " + ",".join("has_function_privilege(current_user,%s,'EXECUTE')" for _ in procurement_functions),
            procurement_functions,
        ).fetchone()
    procurement_insert = None
    with psycopg.connect(dsn) as conn:
        procurement_insert = conn.execute(
            "SELECT " + ",".join("has_table_privilege(current_user,%s,'INSERT')" for _ in procurement_tables),
            tuple("qr_sklad." + name for name in procurement_tables),
        ).fetchone()
        procurement_update = conn.execute(
            "SELECT " + ",".join("has_table_privilege(current_user,%s,'UPDATE')" for _ in ("purchase_requests","purchase_orders","purchase_order_lines","purchase_claims")),
            tuple("qr_sklad." + name for name in ("purchase_requests","purchase_orders","purchase_order_lines","purchase_claims")),
        ).fetchone()
    expected_access = expected_group == "qr_sklad_api"
    _require(all(value is expected_access for value in table_access),
             f"{role_label}: procurement table SELECT privileges differ from the approved role contract")
    _require(all(value is expected_access for value in procurement_insert),
             f"{role_label}: procurement table INSERT privileges differ from the approved role contract")
    _require(all(value is expected_access for value in procurement_update),
             f"{role_label}: procurement table UPDATE privileges differ from the approved role contract")
    _require(all(value is expected_access for value in function_access),
             f"{role_label}: procurement function privileges differ from the approved role contract")

    with psycopg.connect(dsn) as conn:
        hold_access = conn.execute(
            """SELECT has_table_privilege(current_user,'qr_sklad.stock_holds','SELECT'),
                      has_function_privilege(current_user,'qr_sklad.create_stock_hold(uuid,numeric,text,text,text,uuid)','EXECUTE'),
                      has_function_privilege(current_user,'qr_sklad.inspect_stock_hold(uuid,text,text,uuid)','EXECUTE')"""
        ).fetchone()
        dispose_access = conn.execute(
            "SELECT has_function_privilege(current_user,'qr_sklad.dispose_rejected_stock_hold(uuid,text,uuid)','EXECUTE')"
        ).fetchone()[0]
    hold_expected = expected_group == "qr_sklad_api"
    _require(all(value is hold_expected for value in hold_access),
             f"{role_label}: stock-hold privileges differ from the approved role contract")
    _require(dispose_access is hold_expected,
             f"{role_label}: rejected-hold disposition privilege differs from the approved role contract")

    with psycopg.connect(dsn) as conn:
        paper_access = conn.execute(
            """SELECT
                 has_table_privilege(current_user,'qr_sklad.emergency_paper_forms','SELECT'),
                 has_table_privilege(current_user,'qr_sklad.emergency_paper_entries','SELECT'),
                 has_table_privilege(current_user,'qr_sklad.emergency_paper_entry_lines','SELECT'),
                 has_function_privilege(current_user,'qr_sklad.issue_emergency_paper_form(uuid,text,uuid)','EXECUTE'),
                 has_function_privilege(current_user,'qr_sklad.void_emergency_paper_form(uuid,text,uuid)','EXECUTE'),
                 has_function_privilege(current_user,'qr_sklad.register_emergency_paper_entry(uuid,uuid,text,timestamptz,uuid,uuid,text,text,timestamptz,text,jsonb,uuid)','EXECUTE')"""
        ).fetchone()
    paper_expected = expected_group == "qr_sklad_api"
    _require(all(value is paper_expected for value in paper_access),
             f"{role_label}: emergency paper register privileges differ from the approved role contract")

    with psycopg.connect(dsn) as conn:
        project_box_access = conn.execute(
            """SELECT has_table_privilege(current_user,'qr_sklad.project_stock_boxes','SELECT'),
                 has_function_privilege(current_user,'qr_sklad.assign_project_stock_box(uuid,uuid,text,uuid)','EXECUTE'),
                 has_function_privilege(current_user,'qr_sklad.release_project_stock_box(uuid,text,uuid)','EXECUTE')"""
        ).fetchone()
    project_box_expected = expected_group == "qr_sklad_api"
    _require(all(value is project_box_expected for value in project_box_access),
             f"{role_label}: project stock-box privileges differ from the approved role contract")

    with psycopg.connect(dsn) as conn:
        borrowing_access = conn.execute(
            """SELECT
                 has_table_privilege(current_user,'qr_sklad.business_calendar','SELECT'),
                 has_table_privilege(current_user,'qr_sklad.project_replenishment_obligations','SELECT'),
                 has_table_privilege(current_user,'qr_sklad.project_replenishment_fulfilments','SELECT'),
                 has_function_privilege(current_user,'qr_sklad.set_business_calendar_day(date,boolean,text,uuid)','EXECUTE'),
                 has_function_privilege(current_user,'qr_sklad.create_project_reserve_borrowing(uuid,uuid,uuid,numeric,text,uuid)','EXECUTE'),
                 has_function_privilege(current_user,'qr_sklad.record_project_replenishment_fulfilment(uuid,uuid,numeric,uuid,uuid,uuid,uuid)','EXECUTE')"""
        ).fetchone()
    borrowing_expected = expected_group == "qr_sklad_api"
    _require(all(value is borrowing_expected for value in borrowing_access),
             f"{role_label}: project reserve borrowing privileges differ from the approved role contract")

    with psycopg.connect(dsn) as conn:
        supplier_status_access = conn.execute(
            """SELECT has_function_privilege(current_user,
                 'qr_sklad.set_supplier_active(uuid,boolean,text,uuid)','EXECUTE')"""
        ).fetchone()[0]
    _require(supplier_status_access is (expected_group == "qr_sklad_api"),
             f"{role_label}: supplier activation privilege differs from the approved role contract")

    with psycopg.connect(dsn) as conn:
        draft_edit_access = conn.execute(
            """SELECT
                 has_function_privilege(current_user,'qr_sklad.update_project_plan_item(uuid,integer,text,text,text,integer,date,date,uuid)','EXECUTE'),
                 has_function_privilege(current_user,'qr_sklad.delete_project_plan_item(uuid,text,uuid)','EXECUTE'),
                 has_function_privilege(current_user,'qr_sklad.update_bom_line(uuid,integer,uuid,text,numeric,text,uuid)','EXECUTE'),
                 has_function_privilege(current_user,'qr_sklad.delete_bom_line(uuid,text,uuid)','EXECUTE')"""
        ).fetchone()
    _require(all(value is (expected_group == "qr_sklad_api") for value in draft_edit_access),
             f"{role_label}: project/BOM draft-edit privileges differ from the approved role contract")

    return {
        "_endpoint": (database, server_address, server_port),
        "role_kind": role_label,
        "database": database,
        "postgresql_major": 16,
        "tls": "verified by sslmode=verify-full and active server-side SSL",
        "runtime_group": expected_group,
        "direct_login": True,
        "role_attributes": "least-privilege checks passed",
        "object_ownership": "none",
        "memberships": [expected_group],
        "effective_privilege_matrix": "passed",
    }


def main() -> int:
    api_dsn = os.environ.get("QR_SKLAD_STAGING_API_DSN")
    worker_dsn = os.environ.get("QR_SKLAD_STAGING_WORKER_DSN")
    if not api_dsn or not worker_dsn:
        print(
            "Staging verification not run: set QR_SKLAD_STAGING_API_DSN and "
            "QR_SKLAD_STAGING_WORKER_DSN from the approved secret manager.",
            file=sys.stderr,
        )
        return 2

    try:
        api = _verify_one("api", api_dsn, "qr_sklad_api")
        worker = _verify_one("worker", worker_dsn, "qr_sklad_worker")
        _require(
            api["_endpoint"] == worker["_endpoint"],
            "API and worker DSNs do not target the same staging database endpoint",
        )
        # Keep network endpoint details out of the emitted evidence document.
        api.pop("_endpoint")
        worker.pop("_endpoint")
    except VerificationError as exc:
        print(f"STAGING ROLE VERIFICATION FAILED: {exc}", file=sys.stderr)
        return 1

    print(json.dumps({"status": "passed", "roles": [api, worker]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
