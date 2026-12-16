"""Static and shell-level regression tests for the remote deployment bundle."""
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
DEPLOY = ROOT / "deploy"
SCRIPTS = ROOT / "scripts"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_api_and_worker_units_use_separate_environment_files_and_hardened_service_user():
    api = read(DEPLOY / "qr-sklad-api.service")
    worker = read(DEPLOY / "qr-sklad-worker.service")

    assert "WorkingDirectory=/opt/qr-sklad/QR_Sklad" in api
    assert "Sklad_Proekt" not in api
    assert "User=qr-sklad" in api and "Group=qr-sklad" in api
    assert "EnvironmentFile=/etc/qr-sklad/api.env" in api
    assert "qr_sklad_runtime.api:create_app()" in api
    assert "127.0.0.1:8080" in api

    assert "WorkingDirectory=/opt/qr-sklad/QR_Sklad" in worker
    assert "Sklad_Proekt" not in worker
    assert "User=qr-sklad" in worker and "Group=qr-sklad" in worker
    assert "EnvironmentFile=/etc/qr-sklad/worker.env" in worker
    assert "-m qr_sklad_runtime.worker" in worker
    assert "KillSignal=SIGTERM" in worker

    for unit in (api, worker):
        assert "NoNewPrivileges=true" in unit
        assert "PrivateTmp=true" in unit
        assert "ProtectSystem=strict" in unit
        assert "ProtectHome=true" in unit
        assert "ProtectKernelTunables=true" in unit
        assert "ProtectKernelModules=true" in unit
        assert "ProtectControlGroups=true" in unit
        assert "RestrictSUIDSGID=true" in unit
        assert "UMask=0077" in unit


def test_api_and_worker_environment_examples_are_separate_and_require_verified_tls():
    api = read(DEPLOY / "api.env.example")
    worker = read(DEPLOY / "worker.env.example")
    assert "QR_SKLAD_DSN=" in api and "qr_sklad_api_login" in api
    assert "QR_SKLAD_DSN=" in worker and "qr_sklad_worker_login" in worker
    assert "sslmode=verify-full" in api
    assert "sslmode=verify-full" in worker
    assert "QR_SKLAD_WORKER_ACTOR_ID=" in worker
    assert "QR_SKLAD_METRICS_TOKEN=" in api
    assert "QR_SKLAD_MOYSKLAD_WEBHOOK_SECRET=" in api
    assert "QR_SKLAD_NOTIFICATION_WEBHOOK_SECRET=" in worker
    assert "REPLACE_ME" in api and "REPLACE_ME" in worker


def test_nginx_example_terminates_tls_limits_login_and_hides_backend_listener():
    nginx = read(DEPLOY / "nginx-qr-sklad.conf.example")
    assert "listen 443 ssl" in nginx
    assert "ssl_protocols TLSv1.2 TLSv1.3" in nginx
    assert "client_max_body_size 1m" in nginx
    assert "limit_req zone=qr_login" in nginx
    assert "proxy_pass http://127.0.0.1:8080" in nginx
    assert "proxy_set_header X-Forwarded-Proto https" in nginx


def test_backup_and_restore_shell_scripts_pass_bash_syntax_check():
    for script in (SCRIPTS / "backup_postgres.sh", SCRIPTS / "restore_drill.sh"):
        result = subprocess.run(
            ["bash", "-n", str(script)], capture_output=True, text=True, check=False
        )
        assert result.returncode == 0, result.stderr


def test_restore_drill_fails_closed_without_explicit_isolated_target_and_checksum():
    restore = read(SCRIPTS / "restore_drill.sh")
    assert 'QR_SKLAD_RESTORE_CONFIRM:-' in restore
    assert 'RESTORE_TO_ISOLATED_DATABASE' in restore
    assert '(_restore|_drill)$' in restore
    assert 'Backup checksum sidecar is required' in restore
    assert 'sha256sum -c' in restore
    assert restore.index("Backup checksum sidecar is required") < restore.index("pg_restore --clean")


def test_backup_script_creates_private_verified_custom_format_archive():
    backup = read(SCRIPTS / "backup_postgres.sh")
    assert 'pg_dump --format=custom' in backup
    assert 'chmod 0700' in backup
    assert 'umask 077' in backup
    assert 'pg_restore --list' in backup
    assert 'sha256sum' in backup


def test_every_openapi_path_has_a_runtime_route_match():
    import re

    spec = read(ROOT / "openapi.yaml")
    api = read(ROOT / "qr_sklad_runtime" / "api.py")
    documented = re.findall(r"^  (/[^:\n]+):\s*$", spec, flags=re.MULTILINE)
    exact = set(re.findall(r"""path\s*==\s*["']([^"']+)["']""", api))
    prefixes = set(re.findall(r"""path\.startswith\(["']([^"']+)["']\)""", api)) - {"/v1/"}
    assert documented, "OpenAPI paths were not parsed"
    assert len(documented) == len(set(documented)), "duplicate OpenAPI path template"
    missing = [
        route for route in documented
        if route not in exact and not any(route.startswith(prefix) for prefix in prefixes)
    ]
    assert not missing, f"OpenAPI paths without a runtime route match: {missing}"


def test_remote_start_guide_uses_current_schema_and_separate_runtime_identities():
    import re

    guide = read(DEPLOY / "REMOTE_START_GUIDE.md")
    readme = read(DEPLOY / "README.md")
    migration_dir = ROOT / "db" / "migrations"
    migrations = sorted(migration_dir.glob("*.sql"))
    numbers = [int(re.match(r"^(\d+)_", path.name).group(1)) for path in migrations]
    assert numbers == list(range(1, 36)), f"expected complete migrations 0001–0035, got {numbers}"
    assert "0001–0035" in guide
    assert "0001–0035" in readme
    assert "0031_inventory_risk_profiles_and_review_guards.sql" in guide
    assert "0035_inventory_scoped_risk_rules.sql" in guide
    assert "least_privilege_roles.sql" in guide
    assert "qr_sklad_api_login" in read(DEPLOY / "api.env.example")
    assert "qr_sklad_worker_login" in read(DEPLOY / "worker.env.example")
    assert "sslmode=verify-full" in guide
    assert "QR_SKLAD_BOOTSTRAP_CONFIRM=CREATE_FIRST_ADMIN" in guide
    assert "systemctl enable --now qr-sklad-api.service" in guide
    assert "systemctl enable --now qr-sklad-worker.service" in guide
    staging = read(DEPLOY / "STAGING_VERIFICATION_PLAN.md")
    assert "PYTHONPATH=QR_Sklad" in staging
    assert "Sklad_Proekt" not in staging
    assert "read-only deploy key" in guide
    assert "git ls-remote" in guide
    assert "Project-Systems.git" in guide
    assert "production-ready" in guide


def test_root_gitignore_excludes_local_secrets_and_generated_files():
    gitignore = read(ROOT.parent / ".gitignore")
    for pattern in (
        ".env",
        "*.env",
        "*.pem",
        "*.key",
        ".ssh/",
        ".venv/",
        "__pycache__/",
        ".pytest_cache/",
        "*.dump",
        "*.backup",
    ):
        assert pattern in gitignore, f"missing protective .gitignore pattern: {pattern}"
