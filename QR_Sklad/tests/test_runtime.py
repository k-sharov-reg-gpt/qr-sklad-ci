import os
import random
import uuid
from datetime import datetime, timezone

import pytest

from qr_sklad_runtime.runtime import canonical_request_hash, execute_idempotent, run_inbox_once, run_outbox_once


def test_canonical_hash_is_stable_and_includes_command_version():
    a = canonical_request_hash("stock.adjust", {"a": 1, "b": 2})
    assert a == canonical_request_hash("stock.adjust", {"b": 2, "a": 1})
    assert a != canonical_request_hash("stock.issue", {"a": 1, "b": 2})
    assert a != canonical_request_hash("stock.adjust", {"a": 1, "b": 2}, version=2)


def test_canonical_hash_rejects_nan_and_naive_datetime():
    with pytest.raises(ValueError):
        canonical_request_hash("x", {"bad": float("nan")})
    with pytest.raises(TypeError):
        canonical_request_hash("x", {"when": datetime(2026, 1, 1)})


def _connect_factory():
    import psycopg
    return lambda **kwargs: psycopg.connect(os.environ["QR_SKLAD_TEST_DSN"], **kwargs)


@pytest.mark.skipif(os.environ.get("QR_SKLAD_TEST_DSN") is None, reason="PostgreSQL DSN not configured")
def test_execute_idempotent_persists_response_and_replays_once():
    connect = _connect_factory()
    scope, key, event_id, calls = "runtime:test", str(uuid.uuid4()), uuid.uuid4(), []
    def operation(conn):
        calls.append(1)
        conn.execute("INSERT INTO qr_sklad.stock_events(id,event_type,payload) VALUES (%s,'external_sync','{}')", (event_id,))
        return ({"accepted": True}, event_id)
    first = execute_idempotent(connect, scope=scope, idempotency_key=key, command_type="test.command",
                                payload={"a": 1, "b": 2}, operation=operation)
    replay = execute_idempotent(connect, scope=scope, idempotency_key=key, command_type="test.command",
                                 payload={"b": 2, "a": 1}, operation=operation)
    assert not first.replayed and replay.replayed
    assert replay.response == {"accepted": True} and replay.event_id == event_id
    assert calls == [1]


@pytest.mark.skipif(os.environ.get("QR_SKLAD_TEST_DSN") is None, reason="PostgreSQL DSN not configured")
def test_execute_idempotent_rolls_back_key_and_operation_together():
    connect = _connect_factory()
    scope, key = "runtime:rollback", str(uuid.uuid4())
    with pytest.raises(RuntimeError):
        execute_idempotent(connect, scope=scope, idempotency_key=key, command_type="test.rollback",
                           payload={}, operation=lambda conn: (_ for _ in ()).throw(RuntimeError("simulated")))
    event_id = uuid.uuid4()
    def operation(conn):
        conn.execute("INSERT INTO qr_sklad.stock_events(id,event_type,payload) VALUES (%s,'external_sync','{}')", (event_id,))
        return ({"ok": True}, event_id)
    result = execute_idempotent(connect, scope=scope, idempotency_key=key, command_type="test.rollback",
                                payload={}, operation=operation)
    assert not result.replayed


@pytest.mark.skipif(os.environ.get("QR_SKLAD_TEST_DSN") is None, reason="PostgreSQL DSN not configured")
def test_outbox_runtime_claim_send_ack():
    connect = _connect_factory()
    event_id, worker = uuid.uuid4(), uuid.uuid4()
    with connect() as conn:
        conn.execute("INSERT INTO qr_sklad.stock_events(id,event_type,payload) VALUES (%s,'external_sync','{}')", (event_id,))
        conn.execute("INSERT INTO qr_sklad.integration_outbox(event_id,provider,message_type,payload) VALUES (%s,'runtime','deliver','{}')", (event_id,))
    sent = []
    result = run_outbox_once(connect, worker_id=worker, send=lambda row: sent.append(row["id"]), rng=random.Random(1), provider="runtime")
    assert result.claimed == result.succeeded == 1 and sent
    with connect() as conn:
        assert conn.execute("SELECT status FROM qr_sklad.integration_outbox WHERE event_id=%s", (event_id,)).fetchone()[0] == "sent"


@pytest.mark.skipif(os.environ.get("QR_SKLAD_TEST_DSN") is None, reason="PostgreSQL DSN not configured")
def test_inbox_runtime_commits_effect_and_ack_atomically():
    connect = _connect_factory()
    request_id, worker = str(uuid.uuid4()), uuid.uuid4()
    with connect() as conn:
        inbox_id = conn.execute("INSERT INTO qr_sklad.integration_inbox(provider,request_id,event_type,payload) VALUES ('runtime',%s,'test','{}') RETURNING id", (request_id,)).fetchone()[0]
    def handler(conn, row):
        conn.execute("INSERT INTO qr_sklad.stock_events(id,event_type,payload) VALUES (%s,'external_sync','{}')", (uuid.uuid4(),))
    result = run_inbox_once(connect, worker_id=worker, handle=handler, rng=random.Random(2), provider="runtime")
    assert result.claimed == result.succeeded == 1
    with connect() as conn:
        assert conn.execute("SELECT status FROM qr_sklad.integration_inbox WHERE id=%s", (inbox_id,)).fetchone()[0] == "processed"

@pytest.mark.skipif(os.environ.get("QR_SKLAD_TEST_DSN") is None, reason="PostgreSQL DSN not configured")
def test_outbox_runtime_failure_schedules_retry():
    connect = _connect_factory()
    event_id, worker = uuid.uuid4(), uuid.uuid4()
    with connect() as conn:
        conn.execute("INSERT INTO qr_sklad.stock_events(id,event_type,payload) VALUES (%s,'external_sync','{}')", (event_id,))
        outbox_id = conn.execute("INSERT INTO qr_sklad.integration_outbox(event_id,provider,message_type,payload) VALUES (%s,'runtime','retry','{}') RETURNING id", (event_id,)).fetchone()[0]
    def fail(_row):
        raise TimeoutError("provider timeout")
    result = run_outbox_once(connect, worker_id=worker, send=fail, rng=random.Random(3), provider="runtime")
    assert result.claimed == result.retried == 1
    with connect() as conn:
        status, attempts, last_error = conn.execute("SELECT status,attempts,last_error FROM qr_sklad.integration_outbox WHERE id=%s", (outbox_id,)).fetchone()
    assert status == "retry" and attempts == 1 and "provider timeout" in last_error


@pytest.mark.skipif(os.environ.get("QR_SKLAD_TEST_DSN") is None, reason="PostgreSQL DSN not configured")
def test_inbox_runtime_rolls_back_handler_effect_before_retry_ack():
    connect = _connect_factory()
    request_id, worker, event_id = str(uuid.uuid4()), uuid.uuid4(), uuid.uuid4()
    with connect() as conn:
        inbox_id = conn.execute("INSERT INTO qr_sklad.integration_inbox(provider,request_id,event_type,payload) VALUES ('runtime',%s,'failure','{}') RETURNING id", (request_id,)).fetchone()[0]
    def fail(conn, _row):
        conn.execute("INSERT INTO qr_sklad.stock_events(id,event_type,payload) VALUES (%s,'external_sync','{}')", (event_id,))
        raise RuntimeError("handler failure")
    result = run_inbox_once(connect, worker_id=worker, handle=fail, rng=random.Random(4), provider="runtime")
    assert result.claimed == result.retried == 1
    with connect() as conn:
        status, attempts = conn.execute("SELECT status,attempts FROM qr_sklad.integration_inbox WHERE id=%s", (inbox_id,)).fetchone()
        event_count = conn.execute("SELECT count(*) FROM qr_sklad.stock_events WHERE id=%s", (event_id,)).fetchone()[0]
    assert status == "retry" and attempts == 1 and event_count == 0


def test_inbox_unknown_commit_outcome_does_not_send_failure_ack():
    class Cursor:
        def __init__(self, rows):
            self.rows = rows
        def fetchall(self):
            return self.rows
        def fetchone(self):
            return self.rows[0] if self.rows else None

    class FakeConnection:
        def __init__(self, rows=(), fail_on_exit=False):
            self.rows = list(rows)
            self.fail_on_exit = fail_on_exit
            self.statements = []
        def __enter__(self):
            return self
        def __exit__(self, exc_type, exc, tb):
            if self.fail_on_exit and exc_type is None:
                raise RuntimeError("simulated unknown commit outcome")
            return False
        def execute(self, sql, params=()):
            self.statements.append(sql)
            if "claim_inbox" in sql:
                return Cursor(self.rows)
            if "finish_inbox" in sql:
                return Cursor([("processed",)])
            raise AssertionError(sql)

    row = {"id": uuid.uuid4(), "attempts": 1}
    claim_conn = FakeConnection([row])
    processing_conn = FakeConnection(fail_on_exit=True)
    connections = iter([claim_conn, processing_conn])
    calls = []
    def connect(**_kwargs):
        calls.append(1)
        return next(connections)
    with pytest.raises(RuntimeError, match="unknown commit outcome"):
        run_inbox_once(connect, worker_id=uuid.uuid4(), handle=lambda conn, item: None)
    assert len(calls) == 2
    assert sum("finish_inbox" in statement for statement in processing_conn.statements) == 1


@pytest.mark.skipif(os.environ.get("QR_SKLAD_TEST_DSN") is None, reason="PostgreSQL DSN not configured")
def test_outbox_provider_filter_does_not_claim_other_provider_messages():
    connect = _connect_factory()
    event_runtime, event_moysklad, worker = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with connect() as conn:
        conn.execute("INSERT INTO qr_sklad.stock_events(id,event_type,payload) VALUES (%s,'external_sync','{}')",
                     (event_runtime,))
        conn.execute("INSERT INTO qr_sklad.stock_events(id,event_type,payload) VALUES (%s,'external_sync','{}')",
                     (event_moysklad,))
        conn.execute(
            "INSERT INTO qr_sklad.integration_outbox(event_id,provider,message_type,payload) VALUES (%s,'runtime','test','{}')",
            (event_runtime,))
        conn.execute(
            "INSERT INTO qr_sklad.integration_outbox(event_id,provider,message_type,payload) VALUES (%s,'moysklad','test','{}')",
            (event_moysklad,))
    sent = []
    result = run_outbox_once(connect, worker_id=worker, send=lambda row: sent.append(row["provider"]),
                             provider="runtime")
    assert result.claimed == result.succeeded == 1
    assert sent == ["runtime"]
    with connect() as conn:
        statuses = dict(conn.execute(
            "SELECT provider,status FROM qr_sklad.integration_outbox WHERE event_id IN (%s,%s)",
            (event_runtime,event_moysklad)).fetchall())
    assert statuses == {"runtime":"sent","moysklad":"pending"}


def test_retry_time_uses_exponential_backoff_jitter_and_maximum_cap():
    from qr_sklad_runtime.runtime import _retry_time

    class UpperBoundRandom:
        def __init__(self):
            self.bounds = []

        def uniform(self, lower, upper):
            self.bounds.append((lower, upper))
            return upper

    rng = UpperBoundRandom()
    before = datetime.now(timezone.utc)
    first = _retry_time(1, base_seconds=2, max_seconds=5, rng=rng)
    second = _retry_time(2, base_seconds=2, max_seconds=5, rng=rng)
    capped = _retry_time(20, base_seconds=2, max_seconds=5, rng=rng)

    assert rng.bounds == [(1.0, 2.0), (2.0, 4.0), (2.5, 5.0)]
    assert first >= before
    assert second >= first
    assert capped >= second
    assert (capped - before).total_seconds() < 6


@pytest.mark.parametrize(
    ("attempt", "base_seconds", "max_seconds"),
    [(0, 2, 10), (-1, 2, 10), (1, 0, 10), (1, -1, 10), (1, 2, 0), (1, 2, -1)],
)
def test_retry_time_rejects_invalid_attempt_or_bounds(attempt, base_seconds, max_seconds):
    from qr_sklad_runtime.runtime import _retry_time

    with pytest.raises(ValueError, match="retry bounds"):
        _retry_time(attempt, base_seconds=base_seconds, max_seconds=max_seconds, rng=random.Random(1))


def test_outbox_dead_letter_result_and_error_storage_are_bounded():
    class Cursor:
        def __init__(self, rows):
            self.rows = rows

        def fetchall(self):
            return self.rows

        def fetchone(self):
            return self.rows[0] if self.rows else None

    class FakeConnection:
        def __init__(self, rows=(), status=None):
            self.rows = list(rows)
            self.status = status
            self.finish_params = None

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, sql, params=()):
            if "claim_outbox" in sql:
                return Cursor(self.rows)
            if "finish_outbox" in sql:
                self.finish_params = params
                return Cursor([(self.status,)])
            raise AssertionError(sql)

    row = {"id": uuid.uuid4(), "attempts": 7}
    claim = FakeConnection([row])
    finish = FakeConnection(status="dead_letter")
    connections = iter([claim, finish])
    result = run_outbox_once(
        lambda **kwargs: next(connections),
        worker_id=uuid.uuid4(),
        send=lambda item: (_ for _ in ()).throw(TimeoutError("x" * 5000)),
        rng=random.Random(7),
    )

    assert result.claimed == 1
    assert result.succeeded == 0
    assert result.retried == 0
    assert result.dead_lettered == 1
    stored_error = finish.finish_params[2]
    assert stored_error.startswith("TimeoutError: ")
    assert len(stored_error) == 4000


def test_inbox_dead_letter_result_is_counted_after_handler_failure():
    class Cursor:
        def __init__(self, rows):
            self.rows = rows

        def fetchall(self):
            return self.rows

        def fetchone(self):
            return self.rows[0] if self.rows else None

    class FakeConnection:
        def __init__(self, rows=(), status=None):
            self.rows = list(rows)
            self.status = status
            self.finish_params = None

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, sql, params=()):
            if "claim_inbox" in sql:
                return Cursor(self.rows)
            if "finish_inbox" in sql:
                self.finish_params = params
                return Cursor([(self.status,)])
            raise AssertionError(sql)

    row = {"id": uuid.uuid4(), "attempts": 9}
    claim = FakeConnection([row])
    processing = FakeConnection()
    finish = FakeConnection(status="dead_letter")
    connections = iter([claim, processing, finish])

    def fail_handler(_conn, _row):
        raise ValueError("invalid provider payload")

    result = run_inbox_once(
        lambda **kwargs: next(connections),
        worker_id=uuid.uuid4(),
        handle=fail_handler,
        rng=random.Random(9),
    )

    assert result.claimed == 1
    assert result.succeeded == 0
    assert result.retried == 0
    assert result.dead_lettered == 1
    assert "ValueError: invalid provider payload" in finish.finish_params[2]


def test_execute_idempotent_rejects_untrusted_empty_scope_and_key_before_connecting():
    def forbidden_connect(**kwargs):
        pytest.fail("input validation must happen before opening a database connection")

    for scope, key in [("", "key"), ("  ", "key"), ("user:1", ""), ("user:1", "  ")]:
        with pytest.raises(ValueError):
            execute_idempotent(
                forbidden_connect,
                scope=scope,
                idempotency_key=key,
                command_type="test.command",
                payload={},
                operation=lambda _conn: ({"ok": True}, None),
            )
