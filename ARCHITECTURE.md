# Архитектура SEO Optimus AI

Версия 1.1 | Архитектурный проект, не существующая реализация

## 1. Выбор архитектуры (ADR)
| ADR | Решение | Причина / альтернатива |
|---|---|---|
| A01 | Modular monolith API + отдельные workers | Быстрее MVP; микросервисы после измерения нагрузки |
| A02 | Next.js + TypeScript + Tailwind/shadcn; FastAPI + Python | UI и Python SEO ecosystem, typed contracts |
| A03 | PostgreSQL + pgvector, Redis/Celery, S3-compatible object storage | SQL для прав/состояний, очередь, артефакты; Redis не source of truth |
| A04 | OIDC managed provider (Supabase Auth кандидат) | Не реализовывать пароли самостоятельно; JWT проверяется backend |
| A05 | Responses API + typed tools; Agents SDK optional | Не делать отдельный LLM-вызов на каждую страницу; оркестрация deterministic |
| A06 | DataForSEO первый SERP/keyword provider, адаптеры | Исключить lock-in и прямой массовый скрейп поисковика |
| A07 | Explicit change set + approval + outbox | Контроль внешних side effects, идемпотентность, rollback |
| A08 | T06 pinned transport + stdlib parser; Playwright изолированно в T07 | Уточнён исходный Scrapy choice: единственная SSRF граница, без второго HTTP stack; rationale — раздел T06 |
| A09 | Docker Compose локально; managed Postgres/Redis/object storage в prod | Не нужен Kubernetes в MVP; облако выбирается по бюджету/резидентности |
| A10 | uv workspace + uv.lock для Python; pnpm workspace + lockfile для TS | Единые воспроизводимые зависимости; внутренние Python-пакеты разрешаются локально через workspace sources; strict проверки запускаются до добавления entrypoints |
| A11 | Garage для локального S3 в T00; PostgreSQL 17/pgvector и Redis 8.2 | Официальные multiarch-образы закреплены digest; single-node Garage достаточен для локальных артефактов. MinIO Community больше не поддерживается; production storage выбирается отдельно |
| A12 | Local-only immutable configuration, Pydantic + server-side TS parser, без нового env dependency | Общий ограниченный data-формат и env precedence; fail-fast; paid/write/live flags и ненулевой бюджет отклоняются до T03/P3 |

```mermaid
flowchart TD
  U[Browser / Next.js] --> A[FastAPI / v1]
  A --> DB[(PostgreSQL + pgvector)]
  A --> O[Outbox dispatcher]
  O --> Q[(Redis / Celery)]
  Q --> W[Workers: crawl, analytics, llm, serp, cms]
  W --> DB
  W --> S[(Object storage)]
  W --> G[Provider gateway]
  G --> L[OpenAI and model APIs]
  G --> P[GSC / SEO providers]
  G --> C[CMS adapters]
  W --> X[Isolated crawler / browser]
  X --> I[Authorized public sites]
  A --> E[SSE / polling job progress]
```

## 2. Repository
```text
/AGENTS.md /PRD.md /ARCHITECTURE.md /DATABASE.md /API.md /PROMPTS.md /ROADMAP.md /DESIGN.md /SECURITY.md /TASKS.md
/apps/web/                 Next.js App Router
/apps/api/                 FastAPI entrypoint, auth, endpoints
/apps/worker/              Celery entrypoints, queues, scheduler
/packages/backend/         Python package: domain, services, adapters, schemas, rules
/packages/contracts/       Generated OpenAPI TS client + JSON Schemas
/infra/                    compose, deployment, migrations, observability
/tests/                    unit, integration, contract, e2e, load, evals, fixtures
/scripts/                  setup, seed, verification
```
Backend modules: identity, projects, integrations, jobs, usage, crawl, audit, gsc, keywords, content, linking, schema, serp, radar, geo, changes, tasks. Each owns service/repository; access by service interfaces, not arbitrary cross-module SQL. Alembic migrations; SQLAlchemy 2 typed models; Pydantic schemas; ruff, mypy, pytest; pnpm, ESLint, TypeScript strict, Playwright e2e. Pin versions using lockfiles, do not assume versions from spec.

## 3. Job orchestration
T01 adds [identity backend](./packages/backend/src/seo_optimus_backend/identity/),
[API router](./apps/api/src/seo_optimus_api/identity.py), forced RLS migration,
and Next server-rendered login/workspace/project selector using the generated client.
Short synchronous SQLAlchemy/psycopg transactions run in FastAPI's thread pool;
blocking DB/DNS work stays outside the async event loop. Function-scoped dependency
commits before HTTP success, so DB conflicts remain typed HTTP errors.
Scope comes from verified principal + DB membership and lasts one transaction.
Worker guard rechecks permissions independently of queued/tool input.
PyJWT[crypto] 2.15.1 handles cryptography/claims, dnspython 2.9.2 bounded TXT proof;
SQLAlchemy 2.1.9 is now a runtime dependency. Official references checked 07.12.2026:
https://pyjwt.readthedocs.io/en/stable/usage.html and
https://dnspython.readthedocs.io/en/stable/resolver-class.html.
Production OIDC provider remains unselected; pinned-key adapter and explicit local
mock are the T01 scope. No provider HTTP, CMS writes or durable jobs were added.

API validates tenant, request, limits; transaction inserts job + budget reservation + outbox event. Dispatcher publishes Celery task at-least-once; worker locks job/step, rechecks permission, obtains lease, heartbeat and checkpoints. Terminal status: succeeded, partial, failed, canceled; queued → running → terminal or retry_wait → queued. `cancel_requested` flag cooperative; noncancelable CMS step can complete and must be reconciled. Stale heartbeat reaper reconciles provider receipts before retry. Postgres is truth. Progress = completed units / discovered units; show stage and coverage even if denominator changes. SSE with event sequence and polling fallback. No secret in queue payloads, only IDs.

Queues: control (scheduler/outbox), crawl-http, crawl-js, gsc, serp, llm, cms. Per-tenant concurrency quotas and per-host crawl token bucket; JS containers with egress policy. Start small: API 2 processes, HTTP 1 worker (concurrency configurable), JS 1 worker (2 pages max), other queues separated. Measure before scaling. Scheduler locks due jobs by schedule/window and creates idempotent unique run keys. Use UTC for machine times; UI timezone project setting, GSC calendar dates remain provider dates.

Retries: exponential jitter for transient 429/5xx/network, respect Retry-After, max 3 attempts initial; 401 refresh once then reconnect, 403 permanent, validation permanent. Paid submission unknown outcome → reconciliation, never blind retry. DLQ logically persisted in job/steps, with operator replay authorized and linked to original. No retry of canceled steps. Estimate and reserve cost before external calls; ledger actual cost, release residual. Unknown billing conservatively reserve until reconciliation.

### T02: фактический локальный engine (07.12.2026)

[jobs](./packages/backend/src/seo_optimus_backend/jobs/) сохраняет job/step/events/outbox/
schedules в PostgreSQL. Только synthetic system.checkpoint; provider handlers — T03.
Submission/event/outbox атомарны; project advisory lock сериализует idempotency/quota
без выдачи editor права UPDATE project. Общего default deadline нет.
Celery jobs.execute получает только UUID, acks_late/reject_on_worker_lost/ignore_result.
Один bounded batch сохраняет checkpoint и следующий outbox. Lease 30 s + случайный
token fence не дают устаревшему worker записать результат. Heartbeat при claim/checkpoint;
каждый batch reauthorizes membership. Повторная доставка сериализуется job row lock.
Reaper: expired lease → retry_wait, backoff 2/4/8 s, максимум 3 восстановления → failed.
Queued job с потерянным broker message переотправляется через SQL outbox после 30 s.
Unknown provider outcome блокирует resubmit; reconciliation/retry gateway — T03.

Local worker запускает daemon control thread с шагом 1 s: bounded discovery/outbox/
reaper/scheduler. После рестарта читает SQL truth. Отдельный control login не читает
tenant tables: только opaque pointers и узкая revocation cleanup function. Действия
используют runtime + worker_repository с сохраненным actor/project. Нет payload/scope
logs или raw exceptions. Production supervisor/разделение очередей — последующие gates.
SSE finite replay и polling проверяют scope при reconnect. Interval schedules coalesce
missed UTC windows; cron/calendar DST не поддерживаются. Новых зависимостей нет.
Проверены 07.12.2026 официальные [Celery tasks](https://docs.celeryq.dev/en/stable/userguide/tasks.html),
[configuration](https://docs.celeryq.dev/en/stable/userguide/configuration.html) и
[SQLAlchemy locking](https://docs.sqlalchemy.org/en/21/core/selectable.html).

### T03: gateway и accounting (07.12.2026)

[usage](./packages/backend/src/seo_optimus_backend/usage/) разделяет contracts,
registry/rate config, scoped secret abstraction, accounting и execution. Registry
выполняет capabilities/quote; async adapter — submit/reconcile/health/refresh;
Receipt validation — normalize, reconcile включает polling. Отдельные live poll
API появятся с профильными adapters. Сейчас только fixture-check-v1/synthetic,
default flag false, никакого произвольного HTTP/SQL/credential wire input.

Job + quote consumption + reservation/ledger + outbox атомарны. Worker сохраняет
fenced prepared intent отдельным commit до submit. Неизвестный исход разрешает только
receipt lookup. Fixture external state коммитится отдельно для crash/receipt-gap tests.
Подтверждённый отказ допускает bounded retry; known receipt settles actual и остаток,
unknown остаётся held, включая новый месяц и отзыв прав. Owner reconcile не требует
повторного submit или включения writes. Protective SQL/lock/adapter/lease bounds
не являются общим дедлайном аудита.

Workspace cap/kill/settings используют один advisory lock перед job/outbox locks,
scope и forced RLS сохраняются. Общий cap проверяет узкий definer helper без выдачи
чужих project records. Live adapters, production vault, usage UI, delivery notices
и scheduled paid jobs остаются профильным задачам T10/T12/T23+ и UI shell T04.

## 4. Pipelines
### 4.1 Crawl + audit
Seed verified start URL/sitemap; safe DNS and redirect validation; fetch robots, sitemap indexes bounded; frontier dedupe by normalized URL, retain original. Extract status, content type, robots, canonical, hreflang, meta, headings, text hash, schema, links; HTML parse first. Select JS when rendered content materially absent; compare rendered/raw; no execution with privileged network. Save raw artifact hash/TTL and normalized snapshot. Build graph; deterministic rule registry with rule_id/version, required observations, result (pass/fail/unknown/not_applicable), evidence and test fixtures. Detect template duplicates using normalized content and similarity with manual review. Group by issue and affected URLs; compute priority per PRD. GSC overlay optional (explicit unknown if unavailable). PSI sampled by template; distinguish lab/field data, not imply site-wide CWV. Full is default; quick limits scope, not wall-clock runtime. Persist frontier, URL state, completed rule batches and checkpoints in PostgreSQL; process bounded batches with lease/heartbeat, recover unfinished work after worker restart, dedupe persisted outputs and paid operations. Finalize when frontier and rule batches are exhausted within agreed scope. Per-project URL/depth/byte/cost caps, per-request and per-batch timeouts, optional explicitly configured overall deadline (null by default for audits). On safety limit or unrecoverable missing coverage, stop enqueue and finalize partial with reasons and checkpoint; allow authorized continuation with revised limits and budget. Benchmark 500 and 5,000 URL fixtures per NFR-01; record duration, throughput, memory and coverage, no fixed total runtime threshold. Show elapsed time, stage and coverage; ETA only if estimable.

### 4.2 GSC and keywords
OAuth readonly; provider property chosen explicitly. Daily importer uses separate aggregate grains, pagination and upsert by key; reimport recent days, no double-count; watermark and completeness per grain. URL Inspection sampling prioritized by critical pages, quota from provider config. Keyword ingestion source-specific, normalize Unicode and whitespace, keep raw forms; language/region/device not merged. Embeddings retrieve candidate groups, SERP overlap confirms; AI classifies ambiguous intent. Recompute cluster version, preserve manual overrides. Hidden Gems extracts candidates via SQL then ranks by formula, AI explains only.

### 4.3 Content, Schema, Links
Approved knowledge docs chunked, embedded, tenant/project filter before vector ranking. Retrieve relevant fragments + URLs + dates, build source registry. Brief uses snapshot SERP, site inventory, facts. Draft and QA separate calls; verify claim/source binding and internal URLs deterministic; risk categories require reviewer. Schema parsed and validated, generated from observed fields, stable @id; never add unsupported claims. Linking graph edges + PageRank (NetworkX), embeddings candidate ranking, validate current donor snippet and target HTTP/indexability. All changes stored as immutable versions and proposal diffs; no direct edits by model.

### 4.4 SERP / ChatRadar / GEO
Batch scheduler expands units by market/device/model, dedupes per time window, checks quote and cap; provider gateway async submit/poll with persisted receipt, normalizes rank/sources and saves raw. Reuse snapshot for multiple competitor domains, not multiple billed calls. ChatRadar raw model responses segregate modes and versions; parser deterministic domain match and bounded alias matching, LLM classification for sentiment/recommendation with evidence. Invalid/refusal/timeout excluded from valid denominator with failure status. GEO rule engine and AI suggestions separate technical signals from editorial heuristics.

### 4.5 Apply changes
Change sets contain patch + base revision hash + target + risk + validation result. Approver signs exact version; execution worker loads approved change, current CMS revision, permission and kill switch. Conflict stops; backup before write; create durable intent then external call; receipt, readback verification, audit log. On unknown outcome reconcile by external ID/revision/client reference. Rollback creates a new change set based on current revision; no overwrite of later edits. WP draft first; other CMS capability registry determines allowed operations. Publication never called by raw chat tool.

## 5. Interfaces and reliability
Provider adapter protocols: `quote`, `capabilities`, `submit`, `poll`, `normalize`, `health`; GSC `list_properties`, `query`, `inspect`; CMS `read`, `create_draft`, `apply`, `publish`, `verify`, `restore` (unsupported raises typed error). Provider gateway enforces config, quotas, timeout, redact and usage. Model tool interface JSON schemas (PROMPTS.md), schema validation, max step/cost, server-side tenant context. Version prompts, models, rules and schema in runs. Store content hashes and IDs for reproducibility. No generic HTTP or SQL tools.

Observability: correlation IDs workspace/project/job/step/request, OpenTelemetry traces, structured logs redacted; metrics queue lag, runtime, crawler coverage, provider error/429, token usage, actual/reserved costs, publish conflicts, backup success. Alerts on stuck jobs, budget thresholds, auth failures, error rates, data lag. Sentry optional with scrubbed payloads. Target NFRs in PRD; CI load fixture and recovery tests. Deployment dev/staging/prod isolated; migrations expand/contract, feature flags, rollback application release. Backups daily encrypted, restore drills; see SECURITY.md.

## 6. Reference documentation (checked 27.11.2026 where applicable)
- Responses API: https://developers.openai.com/api/reference/responses/overview ; function calling: https://developers.openai.com/api/docs/guides/function-calling ; structured outputs: https://developers.openai.com/api/docs/guides/structured-outputs
- GSC: https://developers.google.com/webmaster-tools/v1/api_reference_index ; limits: https://developers.google.com/webmaster-tools/limits
- DataForSEO Google tasks: https://docs.dataforseo.com/v3/serp/google/organic/task_post/
- WP posts: https://developer.wordpress.org/rest-api/reference/posts/

Exact model IDs, pricing, quotas, supported geos, CMS plugin meta writes and other vendor capabilities must be verified in integration spikes, not hardcoded from this design.

Локальный Compose реализован 01.12.2026; команды, порты и ограничения —
в [infra/README.md](./infra/README.md). Все опубликованные порты привязаны к
127.0.0.1; admin/RPC/website storage не публикуются. Отдельные app/migrate/backup
DB roles и RLS остаются контрактом T01/миграций: bootstrap superuser предназначен
только для оператора и smoke, его нельзя передавать будущему API/worker.
Garage single-node не подтверждает production HA, restore или все операции AWS S3.
Выбор A11 основан на [официальном quick start Garage](https://garagehq.deuxfleurs.fr/documentation/quick-start/)
и [уведомлении MinIO о прекращении поддержки](https://github.com/minio/minio).

Шаг 5 T00: минимальный web/API/worker и operational probes, команды — в [README](./README.md).
[Health adapters](./packages/backend/src/seo_optimus_backend/health.py): Psycopg async,
Redis async, Boto3 HEAD bucket в bounded thread call для реальной SigV4 проверки.
Адреса фиксированы на loopback; нет user URL, поиска AWS credentials/metadata или
raw exception logs. Readiness без cache, parallel per-probe timeout 2 s.

Celery исполняет только синтетический `bootstrap.echo` в очереди `bootstrap`:
broker Redis DB 1, ephemeral receipt DB 2 (TTL 60 s), JSON only. CLI передает UUID,
ждет реальный result и удаляет receipt; task expires 15 s, publish retry выключен.
Это не T02 job engine: SQL jobs/outbox/leases/permissions/recovery впереди.
Worker live проверяет локальный PID file/process, ready — control pong конкретного
node плюс зависимости. API readiness отдельно проверяет свои три зависимости.

Для Boto3/Celery закреплены dev typing stubs; Starlette TestClient требует httpx2.
Next использует bundler/noEmit/generated route types и web lib ES2024 для
PromiseWithResolvers в declarations; target ES2022 и skipLibCheck=false сохранены.
Диагностический экран T00 использует минимальный CSS; design system — T04.
Generated operational API client добавлен в шаге 7.

Шаг 6 T00: [Python configuration](./packages/backend/src/seo_optimus_backend/config.py)
и [web configuration](./apps/web/src/lib/config.ts) валидируют общий контракт
[.env.example](./.env.example); process overrides выше необязательного корневого `.env`.
Оба parser отклоняют неизвестные ключи и небезопасные флаги; typed immutable snapshots
требуют restart. Только порты loopback-сервисов изменяемы. Контракт, offline validation
и запуск — в [README](./README.md#конфигурация). Секреты читаются отдельными private-file
readers при probe; отсутствие credentials не ломает независимую liveness.
Provider budgets/quotes/reservations и production configuration не реализованы.

Шаг 7 T00 (02.12.2026): [Alembic environment](./infra/migrations/env.py) принимает
явный SQLAlchemy Connection от [local operator CLI](./scripts/migrate_local.py).
Секреты не попадают в URL/config/logs; NullPool, transaction + advisory lock,
lock timeout 5 s и statement timeout 30 s. Online environment без явного Connection
отклоняется. Только pgcrypto/vector и version table; ORM metadata пока пустая.
Business roles/RLS/identity/jobs остаются T01/T02. Downgrade bootstrap запрещен,
чтобы сохранить ранее существовавшие extensions.

FastAPI → offline canonical OpenAPI JSON → openapi-typescript generated types →
openapi-fetch client. Web использует generated wire types и client с runtime validation.
Schema/client drift проверяется без перезаписи `pnpm openapi:check`.
Изолированный [codegen workspace](./tools/openapi/package.json) содержит TypeScript 5.9.3
для peer ^5.x генератора 7.13.0; приложения/contracts проверяются TypeScript 6.0.3.
Это осознанное разделение dev toolchains без отключения peer/strict checks.

Шаг 8 T00: [Makefile](./Makefile) связывает locked setup, config, local supervisor,
миграции, реальные lint/type/unit/integration/e2e/security/load и contracts checks.
[Supervisor](./scripts/dev.py) использует POSIX process groups и останавливает только
свои приложения при сигнале/отказе; Compose и volumes сохраняются. Локальные логи private,
существующие credentials/config не перезаписываются. Это не production supervisor/durable jobs.
Playwright 1.65.1 добавлен как dev dependency для минимального реального browser smoke.
[CI workflow](./.github/workflows/ci.yml): offline checks + local stack job, SHA-pinned
actions, read-only token, без provider credentials. Remote CI подтвержден в шаге 9:
[run 46905902356](https://github.com/appleman9709/seo-soft/actions/runs/46905902356),
оба jobs SUCCESS, code SHA b3d29e8f0fffd5c2e8e6de7bd9539deba7d4197e.
Next выбирает отдельный strict tsconfig для dev global route types через
typescript.tsconfigPath; production/typegen используют основной tsconfig. Это устраняет
duplicate LayoutProps после переключения dev → build без skipLibCheck/ignoreBuildErrors.

Шаг 9 T00: [port preflight](./scripts/dev.py) использует SO_REUSEADDR, чтобы
закрытое соединение в TIME_WAIT не мешало повторному запуску; действующий listener
дает DEV_PORT_UNAVAILABLE. [Integration regression](./tests/integration/test_local_runtime.py)
проверяет оба случая реальным loopback TCP. Локальная приемка пройдена (21 integration
с recreate/readback); на Ubuntu — 20 integration/1 recreate skip и 2 Chromium e2e/cleanup.
Redis использует private tmpfs ACL copy до официального drop UID, Garage получает
тот же RPC key из отдельного private env-файла; cap_drop ALL/read-only сохранены.
Исходные credentials не ротируются; source/target/env validation и негативные cases
проверены. T00 DONE; [evidence](./Plan.md#412-завершение-шага-9--github-ci).

T04: Next server pages читают project/access и bounded project choices через
существующий operational client. [Shell](./apps/web/src/components/shell.tsx)
и [jobs panel](./apps/web/src/components/jobs-panel.tsx) — client islands без
Bearer/secret props. Browser обращается к same-origin allowlisted BFF;
finite SSE и poll освобождают SQL connection между обновлениями, UI читает
snapshot как источник истины, отменяет запросы при unmount/project switch.
Root theme берётся из HttpOnly preference cookie, locale отделён от content locale.
Новых production services/DB migrations/runtime dependencies нет; axe — pinned
dev-only dependency для T04 accessibility gate.

T05 добавляет внутренние [safe GET transport](./packages/backend/src/seo_optimus_backend/safe_fetch.py)
и [scoped local S3](./packages/backend/src/seo_optimus_backend/storage.py), без нового
public HTTP fetch/upload endpoint. DNS/IP/redirect guard и immutable object ref
переиспользуются T06; caller сохраняет ref до storage IO и reconciliation.
[OTel](./packages/backend/src/seo_optimus_backend/telemetry.py) вручную инструментирует
API/worker, metadata-only JSON и low-cardinality metrics экспортируются локально;
никакой auto HTTP/SQL instrumentation с сырым контентом. SDK1.45.2 согласован с
FastAPI0.165; SDK1.46.1 отклонён из-за deprecated import в framework, strict warnings
сохранены. Existing cryptography используется только operator restore drill.
Next proxy создаёт nonce CSP до dynamic render; API имеет body/query limits и
санитизированные security headers/errors. External collector/alerts и JS isolated
networking не выдаются за реализованные. CI добавляет offline source secret scan
и explicit online locked dependency audit (общий workspace lock включает codegen);
отдельный dev dump/object restore test.

## T06 — HTML crawler

[Crawl](./packages/backend/src/seo_optimus_backend/crawl/) использует job engine:
одна доставка — один bounded HTTP request. Каждый page redirect снова проходит
frontier, robots и host slot. Frontier, raw intent и observations сохраняются с
lease fence; неизвестный PUT разрешает только readback. Ref/body коммитятся до IO,
после checksum confirmation SQL body очищается. Snapshots/edges append-only.

ADR A08 уточнён: вместо нового Scrapy HTTP stack/reactor используем pinned transport
T05 + stdlib HTML/XML parser, сохраняя единственную SSRF границу без новых deps.
Playwright остаётся T07. Robots: RFC9309 groups/merge/longest/allow tie/wildcard/$/
percent-UTF8, original authority после redirects; 5xx/network fail closed, 401/403
также консервативно закрыты. Cache <=24h; sitemap indexes deduplicated, DTD/entities
запрещены. Raw HTML не исполняется и не передаётся LLM.

Full deadline=null; quick effective cap<=500 URL. URL/depth/bytes/documents/frontier
limits дают partial. Continuation создаёт новый run, наследует observations/refs,
прежний report не меняется. Global SQL host slot: concurrency1 (строже initial2),
>=1s после response, Crawl-delay/Retry-After/backoff; другим проектам данные не выдаются.
До подтверждённого сайта/нагрузки T13 admission только source=synthetic на закрытом
fixture; public transport реализован, public admission закрыт. T07/T08/T09/T13
browser/PSI/rules/UI/500-5000 benchmarks не считаются пройденными.

## T07 — offline isolated renderer and sampled PSI

[Enrichment](./packages/backend/src/seo_optimus_backend/enrichment/) creates a separate
job/run over exact raw snapshot IDs. Deterministic selection/reasons/caps are durable;
one delivery processes one item and rechecks actor/project membership and lease.
Rendered/PSI observations and diffs live in enrichment items; T06 reports stay immutable.
Linked retry reuses success and uncertain raw refs; unknown PUT is readback-only.

Playwright1.65.1 matches the existing toolchain; official noble multiarch base digest
pinned, minimal npm lock/ci --ignore-scripts. Explicit make renderer-build checks
non-root Chromium sandbox/network-none capability; no host-browser fallback. Runtime
uses an image ID bound to source fingerprint, fresh container/page, read-only FS,
no network/host mounts/credentials, CPU/RAM/PID/tmpfs/time bounds.
Seccomp is official1.65.1 profile plus chroot inside user namespace, necessary with
cap-drop ALL; no SYS_ADMIN/privileged/host networking.

This is explicitly offline synthetic replay: only server-bound exact document/assets
can be fulfilled. Unknown resources/navigation/frames/popups/downloads/WS fail closed;
service workers are blocked. Capture is bounded, not a complete application lifecycle.
Public resource relay/header fidelity requires consent + robots/rate/pinned transport
acceptance before live T13; public browsing is not claimed.
PSI async read protocol + strict lab/field parser has a closed synthetic implementation,
no Google calls/API key/charge. Live/paid registration must use T03 quote/reservation/
receipt/privacy gates. URL/origin field observations stay separate from lab; missing
CrUX null, no site-wide CWV verdict. Audit rules are T08 below; UX remains T09.

## T08 — deterministic rules over immutable sources

[Audit](./packages/backend/src/seo_optimus_backend/audit/) is a SQL-only job handler
over exact terminal crawl/optional enrichment. Registry t08-v2 declares versions,
required observations, expected results and recommendations. Every pass/fail/
unknown/NA persists with scoped evidence/time; failed rules group with saved PRD
priority inputs. No LLM, outbound requests, guessed metrics or site mutations.

One frontier subject per delivery plus final aggregate. Lease and transaction fence
findings/checkpoint/events; restart continues from durable UUID cursor. Target facts
preload in one bounded query. Missing coverage is partial; optional missing GSC stays
visible unknown, quick never claims a complete unknown site. Comparison uses bounded
FULL JOIN over prefiltered runs; missing/unknown/NA or cohort mismatch cannot resolve.
[API contracts](./API.md#t08--deterministic-audit-reports-13122026) distinguish
standalone rule computation from the coordinated fixture UI described below;
500/5000 URL benchmarks and consented public input remain T13.

## T09 — coordinated fixture audit

An `audit.flow` parent coordinates the existing crawl, sampled enrichment and rule
jobs. A fenced worker transaction creates each child and persists its ID in the
parent checkpoint atomically; outbox delivery and existing leases recover work
across restarts. Each worker batch rechecks project membership and edit permission.
Cancellation and deadline propagate to active children. Resume creates a linked
parent, reuses successful children where safe and continues partial crawl from its
existing checkpoint. Uncertain enrichment artifacts stop the flow for reconciliation
instead of automatic replay. Optional issue retest records a same-project baseline
and runs a new audit; comparisons preserve missing data as unknown. The only enabled
flow input is an explicitly synthetic fixture. Its scope estimate is unbilled and
has no invented monetary value; there is no live or paid-provider operation here.

### T10 — локальный runtime GSC

Точки запуска API и Celery вызывают общую фабрику
[google_runtime](./packages/backend/src/seo_optimus_backend/gsc/runtime.py).
Процессы независимо собирают одинаковые OAuth, Sites и Search Analytics
транспорты. jobs.execute передаёт адаптер внутри процесса, в брокере остаётся
только UUID. Фабрика схемы OpenAPI не загружает Google credentials.
Проверка совместимости рассчитана на локальный solo-worker и общий файловый
каталог, не на кластер с несколькими независимыми worker.

### T10 — защита ключа данных до обмена OAuth-кода

После проверки state сервер создаёт UUID grant и защищает новый ключ данных
через KeyWrapper **до** резервирования pending и отправки кода Google.
При отказе на этом шаге нет ни внешнего обмена, ни пустой записи pending.
После обмена сервер шифрует токен локально уже подготовленным ключом.
Чтение для подтверждения active может быть повторено через recover.
Ни AWS, ни Google не вызываются при старте и проверке совместимости ключей.
Внешний [адаптер KMS](./packages/backend/src/seo_optimus_backend/gsc/kms.py)
не меняет схему БД. Утрата процесса до записи файла после успешного обмена
по-прежнему требует отдельной сверки.

### T10 — граница источника подтверждений

API и worker получают одинаковую конфигурацию проверки RISC через
[общую фабрику](./packages/backend/src/seo_optimus_backend/gsc/runtime.py).
Источником служит приватный каталог с подписанными событиями внешнего
получателя. Доставка не считается доказательством: решение принимает
локальный верификатор, сверяя подпись и идентификатор именно того секрета,
который зашифрован в контексте проекта и grant. Сбой источника не блокирует
обычный OAuth и не приводит к повторной отправке отзыва.

### T10 — граница идентификации пользователя и Google grant

Конкретный IdP не зафиксирован. Аутентификацию и MFA выполняет управляемый
OIDC-шлюз, [BFF](./apps/web/src/app/auth/session/route.ts) передаёт его
одноразовое подписанное подтверждение внутреннему API. [Серверные сессии](./packages/backend/src/seo_optimus_backend/identity/sessions.py)
используют Redis DB 4 и pinned JWKS. Идентичность определяется парой iss/sub,
права — БД проекта, а не claims роли. Доступ к GSC по OAuth выдаётся отдельно.
Существующие контракты очереди не получают JWT или cookie. Локальный стек
позволяет проверить этот путь с синтетическим шлюзом, но не развёртывает IdP.

### T10 — граница квот и URL Inspection

[Резервирование](./packages/backend/src/seo_optimus_backend/gsc/inspection.py)
для активных OAuth grant доступно в адаптере worker при явной серверной
конфигурации. Счётчики в Redis DB 3 отделены от Search Analytics и от
синтетических записей fixture. Результат — распределение ID страниц по
reserved, deferred, already_reserved; ни вердиктов, ни сетевых вызовов.
Контракт получения и хранения самих вердиктов относится к T11.
