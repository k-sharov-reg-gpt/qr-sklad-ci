"""Transactional command wrapper and leased inbox/outbox worker primitives.

Connection factories and provider/domain handlers are injected by the application.
No HTTP request is made while a database transaction is open.
"""
from __future__ import annotations

import hashlib
import json
import random
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Callable, Mapping

import psycopg
from psycopg.rows import dict_row

ConnectionFactory = Callable[..., psycopg.Connection[Any]]


class IdempotencyInProgress(RuntimeError):
    """A committed processing key exists; investigate instead of re-executing."""


@dataclass(frozen=True)
class IdempotentResult:
    response: Mapping[str, Any]
    event_id: uuid.UUID | None
    replayed: bool


@dataclass(frozen=True)
class WorkerBatchResult:
    claimed: int = 0
    succeeded: int = 0
    retried: int = 0
    dead_lettered: int = 0


def _json_default(value: Any) -> Any:
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise TypeError("naive datetime is not canonical JSON")
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    raise TypeError(f"unsupported canonical JSON value: {type(value).__name__}")


def canonical_request_hash(command_type: str, payload: Mapping[str, Any], *, version: int = 1) -> str:
    """Hash command identity and payload using deterministic UTF-8 JSON."""
    if not command_type or not command_type.strip():
        raise ValueError("command_type must be non-empty")
    if version < 1:
        raise ValueError("canonicalization version must be positive")
    envelope = {"command_type": command_type, "version": version, "payload": payload}
    encoded = json.dumps(envelope, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                         allow_nan=False, default=_json_default).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _retry_time(attempt: int, *, base_seconds: float, max_seconds: float, rng: random.Random) -> datetime:
    if attempt < 1 or base_seconds <= 0 or max_seconds <= 0:
        raise ValueError("attempt and retry bounds must be positive")
    ceiling = min(max_seconds, base_seconds * (2 ** min(attempt - 1, 30)))
    return datetime.now(timezone.utc) + timedelta(seconds=rng.uniform(ceiling * 0.5, ceiling))


def execute_idempotent(connect: ConnectionFactory, *, scope: str, idempotency_key: str,
                       command_type: str, payload: Mapping[str, Any],
                       operation: Callable[[psycopg.Connection[Any]], tuple[Mapping[str, Any], uuid.UUID | None]],
                       canonicalization_version: int = 1) -> IdempotentResult:
    """Execute domain writes and persist the replay response in one transaction.

    The operation must perform all balance, ledger, audit and outbox writes using
    this connection, then return (response, event_id). Never perform network I/O
    in the operation. The connection context commits before this function returns.
    """
    if not scope or not scope.strip():
        raise ValueError("scope must be non-empty and derived from trusted server context")
    if not idempotency_key or not idempotency_key.strip():
        raise ValueError("idempotency_key must be non-empty")
    digest = canonical_request_hash(command_type, payload, version=canonicalization_version)
    with connect() as conn:
        state, response_json, event_id = conn.execute(
            "SELECT outcome,response_json,event_id FROM qr_sklad.begin_idempotent_request(%s,%s,%s)",
            (scope, idempotency_key, digest)).fetchone()
        if state == "replay":
            if not isinstance(response_json, dict):
                raise RuntimeError("completed idempotency key has no object response")
            result = IdempotentResult(response_json, event_id, True)
        elif state == "in_progress":
            raise IdempotencyInProgress("key is committed as processing; investigate before retry")
        elif state == "started":
            response, new_event_id = operation(conn)
            if not isinstance(response, Mapping):
                raise TypeError("operation must return a mapping response")
            response_object = dict(response)
            conn.execute(
                "SELECT qr_sklad.complete_idempotent_request(%s,%s,%s,%s::jsonb,%s)",
                (scope, idempotency_key, digest,
                 json.dumps(response_object, default=_json_default), new_event_id))
            result = IdempotentResult(response_object, new_event_id, False)
        else:
            raise RuntimeError(f"unexpected idempotency state: {state!r}")
    return result


def run_outbox_once(connect: ConnectionFactory, *, worker_id: uuid.UUID,
                    send: Callable[[Mapping[str, Any]], None], limit: int = 20,
                    lease_seconds: int = 60, retry_base_seconds: float = 2.0,
                    retry_max_seconds: float = 900.0, provider: str | None = None,
                    rng: random.Random | None = None) -> WorkerBatchResult:
    """Claim briefly, deliver outside DB transaction, then acknowledge separately.

    Provider adapters should use the outbox row ID/event ID as provider idempotency
    key. This is at-least-once delivery; exactly-once is not guaranteed.
    """
    if lease_seconds <= 0:
        raise ValueError("lease_seconds must be positive")
    randomizer = rng or random.SystemRandom()
    with connect(row_factory=dict_row) as conn:
        rows = conn.execute("SELECT * FROM qr_sklad.claim_outbox(%s,%s,%s::interval,%s)",
                            (worker_id, limit, f"{lease_seconds} seconds", provider)).fetchall()
    succeeded = retried = dead = 0
    for row in rows:
        error = None
        try:
            send(row)
        except Exception as exc:
            error = exc
        if error is None:
            with connect() as conn:
                status = conn.execute("SELECT qr_sklad.finish_outbox(%s,%s,true,NULL,NULL)",
                                      (row["id"], worker_id)).fetchone()[0]
        else:
            retry_at = _retry_time(row["attempts"], base_seconds=retry_base_seconds,
                                   max_seconds=retry_max_seconds, rng=randomizer)
            with connect() as conn:
                status = conn.execute("SELECT qr_sklad.finish_outbox(%s,%s,false,%s,%s)",
                                      (row["id"], worker_id, f"{type(error).__name__}: {error}"[:4000], retry_at)).fetchone()[0]
        if status == "sent":
            succeeded += 1
        elif status == "dead_letter":
            dead += 1
        elif status == "retry":
            retried += 1
        else:
            raise RuntimeError(f"unexpected outbox finish status: {status!r}")
    return WorkerBatchResult(len(rows), succeeded, retried, dead)


def run_inbox_once(connect: ConnectionFactory, *, worker_id: uuid.UUID,
                   handle: Callable[[psycopg.Connection[Any], Mapping[str, Any]], None],
                   limit: int = 20, lease_seconds: int = 60,
                   retry_base_seconds: float = 2.0, retry_max_seconds: float = 900.0,
                   provider: str | None = None,
                   rng: random.Random | None = None) -> WorkerBatchResult:
    """Apply inbox DB effects and successful ack in the same transaction.

    Handler exceptions roll back their transaction; failure acknowledgement then
    runs in a separate transaction with bounded exponential backoff and jitter.
    """
    if lease_seconds <= 0:
        raise ValueError("lease_seconds must be positive")
    randomizer = rng or random.SystemRandom()
    with connect(row_factory=dict_row) as conn:
        rows = conn.execute("SELECT * FROM qr_sklad.claim_inbox(%s,%s,%s::interval,%s)",
                            (worker_id, limit, f"{lease_seconds} seconds", provider)).fetchall()
    succeeded = retried = dead = 0
    for row in rows:
        handler_error: Exception | None = None
        try:
            with connect() as conn:
                try:
                    handle(conn, row)
                except Exception as exc:
                    handler_error = exc
                    raise
                # A commit/connection failure after this point has an unknown
                # outcome. Do not issue a failure ack: the success transaction
                # may already have committed. Let lease/reconciliation resolve it.
                status = conn.execute("SELECT qr_sklad.finish_inbox(%s,%s,true,NULL,NULL)",
                                      (row["id"], worker_id)).fetchone()[0]
        except Exception:
            if handler_error is None:
                raise
            retry_at = _retry_time(row["attempts"], base_seconds=retry_base_seconds,
                                   max_seconds=retry_max_seconds, rng=randomizer)
            with connect() as conn:
                status = conn.execute("SELECT qr_sklad.finish_inbox(%s,%s,false,%s,%s)",
                                      (row["id"], worker_id,
                                       f"{type(handler_error).__name__}: {handler_error}"[:4000], retry_at)).fetchone()[0]
        if status == "processed":
            succeeded += 1
        elif status == "dead_letter":
            dead += 1
        elif status == "retry":
            retried += 1
        else:
            raise RuntimeError(f"unexpected inbox finish status: {status!r}")
    return WorkerBatchResult(len(rows), succeeded, retried, dead)
