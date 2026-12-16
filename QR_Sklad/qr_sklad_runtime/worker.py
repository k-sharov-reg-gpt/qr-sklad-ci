"""Supervised custody-overdue scheduler and outbox webhook dispatcher.

All DB claims/transitions are bounded and transactional. Network delivery happens
only after the outbox claim transaction has committed.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import logging
import os
import signal
import time
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from threading import Event
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import psycopg

from .runtime import WorkerBatchResult, run_outbox_once
from qr_sklad_integrations.moysklad import run_moysklad_inbox_once

log = logging.getLogger("qr_sklad.worker")


@dataclass(frozen=True)
class OverdueBatchResult:
    scanned: int = 0
    marked_overdue: int = 0
    notifications_enqueued: int = 0


def run_custody_overdue_once(connect: Callable[..., Any], *, actor_user_id: uuid.UUID,
                             limit: int = 50) -> OverdueBatchResult:
    """Mark due custody records and enqueue one notification per transition."""
    if not 1 <= limit <= 500:
        raise ValueError("limit must be between 1 and 500")
    if not isinstance(actor_user_id, uuid.UUID):
        actor_user_id = uuid.UUID(str(actor_user_id))
    marked = enqueued = scanned = 0
    with connect() as conn:
        active = conn.execute(
            "SELECT 1 FROM qr_sklad.app_users WHERE id=%s AND is_active FOR SHARE",
            (actor_user_id,)).fetchone()
        if not active:
            raise ValueError("worker actor does not exist or is inactive")
        rows = conn.execute(
            """SELECT c.id,c.expected_return_at
               FROM qr_sklad.custody_records c
               WHERE c.status IN ('active','partially_returned')
                 AND c.expected_return_at IS NOT NULL
                 AND c.expected_return_at<=now()
                 AND EXISTS (
                   SELECT 1 FROM qr_sklad.custody_lines cl
                   WHERE cl.custody_id=c.id
                     AND cl.quantity_returned+cl.quantity_damaged+cl.quantity_lost<cl.quantity_handed_over
                 )
               ORDER BY c.expected_return_at,c.id
               FOR UPDATE OF c SKIP LOCKED
               LIMIT %s""", (limit,)).fetchall()
        scanned = len(rows)
        for custody_id, expected_return_at in rows:
            event_id = conn.execute(
                "SELECT qr_sklad.mark_custody_overdue(%s,%s)",
                (custody_id, actor_user_id)).fetchone()[0]
            if event_id is None:
                continue
            marked += 1
            payload = {
                "custody_id": str(custody_id),
                "expected_return_at": expected_return_at.astimezone(timezone.utc).isoformat(),
                "event_id": str(event_id),
            }
            inserted = conn.execute(
                """INSERT INTO qr_sklad.integration_outbox(event_id,provider,message_type,payload)
                   VALUES(%s,'internal_notifications','custody.overdue',%s::jsonb)
                   ON CONFLICT(event_id,provider,message_type) DO NOTHING
                   RETURNING id""", (event_id, json.dumps(payload))).fetchone()
            enqueued += int(inserted is not None)
    return OverdueBatchResult(scanned, marked, enqueued)


def _webhook_sender(url: str, secret: str, *, timeout_seconds: float = 10.0) -> Callable[[dict[str, Any]], None]:
    if not url.startswith("https://"):
        raise ValueError("notification webhook URL must use HTTPS")
    if not secret or len(secret) < 32:
        raise ValueError("notification webhook secret must contain at least 32 characters")

    def send(row: dict[str, Any]) -> None:
        if row.get("provider") != "internal_notifications":
            raise ValueError("no configured adapter for outbox provider")
        body = json.dumps({
            "id": str(row["id"]), "event_id": str(row["event_id"]),
            "message_type": row["message_type"], "payload": row["payload"],
        }, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        timestamp = str(int(time.time()))
        signature = hmac.new(secret.encode("utf-8"), timestamp.encode() + b"." + body,
                             hashlib.sha256).hexdigest()
        request = Request(url, data=body, method="POST", headers={
            "Content-Type": "application/json",
            "Idempotency-Key": str(row["id"]),
            "X-QR-Sklad-Timestamp": timestamp,
            "X-QR-Sklad-Signature": "sha256=" + signature,
        })
        try:
            with urlopen(request, timeout=timeout_seconds) as response:
                if not 200 <= response.status < 300:
                    raise RuntimeError(f"notification endpoint returned HTTP {response.status}")
        except (HTTPError, URLError, TimeoutError) as exc:
            raise RuntimeError(f"notification delivery failed: {type(exc).__name__}") from exc
    return send


def run_forever(*, dsn: str, actor_user_id: uuid.UUID, stop: Event,
                interval_seconds: float = 5.0, batch_limit: int = 50,
                webhook_url: str | None = None, webhook_secret: str | None = None) -> None:
    if interval_seconds < 0.5 or interval_seconds > 300:
        raise ValueError("poll interval must be between 0.5 and 300 seconds")
    connect = lambda **kwargs: psycopg.connect(dsn, **kwargs)
    sender = _webhook_sender(webhook_url, webhook_secret) if webhook_url and webhook_secret else None
    worker_id = uuid.uuid4()
    if not sender:
        log.warning("outbox delivery disabled: QR_SKLAD_NOTIFICATION_WEBHOOK_URL/SECRET not configured")
    while not stop.is_set():
        started = time.monotonic()
        overdue = run_custody_overdue_once(connect, actor_user_id=actor_user_id, limit=batch_limit)
        inbox = run_moysklad_inbox_once(connect, worker_id=worker_id, limit=batch_limit)
        outbox = WorkerBatchResult()
        if sender:
            outbox = run_outbox_once(connect, worker_id=worker_id, send=sender,
                                     limit=batch_limit, lease_seconds=60, provider="internal_notifications")
        log.info(json.dumps({
            "event": "worker.batch_completed",
            "duration_seconds": round(time.monotonic() - started, 3),
            "custody_overdue": asdict(overdue), "inbox": asdict(inbox), "outbox": asdict(outbox),
        }))
        if stop.wait(interval_seconds):
            break


def main() -> None:
    parser = argparse.ArgumentParser(description="QR-Sklad background scheduler/worker")
    parser.add_argument("--once", action="store_true", help="run one bounded batch and exit")
    args = parser.parse_args()
    logging.basicConfig(level=os.environ.get("QR_SKLAD_LOG_LEVEL", "INFO"))
    dsn = os.environ.get("QR_SKLAD_DSN")
    actor = os.environ.get("QR_SKLAD_WORKER_ACTOR_ID")
    if not dsn or not actor:
        parser.error("QR_SKLAD_DSN and QR_SKLAD_WORKER_ACTOR_ID are required")
    actor_id = uuid.UUID(actor)
    stop = Event()
    if not args.once:
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
        signal.signal(signal.SIGINT, lambda *_: stop.set())
    if args.once:
        connect = lambda **kwargs: psycopg.connect(dsn, **kwargs)
        batch_limit = int(os.environ.get("QR_SKLAD_BATCH_LIMIT", "50"))
        worker_id = uuid.uuid4()
        overdue = run_custody_overdue_once(connect, actor_user_id=actor_id, limit=batch_limit)
        inbox = run_moysklad_inbox_once(connect, worker_id=worker_id, limit=batch_limit)
        webhook_url = os.environ.get("QR_SKLAD_NOTIFICATION_WEBHOOK_URL")
        webhook_secret = os.environ.get("QR_SKLAD_NOTIFICATION_WEBHOOK_SECRET")
        outbox = WorkerBatchResult()
        if webhook_url and webhook_secret:
            outbox = run_outbox_once(connect, worker_id=worker_id,
                send=_webhook_sender(webhook_url, webhook_secret),
                limit=batch_limit, lease_seconds=60, provider="internal_notifications")
        log.info(json.dumps({"event":"worker.once","custody_overdue":asdict(overdue),
                             "inbox":asdict(inbox),"outbox":asdict(outbox)}))
    else:
        run_forever(dsn=dsn, actor_user_id=actor_id, stop=stop,
                    interval_seconds=float(os.environ.get("QR_SKLAD_POLL_SECONDS", "5")),
                    batch_limit=int(os.environ.get("QR_SKLAD_BATCH_LIMIT", "50")),
                    webhook_url=os.environ.get("QR_SKLAD_NOTIFICATION_WEBHOOK_URL"),
                    webhook_secret=os.environ.get("QR_SKLAD_NOTIFICATION_WEBHOOK_SECRET"))


if __name__ == "__main__":
    main()
