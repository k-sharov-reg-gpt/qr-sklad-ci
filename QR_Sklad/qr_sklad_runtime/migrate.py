"""Fail-closed, resumable PostgreSQL migration runner for isolated databases.

Each migration and its checksum-ledger row commit in the same transaction.
Published SQL files are not rewritten: their outer BEGIN/COMMIT lines are
removed from the in-memory execution copy, then run inside this transaction.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import sys
from typing import Iterable

import psycopg

MIGRATION_CONFIRMATION = "APPLY_TO_ISOLATED_DATABASE"
MIGRATION_DSN_ENV = "QR_SKLAD_MIGRATION_DSN"
LEDGER_SCHEMA = "qr_sklad_meta"
LEDGER_TABLE = "schema_migrations"
LOCK_KEY = "qr_sklad:migrations"
MIGRATION_NAME = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")
SAFE_DATABASE_SUFFIX = re.compile(r"_(?:test|staging|restore|drill)$")


class MigrationError(RuntimeError):
    """Raised when migration preconditions or history are inconsistent."""


def normalize_migration_sql(source: str) -> str:
    """Remove only the file-level transaction pair, leaving function bodies intact.

    SQL migrations use a file-level standalone BEGIN; and COMMIT; pair.
    Only the first BEGIN and last COMMIT are removed, preserving any transaction
    keywords inside function bodies. Migration 0030 intentionally has neither;
    the runner still wraps it. A one-sided pair is rejected.
    """
    lines = source.splitlines()
    begins: list[int] = []
    commits: list[int] = []
    dollar_quote: str | None = None

    # Transaction markers inside PostgreSQL dollar-quoted function bodies are
    # data, not file-level transaction statements. Track those bodies so only
    # standalone markers at SQL top level are considered.
    for index, line in enumerate(lines):
        if dollar_quote is None:
            if re.fullmatch(r"\s*BEGIN\s*;\s*", line, re.I):
                begins.append(index)
            elif re.fullmatch(r"\s*COMMIT\s*;\s*", line, re.I):
                commits.append(index)

        cursor = 0
        while cursor < len(line):
            if dollar_quote is None and line.startswith("--", cursor):
                break
            if line.startswith("/*", cursor):
                end = line.find("*/", cursor + 2)
                if end < 0:
                    break
                cursor = end + 2
                continue
            if line[cursor] == "$":
                match = re.match(r"\$(?:[A-Za-z_][A-Za-z0-9_]*)?\$", line[cursor:])
                if match:
                    delimiter = match.group(0)
                    if dollar_quote is None:
                        dollar_quote = delimiter
                    elif delimiter == dollar_quote:
                        dollar_quote = None
                    cursor += len(delimiter)
                    continue
            cursor += 1

    if not begins and not commits:
        return source
    if len(begins) != 1 or len(commits) != 1 or begins[0] >= commits[0]:
        raise MigrationError("migration has ambiguous transaction markers")
    del lines[commits[0]]
    del lines[begins[0]]
    return "\n".join(lines) + ("\n" if source.endswith("\n") else "")


def discover_migrations(directory: Path) -> list[tuple[int, Path]]:
    found: list[tuple[int, Path]] = []
    for path in directory.glob("*.sql"):
        match = MIGRATION_NAME.fullmatch(path.name)
        if not match:
            raise MigrationError(f"unexpected SQL migration filename: {path.name}")
        found.append((int(match.group(1)), path))
    found.sort(key=lambda item: item[0])
    if not found:
        raise MigrationError("no SQL migrations found")
    expected = list(range(1, len(found) + 1))
    actual = [number for number, _ in found]
    if actual != expected:
        raise MigrationError(f"migration sequence must be contiguous from 0001; found {actual}")
    return found


def validate_database_identity(database_name: str, server_version_num: int) -> None:
    if not SAFE_DATABASE_SUFFIX.search(database_name):
        raise MigrationError(
            "refusing non-isolated database; name must end in _test, _staging, _restore or _drill"
        )
    if server_version_num // 10000 != 16:
        raise MigrationError("this release candidate is validated only for PostgreSQL 16")


def _initialize_ledger(conn: psycopg.Connection) -> None:
    qr_schema, meta_schema = conn.execute(
        "SELECT to_regnamespace('qr_sklad'), to_regnamespace('qr_sklad_meta')"
    ).fetchone()
    if qr_schema is not None and meta_schema is None:
        raise MigrationError(
            "qr_sklad schema exists without migration ledger; manual reconciliation is required"
        )
    if meta_schema is not None:
        exists = conn.execute(
            "SELECT to_regclass('qr_sklad_meta.schema_migrations')"
        ).fetchone()[0]
        if exists is None:
            raise MigrationError("migration metadata schema exists but its ledger table is missing")
        ledger_count = conn.execute(
            "SELECT count(*) FROM qr_sklad_meta.schema_migrations"
        ).fetchone()[0]
        if qr_schema is not None and ledger_count == 0:
            raise MigrationError(
                "qr_sklad schema exists but the migration ledger is empty; manual reconciliation is required"
            )
        if qr_schema is None and ledger_count > 0:
            raise MigrationError(
                "migration ledger has applied versions but qr_sklad schema is absent"
            )
        return

    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (LOCK_KEY,))
        conn.execute("CREATE SCHEMA IF NOT EXISTS qr_sklad_meta")
        conn.execute("REVOKE ALL ON SCHEMA qr_sklad_meta FROM PUBLIC")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS qr_sklad_meta.schema_migrations (
                version integer PRIMARY KEY CHECK (version > 0),
                filename text NOT NULL UNIQUE,
                sha256 char(64) NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
                applied_at timestamptz NOT NULL DEFAULT now()
            )
            """
        )
        conn.execute("REVOKE ALL ON TABLE qr_sklad_meta.schema_migrations FROM PUBLIC")


def apply_migrations(dsn: str, directory: Path) -> dict[str, object]:
    migrations = discover_migrations(directory)
    applied: list[int] = []
    skipped: list[int] = []

    # autocommit=True lets each explicit transaction context be the exact
    # boundary for one migration plus its ledger record.
    with psycopg.connect(dsn, autocommit=True, connect_timeout=10) as conn:
        database_name, server_version_num = conn.execute(
            "SELECT current_database(), current_setting('server_version_num')::integer"
        ).fetchone()
        validate_database_identity(database_name, server_version_num)
        _initialize_ledger(conn)

        rows = conn.execute(
            "SELECT version, filename, sha256 FROM qr_sklad_meta.schema_migrations ORDER BY version"
        ).fetchall()
        ledger = {int(version): (filename, sha256.strip()) for version, filename, sha256 in rows}
        expected_versions = list(range(1, max(ledger, default=0) + 1))
        if sorted(ledger) != expected_versions:
            raise MigrationError("migration ledger contains a version gap")
        if set(ledger) - {number for number, _ in migrations}:
            raise MigrationError("migration ledger contains versions absent from this checkout")

        for version, path in migrations:
            source_bytes = path.read_bytes()
            checksum = hashlib.sha256(source_bytes).hexdigest()
            existing = ledger.get(version)
            if existing is not None:
                if existing != (path.name, checksum):
                    raise MigrationError(
                        f"migration {version:04d} differs from the checksum recorded in the database"
                    )
                skipped.append(version)
                continue

            normalized_sql = normalize_migration_sql(source_bytes.decode("utf-8"))
            try:
                with conn.transaction():
                    conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (LOCK_KEY,))
                    concurrent = conn.execute(
                        "SELECT filename, sha256 FROM qr_sklad_meta.schema_migrations WHERE version=%s",
                        (version,),
                    ).fetchone()
                    if concurrent is not None:
                        if concurrent != (path.name, checksum):
                            raise MigrationError(
                                f"migration {version:04d} conflicts with concurrently recorded history"
                            )
                        skipped.append(version)
                        continue
                    previous = conn.execute(
                        "SELECT COALESCE(max(version), 0) FROM qr_sklad_meta.schema_migrations"
                    ).fetchone()[0]
                    if previous != version - 1:
                        raise MigrationError(
                            f"cannot apply {version:04d}; expected previous version {version - 1:04d}, found {previous:04d}"
                        )
                    conn.execute(normalized_sql, prepare=False)
                    conn.execute(
                        """
                        INSERT INTO qr_sklad_meta.schema_migrations(version, filename, sha256)
                        VALUES (%s, %s, %s)
                        """,
                        (version, path.name, checksum),
                    )
                applied.append(version)
            except Exception as exc:
                print(
                    f"Migration {version:04d} failed; its SQL and ledger update were rolled back "
                    f"({type(exc).__name__}).",
                    file=sys.stderr,
                )
                raise

    return {
        "database": database_name,
        "applied": applied,
        "already_applied": skipped,
        "total": len(migrations),
    }


def main(argv: Iterable[str] | None = None) -> int:
    del argv  # reserved for a future explicit CLI interface
    if os.environ.get("QR_SKLAD_MIGRATION_CONFIRM") != MIGRATION_CONFIRMATION:
        print(
            f"Refusing migrations: set QR_SKLAD_MIGRATION_CONFIRM={MIGRATION_CONFIRMATION}",
            file=sys.stderr,
        )
        return 2
    dsn = os.environ.get(MIGRATION_DSN_ENV)
    if not dsn:
        print(f"Refusing migrations: {MIGRATION_DSN_ENV} is not set", file=sys.stderr)
        return 2

    migration_dir = Path(__file__).resolve().parents[1] / "db" / "migrations"
    try:
        result = apply_migrations(dsn, migration_dir)
    except Exception as exc:
        print(f"Migration run stopped safely: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(
        f"Migration run complete for isolated database {result['database']}: "
        f"{len(result['applied'])} applied, {len(result['already_applied'])} already applied, "
        f"{result['total']} total."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
