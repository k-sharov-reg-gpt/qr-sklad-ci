from pathlib import Path
import re

import pytest

from qr_sklad_runtime.migrate import (
    MigrationError,
    discover_migrations,
    normalize_migration_sql,
    validate_database_identity,
)

MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "db" / "migrations"


def test_normalize_removes_only_file_level_transaction_pair():
    source = "-- header\nBEGIN;\nCREATE TABLE sample(id integer);\nCOMMIT;\n"
    assert normalize_migration_sql(source) == "-- header\nCREATE TABLE sample(id integer);\n"


def test_normalize_leaves_migration_without_transaction_pair_unchanged():
    source = "CREATE TABLE sample(id integer);\n"
    assert normalize_migration_sql(source) == source


def test_normalize_rejects_ambiguous_transaction_markers():
    with pytest.raises(MigrationError):
        normalize_migration_sql("BEGIN;\nSELECT 1;\n")
    with pytest.raises(MigrationError):
        normalize_migration_sql("BEGIN;\nBEGIN;\nSELECT 1;\nCOMMIT;\n")


def test_discover_migrations_requires_contiguous_numbering(tmp_path: Path):
    (tmp_path / "0001_first.sql").write_text("SELECT 1;\n", encoding="utf-8")
    (tmp_path / "0003_third.sql").write_text("SELECT 3;\n", encoding="utf-8")
    with pytest.raises(MigrationError):
        discover_migrations(tmp_path)


@pytest.mark.parametrize("database", ["qr_sklad_test", "qr_sklad_staging", "warehouse_restore", "warehouse_drill"])
def test_validate_database_identity_accepts_isolated_names(database):
    validate_database_identity(database, 160003)


@pytest.mark.parametrize("database", ["qr_sklad", "production", "qr_sklad_prod", "postgres"])
def test_validate_database_identity_rejects_non_isolated_names(database):
    with pytest.raises(MigrationError):
        validate_database_identity(database, 160003)


def test_validate_database_identity_requires_postgresql_16():
    with pytest.raises(MigrationError):
        validate_database_identity("qr_sklad_test", 150008)


def test_normalize_preserves_transaction_keywords_inside_function_body():
    source = (
        "BEGIN;\n"
        "CREATE FUNCTION sample() RETURNS void LANGUAGE plpgsql AS $$\n"
        "BEGIN;\n"
        "  PERFORM 1;\n"
        "END;\n"
        "$$;\n"
        "COMMIT;\n"
    )
    normalized = normalize_migration_sql(source)
    assert normalized.startswith("CREATE FUNCTION")
    assert "BEGIN;\n  PERFORM 1;" in normalized
    assert not normalized.endswith("COMMIT;\n")


def test_checked_in_migrations_have_expected_outer_transaction_boundaries():
    migrations = discover_migrations(MIGRATIONS_DIR)
    assert [number for number, _ in migrations] == list(range(1, 36))
    for number, path in migrations:
        lines = path.read_text(encoding="utf-8").splitlines()
        begins = [line for line in lines if re.fullmatch(r"\\s*BEGIN\\s*;\\s*", line, re.I)]
        commits = [line for line in lines if re.fullmatch(r"\\s*COMMIT\\s*;\\s*", line, re.I)]
        if number == 30:
            assert not begins and not commits
        else:
            assert len(begins) == 1 and len(commits) == 1
        normalize_migration_sql("\\n".join(lines) + "\\n")
