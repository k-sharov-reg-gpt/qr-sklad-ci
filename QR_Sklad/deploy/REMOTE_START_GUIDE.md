# QR-Склад — удалённый запуск сервера и PostgreSQL (staging-first)

**Назначение:** повторяемый порядок поднятия API и worker на отдельном Linux-сервере с PostgreSQL 16. Это инструкция для staging/пилота, а не подтверждение, что сервер уже создан или запущен.

## 0. Что должно быть предоставлено до запуска

- Отдельная Linux VM/сервер (рекомендуется Ubuntu LTS), доступ администратора через VPN/SSH.
- Отдельный PostgreSQL 16 endpoint в приватной сети. Порт 5432 не публиковать в интернет.
- DNS-имя и TLS-сертификат для HTTPS endpoint.
- Защищённый secret manager / protected GitHub environment для DSN, паролей и токенов.
- DBA/operator, который создаст БД и две разные login-роли API и worker.
- Назначенный владелец первого администратора QR-Склад.
- Согласованные владельцем процесса лимиты, retention, RPO/RTO и порядок дежурства.

Не отправлять пароли, DSN, bearer-токены, private keys или webhook secrets в чат, issue, commit или shell history. Не использовать один DB login для API и worker.

## 1. Сеть и ОС

- Разрешить SSH только через VPN/административную сеть.
- Разрешить входящий TCP 443 только из согласованных сетей.
- Разрешить TCP 5432 только от DB clients и DBA bastion; API/worker должны использовать TLS sslmode=verify-full.
- Не открывать backend Gunicorn 127.0.0.1:8080 наружу.
- Установить Python 3.12, venv/pip, Nginx, systemd и PostgreSQL client tools.
- Создать отдельного системного пользователя/группу qr-sklad; запретить интерактивный вход. Приложение не должно работать от root.

## 2. Получить точную ревизию

Разворачивать только reviewed commit SHA из рабочей ветки/PR, а не плавающий main или незафиксированный HEAD.

~~~sh
export GIT_SSH_COMMAND='ssh -i /etc/qr-sklad/github_deploy_key -o IdentitiesOnly=yes'
git ls-remote git@github.com:k-sharov-reg-gpt/Project-Systems.git refs/heads/integration/qr-sklad-operational-mvp-2026-12-13
git clone --no-checkout git@github.com:k-sharov-reg-gpt/Project-Systems.git /opt/qr-sklad
cd /opt/qr-sklad
git fetch origin integration/qr-sklad-operational-mvp-2026-12-13
git checkout --detach <REVIEWED_COMMIT_SHA>
~~~

Сохранить SHA в deployment evidence. Не выполнять merge, rebase или sync с main в рамках серверного запуска.

После первичного clone и detached checkout можно повторно проверить подключение скриптом `QR_Sklad/deploy/connect_repo_readonly.sh`:

~~~sh
cd /opt/qr-sklad
bash QR_Sklad/deploy/connect_repo_readonly.sh <REVIEWED_COMMIT_SHA> /opt/qr-sklad
~~~

Скрипт проверяет origin, clean working tree, принадлежность SHA истории текущей integration branch и точное совпадение HEAD. Он выполняет только git fetch/checkout; не устанавливает пакеты, не запускает миграции и не трогает службы. Выполнять от системного пользователя/оператора с правами на каталог, не от root без необходимости.


### Безопасная авторизация приватного репозитория

Предпочтительный вариант для одного сервера — отдельный read-only deploy key только для этого репозитория:
1. На сервере создать отдельный SSH-ключ для системного пользователя/оператора (закрытый ключ хранить вне каталога проекта, права 0600; не копировать его в GitHub).
2. Добавить только публичную часть в Settings → Deploy keys репозитория, оставить Allow write access выключенным.
3. Настроить known_hosts для github.com и проверить SSH host fingerprint по официально опубликованному GitHub fingerprint до первого соединения. Не отключать проверку host key.
4. Использовать ключ только для git fetch/clone; не помещать токен/ключ в URL, командную строку, .env приложения или логи.

Если политика организации не допускает deploy keys, альтернатива — GitHub App, установленное только на этот репозиторий с read-only Contents permission и короткоживущим installation token, получаемым на сервере через защищённый механизм. Не использовать персональный classic PAT и не сохранять долгоживущий токен в git remote.

Перед подключением проверить приватность репозитория, точное имя ветки и SHA. В этой инструкции нет действующего секрета или разрешения на серверную операцию.

### Граница первого подключения — только Git

Для первоначального подключения GitHub к серверу остановиться после успешного clone/fetch, сверки полного SHA и detached checkout этого точного commit (без запуска кода):

~~~sh
cd /opt/qr-sklad
git fetch --no-tags origin integration/qr-sklad-operational-mvp-2026-12-13
git cat-file -e <REVIEWED_COMMIT_SHA>^{commit}
git show -s --format='%H %s' <REVIEWED_COMMIT_SHA>
~~~

Сверить полный SHA с согласованным reviewed commit и сохранить его в журнале подключения. Detached checkout точного SHA только создаёт локальное рабочее дерево и не запускает приложение. Deploy key должен оставаться read-only. Не выполнять git pull, git reset, checkout плавающей ветки, миграции, установку зависимостей, создание БД, bootstrap admin или запуск systemd на этом первом этапе. Успешный fetch подтверждает только доступ сервера к GitHub.

Следующие разделы 3–9 — отдельный этап развёртывания приложения. Они не входят в первоначальное подключение GitHub и выполняются только после проверки backup, изолированной целевой БД и отдельного согласования.

## 3. Python runtime

~~~sh
python3.12 -m venv /opt/qr-sklad/.venv
/opt/qr-sklad/.venv/bin/pip install --upgrade pip
/opt/qr-sklad/.venv/bin/pip install --require-hashes -r /opt/qr-sklad/QR_Sklad/requirements-runtime.lock
~~~

Проверить импорт приложения:

~~~sh
cd /opt/qr-sklad/QR_Sklad
PYTHONPATH=. /opt/qr-sklad/.venv/bin/python -c 'from qr_sklad_runtime.api import create_app; from qr_sklad_runtime.worker import main; print("imports-ok")'
~~~

## 4. PostgreSQL 16: база, миграции и grants

DBA создаёт пустую отдельную staging database, migration owner, NOLOGIN group roles и два отдельных LOGIN пользователя. Runtime login roles не должны быть владельцами БД/схемы, superuser, CREATEDB, CREATEROLE, REPLICATION или BYPASSRLS.

Применять миграции только через versioned runner из того же reviewed SHA. Не запускать SQL-файлы вручную циклом: runner проверяет PostgreSQL 16, имя изолированной БД, непрерывность версий и SHA-256, сериализует параллельные запуски advisory lock и записывает ledger вместе с каждой миграцией в одной транзакции. SQL-файлы 0001–0035 остаются неизменённой историей; runner нормализует только внешние BEGIN/COMMIT в исполняемой копии. Поэтому миграция 0030 (у которой нет собственной транзакционной обёртки) также атомарна. При сбое текущая миграция и запись ledger откатываются; повторный запуск продолжает с первой незафиксированной версии. Если схема qr_sklad уже существует, но ledger отсутствует, runner откажется работать — требуется ручная DBA-реконструкция, не повторный запуск цепочки.

Подготовить защищённую переменную окружения `QR_SKLAD_MIGRATION_DSN` для отдельной migration-owner роли (не API/worker login) и явное подтверждение. DSN не передавать в аргументах процесса и не печатать:

~~~sh
export QR_SKLAD_MIGRATION_CONFIRM=APPLY_TO_ISOLATED_DATABASE
# QR_SKLAD_MIGRATION_DSN поступает из secret manager / защищённого окружения.
PYTHONPATH=/opt/qr-sklad/QR_Sklad \
  /opt/qr-sklad/.venv/bin/python -m qr_sklad_runtime.migrate
~~~

Runner допускает только БД с суффиксом `_test`, `_staging`, `_restore` или `_drill`; production database не пройдёт проверку. После успешного применения ledger должен содержать 0001–0035 и исходные имена/checksum каждого файла. Для CI migration DSN указывает на disposable `qr_sklad_test`.

Текущий baseline этой ветки: **0001–0035**. Runner применяет их последовательно, сохраняет checksum ledger и безопасно возобновляет незавершённую цепочку. Дополнения 0031–0035:
- **0031** (`0031_inventory_risk_profiles_and_review_guards.sql`) — versioned risk profiles, session policy snapshot, append-only count history, review decisions, inventory guards и cancel.
- **0032** — вычисление отклонений и проверка актуального approve по ревизии подсчёта.
- **0033** — evidence policy, 30-минутная lease и аудируемый takeover.
- **0034** — совместимость старого review API и запрет post после актуального reject.
- **0035** (`0035_inventory_scoped_risk_rules.sql`) — scoped immutable risk rules (global/product/location/product_location), severity/evidence policy и фиксация публикации версии при первой активации.

Migrations 0001–0035 являются опубликованной историей; не редактировать и не применять выборочно. Применять весь набор только к новой/изолированной целевой БД, если аудит подтвердил, что она пуста. Затем DBA проверяет и применяет grant template из той же ревизии:

~~~sh
psql "$QR_SKLAD_STAGING_DBA_DSN" -v ON_ERROR_STOP=1 \
  -v api_login_role="$QR_SKLAD_API_LOGIN_ROLE" \
  -v worker_login_role="$QR_SKLAD_WORKER_LOGIN_ROLE" \
  -f /opt/qr-sklad/QR_Sklad/db/operations/least_privilege_roles.sql
~~~

Запустить STAGING_VERIFICATION_PLAN.md: прямой вход отдельными API/worker credentials, role attributes, positive/negative grants и независимая проверка. CI SET ROLE не заменяет прямую аутентификацию staging login roles.

## 5. Первый администратор

Только после применения миграций и проверки DBA создаётся первый администратор отдельной защищённой bootstrap-сессией. Использовать QR_SKLAD_DSN с временным DBA/bootstrap DSN и переменные:

- QR_SKLAD_BOOTSTRAP_CONFIRM=CREATE_FIRST_ADMIN
- QR_SKLAD_BOOTSTRAP_LOGIN
- QR_SKLAD_BOOTSTRAP_DISPLAY_NAME
- QR_SKLAD_BOOTSTRAP_PASSWORD (не менее 12 символов)

Выполнить:

~~~sh
cd /opt/qr-sklad/QR_Sklad
PYTHONPATH=. /opt/qr-sklad/.venv/bin/python -m qr_sklad_runtime.bootstrap_admin
~~~

Передавать значения только через secret manager/protected operator environment, не через аргументы процесса или историю shell. Сразу удалить password и confirmation из окружения. Команда откажет, если admin уже существует.

## 6. Конфигурация API и worker

- На основе api.env.example создать /etc/qr-sklad/api.env.
- На основе worker.env.example создать /etc/qr-sklad/worker.env.
- Указать разные DSN: API login и worker login, оба с sslmode=verify-full.
- Установить владельца root и права 0600 на env files; каталог /etc/qr-sklad — 0700.
- QR_SKLAD_WORKER_ACTOR_ID должен ссылаться на отдельного активного service user с минимально необходимыми разрешениями.
- Установить сильные независимые metrics/webhook secrets. Не включать webhook delivery до наличия согласованного HTTPS endpoint и receiver contract.

## 7. systemd и Nginx

Проверить пути в qr-sklad-api.service и qr-sklad-worker.service, затем установить units в /etc/systemd/system/. Проверить Nginx config из nginx-qr-sklad.conf.example, заменив example hostname и certificate paths на реальные значения. После проверки конфигурации:

~~~sh
systemctl daemon-reload
nginx -t
systemctl enable --now qr-sklad-api.service
systemctl enable --now qr-sklad-worker.service
systemctl reload nginx
~~~

Не запускать units до прохождения DB login/grant verifier и проверки secret files.

## 8. Сборка и публикация web PWA (обязательный frontend этап)

Nginx раздаёт готовую PWA из `/var/www/qr-sklad/current`, а запросы `/v1/` и health endpoints проксирует на Gunicorn `127.0.0.1:8080`. Не направлять весь `/` на backend: API не раздаёт React bundle.

Выполнять только на staging после успешного build/typecheck на точном reviewed SHA и после получения изолированного clone. Текущий web workflow использует Node.js `22.14.0`. Сборка допускается только при наличии зафиксированного `package-lock.json` и выполняется через `npm ci`; если lockfile отсутствует или не совпадает с package.json, этап блокируется.

Сборка из точного checkout:

~~~sh
cd /opt/qr-sklad/QR_Sklad/web
node --version   # ожидается v22.14.0
npm --version
npm ci --no-audit --no-fund
npm run build
test -s dist/index.html
test -s dist/manifest.webmanifest
test -s dist/sw.js
~~~

Опубликовать артефакт под именем точного commit SHA, чтобы можно было выполнить rollback без пересборки:

~~~sh
RELEASE_SHA="$(git -C /opt/qr-sklad rev-parse HEAD)"
WEB_ROOT=/var/www/qr-sklad
install -d -o qr-sklad -g www-data -m 0750 "$WEB_ROOT/releases"
install -d -o qr-sklad -g www-data -m 0750 "$WEB_ROOT/releases/$RELEASE_SHA"
rsync -a --delete /opt/qr-sklad/QR_Sklad/web/dist/ "$WEB_ROOT/releases/$RELEASE_SHA/"
ln -s "$WEB_ROOT/releases/$RELEASE_SHA" "$WEB_ROOT/current.next"
mv -Tf "$WEB_ROOT/current.next" "$WEB_ROOT/current"
~~~

Проверить, что пользователь Nginx имеет read/traverse права на каталог release и файлы. Сохранить предыдущую цель symlink до переключения; rollback — атомарно переключить `current` на предыдущий release. Не удалять предыдущие releases до успешной staging acceptance.

Скопировать `deploy/nginx-qr-sklad.conf.example` в конфигурацию Nginx, заменить hostname и реальные пути сертификатов. Убедиться, что:
- `root` указывает на `/var/www/qr-sklad/current`;
- `/v1/*`, `/health/live`, `/health/ready` проксируются только на `127.0.0.1:8080`;
- Gunicorn не слушает публичный интерфейс;
- HTTPS сертификат соответствует hostname;
- камера PWA доступна только через secure context (HTTPS);
- `nginx -t` проходит до reload.

Frontend и API должны публиковаться на одном HTTPS origin: Vite web client обращается к относительным путям `/v1`; не вшивать staging/prod hostnames или секреты в bundle. Не устанавливать `QR_SKLAD_ALLOW_INSECURE_HTTP` на сервере.

## 9. Smoke test и подключение разработки

- GET https://<staging-host>/health/live — процесс API отвечает.
- GET https://<staging-host>/health/ready — API успешно подключается к PostgreSQL.
- Проверить TLS цепочку и hostname validation с отдельной машины.
- Выполнить login тестовым пользователем; проверить /v1/auth/me и фактические permissions.
- Выполнить безопасный read-only запрос и один контролируемый тестовый доменный цикл в изолированном наборе данных.
- Проверить логи API/worker на отсутствие секретов.
- Подключать фронтенд/мобильную разработку к HTTPS API base URL и OpenAPI contract. Не выдавать разработчикам DBA или worker credentials; физический доступ к PostgreSQL остаётся ограниченным.

## 10. Backup, recovery и критерии допуска

Настроить регулярный custom-format backup и off-host WAL archive; использовать scripts/backup_postgres.sh и только изолированную цель для scripts/restore_drill.sh. Зафиксировать длительность восстановления, фактический data-loss window, alert delivery, deploy/rollback и load/soak results.

**Можно начинать прикладную разработку на staging** после прохождения прямого DB-login/grant gate, API/worker smoke tests, TLS и базовой backup verification. **Нельзя объявлять production-ready** до независимого security review, rollback exercise, полного backup/WAL restore drill, нагрузочного профиля, мониторинга/дежурства и согласованных/измеренных RPO/RTO.

## Текущий фактический статус

По сообщению оператора от 12.12.2026 серверная среда подготовлена и готова к подключению GitHub. Состояние сервера, SSH-доступ, TLS, БД и фактические DB grants из репозитория независимо не проверялись. Прикладная база QR-Склад, применение миграций, runtime identities, API и worker не считаются подключёнными/проверенными до выполнения отдельного согласованного runbook и фиксации redacted evidence. Этот документ описывает процедуру, а не подтверждает успешное развёртывание.


## Актуализация baseline — 12.12.2026

Текущий reviewed branch baseline включает migrations **0001–0035**. Migration 0030 создаёт append-only `qr_sklad.user_role_events` и backfill-ит историю существующих назначений ролей; migrations 0031–0035 добавляют versioned risk policy, immutable count history, revision-bound decisions, guards/leases, evidence policy и scoped immutable rules. Migrations 0001–0035 immutable; любые будущие изменения — только новая additive migration 0036+. Все миграции и `db/operations/least_privilege_roles.sql` брать из одного exact reviewed commit SHA. CI evidence не является применением схемы к локальной ВМ или staging. Не продолжать без проверенной резервной копии и подтверждённого isolated target.

## Local VM tooling checkpoint — 12.12.2026

On the operator's Ubuntu Server 24.04.5 LTS VM, Git 2.43.0, curl 8.5.0, Python 3.12.3 and `venv` are available. Ubuntu package `python3-pip` is installed and verified as pip 24.0 for Python 3.12; Python development headers and `build-essential` are installed. Create an isolated project venv before installing the pinned runtime requirements. Keep the system Python environment untouched.

Operator reports the server is configured and ready for repository connection. This is not an independent verification of host access, database state, credentials or grants. The application database, schema migrations, runtime identities, API and worker remain unverified as deployed. Continue to follow the exact-SHA, backup and isolated-target preflight above; do not expose PostgreSQL to the LAN.


---

## CRITICAL ADDENDUM — production host compatibility (14.12.2026)

Перед использованием этого runbook на уже работающем сервере обязательно сверить его с фактическим active systemd unit.

Последний подтверждённый production service использует:
- unit name: qr-sklad-api.service;
- User=qradmin;
- WorkingDirectory=/home/qradmin/Project-Systems/Sklad_Proekt/backend;
- ExecStart: Uvicorn app.main:app на 127.0.0.1:8000.

Шаблон этого runbook QR_Sklad/deploy/qr-sklad-api.service использует то же имя unit, но другой runtime:
- User=qr-sklad;
- WorkingDirectory=/opt/qr-sklad/QR_Sklad;
- Gunicorn qr_sklad_runtime.api:create_app() на 127.0.0.1:8080.

Это разные приложения и разные entry points. Установка шаблона поверх существующего qr-sklad-api.service заменит активную production-конфигурацию. **Не копировать unit и не выполнять systemctl daemon-reload/enable/restart на текущем production host.**

Предпочтительный staging path — отдельная VM и отдельная PostgreSQL 16 database. Для staging на том же host потребовался бы отдельный проект systemd units с уникальными именами, отдельные OS users, env files, DB, storage, ports, Nginx server block и resource limits; такой вариант не утверждён.

Подтверждённый read-only Git checkout в /opt/qr-sklad на SHA 9ec57bdc4d0bd7d662e7c6f6900caab0cd310197 — это только исходники, не установка и не работа API/worker.

Последний известный production database snapshot qr_sklad не содержал пользовательских таблиц и alembic_version. Это не разрешение применять migrations 0001–0035. Сначала заново проверить состояние read-only и использовать отдельную staging DB.

Подробная матрица и все release blockers: [RELEASE_READINESS_2026-12-14.md](../RELEASE_READINESS_2026-12-14.md).


## Release bundle generation — fail-closed gate (14.12.2026)

A deterministic source bundle builder is available at QR_Sklad/scripts/build_release_bundle.py. It accepts only a clean checkout at the exact reviewed SHA and packages an explicit QR_Sklad runtime allow-list. It excludes repository-wide content, user exports, screenshots, archives and local secret files. It writes a tar.gz, manifest with per-file SHA-256, archive SHA-256 and checksum sidecar. The manifest always marks the output as staging_candidate and production_approval=false.

Before running, generate both resolver-produced lockfiles on controlled builders:
- QR_Sklad/requirements-runtime.lock with pinned transitive dependencies and SHA-256 hashes for the target Python/Linux architecture;
- QR_Sklad/web/package-lock.json (lockfileVersion 3+) using Node 22.14.0.

The builder intentionally exits with RELEASE BLOCKED while either lock is absent. Do not bypass it, fabricate lock content or create a deployment archive from an unlocked tree.

Run only from a clean reviewed checkout, with output outside the repository:

~~~sh
python QR_Sklad/scripts/build_release_bundle.py \
  --repo-root . \
  --expected-sha <FULL_REVIEWED_COMMIT_SHA> \
  --output-dir /var/tmp/qr-sklad-release
~~~

After generation, independently verify the archive checksum and manifest, attach SBOM and successful exact-SHA build/test evidence, then proceed to the isolated staging gates. This script only builds a source bundle; it does not install dependencies, run migrations, start services or deploy. A successful bundle build is not production approval.


## Reproducible dependency lock gate — 14.12.2026

The release builder and CI now require three genuine resolver outputs:
1. `QR_Sklad/requirements-runtime.lock` — Python runtime transitive pins + SHA-256 hashes.
2. `QR_Sklad/requirements-test.lock` — Python test toolchain transitive pins + SHA-256 hashes.
3. `QR_Sklad/web/package-lock.json` — npm lockfileVersion 3+.

Backend CI installs the test lock with `pip install --require-hashes`; staging role verification installs the runtime lock the same way; web CI uses `npm ci`. The lock files are currently absent, so these gates are deliberately not green. Generate them on controlled Python 3.12 / Node 22.14.0 builders from the committed manifests, review and commit resolver output, then run CI. Never fabricate lock hashes.


## Migration ledger and staging gate — 14.12.2026

- Use `QR_SKLAD_MIGRATION_DSN` from a protected secret source; it must be a dedicated migration-owner credential with TLS verification (`sslmode=verify-full`). Never reuse the API/worker login DSNs for DDL.
- Set `QR_SKLAD_MIGRATION_CONFIRM=APPLY_TO_ISOLATED_DATABASE` only for an explicitly approved isolated database.
- The runner creates a private `qr_sklad_meta.schema_migrations` ledger. Each row stores version, filename, SHA-256 and applied timestamp. Runtime API/worker roles receive no access to this metadata schema.
- Each migration and its ledger row are committed atomically. The runner serializes concurrent invocations, refuses version gaps/checksum drift and refuses an existing `qr_sklad` schema without a ledger.
- The runner only accepts PostgreSQL 16 and database names ending in `_test`, `_staging`, `_restore` or `_drill`. It intentionally cannot be used for production cutover. A separate production migration procedure and approval are required after staging acceptance.
- Protected GitHub environment `qr-sklad-staging` must define `QR_SKLAD_STAGING_MIGRATION_DSN` in addition to separate API and worker DSNs. The manual staging workflow validates `sslmode=verify-full`, applies the exact checked-out migration set, then runs direct API/worker login verification.
- The PostgreSQL CI job runs the migration runner twice: the first pass applies the 35 baseline migrations; the second must report all 35 already applied and no new changes.
