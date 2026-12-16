"""PostgreSQL 16 migration-ledger acceptance checks."""
import os

import psycopg
import pytest

DSN = os.environ.get("QR_SKLAD_TEST_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="QR_SKLAD_TEST_DSN is not configured")


def test_all_migrations_are_recorded_with_contiguous_versions():
    with psycopg.connect(DSN) as conn:
        rows = conn.execute(
            """
            SELECT version, filename, length(sha256), applied_at IS NOT NULL
            FROM qr_sklad_meta.schema_migrations
            ORDER BY version
            """
        ).fetchall()
    assert [row[0] for row in rows] == list(range(1, 36))
    assert all(row[1].endswith(".sql") and row[2] == 64 and row[3] for row in rows)


def test_runtime_roles_cannot_read_migration_metadata():
    with psycopg.connect(DSN) as conn:
        api = conn.execute(
            """
            SELECT has_schema_privilege('qr_sklad_api', 'qr_sklad_meta', 'USAGE'),
                   has_table_privilege('qr_sklad_api', 'qr_sklad_meta.schema_migrations', 'SELECT')
            """
        ).fetchone()
        worker = conn.execute(
            """
            SELECT has_schema_privilege('qr_sklad_worker', 'qr_sklad_meta', 'USAGE'),
                   has_table_privilege('qr_sklad_worker', 'qr_sklad_meta.schema_migrations', 'SELECT')
            """
        ).fetchone()
    assert api == (False, False)
    assert worker == (False, False)
