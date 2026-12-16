"""MoySklad webhook envelope verification and provider adapter contracts.

The HMAC envelope below is an application gateway contract, NOT a claim about
MoySklad's native webhook signature. Enable only after confirming vendor docs and
configuring a trusted gateway to produce this envelope.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Any, Mapping, Protocol


class WebhookVerificationError(ValueError):
    pass


def verify_moysklad_gateway_webhook(*, raw_body: bytes, timestamp: str,
                                    request_id: str, signature: str, secret: str,
                                    now: int | None = None, tolerance_seconds: int = 300) -> dict[str, Any]:
    if not secret or len(secret) < 32:
        raise WebhookVerificationError("webhook secret is not configured securely")
    if not request_id or len(request_id) > 256 or any(ord(ch) < 33 for ch in request_id):
        raise WebhookVerificationError("invalid request id")
    try:
        ts = int(timestamp)
    except (TypeError, ValueError) as exc:
        raise WebhookVerificationError("invalid timestamp") from exc
    current = int(time.time()) if now is None else now
    if abs(current - ts) > tolerance_seconds:
        raise WebhookVerificationError("webhook timestamp outside replay window")
    expected = hmac.new(secret.encode("utf-8"),
                        timestamp.encode("ascii") + b"." + request_id.encode("utf-8") + b"." + raw_body,
                        hashlib.sha256).hexdigest()
    supplied = signature.removeprefix("sha256=")
    if not hmac.compare_digest(expected, supplied):
        raise WebhookVerificationError("invalid webhook signature")
    try:
        payload = json.loads(raw_body)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise WebhookVerificationError("webhook body must be valid JSON") from exc
    if not isinstance(payload, dict):
        raise WebhookVerificationError("webhook body must be a JSON object")
    return payload


class MoySkladProvider(Protocol):
    """Provider operations to be implemented after the vendor contract is approved."""
    def get_product(self, external_id: str) -> Mapping[str, Any]: ...
    def iter_stock(self, *, page_size: int = 100) -> Any: ...


@dataclass
class FakeMoySkladProvider:
    """Deterministic test double; it never performs network requests."""
    products: dict[str, Mapping[str, Any]]

    def get_product(self, external_id: str) -> Mapping[str, Any]:
        try:
            return dict(self.products[external_id])
        except KeyError as exc:
            raise LookupError("fake provider product not found") from exc

    def iter_stock(self, *, page_size: int = 100) -> Any:
        if not 1 <= page_size <= 1000:
            raise ValueError("page_size must be between 1 and 1000")
        items = [dict(value) for value in self.products.values()]
        for offset in range(0, len(items), page_size):
            yield items[offset:offset + page_size]


def handle_moysklad_inbox(conn: Any, row: Mapping[str, Any]) -> None:
    """Persist a verified provider webhook as an immutable external-sync event.

    This intentionally does not mutate physical stock. Reconciliation/mapping must
    be approved and implemented before provider data can affect warehouse balances.
    """
    import uuid

    if row.get("provider") != "moysklad":
        raise ValueError("MoySklad handler received a different provider message")
    payload = row.get("payload")
    if not isinstance(payload, dict):
        raise ValueError("MoySklad inbox payload must be an object")
    event_id = uuid.uuid4()
    conn.execute(
        """INSERT INTO qr_sklad.stock_events(id,event_type,payload)
           VALUES(%s,'external_sync',%s::jsonb)""",
        (event_id, json.dumps({
            "provider":"moysklad", "request_id":row.get("request_id"),
            "provider_event_type":row.get("event_type"), "payload":payload,
        })),
    )
    conn.execute(
        """INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,event_id,details)
           VALUES(NULL,'integration.webhook_ingested','integration_inbox',%s,%s,%s::jsonb)""",
        (row["id"], event_id, json.dumps({
            "provider":"moysklad", "request_id":row.get("request_id"),
            "provider_event_type":row.get("event_type"),
        })),
    )


def run_moysklad_inbox_once(connect: Any, *, worker_id: Any, limit: int = 20) -> Any:
    from qr_sklad_runtime.runtime import run_inbox_once
    return run_inbox_once(connect, worker_id=worker_id, handle=handle_moysklad_inbox,
                          limit=limit, provider="moysklad")
