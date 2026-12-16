from __future__ import annotations

import io
import json
import uuid

from qr_sklad_runtime.api import QRSkaldAPI


def _call(*, method="GET", path="/health/live", body=b"", headers=None, scheme="https"):
    app = QRSkaldAPI(lambda **kwargs: (_ for _ in ()).throw(AssertionError("unexpected database access")))
    app._auth = lambda environ, ip: {
        "permissions": set(),
        "user_id": "11111111-1111-4111-8111-111111111111",
        "login": "http-contract",
        "display_name": "HTTP contract",
        "roles": [],
    }
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "QUERY_STRING": "",
        "wsgi.url_scheme": scheme,
        "wsgi.input": io.BytesIO(body),
        "CONTENT_LENGTH": str(len(body)),
        "REMOTE_ADDR": "127.0.0.1",
    }
    environ.update(headers or {})
    captured = {}

    def start_response(status, response_headers):
        captured["status"] = status
        captured["headers"] = dict(response_headers)

    raw = b"".join(app(environ, start_response))
    return captured, raw, json.loads(raw)


def test_json_api_rejects_malformed_json_with_stable_error_envelope():
    response, _, payload = _call(method="POST", path="/v1/auth/login", body=b"{")
    assert response["status"].startswith("400")
    assert payload["error"] == "invalid_json"
    assert payload["message"] == "request body must be JSON"


def test_json_api_rejects_non_object_json():
    response, _, payload = _call(method="POST", path="/v1/auth/login", body=b"[]")
    assert response["status"].startswith("400")
    assert payload["error"] == "invalid_json"
    assert payload["message"] == "request body must be a JSON object"


def test_json_api_rejects_invalid_content_length():
    response, _, payload = _call(
        method="POST", path="/v1/auth/login", body=b"{}",
        headers={"CONTENT_LENGTH": "not-a-number"},
    )
    assert response["status"].startswith("400")
    assert payload["error"] == "invalid_content_length"


def test_json_api_rejects_negative_content_length():
    response, _, payload = _call(
        method="POST", path="/v1/auth/login", body=b"{}",
        headers={"CONTENT_LENGTH": "-1"},
    )
    assert response["status"].startswith("413")
    assert payload["error"] == "payload_too_large"


def test_json_api_rejects_body_above_one_megabyte():
    response, _, payload = _call(
        method="POST", path="/v1/auth/login", body=b"x" * (1_048_576 + 1),
    )
    assert response["status"].startswith("413")
    assert payload["error"] == "payload_too_large"


def test_success_and_error_responses_share_security_and_request_id_headers():
    request_id = str(uuid.uuid4())
    response, raw, payload = _call(
        headers={"HTTP_X_REQUEST_ID": request_id},
    )
    assert response["status"].startswith("200")
    assert payload == {"status": "live"}
    assert response["headers"]["X-Request-ID"] == request_id
    assert response["headers"]["Content-Type"] == "application/json; charset=utf-8"
    assert response["headers"]["Content-Length"] == str(len(raw))
    assert response["headers"]["Cache-Control"] == "no-store"
    assert response["headers"]["X-Content-Type-Options"] == "nosniff"

    error_response, error_raw, error_payload = _call(
        path="/v1/not-a-real-route",
        headers={"HTTP_X_REQUEST_ID": "invalid-request-id"},
    )
    assert error_response["status"].startswith("404")
    assert error_payload["error"] == "not_found"
    assert error_response["headers"]["X-Request-ID"] != "invalid-request-id"
    assert str(uuid.UUID(error_response["headers"]["X-Request-ID"])) == error_response["headers"]["X-Request-ID"]
    assert error_response["headers"]["Content-Length"] == str(len(error_raw))
    assert error_response["headers"]["Cache-Control"] == "no-store"
    assert error_response["headers"]["X-Content-Type-Options"] == "nosniff"


def test_api_requires_https_before_authentication_or_database_access():
    response, _, payload = _call(
        method="POST", path="/v1/auth/login", body=b'{"login":"x","password":"y"}',
        scheme="http",
    )
    assert response["status"].startswith("400")
    assert payload["error"] == "https_required"
