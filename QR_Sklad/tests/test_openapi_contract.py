from __future__ import annotations

import io
import json
import os
import re
import uuid
from pathlib import Path

import yaml

from qr_sklad_runtime.api import APIError, QRSkaldAPI


ROOT = Path(__file__).resolve().parents[1]
OPENAPI_PATH = ROOT / "openapi.yaml"
API_SOURCE_PATH = ROOT / "qr_sklad_runtime" / "api.py"
ROUTE_PROBE_ID = "11111111-1111-4111-8111-111111111111"


def _spec():
    return yaml.safe_load(OPENAPI_PATH.read_text(encoding="utf-8"))


def _resolved_path(path: str, parameters: list[dict]) -> str:
    by_name = {item.get("name"): item for item in parameters if item.get("in") == "path"}

    def replace(match):
        name = match.group(1)
        schema = by_name.get(name, {}).get("schema", {})
        if name == "queue":
            return "inbox"
        if schema.get("type") == "integer":
            return "1"
        if schema.get("format") == "uuid":
            return ROUTE_PROBE_ID
        return ROUTE_PROBE_ID

    return re.sub(r"\{([^}]+)\}", replace, path)


def _request(app, method: str, path: str):
    environ = {
        "REQUEST_METHOD": method.upper(),
        "PATH_INFO": path,
        "QUERY_STRING": "",
        "wsgi.url_scheme": "https",
        "wsgi.input": io.BytesIO(b"{}"),
        "CONTENT_LENGTH": "2",
        "REMOTE_ADDR": "127.0.0.1",
        "HTTP_IDEMPOTENCY_KEY": "openapi-contract-probe",
        "HTTP_AUTHORIZATION": "Bearer contract-metrics-token",
    }
    captured = {}

    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = dict(headers)

    body = b"".join(app(environ, start_response))
    return int(captured["status"].split()[0]), json.loads(body), captured["headers"]


def _probe_app(permissions):
    def no_database(**kwargs):
        raise RuntimeError("route reached database boundary")

    app = QRSkaldAPI(no_database)

    def auth(environ, ip):
        if permissions is None:
            raise APIError(401, "unauthorized", "authentication required")
        return {
            "permissions": set(permissions),
            "user_id": ROUTE_PROBE_ID,
            "login": "contract-probe",
            "display_name": "Contract probe",
            "roles": [],
        }

    app._auth = auth
    return app


def test_every_openapi_operation_reaches_a_runtime_route(monkeypatch):
    monkeypatch.setenv("QR_SKLAD_METRICS_TOKEN", "contract-metrics-token")
    spec = _spec()
    app = _probe_app({
        "admin", "stock.read", "stock.reserve", "transfer.manage", "custody.manage",
        "inventory.count", "inventory.review", "inventory.post", "project.read",
        "project.prepare", "project.approve", "project.box.manage", "project.reserve.borrow",
        "project.reserve.replenish", "supplier.manage", "supplier.read",
        "procurement.read", "procurement.prepare", "procurement.approve",
        "procurement.receive", "emergency.paper.issue", "emergency.paper.register",
        "stock.hold.manage", "stock.hold.inspect", "stock.hold.dispose",
        "integration.reconcile.read", "integration.dlq.replay", "user.admin",
        "role.admin", "access.admin",
    })
    supported_methods = {"get", "post", "put", "patch", "delete"}
    operations = 0

    for template, path_item in spec["paths"].items():
        parameters = path_item.get("parameters", [])
        for method, operation in path_item.items():
            if method not in supported_methods:
                continue
            all_parameters = parameters + operation.get("parameters", [])
            actual_path = _resolved_path(template, all_parameters)
            status, payload, _ = _request(app, method, actual_path)
            assert not (
                status == 404
                and payload.get("error") == "not_found"
                and payload.get("message") == "route not found"
            ), f"OpenAPI operation has no runtime handler: {method.upper()} {template}"
            operations += 1

    assert operations > 0


def test_every_secured_openapi_operation_rejects_an_empty_permission_set():
    spec = _spec()
    app = _probe_app(set())
    supported_methods = {"get", "post", "put", "patch", "delete"}
    exempt_session_routes = {("/v1/auth/me", "get"), ("/v1/auth/logout", "post"), ("/metrics", "get")}
    checked = 0

    for template, path_item in spec["paths"].items():
        parameters = path_item.get("parameters", [])
        for method, operation in path_item.items():
            if method not in supported_methods:
                continue
            security = operation.get("security", spec.get("security", []))
            if not security or (template, method) in exempt_session_routes:
                continue
            all_parameters = parameters + operation.get("parameters", [])
            actual_path = _resolved_path(template, all_parameters)
            status, payload, _ = _request(app, method, actual_path)
            assert status == 403, (
                f"Secured operation did not deny an empty permission set: "
                f"{method.upper()} {template}: {status} {payload}"
            )
            assert payload.get("error") == "forbidden"
            checked += 1

    assert checked > 0


def test_openapi_operations_have_success_and_error_response_contracts():
    spec = _spec()
    assert spec["openapi"].startswith("3.")
    assert spec["info"]["title"] == "QR-Sklad API"

    for path, path_item in spec["paths"].items():
        for method, operation in path_item.items():
            if method not in {"get", "post", "put", "patch", "delete"}:
                continue
            responses = operation.get("responses")
            assert isinstance(responses, dict) and responses, f"missing responses: {method} {path}"
            assert any(str(code).startswith("2") for code in responses), (
                f"missing success response: {method} {path}"
            )
            assert all(str(code) == "default" or str(code).isdigit() for code in responses)


def test_every_secured_openapi_denial_has_the_common_http_error_envelope(monkeypatch):
    monkeypatch.setenv("QR_SKLAD_METRICS_TOKEN", "contract-metrics-token")
    spec = _spec()
    app = _probe_app(set())
    supported_methods = {"get", "post", "put", "patch", "delete"}
    exempt_session_routes = {
        ("/v1/auth/me", "get"),
        ("/v1/auth/logout", "post"),
        ("/metrics", "get"),
    }
    checked = 0

    for template, path_item in spec["paths"].items():
        path_parameters = path_item.get("parameters", [])
        for method, operation in path_item.items():
            if method not in supported_methods:
                continue
            security = operation.get("security", spec.get("security", []))
            if not security or (template, method) in exempt_session_routes:
                continue
            parameters = path_parameters + operation.get("parameters", [])
            path = _resolved_path(template, parameters)
            status, payload, headers = _request(app, method, path)

            assert status == 403, f"{method.upper()} {template}: {status} {payload}"
            assert payload == {"error": "forbidden", "message": "permission denied"}
            assert headers["Content-Type"] == "application/json; charset=utf-8"
            assert headers["Cache-Control"] == "no-store"
            assert headers["X-Content-Type-Options"] == "nosniff"
            request_id = headers["X-Request-ID"]
            assert str(uuid.UUID(request_id)) == request_id
            checked += 1

    assert checked > 0



def _resolve_json_pointer(document, pointer: str):
    assert pointer.startswith("#/"), f"only local JSON pointers are allowed: {pointer}"
    current = document
    for token in pointer[2:].split("/"):
        token = token.replace("~1", "/").replace("~0", "~")
        assert isinstance(current, dict) and token in current, f"unresolved OpenAPI ref: {pointer}"
        current = current[token]
    return current


def test_openapi_all_local_references_resolve():
    spec = _spec()

    def visit(value, location="$"):
        if isinstance(value, dict):
            ref = value.get("$ref")
            if ref is not None:
                _resolve_json_pointer(spec, ref)
            for key, child in value.items():
                visit(child, f"{location}.{key}")
        elif isinstance(value, list):
            for index, child in enumerate(value):
                visit(child, f"{location}[{index}]")

    visit(spec)


def test_openapi_every_path_placeholder_has_required_path_parameter():
    spec = _spec()
    for path, path_item in spec["paths"].items():
        declared = {}
        for parameter in path_item.get("parameters", []):
            if "$ref" in parameter:
                parameter = _resolve_json_pointer(spec, parameter["$ref"])
            if parameter.get("in") == "path":
                declared[parameter.get("name")] = parameter
        for method, operation in path_item.items():
            if method not in {"get", "post", "put", "patch", "delete"}:
                continue
            parameters = dict(declared)
            for parameter in operation.get("parameters", []):
                if "$ref" in parameter:
                    parameter = _resolve_json_pointer(spec, parameter["$ref"])
                if parameter.get("in") == "path":
                    parameters[parameter.get("name")] = parameter
            placeholders = re.findall(r"\{([^}]+)\}", path)
            assert set(placeholders) <= set(parameters), (
                f"{method.upper()} {path} has undeclared path parameters: "
                f"{sorted(set(placeholders) - set(parameters))}"
            )
            for name in placeholders:
                assert parameters[name].get("required") is True, f"{method.upper()} {path}: {name}"
                schema = parameters[name].get("schema", {})
                assert schema.get("type") in {"string", "integer"}, f"{method.upper()} {path}: {name}"


def test_openapi_request_body_required_fields_exist_in_properties():
    spec = _spec()
    checked = 0
    for path, path_item in spec["paths"].items():
        for method, operation in path_item.items():
            if method not in {"get", "post", "put", "patch", "delete"}:
                continue
            request_body = operation.get("requestBody")
            if not request_body:
                continue
            if "$ref" in request_body:
                request_body = _resolve_json_pointer(spec, request_body["$ref"])
            for media_type, media in request_body.get("content", {}).items():
                schema = media.get("schema")
                assert isinstance(schema, dict), f"{method.upper()} {path}: {media_type} lacks schema"
                if "$ref" in schema:
                    schema = _resolve_json_pointer(spec, schema["$ref"])
                properties = schema.get("properties", {})
                required = schema.get("required", [])
                assert isinstance(properties, dict)
                assert set(required) <= set(properties), (
                    f"{method.upper()} {path}: required fields missing from properties"
                )
                checked += 1
    assert checked > 0


def test_openapi_operations_document_response_descriptions_and_valid_security_refs():
    spec = _spec()
    schemes = spec.get("components", {}).get("securitySchemes", {})
    checked = 0
    for path, path_item in spec["paths"].items():
        for method, operation in path_item.items():
            if method not in {"get", "post", "put", "patch", "delete"}:
                continue
            for code, response in operation.get("responses", {}).items():
                if "$ref" in response:
                    response = _resolve_json_pointer(spec, response["$ref"])
                assert isinstance(response.get("description"), str) and response["description"].strip(), (
                    f"{method.upper()} {path} response {code} lacks a description"
                )
            security = operation.get("security", spec.get("security", []))
            for requirement in security:
                assert set(requirement) <= set(schemes), (
                    f"{method.upper()} {path} references unknown security scheme"
                )
            checked += 1
    assert checked == sum(
        1 for item in spec["paths"].values()
        for method in item if method in {"get", "post", "put", "patch", "delete"}
    )


def test_openapi_all_success_responses_have_media_types_and_resolvable_schemas():
    spec = _spec()
    operations = 0
    for path, path_item in spec["paths"].items():
        for method, operation in path_item.items():
            if method not in {"get", "post", "put", "patch", "delete"}:
                continue
            operations += 1
            for code, response in operation["responses"].items():
                if "$ref" in response:
                    response = _resolve_json_pointer(spec, response["$ref"])
                if str(code).startswith("2"):
                    content = response.get("content")
                    assert isinstance(content, dict) and content, (
                        f"{method.upper()} {path} success {code} has no response media type"
                    )
                    for media_type, media in content.items():
                        schema = media.get("schema")
                        assert isinstance(schema, dict), (
                            f"{method.upper()} {path} success {code} {media_type} has no schema"
                        )
                        if "$ref" in schema:
                            _resolve_json_pointer(spec, schema["$ref"])
                        else:
                            assert "type" in schema
                elif str(code).startswith(("4", "5")):
                    schema = response.get("content", {}).get("application/json", {}).get("schema", {})
                    assert schema.get("$ref") == "#/components/schemas/ApiError", (
                        f"{method.upper()} {path} error {code} must use ApiError"
                    )
    assert operations == 115


def test_openapi_component_schemas_declare_every_required_property():
    spec = _spec()
    schemas = spec["components"]["schemas"]

    def visit(value, location):
        if isinstance(value, dict):
            required = value.get("required", [])
            properties = value.get("properties", {})
            assert set(required) <= set(properties), (
                f"{location} required fields are absent from properties: "
                f"{sorted(set(required) - set(properties))}"
            )
            for key, child in value.items():
                visit(child, f"{location}.{key}")
        elif isinstance(value, list):
            for index, child in enumerate(value):
                visit(child, f"{location}[{index}]")

    visit(schemas, "components.schemas")
    assert schemas["CommandResponse"]["required"] == ["result", "event_id", "replayed"]
    assert schemas["ApiError"]["required"] == ["error", "message"]


def test_openapi_request_bodies_cover_all_runtime_body_consuming_operations():
    spec = _spec()
    body_operations = {
        ("post", "/v1/auth/login"),
        ("post", "/v1/emergency-paper-forms"),
        ("post", "/v1/emergency-paper-forms/{form_id}/void"),
        ("post", "/v1/emergency-paper-forms/{form_id}/entries"),
        ("post", "/v1/stock/receipts"),
        ("post", "/v1/stock-holds"),
        ("post", "/v1/stock-holds/{hold_id}/dispose"),
        ("post", "/v1/stock-holds/{hold_id}/inspection"),
        ("post", "/v1/reservations"),
        ("post", "/v1/reservations/{reservation_id}/release"),
        ("post", "/v1/reservations/{reservation_id}/fulfil"),
        ("post", "/v1/transfers"),
        ("post", "/v1/transfers/{transfer_id}/cancel"),
        ("post", "/v1/transfers/{transfer_id}/lines/{line_id}/reverse"),
        ("post", "/v1/transfers/{transfer_id}/receive"),
        ("post", "/v1/workshop/issues"),
        ("post", "/v1/workshop/{custody_id}/returns"),
        ("post", "/v1/custody"),
        ("post", "/v1/custody/{custody_id}/returns"),
        ("post", "/v1/custody/{custody_id}/extend"),
        ("post", "/v1/inventory"),
        ("post", "/v1/inventory/{session_id}/lines/{line_id}/count"),
        ("post", "/v1/inventory/risk-profiles"),
        ("post", "/v1/inventory/risk-profiles/{profile_id}/versions"),
        ("post", "/v1/inventory/risk-profiles/{profile_id}/activate"),
        ("post", "/v1/inventory/risk-profiles/{profile_id}/rules"),
        ("post", "/v1/inventory/risk-profiles/{profile_id}/criteria"),
        ("post", "/v1/inventory/{session_id}/decisions"),
        ("post", "/v1/inventory/{session_id}/cancel"),
        ("post", "/v1/inventory/{session_id}/takeover"),
        ("post", "/v1/admin/users/{user_id}/permissions"),
        ("post", "/v1/integrations/moysklad/webhook"),
        ("post", "/v1/admin/dlq/{queue}/{message_id}/replay"),
        ("post", "/v1/admin/users"),
        ("post", "/v1/projects"),
        ("post", "/v1/projects/{project_id}/plan-versions"),
        ("post", "/v1/project-plan-versions/{plan_version_id}/items"),
        ("post", "/v1/project-plan-items/{item_id}/update"),
        ("post", "/v1/project-plan-items/{item_id}/delete"),
        ("post", "/v1/project-plan-versions/{plan_version_id}/technical-review"),
        ("post", "/v1/projects/{project_id}/bom-versions"),
        ("post", "/v1/bom-versions/{bom_version_id}/lines"),
        ("post", "/v1/bom-lines/{line_id}/update"),
        ("post", "/v1/bom-lines/{line_id}/delete"),
        ("post", "/v1/bom-versions/{bom_version_id}/technical-review"),
        ("put", "/v1/admin/access-policies"),
        ("put", "/v1/admin/users/{user_id}/access"),
        ("put", "/v1/admin/users/{user_id}/roles"),
        ("post", "/v1/project-reserve-borrowings"),
        ("post", "/v1/project-replenishment-obligations/{obligation_id}/fulfil"),
        ("post", "/v1/business-calendar"),
        ("post", "/v1/projects/{project_id}/boxes"),
        ("post", "/v1/project-stock-boxes/{box_id}/release"),
        ("post", "/v1/suppliers"),
        ("post", "/v1/suppliers/{supplier_id}/status"),
        ("post", "/v1/purchase-requests"),
        ("post", "/v1/purchase-requests/{request_id}/lines"),
        ("post", "/v1/purchase-requests/{request_id}/review"),
        ("post", "/v1/purchase-orders"),
        ("post", "/v1/purchase-orders/{order_id}/receipts"),
        ("post", "/v1/purchase-claims/{claim_id}/resolve"),
    }
    for method, path in body_operations:
        operation = spec["paths"][path][method]
        body = operation.get("requestBody")
        assert isinstance(body, dict), f"{method.upper()} {path} is missing requestBody"
        assert "application/json" in body.get("content", {}), (
            f"{method.upper()} {path} is missing application/json request schema"
        )
        schema = body["content"]["application/json"].get("schema")
        assert isinstance(schema, dict) and schema.get("type") == "object", (
            f"{method.upper()} {path} must declare a JSON object schema"
        )
        assert set(schema.get("required", [])) <= set(schema.get("properties", {})), (
            f"{method.upper()} {path} required fields are missing from properties"
        )
    assert len(body_operations) == 61


def test_openapi_critical_nested_request_fields_match_runtime_consumers():
    spec = _spec()

    def body_schema(path, method="post"):
        return spec["paths"][path][method]["requestBody"]["content"]["application/json"]["schema"]

    inventory_count = body_schema("/v1/inventory/{session_id}/lines/{line_id}/count")
    assert "counted_quantity" in inventory_count["required"]
    assert {"counted_quantity", "reason"} <= set(inventory_count["properties"])
    assert inventory_count["properties"]["reason"]["maxLength"] == 1000

    transfer = body_schema("/v1/transfers")
    assert {"source_location_id", "destination_location_id", "transit_location_id", "lines"} <= set(transfer["required"])
    assert {"product_id", "source_balance_id", "quantity"} <= set(
        transfer["properties"]["lines"]["items"]["required"]
    )

    custody = body_schema("/v1/custody")
    assert {"recipient_type", "recipient_ref", "purpose_type", "lines"} <= set(custody["required"])
    assert {"product_id", "source_balance_id", "quantity"} <= set(
        custody["properties"]["lines"]["items"]["required"]
    )

    paper_entry = body_schema("/v1/emergency-paper-forms/{form_id}/entries")
    assert {"stock_event_id", "recipient_user_id", "occurred_at", "recipient_confirmed_at", "lines"} <= set(
        paper_entry["required"]
    )
    assert {"product_id", "quantity"} <= set(paper_entry["properties"]["lines"]["items"]["required"])

    receipt = body_schema("/v1/purchase-orders/{order_id}/receipts")
    assert {"receipt_code", "lines"} <= set(receipt["required"])
    assert {"order_line_id", "quantity_received", "quantity_accepted"} <= set(
        receipt["properties"]["lines"]["items"]["required"]
    )

    plan_update = body_schema("/v1/project-plan-items/{item_id}/update")
    assert {"line_no", "sequence_no", "stage_key", "title", "description"} <= set(plan_update["required"])

    bom_update = body_schema("/v1/bom-lines/{line_id}/update")
    assert {"line_no", "product_id", "required_quantity", "notes"} <= set(bom_update["required"])

    transfer_list_fields = set(spec["components"]["schemas"]["TransferListResponse"]["properties"]["items"]["items"]["required"])
    transfer_detail_fields = set(spec["components"]["schemas"]["TransferDetailResponse"]["properties"]["lines"]["items"]["required"])
    assert {"quantity_reversed", "available_to_reverse"} <= transfer_list_fields
    assert {"quantity_reversed", "available_to_reverse"} <= transfer_detail_fields


def test_openapi_idempotent_command_result_schema_covers_runtime_result_variants():
    spec = _spec()
    schemas = spec["components"]["schemas"]
    assert schemas["CommandResponse"]["properties"]["result"]["$ref"] == (
        "#/components/schemas/CommandResult"
    )
    variants = schemas["CommandResult"]["oneOf"]
    refs = {item["$ref"] for item in variants}
    assert refs == {
        "#/components/schemas/AcceptedCommandResult",
        "#/components/schemas/StatusCommandResult",
        "#/components/schemas/ResourceIdCommandResult",
    }
    resource_keys = {
        "project_id", "plan_version_id", "plan_item_id", "bom_version_id",
        "bom_line_id", "form_id", "entry_id", "project_stock_box_id",
        "replenishment_obligation_id", "stock_hold_id", "stock_event_id",
        "supplier_id", "purchase_request_id", "request_line_id", "purchase_order_id",
    }
    resource_variants = schemas["ResourceIdCommandResult"]["oneOf"]
    assert {next(iter(item["required"])) for item in resource_variants} == resource_keys


def test_openapi_access_policy_read_and_write_response_shapes_are_distinct():
    spec = _spec()
    read_response = spec["paths"]["/v1/admin/access-policies"]["get"]["responses"]["200"]
    write_response = spec["paths"]["/v1/admin/access-policies"]["put"]["responses"]["200"]
    read_ref = read_response["content"]["application/json"]["schema"]["$ref"]
    write_ref = write_response["content"]["application/json"]["schema"]["$ref"]
    assert read_ref == "#/components/schemas/AccessPoliciesResponse"
    assert write_ref == "#/components/schemas/AccessPoliciesUpdateResponse"
    read_item = spec["components"]["schemas"]["AccessPoliciesResponse"]["properties"]["positions"]["items"]
    write_item = spec["components"]["schemas"]["AccessPoliciesUpdateResponse"]["properties"]["positions"]["items"]
    assert "position_key" in read_item["properties"]
    assert "key" in write_item["properties"]
