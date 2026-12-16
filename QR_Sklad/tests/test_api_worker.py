from __future__ import annotations

import uuid
from datetime import date
from threading import Event
import io
import json
from types import SimpleNamespace

import pytest

from qr_sklad_runtime.api import (
    APIError, QRSkaldAPI, _password_hash, _token_hash, _verify_password,
)
import qr_sklad_runtime.api as api_module
from qr_sklad_runtime.worker import run_custody_overdue_once, run_forever, _webhook_sender, OverdueBatchResult
from qr_sklad_runtime.runtime import WorkerBatchResult
import qr_sklad_runtime.worker as worker_module


def _wsgi(app, *, method="GET", path="/health/live", query="", scheme="http", headers=None, body=b""):
    environ = {
        "REQUEST_METHOD": method, "PATH_INFO": path, "QUERY_STRING": query,
        "wsgi.url_scheme": scheme, "wsgi.input": io.BytesIO(body),
        "CONTENT_LENGTH": str(len(body)), "REMOTE_ADDR": "127.0.0.1",
    }
    for key, value in (headers or {}).items():
        environ[key] = value
    captured = {}
    def start_response(status, response_headers):
        captured["status"] = status
        captured["headers"] = dict(response_headers)
    result = b"".join(app(environ, start_response))
    return captured, json.loads(result)


def test_password_hash_is_salted_and_verifies():
    first = _password_hash("correct horse battery staple")
    second = _password_hash("correct horse battery staple")
    assert first != second
    assert _verify_password("correct horse battery staple", first)
    assert not _verify_password("wrong password", first)
    assert not _verify_password("correct horse battery staple", None)


def test_password_policy_rejects_short_password():
    with pytest.raises(ValueError, match="12"):
        _password_hash("short")


def test_bearer_token_hash_is_stable_and_one_way():
    token = "opaque-random-session-token"
    assert _token_hash(token) == _token_hash(token)
    assert _token_hash(token) != token


def test_liveness_does_not_require_database():
    def no_database(**kwargs):
        raise AssertionError("liveness must not access database")
    app = QRSkaldAPI(no_database)
    response, payload = _wsgi(app)
    assert response["status"].startswith("200")
    assert payload == {"status": "live"}
    assert "X-Request-ID" in response["headers"]


def test_api_rejects_plain_http_before_authentication():
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("must reject before DB access"))
    response, payload = _wsgi(app, method="POST", path="/v1/auth/login",
                              body=b'{"login":"x","password":"y"}')
    assert response["status"].startswith("400")
    assert payload["error"] == "https_required"


def test_worker_rejects_unbounded_batch_without_database():
    with pytest.raises(ValueError, match="between 1 and 500"):
        run_custody_overdue_once(lambda **kwargs: pytest.fail("must validate first"),
                                 actor_user_id="00000000-0000-0000-0000-000000000001",
                                 limit=501)


def test_notification_webhook_requires_https_and_strong_secret():
    with pytest.raises(ValueError, match="HTTPS"):
        _webhook_sender("http://example.invalid/hook", "x" * 40)
    with pytest.raises(ValueError, match="32"):
        _webhook_sender("https://example.invalid/hook", "short")


def test_moysklad_gateway_webhook_signature_and_timestamp_validation():
    import hashlib
    import hmac
    from qr_sklad_integrations.moysklad import (
        WebhookVerificationError, verify_moysklad_gateway_webhook,
    )
    raw = b'{"event_type":"product.updated","id":"provider-1"}'
    timestamp, request_id, secret = "1700000000", "delivery-123", "s" * 40
    signature = hmac.new(secret.encode(), timestamp.encode() + b"." +
                         request_id.encode() + b"." + raw, hashlib.sha256).hexdigest()
    payload = verify_moysklad_gateway_webhook(
        raw_body=raw, timestamp=timestamp, request_id=request_id,
        signature="sha256=" + signature, secret=secret,
        now=1700000000, tolerance_seconds=300,
    )
    assert payload["event_type"] == "product.updated"
    with pytest.raises(WebhookVerificationError, match="replay window"):
        verify_moysklad_gateway_webhook(
            raw_body=raw, timestamp=timestamp, request_id=request_id,
            signature=signature, secret=secret, now=1700001000,
        )
    with pytest.raises(WebhookVerificationError, match="signature"):
        verify_moysklad_gateway_webhook(
            raw_body=raw, timestamp=timestamp, request_id=request_id,
            signature="0" * 64, secret=secret, now=1700000000,
        )


def test_fake_moysklad_adapter_is_deterministic_and_paginated():
    from qr_sklad_integrations.moysklad import FakeMoySkladProvider
    fake = FakeMoySkladProvider({"a": {"id": "a"}, "b": {"id": "b"}, "c": {"id": "c"}})
    assert fake.get_product("b") == {"id": "b"}
    assert [len(page) for page in fake.iter_stock(page_size=2)] == [2, 1]



def test_location_reconciliation_api_requires_authentication(monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("unauthenticated request must not reach database"))
    def reject_auth(environ, ip):
        raise APIError(401, "unauthorized", "authentication required")
    monkeypatch.setattr(app, "_auth", reject_auth)
    response, payload = _wsgi(
        app, path="/v1/admin/reconciliation/locations", scheme="https"
    )
    assert response["status"].startswith("401")
    assert payload["error"] == "unauthorized"


def test_location_reconciliation_api_requires_read_permission(monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("route must not reach database"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": set(), "user_id": "00000000-0000-0000-0000-000000000001"
    })
    monkeypatch.setattr(api_module, "run_location_reconciliation",
                        lambda *args, **kwargs: pytest.fail("permission check must run first"))
    response, payload = _wsgi(
        app, path="/v1/admin/reconciliation/locations", scheme="https"
    )
    assert response["status"].startswith("403")
    assert payload["error"] == "forbidden"


def test_location_reconciliation_api_forwards_filter_and_bounded_limit(monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("report is stubbed"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"integration.reconcile.read"},
        "user_id": "00000000-0000-0000-0000-000000000001",
    })
    calls = []
    expected = {"mode": "read_only_location_tree", "returned": 0, "has_more": False, "items": []}
    def fake_report(connect, *, location_id, sample_limit):
        calls.append((connect, location_id, sample_limit))
        return expected
    monkeypatch.setattr(api_module, "run_location_reconciliation", fake_report)
    location_id = "11111111-1111-4111-8111-111111111111"
    response, payload = _wsgi(
        app, path="/v1/admin/reconciliation/locations",
        query=f"location_id={location_id}&limit=37", scheme="https",
    )
    assert response["status"].startswith("200")
    assert payload == expected
    assert calls == [(app.connect, location_id, 37)]


@pytest.mark.parametrize("query", ["limit=0", "limit=501", "limit=invalid"])
def test_location_reconciliation_api_rejects_invalid_limit(query, monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("invalid limit must be rejected before DB access"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"integration.reconcile.read"},
        "user_id": "00000000-0000-0000-0000-000000000001",
    })
    monkeypatch.setattr(api_module, "run_location_reconciliation",
                        lambda *args, **kwargs: pytest.fail("invalid limit must not run report"))
    response, payload = _wsgi(
        app, path="/v1/admin/reconciliation/locations", query=query, scheme="https"
    )
    assert response["status"].startswith("400")
    assert payload["error"] in {"invalid_limit", "invalid_request"}


def test_location_reconciliation_api_rejects_invalid_location_uuid(monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("UUID validation must happen before DB access"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"integration.reconcile.read"},
        "user_id": "00000000-0000-0000-0000-000000000001",
    })
    response, payload = _wsgi(
        app, path="/v1/admin/reconciliation/locations",
        query="location_id=not-a-uuid", scheme="https"
    )
    assert response["status"].startswith("400")
    assert payload["error"] == "invalid_request"


def test_location_reconciliation_api_defaults_to_all_root_trees(monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("report is stubbed"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"integration.reconcile.read"},
        "user_id": "00000000-0000-0000-0000-000000000001",
    })
    calls = []
    expected = {"mode": "read_only_location_tree", "returned": 1, "has_more": True, "items": [{}]}
    def fake_report(connect, *, location_id, sample_limit):
        calls.append((location_id, sample_limit))
        return expected
    monkeypatch.setattr(api_module, "run_location_reconciliation", fake_report)
    response, payload = _wsgi(
        app, path="/v1/admin/reconciliation/locations", scheme="https"
    )
    assert response["status"].startswith("200")
    assert payload["has_more"] is True
    assert calls == [(None, 200)]


def test_workshop_issue_route_uses_custody_command_and_permission(monkeypatch):
    from types import SimpleNamespace
    import uuid
    actor = str(uuid.uuid4())
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("mocked command must avoid database"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"custody.manage"}, "user_id": actor
    })
    observed = {}
    def issue(connect, **kwargs):
        observed.update(kwargs)
        return SimpleNamespace(response={"custody_id":"c-1","status":"active"}, event_id=None, replayed=False)
    monkeypatch.setattr(api_module, "issue_to_workshop", issue)
    response, payload = _wsgi(app, method="POST", path="/v1/workshop/issues", scheme="https",
        headers={"HTTP_IDEMPOTENCY_KEY":"workshop-issue"},
        body=b'{"workshop_ref":"SHOP-7","purpose_ref":"REPAIR-9","lines":[{"product_id":"p","source_balance_id":"b","quantity":"1"}]}')
    assert response["status"].startswith("200")
    assert observed["workshop_ref"] == "SHOP-7"
    assert observed["purpose_ref"] == "REPAIR-9"
    assert observed["actor_user_id"] == actor


def test_workshop_return_route_uses_custody_command(monkeypatch):
    from types import SimpleNamespace
    import uuid
    actor, custody = str(uuid.uuid4()), str(uuid.uuid4())
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("mocked command must avoid database"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"custody.manage"}, "user_id": actor
    })
    observed = {}
    def returned(connect, **kwargs):
        observed.update(kwargs)
        return SimpleNamespace(response={"status":"partially_returned"}, event_id=None, replayed=False)
    monkeypatch.setattr(api_module, "return_from_workshop", returned)
    response, payload = _wsgi(app, method="POST", path=f"/v1/workshop/{custody}/returns", scheme="https",
        headers={"HTTP_IDEMPOTENCY_KEY":"workshop-return"},
        body=b'{"line_id":"00000000-0000-0000-0000-000000000001","quantity":"1","condition":"good"}')
    assert response["status"].startswith("200")
    assert str(observed["custody_id"]) == custody
    assert observed["condition"] == "good"


def test_transfer_cancel_route_requires_permission_and_calls_domain_command(monkeypatch):
    from types import SimpleNamespace
    import uuid
    actor, transfer = str(uuid.uuid4()), str(uuid.uuid4())
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("mocked command must avoid database"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"transfer.manage"}, "user_id": actor
    })
    observed = {}
    def cancelled(connect, **kwargs):
        observed.update(kwargs)
        return SimpleNamespace(response={"status":"cancelled"}, event_id=None, replayed=False)
    monkeypatch.setattr(api_module, "cancel_draft_transfer", cancelled)
    response, payload = _wsgi(app, method="POST", path=f"/v1/transfers/{transfer}/cancel", scheme="https",
        headers={"HTTP_IDEMPOTENCY_KEY":"cancel-transfer"},
        body=b'{"reason":"Draft entered in error"}')
    assert response["status"].startswith("200")
    assert str(observed["transfer_id"]) == transfer
    assert observed["reason"] == "Draft entered in error"



def test_inventory_recount_route_passes_reason_to_domain_command(monkeypatch):
    from types import SimpleNamespace
    import uuid
    actor, session, line = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("mocked inventory command must avoid database"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"inventory.count"}, "user_id": actor
    })
    observed = {}

    def counted(connect, **kwargs):
        observed.update(kwargs)
        return SimpleNamespace(
            response={"accepted": True, "counted_quantity": "7", "previous_counted_quantity": "8"},
            event_id=None, replayed=False,
        )

    monkeypatch.setattr(api_module, "count_inventory_line", counted)
    response, payload = _wsgi(
        app, method="POST",
        path=f"/v1/inventory/{session}/lines/{line}/count", scheme="https",
        headers={"HTTP_IDEMPOTENCY_KEY": "inventory-recount-api"},
        body=b'{"counted_quantity":"7","reason":"Second physical check"}',
    )
    assert response["status"].startswith("200")
    assert str(observed["session_id"]) == session
    assert str(observed["line_id"]) == line
    assert observed["counted_quantity"] == "7"
    assert observed["reason"] == "Second physical check"


def test_dlq_replay_route_requires_reason_before_database_access(monkeypatch):
    import uuid
    actor, message = str(uuid.uuid4()), str(uuid.uuid4())
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("missing reason must be rejected before database"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"integration.dlq.replay"}, "user_id": actor
    })
    response, payload = _wsgi(app, method="POST",
        path=f"/v1/admin/dlq/inbox/{message}/replay", scheme="https",
        headers={"HTTP_IDEMPOTENCY_KEY":"dlq-missing-reason"}, body=b'{}')
    assert response["status"].startswith("400")
    assert payload["error"] == "replay_reason_required"


def test_transfer_reverse_route_uses_domain_command(monkeypatch):
    from types import SimpleNamespace
    import uuid
    actor, transfer, line = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("mocked command must avoid database"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"transfer.manage"}, "user_id": actor
    })
    observed = {}
    def reversed_line(connect, **kwargs):
        observed.update(kwargs)
        return SimpleNamespace(response={"status":"physically_reversed"}, event_id=None, replayed=False)
    monkeypatch.setattr(api_module, "reverse_transfer_line", reversed_line)
    response, payload = _wsgi(app, method="POST",
        path=f"/v1/transfers/{transfer}/lines/{line}/reverse", scheme="https",
        headers={"HTTP_IDEMPOTENCY_KEY":"reverse-transfer"},
        body=b'{"quantity":"2","reason":"Return physical movement"}')
    assert response["status"].startswith("200")
    assert str(observed["transfer_id"]) == transfer
    assert str(observed["line_id"]) == line
    assert observed["quantity"] == "2"



def test_admin_users_permission_does_not_bypass_unrelated_permissions(monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("forbidden request must not reach database"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"admin.users"},
        "user_id": "00000000-0000-0000-0000-000000000001",
    })
    response, payload = _wsgi(app, path="/v1/stock", scheme="https")
    assert response["status"].startswith("403")
    assert payload["error"] == "forbidden"



def test_admin_user_access_route_requires_admin_permission_and_updates_access(monkeypatch):
    import uuid
    actor, target = str(uuid.uuid4()), str(uuid.uuid4())
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("mocked access update must avoid database"))
    observed = {}
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"admin.users"}, "user_id": actor
    })
    def update(auth, target_id, body, ip):
        observed.update({"target_id":str(target_id),"body":body,"actor":auth["user_id"]})
        return {"user_id":str(target_id),"position_key":body["position_key"],
                "functional_group_keys":body["functional_group_keys"],"permission_overrides":body["permission_overrides"]}
    monkeypatch.setattr(app, "_set_user_access", update)
    response, payload = _wsgi(app, method="PUT", path=f"/v1/admin/users/{target}/access", scheme="https",
        body=b'{"position_key":"warehouse_clerk","functional_group_keys":["warehouse"],"permission_overrides":[{"permission_key":"stock.receive","effect":"grant"}]}')
    assert response["status"].startswith("200")
    assert observed["target_id"] == target
    assert observed["actor"] == actor
    assert payload["position_key"] == "warehouse_clerk"


def test_admin_user_role_grant_and_revoke_routes_are_incremental(monkeypatch):
    actor, target = str(uuid.uuid4()), str(uuid.uuid4())
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("mocked role changes must avoid database"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"admin.users"}, "user_id": actor
    })
    observed = []
    def change(auth, target_id, role_key, action, ip):
        observed.append((str(target_id), role_key, action, auth["user_id"]))
        return {"user_id":str(target_id), "role":role_key, "changed":True,
                "action":"granted" if action=="grant" else "revoked"}
    monkeypatch.setattr(app, "_change_user_role", change)
    response, payload = _wsgi(app, method="POST",
        path=f"/v1/admin/users/{target}/roles/warehouse_operator", scheme="https")
    assert response["status"].startswith("200")
    assert payload["action"] == "granted"
    response, payload = _wsgi(app, method="DELETE",
        path=f"/v1/admin/users/{target}/roles/warehouse_operator", scheme="https")
    assert response["status"].startswith("200")
    assert payload["action"] == "revoked"
    assert observed == [
        (target, "warehouse_operator", "grant", actor),
        (target, "warehouse_operator", "revoke", actor),
    ]


def test_admin_user_role_incremental_routes_reject_without_admin_permission(monkeypatch):
    target = str(uuid.uuid4())
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("authorization must happen before DB access"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"stock.read"}, "user_id": str(uuid.uuid4())
    })
    monkeypatch.setattr(app, "_change_user_role",
        lambda *args, **kwargs: pytest.fail("unauthorized role change must not execute"))
    for method in ("POST", "DELETE"):
        response, payload = _wsgi(app, method=method,
            path=f"/v1/admin/users/{target}/roles/admin", scheme="https")
        assert response["status"].startswith("403")
        assert payload["error"] == "forbidden"


def test_admin_user_access_route_rejects_without_admin_permission(monkeypatch):
    import uuid
    target = str(uuid.uuid4())
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("permission must be checked before DB access"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"stock.read"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })
    monkeypatch.setattr(app, "_set_user_access",
                        lambda *args, **kwargs: pytest.fail("unauthorized access update must not execute"))
    response, payload = _wsgi(app, method="PUT", path=f"/v1/admin/users/{target}/access", scheme="https",
        body=b'{"position_key":null,"functional_group_keys":[],"permission_overrides":[]}')
    assert response["status"].startswith("403")
    assert payload["error"] == "forbidden"



def test_admin_access_policy_route_requires_admin_permission(monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("mocked policy update must avoid database"))
    observed = {}
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"admin.users"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })
    monkeypatch.setattr(app, "_set_access_policies",
        lambda auth, body, ip: observed.update({"body":body}) or {"positions":[],"functional_groups":[]})
    response, payload = _wsgi(app, method="PUT", path="/v1/admin/access-policies", scheme="https",
        body=b'{"positions":[{"position_key":"warehouse_clerk","permission_keys":["stock.receive"]}],"functional_groups":[]}')
    assert response["status"].startswith("200")
    assert observed["body"]["positions"][0]["position_key"] == "warehouse_clerk"


def test_admin_access_policy_route_rejects_without_admin_permission(monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("permission must be checked before DB access"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"stock.read"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })
    monkeypatch.setattr(app, "_set_access_policies",
        lambda *args, **kwargs: pytest.fail("unauthorized policy update must not execute"))
    response, payload = _wsgi(app, method="PUT", path="/v1/admin/access-policies", scheme="https",
        body=b'{"positions":[],"functional_groups":[]}')
    assert response["status"].startswith("403")
    assert payload["error"] == "forbidden"



def test_admin_access_policy_read_route_requires_admin_permission(monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("mocked policy read must avoid database"))
    expected = {"positions":[{"position_key":"warehouse_clerk","permission_keys":["stock.receive"]}],
                "functional_groups":[]}
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"admin.users"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })
    monkeypatch.setattr(app, "_get_access_policies", lambda: expected)
    response, payload = _wsgi(app, method="GET", path="/v1/admin/access-policies", scheme="https")
    assert response["status"].startswith("200")
    assert payload == expected


def test_admin_access_policy_read_route_rejects_without_admin_permission(monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("permission must be checked before database access"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"stock.read"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })
    monkeypatch.setattr(app, "_get_access_policies",
        lambda: pytest.fail("unauthorized policy read must not execute"))
    response, payload = _wsgi(app, method="GET", path="/v1/admin/access-policies", scheme="https")
    assert response["status"].startswith("403")
    assert payload["error"] == "forbidden"



def test_project_create_api_requires_plan_prepare_permission(monkeypatch):
    import uuid
    actor, project = str(uuid.uuid4()), str(uuid.uuid4())
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("stubbed command must avoid database"))
    monkeypatch.setattr(app,"_auth",lambda environ,ip:{"permissions":{"project.plan.prepare"},"user_id":actor})
    observed={}
    def run(**kwargs):
        observed.update(kwargs)
        from types import SimpleNamespace
        return SimpleNamespace(response={"project_id":project},replayed=False,event_id=None)
    monkeypatch.setattr(app,"_run_sql_idempotent",run)
    response,payload=_wsgi(app,method="POST",path="/v1/projects",scheme="https",
        headers={"HTTP_IDEMPOTENCY_KEY":"project-create-1"},
        body=b'{"project_code":"PRJ-1","name":"Project one","description":"test"}')
    assert response["status"].startswith("200")
    assert payload["result"]["project_id"]==project
    assert observed["command_type"]=="project.create.v1"


def test_project_plan_approval_requires_approve_permission(monkeypatch):
    import uuid
    plan=str(uuid.uuid4())
    app=QRSkaldAPI(lambda **kwargs:pytest.fail("permission must be checked before database"))
    monkeypatch.setattr(app,"_auth",lambda environ,ip:{"permissions":{"project.plan.prepare"},"user_id":"00000000-0000-0000-0000-000000000001"})
    monkeypatch.setattr(app,"_run_sql_idempotent",lambda **kwargs:pytest.fail("approve permission missing"))
    response,payload=_wsgi(app,method="POST",path=f"/v1/project-plan-versions/{plan}/approve",scheme="https",
        headers={"HTTP_IDEMPOTENCY_KEY":"plan-approve-1"},body=b'{}')
    assert response["status"].startswith("403")
    assert payload["error"]=="forbidden"


def test_bom_line_api_uses_bom_prepare_permission_and_decimal_quantity(monkeypatch):
    import uuid
    from decimal import Decimal
    actor,bom,product=str(uuid.uuid4()),str(uuid.uuid4()),str(uuid.uuid4())
    app=QRSkaldAPI(lambda **kwargs:pytest.fail("stubbed command must avoid database"))
    monkeypatch.setattr(app,"_auth",lambda environ,ip:{"permissions":{"project.bom.prepare"},"user_id":actor})
    observed={}
    def run(**kwargs):
        observed.update(kwargs)
        from types import SimpleNamespace
        return SimpleNamespace(response={"bom_line_id":"line-1"},replayed=False,event_id=None)
    monkeypatch.setattr(app,"_run_sql_idempotent",run)
    response,payload=_wsgi(app,method="POST",path=f"/v1/bom-versions/{bom}/lines",scheme="https",
        headers={"HTTP_IDEMPOTENCY_KEY":"bom-line-1"},
        body=json.dumps({"line_no":1,"product_id":product,"required_quantity":"2.50","stage_key":"design"}).encode())
    assert response["status"].startswith("200")
    assert observed["params"][4] == Decimal("2.50")


def test_project_read_routes_require_explicit_permission(monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("unauthorized read must not access DB"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": set(), "user_id": "00000000-0000-0000-0000-000000000001"
    })
    response, payload = _wsgi(app, path="/v1/projects", scheme="https")
    assert response["status"].startswith("403")
    assert payload["error"] == "forbidden"


def test_project_list_rejects_unbounded_limit_before_database(monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("invalid limit must not access DB"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"project.read"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })
    response, payload = _wsgi(app, path="/v1/projects", query="limit=101", scheme="https")
    assert response["status"].startswith("400")
    assert payload["error"] == "invalid_limit"


def test_supplier_list_requires_supplier_permission(monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("unauthorized read must not access DB"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"project.read"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })
    response, payload = _wsgi(app, path="/v1/suppliers", scheme="https")
    assert response["status"].startswith("403")
    assert payload["error"] == "forbidden"


def test_project_demand_api_requires_project_read_permission(monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("unauthorized demand must not access database"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": set(), "user_id": "00000000-0000-0000-0000-000000000001"
    })
    response, payload = _wsgi(
        app, path="/v1/projects/00000000-0000-0000-0000-000000000001/demand", scheme="https"
    )
    assert response["status"].startswith("403")
    assert payload["error"] == "forbidden"


def test_stock_hold_routes_require_permissions_before_database_access(monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("unauthorized stock-hold route must not access DB"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": set(), "user_id": "00000000-0000-0000-0000-000000000001"
    })
    response, payload = _wsgi(app, path="/v1/stock-holds", scheme="https")
    assert response["status"].startswith("403")
    assert payload["error"] == "forbidden"


def test_emergency_paper_register_requires_separate_permission(monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("unauthorized paper register must not access DB"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": set(), "user_id": "00000000-0000-0000-0000-000000000001"
    })
    response, payload = _wsgi(app, path="/v1/emergency-paper-forms", scheme="https")
    assert response["status"].startswith("403")
    assert payload["error"] == "forbidden"


def test_supplier_create_api_uses_idempotent_domain_command(monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("supplier create test must not connect to DB"))
    actor = "00000000-0000-0000-0000-000000000001"
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"supplier.manage"}, "user_id": actor
    })
    captured = {}
    def fake_command(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(response={"supplier_id":"00000000-0000-0000-0000-000000000002"},
                               event_id=None,replayed=False)
    monkeypatch.setattr(app, "_run_sql_idempotent", fake_command)
    response, payload = _wsgi(
        app, method="POST", path="/v1/suppliers", scheme="https",
        headers={"HTTP_IDEMPOTENCY_KEY":"supplier-create-1"},
        body=json.dumps({"supplier_code":"SUP-API","name":"API Supplier","notes":"No price terms"}).encode()
    )
    assert response["status"].startswith("200")
    assert payload["result"]["supplier_id"] == "00000000-0000-0000-0000-000000000002"
    assert captured["command_type"] == "supplier.create.v1"
    assert captured["params"][0:3] == ("SUP-API","API Supplier","No price terms")


def test_emergency_paper_form_issue_api_uses_idempotent_domain_command(monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("paper issue test must not connect to DB"))
    actor = "00000000-0000-0000-0000-000000000001"
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"emergency.paper.issue"}, "user_id": actor
    })
    captured = {}
    def fake_command(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(response={"form_id":"00000000-0000-0000-0000-000000000003"},
                               event_id=None,replayed=False)
    monkeypatch.setattr(app, "_run_sql_idempotent", fake_command)
    response, payload = _wsgi(
        app, method="POST", path="/v1/emergency-paper-forms", scheme="https",
        headers={"HTTP_IDEMPOTENCY_KEY":"paper-form-issue-1"},
        body=json.dumps({"issued_to":actor,"reason":"Planned outage kit"}).encode()
    )
    assert response["status"].startswith("200")
    assert payload["result"]["form_id"] == "00000000-0000-0000-0000-000000000003"
    assert captured["command_type"] == "emergency.paper_form.issue.v1"


def test_purchase_receipt_api_requires_procurement_receive_permission(monkeypatch):
    actor = "00000000-0000-0000-0000-000000000001"
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("unauthorized receipt must not access DB"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"procurement.order"}, "user_id": actor
    })
    response, payload = _wsgi(
        app, method="POST",
        path="/v1/purchase-orders/00000000-0000-0000-0000-000000000002/receipts",
        scheme="https",
        headers={"HTTP_IDEMPOTENCY_KEY": "receipt-without-receive-permission"},
        body=b'{"receipt_code":"GRN-1","source_reference":"Delivery note","lines":[]}'
    )
    assert response["status"].startswith("403")
    assert payload["error"] == "forbidden"



@pytest.mark.parametrize(("path", "granted_permissions"), [
    ("/v1/suppliers", {"procurement.order"}),
    ("/v1/suppliers/00000000-0000-0000-0000-000000000002/status", {"procurement.order"}),
    ("/v1/purchase-requests", {"procurement.order"}),
    ("/v1/purchase-requests/00000000-0000-0000-0000-000000000002/lines", {"procurement.order"}),
    ("/v1/purchase-requests/00000000-0000-0000-0000-000000000002/submit", {"procurement.order"}),
    ("/v1/purchase-requests/00000000-0000-0000-0000-000000000002/review", {"procurement.request"}),
    ("/v1/purchase-orders", {"procurement.receive"}),
    ("/v1/purchase-orders/00000000-0000-0000-0000-000000000002/approve", {"procurement.receive"}),
    ("/v1/purchase-orders/00000000-0000-0000-0000-000000000002/receipts", {"procurement.order"}),
    ("/v1/purchase-claims/00000000-0000-0000-0000-000000000002/resolve", {"procurement.receive"}),
])
def test_procurement_mutations_reject_wrong_functional_permission(monkeypatch, path, granted_permissions):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("unauthorized procurement mutation must not access DB"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": granted_permissions, "user_id": "00000000-0000-0000-0000-000000000001"
    })
    response, payload = _wsgi(
        app, method="POST", path=path, scheme="https",
        headers={"HTTP_IDEMPOTENCY_KEY": f"wrong-procurement-role-{path.rsplit('/', 1)[-1]}"},
        body=b"{}",
    )
    assert response["status"].startswith("403")
    assert payload["error"] == "forbidden"

def test_procurement_approval_and_paper_registration_require_distinct_permissions(monkeypatch):
    actor = "00000000-0000-0000-0000-000000000001"
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("denied routes must not access DB"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {"permissions":set(),"user_id":actor})
    response, payload = _wsgi(
        app, method="POST", path=f"/v1/purchase-requests/{actor}/review", scheme="https",
        headers={"HTTP_IDEMPOTENCY_KEY":"review-denied"},
        body=b'{"approved":true,"notes":""}'
    )
    assert response["status"].startswith("403") and payload["error"] == "forbidden"
    response, payload = _wsgi(
        app, method="POST", path=f"/v1/emergency-paper-forms/{actor}/entries", scheme="https",
        headers={"HTTP_IDEMPOTENCY_KEY":"paper-denied"}, body=b'{}'
    )
    assert response["status"].startswith("403") and payload["error"] == "forbidden"


def test_rejected_hold_disposition_requires_dedicated_permission(monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("unauthorized disposition must not access DB"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"stock.hold.manage"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })
    response, payload = _wsgi(
        app, method="POST", path="/v1/stock-holds/00000000-0000-0000-0000-000000000002/dispose",
        scheme="https", headers={"HTTP_IDEMPOTENCY_KEY":"hold-dispose-denied"}, body=b'{"reason":"test"}'
    )
    assert response["status"].startswith("403")
    assert payload["error"] == "forbidden"


def test_project_box_assignment_requires_project_box_permission(monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("unauthorized project box assignment must not access DB"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"project.read"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })
    response, payload = _wsgi(
        app, method="POST", path="/v1/projects/00000000-0000-0000-0000-000000000002/boxes",
        scheme="https", headers={"HTTP_IDEMPOTENCY_KEY":"project-box-permission"},
        body=b'{"location_id":"00000000-0000-0000-0000-000000000003"}'
    )
    assert response["status"].startswith("403")
    assert payload["error"] == "forbidden"


def test_project_reserve_borrowing_requires_dedicated_permission(monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("unauthorized project reserve borrowing must not access DB"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"project.read"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })
    response, payload = _wsgi(
        app, method="POST", path="/v1/project-reserve-borrowings", scheme="https",
        headers={"HTTP_IDEMPOTENCY_KEY":"project-borrow-denied"}, body=b'{}'
    )
    assert response["status"].startswith("403")
    assert payload["error"] == "forbidden"



@pytest.mark.parametrize("path", [
    "/v1/purchase-requests",
    "/v1/purchase-orders",
    "/v1/purchase-claims",
])
def test_procurement_collection_reads_reject_unrelated_permissions_before_database(monkeypatch, path):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("unauthorized procurement list must not access DB"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"project.read"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })
    response, payload = _wsgi(app, path=path, scheme="https")
    assert response["status"].startswith("403")
    assert payload["error"] == "forbidden"


@pytest.mark.parametrize(("path", "permissions"), [
    ("/v1/suppliers", {"supplier.manage"}),
    ("/v1/purchase-requests", {"procurement.request"}),
    ("/v1/purchase-orders", {"procurement.order"}),
    ("/v1/purchase-claims", {"procurement.claim"}),
])
def test_procurement_read_permissions_are_scoped_to_their_workflow(monkeypatch, path, permissions):
    class Result:
        def fetchall(self):
            return []
    class Connection:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def execute(self, query, params=()):
            return Result()

    app = QRSkaldAPI(lambda **kwargs: pytest.fail("fake connection should be used"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": permissions, "user_id": "00000000-0000-0000-0000-000000000001"
    })
    monkeypatch.setattr(app, "connect", lambda: Connection())
    response, payload = _wsgi(app, path=path, scheme="https")
    assert response["status"].startswith("200")
    assert payload["items"] == []

@pytest.mark.parametrize("path", [
    "/v1/purchase-requests/00000000-0000-0000-0000-000000000001",
    "/v1/purchase-orders/00000000-0000-0000-0000-000000000001",
])
def test_procurement_detail_routes_require_read_permissions(monkeypatch,path):
    app=QRSkaldAPI(lambda **kwargs: pytest.fail("unauthorized procurement detail must not access DB"))
    monkeypatch.setattr(app,"_auth",lambda environ,ip:{
        "permissions":{"project.read"},"user_id":"00000000-0000-0000-0000-000000000001"})
    response,payload=_wsgi(app,path=path,scheme="https")
    assert response["status"].startswith("403")
    assert payload["error"]=="forbidden"


@pytest.mark.parametrize("path", [
    "/v1/purchase-orders",
    "/v1/purchase-orders/00000000-0000-0000-0000-000000000001",
])
def test_claim_only_permission_cannot_read_full_purchase_order_history(monkeypatch, path):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("claim-only role must not read full PO history"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"procurement.claim"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })
    response, payload = _wsgi(app, path=path, scheme="https")
    assert response["status"].startswith("403")
    assert payload["error"] == "forbidden"


def test_procurement_receiver_can_read_purchase_order_lines_and_receipt_history(monkeypatch):
    from datetime import datetime, timezone
    from decimal import Decimal

    order_id, request_id, supplier_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    order_line_id, request_line_id, product_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    receipt_id, receipt_line_id, stock_event_id, claim_id = [uuid.uuid4() for _ in range(4)]
    actor = uuid.uuid4()
    now = datetime.now(timezone.utc)

    class Result:
        def __init__(self, one=None, many=None):
            self.one, self.many = one, many or []
        def fetchone(self):
            return self.one
        def fetchall(self):
            return self.many

    class Connection:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def execute(self, query, params=()):
            if "FROM qr_sklad.purchase_orders o" in query and "WHERE o.id=%s" in query:
                return Result((order_id,"PO-1","partially_received",request_id,"REQ-1",
                    supplier_id,"SUP-1","Supplier",actor,now,actor,now))
            if "FROM qr_sklad.purchase_order_lines l" in query:
                return Result(many=[(order_line_id,1,request_line_id,product_id,
                    "SKU-1","Product",Decimal("10"),Decimal("4"),"Line notes")])
            if "FROM qr_sklad.purchase_receipts pr" in query:
                return Result(many=[(receipt_id,"GRN-1","Delivery note",now,actor,now,
                    receipt_line_id,order_line_id,Decimal("5"),Decimal("4"),stock_event_id,
                    "One unit damaged")])
            raise AssertionError(f"unexpected procurement detail query: {query}")

    app = QRSkaldAPI(lambda **kwargs: pytest.fail("fake connection should be used"))
    monkeypatch.setattr(app,"_auth",lambda environ,ip:{
        "permissions":{"procurement.receive"},"user_id":str(actor)})
    monkeypatch.setattr(app,"connect",lambda:Connection())
    response,payload=_wsgi(app,path=f"/v1/purchase-orders/{order_id}",scheme="https")
    assert response["status"].startswith("200")
    assert payload["purchase_order"]["order_code"]=="PO-1"
    assert payload["lines"][0]["id"]==str(order_line_id)
    assert payload["lines"][0]["outstanding_quantity"]=="6"
    assert "claim" not in payload["receipts"][0]["lines"][0]


@pytest.mark.parametrize(("path","permissions"), [
    ("/v1/suppliers", {"procurement.order"}),
    ("/v1/purchase-requests", {"procurement.approve"}),
    ("/v1/purchase-orders", {"procurement.receive"}),
])
def test_procurement_workflow_roles_can_read_records_needed_for_their_tasks(monkeypatch,path,permissions):
    class Result:
        def fetchall(self):
            return []
    class Connection:
        def __enter__(self):
            return self
        def __exit__(self,*args):
            return False
        def execute(self,query,params=()):
            return Result()

    app=QRSkaldAPI(lambda **kwargs: pytest.fail("fake connection should be used"))
    monkeypatch.setattr(app,"_auth",lambda environ,ip:{
        "permissions":permissions,"user_id":"00000000-0000-0000-0000-000000000001"})
    monkeypatch.setattr(app,"connect",lambda:Connection())
    response,payload=_wsgi(app,path=path,scheme="https")
    assert response["status"].startswith("200")
    assert payload["items"]==[]


def test_supplier_status_api_requires_supplier_manage_permission(monkeypatch):
    app=QRSkaldAPI(lambda **kwargs: pytest.fail("unauthorized supplier status change must not access DB"))
    monkeypatch.setattr(app,"_auth",lambda environ,ip:{
        "permissions":{"procurement.order"},"user_id":"00000000-0000-0000-0000-000000000001"})
    response,payload=_wsgi(app,method="POST",
        path="/v1/suppliers/00000000-0000-0000-0000-000000000002/status",scheme="https",
        headers={"HTTP_IDEMPOTENCY_KEY":"supplier-status-denied"},
        body=b'{"is_active":false,"reason":"test"}')
    assert response["status"].startswith("403")
    assert payload["error"]=="forbidden"


def test_supplier_status_api_uses_idempotent_domain_command(monkeypatch):
    actor,supplier=str(uuid.uuid4()),str(uuid.uuid4())
    app=QRSkaldAPI(lambda **kwargs: pytest.fail("supplier status test must not connect to DB"))
    monkeypatch.setattr(app,"_auth",lambda environ,ip:{
        "permissions":{"supplier.manage"},"user_id":actor})
    captured={}
    def run(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(response={"supplier_id":supplier,"is_active":False},replayed=False,event_id=None)
    monkeypatch.setattr(app,"_run_sql_idempotent",run)
    response,payload=_wsgi(app,method="POST",path=f"/v1/suppliers/{supplier}/status",scheme="https",
        headers={"HTTP_IDEMPOTENCY_KEY":"supplier-status-1"},
        body=b'{"is_active":false,"reason":"Supplier suspended after verification"}')
    assert response["status"].startswith("200")
    assert captured["command_type"]=="supplier.status.set.v1"
    assert captured["params"]==(uuid.UUID(supplier),False,"Supplier suspended after verification",actor)


def test_project_plan_item_update_api_is_idempotent_and_parses_dates(monkeypatch):
    actor,item=str(uuid.uuid4()),str(uuid.uuid4())
    app=QRSkaldAPI(lambda **kwargs: pytest.fail("plan edit test must not connect to DB"))
    monkeypatch.setattr(app,"_auth",lambda environ,ip:{
        "permissions":{"project.plan.prepare"},"user_id":actor})
    captured={}
    def run(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(response={"updated":True},replayed=False,event_id=None)
    monkeypatch.setattr(app,"_run_sql_idempotent",run)
    response,payload=_wsgi(app,method="POST",path=f"/v1/project-plan-items/{item}/update",scheme="https",
        headers={"HTTP_IDEMPOTENCY_KEY":"plan-item-update-1"},
        body=b'{"line_no":3,"stage_key":"architecture","title":"Architecture","description":"Revised","sequence_no":4,"planned_start":"2026-02-02","planned_finish":"2026-02-08"}')
    assert response["status"].startswith("200")
    assert captured["command_type"]=="project.plan_item.update.v1"
    assert captured["params"]==(uuid.UUID(item),3,"architecture","Architecture","Revised",4,
        date(2026,2,2),date(2026,2,8),actor)


def test_bom_line_delete_api_uses_bom_prepare_permission(monkeypatch):
    actor,line=str(uuid.uuid4()),str(uuid.uuid4())
    app=QRSkaldAPI(lambda **kwargs: pytest.fail("BOM delete test must not connect to DB"))
    monkeypatch.setattr(app,"_auth",lambda environ,ip:{
        "permissions":{"project.bom.prepare"},"user_id":actor})
    captured={}
    def run(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(response={"deleted":True},replayed=False,event_id=None)
    monkeypatch.setattr(app,"_run_sql_idempotent",run)
    response,payload=_wsgi(app,method="POST",path=f"/v1/bom-lines/{line}/delete",scheme="https",
        headers={"HTTP_IDEMPOTENCY_KEY":"bom-line-delete-1"},
        body=b'{"reason":"Duplicate draft row"}')
    assert response["status"].startswith("200")
    assert captured["command_type"]=="project.bom_line.delete.v1"
    assert captured["params"]==(uuid.UUID(line),"Duplicate draft row",actor)


@pytest.mark.parametrize("path",[
    "/v1/project-plan-items/00000000-0000-0000-0000-000000000001/update",
    "/v1/project-plan-items/00000000-0000-0000-0000-000000000001/delete",
    "/v1/bom-lines/00000000-0000-0000-0000-000000000001/update",
    "/v1/bom-lines/00000000-0000-0000-0000-000000000001/delete",
])
def test_project_and_bom_draft_edit_routes_require_prepare_permissions(monkeypatch,path):
    app=QRSkaldAPI(lambda **kwargs: pytest.fail("unauthorized draft edit must not access DB"))
    monkeypatch.setattr(app,"_auth",lambda environ,ip:{
        "permissions":{"project.read"},"user_id":"00000000-0000-0000-0000-000000000001"})
    response,payload=_wsgi(app,method="POST",path=path,scheme="https",
        headers={"HTTP_IDEMPOTENCY_KEY":"draft-edit-denied"},body=b'{}')
    assert response["status"].startswith("403")
    assert payload["error"]=="forbidden"

@pytest.mark.parametrize("path", [
    "/v1/projects/00000000-0000-0000-0000-000000000001/boxes",
    "/v1/project-plan-versions/00000000-0000-0000-0000-000000000001",
    "/v1/bom-versions/00000000-0000-0000-0000-000000000001",
    "/v1/project-replenishment-obligations",
    "/v1/business-calendar",
    "/v1/purchase-requests/00000000-0000-0000-0000-000000000001",
    "/v1/purchase-orders/00000000-0000-0000-0000-000000000001",
    "/v1/purchase-claims",
    "/v1/emergency-paper-forms",
    "/v1/stock-holds",
    "/v1/stock",
    "/v1/inventory",
    "/v1/inventory/00000000-0000-0000-0000-000000000001",
    "/v1/admin/reconciliation/detail",
    "/v1/admin/reconciliation/locations",
    "/v1/admin/reconciliation",
    "/v1/admin/access-policies",
])
def test_remaining_protected_read_routes_deny_before_database_access(monkeypatch, path):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("unauthorized read must be denied before database access"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": set(), "user_id": "00000000-0000-0000-0000-000000000001"
    })

    response, payload = _wsgi(app, path=path, scheme="https")

    assert response["status"].startswith("403")
    assert payload["error"] == "forbidden"


@pytest.mark.parametrize(("path", "body"), [
    ("/v1/admin/users", {"login": "operator", "display_name": "Operator",
                         "password": "correct horse battery staple", "roles": ["worker"]}),
    ("/v1/admin/users/00000000-0000-0000-0000-000000000001/deactivate", {}),
])
def test_admin_user_mutations_require_admin_permission_before_database_access(monkeypatch, path, body):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("unauthorized admin mutation must not access database"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"stock.read"}, "user_id": "00000000-0000-0000-0000-000000000002"
    })

    response, payload = _wsgi(app, method="POST", path=path, scheme="https", body=json.dumps(body).encode())

    assert response["status"].startswith("403")
    assert payload["error"] == "forbidden"

@pytest.mark.parametrize("permission", [
    "stock.hold.manage",
    "stock.hold.inspect",
    "stock.hold.dispose",
])
def test_stock_hold_queue_is_readable_by_each_assigned_hold_function(monkeypatch, permission):
    class EmptyRowsConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def execute(self, *args, **kwargs):
            return SimpleNamespace(fetchall=lambda: [])

    app = QRSkaldAPI(lambda **kwargs: EmptyRowsConnection())
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {permission}, "user_id": "00000000-0000-0000-0000-000000000001"
    })

    response, payload = _wsgi(app, path="/v1/stock-holds", scheme="https")

    assert response["status"].startswith("200")
    assert payload["items"] == []

def test_emergency_paper_register_lookup_returns_only_minimal_form_identity(monkeypatch):
    form_id = uuid.UUID("00000000-0000-0000-0000-000000000123")

    class LookupConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def execute(self, statement, params):
            assert "SELECT id,form_number,status" in statement
            assert params == (731,)
            return SimpleNamespace(fetchone=lambda: (form_id, 731, "issued"))

    app = QRSkaldAPI(lambda **kwargs: LookupConnection())
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"emergency.paper.register"},
        "user_id": "00000000-0000-0000-0000-000000000001",
    })

    response, payload = _wsgi(
        app, path="/v1/emergency-paper-forms/lookup", query="form_number=731", scheme="https"
    )

    assert response["status"].startswith("200")
    assert payload["form"] == {"id": str(form_id), "form_number": 731, "status": "issued"}
    assert set(payload["form"]) == {"id", "form_number", "status"}


def test_emergency_paper_register_lookup_requires_register_permission_before_database(monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("unauthorized lookup must not access database"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"emergency.paper.issue"},
        "user_id": "00000000-0000-0000-0000-000000000001",
    })

    response, payload = _wsgi(
        app, path="/v1/emergency-paper-forms/lookup", query="form_number=731", scheme="https"
    )

    assert response["status"].startswith("403")
    assert payload["error"] == "forbidden"


@pytest.mark.parametrize("query", [
    "",
    "form_number=",
    "form_number=0",
    "form_number=not-a-number",
    "form_number=1&form_number=2",
    "form_number=9223372036854775808",
])
def test_emergency_paper_register_lookup_rejects_invalid_form_number_before_database(monkeypatch, query):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("invalid form number must not access database"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"emergency.paper.register"},
        "user_id": "00000000-0000-0000-0000-000000000001",
    })

    response, payload = _wsgi(
        app, path="/v1/emergency-paper-forms/lookup", query=query, scheme="https"
    )

    assert response["status"].startswith("400")
    assert payload["error"] == "invalid_form_number"


def test_emergency_paper_register_lookup_returns_not_found_without_exposing_form_details(monkeypatch):
    class MissingLookupConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def execute(self, statement, params):
            return SimpleNamespace(fetchone=lambda: None)

    app = QRSkaldAPI(lambda **kwargs: MissingLookupConnection())
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"emergency.paper.register"},
        "user_id": "00000000-0000-0000-0000-000000000001",
    })

    response, payload = _wsgi(
        app, path="/v1/emergency-paper-forms/lookup", query="form_number=731", scheme="https"
    )

    assert response["status"].startswith("404")
    assert payload["error"] == "paper_form_not_found"

def test_emergency_paper_register_role_cannot_read_sensitive_issue_register(monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("register-only principal must not read full issue register"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"emergency.paper.register"},
        "user_id": "00000000-0000-0000-0000-000000000001",
    })

    response, payload = _wsgi(app, path="/v1/emergency-paper-forms", scheme="https")

    assert response["status"].startswith("403")
    assert payload["error"] == "forbidden"

@pytest.mark.parametrize("permission", ["project.read", "project.reserve.borrow", "project.reserve.replenish"])
def test_project_replenishment_queue_is_readable_by_project_reader_and_replenisher(monkeypatch, permission):
    class EmptyRowsConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def execute(self, *args, **kwargs):
            return SimpleNamespace(fetchall=lambda: [])

    app = QRSkaldAPI(lambda **kwargs: EmptyRowsConnection())
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {permission}, "user_id": "00000000-0000-0000-0000-000000000001"
    })

    response, payload = _wsgi(
        app, path="/v1/project-replenishment-obligations", scheme="https"
    )

    assert response["status"].startswith("200")
    assert payload["items"] == []


def test_project_read_permission_does_not_allow_replenishment_fulfilment(monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("project.read must not authorize replenishment mutation"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"project.read"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })

    response, payload = _wsgi(
        app, method="POST",
        path="/v1/project-replenishment-obligations/00000000-0000-0000-0000-000000000001/fulfil",
        scheme="https", headers={"HTTP_IDEMPOTENCY_KEY": "replenishment-fulfil-denied"},
        body=b"{}",
    )

    assert response["status"].startswith("403")
    assert payload["error"] == "forbidden"

@pytest.mark.parametrize(("path", "permissions"), [
    ("/v1/project-reserve-borrowings", {"project.reserve.replenish"}),
    ("/v1/project-replenishment-obligations/00000000-0000-0000-0000-000000000001/fulfil",
     {"project.reserve.borrow"}),
])
def test_project_reserve_borrow_and_replenish_permissions_are_not_interchangeable(monkeypatch, path, permissions):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("wrong project reserve function must be denied before database"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": permissions, "user_id": "00000000-0000-0000-0000-000000000001"
    })

    response, payload = _wsgi(
        app, method="POST", path=path, scheme="https",
        headers={"HTTP_IDEMPOTENCY_KEY": "project-reserve-wrong-function"},
        body=b"{}",
    )

    assert response["status"].startswith("403")
    assert payload["error"] == "forbidden"

@pytest.mark.parametrize("permission", ["project.read", "project.box.manage"])
def test_project_box_list_is_readable_by_project_reader_and_box_manager(monkeypatch, permission):
    class EmptyRowsConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def execute(self, *args, **kwargs):
            return SimpleNamespace(fetchall=lambda: [])

    app = QRSkaldAPI(lambda **kwargs: EmptyRowsConnection())
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {permission}, "user_id": "00000000-0000-0000-0000-000000000001"
    })

    response, payload = _wsgi(
        app, path="/v1/projects/00000000-0000-0000-0000-000000000002/boxes", scheme="https"
    )

    assert response["status"].startswith("200")
    assert payload["items"] == []

@pytest.mark.parametrize("permission", ["inventory.count", "inventory.review", "inventory.post"])
def test_inventory_session_list_is_readable_by_each_inventory_function(monkeypatch, permission):
    session_id = uuid.UUID("00000000-0000-0000-0000-000000000101")
    starter_id = uuid.UUID("00000000-0000-0000-0000-000000000102")

    class InventoryListConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def execute(self, statement, params):
            assert params == (None, None, 50)
            return SimpleNamespace(fetchall=lambda: [
                (session_id, "counted", starter_id, None, None, None, None,
                 "cycle count", 2, 0, 1)
            ])

    app = QRSkaldAPI(lambda **kwargs: InventoryListConnection())
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {permission}, "user_id": "00000000-0000-0000-0000-000000000001"
    })

    response, payload = _wsgi(app, path="/v1/inventory", scheme="https")

    assert response["status"].startswith("200")
    assert payload["items"][0]["id"] == str(session_id)
    assert payload["items"][0]["discrepancy_line_count"] == 1


@pytest.mark.parametrize("permission", ["inventory.count", "inventory.review", "inventory.post"])
def test_inventory_session_detail_is_readable_by_each_inventory_function(monkeypatch, permission):
    session_id = uuid.UUID("00000000-0000-0000-0000-000000000201")
    starter_id = uuid.UUID("00000000-0000-0000-0000-000000000202")
    line_id = uuid.UUID("00000000-0000-0000-0000-000000000203")
    balance_id = uuid.UUID("00000000-0000-0000-0000-000000000204")
    product_id = uuid.UUID("00000000-0000-0000-0000-000000000205")
    location_id = uuid.UUID("00000000-0000-0000-0000-000000000206")

    class InventoryDetailConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def execute(self, statement, params):
            if "FROM qr_sklad.inventory_sessions" in statement:
                return SimpleNamespace(fetchone=lambda: (
                    session_id, "counted", starter_id, None, None, None, None, "cycle count",
                    None, None, {}, None, None, None
                ))
            assert params == (session_id, None, None, 101)
            return SimpleNamespace(fetchall=lambda: [
                (line_id, 1, balance_id, product_id, "SKU-1", "Widget",
                 location_id, "A-01", 10.0, 9.0, -1.0, starter_id, None, 1, 10.0, True, None, "warning", False)
            ])

    app = QRSkaldAPI(lambda **kwargs: InventoryDetailConnection())
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {permission}, "user_id": "00000000-0000-0000-0000-000000000001"
    })

    response, payload = _wsgi(
        app, path=f"/v1/inventory/{session_id}", scheme="https"
    )

    assert response["status"].startswith("200")
    assert payload["session"]["id"] == str(session_id)
    assert payload["lines"][0]["product"] == "Widget"
    assert payload["lines"][0]["system_quantity"] == "10.000000"
    assert payload["lines"][0]["counted_quantity"] == "9.000000"
    assert payload["lines"][0]["discrepancy"] == "-1.000000"
    assert payload["next_after_line_no"] is None


@pytest.mark.parametrize(("query", "error"), [
    ("limit=101", "invalid_limit"),
    ("status=unknown", "invalid_inventory_status"),
])
def test_inventory_session_list_rejects_invalid_filters_before_database(monkeypatch, query, error):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("invalid inventory filter must not access database"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"inventory.review"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })

    response, payload = _wsgi(app, path="/v1/inventory", query=query, scheme="https")

    assert response["status"].startswith("400")
    assert payload["error"] == error


def test_inventory_session_detail_rejects_invalid_uuid_before_database(monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("invalid inventory session ID must not access database"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"inventory.review"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })

    response, payload = _wsgi(app, path="/v1/inventory/not-a-uuid", scheme="https")

    assert response["status"].startswith("400")
    assert payload["error"] == "invalid_inventory_session_id"


def test_inventory_session_detail_returns_not_found_for_unknown_session(monkeypatch):
    class MissingInventoryConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def execute(self, statement, params):
            return SimpleNamespace(fetchone=lambda: None)

    app = QRSkaldAPI(lambda **kwargs: MissingInventoryConnection())
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"inventory.post"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })

    response, payload = _wsgi(
        app, path="/v1/inventory/00000000-0000-0000-0000-000000000001", scheme="https"
    )

    assert response["status"].startswith("404")
    assert payload["error"] == "inventory_session_not_found"

@pytest.mark.parametrize("query", [
    "limit=201",
    "limit=not-a-number",
    "after_line_no=-1",
    "after_line_no=not-a-number",
])
def test_inventory_session_detail_rejects_invalid_line_cursor_before_database(monkeypatch, query):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("invalid inventory line cursor must not access database"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"inventory.review"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })

    response, payload = _wsgi(
        app, path="/v1/inventory/00000000-0000-0000-0000-000000000001",
        query=query, scheme="https"
    )

    assert response["status"].startswith("400")
    assert payload["error"] == "invalid_inventory_cursor"


def test_inventory_session_detail_uses_bounded_keyset_pagination(monkeypatch):
    session_id = uuid.UUID("00000000-0000-0000-0000-000000000301")
    starter_id = uuid.UUID("00000000-0000-0000-0000-000000000302")

    def line(line_no):
        return (
            uuid.UUID(int=300 + line_no), line_no, uuid.UUID(int=400 + line_no),
            uuid.UUID(int=500 + line_no), f"SKU-{line_no}", f"Product {line_no}",
            uuid.UUID(int=600 + line_no), f"Location {line_no}",
            10.0, 10.0, 0.0, starter_id, None, 1, 0.0, False, None, "info", False,
        )

    class PaginatedInventoryConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def execute(self, statement, params):
            if "FROM qr_sklad.inventory_sessions" in statement:
                return SimpleNamespace(fetchone=lambda: (
                    session_id, "counted", starter_id, None, None, None, None, "cycle count",
                    None, None, {}, None, None, None
                ))
            assert params == (session_id, None, None, 2)
            return SimpleNamespace(fetchall=lambda: [line(1), line(2)])

    app = QRSkaldAPI(lambda **kwargs: PaginatedInventoryConnection())
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"inventory.review"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })

    response, payload = _wsgi(
        app, path=f"/v1/inventory/{session_id}", query="limit=1", scheme="https"
    )

    assert response["status"].startswith("200")
    assert len(payload["lines"]) == 1
    assert payload["lines"][0]["line_no"] == 1
    assert payload["next_after_line_no"] == 1


@pytest.mark.parametrize("permission", ["stock.read", "stock.reserve"])
def test_reservation_list_is_readable_by_reader_and_reserver(monkeypatch, permission):
    reservation_id = uuid.UUID("00000000-0000-0000-0000-000000000401")
    actor_id = uuid.UUID("00000000-0000-0000-0000-000000000402")

    class ReservationListConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def execute(self, statement, params):
            assert params == (None, None, None, None, 51)
            return SimpleNamespace(fetchall=lambda: [
                (reservation_id, "partially_fulfilled", "project", "PRJ-42",
                 actor_id, None, None, 2, 12.0, 5.0)
            ])

    app = QRSkaldAPI(lambda **kwargs: ReservationListConnection())
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {permission}, "user_id": str(actor_id)
    })
    response, payload = _wsgi(app, path="/v1/reservations", scheme="https")
    assert response["status"].startswith("200")
    assert payload["items"][0]["id"] == str(reservation_id)
    assert payload["items"][0]["quantity"] == "12.000000"
    assert payload["items"][0]["remaining_quantity"] == "5.000000"


@pytest.mark.parametrize("permission", ["stock.read", "stock.reserve"])
def test_reservation_detail_is_readable_by_reader_and_reserver(monkeypatch, permission):
    reservation_id = uuid.UUID("00000000-0000-0000-0000-000000000411")
    actor_id = uuid.UUID("00000000-0000-0000-0000-000000000412")
    line_id = uuid.UUID("00000000-0000-0000-0000-000000000413")
    balance_id = uuid.UUID("00000000-0000-0000-0000-000000000414")
    product_id = uuid.UUID("00000000-0000-0000-0000-000000000415")
    location_id = uuid.UUID("00000000-0000-0000-0000-000000000416")

    class ReservationDetailConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def execute(self, statement, params):
            if "FROM qr_sklad.reservations WHERE id=%s" in statement:
                assert params == (reservation_id,)
                return SimpleNamespace(fetchone=lambda: (
                    reservation_id, "active", "project", "PRJ-42", actor_id, None, None
                ))
            assert params == (reservation_id, None, None, 101)
            return SimpleNamespace(fetchall=lambda: [
                (line_id, 1, balance_id, product_id, "SKU-42", "Bearing",
                 location_id, "A-01", None, "good", "A", 8.0, 5.0)
            ])

    app = QRSkaldAPI(lambda **kwargs: ReservationDetailConnection())
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {permission}, "user_id": str(actor_id)
    })
    response, payload = _wsgi(
        app, path=f"/v1/reservations/{reservation_id}", scheme="https"
    )
    assert response["status"].startswith("200")
    assert payload["reservation"]["purpose_ref"] == "PRJ-42"
    assert payload["lines"][0]["product"] == "Bearing"
    assert payload["lines"][0]["quantity"] == "8.000000"
    assert payload["lines"][0]["remaining_quantity"] == "5.000000"


@pytest.mark.parametrize(("query", "error"), [
    ("limit=101", "invalid_limit"),
    ("status=unknown", "invalid_reservation_status"),
    ("after=not-a-uuid", "invalid_reservation_cursor"),
])
def test_reservation_list_rejects_invalid_filters_before_database(monkeypatch, query, error):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("invalid reservation filter must not access database"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"stock.read"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })
    response, payload = _wsgi(app, path="/v1/reservations", query=query, scheme="https")
    assert response["status"].startswith("400")
    assert payload["error"] == error


def test_reservation_detail_rejects_invalid_uuid_before_database(monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("invalid reservation ID must not access database"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"stock.read"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })
    response, payload = _wsgi(app, path="/v1/reservations/not-a-uuid", scheme="https")
    assert response["status"].startswith("400")
    assert payload["error"] == "invalid_reservation_id"


def test_reservation_detail_returns_not_found_for_unknown_id(monkeypatch):
    class MissingReservationConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def execute(self, statement, params):
            return SimpleNamespace(fetchone=lambda: None)

    app = QRSkaldAPI(lambda **kwargs: MissingReservationConnection())
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"stock.read"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })
    response, payload = _wsgi(
        app, path="/v1/reservations/00000000-0000-0000-0000-000000000001", scheme="https"
    )
    assert response["status"].startswith("404")
    assert payload["error"] == "reservation_not_found"


def test_reservation_detail_uses_bounded_line_pagination(monkeypatch):
    reservation_id = uuid.UUID("00000000-0000-0000-0000-000000000421")
    actor_id = uuid.UUID("00000000-0000-0000-0000-000000000422")

    class PaginatedReservationConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def execute(self, statement, params):
            if "FROM qr_sklad.reservations WHERE id=%s" in statement:
                return SimpleNamespace(fetchone=lambda: (
                    reservation_id, "active", "project", None, actor_id, None, None
                ))
            assert params == (reservation_id, None, None, 2)
            def line(number):
                return (
                    uuid.UUID(int=420 + number), number, uuid.UUID(int=430 + number),
                    uuid.UUID(int=440 + number), f"SKU-{number}", f"Product {number}",
                    uuid.UUID(int=450 + number), f"Location {number}", None, "good", "A",
                    10.0, 10.0,
                )
            return SimpleNamespace(fetchall=lambda: [line(1), line(2)])

    app = QRSkaldAPI(lambda **kwargs: PaginatedReservationConnection())
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"stock.read"}, "user_id": str(actor_id)
    })
    response, payload = _wsgi(
        app, path=f"/v1/reservations/{reservation_id}", query="limit=1", scheme="https"
    )
    assert response["status"].startswith("200")
    assert len(payload["lines"]) == 1
    assert payload["lines"][0]["line_no"] == 1
    assert payload["next_after_line_no"] == 1


@pytest.mark.parametrize("path", [
    "/v1/reservations",
    "/v1/reservations/00000000-0000-0000-0000-000000000001",
])
def test_reservation_reads_require_read_or_reserve_permission(monkeypatch, path):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("reservation read without permission must not access database"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": set(), "user_id": "00000000-0000-0000-0000-000000000001"
    })
    response, payload = _wsgi(app, path=path, scheme="https")
    assert response["status"].startswith("403")
    assert payload["error"] == "forbidden"


@pytest.mark.parametrize("permission", ["stock.read", "transfer.manage"])
def test_transfer_list_is_readable_by_stock_reader_and_transfer_manager(monkeypatch, permission):
    transfer_id = uuid.UUID("00000000-0000-0000-0000-000000000501")
    actor_id = uuid.UUID("00000000-0000-0000-0000-000000000502")

    class TransferListConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def execute(self, statement, params):
            assert params == (None, None, None, None, 51)
            return SimpleNamespace(fetchall=lambda: [
                (transfer_id, "partially_received", uuid.UUID(int=503), "WH-A",
                 uuid.UUID(int=504), "WH-B", actor_id, None, None, None,
                 2, 12.0, 10.0, 7.0, 2.0)
            ])

    app = QRSkaldAPI(lambda **kwargs: TransferListConnection())
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {permission}, "user_id": str(actor_id)
    })
    response, payload = _wsgi(app, path="/v1/transfers", scheme="https")
    assert response["status"].startswith("200")
    assert payload["items"][0]["id"] == str(transfer_id)
    assert payload["items"][0]["status"] == "partially_received"
    assert payload["items"][0]["remaining_in_transit"] == "3.000000"
    assert payload["items"][0]["quantity_reversed"] == "2.000000"
    assert payload["items"][0]["available_to_reverse"] == "5.000000"


@pytest.mark.parametrize("permission", ["stock.read", "transfer.manage"])
def test_transfer_detail_is_readable_by_stock_reader_and_transfer_manager(monkeypatch, permission):
    transfer_id = uuid.UUID("00000000-0000-0000-0000-000000000511")
    actor_id = uuid.UUID("00000000-0000-0000-0000-000000000512")
    line_id = uuid.UUID("00000000-0000-0000-0000-000000000513")
    product_id = uuid.UUID("00000000-0000-0000-0000-000000000514")

    class TransferDetailConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def execute(self, statement, params):
            if "WHERE t.id=%s" in statement:
                assert params == (transfer_id,)
                return SimpleNamespace(fetchone=lambda: (
                    transfer_id, "dispatched", uuid.UUID(int=515), "WH-A",
                    uuid.UUID(int=516), "WH-B", uuid.UUID(int=517), "Transit",
                    actor_id, None, None, None
                ))
            assert params == (transfer_id, None, None, 101)
            return SimpleNamespace(fetchall=lambda: [
                (line_id, 1, product_id, "SKU-1", "Valve", 8.0, 8.0, 3.0, 1.0)
            ])

    app = QRSkaldAPI(lambda **kwargs: TransferDetailConnection())
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {permission}, "user_id": str(actor_id)
    })
    response, payload = _wsgi(
        app, path=f"/v1/transfers/{transfer_id}", scheme="https"
    )
    assert response["status"].startswith("200")
    assert payload["transfer"]["transit_location"] == "Transit"
    assert payload["lines"][0]["product"] == "Valve"
    assert payload["lines"][0]["planned_quantity"] == "8.000000"
    assert payload["lines"][0]["remaining_in_transit"] == "5.000000"
    assert payload["lines"][0]["quantity_reversed"] == "1.000000"
    assert payload["lines"][0]["available_to_reverse"] == "2.000000"


@pytest.mark.parametrize(("query", "error"), [
    ("limit=101", "invalid_limit"),
    ("status=unknown", "invalid_transfer_status"),
    ("after=not-a-uuid", "invalid_transfer_cursor"),
])
def test_transfer_list_rejects_invalid_filters_before_database(monkeypatch, query, error):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("invalid transfer filter must not access database"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"stock.read"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })
    response, payload = _wsgi(app, path="/v1/transfers", query=query, scheme="https")
    assert response["status"].startswith("400")
    assert payload["error"] == error


def test_transfer_detail_rejects_invalid_uuid_before_database(monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("invalid transfer ID must not access database"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"stock.read"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })
    response, payload = _wsgi(app, path="/v1/transfers/not-a-uuid", scheme="https")
    assert response["status"].startswith("400")
    assert payload["error"] == "invalid_transfer_id"


def test_transfer_detail_returns_not_found_for_unknown_id(monkeypatch):
    class MissingTransferConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def execute(self, statement, params):
            return SimpleNamespace(fetchone=lambda: None)

    app = QRSkaldAPI(lambda **kwargs: MissingTransferConnection())
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"stock.read"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })
    response, payload = _wsgi(
        app, path="/v1/transfers/00000000-0000-0000-0000-000000000001", scheme="https"
    )
    assert response["status"].startswith("404")
    assert payload["error"] == "transfer_not_found"


@pytest.mark.parametrize("path", [
    "/v1/transfers",
    "/v1/transfers/00000000-0000-0000-0000-000000000001",
])
def test_transfer_reads_require_read_or_manage_permission(monkeypatch, path):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("transfer read without permission must not access database"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": set(), "user_id": "00000000-0000-0000-0000-000000000001"
    })
    response, payload = _wsgi(app, path=path, scheme="https")
    assert response["status"].startswith("403")
    assert payload["error"] == "forbidden"


def test_custody_list_returns_issued_returned_damaged_lost_and_outstanding_quantities(monkeypatch):
    custody_id = uuid.UUID("00000000-0000-0000-0000-000000000601")
    actor_id = uuid.UUID("00000000-0000-0000-0000-000000000602")

    class CustodyListConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def execute(self, statement, params):
            assert params == (None, None, None, None, 51)
            return SimpleNamespace(fetchall=lambda: [
                (custody_id, "partially_returned", "employee", "worker-17",
                 "project", "PRJ-42", actor_id, None, None, None,
                 2, 12.0, 4.0, 2.0, 1.0)
            ])

    app = QRSkaldAPI(lambda **kwargs: CustodyListConnection())
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"custody.manage"}, "user_id": str(actor_id)
    })
    response, payload = _wsgi(app, path="/v1/custody", scheme="https")
    assert response["status"].startswith("200")
    item = payload["items"][0]
    assert item["id"] == str(custody_id)
    assert item["quantity_handed_over"] == "12.000000"
    assert item["quantity_returned"] == "4.000000"
    assert item["quantity_damaged"] == "2.000000"
    assert item["quantity_lost"] == "1.000000"
    assert item["outstanding_quantity"] == "5.000000"


def test_custody_detail_returns_line_level_return_and_loss_breakdown(monkeypatch):
    custody_id = uuid.UUID("00000000-0000-0000-0000-000000000611")
    actor_id = uuid.UUID("00000000-0000-0000-0000-000000000612")
    line_id = uuid.UUID("00000000-0000-0000-0000-000000000613")
    product_id = uuid.UUID("00000000-0000-0000-0000-000000000614")
    balance_id = uuid.UUID("00000000-0000-0000-0000-000000000615")
    location_id = uuid.UUID("00000000-0000-0000-0000-000000000616")

    class CustodyDetailConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def execute(self, statement, params):
            if "FROM qr_sklad.custody_records WHERE id=%s" in statement:
                assert params == (custody_id,)
                return SimpleNamespace(fetchone=lambda: (
                    custody_id, "partially_returned", "employee", "worker-17",
                    "project", "PRJ-42", actor_id, None, None, None
                ))
            assert params == (custody_id, None, None, 101)
            return SimpleNamespace(fetchall=lambda: [
                (line_id, 1, product_id, "SKU-17", "Bearing", balance_id,
                 location_id, "A-01", 10.0, 3.0, 2.0, 1.0)
            ])

    app = QRSkaldAPI(lambda **kwargs: CustodyDetailConnection())
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"custody.manage"}, "user_id": str(actor_id)
    })
    response, payload = _wsgi(app, path=f"/v1/custody/{custody_id}", scheme="https")
    assert response["status"].startswith("200")
    assert payload["custody"]["recipient_ref"] == "worker-17"
    line = payload["lines"][0]
    assert line["product"] == "Bearing"
    assert line["quantity_handed_over"] == "10.000000"
    assert line["quantity_returned"] == "3.000000"
    assert line["quantity_damaged"] == "2.000000"
    assert line["quantity_lost"] == "1.000000"
    assert line["outstanding_quantity"] == "4.000000"


@pytest.mark.parametrize(("query", "error"), [
    ("limit=101", "invalid_limit"),
    ("status=unknown", "invalid_custody_status"),
    ("after=not-a-uuid", "invalid_custody_cursor"),
])
def test_custody_list_rejects_invalid_filters_before_database(monkeypatch, query, error):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("invalid custody filter must not access database"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"custody.manage"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })
    response, payload = _wsgi(app, path="/v1/custody", query=query, scheme="https")
    assert response["status"].startswith("400")
    assert payload["error"] == error


def test_custody_detail_rejects_invalid_uuid_before_database(monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("invalid custody ID must not access database"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"custody.manage"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })
    response, payload = _wsgi(app, path="/v1/custody/not-a-uuid", scheme="https")
    assert response["status"].startswith("400")
    assert payload["error"] == "invalid_custody_id"


def test_custody_detail_returns_not_found_for_unknown_id(monkeypatch):
    class MissingCustodyConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def execute(self, statement, params):
            return SimpleNamespace(fetchone=lambda: None)

    app = QRSkaldAPI(lambda **kwargs: MissingCustodyConnection())
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"custody.manage"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })
    response, payload = _wsgi(
        app, path="/v1/custody/00000000-0000-0000-0000-000000000001", scheme="https"
    )
    assert response["status"].startswith("404")
    assert payload["error"] == "custody_not_found"


def test_custody_reads_require_custody_manage_permission(monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("custody read without permission must not access database"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": set(), "user_id": "00000000-0000-0000-0000-000000000001"
    })
    response, payload = _wsgi(app, path="/v1/custody", scheme="https")
    assert response["status"].startswith("403")
    assert payload["error"] == "forbidden"


def test_custody_detail_uses_bounded_line_pagination(monkeypatch):
    custody_id = uuid.UUID("00000000-0000-0000-0000-000000000621")
    actor_id = uuid.UUID("00000000-0000-0000-0000-000000000622")

    class PaginatedCustodyConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def execute(self, statement, params):
            if "FROM qr_sklad.custody_records WHERE id=%s" in statement:
                return SimpleNamespace(fetchone=lambda: (
                    custody_id, "active", "employee", "worker-17", "other", None,
                    actor_id, None, None, None
                ))
            assert params == (custody_id, None, None, 2)
            def line(number):
                return (
                    uuid.UUID(int=620 + number), number, uuid.UUID(int=630 + number),
                    f"SKU-{number}", f"Product {number}", uuid.UUID(int=640 + number),
                    uuid.UUID(int=650 + number), f"Location {number}", 5.0, 0.0, 0.0, 0.0,
                )
            return SimpleNamespace(fetchall=lambda: [line(1), line(2)])

    app = QRSkaldAPI(lambda **kwargs: PaginatedCustodyConnection())
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"custody.manage"}, "user_id": str(actor_id)
    })
    response, payload = _wsgi(
        app, path=f"/v1/custody/{custody_id}", query="limit=1", scheme="https"
    )
    assert response["status"].startswith("200")
    assert len(payload["lines"]) == 1
    assert payload["lines"][0]["line_no"] == 1
    assert payload["next_after_line_no"] == 1


@pytest.mark.parametrize("path", [
    "/v1/reservations",
    "/v1/reservations/00000000-0000-0000-0000-000000000001/release",
    "/v1/reservations/00000000-0000-0000-0000-000000000001/fulfil",
])
def test_stock_reader_cannot_create_release_or_fulfil_reservations(monkeypatch, path):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("stock.read must not reach reservation mutation"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"stock.read"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })
    response, payload = _wsgi(
        app, method="POST", path=path, scheme="https",
        headers={"HTTP_IDEMPOTENCY_KEY": "read-only-reservation-denial"}, body=b"{}",
    )
    assert response["status"].startswith("403")
    assert payload["error"] == "forbidden"


@pytest.mark.parametrize("path", [
    "/v1/transfers",
    "/v1/transfers/00000000-0000-0000-0000-000000000001/dispatch",
    "/v1/transfers/00000000-0000-0000-0000-000000000001/receive",
    "/v1/transfers/00000000-0000-0000-0000-000000000001/cancel",
    "/v1/transfers/00000000-0000-0000-0000-000000000001/lines/00000000-0000-0000-0000-000000000002/reverse",
])
def test_stock_reader_cannot_create_dispatch_receive_cancel_or_reverse_transfers(monkeypatch, path):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("stock.read must not reach transfer mutation"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"stock.read"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })
    response, payload = _wsgi(
        app, method="POST", path=path, scheme="https",
        headers={"HTTP_IDEMPOTENCY_KEY": "read-only-transfer-denial"}, body=b"{}",
    )
    assert response["status"].startswith("403")
    assert payload["error"] == "forbidden"


def test_readiness_requires_database_and_returns_ready():
    class Cursor:
        def execute(self, sql):
            assert sql == "SELECT 1"
    class Connection:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def execute(self, sql):
            assert sql == "SELECT 1"
            return Cursor()
    app = QRSkaldAPI(lambda **kwargs: Connection())
    response, payload = _wsgi(app, path="/health/ready", scheme="http")
    assert response["status"].startswith("200")
    assert payload == {"status": "ready"}


def test_readiness_fails_closed_when_database_is_unavailable():
    app = QRSkaldAPI(lambda **kwargs: (_ for _ in ()).throw(ConnectionError("database offline")))
    response, payload = _wsgi(app, path="/health/ready", scheme="http")
    assert response["status"].startswith("500")
    assert payload == {"error": "internal_error", "message": "internal server error"}


def test_metrics_endpoint_is_hidden_without_valid_bearer_token(monkeypatch):
    monkeypatch.delenv("QR_SKLAD_METRICS_TOKEN", raising=False)
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("metrics must reject before DB access"))
    response, payload = _wsgi(app, path="/metrics", scheme="https",
                              headers={"HTTP_AUTHORIZATION": "Bearer not-a-token"})
    assert response["status"].startswith("404")
    assert payload["error"] == "not_found"


def test_create_app_requires_database_dsn(monkeypatch):
    monkeypatch.delenv("QR_SKLAD_DSN", raising=False)
    with pytest.raises(RuntimeError, match="QR_SKLAD_DSN"):
        api_module.create_app()


def test_worker_forever_rejects_invalid_poll_interval_before_database():
    from threading import Event
    from qr_sklad_runtime.worker import run_forever
    with pytest.raises(ValueError, match="poll interval"):
        run_forever(dsn="postgresql://invalid", actor_user_id=uuid.uuid4(),
                    stop=Event(), interval_seconds=0.1)


def test_worker_webhook_sender_rejects_wrong_provider_without_network():
    sender = _webhook_sender("https://example.invalid/notify", "s" * 40)
    with pytest.raises(ValueError, match="provider"):
        sender({"provider": "moysklad", "id": uuid.uuid4(),
                "event_id": uuid.uuid4(), "message_type": "test", "payload": {}})

def test_worker_run_forever_finishes_current_batch_and_honors_stop_signal(monkeypatch):
    stop = Event()
    calls = []

    def overdue(connect, **kwargs):
        calls.append("overdue")
        stop.set()
        return OverdueBatchResult(scanned=1, marked_overdue=1, notifications_enqueued=1)

    def inbox(connect, **kwargs):
        calls.append("inbox")
        return WorkerBatchResult(claimed=1, succeeded=1)

    monkeypatch.setattr(worker_module, "run_custody_overdue_once", overdue)
    monkeypatch.setattr(worker_module, "run_moysklad_inbox_once", inbox)

    run_forever(
        dsn="unused-test-dsn",
        actor_user_id=uuid.uuid4(),
        stop=stop,
        interval_seconds=0.5,
        batch_limit=5,
    )

    assert calls == ["overdue", "inbox"]



def test_http_rejects_malformed_json_before_database():
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("malformed JSON must fail before DB access"))
    response, payload = _wsgi(
        app, method="POST", path="/v1/auth/login", scheme="https", body=b"{"
    )
    assert response["status"].startswith("400")
    assert payload["error"] == "invalid_json"


def test_http_rejects_non_object_json_before_database():
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("non-object JSON must fail before DB access"))
    response, payload = _wsgi(
        app, method="POST", path="/v1/auth/login", scheme="https", body=b"[]"
    )
    assert response["status"].startswith("400")
    assert payload["error"] == "invalid_json"


def test_http_rejects_invalid_content_length_before_database():
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("invalid content length must fail before DB access"))
    response, payload = _wsgi(
        app, method="POST", path="/v1/auth/login", scheme="https",
        headers={"CONTENT_LENGTH": "not-a-number"}, body=b"{}",
    )
    assert response["status"].startswith("400")
    assert payload["error"] == "invalid_content_length"


def test_http_rejects_oversized_body_before_database():
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("oversized body must fail before DB access"))
    body = b"x" * (api_module.MAX_BODY_BYTES + 1)
    response, payload = _wsgi(
        app, method="POST", path="/v1/auth/login", scheme="https", body=body,
    )
    assert response["status"].startswith("413")
    assert payload["error"] == "payload_too_large"


def test_http_response_has_security_headers_and_normalized_request_id():
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("liveness must not access DB"))
    response, payload = _wsgi(
        app, path="/health/live", headers={"HTTP_X_REQUEST_ID": "not-a-uuid"},
    )
    assert response["status"].startswith("200")
    assert payload == {"status": "live"}
    request_id = uuid.UUID(response["headers"]["X-Request-ID"])
    assert str(request_id) == response["headers"]["X-Request-ID"]
    assert response["headers"]["Cache-Control"] == "no-store"
    assert response["headers"]["X-Content-Type-Options"] == "nosniff"
    assert response["headers"]["Content-Type"] == "application/json; charset=utf-8"


def test_http_response_preserves_valid_request_id():
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("liveness must not access DB"))
    request_id = "11111111-1111-4111-8111-111111111111"
    response, _ = _wsgi(
        app, path="/health/live", headers={"HTTP_X_REQUEST_ID": request_id},
    )
    assert response["headers"]["X-Request-ID"] == request_id



def test_http_rejects_truncated_body_before_database():
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("truncated body must fail before DB access"))
    response, payload = _wsgi(
        app, method="POST", path="/v1/auth/login", scheme="https",
        headers={"CONTENT_LENGTH": "4"}, body=b"{}",
    )
    assert response["status"].startswith("400")
    assert payload == {
        "error": "incomplete_body",
        "message": "request body is shorter than Content-Length",
    }


@pytest.mark.parametrize("length", ["-1", "-100"])
def test_http_rejects_negative_content_length_before_database(length):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("negative content length must fail before DB access"))
    response, payload = _wsgi(
        app, method="POST", path="/v1/auth/login", scheme="https",
        headers={"CONTENT_LENGTH": length}, body=b"{}",
    )
    assert response["status"].startswith("413")
    assert payload["error"] == "payload_too_large"


def test_http_rejects_non_utf8_json_before_database():
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("invalid UTF-8 must fail before DB access"))
    response, payload = _wsgi(
        app, method="POST", path="/v1/auth/login", scheme="https",
        body=b'{"login":"' + bytes([255]) + b'"}',
    )
    assert response["status"].startswith("400")
    assert payload["error"] == "invalid_json"


def test_worker_webhook_sender_signs_exact_payload_and_uses_outbox_idempotency(monkeypatch):
    import hashlib
    import hmac
    import json

    captured = {}
    class Response:
        status = 202
        def __enter__(self): return self
        def __exit__(self, *args): return False

    def fake_urlopen(request, timeout):
        captured["request"] = request
        captured["timeout"] = timeout
        return Response()

    monkeypatch.setattr(worker_module, "urlopen", fake_urlopen)
    secret = "webhook-test-secret-" + "x" * 32
    row_id = uuid.UUID("11111111-1111-4111-8111-111111111111")
    event_id = uuid.UUID("22222222-2222-4222-8222-222222222222")
    row = {
        "id": row_id, "event_id": event_id, "provider": "internal_notifications",
        "message_type": "custody.overdue", "payload": {"custody_id": "c-1"},
    }
    _webhook_sender("https://notify.example.invalid/hook", secret, timeout_seconds=3.5)(row)

    request = captured["request"]
    body = request.data
    timestamp = request.get_header("X-qr-sklad-timestamp")
    signature = request.get_header("X-qr-sklad-signature")
    expected = hmac.new(
        secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256
    ).hexdigest()
    assert request.get_method() == "POST"
    assert request.full_url == "https://notify.example.invalid/hook"
    assert request.get_header("Content-type") == "application/json"
    assert request.get_header("Idempotency-key") == str(row_id)
    assert signature == "sha256=" + expected
    assert json.loads(body) == {
        "id": str(row_id), "event_id": str(event_id),
        "message_type": "custody.overdue", "payload": {"custody_id": "c-1"},
    }
    assert captured["timeout"] == 3.5


def test_worker_webhook_sender_redacts_transport_exception_details(monkeypatch):
    from urllib.error import URLError
    secret = "do-not-leak-this-webhook-secret"
    def fail_urlopen(*args, **kwargs):
        raise URLError(secret)
    monkeypatch.setattr(worker_module, "urlopen", fail_urlopen)
    sender = _webhook_sender("https://notify.example.invalid/hook", "s" * 40)
    with pytest.raises(RuntimeError) as exc:
        sender({
            "id": uuid.uuid4(), "event_id": uuid.uuid4(),
            "provider": "internal_notifications", "message_type": "test", "payload": {},
        })
    assert "URLError" in str(exc.value)
    assert secret not in str(exc.value)


def test_moysklad_webhook_api_accepts_duplicate_delivery_without_auth(monkeypatch):
    import hashlib
    import hmac
    import qr_sklad_integrations.moysklad as moysklad_module

    raw = b'{"event_type":"product.updated","id":"external-17"}'
    timestamp = "1700000000"
    request_id = "gateway-delivery-17"
    secret = "moysklad-gateway-secret-" + "x" * 32
    signature = hmac.new(
        secret.encode(), timestamp.encode() + b"." + request_id.encode() + b"." + raw,
        hashlib.sha256,
    ).hexdigest()
    statements = []

    class Connection:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def execute(self, sql, params=()):
            statements.append((sql, params))
            if "INSERT INTO qr_sklad.integration_inbox" in sql:
                return SimpleNamespace(fetchone=lambda: None)
            return SimpleNamespace(fetchone=lambda: None)

    monkeypatch.setenv("QR_SKLAD_MOYSKLAD_WEBHOOK_SECRET", secret)
    monkeypatch.setattr(moysklad_module.time, "time", lambda: 1700000000)
    app = QRSkaldAPI(lambda **kwargs: Connection())
    response, payload = _wsgi(
        app, method="POST", path="/v1/integrations/moysklad/webhook", scheme="https",
        headers={
            "HTTP_X_MOY_SKLAD_TIMESTAMP": timestamp,
            "HTTP_X_MOY_SKLAD_REQUEST_ID": request_id,
            "HTTP_X_MOY_SKLAD_SIGNATURE": "sha256=" + signature,
            "CONTENT_LENGTH": str(len(raw)),
        }, body=raw,
    )
    assert response["status"].startswith("202")
    assert payload == {"accepted": True, "duplicate": True}
    assert len(statements) == 2
    assert statements[1][1][1] == "integration.webhook_received"


def test_moysklad_webhook_api_rejects_invalid_signature_before_database(monkeypatch):
    raw = b'{"event_type":"product.updated"}'
    monkeypatch.setenv("QR_SKLAD_MOYSKLAD_WEBHOOK_SECRET", "moysklad-secret-" + "x" * 32)
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("invalid signature must not reach database"))
    response, payload = _wsgi(
        app, method="POST", path="/v1/integrations/moysklad/webhook", scheme="https",
        headers={
            "HTTP_X_MOY_SKLAD_TIMESTAMP": "1700000000",
            "HTTP_X_MOY_SKLAD_REQUEST_ID": "bad-signature",
            "HTTP_X_MOY_SKLAD_SIGNATURE": "sha256=" + "0" * 64,
        }, body=raw,
    )
    assert response["status"].startswith("401")
    assert payload["error"] == "invalid_webhook"



def test_metrics_success_response_is_valid_prometheus_text_with_newlines(monkeypatch):
    monkeypatch.setenv("QR_SKLAD_METRICS_TOKEN", "metrics-test-token")

    class Connection:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def execute(self, statement, params=()):
            if "integration_inbox GROUP BY status" in statement:
                return SimpleNamespace(fetchall=lambda: [("pending", 3)])
            if "integration_outbox GROUP BY status" in statement:
                return SimpleNamespace(fetchall=lambda: [("sent", 2)])
            if "status='overdue'" in statement:
                return SimpleNamespace(fetchone=lambda: (4,))
            if "lease_until<=now()" in statement:
                return SimpleNamespace(fetchone=lambda: (1,))
            raise AssertionError("unexpected metrics query: " + statement)

    app = QRSkaldAPI(lambda **kwargs: Connection())
    captured = {}
    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = dict(headers)
    body = b"".join(app({
        "REQUEST_METHOD": "GET", "PATH_INFO": "/metrics", "QUERY_STRING": "",
        "wsgi.url_scheme": "https", "wsgi.input": io.BytesIO(b""),
        "CONTENT_LENGTH": "0", "REMOTE_ADDR": "127.0.0.1",
        "HTTP_AUTHORIZATION": "Bearer metrics-test-token",
    }, start_response))

    text = body.decode("utf-8")
    assert captured["status"].startswith("200")
    assert captured["headers"]["Content-Type"] == "text/plain; version=0.0.4; charset=utf-8"
    assert captured["headers"]["Cache-Control"] == "no-store"
    assert int(captured["headers"]["Content-Length"]) == len(body)
    assert text.endswith("\n")
    assert "\\n" not in text
    assert "qr_sklad_custody_overdue 4\n" in text
    assert 'qr_sklad_inbox_messages{status="pending"} 3\n' in text
    assert 'qr_sklad_outbox_messages{status="sent"} 2\n' in text


@pytest.mark.parametrize("path,method,body", [
    ("/health/live", "GET", b""),
    ("/v1/auth/login", "POST", b"not-json"),
])
def test_json_http_error_and_success_responses_have_exact_content_length(path, method, body):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("request should not need database"))
    captured = {}
    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = dict(headers)
    response_body = b"".join(app({
        "REQUEST_METHOD": method, "PATH_INFO": path, "QUERY_STRING": "",
        "wsgi.url_scheme": "https", "wsgi.input": io.BytesIO(body),
        "CONTENT_LENGTH": str(len(body)), "REMOTE_ADDR": "127.0.0.1",
    }, start_response))
    assert int(captured["headers"]["Content-Length"]) == len(response_body)
    assert captured["headers"]["Content-Type"] == "application/json; charset=utf-8"
    assert captured["headers"]["Cache-Control"] == "no-store"
    assert captured["headers"]["X-Content-Type-Options"] == "nosniff"



@pytest.mark.parametrize(("failure", "expected_status", "expected_code", "expected_message"), [
    (api_module.CommandValidationError("domain rejected"), 422, "validation_error", "domain rejected"),
    (api_module.IdempotencyInProgress("key is processing"), 409, "idempotency_in_progress",
     "key is processing"),
    (api_module.psycopg.Error("constraint detail"), 409, "operation_conflict",
     "operation rejected by database constraints"),
    (RuntimeError("sensitive internal detail"), 500, "internal_error", "internal server error"),
])
def test_http_normalizes_domain_database_and_internal_exceptions(
    failure, expected_status, expected_code, expected_message
):
    app = QRSkaldAPI(lambda **kwargs: (_ for _ in ()).throw(failure))
    captured = {}
    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = dict(headers)
    body = b"".join(app({
        "REQUEST_METHOD": "GET", "PATH_INFO": "/health/ready", "QUERY_STRING": "",
        "wsgi.url_scheme": "http", "wsgi.input": io.BytesIO(b""),
        "CONTENT_LENGTH": "0", "REMOTE_ADDR": "127.0.0.1",
    }, start_response))
    payload = json.loads(body)
    assert int(captured["status"].split()[0]) == expected_status
    assert payload == {"error": expected_code, "message": expected_message}
    assert int(captured["headers"]["Content-Length"]) == len(body)
    assert captured["headers"]["Content-Type"] == "application/json; charset=utf-8"
    assert captured["headers"]["Cache-Control"] == "no-store"
    assert captured["headers"]["X-Content-Type-Options"] == "nosniff"
    assert str(uuid.UUID(captured["headers"]["X-Request-ID"])) == captured["headers"]["X-Request-ID"]


def test_http_authentication_error_uses_common_error_envelope():
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("auth rejection must not access database"))
    def reject_auth(environ, ip):
        raise APIError(401, "unauthorized", "authentication required")
    app._auth = reject_auth
    response, payload = _wsgi(app, path="/v1/auth/me", scheme="https")
    assert response["status"].startswith("401")
    assert payload == {"error": "unauthorized", "message": "authentication required"}


def test_http_unknown_route_uses_common_error_envelope():
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("unknown route must not access database"))
    app._auth = lambda environ, ip: {
        "permissions": set(), "user_id": "00000000-0000-0000-0000-000000000001"
    }
    response, payload = _wsgi(app, path="/v1/not-a-real-route", scheme="https")
    assert response["status"].startswith("404")
    assert payload == {"error": "not_found", "message": "route not found"}


def test_admin_user_directory_requires_admin_users_permission(monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("forbidden request must not access the database"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": set(), "user_id": "00000000-0000-0000-0000-000000000001"
    })
    response, payload = _wsgi(app, path="/v1/admin/users", scheme="https")
    assert response["status"].startswith("403")
    assert payload["error"] == "forbidden"


def test_admin_user_directory_returns_safe_fields_and_cursor(monkeypatch):
    from datetime import datetime, timezone

    first_id = uuid.UUID("11111111-1111-4111-8111-111111111111")
    second_id = uuid.UUID("22222222-2222-4222-8222-222222222222")
    created_at = datetime(2026, 12, 13, tzinfo=timezone.utc)

    class FakeResult:
        def fetchall(self):
            return [
                (first_id, "operator.one", "Operator One", True, created_at, ["warehouse_operator"]),
                (second_id, "operator.two", "Operator Two", False, created_at, ["viewer"]),
            ]

    class FakeConnection:
        def __init__(self):
            self.statement = ""
            self.params = None

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, statement, params):
            self.statement, self.params = statement, params
            return FakeResult()

    connection = FakeConnection()
    app = QRSkaldAPI(lambda **kwargs: connection)
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"admin.users"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })

    response, payload = _wsgi(
        app, path="/v1/admin/users", query="limit=1", scheme="https"
    )

    assert response["status"].startswith("200")
    assert payload["items"] == [{
        "user_id": str(first_id),
        "login": "operator.one",
        "display_name": "Operator One",
        "is_active": True,
        "created_at": created_at.isoformat(),
        "roles": ["warehouse_operator"],
    }]
    assert payload["next_cursor"] == str(first_id)
    assert "password_hash" not in connection.statement
    assert "token_hash" not in connection.statement
    assert connection.params == (None, None, 2)


@pytest.mark.parametrize("query", ["limit=0", "limit=201", "limit=nope", "after=not-a-uuid"])
def test_admin_user_directory_rejects_invalid_pagination_before_database(query, monkeypatch):
    app = QRSkaldAPI(lambda **kwargs: pytest.fail("invalid pagination must not access the database"))
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"admin.users"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })
    response, payload = _wsgi(app, path="/v1/admin/users", query=query, scheme="https")
    assert response["status"].startswith("400")
    assert payload["error"] in {"invalid_limit", "invalid_cursor"}


def test_stock_list_includes_base_unit_and_keyset_cursor(monkeypatch):
    from decimal import Decimal

    first_id = uuid.UUID("11111111-1111-4111-8111-111111111111")
    second_id = uuid.UUID("22222222-2222-4222-8222-222222222222")
    product_id = uuid.UUID("33333333-3333-4333-8333-333333333333")
    location_id = uuid.UUID("44444444-4444-4444-8444-444444444444")

    class FakeResult:
        def fetchall(self):
            return [
                (first_id, product_id, "P-001", "Кабель", location_id, "A-01",
                 None, "good", "A", Decimal("12"), Decimal("2"), "pcs", 0),
                (second_id, product_id, "P-001", "Кабель", location_id, "A-02",
                 None, "good", "A", Decimal("8"), Decimal("1"), "pcs", 0),
            ]

    class FakeConnection:
        def __init__(self):
            self.statement = ""
            self.params = None

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, statement, params):
            self.statement, self.params = statement, params
            return FakeResult()

    connection = FakeConnection()
    app = QRSkaldAPI(lambda **kwargs: connection)
    monkeypatch.setattr(app, "_auth", lambda environ, ip: {
        "permissions": {"stock.read"}, "user_id": "00000000-0000-0000-0000-000000000001"
    })

    response, payload = _wsgi(app, path="/v1/stock", query="limit=1", scheme="https")

    assert response["status"].startswith("200")
    assert payload["items"] == [{
        "id": str(first_id),
        "product_id": str(product_id),
        "internal_code": "P-001",
        "product": "Кабель",
        "location_id": str(location_id),
        "location": "A-01",
        "lot_id": None,
        "quality_status": "good",
        "section_code": "A",
        "quantity": "12",
        "reserved_quantity": "2",
        "unit": "pcs",
        "quantity_precision": 0,
    }]
    assert payload["next_cursor"] == str(first_id)
    assert "p.base_unit" in connection.statement
    assert connection.params == (None, None, 2)
