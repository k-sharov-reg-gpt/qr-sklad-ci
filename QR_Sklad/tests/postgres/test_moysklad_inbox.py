from __future__ import annotations

import os
import uuid

import psycopg
import pytest

from qr_sklad_integrations.moysklad import run_moysklad_inbox_once

DSN = os.environ.get("QR_SKLAD_TEST_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="QR_SKLAD_TEST_DSN is not configured")


def connect_factory(**kwargs):
    return psycopg.connect(DSN, **kwargs)


def test_moysklad_inbox_worker_records_external_event_without_stock_mutation():
    provider_request, other_request = str(uuid.uuid4()), str(uuid.uuid4())
    with psycopg.connect(DSN) as conn:
        inbox_id = conn.execute(
            """INSERT INTO qr_sklad.integration_inbox(provider,request_id,event_type,payload)
               VALUES ('moysklad',%s,'product.updated','{"id":"provider-product-1"}') RETURNING id""",
            (provider_request,)).fetchone()[0]
        other_id = conn.execute(
            """INSERT INTO qr_sklad.integration_inbox(provider,request_id,event_type,payload)
               VALUES ('other-provider',%s,'unrelated','{}') RETURNING id""",
            (other_request,)).fetchone()[0]
    with psycopg.connect(DSN) as conn:
        balances_before = conn.execute("SELECT count(*) FROM qr_sklad.stock_balances").fetchone()[0]
    result = run_moysklad_inbox_once(connect_factory, worker_id=uuid.uuid4(), limit=10)
    assert result.claimed == result.succeeded == 1
    with psycopg.connect(DSN) as conn:
        status = conn.execute("SELECT status FROM qr_sklad.integration_inbox WHERE id=%s",
                              (inbox_id,)).fetchone()[0]
        other_status = conn.execute("SELECT status FROM qr_sklad.integration_inbox WHERE id=%s",
                                    (other_id,)).fetchone()[0]
        event = conn.execute(
            """SELECT id,payload FROM qr_sklad.stock_events
               WHERE event_type='external_sync' AND payload->>'request_id'=%s""",
            (provider_request,)).fetchone()
        audit_count = conn.execute(
            """SELECT count(*) FROM qr_sklad.audit_log
               WHERE action='integration.webhook_ingested' AND entity_id=%s""", (inbox_id,)).fetchone()[0]
        stock_balance_count = conn.execute("SELECT count(*) FROM qr_sklad.stock_balances").fetchone()[0]
    assert status == "processed"
    assert other_status == "received"
    assert event[1]["provider"] == "moysklad"
    assert audit_count == 1
    assert stock_balance_count == balances_before
