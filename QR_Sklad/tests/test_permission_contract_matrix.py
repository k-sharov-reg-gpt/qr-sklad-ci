from __future__ import annotations

import io
import json
import uuid

import yaml

from qr_sklad_runtime.api import QRSkaldAPI


ROOT = __import__("pathlib").Path(__file__).resolve().parents[1]
SPEC_PATH = ROOT / "openapi.yaml"
PROBE_ID = "11111111-1111-4111-8111-111111111111"
DENIED_PERMISSION = "qr_sklad.test.no_access"


def _invoke(method: str, path: str, permissions: set[str]):
    def unexpected_database_access(**kwargs):
        raise RuntimeError("permission probe reached database boundary")

    app = QRSkaldAPI(unexpected_database_access)
    app._auth = lambda environ, ip: {
        "permissions": set(permissions),
        "user_id": PROBE_ID,
        "login": "permission-matrix",
        "display_name": "Permission matrix",
        "roles": [],
    }
    body = b"{}" if method in {"POST", "PUT", "PATCH"} else b""
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "QUERY_STRING": "",
        "wsgi.url_scheme": "https",
        "wsgi.input": io.BytesIO(body),
        "CONTENT_LENGTH": str(len(body)),
        "REMOTE_ADDR": "127.0.0.1",
        "HTTP_AUTHORIZATION": "Bearer permission-matrix-probe-token",
        "HTTP_IDEMPOTENCY_KEY": "permission-matrix-probe",
        "HTTP_X_REQUEST_ID": PROBE_ID,
    }
    captured = {}

    def start_response(status, headers):
        captured["status"] = int(status.split()[0])
        captured["headers"] = dict(headers)

    raw = b"".join(app(environ, start_response))
    return captured["status"], json.loads(raw), captured["headers"]


# Each row is an actual route guard in api.py. Alternative permissions are
# listed only for _require_any routes; mutation permissions remain distinct.
ROUTE_PERMISSION_MATRIX = [
    ("GET", "/v1/stock", ("stock.read",)),
    ("POST", "/v1/stock/receipts", ("stock.receive",)),
    ("GET", "/v1/reservations", ("stock.read", "stock.reserve")),
    ("POST", "/v1/reservations", ("stock.reserve",)),
    ("POST", f"/v1/reservations/{PROBE_ID}/release", ("stock.reserve",)),
    ("POST", f"/v1/reservations/{PROBE_ID}/fulfil", ("stock.reserve",)),
    ("GET", "/v1/transfers", ("stock.read", "transfer.manage")),
    ("GET", f"/v1/transfers/{PROBE_ID}", ("stock.read", "transfer.manage")),
    ("POST", "/v1/transfers", ("transfer.manage",)),
    ("POST", f"/v1/transfers/{PROBE_ID}/dispatch", ("transfer.manage",)),
    ("POST", f"/v1/transfers/{PROBE_ID}/receive", ("transfer.manage",)),
    ("POST", f"/v1/transfers/{PROBE_ID}/cancel", ("transfer.manage",)),
    ("POST", f"/v1/transfers/{PROBE_ID}/lines/{PROBE_ID}/reverse", ("transfer.manage",)),
    ("GET", "/v1/custody", ("custody.manage",)),
    ("GET", f"/v1/custody/{PROBE_ID}", ("custody.manage",)),
    ("POST", "/v1/custody", ("custody.manage",)),
    ("POST", f"/v1/custody/{PROBE_ID}/extend", ("custody.manage",)),
    ("POST", f"/v1/custody/{PROBE_ID}/overdue", ("custody.manage",)),
    ("POST", f"/v1/custody/{PROBE_ID}/close", ("custody.manage",)),
    ("POST", "/v1/workshop/issues", ("custody.manage",)),
    ("POST", f"/v1/workshop/{PROBE_ID}/returns", ("custody.manage",)),
    ("GET", "/v1/inventory", ("inventory.count", "inventory.review", "inventory.post")),
    ("GET", f"/v1/inventory/{PROBE_ID}", ("inventory.count", "inventory.review", "inventory.post")),
    ("POST", "/v1/inventory", ("inventory.count",)),
    ("POST", f"/v1/inventory/{PROBE_ID}/review", ("inventory.review",)),
    ("POST", f"/v1/inventory/{PROBE_ID}/post", ("inventory.post",)),
    ("POST", f"/v1/inventory/{PROBE_ID}/lines/{PROBE_ID}/count", ("inventory.count",)),
    ("GET", "/v1/inventory/risk-profiles", ("inventory.risk.manage", "inventory.count", "inventory.review")),
    ("POST", "/v1/inventory/risk-profiles", ("inventory.risk.manage",)),
    ("POST", f"/v1/inventory/risk-profiles/{PROBE_ID}/versions", ("inventory.risk.manage",)),
    ("POST", f"/v1/inventory/risk-profiles/{PROBE_ID}/activate", ("inventory.risk.manage",)),
    ("GET", f"/v1/inventory/risk-profiles/{PROBE_ID}/rules", ("inventory.risk.manage",)),
    ("POST", f"/v1/inventory/risk-profiles/{PROBE_ID}/rules", ("inventory.risk.manage",)),
    ("POST", f"/v1/inventory/risk-profiles/{PROBE_ID}/criteria", ("inventory.risk.manage",)),
    ("GET", f"/v1/inventory/{PROBE_ID}/decisions", ("inventory.count", "inventory.review", "inventory.post")),
    ("GET", f"/v1/inventory/{PROBE_ID}/history", ("inventory.count", "inventory.review", "inventory.post")),
    ("POST", f"/v1/inventory/{PROBE_ID}/decisions", ("inventory.decision.record",)),
    ("POST", f"/v1/inventory/{PROBE_ID}/cancel", ("inventory.risk.manage",)),
    ("POST", f"/v1/inventory/{PROBE_ID}/takeover", ("inventory.guard.takeover",)),
    ("GET", "/v1/stock-holds", ("stock.hold.manage", "stock.hold.inspect", "stock.hold.dispose")),
    ("POST", "/v1/stock-holds", ("stock.hold.manage",)),
    ("POST", f"/v1/stock-holds/{PROBE_ID}/inspection", ("stock.hold.inspect",)),
    ("POST", f"/v1/stock-holds/{PROBE_ID}/dispose", ("stock.hold.dispose",)),
    ("GET", "/v1/emergency-paper-forms", ("emergency.paper.issue",)),
    ("GET", "/v1/emergency-paper-forms/lookup", ("emergency.paper.register",)),
    ("POST", "/v1/emergency-paper-forms", ("emergency.paper.issue",)),
    ("POST", f"/v1/emergency-paper-forms/{PROBE_ID}/void", ("emergency.paper.issue",)),
    ("POST", f"/v1/emergency-paper-forms/{PROBE_ID}/entries", ("emergency.paper.register",)),
    ("GET", "/v1/projects", ("project.read",)),
    ("GET", f"/v1/projects/{PROBE_ID}", ("project.read",)),
    ("GET", f"/v1/projects/{PROBE_ID}/demand", ("project.read",)),
    ("GET", f"/v1/project-plan-versions/{PROBE_ID}", ("project.read",)),
    ("GET", f"/v1/bom-versions/{PROBE_ID}", ("project.read",)),
    ("POST", "/v1/projects", ("project.plan.prepare",)),
    ("POST", f"/v1/projects/{PROBE_ID}/plan-versions", ("project.plan.prepare",)),
    ("POST", f"/v1/project-plan-versions/{PROBE_ID}/items", ("project.plan.prepare",)),
    ("POST", f"/v1/project-plan-items/{PROBE_ID}/update", ("project.plan.prepare",)),
    ("POST", f"/v1/project-plan-items/{PROBE_ID}/delete", ("project.plan.prepare",)),
    ("POST", f"/v1/project-plan-versions/{PROBE_ID}/submit", ("project.plan.prepare",)),
    ("POST", f"/v1/project-plan-versions/{PROBE_ID}/technical-review", ("project.plan.review",)),
    ("POST", f"/v1/project-plan-versions/{PROBE_ID}/approve", ("project.plan.approve",)),
    ("POST", f"/v1/projects/{PROBE_ID}/bom-versions", ("project.bom.prepare",)),
    ("POST", f"/v1/bom-versions/{PROBE_ID}/lines", ("project.bom.prepare",)),
    ("POST", f"/v1/bom-lines/{PROBE_ID}/update", ("project.bom.prepare",)),
    ("POST", f"/v1/bom-lines/{PROBE_ID}/delete", ("project.bom.prepare",)),
    ("POST", f"/v1/bom-versions/{PROBE_ID}/submit", ("project.bom.prepare",)),
    ("POST", f"/v1/bom-versions/{PROBE_ID}/technical-review", ("project.bom.review",)),
    ("POST", f"/v1/bom-versions/{PROBE_ID}/approve", ("project.bom.approve",)),
    ("GET", f"/v1/projects/{PROBE_ID}/boxes", ("project.read", "project.box.manage")),
    ("POST", f"/v1/projects/{PROBE_ID}/boxes", ("project.box.manage",)),
    ("POST", f"/v1/project-stock-boxes/{PROBE_ID}/release", ("project.box.manage",)),
    ("GET", "/v1/project-replenishment-obligations", ("project.read", "project.reserve.borrow", "project.reserve.replenish")),
    ("POST", "/v1/project-reserve-borrowings", ("project.reserve.borrow",)),
    ("POST", f"/v1/project-replenishment-obligations/{PROBE_ID}/fulfil", ("project.reserve.replenish",)),
    ("GET", "/v1/business-calendar", ("calendar.manage",)),
    ("POST", "/v1/business-calendar", ("calendar.manage",)),
    ("GET", "/v1/suppliers", ("supplier.manage", "procurement.order")),
    ("POST", "/v1/suppliers", ("supplier.manage",)),
    ("POST", f"/v1/suppliers/{PROBE_ID}/status", ("supplier.manage",)),
    ("GET", "/v1/purchase-requests", ("procurement.request", "procurement.approve", "procurement.order")),
    ("GET", f"/v1/purchase-requests/{PROBE_ID}", ("procurement.request", "procurement.approve", "procurement.order")),
    ("POST", "/v1/purchase-requests", ("procurement.request",)),
    ("POST", f"/v1/purchase-requests/{PROBE_ID}/lines", ("procurement.request",)),
    ("POST", f"/v1/purchase-requests/{PROBE_ID}/submit", ("procurement.request",)),
    ("POST", f"/v1/purchase-requests/{PROBE_ID}/review", ("procurement.approve",)),
    ("GET", "/v1/purchase-orders", ("procurement.order", "procurement.receive")),
    ("GET", f"/v1/purchase-orders/{PROBE_ID}", ("procurement.order", "procurement.receive")),
    ("POST", "/v1/purchase-orders", ("procurement.order",)),
    ("POST", f"/v1/purchase-orders/{PROBE_ID}/approve", ("procurement.order",)),
    ("POST", f"/v1/purchase-orders/{PROBE_ID}/receipts", ("procurement.receive",)),
    ("GET", "/v1/purchase-claims", ("procurement.claim",)),
    ("POST", f"/v1/purchase-claims/{PROBE_ID}/resolve", ("procurement.claim",)),
    ("GET", "/v1/admin/reconciliation", ("integration.reconcile.read",)),
    ("GET", "/v1/admin/reconciliation/detail", ("integration.reconcile.read",)),
    ("GET", "/v1/admin/reconciliation/locations", ("integration.reconcile.read",)),
    ("POST", f"/v1/admin/dlq/inbox/{PROBE_ID}/replay", ("integration.dlq.replay",)),
    ("GET", "/v1/admin/access-policies", ("admin.users",)),
    ("PUT", "/v1/admin/access-policies", ("admin.users",)),
    ("POST", "/v1/admin/users", ("admin.users",)),
    ("PUT", f"/v1/admin/users/{PROBE_ID}/access", ("admin.users",)),
    ("PUT", f"/v1/admin/users/{PROBE_ID}/roles", ("admin.users",)),
    ("POST", f"/v1/admin/users/{PROBE_ID}/deactivate", ("admin.users",)),
    ("POST", f"/v1/admin/users/{PROBE_ID}/permissions", ("admin.users",)),
]


def test_route_permission_matrix_allows_each_granted_permission_and_denies_unrelated_permission():
    # Every declared route guard is exercised with each accepted permission.
    # A DB spy ensures an allowed principal can pass the guard but cannot
    # accidentally perform a real operation in this test.
    for method, path, accepted_permissions in ROUTE_PERMISSION_MATRIX:
        for permission in accepted_permissions:
            status, payload, headers = _invoke(method, path, {permission})
            assert status != 403, (
                f"{method} {path} rejected its documented grant {permission}: {payload}"
            )
            assert str(headers["X-Request-ID"]) == PROBE_ID

        status, payload, _ = _invoke(method, path, {DENIED_PERMISSION})
        assert status == 403, (
            f"{method} {path} accepted unrelated permission: {status} {payload}"
        )
        assert payload["error"] == "forbidden"


def test_read_permissions_do_not_authorize_stock_or_transfer_mutations():
    cases = [
        ("POST", "/v1/stock/receipts", "stock.read"),
        ("POST", "/v1/reservations", "stock.read"),
        ("POST", f"/v1/reservations/{PROBE_ID}/release", "stock.read"),
        ("POST", f"/v1/reservations/{PROBE_ID}/fulfil", "stock.read"),
        ("POST", "/v1/transfers", "stock.read"),
        ("POST", f"/v1/transfers/{PROBE_ID}/dispatch", "stock.read"),
        ("POST", f"/v1/transfers/{PROBE_ID}/receive", "stock.read"),
        ("POST", f"/v1/transfers/{PROBE_ID}/cancel", "stock.read"),
    ]
    for method, path, permission in cases:
        status, payload, _ = _invoke(method, path, {permission})
        assert status == 403, f"{method} {path}: {status} {payload}"


def _resolve_local_ref(document: dict, ref: str):
    assert ref.startswith("#/"), f"external or unsupported reference: {ref}"
    current = document
    for token in ref[2:].split("/"):
        token = token.replace("~1", "/").replace("~0", "~")
        assert isinstance(current, dict) and token in current, f"unresolved OpenAPI reference: {ref}"
        current = current[token]
    return current


def _walk_refs(value, document: dict):
    if isinstance(value, dict):
        if "$ref" in value:
            _resolve_local_ref(document, value["$ref"])
        for child in value.values():
            _walk_refs(child, document)
    elif isinstance(value, list):
        for child in value:
            _walk_refs(child, document)


def test_openapi_contract_has_resolvable_references_and_valid_path_parameters():
    document = yaml.safe_load(SPEC_PATH.read_text(encoding="utf-8"))
    _walk_refs(document, document)

    operations = 0
    for path, path_item in document["paths"].items():
        path_parameters = path_item.get("parameters", [])
        for method, operation in path_item.items():
            if method.lower() not in {"get", "post", "put", "patch", "delete"}:
                continue
            operations += 1
            parameters = list(path_parameters) + list(operation.get("parameters", []))
            resolved = [
                _resolve_local_ref(document, item["$ref"]) if "$ref" in item else item
                for item in parameters
            ]
            by_name = {(item.get("in"), item.get("name")): item for item in resolved}
            for placeholder in __import__("re").findall(r"\{([^}]+)\}", path):
                parameter = by_name.get(("path", placeholder))
                assert parameter is not None, f"{method.upper()} {path} misses path parameter {placeholder}"
                assert parameter.get("required") is True, f"{method.upper()} {path}: path parameter must be required"
                assert isinstance(parameter.get("schema"), dict), f"{method.upper()} {path}: path parameter has no schema"

            assert operation.get("responses"), f"{method.upper()} {path} has no responses"
            for code, response in operation["responses"].items():
                resolved_response = _resolve_local_ref(document, response["$ref"]) if "$ref" in response else response
                assert isinstance(resolved_response.get("description"), str) and resolved_response["description"].strip(), (
                    f"{method.upper()} {path} response {code} has no description"
                )
                for media in resolved_response.get("content", {}).values():
                    if "schema" in media:
                        assert isinstance(media["schema"], dict)

            request_body = operation.get("requestBody")
            if request_body:
                resolved_body = _resolve_local_ref(document, request_body["$ref"]) if "$ref" in request_body else request_body
                assert isinstance(resolved_body.get("required"), bool), f"{method.upper()} {path} requestBody.required must be explicit"
                content_types = resolved_body.get("content", {})
                assert content_types, f"{method.upper()} {path} request body has no content types"
                for media in content_types.values():
                    schema = media.get("schema")
                    assert isinstance(schema, dict), f"{method.upper()} {path} request body has no schema"
                    if schema.get("type") == "object":
                        properties = schema.get("properties", {})
                        assert set(schema.get("required", [])).issubset(properties), (
                            f"{method.upper()} {path} requires undeclared request properties"
                        )

            security = operation.get("security", document.get("security", []))
            for requirement in security:
                for scheme_name in requirement:
                    assert scheme_name in document.get("components", {}).get("securitySchemes", {}), (
                        f"{method.upper()} {path} references unknown security scheme {scheme_name}"
                    )

    assert operations >= 50
