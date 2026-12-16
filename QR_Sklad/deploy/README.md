# Deployment bundle — frontend + API + worker

**Актуальный путь staging-развёртывания:** [REMOTE_START_GUIDE.md](REMOTE_START_GUIDE.md). Для полного порядка проверки PostgreSQL roles используйте [STAGING_VERIFICATION_PLAN.md](STAGING_VERIFICATION_PLAN.md).

Nginx example `nginx-qr-sklad.conf.example` настроен на раздачу React/Vite PWA из `/var/www/qr-sklad/current` и проксирование `/v1/*`, `/health/live`, `/health/ready` к Gunicorn на `127.0.0.1:8080`. Для frontend сначала выполнить `npm install --no-audit --no-fund && npm run build` в `QR_Sklad/web` на Node.js 22.14.0, затем публиковать `dist/` как immutable release, именованный точным commit SHA. Порядок публикации и rollback описан в REMOTE_START_GUIDE.md.

В репозитории пока нет `package-lock.json`; поэтому npm dependencies не закреплены lockfile и `npm ci` пока неприменим. CI/build на текущей интеграционной ветке остаётся unverified до успешного runner execution. Не объявлять staging/production deployment готовым на основании наличия этих шаблонов.



Для первоначального подключения приватного GitHub repository к staging host добавлен `connect_repo_readonly.sh`. Он проверяет remote origin, clean worktree, ancestry exact reviewed SHA и detached HEAD. Скрипт не устанавливает пакеты, не запускает миграции и не стартует сервисы. Использовать только после настройки read-only deploy key и verified known_hosts; см. REMOTE_START_GUIDE.md.

---

> **Current status:** см. [../CURRENT_IMPLEMENTATION_STATUS.md](../CURRENT_IMPLEMENTATION_STATUS.md) для актуального baseline, CI evidence и открытых staging/production gates. Этот runbook описывает процедуру и не является подтверждением развёртывания.

---

## Актуальный статус подключения — 12.12.2026

- Репозиторий: `k-sharov-reg-gpt/Project-Systems`.
- Рабочая ветка: `qr-sklad/postgresql-design-v0.1`.
- Reviewed commit после разделения каталогов: `af5d0b33fb56cd6525ec3367e164e09bd9da064b`.
- CI run #1678: **5/5 jobs success**, PostgreSQL 16 — **385 passed in 12.34s**; документы/карты/build scripts и Python 3.11/3.12/3.13 успешны.
- [CI run #1678](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/48984105324).
- Складской код находится в `QR_Sklad/`; актуальные команды и пути должны использовать этот каталог.
- Начальный серверный этап ограничен read-only clone/fetch и сверкой полного SHA. Он не применяет миграции, не создаёт БД и не запускает API/worker.
- PR #2 остаётся Open + Draft. CI на disposable PostgreSQL не является подтверждением реального сервера.

Ниже расположены исторические записи и прежние CI evidence; они не заменяют актуальный baseline 0001–0035 и run #1678.

# QR-Склад — remote deployment

Start with [REMOTE_START_GUIDE.md](REMOTE_START_GUIDE.md) for the staging-first sequence to provision Linux, PostgreSQL 16, separate API/worker login roles, first administrator, systemd services and TLS reverse proxy. Then execute [STAGING_VERIFICATION_PLAN.md](STAGING_VERIFICATION_PLAN.md) and retain redacted evidence.

Current branch database baseline: migrations 0001–0035 (inclusive). Migration 0030 adds append-only user_role_events and backfills existing role assignments. Migrations 0031–0035 add versioned inventory risk profiles and session snapshots, append-only count history, revision-bound review decisions, inventory guards and leases, evidence enforcement, and scoped immutable risk rules. Migrations 0001–0035 are immutable; future schema changes must use additive migration 0036+. Apply migrations and the least-privilege grant template from the same reviewed commit SHA. Do not deploy from a floating branch head.

**Actual status:** оператор сообщил, что сервер подготовлен и ожидает подключения репозитория. Репозиторий не имеет независимого подтверждения состояния сервера, базы, TLS или DB grants. Прикладная БД QR-Склад, миграции, API и worker не считаются развёрнутыми/проверенными до отдельной контролируемой процедуры с redacted evidence. Не открывать PostgreSQL в публичный интернет и не передавать секреты в чат.

## Staging verification

Before any production consideration, follow [STAGING_VERIFICATION_PLAN.md](STAGING_VERIFICATION_PLAN.md). The document is a procedure only; it does not claim a staging environment or completed role verification.

## Дополнение: API-level и PostgreSQL coverage для location reconciliation — 09.12.2026

Добавлены HTTP/API regression tests для GET /v1/admin/reconciliation/locations: доступ без integration.reconcile.read запрещён (403); валидные location_id и limit передаются в report service; проверяются некорректный UUID и limit (0, >500, нечисловой); без фильтра передаётся scope всех корневых деревьев; ответ сохраняет has_more. PostgreSQL test дополнен проверкой no-location scope и усечения sample_limit/has_more. Это CI-тесты с тестовой БД и подменой auth/report service на HTTP boundary; они не являются staging или production verification.

Семантика остаётся read-only: текущий book balance и последнее posted inventory count для точного stock_balance; stale_count — изменение учётной книги после подсчёта, не доказательство физического расхождения; never_counted — физическое количество неизвестно. Не объединять lot, quality_status, section или transit/custody/production/quarantine/defect locations. Автоматических корректировок нет.

План staging-проверки ролей БД подготовлен в deploy/STAGING_VERIFICATION_PLAN.md, но не выполнен. CI на HEAD acf8589b54a469f10660e7ef7ee16bd50ef6e306: push run #782 completed/success, 5/5 jobs; PostgreSQL/runtime 76 passed in 3.42s; Python 3.11/3.12/3.13 и project artifacts успешны. https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/48289246933 Migrations 0001–0013 неизменны; новая миграция не требуется. Следующие эксплуатационные этапы — staging login-role verification, security/load review, rollback exercise, backup/WAL restore drill, monitoring/alerts и измерение RPO/RTO.

## Read-only reconciliation по дереву локаций

GET /v1/admin/reconciliation/locations (permission integration.reconcile.read) возвращает текущие учётные остатки и последнюю проведённую инвентаризацию для каждого balance в выбранной локации и её дочерних локациях. Без location_id включаются деревья от корневых локаций. limit: 1..500, default 200; has_more указывает на ограниченную выборку.

count_state: never_counted — нет проведённой инвентаризации; stale_count — balance изменялся после последнего проведённого подсчёта; current_at_last_count — после проведения не зафиксировано обновление balance. net_book_change_since_count — изменение учётной книги, НЕ физическое расхождение. Физическое количество неизвестно без актуального подсчёта. Отчёт read-only и не меняет остатки, резервы, события или инвентаризацию. Разные location types, включая transit/custody/production/quarantine/defect, не объединяются.

Новая миграция не требуется. Migrations 0001–0013 immutable; новые schema changes только 0014+. CI для реализации проверяется на точном итоговом SHA.

Актуальная техническая база проекта — 09.12.2026
Проверенный исходный HEAD до документационной синхронизации: e0d8f0ed7d4c387d3e7b9d02c65d399790d7d924. Рабочая ветка: `qr-sklad/postgresql-design-v0.1`; PR #2 открыт и остаётся Draft. Этот раздел имеет приоритет над более ранними историческими заметками ниже: старые CI-цифры и формулировки «ещё не реализовано» относятся к состоянию на дату соответствующей записи.

**Реализовано в ветке:** PostgreSQL migrations 0001–0013; идемпотентные Python domain commands для приёмки, резервов/release/fulfil, перемещений, custody/возвратов, мастерской и inventory snapshot/count/independent review/post; WSGI API под Gunicorn с opaque bearer sessions, scrypt, login throttling, revocation, server-side RBAC, admin user/role management, idempotency, request IDs, health/readiness, stock pagination, Prometheus metrics, permission-gated DLQ replay и read-only reconciliation; worker с overdue scheduler, provider-scoped inbox, HTTPS/HMAC notification outbox, bounded batches, leases, retry/backoff, graceful signals и --once. Внешняя доставка — at-least-once; exactly-once не обещается.

**Границы:** MoySklad HMAC — gateway-envelope contract, не native signature. Входящие события не меняют физические остатки; native mapping/sync требует vendor contract и credentials. Reconciliation сейчас только внутренние read-only consistency checks; multi-zone reconciliation не реализована. CI-created login roles не являются staging/production credentials. Migrations 0001–0013 immutable; новые DB changes — только 0014+. Не production-ready: staging privilege verification, production infra/secrets/TLS, security/load review, deployment/rollback exercise, backup/WAL restore drill, measured RPO/RTO, monitoring/alerts и согласованный vendor contract ещё необходимы. PDF/DOCX не пересобирались; концептуальные HTML не доказывают готовность UI.

**CI evidence до этой синхронизации:** push run #656 на исходном HEAD: completed/success, 5/5 jobs; PostgreSQL 16 применил migrations 0001–0013 и grants template с двумя временными login roles; PostgreSQL/runtime suite **66 passed in 3.26s**; Python 3.11/3.12/3.13 и docs/build jobs успешны: https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/48282006043. Для SHA не найден pull_request-event run. Новые documentation commits требуют отдельного CI; не переносить результат #656 на последующие SHA.

**Ограничения работы:** main не менять; PR #2 не merge/close; force-push не делать.
---

# QR-Склад deployment runbook (staging-first)

## Required infrastructure

- PostgreSQL 16 with TLS certificate verification enabled.
- Separate DB login roles for API and worker, members of qr_sklad_api and qr_sklad_worker.
- Linux service account qr-sklad; Gunicorn; Nginx/TLS reverse proxy.
- Secret manager or root-owned environment files (0600).
- Encrypted backup storage and immutable WAL archive for PITR.
- Monitoring scrape path restricted to the monitoring network.

## Database rollout

1. Take a verified custom-format backup.
2. Apply all migrations in numeric order 0001–0035 using the migration owner, only to a newly provisioned isolated target after backup and explicit approval. Use the exact reviewed commit SHA for both migrations and grants.
3. Run the DBA grant template in db/operations/least_privilege_roles.sql with
   api_login_role and worker_login_role psql variables.
4. Verify grants with SET ROLE in staging. The migration owner must remain
   separate from runtime login roles.
5. Execute full PostgreSQL CI tests against the same PostgreSQL major version.

Do not grant superuser, CREATEDB or CREATEROLE to application logins. Review
future migrations for default privileges and new table/function grants.

## First administrator

Create the first admin only through the one-time bootstrap command after migrations:
- set QR_SKLAD_DSN to a controlled bootstrap connection;
- set QR_SKLAD_BOOTSTRAP_CONFIRM=CREATE_FIRST_ADMIN;
- set QR_SKLAD_BOOTSTRAP_LOGIN, QR_SKLAD_BOOTSTRAP_DISPLAY_NAME and
  QR_SKLAD_BOOTSTRAP_PASSWORD (minimum 12 chars);
- run python -m qr_sklad_runtime.bootstrap_admin;
- immediately unset the password and confirmation variables.

The command refuses if an admin role already exists. Never commit bootstrap
environment files or use a shared/default password. Create a separate active
service user for QR_SKLAD_WORKER_ACTOR_ID; grant only the operational permissions
needed by the approved deployment model.

## API and worker

- Install QR_Sklad/requirements-runtime.txt into a dedicated virtualenv.
- Copy api.env.example and worker.env.example to /etc/qr-sklad; set permissions 0600.
- Configure the DB TLS connection with sslmode=verify-full.
- Install systemd unit files from this directory; enable only after smoke tests.
- Configure Nginx using nginx-qr-sklad.conf.example and real certificates.
- Keep /metrics protected by QR_SKLAD_METRICS_TOKEN and restrict it to monitoring
  network access at the reverse proxy/firewall.
- Worker outbox delivery remains disabled unless a real HTTPS webhook endpoint and
  dedicated HMAC secret are configured.

## Backups and PITR

Run scripts/backup_postgres.sh on a schedule. The script creates a custom-format
pg_dump, verifies its archive listing and writes a SHA-256 sidecar. The backup
directory is mode 0700; production storage must additionally be encrypted and
off-host with retention/immutability controls.

For PITR, configure continuous WAL archiving using the supplied PostgreSQL
example and a restricted archive agent. A base backup without the complete WAL
chain is not PITR. Test restore_drill.sh only against a disposable database whose
name ends in _restore or _drill and explicitly set
QR_SKLAD_RESTORE_CONFIRM=RESTORE_TO_ISOLATED_DATABASE.

## RPO/RTO and go-live

RPO/RTO are infrastructure/business-owner decisions and are not assumed here.
Record backup cadence, WAL archive lag, restore duration, data-loss window,
on-call ownership and rollback criteria from real drills. Do not mark production
ready until a staging restore drill, security review, load test and rollback
exercise have passed.


CI additionally provisions disposable, dedicated API/worker login roles, applies the grant template with both psql role variables, and verifies inherited privileges through `SET LOCAL ROLE`. Repeat the same privilege matrix in staging using the actual deployment login roles and a DBA-capable verification connection; CI roles are not production credentials and do not replace that staging check.


CI подтверждён на финальном HEAD eef6e9a5dc54bcd13fc7ef32429c46b4a46cd699: push run #710, 5/5 jobs success; PostgreSQL/runtime suite 68 passed in 2.76s. https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/48285758923


## Direct staging DB login-role verification

The CI `SET LOCAL ROLE` permission test is not a direct authentication test. After staging roles and grants are provisioned, inject separate API and worker DSNs from the secret manager (both with `sslmode=verify-full`) as `QR_SKLAD_STAGING_API_DSN` and `QR_SKLAD_STAGING_WORKER_DSN`, then run:

```sh
PYTHONPATH=QR_Sklad python -m qr_sklad_runtime.staging_verify
```

The verifier authenticates independently as each login role, checks PostgreSQL 16/TLS, role flags, exact group memberships, object ownership and the effective API/worker privilege matrix. It never prints DSNs. A missing environment exits 2 (not run); a failed check exits nonzero. This is one staging evidence gate, not a production-readiness declaration. Follow `STAGING_VERIFICATION_PLAN.md` for DBA review, negative tests, runtime smoke tests and reviewer sign-off.



### Protected GitHub Actions path

The manual workflow `.github/workflows/qr-sklad-staging-verification.yml` runs only when an operator explicitly starts it and confirms an isolated non-production staging target. A repository administrator must first configure environment `qr-sklad-staging`, required reviewers, branch restriction to `qr-sklad/postgresql-design-v0.1`, and the two environment secrets `QR_SKLAD_STAGING_API_DSN` / `QR_SKLAD_STAGING_WORKER_DSN`. Both DSNs must use `sslmode=verify-full` and point to the same staging PostgreSQL 16 endpoint. Missing secrets fail closed; values are never printed. This workflow runs the direct read-only verifier only; continue with negative tests, runtime smoke tests and reviewer sign-off in the staging plan.



## Test coverage planning

The legacy risk-based test catalogue in ../COMBINATORIAL_TEST_MATRIX.md records 120 objectives and the historical 64/56 split at its original HEAD. Those counts are stale and must not be used as the current remaining backlog. See the latest dated audit addendum before making coverage claims. Disposable CI PostgreSQL is not staging evidence.


## Current branch schema baseline — 11.12.2026

The historical note below is superseded: the current QR-Sklad branch schema baseline is migrations **0001–0035**, applied sequentially. This includes RBAC positions/groups and role-assignment history, projects/BOM, procurement and partial receipts, disputed-stock holds and disposition, and emergency-paper reconciliation. Migration 0030 adds append-only `qr_sklad.user_role_events` and backfills existing grants. The `least_privilege_roles.sql` template must be taken from the same reviewed branch revision. Migrations 0001–0030 are immutable; future schema changes must be additive (0036+). CI PostgreSQL role tests are disposable test evidence only: they do not prove direct staging authentication or actual deployed credentials. Staging remains unverified until the direct-login gate, negative tests, runtime smoke tests and independent reviewer sign-off in `STAGING_VERIFICATION_PLAN.md` are completed.


## Remote launch bundle regression — 11.12.2026

The remote launch bundle now has CI checks for API/worker systemd units, distinct API and worker environment examples, verified TLS DSNs, Nginx TLS/login throttling, backup/restore shell syntax, and the isolated restore guard. The restore drill now requires the checksum sidecar generated by backup_postgres.sh and verifies it before pg_restore. API liveness/readiness, metrics-token denial, missing DSN startup, and OpenAPI path-to-runtime matching (86 paths) are also covered by CI.

Latest evidence at the time of this note: CI #1444, exact test SHA 6cc3ce55de5efa31d2f0afdb9ffc7b8fa51486e8, 5/5 jobs success; PostgreSQL 16 290 passed. Later documentation commits require their own exact-SHA CI confirmation.

**This is not a remote deployment result.** No real server, staging PostgreSQL, DNS, TLS certificate, secret manager, systemd service startup, live API smoke test, backup or restore drill has been run. The operator must provision the isolated host and database, apply migrations 0001–0035 only after the isolated-target and backup gates, provision separate API/worker roles and credentials, then follow STAGING_VERIFICATION_PLAN.md and this runbook. Do not copy example secrets or connect to production during first launch.


## End-to-end API and worker launch checks — 11.12.2026

Use REMOTE_START_GUIDE.md for the remote host/database sequence. CI now validates the complete WSGI authentication lifecycle under the API runtime role (login, profile, logout, revoked-token rejection), worker graceful stop, and the OpenAPI contract against runtime handlers. It also checks all 86 documented path templates against runtime route declarations and validates the remote deployment artifacts.

Latest code evidence: CI #1469 on exact SHA 2feca614f7d7bf160d417bf6ee7d3f1f30089a68, 5/5 jobs; PostgreSQL 16 317 passed; deployment bundle 8 passed; no skipped tests reported.

This does not replace the actual remote steps in REMOTE_START_GUIDE.md. The remote host, PostgreSQL 16 staging DB, DNS/TLS, protected credentials, direct API/worker login verification and systemd startup still require operator provisioning and real execution.

## Local Ubuntu VM preparation checkpoint — 12.12.2026

The operator's Ubuntu Server 24.04.5 LTS VM has Git 2.43.0, curl 8.5.0, Python 3.12.3 and working `venv`. The system `python3-pip` package was installed from Ubuntu repositories; `python3 -m pip --version` returned pip 24.0 (Python 3.12). `python3-dev`, `python3.12-dev` and `build-essential` were also installed as package dependencies. Use a project-local virtual environment for runtime/test dependencies; do not install project packages into the system Python and do not use `sudo pip`.

This checkpoint is host-tooling preparation only. PostgreSQL 16.16 is online, but no QR-Sklad application database, runtime roles, migrations, API or worker have been deployed. Do not apply migrations until the exact reviewed commit, backup and isolated-target preflight in REMOTE_START_GUIDE.md have been verified. The local VM is not staging evidence.
