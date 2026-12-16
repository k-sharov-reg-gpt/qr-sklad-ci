from __future__ import annotations

import uuid

import pytest

from qr_sklad_runtime import bootstrap_admin, staging_verify


def test_staging_verifier_rejects_non_verify_full_dsn_before_connect(monkeypatch):
    monkeypatch.setattr(staging_verify, "conninfo_to_dict", lambda dsn: {"sslmode": "require"})
    monkeypatch.setattr(
        staging_verify.psycopg,
        "connect",
        lambda *args, **kwargs: pytest.fail("TLS preflight must run before opening a connection"),
    )
    with pytest.raises(staging_verify.VerificationError, match="sslmode=verify-full"):
        staging_verify._verify_one("api", "postgresql://user:secret@db.invalid/warehouse", "qr_sklad_api")


def test_staging_verifier_redacts_connection_exception_details(monkeypatch):
    secret = "postgresql://api_user:very-secret-password@db.invalid/warehouse"
    monkeypatch.setattr(staging_verify, "conninfo_to_dict", lambda dsn: {"sslmode": "verify-full"})
    monkeypatch.setattr(
        staging_verify.psycopg,
        "connect",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError(secret)),
    )
    with pytest.raises(staging_verify.VerificationError) as exc:
        staging_verify._verify_one("api", secret, "qr_sklad_api")
    assert "details redacted" in str(exc.value)
    assert secret not in str(exc.value)
    assert "very-secret-password" not in str(exc.value)


def test_staging_verifier_main_skips_without_both_secret_dsns(monkeypatch, capsys):
    monkeypatch.delenv("QR_SKLAD_STAGING_API_DSN", raising=False)
    monkeypatch.delenv("QR_SKLAD_STAGING_WORKER_DSN", raising=False)
    monkeypatch.setattr(
        staging_verify.psycopg,
        "connect",
        lambda *args, **kwargs: pytest.fail("missing staging DSNs must not connect"),
    )
    assert staging_verify.main() == 2
    output = capsys.readouterr()
    assert "not run" in output.err
    assert "postgresql://" not in output.out + output.err


def test_bootstrap_refuses_to_run_without_explicit_confirmation(monkeypatch):
    monkeypatch.delenv("QR_SKLAD_BOOTSTRAP_CONFIRM", raising=False)
    monkeypatch.setenv("QR_SKLAD_DSN", "postgresql://unused")
    monkeypatch.setenv("QR_SKLAD_BOOTSTRAP_LOGIN", "admin")
    monkeypatch.setenv("QR_SKLAD_BOOTSTRAP_DISPLAY_NAME", "Administrator")
    monkeypatch.setenv("QR_SKLAD_BOOTSTRAP_PASSWORD", "a-long-test-password")
    monkeypatch.setattr(
        bootstrap_admin.psycopg,
        "connect",
        lambda *args, **kwargs: pytest.fail("bootstrap confirmation must be checked before DB"),
    )
    with pytest.raises(SystemExit, match="CREATE_FIRST_ADMIN"):
        bootstrap_admin.main()


def test_bootstrap_refuses_incomplete_configuration_before_connect(monkeypatch):
    monkeypatch.setenv("QR_SKLAD_BOOTSTRAP_CONFIRM", "CREATE_FIRST_ADMIN")
    monkeypatch.setenv("QR_SKLAD_DSN", "postgresql://unused")
    monkeypatch.delenv("QR_SKLAD_BOOTSTRAP_LOGIN", raising=False)
    monkeypatch.setenv("QR_SKLAD_BOOTSTRAP_DISPLAY_NAME", "Administrator")
    monkeypatch.setenv("QR_SKLAD_BOOTSTRAP_PASSWORD", "a-long-test-password")
    monkeypatch.setattr(
        bootstrap_admin.psycopg,
        "connect",
        lambda *args, **kwargs: pytest.fail("incomplete bootstrap config must not connect"),
    )
    with pytest.raises(SystemExit, match="are required"):
        bootstrap_admin.main()


def test_bootstrap_refuses_invalid_login_and_display_name_before_connect(monkeypatch):
    monkeypatch.setenv("QR_SKLAD_BOOTSTRAP_CONFIRM", "CREATE_FIRST_ADMIN")
    monkeypatch.setenv("QR_SKLAD_DSN", "postgresql://unused")
    monkeypatch.setenv("QR_SKLAD_BOOTSTRAP_LOGIN", "   ")
    monkeypatch.setenv("QR_SKLAD_BOOTSTRAP_DISPLAY_NAME", "Administrator")
    monkeypatch.setenv("QR_SKLAD_BOOTSTRAP_PASSWORD", "a-long-test-password")
    monkeypatch.setattr(
        bootstrap_admin.psycopg,
        "connect",
        lambda *args, **kwargs: pytest.fail("invalid bootstrap identity must not connect"),
    )
    with pytest.raises(SystemExit, match="Invalid login/display name"):
        bootstrap_admin.main()


def test_bootstrap_refuses_when_an_admin_already_exists(monkeypatch):
    statements = []

    class Cursor:
        def fetchone(self):
            return (uuid.UUID(int=7),)

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, sql, params=()):
            statements.append(sql)
            return Cursor()

    monkeypatch.setenv("QR_SKLAD_BOOTSTRAP_CONFIRM", "CREATE_FIRST_ADMIN")
    monkeypatch.setenv("QR_SKLAD_DSN", "postgresql://unused")
    monkeypatch.setenv("QR_SKLAD_BOOTSTRAP_LOGIN", "new-admin")
    monkeypatch.setenv("QR_SKLAD_BOOTSTRAP_DISPLAY_NAME", "New Administrator")
    monkeypatch.setenv("QR_SKLAD_BOOTSTRAP_PASSWORD", "a-long-test-password")
    monkeypatch.setattr(bootstrap_admin, "_password_hash", lambda password: "test-hash")
    monkeypatch.setattr(bootstrap_admin.psycopg, "connect", lambda *args, **kwargs: Connection())

    with pytest.raises(SystemExit, match="administrator already exists"):
        bootstrap_admin.main()
    assert not any("INSERT INTO qr_sklad.app_users" in sql for sql in statements)


def test_bootstrap_creates_first_admin_with_hashed_password_and_no_plaintext_output(
    monkeypatch, capsys
):
    user_id = uuid.UUID("11111111-1111-4111-8111-111111111111")
    statements = []

    class Cursor:
        def fetchone(self):
            return (user_id,)

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, sql, params=()):
            statements.append((sql, params))
            if "SELECT 1 FROM qr_sklad.user_roles" in sql:
                return type("EmptyCursor", (), {"fetchone": lambda self: None})()
            return Cursor()

    password = "correct horse battery staple"
    monkeypatch.setenv("QR_SKLAD_BOOTSTRAP_CONFIRM", "CREATE_FIRST_ADMIN")
    monkeypatch.setenv("QR_SKLAD_DSN", "postgresql://unused")
    monkeypatch.setenv("QR_SKLAD_BOOTSTRAP_LOGIN", "first-admin")
    monkeypatch.setenv("QR_SKLAD_BOOTSTRAP_DISPLAY_NAME", "First Administrator")
    monkeypatch.setenv("QR_SKLAD_BOOTSTRAP_PASSWORD", password)
    monkeypatch.setattr(bootstrap_admin, "_password_hash", lambda value: "scrypt$test$hashed-value")
    monkeypatch.setattr(bootstrap_admin.psycopg, "connect", lambda *args, **kwargs: Connection())

    bootstrap_admin.main()

    user_insert = next(params for sql, params in statements if "INSERT INTO qr_sklad.app_users" in sql)
    assert user_insert == ("first-admin", "First Administrator", "scrypt$test$hashed-value")
    assert password not in capsys.readouterr().out
