# Backlog разработки SEO Optimus AI

Версия 1.1 | Обновление 18.12.2026: T00–T11 DONE, T12–T36 TODO. Источник приемки — PRD, API, DATABASE, SECURITY, DESIGN, PROMPTS. Txx immutable identifiers. Оценки S (до 1–2 рабочих дней), M (2–5), L (5–10+) условные и уточняются после spike. Каждая задача должна содержать код, тесты, документацию, evidence и статус. Не начинать зависимую задачу при незакрытом обязательном контракте. Статусы TODO / IN_PROGRESS / BLOCKED / DONE. Релизные группы ROADMAP.md.

## R0 — Foundation
| ID | Задача / размер | Depends | Deliverable и acceptance |
|---|---|---|---|
| T00 | Bootstrap / M | — | Monorepo apps/web/api/worker, packages, infra, Docker Compose Postgres+pgvector/Redis/object storage, .env.example, Makefile, health checks, CI lint/type/test, lockfiles. `make setup/dev/test` работает локально; нет live API. |
| T01 | Auth + tenant boundaries / L | T00 | OIDC adapter/dev mock, users/workspaces/memberships/projects/project_members, role policies, RLS scoped transaction, CRUD/markets/domains, project selector. Cross-tenant API/worker/DB tests, missing scope fails closed. FR-01. |
| T02 | Job engine / L | T01 | jobs/steps/events/outbox/schedules, Celery workers, lease/heartbeat/reaper, 202 + SSE/poll, cancel/retry, idempotency. Crash recovery + duplicate deliveries tests, no stuck job. |
| T03 | Provider gateway + cost / L | T02 | Secret store abstraction, adapters/capability registry, quote/atomic reserve/ledger, workspace and project budgets, kill switch, typed errors, retry policy. Concurrent reservations cannot exceed caps; unknown receipt held. FR-16. |
| T04 | UI shell / M | T01,T02 | Design tokens, localization, responsive nav, jobs drawer, typed API client, empty/error/partial states, accessible table/filter. E2E project switch and reconnect. |
| T05 | Security + observability baseline / M | T00–T04 | Redacted audit events, OTel metrics/logs, SSRF safe fetcher, dependency/secret scans, scoped object storage, auth/CSRF tests, backup dev drill. NFR-04 gates. |

### Статус T00 — 02.12.2026

- **Status:** DONE. **Owner:** Codex. **Started:** 27.11.2026. **Completed:** 02.12.2026. Публичное размещение в appleman9709/seo-soft разрешено пользователем; оба jobs обязательного CI успешны.
- **Объем:** шаги 1–9 раздела 4.1 [Plan.md](./Plan.md) DONE. Итоговая локальная и удаленная приемка bootstrap пройдена; T01 не начат.
- **Acceptance evidence:** вне песочницы подтверждены Python 3.15.2, Node.js 26.13.0, npm 11.20.0, pnpm 12.23.0, GNU Make 3.81 и Git 2.54.0. Проверены Python stdlib, выполнение Node.js и временная Make-цель. Установлены pnpm и Docker toolchain через Homebrew. `colima status --profile seo-optimus`, `docker --context colima-seo-optimus version` (Client 29.10.1 / Server 29.5.2) и Compose 5.8.0 успешны; запуск hello-world через Compose завершился exit 0, временный контейнер удален. Команды, версии и ошибки — в разделе 4.3 [Plan.md](./Plan.md).
- **Evidence шага 2:** созданы web/API/worker, общий backend/contracts, infra/tests/scripts; API и worker импортируют общий backend, web использует contracts через `workspace:*`. JSON/TOML, 19 ожидаемых каталогов, Python-синтаксис и source imports проверены. Offline-связка pnpm, список 3 workspace-проектов, native TypeScript import и последующая offline/frozen-установка завершились exit 0. Автоматически создан lockfile для pnpm и локальных связей; внешние зависимости приложения еще не добавлены. Команды, ограничения и ошибки — раздел 4.4 [Plan.md](./Plan.md).
- **Files changed:** корневые workspace-манифесты, [requirements.in](./requirements.in), [README.md](./README.md), [.gitignore](./.gitignore), [.editorconfig](./.editorconfig), пакеты в [apps/](./apps/) и [packages/](./packages/), каталоги [infra/](./infra/), [tests/](./tests/) и [scripts/](./scripts/), [Plan.md](./Plan.md), [TASKS.md](./TASKS.md). Полный перечень сгруппирован в разделе 4.4 плана. На предыдущем шаге подготовлен локальный runtime Colima `seo-optimus` без изменения глобального Docker context.
- **Evidence шага 3:** uv workspace и [uv.lock](./uv.lock), точные Python/JS версии, strict TS/typed ESLint, ruff/mypy strict/pytest настроены. Ruff check/format, mypy (5 source files), ESLint, tsc typecheck/build прошли. Pytest: 7 passed за 0.09 s. Чистые offline Python/JS установки по lockfiles, сборка и импорт трех wheels, `uv pip check` (45 пакетов), отрицательные TS/ESLint probes и неизменность lockfile hashes подтверждены. Версии, команды и журнал ошибок — раздел 4.5 [Plan.md](./Plan.md).
- **Файлы шага 3:** [pyproject.toml](./pyproject.toml), [uv.lock](./uv.lock), Python-манифесты и `py.typed`, общая [Pydantic-модель](./packages/backend/src/seo_optimus_backend/schemas.py), [unit tests](./tests/unit/test_validation.py), [tsconfig.json](./tsconfig.json), [web tsconfig](./apps/web/tsconfig.json), [ESLint config](./eslint.config.mjs), root/web JS-манифесты и pnpm-lock, версии интерпретаторов, документация и A10 в [ARCHITECTURE.md](./ARCHITECTURE.md). Полный перечень — раздел 4.5 плана.
- **Evidence шага 4:** официальный Compose с manifest digest pins: PostgreSQL 17.12 + pgvector 0.8.7, Redis 8.2.11, Garage 2.6.0. Все три сервиса healthy в colima-seo-optimus; Engine mappings и macOS lsof подтвердили только 127.0.0.1:15432/16379/13900. Случайные credentials генерируются один раз в игнорируемом каталоге, права 0700/0600; service logs без secret values. SQL/vector, Redis auth, S3 readback/private bucket, negative credentials, idempotent init и persistent named volumes проверены. Первоначальный integration run: 6 passed за 7.76 s, включая recreate/readback трех сервисов и cleanup собственных fixtures. После добавления log check: 13 passed, 1 skipped за 0.98 s (7 unit + 6 infra; ранее пройденный recreate повторно не запускался). Каждый из 7 infra checks пройден. Ruff check/format и strict mypy прошли; новые файлы включены в постоянный scope mypy. Команды и ошибки — раздел 4.6 [Plan.md](./Plan.md).
- **Файлы шага 4:** [Compose](./infra/compose/compose.yaml), [Redis config](./infra/compose/redis.conf), [Garage config](./infra/compose/garage.toml), [init_local_infra.py](./scripts/init_local_infra.py), [integration tests](./tests/integration/test_local_infra.py), scope mypy в [pyproject.toml](./pyproject.toml), A11 в [ARCHITECTURE.md](./ARCHITECTURE.md), [infra README](./infra/README.md), root/tests/scripts README и документы статуса. Dependencies/lockfiles не менялись; read-only attachment не редактировалось.
- **Evidence шага 5:** FastAPI/web operational live/ready, bounded uncached SQL/Redis/S3 probes, server request ID, sanitized status; отдельная неадминистративная SQL probe role, negative CREATE TABLE. Celery bootstrap echo использует synthetic UUID/JSON/TTL, CLI ждет real worker receipt. Потеря каждой зависимости дает 503 в API/web и exit 1 в worker ready, live остается успешной; восстановление проверено. Без worker очередь не дает ложный успех. Python unit: 15 passed (0.67 s); Node: 7 passed; real runtime smoke с stop/restart dependencies: 7 passed (32.56 s). Infra smoke: 6 passed, 1 skipped (0.77 s; ранее пройденный recreate не повторялся). Default unit+integration без flags: 15 passed, 14 skipped (0.32 s). Ruff/format, mypy 17 files, typed ESLint, Next route typegen/strict tsc, production Next build, frozen offline pnpm install и uv pip check (60 compatible packages) прошли. Browser: ready/API-down с unknown checks; 375 px без horizontal overflow, Tab focus. Временные процессы остановлены, Compose healthy; секреты в runtime/service logs не найдены. Полные команды и ошибки — раздел 4.7 [Plan.md](./Plan.md).
- **Файлы шага 5:** entrypoints в [API](./apps/api/src/seo_optimus_api/main.py), [worker](./apps/worker/src/seo_optimus_worker/), [web](./apps/web/src/app/); общие [health](./packages/backend/src/seo_optimus_backend/health.py)/[local settings](./packages/backend/src/seo_optimus_backend/local.py); [probe setup](./scripts/init_local_probe.py), [queue CLI](./scripts/check_local_queue.py); [Python tests](./tests/unit/test_health.py), [runtime smoke](./tests/integration/test_local_runtime.py), [Node tests](./apps/web/src/lib/health.test.ts), infra log check; manifests/uv.lock, Next/TS/ESLint/gitignore configs; API/DATABASE/ARCHITECTURE/README, infra/tests/scripts README и статусные документы. Read-only attachment не изменялось.
- **Evidence шага 6:** [safe example](./.env.example), typed immutable Pydantic/server-side TS settings, env precedence, unknown/public keys и invalid ports/flags/budget rejection; fixed loopback/roles/credential paths. API/web startup используют порты settings; private-file readers проверяют permissions/symlinks/format. Offline validation: CONFIG_VALID/CONFIG_AND_LOCAL_FILES_VALID. Python: 54 unit passed; default unit+integration: 54 passed, 14 skipped. Node: 42 passed; web invalid startup exit 1 с sanitized CONFIG_INVALID. Ruff/format, mypy (21 files), typed ESLint, strict TS/Next typegen и production Next build прошли. Real runtime на 18100/13100 с stop/restart dependencies: 7 passed (32.07 s); infra: 6 passed, 1 skipped (0.77 s). Compose config valid, все три сервиса healthy; временные приложения остановлены, секретов в проверенных логах нет. Ошибки типов test environment/template expression исправлены; правила не отключены. Полные результаты — раздел 4.8 [Plan.md](./Plan.md).
- **Файлы шага 6:** [.env.example](./.env.example), [Python config](./packages/backend/src/seo_optimus_backend/config.py), [web config](./apps/web/src/lib/config.ts), [local readers](./packages/backend/src/seo_optimus_backend/local.py)/health adapters, [API launcher](./apps/api/src/seo_optimus_api/__main__.py), worker entrypoint/health/broker settings, [web launcher](./apps/web/run-next.mjs)/Next config/health/package scripts, [Compose](./infra/compose/compose.yaml), [preflight](./scripts/check_config.py)/probe setup, Python/Node configuration tests и integration config consumers; README/infra/scripts/tests docs, API/ARCHITECTURE/SECURITY, Plan/TASKS. Dependencies/lockfiles, DB schema и read-only attachment не менялись.
- **Evidence шага 7 (02.12.2026):** Alembic 1.20.1/SQLAlchemy 2.1.9, реальная `0001_bootstrap` с pgcrypto/vector без product tables; explicit local operator CLI, transaction/advisory lock, sanitized failure, runtime без operator credentials. Fresh/repeat/preexisting extensions/rollback recovery/unknown revision/denied probe: 5 passed (0.41 s) на UUID-БД из template0 с cleanup. Dev DB upgrade/current/check прошли, head 0001_bootstrap; previous-version upgrade N/A, bootstrap downgrade запрещен для сохранения ранее существовавших extensions. Offline FastAPI export → JSON → generated types + openapi-fetch client; stable operation IDs, 503, web integration, runtime JSON validation сохранена. Schema/client drift и negative drift проверены без перезаписи. Python default: 62 passed, 19 skipped (1.25 s); Node: 4 client + 42 web passed. Ruff/format, mypy 29 files, strict TS/typed ESLint, production Next build и frozen offline pnpm install прошли; uv pip check: 64 compatible packages. Real runtime: 7 passed (31.85 s); infra: 6 passed, 1 skipped (0.74 s). Colima была остановлена, восстановлена штатным запуском; strict peer конфликт генератора решен изоляцией TS5 toolchain, import/type/deprecation errors исправлены без ослабления правил. Полный журнал — раздел 4.9 [Plan.md](./Plan.md).
- **Файлы шага 7:** [migration environment/config/revision](./infra/migrations/), [local migration CLI](./scripts/migrate_local.py), [OpenAPI export](./scripts/export_openapi.py)/[pipeline](./scripts/openapi.mjs), [schema JSON](./packages/contracts/schemas/openapi.json)/[generated types](./packages/contracts/src/schema.ts)/[typed client](./packages/contracts/src/client.ts), [isolated codegen](./tools/openapi/package.json), [API operation IDs](./apps/api/src/seo_optimus_api/main.py)/[web health consumer](./apps/web/src/lib/health.ts), new Python/Node tests, scripts package marker, manifests/locks/workspace/tsconfig/pytest/mypy scope; root/contracts/infra/scripts/tests README, API/DATABASE/SECURITY/ARCHITECTURE, Plan/TASKS. Existing volumes/credentials сохранены; live providers/CMS не подключались.
- **Evidence шага 8:** все 11 Make commands реализованы и выполняют реальные проверки с nonzero при ошибке. Locked setup сохраняет `.env`/credentials (SHA snapshots до/после совпали); dev smoke достиг readiness, исполнил real queue receipt, завершил свои apps. Make check: Ruff/format, mypy 35 files, typed ESLint, strict TS contracts/web/e2e, production Next build/drift passed; 68 Python unit (1.65 s), 46 Node, 4 bootstrap security (0.20 s), 1 deterministic load (0.14 s). Make integration: 18 passed, 1 skipped (32.80 s); e2e Chromium 1440/375: 2 passed (2.8 s), обязательный LOCAL_APPS_STOPPED. Negative Make probes, process-group/duplicate SIGTERM regression passed. Next dev→build types collision, initial Playwright CJS config и teardown leftovers исправлены; свои остаточные процессы остановлены после проверки их scope. Playwright 1.65.1 без age exceptions; actionlint 1.7.12 workflow exit 0. CI config с SHA-pinned actions/read-only token; фактического GitHub run нет (Git/remote отсутствуют). Полный журнал — раздел 4.10 [Plan.md](./Plan.md).
- **Файлы шага 8:** [Makefile](./Makefile), [CI workflow](./.github/workflows/ci.yml), [configure](./scripts/configure_local.py)/[dev supervisor](./scripts/dev.py)/[teardown observer](./scripts/check_local_stopped.py), [commands regression unit](./tests/unit/test_local_commands.py), [browser suite/config](./tests/e2e/), [security](./tests/security/test_bootstrap_security.py)/[load](./tests/load/test_bootstrap_load.py), [Next config](./apps/web/next.config.mjs)/dev+production tsconfigs, root manifest/pnpm-lock/typecheck/mypy scope; README/infra/scripts/tests docs, ARCHITECTURE, Plan/TASKS. Python dependencies/uv.lock и DB schema не менялись; existing volumes/credentials сохранены. Chromium/actionlint установлены для локальной проверки.
- **Evidence шага 9:** итоговые `make setup`, config/private-file check, dev smoke с real queue, `make migrate`, actionlint прошли. Чистая временная копия 120 source files по gitignore: новая .venv/node_modules, locked setup и полный check успешны; local credential values в исходниках не найдены, исходные .env/.data hashes сохранены. После исправления preflight `make check`: 68 Python unit (1.78 s), 46 Node, 4 security (0.20 s), 1 load (0.13 s), strict lint/types/build/drift — exit 0. `RUN_LOCAL_INFRA_RECREATE=1 make test-integration`: **20 passed, 0 skipped, 41.87 s**, fresh migration и persistence/readback всех трех сервисов; непосредственно затем `make test-e2e`: **2 passed, 2.8 s + LOCAL_APPS_STOPPED**. Fresh revision 0001_bootstrap пройдена, previous-version upgrade N/A. Первый e2e startup failed; изолированно воспроизведен TIME_WAIT/EADDRINUSE preflight, добавлены SO_REUSEADDR/DEV_PORT_UNAVAILABLE и реальный TCP regression (активный listener блокирует запуск). Исходный raw errno первого сбоя не записан; полный повтор успешен. Полный журнал — раздел 4.11 [Plan.md](./Plan.md).
- **GitHub acceptance шага 9:** [PR #23](https://github.com/appleman9709/seo-soft/pull/23), ветка codex/t00-bootstrap, code commit [b3d29e8f0fffd5c2e8e6de7bd9539deba7d4197e](https://github.com/appleman9709/seo-soft/commit/b3d29e8f0fffd5c2e8e6de7bd9539deba7d4197e). [CI run 46905902356](https://github.com/appleman9709/seo-soft/actions/runs/46905902356) completed/success 02.12.2026 14:46:55 UTC, head_sha проверен. `checks` SUCCESS: clean locked setup, strict lint/types, 74 unit (6.39 s), 46 Node, 4 security (0.50 s), 1 load (0.34 s), build и schema/client drift. `local-stack` SUCCESS: healthy Compose, MIGRATION_OK, 20 integration passed/1 skipped (36.28 s), 2 Chromium e2e passed (5.4 s), LOCAL_APPS_STOPPED, service cleanup. Recreate skip закрыт отдельным локальным RUN_LOCAL_INFRA_RECREATE=1: 21 passed/0 skipped (39.98 s). Повторный setup и SHA snapshots config/credentials неизменны. Первые Linux runs выявили Redis ACL UID и Garage RPC file EACCES; оба исправлены без ротации ключей, chmod host files или добавления Garage capabilities. Полный журнал — 4.12 [Plan.md](./Plan.md).
- **Файлы шага 9:** [supervisor](./scripts/dev.py), [runtime integration tests](./tests/integration/test_local_runtime.py), [Compose](./infra/compose/compose.yaml), [Redis config](./infra/compose/redis.conf)/[entrypoint](./infra/compose/redis-entrypoint.sh), [Garage config](./infra/compose/garage.toml), [bootstrap](./scripts/init_local_infra.py), [unit commands](./tests/unit/test_local_commands.py)/[infra tests](./tests/integration/test_local_infra.py), [workflow](./.github/workflows/ci.yml), README/infra/scripts/tests docs, [SECURITY](./SECURITY.md), [ARCHITECTURE](./ARCHITECTURE.md), [Plan](./Plan.md) и этот backlog. Зависимости/lockfiles, API/client и DB schema не менялись.
- **Known limitations and blockers:** блокеров приемки T00 нет; локально проверены macOS arm64/containers linux-arm64 и remote Ubuntu 24.04 x64. Security/load/e2e охватывают bootstrap, не полную tenant/SSRF/CMS/axe/business/SLO/evals приемку. Product schema/app/migrate/backup roles/RLS, scoped storage/durable jobs — T01/T02/T05. Production vault/config/migration principal и T03 ledger впереди; local supervisor не production supervisor. Garage single-node не подтверждает HA/restore/full S3 parity. Исходники опубликованы отдельной веткой/PR, main не менялся; секреты и generated build/cache output исключены. После code acceptance меняется только итоговая документация.
- **Next dependency:** T01 — auth + tenant boundaries (TODO); в текущем запуске не начиналась. Live SEO/LLM/GSC API, CMS и платные вызовы не запускались.

### Статус T01 — 07.12.2026

- **Status:** DONE — локальная приемка и оба jobs remote CI успешны. **Owner:** Codex. **Started / Completed:** 07.12.2026.
- **Acceptance:** FR-01 local slice: pinned-key OIDC validator/explicit dev mock, users/workspaces/memberships/projects/project_members, role permission sets, scoped repository/worker recheck, eight-table FORCE RLS/composite FK, CRUD/settings/markets/domains/DNS proof, project selector RU/EN, generated API/client и append-only audit. Без production/live providers/CMS.
- **Evidence:** `make check` PASS (95 Python unit, 49 Node, 4 security, 1 load; Ruff/mypy 46/ESLint/strict TS/build/drift); `RUN_LOCAL_INFRA_RECREATE=1 make test-integration` **25 passed, 0 skipped, 40.81 s**; `make test-e2e` **6 passed, 6.9 s + LOCAL_APPS_STOPPED** на 1440/768/375, включая 51 workspace/project cursor regression. Fresh/0001→0002 migration, rollback, missing scope/pool reuse, revocation/API/worker/DB boundaries и operator composite FK SQLSTATE 23503 пройдены. Повторный role setup проверяет flags/inheritance и actual runtime login.
- **Files changed:** identity backend/API, migration 0002 + immutable SQL, Alembic metadata, role setup/dev/config/local adapters, backend manifest/uv.lock, .env.example/Makefile; login/workspace UI/actions/copy/client/config/CSS, generated contracts, unit/integration/e2e/config suites; README/tests docs, API/DATABASE/SECURITY/ARCHITECTURE/DESIGN, Plan/TASKS. Ссылки и полный журнал ошибок — [Plan 4.13](./Plan.md#413-t01--auth-и-tenant-boundaries).
- **CI evidence:** [PR #24](https://github.com/appleman9709/seo-soft/pull/24), code SHA [e2eb0722208b5927742d435671aee62a7e596c15](https://github.com/appleman9709/seo-soft/commit/e2eb0722208b5927742d435671aee62a7e596c15), [run 47765158818](https://github.com/appleman9709/seo-soft/actions/runs/47765158818) completed/success. Ubuntu checks: 95 unit/49 Node/4 security/1 load + strict checks/build/drift. Local-stack: MIGRATION_OK, 24 integration passed/1 explicit recreate skip (локально закрыт 25/0), 6 Chromium e2e (13.1 s), LOCAL_APPS_STOPPED и cleanup SUCCESS.
- **Limitations:** production provider/MFA/TLS sessions/key rotation и migration principal до staging; local cookie Secure=false ограничен HTTP loopback. Scoped backup group не restore drill. Full UI/axe/SSRF/storage/jobs/CMS — отдельные задачи. Ветка codex/t01-auth-tenant-boundaries, PR draft поверх T00; merge не выполнялся. После code acceptance меняется только итоговая документация.
- **Next dependency:** T02/T03 завершены; следующий ID — T04.

### Статус T02 — 07.12.2026

- **Status:** DONE, Codex; 07.12.2026, local + remote CI с schedule regression PASS.
- **Scope:** durable SQL jobs/steps/events/outbox/schedules, Celery bounded batches,
  lease/heartbeat/fencing/reaper, cancel/retry/idempotency, SSE/poll, interval schedules.
  Только явно synthetic system.checkpoint; paid gateway — T03, jobs UI — T04.
- **Evidence:** local lint/typecheck/build/drift PASS; 110 Python unit, 49 Node,
  4 bootstrap security, 1 bootstrap load, 30 integration без skips/recreate (45.89 s),
  6 Chromium e2e (7.0 s), LOCAL_APPS_STOPPED. Fresh/previous upgrade и preservation,
  abrupt worker death/checkpoint recovery, fencing, duplicate publish/commit gap,
  SSE reconnect, cooperative cancel, concurrent idempotency/quota, unknown outcome,
  revoked roles и restricted control privileges PASS. Remote CI checks/local-stack
  SUCCESS: [run 47805506055](https://github.com/appleman9709/seo-soft/actions/runs/47805506055),
  final code SHA 216ddb0263ee40794c2103e7c3de17e554dec9f3. Ubuntu: 29 integration + 1 recreate
  skip (он PASS локально), 6 e2e/cleanup. [Draft PR #25](https://github.com/appleman9709/seo-soft/pull/25),
  base T01, merge не выполнялся. После review добавлен schedule version в run key;
  повторные local lint/typecheck/build/integration PASS (29 + 1 ранее покрытый recreate
  skip, 39.11 s); финальный CI PASS, 29 integration + 1 recreate skip (52.42 s),
  6 e2e (13.5 s) и cleanup. Блокеров приемки нет.
  Файлы/ошибки/ограничения — [Plan.md, 4.14](./Plan.md#414-t02--durable-job-engine).
- **Next dependency:** T03 завершён, следующий ID — T04. Paid/CMS/cron/production supervisor и UI drawer
  не входят в этот срез; ограничения явно сохранены в Plan/API.

### Статус T03 — 07.12.2026

- **Status:** DONE, Codex; начало / завершение 07.12.2026, local + remote CI PASS.
- **Scope:** synthetic capability registry и async adapter, scoped secret-store
  abstraction, quote/atomic reserve/ledger, UTC budgets workspace/project,
  owner kill switches, typed retry/reconciliation и unknown receipt holds.
- **Evidence:** local `make check` PASS (123 unit, 50 Node, 4 security, 1 load,
  lint/types/drift/build); integration 46/0 skipped (56.26 s, recreate и
  previous→0004 preservation, real Celery receipt), 6 Chromium e2e (7.1 s),
  LOCAL_APPS_STOPPED; credential scan 42 source files и packaged rate card PASS.
  Remote CI checks/local-stack SUCCESS: [run 47830981234](https://github.com/appleman9709/seo-soft/actions/runs/47830981234),
  code SHA efc8f0ce051b872cdfa1e4f250b326841950e4f3. Ubuntu: 45 integration +
  1 recreate skip (он PASS локально), 70.45 s; 6 e2e (13.4 s), cleanup PASS.
  [Draft PR #26](https://github.com/appleman9709/seo-soft/pull/26), base T02,
  merge/deploy не выполнялись. Блокеров приёмки нет. После code acceptance
  закрывающий commit меняет только итоговую документацию.
  Файлы/команды/ошибки — [Plan 4.15](./Plan.md#415-t03--provider-gateway-и-контроль-расходов).
- **Limitations:** единственный явно synthetic fixture provider, флаг default
  false; live rates/models/API и production vault отсутствуют. CMS и платный
  бюджет выключены. UI shell — T04; реальные adapters — профильные T10/T12/T23+.
- **Next dependency:** T04 завершён; текущий следующий ID — T05 (TODO).

### Статус T04 — 08.12.2026

- **Status:** DONE, Codex; начало / завершение 08.12.2026. UI shell, scoped jobs UI и accessibility;
  ход реализации, проверки и ошибки — [Plan 4.16](./Plan.md#416-t04--ui-shell).
- **Local evidence:** `make check` PASS (123 Python unit / 54 Node / 4 security /
  1 load, strict checks/build/drift), 46 integration / 0 skipped (56.62 s,
  recreate/migrations/roles/revocation), 12 Chromium e2e (46.6 s) и
  LOCAL_APPS_STOPPED. RU/EN, themes/axe/keyboard, 1440/768/375, project switch,
  cursor/deep link, SSE replay/poll/stale/401/404, cancel/Origin PASS.
- **Remote evidence:** [draft PR #27](https://github.com/appleman9709/seo-soft/pull/27),
  base T03, code SHA d93ac0463b0c7f2a771e7ef67cf21a3c9dae6574;
  [CI 47991004535](https://github.com/appleman9709/seo-soft/actions/runs/47991004535)
  checks/local-stack SUCCESS. Ubuntu: 123 unit / 54 Node / 4 security / 1 load,
  strict checks/build/drift; 45 integration + 1 explicit recreate skip (локально
  46/0), 57.52 s; 12 e2e (50.9 s), LOCAL_APPS_STOPPED и cleanup PASS.
  Блокеров приёмки нет. Закрывающий commit меняет только Plan/TASKS;
  merge/deploy не выполнялись.
- **Scope:** web shell/copy/tokens/project pages/jobs panel/BFF/preference cookie,
  current project permission API + generated client, bounded guards, Node/tenant/
  e2e tests, pinned axe dev dependency/lock и согласованные API/ARCHITECTURE/
  SECURITY/DESIGN/README/test docs. DB schema/runtime deps не менялись.
- **Limitations:** synthetic diagnostic jobs only; настоящие SEO modules/market/
  date/notifications скрыты. Full audit/quote/issue/resume UI — T09+, production
  auth/TLS/общая security baseline — staging/T05; axe не полная WCAG certification.
- **Next dependency:** T05 (TODO), не начат.

### Статус T05 — 09.12.2026

- **Status:** DONE, Codex. Security/observability baseline;
  план и evidence — [Plan 4.17](./Plan.md#417-t05--security-и-observability-baseline).
- **Scope:** safe GET/DNS/IP/TLS/redirect/limits; project-scoped private S3 refs,
  conditional immutable PUT/readback/sign; metadata-only audit/OTel, API limits/
  headers/Origin и nonce CSP; offline source scan + online OSV/npm workspace-lock audit;
  encrypted disposable DB/object restore drill. Общие transport Problem responses
  согласованы в OpenAPI/client; DB migration N/A.
- **Local evidence:** `make check` PASS (123 unit / 54 Node / 53 security /
  1 load, lint/types/build/drift/secret scan), 47 integration / 0 skipped
  with recreate (56.82s), 14 Chromium e2e (48.6s), LOCAL_APPS_STOPPED;
  audit advisory IDs=[] / all Node severity counts=0. После CI scanner fix:
  lint/typecheck + 54 security + secret scan PASS.
- **Remote evidence:** [PR #28](https://github.com/appleman9709/seo-soft/pull/28),
  [35 changed files](https://github.com/appleman9709/seo-soft/pull/28/files);
  code [ca8c9ca8153ea4d0e675c2132805770ef4281a27](https://github.com/appleman9709/seo-soft/commit/ca8c9ca8153ea4d0e675c2132805770ef4281a27),
  checks/local-stack SUCCESS: [run 48238854588](https://github.com/appleman9709/seo-soft/actions/runs/48238854588).
  Ubuntu: 123 unit / 54 Node / 54 security / 1 load, zero advisories,
  46 integration + 1 opt-in recreate skip (локально 47/0), 14 e2e + apps stopped.
  Первый failed CI и исправление сохранены в Plan 4.17. Final documentation commit
  проверяется отдельным CI в PR; merge/deploy не выполнялись.
- **Fixed:** SDK/FastAPI warning compatibility, ContextVar sync yield/reset,
  export stream/type issues; cross-spawn/minimatch critical/high/low advisories;
  Docker context in backup fixture; corrected CSP attack probe, no weakened CSP;
  scan existing private credentials before migration without requiring future runtime files.
- **Limitations:** local-only baseline; JS/live/paid/CMS не включены. Durable
  artifact workflow/retention и production backup/KMS/RPO/RTO/collector/alerts,
  full future approval/AI/JS security gates — соответствующие T06+/T35 tasks.
- **Next dependency:** T06 (TODO), не начат; обязательная приёмка T05 закрыта.

### Статус T06 — 09.12.2026

- **Status:** DONE, Codex, 09.12.2026; зависимости T02/T05 DONE.
- **Plan:** [Plan 4.18](./Plan.md#418-t06--html-crawler): durable HTML crawler,
  robots/sitemap/normalization/observations/raw refs/graph, recovery/continuation,
  scope/RLS and throttle; fixture-only admission before authorized pilot.
- **Acceptance:** typed API/job + generated client; robots/sitemap/normalization,
  durable frontier/raw intents/snapshots/edges; bounded single-hop fetch с общим
  host slot, fenced recovery/cancel/new-run continuation; исходный отчёт immutable.
- **Evidence:** `make openapi check` PASS (151 Python unit, 4 contracts, 51 web,
  57 security, 1 load; lint/types/secret scan/drift/build); `make test-integration`
  54 passed, 1 skipped (отдельный opt-in container recreation); все 7 новых crawler
  tests PASS, fresh + previous0004→0005 + metadata drift PASS. `make test-e2e`
  14 passed + LOCAL_APPS_STOPPED; OSV/npm audit — 0 advisory; editor errors — 0.
  [CI 48338342507](https://github.com/appleman9709/seo-soft/actions/runs/48338342507)
  на code SHA `39c1c4d6e26af178691a3eb52718e61f0e5aa742`: checks/local-stack
  SUCCESS, те же counts, миграции и runner cleanup PASS. Обязательная приёмка закрыта.
  [Draft PR #29](https://github.com/appleman9709/seo-soft/pull/29), stacked base T05;
  итоговая documentation запись проверяется CI отдельно. Merge/deploy не выполнялись.
- **Files:** [crawl](./packages/backend/src/seo_optimus_backend/crawl/),
  [API](./apps/api/src/seo_optimus_api/crawl.py), [migration](./infra/migrations/versions/0005_crawl.py),
  jobs/runtime, generated contracts, job label/parser, unit/security/integration
  fixtures; API/ARCHITECTURE/DATABASE/SECURITY/README/Plan согласованы.
- **Errors/fixes:** lint floating promise, duplicate test module и mypy enum/
  optional kwargs исправлены; deferred robots loop/unknown PUT continuation/
  oversized URL truncation/explicit missing sitemap закрыты. Текущих local failures нет.
- **Limits:** source synthetic only до consent/load policy T13; public transport
  закрыт на admission; JS/PSI/rules/audit UI и 500/5000 benchmarks не заявляются.
  Production retention/provisioning остаются gate T35. Live/paid/CMS не запускались.
- **Next dependency:** T07 (TODO), не начат; обязательная приёмка T06 закрыта.

### Статус T07 — 10.12.2026

- **Status:** DONE, Codex, 10.12.2026; T06/T03 DONE.
- **Plan:** [Plan 4.19](./Plan.md#419-t07--js--psi-sampling).
- **Acceptance:** immutable parent/raw refs; deterministic JS/template PSI sampling,
  bounded capture/diff; non-root network-none Chromium sandbox; typed async job/API/
  client; RLS/composite FK, recovery/cancel/linked retry/readback.
- **Evidence:** make check PASS (159 Python unit, 4 contracts, 52 web, 57 security,
  1 load, lint/types/drift/secret/build); integration61 passed/1 opt-in skip;
  6 T07 scenarios + fresh/previous0005→0006/drift PASS; E2E14 + cleanup PASS;
  renderer capability probe PASS; OSV/npm including renderer0 advisory.
  [Push CI 48491566490](https://github.com/appleman9709/seo-soft/actions/runs/48491566490)
  и [PR CI 48491576204](https://github.com/appleman9709/seo-soft/actions/runs/48491576204)
  на code SHA b87887bf3eefc457dda2f92ea084665e81a19bd3: checks/local-stack SUCCESS,
  те же counts, sandbox probe/миграции/cleanup PASS. Обязательная приёмка закрыта.
  [Draft PR #30](https://github.com/appleman9709/seo-soft/pull/30), stacked base T06;
  итоговая запись статуса проверяется CI отдельно. Merge/deploy не выполнялись.
- **Errors/fixes:** userns chroot seccomp allowance without capabilities/fallback;
  mypy context/dict/import/ORM types, Ruff literals, RLS zero-row assertion corrected.
  Current local/CI failures0.
- **Files:** [enrichment](./packages/backend/src/seo_optimus_backend/enrichment/),
  [API](./apps/api/src/seo_optimus_api/enrichment.py), [migration](./infra/migrations/versions/0006_enrichment.py),
  [renderer](./infra/renderer/), jobs/client/labels/tests/Makefile,
  API/ARCHITECTURE/DATABASE/SECURITY/README/Plan.
- **Limits:** offline synthetic only; public relay/header fidelity/consent T13,
  live/paid PSI via T03, missing field=null, no site-wide CWV verdict;
  production pool/OS scan/lifecycle T35. T08 not started.
- **Next dependency:** T08 (TODO), не начат.

### T08 — execution status

- **Status:** DONE. **Owner:** Codex. **Started/finished:** 13.12.2026.
- **Acceptance:** registry21/t08-v2, FR-02 deterministic rules and immutable
  evidence/all4states; grouping/priority formula/components/P0 guard; coverage/unknown,
  conservative bounded compare; async SQL batches/lease/checkpoint/retry/cancel/resume;
  scoped API/client and append-only FORCE RLS migration0007. Source reports unchanged.
- **Local checks:** make check PASS: Python unit194, contracts4+web53, security57,
  load1, Ruff/format/ESLint/mypy/TS/OpenAPI/secret/build. Golden34 PASS. Full integration67
  PASS/1 existing opt-in container recreation skip (229.99s), focused T08 cases5 PASS
  (49.78s); v2 full acceptance repeated in CI. Fresh/previous0006→0007 preservation/
  drift + Chromium sandbox/network-none probe PASS; E2E14 PASS (47.6s), LOCAL_APPS_STOPPED.
  OSV/npm/workspace+renderer advisory0, actual9 credential scan PASS, diagnostics0.
- **Remote evidence:** code88a213d05413ebe66ac412ec71a7e0c00b050b0b,
  [push49108888789](https://github.com/appleman9709/seo-soft/actions/runs/49108888789),
  [PR49108892055](https://github.com/appleman9709/seo-soft/actions/runs/49108892055):
  checks/local-stack SUCCESS, integration67/1opt-in skip, E2E14/probe/cleanup.
  [Draft PR31](https://github.com/appleman9709/seo-soft/pull/31), stacked baseT07;
  closing docs-only commit uses normal CI (latest results in PR); no merge/deploy.
- **Errors/fixes:** reserved ORM registry name/types, keyword fixture call, formatting;
  explicit bot/discovery provenance, relative HTML base; named X-Robots-Tag bot=robots
  excluded from Googlebot scope, regression and registryv2 prevent mixed checkpoints.
  Current failures0. Details [Plan4.20](./Plan.md#420-t08--audit-rule-engine).
- **Files:** [engine](./packages/backend/src/seo_optimus_backend/audit/),
  [router](./apps/api/src/seo_optimus_api/audit.py), [migration](./infra/migrations/versions/0007_audit.py),
  crawl/enrichment/jobs provenance, generated contracts/job labels/tests and API/PRD/
  ARCHITECTURE/DATABASE/SECURITY/Plan. 37 files.
- **Limits:** synthetic stored sources only, Schema syntax (T20 semantics), optional
  GSC unknown, sampled PSI no site-wide CWV; interrupted reports retain findings,
  groups finalize after traversal; UI/tasks/export/retest T09; benchmarks/consent T13;
  production lifecycle T35. No live providers/LLM/CMS.
- **Next dependency:** T09 (TODO), not started.

### T09 — execution status

- **Status:** DONE. **Owner:** Codex. **Started:** 13.12.2026. **Closed:** 14.12.2026.
- **Done slices:** synthetic full/quick estimate, durable coordinated flow with
  cancel/resume, retest and comparison; reports, evidence/coverage/affected URLs,
  filtered bounded CSV; issue-to-task creation, assignment/status, comments and
  paginated task list. Migration0008 adds forced RLS and scoped FKs/assignees.
- **Checks:** final `make check` PASS (207 Python, 4 contracts + 54 web,
  security57, load1, lint/types/OpenAPI/secret/build); integration72 PASS/1 opt-in
  skip plus separate uncertain-write rejection1 PASS; E2E15 PASS after selector
  fix, including axe at 1440/768/375, LOCAL_APPS_STOPPED. Prior process-group
  PermissionError did not recur; root cause unconfirmed. Details and earlier failed
  runs: [Plan 4.21](./Plan.md#421-t09--audit-ui-и-задачи).
- **Remote acceptance:** [draft PR 32](https://github.com/appleman9709/seo-soft/pull/32); [push CI](https://github.com/appleman9709/seo-soft/actions/runs/49259673595) and [PR CI](https://github.com/appleman9709/seo-soft/actions/runs/49259702253) passed both jobs on `0499926`: integration73/1 opt-in skip, E2E15. Additional local Chromium full→partial→resume passed and preserved the original report.
- **Scope:** only explicitly synthetic audits enabled.
  CSV covers one bounded page. Production/live and paid providers are not enabled.
- **Next ID:** T10 (TODO); not started.

### T10 — execution status

- **DONE** · Codex · 15.12.2026–16.12.2026. [Implementation](https://github.com/appleman9709/seo-soft/commit/43ab73440ae65ffa38a3c23443e3607656bba628) · [CI 49835429259](https://github.com/appleman9709/seo-soft/actions/runs/49835429259) — checks and local-stack SUCCESS.
- **Remote acceptance:** 356 checks, 98 integrations passed / 1 optional container recreation skipped, 16 Chromium tests passed. Local and remote implementation trees match. No live providers, merge or deploy.
- **Next:** T11 — GSC analytics + overview (TODO; T09 and T10 done). Live gateway, event delivery and provider/IAM verification remain outside offline acceptance.

#### T10 — история реализации

- **IN_PROGRESS**, Codex, 15.12.2026. Daily Search Analytics reader with bounded pagination, grain separation, freshness and partial/error handling. Synthetic responses only.
- Six focused tests and `make check` passed. [Evidence and limitations](./Plan.md#422-t10--gsc-oauth-и-импорт).
- 15.12.2026: dev-only owner connection simulator, single-use state/code, PKCE, property selection and disconnect. Migration 0009, forced RLS, generated client and settings UI. make check PASS; scoped migration/connection integration 12 PASS, focused Chromium 1 PASS. See Plan 4.22 for errors and reruns.
- 15.12.2026: T10 IN_PROGRESS — fixture daily storage (0010), worker checkpoint, per-grain watermark, idempotent reimport, typed API and settings → Jobs. Local make check passed; 14 PostgreSQL tests and 1 Playwright scenario passed. [Evidence](./Plan.md#422-t10--gsc-oauth-и-импорт).
- 15.12.2026: T10 IN_PROGRESS — internal fixture Inspection quota reservations, critical-first sampling, rolling minute/day limits and concurrent deduplication. make check and 2 local GSC integration tests passed. See Plan §4.22.
- 15.12.2026: T10 IN_PROGRESS — Google OAuth core, local encrypted refresh tokens and revocation quarantine. Two offline tests and make check passed (Plan §4.22). No live transport.
- 15.12.2026: T10 IN_PROGRESS — authenticated connect/callback, session binding, fixed HTTPS transport, generated client. Six focused tests passed offline (Plan §4.22); disabled by default.
- 15.12.2026: T10 IN_PROGRESS — opt-in HTTPS BFF and settings control, Strict session preserved. make check and local Chromium cross-site callback with synthetic API passed (Plan §4.22).
- 15.12.2026: T10 IN_PROGRESS — per-grant envelope encryption, injected key wrapper, persistent revocation confirmation and fail-closed reconciliation. make check and 3 PostgreSQL tests passed on final run (Plan §4.22).
- 15.12.2026: T10 IN_PROGRESS — migration 0011, scoped grant intents and bounded recovery after SQL rollback. make check and 17 PostgreSQL tests passed (Plan §4.22).
- 15.12.2026: T10 IN_PROGRESS — owner grant listing, serialized revocation and receipt reconciliation. make check and 7 PostgreSQL GSC tests passed (Plan §4.22).
- 15.12.2026: T10 IN_PROGRESS — owner settings, paginated grants, confirmed revoke and quarantine UX. make check and local HTTPS Chromium smoke with synthetic API passed (Plan §4.22).
- 15.12.2026: T10 IN_PROGRESS — Sites adapter, scoped property selection, migration 0012 and settings UI. make check, 22 PostgreSQL tests and local HTTPS Chromium smoke passed (Plan §4.22).
- 15.12.2026: T10 IN_PROGRESS — grant-backed Search Analytics job, per-slice access recheck, isolated storage 0013, typed API and settings. make check, 23 PostgreSQL tests and Chromium smoke with synthetic API passed (Plan §4.22).
- 15.12.2026: T10 IN_PROGRESS — shared local GSC runtime, signed worker configuration check and import admission gate. make check, 8 GSC integration tests and separate API/web/Celery smoke passed with synthetic credentials (Plan §4.22).
- 15.12.2026: T10 IN_PROGRESS — atomic Redis import limits, per-page admission, fail-closed config and UI states. make check and 13 GSC integration tests passed (Plan §4.22).
- 15.12.2026: T10 IN_PROGRESS — versioned local grant keys and owner-only atomic rotation. Recovery before/after replacement, concurrent retries and quarantine verified. make check passed on rerun; 15 GSC integration tests passed (Plan §4.22).
- 15.12.2026: T10 IN_PROGRESS — optional AWS KMS wrapper, pre-exchange protection, recovery and ARN rotation. make check and 16 local GSC integration tests passed with synthetic providers; no live AWS/IAM checks (Plan §4.22).
- 15.12.2026: T10 IN_PROGRESS — opt-in verification of signed Google RISC token revocations, quarantine and outage recovery. make check and 17 local GSC integration tests passed with synthetic events (Plan §4.22).
- 16.12.2026: T10 IN_PROGRESS — managed gateway session, signed MFA assertion, revocable Redis session and HTTPS BFF. make check, 18 integration tests, synthetic gateway Chromium smoke and fixture GSC E2E passed (Plan §4.22). No live IdP.
- **16.12.2026 — T10 IN_PROGRESS, Codex.** Local acceptance passed. Added grant-bound Inspection quota reservations, five-grain/two-day lag and reimport regression, OAuth scope checks, GSC responsive/axe checks and local credential scan coverage. [Evidence and limits](./Plan.md#422-t10--gsc-oauth-и-импорт).
- **Verification:** make check 356 passed; dependencies, secrets, OpenAPI and build passed. Integration 98 passed / 1 opt-in container recreation skipped. E2E 16 passed; extended GSC scenario passed separately at 1440/768/375. No live provider calls.
- 16.12.2026: remote CI confirmed for 43ab734; see [Plan §4.22](./Plan.md#422-t10--gsc-oauth-и-импорт).

### T11 — execution status

- **DONE** · Codex · 17.12.2026–18.12.2026. [Implementation](https://github.com/appleman9709/seo-soft/commit/b2cf7b4e973ef115f06985bb3ace6b60656e9a1a) · [CI 50245648011](https://github.com/appleman9709/seo-soft/actions/runs/50245648011) — checks and local-stack SUCCESS.
- **Remote acceptance:** 379 checks, 103 integrations passed / 1 optional container recreation skipped, 16 Chromium tests passed. Local and published implementation trees match. No live provider calls, merge or deploy.
- **Next:** T12 — OpenAI orchestrator (TODO; T03, T08 and T11 complete).

#### T11 — история реализации

- **IN_PROGRESS** · Codex · 17.12.2026. T09/T10 complete. First slice: scoped daily comparisons, weighted position, CTR by sums, missing/provisional coverage and RU/EN overview. Read-only RLS migration 0014, fixture isolation, API and generated client.
- **Checks:** make check passed on rerun (366 tests), 46 focused integration tests, 1 Chromium GSC scenario, migrate and OpenAPI passed. Intermittent macOS process-group PermissionError recorded in [Plan §4.23](./Plan.md#423-t11--gsc-analytics-и-обзор). No live Google or remote CI.
- 17.12.2026: T11 IN_PROGRESS — query/page reports, scoped keyset pagination, shared filters and observed-day coverage. Updated API, generated client and RU/EN overview. make check (366), 46 focused integrations and 1 Chromium GSC scenario passed. [Evidence](./Plan.md#423-t11--gsc-analytics-и-обзор).
- 17.12.2026: T11 IN_PROGRESS — versioned change signals for totals and individual query/page rows, comparison gates, metric evidence and RU/EN UI. make check (374), 46 focused integrations, GSC Playwright and synthetic positive Chromium smoke passed. [Evidence](./Plan.md#423-t11--gsc-analytics-и-обзор).
- 17.12.2026: T11 IN_PROGRESS — sampled URL Inspection, worker access checks, Redis admission, migration 0015, typed endpoints and settings → Jobs UI. make check (379), 48 focused integrations, 1 GSC fixture E2E and separate synthetic HTTPS Chromium smoke passed. No live calls. [Evidence](./Plan.md#423-t11--gsc-analytics-и-обзор).
- 17.12.2026: T11 IN_PROGRESS — scoped project overview API and RU/EN dashboard with GSC totals, date coverage, comparison, daily trend, latest audit and open issue groups. make check (379), 54 focused integration tests and 2 Chromium scenarios passed. [Evidence](./Plan.md#423-t11--gsc-analytics-и-обзор).
- **18.12.2026 — T11 IN_PROGRESS, Codex.** Local FR-03 acceptance passed. Added [combined overview regression](./tests/integration/test_gsc_overview.py) for two 28-day periods, audit issues and source isolation. Updated [API](./API.md) and [local instructions](./README.md).
- **Checks:** make check 379 passed; dependency audit clean. Integration 102 passed / 1 optional container recreation skipped, plus the new overview test passed separately. Chromium 16 passed. Local dashboard API p95 62.8 ms over 50 sequential synthetic requests, not a production benchmark. [Evidence and limitations](./Plan.md#423-t11--gsc-analytics-и-обзор).
- 18.12.2026: remote CI confirmed for b2cf7b4; see [Plan §4.23](./Plan.md#423-t11--gsc-analytics-и-обзор).

## R1 — MVP analytics
| ID | Задача / размер | Depends | Deliverable и acceptance |
|---|---|---|---|
| T06 | HTML crawler / L | T02,T05 | Sitemap/robots, frontier, normalization, bounded fetch, durable frontier/checkpoints, safe batch resume, HTML extraction, snapshots, graph edges, raw refs, per-host throttle. Fixture with redirects/robots/errors/duplicate URLs, no private network. |
| T07 | JS + PSI sampling / M | T06,T03 | Isolated Playwright, render selection, sample template PSI adapter, deadlines, raw/rendered diffs. SSRF subresource tests, timeout and missing PSI not false pass. |
| T08 | Audit rule engine / L | T06,T07 | Rule registry with version/evidence, all FR-02 checks, grouping, priority formula, coverage/unknown, compare runs. Critical rules golden fixtures, no false complete. |
| T09 | Audit UI + tasks / M | T04,T08 | Full/optional quick quote, elapsed time, stage, coverage and nullable ETA, cancel/resume, issue table/detail, task assign/status/comments, CSV export, retest. E2E partial run and issue-to-task; export injection safe. FR-15. |
| T10 | GSC OAuth + importer / L | T03,T05 | OAuth state/PKCE/readonly, property picker, daily grains, pagination, upsert/lag, inspection quotas. Reimport idempotent; mock 401/429/partial; optional consented smoke. |
| T11 | GSC analytics + overview / M | T10,T09 | Weighted metrics, equal-period comparison, query/page reports, anomalies, index inspection, dashboard. Tests grain isolation, missing !=0, position weighting and CTR. FR-03. |
| T12 | OpenAI orchestrator / L | T03,T08,T11 | Responses adapter, BASE/Technical/Analytics prompts, strict outputs/tools, evidence registry, run timeline, authorized jobs, token/step limits. Injection, invalid evidence, refusal, budget evals. FR-14. |
| T13 | MVP benchmark + pilot / M | T09,T11,T12 | 500 URL fixture benchmark with 100% reachable coverage; 5,000 URL restart/resume benchmark, no duplicate outputs or paid calls; record runtime/throughput/memory without fixed duration threshold; manual precision sample, e2e/security tests, authorized read-only pilot if access; report results, no CMS writes. |

## R2 — Semantic and opportunities
| ID | Задача / размер | Depends | Deliverable и acceptance |
|---|---|---|---|
| T14 | Keyword ingestion + provider spike / L | T03,T10 | CSV schema/import, GSC terms, provider keyword adapter/rate/capabilities, markets, observation provenance, UI/export. Missing KD null; Ads competition separate; smoke only approved. FR-04. |
| T15 | Intent + cluster engine / L | T14,T12 | Embeddings, intent prompt, SERP overlap (reusable lightweight snapshot adapter; later shared T23), provisional groups, manual override/version. Golden mixed intent cases, no conflicting merge; cluster changes tracked. |
| T16 | Hidden Gems / M | T14,T15,T11 | SQL candidate rules, baseline, score version, missing feature behavior, evidence/target/action UI. Reproducible score fixtures, no unverified low competition. FR-05. |
| T17 | Content brief / M | T15,T12 | SERP evidence and target mapping, structured brief, sources/CTA/outline/version editor/export. Eval 20 brief cases, no invented URLs/metrics. FR-06. |

## R3 — Content and on-page
| ID | Задача / размер | Depends | Deliverable и acceptance |
|---|---|---|---|
| T18 | Knowledge / RAG / L | T05,T12 | Approved docs/versions, safe upload, chunk/embedding, project scope, source expiry, retrieval provenance and deletion. Cross-tenant/injection/expired source tests. |
| T19 | Draft + QA / L | T17,T18 | Content and QA agents, claim evidence mapping, editor/version/diff/QA, YMYL block, duplicate checks, exports. Unsupported claim blocks ready state, no external write. FR-07. |
| T20 | Schema module / M | T08,T18,T12 | Extract JSON-LD, stable IDs, supported types/service/article/product/local business, validators (syntax/vocab/visible facts), preview/export. Fake review/price and duplicate @id tests. FR-08. |
| T21 | Internal links / L | T06,T15,T12 | Graph metrics, orphan candidates, candidate semantic search, valid target/anchor/locale, suggestion diff, UI. Reject noindex/404 and missing donor excerpt. FR-09. |
| T22 | On-page QA gate / M | T19,T20,T21 | Unified artifact status/evidence and export; manual sample + regression, accessibility, permissions; no CMS write. |

## R4 — Scale and GEO
| ID | Задача / размер | Depends | Deliverable и acceptance |
|---|---|---|---|
| T23 | SERP adapter and scheduler / L | T03,T14,T15 | Standard queued Google tasks, receipts, poll/normalize, competitor reuse, markets/depth/schedules, quote. Consolidate lightweight snapshot path from T15. Unknown submission not blindly retried; feature flag. |
| T24 | Rank tracker + scale / L | T23,T04 | Position history, competitor compare, features, missing states, UI, alerts; 10K mock batch load/recovery >=99% correctly accounted, no duplicate billed submission. FR-10. |
| T25 | Yandex + other provider spike / M | T23 | Verify contractual support/geo/device/auth/rate/pricing; adapter or explicit disabled status with evidence. No direct bulk search engine scraping. |
| T26 | ChatRadar providers / L | T03,T12,T23 | OpenAI/Anthropic/Gemini/DeepSeek adapters, configured model/mode/locale/repeats, raw refs, response validation, schedules, quotas, costs. Mock all; authorized smoke per enabled capability; unsupported grounding separated. |
| T27 | Radar metrics + UI / L | T26 | Brand alias matcher, observed citations, recommendation/sentiment evidence, denominator/SoV and trend cohorts, prompt editor, quote, response viewer. Fixtures failures/refusal/alias ambiguity; API sample disclaimer. FR-11. |
| T28 | GEO analysis / M | T20,T27,T08 | Technical and editorial findings, entity/source gap, experimental llms.txt/export, score version and evidence; no special ranking guarantees. Validate privacy/robots. FR-13. |

## R5 — Controlled publication
| ID | Задача / размер | Depends | Deliverable и acceptance |
|---|---|---|---|
| T29 | Change center / L | T22,T03,T05 | Immutable patch/base hash, validation, approvals/expiry/separation of duties, UI diff, change audit, read-only dry run. Cannot apply without approval; edits invalidate. |
| T30 | WordPress adapter / L | T29 | Sandbox capability discovery, restricted credentials, read/create draft/update meta fields supported, readback, backup/restore. Verify actual WP plugin support; unsupported export. No live writes. |
| T31 | Apply/reconcile/rollback / L | T30,T29 | Durable intent, fresh revision, idempotency, receipt, verify, unknown outcome and conflict, rollback proposal. Fault-injection tests before/after provider response; no lost updates. FR-12. |
| T32 | Other CMS spikes / M | T29,T31 | Tilda, Bitrix, Webflow capability matrix, proof-of-concept sandbox per consent; unsupported writes blocked; patch export works. Separate adapter tasks if needed. |
| T33 | Optional low-risk auto policy / L | T31 | Owner opt-in, scope/expiry/rate/max URL cap, validated reversible allowlisted edits, staging, kill switch, audit. High-risk always manual; zero approval bypass; flag false until sign-off. |

## R6 — Production readiness
| ID | Задача / размер | Depends | Deliverable и acceptance |
|---|---|---|---|
| T34 | Load/ops/restore / L | T13,T24,T27,T31 | Deploy staging, queue scaling, API/dashboard p95, alerts, RPO/RTO restore exercise, migrations/backout, runbooks. Measure against NFR-02/03/05. |
| T35 | Security and privacy gate / L | T34,T05,T33 | Full IDOR/SSRF/prompt injection/secrets/XSS/cost/approval suite; independent review where appropriate, deletion/export/retention, dependency scan; no open high/critical. |
| T36 | Live pilot + release / M | T34,T35,T28 | Authorized read-only + sandbox pilot, manual precision/quality and actual cost report; acceptance sign-off; enable features individually, onboarding, user guide, release notes. No auto-apply without explicit owner sign-off. |

## Execution sequence
Critical path: T00 → T01 → T02 → T03/T05 → T06 → T07 → T08 → T09; parallel GSC T10→T11; T12→T13. T04 can parallelize after T01/T02. After MVP, T14→T15→T16/T17; T18 can start after T12; then T19/T20/T21→T22. T23→T24 and T26→T27→T28; CMS T29→T30→T31→T33; all gates before T36. R6 dependencies refer to enabled features; explicitly record any deferred features with flags off, not silent pass. T05 security starts with safe fetch before T06; T04 UI does not depend on crawler.

## Task status template (copy under ID when working)
```text
ID: Txx
Status: TODO | IN_PROGRESS | BLOCKED | DONE
Owner:
Started / completed:
Acceptance evidence (test command + result / PR / screenshots if applicable):
Files changed:
Known limitations and blockers:
Next dependency:
```

## First sprint (recommended)
T00, T01, T02 only if capacity; first create local stack, verify CI, implement isolation, then job states and outbox. Do not open live API accounts or generate SEO content in sprint 1. For the first Codex prompt see AGENTS.md. Every external provider spike must record verified endpoint, auth, capabilities, costs/quotas, sample response, data terms, test result and decision; unverified integrations remain disabled.
