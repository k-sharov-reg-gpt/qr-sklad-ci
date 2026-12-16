# QR-Склад — план проверки staging PostgreSQL и runtime roles

Статус: **план, не выполненная проверка**. Этот документ описывает повторяемую процедуру. Он не утверждает, что staging окружение уже существует, настроено или проверено. Заполнять результаты только после реального запуска и сохранения evidence.

## Цель и границы

Подтвердить, что отдельные API и worker login roles в staging:
- являются LOGIN, INHERIT, не владельцами схемы/таблиц;
- не являются SUPERUSER, CREATEDB, CREATEROLE, REPLICATION и не имеют BYPASSRLS;
- получают только grants через qr_sklad_api / qr_sklad_worker;
- могут выполнять только операции, необходимые соответствующему runtime;
- не могут выполнять запрещённые записи напрямую.

Проверка не заменяет security review, нагрузочные испытания, rollback exercise или backup/WAL restore drill.

## Предварительные условия

1. Отдельная изолированная staging PostgreSQL 16 база, не production.
2. Миграции 0001–0035 применены последовательно утверждённым migration owner из одной и той же reviewed branch revision. Не применять миграции из feature branch без review; для текущей ветки это baseline, а не утверждение, что staging уже обновлён.
3. DBA provisioned two distinct login roles with unique credentials through the organization's secret manager. Не помещать пароли в shell history, CI logs, Git или этот документ.
4. Login roles не должны быть владельцами базы, схемы, таблиц или функций. Для членства в runtime groups требуется INHERIT; runtime group roles — NOLOGIN.
5. Применить `db/operations/least_privilege_roles.sql` только от DBA role. Перед применением проверить SQL и фактические имена ролей.

## Применение grants

Использовать защищённую DBA-сессию и psql variables, передавая имена ролей, не пароли:

```sh
psql "$QR_SKLAD_STAGING_DBA_DSN" -v ON_ERROR_STOP=1 \
  -v api_login_role="$QR_SKLAD_API_LOGIN_ROLE" \
  -v worker_login_role="$QR_SKLAD_WORKER_LOGIN_ROLE" \
  -f QR_Sklad/db/operations/least_privilege_roles.sql
```

DSN и role names должны поступать из защищённого окружения. Не печатать их в отчёте; сохранять только redacted evidence.


## Direct-login verification gate (mandatory)

The PostgreSQL CI test uses a verifier connection and `SET LOCAL ROLE` to exercise grants. It is useful for deterministic CI coverage, but it does **not** prove that the actual API and worker login credentials authenticate, that their pg_hba/TLS path works, or that the deployed processes use separate credentials.

For staging, run the direct-login verifier after the DBA grant template has been applied and the role attributes/memberships have been reviewed:

1. Provision two distinct login roles and store their DSNs in the approved secret manager. Each DSN must explicitly use `sslmode=verify-full`; do not place DSNs in shell history, terminal transcripts, CI output, Git or this document.
2. Inject the secrets into the protected operator environment as `QR_SKLAD_STAGING_API_DSN` and `QR_SKLAD_STAGING_WORKER_DSN`. Do not echo the variables or enable shell tracing.
3. From the repository root, with `QR_Sklad` on `PYTHONPATH`, run:

   ```sh
   PYTHONPATH=QR_Sklad python -m qr_sklad_runtime.staging_verify
   ```

4. The verifier connects independently using both actual login DSNs and checks: PostgreSQL 16; active TLS plus explicit `sslmode=verify-full`; direct login identity (`current_user = session_user`); LOGIN/INHERIT and no elevated role attributes; exact single runtime-group membership; no ownership of database/schema/tables/functions; and the approved effective privilege matrix.
5. The verifier prints only a sanitized result. A missing DSN exits with status 2 (not run); any failed check exits nonzero. A green result is evidence only for this database-role gate and must be retained with timestamp, environment identifier and reviewer sign-off.

The verifier does not replace the negative statement tests and runtime smoke tests below. Run those using the same separately authenticated API/worker credentials, with all attempted writes isolated in explicit transactions and rolled back. Do not use a superuser for direct-login evidence.


### Protected GitHub Actions execution (optional operator path)

A separate manual workflow is available at `.github/workflows/qr-sklad-staging-verification.yml`. It is deliberately not triggered by push or pull request.

Before using it, a repository/environment administrator must:
- create GitHub Actions environment `qr-sklad-staging`;
- enable required reviewer approval and restrict allowed deployment branches to the reviewed candidate branch `integration/qr-sklad-operational-mvp-2026-12-13` (update this allowlist deliberately when the reviewed candidate branch changes);
- configure environment secrets `QR_SKLAD_STAGING_MIGRATION_DSN`, `QR_SKLAD_STAGING_API_DSN` and `QR_SKLAD_STAGING_WORKER_DSN`; all three must explicitly use `sslmode=verify-full`, with separate migration-owner, API and worker credentials;
- ensure both DSNs point to the same isolated, non-production PostgreSQL 16 staging endpoint.

An operator then opens Actions → “QR-Sklad staging DB role verification” → Run workflow, selects the feature branch, and checks `confirm_isolated_staging` only after verifying the target is not production. The job uses the protected environment and does not print DSN values. It first validates all three protected DSNs require `sslmode=verify-full`, then applies the exact checked-out migration set with the dedicated migration-owner DSN, and finally runs the direct API/worker login-role verifier. The verifier itself performs read-only checks. This workflow does not perform negative write tests, API/worker runtime smoke tests, rollback exercises, reviewer sign-off, or other release gates. Running it is a schema-changing staging operation and requires approved, isolated staging secrets and explicit confirmation; it must never target production.

Do not create placeholder secrets or put credentials in workflow inputs, repository files, PR comments or chat. If the environment and secrets are not configured, the staging gate remains blocked.

## Проверка атрибутов и членства

От DBA session выполнить read-only audit query:

```sql
SELECT r.rolname, r.rolcanlogin, r.rolinherit, r.rolsuper,
       r.rolcreatedb, r.rolcreaterole, r.rolreplication, r.rolbypassrls
FROM pg_roles r
WHERE r.rolname IN (:'api_login_role', :'worker_login_role',
                    'qr_sklad_api', 'qr_sklad_worker')
ORDER BY r.rolname;

SELECT member_role.rolname AS login_role,
       granted_role.rolname AS runtime_group
FROM pg_auth_members m
JOIN pg_roles member_role ON member_role.oid=m.member
JOIN pg_roles granted_role ON granted_role.oid=m.roleid
WHERE granted_role.rolname IN ('qr_sklad_api','qr_sklad_worker')
ORDER BY 1,2;
```

Проверить, что:
- обе login roles — LOGIN + INHERIT;
- обе — без elevated attributes;
- API login состоит только в qr_sklad_api, worker login — только в qr_sklad_worker;
- runtime groups — NOLOGIN и не имеют неожиданных members;
- ни один runtime login не является owner объектов.

Если вывод содержит лишние memberships или elevated attributes — остановить rollout и исправить через DBA change control.

## Effective privilege matrix

Подключаться к staging отдельно каждым login role (не DBA, не superuser). Запустить проверку в транзакции:

```sql
SELECT current_user, session_user,
       has_schema_privilege(current_user, 'qr_sklad', 'USAGE') AS schema_usage,
       has_schema_privilege(current_user, 'qr_sklad', 'CREATE') AS schema_create,
       has_table_privilege(current_user, 'qr_sklad.stock_balances', 'SELECT') AS stock_select,
       has_table_privilege(current_user, 'qr_sklad.stock_balances', 'UPDATE') AS stock_update,
       has_table_privilege(current_user, 'qr_sklad.stock_events', 'INSERT') AS event_insert,
       has_table_privilege(current_user, 'qr_sklad.stock_events', 'UPDATE') AS event_update,
       has_function_privilege(current_user,
         'qr_sklad.try_reserve_stock(uuid,numeric)', 'EXECUTE') AS reserve_exec,
       has_function_privilege(current_user,
         'qr_sklad.claim_inbox(uuid,integer,interval,text)', 'EXECUTE') AS inbox_claim_exec;
```

Expected high-level result:
- API: schema USAGE; operational reads/writes granted by template; stock_events INSERT yes, UPDATE no; schema CREATE no; worker claim functions no; API domain entry points only.
- Worker: schema USAGE; only scheduler/inbox/outbox reads and writes granted by template; stock_balances SELECT/UPDATE no; stock_events INSERT yes, UPDATE no; reserve function no; worker claim/finish functions yes; schema CREATE no.

Use the automated permission matrix in `tests/postgres/test_auth_worker.py` as the canonical detailed expected matrix. Run it with actual staging login roles supplied through `QR_SKLAD_API_LOGIN_ROLE` and `QR_SKLAD_WORKER_LOGIN_ROLE`, plus a separately protected test DSN. The test harness must connect as a role allowed to `SET ROLE` to the staging login roles; do not use a superuser for the effective-privilege assertions if it would mask membership errors. Review every assertion before executing against staging.

## Negative tests

Run controlled, rolled-back statements using each login role and verify denied operations:
- API and worker cannot CREATE objects in schema qr_sklad.
- Neither role can UPDATE/DELETE append-only stock_events or audit_log.
- Worker cannot SELECT/UPDATE/INSERT stock_balances directly and cannot execute API-only reserve/transfer/inventory functions.
- API cannot execute worker-only claim/finish functions.
- Neither role can alter schema, create roles, create databases, bypass RLS, or become owner.
- A failed permission test is a blocker; do not weaken the test or add broad grants to make it pass.

All attempted writes must be inside explicit transactions followed by ROLLBACK. Do not test destructive statements against shared staging data.

## Runtime smoke tests

1. Configure API and worker with separate staging login credentials from secret manager.
2. Verify API readiness and a read-only authenticated request using a dedicated least-privileged test user.
3. Verify one controlled domain command in a disposable staging dataset and inspect its audit/event trail.
4. Run worker one-shot mode against an isolated test queue/provider and verify bounded claim/ack/retry behavior.
5. Confirm API process cannot use worker DSN and worker cannot use API DSN.
6. Confirm credentials are not logged and are not readable by unrelated OS users.

Do not send real customer notifications or mutate real stock during this exercise.

## Evidence to retain

Record:
- staging environment identifier (non-secret), PostgreSQL exact version, schema migration state;
- timestamp and operator/reviewer;
- redacted role attributes and membership output;
- effective privilege matrix for both login roles;
- positive and negative test results;
- runtime smoke test IDs and audit references;
- relevant sanitized application/DB logs;
- unresolved findings, owner and remediation target.

Never record DSNs, passwords, tokens, private keys, webhook secrets, customer data or unredacted payloads.

## Acceptance criteria

Staging role verification is complete only when all positive and negative checks pass, outputs are reviewed, and a second reviewer signs off. CI's disposable login-role test is useful automated coverage but is not a substitute for this real staging run.

Separate release gates still remain: security review, load/soak tests, deploy/rollback exercise, isolated backup/WAL restore drill, alert delivery validation and measured RPO/RTO. Until those are completed with evidence, QR-Склад is not production-ready.


## Addendum — migration 0017 (11.12.2026)

The additive access model introduces job positions, functional groups, their permission maps, historical user assignments and individual grant/deny overrides. The API runtime now reads these tables to calculate effective permissions. Before provisioning staging, apply migrations 0001–0017 and use the updated `db/operations/least_privilege_roles.sql` grant template from the same branch revision. The direct-login verifier includes the new API-only table privileges and expects the worker role to have none of them. This document remains a procedure, not evidence that staging was provisioned or verified.


## Addendum — migrations 0017–0018 (11.12.2026)

Apply migrations 0001–0018 sequentially. Use the `least_privilege_roles.sql` template from the same branch revision. Migration 0017 adds position/group/user access tables and policy functions; migration 0018 adds project plans and BOM version workflows. The direct-login verifier now asserts that the API role has the necessary SELECT/INSERT/UPDATE/function EXECUTE privileges for these project/BOM tables/functions and that the worker role has none. This verifier is still a preflight/procedure, not evidence that staging has been provisioned or tested. After any further migration/grant changes, rerun the verifier in the isolated staging environment.


## Addendum — migration 0019

Apply migrations 0001–0019 sequentially. Migration 0019 adds supplier master, purchase requests and lines, approved purchase orders, partial receipt headers/lines, and supplier discrepancy claims. Apply the current `least_privilege_roles.sql` only after migration 0019. The API role receives the listed procurement tables/functions; the worker role receives none. The verifier now checks the procurement table and function privilege boundary. CI tests exercise that boundary, but do not constitute staging verification.

Accepted receipt quantity is linked to a stock event created by the existing stock receipt operation inside the same idempotent API transaction. Quantity received from the supplier is tracked separately. Any difference requires a reason and opens a supplier claim. No pricing, currency, tax, payment, or vendor contract semantics are introduced.


## Addendum — migrations 0020–0021

Apply migrations 0001–0021 sequentially. Migration 0020 adds partial stock holds; reserve availability is checked against active/rejected holds, and DB triggers prevent balance updates from violating reserved + held quantity. API role receives SELECT and function execution only; worker receives neither.

Migration 0021 adds identity-numbered emergency paper forms and late-entry records. A form can be issued, voided or consumed once. Late-entry registration must link to a real stock event and matching stock movement line(s), including source/destination location where supplied. The paper record preserves the actual operation time and separate registration time, participants, project, item, quantity, basis, recipient confirmation and source paper reference. It does not create another physical stock movement. API/worker privilege checks and verifier cover the new tables/functions.

This is still a CI-tested design, not a real staging verification. Apply the migration and current least-privilege template in the isolated staging database, then run the protected environment verifier only after provisioning and reviewer approval.


## Addendum — current branch baseline through migration 0028 (11.12.2026)

The current QR-Sklad branch schema baseline is migrations **0001–0028**, applied sequentially. This includes the RBAC position/functional-group access model, projects and BOM, suppliers/procurement/partial receipts, disputed-stock holds and rejected-hold disposition, and emergency-paper reconciliation. Use `db/operations/least_privilege_roles.sql` from the exact same reviewed branch revision after all migrations; its API grants include the required procurement, RBAC, stock-hold and disposition entry points. The grant template is DBA-operated and must be reviewed against the effective runtime routes and functions before use. Migrations 0001–0028 remain immutable; new schema work is additive 0029+.

No staging database, direct login roles, GitHub environment approval or staging DSNs are confirmed by repository CI. Do not infer their existence from the examples or green CI. Until an authorized operator provisions the isolated PostgreSQL 16 staging endpoint, stores separate API/worker DSNs in the protected secret manager/environment, and completes the direct-login verifier, negative statements, runtime smoke tests and second-reviewer sign-off, the staging gate remains **blocked / not run**. No secrets should be sent in chat or committed.


## Addendum — migration 0029 (11.12.2026)

Apply migrations 0001–0029 sequentially. Migration 0029 replaces the existing `qr_sklad.return_custody_line(uuid,uuid,numeric,text,uuid)` implementation to enforce the active product's `quantity_precision` inside PostgreSQL as well as in the Python command wrapper. It does not add tables, roles, or new function signatures; the existing API EXECUTE grant remains the applicable entry point. Use the `least_privilege_roles.sql` template from the same reviewed branch revision. This migration and its CI tests are not evidence of a provisioned or verified staging environment.


## Current schema baseline addendum — 12.12.2026

Historical note superseded: the current reviewed QR-Sklad branch baseline is migrations **0001–0035**. Migration 0030 creates append-only `qr_sklad.user_role_events` and backfills existing role grants. Migrations 0001–0035 are immutable; future schema changes must be additive migration 0036+. Apply the migration set and `db/operations/least_privilege_roles.sql` from the same exact reviewed branch SHA. This addendum updates the operational precondition only; it is not evidence that a staging database has been provisioned or migrated.


## Актуализация после migrations 0031–0035 и структурного разделения — 12.12.2026

Текущий baseline — migrations 0001–0035; следующая новая миграция — 0036+. Код складского проекта расположен в `QR_Sklad/`. Все команды из этого плана выполняются из корня репозитория; для verifier используется `PYTHONPATH=QR_Sklad`. CI run #1678 на exact code commit `af5d0b33fb56cd6525ec3367e164e09bd9da064b` прошёл 5/5 jobs, PostgreSQL 16 — 385 passed. Это не staging evidence и не подтверждение реальных grants.
