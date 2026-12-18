# SEO Optimus AI

T05 добавляет security/observability baseline: internal SSRF-safe GET и scoped
private S3, metadata-only OTel, nonce CSP, Origin/body limits, source secret scan
и encrypted disposable DB/object restore drill. Публичного arbitrary fetch/upload
endpoint нет; JS/live/paid/CMS по-прежнему выключены. Контракты/границы —
[SECURITY T05](./SECURITY.md#t05--реализованный-local-baseline-09122026).
`make secret-scan` работает offline и входит `make check`;
`make audit-dependencies` отдельно проверяет locked public package metadata
через OSV/npm (workspace lock включает codegen). `make test-integration` содержит
local synthetic encrypted restore drill, без восстановления поверх app DB.

T04 добавляет RU/EN shell с темами и responsive navigation. После `make dev`
войдите через `/login`, выберите проект в `/workspaces` и откройте «Обзор проекта».
Routes `/projects/:id/overview|jobs|settings` показывают реальные настройки и
явно synthetic diagnostics текущего API; SEO-метрики ещё не подключены.
Jobs: status/cursor/deep links, drawer, SSE/poll reconnect, partial/stale/forbidden,
progress/nullable ETA/cost и cancel по роли. Незапущенные модули скрыты.
Контракт и ограничения — [API T04](./API.md#t04--browser-shell-08122026),
приёмка — [Plan 4.16](./Plan.md#416-t04--ui-shell).

T03 добавляет provider gateway, quote/reservation/ledger, workspace/project caps,
kill switches, typed retry и receipt reconciliation. Приёмка —
[Plan 4.15](./Plan.md#415-t03--provider-gateway-и-контроль-расходов), контракты —
[API T03](./API.md#t03-synthetic-provider-gateway-и-бюджеты-07122026).
Единственный provider — synthetic fixture с тестовым тарифом; локальный запуск:
`SEO_MOCK_PROVIDER_ENABLED=true make dev`, default false. Owner задаёт synthetic
caps через budget API. Реальные платные интеграции/бюджет, production vault и CMS
выключены. Unknown cost остаётся null/held.

T02 добавляет durable PostgreSQL jobs/outbox/leases/events и interval schedules.
Запуск: `make infra-up migrate`, затем `make dev`; worker одновременно запускает
SQL dispatcher/reaper/scheduler. Handler `system.checkpoint` — явно
synthetic local diagnostic, без provider calls. HTTP, input, cancel/retry/SSE/poll —
[API T02](./API.md#t02-реализованные-jobs-и-schedules-07122026). После остановки worker
состояние/checkpoints остаются в SQL, просроченный lease восстанавливается при запуске.
Control password создается отдельно private и не передается API. Нет автоматического
повтора unknown external outcome. Production supervisors/live adapters/UI shell — далее.

T01 добавляет локальные auth/tenant boundaries, CRUD и выбор проекта;
текущая приемка — в [Plan.md](./Plan.md#413-t01--auth-и-tenant-boundaries).
T00 завершен: окружение, monorepo, locked dependencies, строгие проверки,
Compose, минимальные Next.js/FastAPI/Celery entrypoints, конфигурация, базовая миграция
и generated OpenAPI/TypeScript client для health endpoints, Makefile и CI workflow.
Страница показывает текущую доступность локальных зависимостей; отдельная команда
проверяет исполнение синтетического UUID реальным worker. Бизнес-jobs — T02. Статус —
в [Plan.md](./Plan.md) и [TASKS.md](./TASKS.md).

Публичная поставка T00: [PR #23](https://github.com/appleman9709/seo-soft/pull/23),
ветка `codex/t00-bootstrap`; main пока содержит исходную историю. Чтобы получить код:

```bash
git clone --branch codex/t00-bootstrap https://github.com/appleman9709/seo-soft.git
cd seo-soft
make setup
```

## Структура

| Каталог | Назначение |
|---|---|
| [apps/web/](./apps/web/) | Next.js App Router, локальная страница состояния и health routes |
| [apps/api/](./apps/api/) | Python-пакет `seo_optimus_api`, FastAPI operational endpoints |
| [apps/worker/](./apps/worker/) | Python-пакет `seo_optimus_worker`, bootstrap Celery worker |
| [packages/backend/](./packages/backend/) | Общий Python-пакет `seo_optimus_backend` для API и worker |
| [packages/contracts/](./packages/contracts/) | Generated OpenAPI/types и typed fetch client |
| [tools/openapi/](./tools/openapi/) | Изолированный dev codegen toolchain |
| [infra/](./infra/) | Compose, миграции, deployment и observability |
| [tests/](./tests/) | Unit/integration/contract/e2e/security/load/evals и fixtures |
| [scripts/](./scripts/) | Setup, локальный supervisor, миграции и verification |

API и worker импортируют общий backend; общий backend не импортирует приложения.
Web подключает contracts через `workspace:*`. Общие значения служат проверке связности
пакетов. В [schemas.py](./packages/backend/src/seo_optimus_backend/schemas.py) добавлена
базовая Pydantic-модель `StrictModel`: неизвестные поля и неявное преобразование типов
отклоняются. T01 wire-схемы, серверная валидация и HTTP endpoints описаны в [API](./API.md).

## Манифесты и зависимости

- Проверенное окружение: Node.js 26.13.0 ([.node-version](./.node-version)),
  Python 3.15.2 ([.python-version](./.python-version)), pnpm 12.23.0 и uv 0.13.10.
  Проверки выполнены на macOS arm64; другие платформы/версии Python еще не проверены.
- [package.json](./package.json), [pnpm-workspace.yaml](./pnpm-workspace.yaml) и
  [pnpm-lock.yaml](./pnpm-lock.yaml) фиксируют JS/TS-зависимости. Peer dependencies проверяются
  строго. TypeScript 6.0.3 выбран по поддерживаемому диапазону typescript-eslint;
  metadata TypeScript 7 выходит за этот диапазон.
- [pyproject.toml](./pyproject.toml) объединяет три Python-пакета в uv workspace:
  [backend](./packages/backend/pyproject.toml), [API](./apps/api/pyproject.toml),
  [worker](./apps/worker/pyproject.toml). [uv.lock](./uv.lock) фиксирует версии и hashes;
  внутренний backend разрешается из workspace. Setuptools 84.2.1 закреплен в build-system
  каждого пакета и build constraints; `py.typed` включается в wheel-пакеты.
- [requirements.in](./requirements.in) оставлен только как совместимый список локальных
  пакетов. Основной путь установки — uv workspace; отдельная установка API/worker
  из публичного index не предназначена для разработки этого monorepo.
- Общие строгие TS-настройки — [tsconfig.json](./tsconfig.json), параметры web —
  [apps/web/tsconfig.json](./apps/web/tsconfig.json), typed lint —
  [eslint.config.mjs](./eslint.config.mjs). Приложения/contracts проверяются TypeScript 6.0.3.
  Генератор openapi-typescript 7.13.0 требует peer TypeScript ^5.x, поэтому изолирован
  в [tools/openapi](./tools/openapi/package.json) с TypeScript 5.9.3. Peer checks остаются строгими.
  Alembic 1.20.1 — dev dependency миграций; SQLAlchemy 2.1.9 также runtime dependency.
  T01: PyJWT[crypto] 2.15.1 и dnspython 2.9.2, зафиксированы в [uv.lock](./uv.lock).

## Установка и проверки

### Локальные проекты и mock-вход T01

Production auth-провайдер пока не подключен. Для явно помеченной локальной разработки:

```bash
make setup
make infra-up
make migrate
SEO_DEV_AUTH_ENABLED=true make dev
```

Откройте `http://127.0.0.1:13000/login`. Аккаунты `owner` и `colleague` — синтетические,
без паролей; не предназначены для внешней сети/production. Флаг по умолчанию false.
Создавайте отдельные mock workspace/project; project selector сохраняет UUID в URL.
Назначения registered users/ролей доступны owner через documented API; email invites нет.
Домен `owned` сначала unverified; DNS challenge возвращает API и показывает интерфейс.
T01 не выполняет HTTP к сайтам и не включает CMS writes/платные интеграции.

[init_local_identity](./scripts/init_local_identity.py) при `infra-up` создает отдельный
неадминистративный runtime login, NOLOGIN app/migrate/backup groups и private auth key.
Пароль/ключ в ignored runtime files 0600; не выводите их в терминал/логи/URL.
Миграция явная; API/worker не используют operator credentials.
`make test-e2e` включает mock только в дочернем тестовом окружении, мигрирует dev DB и
проверяет 1440/768/375 px. Синтетические пространства тестов отключаются в teardown.
Cookies HttpOnly/SameSite=Strict, local HTTP exception Secure=false; production
требует отдельного OIDC/BFF/MFA/TLS acceptance.

Команды выполняются из корня проекта в подготовленном окружении. Если песочница
блокирует системные инструменты, требуется штатное разрешение запуска вне нее.

Основной интерфейс — [Makefile](./Makefile), совместимый с GNU Make 3.81:

```bash
make setup
make dev
```

Нужны Python/Node/pnpm/uv указанных выше версий, Docker Compose и запущенный локальный
Docker daemon. На macOS wrapper выбирает `colima-seo-optimus`, на Linux — `default`;
явное `DOCKER_CONTEXT` имеет приоритет, глобальный context не переключается.
Если подготовленная VM остановлена:

```bash
colima start --profile seo-optimus --activate=false --ssh-config=false
```

`setup` устанавливает только locked dependencies, копирует [.env.example](./.env.example)
в отсутствующий `.env` (0600), валидирует его и создает dev credentials один раз.
Существующие `.env`, credentials и volumes сохраняются. Сервисы не запускаются.
`dev` запускает/ждет healthy Compose, готовит probe role и стартует свои API/worker/web.
После фактической readiness показывает DEV_READY и адрес web. Ctrl+C/SIGTERM завершает
только принадлежащие supervisor процессы; Compose остается работать. Логи — в приватном
игнорируемом `.cache/dev-*`; значения credentials не печатаются. Отказ дочернего
процесса завершает команду с exit 1 и останавливает остальные ее приложения.
Миграции — отдельная явная команда `make migrate` после `make infra-up`.

| Команда | Реальная проверка / действие |
|---|---|
| `make setup` | Locked Python/JS install + безопасная локальная конфигурация |
| `make dev` | Compose + web/API/worker, supervision и cleanup |
| `make infra-up` / `make migrate` | Только локальные сервисы / явный Alembic upgrade |
| `make lint` | Ruff check/format check и typed ESLint |
| `make typecheck` | Strict mypy, TS contracts/web/e2e, Next route typegen |
| `make test` | Python unit + Node contracts/web; без сети |
| `make test-integration` | Compose + build, infra/fresh migration/runtime; временно останавливает и восстанавливает зависимости |
| `make browser-install` / `make test-e2e` | Chromium для locked Playwright / browser smoke на 1440 и 375 px с обязательной проверкой teardown |
| `make test-security` | Synthetic bootstrap config/redaction/request-ID checks |
| `make test-load` | Детерминированные concurrent readiness fixtures, без network/SLO claim |
| `make openapi` | Генерация JSON/types и последующее сравнение |
| `make openapi-check` | Только schema/client drift check без перезаписи; используется CI |
| `make check` | Offline lint/typecheck/unit/security/load/contracts + production build |

Integration/e2e используют отдельные порты 18100/13100 и bootstrap worker; остановите
`make dev` перед их запуском. Make не выполняет конфликтующие targets параллельно.
Каждый failed subcommand останавливает target и дает ненулевой exit code.
Security/load/e2e сейчас покрывают только каркас T00; tenant boundaries, CMS/SSRF,
бизнес-сценарии и нагрузочные SLO проверяются в соответствующих T01+.

Для быстрой проверки запуска и cleanup без постоянных приложений:

```bash
make dev DEV_ARGS=--smoke
```

Команда запускает реальные процессы, проверяет readiness и queue receipt, затем
останавливает свои приложения. Для production Next runtime: `make build`, затем
`make dev DEV_ARGS=--production`. Windows supervisor не проверен; используется POSIX process groups.

Ниже сохранены эквивалентные низкоуровневые команды для диагностики.

Установить зависимости по lockfiles (первый запуск требует доступа к registry):

```bash
uv sync --locked --all-packages
pnpm install --frozen-lockfile --ignore-scripts
```

Установка с `--locked` / `--frozen-lockfile` должна завершаться ошибкой при рассогласовании
манифестов и lockfile. После осознанного изменения зависимостей обновить lockfiles и повторить
проверки. Lifecycle scripts во время pnpm install не запускаются; явные project scripts
проверяются отдельными командами.

Проверить текущие исходники и синтетические границы валидации:

```bash
uv run --locked --all-packages ruff check .
uv run --locked --all-packages ruff format --check .
uv run --locked --all-packages mypy
uv run --locked --all-packages pytest
pnpm lint
pnpm typecheck
pnpm build
pnpm --filter @seo-optimus/web test
pnpm --filter @seo-optimus/contracts test
pnpm openapi:check
```

`pnpm build` теперь выполняет production-сборку Next.js. `pnpm typecheck` сначала
генерирует route types; next-env и .next генерируются локально и игнорируются.
TypeScript strict/typed ESLint сохранены, skipLibCheck=false; web lib ES2024 нужен
Next declarations, target ES2022. Mypy strict включает runtime scripts/tests;
Celery/Boto3 имеют закрепленные stubs, Starlette TestClient использует httpx2.
Dev использует [tsconfig.dev.json](./apps/web/tsconfig.dev.json), production/typegen —
[tsconfig.json](./apps/web/tsconfig.json): Next global route aliases из `.next/dev/types`
и `.next/types` не включаются одновременно. Оба наследуют те же strict settings;
переход `make dev` → `make build` не требует удаления cache или отключения type checking.

Для повторной offline-установки необходим предварительно заполненный cache:

```bash
UV_PROJECT_ENVIRONMENT=.cache/clean-venv uv sync --locked --offline --all-packages
pnpm install --offline --frozen-lockfile --ignore-scripts
uv build --offline --all-packages --wheel --out-dir .cache/wheels
```

Чистые Python/JS-окружения и импорт трех собранных wheels проверены в шаге 3.
Временные окружения, build outputs и binaries находятся в игнорируемых каталогах.
Unit tests используют синтетические входы; внешние провайдеры и платная сеть не вызываются.

## Локальный запуск

### Конфигурация

[.env.example](./.env.example) содержит только безопасные значения. Необязательный
корневой `.env` можно создать копированием примера, сохранив существующий файл.
Секреты остаются в игнорируемых приватных файлах, созданных setup-командами.
Не выполняйте `.env` через shell `source`.

| Переменная | Default / допустимое значение |
|---|---|
| `SEO_ENVIRONMENT` | `local` |
| `SEO_API_PORT` / `SEO_WEB_PORT` | `18000` / `13000` |
| `SEO_POSTGRES_PORT` / `SEO_REDIS_PORT` / `SEO_STORAGE_PORT` | `15432` / `16379` / `13900` |
| `SEO_PAID_INTEGRATIONS_ENABLED` / `SEO_CMS_WRITES_ENABLED` | только `false` |
| `SEO_PAID_BUDGET_USD` | только ноль: `0`, `0.0`, … |
| `LIVE_PROVIDER_TESTS` | только `0`; live providers в bootstrap недоступны |
| `SEO_LOCAL_ROOT` | необязательный абсолютный путь, только process environment |

Порты — различные целые 1024–65535. Hosts всегда 127.0.0.1; DB/user/bucket и пути
credential files фиксированы. Нельзя настроить remote endpoint или operator role для API.
Корень ищется вверх от cwd по workspace-манифестам либо задается `SEO_LOCAL_ROOT`.
Process environment имеет приоритет над `.env`; пустое значение вызывает ошибку.
Изменение конфигурации требует перезапуска приложений.

Формат `.env`: UTF-8, максимум 16 KiB, одна строка `KEY=value`, необязательные парные
кавычки, пустые строки и полнострочные `#` comments. Запрещены `export`, пробелы вокруг
`=`, inline comments, дубликаты, интерполяция `$`/backticks и symlink вместо файла.
Неизвестные ключи файла, process-переменные `SEO_*`/`NEXT_PUBLIC_*` и ошибочный регистр
отклоняются. Другие системные переменные не читаются как настройки приложения.
Проверки не выводят значения; стабильная ошибка — `CONFIG_INVALID (values withheld)`.

```bash
uv run --locked --all-packages python scripts/check_config.py
uv run --locked --all-packages python scripts/check_config.py --check-secrets
```

Первая команда не требует созданных credential files; вторая проверяет их содержимое,
права и отсутствие symlinks без сети. Ошибочная структура конфигурации прерывает startup
API/worker/web и Next build/typegen. Отсутствие credential file после запуска дает
dependency down/readiness 503; liveness по-прежнему не зависит от сервисов.
Новые зависимости не добавлены: Python использует Pydantic, web — server-side parser.

### Процессы

Локальная инфраструктура уже доступна; запуск и opt-in smoke описаны в
[infra/README.md](./infra/README.md). Сервисы публикуются только на localhost,
случайные credentials создаются локально и не включаются в репозиторий.

Из корня проекта, после locked setup и `compose up`, подготовить диагностическую
неадминистративную PostgreSQL роль (operator credentials читает только эта команда):

```bash
uv run --locked --all-packages python scripts/init_local_probe.py
```

В трех терминалах из корня (Ctrl+C завершает соответствующий процесс):

```bash
uv run --locked --all-packages python -m seo_optimus_api
uv run --locked --all-packages python -m seo_optimus_worker
NEXT_TELEMETRY_DISABLED=1 pnpm --filter @seo-optimus/web dev
```

Web: http://127.0.0.1:13000; API: http://127.0.0.1:18000. Вместо web dev можно
выполнить `NEXT_TELEMETRY_DISABLED=1 pnpm build`, затем
`NEXT_TELEMETRY_DISABLED=1 pnpm --filter @seo-optimus/web start`.
Адреса выше приведены для default ports; при переопределении используйте выбранные порты.
Bootstrap только локальный: loopback endpoints, без пользовательских URL.

```bash
curl --noproxy '*' http://127.0.0.1:18000/health/live
curl --noproxy '*' http://127.0.0.1:18000/health/ready
uv run --locked --all-packages python -m seo_optimus_worker.health live
uv run --locked --all-packages python -m seo_optimus_worker.health ready
uv run --locked --all-packages python scripts/check_local_queue.py
```

API/web live: 200 без dependency calls. Ready: 200 при успехе, иначе 503.
Worker CLI: exit 0/1; live проверяет локальный PID/process (не production supervisor),
ready дополнительно требует control pong конкретного node и PostgreSQL/Redis/S3.
API readiness отдельно проверяет свои три зависимости. Queue CLI ждет исполнения,
не только отправки; при остановленном worker exit 1. Task/receipt синтетические,
с TTL и без tenant data. При потере API страница сохраняет `unknown` для зависимостей.
Health без cache; JSON/HTTP status валидируются. Контракт — [API.md](./API.md).

### Миграции и контракты

После запуска Compose применить только локальную bootstrap-ревизию:

```bash
uv run --locked --all-packages python scripts/migrate_local.py sql
uv run --locked --all-packages python scripts/migrate_local.py upgrade
uv run --locked --all-packages python scripts/migrate_local.py current
uv run --locked --all-packages python scripts/migrate_local.py check
```

`sql` выводит offline SQL без credentials и сети. Online команды используют отдельную
operator-команду: fixed loopback/DB/user, пароль из private file, NullPool,
транзакцию/advisory lock и bounded lock/statement timeouts; секретов в URL/argv нет.
Ошибка дает exit 1 `MIGRATION_FAILED (details withheld)`.
Автомиграции в API/worker отсутствуют. `0001_bootstrap` устанавливает pgcrypto/vector
и Alembic version table; identity/jobs, app/migrate/backup roles и RLS — T01/T02.
Downgrade ниже bootstrap запрещен, чтобы не удалить ранее существовавшие расширения.
Первая ревизия не имеет previous version; fresh/repeat/rollback/recovery проверяются
в [временных БД](./tests/integration/test_local_migrations.py).

```bash
pnpm openapi
pnpm openapi:check
```

Экспорт offline из FastAPI → [OpenAPI JSON](./packages/contracts/schemas/openapi.json)
→ [generated types](./packages/contracts/src/schema.ts). `openapi:check` сравнивает оба
артефакта, не перезаписывает их и возвращает exit 1 при drift. Не редактировать generated
файлы вручную. [Typed client](./packages/contracts/src/client.ts) использует openapi-fetch
0.17.0; web readiness вызывает его, сохраняя runtime validation неизвестного JSON,
no-store/redirect error/timeout. Только реализованные health paths, без business endpoints.

Приемка шага 9 [плана](./Plan.md#412-завершение-шага-9--github-ci) пройдена:
локально 21 integration без skips с recreate/readback; на Ubuntu CI — 74 unit,
46 Node, 4 security, 1 load, 20 integration + явно отключенный recreate и
2 Chromium e2e/cleanup. T00 DONE; T01 не начат.

Для подготовленной Colima использовать context `colima-seo-optimus` через
`docker --context colima-seo-optimus …` или `DOCKER_CONTEXT=colima-seo-optimus`.
Этот context использован для проверки проектного Compose на шаге 4.

## CI и troubleshooting

[GitHub Actions workflow](./.github/workflows/ci.yml) запускается для push/PR/manual:
`checks` выполняет `make setup` и `make check`; `local-stack` — setup,
локальные миграции/integration, Chromium/e2e с cleanup. Actions закреплены по полным commit SHA;
token contents:read, checkout persist-credentials:false, provider secrets и uploads
credentials/logs отсутствуют. Версии Python/Node/uv/pnpm совпадают с локальными pins.
Workflow проверен на ubuntu-24.04:
[run 46905902356](https://github.com/appleman9709/seo-soft/actions/runs/46905902356),
оба jobs SUCCESS на code commit b3d29e8f0fffd5c2e8e6de7bd9539deba7d4197e.
Linux-specific Redis ACL/Garage RPC permissions исправлены; host credentials
остаются private, Garage cap_drop ALL/read-only сохранены. При отказе CI выводит
хвост service logs с маскированием generated credentials и ACL hashes.

| Симптом | Проверка и восстановление |
|---|---|
| `operation not permitted` в sandbox | Запросить штатный запуск нужной команды вне sandbox; не переустанавливать Developer Tools |
| Docker socket отсутствует | Проверить `colima status --profile seo-optimus`; запустить существующий профиль командой выше либо явно задать свой локальный DOCKER_CONTEXT |
| `DEV_WORKER_ALREADY_RUNNING` / `DEV_PORT_UNAVAILABLE` | Остановить предыдущий свой `make dev` через Ctrl+C; проверить владельца порта/PID. Не завершать неизвестные процессы и не удалять чужой PID file. Preflight разрешает повторный bind после TIME_WAIT, действующий listener блокирует запуск |
| `CONFIG_INVALID` / `LOCAL_SETUP_FAILED` | Запустить `uv run --locked --all-packages python scripts/check_config.py`; сверить ограниченный `.env` с примером. Не выполнять его через shell source |
| Incomplete/insecure credentials | Восстановить исходные private files с корректными правами (dirs 0700/files 0600); не генерировать новые пароли поверх существующих volumes |
| Миграция не на head | После `make infra-up` выполнить `make migrate`; неизвестную revision расследовать. Bootstrap downgrade намеренно запрещен |
| OpenAPI drift | После осознанного изменения API выполнить `make openapi` и проверить diff; CI использует compare-only target |
| Chromium executable отсутствует | `make browser-install`; Linux CI дополнительно выполняет `pnpm exec playwright install --with-deps chromium` |
| Runtime/e2e не стартует | Проверить Compose health, свободные 18100/13100 и отсутствие прежнего bootstrap worker; private logs — `.cache/dev-*` или `.cache/runtime-smoke-*` |
| CI недоступен | Нужны Git-репозиторий/remote и фактический workflow run; это оставшийся gate шага 9, локальные проверки его не заменяют |

Логи могут содержать технические детали: не включать shell tracing/verbose HTTP,
не отправлять полный Compose config/inspect или private credentials в чат.

Бизнес-сценарии T01+, live SEO/LLM/GSC API и production CMS в этом каркасе отсутствуют.
Требования безопасности и приемки заданы в [SECURITY.md](./SECURITY.md),
[API.md](./API.md), [DATABASE.md](./DATABASE.md) и [PRD.md](./PRD.md).

## T06: HTML crawler

Текущий срез добавляет typed /api/v1/projects/{id}/crawls, durable frontier,
robots/sitemaps, raw observations и continuation; подробный контракт — [API](./API.md).
До разрешённого пилота T13 доступен только явно synthetic closed fixture, public
admission закрыт. Это HTML observations, не готовый SEO report/rule engine/JS.
Применение новой local схемы: make migrate; проверка: make openapi check,
make test-integration, make test-e2e. Результаты приёмки — [Plan 4.18](./Plan.md#418-t06--html-crawler).

## T07: selective JS/PSI

make renderer-build explicitly builds the pinned offline Playwright image and probes
non-root Chromium sandbox/network-none capability. Docker access is a local worker/
operator requirement; browser receives no host mount/socket/credentials. Missing/stale
image fails closed with JS_RENDERER_UNAVAILABLE; no API startup build.
make test-integration includes build/probe and real container/DB/S3 fixtures.
POST /api/v1/projects/{id}/enrichments references a terminal synthetic crawl; sampled
results/raw/diff contracts are in [API](./API.md). Live websites/PSI/paid/CMS stay off.
Missing field metrics unknown, lab metrics explicitly synthetic; rules/audit UI T08/T09.
Acceptance evidence: [Plan 4.19](./Plan.md#419-t07--js--psi-sampling).

### T10 — локальная проверка Google Search Console

Для проверки без Google используйте только локальный тестовый вход:
в настройках своего синтетического проекта выберите тестовое подключение,
сохраните property и запустите импорт за день. В Jobs появится GSC (fixture).
Данные не поступают в таблицу фактов OAuth. Удаление тестового подключения
очищает его тестовые факты. Автоматический сценарий: [gsc.spec.ts](./tests/e2e/gsc.spec.ts).

После `make infra-up` и `make migrate` профильная проверка на выделенных
тестовых БД PostgreSQL и локальном Redis:

```sh
RUN_LOCAL_MIGRATION_TESTS=1 uv run --locked --all-packages pytest -q \
  tests/integration/test_browser_session.py tests/integration/test_google_routes.py \
  tests/integration/test_gsc_connection.py tests/integration/test_gsc_sync.py \
  tests/integration/test_gsc_quota.py tests/integration/test_local_migrations.py
```

Режим с настоящими провайдерами выключен по умолчанию. Тестовые аккаунты
не подходят для него. Границы интеграции и настройки — [SECURITY](./SECURITY.md),
маршруты — [API](./API.md), протокол приёмки — [Plan §4.22](./Plan.md#422-t10--gsc-oauth-и-импорт).

### T11 — проверка отчётов и обзора без внешних сервисов

В тестовом проекте после импорта T10 откройте «Обзор». Выберите один день
с данными и перейдите в «Сравнение и детализация». Если предыдущий день
не импортирован, разница останется неизвестной. Импортируйте предыдущий
день для сравнения. Выберите «Запрос и страница» для группировки и фильтров.
После синтетического аудита в обзоре появятся покрытие и открытые проблемы.
Внешние подключения и лимиты URL Inspection для этой проверки не нужны.

После подготовки локальных сервисов и миграций (см. T10) можно отдельно
воспроизвести сверку расчётов, прав, квот и сводки за два периода:

```sh
RUN_LOCAL_MIGRATION_TESTS=1 uv run --locked --all-packages pytest -q \
  tests/unit/test_gsc_metrics.py tests/unit/test_gsc_anomalies.py \
  tests/unit/test_gsc_inspection_contract.py tests/integration/test_gsc_metrics_api.py \
  tests/integration/test_gsc_inspection.py tests/integration/test_gsc_overview.py
```

Проверки используют синтетические ответы и отдельные тестовые базы.
URL Inspection читает сохранённый статус, а не запрашивает индексацию.
См. [договорённости о данных](./API.md) и [приёмку T11](./Plan.md#423-t11--gsc-analytics-и-обзор).
