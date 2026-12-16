#!/usr/bin/env bash
# Generate resolver-backed dependency locks and validate this exact checkout
# in disposable containers. Does not install packages on the host or touch host PostgreSQL.
set -Eeuo pipefail

EXPECTED_BRANCH="main"
ROOT="$(git rev-parse --show-toplevel 2>/dev/null)" || {
  echo "Run this script from a Git checkout." >&2
  exit 2
}
cd "$ROOT"

origin="$(git remote get-url origin)"
case "$origin" in
  *github.com:k-sharov-reg-gpt/qr-sklad-ci.git|*github.com/k-sharov-reg-gpt/qr-sklad-ci)
    ;;
  *)
    echo "Refusing unexpected Git origin." >&2
    exit 2
    ;;
esac

git show-ref --verify --quiet "refs/remotes/origin/$EXPECTED_BRANCH" || {
  echo "Fetch origin/$EXPECTED_BRANCH before validation." >&2
  exit 2
}
expected_sha="$(git rev-parse "refs/remotes/origin/$EXPECTED_BRANCH")"
actual_sha="$(git rev-parse HEAD)"
if [[ "$actual_sha" != "$expected_sha" ]]; then
  echo "Checkout SHA does not equal the current public CI mirror main head." >&2
  echo "Expected: $expected_sha" >&2
  echo "Actual:   $actual_sha" >&2
  exit 2
fi
if [[ -n "$(git status --porcelain=v1 --untracked-files=all)" ]]; then
  echo "Refusing dirty checkout; commit or remove local changes first." >&2
  exit 2
fi
if [[ -e "$ROOT/QR_Sklad/web/node_modules" || -e "$ROOT/QR_Sklad/web/dist" ]]; then
  echo "Refusing to overwrite pre-existing web/node_modules or web/dist; move them aside first." >&2
  exit 2
fi

if command -v docker >/dev/null 2>&1; then
  ENGINE=docker
elif command -v podman >/dev/null 2>&1; then
  ENGINE=podman
else
  echo "Docker or Podman is required. No host packages will be installed." >&2
  exit 2
fi
"$ENGINE" info >/dev/null

HOST_UID="$(id -u)"
HOST_GID="$(id -g)"
PYTHON_IMAGE="python:3.12.3-slim-bookworm"
NODE_IMAGE="node:22.14.0-bookworm-slim"
NET="qr-sklad-validation-$$"
PG="qr-sklad-validation-pg16-$$"

cleanup() {
  "$ENGINE" rm -f "$PG" >/dev/null 2>&1 || true
  "$ENGINE" network rm "$NET" >/dev/null 2>&1 || true
  rm -rf "$ROOT/QR_Sklad/web/node_modules" "$ROOT/QR_Sklad/web/dist"
  for f in "$ROOT/QR_Sklad/requirements-runtime.lock" "$ROOT/QR_Sklad/requirements-test.lock" "$ROOT/QR_Sklad/web/package-lock.json"; do
    if [[ -f "$f" ]]; then chown "$HOST_UID:$HOST_GID" "$f" 2>/dev/null || true; fi
  done
}
trap cleanup EXIT

echo "===== 1. GENERATE PYTHON HASH LOCKS (isolated Python 3.12 container) ====="
"$ENGINE" run --rm --user "$HOST_UID:$HOST_GID" -e HOME=/tmp -e PIP_CACHE_DIR=/tmp/pip-cache \
  -v "$ROOT:/workspace" -w /workspace/QR_Sklad "$PYTHON_IMAGE" \
  bash -Eeuc '
    python -m venv /tmp/piptools
    /tmp/piptools/bin/pip install --disable-pip-version-check --no-cache-dir "pip-tools==7.5.1"
    /tmp/piptools/bin/pip-compile --resolver=backtracking --generate-hashes --output-file=requirements-runtime.lock requirements-runtime.txt
    /tmp/piptools/bin/pip-compile --resolver=backtracking --generate-hashes --output-file=requirements-test.lock requirements-test.txt
  '

echo "===== 2. GENERATE AND VERIFY NPM LOCK + PRODUCTION BUILD (Node 22.14.0 container) ====="
"$ENGINE" run --rm --user "$HOST_UID:$HOST_GID" -e HOME=/tmp -e npm_config_cache=/tmp/npm-cache \
  -v "$ROOT:/workspace" -w /workspace/QR_Sklad/web "$NODE_IMAGE" \
  bash -Eeuc '
    npm install --package-lock-only --ignore-scripts --no-audit --no-fund
    npm ci --no-audit --no-fund
    npm run build
    node -e "const p=require(\"./package-lock.json\"); if(p.lockfileVersion < 3) process.exit(2)"
  '

echo "===== 3. VERIFY PYTHON LOCKS WITH HASH ENFORCEMENT ====="
"$ENGINE" run --rm --user "$HOST_UID:$HOST_GID" -e HOME=/tmp -e PIP_CACHE_DIR=/tmp/pip-cache \
  -v "$ROOT:/workspace" -w /workspace/QR_Sklad "$PYTHON_IMAGE" \
  bash -Eeuc 'python -m venv /tmp/verify && /tmp/verify/bin/pip install --disable-pip-version-check --require-hashes -r requirements-runtime.lock && /tmp/verify/bin/pip check'
"$ENGINE" run --rm --user "$HOST_UID:$HOST_GID" -e HOME=/tmp -e PIP_CACHE_DIR=/tmp/pip-cache \
  -v "$ROOT:/workspace" -w /workspace/QR_Sklad "$PYTHON_IMAGE" \
  bash -Eeuc 'python -m venv /tmp/verify && /tmp/verify/bin/pip install --disable-pip-version-check --require-hashes -r requirements-test.lock && /tmp/verify/bin/pip check'

echo "===== 4. START DISPOSABLE POSTGRESQL 16 (container-only, no host port) ====="
"$ENGINE" network create "$NET" >/dev/null
"$ENGINE" run -d --rm --name "$PG" --network "$NET" --network-alias postgres \
  -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=qr_sklad_test \
  postgres:16 >/dev/null

ready=0
for _ in $(seq 1 60); do
  if "$ENGINE" exec "$PG" pg_isready -U postgres -d qr_sklad_test >/dev/null 2>&1; then
    ready=1
    break
  fi
  sleep 1
done
if [[ "$ready" != 1 ]]; then
  echo "Disposable PostgreSQL 16 did not become ready." >&2
  exit 1
fi

echo "===== 5. APPLY MIGRATIONS TWICE USING THE LEDGER RUNNER ====="
"$ENGINE" run --rm --user "$HOST_UID:$HOST_GID" --network "$NET" -e HOME=/tmp -e PIP_CACHE_DIR=/tmp/pip-cache \
  -v "$ROOT:/workspace" -w /workspace/QR_Sklad \
  -e QR_SKLAD_MIGRATION_DSN=postgresql://postgres:postgres@postgres:5432/qr_sklad_test \
  -e QR_SKLAD_MIGRATION_CONFIRM=APPLY_TO_ISOLATED_DATABASE \
  "$PYTHON_IMAGE" bash -Eeuc '
    python -m venv /tmp/test-venv
    /tmp/test-venv/bin/pip install --disable-pip-version-check --require-hashes -r requirements-test.lock
    PATH=/tmp/test-venv/bin:$PATH PYTHONPATH=. python -m qr_sklad_runtime.migrate
    PATH=/tmp/test-venv/bin:$PATH PYTHONPATH=. python -m qr_sklad_runtime.migrate
  '

echo "===== 6. PROVISION DISPOSABLE CI LOGIN ROLES AND GRANTS ====="
"$ENGINE" exec "$PG" psql -U postgres -d qr_sklad_test -v ON_ERROR_STOP=1 -c \
  "CREATE ROLE qr_sklad_api_login_ci LOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION; CREATE ROLE qr_sklad_worker_login_ci LOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;"
"$ENGINE" exec -i "$PG" psql -U postgres -d qr_sklad_test -v ON_ERROR_STOP=1 \
  -v api_login_role=qr_sklad_api_login_ci -v worker_login_role=qr_sklad_worker_login_ci -f - \
  < "$ROOT/QR_Sklad/db/operations/least_privilege_roles.sql"

echo "===== 7. RUN FULL PYTHON + POSTGRESQL TEST SUITE ====="
"$ENGINE" run --rm --user "$HOST_UID:$HOST_GID" --network "$NET" -e HOME=/tmp -e PIP_CACHE_DIR=/tmp/pip-cache \
  -v "$ROOT:/workspace" -w /workspace/QR_Sklad \
  -e QR_SKLAD_TEST_DSN=postgresql://postgres:postgres@postgres:5432/qr_sklad_test \
  -e QR_SKLAD_API_LOGIN_ROLE=qr_sklad_api_login_ci \
  -e QR_SKLAD_WORKER_LOGIN_ROLE=qr_sklad_worker_login_ci \
  "$PYTHON_IMAGE" bash -Eeuc '
    python -m venv /tmp/test-venv
    /tmp/test-venv/bin/pip install --disable-pip-version-check --require-hashes -r requirements-test.lock
    PATH=/tmp/test-venv/bin:$PATH PYTHONPATH=. python -m pytest -q -ra tests
    PATH=/tmp/test-venv/bin:$PATH PYTHONPATH=. python -m compileall -q qr_sklad_runtime qr_sklad_integrations
  '

echo "===== 8. FINAL LOCK INVENTORY ====="
python3 - <<'PY'
import json
from pathlib import Path

root = Path("QR_Sklad")
for name in ("requirements-runtime.lock", "requirements-test.lock"):
    path = root / name
    text = path.read_text(encoding="utf-8")
    assert "--hash=sha256:" in text, f"{name} has no SHA-256 hashes"
    print(f"{name}: {path.stat().st_size} bytes; hash-locked")
lock = json.loads((root / "web/package-lock.json").read_text(encoding="utf-8"))
assert lock["lockfileVersion"] >= 3
print(f"web/package-lock.json: lockfileVersion={lock['lockfileVersion']}")
PY

echo "===== VALIDATION COMPLETE ====="
echo "Validated public mirror exact SHA: $actual_sha"
echo "The three lockfiles are generated in this checkout; they are not committed or pushed."
echo "Review: git status --short"
