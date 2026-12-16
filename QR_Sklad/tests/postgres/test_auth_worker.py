from __future__ import annotations

import os
import uuid
import io
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import psycopg
from psycopg import sql
import pytest

from qr_sklad_runtime.api import QRSkaldAPI, _password_hash, _token_hash, APIError
from qr_sklad_runtime.commands import create_custody
from qr_sklad_runtime.worker import run_custody_overdue_once
from qr_sklad_runtime.reconciliation import run_reconciliation

DSN = os.environ.get("QR_SKLAD_TEST_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="QR_SKLAD_TEST_DSN is not configured")


def connect_factory(**kwargs):
    return psycopg.connect(DSN, **kwargs)


def seed_due_custody():
    actor, product, location, balance = [uuid.uuid4() for _ in range(4)]
    with psycopg.connect(DSN) as conn:
        conn.execute("INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES (%s,%s,'Worker test')",
                     (actor, f"worker-{actor}"))
        conn.execute("INSERT INTO qr_sklad.products(id,name,base_unit,quantity_precision) VALUES (%s,%s,'pcs',0)",
                     (product, f"Worker product {product}"))
        conn.execute("INSERT INTO qr_sklad.locations(id,location_type,address) VALUES (%s,'receiving',%s)",
                     (location, f"WORKER-{location}"))
        conn.execute(
            "INSERT INTO qr_sklad.stock_balances(id,product_id,location_id,quantity) VALUES (%s,%s,%s,5)",
            (balance, product, location))
    result = create_custody(
        connect_factory, scope=f"user:{actor}", idempotency_key=f"custody-{uuid.uuid4()}",
        recipient_type="employee", recipient_ref="test-worker", purpose_type="other",
        purpose_ref=None, expected_return_at=datetime.now(timezone.utc)+timedelta(days=1),
        lines=[{"product_id":str(product),"source_balance_id":str(balance),"quantity":"2"}],
        actor_user_id=actor)
    custody_id = uuid.UUID(result.response["custody_id"])
    with psycopg.connect(DSN) as conn:
        conn.execute("UPDATE qr_sklad.custody_records SET expected_return_at=now()-interval '1 minute' WHERE id=%s",
                     (custody_id,))
    return actor, custody_id


def test_authentication_stores_only_token_hash_and_resolves_roles():
    user = uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.app_users(id,login,display_name,password_hash) VALUES (%s,%s,'Auth test',%s)",
            (user, f"auth-{user}", _password_hash("correct horse battery staple")))
        conn.execute(
            """INSERT INTO qr_sklad.user_roles(user_id,role_id)
               SELECT %s,id FROM qr_sklad.roles WHERE role_key='warehouse_operator'""", (user,))
    app = QRSkaldAPI(connect_factory)
    result = app._login({"login":f"auth-{user}","password":"correct horse battery staple"},
                        "127.0.0.1","pytest")
    token = result["access_token"]
    with psycopg.connect(DSN) as conn:
        assert conn.execute("SELECT count(*) FROM qr_sklad.auth_sessions WHERE token_hash=%s",
                            (_token_hash(token),)).fetchone()[0] == 1
        stored = conn.execute("SELECT password_hash FROM qr_sklad.app_users WHERE id=%s",
                              (user,)).fetchone()[0]
        assert stored != "correct horse battery staple"
    auth = app._auth({"HTTP_AUTHORIZATION":"Bearer "+token}, "127.0.0.1")
    assert auth["user_id"] == user
    assert "stock.receive" in auth["permissions"]
    assert "warehouse_operator" in auth["roles"]


def test_failed_login_throttle_and_audit_commit_before_401():
    login = f"unknown-{uuid.uuid4()}"
    app = QRSkaldAPI(connect_factory)
    with pytest.raises(APIError) as error:
        app._login({"login":login,"password":"wrong-password"}, "127.0.0.1", "pytest")
    assert error.value.status == 401
    import hashlib
    digest = hashlib.sha256(login.casefold().encode()).hexdigest()
    with psycopg.connect(DSN) as conn:
        attempts = conn.execute("SELECT failed_attempts FROM qr_sklad.login_throttles WHERE login_key_hash=%s",
                                (digest,)).fetchone()[0]
        audit = conn.execute(
            "SELECT count(*) FROM qr_sklad.security_audit WHERE login_key_hash=%s AND action='auth.login_failed'",
            (digest,)).fetchone()[0]
    assert attempts == 1
    assert audit == 1


def test_security_audit_is_append_only():
    with psycopg.connect(DSN) as conn:
        audit_id = conn.execute(
            "INSERT INTO qr_sklad.security_audit(action,details) VALUES('test.append_only','{}') RETURNING id"
        ).fetchone()[0]
    with psycopg.connect(DSN) as conn:
        with pytest.raises(psycopg.errors.ObjectNotInPrerequisiteState):
            conn.execute("UPDATE qr_sklad.security_audit SET action='tampered' WHERE id=%s", (audit_id,))


def test_overdue_scheduler_enqueues_outbox_and_is_idempotent():
    actor, custody_id = seed_due_custody()
    first = run_custody_overdue_once(connect_factory, actor_user_id=actor, limit=10)
    second = run_custody_overdue_once(connect_factory, actor_user_id=actor, limit=10)
    assert first.marked_overdue == 1
    assert first.notifications_enqueued == 1
    assert second.marked_overdue == 0
    with psycopg.connect(DSN) as conn:
        status = conn.execute("SELECT status FROM qr_sklad.custody_records WHERE id=%s",
                              (custody_id,)).fetchone()[0]
        rows = conn.execute(
            """SELECT count(*) FROM qr_sklad.integration_outbox o
               JOIN qr_sklad.stock_events e ON e.id=o.event_id
               WHERE o.provider='internal_notifications' AND o.message_type='custody.overdue'
                 AND e.payload->>'custody_id'=%s""", (str(custody_id),)).fetchone()[0]
    assert status == "overdue"
    assert rows == 1


def test_overdue_scheduler_skips_rows_locked_by_another_transaction():
    actor, custody_id = seed_due_custody()
    with psycopg.connect(DSN) as lock_conn:
        lock_conn.execute("SELECT id FROM qr_sklad.custody_records WHERE id=%s FOR UPDATE",
                          (custody_id,))
        skipped = run_custody_overdue_once(connect_factory, actor_user_id=actor, limit=10)
        assert skipped.scanned == 0
    processed = run_custody_overdue_once(connect_factory, actor_user_id=actor, limit=10)
    assert processed.marked_overdue == 1


def test_dlq_replay_requires_permission_and_is_audited():
    admin, viewer, deputy = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    inbox_id, deputy_inbox_id = uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        for user_id, login, role in ((admin, f"dlq-admin-{admin}", "admin"),
                                     (viewer, f"dlq-viewer-{viewer}", "viewer"),
                                     (deputy, f"dlq-deputy-{deputy}", "deputy_general_manager")):
            conn.execute("INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES (%s,%s,'DLQ test')",
                         (user_id, login))
            conn.execute(
                """INSERT INTO qr_sklad.user_roles(user_id,role_id)
                   SELECT %s,id FROM qr_sklad.roles WHERE role_key=%s""", (user_id, role))
        conn.execute(
            """INSERT INTO qr_sklad.integration_inbox(id,provider,request_id,event_type,payload,status,attempts,last_error)
               VALUES (%s,'fake-provider',%s,'product.updated','{}','dead_letter',8,'previous provider failure')""",
            (inbox_id, str(inbox_id)))
        conn.execute(
            """INSERT INTO qr_sklad.integration_inbox(id,provider,request_id,event_type,payload,status,attempts,last_error)
               VALUES (%s,'fake-provider',%s,'product.updated','{}','dead_letter',3,'deputy prior failure')""",
            (deputy_inbox_id, str(deputy_inbox_id)))
    with psycopg.connect(DSN) as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT qr_sklad.replay_inbox_dead_letter(%s,%s,%s)", (inbox_id, viewer, "unauthorized test"))
    with psycopg.connect(DSN) as conn:
        replayed = conn.execute("SELECT qr_sklad.replay_inbox_dead_letter(%s,%s,%s)",
                                (inbox_id, admin, "Reviewed previous failure and corrected source")).fetchone()[0]
        status, attempts = conn.execute(
            "SELECT status,attempts FROM qr_sklad.integration_inbox WHERE id=%s", (inbox_id,)
        ).fetchone()
        audit = conn.execute(
            """SELECT count(*) FROM qr_sklad.security_audit
               WHERE actor_user_id=%s AND action='integration.inbox_dlq_replayed'""", (admin,)
        ).fetchone()[0]
    assert replayed == inbox_id
    assert (status, attempts) == ("retry", 0)
    assert audit == 1
    with psycopg.connect(DSN) as conn:
        replayed_by_deputy = conn.execute(
            "SELECT qr_sklad.replay_inbox_dead_letter(%s,%s,%s)",
            (deputy_inbox_id, deputy, "Deputy reviewed and authorized retry"),
        ).fetchone()[0]
        deputy_audit = conn.execute(
            """SELECT details->>'reason' FROM qr_sklad.security_audit
               WHERE actor_user_id=%s AND action='integration.inbox_dlq_replayed'""", (deputy,)
        ).fetchone()[0]
    assert replayed_by_deputy == deputy_inbox_id
    assert deputy_audit == "Deputy reviewed and authorized retry"


def test_dlq_replay_rejects_non_dead_letter_rows():
    admin = uuid.uuid4()
    message_id = uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute("INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES (%s,%s,'DLQ admin')",
                     (admin, f"dlq-admin-nondead-{admin}"))
        conn.execute(
            "INSERT INTO qr_sklad.user_roles(user_id,role_id) SELECT %s,id FROM qr_sklad.roles WHERE role_key='admin'",
            (admin,))
        conn.execute(
            """INSERT INTO qr_sklad.integration_inbox(id,provider,request_id,event_type,payload,status)
               VALUES (%s,'fake-provider',%s,'product.updated','{}','retry')""",
            (message_id, str(message_id)))
    with psycopg.connect(DSN) as conn:
        with pytest.raises(psycopg.errors.RaiseException, match="not found|failed attempt"):
            conn.execute("SELECT qr_sklad.replay_inbox_dead_letter(%s,%s,%s)", (message_id, admin, "Not a dead-letter row"))


def test_reconciliation_detects_reserved_quantity_drift():
    user, product, location, balance = [uuid.uuid4() for _ in range(4)]
    with psycopg.connect(DSN) as conn:
        conn.execute("INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES (%s,%s,'Reconcile test')",
                     (user, f"reconcile-{user}"))
        conn.execute("INSERT INTO qr_sklad.products(id,name,base_unit) VALUES (%s,%s,'pcs')",
                     (product, f"Reconcile product {product}"))
        conn.execute("INSERT INTO qr_sklad.locations(id,location_type,address) VALUES (%s,'receiving',%s)",
                     (location, f"RECON-{location}"))
        conn.execute(
            "INSERT INTO qr_sklad.stock_balances(id,product_id,location_id,quantity,reserved_quantity) VALUES (%s,%s,%s,5,1)",
            (balance, product, location))
    report = run_reconciliation(connect_factory)
    assert any(item["balance_id"] == str(balance)
               for item in report["reservation_balance_mismatches"])


def test_admin_deactivation_revokes_target_sessions():
    admin, target = uuid.uuid4(), uuid.uuid4()
    token_hash = "a" * 64
    with psycopg.connect(DSN) as conn:
        for user_id, login in ((admin, f"deact-admin-{admin}"), (target, f"deact-target-{target}")):
            conn.execute("INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES (%s,%s,'Deactivation test')",
                         (user_id, login))
        conn.execute(
            "INSERT INTO qr_sklad.user_roles(user_id,role_id) SELECT %s,id FROM qr_sklad.roles WHERE role_key='admin'",
            (admin,))
        conn.execute(
            "INSERT INTO qr_sklad.auth_sessions(user_id,token_hash,expires_at) VALUES (%s,%s,now()+interval '1 hour')",
            (target, token_hash))
    app = QRSkaldAPI(connect_factory)
    result = app._deactivate_user({"user_id":admin}, target, "127.0.0.1")
    assert result["active"] is False
    assert result["revoked_sessions"] == 1
    with psycopg.connect(DSN) as conn:
        active = conn.execute("SELECT is_active FROM qr_sklad.app_users WHERE id=%s",
                              (target,)).fetchone()[0]
        revoked = conn.execute("SELECT revoked_at IS NOT NULL FROM qr_sklad.auth_sessions WHERE token_hash=%s",
                               (token_hash,)).fetchone()[0]
    assert active is False
    assert revoked is True


def test_role_change_cannot_remove_last_active_admin_when_inactive_admin_exists():
    active_admin, inactive_admin = uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        for user_id, login, is_active in (
            (active_admin, f"active-admin-{active_admin}", True),
            (inactive_admin, f"inactive-admin-{inactive_admin}", False),
        ):
            conn.execute(
                "INSERT INTO qr_sklad.app_users(id,login,display_name,is_active) VALUES (%s,%s,'Admin guard test',%s)",
                (user_id, login, is_active))
            conn.execute(
                "INSERT INTO qr_sklad.user_roles(user_id,role_id) SELECT %s,id FROM qr_sklad.roles WHERE role_key='admin'",
                (user_id,))
    # Other tests may have seeded administrator accounts in this shared CI database.
    with psycopg.connect(DSN) as conn:
        conn.execute(
            """UPDATE qr_sklad.app_users SET is_active=false
               WHERE id<>%s AND id IN (
                 SELECT ur.user_id FROM qr_sklad.user_roles ur
                 JOIN qr_sklad.roles r ON r.id=ur.role_id WHERE r.role_key='admin'
               )""", (active_admin,))
    app = QRSkaldAPI(connect_factory)
    with pytest.raises(APIError) as error:
        app._set_user_roles({"user_id":active_admin}, active_admin, {"roles":["viewer"]}, "127.0.0.1")
    assert error.value.status == 409
    with psycopg.connect(DSN) as conn:
        roles = conn.execute(
            """SELECT r.role_key FROM qr_sklad.user_roles ur JOIN qr_sklad.roles r ON r.id=ur.role_id
               WHERE ur.user_id=%s""", (active_admin,)).fetchall()
    assert roles == [("admin",)]


def test_runtime_database_roles_are_narrow_and_non_privileged():
    with psycopg.connect(DSN) as conn:
        api = conn.execute(
            "SELECT rolsuper,rolcreatedb,rolcreaterole FROM pg_roles WHERE rolname='qr_sklad_api'"
        ).fetchone()
        worker = conn.execute(
            "SELECT rolsuper,rolcreatedb,rolcreaterole FROM pg_roles WHERE rolname='qr_sklad_worker'"
        ).fetchone()
        api_stock_update = conn.execute(
            "SELECT has_table_privilege('qr_sklad_api','qr_sklad.stock_balances','UPDATE')"
        ).fetchone()[0]
        api_event_update = conn.execute(
            "SELECT has_table_privilege('qr_sklad_api','qr_sklad.stock_events','UPDATE')"
        ).fetchone()[0]
        worker_stock_update = conn.execute(
            "SELECT has_table_privilege('qr_sklad_worker','qr_sklad.stock_balances','UPDATE')"
        ).fetchone()[0]
        api_reject_trigger = conn.execute(
            "SELECT has_function_privilege('qr_sklad_api','qr_sklad.reject_ledger_mutation()','EXECUTE')"
        ).fetchone()[0]
    assert api == (False, False, False)
    assert worker == (False, False, False)
    assert api_stock_update is True
    assert api_event_update is False
    assert worker_stock_update is False
    assert api_reject_trigger is False



def test_login_roles_inherit_only_their_runtime_group_grants():
    api_role_explicit = os.environ.get("QR_SKLAD_API_LOGIN_ROLE")
    worker_role_explicit = os.environ.get("QR_SKLAD_WORKER_LOGIN_ROLE")
    if bool(api_role_explicit) != bool(worker_role_explicit):
        pytest.fail("both QR_SKLAD_API_LOGIN_ROLE and QR_SKLAD_WORKER_LOGIN_ROLE must be set together")
    api_role = api_role_explicit or "qr_sklad_api_login_ci"
    worker_role = worker_role_explicit or "qr_sklad_worker_login_ci"
    with psycopg.connect(DSN) as conn:
        existing = {
            row[0] for row in conn.execute(
                "SELECT rolname FROM pg_roles WHERE rolname = ANY(%s)",
                ([api_role, worker_role],),
            ).fetchall()
        }
        if existing != {api_role, worker_role}:
            message = "configured API/worker login roles are missing"
            if api_role_explicit or worker_role_explicit:
                pytest.fail(message)
            pytest.skip("dedicated API/worker login roles were not provisioned for this environment")

        for role_name, expected_group, expected in (
            (api_role, "qr_sklad_api", {
                "stock_read": True, "stock_update": True, "ledger_update": False,
                "products_read": True, "inbox_claim": False, "reserve_stock": True,
                "schema_create": False,
                "positions_update": True, "groups_update": True, "position_policy_insert": True,
                "position_policy_delete": True, "group_policy_insert": True, "group_policy_delete": True,
                "projects_read": True,
                "plan_versions_read": True,
                "plan_items_read": True,
                "bom_versions_read": True,
                "bom_lines_read": True,
                "projects_insert": True,
                "plan_versions_insert": True,
                "plan_items_insert": True,
                "bom_versions_insert": True,
                "bom_lines_insert": True,
                "plan_versions_update": True,
                "bom_versions_update": True,
                "create_project": True,
                "create_plan_version": True,
                "add_plan_item": True,
                "submit_plan": True,
                "review_plan": True,
                "approve_plan": True,
                "create_bom_version": True,
                "add_bom_line": True,
                "submit_bom": True,
                "review_bom": True,
                "approve_bom": True,
            }),
            (worker_role, "qr_sklad_worker", {
                "stock_read": False, "stock_update": False, "ledger_update": False,
                "products_read": False, "inbox_claim": True, "reserve_stock": False,
                "schema_create": False,
                "positions_update": False, "groups_update": False, "position_policy_insert": False,
                "position_policy_delete": False, "group_policy_insert": False, "group_policy_delete": False,
                "projects_read": False,
                "plan_versions_read": False,
                "plan_items_read": False,
                "bom_versions_read": False,
                "bom_lines_read": False,
                "projects_insert": False,
                "plan_versions_insert": False,
                "plan_items_insert": False,
                "bom_versions_insert": False,
                "bom_lines_insert": False,
                "plan_versions_update": False,
                "bom_versions_update": False,
                "create_project": False,
                "create_plan_version": False,
                "add_plan_item": False,
                "submit_plan": False,
                "review_plan": False,
                "approve_plan": False,
                "create_bom_version": False,
                "add_bom_line": False,
                "submit_bom": False,
                "review_bom": False,
                "approve_bom": False,
            }),
        ):
            role_state = conn.execute(
                """
                SELECT r.rolcanlogin, r.rolinherit, r.rolsuper, r.rolcreatedb,
                       r.rolcreaterole, r.rolreplication, r.rolbypassrls,
                       EXISTS (SELECT 1 FROM pg_namespace n WHERE n.nspowner=r.oid),
                       EXISTS (SELECT 1 FROM pg_class c WHERE c.relowner=r.oid),
                       EXISTS (SELECT 1 FROM pg_proc p WHERE p.proowner=r.oid),
                       EXISTS (SELECT 1 FROM pg_database d
                               WHERE d.datname=current_database() AND d.datdba=r.oid)
                FROM pg_roles r WHERE r.rolname=%s
                """,
                (role_name,),
            ).fetchone()
            assert role_state == (True, True, False, False, False, False, False,
                                  False, False, False, False)

            memberships = conn.execute(
                """
                SELECT granted.rolname
                FROM pg_auth_members m
                JOIN pg_roles member ON member.oid=m.member
                JOIN pg_roles granted ON granted.oid=m.roleid
                WHERE member.rolname=%s
                ORDER BY granted.rolname
                """,
                (role_name,),
            ).fetchall()
            assert memberships == [(expected_group,)]
            group_state = conn.execute(
                """
                SELECT r.rolcanlogin, r.rolinherit, r.rolsuper, r.rolcreatedb,
                       r.rolcreaterole, r.rolreplication, r.rolbypassrls,
                       EXISTS (SELECT 1 FROM pg_namespace n WHERE n.nspowner=r.oid),
                       EXISTS (SELECT 1 FROM pg_class c WHERE c.relowner=r.oid),
                       EXISTS (SELECT 1 FROM pg_proc p WHERE p.proowner=r.oid),
                       EXISTS (SELECT 1 FROM pg_database d
                               WHERE d.datname=current_database() AND d.datdba=r.oid)
                FROM pg_roles r WHERE r.rolname=%s
                """,
                (expected_group,),
            ).fetchone()
            assert group_state == (False, False, False, False, False, False, False,
                                   False, False, False, False)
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
            assert group_members == [(role_name,)]

            conn.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role_name)))
            current_role = conn.execute("SELECT current_user").fetchone()[0]
            assert current_role == role_name
            actual = conn.execute(
                """
                SELECT
                  has_schema_privilege(current_user, 'qr_sklad', 'USAGE'),
                  has_table_privilege(current_user, 'qr_sklad.stock_balances', 'SELECT'),
                  has_table_privilege(current_user, 'qr_sklad.stock_balances', 'UPDATE'),
                  has_table_privilege(current_user, 'qr_sklad.stock_events', 'INSERT'),
                  has_table_privilege(current_user, 'qr_sklad.stock_events', 'UPDATE'),
                  has_table_privilege(current_user, 'qr_sklad.products', 'SELECT'),
                  has_function_privilege(current_user,
                    'qr_sklad.claim_inbox(uuid,integer,interval,text)', 'EXECUTE'),
                  has_function_privilege(current_user,
                    'qr_sklad.claim_outbox(uuid,integer,interval,text)', 'EXECUTE'),
                  has_function_privilege(current_user,
                    'qr_sklad.try_reserve_stock(uuid,numeric)', 'EXECUTE'),
                  has_schema_privilege(current_user, 'qr_sklad', 'CREATE'),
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
            observed = dict(zip(
                ("schema_usage", "stock_read", "stock_update", "stock_event_insert",
                 "ledger_update", "products_read", "inbox_claim", "outbox_claim",
                 "reserve_stock", "schema_create", "positions_update", "groups_update",
                 "position_policy_insert", "position_policy_delete", "group_policy_insert", "group_policy_delete",
                 "projects_read", "plan_versions_read", "plan_items_read", "bom_versions_read", "bom_lines_read",
                 "projects_insert", "plan_versions_insert", "plan_items_insert", "bom_versions_insert", "bom_lines_insert",
                 "plan_versions_update", "bom_versions_update", "create_project", "create_plan_version",
                 "add_plan_item", "submit_plan", "review_plan", "approve_plan", "create_bom_version",
                 "add_bom_line", "submit_bom", "review_bom", "approve_bom"),
                actual,
            ))
            expected.update({
                "schema_usage": True, "stock_event_insert": True,
                "outbox_claim": expected_group == "qr_sklad_worker",
            })
            assert observed == expected
            if role_name == api_role:
                conn.execute("SELECT count(*) FROM qr_sklad.stock_balances").fetchone()
            else:
                conn.execute("SELECT count(*) FROM qr_sklad.integration_inbox").fetchone()
            conn.execute("RESET ROLE")



def test_auth_resolves_position_group_and_user_permission_overrides():
    user = uuid.uuid4()
    token = "position-group-access-test-token-000000000000"
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.app_users(id,login,display_name,password_hash) VALUES (%s,%s,'Access model test',%s)",
            (user, f"access-{user}", _password_hash("correct horse battery staple")))
        conn.execute(
            """INSERT INTO qr_sklad.user_roles(user_id,role_id)
               SELECT %s,id FROM qr_sklad.roles WHERE role_key='viewer'""", (user,))
        conn.execute("INSERT INTO qr_sklad.job_positions(position_key,display_name) VALUES('test_position','Test position') ON CONFLICT DO NOTHING")
        conn.execute("INSERT INTO qr_sklad.functional_groups(group_key,display_name) VALUES('test_group','Test group') ON CONFLICT DO NOTHING")
        conn.execute("INSERT INTO qr_sklad.position_permissions(position_key,permission_key) VALUES('test_position','stock.receive') ON CONFLICT DO NOTHING")
        conn.execute("INSERT INTO qr_sklad.functional_group_permissions(group_key,permission_key) VALUES('test_group','transfer.manage') ON CONFLICT DO NOTHING")
        conn.execute("INSERT INTO qr_sklad.user_position_assignments(user_id,position_key) VALUES(%s,'test_position')", (user,))
        conn.execute("INSERT INTO qr_sklad.user_functional_groups(user_id,group_key) VALUES(%s,'test_group')", (user,))
        conn.execute("INSERT INTO qr_sklad.user_permission_overrides(user_id,permission_key,effect) VALUES(%s,'stock.reserve','grant'),(%s,'stock.read','deny')", (user,user))
        conn.execute("INSERT INTO qr_sklad.auth_sessions(user_id,token_hash,expires_at) VALUES(%s,%s,now()+interval '1 hour')",
                     (user,_token_hash(token)))
    auth = QRSkaldAPI(connect_factory)._auth({"HTTP_AUTHORIZATION":"Bearer "+token}, "127.0.0.1")
    assert "stock.receive" in auth["permissions"]
    assert "transfer.manage" in auth["permissions"]
    assert "stock.reserve" in auth["permissions"]
    assert "stock.read" not in auth["permissions"]
    assert "viewer" in auth["roles"]




def test_auth_stops_granting_permissions_from_deactivated_positions_and_groups():
    user = uuid.uuid4()
    token = f"inactive-policy-{uuid.uuid4()}-token"
    position = f"inactive_position_{uuid.uuid4().hex[:10]}"
    group = f"inactive_group_{uuid.uuid4().hex[:10]}"
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES(%s,%s,'Inactive access policy test')",
            (user, f"inactive-policy-{user}"),
        )
        conn.execute(
            "INSERT INTO qr_sklad.job_positions(position_key,display_name) VALUES(%s,'Temporary position')",
            (position,),
        )
        conn.execute(
            "INSERT INTO qr_sklad.functional_groups(group_key,display_name) VALUES(%s,'Temporary group')",
            (group,),
        )
        conn.execute(
            "INSERT INTO qr_sklad.position_permissions(position_key,permission_key) VALUES(%s,'stock.receive')",
            (position,),
        )
        conn.execute(
            "INSERT INTO qr_sklad.functional_group_permissions(group_key,permission_key) VALUES(%s,'transfer.manage')",
            (group,),
        )
        conn.execute(
            "INSERT INTO qr_sklad.user_position_assignments(user_id,position_key) VALUES(%s,%s)",
            (user, position),
        )
        conn.execute(
            "INSERT INTO qr_sklad.user_functional_groups(user_id,group_key) VALUES(%s,%s)",
            (user, group),
        )
        conn.execute(
            "INSERT INTO qr_sklad.auth_sessions(user_id,token_hash,expires_at) VALUES(%s,%s,now()+interval '1 hour')",
            (user, _token_hash(token)),
        )

    app = QRSkaldAPI(connect_factory)
    environ = {"HTTP_AUTHORIZATION": "Bearer " + token}
    active_auth = app._auth(environ, "127.0.0.1")
    assert {"stock.receive", "transfer.manage"} <= active_auth["permissions"]

    with psycopg.connect(DSN) as conn:
        conn.execute("UPDATE qr_sklad.job_positions SET is_active=false WHERE position_key=%s", (position,))
        conn.execute("UPDATE qr_sklad.functional_groups SET is_active=false WHERE group_key=%s", (group,))

    inactive_auth = app._auth(environ, "127.0.0.1")
    assert "stock.receive" not in inactive_auth["permissions"]
    assert "transfer.manage" not in inactive_auth["permissions"]

def test_access_policy_admin_command_replaces_position_and_group_permissions():
    actor = uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute("INSERT INTO qr_sklad.app_users(id,login,display_name) VALUES(%s,%s,'Policy admin')",
                     (actor, f"policy-admin-{actor}"))
    app = QRSkaldAPI(connect_factory)
    result = app._set_access_policies({"user_id":actor}, {
        "positions":[{"position_key":"test_policy_position","display_name":"Test position",
                      "permission_keys":["stock.receive","stock.reserve"]}],
        "functional_groups":[{"group_key":"test_policy_group","display_name":"Test group",
                              "permission_keys":["transfer.manage"]}],
    }, "127.0.0.1")
    assert result["positions"][0]["permission_keys"] == ["stock.receive","stock.reserve"]
    with psycopg.connect(DSN) as conn:
        pos = conn.execute("SELECT permission_key FROM qr_sklad.position_permissions WHERE position_key='test_policy_position' ORDER BY permission_key").fetchall()
        grp = conn.execute("SELECT permission_key FROM qr_sklad.functional_group_permissions WHERE group_key='test_policy_group'").fetchall()
        audit = conn.execute("SELECT count(*) FROM qr_sklad.security_audit WHERE actor_user_id=%s AND action='admin.access_policies_changed'",(actor,)).fetchone()[0]
    assert pos == [("stock.receive",),("stock.reserve",)]
    assert grp == [("transfer.manage",)]
    assert audit == 1


def test_procurement_privileges_are_api_only():
    tables = ("suppliers","purchase_requests","purchase_request_lines","purchase_orders",
              "purchase_order_lines","purchase_receipts","purchase_receipt_lines","purchase_claims")
    functions = (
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
    with psycopg.connect(DSN) as conn:
        for table in tables:
            assert conn.execute("SELECT has_table_privilege('qr_sklad_api',%s,'SELECT')",
                                (f"qr_sklad.{table}",)).fetchone()[0]
            assert conn.execute("SELECT has_table_privilege('qr_sklad_api',%s,'INSERT')",
                                (f"qr_sklad.{table}",)).fetchone()[0]
            assert not conn.execute("SELECT has_table_privilege('qr_sklad_worker',%s,'SELECT')",
                                    (f"qr_sklad.{table}",)).fetchone()[0]
        for function in functions:
            assert conn.execute("SELECT has_function_privilege('qr_sklad_api',%s,'EXECUTE')",
                                (function,)).fetchone()[0]
            assert not conn.execute("SELECT has_function_privilege('qr_sklad_worker',%s,'EXECUTE')",
                                    (function,)).fetchone()[0]


def test_stock_holds_are_readable_by_api_and_hidden_from_worker():
    with psycopg.connect(DSN) as conn:
        assert conn.execute("SELECT has_table_privilege('qr_sklad_api','qr_sklad.stock_holds','SELECT')").fetchone()[0]
        assert not conn.execute("SELECT has_table_privilege('qr_sklad_worker','qr_sklad.stock_holds','SELECT')").fetchone()[0]
        assert conn.execute("SELECT has_function_privilege('qr_sklad_api','qr_sklad.create_stock_hold(uuid,numeric,text,text,text,uuid)','EXECUTE')").fetchone()[0]
        assert conn.execute("SELECT has_function_privilege('qr_sklad_api','qr_sklad.inspect_stock_hold(uuid,text,text,uuid)','EXECUTE')").fetchone()[0]
        assert not conn.execute("SELECT has_function_privilege('qr_sklad_worker','qr_sklad.create_stock_hold(uuid,numeric,text,text,text,uuid)','EXECUTE')").fetchone()[0]
        assert not conn.execute("SELECT has_function_privilege('qr_sklad_worker','qr_sklad.inspect_stock_hold(uuid,text,text,uuid)','EXECUTE')").fetchone()[0]


def test_emergency_paper_register_is_api_only():
    tables = ("emergency_paper_forms","emergency_paper_entries","emergency_paper_entry_lines")
    functions = (
        "qr_sklad.issue_emergency_paper_form(uuid,text,uuid)",
        "qr_sklad.void_emergency_paper_form(uuid,text,uuid)",
        "qr_sklad.register_emergency_paper_entry(uuid,uuid,text,timestamptz,uuid,uuid,text,text,timestamptz,text,jsonb,uuid)",
    )
    with psycopg.connect(DSN) as conn:
        for table in tables:
            assert conn.execute("SELECT has_table_privilege('qr_sklad_api',%s,'SELECT')",
                                (f"qr_sklad.{table}",)).fetchone()[0]
            assert not conn.execute("SELECT has_table_privilege('qr_sklad_worker',%s,'SELECT')",
                                    (f"qr_sklad.{table}",)).fetchone()[0]
        for function in functions:
            assert conn.execute("SELECT has_function_privilege('qr_sklad_api',%s,'EXECUTE')",
                                (function,)).fetchone()[0]
            assert not conn.execute("SELECT has_function_privilege('qr_sklad_worker',%s,'EXECUTE')",
                                    (function,)).fetchone()[0]


def test_rejected_hold_disposition_is_api_only():
    function = "qr_sklad.dispose_rejected_stock_hold(uuid,text,uuid)"
    with psycopg.connect(DSN) as conn:
        assert conn.execute("SELECT has_function_privilege('qr_sklad_api',%s,'EXECUTE')",(function,)).fetchone()[0]
        assert not conn.execute("SELECT has_function_privilege('qr_sklad_worker',%s,'EXECUTE')",(function,)).fetchone()[0]


def test_project_stock_boxes_are_api_only():
    with psycopg.connect(DSN) as conn:
        assert conn.execute("SELECT has_table_privilege('qr_sklad_api','qr_sklad.project_stock_boxes','SELECT')").fetchone()[0]
        assert not conn.execute("SELECT has_table_privilege('qr_sklad_worker','qr_sklad.project_stock_boxes','SELECT')").fetchone()[0]
        for function in ("qr_sklad.assign_project_stock_box(uuid,uuid,text,uuid)",
                         "qr_sklad.release_project_stock_box(uuid,text,uuid)"):
            assert conn.execute("SELECT has_function_privilege('qr_sklad_api',%s,'EXECUTE')",(function,)).fetchone()[0]
            assert not conn.execute("SELECT has_function_privilege('qr_sklad_worker',%s,'EXECUTE')",(function,)).fetchone()[0]


def test_project_reserve_borrowing_and_calendar_are_api_only():
    tables=("business_calendar","project_replenishment_obligations","project_replenishment_fulfilments")
    functions=(
        "qr_sklad.set_business_calendar_day(date,boolean,text,uuid)",
        "qr_sklad.create_project_reserve_borrowing(uuid,uuid,uuid,numeric,text,uuid)",
        "qr_sklad.record_project_replenishment_fulfilment(uuid,uuid,numeric,uuid,uuid,uuid,uuid)",
    )
    with psycopg.connect(DSN) as conn:
        for table in tables:
            assert conn.execute("SELECT has_table_privilege('qr_sklad_api',%s,'SELECT')",(f"qr_sklad.{table}",)).fetchone()[0]
            assert not conn.execute("SELECT has_table_privilege('qr_sklad_worker',%s,'SELECT')",(f"qr_sklad.{table}",)).fetchone()[0]
        for function in functions:
            assert conn.execute("SELECT has_function_privilege('qr_sklad_api',%s,'EXECUTE')",(function,)).fetchone()[0]
            assert not conn.execute("SELECT has_function_privilege('qr_sklad_worker',%s,'EXECUTE')",(function,)).fetchone()[0]


def test_supplier_activation_function_is_api_only():
    signature="qr_sklad.set_supplier_active(uuid,boolean,text,uuid)"
    with psycopg.connect(DSN) as conn:
        assert conn.execute("SELECT has_function_privilege('qr_sklad_api',%s,'EXECUTE')",(signature,)).fetchone()[0]
        assert not conn.execute("SELECT has_function_privilege('qr_sklad_worker',%s,'EXECUTE')",(signature,)).fetchone()[0]


def test_project_and_bom_draft_edit_functions_are_api_only():
    signatures=(
        "qr_sklad.update_project_plan_item(uuid,integer,text,text,text,integer,date,date,uuid)",
        "qr_sklad.delete_project_plan_item(uuid,text,uuid)",
        "qr_sklad.update_bom_line(uuid,integer,uuid,text,numeric,text,uuid)",
        "qr_sklad.delete_bom_line(uuid,text,uuid)",
    )
    with psycopg.connect(DSN) as conn:
        for signature in signatures:
            assert conn.execute("SELECT has_function_privilege('qr_sklad_api',%s,'EXECUTE')",
                                (signature,)).fetchone()[0]
            assert not conn.execute("SELECT has_function_privilege('qr_sklad_worker',%s,'EXECUTE')",
                                    (signature,)).fetchone()[0]


@pytest.mark.parametrize("session_state", ["revoked", "expired", "inactive_user"])
def test_auth_rejects_revoked_expired_and_inactive_user_sessions(session_state):
    user = uuid.uuid4()
    token = f"invalid-session-{session_state}-{uuid.uuid4()}"
    is_active = session_state != "inactive_user"
    created_at = "now()-interval '2 hours'" if session_state == "expired" else "now()"
    expires_at = "now()-interval '1 hour'" if session_state == "expired" else "now()+interval '1 hour'"
    revoked_at = "now()" if session_state == "revoked" else "NULL"
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.app_users(id,login,display_name,is_active) VALUES(%s,%s,'Session boundary test',%s)",
            (user, f"session-boundary-{user}", is_active),
        )
        conn.execute(
            f"""INSERT INTO qr_sklad.auth_sessions(user_id,token_hash,created_at,expires_at,revoked_at)
                VALUES(%s,%s,{created_at},{expires_at},{revoked_at})""",
            (user, _token_hash(token)),
        )

    with pytest.raises(APIError) as error:
        QRSkaldAPI(connect_factory)._auth(
            {"HTTP_AUTHORIZATION": "Bearer " + token}, "127.0.0.1"
        )
    assert error.value.status == 401
    assert error.value.code == "unauthorized"


@pytest.mark.skipif(
    not DSN or not os.environ.get("QR_SKLAD_API_LOGIN_ROLE"),
    reason="PostgreSQL DSN or API runtime login role is not configured",
)
def test_http_login_me_logout_roundtrip_runs_with_api_runtime_role():
    from psycopg import sql

    runtime_role = os.environ["QR_SKLAD_API_LOGIN_ROLE"]
    user = uuid.uuid4()
    login = f"http-e2e-{user}"
    password = "correct horse battery staple"
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.app_users(id,login,display_name,password_hash) VALUES(%s,%s,'HTTP E2E',%s)",
            (user, login, _password_hash(password)),
        )
        conn.execute(
            "INSERT INTO qr_sklad.user_roles(user_id,role_id) SELECT %s,id FROM qr_sklad.roles WHERE role_key='warehouse_operator'",
            (user,),
        )

    def api_connect(**kwargs):
        conn = psycopg.connect(DSN, **kwargs)
        conn.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(runtime_role)))
        return conn

    app = QRSkaldAPI(api_connect)

    def request(method, path, *, body=None, token=None):
        raw = json.dumps(body or {}).encode()
        environ = {
            "REQUEST_METHOD": method,
            "PATH_INFO": path,
            "QUERY_STRING": "",
            "wsgi.url_scheme": "https",
            "wsgi.input": io.BytesIO(raw),
            "CONTENT_LENGTH": str(len(raw)),
            "REMOTE_ADDR": "127.0.0.1",
        }
        if token:
            environ["HTTP_AUTHORIZATION"] = "Bearer " + token
        captured = {}
        def start_response(status, headers):
            captured["status"] = status
        payload = json.loads(b"".join(app(environ, start_response)))
        return captured["status"], payload

    status, logged_in = request("POST", "/v1/auth/login",
                                body={"login": login, "password": password})
    assert status.startswith("200")
    token = logged_in["access_token"]

    status, profile = request("GET", "/v1/auth/me", token=token)
    assert status.startswith("200")
    assert profile["user_id"] == str(user)
    assert "stock.receive" in profile["permissions"]

    status, logged_out = request("POST", "/v1/auth/logout", token=token)
    assert status.startswith("200")
    assert logged_out == {"logged_out": True}

    status, rejected = request("GET", "/v1/auth/me", token=token)
    assert status.startswith("401")
    assert rejected["error"] == "unauthorized"

    with psycopg.connect(DSN) as conn:
        revoked_at = conn.execute(
            "SELECT revoked_at FROM qr_sklad.auth_sessions WHERE user_id=%s ORDER BY created_at DESC LIMIT 1",
            (user,),
        ).fetchone()[0]
    assert revoked_at is not None



def test_role_assignment_history_is_insert_only_for_api():
    with psycopg.connect(DSN) as conn:
        api = conn.execute(
            """SELECT
                 has_table_privilege('qr_sklad_api','qr_sklad.user_role_events','INSERT'),
                 has_table_privilege('qr_sklad_api','qr_sklad.user_role_events','SELECT'),
                 has_table_privilege('qr_sklad_api','qr_sklad.user_role_events','UPDATE'),
                 has_table_privilege('qr_sklad_api','qr_sklad.user_role_events','DELETE')"""
        ).fetchone()
        worker = conn.execute(
            """SELECT
                 has_table_privilege('qr_sklad_worker','qr_sklad.user_role_events','INSERT'),
                 has_table_privilege('qr_sklad_worker','qr_sklad.user_role_events','SELECT'),
                 has_table_privilege('qr_sklad_worker','qr_sklad.user_role_events','UPDATE'),
                 has_table_privilege('qr_sklad_worker','qr_sklad.user_role_events','DELETE')"""
        ).fetchone()
    assert api == (True, False, False, False)
    assert worker == (False, False, False, False)


def test_authenticated_stock_and_admin_directory_reads_use_real_postgres():
    actor = uuid.uuid4()
    product = uuid.uuid4()
    location = uuid.uuid4()
    balance = uuid.uuid4()
    login = f"read-api-{actor}"
    password = "correct horse battery staple"

    with psycopg.connect(DSN) as conn:
        conn.execute(
            """INSERT INTO qr_sklad.app_users(id,login,display_name,password_hash)
               VALUES (%s,%s,'Read API integration test',%s)""",
            (actor, login, _password_hash(password)),
        )
        conn.execute(
            "INSERT INTO qr_sklad.user_roles(user_id,role_id) SELECT %s,id FROM qr_sklad.roles WHERE role_key='admin'",
            (actor,),
        )
        conn.execute(
            """INSERT INTO qr_sklad.products(id,name,base_unit,quantity_precision)
               VALUES (%s,'Unit test cable','pcs',0)""",
            (product,),
        )
        conn.execute(
            "INSERT INTO qr_sklad.locations(id,location_type,address) VALUES (%s,'receiving','API-UNIT-TEST')",
            (location,),
        )
        conn.execute(
            """INSERT INTO qr_sklad.stock_balances(id,product_id,location_id,quantity,reserved_quantity)
               VALUES (%s,%s,%s,12,2)""",
            (balance, product, location),
        )

    app = QRSkaldAPI(connect_factory)
    session = app._login({"login": login, "password": password}, "127.0.0.1", "pytest")
    token = session["access_token"]

    def call(path):
        environ = {
            "REQUEST_METHOD": "GET",
            "PATH_INFO": path.split("?", 1)[0],
            "QUERY_STRING": path.split("?", 1)[1] if "?" in path else "",
            "wsgi.url_scheme": "https",
            "wsgi.input": io.BytesIO(b""),
            "CONTENT_LENGTH": "0",
            "REMOTE_ADDR": "127.0.0.1",
            "HTTP_AUTHORIZATION": "Bearer " + token,
        }
        captured = {}

        def start_response(status, headers):
            captured["status"] = status

        payload = json.loads(b"".join(app(environ, start_response)))
        return captured["status"], payload

    status, directory = call(f"/v1/admin/users?limit=1&after={uuid.UUID(int=actor.int - 1)}")
    assert status.startswith("200")
    assert len(directory["items"]) == 1
    assert directory["items"][0]["user_id"] == str(actor)
    assert directory["items"][0]["login"] == login
    assert "password_hash" not in directory["items"][0]

    status, stock = call(f"/v1/stock?limit=1&after={uuid.UUID(int=balance.int - 1)}")
    assert status.startswith("200")
    assert len(stock["items"]) == 1
    item = stock["items"][0]
    assert item["id"] == str(balance)
    assert item["product"] == "Unit test cable"
    assert item["quantity"] == "12.000000"
    assert item["reserved_quantity"] == "2.000000"
    assert item["unit"] == "pcs"
    assert item["quantity_precision"] == 0
