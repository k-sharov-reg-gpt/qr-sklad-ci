import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest

DSN = os.environ.get("QR_SKLAD_TEST_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="QR_SKLAD_TEST_DSN is not configured")


def seed_event():
    event_id = uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "INSERT INTO qr_sklad.stock_events(id,event_type,payload) VALUES (%s,'external_sync','{}')",
            (event_id,),
        )
    return event_id


def test_idempotency_first_execution_and_replay():
    scope, key, digest, event = "test:api", str(uuid.uuid4()), "a" * 64, uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        result = conn.execute(
            "SELECT * FROM qr_sklad.begin_idempotent_request(%s,%s,%s)",
            (scope, key, digest),
        ).fetchone()
        assert result[0] == "started"
        conn.execute(
            "INSERT INTO qr_sklad.stock_events(id,event_type,payload) VALUES (%s,'external_sync','{}')",
            (event,),
        )
        conn.execute(
            "SELECT qr_sklad.complete_idempotent_request(%s,%s,%s,%s::jsonb,%s)",
            (scope, key, digest, '{"ok":true,"reference":"abc"}', event),
        )
    with psycopg.connect(DSN) as conn:
        result = conn.execute(
            "SELECT * FROM qr_sklad.begin_idempotent_request(%s,%s,%s)",
            (scope, key, digest),
        ).fetchone()
        assert result[0] == "replay"
        assert result[1] == {"ok": True, "reference": "abc"}
        assert result[2] == event


def test_idempotency_rejects_same_key_with_different_hash():
    scope, key = "test:conflict", str(uuid.uuid4())
    with psycopg.connect(DSN) as conn:
        conn.execute("SELECT * FROM qr_sklad.begin_idempotent_request(%s,%s,%s)", (scope, key, "b" * 64))
        conn.execute(
            "SELECT qr_sklad.complete_idempotent_request(%s,%s,%s,%s::jsonb,NULL)",
            (scope, key, "b" * 64, '{"ok":true}'),
        )
    with psycopg.connect(DSN) as conn:
        with pytest.raises(psycopg.errors.InvalidParameterValue):
            conn.execute("SELECT * FROM qr_sklad.begin_idempotent_request(%s,%s,%s)", (scope, key, "c" * 64))


def test_idempotency_rollback_allows_safe_retry():
    scope, key = "test:rollback", str(uuid.uuid4())
    with pytest.raises(RuntimeError):
        with psycopg.connect(DSN) as conn:
            with conn.transaction():
                conn.execute("SELECT * FROM qr_sklad.begin_idempotent_request(%s,%s,%s)", (scope, key, "d" * 64))
                raise RuntimeError("simulate failure before commit")
    with psycopg.connect(DSN) as conn:
        result = conn.execute(
            "SELECT * FROM qr_sklad.begin_idempotent_request(%s,%s,%s)",
            (scope, key, "d" * 64),
        ).fetchone()
        assert result[0] == "started"


def test_idempotency_retry_after_commit_returns_stored_response():
    scope, key, digest, event = "test:timeout-after-commit", str(uuid.uuid4()), "f" * 64, uuid.uuid4()
    # Simulate the client losing the HTTP response after the DB transaction committed.
    with psycopg.connect(DSN) as conn:
        assert conn.execute(
            "SELECT outcome FROM qr_sklad.begin_idempotent_request(%s,%s,%s)",
            (scope, key, digest),
        ).fetchone()[0] == "started"
        conn.execute(
            "INSERT INTO qr_sklad.stock_events(id,event_type,payload) VALUES (%s,'external_sync','{}')",
            (event,),
        )
        conn.execute(
            "SELECT qr_sklad.complete_idempotent_request(%s,%s,%s,%s::jsonb,%s)",
            (scope, key, digest, '{"accepted":true}', event),
        )
    with psycopg.connect(DSN) as conn:
        replay = conn.execute(
            "SELECT * FROM qr_sklad.begin_idempotent_request(%s,%s,%s)",
            (scope, key, digest),
        ).fetchone()
        assert replay == ("replay", {"accepted": True}, event)
        assert conn.execute("SELECT count(*) FROM qr_sklad.stock_events WHERE id=%s", (event,)).fetchone()[0] == 1


def test_inbox_worker_retry_then_dead_letter():
    event_id = str(uuid.uuid4())
    with psycopg.connect(DSN) as conn:
        inbox_id = conn.execute(
            """INSERT INTO qr_sklad.integration_inbox(provider,request_id,event_type,payload,max_attempts)
               VALUES ('test',%s,'updated','{}',2) RETURNING id""",
            (event_id,),
        ).fetchone()[0]
    worker = uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        claimed = conn.execute("SELECT id,attempts FROM qr_sklad.claim_inbox(%s,10,interval '1 minute','test')", (worker,)).fetchall()
        assert (inbox_id, 1) in claimed
        assert conn.execute(
            "SELECT qr_sklad.finish_inbox(%s,%s,false,'temporary failure',now())",
            (inbox_id, worker),
        ).fetchone()[0] == "retry"
    with psycopg.connect(DSN) as conn:
        assert conn.execute("SELECT id,attempts FROM qr_sklad.claim_inbox(%s,10,interval '1 minute','test')", (worker,)).fetchone() == (inbox_id, 2)
        assert conn.execute(
            "SELECT qr_sklad.finish_inbox(%s,%s,false,'permanent failure',now())",
            (inbox_id, worker),
        ).fetchone()[0] == "dead_letter"


def test_parallel_inbox_claim_uses_skip_locked():
    request_id = str(uuid.uuid4())
    with psycopg.connect(DSN) as conn:
        inbox_id = conn.execute(
            """INSERT INTO qr_sklad.integration_inbox(provider,request_id,event_type,payload)
               VALUES ('test',%s,'updated','{}') RETURNING id""",
            (request_id,),
        ).fetchone()[0]
    worker1, worker2 = uuid.uuid4(), uuid.uuid4()
    locked = threading.Event()
    release = threading.Event()

    def first_claim():
        with psycopg.connect(DSN) as conn:
            rows = conn.execute(
                "SELECT id,attempts FROM qr_sklad.claim_inbox(%s,1,interval '1 minute','test')",
                (worker1,),
            ).fetchall()
            assert rows == [(inbox_id, 1)]
            locked.set()
            assert release.wait(timeout=10)
        return rows

    def second_claim():
        assert locked.wait(timeout=10)
        with psycopg.connect(DSN) as conn:
            return conn.execute(
                "SELECT id FROM qr_sklad.claim_inbox(%s,1,interval '1 minute','test')",
                (worker2,),
            ).fetchall()

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(first_claim)
        second = pool.submit(second_claim)
        assert locked.wait(timeout=10)
        assert second.result(timeout=10) == []
        release.set()
        first.result(timeout=10)
    with psycopg.connect(DSN) as conn:
        assert conn.execute("SELECT attempts,lease_owner FROM qr_sklad.integration_inbox WHERE id=%s", (inbox_id,)).fetchone() == (1, worker1)


def test_outbox_worker_lease_prevents_double_claim_and_allows_reclaim():
    event_id = seed_event()
    with psycopg.connect(DSN) as conn:
        outbox_id = conn.execute(
            """INSERT INTO qr_sklad.integration_outbox(event_id,provider,message_type,payload)
               VALUES (%s,'test','sync','{}') RETURNING id""",
            (event_id,),
        ).fetchone()[0]
    worker1, worker2 = uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(DSN) as conn1:
        claimed = conn1.execute(
            "SELECT id,attempts FROM qr_sklad.claim_outbox(%s,1,interval '100 milliseconds','test')",
            (worker1,),
        ).fetchone()
        assert claimed == (outbox_id, 1)
    with psycopg.connect(DSN) as conn2:
        assert conn2.execute(
            "SELECT id FROM qr_sklad.claim_outbox(%s,1,interval '1 minute','test')",
            (worker2,),
        ).fetchone() is None
    time.sleep(0.15)
    with psycopg.connect(DSN) as conn:
        assert conn.execute(
            "SELECT id,attempts FROM qr_sklad.claim_outbox(%s,1,interval '1 minute','test')",
            (worker2,),
        ).fetchone() == (outbox_id, 2)
        assert conn.execute(
            "SELECT qr_sklad.finish_outbox(%s,%s,true,NULL,NULL)",
            (outbox_id, worker2),
        ).fetchone()[0] == "sent"
    # A stale worker's acknowledgement is rejected in its own transaction;
    # its expected exception cannot roll back the successful worker's commit.
    with psycopg.connect(DSN) as stale_conn:
        with pytest.raises(psycopg.errors.NoDataFound):
            stale_conn.execute("SELECT qr_sklad.finish_outbox(%s,%s,true,NULL,NULL)", (outbox_id, worker1))
    with psycopg.connect(DSN) as conn:
        status = conn.execute("SELECT status,attempts FROM qr_sklad.integration_outbox WHERE id=%s", (outbox_id,)).fetchone()
        assert status == ("sent", 2)


def test_concurrent_same_idempotency_key_executes_once_and_replays():
    scope, key, digest, event = "test:concurrent", str(uuid.uuid4()), "e" * 64, uuid.uuid4()
    started = threading.Event()
    release = threading.Event()

    def first_request():
        with psycopg.connect(DSN) as conn:
            result = conn.execute(
                "SELECT * FROM qr_sklad.begin_idempotent_request(%s,%s,%s)",
                (scope, key, digest),
            ).fetchone()
            assert result[0] == "started"
            started.set()
            assert release.wait(timeout=10)
            conn.execute(
                "INSERT INTO qr_sklad.stock_events(id,event_type,payload) VALUES (%s,'external_sync','{}')",
                (event,),
            )
            conn.execute(
                "SELECT qr_sklad.complete_idempotent_request(%s,%s,%s,%s::jsonb,%s)",
                (scope, key, digest, '{"ok":true}', event),
            )
        return "committed"

    def concurrent_retry():
        assert started.wait(timeout=10)
        with psycopg.connect(DSN) as conn:
            return conn.execute(
                "SELECT * FROM qr_sklad.begin_idempotent_request(%s,%s,%s)",
                (scope, key, digest),
            ).fetchone()

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(first_request)
        second = pool.submit(concurrent_retry)
        assert started.wait(timeout=10)
        release.set()
        assert first.result(timeout=10) == "committed"
        replay = second.result(timeout=10)
    assert replay[0] == "replay"
    assert replay[2] == event
    with psycopg.connect(DSN) as conn:
        assert conn.execute("SELECT count(*) FROM qr_sklad.stock_events WHERE id=%s", (event,)).fetchone()[0] == 1


def test_expired_worker_lease_reaches_dead_letter_after_attempt_limit():
    event_id = seed_event()
    with psycopg.connect(DSN) as conn:
        outbox_id = conn.execute(
            """INSERT INTO qr_sklad.integration_outbox(event_id,provider,message_type,payload,max_attempts)
               VALUES (%s,'test','crash-loop','{}',1) RETURNING id""",
            (event_id,),
        ).fetchone()[0]
    worker = uuid.uuid4()
    with psycopg.connect(DSN) as conn:
        assert conn.execute(
            "SELECT id FROM qr_sklad.claim_outbox(%s,1,interval '100 milliseconds','test')",
            (worker,),
        ).fetchone() == (outbox_id,)
    time.sleep(0.15)
    with psycopg.connect(DSN) as conn:
        assert conn.execute(
            "SELECT id FROM qr_sklad.claim_outbox(%s,1,interval '1 minute','test')",
            (uuid.uuid4(),),
        ).fetchone() is None
        status = conn.execute(
            "SELECT status,attempts,lease_owner FROM qr_sklad.integration_outbox WHERE id=%s",
            (outbox_id,),
        ).fetchone()
        assert status == ("dead_letter", 1, None)
