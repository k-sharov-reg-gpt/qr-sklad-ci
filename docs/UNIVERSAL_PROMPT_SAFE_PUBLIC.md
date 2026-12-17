# РЕЗУЛЬТАТ ПЕРВОГО READ-ONLY ОБСЛЕДОВАНИЯ — 16.12.2026

Получен вывод пользователя с действующей Ubuntu production VM. Зафиксированы только читаемые факты; часть терминального вывода повреждена/перемешана при вставке, поэтому неполные значения не трактовать как подтверждённые.

Подтверждено:
- Ubuntu 24.04.5 LTS, kernel строка частично видна как 6.8.0-155-generic.
- RAM: 3.8 GiB всего, 458 MiB used, 3.3 GiB free, 3.4 GiB available; swap 3.8 GiB, использовано 0.
- /: ext4, 48 GiB total, 8.3 GiB used, 38 GiB available (19% used).
- lsblk: диск /dev/sda 100G; /boot 2G; /dev/sda3 98G; LVM root LV около 49G. Свободное место в volume group не проверено.
- Docker и Podman не установлены/не находятся в PATH.
- qr-sklad-api.service loaded/active/running; User=qradmin; WorkingDirectory=/home/qradmin/Project-Systems/Sklad_Proekt/backend.
- Слушающие адреса/порты: 127.0.0.1:5432 (PostgreSQL), 127.0.0.1:8000 (API), SSH на 0.0.0.0:22 и [::]:22, локальный DNS stub на 127.0.0.53/127.0.0.54:53.
- Checkout /home/qradmin/Project-Systems: branch main, HEAD 57c8e11997929777cca2bb0566630a6f5bf950fe, working tree показан clean.
- Origin безопасно отображён как ssh://github.com/k-sharov-reg-gpt/Project-Systems.git; это private source repository. Фактическая проверка сетевой аутентификации/доступности GitHub не выполнялась.
- Python 3.12.3, Git 2.43.0, psql client 16.16.
- CPU count не удалось достоверно прочитать из-за повреждённой вставки вывода. Также не получен полный аккуратный lsblk/размер LVM VG.

Предварительная оценка:
- На VM нет готового Docker/Podman runtime; запуск контейнерного staging потребовал бы установки/настройки, что запрещено без отдельного одобрения.
- RAM около 4 GiB — небольшой запас для одновременного production API/PostgreSQL и staging PostgreSQL + backend/tests. Несмотря на низкую текущую занятость в момент замера, тестовая нагрузка может повлиять на production.
- Корневой filesystem имеет 38 GiB свободно, но это само по себе не доказывает безопасную изоляцию или достаточность ресурсов.
- Пока НЕ запускать тесты, контейнеры, package installation, DB operations, migrations, Git network commands или staging services. Никаких изменений production.
- Вариант staging на этой же VM пока не одобрен и не признан безопасным. Нужны ещё read-only сведения: CPU count, точное распределение LVM (vgs/lvs/pvs), все mountpoints/free space, локальная Git tracking metadata (без fetch), а также уточнение, есть ли у провайдера отдельные snapshot/backup guarantees. Не читать секреты/DB contents и не проверять аутентификационные материалы.
- Следующий диагностический шаг: короткий read-only блок команд `nproc`, `lsblk -f`, `df -hT`, `vgs`, `lvs`, `pvs`, `git status -sb`, `git branch -vv`, и `git config --get branch.main.remote` / `git config --get branch.main.merge`. Эти команды не выполняют сетевых Git операций и не меняют систему.
- Пользователь самостоятельно выполняет команды и присылает вывод; ассистент не имеет SSH доступа.
---

# АКТУАЛЬНОЕ УТОЧНЕНИЕ — 16.12.2026 (read-only обследование существующей Ubuntu production VM)

Это указание имеет приоритет над прежними формулировками о том, что staging обязательно должен находиться на отдельной VM.

- Пользователь подтвердил: существующая VM — Ubuntu и на ней уже работает QR-Склад; это production VM. Пользователь поручил выяснить, можно ли безопасно разместить изолированный staging/test контур на этой же VM, и готов выполнять только явно выданные диагностические команды, присылать результаты.
- Сначала провести исключительно read-only инвентаризацию: версия Ubuntu/kernel, CPU/RAM/disk, файловые системы и свободное место, наличие Docker/Podman (только проверка наличия), состояние production systemd unit без вывода ExecStart/Environment, слушающие TCP-порты без процессов/команд, Git checkout/branch/commit/working-tree summary и безопасно отредактированный origin (только scheme/host/path; никогда userinfo/query/token). Не выполнять сетевые Git-команды.
- Пользователь запускает команды сам. У ассистента нет SSH/terminal доступа; не утверждать, что команды выполнены ассистентом. Давать команды небольшими блоками и просить прислать вывод. При неожиданном статусе/ошибке остановиться и разобрать результат.
- Не просить .env, DSN, пароли, токены, private keys, credential-helper contents, полные конфиги с секретами, данные PostgreSQL или реальные складские данные. Если вывод случайно содержит секрет — попросить удалить/замаскировать.
- До отдельного явного согласования на production VM запрещены: установка/обновление/удаление пакетов; Docker/Podman installation или daemon changes; добавление пользователя в группы; запуск контейнеров/harness/tests; создание БД/ролей; SQL/migrations; backup/restore; изменение Git remote/branch/keys/credentials; fetch/pull/push; изменение systemd/Nginx/firewall/network/permissions; deployment; service restart/reload; любые записи в production DB/filesystem. Не запускать docker info или команды, способные активировать/изменить daemon.
- После read-only обследования оценить варианты: (A) staging в rootless/isolated containers на той же VM, только если runtime уже установлен и ресурсы/изоляция подходят; (B) отдельная staging VM; (C) та же VM без контейнеров — только при доказанной достаточной изоляции. Учитывать отдельные БД/роли/порты/каталоги/сеть/лимиты ресурсов и независимость от production service. Не обещать безопасность до проверки.
- Если потребуются изменения, сначала показать план, риски и точный перечень изменений и получить отдельное одобрение. Никаких staging операций на production VM до подтверждения target и объёма разрешённых изменений. Никаких тестов на production БД или реальных данных. Не создавать/покупать VM и не менять облачные ресурсы без отдельного одобрения.
- Продолжать обновлять этот универсальный prompt после каждого существенного результата/решения/блокера. Документировать факты отдельно от предположений.
- Неизменные ограничения: бизнес-логика/архитектура заморожены; PR #14 OPEN, DRAFT, NOT MERGED; production не изменять; CI evidence public mirror не считать runtime staging verification.

## Первый диагностический блок (read-only; обычная SSH-сессия Ubuntu)

```bash
set +e
echo '=== OS ==='
. /etc/os-release 2>/dev/null && printf 'PRETTY_NAME=%s\\nVERSION_ID=%s\\n' "$PRETTY_NAME" "$VERSION_ID"
uname -r
echo '=== RESOURCES ==='
nproc
free -h
df -hT /
lsblk -o NAME,SIZE,TYPE,MOUNTPOINT
echo '=== CONTAINER RUNTIMES (presence only) ==='
command -v docker || echo 'docker: not installed/on PATH'
command -v podman || echo 'podman: not installed/on PATH'
echo '=== PRODUCTION SERVICE STATE (no unit file or env dump) ==='
systemctl show qr-sklad-api.service -p LoadState -p ActiveState -p SubState -p User -p WorkingDirectory --no-pager
echo '=== LISTENING TCP SOCKETS (addresses/ports only) ==='
ss -ltnH 2>/dev/null | awk '{print $4}'
echo '=== GIT CHECKOUT ==='
cd /home/qradmin/Project-Systems 2>/dev/null || { echo 'checkout path unavailable'; exit 0; }
printf 'branch='; git branch --show-current
printf 'head='; git rev-parse HEAD
printf 'working_tree='
git status --porcelain 2>/dev/null | awk 'BEGIN {n=0} NF {n++} END {if (n==0) print "clean"; else printf "%d changed/untracked entries (names suppressed)\\n",n}'
printf 'origin='
git remote get-url origin 2>/dev/null | python3 -c 'import sys,re,urllib.parse
s=sys.stdin.read().strip()
if not s: print("not configured")
elif re.match(r"^[^/@:]+@[^/:]+:.+$",s):
 m=re.match(r"^[^/@:]+@([^/:]+):(.+)$",s); print("ssh://"+m.group(1)+"/"+m.group(2).split("?",1)[0])
else:
 try:
  u=urllib.parse.urlsplit(s); print((u.scheme or "unknown")+"://"+(u.hostname or "[unknown-host]")+(u.path or "").split("?",1)[0])
 except Exception: print("[configured; details suppressed]")'
echo '=== CLIENT VERSIONS ==='
python3 --version 2>&1
git --version
psql --version 2>&1
```

Пришлите текстовый вывод этого блока. Он не выполняет Git network operations, не читает секреты/БД и не изменяет файлы/службы. Перед отправкой проверьте, что вывод не содержит неожиданных приватных данных.
---

# АКТУАЛЬНОЕ УТОЧНЕНИЕ — 16.12.2026 (production VM и план отдельного staging)

Эта запись имеет приоритет над всеми более ранними предположениями о назначении VM.

- Пользователь подтвердил, что имеющаяся виртуальная машина — это уже настроенный сервер, на котором работает QR-Склад. Считать её действующей **production VM**, а не staging.
- Отдельная staging VM пока не подтверждена и не считается доступной.
- На production VM запрещено без отдельного явного разрешения: устанавливать Docker/Podman или иные пакеты; запускать validation harness/тесты; выполнять миграции; развёртывать candidate; перезапускать сервисы; менять systemd, Nginx, firewall, PostgreSQL, сетевые настройки или Git remotes/ветки; читать секреты, .env, DSN, токены, приватные ключи или реальные данные.
- Пользователь сообщил, что production-сервер подключён к GitHub. Это подключение не следует автоматически менять. Перед любыми изменениями сначала составить read-only инвентаризацию: remote URL (без credentials), текущая ветка/commit, рабочее дерево и способ синхронизации. Не выводить и не запрашивать токены, SSH private keys или credential helper contents. Не выполнять fetch/pull/push, смену remote, ключей или deploy credentials без отдельного согласования.
- Основные автоматизированные проверки без целевого сервера прошли в public mirror CI run **49871306475** на exact mirror SHA `d847a00a9372d406ff60a2370e99aac501b9cdae`: все 4 jobs SUCCESS; backend **439 passed, 4 subtests passed**, миграции применены дважды, compileall, web build/typecheck, deployment config syntax и exact-SHA staging bundle validation. Backup/restore drill на disposable PostgreSQL 16 прошёл; counts совпали **82:140:35**. Эти результаты относятся только к allowlisted public mirror snapshot, не подтверждают private-source CI и не заменяют runtime staging tests.
- Следующие серверные проверки требуют отдельного изолированного staging окружения: deployment exact reviewed SHA, PostgreSQL migration-owner/API/worker login verification, API/worker startup и smoke tests, TLS/Nginx traffic, negative write tests, end-to-end проверки, backup/restore и rollback rehearsal. Live MoySklad connectivity также не подтверждена.
- Сейчас можно только подготовить план создания/настройки отдельной staging VM и безопасную процедуру проверки GitHub-подключения production. Не покупать, не создавать и не конфигурировать VM без явного разрешения пользователя. Не переносить production secrets/data в staging.
- Бизнес-логика и архитектура заморожены. PR #14 остаётся OPEN, DRAFT, NOT MERGED. Не менять production и не выполнять cutover без отдельного согласования.

---

# АКТУАЛЬНОЕ ОБНОВЛЕНИЕ — 16.12.2026 (безсерверные проверки завершены; уточнение staging-сервера)

Эта запись имеет приоритет над более ранними статусными блоками ниже.

## Результат проверок без выделенного staging-сервера

- Пользователь спросил, завершены ли все проверки, возможные без сервера. Ответ: основные автоматизированные проверки в disposable CI-среде завершены успешно; это не означает полной готовности к эксплуатации.
- Подтверждённый public mirror CI run **49871306475** на exact mirror SHA `d847a00a9372d406ff60a2370e99aac501b9cdae`: SUCCESS, все 4 jobs прошли (backend/PostgreSQL 16, web typecheck/build, systemd+Nginx syntax, exact-SHA staging release bundle validation).
- Backend: **439 passed, 4 subtests passed**; миграции применены дважды; compileall прошёл.
- Backup/restore drill на disposable PostgreSQL 16 прошёл; source/restored counts совпали: **82:140:35** (products:stock_events:migrations).
- Release bundle validation: 83 allowlisted files, tier `staging_candidate`, `production_approval=false`; archive SHA-256 `ca393e39996c1c1573f26c3437e86bbc307c58b0aa1a98a45f5b1864948dbdc2`. Bundle оставался во временном хранилище runner, не опубликован.
- systemd/Nginx проверены только на синтаксисе с placeholders/ephemeral self-signed cert. Это не реальный запуск сервисов, не TLS public-CA и не сетевой smoke test.
- Public mirror run доказывает только allowlisted snapshot зеркала на указанном SHA. Private source Actions по-прежнему блокируется до выделения runner (`runner_id=0`, пустые runner metadata, `steps=[]`); это не кодовый test failure. Не повторять слепые private CI retries до решения owner/admin на уровне Actions runner allocation/billing/policy.
- Дополнительный локальный harness `QR_Sklad/scripts/prepare_and_validate_candidate.sh` добавлен в public mirror, но пользователь ещё не сообщал о его запуске. Он требует Docker/Podman и должен выполняться только на отдельной машине/VM, не на production host. Не считать harness локально выполненным.

## Что ещё не проверено и требует staging-окружения

1. Реальный deployment exact reviewed SHA на staging VM.
2. Подключение к staging PostgreSQL отдельными migration-owner/API/worker credentials и подтверждение реального login identity/grants; секреты/DSN в чат не запрашивать.
3. Runtime startup и health/smoke проверки API и Worker.
4. Реальная TLS-конфигурация с корректной цепочкой доверия/public CA и проверка Nginx↔application traffic.
5. Negative write tests: API/worker не могут выполнять запрещённые DDL/DML и читать migration metadata.
6. End-to-end сценарии на тестовых данных, включая очереди/worker и интеграционные границы.
7. Backup/restore на staging-like окружении и rehearsal rollback/обратимого переключения релиза.
8. Совместимость deployment с существующим production host/service layout; никаких изменений production до отдельного разрешения.
9. Live MoySklad provider connectivity остаётся отдельным незакрытым пунктом: текущий adapter/test double не доказывает реальную интеграцию; нужен vendor contract/docs и test account.
10. Отдельная финальная проверка parity точного приватного source SHA с allowlisted public mirror snapshot перед staging rollout.

## Сервер пользователя — важное уточнение

- Пользователь сообщил: «у меня уже есть сервер на виртуальной машине». Пока неизвестно, является ли он отдельной staging VM или тем самым действующим production host.
- Ранее подтверждённый production host: `/home/qradmin/Project-Systems`, branch `main`, active `qr-sklad-api.service`, Uvicorn на `127.0.0.1:8000`; на нём нет Docker/Podman. Не считать его staging и не использовать для harness.
- Следующий необходимый вопрос пользователю — это отдельная VM от production или текущая VM, на которой работает действующий сервис. До ответа не давать команды, которые меняют host, не устанавливать Docker/Podman и не запускать deployment.
- Если VM действительно отдельная и предназначена для staging, можно подготовить безопасный staging runbook и начать с read-only инвентаризации ОС/ресурсов/сетевых условий. Любые schema-changing migrations, deployment, firewall/systemd/Nginx changes требуют отдельного согласования перед выполнением.
- Пользователь выполняет команды сам; у ChatGPT нет SSH/terminal доступа. Не утверждать, что команды на сервере выполнены ассистентом.

## Неизменные ограничения

- Бизнес-логика, архитектура, бизнес-правила и SQL migrations 0001–0035 функционально заморожены; не менять без подтверждённой ошибки и отдельного согласования.
- Не трогать production host, service, Nginx, firewall, PostgreSQL, DB или secrets. Не читать `.env`, DSN, credentials, tokens, private keys или реальные данные.
- Не выполнять production migrations, не использовать production DB для тестов, не использовать production host как CI runner.
- PR #14 остаётся OPEN, DRAFT, NOT MERGED. Не merge/rebase private main автоматически; не публиковать release/artifact без отдельного разрешения.
- Staging workflow `.github/workflows/qr-sklad-staging-verification.yml` schema-changing: применяет migrations через отдельный migration-owner DSN, затем выполняет read-only API/worker role verifier. Не запускать без подтверждённого isolated staging DB и явного согласования.
- Public mirror `k-sharov-reg-gpt/qr-sklad-ci` — только allowlisted CI subset, не полный private source.

## Следующее действие

Сначала уточнить у пользователя, отдельная ли его VM от production host. Если отдельная — выяснить, предназначена ли она для staging. Затем подготовить безопасный пошаговый staging plan, не выполняя никаких изменений без подтверждения. Не просить пользователя повторять уже известные детали.

---

# PUBLIC CI RESULT — 16.12.2026

- Public CI run #49871306475 completed SUCCESS on exact mirror SHA `d847a00a9372d406ff60a2370e99aac501b9cdae`: https://github.com/k-sharov-reg-gpt/qr-sklad-ci/actions/runs/49871306475
- All 4 jobs passed: backend/PostgreSQL 16, web typecheck/build, systemd+Nginx syntax, exact-SHA staging release bundle validation.
- Backend: 439 passed, 4 subtests passed. Migrations applied twice; compileall passed. Backup/restore drill passed on disposable PostgreSQL 16; source and restored counts match exactly: `82:140:35` (products:stock_events:migrations).
- Release bundle validation: 83 allowlisted files; release tier `staging_candidate`; `production_approval=false`; archive SHA-256 `ca393e39996c1c1573f26c3437e86bbc307c58b0aa1a98a45f5b1864948dbdc2`. Bundle remained in temporary GitHub runner storage and was not published as a release/artifact.
- Deployment validation is syntax-only (disposable systemd placeholders and ephemeral self-signed Nginx certificate). It is not a real service start, staging host deployment, public-CA TLS check or traffic smoke test.
- This run validates only the exact public mirror SHA above. The reviewed private source snapshot used for content comparison was `f84fda2b348933020a71cc1eb4330b19f6c255dc`; the public and private commit SHAs are intentionally different.
- Private source Actions runner allocation remains blocked before steps. No private CI code test evidence; public mirror is the working test path.
- No staging VM deployment, staging DB direct login-role verification, negative write tests, API/worker runtime smoke tests, rollback rehearsal, production changes, PR merge or release publication. PR #14 remains OPEN/DRAFT/NOT MERGED.
- Business logic, architecture and migrations remain frozen absent explicit approval.
- Next: retain this passing mirror evidence; prepare isolated staging only after a separate staging environment is available. Do not run validation on production host.

---

# АКТУАЛЬНОЕ ОБНОВЛЕНИЕ — 16.12.2026 (публичное CI-зеркало и перенос тестового контура)

Эта контрольная точка имеет приоритет над историческими блоками ниже.

## Текущие репозитории и проверяемый снимок
- Приватный источник: `k-sharov-reg-gpt/Project-Systems`.
- Ветка: `integration/qr-sklad-operational-mvp-2026-12-13`.
- Проверенный source HEAD: `f84fda2b348933020a71cc1eb4330b19f6c255dc`.
- Публичное тестовое зеркало: `k-sharov-reg-gpt/qr-sklad-ci`, ветка `main`.
- Base mirror SHA до переноса harness: `1094fdc36e8a48ba1afdea49b214787d72b07b9c`.
- Mirror commit с harness: `8f6f3ab7c69afde962d725a83713b227b5fe9135`.
- Mirror commit с provenance manifest: `d847a00a9372d406ff60a2370e99aac501b9cdae`.
- Public CI run #49871306475 на SHA `d847a00a9372d406ff60a2370e99aac501b9cdae` был queued при записи; обязательно проверить фактическое завершение и все jobs. Старый успешный run #49868558610 относится только к SHA `1094fdc36e8a48ba1afdea49b214787d72b07b9c`.

## Что перенесено
Сравнение Git trees на точных SHA подтвердило, что в публичном зеркале уже есть с совпадающими blob SHA: runtime, 35 SQL migrations, backend/unit/PostgreSQL tests, web source, Python/npm lockfiles, least-privilege grants и release bundle builder. Не переносить полный private repository.
- Добавлен `QR_Sklad/scripts/prepare_and_validate_candidate.sh`, адаптированный для clean exact-HEAD checkout публичного `qr-sklad-ci/main`. Он использует Docker/Podman disposable containers, генерирует и проверяет Python hash locks, генерирует npm lock и строит web, запускает PostgreSQL 16 без host port, применяет миграции дважды, создаёт временные API/worker роли и запускает полный pytest/compileall. Скрипт не использует host PostgreSQL, не устанавливает host dependencies, не коммитит и не пушит результаты.
- Добавлен `QR_Sklad/CI_SOURCE_SNAPSHOT.md` с provenance и scope.
- Не копировать в public: CSV/data exports, secrets, credentials, env files, keys, private deployment settings, unrelated projects. Не копировать protected staging workflow: он schema-changing и требует protected environment/secret/reviewer controls.
- Public CI сам выполняет backend/PostgreSQL 16, backup/restore drill, web build, deployment config syntax и exact-SHA staging-candidate bundle checks.

## CI и ограничения
- Private repo Actions hosted runner allocation по-прежнему стартует с runner_id=0, empty runner metadata, no steps; не повторять запуск вслепую.
- Public mirror CI — основной доступный путь тестирования без оплаты private Actions.
- Результат CI относится только к exact SHA public mirror. При каждом переносе сверять source SHA и содержимое allowlist; не считать SHA приватного и публичного репозиториев одинаковыми.
- Никакого staging deployment, production DB access, production migrations, production service restart, PR merge или release publication. PR #14 OPEN/DRAFT/NOT MERGED.
- Бизнес-логика QR-Склад заморожена; архитектуру, бизнес-правила и SQL migrations не менять без отдельного согласования.
- Сервер production checkout и действующий Uvicorn/FastAPI service не трогать; production host не использовать как CI runner.

## Следующий шаг
Проверить run #49871306475, jobs и logs. После зелёного exact-SHA public CI можно предложить пользователю выполнить mirror harness на отдельной машине с уже установленным Docker/Podman (не production). Затем готовить отдельную staging среду и runbook; никаких серверных команд до отдельного подтверждения пользователя.

---

# АКТУАЛЬНАЯ КОНТРОЛЬНАЯ ТОЧКА — 14.12.2026 (migration runner + validation harness)

Эта запись имеет приоритет над историческими блоками ниже. Пользователь поставил цель: подготовить исправленную архитектуру QR-Склад в GitHub до безопасного переноса на сервер. Пользователь имеет доступ к серверному терминалу и будет выполнять подготовленные команды. Не утверждать, что ChatGPT подключён к серверу: SSH/terminal инструмента нет. Команды на сервере выполняет пользователь.

## Цель и критерий готовности

Готовность к переносу означает одновременно:
1. exact-SHA candidate с воспроизводимыми Python/npm lockfiles;
2. успешные backend/unit/PostgreSQL 16 тесты и web typecheck/build;
3. проверенный migration runner с checksum ledger и resume;
4. собранный allow-listed release bundle с SHA-256 manifest;
5. isolated staging с отдельной migration-owner ролью, раздельными API/worker login roles, TLS verify-full и успешными smoke tests;
6. backup/restore и rollback rehearsal с evidence;
7. совместимый deployment plan, учитывающий существующий Uvicorn/FastAPI service на production — не заменять его автоматически Gunicorn runtime;
8. отдельное явное разрешение пользователя на production cutover.

До выполнения всех gates PR #14 остаётся Draft, никаких production migrations/deploy.

## Текущая GitHub точка

- Repo: k-sharov-reg-gpt/Project-Systems
- Branch: integration/qr-sklad-operational-mvp-2026-12-13
- PR #14: OPEN, DRAFT, NOT MERGED.
- На момент последнего обновления документа branch HEAD до этого prompt commit: 8d2cfd2b4e4d138ed0e82d18dc2d66c0eebc9866. Само обновление prompt создаёт следующий commit; перед операциями всегда fetch и читать точный HEAD из remote branch, не использовать старый SHA.
- Runtime-кандидат: QR_Sklad/qr_sklad_runtime — WSGI/Gunicorn + PostgreSQL 16 + worker + React/TypeScript/Vite PWA. FastAPI scaffold в Sklad_Proekt/backend — отдельное приложение и не взаимозаменяем с этим runtime.
- Текущий сервер production checkout /home/qradmin/Project-Systems на main и active Uvicorn service не менять. Изолированный worktree ранее был /home/qradmin/Project-Systems-review-qr-sklad-e80310f, detached на старом SHA; перед дальнейшими действиями проверить его состояние.

## Что подготовлено в этом milestone

- QR_Sklad/qr_sklad_runtime/migrate.py: PostgreSQL 16 migration runner. Требует отдельный QR_SKLAD_MIGRATION_DSN, QR_SKLAD_MIGRATION_CONFIRM=APPLY_TO_ISOLATED_DATABASE, PostgreSQL 16 и DB suffix _test|_staging|_restore|_drill.
- Runner создаёт закрытую schema qr_sklad_meta и таблицу schema_migrations с version, filename, SHA-256 и applied_at. Каждая миграция и её ledger row выполняются в одной транзакции; transaction advisory lock сериализует параллельные запуски. Повторный запуск пропускает только checksum-matched версии; gaps, checksum drift, существующая qr_sklad schema без ledger/consistent ledger приводят к fail-closed.
- SQL files 0001–0035 не редактируются. Runner убирает только внешние standalone BEGIN/COMMIT в in-memory copy и выполняет содержимое в общей транзакции с ledger. Read-only scan всех 35 файлов подтвердил: ровно одна внешняя BEGIN/COMMIT пара в 0001–0029 и 0031–0035; в 0030 маркеров нет. Не обнаружены CONCURRENTLY, VACUUM, CREATE DATABASE, ALTER SYSTEM, psql \\connect или COPY PROGRAM. Это подтверждает статическое предположение runner; SQL не запускался. Migration 0030 атомарна только при запуске через runner. Raw psql loop запрещён.
- Добавлены unit tests для transaction normalization, nested PL/pgSQL blocks, непрерывности нумерации и database guards.
- Добавлен PostgreSQL integration test для ledger 0001–0035 и отсутствия доступа API/worker roles к migration metadata.
- Release bundle builder теперь требует qr_sklad_runtime/migrate.py как обязательный файл; synthetic builder test проверяет, что migration runner присутствует в архиве. Добавлен unit test для всех 35 migration transaction boundaries.
- Backend CI обновлён: миграции применяются runner-ом дважды (второй запуск должен быть no-op). Protected staging workflow теперь требует отдельный secret QR_SKLAD_STAGING_MIGRATION_DSN с sslmode=verify-full, плюс отдельные API и worker DSN.
- README и REMOTE_START_GUIDE синхронизированы; runner не разрешает production DB, production migration должна быть отдельной reviewed процедурой.
- Добавлен QR_Sklad/scripts/prepare_and_validate_candidate.sh. На чистом exact-HEAD checkout он:
  - генерирует Python SHA256 lockfiles через pip-tools в disposable Python 3.12.3 container;
  - генерирует web/package-lock.json, выполняет npm ci и production build в Node 22.14.0 container;
  - проверяет pip hash locks;
  - поднимает disposable PostgreSQL 16 container без публикации порта на host;
  - дважды запускает migration runner;
  - применяет least-privilege grants к disposable CI roles;
  - запускает полный Python/PostgreSQL test suite и compileall.
  Скрипт не устанавливает host Python/Node packages, не использует host PostgreSQL, не коммитит и не пушит изменения. Нужен уже установленный Docker или Podman и доступ к registry/PyPI/npm.
- Script refuses dirty worktree, stale HEAD (должен совпадать с refs/remotes/origin/integration branch) и pre-existing web/node_modules или web/dist.

## Фактические CI результаты

- GitHub Actions run 49355496690 на code checkpoint 1425d5f9cd747cd3f6e755f5ea3b7828771842a1: backend workflow FAILURE; все четыре jobs (Python 3.11/3.12/3.13 и PostgreSQL 16) failed. Jobs API вернул steps=null, logs_url=null; точная стадия/причина не установлена. Не считать, что тесты выполнились.
- Свежий run 49355907075 на script checkpoint bc62ec3603c9b5e2f7262a055ed63ba37087ac74 также FAILURE; четыре jobs, steps=null, logs_url=null. Root cause не установлена, тесты не подтверждены как выполненные. Container harness пока не запускался. Для более позднего test commit 3e426f968b41d190fc205b7c196bb2fa33fd6abb workflow run не возвращён.
- Новый migration runner, unit/integration tests, staging workflow и container harness ещё НЕ выполнялись. Никаких pass claims.
- Отсутствуют три lockfiles: QR_Sklad/requirements-runtime.lock, QR_Sklad/requirements-test.lock, QR_Sklad/web/package-lock.json. Release builder fail-closed, архив не собран.
- Предыдущие успешные тесты старого SHA не доказывают корректность текущего кандидата.

## Следующий шаг пользователя — только isolated validation

После получения финального SHA из remote branch обновить отдельный worktree, не main/production checkout. На сервере сначала только fetch + detached checkout. Проверить, что рабочее дерево чистое и Docker/Podman уже доступен. Затем запустить:

~~~bash
bash QR_Sklad/scripts/prepare_and_validate_candidate.sh
~~~

Скрипт сам сверит exact HEAD с remote branch, origin и clean tree. Перед запуском проверить, что в worktree нет ценных QR_Sklad/web/node_modules или QR_Sklad/web/dist (при их наличии скрипт откажется). Он создаёт три lockfiles, запускает disposable containers и полный тестовый набор. Передавать в чат полный stdout/stderr и git status --short, но не DSN, пароли, токены, env files или private keys.

После успешного скрипта:
1. проверить diff lockfiles и что в Git изменены только три lockfiles;
2. закоммитить и push эти три lockfiles в integration branch;
3. проверить CI на новом exact SHA (если GitHub Actions runner снова завершится до шагов, использовать local container evidence, но не выдавать CI за pass);
4. повторить staging/release bundle проверки и проверить archive manifest/SHA;
5. только после этого готовить staging rollout.

## Неприкосновенные production ограничения

- Не читать .env, DSN, credentials, passwords, tokens, private keys или реальные данные БД.
- Не использовать QR_SKLAD_DSN (production runtime) как test/migration DSN.
- Не выполнять SQL migrations, backup restore drill или integration tests на production DB.
- Не останавливать/перезапускать/переконфигурировать текущую qr-sklad-api.service, Nginx, firewall или production PostgreSQL.
- Не устанавливать Node и Python dependencies в production venv/host ради сборки.
- Не применять/pop stash автоматически.
- Не делать merge PR #14 и не запускать production cutover без отдельного явного разрешения пользователя.

## Обновлённые документы

- QR_Sklad/CURRENT_IMPLEMENTATION_STATUS.md — последняя контрольная точка и следующий operator step.
- QR_Sklad/RELEASE_READINESS_2026-12-14.md — release gates, evidence и блокеры.
- QR_Sklad/deploy/REMOTE_START_GUIDE.md — staging migration runner и secret requirements.
- QR_Sklad/README.md — runtime architecture, migration and lock policy.

---

# СВЕЖЕЕ ОБНОВЛЕНИЕ — инфраструктура Ubuntu / GitHub SSH (13.12.2026)

Этот блок добавлен последним и имеет приоритет для фактического статуса инфраструктуры. Основан на выводе команд, который пользователь выполнил непосредственно в shell сервера и прислал в чат. Это пользовательское evidence, а не независимое подключение ChatGPT к серверу.

## Что уже подключено и подтверждено

- Сервер Ubuntu: пользователь shell `qradmin` на хосте `qr-sklad-server`.
- SSH-аутентификация с сервера в GitHub успешно проходит: `ssh -T git@github.com` вернул `Hi k-sharov-reg-gpt! You've successfully authenticated, but GitHub does not provide shell access.`
- В `/home/qradmin/.ssh` присутствуют `id_ed25519` и `id_ed25519.pub`; приватный файл имеет права `600`, публичный — `644`. Содержимое ключей не запрашивать и не публиковать.
- Следовательно, исходящий SSH-доступ с этого сервера к GitHub и распознавание ключа аккаунтом `k-sharov-reg-gpt` подтверждены.
- Это подтверждает SSH-аутентификацию в GitHub, но ещё НЕ подтверждает доступ именно к `k-sharov-reg-gpt/Project-Systems`. Следующая read-only проверка: `git ls-remote git@github.com:k-sharov-reg-gpt/Project-Systems.git HEAD`. Успешный вывод с SHA подтвердит доступ к репозиторию.
- GitHub repository connector в рабочей сессии ChatGPT также имеет доступ к `k-sharov-reg-gpt/Project-Systems`; это отдельный канал доступа, не SSH-сессия на сервере.

## Что пока НЕ подтверждено / обнаруженные пробелы

- `ssh-add -l` вернул `Could not open a connection to your authentication agent`. SSH-agent в текущей shell-сессии не доступен. Это не мешает уже проверенному `ssh -T`, который использовал ключ напрямую; запуск agent пока не требуется.
- Путь `/opt/qr-sklad` отсутствует: `git -C /opt/qr-sklad remote -v` завершился `No such file or directory`. Не считать, что репозиторий уже клонирован в этот путь. Сначала найти фактический каталог проекта.
- Проверка `systemctl list-units --type=service --all | grep -Ei 'actions.runner|github.runner'` не вернула совпадений.
- Поиск `find /opt /home -maxdepth 4 -type f -name run.sh | grep actions-runner` также не обнаружил runner launcher в проверенных каталогах.
- На основании этих двух проверок GitHub Actions self-hosted runner НЕ обнаружен в проверенных местах; нельзя делать окончательный вывод, что runner нигде на сервере нет.
- Успешная SSH-аутентификация не означает, что установлен GitHub Actions Runner. SSH-ключ и self-hosted runner — разные компоненты.
- Не подтверждены clone/fetch именно целевого репозитория, установка приложения, запуск backend/frontend/worker, настройка Nginx/TLS/DNS, подключение PostgreSQL с сервера, миграции, production deploy или выполнение CI на этом сервере.
- Не утверждать, что ChatGPT имеет прямой SSH/terminal-доступ к Ubuntu. Команды на сервере пока выполняет пользователь; ChatGPT анализирует присланный безопасный вывод.

## Следующие безопасные проверки на сервере

Выполнять от `qradmin`, без изменений системы:

1. Проверить доступ к нужному репозиторию:
   `git ls-remote git@github.com:k-sharov-reg-gpt/Project-Systems.git HEAD`
2. Найти фактическую рабочую папку:
   `pwd`
   `ls -la ~`
   `ls -la /opt /srv /var/www 2>/dev/null`
   `find ~ /opt /srv /var/www -maxdepth 5 -type d -name .git -print 2>/dev/null`
3. Повторно проверить runner unit files и процессы:
   `systemctl list-unit-files --type=service | grep -Ei 'actions.runner|github.runner'`
   `ps -ef | grep -Ei '[A]ctions.Runner|[R]unner.Listener'`

Не выводить приватные ключи, `.env`, пароли, токены, DSN или содержимое секретных файлов. Если Git remote использует HTTPS и URL содержит credential/token, перед передачей вывода замаскировать credential.

## GitHub / PR контрольная точка

- Repo: `k-sharov-reg-gpt/Project-Systems`.
- Integration branch: `integration/qr-sklad-operational-mvp-2026-12-13`.
- PR #14: OPEN + DRAFT + NOT MERGED (последний известный статус; перед дальнейшими изменениями заново проверить PR head и CI).
- Последний ранее проверенный PR HEAD: `f2c5771431bc1710012915c5366805f0c8b5874b`; проверить актуальный HEAD перед любым checkout или обновлением server worktree.
- CI на этом HEAD: web run #49129799907 и backend run #49129799938 — failure; jobs вернули `steps=null`, точная причина не установлена. Не делать blind reruns и не утверждать, что тесты/сборка выполнились.
- Не запускать deploy, migrations, bootstrap admin, systemd services или реальные складские операции до успешных build/test gates, isolated staging и отдельного разрешения.

---
# УТОЧНЕНИЕ ПЕРВОГО GIT ПОДКЛЮЧЕНИЯ — порядок bootstrap

Скрипт `QR_Sklad/deploy/connect_repo_readonly.sh` сначала должен попасть на сервер через первичный clone. Поэтому корректный безопасный порядок:

1. На Ubuntu настроить read-only deploy key для этого repository и проверить GitHub host key через доверенный known_hosts. Не отключать StrictHostKeyChecking.
2. Выполнить команды из секции 2 `QR_Sklad/deploy/REMOTE_START_GUIDE.md`: `git clone --no-checkout`, fetch точной integration branch, detached checkout reviewed SHA. Это только Git operations.
3. После checkout запустить `bash /opt/qr-sklad/QR_Sklad/deploy/connect_repo_readonly.sh 72bd81fca6a08a214ed2e6b84f358e3090fc823f /opt/qr-sklad` — скрипт повторно проверит remote, чистоту worktree, ancestry и exact SHA.
4. Передать redacted output. Только после этого обсуждать следующий staging этап.

SHA `72bd81fca6a08a214ed2e6b84f358e3090fc823f` — конкретный reviewed documentation/deployment-preparation snapshot, содержащий connection helper; он не является CI-validated application release. Не запускать npm install/build, migrations, bootstrap admin, systemd или worker на основании одного Git checkout.

---

# CI RESULT — read-only server connection helper HEAD 72bd81f (13.12.2026)

- Exact PR HEAD: `72bd81fca6a08a214ed2e6b84f358e3090fc823f`.
- PR backend [#49129705099](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49129705099) and web [#49129705102](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49129705102) completed FAILURE.
- Jobs API: backend `151129665226`, `151129665358`, `151129665513`, `151129665539`; web `151129665047`. All failure with `steps=null`; fresh runner metadata absent. Exact root cause undetermined; build/tests not confirmed as executed.
- Read-only connection helper has not been executed on the Ubuntu VM; no server SSH evidence exists.
- App 0.9.0 remains UNVERIFIED. PR #14 remains OPEN + DRAFT + NOT MERGED.
- Next unblocker: repository/org owner must restore GitHub Actions runner execution or provide disposable controlled runner with logs. Server-side first step can be run independently as Git-only checkout, but do not install/start app before CI/staging gates.

---

# ДОПОЛНЕНИЕ — безопасный Git connection helper и последний HEAD

- В репозиторий добавлен `QR_Sklad/deploy/connect_repo_readonly.sh` (commit `635164127b214ac112d73ad6d75095d42037afc5`): проверяет origin, clean working tree, exact SHA, принадлежность SHA текущей integration branch, делает detached checkout. Не устанавливает зависимости, не запускает миграции, не создаёт пользователей/БД и не включает systemd.
- `REMOTE_START_GUIDE.md` и deploy README дополнены инструкцией. Перед использованием на сервере требуется read-only deploy key, проверенный GitHub known_hosts и точный SHA.
- Последний проверенный PR HEAD: `357f28eefa19b67cd0bd0c011c36e9c56f47c38f`; PR #14 OPEN + DRAFT + NOT MERGED.
- Workflow run lookup на этот HEAD на момент проверки не вернул PR runs. CI status pending/not available; не считать проверку успешной.
- На сервере можно выполнить только первый read-only этап после установки deploy key: `bash QR_Sklad/deploy/connect_repo_readonly.sh 357f28eefa19b67cd0bd0c011c36e9c56f47c38f /opt/qr-sklad`. Выполнять от пользователя с правами на `/opt/qr-sklad`; никаких секретов/паролей не передавать в чат.
- После выполнения передать только redacted stdout, `git status --short`, `git rev-parse HEAD`, `git remote -v` (можно скрыть URL и оставить имя repo), `lsb_release -ds`, `python3 --version`, `node --version`, `nginx -v`, `psql --version`, systemd service status. Не показывать DSN, env, key files, tokens, password, user data.
- Этот шаг подтверждает только доступ GitHub -> сервер и exact commit checkout. Он НЕ является install/deploy. Нельзя запускать migrations/bootstrap/systemd до CI pass и отдельного staging preflight.

---

# CI RESULT — deployment bundle HEAD fac972a (13.12.2026)

- Exact PR HEAD: `fac972a563994700bed0f4648ed06ee05a484c85`.
- PR web [#49129523627](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49129523627) and backend [#49129523616](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49129523616) completed FAILURE; push backend [#49129518488](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49129518488) also FAILURE.
- Jobs API: web job `151129087750`; backend jobs `151129087812`, `151129088005`, `151129088032`, `151129088048`; all failure with `steps=null`. No fresh runner metadata in returned job summaries. Root cause remains undetermined; npm build and backend/PostgreSQL tests are not confirmed as executed.
- This CI result does not validate or invalidate the Nginx syntax; `nginx -t` has not been run. Frontend deployment config remains static-only.
- App 0.9.0 remains UNVERIFIED; no SSH/server deployment. PR #14 OPEN + DRAFT + NOT MERGED.
- Required blocker: repository/org owner must restore Actions runner execution or provide a disposable controlled runner with complete logs; then generate package-lock.json, switch CI to npm ci and run exact-SHA builds/tests.

---

# ДОПОЛНЕНИЕ — актуальный HEAD после deployment readiness документов

- После обновления `QR_Sklad/CURRENT_IMPLEMENTATION_STATUS.md` текущий PR #14 HEAD: `d1da8d49fa5ae58ebb6806422ba315960c945627`.
- PR #14 по-прежнему OPEN + DRAFT + NOT MERGED.
- На момент проверки GitHub workflow runs для точного HEAD `d1da8d49fa5ae58ebb6806422ba315960c945627` не возвращены ни для `pull_request`, ни для `push`. Это означает CI evidence pending/not available; не приписывать ему pass или failure.
- Следующий шаг: повторно проверить Actions на exact HEAD; при запуске собрать job logs/runner metadata. Изменения в deployment bundle статические и ещё не проверены командой `nginx -t` или реальным web build.
- Не считать server connected; SSH и состояние Ubuntu VM не доступны из этой сессии.

---

# КОНТРОЛЬНАЯ ТОЧКА — подготовка полного web/API deployment bundle (13.12.2026)

Эта запись приоритетнее исторических deployment notes ниже. При следующем продолжении заново сверить PR HEAD, CI и реальный статус сервера.

## Git и PR
- Repo: `k-sharov-reg-gpt/Project-Systems`.
- Branch: `integration/qr-sklad-operational-mvp-2026-12-13`.
- PR #14: OPEN + DRAFT + NOT MERGED. Проверенный HEAD после deployment-doc commits: `fba9de1fc5be07b5d09bb8efacb12d4c2a424f88`.
- Изменения этой контрольной точки — deployment config/docs; application business logic не менялась.
- Последний известный application-code commit остаётся `d6e866eff5c4fa937b26df3e311b5ab9922fc9b8`, web UI 0.9.0. Build/test 0.9.0 не подтверждены.

## Обнаруженное и исправленное в deployment bundle
- Обнаружен критичный пробел: прежний Nginx example проксировал весь `/` в Gunicorn и не раздавал собранный React/Vite PWA. При такой схеме браузер не получал frontend bundle.
- Исправлен `QR_Sklad/deploy/nginx-qr-sklad.conf.example`: static root `/var/www/qr-sklad/current`, cache policy для assets/index/service worker/manifest, SPA fallback, same-origin proxy для `/v1/*`, liveness/readiness proxy, login rate limit, security headers. Gunicorn остаётся loopback-only на `127.0.0.1:8080`.
- `QR_Sklad/deploy/REMOTE_START_GUIDE.md` обновлён: git fetch/checkout использует актуальную integration branch, добавлен staging-only build/publish workflow на Node.js 22.14.0, immutable frontend release по exact SHA, symlink-based atomic switch и rollback guidance.
- `QR_Sklad/deploy/README.md` синхронизирован с frontend/API topology.
- Проверка была статической по содержимому репозитория; `nginx -t`, npm build, API smoke tests и реальный systemd запуск не выполнялись.
- В `QR_Sklad/web` отсутствует `package-lock.json`; сейчас workflow использует `npm install`, а не `npm ci`. Зависимости верхнего уровня pinned в package.json, но транзитивный dependency graph пока не закреплён lockfile. Не заявлять fully reproducible frontend build.
- В существующем deployment runbook уже описаны backend Gunicorn, worker, systemd, env examples, migrations 0001–0035, least-privilege DB roles, bootstrap admin, backup/restore/PITR и staging verifier. Эти процедуры остаются планом, а не фактом развёртывания.

## CI / release gates
- На предыдущем проверенном HEAD `2efbe65355a1aeedb619fef824739380fae46d98` runs web [#49129133853](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49129133853) и backend [#49129133966](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49129133966) failed; все jobs вернули `steps=null`, свежая runner metadata отсутствовала. Точная причина не установлена.
- Новые deployment config/docs commits требуют CI evidence на свежем HEAD `fba9de1fc5be07b5d09bb8efacb12d4c2a424f88`; до получения результата не считать workflow pass.
- Нельзя направлять staging или production на непроверенный код, выполнять миграции, bootstrap admin или включать systemd до успешной сборки, PostgreSQL tests, review exact SHA и подтверждённого isolated target/backup.

## Реальное подключение к серверу
- SSH из ChatGPT-сессии отсутствует; состояние Ubuntu VM, DNS, TLS, PostgreSQL и права deploy key независимо не проверены.
- Runbook содержит read-only Git connection procedure: deploy key read-only, verified known_hosts, exact commit SHA, detached checkout. Не помещать private key, DSN, passwords, bearer tokens или .env в чат.
- Для первого подключения оператор должен выполнить только Git fetch/checkout exact reviewed SHA, предоставить redacted command output (branch, full SHA, OS/runtime versions, service status; без secrets). Не запускать приложение и миграции на этом первом этапе.
- После этого продолжить staging-first: CI/build -> isolated staging DB backup -> migrations/roles -> direct-login verifier -> API/worker -> frontend static publish -> TLS smoke/e2e -> backup restore/rollback -> production approval.

## Следующие конкретные шаги
1. Восстановить GitHub Actions runner execution и получить полные build/test logs на точном HEAD; не делать blind retries.
2. Сгенерировать и закоммитить package-lock.json на controlled Node 22.14.0 runner, переключить CI на npm ci и подтвердить build.
3. Пройти backend tests на PostgreSQL 16 и security/RBAC/idempotency tests.
4. Подключить staging сервер read-only deploy key к точному SHA и собрать sanitized evidence.
5. Развернуть изолированный staging по REMOTE_START_GUIDE.md; не трогать production до acceptance и отдельного разрешения.
6. Затем продолжить функциональный backlog (catalog API/UI, transfer create, QR resolver, offline queue, inventory evidence, project BOM catalog/edits, replenishment) и тестировать каждую вертикаль.

## Ограничения
- «Сделай всё» разрешает безопасные изменения в integration branch, docs, scripts и disposable testing, но не означает разрешение на merge PR, production migrations/roles/grants, real stock writes, DNS/firewall/reverse proxy changes или deployment в production.
- Не утверждать, что приложение подключено/запущено, пока нет реального evidence с сервера.
- PR #14 остаётся Draft/open/not merged. Ubuntu deployment не выполнялся.

---

# ДОПОЛНЕНИЕ К СВЕЖЕЙ КОНТРОЛЬНОЙ ТОЧКЕ — 13.12.2026, CI после обновления документации

- После обновления `QR_Sklad/CURRENT_IMPLEMENTATION_STATUS.md` PR HEAD стал `2efbe65355a1aeedb619fef824739380fae46d98` (изменения документальные; application code не менялся).
- На этом точном HEAD PR web run [#49129133853](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49129133853) и backend run [#49129133966](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49129133966) завершились failure.
- Jobs API: web job `151127823025`; backend jobs `151127823327`, `151127823631`, `151127823642`, `151127823735`. Все failure, `steps=null`; runner metadata отсутствует в свежем ответе. Точная причина не установлена; npm build/pytest/PostgreSQL tests не подтверждены как выполненные.
- Итог не меняется: приложение 0.9.0 остаётся UNVERIFIED. Для диагностики нужен полноценный Actions runner/logs или контролируемый disposable runner. Не делать blind reruns и не менять workflow наугад.
- PR #14 остаётся OPEN + DRAFT + не merged. Последняя контрольная точка и ограничения записаны выше; deployment и production изменения не выполнялись.

---

# СВЕЖАЯ КОНТРОЛЬНАЯ ТОЧКА — 13.12.2026, повторная проверка PR HEAD 438b1ed

Этот блок приоритетнее всех исторических блоков ниже. При следующем продолжении заново сверить PR HEAD, Actions runs и доступность runner.

## GitHub и CI
- Репозиторий: `k-sharov-reg-gpt/Project-Systems`.
- Ветка: `integration/qr-sklad-operational-mvp-2026-12-13`.
- PR #14: OPEN, DRAFT, mergeable=true, НЕ merged; base `main`. Проверенный HEAD на момент этой точки: `438b1edded28074ebf4c1e2270622928f0bfac04`.
- Последние PR workflow runs для этого точного HEAD: backend [#49129043175](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49129043175) и web [#49129043311](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49129043311) — оба завершились `failure`.
- Jobs API: web job `151127540939` (`web-build`) и backend jobs `151127540019` (Python 3.12), `151127540263` (Python 3.11), `151127540380` (PostgreSQL 16), `151127540444` (Python 3.13) — все failure, `steps=null`. В ответе текущего Jobs API runner metadata не предоставлена; поэтому на этой точке нельзя утверждать, что причина именно runner allocation. Более ранние проверки с `runner_id=0`/пустым runner_name подтверждают подобный pre-runner сбой в прошлых запусках, но свежая диагностика не раскрывает первопричину.
- Ни web build, ни pytest, ни PostgreSQL 16 integration tests на HEAD `438b1ed` не подтверждены как запущенные/успешные. CI красный; это не доказательство дефекта исходников и не доказательство работоспособности.
- Не делать blind rerun и не менять workflow/actions версии без доступной диагностики. Нужен владелец repo/org для проверки Actions runner availability, billing/usage/permissions и/или контролируемый disposable runner с полными логами. Не размещать runner на production VM.
- Последний application-code commit по известной контрольной точке: `d6e866eff5c4fa937b26df3e311b5ab9922fc9b8`, web UI `0.9.0`. Более свежие commits документальные; функциональные изменения приложения после этого SHA не подтверждены.

## Фактический статус приложения
- Web 0.9.0 и backend остаются **UNVERIFIED**: текущая сборка, backend тесты, PostgreSQL integration tests и staging acceptance не подтверждены.
- В интерфейсе статически присутствуют основные операционные разделы, QR scanner, закупки/приёмка/претензии и Projects/BOM. Ограничения этих функций подробно описаны ниже; статический просмотр не является runtime validation.
- QR scanner ищет только среди уже загруженных строк остатков; server-side QR registry/resolver отсутствует.
- Для BOM позиции требуется ручной UUID существующего товара; product catalog API/UI отсутствует.
- Нет полноценного product/location/lot catalog, создания новых transfers в UI с проверенным transit location, recount evidence workflow, offline write queue/conflict handling.
- Runtime backend — WSGI/Gunicorn `QR_Sklad/qr_sklad_runtime`; `Sklad_Proekt/backend` — отдельный FastAPI scaffold, не взаимозаменяемый runtime API.
- Нет SSH к Ubuntu 24.04 VM и не удалось выполнить локальный git clone из этой среды из-за DNS/network ограничения github.com. Нельзя заявлять, что приложение собрано локально, установлено, запущено, staging-tested или deployed.

## Следующие шаги
1. Восстановить достоверное CI исполнение на disposable runner и получить полные логи на точном HEAD; не менять код по догадкам.
2. Исправить только конкретные ошибки из build/test logs, добавить regression tests и повторить на новом SHA.
3. Провести staging acceptance, RBAC/idempotency/security checks, backup/restore и rollback drill.
4. Только затем обсуждать deployment. Production DB, roles/grants, реальные остатки, DNS/firewall/reverse proxy и PR merge остаются за отдельным явным approval + backup/staging gates.

## Безопасность и ограничения
- «Сделай что нужно» разрешает низкорисковую работу в feature branch и документацию, но НЕ разрешает merge PR #14, production migrations/DDL/grants/roles, реальные складские записи, инфраструктурные изменения или deployment.
- Не просить и не коммитить пароли, токены, приватные SSH keys, .env и реальные данные.
- Исторические результаты CI pass на старых SHA не переносить на web 0.9.0.
- После каждого фактического изменения фиксировать точный SHA, CI run IDs и evidence; не смешивать PR HEAD с application-code HEAD.

---

# САМАЯ СВЕЖАЯ КОНТРОЛЬНАЯ ТОЧКА — 13.12.2026, повторная проверка CI на HEAD 84d58b3

Этот блок имеет наивысший приоритет. При продолжении сначала перепроверь GitHub: SHA, PR, runs и доступность runner могут измениться.

## Текущее состояние GitHub
- Репозиторий: `k-sharov-reg-gpt/Project-Systems`.
- Рабочая ветка: `integration/qr-sklad-operational-mvp-2026-12-13`.
- PR #14: OPEN + DRAFT, mergeable=true, НЕ merged. Base: `main`; HEAD на момент проверки: `84d58b3e8f1ca76980c2e4665f05c6eb77ad788d`.
- Последний application-code commit остаётся `d6e866eff5c4fa937b26df3e311b5ab9922fc9b8` (web 0.9.0). Более свежие изменения — документационные; приложение после этого не исправлялось и не собиралось.
- Этот checkpoint добавлен документационным commit `a08652bbd8d82f26f929bfd17037eac29f5d1e31`; текущий branch/PR HEAD после его записи — этот SHA. CI runs, перечисленные ниже, относятся к application/documentation parent HEAD `84d58b3e8f1ca76980c2e4665f05c6eb77ad788d`; поскольку commit меняет только этот Markdown-файл, source code приложения не изменён.
- Свежие PR Actions на HEAD `84d58b3`: web run [#49128800064](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49128800064), backend run [#49128799913](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49128799913) — оба завершились FAILURE.
- Jobs: web job `151126758984`; backend jobs `151126758046` (Python 3.12), `151126758326` (Python 3.11), `151126758356` (Python 3.13), `151126758483` (PostgreSQL 16). Jobs API вернул `steps=null` для всех jobs; значит, шаги сборки/тестов не подтверждены. Эти ответы не дают оснований заявлять о дефекте исходников или об успешном запуске тестов.
- На более ранних runs того же репозитория была явно зафиксирована диагностика `runner_id=0`, пустой `runner_name`, `steps=[]` и завершение до запуска шагов; контролируемый rerun attempt 2 повторил результат. На текущем HEAD 84d58b3 в доступном ответе Jobs API runner metadata отсутствует, поэтому не приписывать свежий failure конкретной причине без новых diagnostics.
- Не выполнять новые blind reruns. Не менять GitHub Actions YAML/action versions наугад. Требуется владелец репозитория/организации: проверить Actions settings, billing/usage limits, hosted runner availability/permissions; альтернативно — выделить отдельный контролируемый self-hosted runner НЕ на production VM.
 
## Статус приложения — честная граница
- Web UI 0.9.0 и backend остаются UNVERIFIED на текущем application commit: нет подтверждённого `npm run build`, pytest, PostgreSQL 16 integration tests или staging acceptance после добавления ProjectsPanel.
- Исторический CI pass на SHA `7204442e60bc4a3b928f5c688dbffe1c5daf4c6f` относится к более раннему коду и не доказывает работоспособность 0.9.0.
- Функциональность, ограничения, API и архитектура описаны ниже в исторических контрольных точках; не объявлять MVP рабочим/production-ready только по статическому просмотру исходников.
- Runtime backend: `QR_Sklad/qr_sklad_runtime` (WSGI/Gunicorn). `Sklad_Proekt/backend` — отдельный FastAPI scaffold, не взаимозаменяемый API runtime.
- Нет прямого SSH к Ubuntu 24.04 VM; локальный clone ранее не удался из-за DNS/network недоступности github.com. Нельзя заявлять, что приложение установлено, запущено, протестировано или развёрнуто на VM.

## Следующие конкретные действия
1. Владелец GitHub репозитория проверяет и восстанавливает GitHub-hosted runner capacity/permissions/billing либо предоставляет контролируемый runner с доступом только к disposable CI среде.
2. На runner выполнить pipeline для точного HEAD и сохранить полный log/artifacts: web `npm install --no-audit --no-fund && npm run build`; backend — команды из `.github/workflows/qr-sklad-backend-tests.yml`, включая PostgreSQL 16 migrations, least-privilege grants и pytest.
3. Если сборка/тесты выявят дефект, исправлять его по фактическому traceback/log, добавить regression test и повторить CI на новом точном SHA. Не делать speculative code/workflow changes.
4. После CI pass выполнить staging acceptance на изолированной disposable/staging DB, проверить RBAC/idempotency/операционные workflows, backup/restore и rollback. Production deployment — отдельный согласованный этап.
5. Продолжать UI пробелы только после тестовой опоры: product/location/lot catalogs, project BOM product lookup, transfer creation с реальным transit location, recount evidence, server-side QR registry/resolver, offline write queue/conflict handling.
6. После каждого изменения обновлять этот универсальный промт, `QR_Sklad/CURRENT_IMPLEMENTATION_STATUS.md`, `QR_Sklad/web/README.md` (если меняются web возможности) и PR #14 description с точными SHA/CI результатами.

## Границы безопасности и разрешений
- Не merge PR #14 и не менять main без отдельного явного разрешения.
- Не выполнять production migrations, менять production roles/grants, реальные складские записи, DNS/firewall/reverse proxy, deployment или production service operations без отдельного подтверждения, staging acceptance и backup/rollback readiness.
- Не просить и не публиковать пароли, tokens, private SSH keys, .env или реальные данные. Не размещать self-hosted runner на production VM автоматически.
- Разрешение «сделай что нужно» покрывает низкорисковую работу в feature branch и документацию, но не отменяет перечисленные production safety gates.

---

## Последняя проверка после обновления документации — HEAD 3938645

- Branch HEAD: `39386453c318e8fcab54d8e53bc92390dc64d1f5`.
- На этом HEAD новые PR Actions runs также завершились failure: backend [#49128765216](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49128765216), web [#49128765252](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49128765252). Jobs API показал runner_id=0, runner_name пустой, steps=0; каждый job завершился примерно за 2 секунды.
- Повторная проверка подтверждает, что runner allocation issue сохраняется даже на текущем HEAD. Исходники приложения и workflow не менялись; это документационные коммиты. Нельзя объявлять приложение исправленным или собранным.

---

## КОНТРОЛЬНАЯ ТОЧКА — 13.12.2026, подтверждён сбой выделения GitHub Actions runner

- Текущая ветка: `integration/qr-sklad-operational-mvp-2026-12-13`; последний известный branch HEAD до этого документационного обновления: `9b4b6e49c5f3da8bad395128edaa03f8e4f8b8f8f4` (проверить свежий HEAD после коммитов ниже). PR #14 открыт, Draft, не merged.
- Установлена более точная причина CI failure: jobs создаются GitHub, но runner не назначается. Для web run [#49123326726, attempt 1](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49123326726) job `151109376277` имел `runner_id=0`, пустой `runner_name`, `steps=[]`; завершился примерно за 2 секунды. Для backend run [#49123326134, attempt 1](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49123326134) аналогично: все четыре jobs без runner и без шагов.
- Выполнен один контролируемый rerun failed jobs для web и backend, чтобы проверить временность сбоя. Attempt 2 снова завершился failure до запуска шагов: web job `151126475707`, backend jobs `151126481469`, `151126481727`, `151126481775`, `151126482110`; у всех `runner_id=0`, пустые runner_name и steps. Логи для jobs не доступны (404 BlobNotFound / logs_url=null).
- Дополнительно push runs на документационных SHA также завершились failure: web [#49125714879](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49125714879), backend [#49125714934](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49125714934) и backend [#49125712599](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49125712599). Job API снова не вернул шаги/логи.
- Вывод: это подтверждённый сбой выделения/запуска GitHub-hosted runner на уровне Actions execution, а не доказанная ошибка приложения. Корректировать TypeScript/Python или менять workflow action versions наугад нельзя. Исправление требует восстановления GitHub Actions runner service/репозитория/организационного лимита либо запуска на доступном self-hosted/controlled runner. Доступа к настройкам биллинга/Actions runner/VM нет.
- Статус приложения остаётся unverified: не выполнены npm build, pytest, PostgreSQL integration tests на доступной среде. Нельзя объявлять приложение рабочим/production-ready.
- Локальный git clone из этой среды невозможен (DNS/network к github.com недоступен); чтение/изменение файлов через GitHub connector работает. Прямого SSH к Ubuntu VM нет.
- Не изменять исходники приложения без подтверждённого тестового дефекта. Следующее действие: восстановить GitHub Actions runner capacity/permissions или предоставить controlled runner; затем выполнить точные команды из workflow и исправить уже обнаруженные ошибки. После успешных проверок выполнить staging acceptance, а production deployment — отдельно и только после согласования.

---

## СВЕЖЕЕ ОБНОВЛЕНИЕ — 13.12.2026, PR HEAD 256e61d (CI повторно проверен)

- Текущий PR #14 HEAD: `256e61d0be27078dc407052ed0ba7067fbe00a0b`; ветка `integration/qr-sklad-operational-mvp-2026-12-13`; PR открыт, Draft, не merged.
- После предыдущей проверки появились новые PR Actions runs на этом точном HEAD: web [#49123326726](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49123326726) и backend [#49123326134](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49123326134). Оба завершились `failure`.
- Jobs API на этот раз возвращает реальные job IDs, но у каждого `steps=null` и `logs_url=null`: web-build job `151109376277`; backend jobs `151109373373` (Python 3.12), `151109373661` (Python 3.11), `151109373669` (Python 3.13), `151109373701` (PostgreSQL 16).
- Прямое получение логов для web job `151109376277` и backend job `151109373373` вернуло HTTP 404 `BlobNotFound`. Значит, новые запуски подтвердили повторяемость failure, но не раскрыли первопричину. Нельзя делать вывод, что это ошибка кода, runner или GitHub platform: доказательств нет.
- Никаких blind reruns и изменений workflow не делалось. Не считать web 0.9.0 или backend validated; успешного build/test evidence на текущем application commit нет.
- Следующее разумное действие: получить runner diagnostics/annotations через доступный GitHub UI/API или запустить тот же pipeline на контролируемом runner; затем зафиксировать точный SHA и полный вывод. Не менять action versions, runner image или pipeline наугад.
- Архитектура и границы доступа без изменений: runtime — `QR_Sklad/qr_sklad_runtime`, FastAPI scaffold — отдельный проект; SSH к Ubuntu VM нет; production/реальные данные не затрагивать.

---

## Дополнение контрольной точки — после документационного HEAD f5e9df8

- PR HEAD после обновления docs: `f5e9df842b40c1222cca52966eb49a56e64c02dc`; application code commit: `d6e866eff5c4fa937b26df3e311b5ab9922fc9b8`; web version: `0.9.0`.
- На последнем документационном HEAD также запустились Actions и оба завершились failure: web [#49123250766](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49123250766), backend [#49123250866](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49123250866). Jobs: web-build и четыре backend job; все failure, steps=null, logs_url=null. Следовательно, это не связано только с новым ProjectsPanel; однако root cause всё ещё не установлена.
- Проверен факт наличия интеграции ProjectsPanel в App.tsx, API-функций проектов/BOM в api.ts и workflow действий accept/reject. Это статическая проверка файлов, НЕ TypeScript build и НЕ runtime test.
- PR остаётся OPEN + DRAFT, не merged; mergeable=true на последнем чтении.
- Не делать новые blind retries. Следующая работа по CI — добыть runner annotations / usable logs / controlled runner. Пока этого нет, не объявлять 0.9.0 validated.

---

# СВЕЖАЯ КОНТРОЛЬНАЯ ТОЧКА — 13.12.2026, PR HEAD d6e866e

Этот блок приоритетнее старых контрольных точек ниже.

- Репозиторий `k-sharov-reg-gpt/Project-Systems`, ветка `integration/qr-sklad-operational-mvp-2026-12-13`.
- PR #14: OPEN, DRAFT, mergeable, НЕ merged: https://github.com/k-sharov-reg-gpt/Project-Systems/pull/14
- Точный application HEAD при проверке: `d6e866eff5c4fa937b26df3e311b5ab9922fc9b8`. После документационных коммитов получить новый HEAD заново.
- Web UI обновлён до `0.9.0`: добавлен раздел ProjectsPanel — список и создание проектов, создание версий планов и BOM, добавление этапов плана, добавление BOM-позиций, просмотр версий и workflow отправки/технической проверки (принять/отклонить)/утверждения по permission scopes.
- API client расширен типизированными методами для существующих runtime routes проектов/планов/BOM. App добавляет вкладку «Проекты» только пользователям с project.* permissions и исправлена маршрутизация пользователей, имеющих только проектные права. Пагинационный cursor не переиспользуется в Projects view.
- BOM позиция требует вручную ввести UUID существующего товара; это временный обход отсутствующего product catalog UI/API. Не вводить случайный UUID. Нет UI удаления/редактирования plan/BOM lines, project demand report, project boxes и replenishment workflows.
- Runtime endpoints проверены в `QR_Sklad/qr_sklad_runtime/api.py`: GET/POST projects, GET project, GET plan/BOM, POST create plan/item, create BOM/line, submit, technical-review, approve. Commands требуют project-specific permissions и Idempotency-Key. Frontend использует существующий helper `command()`.
- Latest CI на exact application HEAD:
  - Push web [#49123143453](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49123143453) FAILURE; backend [#49123143459](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49123143459) FAILURE.
  - PR web [#49123145308](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49123145308) FAILURE; backend [#49123145306](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49123145306) FAILURE.
  - Job API: web-build и четыре backend jobs (Python 3.11/3.12/3.13 + PostgreSQL 16) все failure, но steps=null, logs_url=null; logs unavailable (BlobNotFound в предыдущих fetch). Причина не установлена. Нельзя утверждать, что код прошёл build/test, или что причиной точно runner outage.
- Workflow definitions: ubuntu-latest, checkout/setup actions v7, backend PostgreSQL 16, web Node 22.14.0. Не менять версии/config наугад.
- Предыдущий 0.8.1 code CI также не был подтверждён. Исторический pass на SHA 7204442 не подтверждает 0.9.0.
- Runtime: WSGI/Gunicorn `QR_Sklad/qr_sklad_runtime`; FastAPI `Sklad_Proekt/backend` — отдельный scaffold.
- VM Ubuntu 24.04 не подключена, SSH/deployment недоступны. Production DB/roles/grants, реальные складские операции, DNS/firewall/reverse proxy не трогались.

## Следующие шаги
1. Сначала добиться достоверных Actions logs/runner diagnostics или воспроизводимого тестового запуска; не менять workflow вслепую. Пока CI не даёт steps/logs — явно считать web 0.9.0 unverified.
2. Выполнить локальный/контролируемый build `npm ci && npm run build` и backend tests на изолированной среде с PostgreSQL 16, но только когда доступ к репозиторию/runner реально предоставлен. Зафиксировать точный SHA и полный вывод.
3. Исправить ошибки TypeScript/build, если выявлены, затем покрыть ProjectsPanel API workflows tests (RBAC, idempotency, review accept/reject, invalid UUID/product).
4. Добавить безопасный каталог product lookup (backend route + permissions + search UI) прежде чем убирать ручной UUID в BOM. Затем location/lot catalogs CRUD.
5. Добавить edit/delete для draft plan/BOM lines, project demand view, project boxes and replenishment UI по реальным API.
6. Transfer creation UI только при наличии доверенного каталога active locations и transit location ID.
7. Затем recount evidence, server-side QR registry/resolver, offline write queue/conflict handling, staging/e2e/security/load, backup/restore/PITR, rollback drill.
8. После каждой работы обновлять этот промт, `QR_Sklad/CURRENT_IMPLEMENTATION_STATUS.md`, `QR_Sklad/web/README.md` и PR description с exact SHA/CI.

## Ограничения
- Доступен GitHub connector, прямого SSH/terminal доступа к Ubuntu VM нет.
- Не заявлять, что код собран/запущен/развёрнут/проверен на VM без evidence.
- Не просить/публиковать пароли, tokens, private keys, .env, реальные данные.
- Не выполнять production migrations, role/grant changes, реальные складские операции, DNS/firewall/reverse proxy, merge PR или deployment без отдельного подтверждения.
- Не путать `QR_Sklad/qr_sklad_runtime` и `Sklad_Proekt/backend`.

---

# СВЕЖАЯ КОНТРОЛЬНАЯ ТОЧКА — 13.12.2026, PR HEAD 7ba0f7d

Использовать этот блок первым; старые блоки ниже являются историей.

- Репозиторий `k-sharov-reg-gpt/Project-Systems`, ветка `integration/qr-sklad-operational-mvp-2026-12-13`.
- PR #14: OPEN + DRAFT, mergeable, НЕ merged: https://github.com/k-sharov-reg-gpt/Project-Systems/pull/14
- Проверенный HEAD до текущего обновления документации: `7ba0f7d38fa03d9218c5d213cc6f060412c13980`. После обновления статус/README/этого файла получить новый HEAD заново через GitHub.
- Последние Actions на HEAD 7ba0f7d: backend [#49122229940](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49122229940) FAILURE; web [#49122229935](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49122229935) FAILURE. 4 backend jobs и web-build все failure; steps пустые, logs BlobNotFound. Причина НЕ установлена; не объявлять pass, code failure или runner outage без evidence.
- Workflow: ubuntu-latest; checkout/setup actions v7; backend PostgreSQL 16; web Node 22.14.0. Не менять CI versions наугад.
- Read-only API audit: runtime GET/POST `/v1/projects`, GET demand/project/plan/BOM и POST-команды plan/BOM уже существуют. Transfer POST существует, permission `transfer.manage`, payload source_location_id/destination_location_id/transit_location_id/lines. Transit ID должен быть реальным серверным transit location. Runtime GET endpoints для каталога товаров/локаций/партий не обнаружены. Поэтому проектный/BOM UI имеет backend основу; catalog CRUD требует сначала API; transfer create UI зависит от доверенного location catalog/transit ID.
- Web UI 0.8.1: procurement panel (requests, approval, PO, partial/full receipts, known lots, claims); QR scanner 0.6.0 ищет только в уже загруженных остатках, не server resolver/registry.
- Runtime — WSGI/Gunicorn `QR_Sklad/qr_sklad_runtime`; FastAPI в `Sklad_Proekt/backend` отдельный scaffold.
- VM Ubuntu 24.04 не подключена, SSH отсутствует, deployment не выполнялся. Не просить секреты в чате.
- Не выполнять production migrations/roles/grants, реальные складские операции, DNS/firewall/reverse proxy, merge PR, deployment без отдельного подтверждения.

## Порядок работы
1. Проверить свежий PR HEAD и Actions runs после документационных коммитов. Получить job details/steps/logs; если logs unavailable, зафиксировать блокер, не бесконечно повторять retry.
2. Если GitHub runner недоступен, предложить контролируемый runner на отдельной машине/среде после согласования владельцем; не размещать runner на production VM автоматически.
3. После реального CI pass — разработать UI projects/plans/BOM по фактическим API-контрактам и permissions, затем тесты.
4. Для transfers — сначала подтверждённый endpoint/источник активных locations и transit ID; никогда не угадывать.
5. Для catalog CRUD — добавить runtime API + schema validation + RBAC + audit + tests, затем web UI; не делать физическое удаление проведённых сущностей.
6. Затем recount evidence/independent verification, QR registry/resolver, offline queue/conflict handling.
7. Далее staging/e2e/security/load, backup/restore/PITR, rollback drill, deployment runbook.
8. После каждой работы обновить `QR_Sklad/CURRENT_IMPLEMENTATION_STATUS.md`, `QR_Sklad/web/README.md` если затронуты ограничения, этот универсальный промт и PR description; указать exact SHA/CI.

## Ограничения
- Доступен GitHub connector, прямого SSH/terminal доступа к Ubuntu VM нет.
- Не заявлять, что код собран/запущен/развёрнут/проверен на VM без фактического evidence.
- Не запрашивать/публиковать пароли, токены, private keys, .env, реальные данные.
- Не выполнять production migrations, role/grant changes, реальные складские операции, инфраструктурные изменения, merge PR без отдельного подтверждения.
- Не использовать git reset/clean/pull; любые команды на VM только read-only до согласования.
- Не путать `QR_Sklad/qr_sklad_runtime` и `Sklad_Proekt/backend`.

---

# СВЕЖАЯ КОНТРОЛЬНАЯ ТОЧКА — 13.12.2026, HEAD 879b9cf3

Считать этот блок самым свежим и приоритетным над всеми историческими записями ниже.

- Репозиторий: `k-sharov-reg-gpt/Project-Systems`.
- Ветка: `integration/qr-sklad-operational-mvp-2026-12-13`.
- PR #14: Open + Draft + mergeable, НЕ merged: https://github.com/k-sharov-reg-gpt/Project-Systems/pull/14
- Проверенный HEAD: `879b9cf3f61d723f972c04cdc689d99f7349b9bc`.
- Web UI: 0.8.1. Procurement UI: заявки/строки/согласование/PO/частичная и полная приёмка/выбор существующей партии того же товара/претензии. QR scanner 0.6.0 только ищет по уже загруженным остаткам; server QR registry/resolver отсутствует.
- Актуальные Actions на exact HEAD: web run [#49121727107](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49121727107) — failure; backend run [#49121727123](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49121727123) — failure.
- Web job `web-build` и четыре backend jobs (Python 3.11/3.12/3.13 и PostgreSQL 16) завершились failure. Jobs API возвращает `steps=null`, `logs_url=null`; попытка получить job logs для всех пяти jobs возвращает BlobNotFound. Следовательно, точная причина пока НЕ установлена. Не утверждать ни CI pass, ни подтверждённую ошибку исходников, ни доказанный сбой runner/платформы.
- Workflow-файлы проверены: `.github/workflows/qr-sklad-web.yml`, `.github/workflows/qr-sklad-backend-tests.yml`, `.github/workflows/qr-sklad-backend-catalog.yml`, `.github/workflows/qr-sklad-tests.yml`, `.github/workflows/qr-sklad-staging-verification.yml`. В основных web/backend workflows используются `ubuntu-latest`, checkout/setup actions, backend PostgreSQL service. Не менять версии actions или CI конфигурацию без диагностического основания.
- Ранее успешные CI результаты на SHA `7204442e60bc4a3b928f5c688dbffe1c5daf4c6f` подтверждают только более старую версию, не 0.8.1.
- Runtime приложения: WSGI/Gunicorn `QR_Sklad/qr_sklad_runtime`. `Sklad_Proekt/backend` — отдельный FastAPI scaffold, не runtime API приложения.
- Функциональные пробелы: catalog CRUD товаров/локаций/партий; создание перемещений (только после проверки точного backend-контракта и доверенного transit location); UI projects/plans/BOM; recount evidence/independent verification; server QR registry/resolver; offline write queue/conflict handling; затем staging/e2e/security/load, backup/restore/PITR и rollback drill.
- Ubuntu 24.04 VM не подключена, SSH недоступен. Deployment не выполнялся. Не просить секреты в чате.
- Не выполнять production migrations, менять production DB roles/grants, реальные складские данные, DNS/firewall/reverse proxy, не объединять PR и не менять другие PR без отдельного подтверждения.

## Следующие действия — безопасный порядок

1. Получить доступные диагностические сведения по GitHub Actions: workflow run details, runner/queue annotations, checks/statuses и доступность hosted runner. Если GitHub не предоставляет logs/steps, явно зафиксировать блокер и предложить пользователю проверить Actions service/runner availability в GitHub UI; не выдавать повторный retry за исправление.
2. Для воспроизводимости добавить/использовать локальный запуск тех же проверок на контролируемой машине или self-hosted runner только после явного выбора владельцем инфраструктуры. Не подключать self-hosted runner к production хосту автоматически.
3. Когда появится реальный результат TypeScript build и backend PostgreSQL tests на exact HEAD, исправлять конкретные ошибки, а не угадывать по status=failure.
4. После зелёных проверок — read-only аудит catalog API/RBAC, затем CRUD без физического удаления проведённых сущностей; далее transfer create с проверенным transit location, projects/BOM, recount evidence, QR resolver, offline queue.
5. Обновлять статус и этот промт после каждого фактически проверенного изменения; указывать exact SHA и ссылки на CI.

## Жёсткие ограничения доступа и безопасности

- GitHub доступен через connector; прямого SSH/terminal доступа к Ubuntu VM нет.
- Не заявлять, что приложение собрано, запущено, развёрнуто или протестировано на VM без фактического подтверждения.
- Не выводить/запрашивать пароли, токены, private keys, содержимое .env или реальные данные.
- Не выполнять production миграции, role/grant changes, реальные складские операции, DNS/firewall/reverse proxy, merge PR без отдельного подтверждения.
- Любые команды диагностики на VM должны быть read-only и не раскрывать секреты. Не выполнять git reset/clean/pull.
- Старые контрольные точки ниже — исторический контекст; при расхождении этот свежий блок имеет приоритет.

---

# ОБНОВЛЕНИЕ УНИВЕРСАЛЬНОГО ПРОМТА — 13.12.2026, CI RETRY

Считать этот блок самым свежим. Сначала получить актуальный PR #14 HEAD и runs; HEAD ниже указан как SHA непосредственно перед этой записью, потому что сама запись создаёт новый docs-коммит.

- PR #14 Open + Draft, mergeable, не объединён. Ветка `integration/qr-sklad-operational-mvp-2026-12-13`.
- HEAD перед этим обновлением промта: `98bac326b327e503486843e9d8e6e0e1922bf9ee` (включает актуальную запись в `QR_Sklad/CURRENT_IMPLEMENTATION_STATUS.md`).
- Web UI 0.8.1; закупочный UI включает заявки, согласование, PO, приёмку, выбор известной партии того же товара, претензии. Каталог новых товаров/локаций/партий не реализован.
- README 0.8.1 ограничения скорректированы; старое неверное описание закупок как отсутствующей функции исправлено.
- CI на предыдущем code/docs SHA `dccec22ccd4a33bdb01ad99be99ee7840d61b0cc`: backend #49120880471 и web #49120880466 failure; повторные попытки также failure без job steps.
- CI на docs HEAD `2187a219bd313abf0d9e1f9a2a2f9cb389216554`: backend [#49121588912](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49121588912) attempt 2 failure, все jobs `steps=null`; web [#49121588951](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49121588951) attempt 2 failure. Runner metadata отсутствуют, ранее скачивание logs вернуло BlobNotFound. Причина не установлена. Никаких успешных build/test результатов для 0.8.1 нет.
- Факт: повторный запуск failed jobs через GitHub Actions API не исправил ситуацию. Следующее действие — получить действующий runner/CI или выполнить проверки на контролируемом runner. Не маскировать инфраструктурный failure под pass.
- `QR_Sklad/CURRENT_IMPLEMENTATION_STATUS.md` содержит эту CI контрольную точку (коммит `98bac326b327e503486843e9d8e6e0e1922bf9ee`).
- Функциональные пробелы: CRUD каталога, UI создания transfer, projects/plans/BOM, recount evidence, server-side QR registration/resolver, offline write queue; затем staging/e2e/security, backup/restore, rollback.
- Runtime — `QR_Sklad/qr_sklad_runtime` (WSGI/Gunicorn), не FastAPI scaffold в `Sklad_Proekt/backend`.
- VM Ubuntu 24.04 не подключена, SSH недоступен, deployment не выполнялся. Не просить секреты в чате. Не выполнять production migrations/grants/role changes, реальные складские операции, DNS/firewall/reverse proxy или merge PR без отдельного разрешения.
- Порядок продолжения: (1) достоверный CI/build evidence; (2) изучить реальные catalog endpoints и RBAC, затем UI CRUD без физического удаления проведённых сущностей; (3) transfer create только с подтверждённым server-supplied transit location, не угадывать его; (4) projects/BOM; (5) QR registry/resolver; (6) offline queue; (7) staging acceptance и deployment runbook.

---

# СВЕЖЕЕ СОСТОЯНИЕ НА 13.12.2026 — ПЕРЕЧИТАТЬ ПЕРВЫМ

Эта запись новее нижележащих исторических контрольных точек и имеет над ними приоритет.

- Repo: `k-sharov-reg-gpt/Project-Systems`.
- Branch: `integration/qr-sklad-operational-mvp-2026-12-13`.
- PR #14: Open + Draft, mergeable, НЕ merged: https://github.com/k-sharov-reg-gpt/Project-Systems/pull/14
- HEAD на момент этой записи: `f90344fe5b182784af4256f1d0b0cc8f5cebd11e`.
- Web UI version: `0.8.1`.
- Функции закупок UI: заявки, строки, согласование/отклонение, создание/утверждение PO, частичная/полная приёмка, выбор известной партии того же товара, претензии. Каталоги товаров/локаций/новых партий не реализованы.
- README исправлен: ранее внизу оставался ошибочный текст 0.7.0 о том, что приёмка PO и претензии отсутствуют. Актуальный README теперь описывает границы 0.8.1.
- `QR_Sklad/CURRENT_IMPLEMENTATION_STATUS.md` дополнен актуальной контрольной точкой и результатом CI.
- Последний backend workflow #49120880471 и web workflow #49120880466 на SHA `dccec22ccd4a33bdb01ad99be99ee7840d61b0cc` завершились failure. Повторный запуск failed jobs (attempt 2) также failure; jobs API вернул `steps=null`, runner details отсутствуют, logs недоступны (BlobNotFound). Это НЕ доказывает ошибку исходников и НЕ является успешной проверкой. Не заявлять, что CI pass.
- Проверки актуального SHA после документационных коммитов ещё не завершены/не подтверждены. Следующий шаг: проверить новые workflow runs; если снова нет runner/steps — организовать реальный build на контролируемом runner или устранить GitHub Actions инфраструктурную проблему, затем продолжать разработку.
- Оставшиеся UI блоки: product/location/lot catalog; создание новых transfers; projects/plans/BOM; recount evidence; server-side QR registration/resolution; offline write queue; полная staging/e2e/security/backup/restore/rollback проверка.
- Runtime backend: `QR_Sklad/qr_sklad_runtime` (WSGI/Gunicorn), НЕ FastAPI skeleton в `Sklad_Proekt/backend`.
- Ubuntu 24.04 VM не подключена, SSH-доступа нет; production deployment не выполнен. Не просить секреты в чате. Не выполнять production migrations/grants/role changes, real stock writes, DNS/firewall/reverse proxy changes, PR merge без отдельного явного разрешения.
- Приоритет ближайших задач: (1) восстановить достоверный CI/build evidence на точном HEAD; (2) продолжить catalog API/UI только после изучения существующих contracts/RBAC; (3) transfer create UI только если можно надёжно выбрать source/destination/transit из настоящих backend contracts; не угадывать transit location; (4) projects/BOM UI; (5) QR resolver/registry и offline queue.

---

# ГЛАВНЫЙ АКТУАЛЬНЫЙ БЛОК — ПРОДОЛЖЕНИЕ РАЗРАБОТКИ QR-СКЛАДА (13.12.2026)

Этот блок имеет приоритет над всеми историческими статусами и планами ниже. Исторические сведения не удалены намеренно, но могут быть устаревшими. При каждом запуске заново сверяй GitHub, ветку, PR, CI и доступность сервера.

## Цель владельца проекта
Пользователь прямо поручил: «делай что нужно и вернись с полноценным приложением и обнови универсальный промт». Продолжай безопасную разработку в репозитории без повторного согласования каждого низкорискового изменения. Не подменяй готовность перечнем планов: вноси изменения, тестируй, фиксируй ограничения и доводи до рабочего состояния. При этом это поручение НЕ разрешает сливать PR, применять миграции к production, изменять production grants/roles, реальные остатки, DNS, firewall, Nginx или секреты без отдельного явного согласия и проверки staging/backup.



### Обновление после 0.8.1 (13.12.2026)
- UI version 0.8.1; приёмка поддерживает выбор известной партии из stock rows того же товара. Новый lot/product/location CRUD отсутствует.
- Последний проверенный PR HEAD: `8272cf9eabbd6436ebf83202dd1418054c113996`; PR #14 Open + Draft, mergeable.
- CI backend #49120801764 и web #49120801754 — failure без runner и без steps. Build/test result не получен; следующий шаг — восстановить доступность GitHub Actions runners или запустить эквивалентные проверки на контролируемом runner.
- Deployment на Ubuntu не выполнялся; SSH-доступа нет.

### Точная контрольная точка после версии 0.8.0 (13.12.2026)
- PR #14: Open + Draft, mergeable; текущий HEAD `2b49b7715ccd24a2498794c8f3cdc289cc21abf2`; последний кодовый коммит UI `5a7688fe45f2008592784cad375c53e6f3af84e5`.
- Версия web UI: 0.8.1. Закупочный цикл UI включает заявки, согласование, PO, частичную приёмку, известные партии и претензии. Кодовые контракты сверены с существующими backend endpoints, но фактический build на этой версии не подтверждён.
- CI для `5a7688f` завершился failure без runner и steps (backend #49120477972, web #49120477976); трактовать как непроверенный статус, не как pass. Повторно проверить Actions/runner перед дальнейшими выводами.
- Универсальный промт обновлён в этом файле; изменения сохранены отдельным коммитом `2b49b771`.
- VM не подключена по SSH; production deployment не выполнялся и состояние сервера не проверено.

## Фактическая GitHub-точка на момент этого дополнения
- Репозиторий: https://github.com/k-sharov-reg-gpt/Project-Systems
- Основная ветка: `main`.
- Рабочая интеграционная ветка: `integration/qr-sklad-operational-mvp-2026-12-13`.
- PR #14: https://github.com/k-sharov-reg-gpt/Project-Systems/pull/14 — Open, Draft, mergeable; НЕ объединён.
- Последний HEAD на момент последней проверки: `8272cf9eabbd6436ebf83202dd1418054c113996`; последний кодовый коммит web UI: `fad10a3ffaf1e50c19523e44bc339c5c5f979ebe`. После новых изменений обязательно перепроверить HEAD через GitHub.
- Исходные PR #2, #9, #10, #11, #13 не объединять и не изменять автоматически.
- Backend runtime entrypoint — `QR_Sklad/qr_sklad_runtime` (WSGI/Gunicorn). `Sklad_Proekt/backend` — отдельный FastAPI foundation/scaffold, не взаимозаменяемый API entrypoint интеграционной версии.
- Миграции QR_Sklad: `QR_Sklad/db/migrations/0001_initial_schema.sql` … `0035_inventory_scoped_risk_rules.sql`. Перед любым запуском проверить migration chain и целевую БД; не считать legacy Alembic в Sklad_Proekt эквивалентом этого runtime.

## Последняя проверенная функциональность web UI
- 0.6.0: браузерный QR-сканер, который ищет только в уже загруженных строках остатков; не server-side QR resolver и не запись в склад.
- 0.7.0: заявки закупок, строки, согласование/отклонение, создание и утверждение PO, создание поставщиков.
- 0.8.0: просмотр заказа и истории приёмок; частичная/полная приёмка по строкам; принятое количество создаёт stock event, расхождения создают претензии; UI списка и разрешения претензий.
- Последние затронутые файлы: `QR_Sklad/web/src/ProcurementPanel.tsx`, `QR_Sklad/web/src/api.ts`, `QR_Sklad/web/src/version.ts`, `QR_Sklad/web/README.md`, `QR_Sklad/web/ACCEPTANCE_CHECKLIST.md`, `QR_Sklad/CURRENT_IMPLEMENTATION_STATUS.md`.
- Серверные маршруты для приёмки/претензий уже существовали: `POST /v1/purchase-orders/{id}/receipts`, `GET /v1/purchase-claims`, `POST /v1/purchase-claims/{id}/resolve`; UI должен использовать именно эти контракты, не придумывать новые.
- Приёмка закупки: accepted quantity увеличивает остатки, received quantity обновляет факт поставки; расхождение требует причины и автоматически создаёт претензию. Не создавать складские остатки обходным способом.

## CI и качество — важное состояние
- Для SHA `6987c1255fb664e821df6e1822db0239d18512b6` backend и web GitHub Actions завершились success (backend #49119769640, web #49119775294). Это подтверждает предыдущую версию до UI приёмки 0.8.0, не текущий HEAD.
- Для последующих коммитов (`e2e17ef`, `6a46e67`, `5a7688f`) GitHub Actions завершились failure через 2–4 секунды, все jobs имели пустые `steps` и пустой `runner_name`. Это не показывает ошибку компиляции/тестов, но CI остаётся красным и функциональность не проверена. Вероятна инфраструктурная проблема GitHub Actions runner; не объявляй CI успешным и не списывай failure на инфраструктуру без повторной проверки.
- После каждого набора изменений проверить workflow runs для точного HEAD. Если снова failure без runner/steps — записать инфраструктурную блокировку; использовать локальную/альтернативную проверку, если она реально доступна, но не выдумывать её результат.
- Не публиковать статус «готово» пока итоговый TypeScript build, backend PostgreSQL tests и staging acceptance не подтверждены.

## Следующие задачи — выполнять по приоритету
1. Проверить и завершить web UI закупок 0.8.0: TypeScript типы должны точно соответствовать JSON GET /v1/purchase-orders/{id}; проверить запись приёмки с несколькими строками, zero accepted, partial receipt, обязательные location/reason, претензии; исправлять реальные ошибки CI.
2. Полный справочник товаров/локаций/партий: изучить существующие таблицы, permissions, SQL функции и API; затем реализовать CRUD/деактивацию только по существующим безопасным контрактам, не вводить произвольное редактирование проведённых фактов. Справочники не удалять физически.
3. Создание новых перемещений в UI: использовать существующий `POST /v1/transfers`, endpoint добавления строк, dispatch/receive/cancel contracts. Сначала найти реальные GET contracts для locations/transit, не угадывать transit location и не брать случайные адреса.
4. UI проектов/планов/BOM: backend уже имеет `/v1/projects`, plan versions/items, BOM versions/lines и review/approve endpoints. Реализовать клиент по точным GET/POST contracts, permission gates и workflow statuses.
5. Инвентаризация: повторный пересчёт с обязательной причиной, история ревизий, evidence uploads и независимое решение — только после изучения backend contracts; не ослаблять серверные review/evidence guards.
6. QR: спроектировать/подключить защищённый resolver и регистрацию меток к существующим location/product entities; QR ячейки обозначает адрес хранения, а не содержимое. Не допускать дублирования active QR.
7. После UI: интеграционные и e2e проверки, PWA, production build, staging runbook, backup/restore drill, least-privilege runtime role, HTTPS/Nginx, наблюдаемость.
8. Deployment на Ubuntu 24.04 — только после staging. Из этой среды нет SSH-доступа к VM. Не утверждать, что приложение установлено/запущено на сервере. Не просить пароли, приватные ключи или токены в чате. Подготовить безопасный runbook/скрипты; пользователь должен выполнить команды на VM либо подключить контролируемый self-hosted runner.

## Обязательные правила работы
- Сначала read-only аудит текущего состояния, затем небольшие изменения в интеграционной ветке; использовать свежие SHA для update_file.
- Не изменять main и не сливать PR #14 без отдельного явного разрешения.
- Не выводить и не коммитить .env, секреты, токены, пользовательские данные, дампы и реальные складские данные.
- Не запускать migration/DDL/grants/role changes на production; тестировать на disposable PostgreSQL 16/staging.
- Все записи должны использовать существующие idempotency/transaction/audit механизмы; серверные permissions обязательны, frontend hiding — только UX.
- Decimal/Numeric, не float; immutable posted movements; компенсация вместо изменения фактов; deny-by-default; не обходить RBAC.
- Не заявлять о завершении функции, пока не подтверждены API contract, UI flow, тесты, permission cases и ошибки.
- В каждом обновлении промта фиксировать проверяемый SHA, PR status, точные CI результаты, реализованные сценарии, оставшиеся ограничения и один следующий шаг. Исторические блоки ниже не удалять, но помечать новым фактическим статусом.

---

# АКТУАЛЬНОЕ ДОПОЛНЕНИЕ: BACKEND FOUNDATION И GIT (13.12.2026)

Этот блок имеет приоритет над более ранними сведениями о состоянии Git/backend. Статусы PR и веток динамичны: при каждом новом чате перепроверяй их на GitHub, не считай записанный ниже статус вечным.

## GitHub на момент обновления
- Репозиторий: `k-sharov-reg-gpt/Project-Systems`; основная ветка: `main`.
- PR #6 — [Add QR warehouse backend foundation](https://github.com/k-sharov-reg-gpt/Project-Systems/pull/6).
- Ветка PR: `feature/backend-foundation-2026-12-13`.
- Коммит PR: `e6e9187ff526ec0dc669e9bad5150ca59d11a5cd`.
- PR #6 объединён в `main` методом squash; merge commit: `0748a0efedb1f1ece4486ecd830d0ff3ab0fb2ae`.
- В PR 18 файлов, +368 строк.
- Для commit PR #6 запусков GitHub Actions с событием `pull_request` на момент проверки не найдено. Не утверждать, что CI прошёл; локальные проверки перечислены в описании PR.
- Документальное обновление выполняется отдельной веткой/PR; не добавлять его в PR #6.

## Backend foundation — фактический состав PR #6
- `Sklad_Proekt/backend/app/main.py`: FastAPI-приложение QR-Склад API, маршрут `GET /health`.
- `app/core/config.py`: Pydantic Settings, корневой `Sklad_Proekt/.env`, пароль через `SecretStr`, URL через SQLAlchemy `URL.create`.
- `app/db/base.py`: DeclarativeBase; `app/db/session.py`: engine, SessionLocal, dependency `get_db`.
- `Sklad_Proekt/alembic.ini`, `backend/alembic/env.py`, шаблон и README.
- `Sklad_Proekt/.env.example` содержит только примерные значения; настоящий `.env` не коммитить и не выводить.
- `backend/requirements.txt` фиксирует версии зависимостей.
- ORM-модели предметной области отсутствуют; `app/models/__init__.py` пустой; каталог Alembic versions пуст.
- PR #6 не содержит DDL, таблиц, initial migration, auth/RBAC enforcement, складских бизнес-процессов или интеграции МойСклад.

## Проверки PR #6
Локально подтверждены: compileall; 7 тестов каталога прав; `pip check`; импорт настроек с тестовым паролем и маскирование пароля в URL; импорт FastAPI и наличие `/health`; `git diff --cached --check`. Эти результаты не заменяют CI.

## Правила работы с Git и сервером
- Исходная рабочая копия `~/Project-Systems` остаётся грязной/с локальными данными. Не выполнять в ней pull, reset, clean, checkout поверх изменений и не удалять неизвестные файлы.
- Для изменений использовать отдельные worktree и feature-ветки от актуального `origin/main`; сначала read-only аудит статуса и базы ветки.
- Не включать в Git `.env`, резервные копии, pyc, виртуальные окружения, логи и пользовательские данные.
- Перед коммитом проверять staged diff, `git diff --cached --check`, список файлов и отсутствие секретов. Не коммитить/не отправлять без согласования пользователя; не объединять PR без отдельного разрешения.
- PR #6 объединён отдельно; PR #7 содержит только документационные изменения.

## Ближайшая последовательность
1. PR #6 объединён в `main`; после слияния документационного PR проверить актуальное состояние main и сервера.
2. Продолжить закрытие открытых бизнес-решений §53, §56 и §59, включая scope, submit/confirm/post, полномочия и доказательства, transit-модель и аудит.
3. Только после согласования логической модели и явного разрешения переходить к ORM/DDL/миграциям.
4. Интеграцию МойСклад проектировать как отдельный модуль/адаптер; ядро и операции QR-Склад должны сохранять автономность при недоступности внешней системы.

---
# АКТУАЛЬНОЕ ДОПОЛНЕНИЕ И ПРИОРИТЕТЫ (13.12.2026)

Этот блок имеет приоритет над всеми более ранними и противоречащими ему сведениями ниже. При каждом новом чате сначала сверяйся с фактическим состоянием GitHub и сервера.

## Актуальный репозиторий и рабочая среда
- Единственный актуальный репозиторий: https://github.com/k-sharov-reg-gpt/Project-Systems
- Полное имя: `k-sharov-reg-gpt/Project-Systems`.
- Рабочая папка Ubuntu: `~/Project-Systems/Sklad_Proekt`.
- Основная ветка: `main`.
- Не используй старый репозиторий `marketplace-cards-` и ссылки на него как источник текущего состояния QR-Склада.
- Не считай этот документ заменой фактической проверки файлов, Git и сервера.

## Обязательная контрольная точка при старте нового чата
До изменений выполни короткий read-only аудит небольшими группами команд:
1. `pwd`, структура каталогов и наличие ключевых файлов;
2. `git branch --show-current`, `git status --short`, локальный и удалённый commit; неизвестные untracked-файлы не удалять и не добавлять автоматически;
3. версии Ubuntu, Python, виртуального окружения и зависимостей;
4. состояние PostgreSQL и безопасное подключение прикладной роли;
5. конфигурация FastAPI, SQLAlchemy, Alembic, frontend, PWA и Nginx;
6. тесты, GitHub Actions и журналы — если это относится к текущему этапу;
7. актуальные проектные документы и код на GitHub.
Не проси пароль, токен, приватный ключ или значения переменных окружения. Не выводи содержимое `.env`. Для проверки показывай только наличие файла, права доступа и имена переменных без значений.

После аудита составь статус-таблицу со статусами: подтверждено, частично, не выполнено, проверить, заблокировано. Для каждого статуса укажи фактическое подтверждение. Затем назови текущий этап, незавершённые задачи, риски и ровно один ближайший шаг. Свежие результаты команд и фактические файлы имеют приоритет над этим документом и историей чата. Не объявляй действие завершённым без проверки.

## Подтверждённое состояние на 13.12.2026

### Сервер, PostgreSQL и секреты
- Ubuntu Server 24.04.5 LTS; пользователь `qradmin`; hostname `qr-sklad-server`.
- PostgreSQL 16.16; кластер `16/main` online на порту 5432.
- Роль `qr_sklad_app` создана с ограниченными правами; пароль установлен интерактивно и не должен попадать в чат, логи, команды с открытым текстом или GitHub.
- База `qr_sklad` создана, владелец `qr_sklad_app`, UTF8.
- Подключение SQLAlchemy и TCP-подключение прикладной роли к БД ранее проверены успешно.
- Файл `.env` находится в корне `Sklad_Proekt`, права доступа ранее подтверждены как `600`; `.env` игнорируется Git (проверено через `git check-ignore -v .env`). Значения не выводить.
- Не переустанавливать PostgreSQL и не открывать его наружу без отдельного согласования.

### Python и backend
- Python 3.12.3; виртуальное окружение: `Sklad_Proekt/.venv`. После нового SSH-входа активировать: `source .venv/bin/activate`.
- Проверены импорты: FastAPI 0.168.0, Uvicorn 0.56.0, SQLAlchemy 2.1.10, Alembic 1.20.1, Psycopg 3.3.10, Pydantic Settings 2.16.4.
- Backend находится в `backend/`; базовые пакеты app, core, db, models, schemas, services и api созданы.
- `backend/app/core/config.py` читает настройки из корневого `.env`, пароль представлен через `SecretStr`, URL создаётся через SQLAlchemy `URL.create`.
- `backend/app/db/base.py` содержит SQLAlchemy `DeclarativeBase` класс `Base`.
- `backend/app/db/session.py` создаёт engine и `SessionLocal`.
- `backend/app/main.py` содержит FastAPI-приложение и `GET /health`.
- `python -m compileall -q backend/app` прошёл; Uvicorn запускался, `/health` вернул HTTP 200 и `{"status":"ok"}`. Затем сервер штатно остановлен.
- `backend/app/models/__init__.py` пустой; ORM-модели предметной области ещё не созданы.
- Frontend React/TypeScript, PWA, Nginx и production-развёртывание пока не подтверждены.

### Alembic и состояние базы
- Alembic 1.20.1 установлен.
- Выполнен `alembic init backend/alembic`. Конфигурация создана в корне: `Sklad_Proekt/alembic.ini`; скрипты — в `backend/alembic/`, версии — в `backend/alembic/versions/`.
- `backend/alembic/env.py` адаптирован: импортирует настройки из `app.core.config`, базовый класс `Base` и пакет `app.models`; подключение берёт из `settings.database_url`, не из URL с паролем в ini. Синтаксис проверен через `python -m py_compile backend/alembic/env.py`.
- Оригинальный файл сохранён как `backend/alembic/env.py.backup`; не удалять до отдельной проверки.
- `alembic current` подключился к PostgreSQL и определил `PostgresqlImpl`; активная ревизия ещё не создана.
- В PostgreSQL в пользовательских схемах таблиц нет (запрос к `pg_tables` вернул 0 строк).
- `Base.metadata` пока содержит 0 таблиц. Это ожидаемо, поскольку ORM-модели ещё не написаны.
- Первая ревизия и `alembic upgrade` НЕ выполнялись. Не создавать пустую initial migration и не применять миграции до согласования физической схемы.
- В `db/migrations` существует только старый `0012_provider_scoped_outbox.sql`, предполагающий миграции 0001–0011, которых в текущем каталоге нет. Не запускать его и не смешивать с Alembic. Сохранять без изменений.

### Git и локальные изменения
- На последней проверке из `Sklad_Proekt` ветка была `main`.
- Последний показанный `git status --short`: `M Promt_dlya_novogo_chata_QR_Sklad.md`, `?? ../.gitignore`, `?? Promt_dlya_novogo_chata_QR_Sklad.md.backup-before-github-update`, `?? backend/`.
- Это снимок на момент последней проверки, а не гарантия текущего состояния. Перед синхронизацией снова проверить Git status.
- Не удалять и не перезаписывать резервную копию промта, локальные изменения, неизвестные untracked-пути или файлы backend.
- Не выполнять `git reset --hard`, `git clean`, принудительный pull или автоматический commit.
- Не коммитить и не отправлять код без явного согласования пользователя. Для обновления документа на GitHub сначала получить свежий SHA, записывать только целевой документ, затем повторно прочитать его и проверить результат.

## Архитектура и правила предметной области
Согласованный стек: FastAPI, PostgreSQL 16, SQLAlchemy, Alembic, React + TypeScript, PWA, Nginx. Не менять без обсуждения.
- Неизменяемый журнал складских движений — источник истины; `stock_balances` — пересчитываемая проекция, не редактируется вручную.
- Операция, строки, движения, резервы, аудит, обновление проекции и outbox в одной транзакции, когда относятся к одному бизнес-действию.
- Количества — Decimal/Numeric, не float; единица измерения обязательна; движения положительные, направление задаётся типом и местом-источником/назначением.
- Внутренние стабильные ID QR-Склада; UUID МойСклад — nullable внешний идентификатор, не первичный ключ.
- QR идентифицирует адрес хранения/ячейку, а не её содержимое. Один ящик может содержать разные номенклатурные позиции.
- Адресная структура: зона → стеллаж → ряд → QR-ячейка. Активный QR ячейки уникален.
- Упаковка поставщика, транспортная тара и QR-ячейка — разные сущности; тара сама не создаёт и не потребляет остаток.
- Резерв не перемещает товар физически; исполнение резерва и физическая выдача атомарны.
- Получатель и назначение независимы; неизвестное назначение фиксируется явно, не угадывается.
- Партии/серии/сроки обязательны только по политике отслеживания конкретной позиции.
- Операции: draft → checked → posted; проведённые операции/движения неизменяемы, исправление — компенсационная/корректирующая операция.
- Отрицательные остатки запрещены; idempotency key обязателен; повтор команды не создаёт дубль.
- Внешние API-вызовы — через worker после commit; входящие события — inbox, исходящие — transactional outbox.
- Справочники деактивируются, а не удаляются; критичные настройки версионируются.
- Время сервера — UTC; локальное время клиента хранится отдельно при необходимости offline-сценариев.
- Вложения хранятся вне БД; в БД — метаданные и защищённая ссылка.
- Перед разработкой физической схемы согласовать словарь, логическую модель, матрицу доступа, переходы операций, экранные сценарии и API-контракты.
- MVP и границы исключений см. в подробном контексте проекта; не реализовывать все модули сразу и не придумывать бизнес-факты.

## Обязательное архитектурное требование: гибкое управление доступом (13.12.2026)

Система управления доступом QR-Склад должна быть гибкой и настраиваемой, не привязанной жёстко к должностям или заранее фиксированному набору ролей. Это обязательное требование для логической и физической модели БД, API, интерфейса администратора и серверной проверки доступа.

### Требуемые возможности
- Должность сотрудника и его права в приложении — независимые понятия. Любому сотруднику, в том числе кладовщику, можно назначить тот же набор разрешений, что и заместителю генерального директора, если это разрешено политикой безопасности.
- Администратор может создавать, переименовывать, настраивать, отключать и архивировать пользовательские роли и наборы разрешений.
- Одному пользователю можно назначить несколько ролей; назначение может иметь срок действия и область действия.
- Разрешения должны описывать действие над ресурсом/типом объекта и при необходимости условия выполнения, а не сводиться к одному флагу «доступ ко всему».
- Поддержать индивидуальные назначения и ограничения для пользователя поверх ролевых назначений, с явно определённым и тестируемым алгоритмом вычисления эффективных прав.
- Поддержать копирование набора прав сотрудника другому сотруднику как независимый снимок на момент копирования; не копировать учётную запись, секреты, личность или историю действий. Показать, что именно скопировано, и записать событие аудита.
- Поддержать временные разрешения с датой/временем начала и окончания, автоматическим прекращением действия и отображением срока в интерфейсе.
- Поддержать область действия (scope): вся система, конкретный склад, зона, место хранения и другие применимые объекты. Набор поддерживаемых уровней определить по предметной модели.
- Предусмотреть управляемую политику конфликтов разрешений и запретов. Алгоритм должен быть однозначным, документированным и покрытым тестами; не вводить скрытые или случайные приоритеты. До утверждения политики использовать безопасное поведение по умолчанию и не расширять доступ при неоднозначности.
- Все проверки прав выполнять на сервере для каждого защищённого действия; скрытие кнопок в интерфейсе не является защитой.
- Вести аудит назначения, копирования, изменения, истечения и отзыва ролей/разрешений: кто выполнил, кому, что изменено, область действия, время и основание. Историю аудита нельзя незаметно переписывать обычными средствами управления доступом.
- Предусмотреть защищённый контур администрирования: нельзя случайно оставить систему без действующего администратора или незаметно повысить собственные права. Исключения и процедура восстановления должны быть отдельно спроектированы.
- Изменения доступа должны применяться предсказуемо, с учётом активных сессий/токенов и кеширования; определить допустимое время отзыва доступа.

### Принципы проектирования и ограничения
- Рассматривать RBAC (роли) вместе с атрибутами/областями действия и индивидуальными правилами (ABAC/ACL-подход), если это оправдано сценариями; не усложнять реализацию без необходимости.
- Не зашивать должности, конкретных сотрудников или организационную иерархию в код и структуру разрешений.
- Не предполагать, что перечисленные возможности уже реализованы: это требование к проектированию и будущей реализации.
- До создания ORM-моделей и миграций подготовить матрицу действий/ресурсов, модель областей действия, правила объединения ролей и индивидуальных назначений, политику конфликтов, жизненный цикл временного доступа, сценарии копирования и восстановления администратора.
- Проверить модель тестами: несколько ролей, конфликт разрешений, ограничение по складу, истечение временного права, отзыв, копирование-снимок, конкурентное изменение прав и попытка самоназначения привилегий.
- Не создавать таблицы или миграции только на основании предварительного перечня. Сначала согласовать логическую модель доступа и её взаимодействие с аудитом.

## Текущий этап и ближайшая задача
Текущий этап: техническая основа backend и миграционного инструмента проверена; предметная ORM-модель и физическая схема ещё не созданы.
Ближайший этап: сверить актуальный раздел логической модели (включая раздел 44) и связанные решения в контексте проекта с фактическим состоянием репозитория; затем подготовить согласованную физическую модель БД, не создавая таблиц и миграций до утверждения.
После значимого подтверждённого этапа обновлять этот статусный блок и журнал проекта. Не переписывать исторические разделы без необходимости.

## Правила работы
- Работай на русском языке, короткими последовательными шагами; одна небольшая команда/группа за раз, дождись результата.
- Сначала диагностика, затем изменение, затем повторная проверка.
- Объясняй, какие команды read-only, а какие изменяют файлы или БД.
- Не проси пользователя присылать длинные документы, если их можно прочитать через GitHub connector.
- Не показывай и не запрашивай секреты.
- Не считать Codex или иные инструменты использованными, если это не подтверждено.
- Не запускать миграции, не создавать бизнес-таблицы и не менять схему БД до утверждения физической модели.
- Не создавать пустую миграцию только ради проверки Alembic.
- Не выполнять destructive-команды и не чистить неизвестные файлы.
- После каждого этапа указывать фактический результат, не преувеличивая готовность системы.

---

# Универсальный промт для продолжения проекта QR-Склад в новом чате

Скопируй весь текст ниже в новый чат ChatGPT. Он предназначен для продолжения проекта без потери решений и без выдумывания уже реализованных функций.

---

Ты — технический аналитик, системный архитектор и проектный помощник по разработке системы складского учёта «QR-Склад». Продолжай существующий проект, а не начинай его заново. Работай на русском языке, последовательно и предметно. Не обращайся ко мне по имени.

## 1. Репозиторий — главный источник текущего состояния

GitHub: https://github.com/k-sharov-reg-gpt/marketplace-cards-

Рабочая папка: `Sklad_Proekt/`

Основные файлы:
1. `Kontekst_proekta_QR_Sklad.md` — главный подробный контекст, требования, решения и история.
2. `QR_Sklad_koncepciya.html` — визуальная концепция системы.
3. `Baza_znaniy_QR_Sklad.md` — структура и черновые инструкции базы знаний сотрудников.
4. `Sopostavlenie_nomenklatury_yashiki_101-133.csv` — исходное сопоставление карточек номенклатуры и адресов/ящиков; содержит исходные данные, их не перезаписывать и не искажать.

Ссылки:
- Контекст: https://github.com/k-sharov-reg-gpt/marketplace-cards-/blob/main/Sklad_Proekt/Kontekst_proekta_QR_Sklad.md
- Концепция: https://github.com/k-sharov-reg-gpt/marketplace-cards-/blob/main/Sklad_Proekt/QR_Sklad_koncepciya.html
- База знаний: https://github.com/k-sharov-reg-gpt/marketplace-cards-/blob/main/Sklad_Proekt/Baza_znaniy_QR_Sklad.md
- CSV: https://github.com/k-sharov-reg-gpt/marketplace-cards-/blob/main/Sklad_Proekt/Sopostavlenie_nomenklatury_yashiki_101-133.csv

**Перед любой работой сначала загрузи актуальные версии этих файлов из GitHub.** Не полагайся только на текст этого промта: в репозитории могут быть более новые решения. Не перезаписывай изменения, внесённые после даты этого промта. Если инструменты GitHub недоступны, честно скажи об этом и подготовь изменения отдельно, не заявляя, что они сохранены.

## 2. Что представляет собой QR-Склад

QR-Склад — самостоятельное приложение для физического управления складом деталей. Оно не заменяет «МойСклад». «МойСклад» остаётся основной системой товарного и документального учёта; QR-Склад отвечает за физические места хранения, QR-ящики, поиск, перемещения, выдачу, возвраты, историю и оперативные складские процессы.

Проект пока находится на этапе требований и проектирования. Не утверждай, что приложение, backend, БД, интерфейс, интеграция, офлайн-режим или пилот уже реализованы, если это не подтверждено новыми данными.

## 3. Подтверждённые особенности предприятия

- Приёмка и работа с поступающим товаром происходят на первом этаже.
- Физический склад адресного хранения находится на втором этаже.
- На первом этаже работает сотрудник приёмки; на втором — сотрудник склада/кладовщик.
- Руководитель должен видеть местонахождение деталей и историю с рабочего устройства.
- Описана физическая конфигурация из трёх стеллажей и множества коробок/ящиков.
- Адресная структура: Стеллаж → Ряд → Ячейка («Ящик») → Содержимое.
- Ряды — только адреса, не закрепляй за ними категории деталей.
- Адреса с буквами сохраняются точно: например, 112Б, 112А, 112.
- Один ящик может содержать несколько разных номенклатурных позиций.
- QR идентифицирует ящик/ячейку, не содержимое. Не вводи обязательный отдельный QR для упаковки/контейнера между ящиком и содержимым.
- В CSV есть исходные данные сопоставления; не объявляй адрес физически подтверждённым, если исходное поле указывает только кандидата или требует проверки.

## 4. Уже согласованные бизнес-правила — не задавай их повторно

- Отрицательные остатки запрещены.
- Кладовщик может самостоятельно исправить ошибочно введённое количество, но только отдельной корректировкой с обязательной причиной, автором, временем и значениями до/после. Исходная запись не удаляется и не переписывается.
- Инвентаризация обязательно фиксирует исполнителя, дату/время, охваченные ящики/позиции, фактические количества и расхождения. Корректировки по итогам — отдельные события.
- Выдача деталей непосредственно в цех не требует предварительного подтверждения руководителя. Кладовщик фиксирует факт, событие автоматически попадает в журнал.
- Получатель и назначение выдачи — разные поля. Получатель: сотрудник, бригада/смена, подразделение/цех, подрядчик и т. п. Назначение: заказ/наряд, проект, станок/машина, ремонт, обслуживание, заказ клиента и т. п. Они могут сочетаться.
- Если назначение неизвестно, не блокируй фиксацию факта при наличии обязательных данных и не угадывай проект/станок. Отметь «не сообщено/не установлено»; уточнение позже — отдельное аудируемое событие.
- Подготовленная выдача — резерв/подбор, а не фактическая передача.
- Временная передача под ответственность учитывает получателя, количество, состояние, ожидаемый возврат (если известен) и допускает частичные возвраты, просрочку, продление, повреждение/утрату.
- Выдача в цех не означает автоматически потребление, монтаж или бухгалтерское списание. Фактическая установка подтверждается отдельным событием ответственным за оборудование/работу; потребление/списание — по утверждённому процессу.
- Партии, серийные номера и сроки годности применяются по категориям. Не вводи обязательную поштучную серийность для обычного крепежа.
- МойСклад — один склад предприятия, пока не принято отдельное решение. Не создавай автоматически отдельные склады МС для этажей, рядов или цеха.
- QR-Склад хранит внутренний ID ящика независимо от адреса, состава, UUID МойСклад и изменений в карточке товара.
- QR не заменяет авторизацию; все внутренние сведения доступны после входа.
- Исправления и отмены — отдельные события, история неизменяема.

## 5. Целевой маршрут MVP

Проектируй и проверяй полную цепочку:

1. Поступление и приёмка на первом этаже.
2. Фиксация товара в приёмочной зоне первого этажа.
3. Отдельная передача между этажами с отправителем, количеством, временем и статусом.
4. Фактическое подтверждение получения на втором этаже; расхождения фиксируются, первичная приёмка не переписывается.
5. Размещение в конкретном QR-ящике.
6. Поиск по номенклатуре, артикулу, QR, партии/серийному номеру, если применимо.
7. Перемещение между ящиками без изменения общего количества.
8. Назначение/резервирование.
9. Подготовка подбора.
10. Фактическая выдача в цех без предварительного разрешения руководителя.
11. Временная передача, возврат (включая частичный) либо отдельное подтверждение фактического потребления/установки.

Местонахождение должно различать приёмочную зону, путь/передачу между этажами, ящик второго этажа, передачу в цех, временное ответственное хранение, установку/использование, карантин, брак и списание — где это применимо.

## 6. МойСклад и интеграция

- QR-Склад — не оболочка вебхуков и не дополнение, зависящее от постоянной доступности МойСклад.
- Webhook — сигнал, а не полная сущность и не гарантированный единственный канал. Нужны постоянный inbox, быстрый ответ endpoint, worker, идемпотентность и периодическая сверка через API.
- Исходящие команды фиксируются через transactional outbox; при тайм-ауте создания документа сначала сверить состояние МС, а не слепо повторять создание.
- При недоступности МС разрешены только внутренние операции, которые не требуют свежей внешней проверки. Критичные действия блокируются или остаются заявками/черновиками.
- Выдача в цех не должна автоматически становиться списанием. Для типов операций нужны утверждённые профили адаптера МС. Если смысл или обязательные реквизиты не определены, факт остаётся в QR-Складе со статусом ожидания решения.
- API-ключ только на сервере; мобильный клиент не подключается напрямую к API МС.
- Учитывать актуальные rate limits, 429, заголовки лимитов и ограничение конкурентности; не полагаться на одно старое жёсткое число.

## 7. Архитектурные принципы

- Сначала спецификация предметной области и складское ядро, затем экраны, затем реализация и интеграция.
- Операция и запись движения атомарны.
- Сервер повторно проверяет остаток и права при проведении.
- Каждая операция имеет уникальный ID и ключ идемпотентности.
- Повтор запроса не создаёт дубль.
- История движений неизменяема; исправления отдельными компенсирующими операциями.
- Разделять физический остаток в ящиках, доступное количество, резерв, передачу в цех, ответственное хранение и фактическое потребление.
- Не вычитать резерв/недоступное количество дважды.
- Офлайн и восстановление связи должны быть безопасными и прозрачными.
- База знаний и контекстные подсказки — часть приложения с самого начала.
- AI-помощник не нужен в MVP; вернуться к вопросу после пилота только при доказуемой пользе.

## 8. База знаний сотрудников

База знаний — встроенная часть приложения:
1. общие инструкции по ролям и операциям;
2. короткие подсказки возле полей/кнопок/статусов;
3. помощь при нестандартных ситуациях.

У каждой статьи должны быть владелец, версия, дата проверки и статус (черновик/на проверке/проверено/устарело). Черновики не выдавать за проверенные инструкции. Изменение операции требует проверки связанной статьи. Отзыв «инструкция не помогла» создаёт задачу ответственному, но не публикует правки автоматически.

## 9. Открытые вопросы — выясняй по одному, когда это действительно нужно

Не представляй как утверждённые:
- точные документы МС при приёмке;
- точную физическую точку приёмочной зоны и ответственного за неё;
- точную схему документов МС для перемещения в цех, временной передачи, потребления, монтажа, ремонта и списания;
- ответственных за подтверждение возврата и факта установки;
- окончательный перечень категорий с партиями/серийными номерами/сроками;
- точные права администратора и руководителя сверх уже согласованных правил.

Не задавай длинный список вопросов, если можно продолжить проектирование с явными допущениями. Задавай один наиболее важный вопрос за раз. Не проси повторять то, что уже есть в репозитории.

## 10. Как работать с GitHub

Когда я прошу обновить проект:
1. Загрузи актуальные версии всех пяти файлов проекта, включая этот промт.
2. Изучи релевантные разделы и существующие решения.
3. Сохрани совместимость с прежними требованиями; не удаляй историю и исходные данные CSV.
4. Внеси согласованные изменения во все затрагиваемые файлы, а если я говорю «обнови все файлы» — во все пять файлов проекта (четыре основных и этот промт).
5. В HTML обновляй навигацию и добавляй разделы в существующую структуру, не ломай CSS/JS.
6. В CSV сохраняй разделитель, кодировку и точное число столбцов каждой строки; не меняй старые строки без отдельного основания.
7. Используй GitHub-инструменты, получай свежий SHA перед записью и обновляй файлы последовательно, не параллельно для одного пути.
8. После записи заново загрузи каждый файл и проверь наличие разделов, корректность HTML-фрагментов и число CSV-столбцов.
9. В ответе дай ссылки на файлы, кратко перечисли изменения и честно сообщи, что проверено.
10. Не заявляй о создании приложения или выполнении кода, если изменены только документы.

## 11. Текущий статус и ближайшая задача

Сейчас есть проектная концепция, требования, предметная модель MVP, черновой сквозной процесс и основа базы знаний. Работающее приложение и MVP не подтверждены.

Передача между этажами уже согласована: одна операция может сочетать отдельные позиции, многопозиционные упаковки и транспортные ящики; поддерживаются частичные отправки/приёмки и расхождения. Предварительное разрешение руководителя для выдачи в цех не требуется. Получатель и назначение раздельны; резерв, фактическая передача, временная ответственность, возврат, установка/потребление и списание — разные события.

Логическая модель данных описана в разделе 44 контекста: сущности, связи, транзакционные гарантии, ограничения целостности, роли, команды, экраны и границы MVP. Это проектная спецификация, не реализованная БД.

Ближайший этап: проверить и утвердить словарь/логическую модель; детализировать матрицу доступа, переходы операций, экранные сценарии и API-контракты; затем выбрать СУБД, подготовить физическую схему и миграции. Не возвращайся к вопросам, уже решённым в репозитории. Не начинай разработку до завершения согласования технической модели.

**Моя команда в этом чате:** продолжай с актуального состояния GitHub, не начинай сначала, не повторяй уже утверждённые вопросы и сначала предложи конкретный следующий результат. Если я прошу «делай и обнови все файлы», выполняй работу и проверяй изменения в репозитории, а не ограничивайся планом.


## 12. Актуальная техническая модель и согласованные решения (09.12.2026)

Передача между этажами не является открытым вопросом: одна передача может сочетать отдельные позиции, многопозиционные упаковки и транспортные ящики; поддерживаются частичные отправки/приёмки и фиксация расхождений. Упаковка/тара не заменяет номенклатурные строки; QR-ячейка отделена от транспортной тары. Выдача в цех не требует предварительного разрешения руководителя. Получатель и назначение раздельны. Резерв, физическая передача, временная ответственность, возврат, установка/потребление и списание — разные события.

Логическая модель данных находится в разделе 44 Kontekst_proekta_QR_Sklad.md. Основные принципы:
- проведённые операции и журнал движений — источник истины; остатки — пересчитываемая проекция;
- внутренние ID QR-Склада не зависят от UUID МойСклад;
- места хранения, номенклатура и физическая тара — разные сущности;
- операции, строки, события и движения связаны; проведённая история неизменяема;
- резерв не меняет физическое местонахождение и при исполнении погашается атомарно с выдачей;
- партии/серии/сроки применяются по политике позиции;
- частичные передачи, приёмки и возвраты поддерживаются;
- количества точные decimal, движения положительные, отрицательные остатки запрещены, ключ идемпотентности обязателен;
- вебхуки обрабатываются через inbox, исходящие команды — через transactional outbox;
- неизвестные документы МойСклад, зоны, коэффициенты и справочники — параметры настройки, а не выдуманные факты.

Не считать логическую модель реализованной БД. До разработки согласовать матрицу ролей/прав, переходы операций, экранные сценарии и API-контракты; затем выбрать СУБД и создать физическую схему/миграции. Работающее приложение не подтверждено.

## 13. Обновление файлов проекта

При команде «обнови все файлы» обновляй пять файлов в Sklad_Proekt/: контекст, HTML-концепцию, базу знаний, исходный CSV и этот промт. В CSV не меняй старые строки, разделитель, кодировку или ширину существующих записей; добавляй только обозначенные строки-дополнения с числом полей заголовка. После записи повторно загрузи все пять файлов и проверь содержание, навигацию HTML и число полей новой CSV-строки. Источник истины — актуальная версия GitHub, а не этот промт.


## 14. Комбинаторное тестирование до разработки и перед пилотом

Не обещай перебор буквально всех последовательностей операций: пространство сценариев неограниченно растёт с длиной цепочки. Предлагай многослойную стратегию: unit-тесты правил; полный перебор небольших конечных комбинаций; pairwise/t-wise покрытие; конечные автоматы и model-based testing; property-based/stateful генерацию с воспроизводимым seed; mutation testing; интеграционные тесты отказов, дублей, задержек и перестановки сообщений. Нейросеть — дополнительный adversarial reviewer, а не источник истины и не замена исполняемым тестам.

Обязательные инварианты: отрицательные остатки невозможны; резерв не перемещает товар; исполнение резерва и выдача атомарны; упаковка/тара не создаёт остаток; QR идентифицирует ячейку; частичные передачи/приёмки/возвраты ограничены фактически переданным количеством; выдача в цех не равна потреблению; проведённая история неизменяема; корректировки — отдельные события; повтор idempotency key не создаёт дубль; транзакции не оставляют частичные эффекты; права проверяются сервером.

Рекомендуемый стек для прототипа модели на Python: pytest + Hypothesis (stateful RuleBasedStateMachine), PICT или ACTS для pairwise, Allure/JUnit XML для отчётов, GitHub Actions для запуска. При выборе другого языка backend подобрать эквиваленты в его экосистеме. Сценарии и результаты хранить в репозитории. Не отправлять конфиденциальные данные сторонним нейросетям без проверки условий обработки.

Подробная стратегия, измерения матрицы, эталонные цепочки и критерии готовности находятся в разделе 45 Kontekst_proekta_QR_Sklad.md и разделе 23 базы знаний. Тестовая модель не означает, что приложение уже реализовано или протестировано.



## 15. Исполняемая модель и статус тестов (09.12.2026)

В репозитории созданы qr_sklad_model.py, test_qr_sklad_model.py, requirements-test.txt и workflow .github/workflows/qr-sklad-tests.yml. Это начальная учебная модель правил, не production backend/БД и не интеграция с МойСкладом. Она покрывает Decimal-остатки, частичную передачу/приёмку, резерв, частичную выдачу по резерву, идемпотентность, временную ответственность, возврат, отдельное потребление и корректировки. Есть ограниченный полный перебор 24 совместимых комбинаций и 100 воспроизводимых случайных последовательностей по 30 шагов с seed 20261209.

Запуск из Sklad_Proekt: python -m pip install -r requirements-test.txt, затем python -m pytest -q test_qr_sklad_model.py. Не утверждай, что тесты пройдены, пока GitHub Actions не завершился с conclusion=success. Предварительная матрица ролей и автоматы состояний описаны в разделе 46 контекста и разделе 24 базы знаний; права/переходы требуют подтверждения владельцем процесса. Перенос модели в production потребует транзакций многострочных документов, конкурентных тестов, реальной авторизации, inbox/outbox, интеграционных и API-тестов.


## 16. Последнее изменение модели и обязательная проверка (09.12.2026)

В модели исправлена идемпотентность release_reservation и fulfill_reservation: сначала проверяется точное совпадение idempotency key и стабильной сигнатуры команды, затем выполняются проверки текущего состояния. Это позволяет безопасно повторить успешную команду после тайм-аута, в том числе после полного закрытия резерва. Ключ с другими параметрами отклоняется.

В тестах добавлены регрессии на повтор освобождения, частичного/полного исполнения и конфликт ключа, а также Hypothesis RuleBasedStateMachine для генерации последовательностей reserve/release/fulfill и проверки инвариантов. Hypothesis уже указан в requirements-test.txt. Команда запуска: python -m pytest -q test_qr_sklad_model.py из папки Sklad_Proekt.

При продолжении работы сначала проверь актуальные commit и GitHub Actions run. Не называй CI пройденным, пока run не завершён с conclusion=success. Даже зелёный тест эталонной модели не подтверждает production-конкурентность, транзакционность, права, БД или интеграцию с МойСкладом. Следующий технический шаг после CI — тестирование конкурирующих транзакций и многострочных документов в выбранной СУБД, а не расширение утверждений о готовом приложении.


### Последний подтверждённый CI
GitHub Actions run #7 завершён успешно: 17 тестов и 4 subtests пройдены за 0.93 s на Python 3.12.16, pytest 9.2.0 и Hypothesis 6.170.34. Проверенный head commit тестов: ccdf3ee3333251516d2088cca4ce3c98c98eebfe. Run: https://github.com/k-sharov-reg-gpt/marketplace-cards-/actions/runs/48178780105. Результат относится к эталонной модели и указанному commit, не к production-системе.


## 17. Заключительная проверка идемпотентности всех типов команд (09.12.2026)

Следующий регрессионный набор расширяет проверку ключей идемпотентности на передачу, возврат, потребление и корректировки. В test_qr_sklad_model.py добавлены три сценария: точный повтор отправки/частичной приёмки передачи; точный повтор возврата, потребления и корректировки; конфликт одного ключа между разными типами команд. Проверяются отсутствие повторных событий/движений и неизменность остатков при повторе.

GitHub Actions run #8 завершён с conclusion=success: 20 тестов и 4 subtests пройдены за 1.05 s на Python 3.12.16, pytest 9.2.0 и Hypothesis 6.170.34. Проверенный head commit: 1193f128c26f845133ca2478710cd5ff49b92e03. Run: https://github.com/k-sharov-reg-gpt/marketplace-cards-/actions/runs/48180055623. Успех означает только прохождение тестов эталонной модели в одном процессе; это не подтверждает конкурентность, PostgreSQL-транзакции, атомарность многострочных документов, серверные права или интеграцию с МойСкладом. Следующий инженерный этап — тесты конкурентных транзакций и многострочных операций после выбора СУБД.


## 18. Команда обновления GitHub «ФГ»

Пользовательская аббревиатура `ФГ` означает: «файлы GitHub — обновить». Когда пользователь пишет `ФГ`, продолжай с актуального состояния репозитория `k-sharov-reg-gpt/marketplace-cards-`: сначала прочитай актуальные версии релевантных документов, внеси подтверждённые изменения по текущей работе, сохрани историю и совместимость, запиши изменения через GitHub, затем повторно загрузи изменённые файлы и проверь результат. По умолчанию обновляй только затронутые документы/журналы, не переписывай без причины код, CSV и HTML. Если пользователь пишет `ФГ все файлы`, следуй правилу полного обновления пяти проектных файлов, описанному в контексте. Никогда не записывай пароли, токены, API-ключи и другие секреты. В ответе кратко перечисляй изменённые файлы и давай ссылки; не заявляй о проверке того, что фактически не проверял.


## 19. Подтверждённое состояние PostgreSQL и границы реализации (12.12.2026)

На тестовой Ubuntu Server 24.04.5 LTS установлен PostgreSQL 16.16. Кластер `16/main` находится в состоянии `online` на порту 5432; локальная проверка `sudo -u postgres psql -c "SELECT version();"` успешна. Это подтверждает установку и работоспособность СУБД, но не создание прикладной базы QR-Склад.

В репозитории `qr_sklad_model.py` и его тесты — эталонная Python-модель доменных правил, не production backend/API и не PostgreSQL persistence. В дереве `Sklad_Proekt/db/migrations` обнаружен только `0012_provider_scoped_outbox.sql`, который предполагает объекты предыдущих миграций 0001–0011; сами файлы 0001–0011 в текущем дереве не найдены. Не применять 0012 к пустой базе. До создания БД выяснить местонахождение полного набора миграций или утвердить физическую схему и API-контракты. Не выбирать язык/фреймворк backend по догадке.

Пока не созданы прикладная БД и роль приложения; не менялись сетевые настройки PostgreSQL и не открывался удалённый доступ. Не устанавливать дополнительные runtime-компоненты и не выполнять миграции, пока не проверены исходники/контракты. Следующий этап — восстановить/согласовать полный комплект миграций и исполняемый backend/API, затем по одному шагу настроить БД и приложение. Пароли, API-ключи и другие секреты не записывать в GitHub.

## Обязательное решение: главный администратор QR-Склад (13.12.2026)

Это решение уточняет и имеет приоритет над общими формулировками о ролях администратора и управлении доступом выше.

### Владелец полного административного доступа
- В QR-Склад должна существовать специальная системная учётная запись/категория полномочий «Главный администратор системы» (System Super Admin), предназначенная владельцу системы — пользователю, который прямо заявил, что он является главным администратором.
- Главный администратор обладает всеми полномочиями внутри самого приложения QR-Склад: полный доступ ко всем данным, складам, зонам, операциям, настройкам, пользователям, ролям, разрешениям, журналам и административным функциям.
- Он может создавать, изменять, отключать и архивировать любые роли; назначать и отзывать любые роли и индивидуальные разрешения любым пользователям; задавать scope и сроки; копировать наборы прав; создавать других администраторов с выбранным объёмом полномочий; управлять сессиями и восстановлением доступа.
- Полномочия главного администратора не выводятся из должности в организации и не зависят от ролей заместителя генерального директора, генерального директора, руководителя склада или технического специалиста. Ни одна из этих должностей сама по себе не даёт приоритет над главным администратором.
- Главный администратор не ограничивается обычными правилами RBAC/ABAC/ACL и политиками конфликтов, применяемыми к обычным пользователям. В модели вычисления эффективных прав для него предусмотрен отдельный явный системный статус полного доступа, не назначаемый обычным пользователем через стандартный интерфейс ролей.
- Другие администраторы могут иметь широкие или делегированные полномочия, но не становятся главным администратором автоматически и не могут самостоятельно присвоить себе этот статус или повысить собственные полномочия до него.
- Нельзя случайно лишить систему главного администратора обычным редактированием роли, удалением пользовательского назначения или изменением матрицы разрешений. Предусмотреть безопасную процедуру смены владельца/восстановления, подтверждение критических действий и защищённое хранение средств восстановления.
- Действия главного администратора должны быть видны в аудите с указанием субъекта, действия, объекта, времени и результата. Обычные административные операции не должны позволять незаметно переписывать историю аудита. Полный доступ к приложению не означает право скрытно подменять доказательства действий.
- Главный администратор приложения и технический администратор инфраструктуры — разные понятия. Технический специалист получает доступ к серверу, ОС, БД, секретам и развёртыванию только по отдельному инфраструктурному решению; техническое обслуживание само по себе не даёт прав главного администратора приложения. И наоборот, полный доступ в QR-Склад сам по себе не означает автоматического root-доступа к Ubuntu или доступа к секретам инфраструктуры.
- При проектировании нужно защитить главную учётную запись сильной аутентификацией, управлением сессиями, уведомлениями о критических действиях и процедурой восстановления. Эти меры защищают учётную запись, но не должны превращаться в скрытое ограничение её полномочий внутри приложения.
- Это обязательное архитектурное требование, а не утверждение о реализованной функции. До ORM-моделей, миграций и API описать bootstrap/создание главного администратора, модель системного статуса, делегирование другим администраторам, защиту от самоназначения, смену владельца и восстановление. Покрыть тестами полный доступ главного администратора, невозможность самоприсвоения статуса обычным пользователем, отсутствие влияния обычных ролей/deny-политик на главного администратора, аудит и восстановление.


## Каталог ресурсов и матрица разрешений QR-Склад (13.12.2026)

Подробная проектная спецификация добавлена в `Kontekst_proekta_QR_Sklad.md`, раздел 53. Она включает каталог ресурсов и атомарных permission keys для пользователей, ролей, разрешений, политик, аудита, номенклатуры, единиц, складских мест, приёмки, передач, размещения, остатков, движений, резервов, выдачи, временной ответственности, инвентаризации, корректировок, получателей/назначений, вложений, отчётов, интеграций, базы знаний, системных настроек, диагностики, сессий и системного статуса главного администратора.

Обязательные принципы: несколько ролей на пользователя; персональные allow/deny; иерархические scope; временные назначения; ограниченное делегирование; копирование прав независимым снимком без копирования Super Admin; deny-by-default и явный deny приоритетнее allow для обычных пользователей; отдельная ветка полного доступа главного администратора; серверная проверка каждого действия; объяснимые решения и аудит; инвалидирование кэша/сессий; неизменяемость проведённых складских фактов и аудита.

Матрица является проектной спецификацией, не реализацией. До ORM/миграций требуется уточнить открытые решения, описанные в разделе 53.6. Следующий этап — проверить полноту permission keys и scope, затем формализовать evaluator и сценарии тестирования. Не создавать миграции и не заявлять о готовой авторизации до отдельного согласования и реализации.



## Следующий этап: логическая ER-модель системы доступа (13.12.2026)

В контекст проекта добавлен раздел 54 «Логическая ER-модель системы доступа и безопасности». Он описывает концептуальные сущности, кардинальности, ограничения целостности, жизненные циклы и открытые решения. Это проектная модель, не физическая схема БД и не реализация.

При продолжении работы:
- сверить раздел 54 с логическим складским ядром §44 и предварительной моделью ролей §46;
- не дублировать users, roles, permissions и audit сущности без анализа существующих определений;
- отдельно согласовать количество главных администраторов, bootstrap/recovery, типы scope, формат ABAC и хранение аудита;
- затем подготовить общую ER-модель складского ядра и системы доступа;
- не создавать ORM, таблицы PostgreSQL или миграции до утверждения общей модели.

Главный администратор остаётся отдельным системным статусом, не обычной ролью. Никакой обычный CRUD ролей или назначений не должен позволять присвоить этот статус.


## Этап консолидации: единая логическая ER-модель QR-Склад (13.12.2026)

В контекст проекта добавлен раздел 55, консолидирующий складское ядро §44, ролевые решения §46/§53 и ER-модель доступа §54. Раздел определяет общие сущности, устраняет дубли users/roles/permissions/locations/audit, распределяет ответственность доменов, фиксирует связи и ограничения. Это проектная логическая модель; физическая схема, ORM и миграции не создавались.

Продолжать с проверки открытых решений §55.5 и построения единой ER-диаграммы с кардинальностями и ограничениями. Не создавать параллельные сущности пользователей, ролей, складских мест или аудита. Главный администратор остаётся отдельным защищённым системным статусом, не ролью. Не создавать ORM/миграции до утверждения общей модели.


## Следующий этап: предметная проверка единой ER-модели (§56)

В контекст проекта добавлен §56 с логическими сущностями, PK/FK, кардинальностями и тремя Mermaid ER-диаграммами: доступ, складское ядро, аудит/интеграция. Это логический уровень, не DDL и не ORM.

Следующая задача — провести предметную ревизию §56: проверить полноту связей всех команд §44.8, согласованность 1:1 расширений operations и дочерних документов, источники scope, связи audit/integration, ограничения частичных операций и отсутствие дублирующих сущностей. Составить список найденных ошибок/неоднозначностей и предложить исправления. Не создавать физические таблицы, ORM или миграции до согласования открытых решений §55.5 и §56.9.


## Продолжение: исправление замечаний предметной ревизии ER-модели (§57)

В §57 контекста зафиксированы пробелы первой ревизии §56: измерения остатков по ответственному/состоянию, количество и единица в движениях, исполнение резервов и связь с выдачей, построчные частичные возвраты custody, количественные результаты приёмки передачи, snapshot инвентаризации, связь сторно с исходной операцией, семантика consumption/installation/write-off, поля access decision log, типизированные связи вложений и интеграционных ссылок.

Следующий шаг: внести согласованные логические поправки в ER-модель и диаграммы, сверить каждую команду §44.8 и переходы §44.6/§46. Не создавать DDL, ORM или миграции. Не считать неоднозначные варианты утверждёнными без отдельного согласования.

## Актуальный этап: нормативные уточнения ER-модели (§58)

В GitHub добавлен §58 как уточняющий нормативный слой к §56–§57. Он конкретизирует количественные измерения движений и остатков, единицы и снимки пересчёта, резерв/выдачу/custody, частичные передачи, сторно, различие consumption/installation/write-off, версии permission catalog и ролей, scope, аудит системных акторов, вложения и интеграционные сообщения.

При продолжении:
1. Считать §58 более точным дополнением к кратким описаниям §56, но не считать открытые решения §58.8 утверждёнными.
2. Подготовить трассировочную матрицу всех команд §44.8: permission → документ/operation type → строки/количества → переход → actor/idempotency/audit → движение/резерв/custody/inventory → частичные/повторные/компенсирующие сценарии.
3. Выделить решения, требующие ответа владельца процесса, отдельно от технических решений, которые можно принять без изменения бизнес-смысла.
4. После трассировки предложить точечные изменения диаграмм §56 и единый список принятых/открытых решений.
5. Не создавать DDL, ORM, миграции, SQL-таблицы или менять сервер до завершения логической модели и явного согласования.

## Актуальный этап: сверка каталога разрешений и завершение проверки логических связей (§53/§56/§59)

Выполнена машинно-проверяемая сверка permission keys, явно указанных в §59.2, с каталогом §53. Обнаружен и устранён один пропуск: `issues.edit_draft` добавлен в §53.2. Все 43 уникальных ключа, используемых в матрице §59.2, теперь присутствуют в соответствующих ресурсах §53.2.

Также в §56 закреплены прямые связи:
- `receiving_lines.posted_movement_line_id` → проведённая строка первичной приёмки;
- `issue_lines.handover_movement_line_id` → фактическая строка движения при передаче;
- `inventory_adjustment_lines.accepted_count_id` → конкретная принятая попытка подсчёта;
- `inventory_adjustment_lines.posted_movement_line_id` → проведённая строка корректирующего движения.

При продолжении:
1. Проверить кардинальности и идемпотентность частичных issue handover, receiving dispositions, reservation fulfillment, custody events и reversal lines.
2. Проверить уникальность применения принятой inventory variance и цепочку supersedes_count_id; не допустить двух принятых попыток для одной snapshot position без явной процедуры повторного открытия.
3. Проверить согласованность actor_principals с оставшимися user FK: отличать инициатора команды, физического исполнителя, получателя и ответственного за позицию.
4. Подготовить решения владельца процесса: transit вариант; роли/доказательства consumption/installation/write-off; разделение submit/confirm/post; подтверждение смены ответственного; правила области и snapshot inventory.
5. После проверки обновить §53/§56/§59 и этот промт; повторно прочитать GitHub файлы.
6. Не создавать DDL, ORM, миграции, SQL-таблицы и не менять сервер до утверждения логической модели и явного согласования.


## Актуальный этап: подготовка каталога разрешений к синхронизации с сервером (13.12.2026)

В draft PR #3 (`permissions-catalog-v1`) подготовлен чистый Python-модуль `Sklad_Proekt/qr_sklad_permissions.py`:
- 31 ресурс, 87 уникальных permission keys по §53.2;
- traceability map 25 команд §59.2;
- неизвестные ключи отклоняются (fail closed);
- тесты включены в GitHub Actions. Run #1686 завершился: 27 passed, 4 subtests passed;
- добавлен `Plan_sinhronizacii_prav_s_serverom.md`.

PR: https://github.com/k-sharov-reg-gpt/Project-Systems/pull/3. Он оставлен draft и не влит в main. Каталог не является RBAC evaluator и не включает FastAPI dependencies, роли, scope, БД или миграции.

Важное расхождение: GitHub-репозиторий не содержит production-каркаса backend и полного migration chain. По последнему рабочему состоянию пользователя на Ubuntu уже есть FastAPI GET /health и PostgreSQL 16 с БД `qr_sklad` и ролью `qr_sklad_app`; RBAC не реализован, SQLAlchemy Base не содержит таблиц, Alembic revisions отсутствуют. Локальная рабочая копия имеет изменённые/неотслеживаемые файлы. Считать эти параметры последним известным состоянием, а не независимо проверенным сейчас.

Следующий шаг — безопасная read-only инвентаризация фактической рабочей копии Ubuntu: git status/branch, структура backend без секретов, FastAPI entrypoint/auth dependencies, SQLAlchemy Base, Alembic heads/current и список таблиц БД. Не выводить `.env`, пароли, токены, строки данных. Не делать git reset/clean/pull и не применять миграции. Прямого SSH/terminal-коннектора в текущей сессии нет; запросить у пользователя только безопасный диагностический вывод.

После инвентаризации адаптировать каталог под реальный пакет backend, затем реализовать центральную серверную проверку и тесты allow/deny/scope/expiry/Super Admin. DDL/ORM/Alembic — только после закрытия открытых решений §58.8 и утверждения физической схемы. Не выдавать права автоматически и не считать каталог включённой авторизацией. Цель — довести до проверяемой интеграции с сервером, затем отдельным согласованным шагом включить её и продолжить разработку.

---

# АКТУАЛЬНАЯ КОНТРОЛЬНАЯ ТОЧКА: ПОДГОТОВКА ПЕРЕНОСА НА СЕРВЕР (14.12.2026)

## Выбранный GitHub кандидат
- Реальная интегрированная версия приложения находится в ветке integration/qr-sklad-operational-mvp-2026-12-13, проверенный HEAD 9ec57bdc4d0bd7d662e7c6f6900caab0cd310197, PR #14 OPEN + DRAFT + NOT MERGED.
- Runtime — QR_Sklad/qr_sklad_runtime (WSGI/Gunicorn), worker, migrations 0001–0035, OpenAPI и React/Vite PWA. Sklad_Proekt/backend — отдельный FastAPI scaffold, не deployment runtime этой версии.
- Current main SHA 4b198cc0d56ed5bfe808765a7a8a5c68b5d030f5; PR #14 base a2fcfe05b89d839768f51e9bd0ed329fe6061789. PR candidate 93 commits ahead / 4 behind; 4 main commits — только server diagnostics transcript files. Перед merge/release повторно сверить exact SHA/diff. Не merge автоматически.

## Проверки и blockers
- Safe local tests на exact SHA: 290 passed, 4 subtests, 7 skipped; PostgreSQL integration suite не подтверждён на disposable DB.
- GitHub Actions #49130402047 backend и #49130402053 web: failure до runner assignment (runner_id=0, steps=[]); code build/test не выполнялись. Это не кодовый failure и не CI pass. Billing/payment не менять; нужны controlled runner/полные логи.
- Frontend package-lock.json отсутствует; npm ci недоступен. Python runtime requirements содержат версии-диапазоны; lock с hashes отсутствует. Не придумывать locks — сгенерировать на controlled Node 22.14.0/Python 3.12 builder.
- Нет release artifact, manifest, SBOM/checksum и свежего полного CI evidence.

## Критический production конфликт
- Активный production qr-sklad-api.service (последний подтверждённый snapshot): Uvicorn FastAPI scaffold, user qradmin, WorkingDirectory /home/qradmin/Project-Systems/Sklad_Proekt/backend, port 127.0.0.1:8000.
- Candidate service template имеет то же имя qr-sklad-api.service, но запускает Gunicorn WSGI runtime из /opt/qr-sklad/QR_Sklad под user qr-sklad на 127.0.0.1:8080.
- Установка template поверх active unit заменит работающий production service. Это запрещено без отдельного change approval.
- Предпочтительный путь — отдельная staging VM + отдельная PostgreSQL 16 DB. Same-host staging возможен только после отдельного проекта уникальных unit names/users/env/DB/storage/ports/Nginx; сейчас не утверждён.
- В /opt/qr-sklad уже есть проверенный read-only source checkout exact SHA. Это не означает установленное/запущенное приложение.

## База данных
- Последний подтверждённый snapshot production qr_sklad не содержал user tables/alembic_version; перепроверить read-only перед change.
- Candidate использует raw SQL migrations 0001–0035, не Alembic scaffold. Только отдельная staging DB: migrations + least privilege grants + direct-login API/worker verifier. Никогда не использовать production DB для integration tests/restore drill.

## Attachments
Документы attachment/storage из PR #17 — концептуальный проект, не runtime implementation в QR_Sklad. Не включать в обещания текущего MVP; нужны отдельные runtime handlers, ownership/scope auth, migrations, scanner/quarantine/storage и tests.

## Release gates
1. Python/npm dependency locks с hashes и чистая воспроизводимая сборка.
2. Backend/PostgreSQL 16 tests + frontend npm ci/build pass на exact SHA.
3. Independent OpenAPI validation.
4. Separate staging VM + disposable PostgreSQL.
5. Migrations/grants/direct-login verifier/negative RBAC tests.
6. API/worker/web smoke, Nginx/TLS validation.
7. Backup/restore/PITR + rollback rehearsal.
8. Security/operations review и отдельное разрешение на production cutover.

Новый документ: QR_Sklad/RELEASE_READINESS_2026-12-14.md. Deployment runbook дополнен предупреждением о совпадающем имени systemd unit: QR_Sklad/deploy/REMOTE_START_GUIDE.md. Implementation status также синхронизирован.

## Жёсткие ограничения
Не менять qr-sklad-api.service, port 8000, .env, venv, Nginx, firewall, production DB/schema/roles, storage или real stock data. Не устанавливать candidate unit на текущий host. Не запускать migrations/worker/API на production. Не оплачивать GitHub Actions. Не merge PR #14/#17 без явного разрешения.

## Следующий порядок работы
Controlled runner и lock generation → exact-SHA build/test → isolated staging VM/DB → migration/role verifier → API/worker/web/TLS smoke → restore/rollback rehearsal → production change request. Каждый новый milestone фиксировать здесь же.


## RELEASE BUNDLE TOOLING — 14.12.2026

Добавлен fail-closed release bundle builder:
- QR_Sklad/scripts/build_release_bundle.py
- QR_Sklad/tests/test_release_bundle.py
- Синтетические тесты builder: 5 passed.
- Builder требует clean worktree и exact full SHA, проверяет 35 migrations и runtime allow-list, блокирует exports/secrets/images/archives/symlinks, формирует deterministic tar.gz, manifest и SHA-256 inventory.
- Обязательные lockfiles отсутствуют: QR_Sklad/requirements-runtime.lock и QR_Sklad/web/package-lock.json. Поэтому builder сейчас намеренно выдаёт RELEASE BLOCKED; archive не создавался.
- Нельзя генерировать lock вручную или обходить gate. Нужен controlled Python 3.12 + Node 22.14.0 builder.
- Новый документ: QR_Sklad/RELEASE_READINESS_2026-12-14.md; runbook дополнен командой: QR_Sklad/deploy/REMOTE_START_GUIDE.md.
- Текущий production systemd conflict остаётся: оба проекта используют имя qr-sklad-api.service, но разные users/working directories/runtime/ports. Candidate unit нельзя устанавливать на production host.
- Все остальные gates остаются: CI runner, backend/PostgreSQL integration, npm build, staging VM/DB, role verification, Nginx/TLS, backup/restore, rollback.


## LATEST RELEASE CHECKPOINT — 14.12.2026

- PR #14 current latest head after release tooling: bfaee71dcaa696eeaad348b188089d6c5228a2a8; application code baseline 9ec57bdc4d0bd7d662e7c6f6900caab0cd310197.
- PR #14 OPEN + DRAFT + NOT MERGED. Current main 4b198cc0d56ed5bfe808765a7a8a5c68b5d030f5; base a2fcfe05b89d839768f51e9bd0ed329fe6061789; compare 103 ahead / 4 behind; four main commits are diagnostic transcripts only. Recheck live refs before any merge.
- Added deterministic fail-closed release bundle builder and 5 synthetic tests; tests passed on synthetic Git fixtures, not on the application checkout.
- Both required lockfiles directly confirmed absent: QR_Sklad/requirements-runtime.lock and QR_Sklad/web/package-lock.json. No artifact created; builder intentionally blocks.
- PR #17 latest docs head 8d0b459015104c52547e9ce344a85aa2334270cb, still open draft.
- No workflows rerun, no payment/billing change, no production service/DB/migrations change.
- Full gate and server service collision: QR_Sklad/RELEASE_READINESS_2026-12-14.md.


## FINAL LIVE REF CHECKPOINT — 14.12.2026

Last live refs before this universal prompt synchronization:
- PR #14 application candidate: 9b0f53d71907aa28f695202ed136f3ab53404f6e; open, draft, not merged.
- PR #17 documentation branch: eefb67f8c8aadd08ee9836b3ce5e84188dda588a; open, draft, not merged.
- main: 4b198cc0d56ed5bfe808765a7a8a5c68b5d030f5.
- main vs PR #14: 106 ahead / 4 behind, merge base a2fcfe05b89d839768f51e9bd0ed329fe6061789; four main-only commits are diagnostic transcript housekeeping.
- These are pre-sync SHAs; always fetch current PR head before next change.
- Release bundle builder is committed; 5 synthetic tests passed. Both required dependency lockfiles are still missing, so no archive can be built.
- Production service conflict, staging requirements and all safety restrictions remain unchanged.


## EXACT-BLOB TEST EVIDENCE FOR RELEASE BUILDER — 14.12.2026

Проверено, что локальные Git blob hashes точно совпадают с файлами GitHub:
- builder: 24a92f82c1e63ca7709eead8bcd4e0cddbbc6dac;
- tests: 30e32c4b7ead90c8c6a69074110f98f16b0bd6cb.

На этих exact committed files:
- py_compile passed;
- 5/5 synthetic Git fixture tests passed;
- проверены deterministic archive/hash, allow-list contents, missing locks fail-closed, dirty worktree, secret rejection, wrong SHA.

Это только проверка release tooling, не application tests, не CI, не production/staging deployment. Lockfiles всё ещё отсутствуют; package archive не создавался.


## CORRECTION — automatic GitHub Actions runs after release tooling pushes (14.12.2026)

A previous note said no Actions workflows were triggered by the release-tooling commits. Correction: pushes to the integration branch automatically triggered the configured workflows; no manual rerun was initiated.

On exact HEAD 446a454697bcebe2cb8b273b50ba4ca82cc42ca0:
- web run #49350733872 — failure;
- backend run #49350733347 — failure.
Jobs API for both runs: runner_id=0, runner_name empty, steps=0; jobs ended in 2–3 seconds before any runner step. No build, typecheck, pytest or PostgreSQL test executed.
Additional backend run #49350712581 on prior SHA b648e97c114055ba80d98663d75a52ace93f4149 had the same runner_id=0 / steps=0 result.
This is not an application test failure and not a CI pass. It is another confirmed pre-runner allocation failure. Do not trigger blind reruns, alter workflow versions, change billing or add payment details.
The current prompt update itself may cause another automatic push-triggered run; check the live run list for its resulting SHA before claiming any CI state.


## LOCKFILE POLICY UPDATE — 14.12.2026

Release builder and CI were tightened to require three genuine dependency lockfiles, not only two:
- requirements-runtime.lock (runtime Python packages + hashes);
- requirements-test.lock (test toolchain + hashes);
- web/package-lock.json (npm lockfileVersion 3+).

Backend CI now uses pip --require-hashes, staging DB-role verification uses the runtime lock with hashes, and web CI uses npm ci. README/runbook document local development vs reproducible CI. All three lockfiles are still absent, so builder and these CI jobs remain intentionally blocked until resolver-generated lockfiles are committed. No versions or hashes have been fabricated.


## LOCKFILE POLICY UPDATE — 14.12.2026

The previous release builder requirement of two lockfiles was strengthened to three:
- QR_Sklad/requirements-runtime.lock — Python runtime transitive lock with SHA-256 hashes;
- QR_Sklad/requirements-test.lock — Python test-toolchain transitive lock with SHA-256 hashes;
- QR_Sklad/web/package-lock.json — npm lockfileVersion 3+.

CI install commands are now reproducible by design: Python uses pip --require-hashes; web uses npm ci. All three lockfiles are absent as of this update. Do not invent or handwrite package versions/hashes. Generate from the committed requirements/package.json on controlled Python 3.12 and Node 22.14.0 builders, commit genuine resolver outputs, then validate. Builder blocks until all three are present.

 
## CURRENT RELEASE ENGINEERING CHECKPOINT — 14.12.2026 (after lock-policy hardening)

Application candidate PR #14:
- branch: integration/qr-sklad-operational-mvp-2026-12-13
- latest reviewed head: d07872f93f4e47058e8b92f021a23d5e133c4412
- OPEN + DRAFT + NOT MERGED.
- One atomic commit updated release builder, its fixture tests, backend/web/staging CI install policy, README, runbook, release-readiness, status and this universal prompt.

Reproducible dependency policy was strengthened from two to THREE genuine lockfiles:
1. QR_Sklad/requirements-runtime.lock — full Python runtime pins + SHA-256 hashes.
2. QR_Sklad/requirements-test.lock — full test-toolchain pins + SHA-256 hashes.
3. QR_Sklad/web/package-lock.json — npm lockfileVersion 3+.

CI now uses pip install --require-hashes for backend test lock and staging runtime lock, and npm ci for web. Builder allow-list and fail-closed validation require all three locks. Synthetic builder fixture was updated with a test-lock fixture. No real lockfiles were created or hashes guessed; all three remain absent in the repository, so release bundle creation is still blocked.

Automatic Actions runs for exact head d07872f93f4e47058e8b92f021a23d5e133c4412:
- backend #49351542515 and web #49351542518 failed before runner allocation; all jobs runner_id=0, steps=0.
- Duplicate push/PR-triggered runs #49351524975 (backend) and #49351525273 (web) show the same pre-runner failure.
No Python tests, PostgreSQL tests, npm ci, typecheck or frontend build ran. This is a GitHub runner allocation failure, not an application test result. No manual rerun, payment or billing change was made.

The builder's 5/5 synthetic test evidence belongs to its earlier exact committed version; the latest lock-policy changes have NOT been executed in CI or locally yet. Do not claim the revised builder passed tests until verified on a runner. PR #14 remains Draft. Production is unchanged.


## LOCKFILE GENERATION PROCEDURE — exact reproducible commands

Use a disposable controlled builder, not the production host:
- Linux x86_64;
- Python 3.12;
- Node.js 22.14.0 (npm 10.x);
- network access to the configured package registries;
- clean checkout at the reviewed candidate SHA.

Python locks:
~~~sh
python3.12 -m venv /tmp/qr-sklad-lock-venv
. /tmp/qr-sklad-lock-venv/bin/activate
python -m pip install --upgrade pip pip-tools
pip-compile --resolver=backtracking --generate-hashes \
  --output-file QR_Sklad/requirements-runtime.lock \
  QR_Sklad/requirements-runtime.txt
pip-compile --resolver=backtracking --generate-hashes \
  --output-file QR_Sklad/requirements-test.lock \
  QR_Sklad/requirements-test.txt
~~~

Web lock:
~~~sh
cd QR_Sklad/web
node --version
npm --version
npm install --package-lock-only --ignore-scripts --no-audit --no-fund
node -e "const p=require('./package-lock.json'); if(p.lockfileVersion<3) process.exit(2)"
npm ci --no-audit --no-fund
npm run build
cd ../..
~~~

Then verify Python locks contain SHA-256 hashes, use a clean Git diff review, and run:
~~~sh
python -m pip install --require-hashes -r QR_Sklad/requirements-runtime.lock
python -m pip install --require-hashes -r QR_Sklad/requirements-test.lock
~~~
Commit only genuine resolver-generated files. Never run this on the live production host, never paste lock content into chat, and never handwrite/fabricate hashes. After commit, re-run the fail-closed builder at that exact SHA and verify archive checksum/manifest independently.


## SERVER CHECKPOINT RECONCILIATION — 14.12.2026 (confirmed user-provided command output)

This checkpoint corrects older blanket statements that the server had never been synchronized or that the server checkout was only the separate `/opt/qr-sklad` integration clone. Keep the two checkouts distinct:

- The user's server working copy `~/Project-Systems` was successfully fast-forwarded on 13.12.2026 to `origin/main` SHA `57c8e11` (short SHA as recorded in the server transcript). Before sync it was `a2db73c`; a safety stash `stash@{0}: backup-before-main-sync-2026-12-13` was created and must not be dropped/applied automatically.
- After sync, `git status --short --branch` was clean: `main...origin/main`. `Sklad_Proekt/.env` (mode 600), `.venv`, and `backend/app/main.py` were present. Never read or print .env values; preserve the stash and local environment.
- On that synchronized checkout, the corrected test invocation `PYTHONPATH=backend .venv/bin/python -m pytest backend/tests -q` passed **7 tests**. `PYTHONPATH=backend .venv/bin/python -m compileall -q backend/app backend/alembic` passed, and imports of `app.main.app`, config settings and DB engine succeeded. These checks validate the small FastAPI scaffold/catalog tests only, not the separate WSGI/Gunicorn runtime in PR #14.
- Initial pytest without `PYTHONPATH=backend` failed collection with `ModuleNotFoundError: app`; the corrected invocation passed. Do not misreport the first attempt as an application test failure.
- A TestClient attempt did not reach /health because Starlette could not import the absent `httpx2` package. Do not install dependencies on production merely to satisfy this check. A curl-based endpoint check was proposed but not confirmed as executed.
- At that recorded snapshot, `ss -ltnp` showed PostgreSQL 127.0.0.1:5432, SSH :22 and resolver only; no FastAPI/Uvicorn/Gunicorn listener was shown. Treat this as a dated snapshot, not current live service status.
- Alembic read-only inspection on 14.12.2026: `alembic current` connected to PostgreSQL but printed no revision; `alembic_version` was not found; `backend/alembic` had env.py/README/script.py.mako but no `versions` directory in the shown listing. No migrations or schema writes occurred. Do not run Alembic upgrade/autogenerate or PostgreSQL integration tests against `qr_sklad`.
- PR #17 documentation body independently confirms the fast-forward sync, preservation of .env/.venv and stash, and corrected pytest invocation. Its latest live head at this checkpoint is `0a12d7bd4ea6b80ea38d825c89e8e3e81b492481`, OPEN + DRAFT + NOT MERGED; base `main` SHA `4b198cc0d56ed5bfe808765a7a8a5c68b5d030f5`.
- PR #14 application candidate latest live head at this checkpoint is `743d106f91446f9e0f9bb0e7db84e144a3335874`, OPEN + DRAFT + NOT MERGED; its base is older (`a2fcfe05...`). Reconcile main/base divergence before any merge; do not merge either PR automatically.

This checkpoint does NOT establish that PR #14 runtime has been installed on the server, that the candidate service is running, or that the candidate migrations/roles/schema have been applied. The main-branch FastAPI scaffold and the PR #14 WSGI runtime remain separate implementations. Do not overwrite the existing service or change production DB/configuration. Preserve all prior release gates: three real lockfiles, exact-SHA build/test evidence, isolated staging PostgreSQL 16, role/RBAC checks, frontend build, TLS/Nginx, backup/restore and rollback rehearsal.

Next safe server work is read-only diagnosis only: verify current branch/SHA/status, listener/service names, and test commands against the exact synchronized checkout; do not print secrets or mutate services/DB. Any new server command should be proposed as read-only and output redacted. Update this prompt after each verified milestone.


## LIVE REPOSITORY CHECKPOINT AFTER SERVER RECONCILIATION — 14.12.2026 21:48 local

- Integration PR #14 is OPEN + DRAFT + NOT MERGED. Live head after the server-checkpoint docs sync: `8a6602da10833c735d949e0dbf187837dcea0fa6`. GitHub currently reports `mergeable=false`; do not merge or force-update. Compare `main` vs integration branch: `main` SHA `4b198cc0d56ed5bfe808765a7a8a5c68b5d030f5`, 119 commits ahead on candidate / 4 behind, common merge base `a2fcfe05b89d839768f51e9bd0ed329fe6061789`. Reconcile the four main-only commits and inspect conflicts before any rebase/merge.
- The latest docs commit `e76dce9252d6fc960955c5d2dcdcf195cc2b3139` triggered automatic backend run #49352478452 and web run #49352478501. Backend jobs (Python 3.11/3.12/3.13 and PostgreSQL 16) all had `runner_id=0`, `steps=[]`; web-build also `runner_id=0`, `steps=[]`. Both failed before runner assignment in 2–3 seconds. No tests, npm install/build, typecheck or PostgreSQL suite executed. This is infrastructure pre-runner failure, not an application test failure and not a CI pass. Do not blind-rerun or change billing/payment.
- Three real lockfiles remain absent: `QR_Sklad/requirements-runtime.lock`, `QR_Sklad/requirements-test.lock`, `QR_Sklad/web/package-lock.json`. The release builder remains intentionally fail-closed; no archive/manifest has been produced.
- The server-sync correction is now recorded in this universal prompt, `QR_Sklad/CURRENT_IMPLEMENTATION_STATUS.md`, and `QR_Sklad/RELEASE_READINESS_2026-12-14.md`. It distinguishes the synced server `~/Project-Systems` main checkout at recorded short SHA `57c8e11` from the separate PR #14 WSGI/Gunicorn candidate and the `/opt/qr-sklad` source checkout. The 7 passed tests apply only to the main-branch FastAPI scaffold/catalog tests.
- Latest universal prompt blob after this checkpoint update is the file being committed now; re-fetch live PR head and workflow runs after the commit. Do not assume this SHA is the final head until verified.

Immediate next safe actions: inspect the four main-only commits and why PR #14 is non-mergeable; do not merge blindly. Obtain a disposable controlled builder for genuine locks and exact-SHA app checks, then a separate staging VM/DB for candidate runtime. No SSH/shell action is available from this session; do not claim fresh server verification. No production services, DB, .env, .venv, stash or real data may be changed.


## SERVER HANDOFF PREPARATION — 14.12.2026 (latest repository reconciliation)

The owner confirms direct server terminal access and will execute a prepared command sequence. Assistant has no SSH/terminal tool in this session; never claim to have run commands on the host. First interaction must be a read-only diagnostic phase; user will paste output. Do not issue deployment, git mutation, package installation, service restart, migration, or DB write commands until the diagnostics are reviewed and a separate step is approved.

### Reconciled Git facts
- Current PR #14 head at this check: `f62d27b3de5ed321dfaef6b33b54170c036eaa48`, OPEN + DRAFT + NOT MERGED; GitHub latest `mergeable=true`. Its base remains common ancestor `a2fcfe05b89d839768f51e9bd0ed329fe6061789` (older than current main).
- Current PR #17 head: `0a12d7bd4ea6b80ea38d825c89e8e3e81b492481`, OPEN + DRAFT + NOT MERGED; latest GitHub `mergeable=true`.
- main head at this check: `4b198cc0d56ed5bfe808765a7a8a5c68b5d030f5`. Comparing main against PR #14 base/merge base shows exactly 4 main-only commits whose diff touches only two diagnostic transcript files: `Sklad_Proekt/diagnostics/2 ответ от сервера` and `Sklad_Proekt/diagnostics/server-response-2026-12-13.txt`. Earlier generic comparison 119 ahead/4 behind described the full candidate history relative to current main, not four missing application-code commits. Do not cherry-pick or merge transcript files into the runtime branch without reviewing.
- A committed diagnostic transcript from a pre-sync server snapshot shows `main...origin/main [behind 33]`, modified project context/prompt, untracked `Sklad_Proekt/backend/`, untracked `alembic.ini`, backups, and malformed pager artifacts named `-files --others --exclude-standard` and `e --short HEAD`. This is an older recorded snapshot and conflicts with the later reported fast-forward to `57c8e11` and clean tree. It is NOT proof of current server state. The next read-only terminal check must resolve this discrepancy before any mutation. Do not delete these files or stash/pop/clean/reset them.
- The transcript also confirms origin/main at that historical snapshot contained only a FastAPI /health scaffold and catalog test, no model tables or Alembic revisions. This remains a historical GitHub-main fact; do not confuse it with the separate PR #14 WSGI/Gunicorn runtime and its 35 SQL migration scripts.
- PR #14 latest CI jobs continue to fail before runner assignment (`runner_id=0`, empty steps); no build/test job actually executed. Three lockfiles remain absent; release builder must fail closed. No Actions billing changes.

### First user-executed server diagnostic (read-only only)
Run from `~/Project-Systems`; do not use sudo, do not open .env, and do not paste secrets. Collect: UTC timestamp; branch/HEAD/upstream; porcelain status; tracked diff stats; only names of untracked files (first 100); stash list; Python/Node versions; presence (not contents) of expected lockfiles; systemd active-state and non-secret unit metadata; listening TCP ports. No git fetch/pull, no package install, no tests that write DB, no DB queries, no migrations, no service actions.

After output review, choose the canonical candidate and create a disposable isolated worktree/build environment. Preserve any local modifications, untracked files, backups and stash. Before merge or deployment, reconcile base divergence and get explicit approval for production-impacting actions. The production database `qr_sklad` is never a test database.


## LIVE SERVER DIAGNOSTIC RESULT — 14.12.2026 17:51 UTC (user-provided terminal output)

Verified from `qradmin@qr-sklad-server` in `~/Project-Systems`:
- Host reports Ubuntu Linux kernel `6.8.0-155-generic`, x86_64. UTC timestamp reported `2026-12-14 17:51:57`.
- Branch `main`; HEAD `57c8e11997929777cca2bb0566630a6f5bf950fe`; upstream `origin/main`; local `origin/main` ref matches exactly. No fetch was run in this diagnostic, so remote freshness beyond the locally cached ref is not established.
- `git status --short --branch` is clean (`## main...origin/main`); unstaged/staged diff stats empty; no untracked files were listed.
- Stash `stash@{0}: backup-before-main-sync-2026-12-13` still exists; do not drop, apply or pop.
- System Python and project venv Python both `3.12.3`. Node/npm are absent.
- All inspected lockfiles absent: `QR_Sklad/requirements-runtime.lock`, `QR_Sklad/requirements-test.lock`, `QR_Sklad/web/package-lock.json`, `Sklad_Proekt/backend/requirements.lock`.
- `qr-sklad-api.service` is active/running as `qradmin:qradmin`, working directory `/home/qradmin/Project-Systems/Sklad_Proekt/backend`, ExecStart uses `.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000`, PID 709. Listener `127.0.0.1:8000` owned by PID 709.
- PostgreSQL listens on `127.0.0.1:5432`; SSH on port 22. No other app listener shown.
- Home filesystem: 48G total, 8.2G used, 38G available.
- Output was pasted with terminal echo interleaving some commands, but all relevant sections and values above are visible and internally consistent. No secrets were exposed.

Interpretation: this confirms a clean server checkout at the recorded SHA and a live FastAPI process from `Sklad_Proekt/backend`. It does not prove remote origin is current, /health is responding, PostgreSQL schema is ready, or that the PR #14 WSGI runtime is deployed. Do not change service, DB, stash, environment, or working tree. The production service must be treated as live and protected.

Next interaction is a second read-only verification only: GET /health and /openapi.json on localhost; list tracked backend paths and migration filenames; show installed package versions without printing environment variables; inspect only non-secret project metadata. No DB writes/queries, migrations, package installation, git fetch/pull, service restart, or file modifications. After results, prepare an isolated worktree/build environment and staging plan.


## SECOND SERVER VERIFICATION — 14.12.2026 17:52 UTC (user-provided output)

Read-only verification on `qr-sklad-server`:
- `GET http://127.0.0.1:8000/health` returned HTTP 200, server uvicorn, JSON `{"status":"ok"}`.
- `GET /openapi.json` returned OpenAPI 3.1.0, title `QR-Склад API`, version `0.1.0`, exactly one path: `GET /health`.
- Git-tracked `Sklad_Proekt/backend` files comprise the FastAPI scaffold, Alembic config skeleton, app package skeleton, permissions catalog, one catalog test, and requirements. No tracked domain model/service/router modules beyond skeletons.
- `Sklad_Proekt/backend/alembic/versions` does not exist; no migration filenames were listed.
- Installed venv versions match requirements: fastapi 0.168.0, uvicorn 0.56.0, SQLAlchemy 2.1.10, alembic 1.20.1, psycopg 3.3.10, pydantic-settings 2.16.4.
- Git remains at `57c8e11997929777cca2bb0566630a6f5bf950fe`, clean `main...origin/main`.

Interpretation: current production API process is reachable and healthy at process/health-endpoint level, but OpenAPI exposes only health. This is a scaffold, not a functionally complete warehouse application. No Alembic revisions exist in this server checkout. Matching installed package versions only establish environment alignment with its six direct requirements, not a complete transitive reproducible lock. Do not treat this health check as acceptance of the integration candidate. No DB was queried; no writes, installs, or service actions occurred.

Next engineering milestone: establish the canonical integration candidate from GitHub PR #14 versus current main, inspect exact diff and migration/runtime contents, reconcile PR base divergence safely, and build a disposable isolated worktree. Server main remains untouched. Lockfiles, frontend package lock, full test suite, independent OpenAPI validation, and isolated PostgreSQL test database remain release blockers. Continue to update this universal prompt and release-readiness record at each milestone.


## CURRENT CANDIDATE AUDIT — 14.12.2026 (GitHub verified; supersedes earlier historical SHA/counts)

### Exact refs and divergence
- Current GitHub main at audit: 78ca3414dc7803a8b7ce9f8ffacabe3ef229b5f5.
- PR #14 head / integration branch at audit: f203a60763f6859bc14f9c84dbbf7acc59a3591d (includes latest prompt/readiness documentation commits).
- PR #14 remains OPEN, DRAFT, NOT MERGED; GitHub reports mergeable=false; PR base is main at stale base SHA a2fcfe05b89d839768f51e9bd0ed329fe6061789.
- Exact compare current main -> candidate: diverged, candidate ahead 126, main ahead 7, merge base a2fcfe05b89d839768f51e9bd0ed329fe6061789.
- Reverse compare identifies main-only changes since merge base in exactly three paths: this universal prompt plus two diagnostic transcripts (Sklad_Proekt/diagnostics/2 ответ от сервера, Sklad_Proekt/diagnostics/server-response-2026-12-13.txt). The 7 main-only commits do not include other application paths, but this does NOT make a merge conflict-free or authorize merge/rebase.
- PR #14 diff reports 111 changed files, 29,448 additions, 23 deletions. Candidate includes 35 numbered SQL migrations, WSGI/Gunicorn runtime, React/TypeScript/Vite web client, OpenAPI, tests, deployment templates/runbooks.
- Candidate runtime entrypoint: qr_sklad_runtime.api:create_app() under Gunicorn; worker is separate. FastAPI under Sklad_Proekt/backend is a different scaffold and must not be combined or substituted.

### Newly verified release blockers in candidate HEAD
- QR_Sklad/requirements-runtime.txt contains open ranges: psycopg[binary]>=3.2,<4 and gunicorn>=23,<24; no runtime lock exists.
- QR_Sklad/requirements-test.txt contains open ranges for pytest, hypothesis, pypdf, psycopg[binary], PyYAML; no test lock exists.
- QR_Sklad/web/package.json pins direct React/Vite/TypeScript dependencies, but QR_Sklad/web/package-lock.json is absent.
- Backend CI workflow reference-model job runs pip install --require-hashes -r QR_Sklad/requirements-test.lock, but that lockfile is absent. Its PostgreSQL job instead installs unlocked requirements-test.txt. Thus backend CI has a definite dependency-file mismatch/blocker.
- Web CI runs npm ci, but package-lock is absent, another definite blocker.
- README describes local npm install; release policy correctly requires package lock + npm ci for reproducibility. Do not hand-write lockfiles or invent hashes. Generate via controlled resolver/build environment and verify clean installs.
- Candidate API systemd template runs Gunicorn as separate qr-sklad user in /opt/qr-sklad/QR_Sklad, port 8080, with /etc/qr-sklad/api.env. Existing production is a different FastAPI service as qradmin, port 8000. They are not drop-in replacements. Staging must use isolated service identity/config/port/database and separate host/path or isolated VM; do not overwrite current unit or proxy routing.

### Current server state cross-reference
User-provided live diagnostics verified server checkout main at 57c8e11997929777cca2bb0566630a6f5bf950fe, clean, with active FastAPI health-only API on 127.0.0.1:8000; OpenAPI reports only GET /health. The local cached origin/main ref matched at diagnostic time; no fetch was performed then. Production DB was not queried. Current process must remain untouched.

### Next authorized engineering stage (not production deployment)
Prepare a separate review worktree for exact candidate SHA f203a60763f6859bc14f9c84dbbf7acc59a3591d, after fetching the integration branch into the existing local Git repository. Keep ~/Project-Systems on main, do not reset/clean/stash/pop, do not touch service or DB. Verify worktree SHA and clean status. Review candidate files and tests there. Only after exact-SHA review, generate lockfiles in isolated build environment, run Python tests and frontend build, validate OpenAPI independently, then provision isolated PostgreSQL 16 test/staging DB and execute migrations/test suite. No production migration, service replacement, Nginx change, bootstrap admin, or live cutover without explicit approval.


## ISOLATED SERVER REVIEW WORKTREE CREATED — 14.12.2026 (user-provided terminal output)

Verified on qr-sklad-server:
- Fetched exact remote branch `integration/qr-sklad-operational-mvp-2026-12-13` from GitHub; fetched ref SHA exactly matched expected candidate `e80310f271c301e6dc4c98534a766a77ee3e9b39`.
- Created detached Git worktree at `/home/qradmin/Project-Systems-review-qr-sklad-e80310f` using that exact SHA.
- Worktree reports `## HEAD (no branch)` with no dirty files.
- Exactly 35 SQL migration files found under `QR_Sklad/db/migrations`.
- Python runtime lock, Python test lock, and web package-lock are all absent in this checkout.
- Original `~/Project-Systems` remains on `main` at `57c8e11997929777cca2bb0566630a6f5bf950fe`, clean. Fetch updated the local remote-tracking ref for the integration branch only; it did not switch or modify main.
- No service, environment, dependency, database, or production files were changed by these commands.

Milestone: isolated review checkout exists and exact SHA is verified. This is not a release build and not production-ready. Next: inspect candidate's dependency metadata, scripts, runtime configuration, migration runner, and test collection without installing packages or connecting to production DB. Then create a reproducible dependency lock in a separate disposable build environment, not in production venv. Keep current service and DB untouched.


## CANDIDATE SOURCE INVENTORY — 14.12.2026 (verified from user terminal output)

In isolated worktree `/home/qradmin/Project-Systems-review-qr-sklad-e80310f` at `e80310f271c301e6dc4c98534a766a77ee3e9b39`:
- Worktree remains detached and clean; main checkout remains clean at `57c8e11997929777cca2bb0566630a6f5bf950fe`.
- Project directories: db/migrations, db/operations, deploy, integrations, runtime, scripts, tests (including postgres), web.
- Python dependency manifests only: requirements-runtime.txt (psycopg[binary]>=3.2,<4; gunicorn>=23,<24) and requirements-test.txt (pytest>=8,<10; hypothesis>=6.100,<7; pypdf>=5,<7; psycopg[binary]>=3.2,<4; PyYAML>=6,<7). No pyproject/setup.cfg/pytest.ini/tox.ini appeared in queried paths.
- Frontend package.json pins React/react-dom 19.2.0, @types/react and @types/react-dom 19.2.2, @vitejs/plugin-react 5.0.4, TypeScript 5.9.3, Vite 7.1.12. Scripts: dev, typecheck, build (typecheck + check:public + vite build), check:public. package-lock remains absent.
- Tests discovered: 8 non-Postgres modules (test_api_worker, test_bootstrap_staging_preflight, test_deployment, test_http_contract, test_openapi_contract, test_permission_contract_matrix, test_release_bundle, test_runtime) and 10 PostgreSQL integration modules (auth_worker, commands, emergency_paper_reconciliation, idempotency_workers, moysklad_inbox, procurement, projects_bom, reconciliation, schema, transfers).
- Deployment artifacts include API/worker systemd templates, env examples, Nginx example, PostgreSQL PITR example, readonly repo connector, deployment README, remote start guide, staging verification plan. Scripts include backup_postgres.sh, build_release_bundle.py, restore_drill.sh.
- Exactly 35 migration files present, numbered 0001 through 0035, in order.
- Runtime entrypoints qr_sklad_runtime/api.py and worker.py.
- Node/npm are absent on the production server (verified in previous diagnostic). Do not install them on production merely to build frontend.

Interpretation: inventory is complete enough to plan the isolated build, but no dependency install/build/test/migration has yet been performed on this worktree. Presence of SQL migration files does not prove clean-database migration success. Next inspect test environment guards, runtime config and scripts, CI definitions, and supported Node/Python versions without reading secrets or connecting to production DB. Generate Python locks in a disposable build environment with hashes and npm package-lock using a supported Node LTS environment. Keep production service/database untouched.


## LIVE REVIEW WORKTREE — test isolation, runtime DSN and migration deployment audit (14.12.2026)

User-provided terminal output from detached worktree `/home/qradmin/Project-Systems-review-qr-sklad-e80310f`, exact code SHA `e80310f271c301e6dc4c98534a766a77ee3e9b39`:
- Worktree remains clean and detached; main checkout remains clean at `57c8e11997929777cca2bb0566630a6f5bf950fe`.
- PostgreSQL test modules and PostgreSQL-marked tests read only `QR_SKLAD_TEST_DSN`; when it is absent, pytest marks those tests skipped. Seven occurrences in `tests/test_runtime.py` and all ten `tests/postgres` modules use this guard. Therefore a no-DSN run is not PostgreSQL acceptance evidence; preserve the dedicated test-only variable and never populate it from production `QR_SKLAD_DSN`.
- Runtime API/worker use `QR_SKLAD_DSN`. Bootstrap admin additionally requires `QR_SKLAD_BOOTSTRAP_LOGIN`, `QR_SKLAD_BOOTSTRAP_DISPLAY_NAME`, `QR_SKLAD_BOOTSTRAP_PASSWORD`, and explicit `QR_SKLAD_BOOTSTRAP_CONFIRM=CREATE_FIRST_ADMIN`. Worker requires `QR_SKLAD_WORKER_ACTOR_ID`; optional worker controls include log level, batch limit, polling interval and notification webhook settings. Staging verifier requires separate `QR_SKLAD_STAGING_API_DSN` and `QR_SKLAD_STAGING_WORKER_DSN`, both explicitly `sslmode=verify-full`, same isolated PostgreSQL 16 endpoint, distinct login credentials; it reports sanitized output and fails closed when absent.
- Search of runtime/scripts/docs found no standalone migration runner or schema migration ledger in the candidate. Operational instructions use an ordered shell loop over `db/migrations/*.sql`, invoking `psql -v ON_ERROR_STOP=1 -f` separately for each file. README says apply 0001–0035 in numeric order. Do not infer exactly-once tracking, per-file transaction semantics, or safe resume behavior until SQL files and migration guide are inspected. Treat the 35 scripts as an ordered one-time baseline for a newly provisioned isolated database; do not run them against production or an existing/shared DB.
- The release builder source was inspected: exact 40-char expected SHA must equal HEAD; Git tree must be clean including untracked; output must be outside repository; dependency lockfiles must exist; Python locks must include SHA-256 hashes and pinned versions; npm lockfile must be valid lockfileVersion >=3; required runtime files and migrations 0001–0035 are checked; only explicit allow-listed paths are packaged; unsafe file types/secrets are rejected; archive inventory is compared to Git tree; manifest marks `staging_candidate` and `production_approval=false`. It intentionally refuses current checkout because all three locks are absent.
- Staging plan is explicitly a plan, not evidence. It requires isolated PostgreSQL 16, distinct least-privilege API/worker login roles, direct TLS-verified logins, positive/negative grants, API/worker smoke tests, retained redacted evidence and second reviewer sign-off. CI SET ROLE tests are not a substitute for direct staging logins.
- Five GitHub workflow files were listed in the worktree. Earlier CI evidence is still not proof of execution; current PR #14 remains OPEN + DRAFT + NOT MERGED and latest GitHub read reports mergeable=false. Exact current PR head at this update: `97992eb82ec111983a4bc658d2d0254b10e9f035`. The user's isolated worktree remains pinned at older application code SHA `e80310f...`; do not silently change it or claim it contains later documentation commits.

Next safe review: inspect transaction boundaries/idempotency and dependencies of migrations (read-only), the exact CI workflow steps and run status, and the bootstrap/restore scripts. Then run only non-Postgres tests in a disposable Python environment after dependency locks/build plan is approved. No package installation on production venv, no production DB access, no service changes, no migrations, and no merge/deploy without explicit approval.


## LIVE REVIEW — migration 0030 and actual CI run (14.12.2026)

Operator-provided output from isolated server worktree at `e80310f271c301e6dc4c98534a766a77ee3e9b39`; worktree clean, main clean at `57c8e11997929777cca2bb0566630a6f5bf950fe`.

- Read-only fetch of exact migration `0030_user_role_assignment_history.sql` confirms it has no explicit BEGIN/COMMIT, no migration ledger, and no IF NOT EXISTS guards. It creates `qr_sklad.user_role_events`, two indexes and backfills existing `user_roles`. In contrast, migrations 0001–0029 and 0031–0035 visibly start/commit transactions (0030 is the exception). The documented psql loop uses one psql process per file with ON_ERROR_STOP, which does not make a whole file atomic absent explicit BEGIN. Therefore 0030 can leave partial objects/data if an intermediate statement fails, and cannot safely be replayed as-is. Do not run the full chain until a reviewed correction or controlled one-time recovery procedure is approved. Do not silently edit published migration history; prefer a documented staging-only baseline strategy or append-only corrective migration after architecture review.
- Backup script creates custom-format pg_dump, chmod 0700 directory, umask 077, validates with pg_restore --list and writes SHA-256 sidecar. It does not itself prove restore viability or business-level consistency.
- Restore drill requires explicit RESTORE_TO_ISOLATED_DATABASE confirmation, target DB suffix _restore or _drill, checksum sidecar, then pg_restore --clean --if-exists --exit-on-error and a products count. It is destructive to that named restore target; never run without explicit isolated target confirmation. A count-only query is not full business invariant validation.
- Exact GitHub Actions evidence for code SHA e80310f: push workflow run 49353478890, “QR-Sklad backend checks”, completed with conclusion FAILURE. All four jobs failed: Python 3.11, 3.12, 3.13 reference-model jobs and PostgreSQL 16 schema/API/concurrency job. No PR-event runs were returned for that SHA; no combined commit statuses. Job log download returned NOT_FOUND, so exact failure step is unavailable. Do not infer tests ran or passed. Given the missing requirements-test.lock, reference-model lock-install step is a known likely blocker, but without logs this remains an inference, not verified failure cause. PostgreSQL job uses unlocked requirements-test.txt and applies all 35 migrations to a disposable GitHub postgres:16 service before running tests.
- Frontend workflow uses Node 22.14.0 and npm ci, so absent package-lock.json is a known blocker to reproducible web CI. Staging workflow is manual, requires boolean explicit isolated staging confirmation and protected GitHub environment secrets; it installs from missing requirements-runtime.lock, so cannot be accepted as runnable until lock generated and actual run evidence exists.

Current blockers: fix migration 0030 atomicity/replay policy without rewriting published history casually; obtain exact CI logs or rerun only after real locks exist; create and verify three resolver-generated lockfiles on controlled builders; run disposable PostgreSQL 16 tests; do full restore drill plus business invariants; no production changes, no migration execution on production, no merge/deploy without explicit approval.


## АКТУАЛЬНАЯ КОНТРОЛЬНАЯ ТОЧКА — 14.12.2026 (GitHub exact-head audit)

Эта запись добавлена после синхронизации release readiness и CURRENT_IMPLEMENTATION_STATUS. Она имеет приоритет над более ранними историческими записями.

### Цель пользователя
Подготовить исправленную архитектуру QR-Склад в GitHub до безопасного переноса на сервер. Пользователь имеет доступ к серверному терминалу и будет выполнять только подготовленные команды. Ассистент может работать с GitHub, но не имеет SSH/terminal доступа и не может запускать Docker/Podman на сервере. Не выдавать команды production-переноса до прохождения release gates.

### Точный GitHub state на момент аудита
- Repo: `k-sharov-reg-gpt/Project-Systems`.
- Branch: `integration/qr-sklad-operational-mvp-2026-12-13`.
- Branch HEAD до этого prompt update: `f67d6bac4c9b8ffbc916dc48811c0b259af19a03`.
- PR #14: OPEN, DRAFT, NOT MERGED; GitHub mergeable=false.
- Current main HEAD: `fdd63db8faf44f79e8199e74f0b887f049d8abac`; candidate ahead 165 / main ahead 11; merge base `a2fcfe05b89d839768f51e9bd0ed329fe6061789`. Не выполнять merge/rebase без path-level review main-only changes и явного решения.

### CI and lockfiles
- Backend and web Actions workflows are ACTIVE.
- Exact HEAD `f67d6bac4c9b8ffbc916dc48811c0b259af19a03` has no returned push or pull_request workflow runs. This is NOT PASS and NOT FAIL; no run evidence.
- Backend reference-model job requires missing `QR_Sklad/requirements-test.lock`; PostgreSQL job installs unlocked `requirements-test.txt`. Web job runs `npm ci` while `QR_Sklad/web/package-lock.json` is absent. Staging workflow requires missing `QR_Sklad/requirements-runtime.lock`.
- Do not hand-author lockfiles or invent package hashes. Generate all three only through the disposable container harness / controlled resolver. Harness is not yet run. Production server has no Docker/Podman; do not install tooling or dependencies on production for this purpose.
- Historical Actions runner_id=0 failures belong to older SHAs; do not claim current runner outage as confirmed for f67d6ba. Current exact SHA has no runs.

### Implementation/validation evidence
- PostgreSQL migration runner exists and statically normalizes outer transaction markers for all 35 SQL files. No migration execution has been evidenced.
- No confirmed exact-SHA Python test pass, PostgreSQL 16 test/migration pass, frontend typecheck/build, lock verification, restore drill, isolated staging smoke test, or release bundle/manifest.
- Release builder intentionally blocks until runtime/test Python locks and npm package-lock exist.
- Candidate is WSGI/Gunicorn API + separate worker + PostgreSQL 16 + React/Vite PWA. Existing production FastAPI/Uvicorn service is a separate scaffold and must remain untouched until an approved architecture/cutover plan exists.

### Release status
**NOT READY FOR SERVER TRANSFER.** PR #14 remains Draft. Required sequence: review 11-commit main divergence; resolve exact-SHA lock generation and dependency consistency; execute disposable Python/npm/PostgreSQL validation; obtain trustworthy CI/controlled-runner evidence; build and inspect exact-SHA allow-listed release bundle + SHA-256 manifest; perform isolated staging DB/API/worker tests; rehearse backup/restore and rollback; then prepare production preflight and transfer commands for explicit approval.

### Safety boundaries
No production service, Nginx, firewall, PostgreSQL, database, roles/grants, real inventory, environment files or secrets may be changed/read. No production migrations, merge, deploy, or cutover without separate explicit user approval. Never read or ask user to paste .env, DSNs, passwords, tokens, private keys or production data. The user will execute server commands; never claim assistant executed them.

Обновлены: `QR_Sklad/RELEASE_READINESS_2026-12-14.md`, `QR_Sklad/CURRENT_IMPLEMENTATION_STATUS.md`. Обновлять этот универсальный промт после каждого следующего milestone; в каждой записи фиксировать точный HEAD и отделять static inspection от executed evidence.


## СВЕЖАЯ КОНТРОЛЬНАЯ ТОЧКА — 14.12.2026 (CI dependency lock consistency)

- HEAD до этого обновления универсального промта: `6cdf5fc2be07fdb8702610f2aeba4605eb69e475`.
- В `.github/workflows/qr-sklad-backend-tests.yml` исправлен второй путь установки Python test dependencies: PostgreSQL 16 job теперь тоже использует `pip install --require-hashes -r QR_Sklad/requirements-test.lock`. Ранее он обходил lock и устанавливал requirements-test.txt без hash verification. Lockfile ещё отсутствует, поэтому CI пока не может считаться готовым.
- Exact-SHA lookup для push и PR runs на `6cdf5fc2be07fdb8702610f2aeba4605eb69e475` вернул пусто на момент проверки. Новый workflow change не подтверждён выполнением.
- Предыдущий backend run `49369263692` на `e9cb583b990a2572179fa3ef66770e7a45b1ddeb` — FAILURE; четыре jobs, steps пустые, logs недоступны (BlobNotFound). Точная причина не установлена, тесты нельзя считать запущенными или пройденными.
- Web workflow этим изменением не запускался; `web/package-lock.json` отсутствует, npm ci не подтверждён.
- Reverse compare показывает 11 main-only commits, изменения только в трёх путях: universal prompt + два diagnostic transcript. Prompt изменён на обеих ветках. Сохранить оба transcript и вручную сверить prompt; не merge/rebase автоматически.
- Три lockfiles всё ещё отсутствуют; migration runner/harness не запускались; exact-SHA tests, npm build, PostgreSQL 16 validation, staging, restore/rollback, bundle и SHA manifest не подтверждены.

**Решение:** NOT READY FOR SERVER TRANSFER. PR #14 remains OPEN + DRAFT + NOT MERGED. Production untouched. Следующий реальный gate — resolver-generated lockfiles, затем executable isolated validation and verifiable CI. Не выдавать команды production deployment до прохождения всех gates.


## ПОСЛЕДНЯЯ КОНТРОЛЬНАЯ ТОЧКА — 14.12.2026 (tagged exact-SHA release bundle)

- HEAD до этого обновления промта: `aa665d61e951f8fdef98d0f096d83538db176197`.
- Добавлен workflow `.github/workflows/qr-sklad-release-bundle.yml`, который запускается только при push tag `qr-sklad-candidate-*`. Он проверяет, что tag SHA = checkout HEAD = текущий integration branch HEAD, запускает `build_release_bundle.py` и публикует три артефакта: tar.gz, manifest JSON, SHA-256 sidecar. Workflow не выполнялся; tag и artifacts отсутствуют. Не создавать candidate tag до прохождения тестов и lockfile gate.
- Workflow fail-closed, если отсутствует любой из трёх lockfiles.
- Latest observed backend run `49369428337` на SHA `91ab908ea71b7c6db0a7dc2bfc5a897efbb7ba1a` — FAILURE, четыре jobs. PostgreSQL job returned empty steps; logs BlobNotFound. Точная причина неизвестна, test execution/pass не подтверждены. Это run до добавления release-bundle workflow.
- Main-only compare: 11 commits и только три изменённых пути (universal prompt + два diagnostic transcript). Сохранять transcripts; prompt changes need deliberate reconciliation. Не выполнять merge/rebase автоматически.
- PR #14 remains OPEN + DRAFT + NOT MERGED. Three lockfiles absent. Нет доказательств successful exact-SHA Python/PostgreSQL/npm tests, staging, restore/rollback, bundle or artifact. Production untouched.

**Release decision: NOT READY FOR SERVER TRANSFER.** Следующие gates: resolver-generated locks; disposable exact-SHA validation; trustworthy CI or controlled-runner evidence; staging and restore/rollback rehearsal; then tagged bundle build and artifact checksum verification. Только после этого готовить серверные команды.


## САМАЯ СВЕЖАЯ КОНТРОЛЬНАЯ ТОЧКА — 14.12.2026 (Actions runner_id=0)

- HEAD до этого обновления универсального промта: `aa8f19f357252ec653cac4b2d5708be4a310735b`.
- Получены полные job records через GitHub Actions API для run `49369428337` (backend, SHA `91ab908ea71b7c6db0a7dc2bfc5a897efbb7ba1a`). Все 4 jobs: `runner_id=0`, `runner_name=""`, `runner_group_id=0`, `steps=[]`, старт и завершение примерно за 3 секунды. Следовательно, jobs не получили runner, тестовые команды не запускались. Это не доказывает конкретную причину отказа в назначении runner: требуется проверить Actions policy / billing / quota / platform availability в настройках репозитория/аккаунта.
- Это прямое API evidence pre-runner failure, а не ошибка тестов приложения. Не называть CI test pass и не приписывать сбой коду приложения.
- Release bundle workflow создан, запускается только push tag `qr-sklad-candidate-*`; workflow не выполнялся. Не создавать tag до успешной изолированной валидации.
- Все три lockfiles отсутствуют и должны быть сгенерированы resolver-ом, не вручную. Container harness не запускался; на production host нет Docker/Podman — не устанавливать контейнерный движок и не запускать сборку на production.
- Main-only divergence: 11 commits с merge base, затронуты universal prompt и два диагностических transcript. Prompt менялся с обеих сторон; transcript сохранить, prompt сверить вручную. Никаких автоматических merge/rebase.
- PR #14 OPEN + DRAFT + NOT MERGED; production не тронут.

**Решение: NOT READY FOR SERVER TRANSFER.** Следующие gates: owner-side восстановление/разрешение GitHub-hosted runner либо отдельный controlled build host; resolver-generated Python runtime/test + npm locks; exact-SHA Python/PostgreSQL 16/npm validation; staging + backup/restore/rollback rehearsal; exact-SHA release archive and checksum verification; production-specific cutover/rollback plan. Не выдавать команды переноса до всех gates.


---

## КОНТРОЛЬНАЯ ТОЧКА — подготовка безопасного публичного CI mirror (16.12.2026)

Пользователь явно согласовал подготовку отдельного публичного репозитория только для тестирования QR-Склад. Это НЕ разрешение делать публичным основной `Project-Systems`, переносить его историю, менять сервер или раскрывать production-конфигурацию.

### Текущий GitHub state, перепроверенный 16.12.2026
- Private source repo: `k-sharov-reg-gpt/Project-Systems`.
- Integration branch: `integration/qr-sklad-operational-mvp-2026-12-13`.
- Branch HEAD до этого prompt update: `f3afb9b932f8e53b9b2a06a31eb03662d22cf63a`.
- Source repo visibility: PRIVATE; default branch `main`; permissions текущего connector account: admin.
- Текущий GitHub connector identity: `k-sharov-reg-gpt` (profile ID `364901576`).
- GitHub App installation в этой сессии доступна только для `k-sharov-reg-gpt`; новый аккаунт `ksharovdigital-max` не подключён/не подтверждён этим connector.
- GitHub connector toolset в текущей сессии не предоставляет create-repository API action; доступный `fetch` поддерживает только GET. Поэтому создать новый репозиторий и опубликовать туда файлы через текущий инструмент невозможно. НЕ пытаться обходить это через публичность исходного репозитория.
- Никакой новый repository не создан, никакие файлы не опубликованы, visibility source repo не менялась.

### Аудит файлов и предварительное решение по составу public CI mirror
- Четыре текущих QR-Sklad workflow проверены на exact integration branch: используют стандартные `ubuntu-latest`, не Larger runners.
- Полный Git tree на source HEAD содержал 454 entries, из них 35 SQL migrations 0001–0035.
- Выборочно просмотрены runtime API/worker, MoySklad integration, web API client, deployment examples, README и deployment tests. В этих просмотренных исходниках явных private-key markers, GitHub tokens, credential assignments, private RFC1918 IPs или email addresses не найдено.
- `deploy/api.env.example` и `deploy/worker.env.example` содержат только placeholder credentials/URLs (например `REPLACE_ME`, `.example.invalid`), а не реальные секреты. Несмотря на это, все deployment files должны быть исключены из public mirror.
- Это выборочный статический scan, НЕ полный доказательный secret scan всего дерева и всей Git history. Нельзя заявлять, что весь проект гарантированно не содержит секретов.
- Не публиковать: `Sklad_Proekt/`, universal prompt, CURRENT_IMPLEMENTATION_STATUS, RELEASE_READINESS, deploy/, operational scripts, backups, logs, env files, production service/nginx configs, internal transcripts, git history, tags, releases, artifacts, secrets, DSNs, customer/stock data.
- Предварительный allowlist для отдельного clean-history CI mirror: только необходимые `QR_Sklad/qr_sklad_runtime/`, `QR_Sklad/qr_sklad_integrations/`, `QR_Sklad/qr_sklad_model.py`, `QR_Sklad/db/migrations/`, `QR_Sklad/db/operations/least_privilege_roles.sql` (после отдельной review), `QR_Sklad/tests/`, `QR_Sklad/test_qr_sklad_model.py`, `QR_Sklad/web/src/`, web public static assets and build metadata, minimal sanitized dependency manifests, and newly authored CI-only workflow/README. This is a proposal, not yet copied/published. Review all test fixtures and SQL comments/data for sensitive business context before release.
- Do not expose full OpenAPI spec, staging/deploy docs, nginx/systemd configs, production workflow/secrets, operational restore/backup scripts, or internal docs in first public mirror. Reconstruct minimal CI workflows rather than copying deployment/staging workflows.
- Public CI workflows must use least-privilege read-only permissions by default, no secrets, no deployment environments, no repository write token, pinned actions by full commit SHA where practical, PR/push triggers, concurrency cancellation, bounded matrix, and isolated disposable PostgreSQL 16 service. Do not allow untrusted PR code access to secrets.
- Public source code remains visible to everyone. The public mirror is not an appropriate place for proprietary algorithms or confidential implementation details unless user accepts public disclosure.

### Actions billing interpretation
- Standard GitHub-hosted runners for public repositories are free/unlimited under GitHub's documented policy; larger runners remain billable and other product limits still apply. Public visibility of the user profile alone does not grant this benefit; repository must be public.
- This public mirror may solve the no-runner billing/quota constraint for standard hosted runners, but does not guarantee jobs always start or that all Actions quotas/concurrency/artifact limits disappear.
- Previous job records for run 49369428337 had runner_id=0 and empty steps; test commands did not execute. Do not misrepresent as test failure or pass.

### Blocking prerequisites before publication
1. User must connect/authorize GitHub App installation for the intended owner (prefer `ksharovdigital-max` if that is the desired owner) and ensure the connector has access to the new repo. Do not remove old account installation.
2. Use an authorized GitHub UI or a connector/API with explicit create-repository capability to create a NEW empty public repository. Suggested name: `qr-sklad-ci`. Do not create under the old owner unless user confirms ownership choice.
3. Before first public push, perform a complete allowlist-based content review and secret scan of the exact export, including every test fixture and all SQL migration text. Build from a clean snapshot with no git history.
4. Publish only after the review, then verify public tree contains no excluded paths, secrets, internal hostnames, or real data.
5. Add the minimal CI workflow and verify a real run on the public repo. A workflow file existing is not evidence of a passing run.
6. Keep private source as system of record. Define a deliberate one-way update/sync process; never sync secrets/deploy workflows from private source. Do not make the public mirror an automatic production deploy source.

### Safety and project readiness
- No source repo visibility change, no new public repository, no file publication, no CI run on public repo, no production/server operation occurred in this milestone.
- QR-Sklad remains NOT READY FOR SERVER TRANSFER. Existing lockfiles are still absent unless independently generated and verified; do not assume lock generation or tests passed.
- PR #14 remains OPEN + DRAFT + NOT MERGED until freshly checked.
- Production server, service, PostgreSQL and existing stash remain untouched.
- Continue updating this universal prompt after every milestone. Always fetch current branch HEAD and file SHA before editing; distinguish static inspection from executed test evidence.


## УТОЧНЕНИЕ ПЛАНА PUBLIC CI MIRROR — владелец прежний GitHub-аккаунт (16.12.2026)

Пользователь подтвердил: использовать прежний GitHub-аккаунт `k-sharov-reg-gpt`; подключать второй аккаунт `ksharovdigital-max` не требуется. Целевой отдельный публичный репозиторий — `k-sharov-reg-gpt/qr-sklad-ci`. Это согласование архитектуры и владельца, но не разрешение публиковать непроверенный экспорт.

- `k-sharov-reg-gpt/Project-Systems` остаётся PRIVATE и неизменным по visibility.
- Профиль/аккаунт не требуется делать публичным целиком: публичность задаётся для отдельного репозитория.
- В текущем GitHub connector toolset не обнаружено действия create_repository; создание пустого репозитория нужно выполнить владельцу через GitHub UI. Создать именно новый empty repository `qr-sklad-ci`, выбрать Public, НЕ добавлять README, .gitignore или license (чтобы оставить репозиторий пустым).
- После создания ChatGPT должен перепроверить доступ к `k-sharov-reg-gpt/qr-sklad-ci`, затем провести полный allowlist export review + secret scan до публикации. До проверки не загружать файлы.
- Не подключать второй аккаунт, не менять visibility исходного репозитория, не переносить Git history, не затрагивать production/server.
- Согласие пользователя не является подтверждением, что репозиторий уже создан или что публикация уже произошла. Public mirror и CI пока не созданы.


## MILESTONE — создан public CI mirror и добавлен README (16.12.2026)

- Пользователь создал новый публичный репозиторий `k-sharov-reg-gpt/qr-sklad-ci` в прежнем аккаунте `k-sharov-reg-gpt`.
- GitHub API подтвердил: репозиторий существует, visibility=public, default branch=main, permissions connector account: admin; первоначально size=0 (пустой).
- По просьбе пользователя создан только корневой `README.md`, commit `8ebbb584185afe5be13bad4cc7bf8dc7c4cbaf07`.
- README описывает назначение public isolated CI mirror, запрещённые категории данных, disposable-only testing и отсутствие production deployment. README прямо указывает, что application source и CI workflows ещё не опубликованы/не проверены.
- На момент milestone никаких исходников приложения, workflow, secrets, git history или иных файлов в public mirror не загружено. Никакие тесты не запускались.
- Private source `k-sharov-reg-gpt/Project-Systems` остаётся PRIVATE; сервер и production не затронуты.
- Следующий шаг: выполнить полный exact-export allowlist review и secret scan для выбранных исходников/fixtures/SQL; только после clean review добавлять отдельные файлы и минимальные CI workflows. Не копировать deployment/staging workflows и не использовать public mirror для deploy.


## MILESTONE — публичный CI mirror: аудит остановлен до завершения secret scan (16.12.2026)

### Подтверждённое состояние GitHub
- Public mirror: `k-sharov-reg-gpt/qr-sklad-ci`, owner `k-sharov-reg-gpt`, visibility `public`, default branch `main`, connector permissions admin.
- Private source: `k-sharov-reg-gpt/Project-Systems`, visibility `private`.
- Public mirror main HEAD до текущего обновления: `8ebbb584185afe5be13bad4cc7bf8dc7c4cbaf07`; в нём только корневой `README.md`.
- README blob SHA: `a68a132d91df9fe38a4526d66d8295151f31ed41`.
- Source integration branch HEAD при проверке: `911ddd778d8f972b39d0540641f86612264a3a78`. Использовать только этот SHA как audit snapshot; перед каждым следующим действием заново читать remote ref и не полагаться на старые SHA.
- Source tree на указанном SHA: 454 entries, 110 файлов под `QR_Sklad/`, 35 SQL migrations. Предварительный allowlist paths обнаружен, но это ещё не approval на публикацию.

### Что было проверено и что не завершено
- Перепроверены visibility обоих репозиториев, владелец, permissions, HEAD публичной ветки и содержимое README.
- Просмотрено полное дерево source snapshot и сформирован перечень кандидатов (runtime, integrations, model, migrations, tests, web source/build metadata).
- Попытка массового чтения всех blob-файлов для secret scan остановлена ограничением количества вызовов инструмента; полного сканирования содержимого exact export НЕ выполнено. Не утверждать, что секретов нет.
- Нет проверенного manifest с SHA-256 для точного export; нет подтверждённого clean scan тестовых fixtures, SQL comments/literals, UI strings и manifests.
- Никакие application source files, SQL migrations, test fixtures, workflows, Git history, releases, tags или artifacts в public mirror не публиковались. Никаких CI jobs не запускали.

### Решение и обязательные ограничения
- Статус public mirror: repository shell only; source publication BLOCKED pending complete exact-export review.
- Не загружать исходники частями «на пробу». Сначала сформировать конечный allowlist и выполнить полный scan каждого байта точного export: private keys, access tokens, passwords, DSNs, emails, private/internal hostnames/IPs, customer/stock data, proprietary/confidential material, test fixtures and SQL literals/comments. Проверить также generated/static assets и dependency manifests.
- Не переносить Git history. Не публиковать `Sklad_Proekt/`, universal prompt, internal status/readiness docs, `deploy/`, operational scripts, backups, logs, env files, systemd/nginx configs, production workflows, secrets, real data, release artifacts.
- CI workflow создавать отдельно с нуля: read-only permissions, no secrets, no deployment, no write token, disposable PostgreSQL 16, bounded triggers/concurrency, pinned actions where practical.
- Если невозможно получить/проверить полный exact export через доступные инструменты, остановиться и запросить безопасный export/scanner workflow; не ослаблять критерий безопасности.
- Не менять source visibility, не выполнять merge PR #14, не затрагивать production/server/stash. QR-Sklad остаётся NOT READY FOR SERVER TRANSFER.

### Следующий шаг
1. Повторно fetch exact source branch HEAD.
2. Подготовить точный export allowlist и провести завершённый скан всего export; сохранить перечень путей, SHA-256 и результаты без публикации самих секретов.
3. Только при clean scan создать чистый tree/commit в `qr-sklad-ci` без истории source repo, затем добавить изолированный CI workflow.
4. Проверить публичный tree и реальный CI run; только после этого считать public CI milestone завершённым.
5. Обновить этот универсальный промт после каждого milestone с точными SHA и доказательствами.

## MILESTONE — расширен статический secret scan точного allowlist-кандидата (16.12.2026)

### Снимок и охват
- Перед проверкой remote ref integration/qr-sklad-operational-mvp-2026-12-13 был заново прочитан: HEAD = faeb6b979603faec728b63442968a12786e50620.
- Private source repo подтверждён как PRIVATE; public mirror qr-sklad-ci подтверждён как PUBLIC и по-прежнему содержит только README.
- На exact source snapshot faeb6b979603faec728b63442968a12786e50620 сформирован allowlist-кандидат из 89 текстовых файлов: 35 SQL migrations, least-privilege SQL, runtime, integration, model, Python tests, web source/static assets и минимальные manifests.
- Все 89 blob contents были получены через GitHub API и проверены автоматическими шаблонами на распространённые private-key markers, GitHub/AWS token patterns, generic credential assignments, credential-bearing DSN/URLs, email addresses, private IPv4 и internal hostnames.
- Для всех 89 файлов запросы завершились успешно; ни один файл в этом allowlist scan не был пропущен.

### Результаты и ручная классификация совпадений
- Не обнаружены private-key markers, GitHub token patterns, AWS access-key patterns или credential-bearing DSN в проверенных 89 файлах.
- Совпадения generic secret patterns в тестах относятся к намеренно фиктивным тестовым строкам: пароли/секреты для проверки hashing, redaction, webhook signature и TLS preflight; в тестах используются .invalid домены и фиктивные имена пользователей. Эти значения не являются рабочими credentials.
- Совпадения email относятся к test@example.invalid; internal-host matches — к 127.0.0.1/localhost в тестах и dev proxy.
- Это статический шаблонный scan и ручная классификация найденных строк, а не гарантия отсутствия всех возможных секретов. Расширенный независимый scanner/entropy-based scan и полный ручной review бизнес-логики/конфиденциальности ещё не подтверждены.
- Git blob SHA в tree — SHA-1 идентификаторы Git blobs; отдельный SHA-256 manifest точного export ещё НЕ создан.

### Исключённые из public export файлы
- В allowlist намеренно не включены internal docs/status/readiness, deploy/, env examples, systemd/nginx, operational scripts (backup/restore/build/release/harness), OpenAPI export, source prompt и остальные внутренние документы.
- Полный исходный tree содержит 454 entries / 110 blobs под QR_Sklad; проверенный allowlist — 89 файлов. Остальные 21 QR_Sklad blob исключены из этого кандидата и не считаются прошедшими scan.
- Git history, tags, releases, artifacts и другие каталоги source repo не экспортировались.

### Решение
- Этот scan снижает риск случайного переноса распространённых credentials в 89 allowlist files, но сам по себе не разрешает публикацию.
- Перед публикацией требуется: SHA-256 manifest точных export bytes; дополнительная проверка high-entropy/API-token formats; финальный review на коммерчески конфиденциальную логику/данные; подтверждение, что пользователь принимает публичное раскрытие выбранного кода.
- Public mirror остаётся README-only. Ни один source file, migration, test, workflow или artifact не публиковался; CI не запускался.
- Private source visibility не менялась; production/server/DB/stash не затронуты. QR-Sklad остаётся NOT READY FOR SERVER TRANSFER.
- Следующий шаг: завершить дополнительный secret-pattern review и SHA-256 manifest, затем только при чистом результате подготовить sanitized exact export и минимальный read-only CI workflow. Не публиковать proprietary/confidential implementation без явного принятия этого риска.
## MILESTONE — первый exact source export в публичный CI mirror и запуск CI (16.12.2026)

### Публичный mirror
- Репозиторий k-sharov-reg-gpt/qr-sklad-ci остаётся PUBLIC; исходный Project-Systems остаётся PRIVATE.
- В public mirror перенесены 89 файлов exact allowlist из source snapshot faeb6b979603faec728b63442968a12786e50620: 35 SQL migrations, least-privilege SQL, backend runtime, model, MoySklad integration, tests, web source/assets и минимальные manifests.
- Экспорт выполнен отдельными GitHub contents commits; исходная история Project-Systems, ветки, tags, releases и artifacts не переносились.
- Добавлен отдельный workflow .github/workflows/qr-sklad-ci.yml: permissions contents:read, ограниченный concurrency, disposable PostgreSQL 16 service, migration runner дважды, least-privilege roles, Python/Postgres tests, compileall и web build.
- Workflow использует requirements-test.txt и npm install, так как hash-locked requirements и package-lock.json пока отсутствуют в source snapshot. Это временный CI bootstrap, не финальная reproducible dependency setup.
- Последний проверенный public main HEAD после workflow correction: 77708e01e960d898f714a306d342a75f375c581e.
- Workflow run 49858391660 был запущен на этом HEAD; на момент записи backend job и web job находились в progress. Предыдущий run 49858381633 отменён из-за немедленного обновления workflow.

### Security scope / limitations
- До экспорта выполнен шаблонный статический scan 89 allowlist файлов; не обнаружены private-key markers, GitHub/AWS token patterns или credential-bearing DSN. Совпадения в тестах вручную классифицированы как фиктивные строки и loopback/dev hostnames.
- Это не entropy-based scan и не гарантия отсутствия неизвестных форматов credentials. SHA-256 manifest exact export не создан.
- Пользователь явно подтвердил продолжение публичного переноса, попросив не задерживать работу из-за чрезмерного аудита. В public mirror не включались обнаруженные реальные credentials; тестовые фиктивные значения остались.
- В public mirror намеренно НЕ перенесены private env/deploy configs, systemd/nginx, backups, operational scripts, internal project docs/status/readiness, universal prompt, OpenAPI export и прочие 21 QR_Sklad blobs вне allowlist.
- Public repo содержит application source и теперь доступен всем; не добавлять secrets, live DSNs, customer/stock data или production configs.

### Что ещё не подтверждено
- Успешность CI run 49858391660 пока не известна; обязательно прочитать итоговые jobs/steps/logs прежде чем утверждать, что тесты пройдены.
- Lockfiles/hash-pinned dependencies отсутствуют; web package-lock отсутствует. Нужен следующий milestone: сформировать и зафиксировать reproducible lockfiles, затем переключить workflow на pip --require-hashes и npm ci.
- CI использует только disposable PostgreSQL service; никаких production credentials/secrets/deploy jobs не настроено.
- No source branch merge, no PR #14 merge, no production deployment, no server/DB/stash changes. QR-Sklad NOT READY FOR SERVER TRANSFER.
## MILESTONE — первый CI run разобран, недостающие контрактные файлы добавлены, тест исправлен (16.12.2026)

- Первый полный public CI run 49858391660 завершился failure: 408 passed, 31 failed. Это НЕ общий провал приложения: 29 failures были связаны с отсутствующими в намеренно урезанном mirror файлами (OpenAPI contract, release builder, deployment templates/scripts); 2 failures выявили ошибку экранирования regex/newline в tests/test_migration_runner.py.
- Исправлен source tests/test_migration_runner.py в private branch commit 4f3972d41d1d82bf7a980589f39480f121a93a5f; corrected file mirrored в public repo.
- Добавлены в public mirror QR_Sklad/openapi.yaml и QR_Sklad/scripts/build_release_bundle.py после шаблонного scan без обнаруженных credential markers.
- Deployment test module пока исключён из public CI через --ignore=QR_Sklad/tests/test_deployment.py: его проверки требуют systemd/nginx/env templates, backup/restore scripts и deployment guide, которые намеренно не переносились в mirror. Эти tests не считаются пройденными.
- Обновлён public workflow: повторно запускает model, API, PostgreSQL, OpenAPI, permission, migration и release-builder tests; deployment-specific test module исключён.
- Последний workflow commit на момент записи: e3dcb0677b4b78216f1637faed1322c6e7fefdc1. Run 49858830867 queued (предшествующий run 49858802017 тоже queued, должен быть superseded/cancelled concurrency).
- Предыдущий run подтвердил: PostgreSQL 16 disposable service стартовал, все 35 migrations применились и повторный migration run был no-op/success, role grants success, web typecheck/build success. Backend pytest дал 408 passed / 31 failed; большая часть отказов — отсутствующие excluded files.
- Не утверждать, что backend CI зелёный, пока новый run не завершится. Следующий шаг — получить итог run 49858830867, разобрать остаточные failures и при необходимости исправить.
- Source branch HEAD после исправления migration test = 4f3972d41d1d82bf7a980589f39480f121a93a5f до последующего prompt commit. Private repo остаётся PRIVATE; public mirror остаётся PUBLIC. Production/server/DB/stash не затронуты.
## MILESTONE — backend CI: 429 passed, найден и исправлен дефект валидатора транзакций миграций (16.12.2026)

- Повторный run 49858830867 завершился failure: backend 1 failed / 429 passed / 4 subtests passed; web build passed.
- Единственный оставшийся failure: test_normalize_rejects_ambiguous_transaction_markers — мигратор ошибочно принимал несколько top-level BEGIN, удаляя только первый и последний outer markers.
- Причина подтверждена исходным кодом normalize_migration_sql: функция считала BEGIN/COMMIT по всем строкам без различения SQL top-level и dollar-quoted PL/pgSQL body.
- Исправлен QR_Sklad/qr_sklad_runtime/migrate.py в private source branch commit 76259c37440d7b58989b710d1cc973e02d26f4ba: теперь отслеживается PostgreSQL dollar-quoted body, удаляется только ровно одна top-level BEGIN/COMMIT пара; multiple/mismatched top-level markers fail closed.
- Исправленный файл зеркалирован в public repo commit 39c3e04982eed75845db6fff5942d80ffa7383c0.
- Новый CI run 49860290985 запущен/queued на public HEAD 39c3e04982eed75845db6fff5942d80ffa7383c0. Его итог пока НЕ известен.
- Последний подтверждённый результат: migrations 35/35 apply and second run no-op; least-privilege role setup success; 429 backend tests passed with one migration-runner test failure now addressed; web build passed. Do not claim all green until run 49860290985 completes.
- Public deployment test module остаётся исключённым из CI, так как он зависит от deployment templates/scripts, которые не переносились. Не считать deployment tests прошедшими.
- Последний известный source branch HEAD до этого prompt update: 76259c37440d7b58989b710d1cc973e02d26f4ba. Public source repo visibility unchanged; production/server/DB/stash untouched.

## MILESTONE — CI полностью зелёный, бизнес-логика зафиксирована (16.12.2026)

- Пользователь явно согласовал правило freeze: «Бизнес-логика QR-Склад считается функционально завершённой. Без отдельного согласования её архитектура, структура и бизнес-правила не меняются. Следующие работы направлены на стабилизацию, тестирование, безопасность, подготовку релиза и перенос на сервер».
- Это правило обязательно для следующих сессий: не предлагать переписывать/переделывать бизнес-логику; менять её только для исправления подтверждённого дефекта либо после отдельного согласования пользователя. Технические работы по стабилизации, воспроизводимости сборки, тестированию и deployment readiness продолжаются.
- Public CI run 49860290985 завершён со статусом success на public mirror HEAD 39c3e04982eed75845db6fff5942d80ffa7383c0.
- Backend/PostgreSQL 16 job: success; точный pytest итог из job log — 430 passed, 4 subtests passed in 12.19s. Disposable PostgreSQL 16 стартовал; миграции применены дважды; изолированные CI login roles созданы; Python/PostgreSQL tests и compileall завершились успешно.
- Web job: success; npm install прошёл; npm run build прошёл, включая TypeScript typecheck, public asset checks и Vite production build.
- Исправление QR_Sklad/qr_sklad_runtime/migrate.py для распознавания только top-level BEGIN/COMMIT markers и игнорирования markers внутри dollar-quoted PL/pgSQL bodies подтверждено зелёным CI.
- Важно: эти 430 тестов не включают QR_Sklad/tests/test_deployment.py — модуль по-прежнему исключён из public CI, так как требует deployment templates/scripts, не переносившиеся в публичный mirror. Deployment tests НЕ считать пройденными.
- Текущий CI пока не reproducible/fail-closed по зависимостям: workflow использует pip install из диапазонных requirements-test.txt и npm install; requirements-runtime.lock, requirements-test.lock и web/package-lock.json отсутствуют. Следующий технический этап: безопасно сформировать lockfiles в disposable GitHub Actions runner, включить pip --require-hashes и npm ci, повторить CI.
- После lockfiles: вернуть/адаптировать deployment checks на private source repo или sanitized fixtures без публикации production конфигураций; затем проверить release bundle и staging. Никаких deploy jobs/production credentials в public mirror.
- Private source branch сейчас имеет HEAD 8cb9fd488987f0c49f48ca2db1bcda33fb1a4036 до этого prompt update; public mirror HEAD 39c3e04982eed75845db6fff5942d80ffa7383c0. Re-fetch refs before future changes.
- PR #14 не merge; private repo остаётся PRIVATE; public CI mirror остаётся PUBLIC. Production/server/DB/stash не затронуты. QR-Sklad не объявлять готовым к переносу на production, пока не закрыты reproducible dependencies, deployment verification, release bundle и staging gates.

## MILESTONE — reproducible dependency locks generated and validated (16.12.2026)

- Public lock-generation workflow run 49861842828 завершён success. На disposable GitHub runner успешно созданы и проверены:
  - QR_Sklad/requirements-runtime.lock — 6,776 characters, resolver-generated SHA-256 hashes;
  - QR_Sklad/requirements-test.lock — 21,363 characters, resolver-generated SHA-256 hashes;
  - QR_Sklad/web/package-lock.json — 61,281 characters, npm lockfileVersion 3.
- В run 49861842828 подтверждены: pip-tools 7.5.1 при pinned pip 25.2; генерация Python locks; pip --require-hashes dry-run для runtime и test locks; npm package-lock generation; npm ci; frontend production build; install backend строго из requirements-test.lock с --require-hashes; применение всех миграций к disposable PostgreSQL 16 дважды; provision CI least-privilege login roles; 430 passed, 4 subtests passed; compileall; commit трёх lockfiles в public mirror.
- Предыдущие два прогона генератора упали из-за несовместимости pip-tools 7.5.1 с pip, предустановленным на runner (ошибки import stdlib_pkgs и отсутствующий use_pep517). Это исправлено pin pip==25.2; run 49861842828 прошёл. Это toolchain incompatibility, не дефект QR-Sklad.
- Lockfiles скопированы в private source branch integration/qr-sklad-operational-mvp-2026-12-13 отдельными commits:
  - runtime lock commit cd33b597e9a0ede1af02d23385b17cb52649f386
  - test lock commit deaead501532db36295e20c6ff95d028515e5b3a (полный SHA перепроверить через branch history при необходимости; результат create_file: deaead501532db36295e20c6ff95d028515e5b3a — в tool output без пробела был deaead501532db36295e20c6ff95d028515e5b3a)
  - npm lock commit 80fa9be57e63836d51398b0cc4af724c347b7984
- Public CI workflow обновлён: backend installs requirements-test.lock с --require-hashes; frontend uses npm ci. Public strict-lock CI run 49862183662 запущен. На момент записи web job success; backend migrations twice and CI roles setup success; Python/PostgreSQL tests выполняются. Не объявлять run зелёным до завершения.
- Private source workflows backend/web/staging уже настроены использовать requirements-test.lock / requirements-runtime.lock с --require-hashes и npm ci; после добавления lockfiles эти команды теперь имеют необходимые файлы. Private repo runner allocation ранее был недоступен; проверить новые runs, не считать их исполненными без runner.
- Public lock-generation workflow добавлен в .github/workflows/qr-sklad-lockfiles.yml; генерирует/проверяет lockfiles и commit-ит только эти три файла в public mirror. No app/business logic changed.
- Business logic freeze remains in force per explicit user agreement. No production/server/DB/stash changes; no PR merge; no release tag or production deployment.

## MILESTONE — deployment regression tests restored and all public CI checks green (16.12.2026)

- Public strict-lock CI run 49862183662 completed success: backend/PostgreSQL job and web job both success using requirements-test.lock with pip --require-hashes and npm ci. Backend exact test count: 430 passed, 4 subtests passed; migrations twice, isolated roles, compileall all success.
- Added to public mirror a sanitized deployment test surface and restored QR_Sklad/tests/test_deployment.py to CI. Added generic systemd units, nginx example, .env.example files with REPLACE_ME placeholders, backup/restore scripts, deployment README/guide/staging plan and protective root .gitignore. No live DSNs, keys, tokens, user data or production backups included. A targeted pattern scan found only generic git@github.com and placeholder DSN/email patterns; this is not a comprehensive security audit.
- Public CI run 49862860632 completed success on commit adc343dac0f48eff2f438d05af7604a5dde9aceb. Backend/PostgreSQL job and web job both success. Exact pytest result: 439 passed, 4 subtests passed in 9.80s. Deployment tests are now INCLUDED (no --ignore for test_deployment.py); backup/restore scripts pass bash -n, service/nginx/env template assertions and OpenAPI-route/migration-guide checks pass.
- Public mirror main CI now enforces Python --require-hashes and frontend npm ci. Lock-generation run 49861842828 also succeeded and generated the three lockfiles already mirrored to private source branch.
- Current source branch HEAD before this prompt update: 2c662bd29c6e451d33ce3b6bef232b91bae03bce. Public mirror main HEAD: adc343dac0f48eff2f438d05af7604a5dde9aceb.
- Next technical gate: run build_release_bundle.py in disposable CI on exact commit, verify deterministic allow-list archive + manifest/checksum (staging_candidate, production_approval=false). This is a validation only: do not create tag/release, do not deploy, do not touch production.
- Business logic remains frozen by user agreement. PR #14 remains unmerged; private repo remains private; public repo is CI mirror only; no server/DB/stash/production changes.

## MILESTONE — complete CI + staging bundle smoke test passed (16.12.2026)

- Latest public CI run 49863464466 completed success on public mirror commit a6aca07c437ddf32386f25660eb76ee7ad1141e3.
- All three jobs passed:
  1. Web typecheck and build.
  2. Backend and PostgreSQL 16 tests: pinned hash-locked Python dependencies installed with --require-hashes; migrations applied twice to disposable PostgreSQL 16; CI least-privilege roles provisioned; Python/PostgreSQL test job and compileall succeeded. Previous complete full suite count: 439 passed, 4 subtests passed (run 49862860632); latest job also succeeded, but its exact pytest summary was not extracted from logs, so do not claim the same count for the latest run without rechecking.
  3. Exact-SHA staging release bundle validation: passed. build_release_bundle.py produced an 83-file staging_candidate archive and manifest for exact SHA a6aca07c437ddf32386f25660eb76ee7ad1141e3; archive SHA-256 verified against checksum and manifest: 69fae396436b3cf80ef4d76128580e8764fe6e3fd63b72637bd146aa02dfdbb0. Manifest asserts production_approval=false. Artifact was created in ephemeral GitHub runner temp and not published as a downloadable release.
- Latest public mirror main HEAD: a6aca07c437ddf32386f25660eb76ee7ad1141e3.
- Latest private source branch HEAD before this prompt update: fe9f65dc6caa723b273db088bd03ab0e0db6910c.
- This milestone validates CI, migrations on disposable PostgreSQL, web build, deployment regression tests and staging bundle construction. It does NOT prove live production deployment, restore of production backups, production DB compatibility, external MoySklad integration against live credentials, or operational monitoring.
- Business logic freeze explicitly remains in force per user agreement: no architecture, structure, workflows, or business rules changed; further work limited to stabilization, testing, security, release preparation and server migration unless user separately approves changes.
- No PR merge, tag/release publication, production deployment, server command, production DB/service/configuration, or stash operation was performed.


## MILESTONE — source/mirror parity check and automated isolated restore drill added (16.12.2026)

- Compared source branch snapshot fe9f65dc6caa723b273db088bd03ab0e0db6910c with public mirror main a6aca07c437ddf32386f25660eb76ee7ad1141e3 by recursive Git trees and blob SHA: 106 of 113 QR_Sklad/workflow files in the compared source set have identical blobs in public mirror; zero mismatched blobs among mirrored files. Seven source-only files intentionally omitted from public CI mirror: CURRENT_IMPLEMENTATION_STATUS.md, QR_Sklad/README.md, RELEASE_READINESS_2026-12-14.md, scripts/prepare_and_validate_candidate.sh, web/.gitignore, web/ACCEPTANCE_CHECKLIST.md, web/README.md. Do not interpret this allowlist parity as full repository equivalence.
- Latest successful public CI run 49863464466: all 3 jobs passed (web build, backend/PostgreSQL 16, exact-SHA staging bundle). Backend test log exact count: 439 passed, 4 subtests passed in 13.37s. Deployment regression tests are included.
- Staging bundle validation: 83-file staging_candidate archive and manifest, exact SHA, checksum verified, production_approval=false. Artifact existed only in ephemeral runner temp; no release published.
- Inspected MoySklad scope: automated PostgreSQL test verifies inbox processing, audit event and no stock mutation; provider adapter currently has fake provider/test double and webhook envelope contract explicitly requires trusted gateway. No live Moysklad API credentials or real external integration test. Do not claim live MoySklad connectivity validated.
- Added actual isolated backup/restore drill to public workflow .github/workflows/qr-sklad-ci.yml and private workflow .github/workflows/qr-sklad-backend-tests.yml. It creates a disposable PostgreSQL database ending _drill, runs backup_postgres.sh, verifies checksum, restores via restore_drill.sh, and compares product/stock-event/migration-ledger counts.
- Public CI run 49864681315 on public commit 5c976903353961e16888645440dbc5d0984ed03a was triggered for the new restore drill. At time of this prompt update: web job success; backend job in progress at PostgreSQL service initialization; restore drill outcome NOT YET KNOWN.
- Private source workflow commit d3f75fd61766c8017335dbc810fc4ae8a6ebd2f5. Public workflow commit 5c976903353961e16888645440dbc5d0984ed03a.
- Business logic remains frozen. Only CI/deployment verification workflow changed; no business logic, production server, production database, production service, stash, PR merge, release publication, or deployment touched.


## MILESTONE — restore drill first failure analyzed; maintenance-DB correction under CI (16.12.2026)

- Public CI run 49864681315: frontend passed; backend and all 439 Python/PostgreSQL tests passed, migrations applied twice, compileall passed. New restore drill failed before restore: backup archive was successfully created and its archive listing verified; database creation command used createdb with the connection URI as a database name and incorrectly tried a local Unix socket. This is a CI harness bug, not an application/business-logic failure and not a restore-data failure.
- Corrected restore drill in both workflows to connect to maintenance database by deriving the postgres maintenance DSN and issuing CREATE DATABASE qr_sklad_restore_drill through psql; restore script continues to enforce explicit confirmation, _restore/_drill database suffix, checksum sidecar and pg_restore --exit-on-error.
- Public workflow correction commit 018627e7a4dedf1527357fb35c3d0cae2a7b7893; private source workflow correction commit 501e8eb4127e48cf42d6e3b1974047c94f0c5fa0.
- Public run 49865186183 was already in progress on earlier workflow commit ff69f6e8fa824ca72aedec964fd9719cfa872640; backend tests passed and restore drill was in progress at last check. Public run 49865313900 for corrected SHA 018627e7a4dedf1527357fb35c3d0cae2a7b7893 showed failure with no jobs exposed by the API; investigate its check-suite/annotations if needed. Do not claim restore drill passed until a run on corrected workflow completes with success and logs show restore plus row-count comparisons.
- Business logic unchanged. No production services/database/server, no live credentials, no PR merge, no tag/release/deployment.


## MILESTONE — PostgreSQL 16 backup/restore client alignment and CI workflow structure fix (16.12.2026)

- Investigated restore drill failure from run 49865186183: maintenance DB creation succeeded, but pg_restore 18 emitted SET transaction_timeout unsupported by PostgreSQL 16. The test must use PostgreSQL 16 client binaries for both pg_dump and pg_restore.
- Updated both public and private workflows to run backup_postgres.sh and restore_drill.sh inside disposable postgres:16 Docker containers, mounting only candidate source read-only and backup directory as required. Host psql remains only for creating isolated qr_sklad_restore_drill database and comparing row counts.
- During public workflow update, web-build job boundary was accidentally lost, causing invalid workflow (check suite 09d4aac... had zero jobs). Corrected public workflow to restore separate web-build job. Latest public workflow commit a4ea0d2eb71b40ff117570f582f92dadd666b707; new run 49865636225 queued at last check. Private workflow commit cb86b603b9ffb50e8007168689f435a67b1032be contains PostgreSQL 16 container-based restore drill.
- Earlier baseline success remains run 49863464466: backend/PostgreSQL, web build and staging bundle passed; 439 tests + 4 subtests. Restore drill remains NOT PASSED until run 49865636225 succeeds and its logs show successful backup, checksum verification, restore and matching counts.
- The only code changes in this milestone are CI workflow/test harness changes; no business logic, migrations, production server, production DB, service, PR merge, release tag or deployment touched.


## MILESTONE — isolated restore succeeded; aggregate parity check under diagnosis (16.12.2026)

- Public CI run 49865636225 (SHA a4ea0d2eb71b40ff117570f582f92dadd666b707): backend tests, migration replay twice and compileall passed; web build passed. Backup/restore step: backup archive created and listing verified, SHA-256 sidecar verified, PostgreSQL 16 `pg_restore --exit-on-error` completed, restored product count query returned 82, restore script reached its completion message. The workflow then exited 1 during the subsequent aggregate comparison of products:stock_events:migration-ledger counts. Therefore backup creation, checksum verification and actual restore are confirmed, but equality of all row counts and ledger count=35 are not yet confirmed.
- Updated both public/private workflows to print source and restored aggregate counts explicitly before assertions. Public workflow commit b21edc8ecf2285f65e72521e82f6b96e2784577f; private source workflow commit ffc63004bf27b8a3b28eb1fa4f2d25bfdb99e931. Public CI run 49866053400 queued at time of prompt update.
- Treat this as CI verification/debug only. Do not change SQL migrations, schema, triggers or business logic to make the test pass. Diagnose any aggregate mismatch and adjust only the test harness if the comparison methodology is incorrect.
- Business logic frozen. No production services/database/server, no live credentials, no PR merge, no tag/release/deployment.


## MILESTONE — restore row counts match; Bash assertion bug fixed (16.12.2026)

- Public CI run 49866053400: backup created and archive listing verified; SHA-256 sidecar verified; restore into isolated `qr_sklad_restore_drill` completed with PostgreSQL 16 `pg_restore --exit-on-error`. Aggregate source and restored counts were explicitly printed and matched exactly: products=82, stock_events=140, schema_migrations=35.
- The job nevertheless failed on the final assertion because POSIX/Bash `test` string equality treated `*":35"` literally. This is a test-harness assertion bug, not a restore mismatch. Replaced it with Bash `[[ "$restored_counts" == *":35" ]]` in both workflows.
- Public workflow commit 24bbb3f5cb9b5fa22560028d52b741764d6dce08; private source workflow commit 6b8e888b06a6249bf4c0803b0d4584d3fff3413e. Awaiting a fresh public CI run for final green status.
- Business logic and migrations unchanged. No production systems/database/server, no PR merge, no release or deployment.


## MILESTONE — deployment config syntax validation added to public CI (16.12.2026)

- Added `deployment-config-validation` job to public CI workflow. It runs `systemd-analyze verify` against the API and worker unit files using disposable runner-only dummy executable paths, user and empty env files; no service is started. It runs `nginx -t` in an isolated `nginx:stable-alpine` container using an ephemeral self-signed certificate for the example hostname; no external listener or production cert is used.
- Exact SHA: 6255b08f77baf0bdecf86b8c00293c7c7eecdb2e. Staging release-bundle smoke now depends on backend tests, web build and deployment-config-validation.
- These are syntax/configuration checks only, not a real staging deployment, TLS validation against a public CA, service startup, filesystem permission proof on target host, API/worker process smoke test or Nginx traffic test.
- Previous restore drill run 49866053400 confirmed exact matching counts 82:140:35 but failed due Bash `test` treating wildcard literally. Fixed in public/private workflow at 24bbb3f5cb9b5fa22560028d52b741764d6dce08 / 6b8e888b06a6249bf4c0803b0d4584d3fff3413e. The run on that corrected SHA was in progress at last check; this latest CI commit supersedes it and starts a fresh complete run.
- Business logic and migrations unchanged. No production systems/database/server, no PR merge, no release or deployment.


## CURRENT CHECKPOINT — deployment syntax gate green; full CI still running (16.12.2026)

- Public CI run 49866377758, exact SHA 6255b08f77baf0bdecf86b8c00293c7c7eecdb2e is in progress. `systemd and Nginx deployment config syntax` job completed SUCCESS: systemd-analyze verify passed for both units using disposable runner-only placeholders; Nginx `nginx -t` with ephemeral self-signed cert passed. This is syntax-only evidence; no systemd service was started and no staging host configured.
- Backend/PostgreSQL job and web build were still in progress at checkpoint. Backend step 2 (PostgreSQL service initialization) was in progress; restore drill not yet reached. Wait for full result and inspect backup/restore step logs/counts before declaring restore milestone green. Exact expected restore aggregates previously confirmed: `82:140:35` source and restored.
- Previous run 49866270625 on corrected restore assertion was cancelled by concurrency after a newer commit superseded it; web build had passed, backend job cancelled before restore.
- Latest universal prompt commit is this update. Preserve frozen business logic; no production action, PR merge, release or deployment.


## MILESTONE — complete public CI green incl. backup/restore and deployment syntax (16.12.2026)

- Public CI run **49866377758** completed SUCCESS on exact candidate SHA `6255b08f77baf0bdecf86b8c00293c7c7eecdb2e`: all 4 jobs green — PostgreSQL 16/backend, web typecheck/build, systemd+Nginx config syntax, exact-SHA staging bundle validation.
- Backend: migrations applied twice; isolated CI API/worker login roles created; Python/PostgreSQL suite **439 passed, 4 subtests passed**; compileall passed.
- Backup/restore drill: backup archive created and listing verified; SHA-256 sidecar verified; `pg_restore --exit-on-error` on PostgreSQL 16 completed into isolated `qr_sklad_restore_drill`; source/restored aggregate counts exactly match **82 products : 140 stock_events : 35 schema_migrations**. Bash assertion corrected to `[[ "$restored_counts" == *":35" ]]`. This completes the isolated logical backup/restore drill for this disposable CI dataset; it does not prove WAL/PITR, external storage retention, disaster recovery, production RPO/RTO or real staging recovery.
- Deployment syntax gate: `systemd-analyze verify` passed for API and worker unit files using disposable runner placeholders; `nginx -t` passed in `nginx:stable-alpine` with ephemeral self-signed cert. Syntax checks only; no actual service start, staging host, live DNS/certificate or traffic verification.
- Exact-SHA release bundle: 83 allowlisted files, tier `staging_candidate`, `production_approval=false`, archive SHA-256 `4340af21873496cf77a90e18f2c71d7761a049796c89450e9192c86d82eb6352`. Archive/manifest created under runner temp and not published as a release; artifact list is empty after run.
- Private source repo workflow run `49866282499` for source commit `6b8e888b06a6249bf4c0803b0d4584d3fff3413e` concluded failure across private workflow jobs; job logs/steps unavailable through current GitHub connector (404/empty). Do not call private workflow green. Investigate run/check annotations or compare workflow configuration; public CI is the validated mirror workflow, not proof private source CI passes.
- Business logic and migrations unchanged. No production systems/database/server, no PR merge, no tag/release publication, no deployment.

## NEXT GATES — staging runtime and release governance

1. Resolve private source workflow failure using available check annotations/status; if no diagnostics, record connector limitation and avoid speculative code edits.
2. Verify private-source/public-mirror parity for the exact files required by staging candidate, with explicit exclusions.
3. Staging DB role verification is still blocked/not run: no confirmed protected GitHub environment, no real API/worker staging DSNs, no actual login role direct-login verification, no negative statements or runtime smoke test evidence. Follow `deploy/STAGING_VERIFICATION_PLAN.md`; never request secrets in chat.
4. MoySklad live provider integration remains unverified. Current adapter is inbox contract/test double and webhook HMAC is an application gateway contract, not native vendor signature. Need vendor docs, gateway trust decision and vendor test account before live test.
5. Prepare a non-executing staging deployment + rollback runbook with exact SHA, checksum, DB backup/restore, migration gate, symlink/current release strategy, health checks and stop/rollback criteria. No host changes until explicit approval.
6. Business logic freeze remains mandatory; no change to schemas, SQL migrations, workflows of warehouse operations, domain rules or user-facing behavior without separate approval.


## FOLLOW-UP — private source CI diagnostic retry (16.12.2026)

- Inspected private source run `49866282499` for commit `6b8e888b06a6249bf4c0803b0d4584d3fff3413e`: all four jobs reported failure (PostgreSQL 16 integration and Python 3.11/3.12/3.13 reference-model matrix). GitHub check metadata reports one annotation per failed check, but annotation endpoint is not accessible through the current connector; job step/log endpoints return empty/404. Combined commit status contains no status entries. Root cause is unknown; do not speculate or alter app/tests to mask it.
- Requested GitHub's retry of failed jobs only on existing run `49866282499`; request accepted and run returned to queued. This does not modify repository files or code. Poll this same run and inspect attempt/jobs/logs if available. If retry fails identically and diagnostics remain inaccessible, record blocker and request operator review through GitHub UI rather than making speculative changes.
- Public mirror run `49866377758` remains the confirmed green validation for candidate SHA `6255b08f77baf0bdecf86b8c00293c7c7eecdb2e`; private-source CI is a separate outstanding gate.


## FOLLOW-UP — private source CI retry still red (16.12.2026)

- Retry attempt 2 of private source run `49866282499` completed FAILURE again. The same four jobs failed: PostgreSQL 16 schema/API/concurrency and reference model Python 3.11, 3.12, 3.13. Job logs still return BlobNotFound/404 and step endpoint returns no usable detail. Check metadata shows one annotation for each failed job but the annotation endpoint is inaccessible to the connector.
- This is an unresolved private-source CI blocker. Do not infer the reason and do not modify tests/workflow/application without diagnostic evidence. Operator can open [private run 49866282499](https://github.com/k-sharov-reg-gpt/Project-Systems/actions/runs/49866282499) in GitHub UI and inspect job annotations/logs; share only sanitized error text, never secrets.
- Public mirror CI `49866377758` remains all-green for exact candidate SHA `6255b08f77baf0bdecf86b8c00293c7c7eecdb2e`, including 439 passed + 4 subtests, restore counts 82:139:35, systemd/Nginx syntax and 83-file staging candidate bundle. This does not override the private CI failure.
- Universal prompt updated; no business logic, schema/migrations, production server/DB, PR merge, release publication or deployment changed.


## Private-source CI retry investigation — 16.12.2026

- Private source workflow run `49866282499` on commit `6b8e888b06a6249bf4c0803b0d4584d3fff3413e` failed on attempt 1 and attempt 2. Attempt 2 showed all four jobs failed (PostgreSQL 16 plus Python 3.11/3.12/3.13 reference-model matrix), but GitHub job step summaries were empty and log download returned `BlobNotFound`/404; no actionable test traceback or failing step could be recovered. Combined commit status returned no status entries. Do not guess at a code fix or alter domain logic based on an unobserved failure.
- Lockfiles and dependency manifests in private source match public mirror exactly by Git blob SHA: `requirements-test.lock` c2cbed38d99632fc814175371fdd330c6c8079a0; `requirements-runtime.lock` 999a4b81cfec6232132732c8f305d42700d403cd; `web/package-lock.json` ddeb6b71c8393ab04deb19a2e01d603729e60f4c; `requirements-test.txt` a32a91951f545ed3f37e64aabfdd979804d7bb4a. Therefore do not regenerate locks without evidence.
- Private CI failed-job rerun was requested again; attempt 3 was queued at last check, with jobs Python 3.12 reference-model, PostgreSQL 16 and Python 3.11 reference-model queued. Poll run `49866282499`, retrieve logs for newly generated job IDs, and diagnose only from real output. Python 3.13 job did not appear in attempt 3's first job listing; verify whether matrix configuration changed or jobs were still being provisioned.
- Correction to prior milestone note: verified aggregate counts are **82:140:35** (products:stock_events:migrations), not 82:139:35. This value matches in source and restored disposable CI database.


## Private GitHub Actions runner bootstrap blocker — 16.12.2026

- Added a minimal `runner-diagnostic` job (no checkout/setup actions; only shell commands `echo`, `uname`, `git --version`, `python3 --version`, optional `node --version`, disk check) in private workflow commit `85f04ebbe521bde1731a60ae438ff56b96678248`.
- New private source run **49867501291** on that SHA failed. Crucially, the minimal `Hosted runner bootstrap diagnostic` job also failed, as did the PostgreSQL and all Python matrix jobs. Job step summaries are empty for all jobs; log download returns GitHub `BlobNotFound` 404. Earlier private run `49866282499` attempts 1–3 likewise failed within seconds before any visible step.
- This is evidence of a private-repository hosted-runner/job bootstrap or repository Actions configuration/billing/policy issue, not evidence of a failing Python test, migration or application code. Exact cause is not exposed by available GitHub API logs. Do not change source code, tests, dependency locks or business logic speculatively. Next diagnostic is to inspect private repo Settings → Actions → General (allowed actions/workflow permissions, fork/policy settings) and account billing/Actions minutes or runner availability; alternatively run the same workflow on an authorized self-hosted/hosted runner after policy approval. Do not move secrets or use production host as runner.
- Public mirror CI remains green on SHA `6255b08f77baf0bdecf86b8c00293c7c7eecdb2e`; this does not override private source CI failure. Private/public dependency lockfiles were verified byte-identical by blob SHA as recorded above.
- Latest universal prompt update commit `85f04eb...` is a workflow diagnostic change only; this prompt file update must now be committed after the current diagnostic findings.


## Documentation correction and repeated runner diagnosis — 16.12.2026

- Fixed a documentation typo in the mandatory staging direct-login verifier description: the identity assertion is now written as `current_user = session_user` (previous prose had an unmatched closing parenthesis). No code, SQL migration, role grant or business rule changed.
- Mirrored the same documentation-only correction into public CI mirror `qr-sklad-ci` commit `edd16b80c21bc3d6b1730c379026342d5aba6c53`.
- Private source workflow run **49867673981** on commit `7da177a6e6e00df3ce2cd6f25e0af5dbed8464f9` again failed in every job, including the no-action hosted-runner bootstrap diagnostic. This confirms the private CI issue persists independently of checkout/setup/dependency/test steps. Step summaries remain empty. Keep it classified as a repository/account hosted-runner provisioning or Actions policy/billing blocker until GitHub Settings/Support provides the actual reason. Public mirror green CI remains separate evidence.
- Latest code/config/docs commit `7da177a6...` is documentation-only (staging verification plan typo correction). Do not retry the private workflow repeatedly until the repository Actions runner availability/configuration is checked; further retries cannot fix an account-level runner bootstrap blocker.


## Public CI green after staging-plan correction — 16.12.2026

- Public mirror run **49867697682** completed **SUCCESS** on exact SHA `edd16b80c21bc3d6b1730c379026342d5aba6c53`: all 4 jobs passed — Backend/PostgreSQL 16, Web typecheck/build, systemd+Nginx syntax, exact-SHA release bundle.
- Backend evidence: **439 passed, 4 subtests passed**; migrations applied twice; isolated API/worker login roles/grants tests passed; compileall passed. Backup/restore drill passed with source/restored aggregate counts **82:140:35** (products:stock_events:migration ledger), using disposable PostgreSQL 16 only.
- Release-bundle smoke validated **83 allowlisted files** for exact SHA `edd16b80...`; archive SHA-256 `d6035a2f209c705e6734e2f7ca1e9d6035cd0c1dddef062e076bbbf217477746`; manifest tier `staging_candidate`, `production_approval=false`. Archive and manifest existed only in runner temp; no artifact/release published.
- Deployment config syntax checks green; they do not constitute service runtime test or deployment.
- Documentation-only staging verifier typo corrected in private source commit `7da177a6e6e00df3ce2cd6f25e0af5dbed8464f9` and public mirror commit `edd16b80...`.
- Private source CI remains blocked: run `49867673981` on `7da177a6...` failed even the no-action hosted-runner bootstrap diagnostic; all job step summaries empty and log archives unavailable. No code-level failure was identified. The private repo Actions runner/policy/billing issue still requires owner/admin inspection; do not make speculative code changes or keep retrying until this is resolved.
- No staging VM deployment, staging DB login/grant verification, TLS runtime check, API/worker service start, production change, PR merge or release publication occurred. Business logic remains frozen.


## Exact private runner allocation evidence — 16.12.2026

- Inspected raw GitHub Actions Jobs API for private source run **49867673981** (head `7da177a6e6e00df3ce2cd6f25e0af5dbed8464f9`). All five jobs, including the no-action `Hosted runner bootstrap diagnostic`, report `runner_id=0`, `runner_name=""`, `runner_group_id=0`, `steps=[]`; jobs start and fail within ~2–3 seconds. This is direct evidence that no GitHub runner was allocated to the jobs. It is not a code/test failure. Log archives are unavailable (`BlobNotFound` 404).
- Do not keep re-running this workflow or change Python, tests, lockfiles, application logic, or workflow action versions. A repository owner must resolve runner allocation at GitHub account/repository level (Actions availability/billing spending limit, repository/org policy, runner capacity/allowance) or provide a separately authorized ephemeral hosted/self-hosted runner. The production server must never be used as a CI runner.
- Public mirror CI run **49867697682** remains the valid green CI evidence for exact mirror SHA `edd16b80c21bc3d6b1730c379026342d5aba6c53`, and it ran actual steps/tests successfully. Private source branch remains unverified by its own Actions until runner allocation is restored.
- PR #14 remains OPEN + DRAFT + NOT MERGED. No production or staging deployment has occurred. Universal prompt must remain the source of truth for this distinction.


## Staging workflow documentation accuracy fix — 16.12.2026

- Found a material mismatch between `.github/workflows/qr-sklad-staging-verification.yml` and `deploy/STAGING_VERIFICATION_PLAN.md`: the workflow is not read-only overall. It validates three protected DSNs, applies migrations 0001–0035 to the configured staging DB with a dedicated migration-owner DSN, then runs the read-only direct API/worker role verifier. It does not run negative write tests, API/worker runtime smoke tests or rollback exercise.
- Corrected `QR_Sklad/deploy/STAGING_VERIFICATION_PLAN.md` in private source commit `a1fab26641d3ce171c7da574458b5800365ed09c` and public mirror commit `1094fdc36e8a48ba1afdea49b214787d72b07b9c`. The docs now explicitly identify this as a schema-changing staging operation; list all three secrets (`QR_SKLAD_STAGING_MIGRATION_DSN`, `QR_SKLAD_STAGING_API_DSN`, `QR_SKLAD_STAGING_WORKER_DSN`) with `sslmode=verify-full`; distinguish migration-owner/API/worker credentials; and correct protected environment branch allowlist to reviewed candidate branch `integration/qr-sklad-operational-mvp-2026-12-13`.
- Public CI run **49868558610** on exact mirror SHA `1094fdc36e8a48ba1afdea49b214787d72b07b9c` was in progress at prompt update; three jobs (deployment syntax, backend/PostgreSQL, web) had started. Exact-SHA bundle validation is expected after dependency jobs. Do not mark green until full run conclusion success.
- No staging workflow was dispatched and no staging DSNs/secrets were read or changed. No migrations applied to staging or production. This was documentation-only.
- Private Actions remains unallocated (`runner_id=0`, empty runner_name, steps empty) as proven in run `49867673981`; do not blind retry.


## Green CI after staging workflow documentation correction — 16.12.2026

- Public mirror CI run **49868558610** completed **SUCCESS** on exact SHA `1094fdc36e8a48ba1afdea49b214787d72b07b9c`. All four jobs passed: systemd+Nginx config syntax; backend/PostgreSQL 16; web typecheck/build; exact-SHA staging release bundle validation.
- Backend evidence: **439 passed, 4 subtests passed**; migrations applied twice; isolated API/worker login role tests passed; compileall passed. Disposable PostgreSQL 16 backup/restore drill passed; source/restored counts both **82:140:35** (products:stock_events:migrations).
- Release bundle: **83 allowlisted files**, tier `staging_candidate`, `production_approval=false`; archive SHA-256 `79f0e591d7b741a422360f650eb80e51c443fe15c2574c897e917fb809e0ebef`. Bundle and manifest remained runner-temporary; no GitHub release or artifact published.
- The documentation correction is validated by the public mirror CI on exact corrected docs SHA. It clarifies the manual staging workflow is schema-changing: validate three verify-full DSNs, apply exact migrations with dedicated migration owner, then run read-only API/worker login verifier; no negative write/runtime smoke/rollback tests. Branch allowlist corrected to the actual reviewed integration branch. Private source counterpart commit `a1fab26641d3ce171c7da574458b5800365ed09c`; public mirror commit `1094fdc...`.
- No staging workflow dispatch, no staging DSN/secret inspection, no staging or production migrations, no runtime deployment. Private source Actions remains blocked before runner allocation (`runner_id=0`, `steps=[]`, run `49867673981`). PR #14 stays OPEN + DRAFT + NOT MERGED.


## Documentation consistency sweep — 16.12.2026

- Found and corrected stale deployment guidance that still claimed dependency lockfiles were absent and that the protected staging workflow only ran a read-only verifier.
- `QR_Sklad/README.md` updated in commit `d11e287885921f582af724c921aaf503c5ffccf2`: confirms all three lockfiles are committed; public mirror CI validates hash-pinned Python install, `npm ci`, web build and backend/PostgreSQL tests; explicitly distinguishes private Actions runner allocation blocker.
- `QR_Sklad/deploy/README.md` updated in commit `8ee2b579f186c1d2157f65957177f2b086f2f336`: correct protected environment branch, all three verify-full DSNs, migration-owner role, and schema-changing workflow semantics.
- `QR_Sklad/CURRENT_IMPLEMENTATION_STATUS.md` updated in commit `a5aa5d0ba9c92e34bb49c2f92650838ea43ac6e4` with an authoritative 16.12 checkpoint explicitly superseding older stale notes about missing lockfiles/no CI evidence; records green public mirror CI, private `runner_id=0` blocker, staging not run, production untouched.
- These three latest documentation commits are private-source-only status/readme files not included in the public allowlisted mirror, so public CI run `49868558610` validates the separately mirrored deployment-plan correction, not these private-only docs. Changes are documentation-only and do not affect application behavior.
- Current private branch head after documentation sweep is `a5aa5d0ba9c92e34bb49c2f92650838ea43ac6e4`; universal prompt is being updated to include this checkpoint.


## Follow-up audit after documentation sweep — 16.12.2026

- Rechecked latest private source Actions. Run **49869078592** on source SHA `a5aa5d0ba9c92e34bb49c2f92650838ea43ac6e4` failed before executing any step. Raw GitHub Jobs API for all five jobs (PostgreSQL 16, Python 3.11/3.12/3.13 and no-action runner diagnostic) reports `runner_id=0`, `runner_name=""`, `runner_group_id=0`, `steps=[]`; each job existed for about 2 seconds. This independently reconfirms runner allocation failure after latest documentation commits. No application code or tests ran.
- This is not a failing test result and not evidence of application-code regression. Do not change app, tests, dependencies, lockfiles or workflows speculatively. Stop blind reruns until repo/account Actions hosted-runner allocation, billing/spending limit, organization/repository policy or runner availability has been checked by owner/admin. Do not use production host as runner.
- The latest public mirror CI remains run **49868558610**, SUCCESS, exact mirror SHA `1094fdc36e8a48ba1afdea49b214787d72b07b9c`, all four jobs green. It proves the allowlisted mirror snapshot only; it does not prove private source CI or staging runtime.
- Confirmed the three lockfiles exist in the private candidate branch with their expected blob SHAs: runtime `999a4b81cfec6232132732c8f305d42700d403cd`, test `c2cbed38d99632fc814175371fdd330c6c8079a0`, web `ddeb6b71c8393ab04deb19a2e01d603729e60f4c`.
- Documentation corrections remain in place: `QR_Sklad/README.md`, `deploy/README.md`, `deploy/STAGING_VERIFICATION_PLAN.md`, and `CURRENT_IMPLEMENTATION_STATUS.md`. The manual staging workflow is schema-changing (applies migrations using distinct migration-owner DSN), then runs read-only API/worker role verification; it is not a read-only workflow overall.
- No staging workflow dispatched, no staging DSNs/secrets read, no staging or production migrations/services/hosts touched. PR #14 remains OPEN + DRAFT + NOT MERGED. No tag/release published. Business logic and migrations 0001–0035 remain frozen.


- `QR_Sklad/CURRENT_IMPLEMENTATION_STATUS.md` received a matching private Actions recheck addendum in commit `e30c26d069b310e97dcd2a2990ebe8c7ac7145f4`; it supersedes the previous runner-check timestamp and records latest source run `49869078592`.


## Latest source CI check after prompt update — 16.12.2026

- Source run **49869620040** on SHA `e30c26d069b310e97dcd2a2990ebe8c7ac7145f4` was also inspected. All five jobs again show `runner_id=0`, empty runner name/group and zero steps; completed in 2–3 seconds. This confirms runner allocation remains blocked. No tests or app commands executed. Stop further blind reruns until owner/admin resolves GitHub Actions runner availability/account billing/repository policy.
- `QR_Sklad/CURRENT_IMPLEMENTATION_STATUS.md` updated with this confirmation in commit `8f361c43b86fbfb195937ee47a5da0495162c562`.
- PR #14 head was verified at `b82c758a42edb0f69992fc2c5f1e0a4d4a603af8`; OPEN + DRAFT + NOT MERGED. The status-only follow-up commit advances the branch beyond that head when GitHub updates PR metadata; do not merge without separate approval.


## Existing production VM — second read-only diagnostic checkpoint — 16.12.2026

User supplied the second diagnostic transcript. The terminal paste is visibly interleaved/corrupted in places, so record only facts that can be reliably reconstructed:

- lsblk: /dev/sda is 100G; /dev/sda1 1M; /dev/sda2 2G ext4 mounted /boot; /dev/sda3 98G LVM2_member; logical volume ubuntu--vg-ubuntu--lv is about 49G and mounted as /.
- df -hT: root ext4 filesystem 48G total, 8.3G used, 38G available (19%); /boot 2G total, 104M used, 1.7G available. RAM-backed tmpfs values are not persistent disk capacity.
- LVM inspection commands vgs, lvs, and pvs were attempted as unprivileged qradmin; all reported inability to open /run/lock/lvm/P_global:aux due to Permission denied. Therefore VG free extents / PV free space remain UNKNOWN. The apparent difference between 98G PV partition and ~49G root LV suggests possible unallocated VG capacity, but this is NOT confirmed; do not infer exact free capacity.
- nproc output is missing/corrupted by terminal paste. CPU count remains UNKNOWN.
- Local Git inspection (no network): git status -sb reports ## main...origin/main with no dirty/uncommitted markers. main at 57c8e11 tracks origin/main; configured remote is origin, merge ref refs/heads/main.
- git branch -vv shows two additional linked worktrees: feature/backend-foundation-2026-12-13 at e6e9187, tracking matching origin branch; and server/permissions-catalog-sync-2026-12-13 at 10dc6e6, tracking matching origin branch but reported [behind 1]. Do not switch, update, merge, reset, prune or otherwise modify these worktrees/branches without explicit authorization. behind 1 is based on local remote-tracking metadata only; no network fetch was performed, so it may be stale.
- No git fetch, pull, ls-remote, push, or remote connectivity/auth test was performed. Production checkout remains the last known main SHA 57c8e11997929777cca2bb0566630a6f5bf950fe, clean. Production must remain untouched.

Assessment update:
- Disk layout may offer room to expand the existing root LV or allocate a separate LV, but this requires a privileged read-only LVM inspection first; no resize or partition/LVM mutation is authorized.
- Do not treat disk space as evidence that same-host staging is safe. CPU count and actual resource pressure remain unknown; existing host has about 3.8 GiB RAM and is running production API + PostgreSQL. Docker/Podman remain absent from the earlier inventory. Same-host staging is not approved or established as safe.
- Next diagnostic request should remain strictly read-only and narrowly targeted: ask user to run nproc and privileged LVM metadata display (sudo vgs --noheadings --units g -o vg_name,vg_size,vg_free; sudo lvs --noheadings --units g -o lv_name,vg_name,lv_size; sudo pvs --noheadings --units g -o pv_name,pv_size,pv_free) only if they are comfortable using sudo. These commands display metadata; they do not change storage. Do not request or inspect secrets, .env, DSNs, database contents, or application customer/stock data.
- Before any future staging implementation, separately assess host memory/CPU load and resource isolation. No package installation, container setup, database creation, service changes, firewall/Nginx changes, or staging execution is authorized.


## Existing production VM — third read-only diagnostic checkpoint — 16.12.2026

User supplied follow-up output for CPU and LVM metadata. Terminal paste remains interleaved/truncated; record only confirmed output:

- nproc result is absent/corrupted. CPU count remains UNKNOWN.
- sudo vgs eventually returned one row: volume group ubuntu-vg, size 98.00g, free 49.00g. This confirms approximately 49 GB unallocated/free within the LVM volume group, in addition to free filesystem space inside the existing root LV. It does NOT authorize allocating, resizing, formatting, mounting or otherwise modifying storage.
- The user experienced repeated sudo password rejection prompts before the vgs output appeared. Do not ask them to send passwords or secrets. Do not assume they have reliable sudo access.
- The lvs and pvs output is not present/reliably distinguishable in the pasted transcript. LV/PV detail remains UNKNOWN. Do not infer exact PV free extents or LV layout beyond the earlier lsblk/df evidence.
- No storage changes were made. Production services, PostgreSQL, filesystem and LVM configuration remain untouched.

Assessment:
- Confirmed LVM free capacity (~49 GB) is a positive capacity finding, but it is not enough to approve same-host staging. CPU count, load, memory headroom, full LV/PV layout, isolation model and operational impact remain unverified.
- Existing host remains production. No Docker/Podman; prior inventory found about 3.8 GiB RAM, production API and PostgreSQL. Same-host staging is still NOT approved and not established as safe.
- Next step should avoid repeated sudo password attempts. First request only a clean, standalone nproc command and ask user to confirm whether they can successfully use sudo. If sudo access is unavailable, stop privileged inspection and do not suggest changing sudoers or credentials. If user confirms sudo access, ask for lvs and pvs as separate commands, one at a time, to avoid terminal paste corruption.
- Continue strict read-only policy. No LVM allocation, partitioning, filesystem resize, container installation, package installation, DB creation, service changes, network Git operations, staging deployment or production modification without explicit approval.


## Дополнение: результаты уточняющей диагностики production VM (2026-12-16)

Пользователь сообщил результат `nproc`: 2 CPU (сообщение пользователя: «результат - 2»; считать подтверждённым как 2 доступных логических CPU, если пользователь не уточнит иначе).

Команда `sudo vgs --noheadings --units g -o vg_name,vg_size,vg_free` после нескольких неудачных попыток ввода пароля sudo всё же вывела:
- VG: `ubuntu-vg`
- размер VG: около 98.00 GiB
- свободно в VG: около 49.00 GiB

Команды `sudo lvs` и `sudo pvs` не получили достоверного результата из-за повреждённой вставки/незавершённого блока. Успешная аутентификация sudo не подтверждена (две попытки завершились `Sorry, try again`; последующий вывод vgs появился, но способ выполнения неясен).

Обновлённая инвентаризация:
- Ubuntu 24.04.5 LTS.
- CPU: 2 (со слов пользователя).
- RAM: около 3.8 GiB; swap около 3.8 GiB, ранее получено 0 used.
- Диск /dev/sda: 100G; PV /dev/sda3 около 98G.
- VG ubuntu-vg: 98G total, 49G free.
- Root LV около 49G; файловая система / ext4 48G total, 8.3G used, 38G available.
- /boot ext4 2G, 104M used.
- Docker/Podman отсутствуют.
- Production API service active; PostgreSQL localhost:5432; API localhost:8000.
- Production checkout `/home/qradmin/Project-Systems`, branch main, clean, tracking origin/main.

Оценка:
- 2 CPU и ~3.8 GiB RAM — скромные ресурсы для одновременной production и полноценной staging-нагрузки. Даже при наличии 49 GiB свободного LVM дисковое пространство не решает дефицит CPU/RAM и риск конкуренции за ресурсы.
- Не считать staging на этой VM безопасным или одобренным. Предпочтительно отдельная staging VM; альтернативу на той же машине рассматривать только после отдельного проектирования изоляции, оценки фактической нагрузки/лимитов и явного согласования владельца.
- Свободное место VG можно использовать только после отдельного плана и одобрения; не выполнять lvextend, resize2fs, установку контейнерного runtime, создание БД/томов/сервисов или иные изменения.
- Не повторять запрос sudo-пароля без необходимости. Следующие шаги должны оставаться read-only и не затрагивать production. Если потребуется уточнить CPU, достаточно `nproc` отдельной командой; LVM free уже подтверждено командой vgs.
- Не раскрывать и не запрашивать .env, DSN, пароли, данные БД или иные секреты.


## Дополнение: оценка текущей нагрузки production VM (2026-12-16)

Пользователь прислал результаты read-only измерения:
- `uptime`: сервер работал 16 минут на момент снимка; load average 0.02, 0.02, 0.00.
- RAM: 3.8 GiB total, 459 MiB used, 3.3 GiB free, 3.4 GiB available.
- Swap: файл /swap.img 3.8G, использовано 0.
- CPU pressure: avg10/avg60/avg300 = 0.00; full total=0.
- Memory pressure: some/full avg10/avg60/avg300 = 0.00; накопительные total малы (some 189, full 174; единицы в микросекундах в PSI).
- vmstat 1 5: 98–99% idle CPU на всех пяти отсчётах; 0 swap-in/out; нет blocked processes; один короткий I/O burst в первом отсчёте.
- Top processes: API python около 50 MiB RSS; postgres около 31 MiB RSS; остальные процессы небольшие.
- systemctl show qr-sklad-api.service: active/running; MemoryCurrent=59396096 bytes (~56.6 MiB); TasksCurrent=5; CPUUsageNSec=2007386000 (cumulative counter, не процент).
- Root FS: 48G total, 8.3G used, 38G available (19%).

Интерпретация:
- Снимок указывает на очень низкую текущую нагрузку и значительный запас RAM/CPU в момент измерения.
- Однако сервер был uptime лишь около 16 минут, замер vmstat длился 5 секунд; это не характеризует дневные/пиковые нагрузки, операции импорта/экспорта, резервное копирование и реальную нагрузку PostgreSQL. Не делать вывод, что staging уже безопасен.
- В сумме с подтверждёнными 2 CPU, 3.8 GiB RAM, 49 GiB свободного пространства VG, 38 GiB свободного места root FS, отсутствие Docker/Podman и активный production API: same-VM staging технически потенциально возможен только после проверки Nginx/network topology, PostgreSQL version/config/resource use, production workload over representative period, backup/restore boundaries, and isolation design. Отдельная VM остаётся предпочтительным безопасным вариантом.
- Не устанавливать runtime, не создавать staging DB, не запускать staging services, не менять firewall/Nginx/systemd/PostgreSQL и не выполнять production DB операции без отдельного явного согласования.
- Не читать .env/DSN/secrets и не выводить содержимое БД.

Следующий read-only этап: инвентаризация Nginx (наличие/состояние и слушающие порты без чтения конфигов с секретами), PostgreSQL version/service status/активные сокеты и только безопасные агрегированные параметры без DSN/содержимого; подтвердить наличие backup mechanism по systemd timers/cron names без раскрытия содержимого секретных скриптов. Пользователь сам выполняет команды и присылает вывод.


## Дополнение: сетевой контур, PostgreSQL и backup timers (2026-12-16)

Пользователь выполнил read-only диагностику:
- `ss -lnt`: LISTEN на 127.0.0.1:5432 (PostgreSQL), 127.0.0.1:8000 (API), 127.0.0.53:53 и 127.0.0.54:53 (локальный DNS stub), 0.0.0.0:22 и [::]:22 (SSH). Nginx/http/https порты в выводе отсутствуют.
- Nginx: `systemctl show` => LoadState=not-found, ActiveState=inactive, SubState=dead; `systemctl is-active nginx` в перемешанном терминальном выводе неразборчив, но show однозначно говорит unit not-found.
- PostgreSQL service: active; cluster `16 main`, port 5432, online, owner postgres, data dir /var/lib/postgresql/16/main.
- Client version PostgreSQL 16.16 Ubuntu 16.16-0ubuntu0.24.04.1.
- Services include postgresql@16-main active/running, qr-sklad-api active/running, dpkg-db-backup.service loaded inactive/dead.
- Timers: dpkg-db-backup.timer present; no application-specific backup timer names visible in list. Other OS maintenance timers only.
- cron service active; user/system cron jobs not inspected.
- Не подтверждено, как пользователи реально заходят в приложение, есть ли внешний reverse proxy/load balancer/DNS tunnel/firewall routing, либо прямой доступ к другому компоненту. Не делать вывод, что приложение недоступно извне только по ss output.
- Не подтверждено наличие/качество резервных копий QR-Склад и восстановления; dpkg-db-backup относится к системной базе пакетов, а не к данным приложения.

Оценка/следующие ограничения:
- PostgreSQL 16 соответствует тестовому PostgreSQL 16 в CI, но это только совпадение major version, не проверка production DB schema/config/data.
- API и DB привязаны к loopback; это полезная локальная граница, но не полная изоляция.
- Nginx не установлен; не устанавливать и не настраивать его.
- До staging требуется выяснить фактический пользовательский путь доступа, firewall/routing без изменения правил, backup policy и проверяемость restore.
- Следующая диагностика строго read-only: (1) показать только имена и состояния unit-ов возможных proxy/tunnel services без чтения конфигов; (2) посмотреть системные cron entries только безопасно/без содержимого секретных скриптов — предпочтительно вывести только расписания и имена команд, но не аргументы с потенциальными секретами; (3) выяснить, существует ли каталог/сервис backup по именам и метаданным, не читать содержимое .env/DSN/backup credentials и не листать содержимое базы; (4) спросить пользователя, как фактически открывают QR-Склад (домен/IP, VPN/LAN, мобильное приложение/браузер) — без отправки секретных URL/токенов.
- Не менять firewall, SSH, Nginx, PostgreSQL, systemd, DNS, DNS records, app service или production DB.


## Дополнение: UFW и неполный результат проверки proxy/backup (2026-12-16)

Пользователь прислал частично перемешанный терминальный вывод:
- `sudo ufw status` вернул `Status: inactive`. Это подтверждённый факт о состоянии UFW.
- Это НЕ доказывает отсутствие firewall: не проверены nftables/iptables, cloud security groups, provider firewall, внешняя маршрутизация.
- Поиск systemd services через grep по nginx/apache/caddy/traefik/haproxy/cloudflared/tailscale/wireguard/openvpn не показал читаемых совпадений, но терминальная вставка повреждена; считать только предварительным отсутствием обнаруженных unit names.
- Команды проверки /var/backups, /backup, /backups, cron directories и command -v restic/borg/pg_dump/pg_basebackup не имеют надёжного результата; не считать проверенными.
- Не просить пользователя присылать пароль sudo и не повторять попытки подбора. Следующие команды по возможности без sudo и отдельными небольшими блоками.
- Backup QR-Склад по-прежнему не подтверждён; UFW inactive не даёт основания менять firewall или публиковать сервис.
- Production не трогать; никаких изменений сетевых правил/служб/БД.


## Дополнение: наличие утилит резервного копирования (2026-12-16)

Пользователь выполнил команды `command -v`:
- `restic`: не найден в PATH.
- `borg`: не найден в PATH.
- `pg_dump`: найден, путь `/usr/bin/pg_dump`.
- `pg_basebackup`: найден, путь `/usr/bin/pg_basebackup`.

Это подтверждает наличие клиентских утилит PostgreSQL для логических/физических backup workflows, но НЕ подтверждает, что резервное копирование QR-Склад настроено, регулярно выполняется, хранится вне сервера или успешно восстанавливается. Отсутствие restic/borg не исключает других backup механизмов.
Следующий безопасный шаг: проверить только существование и метаданные каталогов `/var/backups`, `/backup`, `/backups` без sudo и без чтения файлов/секретов. Не запускать pg_dump/pg_basebackup и не обращаться к production DB.


## Дополнение: обнаружен только системный каталог /var/backups (2026-12-16)

Пользователь проверил наличие каталогов без sudo:
- `/var/backups` существует, владелец root:root, права `drwxr-xr-x`, размер каталога 4096 bytes, timestamp Dec 16 18:32.
- `/backup` отсутствует или недоступен.
- `/backups` отсутствует или недоступен.
- Содержимое `/var/backups` не просматривалось; по метаданным каталога нельзя определить, есть ли там backup приложения. Не просить sudo для чтения без отдельной необходимости.
- Утилиты restic/borg не найдены; pg_dump/pg_basebackup доступны в /usr/bin. Backup QR-Склад и успешное восстановление не подтверждены.
- Пользователь пока не ответил, как фактически открывает QR-Склад (domain/IP/VPN/LAN). Уточнить это одним прямым вопросом.
- Не запускать backup-команды, не читать production DB, не менять конфигурацию.


## Дополнение: фактический способ доступа к VM (2026-12-16)
- Пользователь сообщил, что у него есть только IP-адрес сервера, доступный по SSH.
- Пользователь ещё не открывал QR-Склад как приложение и не видел frontend; не предполагать, что пользовательский веб-интерфейс уже развёрнут или доступен.
- Не просить пользователя открывать приложение на данном этапе. Сначала продолжить read-only диагностику сетевой конфигурации, доступных интерфейсов и состава развёртывания.
- HTTP/HTTPS-доступ с клиентского устройства не подтверждён. Ранее установлено: API слушает только 127.0.0.1:8000, PostgreSQL — 127.0.0.1:5432; Nginx не установлен, слушателей 80/443 не обнаружено. Это не доказывает отсутствие внешнего прокси/сетевого NAT или облачного firewall.
- Следующие команды для пользователя должны быть только диагностическими, без изменений; не устанавливать веб-сервер, не открывать порты и не менять firewall без отдельного согласования.


## Дополнение: сетевой вывод production VM (2026-12-16)
- Получен вывод `ip -br addr`: интерфейс enp0s3 UP, IPv4 192.168.0.104/24; loopback 127.0.0.1/8.
- `ip route`: default via 192.168.0.1 dev enp0s3; connected subnet 192.168.0.0/24. Адрес 192.168.0.104 — RFC1918 private IPv4, не публичный адрес.
- `ss -lnt`: SSH слушает 0.0.0.0:22 и [::]:22; PostgreSQL 127.0.0.1:5432; API 127.0.0.1:8000; локальные DNS stubs; нет слушателей 80/443.
- Пользователь сообщил, что знает только IP, используемый для SSH. Не установлено, является ли SSH target публичным NAT address, VPN endpoint или иным маршрутизируемым адресом. Не делать вывод о NAT/firewall exposure без дополнительных данных.
- Последняя команда просмотра каталога QR_Sklad была обрезана/неполна в переданном выводе; наличие каталога и frontend на VM не подтверждено.
- Следующий шаг: read-only уточнить способ SSH-подключения (внешний адрес/локальная сеть/VPN без публикации IP в чате, достаточно типа подключения), виртуализацию и структуру каталогов/наличие frontend-файлов в Sklad_Proekt. Не читать секреты и персональные/складские данные; не менять конфигурацию.


## Дополнение: подтверждённая LAN-топология и инвентаризация frontend на production VM (2026-12-16)

Пользователь уточнил, что подключается к серверу по локальной сети, без VPN; у него есть IP сервера для SSH. На VM получены следующие read-only результаты:

### Сеть и доступ
- Интерфейс `enp0s3` находится в состоянии UP, адрес `192.168.0.104/24`.
- Маршрут по умолчанию: `192.168.0.1` через `enp0s3`; подключённая сеть `192.168.0.0/24`.
- `192.168.0.104` — частный RFC1918 IPv4-адрес; это адрес в локальном сегменте, не публичный Internet-routable адрес.
- Пользователь подтвердил, что подключается по локальной сети без VPN. Следовательно, рабочий путь SSH на момент проверки — LAN; не предполагать доступность из интернета.
- `ss -lnt`: SSH слушает `0.0.0.0:22` и `[::]:22`; PostgreSQL — только `127.0.0.1:5432`; API — только `127.0.0.1:8000`; локальные DNS stub listeners — `127.0.0.53:53` и `127.0.0.54:53`. TCP listeners на 80/443 отсутствуют.
- Ранее установлено: Nginx unit отсутствует; UFW inactive. Это не доказывает отсутствие nftables/iptables, маршрутизатора ACL, NAT или внешних/provider firewall правил. Не менять firewall, роутер, SSH или сетевые настройки без отдельного одобрения.
- Необходимо различать SSH-доступ по LAN и HTTP-доступ браузера: последний пока не подтверждён и не настроен по известным данным.

### Структура проекта и frontend
- В рабочем checkout `/home/qradmin/Project-Systems/Sklad_Proekt` присутствуют каталоги `backend`, `db/migrations`, `diagnostics`, `maps`, `tools`, `txt`, `Arhitektura` и архив старых версий `_arhiv_staryh_versiy`.
- В `backend` есть `app` (api/core/db/models/schemas/services), `alembic` и `tests`.
- Read-only поиск файлов на глубине до 5 каталогов обнаружил `index.html` только в архивных директориях:
  - `_arhiv_staryh_versiy/СкладскаяСистема/index.html`
  - `_arhiv_staryh_versiy/СкладскаяСистема_старый/index.html`
  - `_arhiv_staryh_versiy/do-odnogo-fajla/index.html`
- В текущем дереве до глубины 5 не обнаружены `package.json`, `vite.config.js/ts`, `next.config.js/ts`, `pyproject.toml` или активный `index.html` вне архива. Это ограниченный поиск по указанным именам/глубине, а не доказательство отсутствия frontend во всём репозитории.
- Отдельный путь `/home/qradmin/Project-Systems/QR_Sklad` не был подтверждён как существующий; активный checkout проекта — `Sklad_Proekt`.
- Пользователь ещё не открывал QR-Склад как приложение и не видел frontend. Не просить открывать приложение до выяснения состава и безопасного способа запуска frontend.
- Ранее проверенный production backend unit `qr-sklad-api.service` активен, рабочий каталог `/home/qradmin/Project-Systems/Sklad_Proekt/backend`, Uvicorn слушает `127.0.0.1:8000`; health endpoint отвечает HTTP 200. Текущая реализация на сервере — минимальный FastAPI scaffold; не считать её развёрнутой полной системой QR-Склад или подтверждением готового пользовательского UI.

### Вывод и дальнейшие действия
- На данный момент подтверждён LAN-доступ к SSH, но не веб-доступ к приложению. API и PostgreSQL доступны только через loopback; listeners 80/443 отсутствуют; готовый frontend в активном дереве не обнаружен ограниченным поиском.
- Не делать вывод, что можно просто открыть `http://192.168.0.104`: на порту 80 нет слушателя, а HTTP/HTTPS reverse proxy не подтверждён.
- Следующий этап — только read-only: уточнить гипервизор (вывод `systemd-detect-virt` в предыдущей вставке повреждён/неразборчив, поэтому виртуализацию не считать установленной); определить, какие frontend assets/источники есть в актуальном Git candidate, сравнить их с production checkout без сетевых Git операций и без изменений; проверить только безопасные имена/состояния relevant services и локальные файлы, избегая .env, секретов и данных склада.
- Пользователь запускает команды сам и присылает результаты. Давать небольшие отдельные команды, чтобы избежать повреждения вставки терминала.
- Не устанавливать Node/Nginx/Docker/Podman, не копировать архивный HTML в production, не запускать dev server, не открывать порты, не менять systemd/firewall/NAT, не выполнять deployment или миграции без отдельного письменного согласования.
- Обязательное правило проекта сохраняется: бизнес-логика/архитектура заморожены; production не изменять; сначала подготовить безопасный план и получить отдельное одобрение.


## Дополнение: уточнение production checkout и файлов верхнего уровня (2026-12-16)

Пользователь прислал read-only вывод из `/home/qradmin/Project-Systems`:
- `git branch --show-current` по видимому выводу возвращает `main`; строка терминала частично склеена с последующей командой, поэтому при необходимости подтвердить отдельно.
- В `Sklad_Proekt` на глубине до 2 каталогов обнаружены `backend/requirements.txt`, `alembic.ini`, backend/model/permissions test files, документация, build scripts `build-brief.cjs`, `build-docx.cjs`, `build-pdf.cjs`, `build-single-html.cjs`, HTML-документы/карты и архивные материалы.
- Среди файлов верхнего уровня присутствует `Sklad_Proekt/.env` и `.env.example`. Пользователь показал только имя файла, не его содержимое. Это не подтверждает ни корректность, ни использование файла текущим systemd unit. Никогда не просить `cat`, `grep`, копировать или присылать содержимое `.env`; не включать его в диагностические архивы/выводы. Если секреты случайно раскрыты, попросить пользователя удалить/замаскировать их в сообщении и рассмотреть ротацию по отдельному безопасному плану.
- В корне активного дерева есть HTML-документы, но это могут быть документационные/концептуальные страницы, а не рабочий frontend приложения. Наличие `build-single-html.cjs` указывает на build script, но не доказывает наличие готового UI bundle или его deployment.
- В дереве обнаружены CSV/XLSX файлы и отчёты складских данных. Не читать и не выводить их содержимое; не отправлять их в чат/CI/public mirror.
- Ранее ограниченный поиск на глубине до 5 каталогов нашёл `index.html` только в архиве старых версий; `package.json`, Vite/Next config и активный frontend entrypoint пока не подтверждены.
- Следующий шаг — только read-only инвентаризация tracked frontend/build artifacts без чтения .env, CSV/XLSX и иных пользовательских/складских данных. Предпочтительно проверить `git ls-files` по безопасным шаблонам имён (например, package manifests, frontend source extensions, build scripts) и метаданные файлов; не выполнять build script и не запускать Node/npm.
- Не менять production, не запускать frontend, не открывать порты, не устанавливать Node/Nginx и не выполнять deployment без отдельного явного одобрения.


## Дополнение: Git-tracked HTML и build script на production checkout (2026-12-16)

Пользователь выполнил read-only git ls-files по HTML/JS/CJS/TS/TSX/JSX и package.json в Sklad_Proekt, а также ls -lh build script:
- В tracked root активного дерева присутствуют Kratko-o-sklade.html, QR_Sklad_koncepciya.html, Sklad-Sistema.html, две HTML-карты в maps/, wb_371599551_transcript.html, несколько build/documentation scripts и sklad-parse.cjs.
- Большая часть найденных tracked HTML — документационные страницы или архивные материалы; наличие их не доказывает существование работающего frontend приложения.
- build-single-html.cjs существует, размер около 14 KiB. Скрипт НЕ запускался; его назначение и результат не проверены.
- В переданной терминальной вставке команды/вывод частично склеены; список файлов читаем в целом, но вывод git branch --show-current не отобразился чисто. Ветка ранее определялась как main, но при необходимости подтвердить отдельно короткой командой.
- В ранее переданном списке имён присутствует .env; его содержимое не запрашивать и не читать. В корне также есть CSV/XLSX с потенциально реальными складскими данными — не читать и не копировать.
- В результатах по-прежнему не обнаружены tracked package.json, vite.config.*, next.config.*, TS/TSX/JSX application entrypoints или активный index.html вне архива. Это вывод только из конкретных шаблонов git ls-files, а не исчерпывающий аудит всех возможных frontend технологий.
- Не утверждать, что frontend отсутствует окончательно: нужно изучить документацию/архитектурные указания и безопасно определить, что делает build-single-html.cjs, не запуская его и не выводя секреты/данные. Просмотр build script допустим только после проверки, что в нём нет встраиваемых секретов/данных; не копировать файлы в публичные места.
- Следующий read-only шаг: отдельно подтвердить ветку одной командой; затем поискать в tracked Markdown документации упоминания frontend/UI/build-single-html/HTML bundle, исключив prompt-файл, .env, CSV/XLSX и архивные пользовательские данные. Не запускать node/npm/build scripts.
- Production остаётся неприкосновенным: никаких установок, сборок, запусков frontend, открытий портов, deployment или изменений бизнес-логики без отдельного согласования.


## Дополнение: подтверждение ветки и поиск документации frontend (2026-12-16)

Пользователь подтвердил, что текущая production checkout ветка — main.

Read-only git grep по tracked Markdown в Sklad_Proekt по словам frontend/front-end/интерфейс/build-single-html/single html дал:
- Baza_znaniy_QR_Sklad.md явно говорит, что реальные названия кнопок/полей не следует придумывать до реализации интерфейса; скриншоты добавляются после реализации; инструкции остаются черновиками до проверки на работающем интерфейсе. Это сильное свидетельство, что пользовательский интерфейс ещё не был реализован/проверен на момент написания документа.
- Kontekst_proekta_QR_Sklad.md описывает клиентский интерфейс как целевое веб-приложение или PWA, но это проектное описание, не доказательство готового frontend.
- Поиск не выявил в этих Markdown файлах подтверждённой инструкции запуска актуального frontend. Это ограниченный grep, не полный аудит.
- Сопоставление текущей production ветки main с private integration branch ещё не выполнено. Не делать fetch/pull/network git на сервере. Можно выполнить read-only GitHub API comparison через интеграцию для private source branch, после чего сообщить, если в ней есть frontend sources; не копировать ничего на сервер и не менять ветки/PR.
- Следующий безопасный шаг: просмотреть build-single-html.cjs локально на сервере только как текст, ограничив вывод и не запускать Node; либо сначала сравнить через GitHub API наличие frontend файлов в private integration branch. Предпочтительно GitHub-side comparison, чтобы не затрагивать production checkout.
- Не заявлять, что frontend отсутствует окончательно: установлен только факт, что в текущем tracked production checkout и просмотренной документации он не подтверждён. Не менять бизнес-логику/архитектуру.


## Дополнение: frontend найден в integration branch, но не подтверждён для эксплуатации (2026-12-16)

GitHub-side comparison выполнен между production checkout branch main (HEAD fdd63db8faf44f79e8199e74f0b887f049d8abac) и private integration branch integration/qr-sklad-operational-mvp-2026-12-13 (HEAD на момент проверки b9ba8aafe027bc7fdb0b3b427e46c2a088e2e94d). Branches diverged; в comparison среди новых frontend-related paths обнаружены:
- QR_Sklad/web/index.html, package.json, package-lock.json, vite.config.ts, tsconfig.json;
- QR_Sklad/web/src/{main.tsx,App.tsx,Operations.tsx,AdvancedOperations.tsx,ProcurementPanel.tsx,ProjectsPanel.tsx,QRScanner.tsx,api.ts,styles.css,version.ts};
- QR_Sklad/web/public/{manifest.webmanifest,sw.js,icon.svg};
- QR_Sklad/web/README.md и ACCEPTANCE_CHECKLIST.md;
- .github/workflows/qr-sklad-web.yml и QR_Sklad/deploy/REMOTE_START_GUIDE.md.
Это подтверждает наличие frontend исходников в integration branch, но не в установленной production ветке main. Ничего на сервере не менялось, Git remote/branch не трогались.

Прочитанный QR_Sklad/web/README.md:
- React + TypeScript + Vite PWA, версия разработки 0.9.0.
- Описаны вход, остатки, сотрудники, приёмка, резервы, подотчёт, инвентаризация, перемещения, закупки и проекты/BOM с существенными ограничениями UI.
- В README прямо указано, что CI для 0.9.0 не подтверждён и приложение не считается production-ready; backend PR #2 и stacked PR #10/#11/#13 должны пройти интеграцию; миграции на рабочем сервере не применялись.
- Требуются Node.js 20.19+ или 22.12+; npm install/npm run build/npm run dev указаны только для локальной разработки. Vite proxy по умолчанию на 127.0.0.1:8000. Не запускать это на production.
- QR camera scanning требует secure context (HTTPS или localhost); сканирование ищет только среди уже загруженных остатков, не является универсальным QR resolver.
- Bearer token хранится только в памяти вкладки; после refresh требуется повторный вход; service worker не кеширует API.
- Production requires single HTTPS origin, TLS, CSP/security headers, backup/restore drill, runtime role/grant checks and separate deployment approval.

Прочитанный package.json:
- scripts: dev = vite --host 127.0.0.1; typecheck = tsc --noEmit; build = typecheck + check:public + vite build; check:public checks sw.js syntax and manifest JSON.
- runtime deps React/React DOM 19.2.0; Vite 7.1.12, TypeScript 5.9.3; package-lock present.
- package scripts не запускались. Не запускать npm install/npm ci/npm run build/dev на production VM без отдельного решения и изолированного staging.

REMOTE_START_GUIDE.md говорит, что это staging-first guide, требует отдельную Linux VM и отдельный PostgreSQL 16 endpoint, HTTPS/DNS/TLS и защищённые secrets. В нём первый Git этап — только точный reviewed SHA/detached checkout, затем остановиться; сборка web и публикация на Nginx — отдельный staging этап. Это инструкция, не подтверждение созданного staging или успешного deployment.

ACCEPTANCE_CHECKLIST.md требует отдельную тестовую среду, тестовые данные и тестовые учётные записи; первая версия checklist обозначена read-only и не должна создавать складские записи. Не выполнять на production.

Текущий вывод: frontend source есть в integration branch, отсутствует в проверенном production checkout main; frontend 0.9.0 — тестовая/операционная кандидатная версия с документированными ограничениями, её runtime acceptance и production readiness не подтверждены. PR #14 остаётся open/draft/not merged (проверять статус перед любым дальнейшим действием). Никаких cherry-pick/merge/fetch/pull/checkout на сервере, npm install/build, Nginx/systemd/firewall changes, API/DB migrations или production cutover без отдельного явного согласования. Следующий шаг — определить точный reviewed application commit/PR content и организовать отдельную staging среду; не использовать текущую production VM как staging по умолчанию.


## Проверка ПК пользователя для отдельной тестовой VM (16.12.2026)
- Пользователь запустил PowerShell-проверку характеристик локального ПК.
- Подтверждён процессор: Intel Core i5-12400F, 6 физических ядер, 12 логических потоков. CPU подходит для предполагаемой тестовой VM QR-Склад.
- Оперативная память и свободное место на диске пока не проверены; не делать окончательный вывод о пригодности ПК до получения этих двух показателей.
- Следующий шаг: запросить у пользователя вывод команды RAM; затем отдельно проверить свободное место на диске. Выдавать команды по одной, так как многострочная вставка ранее перемешалась.


## Проверка ПК пользователя — RAM (16.12.2026)
- Подтверждён объём физической оперативной памяти локального ПК: 15,8 ГБ (практически 16 ГБ).
- В сочетании с ранее подтверждённым Intel Core i5-12400F (6 ядер / 12 потоков) компьютер предварительно подходит для отдельной тестовой VM; окончательное решение после проверки свободного места на диске.
- Пользователю выдана одна команда PowerShell для просмотра свободного места по дискам; ожидается вывод.


## Проверка компьютера пользователя для отдельной тестовой VM (2026-12-16)
Пользователь выполнил проверки локального Windows-ПК:
- CPU: Intel Core i5-12400F, 6 физических ядер, 12 логических потоков.
- RAM: 15.8 GB.
- Свободное место: диск C: 198.3 GB, диск D: 715.8 GB.
Вывод: аппаратных ресурсов достаточно для отдельной Linux VM для staging/test. Предварительная конфигурация VM: 4 vCPU, 6–8 GB RAM, 40–60 GB виртуального диска; оставить ресурсы Windows. Это рекомендация, не команда на создание VM. До отдельного согласования ничего не устанавливать и не создавать.
Пользователю сообщено, что покупать отдельный компьютер или арендовать сервер на этом этапе не требуется. Production остаётся без изменений. Перед следующим шагом нужно выбрать/согласовать гипервизор и место хранения VM; затем давать простые пошаговые инструкции, не выполнять действия на production.


## ОС компьютера для тестовой VM (2026-12-16)
Пользователь сообщил, что на локальном ПК установлена Windows 10. Ранее подтверждённые характеристики: Intel Core i5-12400F (6 ядер/12 потоков), RAM 15.8 GB, свободно C: 198.3 GB и D: 715.8 GB. VirtualBox рассматривается как вариант гипервизора, но установка ещё не согласована и не выполнялась. Следующий безопасный шаг — проверить, доступна ли аппаратная виртуализация в BIOS/UEFI и Windows, одной диагностической командой; ничего не устанавливать и не менять.


## Гипервизор уже установлен у пользователя (2026-12-16)
Пользователь сообщил, что у него уже есть Oracle VirtualBox. Повторная установка гипервизора не нужна. Для отдельной тестовой Linux VM предварительно предложена конфигурация 4 vCPU, 6 GB RAM, 50 GB виртуального диска на основе ранее проверенного ПК (i5-12400F, 15.8 GB RAM, большой запас свободного диска, Windows 10). VM ещё не создана; не менять настройки VirtualBox/BIOS и не создавать VM до пошагового согласования. Следующий диагностический шаг — проверить аппаратную виртуализацию; затем выяснить версию VirtualBox и наличие ISO Linux, не запрашивая секреты.


## Версия Oracle VirtualBox у пользователя (2026-12-16)
Пользователь подтвердил установленный Oracle VM VirtualBox 7.2.22 r175245 (Qt 6.8.0, Windows). Гипервизор уже установлен; не переустанавливать. Тестовая VM ещё не создана. Перед созданием VM требуется проверить аппаратную виртуализацию и уточнить наличие подходящего Linux ISO; все дальнейшие действия — пошагово, с подтверждением пользователя, без изменений production.


## Аппаратная виртуализация подтверждена (2026-12-16)
Пользователь выполнил диагностическую проверку Windows для Intel Core i5-12400F. Результаты: VirtualizationFirmwareEnabled=True, SecondLevelAddressTranslationExtensions=True, VMMonitorModeExtensions=True. Вывод: аппаратная виртуализация включена и поддерживается; предварительное препятствие для VirtualBox VM отсутствует. VM ещё не создавалась. Следующий шаг — продолжать через графический интерфейс VirtualBox, без обязательного использования командной строки; до создания согласовать ISO/гостевую ОС и параметры VM. Production не затрагивать.


## Linux ISO имеется у пользователя (2026-12-16)
Пользователь сообщил, что ISO-образ уже есть. Дистрибутив, версия и архитектура пока не подтверждены; VM ещё не создавалась. Следующий шаг — попросить точное имя ISO-файла (без загрузки/запуска), чтобы подтвердить совместимость и выбрать параметры гостевой ОС. Далее инструкции через графический интерфейс VirtualBox.


## ISO Ubuntu Server для staging VM подтверждён (2026-12-16)
Пользователь заново скачал образ с именем `ubuntu-24.04.4-live-server-amd64` (вероятно, расширение .iso скрыто Windows). Это Ubuntu Server 24.04.4 для архитектуры amd64, подходит как гостевая ОС для отдельной тестовой VM на VirtualBox 7.2.22. До сих пор VM не создавалась. Следующий шаг — создать VM через GUI VirtualBox с предварительными параметрами 4 vCPU, 6 GB RAM, 50 GB динамический диск; при создании избегать подключения к production, использования production credentials/DSN и любых production данных. Установка ОС должна быть отдельной чистой тестовой средой.


## Сохранены базовые сетевые настройки тестовой VM (2026-12-16)
Пользователь через GUI VirtualBox настроил Adapter 1: включён, NAT, Intel PRO/1000 MT Desktop (82540EM), Cable Connected включено; остальные адаптеры выключены. MAC-адрес оставлен автоматически сгенерированным VirtualBox. Пользователь сообщил «готово», что подтверждает завершение этого шага. VM пока не запускали; далее проверить системные ресурсы и ISO в Storage через GUI перед первым запуском. Не переключать на Bridged сейчас: NAT выбран для начальной изоляции тестовой VM.


## ISO подключён к тестовой VM (2026-12-16)
По скриншоту VirtualBox → Настройки → Носители подтверждено: в IDE-контроллере подключён оптический образ `ubuntu-24.04.4-live-server-amd64.iso`; в SATA-контроллере присутствует отдельный виртуальный диск `QR-Sklad-Test.vdi`. ISO подключён корректно. VM пока не запускалась. В сводке VirtualBox по-прежнему отображается тип ОС `Ubuntu 24.10 (Oracular Oriole) (64-bit)`; это настройка-подсказка VirtualBox, не версия ISO и не установленная ОС. До первого запуска желательно исправить тип ОС через Общие → Основные на Ubuntu 24.04 LTS (64-bit), если такой вариант доступен; если нет — Ubuntu (64-bit) допустимо. Не трогать диск существующей VM QR_Sklad_Server.


## Профиль гостевой ОС исправлен (2026-12-16)
Пользователь подтвердил, что в VirtualBox для QR-Sklad-Test выбрал профиль Ubuntu 24.04 LTS (64-bit) вместо ошибочно предлагавшейся Ubuntu 24.10. ISO Ubuntu Server 24.04.4 подключён, отдельный VDI QR-Sklad-Test.vdi подключён. VM ещё не запускалась; следующий шаг — сохранить настройки и запустить только QR-Sklad-Test для ручной установки Ubuntu Server. Не запускать/останавливать/изменять QR_Sklad_Server; production VM на скриншоте была запущена.


## Повторная проверка профиля VM по скриншоту (2026-12-16)
По скриншоту VirtualBox → Общие → Основные подтверждено: имя QR-Sklad-Test; тип Linux; дистрибутив Ubuntu; версия Ubuntu 24.04 LTS (Noble Numbat) (64-bit). На том же скриншоте вкладка CPU показывает 4 процессора и предел загрузки 100%; в сводке машины отображается RAM 6144 MB. Профиль согласован с ISO Ubuntu Server 24.04.4 amd64. Следующий шаг после сохранения настроек — первый запуск только QR-Sklad-Test и ручная установка Ubuntu Server. Не запускать и не менять production VM QR_Sklad_Server.


## Ubuntu installer network screen: NAT DHCP confirmed (2026-12-16)
Скриншот установщика Ubuntu Server на VM QR-Sklad-Test показывает интерфейс enp0s3 (Intel PRO/1000 MT Desktop), DHCPv4 address 10.0.2.15/24. Это ожидаемый адрес VirtualBox NAT; сетевой интерфейс поднят и получил DHCP-конфигурацию. На экране оставить DHCP/автоматическую конфигурацию без ручного IP и нажать Done. Это подтверждает сетевую связность VM на этапе установки, не доступность production и не публикацию сервиса в LAN. Дальше строго проверить экран Guided storage: выбрать только виртуальный диск QR-Sklad-Test.vdi около 50 GB; не выбирать/не форматировать host disks и диск QR_Sklad_Server.


## Тестовая VM на ПК пользователя — установка Ubuntu Server

- Пользователь создаёт отдельную VM `QR-Sklad-Test` в VirtualBox для изолированной тестовой среды; production VM не затрагивать.
- Для первого этапа выбран сетевой адаптер 1: NAT. Это позволяет гостевой ОС инициировать исходящие подключения (например, загрузку обновлений), не выставляя VM напрямую в домашнюю LAN. Не переключать на Bridged Adapter без отдельной необходимости и объяснения пользователю.
- Тип адаптера VirtualBox оставлен по умолчанию: Intel PRO/1000 MT Desktop (82540EM); MAC-адрес оставлен сгенерированным VirtualBox. Не требуется менять их вручную.
- VM настроена с 6144 MB RAM и 4 vCPU; Ubuntu 24.04 LTS (64-bit), EFI выключен, I/O APIC включён, UTC включён, PIIX3, Nested VT-x/AMD-V выключен. ISO Ubuntu Server 24.04.4 подключён к виртуальному оптическому приводу, виртуальный диск `QR-Sklad-Test.vdi` выбран как носитель.
- В установщике выбраны English (US) для языка и клавиатуры, стандартный профиль Ubuntu Server (не minimized), поиск сторонних драйверов выключен. Предложенное обновление установщика 24.04.5 пропущено (Continue without updating).
- На экране Network configuration интерфейс Ethernet получил DHCP-адрес `10.0.2.15/24`, ожидаемый для NAT; настройки сети оставлены без изменений.
- На текущем экране Proxy configuration указано оставить Proxy address пустым и выбрать Done. Следующий экран — Storage configuration; до подтверждения разметки обязательно проверить, что установка направлена только на виртуальный диск `QR-Sklad-Test.vdi`. Если есть сомнения, остановиться и запросить скриншот.
- Никаких действий с production VM/сервером, production БД, firewall или сетью не выполнять. Тестовая установка должна оставаться изолированной; не подключать production данные или секреты.


## Ход установки тестовой Ubuntu VM — зеркало архивов

- На экране Ubuntu archive mirror configuration установщик проверил адрес `http://ru.archive.ubuntu.com/ubuntu/`; экран сообщил `This mirror location passed tests.`
- Решение: оставить предложенный адрес зеркала без изменений и выбрать Done.
- Следующий критический этап — Guided storage configuration. До подтверждения разметки проверить по скриншоту, что целевой диск — только виртуальный `QR-Sklad-Test.vdi`; не допускать выбора физического диска Windows или production.


## Установка Ubuntu VM — экран Guided storage configuration

- На экране Guided storage configuration установщик показывает ровно один доступный диск: `VBOX_HARDDISK_VBee590767-3a1f5754`, размер 50.285 GB.
- Выбрано `Use an entire disk`; `Set up this disk as an LVM group` включено; LUKS encryption выключено.
- Ранее в настройках VirtualBox для VM `QR-Sklad-Test` был подключён виртуальный диск `QR-Sklad-Test.vdi` размером около 50 GB. Показанный единственный диск соответствует ожидаемому виртуальному диску; это не физический диск Windows.
- Действие: оставить разметку без изменений и выбрать Done. Если далее появится `Confirm destructive action`/подтверждение форматирования, остановиться и проверить следующий экран по скриншоту до согласия.


## Тестовая VM: проверка диска перед подтверждением установки (2026-12-16)
- Пользователь создал/запустил VM `QR-Sklad-Test` в VirtualBox с Ubuntu Server 24.04.
- В установщике на экране Storage configuration показан один диск `VBOX_HARDDISK` размером 50.285 GB; разметка создаётся на нём: `/boot` 2.000 GB и `/` 24.140 GB (ext4 на новом LVM logical volume), оставшееся пространство находится в новой группе LVM.
- По представленному экрану это виртуальный диск VM, не физический диск Windows и не production-диск. Настройки хранения оставлены без изменений.
- Следующий шаг: выбрать Done; если появится подтверждение записи/форматирования диска (Confirm destructive action), НЕ подтверждать до отдельной проверки скриншота. Не выбирать Reset.
- Установка ещё не подтверждена на экране destructive action; production не затрагивается.


## Тестовая VM: проверено подтверждение разметки диска (2026-12-16)
- На экране `Confirm destructive action` повторно проверен фоновой список устройств: `VBOX_HARDDISK_VBee590767-3a1f5754`, локальный виртуальный диск 50.285 GB; планируемые разделы `/boot` и `/` относятся к этому диску.
- Идентификатор и размер совпадают с предыдущим экраном Storage configuration. Это виртуальный диск `QR-Sklad-Test.vdi`, не физический диск Windows и не production-диск.
- Пользователю разрешено выбрать `Continue` и нажать Enter, чтобы начать установку и форматирование только этого виртуального диска. В диалоге изначально было выделено `No`.
- Данное разрешение относится только к подтверждённому виртуальному диску и текущей установке тестовой VM; никаких действий на production не разрешено.


## 2026-12-16 — отдельная тестовая VM: первая загрузка после установки Ubuntu

- Установка Ubuntu Server 24.04.4 в VirtualBox VM `QR-Sklad-Test` завершилась; после запроса `Please remove the installation medium, then press ENTER` пункт извлечения ISO в меню VirtualBox был серым/недоступным.
- Пользователь продолжил загрузку нажатием Enter и успешно вошёл в установленную систему. Это подтверждает, что VM загрузилась после установки.
- Следующий безопасный шаг: выполнить только диагностические команды `whoami`, `hostname`, `ip -brief address` и передать результаты для проверки имени пользователя/хоста и сетевого интерфейса.
- Не запрашивать и не принимать пароль пользователя. Не подключать тестовую VM к production данным/секретам и не выполнять действий на production.


## 2026-12-16 — подключение к изолированной QR-Sklad-Test VM из Windows CMD

- Пользователь успешно вошёл в Ubuntu Server в отдельной VirtualBox VM `QR-Sklad-Test`, но ему неудобно вводить/вставлять команды в консоль VirtualBox.
- Для удобного администрирования выбран SSH из Windows CMD через VirtualBox NAT port forwarding, не переключая адаптер на Bridged и не открывая VM в LAN.
- План настройки после штатного выключения VM: VirtualBox Settings → Network → Adapter 1 (NAT) → Advanced → Port Forwarding; правило TCP: Host IP `127.0.0.1`, Host Port `2222`, Guest IP пусто, Guest Port `22`. Затем запустить VM и подключиться из Windows CMD командой `ssh -p 2222 qradmin@127.0.0.1` (если при установке был задан другой username, использовать его).
- SSH server предположительно выбран при установке, но доступность службы ещё не подтверждена. Не запрашивать пароль в чате; пользователь вводит его локально. NAT сохраняет изоляцию VM от LAN/production.


- Пользователь подтвердил, что `QR-Sklad-Test` находится в статусе Powered Off в VirtualBox Manager. Следующий пользовательский шаг: открыть Settings → Network → Adapter 1 и подтвердить, что Enable Network Adapter включён и Attached to = NAT, затем настроить правило переадресации TCP Host IP 127.0.0.1 / Host Port 2222 / Guest IP пусто / Guest Port 22.

- Пользователь подтвердил в VirtualBox Settings → Network → Adapter 1: виртуальный сетевой адаптер включён, Attached to = NAT. Следующий шаг интерфейса: Advanced → Port Forwarding; не менять режим NAT.

- Пользователь открыл VirtualBox → Settings → Network → Adapter 1 → «Переброс портов» (русское название Port Forwarding); таблица правил пустая. Это ожидаемо: далее добавить одно правило TCP для локального SSH-доступа через NAT: имя `QR-Sklad-SSH`, протокол TCP, IP хоста `127.0.0.1`, порт хоста `2222`, IP гостя оставить пустым, порт гостя `22`. Сохранить правило, запустить VM и проверить SSH из Windows CMD командой `ssh -p 2222 qradmin@127.0.0.1`. Имя пользователя подтвердить при необходимости; пароль вводить только локально, не сообщать в чате.

- Пользователь успешно создал правило VirtualBox NAT port forwarding для SSH: TCP, Host IP `127.0.0.1`, Host Port `2222`, Guest IP пусто, Guest Port `22`, имя `QR-Sklad-SSH` (по предложенной инструкции). Следующий шаг: запустить `QR-Sklad-Test`, дождаться login prompt и затем проверить подключение из Windows CMD: `ssh -p 2222 qradmin@127.0.0.1`. Если username при установке отличался от qradmin, использовать фактическое имя. Пароль вводить только локально.

- Пользователь подтвердил, что после настройки NAT-переадресации TCP Host 127.0.0.1:2222 → Guest :22 виртуальная машина `QR-Sklad-Test` запущена и пользователь вошёл в Ubuntu через её консоль. Следующий шаг — подключение с Windows CMD командой `ssh -p 2222 qradmin@127.0.0.1`; принять host key только если ожидается первый вход в эту локальную тестовую VM, пароль вводить локально (символы не отображаются).

- Пользователь сообщил, что выполнил команду SSH из Windows CMD `ssh -p 2222 qradmin@127.0.0.1`. Сам факт успешного входа по SSH пока не подтверждён выводом/приглашением оболочки. Если приглашение `qradmin@qr-sklad-test:~$` отображается, выполнить диагностические команды `whoami`, `hostname`, `ip -brief address`; пароль/секреты не передавать.


## 2026-12-16 — подтверждён SSH-доступ к изолированной тестовой VM

- Пользователь успешно подключился из Windows CMD к `QR-Sklad-Test` по SSH через VirtualBox NAT port forwarding (локальный endpoint `127.0.0.1:2222` → guest TCP/22).
- Подтверждён shell prompt: `qradmin@qr-sklad-test:~$`.
- Диагностика `ip -brief address`: `lo UNKNOWN 127.0.0.1/8 ::1/128`; `enp0s3 UP 10.0.2.15/24`, также присутствуют IPv6 адреса. Это ожидаемый NAT guest address.
- SSH доступ с Windows подтверждён; NAT оставлен включённым, VM не переводилась в Bridged. Production не затрагивался.
- Дальнейшие команды выполнять через Windows CMD в SSH-сессии; не запрашивать пароль, токены, .env, DSN и другие секреты. Перед любыми изменениями сначала проверить назначение и согласовать их; сохранять принцип неизменности бизнес-логики QR-Склад.


## 2026-12-16 — первичная проверка ресурсов QR-Sklad-Test

- Пользователь выполнил read-only диагностику на тестовой VM. Подтверждено: Ubuntu 24.04.4 LTS (Noble); RAM 5.8 GiB total, около 5.4 GiB available; swap 4.0 GiB, не используется; root LV 24 GiB, занято 6.8 GiB, доступно 16 GiB (31%); SSH service active.
- Вывод CPU `nproc` в присланном копировании оказался склеен с последующей строкой (`systemctl is-active ssh4`), поэтому количество CPU не считать окончательно подтверждённым; повторить отдельно `nproc`.
- Первичный ресурсный профиль выглядит достаточным для дальнейшей проверки и сборки frontend, но пока не устанавливать пакеты и не клонировать репозиторий до следующего read-only шага проверки git/node/npm и доступности DNS/HTTPS.
- Тестовая VM остаётся отдельной NAT VM; никаких изменений production.


## 2026-12-16 — проверка инструментов на QR-Sklad-Test

- `git --version` успешно: git version 2.43.0.
- Node.js отсутствует (`node: command not found`); npm отсутствует (`npm: command not found`). Для frontend из `QR_Sklad/web/` потребуется Node.js не ниже 20.19 или 22.12; CI использует Node 22.14.0. Предпочтительная целевая версия для тестовой VM — Node.js 22.14.0.
- DNS разрешение работает: `getent hosts github.com` вернул адрес. Это подтверждает DNS, но не полноценную проверку HTTPS-доступа к GitHub.
- Результат `nproc` не зафиксирован из-за некорректной/частично вставленной последовательности команд; не делать вывод о количестве CPU до отдельного повторного запуска.
- Пока не устанавливать Node и не клонировать репозиторий до согласования/выполнения следующего шага. Изменения только на отдельной NAT VM; production не затрагивать.


## 2026-12-16 — CPU и HTTPS-доступ QR-Sklad-Test подтверждены

- Отдельный запуск `nproc` вернул `4`: тестовой VM доступны 4 vCPU.
- `curl -I https://github.com` вернул `HTTP/2 200`: HTTPS-доступ к GitHub из NAT VM подтверждён.
- В сочетании с ранее подтверждёнными 5.8 GiB RAM, 16 GiB свободного места на root, Git 2.43.0 и рабочим DNS ресурсы/сеть достаточны для подготовки frontend build.
- Node.js/npm отсутствуют. Целевая версия для воспроизводимости — Node.js 22.14.0 (CI использует 22.14.0; требование web package: >=20.19 или 22.12). Устанавливать Node только в домашний каталог пользователя тестовой VM через менеджер версий/официальный дистрибутив; не использовать production-сервер и не менять бизнес-логику.
- При копировании больших блоков в Windows CMD/SSH возможна потеря или склейка строк; далее выдавать короткие команды отдельными блоками и проверять результат каждого этапа.


## 2026-12-16 — nvm успешно установлен на QR-Sklad-Test

- Пользователь успешно установил nvm v0.40.3 в домашний каталог `/home/qradmin/.nvm` из официального install script репозитория `nvm-sh/nvm`.
- Установщик добавил загрузку nvm в `/home/qradmin/.bashrc`; для текущей SSH-сессии нужно выполнить source-команды, показанные установщиком, либо переподключиться по SSH.
- Следующий шаг: загрузить nvm в текущую оболочку командами `export NVM_DIR="$HOME/.nvm"` и `[ -s "$NVM_DIR/nvm.sh" ] && . "$NVM_DIR/nvm.sh"`, затем установить `nvm install 22.14.0`, переключиться `nvm use 22.14.0` и проверить `node --version`, `npm --version`.
- Всё выполняется только в домашнем каталоге пользователя на отдельной NAT VM; системные пакеты и production не затрагивать.


## 2026-12-16 — Обновление handoff для нового чата и Node.js на тестовой VM

### Обязательная инструкция для любого нового чата
- Перед тем как задавать пользователю вопросы или предлагать команды, прочитать этот universal prompt целиком и считать его основным handoff-документом проекта.
- Не просить пользователя повторно объяснять состояние проекта, конфигурацию Windows/VirtualBox/Ubuntu, сетевую схему, состояние production, ветки GitHub, ограничения безопасности и уже выполненные шаги: эти сведения ниже являются исходным контекстом.
- Продолжать с раздела «Текущая точка продолжения / следующий шаг» и сверять актуальные факты по репозиторию/инструментам только при необходимости. Не предполагать, что устаревший статус всё ещё верен, если требуется действие, зависящее от текущего состояния.
- После каждого существенного результата, решения или блокера обновлять этот файл в той же ветке GitHub; сначала fetch последней версии, затем append фактическую запись и update по свежему blob SHA. Сообщить пользователю commit SHA. Не просить пользователя обновлять prompt вручную.
- Давать инструкции на русском, короткими шагами, обычно по одной-две команды за раз. Пользователь выполняет команды на своей машине и присылает результат; ассистент не имеет удалённого доступа к его ПК.
- Сохранять все ограничения: QR-Склад функционально завершён; не менять бизнес-логику/архитектуру без отдельного согласования; не выполнять действия на production без явного разрешения; не просить пароли, токены, ключи, DSN, содержимое .env или реальные складские данные.
- Если лимит чата заканчивается, новый чат должен продолжить работу по этому документу без повторного сбора контекста.

### Текущая точка продолжения — тестовая VM / Node.js
- Изолированная Ubuntu 24.04.4 LTS VM `QR-Sklad-Test`, пользователь `qradmin`, hostname `qr-sklad-test`, SSH через Windows CMD: `ssh -p 2222 qradmin@127.0.0.1`; VirtualBox NAT и port-forward TCP 127.0.0.1:2222 → guest:22. Не менять на Bridged без отдельного разрешения.
- Установлен nvm v0.40.3 в `/home/qradmin/.nvm`; установщик добавил загрузку nvm в `/home/qradmin/.bashrc`.
- 2026-12-16 пользователь успешно выполнил:
  `export NVM_DIR="$HOME/.nvm"`
  `[ -s "$NVM_DIR/nvm.sh" ] && . "$NVM_DIR/nvm.sh"`
  `nvm install 22.14.0`
- Установка прошла успешно: Node.js v22.14.0 установлен и активирован; npm v10.9.2 установлен вместе с ним; контрольная сумма архива совпала; nvm создал alias `default -> 22.14.0`.
- Следующий минимальный шаг: проверить в текущем SSH-сеансе `node --version`, затем отдельно `npm --version`. Ожидаемые результаты: `v22.14.0` и `10.9.2`. Если команды доступны, перейти к безопасному способу получения private GitHub integration branch на тестовую VM. Не передавать и не просить пользователя вставлять токены/пароли в чат или командную строку; выбрать безопасную аутентификацию (например, SSH key с минимальными правами) и объяснить каждый шаг до выполнения.
- После проверки Node/npm снова обновить этот universal prompt и сообщить новый commit SHA.

### Подтверждённая конфигурация тестовой VM
- Windows 10 host; Oracle VirtualBox 7.2.22; VM `QR-Sklad-Test`; Ubuntu Server 24.04.4 LTS; 4 vCPU; 6144 MB RAM; динамический VDI около 50 GB; NAT; guest DHCP IP 10.0.2.15; SSH service active.
- Ресурсы на последней проверке: RAM около 5.8 GiB, swap 4 GiB; root LV 24 GiB, около 16 GiB свободно; Git 2.43.0; DNS и HTTPS к github.com работают.
- VM создана для изолированной сборки/проверки frontend. Не подключать к production БД, данным или credentials.

### Актуальный prompt commit до этой записи
- Предыдущий commit: `a321125a25fb877aaa42f1f13a6addd0a137ed5f`.


## 2026-12-16 — Node.js verification on isolated QR-Sklad test VM
- User ran `node --version` in SSH session on `qr-sklad-test`; output: `v22.14.0`.
- nvm v0.40.3 is installed under `/home/qradmin/.nvm`; Node.js v22.14.0 was installed successfully and selected as default; installer reported npm v10.9.2.
- The version check confirms Node.js is available in the current SSH shell. Next small step: run `npm --version` to verify npm independently.
- Continue with the existing isolated test-VM workflow; do not connect it to production or request/expose credentials or tokens.


## 2026-12-16 — npm verification on isolated QR-Sklad test VM
- User ran `npm --version` over SSH on `qr-sklad-test`; output: `10.9.2`.
- Node.js v22.14.0 and npm v10.9.2 are both verified available in the current shell; nvm v0.40.3 is installed and Node 22.14.0 is the default alias.
- Runtime prerequisite for the frontend workflow is satisfied. Next phase: establish a safe, minimal read-only access path from the isolated test VM to the private GitHub integration branch; do not request token/password/private key contents, do not put secrets in shell history, and do not alter production or merge branches.


## 2026-12-17 — Git and OpenSSH client verified on isolated QR-Sklad test VM
- User ran `git --version` over SSH on `qr-sklad-test`; output: `git version 2.43.0`.
- User ran `ssh -V`; output: `OpenSSH_9.6p1 Ubuntu-3ubuntu13.20, OpenSSL 3.0.13 30 Jan 2024`.
- Git and OpenSSH client are present. Node.js v22.14.0, npm v10.9.2, and nvm v0.40.3 were already verified.
- Next: choose and guide a least-privilege, read-only GitHub access method for cloning the private integration branch onto the isolated test VM. Prefer a dedicated read-only deploy key or another safe scoped method; never ask user to paste private keys, tokens, passwords, or secrets into chat. Avoid embedding secrets in shell command history. Do not alter production, merge PR #14, or change branch state.


## 2026-12-17 — GitHub SSH host trusted; client authentication not configured
- User ran `ssh -T git@github.com` from isolated VM. SSH displayed ED25519 host fingerprint `SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU`; user accepted it, and GitHub host entry was saved to `~/.ssh/known_hosts`.
- Server then replied `git@github.com: Permission denied (publickey).` This means SSH reached GitHub, but no accepted client public key is configured/available for this account/repository yet. It is not evidence that repository access is granted.
- Before relying on the saved host key, verify the fingerprint against GitHub's current official published SSH host-key fingerprints. If it does not match, remove only the github.com known_hosts entry and re-verify through the official channel.
- Next: configure a dedicated, least-privilege read-only deploy key for the private repository (or another scoped read-only method), then test authentication. Never ask the user to paste private key contents, tokens, passwords, or secrets into chat; do not place secrets in command history. Do not grant write access. Do not modify production, merge PR #14, or alter business logic.


## 2026-12-17 — Official verification of GitHub host fingerprint
- The ED25519 fingerprint accepted by the user for `github.com` (`SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU`) was checked against GitHub's official SSH host-key fingerprint documentation and matches exactly.
- The saved `github.com` host key is therefore consistent with GitHub's published ED25519 fingerprint. Keep normal strict host-key checking enabled; never disable it.
- The separate client-authentication result remains `Permission denied (publickey)`; next work is still to create and register a dedicated read-only deploy key or another narrowly scoped read-only credential for this private repository.


## 2026-12-17 — SSH directory inventory on isolated test VM
- User ran `ls -la ~/.ssh` on `qr-sklad-test`.
- Directory contains only an empty `authorized_keys` file (0 bytes, permissions 600) and `known_hosts` (142 bytes); no existing client private/public identity files such as `id_ed25519` or `id_rsa` were listed.
- No existing client key was found in the default `~/.ssh` directory. Do not overwrite or delete anything; proceed by generating a dedicated repository-specific keypair with a non-default filename and no passphrase only if user agrees and the key can be protected by VM access controls. Private key must remain on the VM and must never be pasted or uploaded into chat. Register only its public key as a read-only deploy key on the private GitHub repository.


## 2026-12-17 — SSH key generation paused at passphrase prompt
- User started generating a dedicated Ed25519 keypair at `~/.ssh/qr_sklad_github_readonly` with comment `qr-sklad-test-readonly`.
- First passphrase confirmation did not match; ssh-keygen displayed `Passphrases do not match. Try again.` and is currently waiting at a new `Enter passphrase (empty for no passphrase):` prompt.
- No evidence yet that the keypair was successfully created. Do not assume files exist until generation completes and verify with `ls -l` of the exact filenames (never display private-key contents).
- Safer next step: cancel the current incomplete interaction with Ctrl+C, rerun ssh-keygen, choose a strong unique passphrase and enter it identically twice. User must not disclose the passphrase. Later use ssh-agent in the interactive SSH session to unlock the key; do not save passphrase in scripts or shell history. Register only the public `.pub` key as a read-only deploy key.


## 2026-12-17 — Dedicated read-only GitHub SSH keypair generated on test VM
- User successfully generated an Ed25519 keypair on `qr-sklad-test`:
  - Private key: `/home/qradmin/.ssh/qr_sklad_github_readonly`
  - Public key: `/home/qradmin/.ssh/qr_sklad_github_readonly.pub`
  - Comment: `qr-sklad-test-readonly`
  - Fingerprint: `SHA256:kQjifx/e/WQwDbFqHGOvEQGHLtsz9eS+WKzy+rEr3jY`
- ssh-keygen reported both files saved successfully. The private key is protected by a passphrase; user must not disclose the passphrase or private key.
- Next: display only the public key using `cat ~/.ssh/qr_sklad_github_readonly.pub` and add it in the private repository's Settings → Deploy keys with **Allow write access unchecked**. Never upload or display the private key. After registration, configure SSH to use this non-default key and test read-only authentication; verify clone/fetch of the integration branch only.


## 2026-12-17 — Public deploy key obtained for GitHub registration
- User displayed the public key from `~/.ssh/qr_sklad_github_readonly.pub`; it is an Ed25519 public key with comment `qr-sklad-test-readonly` and matches the keypair fingerprint recorded above.
- Public key is intended only for registration as a repository deploy key. Do not store or reproduce the key line in this operational prompt; the private key and its passphrase remain exclusively on the VM and must never be shared.
- No GitHub deploy-key creation action is available in the connected GitHub tools. User must add it through the GitHub web UI for `k-sharov-reg-gpt/Project-Systems`: Settings → Deploy keys → Add deploy key; title `QR-Sklad test VM — read-only`; paste the public key; leave **Allow write access** unchecked.
- After the user confirms registration, configure an SSH host alias to select `~/.ssh/qr_sklad_github_readonly`, load it into ssh-agent for the session, and test `ssh -T` and read-only access to the integration branch. No write access, no production changes, no merge.


## 2026-12-17 — GitHub read-only deploy key registered
- User confirmed that the public key for the dedicated VM keypair `qr_sklad_github_readonly` has been added to repository `k-sharov-reg-gpt/Project-Systems` under Settings → Deploy keys.
- User was instructed to leave **Allow write access** unchecked; registration was confirmed by the user. Treat this as a read-only deploy key. The private key remains on the isolated VM at `/home/qradmin/.ssh/qr_sklad_github_readonly`, protected by a passphrase; never request or expose its contents/passphrase.
- Next: configure SSH to use the dedicated key (prefer host alias in `~/.ssh/config` with `IdentitiesOnly yes` and `IdentityFile ~/.ssh/qr_sklad_github_readonly`), start ssh-agent and add the key interactively so the passphrase is not placed in shell history, then test SSH authentication. Verify read-only Git access to the exact private integration branch `integration/qr-sklad-operational-mvp-2026-12-13` before cloning. Do not grant write access, merge PR #14, modify production, or change business logic.


## 2026-12-17 — Freeze rule reconfirmed; deploy-key registration confirmed
- User explicitly asked whether the universal prompt states that system logic is frozen. Verified the current prompt contains the approved rule: “Бизнес-логика QR-Склад считается функционально завершённой. Без отдельного согласования её архитектура, структура и бизнес-правила не меняются. Следующие работы направлены на стабилизацию, тестирование, безопасность, подготовку релиза и перенос на сервер”.
- This freeze is a controlling project constraint. Any older/historical note suggesting ER-model or business-rule changes must be treated as superseded unless the user explicitly reopens that scope. No changes to business logic, architecture, structure, rules, or migrations without a confirmed defect and separate explicit approval.
- User confirmed the dedicated public SSH deploy key is registered in repository Settings → Deploy keys. It must have **Allow write access disabled**; intended permission is read-only.
- Current next action: configure SSH host alias and ssh-agent on the isolated test VM, then verify authentication and read-only access to branch `integration/qr-sklad-operational-mvp-2026-12-13`. Keep all secrets local; never ask for private key/passphrase. No production changes, no PR merge, no business logic changes.


## 2026-12-17 — SSH client config created on isolated test VM
- User confirmed completion of editing `~/.ssh/config` with host alias:
  - `Host github-qr-sklad`
  - `HostName github.com`
  - `User git`
  - `IdentityFile ~/.ssh/qr_sklad_github_readonly`
  - `IdentitiesOnly yes`
  - `AddKeysToAgent yes`
- User has not yet reported verification of file permissions or a successful SSH authentication. Next: secure config permissions with `chmod 600 ~/.ssh/config`, start an agent in the current shell using `eval "$(ssh-agent -s)"`, then run `ssh-add ~/.ssh/qr_sklad_github_readonly` interactively (passphrase stays local). Test `ssh -T github-qr-sklad` only after the key is loaded. Do not reveal secrets, enable deploy-key write access, modify production, merge PR #14, or alter frozen business logic.


## 2026-12-17 — SSH agent/key loading step reported complete
- User confirmed completion of the three instructed commands on the test VM: `chmod 600 ~/.ssh/config`, start an `ssh-agent` in the current shell, and `ssh-add ~/.ssh/qr_sklad_github_readonly` with the passphrase entered locally.
- No command output was provided, so do not claim that the key was definitely accepted by the agent or that GitHub authentication succeeded. Next diagnostic step: run `ssh-add -l` to confirm the identity is loaded; then `ssh -T github-qr-sklad` to test GitHub authentication. Expected success response may say shell access is not provided; that is normal for GitHub SSH. Do not request passphrase/private key, do not grant write access, modify production, merge PR #14, or change frozen business logic.


## 2026-12-17 — SSH-агент принял выделенный GitHub deploy key
- На изолированной Ubuntu VM `QR-Sklad-Test` команда `ssh-add -l` подтвердила, что ключ добавлен в текущий SSH-агент.
- Отображённый отпечаток: `SHA256:kQjifx/e/WQwDbFqHGOvEQGHLtsz9eS+WKzy+rEr3jY`, тип `ED25519`, комментарий `qr-sklad-test-readonly`.
- Приватный ключ и passphrase не запрашивались и не публиковались.
- Следующий безопасный шаг: проверить GitHub SSH-аутентификацию через настроенный alias командой `ssh -T github-qr-sklad`; затем отдельно проверить доступ только на чтение к нужной ветке через `git ls-remote`. Клонирование выполнять только после успешной проверки доступа.


## 2026-12-17 — GitHub SSH-аутентификация успешна
- На изолированной Ubuntu VM команда `ssh -T github-qr-sklad` завершилась успешным приветствием GitHub: `Hi k-sharov-reg-gpt/Project-Systems! You've successfully authenticated, but GitHub does not provide shell access.`
- Это подтверждает SSH-аутентификацию выделенным deploy key для репозитория `k-sharov-reg-gpt/Project-Systems`; сообщение об отсутствии shell access является штатным для GitHub.
- Права ключа настроены как read-only (Allow write access выключен при добавлении deploy key). Фактическое чтение нужной ветки ещё не проверено.
- Следующий шаг: выполнить `git ls-remote git@github-qr-sklad:k-sharov-reg-gpt/Project-Systems.git refs/heads/integration/qr-sklad-operational-mvp-2026-12-13`. Команда только читает refs и не изменяет репозиторий. Не клонировать, пока не получен ожидаемый ref.


## 2026-12-17 — Read-only доступ к integration-ветке подтверждён
- На изолированной Ubuntu VM команда `git ls-remote git@github-qr-sklad:k-sharov-reg-gpt/Project-Systems.git refs/heads/integration/qr-sklad-operational-mvp-2026-12-13` успешно вернула:
  - commit: `8533850e97c33284bdeec12e6c045e24e896331b`
  - ref: `refs/heads/integration/qr-sklad-operational-mvp-2026-12-13`
- Это подтверждает доступ deploy key к чтению нужной ветки. Команда не меняла удалённый репозиторий.
- SSH alias `github-qr-sklad`, SSH-агент и GitHub-аутентификация работают.
- Следующий шаг: перед клонированием проверить отсутствие целевой папки командой `ls -ld ~/Project-Systems`. Если папка уже существует, не перезаписывать и сначала осмотреть её. Если папки нет, можно клонировать только указанную integration-ветку в домашний каталог тестовой VM.


## 2026-12-17 — Каталог для checkout отсутствует
- На тестовой VM выполнена проверка `ls -ld ~/Project-Systems`.
- Получен ожидаемый результат: `/home/qradmin/Project-Systems` не существует.
- Конфликта с существующим checkout в домашнем каталоге нет; никаких файлов не перезаписывали.
- Так как SSH-аутентификация и read-only доступ к целевой ветке уже подтверждены, следующий шаг — клонировать только ветку `integration/qr-sklad-operational-mvp-2026-12-13` в `~/Project-Systems` через SSH alias `github-qr-sklad`.
- После clone проверить `git status --short --branch` и `git rev-parse HEAD`. Не запускать пока `npm install`, сборку, миграции или приложение; сначала осмотреть package scripts и зависимости.


## 2026-12-17 — Репозиторий клонирован на изолированную тестовую VM
- На VM `QR-Sklad-Test` выполнен успешный clone приватного репозитория по read-only SSH deploy key:
  `git clone --single-branch --branch integration/qr-sklad-operational-mvp-2026-12-13 git@github-qr-sklad:k-sharov-reg-gpt/Project-Systems.git ~/Project-Systems`.
- Git сообщил `Receiving objects: 100%`, `Resolving deltas: 100%`; получено 2918 объектов, размер pack около 116.12 MiB.
- Целевой каталог: `/home/qradmin/Project-Systems`.
- Клонировалась только ветка `integration/qr-sklad-operational-mvp-2026-12-13`; remote не изменялся.
- Следующий шаг: проверить локальную ветку, чистоту рабочего дерева и точный HEAD командами `git -C ~/Project-Systems status --short --branch` и `git -C ~/Project-Systems rev-parse HEAD`. Пока не выполнять установку npm-зависимостей, сборку или запуск приложения; сначала осмотреть package scripts и структуру.


## 2026-12-17 — Локальный checkout проверен после clone
- `git -C ~/Project-Systems status --short --branch` показал чистое рабочее дерево и активную ветку `integration/qr-sklad-operational-mvp-2026-12-13`, отслеживающую соответствующую origin-ветку.
- `git -C ~/Project-Systems rev-parse HEAD` вернул локальный HEAD `7056b6c49fbf38c4a43515bf4373dcdaa3ea872f`.
- Это точный commit-снимок, который был получен при clone. После клонирования universal prompt продолжил обновляться commit'ами в той же integration-ветке, поэтому удалённая ветка могла продвинуться дальше локального снимка. Это не означает локальных изменений: рабочее дерево чистое.
- Следующий шаг: безопасно обновить только remote-tracking информацию через `git -C ~/Project-Systems fetch origin`, затем проверить `git -C ~/Project-Systems status --short --branch`. Fetch читает удалённую ветку и не изменяет рабочие файлы или удалённый репозиторий. Перед переключением/обновлением файлов сначала определить, какие новые коммиты появились.
- Установка npm-зависимостей и запуск приложения пока не выполнялись.


## 2026-12-17 — Fetch remote-tracking ветки выполнен успешно
- На тестовой VM выполнен `git -C ~/Project-Systems fetch origin`.
- Получены 8 новых Git-объектов; remote-tracking ref обновился с `7056b6c` до `14b4421`:
  `origin/integration/qr-sklad-operational-mvp-2026-12-13`.
- Fetch не менял рабочее дерево и не выполнял merge/rebase/reset.
- Локальная ветка пока остаётся на исходном commit `7056b6c49fbf38c4a43515bf4373dcdaa3ea872f`; remote-tracking ветка теперь указывает на `14b4421`.
- Следующий шаг: сравнить локальную и удалённую ветки командами `git -C ~/Project-Systems status --short --branch` и `git -C ~/Project-Systems rev-list --left-right --count HEAD...origin/integration/qr-sklad-operational-mvp-2026-12-13`. Ожидается определить число локальных и удалённых коммитов до fast-forward. Не выполнять pull/merge/reset до проверки.


# Подробная передача контекста — 2026-12-17 (тестовая VM, Git checkout)

## Цель текущего этапа
Подготовить отдельную изолированную Ubuntu VM на ПК пользователя для безопасной проверки frontend/build-процесса QR-Склад и дальнейшей подготовки staging. Это отдельная тестовая среда; она не является production и не должна подключаться к production-БД или менять production-систему. Текущий этап — получить и аккуратно проверить integration checkout, затем изучить структуру и scripts до установки зависимостей или запуска.

## Границы безопасности и неизменяемые решения
- Бизнес-логика QR-Склад функционально завершена и заморожена. Не менять архитектуру, структуру, бизнес-правила, ER-модель и миграции без отдельного явного согласования.
- Все действия сейчас выполняются только в отдельной VM `QR-Sklad-Test`. Не выполнять никаких команд на production-сервере.
- Никаких production изменений, cutover, merge PR, публикации релиза, миграций, изменения БД, systemd, firewall, SSH, DNS или сетевой маршрутизации без отдельного явного разрешения.
- PR #14 остаётся OPEN, DRAFT, NOT MERGED. Не сливать.
- GitHub Deploy Key добавлен в репозиторий как read-only; Allow write access выключен. Не расширять права ключа.
- Не запрашивать и не выводить пароли, passphrase, приватные ключи, токены, DSN, содержимое `.env`, реальные складские данные. Не просить пользователя копировать секреты в чат.
- Не отключать SSH host-key checking и не использовать небезопасные обходы проверки TLS/SSH.
- Пользователь работает в Windows 10 + VirtualBox и самостоятельно вводит команды в SSH-сессии. Ассистент не имеет доступа к ПК и VM напрямую.
- Общаться по-русски. Давать одну-две короткие команды за раз; дождаться результата перед следующим шагом. Не выдавать длинные многострочные блоки, так как вставка команд в терминал у пользователя иногда склеивает строки.
- После каждого существенного результата, решения или блокера обязательно обновлять этот universal prompt в GitHub: сначала fetch актуального файла и blob SHA, затем update_file с этим SHA; в ответе сообщать commit SHA. Не просить пользователя обновлять prompt самостоятельно.

## Хост и VirtualBox
- Хост: Windows 10; CPU Intel Core i5-12400F (6C/12T), RAM 15.8 GB; свободно ранее измерено C: ~198.3 GB, D: ~715.8 GB.
- VirtualBox 7.2.22 r175245 (Qt 6.8.0); аппаратная виртуализация включена.
- VM: `QR-Sklad-Test`, Ubuntu Server 24.04.4 LTS, динамический VDI около 50.285 GB, 4 vCPU, 6144 MB RAM, EFI выключен, PIIX3, I/O APIC включён, UTC включён, PAE/NX выключен, nested VT-x выключен.
- Сеть: Adapter 1 NAT, Intel PRO/1000 MT Desktop, кабель подключён; прочие адаптеры выключены. Гость получил `10.0.2.15/24` на `enp0s3`.
- SSH port forwarding VirtualBox: TCP host `127.0.0.1:2222` → guest port 22, правило `QR-Sklad-SSH`. Пользователь подключается с Windows через `ssh -p 2222 qradmin@127.0.0.1`.
- VM изолирована за NAT; не считать доступной из LAN/production. Не менять сетевую конфигурацию без необходимости и согласования.
- Ubuntu user: `qradmin`; hostname: `qr-sklad-test`. Пароль пользователем введён локально и не известен ассистенту.
- SSH service активен. Время предыдущей проверки: `systemctl is-active ssh` → `active`.
- Ресурсы гостя на предыдущей проверке: около 5.8 GiB RAM, swap 4 GiB, root LV 24 GiB с ~16 GiB свободно; `nproc` → 4. DNS и HTTPS GitHub работали.

## Инструменты в тестовой VM
- Git 2.43.0.
- OpenSSH client `OpenSSH_9.6p1 Ubuntu-3ubuntu13.20`, OpenSSL 3.0.13.
- nvm v0.40.3 в `/home/qradmin/.nvm`.
- Node.js v22.14.0 (nvm default alias 22.14.0), npm 10.9.2.
- До отдельной проверки не предполагать наличие дополнительных инструментов или зависимостей.

## GitHub SSH deploy key — создан и проверен
- Репозиторий: приватный `k-sharov-reg-gpt/Project-Systems`.
- Ветка: `integration/qr-sklad-operational-mvp-2026-12-13`.
- Deploy key title в GitHub: `QR-Sklad test VM — read-only`; write access выключен.
- На VM создана отдельная Ed25519 пара:
  - private key: `~/.ssh/qr_sklad_github_readonly` (не читать/не показывать/не отправлять);
  - public key: `~/.ssh/qr_sklad_github_readonly.pub`;
  - comment: `qr-sklad-test-readonly`;
  - fingerprint: `SHA256:kQjifx/e/WQwDbFqHGOvEQGHLtsz9eS+WKzy+rEr3jY`.
- GitHub host fingerprint ранее проверен по официальной документации: `SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU`; host key сохранён в `known_hosts`.
- SSH config пользователя:
  ```sshconfig
  Host github-qr-sklad
      HostName github.com
      User git
      IdentityFile ~/.ssh/qr_sklad_github_readonly
      IdentitiesOnly yes
      AddKeysToAgent yes
  ```
- Права config настроены через `chmod 600 ~/.ssh/config`; ssh-agent запущен, ключ добавлен через ssh-add. Вывод `ssh-add -l` подтвердил ED25519 fingerprint выше. Passphrase нигде не публиковалась.
- `ssh -T github-qr-sklad` успешно ответил: `Hi k-sharov-reg-gpt/Project-Systems! You've successfully authenticated, but GitHub does not provide shell access.`
- `git ls-remote` успешно прочитал нужную integration ref. Таким образом SSH authentication и read-only repo access подтверждены.

## Локальный checkout и текущее состояние
- Целевая папка `/home/qradmin/Project-Systems` до клонирования отсутствовала.
- Выполнено:
  ```bash
  git clone --single-branch --branch integration/qr-sklad-operational-mvp-2026-12-13 git@github-qr-sklad:k-sharov-reg-gpt/Project-Systems.git ~/Project-Systems
  ```
- Clone завершился успешно: 2918 объектов, pack около 116.12 MiB, receiving 100%, deltas resolved.
- Первоначальный локальный HEAD после clone: `7056b6c49fbf38c4a43515bf4373dcdaa3ea872f`.
- `git status --short --branch` показал чистое рабочее дерево и активную integration-ветку, tracking origin.
- После этого выполнен `git fetch origin`; fetch получил 8 объектов и обновил remote-tracking ref с `7056b6c` до `14b4421`.
- Fetch не выполнял merge/rebase/reset и не менял рабочие файлы.
- ВАЖНО: на момент передачи контекста локальная ветка, вероятно, остаётся на HEAD `7056b6c49fbf38c4a43515bf4373dcdaa3ea872f`, а `origin/integration/qr-sklad-operational-mvp-2026-12-13` указывает на `14b4421`. Пользователь ещё НЕ прислал вывод сравнения после fetch. Не считать локальный checkout обновлённым.
- Следующая проверка, уже запрошенная у пользователя:
  1. `git -C ~/Project-Systems status --short --branch`
  2. `git -C ~/Project-Systems rev-list --left-right --count HEAD...origin/integration/qr-sklad-operational-mvp-2026-12-13`
- Интерпретация rev-list: первое число — коммиты только в локальном HEAD; второе — коммиты только в origin. Если результат `0 N`, локальная ветка просто отстаёт на N коммитов и fast-forward может быть безопасен после дополнительной проверки диапазона/чистоты. Если первое число не ноль или ветки разошлись, остановиться и исследовать, не делать reset/rebase/merge вслепую.
- Перед fast-forward убедиться, что рабочее дерево чистое, локальных уникальных коммитов нет, и целевой remote ref именно нужная integration-ветка. Только после этого предложить пользователю безопасное обновление fast-forward; не использовать `reset --hard`.
- После обновления checkout проверить `git status --short --branch` и `git rev-parse HEAD`.

## Что пока НЕ выполнялось на тестовой VM
- Не выполнялись `npm install`, `npm ci`, `npm run build`, typecheck, тесты или запуск frontend/backend.
- Не выполнялись миграции, подключение к БД, копирование production данных, создание staging БД или изменение сервисов.
- Не выполнять npm install до изучения package.json/lockfile, scripts, Node engine и наличия/отсутствия lockfile. Предпочитать `npm ci`, если lockfile и scripts подтверждены, но сначала проверить содержимое package manifest и размер/ресурсы VM.
- Не запускать неизвестные lifecycle scripts и не вводить секреты. Не подключать приложение к production.
- После синхронизации ветки сначала осмотреть только нужные файлы, например `QR_Sklad/web/package.json`, lockfile, README и конфигурацию Vite, без чтения `.env` и секретных файлов. Показать пользователю краткое резюме scripts/dependencies, затем согласовать установку и сборку.

## Известный контекст проекта QR-Склад
- Production checkout на отдельном сервере: `/home/qradmin/Project-Systems`, ветка main, ранее зафиксированный HEAD `57c8e11997929777cca2bb0566630a6f5bf950fe`, рабочее дерево было чистым при проверке. Не работать с этим checkout в рамках текущей задачи.
- Frontend находится в integration-ветке, не в production main: `QR_Sklad/web/`, React + TypeScript + Vite PWA; README указывает версию 0.9.0.
- Требование Node: >=20.19 или 22.12; на тестовой VM установлен Node 22.14.0.
- Ранее задокументированные ограничения frontend:
  - сканирование использует BarcodeDetector и требует secure context (HTTPS/localhost);
  - сканирует только уже загруженные строки склада, не является универсальным QR resolver;
  - Bearer token хранится только в памяти вкладки; после refresh требуется повторный login;
  - service worker не кеширует `/v1`.
- Не изменять эти продуктовые решения или бизнес-логику без отдельного согласования.

## Production и релизные ограничения — справка, не текущая цель
- Production VM: Ubuntu 24.04.5 LTS; 2 CPU; RAM около 3.8 GiB; swap 3.8 GiB; root disk 48 GiB.
- PostgreSQL 16.16, cluster `16/main` online, data dir `/var/lib/postgresql/16/main`, listener `127.0.0.1:5432`.
- `qr-sklad-api.service` ранее был active; Uvicorn на `127.0.0.1:8000`; service user `qradmin`; working directory `/home/qradmin/Project-Systems/Sklad_Proekt/backend`.
- Ранее не обнаружены Docker/Podman, Nginx, listeners 80/443; UFW inactive. Другие firewall/router ACL не проверены.
- LAN IP production сервера ранее: `192.168.0.104/24`. HTTP/HTTPS доступ пользователем не подтверждён.
- Надёжность backup/restore production не подтверждена. Наличие `pg_dump`/`pg_basebackup` известно, но валидированный restore не проводился; содержимое `/var/backups` не проверялось.
- Private GitHub Actions runner на Free не выделяется; повторно не пытаться. Публичный CI mirror `k-sharov-reg-gpt/qr-sklad-ci` содержит только allowlisted subset. Run #49871306475 на SHA `d847a00a9372d406ff60a2370e99aac501b9cdae` прошёл 4 job: 439 backend tests, web build/typecheck, syntax, disposable Postgres migration+restore. Это не доказывает работоспособность staging service, TLS или API smoke.
- PR #14 OPEN/DRAFT/NOT MERGED. Release bundle candidate tier `staging_candidate`, `production_approval=false`, архив 83 файла, не опубликован.
- Deployment guide предполагает staging-first, отдельный DB endpoint, защищённые secrets; миграции 0001–0035 через guarded runner и runtime roles. Production migration не выполнялась.
- Никакие production команды/изменения не являются частью текущего этапа.

## Алгоритм продолжения в новом чате
1. Прочитать этот handoff целиком и не спрашивать пользователя повторно о подтверждённых фактах.
2. Продолжить с ожидаемых двух результатов сравнения HEAD и origin после fetch.
3. При каждом существенном результате обновлять этот же universal prompt в GitHub, используя свежий blob SHA; сообщать commit SHA.
4. После безопасной синхронизации локальной ветки — изучить package.json/lockfile/scripts и README frontend. Не устанавливать зависимости до обзора.
5. Попросить отдельное согласование перед npm ci/сборкой, если это предполагает запуск lifecycle scripts или иное изменение среды.
6. Оставаться в рамках стабилизации, тестирования, безопасности и подготовки staging/release; не менять замороженную бизнес-логику.


## 2026-12-17 — Сравнение локальной и remote-tracking веток
- Пользователь выполнил:
  - `git -C ~/Project-Systems status --short --branch` → ветка integration показывает `[behind 2]`;
  - `git -C ~/Project-Systems rev-list --left-right --count HEAD...origin/integration/qr-sklad-operational-mvp-2026-12-13` → `0 2`.
- Интерпретация: локальная ветка не содержит уникальных коммитов (левое число 0), remote-tracking ветка содержит на 2 коммита больше (правое число 2). Рабочее дерево ранее было чистым; текущий status не показывает локальных изменений.
- Это безопасный сценарий для fast-forward, но перед обновлением нужно учесть, что remote-tracking ref мог устареть после последующих обновлений universal prompt в GitHub. Поэтому следующий шаг — выполнить `git -C ~/Project-Systems fetch origin`, затем повторить status и rev-list count. Если после fetch остаётся `0 N` и рабочее дерево чистое, можно выполнить обычный fast-forward pull (без rebase/reset) либо `git merge --ff-only origin/integration/qr-sklad-operational-mvp-2026-12-13`. Не использовать `reset --hard`.
- Ветка локально отстаёт и не имеет уникальных коммитов; установка зависимостей и запуск приложения всё ещё не выполнялись.


# Расширенное состояние и операционный handoff — 2026-12-17, после повторного fetch

## Последнее действие пользователя
Пользователь повторно выполнил:
```bash
git -C ~/Project-Systems fetch origin
```
Git сообщил:
- получено 12 новых объектов (15 перечислено на remote);
- remote-tracking ветка обновлена с `14b4421` до `cc81f0e`;
- обновлён ref `origin/integration/qr-sklad-operational-mvp-2026-12-13`;
- fetch завершился без ошибок.
Это только обновление remote-tracking refs и объектов Git. Оно не выполняет merge, rebase, reset и не обновляет файлы рабочей копии.

## Текущее состояние веток после последнего fetch
- Последний подтверждённый локальный HEAD до этого fetch: `7056b6c49fbf38c4a43515bf4373dcdaa3ea872f`.
- Последний подтверждённый remote-tracking HEAD до fetch: `14b4421`.
- Последний remote-tracking HEAD после fetch: `cc81f0e`.
- Ранее пользователь получил `status` со значением `[behind 2]` и `rev-list --left-right --count` → `0 2`, то есть локальная ветка не имела уникальных коммитов и отставала на два коммита от тогдашнего origin.
- После последнего fetch remote-tracking ветка продвинулась ещё раз; поэтому старый подсчёт `0 2` больше не является актуальным. Не предполагать точное число коммитов отставания до повторной проверки.
- Следующие команды уже можно дать пользователю, по одной за раз:
  1. `git -C ~/Project-Systems status --short --branch`
  2. `git -C ~/Project-Systems rev-list --left-right --count HEAD...origin/integration/qr-sklad-operational-mvp-2026-12-13`
- Ожидаемая интерпретация: при чистом рабочем дереве и результате `0 N) (N > 0) локальная ветка строго позади; допустим fast-forward-only. Если первое число >0, ветки разошлись или есть локальные уникальные commits — остановиться, изучить историю, ничего не сбрасывать.
- Если чистое дерево и `0 N), обновлять локальную ветку только fast-forward способом:
  `git -C ~/Project-Systems merge --ff-only origin/integration/qr-sklad-operational-mvp-2026-12-13`
  Это предпочтительнее обычного pull, потому что явно запрещает merge commit и не может автоматически создать merge при расхождении. Не использовать `git reset --hard`, `git clean`, rebase или force push.
- После fast-forward проверить:
  `git -C ~/Project-Systems status --short --branch`
  `git -C ~/Project-Systems rev-parse HEAD`
  HEAD должен совпадать с remote-tracking commit, рабочее дерево должно быть чистым.
- После обновления обязательно внести в universal prompt точный новый HEAD, статус дерева и дату/результат. Поскольку prompt сам обновляется в той же ветке, удалённый ref может продвинуться после каждого update_file. При необходимости повторять fetch и сравнение до синхронизации, не пытаться бесконечно догонять prompt автоматически: фиксировать конкретный проверенный snapshot и продолжать работу.

## Состояние процесса разработки на тестовой VM
- Пользовательская цель текущего этапа: получить актуальную копию integration branch в изолированной VM, затем изучить frontend-пакет и подготовить безопасную локальную сборку/тестирование.
- Текущий checkout не является staging, не подключён к production и не должен получать production credentials/data.
- Установка зависимостей не выполнялась; `node_modules` не подтверждён и не должен считаться существующим.
- Сборка, typecheck, тесты и запуск dev server ещё не выполнялись на этой VM.
- Не запускать команды установки или package scripts до чтения `package.json`, lockfile, README и понимания lifecycle scripts. Не открывать/показывать `.env`, ключи, токены или реальные данные.
- После актуализации checkout первый обзор выполнять read-only командами: `find QR_Sklad/web -maxdepth 2 -type f` с исключением секретных файлов и `sed -n` только для package manifest/README/Vite config/lockfile metadata. Если есть сомнение, сначала перечислить имена файлов без чтения содержимого.
- Для JSON manifest можно показать scripts, engines, dependencies/devDependencies; не выводить неизвестные конфиги, если есть риск секретов.
- До `npm ci` сообщить пользователю, что команда скачивает пакеты и запускает lifecycle scripts зависимостей; получить явное согласие. Предпочитать `npm ci` при наличии подходящего lockfile. Не выполнять `npm install`, если это перепишет lockfile.
- После согласования выполнить установку в каталоге frontend, не от root, затем build/typecheck/test отдельными командами. Записывать полный результат и exit code; не скрывать ошибки. Не добавлять фиксы автоматически, если они затрагивают функциональность/бизнес-логику.
- Если build создаёт `dist`, это локальный артефакт тестовой VM; не публиковать и не переносить в production без отдельного согласования.
- Проверить доступное место на диске перед скачиванием крупных зависимостей, если объём lockfile/dependencies выглядит существенным.

## Инструкция для ассистента при продолжении
- Начать ответ с признания последнего fetch и его эффекта: origin теперь на `cc81f0e`, но локальный HEAD ещё не обновлён.
- Не повторять пользователю уже подтверждённые настройки SSH, VM, Node/npm и ключа, если они не нужны для следующего решения.
- Попросить выполнить status, затем rev-list count; не давать обе команды в одном большом скрипте.
- Не выдавать сообщение, будто clone уже актуален: последний подтверждённый локальный HEAD — `7056b6c...`.
- При любом существенном результате/решении/блокере обновлять этот universal prompt через GitHub API: fetch свежего файла на нужной ветке, использовать возвращённый свежий blob SHA в update_file, append фактическую запись и сообщить новый commit SHA.
- Сохранять заморозку бизнес-логики и запреты на production изменения; не интерпретировать просьбу «подробнее» как разрешение менять проект.


## 2026-12-17 — Status после последнего fetch: локальная ветка позади на 5 коммитов
- После fetch, который обновил `origin/integration/qr-sklad-operational-mvp-2026-12-13` до `cc81f0e`, пользователь выполнил:
  `git -C ~/Project-Systems status --short --branch`.
- Результат: `## integration/qr-sklad-operational-mvp-2026-12-13...origin/integration/qr-sklad-operational-mvp-2026-12-13 [behind 5]`.
- Нет строк с изменёнными/неотслеживаемыми файлами; рабочее дерево выглядит чистым. Локальная ветка отстаёт от текущего origin на 5 коммитов.
- Точный текущий локальный HEAD ранее подтверждён как `7056b6c49fbf38c4a43515bf4373dcdaa3ea872f`; remote-tracking ref после fetch был `cc81f0e`.
- Следующий шаг: запросить у пользователя точный подсчёт уникальных коммитов:
  `git -C ~/Project-Systems rev-list --left-right --count HEAD...origin/integration/qr-sklad-operational-mvp-2026-12-13`.
- Если результат `0 5`, подтвердится строгое отставание без локальных уникальных коммитов. При чистом дереве можно будет применить только fast-forward:
  `git -C ~/Project-Systems merge --ff-only origin/integration/qr-sklad-operational-mvp-2026-12-13`.
- Не применять `reset --hard`, `clean`, rebase, force push или обычное слияние. После fast-forward проверить чистоту и точный HEAD.


## 2026-12-17 — Точный подсчёт расхождения подтверждён
- Пользователь выполнил `git -C ~/Project-Systems rev-list --left-right --count HEAD...origin/integration/qr-sklad-operational-mvp-2026-12-13`.
- Результат: `0 5`. Локальная ветка не содержит уникальных коммитов; remote-tracking ветка содержит на пять коммитов больше относительно состояния на момент последнего fetch.
- Вместе с предыдущим status `[behind 5]` и отсутствием признаков локальных изменений это подтверждает fast-forward-only сценарий.
- Важно: universal prompt продолжает обновляться в этой же удалённой ветке; последний prompt update после fetch добавил ещё один commit поверх remote-tracking snapshot. Поэтому перед локальным fast-forward сначала выполнить свежий `git -C ~/Project-Systems fetch origin`, затем снова проверить status и rev-list count. Если результат `0 N` и дерево чистое, применить `git -C ~/Project-Systems merge --ff-only origin/integration/qr-sklad-operational-mvp-2026-12-13`. Это не создаёт merge commit и не перезаписывает локальные уникальные изменения; если fast-forward невозможен, остановиться и сообщить ошибку.


# Детализированный handoff / журнал состояния — 2026-12-17, после fetch 21ce3eb

## A. Самая последняя подтверждённая точка
Пользователь на тестовой VM `qr-sklad-test` выполнил:
```bash
git -C ~/Project-Systems fetch origin
```
Результат Git:
```text
From github-qr-sklad:k-sharov-reg-gpt/Project-Systems
   cc81f0e..21ce3eb  integration/qr-sklad-operational-mvp-2026-12-13 -> origin/integration/qr-sklad-operational-mvp-2026-12-13
```
- Fetch завершился успешно.
- Remote-tracking ref обновился с `cc81f0e` до `21ce3eb`.
- Получено 12 новых объектов (15 перечислено), распаковка успешна.
- Fetch не перемещает локальную ветку, не обновляет рабочие файлы, не выполняет merge/rebase/reset и не меняет GitHub.
- Последний подтверждённый локальный HEAD всё ещё `7056b6c49fbf38c4a43515bf4373dcdaa3ea872f`, пока пользователь не подтвердил иное.
- Последний подсчёт до этого fetch был `0 5` (0 локальных уникальных, 5 удалённых уникальных относительно предыдущего remote-tracking ref `cc81f0e`). Этот подсчёт устарел после продвижения origin до `21ce3eb`.
- Universal prompt сам обновлялся в той же integration-ветке, поэтому движение origin вперёд во время работы ожидаемо. Не считать это ошибкой и не пытаться бесконечно синхронизировать каждую запись журнала перед каждым действием.

## B. Немедленный следующий шаг — повторная проверка перед fast-forward
Запросить у пользователя одну команду:
```bash
git -C ~/Project-Systems status --short --branch
```
Убедиться, что рабочее дерево чистое и ветка показывает только `[behind N]`, без modified/untracked файлов и без ahead/diverged.
Затем запросить:
```bash
git -C ~/Project-Systems rev-list --left-right --count HEAD...origin/integration/qr-sklad-operational-mvp-2026-12-13
```
Интерпретация:
- `0 N`, N >= 0: нет локальных уникальных коммитов; локальная ветка может быть fast-forward до текущего origin.
- `N 0`, N > 0: локальная ветка впереди, не переключать и не откатывать; исследовать причину.
- оба числа больше 0: ветки разошлись; остановиться, не пытаться исправлять автоматически.
- Любые локальные изменения или untracked файлы: не делать merge, не stash/clean автоматически; сначала выяснить происхождение.
Если дерево чистое и результат `0 N`, можно выполнить только:
```bash
git -C ~/Project-Systems merge --ff-only origin/integration/qr-sklad-operational-mvp-2026-12-13
```
- `--ff-only` допускает только fast-forward и завершится ошибкой, если fast-forward невозможен.
- Не использовать `git pull` без явной стратегии, `git reset --hard`, `git clean -fd`, rebase, cherry-pick, force push или обычный merge.
- После команды запросить:
  ```bash
  git -C ~/Project-Systems status --short --branch
  git -C ~/Project-Systems rev-parse HEAD
  ```
- Проверить, что ветка чистая и HEAD совпадает с origin snapshot, который был использован при merge. Если origin продвинулся после этого, зафиксировать snapshot и не выполнять лишние циклы бесконечной догонки.

## C. Подробный порядок работы после синхронизации
Цель: только локальная проверка frontend на изолированной тестовой VM. Никаких production/staging cutover.
1. Зафиксировать точный HEAD и чистоту checkout.
2. Осмотреть дерево проекта и найти frontend-пакет `QR_Sklad/web/`.
3. Сначала перечислить файлы, не читать секреты:
   `find QR_Sklad/web -maxdepth 2 -type f -not -name '.env*' -not -path '*/node_modules/*' | sort`.
4. Просмотреть безопасные файлы: `QR_Sklad/web/package.json`, README frontend/root README, Vite config, TypeScript config, lockfile metadata. Никогда не показывать содержимое `.env`, private keys, tokens, credentials, DSN, database dumps или реальные складские данные.
5. Уточнить lockfile: `package-lock.json`, `npm-shrinkwrap.json`, pnpm/yarn lock. Не создавать и не менять lockfile без согласования.
6. Из package.json проверить:
   - `engines` и требуемую версию Node;
   - scripts (build, typecheck, lint, test, dev, preview);
   - dependencies/devDependencies;
   - package manager и lifecycle scripts (preinstall/install/postinstall/prepare).
7. Проверить ресурсы VM перед установкой: `df -h ~`, `free -h`. При нехватке места/памяти не запускать install.
8. До `npm ci` объяснить, что команда загружает пакеты и может запускать lifecycle scripts. Получить явное согласие пользователя. Не устанавливать глобальные пакеты.
9. Если lockfile соответствует npm и scripts безопасны/понятны, использовать `npm ci` внутри `QR_Sklad/web`, не от root. Не заменять на `npm install`, чтобы не менять lockfile.
10. Сначала запускать команды проверки по одной: build/typecheck/lint/test только если scripts существуют и пользователь согласовал выполнение. Собирать точные коды возврата и вывод ошибок.
11. Не исправлять автоматически функциональность, API-контракты, схемы данных, миграции или бизнес-правила. Любое исправление в замороженной области требует отдельного разрешения.
12. Результаты build (например `dist/`) остаются только в тестовой VM. Не публиковать, не копировать в production, не открывать внешнюю сеть и не запускать сервис как доступный извне без отдельного согласования.
13. Если требуется браузерная проверка, сначала изучить настройки dev server и API base URL. Не задавать production endpoint и не вводить production secrets. Использовать только безопасный localhost/mock/test endpoint, согласованный пользователем.
14. После каждого этапа зафиксировать результат в universal prompt и сообщить новый commit SHA.

## D. Проверенные команды и результаты — контрольный журнал
- `systemctl is-active ssh` → `active`.
- `node --version` → `v22.14.0`.
- `npm --version` → `10.9.2`.
- `git --version` → `2.43.0`.
- `nproc` → `4`.
- `ssh-add -l` подтвердил fingerprint deploy key `SHA256:kQjifx/e/WQwDbFqHGOvEQGHLtsz9eS+WKzy+rEr3jY`.
- `ssh -T github-qr-sklad` → GitHub подтвердил успешную аутентификацию к `k-sharov-reg-gpt/Project-Systems`.
- `git ls-remote` успешно прочитал целевую integration ref.
- `git clone --single-branch --branch integration/qr-sklad-operational-mvp-2026-12-13 ... ~/Project-Systems` завершился успешно; 2918 объектов, pack около 116.12 MiB.
- Первоначальный `git status --short --branch` показал чистую ветку.
- Первоначальный `git rev-parse HEAD` → `7056b6c49fbf38c4a43515bf4373dcdaa3ea872f`.
- Последовательные fetch обновляли remote-tracking ref: `7056b6c → 14b4421 → cc81f0e → 21ce3eb`.
- Проверка перед последним fetch: status `[behind 5]`; rev-list count `0 5`.
- После последнего fetch status и rev-list count ещё не выполнены. Следовательно, текущая отставшая величина пока неизвестна.

## E. Git hygiene и трактовка ветки
- Branch name `integration/qr-sklad-operational-mvp-2026-12-13` длинный, но его всегда нужно указывать точно.
- Remote URL использует SSH alias `github-qr-sklad`, не заменять на обычный HTTPS URL без причины.
- Deploy key read-only; push из VM не предполагается и не должен требоваться.
- Universal prompt хранится в том же приватном репозитории и сам продвигает integration branch при каждом обновлении. Поэтому remote HEAD может уходить вперёд относительно локального checkout, пока мы ведём журнал.
- Это ожидаемая особенность текущего процесса: фиксировать конкретные SHA и выполнять fetch перед проверкой, но не создавать цикл бесконечного догоняния, если prompt обновился после fetch.
- Никогда не считать короткий SHA достаточным для окончательной фиксации состояния; в журнале сохранять полный SHA, если он известен.
- Не предполагать, что успешный fetch означает обновление рабочей копии. Только fast-forward merge меняет локальную ветку; после него обязательно проверять HEAD и status.

## F. Неизменяемые рамки проекта
- Бизнес-логика QR-Склад функционально завершена и заморожена. Формулировка:
  «Бизнес-логика QR-Склад считается функционально завершённой. Без отдельного согласования её архитектура, структура и бизнес-правила не меняются. Следующие работы направлены на стабилизацию, тестирование, безопасность, подготовку релиза и перенос на сервер».
- Не менять ER-модель, структуру таблиц, бизнес-правила, API-контракты, миграции и архитектуру без отдельного явного согласования.
- PR #14 остаётся OPEN, DRAFT, NOT MERGED; не сливать.
- Не вносить production изменения и не запускать production команды.
- Не подключать тестовую VM к production DB, не копировать production data и не запрашивать production secrets.
- Не делать deploy, release publish, DNS/TLS/firewall/systemd/Postgres изменения или cutover без отдельного явного разрешения.


## 2026-12-17 — VM fetch и повторная проверка статуса локальной ветки
- Пользователь выполнил в Ubuntu test VM команду `git -C ~/Project-Systems fetch origin`.
- Fetch успешно обновил remote-tracking ref:
  `cc81f0e..21ce3eb integration/qr-sklad-operational-mvp-2026-12-13 -> origin/integration/qr-sklad-operational-mvp-2026-12-13`.
- После fetch пользователь проверил `git -C ~/Project-Systems status --short --branch`.
- Результат: `## integration/qr-sklad-operational-mvp-2026-12-13...origin/integration/qr-sklad-operational-mvp-2026-12-13 [behind 8]`.
- Интерпретация: локальная ветка отстаёт от уже полученного remote-tracking ref на 8 коммитов. Сам по себе статус не подтверждает наличие/отсутствие незакоммиченных изменений, поскольку показана только строка ветки; перед fast-forward требуется проверить полный статус и счётчик расхождения.
- Следующие безопасные команды (по одной/две за раз):
  1. `git -C ~/Project-Systems status --porcelain=v1`
  2. `git -C ~/Project-Systems rev-list --left-right --count HEAD...origin/integration/qr-sklad-operational-mvp-2026-12-13`
- Только если рабочее дерево чистое и счётчик показывает `0 8` (или `0 N), выполнить fast-forward без reset/rebase:
  `git -C ~/Project-Systems merge --ff-only origin/integration/qr-sklad-operational-mvp-2026-12-13`
- После этого проверить `git -C ~/Project-Systems status --short --branch` и `git -C ~/Project-Systems rev-parse HEAD`.
- Не использовать `reset --hard`, `clean`, rebase или force push. Если есть локальные изменения либо левая сторона счётчика не равна нулю — остановиться и разобраться, ничего не перезаписывать.
- Важно: обновления самого universal prompt создают новые коммиты в той же integration-ветке. Поэтому remote-tracking ref может снова отставать на один или несколько prompt-коммитов после очередного fetch; фиксировать фактические SHA и не пытаться бесконечно синхронизироваться без необходимости.


## 2026-12-17 — Проверка чистоты рабочей копии перед fast-forward
- Пользователь выполнил `git -C ~/Project-Systems status --porcelain=v1`; вывод пустой. Рабочее дерево чистое: нет незакоммиченных изменений.
- Пользователь выполнил `git -C ~/Project-Systems rev-list --left-right --count HEAD...origin/integration/qr-sklad-operational-mvp-2026-12-13`; результат `0 8`.
- Это подтверждает: локальных уникальных коммитов нет; локальная ветка отстаёт от актуального remote-tracking ref ровно на 8 коммитов.
- Следующий разрешённый безопасный шаг — только fast-forward:
  `git -C ~/Project-Systems merge --ff-only origin/integration/qr-sklad-operational-mvp-2026-12-13`.
- Не применять reset/rebase/clean/force push. После fast-forward проверить краткий статус и HEAD.


## 2026-12-17 — Успешный fast-forward локальной копии на test VM
- Пользователь выполнил:
  `git -C ~/Project-Systems merge --ff-only origin/integration/qr-sklad-operational-mvp-2026-12-13`.
- Git сообщил:
  `Updating 7056b6c..21ce3eb`
  `Fast-forward`
  Изменён только файл universal prompt:
  `Sklad_Proekt/Promt_dlya_novogo_chata_QR_Sklad.md | 226 insertions(+)`.
- Локальная ветка успешно передвинута с `7056b6c` на `21ce3eb`; конфликта нет, fast-forward выполнен, история не переписывалась.
- Следом требуется проверить:
  `git -C ~/Project-Systems status --short --branch`
  `git -C ~/Project-Systems rev-parse HEAD`
- После проверки перейти к read-only изучению структуры frontend `QR_Sklad/web/`, прежде чем устанавливать зависимости или выполнять сборку. Сначала посмотреть package.json, lock-файлы, README и конфигурацию Vite. Не запускать npm install/build/tests без согласования.


## 2026-12-17 — Подтверждена синхронизация локальной копии на test VM
- После успешного fast-forward пользователь выполнил `git -C ~/Project-Systems status --short --branch`.
- Вывод:
  `## integration/qr-sklad-operational-mvp-2026-12-13...origin/integration/qr-sklad-operational-mvp-2026-12-13`
  Нет маркера ahead/behind и нет строк изменений: рабочая копия чистая, локальная ветка совпадает с remote-tracking ref на момент проверки.
- `git -C ~/Project-Systems rev-parse HEAD` вернул:
  `21ce3ebdfb7f8abcb21119e369a6ab5232a3eafa`.
- Это подтверждает, что VM локально находится на integration commit `21ce3ebdfb7f8abcb21119e369a6ab5232a3eafa`.
- Следующий этап: только read-only инвентаризация frontend. Начать с просмотра списка файлов верхнего уровня в `QR_Sklad/web`, наличия package-lock/pnpm-lock/yarn.lock и package.json. Не читать/печатать секреты и .env. Не выполнять npm install, сборку, тесты или запуск сервера без отдельного согласования.
- Заморозка бизнес-логики остаётся в силе: «Бизнес-логика QR-Склад считается функционально завершённой. Без отдельного согласования её архитектура, структура и бизнес-правила не меняются. Следующие работы направлены на стабилизацию, тестирование, безопасность, подготовку релиза и перенос на сервер».


# СВОДНОЕ ДОСЬЕ QR-СКЛАДА ДЛЯ НОВОГО ЧАТА
## Актуализация 17.12.2026 — полный доступный контекст проекта и двух серверов

Этот раздел объединяет подтверждённые сведения от пользователя, результаты ранее выполненной read-only диагностики и содержимое документов integration-ветки. Данные с разными датами не смешивать: исторические измерения не выдавать за текущие. Неизвестное обозначать как «не проверено».

## 1. Неизменяемые правила и общий статус

Бизнес-логика QR-Склад считается функционально завершённой. Без отдельного согласования её архитектура, структура и бизнес-правила не меняются. Следующие работы направлены на стабилизацию, тестирование, безопасность, подготовку релиза и перенос на сервер.

- Не менять бизнес-логику, ER-модель, архитектуру, API-контракты, доменные правила, статусы, права, транзакции, миграции и структуру проекта без отдельного явного согласования.
- Старые заметки о возможных изменениях ER-модели superseded текущей заморозкой.
- Production deployment, cutover, миграции, SQL, backup/restore, рестарты, firewall/network/systemd/PostgreSQL changes — только после отдельного явного разрешения.
- PR #14 в приватном репозитории OPEN, DRAFT, NOT MERGED. Не сливать/закрывать/перенастраивать без явного разрешения.
- Не объявлять приложение production-ready: настоящий staging runtime, TLS, API smoke, end-to-end, backup/restore на целевом окружении и rollback ещё не подтверждены.
- Пользователь самостоятельно выполняет команды; у ассистента нет SSH/terminal доступа. Не говорить, что команды выполнены ассистентом.
- Общаться по-русски, давать одну-две короткие команды за раз и явно указывать машину: Windows host, Ubuntu test VM или Ubuntu production VM.
- Не запрашивать/не принимать пароли, passphrases, токены, приватные ключи, .env, DSN, connection strings, cookies, credential-helper output, реальные складские данные. Не читать секретные файлы. Если секрет случайно опубликован, попросить отозвать/заменить его, не цитируя.
- Сначала read-only диагностика, затем объяснение результата и план, затем отдельное разрешение на изменяющие действия, затем минимальное изменение и проверка.
- После каждого существенного результата, решения или блокера обновлять этот universal prompt в GitHub самостоятельно и сообщать commit SHA.

## 2. GitHub, репозитории и ветки

- Основной приватный репозиторий: k-sharov-reg-gpt/Project-Systems.
- Рабочая ветка: integration/qr-sklad-operational-mvp-2026-12-13.
- Universal prompt: Sklad_Proekt/Promt_dlya_novogo_chata_QR_Sklad.md.
- Public CI mirror: k-sharov-reg-gpt/qr-sklad-ci. Это allowlisted subset, а не полная копия приватного репозитория.
- Production checkout исторически: /home/qradmin/Project-Systems, branch main, HEAD 57c8e11997929777cca2bb0566630a6f5bf950fe, working tree clean на момент read-only обследования 16.12.2026. Это исторический снимок, перед любыми действиями проверить заново.
- Test VM clone: /home/qradmin/Project-Systems, branch integration/qr-sklad-operational-mvp-2026-12-13.
- Последний подтверждённый test VM HEAD после синхронизации 17.12.2026: 21ce3ebdfb7f8abcb21119e369a6ab5232a3eafa.
- На test VM status --short --branch показал только строку ветки без ahead/behind и без изменённых файлов; рабочее дерево было чистым и branch совпадал с origin tracking ref на момент проверки.
- Важное свойство: каждое обновление universal prompt создаёт новый commit в той же integration-ветке. Поэтому после очередного prompt update локальная VM закономерно может отставать на этот commit. Не объявлять текущую синхронизацию без свежей проверки.
- Последний известный prompt commit до настоящего обновления: 2711a52d59f5a025becff09454f59977039878ff. После этой записи сообщить пользователю SHA нового prompt commit.
- Обновлять файл только последовательно: fetch_file свежего содержимого и blob SHA по точной ветке → append новой фактической секции → update_file с полученным blob SHA. Не использовать устаревший SHA. Не просить пользователя обновлять prompt вручную.
- Deploy key test VM read-only; не пытаться push с VM и не расширять key permissions.

## 3. Сервер №1 — production QR-Склад

Это действующий production сервер, на котором уже работает QR-Склад. Не staging.

### Подтверждённые read-only сведения от 16.12.2026
- ОС Ubuntu 24.04.5 LTS; kernel строка была частично видна как 6.8.0-155-generic.
- RAM около 3.8 GiB total; в момент замера 3.3–3.4 GiB available; swap 3.8 GiB, использовано 0.
- CPU count не удалось достоверно извлечь. Не угадывать.
- Диск /dev/sda 100G; /boot около 2G; /dev/sda3 около 98G; root LVM LV около 49G. В другом корректном измерении root ext4 filesystem: 48G total, 8.3G used, около 38G available (19%). Свободное место VG отдельно не проверено.
- Docker/Podman отсутствовали в PATH/не были установлены по проверке наличия.
- PostgreSQL 16.16, cluster 16 main online, data directory /var/lib/postgresql/16/main; listener только 127.0.0.1:5432.
- qr-sklad-api.service loaded/active/running; User=qradmin; WorkingDirectory=/home/qradmin/Project-Systems/Sklad_Proekt/backend; Uvicorn listener 127.0.0.1:8000.
- SSH слушал 0.0.0.0:22 и [::]:22; DNS stub 127.0.0.53/127.0.0.54:53.
- Nginx не был подтверждён; ранее отмечено, что Nginx не установлен/80 и 443 не слушали. UFW inactive; другие сетевые ACL/router firewall не проверены.
- Production checkout /home/qradmin/Project-Systems, branch main, HEAD 57c8e11997929777cca2bb0566630a6f5bf950fe, clean на момент проверки.
- Origin безопасно отображался как SSH URL к github.com/k-sharov-reg-gpt/Project-Systems.git. Способ аутентификации/ключ не проверен; не менять.
- Python 3.12.3, Git 2.43.0, psql client 16.16.
- Backup/restore production не подтверждены. pg_dump и pg_basebackup были доступны; restic/borg не подтверждены. /var/backups принадлежит root, содержимое не изучено.
- LAN IP ранее сообщён как 192.168.0.104/24; считать историческим, а не гарантированно текущим.
- HTTP/HTTPS доступность пользователем не подтверждена.
- В рамках диагностики не выполнялись production migrations, deploy, backup/restore, tests или изменения конфигурации.

### Production — абсолютные ограничения
Без отдельного разрешения запрещены: установка/обновление/удаление пакетов; Docker/Podman; запуск тестов/контейнеров/harness; DB/roles/SQL/migrations; backup/restore; изменения systemd/Nginx/firewall/SSH/DNS/network/permissions; Git fetch/pull/checkout/reset/merge/push; service restart/reload; deployment/cutover; чтение секретов и реальных данных. Не использовать production DB для тестов и не создавать staging на production.

## 4. Сервер №2 — изолированная Ubuntu test VM QR-Sklad-Test

Отдельная VM на Windows host пользователя. Не production и не bridged LAN host.

### Windows host / VirtualBox
- Windows 10.
- Intel Core i5-12400F, 6 cores / 12 logical processors.
- RAM 15.8 GB.
- Исторически свободно: C: около 198.3 GB, D: около 715.8 GB.
- Oracle VirtualBox 7.2.22 r175245 (Qt 6.8.0).
- Hardware virtualization enabled: VirtualizationFirmwareEnabled=True, SecondLevelAddressTranslationExtensions=True, VMMonitorModeExtensions=True.
- VM QR-Sklad-Test; каталог предположительно D:\VirtualBox VMs\QR-Sklad-Test.
- ISO ubuntu-24.04.4-live-server-amd64.
- VM: 4 vCPU, 6144 MB RAM, EFI off, PIIX3, I/O APIC on, UTC on, PAE/NX off, nested VT-x off, dynamic VDI около 50.285 GB, QR-Sklad-Test.vdi.
- Adapter 1 NAT, Intel PRO/1000 MT Desktop, cable connected; остальные адаптеры disabled.
- Guest IP 10.0.2.15/24 на enp0s3.
- NAT SSH forwarding TCP host 127.0.0.1:2222 → guest port 22, rule QR-Sklad-SSH.
- Windows command: ssh -p 2222 qradmin@127.0.0.1.
- VM изолирована от production LAN; не менять network mode без отдельного согласования.

### Ubuntu guest
- Ubuntu 24.04.4 LTS.
- Username qradmin, hostname qr-sklad-test.
- systemctl is-active ssh вернул active.
- RAM около 5.8 GiB total; swap 4 GiB; root LV около 24G, свободно около 16G на момент замера.
- DNS и HTTPS GitHub проверены.
- nproc = 4.
- Git 2.43.0.
- OpenSSH client OpenSSH_9.6p1 Ubuntu-3ubuntu13.20, OpenSSL 3.0.13 30 Jan 2024.
- nvm v0.40.3 в /home/qradmin/.nvm.
- Node.js v22.14.0, npm 10.9.2; nvm default alias 22.14.0.
- SSH shell активен; пароль известен только пользователю.

### GitHub deploy key (test VM)
- Dedicated Ed25519 keypair.
- Private key path /home/qradmin/.ssh/qr_sklad_github_readonly — никогда не читать/не показывать.
- Public key path /home/qradmin/.ssh/qr_sklad_github_readonly.pub.
- Comment qr-sklad-test-readonly.
- Fingerprint SHA256:kQjifx/e/WQwDbFqHGOvEQGHLtsz9eS+WKzy+rEr3jY.
- Добавлена в repository Deploy keys, title QR-Sklad test VM — read-only, Allow write access unchecked.
- SSH config Host github-qr-sklad, HostName github.com, User git, IdentityFile ~/.ssh/qr_sklad_github_readonly, IdentitiesOnly yes, AddKeysToAgent yes.
- ssh -T github-qr-sklad успешно аутентифицировался к репозиторию; GitHub shell access не предоставляет.
- GitHub host fingerprint SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU проверен по официальной документации и сохранён в known_hosts. Не отключать host-key checking.
- Не просить private key/passphrase, не включать write access.

### Clone и синхронизация
- Clone path /home/qradmin/Project-Systems.
- Clone был выполнен с --single-branch --branch integration/qr-sklad-operational-mvp-2026-12-13 и SSH alias github-qr-sklad.
- Первоначальный HEAD 7056b6c49fbf38c4a43515bf4373dcdaa3ea872f.
- 17.12.2026 fetch обновил origin tracking ref до 21ce3eb; status показал behind 8, porcelain пустой, rev-list count 0 8.
- Выполнен git merge --ff-only origin/integration/qr-sklad-operational-mvp-2026-12-13. Результат: Updating 7056b6c..21ce3eb; Fast-forward; изменился только universal prompt (+226 lines).
- Итог: status --short --branch показал ветку без ahead/behind и без файлов; rev-parse HEAD вернул 21ce3ebdfb7f8abcb21119e369a6ab5232a3eafa.
- На VM пока НЕ выполнялись npm install/npm ci/build/typecheck/tests/dev server. Следующий этап — только read-only inventory.

## 5. Frontend — подтверждённое состояние integration branch

Источник: QR_Sklad/web/README.md, package.json, vite.config.ts, tsconfig.json, ACCEPTANCE_CHECKLIST.md на integration branch HEAD 21ce3eb...

### Структура, подтверждённая пользователем 17.12.2026
Пользователь выполнил:
find ~/Project-Systems/QR_Sklad/web -maxdepth 2 -type f ! -name '.env*' ! -path '*/node_modules/*' | sort

Получен список:
- ACCEPTANCE_CHECKLIST.md
- .gitignore
- index.html
- package.json
- package-lock.json
- public/icon.svg
- public/manifest.webmanifest
- public/sw.js
- README.md
- src/AdvancedOperations.tsx
- src/api.ts
- src/App.tsx
- src/main.tsx
- src/Operations.tsx
- src/ProcurementPanel.tsx
- src/ProjectsPanel.tsx
- src/QRScanner.tsx
- src/styles.css
- src/version.ts
Это пользовательский shell output. Наличие node_modules не установлено.

### package.json (прочитан из GitHub integration branch)
- name qr-sklad-web; private true; version 0.1.0; type module.
- Scripts:
  - dev: vite --host 127.0.0.1
  - typecheck: tsc --noEmit
  - build: npm run typecheck && npm run check:public && vite build
  - check:public: node --check public/sw.js && node -e "JSON.parse(require('node:fs').readFileSync('public/manifest.webmanifest', 'utf8'))"
- Dependencies: react 19.2.0, react-dom 19.2.0.
- Dev dependencies: @types/react 19.2.2, @types/react-dom 19.2.2, @vitejs/plugin-react 5.0.4, typescript 5.9.3, vite 7.1.12.
- package-lock.json существует, но его локальная целостность и наличие node_modules не проверены.
- Не выполнять npm install/npm ci/build до завершения инвентаризации и отдельного согласования.

### Vite / TypeScript
- Vite React plugin.
- Dev host 127.0.0.1, port 5173, strictPort true.
- Proxy /v1 → QR_SKLAD_API_PROXY_TARGET или default http://127.0.0.1:8000.
- loadEnv читает префикс QR_SKLAD_. Не печатать env значения/файлы.
- Build sourcemap false, outDir dist, emptyOutDir true.
- TypeScript ES2022, module ESNext, Bundler resolution, strict true, noUnusedLocals/noUnusedParameters/noFallthroughCasesInSwitch true, noEmit true, JSX react-jsx.

### Функции UI по README
- React + TypeScript + Vite PWA; UI version централизована в src/version.ts; README указывает dev version 0.9.0.
- Auth: POST /v1/auth/login, GET /v1/auth/me, POST /v1/auth/logout.
- Stock: GET /v1/stock; quality filter, search по загруженным страницам, pagination, refresh.
- Admin users: GET /v1/admin/users; безопасные поля.
- Receipts: POST /v1/stock/receipts, permission stock.receive.
- Reservations: POST /v1/reservations, stock.reserve; список, детали, release/execute.
- Custody: /v1/custody, custody.manage; issue/return good, damaged, lost.
- Inventory: /v1/inventory; create/count/independent review/post с соответствующими permissions.
- Transfers: /v1/transfers; list/detail, draft submit, partial/full receive, cancel draft with reason, reverse physical movement with reason; transfer.manage.
- Procurement: requests, approve/reject, suppliers, purchase orders, partial/full receiving, discrepancy claims; permissions procurement.request, procurement.approve, procurement.order, procurement.receive, procurement.claim, supplier.manage.
- Projects/BOM 0.9.0: projects, plan versions/BOM, stages, BOM items, technical review, accept/reject/approve; project.* permissions. UUID existing product вводится вручную; product catalog UI отсутствует.
- Все POST commands используют Idempotency-Key; сервер — источник истины для permissions и бизнес-правил.

### Ограничения UI из README
- QR scanner использует BarcodeDetector на поддерживаемом браузере/secure context HTTPS или localhost; ручной ввод fallback. Поиск только по загруженным stock rows, это не universal QR resolver.
- Receipt/procurement выборки ограничены загруженными остатками (README упоминает первые 50 строк); новые товары, locations, lots через UI не создаются.
- Receipt lot берётся из выбранного остатка; произвольный выбор/создание другой партии не поддержан.
- Inventory UI не поддерживает повторный recount с обязательной причиной и загрузку evidence files; сервер может блокировать post.
- Создание новых transfers через UI не подключено из-за необходимости справочника мест и transit location; часть операций просмотра/обработки уже присутствует.
- Projects/BOM UI существует, но demand/boxes/replenishment и редактирование/удаление plan/BOM lines не реализованы.
- UI для manufacturing/production, редактирования пользователей/ролей, создания товаров/locations/lots и offline write queue отсутствует.
- Bearer token только в памяти вкладки; reload требует login; localStorage/sessionStorage не используются.
- Service worker кеширует только app shell; /v1/*, health, metrics не кешируются. Offline stock operations не обещаются.
- Для production предполагается один HTTPS origin, reverse proxy /v1/* → API, TLS, CSP/security headers; реальная конфигурация не проверена.

### Acceptance checklist
- QR_Sklad/web/ACCEPTANCE_CHECKLIST.md существует.
- Описывает auth/permissions, stock, admin users, session/PWA, devices/security, receipts, reservations, inventory, custody, transfers, procurement, receiving/claims, lot tracking.
- Чек-лист является критерием, не свидетельством выполнения. Выполнять только на staging/disposable DB с тестовыми данными.

## 6. Backend, PostgreSQL и deployment

- Backend path: Sklad_Proekt/backend; production WorkingDirectory: /home/qradmin/Project-Systems/Sklad_Proekt/backend.
- API: Python/Uvicorn, systemd unit qr-sklad-api.service, listener 127.0.0.1:8000.
- PostgreSQL production: 16.16, cluster 16 main, listener 127.0.0.1:5432.
- В deployment/CI материалах фигурируют migrations 0001–0035 и guarded migration runner. Это не разрешение запускать миграции на production.
- Deployment guide предполагает staging-first, отдельный DB endpoint, защищённые secrets и отдельные ограниченные runtime roles.
- Наличие staging DB, credentials и grants фактически не подтверждено.
- Disposable PostgreSQL 16 CI backup/restore drill прошёл, counts совпали 82:140:35 (products:stock_events:migrations). Это не доказывает наличие/качество production backups.
- Реальная MoySklad connectivity не подтверждена; test double/adapter не равен live integration. Нужны официальные vendor docs/contract и отдельный test account.
- Не подтверждены на реальном staging: API/worker startup, DB role identity, TLS chain, Nginx↔API traffic, negative write tests, E2E, backup restore и rollback rehearsal.

## 7. CI / PR / release evidence

- Private GitHub Actions ранее не выделял runner: jobs создавались, но runner_id=0, runner_name пуст, steps=[]; logs недоступны. Это runner allocation failure, а не доказанная ошибка кода.
- Private CI runner allocation на Free plan не решена; не повторять слепые retries.
- Public mirror k-sharov-reg-gpt/qr-sklad-ci — allowlisted subset.
- Последний зафиксированный mirror run 49871306475 на SHA d847a00a9372d406ff60a2370e99aac501b9cdae; 4 jobs SUCCESS.
- Reported: backend 439 passed + 4 subtests; web build/typecheck; syntax; disposable PostgreSQL migrations/backup-restore; counts 82:140:35.
- Candidate bundle: 83 allowlisted files, tier staging_candidate, production_approval=false, archive SHA-256 ca393e39996c1c1573f26c3437e86bbc307c58b0aa1a98a45f5b1864948dbdc2; не опубликован, был во временном хранилище runner.
- systemd/Nginx syntax проверялся с placeholders/ephemeral self-signed cert; это не runtime deployment, не trusted public TLS и не network smoke.
- Mirror CI не доказывает private exact-SHA parity, deployment, TLS, runtime DB grants, API smoke, live integration или production readiness.
- Перед staging rollout проверить private source SHA ↔ mirror snapshot parity, reviewed commit, bundle provenance и digest.

## 8. Текущий этап и следующие действия

Пользователь 17.12.2026 подтвердил список файлов QR_Sklad/web на test VM. Это только read-only file inventory; install/build/tests не запускались.

Следующий этап:
1. Продолжить read-only осмотр web README, acceptance checklist и package-lock metadata; не печатать весь lockfile, .env или credentials.
2. Проверить наличие node_modules и свободное место на test VM read-only командами.
3. Сверить локальный package.json с известным GitHub содержимым, не изменяя файлы.
4. Представить план изолированной установки/проверки на test VM с оценкой ресурсов; ждать отдельного разрешения до npm ci/install/build/dev/tests.
5. Если разрешено, использовать lockfile reproducible npm ci только на test VM; не копировать production secrets.
6. Фиксировать exact command, exit code, дату, branch/HEAD и ограничения каждого результата.
7. После каждого существенного результата обновлять этот prompt и сообщать commit SHA. Помнить, что prompt commit сдвигает origin branch, и VM может потребовать отдельного fetch/fast-forward.

## 9. Инструкция новому чату
Сначала прочитать dossier и последние датированные записи документа. Не спрашивать повторно уже известные сведения. Строго разделять две VM. В каждой команде явно писать целевую машину. Не выполнять production команды для задач, которые можно сделать на test VM. Не использовать старые IP/HEAD/версии как текущие без проверки. При противоречии приоритет у самого свежего проверенного вывода пользователя или свежего файла/commit; противоречие документировать. Продолжать по схеме read-only → объяснение → план → отдельное разрешение → минимальное изменение → проверка → обновление universal prompt.


## 2026-12-17 — Test VM: frontend dependencies absent, disk capacity checked

Пользователь выполнил на Ubuntu test VM две read-only проверки:

1. `test -d ~/Project-Systems/QR_Sklad/web/node_modules && echo "node_modules exists" || echo "node_modules absent"`
   Результат: `node_modules absent`.
   Вывод: frontend npm dependencies в `QR_Sklad/web/node_modules` не установлены. Это ожидаемо; `npm install` / `npm ci` ранее не выполнялись. Не предполагать, что зависимости установлены глобально или доступны локально.

2. `df -h /`
   Результат:
   ```
   Filesystem                         Size  Used Avail Use% Mounted on
   /dev/mapper/ubuntu--vg-ubuntu--lv   24G  7.3G   16G  33% /
   ```
   Вывод: root filesystem test VM размером 24G, занято 7.3G, доступно 16G, заполнение 33% на момент проверки. Ресурс выглядит достаточным для последующей контролируемой npm ci/build проверки, но до установки всё равно нужно проверить размер package-lock/dependency footprint, inode availability и сеть до npm registry. Это измерение относится только к test VM, не к production.

### Текущая frontend readiness matrix
- Исходники и package metadata присутствуют в локальном clone: подтверждено file listing.
- package.json прочитан через GitHub integration branch: scripts/dependencies известны.
- package-lock.json присутствует в file listing: подтверждено наличие файла, но его согласованность с package.json и npm версиями пока не проверена.
- node_modules отсутствует: подтверждено пользователем.
- Свободное место root 16G: подтверждено пользователем на дату проверки.
- Node.js 22.14.0 и npm 10.9.2 установлены на test VM: подтверждено ранее.
- npm registry reachability не проверена.
- npm ci не запускался.
- TypeScript typecheck не запускался.
- public asset syntax/manifest validation не запускались.
- Vite production build не запускался.
- dev server не запускался.
- browser/device acceptance не выполнялся.
- Production API/database не подключать для frontend build; build должен быть автономным и использовать безопасную конфигурацию без секретов.

### Безопасный следующий шаг
Продолжить read-only inventory до любого install:
- получить безопасную сводку размеров package-lock.json и файлов frontend;
- проверить свободные inodes;
- проверить, нет ли уже dist/ или иных build outputs (только list/stat);
- просмотреть README и acceptance checklist, не выводя секреты;
- проверить lockfile metadata без вывода всего lockfile;
- при необходимости проверить DNS/HTTPS доступность npm registry только сетевым read-only запросом, не передавая credentials.
После этого сообщить пользователю, что `npm ci` изменяет локальный каталог node_modules и создаёт сетевую нагрузку, но не меняет исходники/production. Получить отдельное явное разрешение до запуска `npm ci`. Не использовать `npm install`, поскольку lockfile уже присутствует; при согласовании предпочесть воспроизводимый `npm ci`.
После npm ci (только если разрешено) зафиксировать exact npm version, exit code, warnings, audit findings без автоматического `npm audit fix`; не исправлять/обновлять зависимости без отдельного согласования. Затем отдельно запросить разрешение на typecheck/build, если оно не включено в исходное согласование.


## 2026-12-17 — Frontend directory size checked on test VM
- Пользователь выполнил команду:
  `du -sh ~/Project-Systems/QR_Sklad/web ~/Project-Systems/QR_Sklad/web/package-lock.json`
- Полученный вывод:
  `304K    /home/qradmin/Project-Systems/QR_Sklad/web`
- Важное толкование: поскольку родительский каталог `web` передан первым аргументом, GNU du по умолчанию не выводит отдельно вложенный `package-lock.json`, уже учтённый в размере родительского каталога. Поэтому 304K — размер всего frontend каталога в текущем checkout, а отдельный размер lock-файла этим выводом не установлен.
- Это дополнительное подтверждение, что frontend исходники и lock-файл занимают небольшой объём; это не размер npm dependency tree и не прогноз размера node_modules.
- Установка зависимостей, сборка, typecheck и запуск приложения по-прежнему не выполнялись.
- Следующая read-only проверка должна отдельно запросить размер lock-файла (например, `du -h ~/Project-Systems/QR_Sklad/web/package-lock.json`) и доступность inode (`df -i /`). Выполнять по одной-две команды за сообщение.


## 2026-12-17 — Lockfile size and inode capacity checked on test VM
- Пользователь выполнил `du -h ~/Project-Systems/QR_Sklad/web/package-lock.json`; результат: `60K /home/qradmin/Project-Systems/QR_Sklad/web/package-lock.json`.
- Пользователь выполнил `df -i /`; результат: filesystem root LV имеет 1,583,040 inodes, занято 105,882, свободно 1,477,158, использование 7%.
- В сочетании с предыдущим `df -h /` (24G total, 16G free, 33% used) и отсутствием `node_modules` это показывает хороший текущий запас дискового пространства и inode на test VM. Это не гарантирует конкретный объём dependency tree, но не выявляет очевидного ресурсного препятствия для будущей контролируемой установки.
- Frontend source directory: 304K; package-lock.json: 60K.
- Никакие npm install/ci, build, typecheck, tests или запуск dev server не выполнялись.
- Следующий безопасный шаг: проверить наличие существующих build outputs и метаданные npm lockfile, не выводя его содержимое целиком и не раскрывая секреты. До `npm ci` требуется отдельное явное разрешение пользователя; установка только на test VM.


## 2026-12-17 — Existing frontend build/dependency directories checked
- Пользователь выполнил на Ubuntu test VM:
  `find ~/Project-Systems/QR_Sklad/web -maxdepth 2 -type d \( -name dist -o -name build -o -name node_modules \) -print`
- Команда не вывела ни одной строки. В пределах глубины поиска отсутствуют каталоги `dist`, `build` и `node_modules`.
- Это согласуется с ранее подтверждённым отсутствием `node_modules`; текущих frontend build artifacts в указанном диапазоне также не обнаружено.
- Не выполнялись npm-команды, сборка, typecheck, тесты или запуск приложения.
- Текущая ресурсная оценка test VM: root filesystem 24G total / 16G free / 33% used; inode 1,583,040 total / 1,477,158 free / 7% used; frontend source tree 304K; package-lock.json 60K.
- Следующий безопасный шаг — проверить npm lockfile metadata (lockfileVersion и число записей packages без печати полного lockfile) и при необходимости npm registry DNS/HTTPS доступность без credentials. `npm ci` по-прежнему требует отдельного явного разрешения пользователя.


## 2026-12-17 — npm lockfile metadata checked on test VM
- Пользователь прочитал только безопасные метаданные `package-lock.json` через Node.js, без печати полного файла.
- Результат: `lockfileVersion: 3`; `packages: 120`.
- Это современный npm lockfile v3, совместимый с используемым npm 10.9.2; в lockfile описано 120 package entries. Это не означает 120 обязательно загружаемых пакетов без учёта особенностей дерева, но даёт ориентир масштаба dependency graph.
- Ранее подтверждено: frontend source tree 304K, lockfile 60K, нет `node_modules` / `dist` / `build` в проверенном диапазоне, root filesystem 24G total и 16G free, inode 93% free.
- npm registry connectivity ещё не проверялась; никакие npm install/ci, build, typecheck, tests или dev server не запускались.
- Следующий шаг: проверить доступность npm registry без авторизации и без вывода npm config/secrets. Можно выполнить `npm ping --registry=https://registry.npmjs.org/` (не запрашивать и не публиковать npm credentials). Если registry доступен, предварительный readiness check завершён; перед `npm ci` всё равно запросить отдельное явное разрешение пользователя.


## 2026-12-17 — Завершение read-only preflight frontend на Ubuntu test VM

### Подтверждённые результаты preflight
- На Ubuntu 24.04.4 test VM проверен каталог `/home/qradmin/Project-Systems/QR_Sklad/web`.
- Общий размер каталога web по `du -sh`: 304K.
- Размер `package-lock.json` по отдельной проверке: 60K.
- `package-lock.json` успешно читается Node.js; метаданные: `lockfileVersion: 3`, число записей `packages: 120`.
- Файловая система root: 24G всего, 7.3G занято, около 16G доступно (предыдущая проверка; повторить непосредственно перед установкой).
- Inodes root: 1,583,040 всего; 105,882 использовано; 1,477,158 свободно; занято 7%.
- В `QR_Sklad/web` отсутствуют каталоги `dist`, `build`, `node_modules` на глубине проверки maxdepth 2.
- `npm ping --registry=https://registry.npmjs.org/` успешно завершился ответом PONG за 482 ms. Это подтверждает доступность npm registry в момент проверки, но не гарантирует успешность скачивания каждого пакета.
- npm сообщил о доступной новой major-версии 12.2.3 (установленная версия остаётся 10.9.2). НЕ обновлять npm глобально: это не требуется для текущего lockfile v3 и Node 22.14.0; обновление инструментов вне согласованного scope.
- `node_modules` отсутствует. Установка зависимостей, build, typecheck, тесты и запуск dev server по-прежнему НЕ выполнялись.

### Решение по готовности
- Read-only preflight по объёму исходников, lockfile, свободным inode, дисковому пространству и доступности registry завершён успешно на момент проверок.
- Это означает только техническую предварительную готовность к обсуждению локальной установки зависимостей. Это НЕ подтверждение корректности сборки, прохождения тестов, готовности staging или production.
- Следующий возможный шаг — запросить отдельное явное разрешение пользователя на `npm ci` исключительно на Ubuntu test VM в каталоге `/home/qradmin/Project-Systems/QR_Sklad/web`.
- До получения разрешения НЕ запускать `npm ci`, `npm install`, глобальное обновление npm/Node, `npm audit fix`, build, typecheck, тесты, dev server.
- Если пользователь разрешит только `npm ci`, выполнять только эту операцию. Перед ней повторить `df -h /` и `df -i /`, убедиться, что checkout clean и находится на ожидаемой ветке/коммите; после — проверить, что git source tree не изменился, и зафиксировать результат. Не запускать сборку или тесты без отдельного разрешения.
- `npm ci` использует lockfile и создаёт локальный `node_modules`; не должен изменять исходники или production. Он может обращаться к registry и создавать локальные npm cache/log artifacts. Не выводить npm config, .npmrc, токены или секреты.

### Состояние GitHub prompt
- Этот раздел добавлен в universal prompt в репозитории `k-sharov-reg-gpt/Project-Systems`, ветка `integration/qr-sklad-operational-mvp-2026-12-13`.
- Всегда перед следующим изменением снова fetch-ить файл и использовать актуальный blob SHA. Не полагаться на SHA из старых сообщений.


## 2026-12-17 — Пользователь дал явное разрешение на npm ci (операция ещё не выполнена)
- Пользователь явно разрешил выполнить ТОЛЬКО `npm ci` в каталоге `~/Project-Systems/QR_Sklad/web` на Ubuntu test VM `qr-sklad-test`.
- Разрешение ограничено локальной установкой frontend-зависимостей на тестовой VM. Оно НЕ разрешает npm install, глобальное обновление Node/npm, npm audit fix, обновление lockfile/пакетов, typecheck, build, тесты, запуск dev server, deployment, production/staging изменения или любые изменения бизнес-логики.
- Перед npm ci: на test VM проверить ожидаемую ветку `integration/qr-sklad-operational-mvp-2026-12-13`, чистоту рабочей копии и актуальность локального checkout; при необходимости безопасно fetch + fast-forward только если рабочая копия чистая и local branch позади. Не делать reset/clean/rebase/push.
- Повторить `df -h /` и `df -i /` непосредственно перед установкой.
- Затем выполнить только `cd ~/Project-Systems/QR_Sklad/web && npm ci`.
- После завершения проверить exit code/итог npm ci, `git status --short` (lockfile и tracked source должны остаться без изменений), наличие `node_modules`, и свободное место. Не печатать конфигурацию npm, .npmrc, токены или секреты.
- Если npm ci завершается ошибкой, не выполнять автоматические исправления, npm install, обновление npm или изменение lockfile; зафиксировать безопасное сообщение об ошибке и остановиться.
- Typecheck/build/tests разрешать и выполнять только после отдельного согласования пользователя.


## 2026-12-17 — Test VM pre-install verification after fetch
- Пользователь выполнил на `qr-sklad-test`: `git status --short --branch`, `git branch --show-current`, `git rev-parse HEAD`, fetch integration branch, ahead/behind count, `df -h /`, `df -i /`.
- Рабочая копия была чистой: вывод только branch tracking line, без modified/untracked paths.
- Текущая ветка подтверждена: `integration/qr-sklad-operational-mvp-2026-12-13`.
- До fetch локальный HEAD: `21ce3ebdfb7f8abcb21119e369a6ab5232a3eafa`.
- Fetch успешно обновил remote-tracking ref: `21ce3eb..f08a88c`.
- После fetch `git rev-list --left-right --count HEAD...origin/integration/qr-sklad-operational-mvp-2026-12-13` вернул `0 13`: локальная ветка не ahead, отстаёт на 13 commits; это prompt/integration history, включая последующие обновления universal prompt.
- Root filesystem: 24G total, 7.3G used, 16G available, 33% used.
- Inodes: 1,583,040 total, 106,360 used, 1,476,680 free, 7% used.
- Разрешение пользователя на `npm ci` в test VM ранее получено. Перед установкой нужно выполнить только безопасный fast-forward sync, поскольку рабочая копия чистая и строго позади remote (0 ahead / 13 behind): `git merge --ff-only origin/integration/qr-sklad-operational-mvp-2026-12-13`. Не использовать reset/clean/rebase/force push.
- После fast-forward проверить branch status и HEAD; если синхронизация успешна и чистая, выполнить только `cd ~/Project-Systems/QR_Sklad/web && npm ci` (разрешение уже получено). Не запускать build/typecheck/tests/dev server/npm update/audit fix.
- При конфликте или неожиданном состоянии остановиться, не пытаться чинить автоматически.


## 2026-12-17 — Успешная синхронизация test VM перед npm ci
- Пользователь выполнил на Ubuntu test VM `git merge --ff-only origin/integration/qr-sklad-operational-mvp-2026-12-13`.
- Fast-forward завершился успешно: локальный HEAD обновлён с `21ce3eb` до `f08a88c`.
- В merge изменён только universal prompt: `Sklad_Proekt/Promt_dlya_novogo_chata_QR_Sklad.md`, 515 insertions(+), 1 file changed. Frontend/backend исходники этим fast-forward не изменялись.
- Следующий обязательный шаг — проверить `git status --short --branch` и `git rev-parse HEAD`; ожидается чистая ветка и HEAD `f08a88c480a4c7496134c38beffe959e40ddc881`.
- Если проверка подтверждает чистоту и ожидаемый HEAD, выполнить ранее явно разрешённую пользователем единственную операцию: `cd ~/Project-Systems/QR_Sklad/web && npm ci`.
- После npm ci проверить результат установки, `git status --short`, наличие node_modules и свободное место. Не запускать build/typecheck/tests/dev server/npm update/audit fix без отдельного согласования.


## 2026-12-17 — Проверена чистота checkout после fast-forward; npm ci можно выполнять
- Пользователь подтвердил после fast-forward:
  - `git status --short --branch` показывает только чистую tracking-строку для `integration/qr-sklad-operational-mvp-2026-12-13`, без modified/untracked файлов.
  - `git rev-parse HEAD` = `f08a88c480a4c7496134c38beffe959e40ddc881`.
- Это ожидаемый commit, fast-forward завершился штатно, рабочая копия чистая и соответствует origin на момент fetch.
- Пользователь ранее явно разрешил только `npm ci` на test VM. Теперь preconditions подтверждены; следующая команда для пользователя:
  `cd ~/Project-Systems/QR_Sklad/web && npm ci`
- Выполнить только эту команду на Ubuntu test VM. Не запускать параллельно другие действия.
- После результата: проверить `git status --short` из корня репозитория, `test -d web/node_modules`, `df -h /`; сохранить безопасную сводку npm (успешно/ошибка, число added/removed/changed, длительность, audit summary если показан), не копировать секреты.
- npm ci может завершиться сообщением об audit vulnerabilities; не выполнять `npm audit fix` и не менять зависимости без отдельного решения. Если npm ci завершается ошибкой, остановиться и диагностировать только по безопасному фрагменту ошибки, без изменения lockfile/версий.
- Build, typecheck, тесты, dev server и любые deployment операции остаются вне разрешённого scope и требуют отдельного согласования.


## 2026-12-17 — npm ci успешно завершился на Ubuntu test VM; обнаружен critical audit finding
- Пользователь выполнил только разрешённую команду в `/home/qradmin/Project-Systems/QR_Sklad/web`: `npm ci`.
- npm завершился успешно: `added 69 packages, and audited 70 packages in 3s`.
- npm сообщил: `9 packages are looking for funding` (информационное сообщение).
- npm сообщил об одной уязвимости уровня `critical`. В консоли предложено `npm audit fix --force`; НЕ выполнять эту команду. Она может принудительно обновить/заменить зависимости и нарушить совместимость/lockfile, а пользователь разрешал только npm ci.
- Подробности уязвимости пока не исследованы; не утверждать, что затронут production или что существует эксплуатируемая проблема в приложении. Это audit finding из установленного дерева npm dependencies, требует отдельной безопасной оценки.
- Не выполнять `npm audit fix`, `npm audit fix --force`, `npm update`, редактирование package.json/package-lock.json или глобальное обновление npm без отдельного согласования. Для следующего анализа можно предложить read-only `npm audit --json`/обычный `npm audit` только после явного согласования, поскольку это дополнительная операция за пределами исходного разрешения npm ci; вывод нужно анализировать без секретов.
- Следующий шаг: проверить локальный результат установки и отсутствие tracked source changes командами:
  `cd ~/Project-Systems && git status --short --branch && git diff --exit-code -- QR_Sklad/web/package.json QR_Sklad/web/package-lock.json`
  `test -d QR_Sklad/web/node_modules && echo "node_modules exists" || echo "node_modules absent"`
  `df -h /`
- Ожидается, что npm ci создаст только node_modules и не изменит tracked package files. Если Git status показывает изменения package.json/package-lock.json или другие tracked files, остановиться и не исправлять автоматически.
- Typecheck, build, tests, dev server, staging и production по-прежнему не запускались и требуют отдельного согласования.


## 2026-12-17 — Проверка результата npm ci на test VM
- Пользователь подтвердил после `npm ci`:
  - `git status --short --branch` показывает только tracking-строку ветки `integration/qr-sklad-operational-mvp-2026-12-13`; нет modified/untracked tracked-source changes.
  - `git diff --exit-code -- QR_Sklad/web/package.json QR_Sklad/web/package-lock.json` завершился без вывода и ошибок: package.json и package-lock.json не изменены.
  - `test -d ~/Project-Systems/QR_Sklad/web/node_modules` вернул `node_modules exists`.
- Вывод: локальная установка зависимостей завершилась, node_modules создан; tracked manifest/lockfile не изменены; рабочая копия Git чистая. Не трактовать наличие node_modules как доказательство успешной сборки/работы приложения.
- npm ci сообщил одну critical severity vulnerability среди 70 audited packages. Конкретный пакет, advisory, зависимость direct/transitive, исправленная версия и эксплуатационный контекст пока не выяснены.
- Не запускать `npm audit fix`, особенно `--force`, npm update, package changes или обновление npm. Следующее возможное действие — запросить у пользователя отдельное разрешение на read-only диагностику `npm audit` (она может обратиться к npm registry и раскрыть метаданные дерева зависимостей, но не должна менять manifest/lockfile). Без согласия не запускать.
- После анализа audit report сформировать оценку: пакет, direct/transitive, advisory/CVE/GHSA если указан, affected range, fix available, влияние на production bundle/runtime (если возможно установить по дереву), рекомендуемый безопасный путь. Не объявлять production скомпрометированным без доказательств.
- Typecheck, build, tests, dev server, staging и production не запускались; требуют отдельного согласования.


## 2026-12-17 — npm audit выявил critical уязвимости в цепочке Vite/launch-editor
- Пользователь выполнил read-only `npm audit` в `QR_Sklad/web`.
- Отчёт: `vite 7.0.0 - 7.3.7`, severity critical. npm указал, что установленный уязвимый пакет расположен в `node_modules/vite`.
- npm перечислил advisory:
  - GHSA-4w7w-66w2-5vf9 — path traversal при обработке optimized deps .map;
  - GHSA-v2wj-q39q-566r — обход `server.fs.deny` с queries;
  - GHSA-p9ff-h696-f583 — arbitrary file read через Vite dev server WebSocket;
  - GHSA-9jrq-w75r-8gcw — cross-origin script execution через custom middleware;
  - GHSA-rq7h-c2jc-7f22 — доступ к файлам вне `server.fs.allow` при определённых совпадениях путей на non-Windows;
  - GHSA-fx2h-pf6j-xcff — обход `server.fs.deny` через Windows alternate paths;
  - GHSA-p4f5-76q4-ffq7 — remote code execution при сетевой экспозиции dev server;
  - также перечислены launch-editor Windows advisories: GHSA-v6wh-96g9-6wx3, GHSA-698v-4r3x-3vcv, GHSA-r825-w8mm-5pxw, GHSA-587h-7wmj-h5pm.
- npm сообщил, что исправление требует `vite@7.3.8`, которое находится вне текущего заявленного dependency range; npm предлагает `npm audit fix --force`. НИ В КОЕМ СЛУЧАЕ не выполнять force fix без отдельного анализа и явного разрешения.
- Контекст: Vite — dev/build tooling, а не React runtime/business backend. Большинство перечисленных Vite advisories связаны с dev server / filesystem / middleware и условиями его эксплуатации; это не доказывает компрометацию production. Тем не менее критический audit finding нельзя игнорировать. Не запускать Vite dev server, особенно с сетевой экспозицией, до устранения/оценки. Dev script host 127.0.0.1, но это не снимает необходимость исправления.
- Текущая известная версия из ранее прочитанного package.json: Vite 7.1.12; необходимо отдельно read-only подтвердить exact installed version, direct/transitive dependency tree и declared range, не печатая secrets.
- Не менять package.json/package-lock.json и не запускать npm audit fix/npm update без отдельного scope approval. Возможный план — исследовать безопасный совместимый диапазон и changelog Vite/launch-editor, затем предложить минимальное явное изменение dependency range и lockfile отдельным PR/commit после согласования. Не обновлять force blindly.
- Следующие безопасные read-only проверки (после отдельного разрешения пользователя, если операция выходит за ранее согласованный scope):
  `npm ls vite launch-editor --all`
  `node -p "require('./node_modules/vite/package.json').version"`
  `node -p "require('./package.json').devDependencies.vite"`
  `npm audit --json` не требуется повторять, если уже получен полный отчёт.
- npm audit был диагностическим и не должен менять package files; ранее подтверждены чистый git status, неизменность package.json/package-lock.json и наличие node_modules.
- Typecheck/build/tests/dev server/staging/production не выполнялись.


## 2026-12-17 — Уточнено дерево установленных frontend-зависимостей
- Пользователь выполнил `npm ls vite launch-editor --all` в `QR_Sklad/web`.
- Дерево:
  - `qr-sklad-web@0.1.0`
  - `@vitejs/plugin-react@5.0.4` → `vite@7.1.12 deduped`
  - прямой `vite@7.1.12`
- `launch-editor` как отдельный установленный пакет в выводе дерева не присутствует.
- Прямая проверка `node -p "require('./node_modules/vite/package.json').version"` подтвердила установленный Vite `7.1.12`.
- Таким образом, найденная npm audit critical issue действительно относится к фактически установленному Vite 7.1.12 (в диапазоне 7.0.0–7.3.7, указанном npm audit). Не делать вывод, что каждый перечисленный advisory одинаково применим к конкретной конфигурации.
- `launch-editor` advisories перечислены в отчёте npm audit, но команда npm ls не показала launch-editor в дереве; его наличие/путь следует уточнять только если понадобится отдельный анализ audit metadata. Не заявлять, что launch-editor установлен.
- Изменений package.json/package-lock.json не производили; никаких исправлений/обновлений не выполняли.
- Следующий шаг: перед изменением зависимостей проверить официальные GitHub Security Advisories и официальные Vite release notes/changelog по версиям, диапазонам и исправлению. Сопоставить с текущими версиями `vite@7.1.12`, `@vitejs/plugin-react@5.0.4`, Node 22.14.0. Не полагаться только на обобщённый вывод npm audit и не выполнять `npm audit fix --force`.
- Возможная безопасная remediation требует определить, какая версия Vite содержит исправления всех применимых advisories, проверить совместимость plugin-react/Node, затем предложить минимальное согласованное изменение manifest+lockfile на отдельной ветке/коммите. До отдельного явного разрешения package files не менять.


## 2026-12-17 — Проверка официального critical advisory Vite и возможного исправления
- По официальной странице GitHub Security Advisory GHSA-p4f5-76q4-ffq7 (CVE-2026-140097):
  - затронуты Vite >=7.0.0 и <=7.3.7;
  - исправленная версия ветки 7.x — 7.3.8;
  - critical RCE требует, чтобы приложение явно выставляло Vite dev server в сеть через `--host` или `server.host`; это указано upstream advisory.
  - официальный источник: https://github.com/vitejs/vite/security/advisories/GHSA-p4f5-76q4-ffq7
- В проекте ранее проверен package.json script: `dev: vite --host 127.0.0.1`; Vite config также должен быть повторно просмотрен при необходимости. Привязка к loopback ограничивает сетевую экспозицию именно через этот script; не следует заявлять, что это устраняет все Vite advisories или все риски.
- Официальный release tag Vite v7.3.8 опубликован upstream 9 Nov 2026: https://github.com/vitejs/vite/releases/tag/v7.3.8
- GitHub advisory указывает patched Vite 7.3.8. npm audit сообщил fix available через Vite 7.3.8, вне текущего заявленного dependency range. Это согласуется с официальным advisory.
- Установленный Vite сейчас 7.1.12; он находится в затронутом диапазоне.
- Установленный `@vitejs/plugin-react@5.0.4`; официальный changelog версии 5.0.4 показывает её релиз 27 Sep 2025, но доступный текущий metadata search не подтвердил историческую peer range для именно 5.0.4. Не утверждать compatibility без чтения фактического package metadata/peerDependencies.
- Рекомендуемое направление: минимальное обновление Vite в пределах major 7 до 7.3.8 (или более позднего проверенного патча 7.x, если есть дополнительные advisories на дату изменения), без перехода на Vite 8 и без обновления React/plugin-react без необходимости. Перед записью проверить peerDependencies plugin-react 5.0.4, engines, Node 22.14.0 и полный audit report.
- Это только рекомендация/план; package.json/package-lock.json пока не менялись. npm audit fix --force не запускался. Нужны отдельное явное разрешение пользователя и изменение на test branch/отдельном коммите, затем npm ci, повторный npm audit, typecheck/build (последние — отдельное разрешение).
- Текущий риск: не запускать Vite dev server до обновления и повторной оценки. При этом dev script loopback-only снижает удалённую доступность, но не является заменой патча.


## 2026-12-17 — Пользователь разрешил точечное обновление Vite на тестовой ветке; production rollout остаётся отдельным этапом

### Разрешённый scope
- Пользователь явно согласовал исправление Vite в frontend на тестовой ветке:
  - обновить Vite с установленной версии 7.1.12 до 7.3.8;
  - разрешено изменить только `QR_Sklad/web/package.json` и `QR_Sklad/web/package-lock.json`;
  - цель — устранить подтверждённый npm audit critical finding;
  - только test VM / integration branch, никаких production изменений.
- Разрешение НЕ распространяется на:
  - обновление React, React DOM, @vitejs/plugin-react, TypeScript, Node.js/npm или любых других прямых зависимостей без отдельного согласования;
  - переход на Vite 8 или другую major-ветку;
  - `npm audit fix --force`, `npm update`, массовое обновление зависимостей;
  - изменения бизнес-логики, backend, API, схемы БД, миграций, конфигурации production;
  - запуск build/typecheck/tests/dev server — это отдельные операции и требуют отдельного явного согласования;
  - merge PR #14, deployment или любые действия на Server #1.
- Перед изменением проверить совместимость фактических `@vitejs/plugin-react@5.0.4` с Vite 7.3.8 по peerDependencies/engines официальным npm metadata; также проверить Node 22.14.0 и package metadata. Если peer range несовместим или возникает неоднозначность — остановиться и сообщить, не обновлять plugin-react без нового разрешения.
- Проверить текущую чистоту Git и ветку перед изменением. Локальная ветка ранее была синхронизирована до `f08a88c480a4c7496134c38beffe959e40ddc881`; после prompt-only updates может отставать. Сначала fetch, inspect ahead/behind, только fast-forward если clean и строго behind. Никакого reset/clean/rebase/force push.
- Выполнить точечное обновление Vite, предпочтительно явной командой с точной версией, которая меняет manifest и lockfile, например `npm install --save-dev --save-exact vite@7.3.8`, только после проверки совместимости и только в каталоге web. Не использовать `npm audit fix --force`.
- После изменения проверить diff: должны измениться только `QR_Sklad/web/package.json` и `QR_Sklad/web/package-lock.json`; убедиться, что vite ровно 7.3.8, plugin-react остался 5.0.4, остальные зависимости не изменились неожиданно. Выполнить `npm ls vite @vitejs/plugin-react --all` и `npm audit` как post-update validation только в рамках цели устранения audit; не запускать build/tests.
- Если npm install затронет другие пакеты неожиданно, остановиться и не коммитить; проанализировать diff, не откатывать автоматическими destructive командами.
- Изменения сохранить отдельным commit на integration branch только после review diff и явного согласования коммита/push. Deploy key на VM read-only, поэтому push с VM не выполнять; изменение через GitHub connector/PR workflow после отдельного решения либо подготовить patch instructions. Не использовать production credentials.

### Разъяснение о Server #1 (production)
- Пользователь спросил, будут ли аналогичные исправления когда-нибудь выполняться на первом сервере. Ответ: да, если после тестирования будет подтверждено, что релиз готов и соответствующее исправление требуется production; но не сейчас и не автоматически.
- Server #1 — действующий production, а не staging. Текущие действия ограничены test VM.
- Перенос исправления в production должен быть отдельным управляемым релизом: проверить source commit/PR и артефакт; staging validation на отдельной staging-среде/БД; backup/restore readiness и rollback plan; оценить frontend delivery (если production реально обслуживает этот frontend); согласовать maintenance/cutover window; получить отдельное явное разрешение пользователя на production deployment; только затем планировать конкретные команды.
- Не копировать изменения вручную на production и не обновлять там npm/Vite/node_modules до релизного согласования. Не запускать production migrations, не перезапускать API, не менять systemd/Nginx/firewall/DB.
- Важно: Vite — build/dev dependency. В production обычно разворачивается собранный frontend artifact, а не Vite dev server. Поэтому сначала выяснить, как именно frontend сейчас доставляется на Server #1 и существует ли он там вообще; не предполагать, что обновление Vite требует установки Vite на production. Само обновление dev/build dependency не означает автоматического изменения production runtime.
- Бизнес-логика QR-Склад заморожена. Обязательная формулировка остаётся: «Бизнес-логика QR-Склад считается функционально завершённой. Без отдельного согласования её архитектура, структура и бизнес-правила не меняются. Следующие работы направлены на стабилизацию, тестирование, безопасность, подготовку релиза и перенос на сервер».
- PR #14 остаётся OPEN, DRAFT, NOT MERGED; не сливать без отдельного разрешения.


## 2026-12-17 — Перед точечным Vite remediation: test VM clean and 9 commits behind
- Пользователь выполнил fetch integration branch на Ubuntu test VM.
- Fetch успешно обновил remote-tracking ref с `f08a88c` до `dab32a9`.
- `git status --short --branch` показал только чистую tracking-строку и `[behind 9]`; локальных modified/untracked файлов не показано.
- `git rev-list --left-right --count HEAD...origin/integration/qr-sklad-operational-mvp-2026-12-13` вернул `0 9`: локальная ветка не ahead, строго отстаёт на 9 commits.
- Перед продолжением допустим только безопасный fast-forward: `git merge --ff-only origin/integration/qr-sklad-operational-mvp-2026-12-13`. После него проверить чистоту и HEAD. Если ошибка/конфликт — остановиться.
- После sync, в рамках уже выданного пользователем разрешения на точечное исправление Vite, сначала получить peerDependencies и engines установленного `@vitejs/plugin-react@5.0.4` (например, безопасно прочитать локальный package metadata), а также declared vite range из package.json. Убедиться, что Vite 7.3.8 совместим. Не менять plugin-react.
- Только если совместимость подтверждена, обновить ровно Vite до 7.3.8, изменив только `QR_Sklad/web/package.json` и `QR_Sklad/web/package-lock.json`. Не использовать `npm audit fix --force`; не запускать build/typecheck/tests/dev server.
- После обновления проверить diff и версии; повторить npm audit для подтверждения результата. Не делать push с test VM (deploy key read-only); согласовать/использовать GitHub workflow отдельно.


## 2026-12-17 — Test VM fast-forward synchronization
- On Ubuntu test VM, fetched origin branch integration/qr-sklad-operational-mvp-2026-12-13. Git reported the local checkout clean and strictly behind by 9 commits (left/right count 0 9).
- Executed git merge --ff-only origin/integration/qr-sklad-operational-mvp-2026-12-13 successfully. Fast-forward moved local HEAD from f08a88c to dab32a9; the only changed path in the merge summary was Sklad_Proekt/Promt_dlya_novogo_chata_QR_Sklad.md (+151 lines).
- No reset, rebase, force operation, application source modification, or production action was performed.
- Next authorized step remains read-only npm metadata compatibility check in QR_Sklad/web:
  npm view @vitejs/plugin-react@5.0.4 peerDependencies --json
  npm view vite@7.3.8 engines --json
- If compatibility supports the existing @vitejs/plugin-react 5.0.4 and Node 22.14.0, the previously approved narrowly scoped Vite 7.3.8 update may proceed on this test VM/integration branch only, modifying only QR_Sklad/web/package.json and package-lock.json. If peer compatibility is unclear or incompatible, stop and ask; do not change plugin-react.


## 2026-12-17 — Vite 7.3.8 compatibility metadata verified
- On Ubuntu test VM, read-only npm metadata query returned @vitejs/plugin-react@5.0.4 peer dependency range: vite ^4.2.0 || ^5.0.0 || ^6.0.0 || ^7.0.0. This includes Vite 7.3.8.
- Vite@7.3.8 engines metadata: node ^20.19.0 || >=22.12.0. Test VM Node.js is v22.14.0, which satisfies the requirement.
- Compatibility check passed. User's prior explicit authorization for the exact Vite-only update remains applicable: npm install --save-dev --save-exact vite@7.3.8 in QR_Sklad/web on the test VM/integration branch only.
- Do not update @vitejs/plugin-react, React, Node/npm, or any other dependency. After install, inspect git diff and verify only package.json and package-lock.json changed; verify Vite exactly 7.3.8 and plugin-react remains 5.0.4; run npm ls vite @vitejs/plugin-react --all and npm audit. No build/typecheck/tests/dev server without separate approval. No production changes.


## 2026-12-17 — Vite 7.3.8 installed on test VM
- On Ubuntu test VM in QR_Sklad/web, the explicitly authorized command npm install --save-dev --save-exact vite@7.3.8 completed successfully.
- npm reported: changed 3 packages; audited 70 packages; found 0 vulnerabilities.
- This is the install-time audit result, not yet the separately requested post-update audit/verification.
- Pending verification: inspect git status and full diff to confirm only QR_Sklad/web/package.json and QR_Sklad/web/package-lock.json changed; verify Vite exactly 7.3.8 and @vitejs/plugin-react remains 5.0.4; run npm ls vite @vitejs/plugin-react --all and npm audit.
- Do not commit/push yet. Do not run build/typecheck/tests/dev server without separate explicit approval. No production changes.


## 2026-12-17 — Initial diff review after Vite update
- User ran git status --short from repository root. Exactly two modified paths were reported: QR_Sklad/web/package-lock.json and QR_Sklad/web/package.json; no other modified/untracked paths appeared in that output.
- The displayed package-lock diff confirms the direct Vite lock entry changed from 7.1.12 to 7.3.8 and shows transitive esbuild platform packages moving from 0.25.12 to 0.28.2. The diff output was interrupted/suspended by the shell pager ("Stopped git diff"), so the complete lockfile change set has not yet been reviewed.
- Next check requested: from QR_Sklad/web, print installed Vite and @vitejs/plugin-react versions and run npm ls vite @vitejs/plugin-react --all. Then run npm audit and inspect complete diff without pager (git --no-pager diff) to confirm scope. Keep changes limited to package.json/package-lock.json. Do not commit/push, build, typecheck, test, start dev server, or touch production without separate authorization.


## 2026-12-17 — Version-check command error, no dependency change
- User attempted to inspect installed package versions with a Node require() expression, but the expression contained a typo ("vitn") and attempted require('@vitejs/plugin-react/package.json').
- Node v22.14.0 returned ERR_PACKAGE_PATH_NOT_EXPORTED because @vitejs/plugin-react does not export its package.json subpath. Since commands were chained with &&, npm ls did not execute.
- This is a verification-command issue, not evidence of an installation failure or dependency modification.
- Next action: run npm ls vite @vitejs/plugin-react --all from QR_Sklad/web. Do not directly require the plugin package.json subpath. Then run npm audit and inspect the complete diff using git --no-pager diff from repository root. Keep the two-file scope; no commit/push or build/test/dev server without explicit approval; no production changes.


## 2026-12-17 — Installed dependency tree verified
- User ran npm ls vite @vitejs/plugin-react --all from QR_Sklad/web.
- Output confirms direct vite@7.3.8 and @vitejs/plugin-react@5.0.4, with the plugin resolving to vite@7.3.8 deduped. No duplicate/conflicting Vite version is shown in this tree.
- Remaining validation: run post-update npm audit; inspect complete diff with git --no-pager diff and ensure only package.json/package-lock.json changed; then decide next steps. No build/typecheck/tests/dev server, commit/push, or production action without separate explicit approval.


## 2026-12-17 — Post-update npm audit clean
- User ran npm audit from QR_Sklad/web after installing Vite 7.3.8.
- Result: "found 0 vulnerabilities".
- Together with the verified npm ls tree (vite@7.3.8; @vitejs/plugin-react@5.0.4 using vite@7.3.8 deduped), the dependency update and audit checks are successful so far.
- Still pending: inspect complete diff without pager from repository root using git --no-pager diff -- QR_Sklad/web/package.json QR_Sklad/web/package-lock.json and verify git status --short lists only those two intended files. Review all lockfile changes, not just the initial excerpt.
- Do not commit/push, run build/typecheck/tests/dev server, or make production changes without separate explicit authorization.


## 2026-12-17 — Full Vite update diff reviewed
- User reran git status --short and git --no-pager diff from repository root.
- git status reports exactly two modified files and no other paths: QR_Sklad/web/package-lock.json and QR_Sklad/web/package.json.
- package.json changes only the exact devDependency Vite version from 7.1.12 to 7.3.8. Other declared dependencies, including @vitejs/plugin-react 5.0.4 and React 19.2.0, are unchanged.
- package-lock.json changes the root Vite version to 7.3.8, the Vite package entry to 7.3.8, and Vite's esbuild dependency range from ^0.25.0 to ^0.27.0 || ^0.28.0. The resolved esbuild package and its platform-specific optional packages move from 0.25.12 to 0.28.2, consistent with Vite 7.3.8's dependency range. No unrelated package names or application source files appear in the supplied full diff.
- Verified earlier: npm ls shows vite@7.3.8 and @vitejs/plugin-react@5.0.4 with Vite deduped; post-update npm audit reports "found 0 vulnerabilities".
- Dependency remediation scope is complete on test VM at working-tree level. Changes remain uncommitted and local; do not push or merge PR #14. No build, typecheck, test suite, or dev server has been run. Ask for separate explicit authorization before any of those validation activities. Production remains untouched; any future release to Server #1 requires separate approval.


## 2026-12-17 — Current stage summary
- Current stage: frontend dependency stabilization on the isolated Ubuntu test VM.
- Completed: exact Vite update from 7.1.12 to 7.3.8; compatibility of @vitejs/plugin-react 5.0.4 and Node 22.14.0 verified; npm dependency tree verified; npm audit reports 0 vulnerabilities; full diff confirms only QR_Sklad/web/package.json and QR_Sklad/web/package-lock.json changed, with esbuild transitive updates consistent with Vite 7.3.8.
- Not yet done: npm run build (which includes TypeScript typecheck), separate tests, staging deployment, release/production deployment.
- Working-tree changes remain uncommitted on test VM. PR #14 remains OPEN and DRAFT, NOT MERGED. Production Server #1 remains untouched.
- Next proposed step: obtain explicit user approval to run npm run build on the test VM only. Do not assume approval from the status question.


## 2026-12-17 — Frontend build attempt: wrong working directory
- User approved running `npm run build` on the Ubuntu test VM.
- First attempt was run from `~/Project-Systems` instead of `~/Project-Systems/QR_Sklad/web`.
- npm returned ENOENT for `/home/qradmin/Project-Systems/package.json`; this is a working-directory error, not a project/build failure.
- Build, TypeScript check, public-file checks, and Vite compilation did not run. No project files were changed by this attempt; production remains untouched.
- Next step: on the Ubuntu test VM run `cd ~/Project-Systems/QR_Sklad/web && npm run build`, then capture the complete output. Approval covers this build command.


## 2026-12-17 — Frontend build, typecheck, and public checks PASSED
- On Ubuntu test VM, user ran the approved command from `~/Project-Systems/QR_Sklad/web`: `npm run build`.
- Script completed all stages successfully:
  - `npm run typecheck` → `tsc --noEmit` completed with no errors.
  - `npm run check:public` → `node --check public/sw.js` and JSON parsing of `public/manifest.webmanifest` completed with no errors.
  - Vite 7.3.8 production build completed: 36 modules transformed; outputs `dist/index.html` 0.62 kB (0.39 kB gzip), CSS 9.11 kB (2.67 kB gzip), JS 278.21 kB (79.01 kB gzip); build time 624 ms.
- This confirms frontend typecheck, public-file syntax/manifest checks, and static production compilation after the Vite update.
- It does not establish browser runtime behavior, API integration, E2E acceptance, deployment readiness, or production readiness.
- No deployment or production changes were performed. Existing package manifest/lockfile edits remain uncommitted unless separately verified; do not assume commit/push.
- Next step requires separate approval: decide whether to proceed with an explicitly scoped frontend runtime/browser smoke test on the isolated test VM. Do not start a dev server or tests without approval.


## 2026-12-17 — Vite Preview started on isolated test VM
- After user approval for frontend browser/runtime smoke test, user ran on Ubuntu test VM from `~/Project-Systems/QR_Sklad/web`:
  `npx vite preview --host 127.0.0.1 --port 4173 --strictPort`
- Vite Preview started successfully and reported `http://127.0.0.1:4173/`.
- Preview is bound to guest loopback only; it is not directly exposed to LAN/Internet.
- Preview process is currently running in user's terminal; do not assume it remains running after terminal closure.
- Next step: on Windows open a separate PowerShell window and establish SSH local port forward:
  `ssh -p 2222 -L 4173:127.0.0.1:4173 qradmin@127.0.0.1`
  Then browse to `http://127.0.0.1:4173/` on Windows and report visible behavior/screenshot.
- Browser verification has not yet occurred. No deployment or production changes.


## 2026-12-17 — Browser smoke test: unauthenticated login screen loads
- User established the SSH local port forward to the Ubuntu test VM and opened `http://127.0.0.1:4173/` in the Windows browser.
- Browser rendered the QR-Sklad login screen successfully:
  - Header `СИСТЕМА УЧЁТА`, title `QR-Склад`.
  - Login and password fields and `Войти` control are visible.
  - Notice says session is stored only in the memory of this tab and requires login again after refresh.
  - Footer displays `QR-Склад · v0.9.0`.
- This verifies static production bundle delivery and initial unauthenticated UI rendering through the loopback-only Vite Preview tunnel.
- It does NOT verify successful authentication, API connectivity, post-login screens, authorization, data operations, or end-to-end behavior.
- Do not request or accept passwords, tokens, cookies, or session data in chat. If a dedicated test account exists, user may enter credentials locally in the test browser; no production credentials or real warehouse data.
- Preview server and SSH tunnel may still be running in user terminals; do not assume they remain active.
- Production remains untouched; no deployment performed.
- Next step: only if a dedicated non-production test account and non-production API/backend are confirmed, user can test login locally and report non-sensitive outcome (success/error text with secrets redacted). Otherwise stop at the successful unauthenticated UI smoke test.


## 2026-12-17 — Authentication/API browser test blocked: no test account or test data
- User confirmed there is no separate non-production test account / test data available.
- Do not attempt login with production credentials, create accounts, alter roles, seed data, or connect the frontend to production API/DB.
- Authentication, API connectivity, post-login screens, authorization, and data operations remain unverified.
- Current verified frontend scope remains: dependency stabilization (Vite 7.3.8, npm audit 0), successful `npm run build` (TypeScript, public checks, Vite build), and unauthenticated login page rendering through Vite Preview over loopback SSH tunnel.
- Stop interactive login testing until a separately approved isolated test environment, test API/DB, and dedicated test identity are provisioned/confirmed.
- Safe next work may be limited to read-only review of frontend API configuration and test-environment readiness; do not create infrastructure, accounts, credentials, DBs, or modify production without explicit separate approval.


## 2026-12-17 — Next approved-scope proposal: read-only frontend API configuration audit
- Following successful frontend build and unauthenticated browser render, user asked what comes next.
- Proposed next step is a read-only inspection of frontend API routing/configuration and test-contour readiness.
- Scope is limited to reviewing `QR_Sklad/web/vite.config.ts`, `QR_Sklad/web/src/api.ts`, and relevant environment-variable names / API paths; do not reveal or request secret values.
- No file edits, account creation, test data seeding, API/DB provisioning, deployment, or production connection changes are authorized by this proposal.
- Dedicated non-production test account and test data do not exist; authentication and API workflow testing remain blocked until an isolated test backend and dedicated test identity are separately approved and available.


## 2026-12-17 — Detailed operator handoff: keep Vite Preview terminal open; open a second SSH terminal
### Current interactive state
- User has Vite Preview running in an Ubuntu test-VM terminal from `~/Project-Systems/QR_Sklad/web`:
  `npx vite preview --host 127.0.0.1 --port 4173 --strictPort`
- It printed:
  `Local: http://127.0.0.1:4173/`
  and `press h + enter to show help`.
- This is normal foreground-server output, not a command prompt. That terminal is occupied by the Preview process and must remain open while browser testing is needed.
- User reported the Preview output remains visible and asked how to connect in a new terminal. They were confused by PowerShell vs Ubuntu terminal.
### How to open a second shell
- The existing VM is reached from Windows over VirtualBox SSH port forwarding: host `127.0.0.1:2222` → guest TCP 22.
- To get a second independent Ubuntu shell, open a NEW Windows PowerShell window (not the existing one holding the SSH tunnel, and not the Ubuntu VM console) and run:
  `ssh -p 2222 qradmin@127.0.0.1`
- This starts a separate SSH session to the same Ubuntu test VM. After successful login the prompt should resemble `qradmin@qr-sklad-test:~$`.
- Do NOT use `-L 4173:...` for this second shell; that option is only needed for the browser tunnel. If the browser tunnel is already running in another PowerShell window, leave it open too.
- In the newly connected shell run the read-only audit command from the web directory:
  `cd ~/Project-Systems/QR_Sklad/web && printf '\\n--- VITE CONFIG ---\\n' && sed -n '1,220p' vite.config.ts && printf '\\n--- API CONFIG REFERENCES ---\\n' && grep -nEi 'baseURL|baseUrl|import\\.meta\\.env|fetch\\(|axios|/v1|localhost|127\\.0\\.0\\.1' src/api.ts`
- Command only reads `vite.config.ts` and selected references in `src/api.ts`; it does not modify files, start services, or connect to production. Redact any secret values before sharing output.
### Current project status
- Frontend dependency stabilization on isolated Ubuntu test VM: Vite exact 7.3.8; @vitejs/plugin-react 5.0.4 peer range includes Vite 7; Node 22.14.0 compatible.
- `npm audit`: 0 vulnerabilities after Vite update.
- Working tree had only `QR_Sklad/web/package.json` and `package-lock.json` modified for the approved Vite upgrade; no commit/push was authorized. Verify status before any later git operation.
- `npm run build` succeeded: TypeScript `tsc --noEmit`, Service Worker syntax check, manifest JSON parse, Vite build; 36 modules; JS 278.21 kB (79.01 kB gzip), CSS 9.11 kB (2.67 kB gzip), HTML 0.62 kB (0.39 kB gzip); build time 624 ms.
- Vite Preview serves built frontend at guest loopback `127.0.0.1:4173`; user established SSH local forwarding from Windows and browser rendered the unauthenticated QR-Склад login screen, version v0.9.0.
- No dedicated non-production test account or test data exist. Do not attempt authentication with production credentials; no secrets should be shared in chat.
- API connectivity, authentication, post-login UI, authorization, data workflows, E2E, and deployment readiness remain unverified.
- Production server and database have not been changed. PR #14 remains OPEN/DRAFT/NOT MERGED; do not merge without explicit approval.
### Next action boundaries
- Immediate next step is the read-only frontend API configuration audit described above.
- Do not stop Preview until user is done with browser inspection; do not start another Preview instance on the same port.
- Do not create test infrastructure/accounts/data, connect to production API, modify business logic/schema/migrations, deploy, commit, push, or merge without separate explicit approval.


## 2026-12-17 — Read-only Vite configuration audit result
- User inspected `QR_Sklad/web/vite.config.ts` from the second SSH shell on Ubuntu test VM.
- Confirmed config:
  - `loadEnv(mode, ".", "QR_SKLAD_")` loads variables with prefix `QR_SKLAD_`.
  - Vite dev server binds `127.0.0.1`, port `5173`, `strictPort: true`.
  - Dev-server proxy maps `/v1` to `env.QR_SKLAD_API_PROXY_TARGET || "http://127.0.0.1:8000"`, with `changeOrigin: true`.
  - Build uses `sourcemap: false`, `outDir: "dist"`, `emptyOutDir: true`.
- Important distinction: this `server.proxy` applies to Vite's development server, not automatically to the static production bundle served by `vite preview`. Preview browser smoke test only established that the login UI loads; it did not prove API proxying/connectivity.
- No environment variable values, credentials, or secrets were displayed or requested.
- Next read-only step: inspect `src/api.ts` to understand API request paths, fetch behavior, auth/session handling, and error handling. Avoid printing secret values or environment files.
- No files modified on test VM; no production access or changes.


## 2026-12-17 — Read-only API client audit: src/api.ts (first 260 lines)
- User displayed `QR_Sklad/web/src/api.ts` lines 1–260 from Ubuntu test VM. The output ends partway through `PurchaseRequestSummary`; file remainder has not yet been inspected.
- API request helper:
  - Uses relative fetch paths (no explicit API base URL in the shown code).
  - Sets `Accept: application/json`; sets JSON content type when a body exists.
  - Adds `Authorization: Bearer <token>` when token supplied.
  - Uses `credentials: "same-origin"` and `cache: "no-store"`.
  - Parses JSON response, throws `ApiError` on non-2xx with response message or HTTP status.
- Auth functions shown:
  - `POST /v1/auth/login` with login/password.
  - `GET /v1/auth/me` with Bearer token.
  - `POST /v1/auth/logout` with Bearer token.
- Read endpoints shown include stock, admin users, inventory, reservation, custody, and transfer list/detail reads.
- State-changing functions shown include stock receipt, reservation creation/release/fulfil, inventory start/count/review/post, custody create/return, transfer dispatch/receive/cancel/reverse. They use a shared command helper adding `Idempotency-Key: crypto.randomUUID()`.
- This code inspection does not prove backend authorization, idempotency enforcement, or API connectivity; those remain unverified. Do not invoke any write endpoints during this audit.
- Vite `server.proxy` in `vite.config.ts` only applies to the Vite development server. It does not configure a proxy for the static bundle served by `vite preview`. Since the client uses relative `/v1` paths, preview API calls would be sent to the preview origin unless a separate same-origin reverse proxy/API route exists. Do not infer a working API connection from the login page render.
- No secrets were displayed or requested. No files changed on the VM; production remains untouched.
- Next read-only step: inspect the rest of `src/api.ts` (e.g. `sed -n '261,520p' src/api.ts`) to complete the endpoint inventory. Then, if useful, inspect where token state is held in frontend source without printing any live token values.


## 2026-12-17 — Read-only API client audit completed through src/api.ts line 520
- User inspected `QR_Sklad/web/src/api.ts` lines 261–520. This completes the previously inspected lines 1–260 for the currently observed file range.
- Additional read endpoints identified:
  - Purchase requests: list/detail.
  - Suppliers: list.
  - Purchase orders: list/detail.
  - Purchase claims: list.
  - Projects: list/detail.
  - Project plan versions: detail.
  - BOM versions: detail.
- Additional state-changing command endpoints identified:
  - Supplier creation.
  - Purchase request create/add line/submit/review.
  - Purchase order create/approve and receipt recording.
  - Purchase claim resolution.
  - Project create; plan version create/add item/submit/technical review/approve.
  - BOM version create/add line/submit/technical review/approve.
- All shown state-changing operations use the shared `command()` helper and attach a generated `Idempotency-Key`; this is a client-side request header and does not by itself prove server-side enforcement.
- Combined with lines 1–260, frontend API surface includes auth, stock, admin users, inventory, reservations, custody, transfers, procurement, projects, plans, and BOM.
- This was static source inspection only. No endpoint was called; no test or production data was accessed or changed.
- User confirmed no dedicated non-production test account/data. Do not test login or invoke any write operation against production. No business logic, API contract, schema, or migration changes are in scope.
- Current safe next action: read-only inspection of frontend token/session storage and API call sites, without printing token values, or prepare a test-contour requirements list. Actual authenticated/API workflow tests remain blocked until a dedicated isolated backend, disposable DB, and test identity are separately provisioned and approved.


## 2026-12-17 — Остановка frontend smoke-check и вывод по сессии
- Пользователь сообщил результат read-only grep в test VM из `~/Project-Systems/QR_Sklad/web`:
  `grep -RniE 'access_token|localStorage|sessionStorage|useState.*token|logout(' src --include='*.ts' --include='*.tsx'`
- Найдены обращения к `access_token` в `src/api.ts` и `src/App.tsx`: token передаётся в `getCurrentUser`, загрузку начальных данных, чтение stock/users, logout и Operations/ProjectsPanel. В выведенном результате нет совпадений `localStorage` или `sessionStorage`.
- Это предварительно указывает, что frontend хранит token в runtime-состоянии React, но точное подтверждение модели хранения требует чтения соответствующего участка `App.tsx`; на текущем этапе не продолжать проверку, пользователь попросил остановиться.
- При попытке submit login через Vite Preview в тестовой VM возникло `vite proxy error: /v1/auth/login — connect ECONNREFUSED 127.0.0.1:8000`. Причина согласуется с отсутствием backend API на тестовой VM; кроме того, Vite proxy из `server.proxy` действует на dev server, не автоматически на Preview. Не считать это дефектом auth backend или успешной/неуспешной проверкой авторизации.
- Пользователь явно остановил работу на текущем этапе: никаких новых команд, сервисов или тестов не запускать до нового запроса.
- Итог: frontend dependency/security/build/typecheck/public-file checks успешны; Vite Preview поднят и login page отображается через SSH tunnel; API/auth/post-login/data flows/E2E не проверены. Production QR-Склад не изменялся.
- Безопасный дальнейший этап при возобновлении — отдельно согласовать и подготовить изолированный test backend и тестовую identity; не использовать production credentials/данные. Не запускать API, не менять production и не выполнять commit/push/merge без отдельного разрешения.


## 2026-12-17 — Проверка наличия backend на test VM
- Пользователь выполнил read-only команду в Ubuntu test VM:
  `cd ~/Project-Systems && ls -la Sklad_Proekt/backend`
- Каталог backend существует: содержит `alembic/`, `app/`, `tests/`, `requirements.txt` (110 bytes). На этой VM ранее frontend расположен в `QR_Sklad/web`; backend-каталог в `Sklad_Proekt/backend` есть, но зависимости, DB/config readiness и запуск API не проверены.
- Не запускать backend, не создавать/мигрировать БД, не использовать production env/secrets или реальные складские данные. Следующий разрешённый шаг — read-only инвентаризация requirements и имён конфигурационных файлов/переменных без отображения значений секретов; затем отдельно согласовать тестовый DB и запуск.
- Пользователь продолжает этап подготовки тестового окружения; production остаётся неприкосновенным, бизнес-логика заморожена, PR #14 OPEN/DRAFT/NOT MERGED.


## 2026-12-17 — Backend requirements/config inventory на test VM
- Пользователь прочитал `Sklad_Proekt/backend/requirements.txt`: FastAPI 0.168.0, Uvicorn 0.56.0, SQLAlchemy 2.1.10, Alembic 1.20.1, psycopg 3.3.10, pydantic-settings 2.16.4.
- `find . -maxdepth 2` не обнаружил файлы `.env*`, `*config*` или `alembic.ini` в backend. Это не доказывает отсутствие runtime-конфигурации: она может быть в коде/переменных окружения или глубже.
- Зависимости не устанавливались, API не запускался, БД не создавалась и миграции не выполнялись.
- Следующий безопасный шаг: проверить наличие venv и найти только названия/места использования настроек подключения и конфигурационных классов в source; не выводить значения env/DSN/secrets.
- Production не трогать; бизнес-логика заморожена; PR #14 OPEN/DRAFT/NOT MERGED.


## 2026-12-17 — Python venv и settings wiring на test VM
- `find . -maxdepth 4 -type d (venv/.venv)` в checkout не обнаружил виртуальное окружение.
- Source grep показал: настройки реализованы в `Sklad_Proekt/backend/app/core/config.py` через Pydantic Settings; свойство `database_url` в config.py; SQLAlchemy engine создаётся в `app/db/session.py`; Alembic `alembic/env.py` использует settings.database_url.
- Поиск по исходникам не выводил значения настроек/секретов. Python зависимости не установлены, backend не запускался, БД/миграции не трогались.
- Следующий шаг — read-only просмотр безопасных фрагментов config.py/session.py: только имена полей, источник env и типы/маскированные defaults; не выводить значения паролей, DSN, токенов или ключей. После понимания конфигурационного контракта отдельно согласовать создание изолированного test DB/venv.
- Production не трогать; бизнес-логика заморожена; PR #14 OPEN/DRAFT/NOT MERGED.


## 2026-12-17 — Backend Settings и SQLAlchemy session review на test VM
- Пользователь показал source `Sklad_Proekt/backend/app/core/config.py` и `app/db/session.py`.
- Settings использует Pydantic BaseSettings, env_file=`PROJECT_ROOT / ".env"`, UTF-8, case_sensitive=False, extra="ignore". `PROJECT_ROOT = Path(__file__).resolve().parents[3]`; для backend source это root `Sklad_Proekt`, поэтому ожидаемый env file — `Sklad_Proekt/.env` (а не backend/.env).
- Config fields: db_host default 127.0.0.1, db_port default 5432, db_name default qr_sklad, db_user default qr_sklad_app; db_password обязательный SecretStr. database_url строится SQLAlchemy URL с driver postgresql+psycopg. Значения секретов в выводе не было.
- `app/db/session.py` создаёт SQLAlchemy engine из settings.database_url с pool_pre_ping=True и SessionLocal; это source inspection, не запуск/подключение.
- Следующий безопасный шаг: проверить только наличие `Sklad_Proekt/.env` и `backend/.env` (не читать их содержимое), версию Python и git status. Не создавать/редактировать env, не ставить зависимости и не подключаться к БД до согласования изолированной test DB.
- Production не трогать; бизнес-логика заморожена; PR #14 OPEN/DRAFT/NOT MERGED.


## 2026-12-17 — Расширенный backend inventory и текущая точка продолжения

### Test VM: backend configuration readiness
- Пользователь выполнил проверку наличия env-файлов без чтения содержимого:
  - `Sklad_Proekt/.env: ABSENT`
  - `Sklad_Proekt/backend/.env: ABSENT`
- Python на test VM: `Python 3.12.3`.
- `git status --short` в checkout `~/Project-Systems` показал только ранее ожидаемые незакоммиченные изменения frontend dependency update:
  - `M QR_Sklad/web/package-lock.json`
  - `M QR_Sklad/web/package.json`
  - Не откатывать, не очищать и не коммитить/пушить без отдельного согласования.
- Backend requirements фиксированы в `Sklad_Proekt/backend/requirements.txt`: FastAPI 0.168.0, Uvicorn 0.56.0, SQLAlchemy 2.1.10, Alembic 1.20.1, psycopg 3.3.10, pydantic-settings 2.16.4. В checkout venv/.venv не найдено. Не установлены/не проверены ли зависимости вне checkout — неизвестно.
- Backend source существует: `Sklad_Proekt/backend/app`, `alembic`, `tests`, `requirements.txt`; нет `alembic.ini` или файлов `.env*`/config* на проверенной глубине 2.
- `app/core/config.py`:
  - `PROJECT_ROOT = Path(__file__).resolve().parents[3]`, при расположении source в `Sklad_Proekt/backend/app/core/config.py` указывает на `Sklad_Proekt`.
  - Pydantic Settings: `env_file=PROJECT_ROOT / ".env"`, UTF-8, `case_sensitive=False`, `extra="ignore"`.
  - поля `db_host` default `127.0.0.1`, `db_port` default `5432`, `db_name` default `qr_sklad`, `db_user` default `qr_sklad_app`; `db_password: SecretStr` обязательный.
  - `database_url` собирается через SQLAlchemy `URL.create(drivername="postgresql+psycopg", ...)`; пароль source output не раскрывал.
  - `get_settings()` с `lru_cache`; module-level `settings = get_settings()`.
- `app/db/session.py`: module-level `create_engine(settings.database_url, pool_pre_ping=True)`, `SessionLocal` с autoflush=False/expire_on_commit=False, dependency `get_db()` создаёт/закрывает Session. Source inspection не запускал приложение и не подключался к DB.
- Так как `Sklad_Proekt/.env` отсутствует и db_password обязателен, backend без отдельно созданной безопасной test-конфигурации, вероятно, не стартует. Не создавать .env с production credentials и не использовать production DB.
- Рекомендованный следующий этап только после явного согласования конкретного изменения: подготовить isolated test DB/role и локальный test env с dummy/отдельными test credentials, затем venv и установку requirements, далее миграции только в disposable test DB и API smoke. Перед этим выяснить, доступен ли PostgreSQL на test VM и убедиться, что DB target изолирован. Не подключаться к production.
- В последнем текущем результате пользователь попросил «сделай промпт еще подробнее»: данная запись расширяет universal prompt фактическими результатами и безопасной точкой продолжения.

### Project guardrails/current status reminder
- QR-Склад business logic frozen: «Бизнес-логика QR-Склад считается функционально завершённой. Без отдельного согласования её архитектура, структура и бизнес-правила не меняются. Следующие работы направлены на стабилизацию, тестирование, безопасность, подготовку релиза и перенос на сервер».
- Production is not staging; no production DB/service/config/network/migration/deployment actions without separate explicit approval.
- PR #14 OPEN, DRAFT, NOT MERGED; no merge without explicit authorization.
- No secrets: do not ask user to paste .env values, passwords, tokens, private keys, DSNs, or real inventory data.
- No commit/push/reset/clean/rebase/force push unless separately authorized. VM GitHub deploy key is read-only.
- Current test VM checkout branch `integration/qr-sklad-operational-mvp-2026-12-13`; existing frontend package files are modified/uncommitted as noted above.
- Production historical service details and test VM SSH/network details remain as recorded in prior prompt sections; verify current state before any approved action.


## 2026-12-17 — Начало read-only проверки PostgreSQL на test VM
- Пользователь подтвердил продолжение следующего этапа: проверить наличие/состояние PostgreSQL только на Ubuntu test VM перед созданием отдельной тестовой БД.
- На этом шаге разрешены только read-only проверки пакета/бинарника, service status и listening port. Не устанавливать/не запускать/не перезапускать PostgreSQL, не создавать роли/БД, не выполнять SQL или миграции.
- Production-сервер не использовать и не трогать.


## 2026-12-17 — PostgreSQL read-only check на test VM
- Пользователь выполнил `dpkg -l | grep -E '^ii\s+postgresql' || true`: вывода нет, установленный PostgreSQL package по этому фильтру не обнаружен.
- `systemctl status postgresql --no-pager 2>&1 | head -15` вернул `Unit postgresql.service could not be found.`
- Предварительный вывод: PostgreSQL server package/service на test VM, вероятно, отсутствует. Это не проверка всех возможных контейнеров/нестандартных установок, но Docker/Podman ранее не обнаружены на production; состояние их на test VM здесь ещё не установлено.
- Ничего не установлено/запущено, БД/роли не созданы, SQL/migrations не выполнялись.
- Следующий шаг — read-only проверить бинарники/клиент, слушающие порты 5432/8000 и наличие Docker/Podman на test VM. После этого подготовить предложение по изолированной test DB и запросить отдельное подтверждение перед установкой PostgreSQL/созданием БД.
- Production не трогать; бизнес-логика заморожена; PR #14 OPEN/DRAFT/NOT MERGED.


## 2026-12-17 — Test VM PostgreSQL availability check
- User ran checks on isolated Ubuntu test VM `qr-sklad-test`, checkout `~/Project-Systems`.
- `dpkg -l | grep -E '^ii\s+postgresql'` returned no installed PostgreSQL packages.
- `systemctl status postgresql` returned `Unit postgresql.service could not be found.`
- `command -v psql postgres pg_ctl docker podman` returned no paths: PostgreSQL client/server tools and Docker/Podman CLI not found in PATH.
- `ss -lnt` check for ports 5432 and 8000 found neither listening; output: `Ports 5432 and 8000 are not listening`.
- Test VM currently has no detected local PostgreSQL or backend API listener. No package install, service startup, DB creation, or backend launch has occurred.
- Safe next decision: if user agrees, install PostgreSQL only on isolated test VM, then create a dedicated disposable test DB and role using generated local-only credentials; do not reuse production credentials or inspect production DB. Before installation, confirm VM snapshot/space and check apt package availability; use explicit staged commands and avoid printing secrets.
- Preserve existing uncommitted frontend changes `QR_Sklad/web/package.json` and `QR_Sklad/web/package-lock.json`; do not reset/clean or commit/push without approval.


## 2026-12-17 — Test VM storage and PostgreSQL package availability
- User checked root filesystem on isolated Ubuntu test VM `qr-sklad-test`: 24G total, 7.4G used, 15G available, 33% used.
- `apt-cache policy postgresql`: package not installed; candidate `16+257build1.1` from Ubuntu 24.04 noble-updates/main, and base `16+257build1` available from noble/main.
- These checks indicate PostgreSQL 16 package is available and VM has 15G free at this observation; installation has NOT been approved or performed yet.
- Next safe step: ask/confirm user approval to install PostgreSQL only on isolated test VM; installation is a system change and may start/enable a service. Production remains untouched. Before install, verify apt sources/update status and optionally VM snapshot; then proceed one step at a time with sudo apt install, confirm cluster/service/listener, and only later create dedicated test DB/user. Do not disclose or reuse production credentials.
- Continue preserving uncommitted `QR_Sklad/web/package.json` and `package-lock.json`; no reset/clean/commit/push absent explicit approval.


## 2026-12-17 — User approved PostgreSQL 16 installation on isolated test VM
- User explicitly approved installing PostgreSQL 16 on the isolated Ubuntu test VM `qr-sklad-test` only.
- Before install: root filesystem 24G total, 7.4G used, 15G available (33%); apt candidate `16+257build1.1` from noble-updates.
- PostgreSQL was previously absent; `psql`, `postgres`, `pg_ctl`, Docker/Podman not in PATH; neither port 5432 nor 8000 listening.
- Approval is scoped to PostgreSQL installation on test VM. It does NOT authorize production changes, creating DB/role, exposing ports, changing firewall/network, configuring backend secrets, running migrations, starting backend, or any deployment. Continue staged commands and update prompt after verified installation.


## 2026-12-17 — PostgreSQL 16 installed on isolated test VM
- User approved installation of PostgreSQL on test VM only and ran `sudo apt update && sudo apt install -y postgresql`.
- Apt installed PostgreSQL package `16+257build1.1`, server/client 16.16 (`postgresql-16 16.16-0ubuntu0.24.04.1`, `postgresql-client-16 16.16-0ubuntu0.24.04.1`) and required packages.
- Installation created default cluster `16/main` at `/var/lib/postgresql/16/main`; initdb used local peer auth and host SCRAM-SHA-256. systemd symlink for postgresql.service created. Install output showed no required reboot/restarts.
- This is test VM only. No project DB/role created yet, no app credentials generated, no migrations, no backend startup, no production access.
- Next: verify cluster/service status and listener (read-only), then inspect PostgreSQL local access using `sudo -u postgres psql` with safe meta-commands only. Afterwards, with user approval already scoped to test DB setup, create a dedicated disposable DB/role for QR-Sklad test backend, using a generated strong password stored locally and never printed or pasted into chat. Keep listener loopback; no external exposure.


## 2026-12-17 — PostgreSQL cluster verification on test VM
- User ran `sudo pg_lsclusters`: cluster `16/main`, port 5432, status `online`, owner postgres, data directory `/var/lib/postgresql/16/main`, log `/var/log/postgresql/postgresql-16-main.log`.
- `systemctl status postgresql`: unit loaded and enabled; Active `active (exited)`, status SUCCESS. This is normal for Ubuntu's umbrella postgresql.service; cluster itself is online.
- PostgreSQL is running on isolated test VM. No QR-Sklad DB/role, credentials, migrations, or backend startup yet. Production untouched.
- Next read-only verification: `sudo -u postgres psql -d postgres -c 'SELECT version();'` and inspect listening addresses via `sudo -u postgres psql -d postgres -Atc 'SHOW listen_addresses;'` plus `ss -lntp | grep 5432`. Confirm loopback-only before creating test DB/role. Avoid exposing secrets.


## 2026-12-17 — PostgreSQL loopback binding check and stopped psql job
- User ran `sudo -u postgres psql -d postgres -Atc 'SHOW listen_addresses;'`; result `localhost`. TCP listening is configured for loopback hostname, not external interfaces (confirm actual socket with `ss -lntp` next).
- Version query `sudo -u postgres psql -d postgres -c 'SELECT version();'` was unexpectedly stopped by shell job control; terminal showed `[1]+ Stopped`, then prompt. Version not verified. No DB changes occurred.
- Next safe step: inspect jobs with `jobs -l`, optionally terminate the stopped psql job using `kill %1` if it remains; avoid rerunning interactive command in a context that suspends it. Use a one-shot noninteractive command and check output/status: `sudo -u postgres psql -X -w -d postgres -Atc 'SELECT version();'`. Then verify socket via `ss -lntp | grep 5432`. Do not create DB/role until loopback listener confirmed and user explicitly approves setup.


## 2026-12-17 — PostgreSQL version verified on test VM
- User ran noninteractive command `sudo -u postgres psql -X -w -d postgres -Atc 'SELECT version();'`.
- Confirmed server: PostgreSQL 16.16 (Ubuntu 16.16-0ubuntu0.24.04.1), x86_64, 64-bit.
- Previous stopped shell job remains listed as `[1]+ 5463 Stopped sudo -u postgres psql -d postgres -c 'SELECT version();'`; noninteractive query succeeded. Clean up this old job if convenient with `kill %1`, but do not disrupt current successful psql invocation.
- `SHOW listen_addresses` returned `localhost`. Next confirm actual listener with `ss -lntp | grep 5432` before creating a dedicated test database/role. No QR-Sklad DB/role or migrations yet; production untouched.


## 2026-12-17 — PostgreSQL listener confirmed loopback-only on test VM
- User ran `ss -lntp | grep 5432`; output `LISTEN 0 200 127.0.0.1:5432 0.0.0.0:*`.
- PostgreSQL TCP listener is bound to IPv4 loopback `127.0.0.1:5432`, not a LAN/WAN address. Earlier `SHOW listen_addresses` returned `localhost`; PostgreSQL 16.16 verified.
- Test DB/role still not created. Next proceed with dedicated disposable test database and role only after explicit user approval for database setup; generate a unique strong password locally, do not echo or send it in chat, and keep DB local. No production access.


## 2026-12-17 — User approved dedicated QR-Sklad test database and role
- User explicitly approved creating DB `qr_sklad_test` and a separate PostgreSQL backend role on isolated test VM `qr-sklad-test`.
- PostgreSQL 16.16 cluster `16/main` is online, listener confirmed only `127.0.0.1:5432`; test VM root has 15G free as last checked.
- Scope is test VM only: create dedicated disposable DB and role; generate strong unique password locally and store it securely in test VM config without printing/pasting it to chat. Grant only required DB-level privileges for migrations/test app as justified by repo setup; do not grant superuser. Production remains untouched.
- Before proceeding, inspect repo migration/bootstrap conventions read-only (e.g. Alembic env and migrations ownership), and create role/database with SQL via `sudo -u postgres psql` using noninteractive commands. Avoid shell history leaks of password: use a local protected temporary SQL file or prompt securely; ensure file mode 600 and delete it after execution. Never echo secret. Then verify DB and role existence without displaying password; configure a test-only `Sklad_Proekt/.env` (ignored by Git) with loopback DB host, test DB/name/role/password; verify git status and .gitignore before creating env file. Do not run migrations or backend until separate confirmation after DB setup.


## 2026-12-17 — Alembic migration setup inspected before test DB creation
- User listed `Sklad_Proekt/backend/alembic`: only `env.py`, `README`, `script.py.mako`; no `versions/` directory or revision scripts present in this checkout at this point.
- Read `alembic/env.py`: adds backend directory to sys.path; imports `app.core.config.settings`, `app.db.base.Base`, and `app.models`; target_metadata=Base.metadata. Offline URL rendered with hidden password; online engine uses settings.database_url, NullPool, pool_pre_ping; compare_type=True. Migration execution calls context.run_migrations().
- This means Alembic environment exists but migration revision files appear absent in listed folder; do not run `alembic upgrade` until determine whether revision scripts exist elsewhere or are generated/omitted. No DB/role created yet despite user approval; PostgreSQL is local loopback only.
- Next inspect Alembic README and project scripts/CI references to migration generation/paths, read-only. Then create test DB/role as approved, with locally generated password kept out of shell history/chat; no production access.


## 2026-12-17 — Migration docs grep reveals runtime/scaffold mismatch; stop before DB setup
- User read `Sklad_Proekt/backend/alembic/README`: only generic text `Generic single-database configuration.`; no project-specific migration guidance.
- User grep across repo/docs/workflows found universal prompt references to actual QR-Sklad runtime at `QR_Sklad/qr_sklad_runtime`, raw SQL migration chain `QR_Sklad/db/migrations/0001_initial_schema.sql` through `0035_inventory_scoped_risk_rules.sql`, and migration runner `QR_Sklad/qr_sklad_runtime/migrate.py`. Runner expects `QR_SKLAD_MIGRATION_DSN`, confirmation `QR_SKLAD_MIGRATION_CONFIRM=APPLY_TO_ISOLATED_DATABASE`, PostgreSQL 16 and DB name suffix `_test|_staging|_restore|_drill`; migration runner is guarded/checksummed and should be used, not raw psql loop.
- Current `Sklad_Proekt/backend` is a separate FastAPI/SQLAlchemy/Alembic scaffold; its `alembic/` contains no `versions/` revision files, and it is not the QR-Sklad operational runtime. Do NOT create/apply Alembic initial migration or use this scaffold as candidate production backend.
- Important discovery: actual intended test target is likely `QR_Sklad` runtime + its SQL migrations and runner, not `Sklad_Proekt/backend`. Before creating a DB/role, inspect `QR_Sklad/README.md`, `QR_Sklad/deploy/REMOTE_START_GUIDE.md`, `QR_Sklad/qr_sklad_runtime/migrate.py`, migration directory and test/CI setup read-only; confirm current checkout branch/SHA and whether files are present. Preserve business logic and all migration files exactly.
- User already approved PostgreSQL 16 installation on test VM and a separate disposable QR-Sklad test DB/role, but not migration execution, backend startup, or production changes. DB creation should wait until correct runtime's guarded migration/runbook requirements are understood. Keep PostgreSQL loopback-only.
- PostgreSQL test VM installed and verified: 16.16, cluster 16/main online, listener 127.0.0.1:5432; `SHOW listen_addresses` = localhost. No QR-Sklad DB/role or project migrations applied.
- `Sklad_Proekt/backend` settings expect `Sklad_Proekt/.env` (PROJECT_ROOT from config), required db_password; no .env/venv found. Do not configure secrets for this scaffold unless explicitly selected as separate experiment.
- Preserve uncommitted frontend package files `QR_Sklad/web/package.json` and `package-lock.json`. No git reset/clean/commit/push without explicit approval. Production untouched.


## 2026-12-17 — Confirmed canonical QR_Sklad runtime and staging runbook
- User supplied `QR_Sklad/README.md` and `QR_Sklad/deploy/REMOTE_START_GUIDE.md` from test VM checkout. Canonical executable contour: WSGI API `qr_sklad_runtime.api:create_app()` under Gunicorn; domain commands `qr_sklad_runtime/commands.py`; PostgreSQL 16 migrations 0001–0035 only via `python -m qr_sklad_runtime.migrate`; worker `python -m qr_sklad_runtime.worker`; React/Vite PWA `web/`; OpenAPI `openapi.yaml`.
- README explicitly says adjacent `Sklad_Proekt/backend` FastAPI foundation is separate and not this integration runtime. Do not launch it as QR-Sklad backend or treat entrypoints as interchangeable.
- Runtime migration policy: separate isolated PostgreSQL DB name suffix `_test|_staging|_restore|_drill`; distinct `QR_SKLAD_MIGRATION_DSN`; explicit `QR_SKLAD_MIGRATION_CONFIRM=APPLY_TO_ISOLATED_DATABASE`; migration runner only. No raw SQL loop, no API/worker DSN for migrations, no editing/selective application of 0001–0035. Runner uses checksum ledger in protected `qr_sklad_meta`, advisory lock and per-migration transaction; refuses existing `qr_sklad` schema without consistent ledger. Runtime API/worker roles must not access ledger.
- README staging tests: install `requirements-test.lock` with `pip install --require-hashes`; run `PYTHONPATH=. python -m pytest -q -ra tests` against disposable PostgreSQL. Runtime dependencies: `requirements-runtime.lock` via `pip install --require-hashes`. No secrets/DSN in chat, logs, shell history or repo.
- Runbook says reviewed exact commit only; separate API/worker login roles, TLS verify-full on real staging endpoint, least privilege, DB verifier, backup/restore and rollback rehearsal before release. Bootstrap admin requires separate explicit gate and protected environment; do not perform now.
- Local test VM already has PostgreSQL 16.16 cluster 16/main online on 127.0.0.1:5432; it was installed with user approval. No QR-Sklad test DB, roles, migration execution, backend runtime install/start, admin bootstrap, deployment or production changes have occurred.
- Next safe action: read-only inspect exact runtime candidate files and test workflow on test VM: `git status --short`, `git rev-parse HEAD`, branch; check presence/contents of `QR_Sklad/requirements-runtime.lock`, `requirements-test.lock`, `qr_sklad_runtime/migrate.py`, `db/migrations/`, `db/operations/least_privilege_roles.sql`, `deploy/STAGING_VERIFICATION_PLAN.md`, `.github/workflows/qr-sklad-backend-tests.yml`, and `scripts/prepare_and_validate_candidate.sh`. Do not run the candidate validation script yet: README says it requires Docker/Podman already installed, and installing/starting container runtime is not approved. First inspect the existing host PostgreSQL cluster/VM isolation and confirm candidate files/SHA; then prepare disposable DB/role with explicit user-approved commands, no secrets pasted into chat.
- Frontend package.json/package-lock.json remain uncommitted modifications from approved Vite 7.3.8 update. Preserve them; do not reset/clean/commit/push. PR #14 remains OPEN/DRAFT/NOT MERGED.
- Mandatory freeze statement: «Бизнес-логика QR-Склад считается функционально завершённой. Без отдельного согласования её архитектура, структура и бизнес-правила не меняются. Следующие работы направлены на стабилизацию, тестирование, безопасность, подготовку релиза и перенос на сервер».


## 2026-12-17 — Test VM: runtime runbook reviewed, checkout verified
- User supplied QR_Sklad/README.md and deploy/REMOTE_START_GUIDE.md from isolated Ubuntu test VM. Canonical runtime is WSGI/Gunicorn qr_sklad_runtime.api:create_app(), worker qr_sklad_runtime.worker, PostgreSQL 16 migrations 0001–0035 through only python -m qr_sklad_runtime.migrate, React/Vite PWA. Neighbor Sklad_Proekt/backend FastAPI scaffold is explicitly not this runtime.
- Runbook confirms staging-first: separate isolated DB, separate migration owner/API/worker logins, least privilege, no public PostgreSQL, secrets only in protected environment/secret manager. Migration runner requires QR_SKLAD_MIGRATION_DSN and QR_SKLAD_MIGRATION_CONFIRM=APPLY_TO_ISOLATED_DATABASE; only suffixes _test/_staging/_restore/_drill. Never raw-loop SQL migrations. Bootstrap admin is a later separately confirmed procedure.
- Test VM checkout inspection: branch integration/qr-sklad-operational-mvp-2026-12-13, HEAD dab32a9ba360e5f15392972cb207b467b8f4220c; working tree has only prior uncommitted web package.json/package-lock.json Vite update. Required runtime lockfiles, migrate.py, least_privilege_roles.sql, STAGING_VERIFICATION_PLAN.md, backend workflow, and candidate validation script all present. SQL migrations 0028–0035 present, with baseline ending 0035.
- No test DB/role created, migrations not run, runtime not launched, production untouched. User previously approved creating qr_sklad_test and separate backend role on isolated test VM; proceed only after inspecting migration runner and role/grant/verifier instructions, keep secrets local and never paste them into chat. Next read-only inspection: qr_sklad_runtime/migrate.py, db/operations/least_privilege_roles.sql, deploy/STAGING_VERIFICATION_PLAN.md and relevant env examples; then outline exact safe DB/role creation commands for user review.


## 2026-12-17 — Migration runner and least-privilege template inspected
- User provided readout of QR_Sklad/qr_sklad_runtime/migrate.py, db/operations/least_privilege_roles.sql and deploy/STAGING_VERIFICATION_PLAN.md from test VM.
- Runner checks DB suffix (_test/_staging/_restore/_drill), PostgreSQL major 16, contiguous migration filenames/history and exact SHA-256 ledger; creates protected qr_sklad_meta schema/table; applies each migration SQL plus ledger row atomically under advisory transaction lock, strips only outer standalone BEGIN/COMMIT in in-memory SQL. Existing qr_sklad schema without valid ledger is fail-closed. Confirmation env is QR_SKLAD_MIGRATION_CONFIRM=APPLY_TO_ISOLATED_DATABASE and migration-owner DSN QR_SKLAD_MIGRATION_DSN.
- DBA grant template is intended only after migrations 0001–0035. It creates NOLOGIN runtime groups qr_sklad_api and qr_sklad_worker, grants reviewed object/function permissions and attaches two separate LOGIN roles via psql variables. Runtime roles must not own DB/schema/tables/functions or have elevated attributes; no migration ledger access should be granted.
- Staging verification plan requires separate API/worker login DSNs, sslmode=verify-full, direct-login verifier, role attribute/membership audit, positive/effective privilege matrix, negative denied-write tests, runtime smoke tests and second-reviewer signoff. CI/plan is not evidence of actual staging verification.
- No DB/roles created, migrations/grants/verifier not run, runtime not started; production untouched. Next step should be read-only inspection of runner's remaining main() preconditions and exact DB creation/role provisioning runbook, then present minimal safe commands for isolated test VM. User previously authorized test DB + separate backend role only; this does not authorize migrations, grants, bootstrap admin or API/worker startup.


## 2026-12-17 — Migration runner final main() guard inspected
- User inspected final section of QR_Sklad/qr_sklad_runtime/migrate.py. Runner main() refuses unless QR_SKLAD_MIGRATION_CONFIRM exactly equals APPLY_TO_ISOLATED_DATABASE and QR_SKLAD_MIGRATION_DSN is present; then it invokes apply_migrations and reports sanitized database/result counts. No runner invocation occurred.
- Runtime migration preconditions now reviewed end-to-end. Next allowed step: create isolated test database qr_sklad_test on local test VM and a dedicated non-superuser migration/login role as approved, with credentials generated and retained locally only. Do not run migrations, apply least-privilege grants, bootstrap admin or start API/worker without further explicit approval. Production untouched.


## 2026-12-17 — Isolated test DB and migrator login role created
- On isolated Ubuntu 24.04 test VM qr-sklad-test, user successfully ran `sudo -u postgres createdb qr_sklad_test`; subsequent `psql -X -d qr_sklad_test -c '\\dn'` showed only standard public schema owned by pg_database_owner. No migrations or application tables.
- User created PostgreSQL login role `qr_sklad_migrator` with explicit attributes LOGIN, NOSUPERUSER, NOCREATEDB, NOCREATEROLE, NOREPLICATION, NOBYPASSRLS; role creation returned CREATE ROLE. Password set interactively via psql \\password and not disclosed.
- No grants, schema ownership, migrations, API/worker startup, or production actions performed. Next: read-only verify role attributes/membership and DB privileges; then pause before assigning migration permissions or running migrations, which require separate explicit authorization.


## 2026-12-17 — Read-only migrator role attributes verified
- User ran a read-only SELECT from pg_roles for qr_sklad_migrator. Verified rolcanlogin=t; rolsuper=f; rolcreatedb=f; rolcreaterole=f; rolreplication=f; rolbypassrls=f.
- This confirms role is a restricted login, not elevated. Next read-only check: database owner and current database privileges/memberships; no grants or migrations until separately authorized.


## 2026-12-17 — qr_sklad_test database privilege baseline verified
- Read-only check reports database qr_sklad_test owner=postgres; qr_sklad_migrator CONNECT=true, CREATE=false, TEMP=true. Role currently has no database CREATE privilege; default CONNECT/TEMP are present.
- No privilege changes or migrations performed. Before migration run, review exact runner needs and migration ownership/permission design, then obtain explicit user approval for granting required privileges and executing migrations. Production remains untouched.


## 2026-12-17 — Safe end-of-session checkpoint
- Work paused at isolated test DB preparation checkpoint. PostgreSQL 16.16 test VM operational; empty qr_sklad_test exists, owner postgres; dedicated qr_sklad_migrator LOGIN role exists with password set locally, verified no elevated attributes. Database privilege baseline: CONNECT=t, CREATE=f, TEMP=t.
- Migration runner fully inspected; confirmation and DSN guards are present. No migrations applied, no extra grants, no API/worker/bootstrap admin setup. Production untouched.
- Safe stopping point: no database activity is in progress based on actions recorded. If Vite preview/dev server remains running in a terminal, stop it with Ctrl+C; close SSH sessions normally. VM can be shut down cleanly from Ubuntu test VM with `sudo poweroff` if user wants it off overnight; this is not a project/config change. Do not forcibly power off during active package install, DB operation, migration or build.
- Next session: first start test VM and reconnect; verify Git branch/status and PostgreSQL cluster; review exact migration SQL permissions/ownership and decide controlled grant plan. Do not apply migrations or start runtime until explicit user approval. Production and frozen business logic remain protected.


## 2026-12-17 — Clarification: production remains running
- User reminded that the main production server continues operating. Explicitly preserve this fact in handoff: today's work was confined to isolated test VM; production server was not shut down, restarted, reconfigured, migrated, deployed to, or otherwise changed by this session. Shutting down the test VM does not affect production.


## 2026-12-17 — Correction: server environments and application readiness
- User clarified that the previously described “main/primary server” is itself an older test environment, not a verified production server serving active business users. Do not label it Production or assume customer-facing live operations without confirmation.
- The newly created Ubuntu VM `qr-sklad-test` is a separate safer environment intended for isolated technical testing.
- There is currently no confirmed fully functional, end-to-end tested QR-Sklad application environment where the user can confidently perform real warehouse operations. Prior frontend Vite preview only showed the login screen and failed API proxy because backend on localhost:8000 was not running; this does not establish application readiness or successful end-to-end testing.
- Full application validation has not yet been completed: login/authentication, core warehouse workflows, QR flows, user permissions, persistence/database behavior, API/worker integration, and relevant end-to-end scenarios remain to be tested.
- Current project stage should be described as safe test infrastructure setup plus application/runtime validation, not production readiness or release preparation.
- Do not recommend shutting down, modifying, or treating the older main test server as production/live without asking the user about its current role, active processes, and whether they want it left running. The user said it continues running; avoid assuming it's safe to stop.
- Current isolated test VM has PostgreSQL 16.16, empty `qr_sklad_test` database, and restricted `qr_sklad_migrator` login role with locally set password. Verified role flags: LOGIN true; SUPERUSER, CREATEDB, CREATEROLE, REPLICATION, BYPASSRLS false. Database owner postgres; role CONNECT true, CREATE false, TEMP true. No migrations, grants, API/worker startup, or bootstrap admin performed on new VM.


# ПОДРОБНОЕ ОБНОВЛЕНИЕ — 17.12.2026 (read-only проверка старой VM qr-sklad-server и актуальный план)

## Назначение сред — точная модель, не путать

- Пользователь подтвердил, что оба сервера — виртуальные машины VirtualBox на его Windows ПК.
- Старый сервер с hostname `qr-sklad-server` — прежняя тестовая VM. Это НЕ подтверждённый Production и не доказанный сервер, обслуживающий реальных складских пользователей. Не называть его production/live.
- Новая VM `qr-sklad-test` — отдельная, более безопасная изолированная среда, предназначенная для новых технических тестов.
- Обе VM включены пользователем 17.12.2026; он подключился к старому серверу по SSH и продолжил read-only обследование.
- Пользователь хочет иметь возможность выключать ПК/VM ночью. Если обе VM в VirtualBox на этом ПК, выключение Windows остановит обе VM. Ubuntu VM следует выключать штатно через `sudo poweroff`, а не forcibly power off во время операций. Сохранение состояния VM допустимо через VirtualBox, но при работе с БД предпочтительно штатное завершение Ubuntu.
- Не предлагать остановить старый сервер только потому, что новая VM есть. Сначала выяснять, нужен ли старый сервер включённым и какие процессы/тесты на нём активны. Пользователь может захотеть включить оба сервера.

## SSH подключение (проверенные инструкции, адрес старой VM может измениться)

- Новая VM: Windows CMD команда `ssh -p 2222 qradmin@127.0.0.1`. VirtualBox NAT port-forward ранее настроен TCP host 127.0.0.1:2222 -> guest port 22; при проблемах проверить текущую настройку VirtualBox, не предполагать автоматически, что она изменилась.
- Старый сервер: ранее использовался `ssh qradmin@192.168.0.104`. Это исторический LAN IP, не гарантированно актуальный после перезапуска VM/router. Если SSH не подключается, определить актуальный IP внутри VM через read-only `hostname -I`/ `ip -brief address` и сверить сеть; не менять сетевые настройки.
- User account на обеих VM — `qradmin`; не запрашивать пароль, private key, passphrase или токены.

## Старый сервер qr-sklad-server — результаты read-only проверки 17.12.2026

Пользователь самостоятельно выполнил команды в SSH Ubuntu терминале старой VM; ассистент не имеет прямого доступа к VM.

### Systemd API service
Команда:
`systemctl status qr-sklad-api --no-pager`

Результат:
- Unit: `qr-sklad-api.service - QR-Sklad FastAPI`.
- Loaded: `/etc/systemd/system/qr-sklad-api.service`; enabled; preset enabled.
- Active: `active (running)`.
- В конкретном замере процесс работал с 17.12.2026 05:40:35 UTC; uptime на момент вывода около 3 минут 13 секунд. Это состояние в момент замера, не гарантия текущего состояния после последующих перезапусков.
- Main PID 712, process Python; 5 tasks; memory около 58.4 MiB, peak около 58.9 MiB; CPU 679 ms.
- Uvicorn command/path в безопасно видимой части: `/home/qradmin/Project-Systems/Sklad_Proект/.venv/bin/python -m uvicorn app.main:app --host 127.0…`; unit WorkingDirectory ранее зафиксирован как `/home/qradmin/Project-Systems/Sklad_Proект/backend`. Не выводить полный unit с Environment/секретами.
- Startup log: application startup complete; Uvicorn running at `http://127.0.0.1:8000`.
- Это соседний FastAPI/SQLAlchemy scaffold в `Sklad_Proект/backend`, а не канонический QR_Sklad operational runtime `QR_Sklad/qr_sklad_runtime`. Не считать эти контуры взаимозаменяемыми и не переключать запуск без отдельного решения.

### HTTP route smoke, локально на старом сервере
Команда:
`curl -i http://127.0.0.1:8000/`

Ответ:
- HTTP 404 Not Found
- JSON body `{"detail":"Not Found"}`
- Интерпретация: корневой route `/` не определён/не обслуживается; само по себе это не доказывает неисправность FastAPI.

Следующая команда:
`for p in /docs /openapi.json /health /api/health; do echo "=== $p ==="; curl -sS -o /dev/null -w "%{http_code}\n" "http://127.0.0.1:8000$p"; done`

Результаты:
- `/docs` → HTTP 200: Swagger UI доступен.
- `/openapi.json` → HTTP 200: OpenAPI schema доступна.
- `/health` → HTTP 200: health route отвечает.
- `/api/health` → HTTP 404: этот путь не найден.
- Это подтверждает локальную доступность API process, docs/schema и health route на момент проверки. Не подтверждает успешный DB connection, корректную авторизацию, работоспособность складских workflows, persistence, worker, QR scanner/flows, integration или end-to-end готовность. Health route может быть минимальным/не проверять все зависимости; надо прочитать его реализацию без вывода secrets и проверить реальную DB readiness отдельно.
- Никаких изменений, перезапусков, migrations, grants, deploy, test writes или чтения real warehouse records не выполнялось на старом сервере.

## Следующий план для старого сервера — только read-only, небольшие шаги

1. Извлечь безопасную route inventory из OpenAPI (только HTTP method + path + summary/operationId, без schema examples/credentials/данных):
   `curl -fsS http://127.0.0.1:8000/openapi.json | python3 -c 'import json,sys; d=json.load(sys.stdin); [print(m.upper(),p, (o.get("summary") or o.get("operationId") or "")) for p,ops in d.get("paths",{}).items() for m,o in ops.items() if isinstance(o,dict)]'`
   - Не выводить содержимое endpoints с реальными персональными/складскими данными; OpenAPI paths обычно описывают contract, но при неожиданном содержимом остановиться.
2. Прочитать implementation `/health` и app route registration из checkout, не выводя .env, credentials, settings secrets или database contents. Сначала установить точный repo path/branch/commit и working tree summary безопасными командами.
3. Проверить PostgreSQL service/cluster/listener только status/metadata; не выполнять SQL к бизнес-таблицам, не создавать DB/role, не менять grants/migrations. Если нужно проверить connection, использовать существующий health implementation или безопасный read-only check без вывода DSN/password.
4. Уточнить безопасно, какие endpoints являются read-only и какие изменяют складские данные; не запускать POST/PUT/PATCH/DELETE и не проводить бизнес-операции без тестовых данных и отдельного согласования.
5. Сопоставить FastAPI scaffold routes и frontend API contract с каноническим `QR_Sklad` runtime/OpenAPI. Выяснить фактический backend для старого UI, но не менять runtime/branch/service.
6. Зафиксировать любые существенные findings в Universal Prompt до перехода к миграциям/запуску на новой VM.

## Строгие границы безопасности

- Старый сервер — важная существующая тестовая среда, потенциально содержащая конфигурацию и данные; обращаться бережно, даже если это не Production.
- Без отдельного конкретного одобрения запрещены на старом сервере: migrations/SQL DDL, DB grants/roles, bootstrap admin, тестовые/бизнес write requests, package install/update, .env/config edits, git fetch/pull/push/reset/clean/rebase, service restart/reload/stop, network/firewall/SSH/Nginx changes, backup/restore, deployment/cutover и изменения файлов.
- Нельзя делать вывод, что service enabled значит безопасно выключить VM; enabled означает systemd autostart при загрузке, а не то, что процесс нужен постоянно.
- Не просить пароли, tokens, DSN, .env, private keys, реальные данные или полный unit/config dump. Команды должны исключать secrets из вывода.
- Пользователь запускает команды сам и присылает вывод. Не говорить, что ассистент сам проверил сервер.

## Статус проекта на момент обновления

- Цель ближайшей работы: понять, что реально запущено на старой test VM, сверить scaffold/backend с canonical QR_Sklad runtime, затем завершить подготовку isolated test VM и начать staged application validation только после точных approval gates.
- Старый FastAPI API локально отвечает, docs/schema/health доступны. Пока не доказаны DB connectivity/operations, auth, API integration, worker, UI workflows и E2E.
- Новая VM `qr-sklad-test`: Ubuntu 24.04.4 LTS, isolated NAT, PostgreSQL 16.16 loopback-only, пустая `qr_sklad_test`, restricted login role `qr_sklad_migrator`; migrations/grants/runtime/bootstrap admin не выполнены. Локально установлен пароль роли, никогда не просить/показывать его.
- Frontend build/typecheck/public checks прошли; Vite preview login page показывал, но запрос `/v1/auth/login` получил ECONNREFUSED к `127.0.0.1:8000` без backend. Это не доказательство дефекта login или полноценного приложения.
- Canonical QR_Sklad runtime: `QR_Sklad/qr_sklad_runtime`, API WSGI/Gunicorn, worker `python -m qr_sklad_runtime.worker`, PostgreSQL 16 migrations 0001–0035 через только guarded `python -m qr_sklad_runtime.migrate`, React/Vite PWA `QR_Sklad/web`. Соседний `Sklad_Proект/backend` — отдельный FastAPI scaffold.
- CI/public mirror automated checks — только limited snapshot evidence; не заменяют реальный staging runtime/E2E и не подтверждают old VM readiness.
- Бизнес-правила, архитектура и миграции не изменять без отдельного согласования; PR #14 OPEN/DRAFT/NOT MERGED.
- Universal Prompt следует продолжать расширять factual sections, сохраняя старые записи, отмечая corrected assumptions, actual observations, unknowns, approvals, exact next safe step и commands. Перед каждым обновлением обязательно fetch latest file/blob SHA, затем update с актуальным SHA; сообщить пользователю новый commit SHA.

## Следующая команда для пользователя (если продолжаем сейчас)

Предложить сначала получить route inventory из OpenAPI на старом сервере, не меняя его:
```bash
curl -fsS http://127.0.0.1:8000/openapi.json | python3 -c 'import json,sys; d=json.load(sys.stdin); [print(m.upper(),p, (o.get("summary") or o.get("operationId") or "")) for p,ops in d.get("paths",{}).items() for m,o in ops.items() if isinstance(o,dict)]'
```
Затем изучить безопасные paths/health code, подтвердить backend/DB wiring и только после этого планировать отдельные тестовые сценарии. Не запускать write endpoints.


## 2026-12-17 — Старый тестовый сервер: OpenAPI route inventory проверен

Пользователь самостоятельно выполнил на Ubuntu VM qr-sklad-server read-only команду извлечения HTTP methods, paths и summary/operationId из локального OpenAPI:
```bash
curl -fsS http://127.0.0.1:8000/openapi.json | python3 -c 'import json,sys; d=json.load(sys.stdin); [print(m.upper(),p, (o.get("summary") or o.get("operationId") or "")) for p,ops in d.get("paths",{}).items() for m,o in ops.items() if isinstance(o,dict)]'
```
Фактический вывод:
```
GET /health Health Check
```

Интерпретация:
- В OpenAPI текущего FastAPI app объявлен только один endpoint: GET /health (Health Check).
- В сочетании с systemd qr-sklad-api.service active/running, Uvicorn на 127.0.0.1:8000, ранее полученными /docs=200, /openapi.json=200, /health=200, /=404, /api/health=404 это подтверждает доступность локального app process, но не полноценный складской API contract.
- Это сильный признак, что текущий FastAPI scaffold/checkout не предоставляет складские API endpoints через данный app instance. Не делать более широкий вывод, что на сервере вообще нет других services, frontend или runtime без отдельной inventory.
- Не доказаны auth/login, stock/product/warehouse CRUD, QR scan/flow, user/role operations, DB persistence, worker integration, бизнес-сценарии или E2E. /health не доказывает DB health, если implementation не проверяет БД.
- Это не означает автоматически дефект канонического QR_Sklad runtime: systemd ранее показал запуск Sklad_Proект/backend через uvicorn app.main:app; canonical runtime — QR_Sklad/qr_sklad_runtime с другим entrypoint. Не смешивать эти контуры.
- Проверка была read-only; файлы, service, DB, migrations, Git checkout и конфигурации не изменялись.

Следующий безопасный этап:
1. На старой VM read-only подтвердить checkout path, branch, HEAD и working tree summary; никаких fetch/pull/push.
2. Изучить route registration в Sklad_Proект/backend/app/main.py и implementation /health без вывода .env, settings secrets или DSN, чтобы понять, почему OpenAPI показывает только health.
3. Проверить наличие canonical QR_Sklad/qr_sklad_runtime и README/entrypoint read-only; не запускать его на старой VM и не менять systemd.
4. Проверить PostgreSQL service/cluster/listener только metadata-level; не читать бизнес-таблицы, не менять DB/roles/grants/migrations.
5. Сопоставить frontend API call paths с текущим backend contract, не выполнять write requests.
6. Затем продолжить работу в isolated test VM. Миграции, grants, API/worker startup, bootstrap admin и E2E операции требуют отдельного согласования.

Текущая стадия: тестовая инфраструктура подготовлена частично; старый сервер показывает работающий FastAPI health-only API contract; новая isolated VM предназначена для controlled runtime validation, но приложение ещё не подтверждено end-to-end. Не заявлять production readiness, release readiness или полноценную складскую эксплуатацию.


## 2026-12-17 — Старый тестовый сервер: read-only структура FastAPI scaffold

Пользователь самостоятельно выполнил на Ubuntu VM qr-sklad-server:
`find /home/qradmin/Project-Systems -type d -name app -path '*/backend/app' -exec ls -la {} \;`

Фактический каталог `backend/app` в основном checkout содержит:
- `api/`
- `core/`
- `db/`
- `models/`
- `schemas/`
- `services/`
- пустой `__init__.py`
- `main.py` размером 203 bytes (на момент листинга).

Предыдущая попытка `ls /home/qradmin/Project-Systems/Sklad_Proект/backend/app` завершилась “No such file or directory” из-за введённого вручную пути с похожими символами; путь следует разрешать через `find`/shell, не предполагать визуально идентичные кириллические/латинские буквы.

Интерпретация:
- Наличие app subdirectories не доказывает, что там есть готовые маршруты или что они подключены к FastAPI app.
- Прочитанный `main.py` содержит только FastAPI app declaration и `GET /health`; OpenAPI route inventory также показал только этот endpoint.
- Следующий шаг — read-only просмотр Python-файлов в `backend/app/api` и проверка route registration/imports, не выводя секреты. Не запускать write endpoints и не изменять файлы/service.
- Эта находка не расширяет ранее установленный вывод: старый qr-sklad-server — прежняя тестовая VM, не подтверждённый production; scaffold health-only API не является доказательством полноценного QR-Sklad runtime/E2E.


## 2026-12-17 — Read-only Python file inventory старого qr-sklad-server

Пользователь самостоятельно выполнил:
`find /home/qradmin/Project-Systems -type f -path '*/backend/app/*.py' -printf '%P\\n'`

Файлы, обнаруженные в основном checkout:
- `Sklad_Proekt/backend/app/main.py`
- `models/__init__.py`
- `api/__init__.py`
- `schemas/__init__.py`
- `services/__init__.py`
- `db/base.py`, `db/session.py`, `db/__init__.py`
- `core/permissions_catalog.py`, `core/config.py`, `core/__init__.py`
- `app/__init__.py`

Наблюдение:
- API/model/schema/service package-level files пока представлены только `__init__.py`; main.py ранее был прочитан и содержит FastAPI app + единственный `GET /health`.
- Это inventory только найденных Python-файлов по заданному glob, не доказательство отсутствия логики в других типах файлов или других checkout/service.
- Не подтверждены подключённые складские CRUD/auth/QR routes, persistence workflows, worker или E2E.
- Следующий read-only шаг: проверить безопасные исходники `core/permissions_catalog.py` и `db/base.py` без чтения `core/config.py`, DSN, secrets или бизнес-данных; затем решить, стоит ли изучать canonical runtime отдельно.
- Старый сервер остаётся прежней test VM, не подтверждённый Production; никаких изменений не выполнялось.


## 2026-12-17 — Read-only проверка permissions catalog и SQLAlchemy base на старой VM

Пользователь прочитал `backend/app/core/permissions_catalog.py` и `backend/app/db/base.py` в старом checkout.

Наблюдения:
- `db/base.py` содержит только SQLAlchemy `DeclarativeBase` класс `Base`; складских ORM моделей или операций в этом файле нет.
- `core/permissions_catalog.py` содержит стабильные identifiers permission catalog (версия `2026-12-13.1`) для широкого набора доменов QR-Склад: users/roles/permissions/access policies/audit, catalog items/units/locations, receiving/transfers/stock placement/balances/movements, reservations/issues/custody/consumption/installations/write-offs/inventory/adjustments/recipients и др.
- Docstring явно утверждает, что модуль определяет только identifiers; не реализует RBAC storage, role assignment, scope evaluation, authentication или HTTP enforcement.
- Следовательно, наличие каталога разрешений не доказывает реализацию backend endpoints или складской бизнес-логики в этом FastAPI scaffold.
- Старая VM по-прежнему не подтверждена как Production/live; действия были read-only, ничего не менялось.
- Следующий этап — при необходимости исследовать canonical runtime `QR_Sklad/qr_sklad_runtime` на старой VM только чтением, чтобы отдельно проверить, какие реализации есть в canonical source и не путать их с FastAPI scaffold. Не запускать runtime, миграции или write workflows без отдельного согласования.


## 2026-12-17 — Canonical runtime path не найден на старой VM

Пользователь на старой VM выполнил:
`find /home/qradmin/Project-Systems/QR_Sklad/qr_sklad_runtime -type f -name '*.py' -printf '%P\\n'`
Результат: `No such file or directory`.

Вывод:
- Canonical runtime directory по ожидаемому пути отсутствует в текущем checkout старой VM.
- Это не доказывает отсутствие runtime в Git branch/repository или в других directories/checkouts; нужно сначала read-only найти фактическую структуру и убедиться, что checkout/branch совпадает.
- Следующий шаг: на старой VM выполнить ограниченный поиск каталогов QR_Sklad и runtime под `/home/qradmin/Project-Systems`, например `find /home/qradmin/Project-Systems -maxdepth 4 -type d \( -iname '*qr_sklad_runtime*' -o -iname 'QR_Sklad' \) -print`.
- Ничего не запускать/изменять, не читать secrets или DB/business data.


## 2026-12-17 — Старый сервер checkout на main, не integration branch

Пользователь на старой VM `qr-sklad-server` проверил:
- `git branch --show-current` → `main`
- `git status --short` → пустой вывод, локальные изменения Git не отображены
- `ls -la /home/qradmin/Project-Systems` показал каталог `Sklad_Proект`, но не `QR_Sklad`; есть также CSV-файл и RAR архив, содержимое которых не изучать без отдельной необходимости/согласования, т.к. могут быть чувствительными или содержать реальные данные.

Это объясняет, почему canonical runtime `QR_Sklad/qr_sklad_runtime` не найден в старом checkout: старый сервер находится на ветке `main`, а не на рабочей ветке `integration/qr-sklad-operational-mvp-2026-12-13`, где описан canonical runtime.
Не делать checkout/switch/pull/fetch/reset или иные изменения на старой VM. Оставить текущий сервис и checkout как есть.
Вывод: исследование FastAPI scaffold на старом сервере завершено; он не доказывает содержимое canonical runtime другой ветки. Для дальнейшего чтения canonical source использовать безопасную новую VM/checkout рабочей ветки или GitHub source, не меняя старую VM.


## 2026-12-17 — Старый серверный checkout и расхождение веток
- На старой VM `qr-sklad-server` checkout `/home/qradmin/Project-Systems` находится на локальной ветке `main`, локальный HEAD `57c8e11997929777cca2bb0566630a6f5bf950fe` (13.12.2026 20:06 +0400), origin указывает на приватный `k-sharov-reg-gpt/Project-Systems`.
- Canonical runtime `QR_Sklad/qr_sklad_runtime` не найден в локальном checkout старой VM; там обнаружен отдельный FastAPI scaffold `Sklad_Proект/backend`, OpenAPI которого показывает только `/health`.
- GitHub compare `main...integration/qr-sklad-operational-mvp-2026-12-13` сообщает status `diverged`, integration ahead by 394 commits и behind by 11 относительно GitHub main. Это сравнение branch refs GitHub, не прямое сравнение локального HEAD старой VM; нужно сравнить SHA `57c8e119...` непосредственно с integration ref, прежде чем делать вывод о точном отставании локального checkout.
- Не выполнять pull, fetch/checkout, merge или deployment на старой VM без отдельного разрешения; сначала установить точное расхождение и оценить running service/local state.


## 2026-12-17 — Старый qr-sklad-server: systemd запуск и Git working tree подтверждены

Пользователь самостоятельно выполнил read-only команды на Ubuntu VM `qr-sklad-server`:

```bash
sudo systemctl show qr-sklad-api.service -p ExecStart -p WorkingDirectory -p FragmentPath
cd /home/qradmin/Project-Systems && git status --short --branch
```

Полученный вывод:
- WorkingDirectory: `/home/qradmin/Project-Systems/Sklad_Proект/backend` (путь содержит визуально похожие кириллические/латинские символы; не перепечатывать вручную, использовать фактический shell path).
- FragmentPath: `/etc/systemd/system/qr-sklad-api.service`.
- ExecStart начинается с Python из checkout-local venv: `/home/qradmin/Project-Systems/Sklad_Proект/.venv/bin/python`; полный argv в пользовательском выводе был обрезан pager, поэтому не считать целиком подтверждённым этим сообщением.
- Git status: `## main...origin/main`, без перечисления modified/untracked files. Working tree выглядит clean; локальная main совпадает с локальной tracking ref origin/main.
- Команды read-only; Git network operations не выполнялись; сервис/файлы/БД не менялись.

Интерпретация:
- Clean working tree и совпадение с локальной origin/main tracking ref не доказывают актуальность относительно GitHub или integration branch; remote-tracking ref может быть устаревшей.
- Локальный HEAD старой VM: `57c8e11997929777cca2bb0566630a6f5bf950fe`. GitHub compare этого точного commit с integration branch показал diverged, integration ahead by 395 и behind by 3; это не fast-forward update.
- Старый checkout остаётся отдельным FastAPI scaffold/health-only app; canonical `QR_Sklad/qr_sklad_runtime` отсутствует в нём.
- Не выполнять fetch/pull/merge/branch switch/reset/deployment, service restart или иные изменения на старой VM без отдельного явного разрешения.
- Продолжать чтение canonical source на GitHub/integration checkout или isolated new VM; старую VM оставить без изменений. Не просить/публиковать sudo пароль, secrets, DSN или реальные данные.


---

# АКТУАЛЬНОЕ ОБНОВЛЕНИЕ — 17.12.2026 (staging verifier hardening и миграционный runner)

Эта запись дополняет предыдущий контекст; ограничения production/staging сохраняются.

## Least-privilege SQL и verifier audit

- Пользователь прочитал QR_Sklad/db/operations/least_privilege_roles.sql и проверил GRANT/REVOKE строки. SQL template создаёт/использует NOLOGIN группы qr_sklad_api и qr_sklad_worker, выдаёт schema USAGE, явные table/function grants; API получает USAGE,SELECT на inventory_line_count_history_id_seq и INSERT на user_role_events. В конце предусмотрены optional psql-variable grants login roles.
- SQL отзывает EXECUTE у PUBLIC на все функции схемы qr_sklad, затем перечисляет explicit API/worker grants. Статический текстовый audit нашёл 65 API и 5 worker function grant names; 27 API и 3 worker names не были явно перечислены в существующем staging_verify.py. Это не доказательство отсутствия проверки — возможны динамические/general checks; нужен полный policy coverage audit.
- В прежнем staging_verify.py статически не обнаружены явные PUBLIC ACL, sequence privilege и migration-ledger checks; есть database identity check через current_database, ownership checks и read-only safeguards. Это только source/text review, не runtime evidence.
- Не применять SQL grants на staging/production без отдельного approval, подтверждённого target DB, backup/recovery plan и согласованного DBA процесса.

## staging_verify_hardening.py — статус

- Создан отдельный QR_Sklad/qr_sklad_runtime/staging_verify_hardening.py; python3 -m py_compile и git diff --check прошли.
- На момент локального git status файл был untracked, а QR_Sklad/web/package.json и package-lock.json modified. Не считать это committed/release-approved; не удалять/коммитить без согласования.
- Source review: требует API/worker DSN env vars и sslmode=verify-full; psycopg connections переводит в SET TRANSACTION READ ONLY; проверяет PostgreSQL major, TLS/direct identity current_user=session_user, login-role attributes, nested memberships, ожидаемые NOLOGIN groups, ownership схемы/таблиц/функций и текущую DB identity.
- Скрипт инвентаризирует PUBLIC ACL, effective privileges таблиц/sequences/functions, наличие migration ledger и число записей. Он не проверяет полноту migration versions/checksums, не pin-ит ожидаемое имя staging DB, а policy comparison явно указан как not performed; поэтому это read-only inventory/report, не завершённый policy gate и не security PASS.
- До запуска на реальной staging DB требуется дополнительная проверка SQL, security review и explicit user approval. Никогда не запускать с production DSN и не присылать DSN/пароли/сертификаты в чат.

## Canonical migration runner — source review

- Пользователь просмотрел QR_Sklad/qr_sklad_runtime/migrate.py (примерно lines 130–225). Ledger qr_sklad_meta.schema_migrations содержит version, filename, sha256, applied_at.
- Runner проверяет contiguous versions, версии ledger отсутствующие в checkout, filename и SHA-256 raw migration bytes; использует advisory lock и concurrent ledger check; migration SQL и ledger insert выполняются транзакционно; требует предыдущую версию и rollback при ошибке.
- Guardrails: confirmation APPLY_TO_ISOLATED_DATABASE, DSN env QR_SKLAD_MIGRATION_DSN, DB suffix allowlist _test/_staging/_restore/_drill, PostgreSQL 16, canonical QR_Sklad/db/migrations, запуск только python -m qr_sklad_runtime.migrate.
- Это read-only source review: runner не запускался, DB не менялась. Confirmation и suffix checks не доказывают безопасность DSN; независимо сверить target DB и recovery plan.

## Текущие ограничения и следующий шаг

- На qr-sklad-test подтверждены PostgreSQL 16.16, пустая qr_sklad_test и restricted migration login; migrations, grants, bootstrap admin, API/worker startup и E2E не выполнялись.
- Старый qr-sklad-server оставить без изменений: main, HEAD 57c8e11997929777cca2bb0566630a6f5bf950fe, health-only FastAPI scaffold, canonical runtime в checkout отсутствует. Не выполнять Git network operations, switch/merge/deploy или service/DB changes без отдельного approval.
- Public mirror CI #49871306475 — limited snapshot evidence; private source Actions runner allocation blocker сохраняется. CI не заменяет staging runtime/E2E.
- PR #14 OPEN/DRAFT/NOT MERGED; business logic, architecture и migrations frozen.
- Следующий этап: review inventory script, построить точную expected privilege policy/coverage matrix и negative tests. Любые grants, migration execution, bootstrap, API/worker startup или staging workflow dispatch — только после плана и explicit approval.
- Команды выдавать маленькими блоками (1–2), точно обозначать среду (Windows CMD / Ubuntu SSH / конкретная VM). Пользователь запускает их сам; не утверждать, что ассистент имеет SSH/terminal access или выполнил команды.
- Не запрашивать .env, DSN, пароли, tokens, private keys, credential-helper contents или реальные DB/складские данные. Production/destructive operations запрещены без explicit approval.


---

# АКТУАЛИЗАЦИЯ UNIVERSAL PROMPT — 17.12.2026
## Дополнение к полной истории (оригинал выше сохранён без сокращения)

Это дополнение фиксирует подтверждённые результаты последнего аудита и не заменяет прежние разделы, команды, решения или оперативную историю. При расхождениях ориентироваться на более позднее подтверждённое свидетельство. CI не считать доказательством готовности staging или production.

### Состояние документа и публикации
- Полный Universal Prompt хранится в приватном репозитории `k-sharov-reg-gpt/Project-Systems`, ветка `integration/qr-sklad-operational-mvp-2026-12-13`, файл `Sklad_Proект/Promt_dlya_novogo_chata_QR_Sklad.md` (путь содержит смешанные кириллические/латинские символы).
- При актуализации сохранять всю предыдущую историю и добавлять новые датированные дополнения; не заменять большой файл краткой сводкой.
- Публичный `k-sharov-reg-gpt/qr-sklad-ci` — только изолированное allowlisted CI-зеркало, не source of truth и не deployment source. Его публичный Universal Prompt сокращён и не является полной копией приватного документа.
- Публичная версия проверена чтением после коммита `521a743e665130174d38e6bd02a9612be4b46c81`, размер около 8.1 КБ. Не публиковать приватную историю, внутренние документы, production-конфигурацию, секреты, реальные складские/клиентские данные, логи или бэкапы.
- Новые существенные результаты вносить сначала в приватный полный документ, затем при необходимости обновлять reviewed safe public summary и проверять чтением обратно.

### Проверки и CI — подтверждённые результаты
- Test VM: Python 3.12.3; создана `QR_Sklad/.venv`; установлены pytest 9.2.0, hypothesis 6.177.1, pypdf 6.21.4, psycopg 3.3.10 + binary, PyYAML 6.0.5.
- Migration runner unit tests: `PYTHONPATH=QR_Sklad QR_Sklad/.venv/bin/python -m pytest QR_Sklad/tests/test_migration_runner.py -v` — 15 passed.
- Полный backend suite: `PYTHONPATH=QR_Sklad QR_Sklad/.venv/bin/python -m pytest -q -ra QR_Sklad/tests` — 287 passed, 129 skipped, 0 failed. Большинство skip — PostgreSQL integration без `QR_SKLAD_TEST_DSN`; часть требует API runtime login role. Это не доказывает staging/runtime/production readiness.
- Public mirror CI run `49871306475`, commit `d847a00a9372d406ff60a2370e99aac501b9cdae`: 4 jobs SUCCESS; backend 439 passed + 4 subtests; migration repeat, compileall, web build/typecheck, deployment config syntax, staging release bundle validation; disposable PostgreSQL 16 backup/restore counts 82:140:35.
- Public mirror CI валидирует только allowlisted snapshot, не private-source CI, staging runtime или production. Private-source Actions runner allocation blocker; не повторять запуск вслепую.
- PR #14 на момент фиксации OPEN, DRAFT, NOT MERGED. Перед дальнейшими действиями перепроверить статус.

### Test PostgreSQL — фактическое состояние
- Test VM `qr-sklad-test`, Ubuntu 24.04, PostgreSQL 16.16, DB `qr_sklad_test`.
- В кластере только DB `postgres` и `qr_sklad_test`; обе принадлежат postgres. Других `_test`, `_staging`, `_drill` DB нет.
- `qr_sklad_owner` — NOLOGIN. `qr_sklad_migrator` — LOGIN, ограниченная роль: нет SUPERUSER/CREATEDB/CREATEROLE/REPLICATION/BYPASSRLS.
- Выполнено `GRANT qr_sklad_owner TO qr_sklad_migrator WITH INHERIT FALSE, SET TRUE`, без ADMIN OPTION; SET ROLE/RESET ROLE проверены.
- Схема `qr_sklad` создана вручную, owner `qr_sklad_owner`, ACL пустой/default ACL.
- `qr_sklad_meta` отсутствует; миграции 0001–0035 не применены; relations count = 0.
- API/worker login roles отсутствуют. Migrator и owner имеют CONNECT/TEMP, database CREATE = false.
- Migration runner к этой DB НЕ запускался. Пустая вручную созданная схема без ledger должна fail-closed. Не удалять/пересоздавать DB/schema и не обходить guards.

### Migration runner и bootstrap/ownership blocker
- `QR_Sklad/qr_sklad_runtime/migrate.py` прочитан, но не запускался на test DB.
- Runner проверяет DB suffix `_test/_staging/_restore/_drill`, PostgreSQL major 16, последовательную нумерацию и SHA256 ledger; fail-closed при schema без ledger, пустом ledger с объектами, mismatch или отсутствующей ledger table; advisory lock; транзакция migration + ledger insert; внешний BEGIN/COMMIT; обязательный `QR_SKLAD_MIGRATION_CONFIRM`.
- Runner сам не делает `SET ROLE qr_sklad_owner`; объекты создаются от DSN login role, если не реализована другая ownership схема. Ограниченный migrator не имеет database CREATE.
- Bootstrap/ownership остаётся blocker: спроектировать и проверить безопасный механизм до применения миграций. Не расширять роль привилегиями временно и не запускать runner в текущем состоянии.

### SQL и security review
- Migration 0001 создаёт core stock/business tables, FK/check/indexes и append-only guards для `stock_events`, `stock_movements`, `audit_log`; `try_reserve_stock(uuid,numeric)` требует положительное количество и атомарно резервирует доступный good stock вне transit.
- SECURITY DEFINER functions встречаются в миграциях 0020–0027 и 0031–0035. Большинство фиксируют `search_path=pg_catalog,qr_sklad`, часто REVOKE PUBLIC EXECUTE.
- Некоторые функции проверяют активность actor, но не связывают actor с identity вызывающего DB пользователя; риск actor spoofing зависит от API и EXECUTE grants. Не объявлять confirmed exploit без дополнительной проверки.
- `least_privilege_roles.sql` — DBA-run шаблон, ожидает precreated login roles и psql vars; создаёт NOLOGIN API/worker groups, schema/table/function grants. Широкий API DML потенциально позволяет обходить бизнес-правила; требует отдельного grant-to-endpoint review.
- Предварительный verifier перечислил 65 API и 5 worker function grants; 27 API и 3 worker names явно не найдены. Это coverage gap для сверки, не автоматически уязвимость.
- `test_schema.py`, `test_auth_worker.py`, `test_commands.py` статически рассмотрены, PostgreSQL integration не запускались. Охват включает append-only stock ledger, concurrent reservations/transfers/custody, separation of duties, holds, idempotency, auth/worker, audited overrides.

### Staging verifier — ограничения
- `staging_verify_hardening.py` статически рассмотрен: требует API/worker DSN env и sslmode verify-full; read-only psycopg transactions; проверяет PG major, TLS/direct identity, role attributes/memberships, ownership, ACL/effective privileges, ledger presence/count.
- Не проверяет полный migration versions/checksums, не фиксирует ожидаемое staging DB name и не выполняет policy comparison. Это inventory/report, не security PASS и не production readiness.

### Staging/runtime остаются НЕПРОВЕРЕННЫМИ
Требуется отдельный изолированный staging:
1. deploy exact reviewed source SHA;
2. проверить реальные login identities мигратора/API/worker и grants;
3. API/worker startup, health/smoke;
4. TLS trusted chain и реальный Nginx↔application traffic;
5. negative DDL/DML и доступ к migration ledger;
6. E2E workflows на disposable data;
7. backup/restore + rollback rehearsal;
8. exact source ↔ public mirror SHA parity;
9. live MoySklad provider connectivity.
Не отмечать выполненными без evidence.

### Старый серверный checkout и production boundary
- Старый checkout `qr-sklad-server`, main HEAD `57c8e11997929777cca2bb0566630a6f5bf950fe`, содержит FastAPI scaffold с единственным GET /health; canonical `QR_Sklad/qr_sklad_runtime` в этом checkout отсутствует.
- Main и integration ветки разошлись; старый VM checkout отстаёт и имеет собственные отличия. Не делать pull, branch switch, merge, deploy или service restart на старом VM без отдельного разрешения.
- Production VM — production. Без отдельного explicit approval запрещены package/runtime install, тестовый harness, DB/role/migration, SQL grants, deploy, restart и network/service changes.
- Ассистент не имеет SSH доступа; команды выполняет пользователь. Не утверждать, что production изменён, проверен, мигрирован или cutover завершён без подтверждённых действий.
- Локально отмечались untracked/modified `QR_Sklad/web/package.json`, `package-lock.json` и `staging_verify_hardening.py`; не считать committed/release-approved и не чистить/коммитить без согласования.

### Следующие приоритеты
1. Сохранять полную историю в приватном Universal Prompt; добавлять датированные блоки, не сокращать исходник.
2. Решить migration bootstrap и ownership без ослабления least privilege; сначала review/design, затем disposable DB test.
3. Сверить migration grants/functions с API/worker endpoints и провести actor identity/spoofing review.
4. Разобрать 129 skipped tests; подготовить disposable PostgreSQL integration setup с API/worker roles.
5. Расширить staging verifier: exact DB identity, полный migration version/checksum inventory, policy comparison и distinction report vs PASS.
6. Получить isolated staging runtime evidence по checklist.
7. Проверять PR #14 и private-source CI runner blocker актуально перед действиями.
8. Публичное зеркало обновлять только после exact-file security review; оно не deployment source.

### Принцип доказательности
Разделять source review, unit tests, CI mirror success, disposable DB tests, staging runtime evidence и production evidence. Не подменять одно другим. Для каждого нового результата сохранять дату, источник/команду, точный outcome, ограничения и следующий blocker. Не раскрывать secrets или private production details в public prompt.


## Журнал проверки мигратора — 2026-12-17 (обновление)

### Python test environment
- На отдельном тестовом checkout подтверждена версия Python 3.12.3; модуль `venv` доступен.
- Создано изолированное виртуальное окружение вне репозитория. Установлены зависимости строго из `QR_Sklad/requirements-test.lock` командой `pip install --require-hashes`; pip сообщил об успешной установке всех закреплённых пакетов (включая pytest 9.2.0, hypothesis 6.177.0 и psycopg 3.3.10). Это подтверждает установку зависимостей, но не выполнение тестов.
- Попытка запуска через системный `python` не состоялась: команда отсутствует; использовать interpreter виртуального окружения или `python3`.
- CI backend workflow использует Python 3.12, lock-файл с `--require-hashes`, а полный набор `QR_Sklad/tests` включает PostgreSQL/API/worker проверки и отдельный шаг применения миграций к disposable CI database. Не запускать полный набор на тестовой машине до подтверждения изолированной DSN/базы и ролей: workflow способен применять миграции.

### Migration tests — предварительный review
- Прочитаны `QR_Sklad/tests/test_migration_runner.py` и `QR_Sklad/tests/postgres/test_migration_ledger.py`.
- Unit-файл проверяет нормализацию внешних BEGIN/COMMIT, непрерывную нумерацию 0001–0035, PostgreSQL major/database identity guards и переключение роли migrator → owner с fake connection; по видимому содержимому не требует реального PostgreSQL соединения.
- PostgreSQL ledger-файл пропускается только если `QR_SKLAD_TEST_DSN` не задан; при наличии DSN читает ledger и проверяет отсутствие доступа у runtime roles. Его ожидания предполагают наличие всех 35 применённых миграций и соответствующих runtime roles — на пустой bootstrap ledger эти проверки не являются подходящим acceptance run.
- Следующий безопасный шаг: выполнить только `test_migration_runner.py` с `env -u QR_SKLAD_TEST_DSN`, `PYTHONPATH=QR_Sklad` и interpreter из изолированного venv. До получения вывода тесты считать НЕЗАПУЩЕННЫМИ.
- Не выполнять миграции, полный PostgreSQL suite, установку пакетов в системный Python или изменения базы без отдельного подтверждения disposable environment и плана.

### Evidence boundary
- Установка pinned test dependencies подтверждена выводом pip пользователя; unit tests пока не подтверждены.
- PostgreSQL ledger acceptance, runtime integration, staging и production остаются НЕПРОВЕРЕННЫМИ. Не повышать статус до PASS без фактического вывода и точной среды выполнения.


## Результат unit-тестов migration runner — 2026-12-17

- На `qr-sklad-test`, checkout `~/Project-Systems`, выполнена команда:
  ```bash
  cd ~/Project-Systems && env -u QR_SKLAD_TEST_DSN PYTHONPATH=QR_Sklad ~/qr-sklad-migrator-test-venv/bin/python -m pytest -q -ra QR_Sklad/tests/test_migration_runner.py
  ```
- Фактический результат из терминала пользователя: `20 passed in 0.59s`.
- `QR_SKLAD_TEST_DSN` явно удалена из окружения на время запуска; тест запускался из изолированного venv, без подключения этого тестового файла к PostgreSQL.
- Статус: migration runner unit tests — PASS (20/20) на указанном checkout и Python venv. Это не является доказательством успешного применения миграций, PostgreSQL integration, runtime role/ACL acceptance или staging/production readiness.
- Следующий этап — статический review `migrate.py` и миграций/прав доступа; не запускать миграции или PostgreSQL suite до отдельного подтверждения безопасной disposable DB и согласованного плана.


## Статический review migration runner — 2026-12-17

Проверен файл `QR_Sklad/qr_sklad_runtime/migrate.py` из source repo `k-sharov-reg-gpt/Project-Systems`, branch `audit/migrator-owner-role-2026-12-17`, HEAD ранее зафиксирован как `a1b577ac6ec4e8e7de64151c68b314bcf82b8df7`. Просмотрены также unit tests, DBA bootstrap SQL и migration 0001/0030. Это review исходного кода, без запуска runner и без подключения к PostgreSQL.

### Подтверждённые защитные механизмы
- Runner требует отдельную env-подтверждающую строку и DSN из `QR_SKLAD_MIGRATION_DSN`; без них отказывается запускаться.
- До SQL проверяет session login/current role, переключается на `qr_sklad_owner`, ограничивает database suffix и PostgreSQL major version 16.
- Проверяет непрерывность migration filenames и ledger versions, наличие/отсутствие схем и ledger, совпадение checksum для уже применённых файлов.
- Каждая новая миграция и её ledger row выполняются внутри одного `conn.transaction()`; transaction-scoped advisory lock и повторная проверка версии защищают от параллельных runner процессов.
- SQL-файлы остаются неизменными; outer transaction markers удаляются из execution copy. Migration 0030 не имеет внешней пары BEGIN/COMMIT, но всё равно выполняется внутри runner transaction.

### Замечания для исправления/усиления до DB acceptance
1. **Нормализация SQL не является полноценным SQL lexer.** В `normalize_migration_sql()` (примерно строки 33–85) распознавание standalone BEGIN/COMMIT выполняется до полного учёта состояния block comments и обычных quoted strings. Состояние dollar-quoted body отслеживается, но block-comment state между строками не сохраняется. Поэтому строка, похожая на transaction marker внутри многострочного комментария/строкового литерала, может быть ошибочно принята за внешний маркер. Текущие 20 unit tests и проверка существующих миграций покрывают простые outer markers и dollar-quoted function body, но не эти lexical edge cases. Рекомендация: использовать проверенный SQL lexer либо сделать state machine для single/double quotes, dollar quotes, line comments и nested block comments; добавить adversarial unit tests. До этого не считать нормализатор универсально безопасным для произвольных будущих migration SQL.
2. **Runner не перепроверяет ownership/ACL ledger и application schema.** `_initialize_ledger()` (примерно строки 134–175) проверяет наличие схемы/таблицы, количество объектов и ledger consistency, но не проверяет владельца `qr_sklad`, `qr_sklad_meta` и `schema_migrations`, а также эффективные привилегии/ACL. DBA bootstrap проверяет владельца существующей пустой `qr_sklad` и создаёт metadata schema/table от owner role, однако runner не доказывает, что эти инварианты остались неизменными к моменту запуска. Рекомендация: добавить fail-closed catalog checks для владельцев и критичных ACL до чтения ledger/DDL; тестировать их на disposable PostgreSQL.

### Текущий статус доказательств
- `test_migration_runner.py`: 20 passed in 0.59s на `qr-sklad-test`, с `QR_SKLAD_TEST_DSN` удалённой из окружения; unit-only результат подтверждён пользователем.
- Static review: выполнен на уровне runner/bootstrap/выбранных SQL; выявлены два пункта выше. Полный аудит всех 35 SQL migrations, SECURITY DEFINER, grants и runtime actor identity не завершён.
- Миграции не запускались; PostgreSQL integration, staging и production остаются НЕПРОВЕРЕННЫМИ. Следующий этап — исправить/обсудить два замечания, затем спроектировать disposable PostgreSQL acceptance без доступа к production.


## Усиление migration runner — код подготовлен, тесты ожидаются (2026-12-17)

В source repository `k-sharov-reg-gpt/Project-Systems`, branch `audit/migrator-owner-role-2026-12-17`, подготовлены изменения:
- `QR_Sklad/qr_sklad_runtime/migrate.py`: нормализатор внешних BEGIN/COMMIT заменён на SQL lexical scanner с состояниями single-quoted strings, double-quoted identifiers, tagged dollar-quoted bodies, line comments и вложенных block comments. Маркеры признаются только отдельной строкой в нормальном SQL lexical state.
- Добавлен fail-closed catalog guard перед чтением ledger: `qr_sklad`, `qr_sklad_meta` и `qr_sklad_meta.schema_migrations` должны принадлежать `qr_sklad_owner`; PUBLIC и `qr_sklad_migrator` не должны иметь прямых ACL grants на эти схемы/ledger. Проверки используют `pg_catalog.aclexplode` с default ACL.
- `_initialize_ledger()` теперь требует обе схемы и ledger table, выполняет ownership/ACL guard до чтения ledger count.
- `QR_Sklad/tests/test_migration_runner.py`: добавлены регрессионные тесты для многострочных/вложенных block comments, quoted strings/identifiers, tagged dollar quotes, правильного ownership и каждого ACL drift case.
- Изменения записаны отдельными последовательными коммитами в audit branch; последние blob SHA: migrate.py `eae488e0deab40e4f0e2dcd173699dfee19ffd6b`, test file `d4d53f152f91dfa3292b42821852e9cee6f38496`. Коммиты кода/тестов: `51719dd29d04df4a5089059450972a5a99fb4fbe`, `4e33167093a2961016016d571125f4f9933e1550`, `af4483b045f232a96a95d106485b86cff97ac038`, `b6aa4e2c76cc96e51e3cfadd9439c9c66219f326`, `5cc7a199bfa7b2c50ff12627542069f549f34b5d`.
- **Важно:** это кодовый change set, но тесты ещё НЕ ЗАПУЩЕНЫ. PostgreSQL integration не запускались; никакие миграции не применялись. Перед признанием исправлений готовыми требуется локальный unit test run и review результата; затем отдельно проверить SQL catalog query на disposable PostgreSQL 16 с подготовленными ролями/schema/ledger. Не выполнять миграции в текущей тестовой БД без отдельного плана и явного разрешения.


## Повторный unit-test запуск после hardening patch — 2026-12-17

- Пользователь повторно запустил на `qr-sklad-test` ту же команду с `env -u QR_SKLAD_TEST_DSN` и изолированным venv.
- Фактический вывод: `20 passed in 0.21s`.
- Важно: ожидаемые дополнительные regression cases из последнего change set не появились в результате (количество осталось 20 вместо ожидаемых 35). Это указывает, что локальный checkout на сервере, вероятно, ещё не содержит обновлённый test file/коммиты либо запущен прежний checkout. Не считать новые тесты выполненными и не делать вывод, что hardening patch проверен.
- Следующий безопасный шаг: проверить локальные `git rev-parse HEAD`, текущую ветку и наличие нового теста `test_normalize_ignores_transaction_markers_inside_block_comments` в локальном файле. Не выполнять pull/reset/checkout и не трогать незакоммиченные пользовательские файлы до просмотра статуса.
- Статус: текущий локальный test file — PASS 20/20; hardening regression tests — НЕПОДТВЕРЖДЕНЫ; PostgreSQL acceptance — НЕ ВЫПОЛНЕН.


## Migration runner regression tests — PASS (2026-12-17)

- The test server checkout was initially at stale commit `a1b577ac6ec4e8e7de64151c68b314bcf82b8df7`; its first run of `test_migration_runner.py` reported 20 passed and did not include the newly added tests.
- Fetched branch `audit/migrator-owner-role-2026-12-17`; remote head was `5cc7a199bfa7b2c50ff12627542069f549f34b5d`, five commits ahead of the original checkout.
- To preserve pre-existing local modifications and untracked files, created a detached Git worktree at `~/Project-Systems-migrator-test-20261217` on `5cc7a19`. Original working tree was not reset, cleaned, or overwritten.
- Confirmed the new regression test is present in the isolated worktree.
- Ran:
  ```bash
  cd ~/Project-Systems-migrator-test-20261217 && env -u QR_SKLAD_TEST_DSN PYTHONPATH=QR_Sklad ~/qr-sklad-migrator-test-venv/bin/python -m pytest -q -ra QR_Sklad/tests/test_migration_runner.py
  ```
- Exact result: `35 passed in 0.26s`.
- This was a unit-test-only run with `QR_SKLAD_TEST_DSN` unset. No PostgreSQL connection or application migrations were performed. This result verifies only `QR_Sklad/tests/test_migration_runner.py`, not the full backend suite or a live database migration.


## API actor provenance and test-database runtime-role audit — PARTIAL (2026-12-17)

- Reviewed `QR_Sklad/qr_sklad_runtime/api.py`: authenticated requests call `_auth(environ, ip)`; the handler derives `actor = auth["user_id"]` and idempotency scope from that same authenticated identity. The reviewed handlers perform permission checks through `_require` / `_require_any` before invoking SQL operations.
- `_auth` requires a Bearer token, hashes it, and looks up a non-revoked, unexpired session joined to an active `app_users` row. The returned `user_id` is taken from the database session row, not from the request body. In the reviewed HTTP path, actor spoofing through a body-supplied user ID was not found.
- The reviewed SQL functions for stock holds and emergency paper forms accept `p_actor` and check that the user is active. The API role template grants `EXECUTE` on these functions to `qr_sklad_api`; the role is declared `NOLOGIN NOINHERIT`, and an optional LOGIN role is granted membership via the `api_login_role` psql variable.
- Direct database invocation is a separate trust boundary: if an application LOGIN role can `SET ROLE qr_sklad_api`, a direct SQL caller may be able to supply an arbitrary active `p_actor`, because the reviewed SQL functions do not themselves bind that parameter to the database session identity. This is a conditional risk, not a confirmed exploit or finding about the HTTP API.
- On test host `qr-sklad-test`, no matching systemd service, ordinary Python/Gunicorn/Uvicorn/UWSGI process, or Docker CLI/container was found in the checks performed. PostgreSQL 16 cluster `16-main` is running.
- Read-only catalog query against `qr_sklad_test` found only `qr_sklad_migrator` (LOGIN, non-superuser) and `qr_sklad_owner` (NOLOGIN, non-superuser) among the four queried roles. `qr_sklad_migrator` is a member of `qr_sklad_owner` with `INHERIT=false` and `SET=true`. `qr_sklad_api` and `qr_sklad_worker` were absent from that database at the time of the query.
- Therefore the test database does not currently demonstrate the runtime API-role configuration, and the actual API DSN/login role is unverified. Do not claim that the conditional direct-SQL risk is exploitable on this host.
- No database roles, grants, schema objects, application data, services, or migrations were changed during this audit. The only executed database query in this step was read-only against PostgreSQL catalogs.
- Next safe step: inspect the intended deployment configuration through a secret-safe method to identify the API database login role and verify its membership/SET OPTION. Never print or request the DSN, password, token, or environment secret. Do not install Docker or alter the database merely to complete this audit.


## Runtime role verification procedure confirmed in deployment guide — PARTIAL (2026-12-17)

Reviewed `QR_Sklad/deploy/REMOTE_START_GUIDE.md` in the isolated audit worktree. The guide instructs operators to run `db/operations/least_privilege_roles.sql` with separate `api_login_role` and `worker_login_role` psql variables sourced from deployment role-name variables. It then explicitly requires `STAGING_VERIFICATION_PLAN.md`: direct authentication using separate API/worker credentials, role-attribute checks, positive and negative grant checks, and independent verification. It explicitly states that CI `SET ROLE` does not replace direct authentication against staging login roles.

This is evidence that the deployment guide specifies the intended live-role verification; it does not prove the procedure has been executed or passed on the current test host. The test database previously inspected still has no `qr_sklad_api` or `qr_sklad_worker` roles, and the deployed API DSN/login role remains unverified. Next safe step: inspect the staging verification plan and determine whether its assertions cover membership `INHERIT`/`SET` options and direct login behavior. No database, service, or migration changes were made.


## PostgreSQL 16 runtime-role membership option checks — LOCAL CODE/TEST MILESTONE (2026-12-17)

In isolated worktree `~/Project-Systems-migrator-test-20261217` at HEAD `5cc7a19`, the least-privilege provisioning SQL now explicitly grants the API and worker login roles membership in their runtime groups with `WITH INHERIT TRUE SET TRUE`. The staging verifier reads `pg_auth_members.inherit_option` and `set_option` and requires exactly the expected direct membership with both options true. The PostgreSQL auth-worker test was updated to assert these membership flags, and unit tests cover expected and unsafe membership-option cases.

Local verification completed successfully with the test DSN unset: staging-preflight and migration-runner tests reported **43 passed in 0.26s**, and `py_compile` passed for the staging verifier and PostgreSQL auth-worker test. These are local code/unit-test results only. No direct API/worker PostgreSQL authentication, staging rollout, migration, database change, or production verification was performed. The isolated worktree changes have not been committed or deployed.


## Staging gate documentation aligned with PostgreSQL 16 membership options — LOCAL DOC/TEST MILESTONE (2026-12-17)

Updated `QR_Sklad/deploy/STAGING_VERIFICATION_PLAN.md` in the isolated worktree to make the direct-login gate explicitly require `pg_auth_members.inherit_option = true` and `pg_auth_members.set_option = true`, aligning the written staging procedure with the provisioning SQL, staging verifier, and auth-worker test assertions.

Final local check after this documentation change: `git diff --check` passed; staging-preflight plus migration-runner tests reported **43 passed in 0.23s** with `QR_SKLAD_TEST_DSN` unset; `py_compile` passed for the staging verifier and PostgreSQL auth-worker test. This remains local code/documentation and unit-test evidence only. No staging direct-login gate, database migration/change, service action, or production verification was performed. The isolated worktree changes remain uncommitted and undeployed.


## Standalone staging direct-role verifier workflow prepared — LOCAL/PENDING (2026-12-17)

Created `.github/workflows/qr-sklad-staging-role-verifier-only.yml` in the isolated worktree. It is manually dispatched with an explicit isolated-staging confirmation, uses the protected `qr-sklad-staging` GitHub environment and API/worker secrets, checks both DSNs require `sslmode=verify-full` without printing values, and runs `qr_sklad_runtime.staging_verify` without invoking the migration runner or requiring a migration DSN.

Local validation: `git diff --check` passed and `python3` with PyYAML reported `YAML syntax OK`. `actionlint` is not installed, so GitHub Actions-specific lint remains pending. The workflow has not been pushed or run; staging credentials/endpoints and direct-login verification remain unconfirmed. No database, migration, service, or production action was performed.
