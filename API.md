# API и интеграции

Версия 1.1 | Контракт для реализации OpenAPI 3.1; JSON примеры иллюстративны

## 1. Общие правила
Base `/api/v1`. OIDC JWT Bearer; service validates issuer, audience, exp, membership and role. Client never sends trusted workspace role. Project routes `/projects/{project_id}/...` (below prefix abbreviated `/p`). All resources scoped; inaccessible resource 404. UUID as string, ISO8601 UTC, GSC `YYYY-MM-DD`. Typed Pydantic requests, forbid unknown fields for mutations. Cursor pagination `{items,next_cursor}`; `limit` default 50 max 200; filters and sort allowlisted. Request ID header `X-Request-ID`. Mutations creating external jobs require `Idempotency-Key` (UUID); same key + same canonical request hash returns original job, different payload 409. Writes to versioned resources require `If-Match` ETag/version. Errors RFC 9457 style, no raw provider secrets.

```json
{"type":"about:blank","title":"Budget exceeded","status":409,"code":"BUDGET_EXCEEDED","detail":"Insufficient project budget","request_id":"req-123","retryable":false}
```
400 malformed; 401 auth; 403 role; 404 scoped not found; 409 conflict/budget/stale revision; 422 schema/validation; 429 quota (Retry-After); 503 provider unavailable. Async jobs return 202 + Location. External failures become typed job events (`PROVIDER_RATE_LIMIT`, `PROVIDER_UNAVAILABLE`, `PROVIDER_OUTCOME_UNKNOWN`, `CREDENTIAL_EXPIRED`, `CRAWL_DEADLINE` (explicit deadline only), `CRAWL_SCOPE_LIMIT`, `UNSUPPORTED_CAPABILITY`).

## 2. Endpoint catalog

### T00: локальная operational диагностика (шаг 5, 01.12.2026)

Отдельно от будущего business API `/api/v1` реализованы:

| Endpoint | Ответ |
|---|---|
| `GET /health/live` | 200 `{"status":"alive"}`; процесс, без dependency calls |
| `GET /health/ready` | 200/503, `status: ready/not_ready`, `code: READY/DEPENDENCY_UNAVAILABLE`, `checks: {postgres,redis,storage}` со значениями `up/down` |

Это локальные unauthenticated probes без tenant/user data. Нет DSN, hostname,
exception text и credentials; `Cache-Control: no-store`, серверный `X-Request-ID`.
Operational 503 использует health-схему; RFC 9457 остается контрактом business errors.
Probes выполняются заново, параллельно, timeout каждого — 2 s: SQL SELECT 1 с
неадминистративной ролью, authenticated Redis PING, signed S3 HEAD bucket.

Web имеет такие же health paths; ready валидирует API JSON/HTTP status и добавляет
check `api`. При потере API остальные checks `unknown`, code `API_UNAVAILABLE`, 503;
некорректный ответ — `INVALID_HEALTH_RESPONSE`, 503. Нет cache/redirects.
Worker CLI ready отдельно требует control pong и те же зависимости. API readiness
не утверждает работоспособность worker. Enqueue HTTP, project routes и auth
еще не реализованы. Команды — в [README](./README.md).

Шаг 6: порт API берется из validated `SEO_API_PORT`, web — из `SEO_WEB_PORT`;
host всегда 127.0.0.1. Ошибочная конфигурация прерывает startup с
`CONFIG_INVALID (values withheld)` и exit 1 до HTTP serving. Это CLI/config error,
не новый HTTP endpoint или business error. Недоступные credential files проверяются
в probes: live остается независимой, ready возвращает 503. Формат и preflight —
в [README](./README.md#конфигурация).

Шаг 7 (02.12.2026): стабильные operation IDs `healthLive`/`healthReady`.
Offline [export](./scripts/export_openapi.py) формирует
[OpenAPI JSON](./packages/contracts/schemas/openapi.json); закрепленный генератор —
[TypeScript types](./packages/contracts/src/schema.ts),
[typed fetch client](./packages/contracts/src/client.ts) используется web.
`pnpm openapi:check` отклоняет schema/client drift без перезаписи; network/probes
при генерации не вызываются. OpenAPI содержит только доступные operational endpoints,
readiness 503 описан той же схемой. Типы клиента не заменяют runtime JSON/HTTP validation.

### T01: реализованные identity/project endpoints (07.12.2026)

Business API реализован в [identity router](./apps/api/src/seo_optimus_api/identity.py);
точные поля и ответы — в [OpenAPI](./packages/contracts/schemas/openapi.json).
Все endpoints ниже, кроме dev-session, требуют Bearer. Недоступный ресурс — 404;
недостаточное разрешение внутри доступного scope — 403. Ошибки не отражают input/SQL:
`application/problem+json`, серверный request ID, `no-store`.

| Endpoint | Разрешение / поведение |
|---|---|
| `POST /api/v1/auth/dev-session` | Явный local mock flag; account owner/colleague, token 30 min; 30 выдач/min/process, далее 429 + Retry-After |
| `GET /api/v1/me` | Verified issuer/sub → UUID, auth_mode; без email/PII |
| `GET/POST /api/v1/workspaces` | Свои активные пространства / создание с owner membership |
| `GET/PATCH/DELETE /api/v1/workspaces/{workspace_id}` | Чтение / owner settings / owner disable |
| `GET/PUT /api/v1/workspaces/{workspace_id}/members` | Owner: список / назначить или отключить зарегистрированного user_id |
| `GET/POST /api/v1/workspaces/{workspace_id}/projects` | Доступные проекты / owner create |
| `GET/PATCH/DELETE /api/v1/projects/{project_id}` | Чтение / owner settings / owner soft-delete |
| `PUT /api/v1/projects/{project_id}/members` | Owner: user_id из активного workspace membership; owner имеет implicit доступ |
| `DELETE /api/v1/projects/{project_id}/members/{user_id}` | Owner: убрать назначение проекта |
| `GET/POST /api/v1/projects/{project_id}/markets` | R/O; engine/country/location_code/language/device/enabled |
| `PATCH/DELETE /api/v1/projects/{project_id}/markets/{market_id}` | Owner: заменить настройки / удалить; проверяется родительский scope |
| `GET/POST /api/v1/projects/{project_id}/domains` | R/O; hostname, scope owned/competitor; создание не подтверждает владение |
| `PATCH/DELETE /api/v1/projects/{project_id}/domains/{domain_id}` | Owner: заменить hostname/scope и сбросить proof / удалить |
| `POST /api/v1/projects/{project_id}/domains/{domain_id}/verify` | Owner, owned only; bounded DNS TXT proof; missing proof → verified_at=null |

Workspace input: name (1–120, непустое), timezone IANA (default UTC),
monthly_budget_usd Decimal >=0, максимум 18 digits/6 decimals (default 0).
Project добавляет primary_url HTTP(S), default_locale (2–3 lower-case letters,
optional uppercase country); страны/города/engine/device хранятся в markets.
URL syntax validation не заменяет будущий SSRF fetcher: T01 не делает HTTP к сайтам.
Market location_code — строка города/локации, не обещание поддержки провайдером.
Неизвестные mutation fields запрещены, bool strict; UUID/datetime/Decimal декодируются
по wire schema. Decimal responses — строки. Списки `{items,next_cursor}`,
keyset по UUID, default 50/max 200; members cursor — user_id.

PATCH workspace/project принимает полный input settings, не JSON Merge Patch.
GET/create/update возвращают ETag `"<version>"`; PATCH/DELETE требуют If-Match:
отсутствие — 428 PRECONDITION_REQUIRED, stale — 409 STALE_VERSION, проверка под row lock.
DELETE workspace отключает доступ, project — soft-delete; восстановление/retention вне T01.
Workspace owner неизменяем: нельзя отключить/понизить/добавить второго owner.
Email invitations/передача владения отсутствуют; добавляются зарегистрированные UUID.
Non-owner members получают доступ после отдельного project assignment.

DNS TXT name `_seo-optimus.<hostname>`, value
`seo-optimus-verification=<verification_token>` из domain creation response.
Resolver: 3 s, максимум 20 RR/512 chars per RR; cooldown 60 s, затем 429.
Несовпадение отзывает старый verified_at; hostname/scope edit меняет challenge.
Нет HTTP/file fallback; DNS proof не дает CMS capability/approval.
UQ/FK conflicts — sanitized 409 CONSTRAINT_CONFLICT. Внешних writes/jobs нет;
quote/reservation/Idempotency-Key для T01 не требуются.

### T02: реализованные jobs и schedules (07.12.2026)

[Job API](./apps/api/src/seo_optimus_api/jobs.py) реализует GET/POST `/p/jobs`,
GET `/p/jobs/{id}`, POST `/p/jobs/{id}/cancel` и `/retry`, GET `/events` (SSE),
GET `/events/poll` (JSON). Enqueue/retry требуют editor/owner и UUID Idempotency-Key,
возвращают 202 + Location + snapshot. Same key/canonical input/retry_of возвращает
прежнюю job; иной input — 409 IDEMPOTENCY_CONFLICT. List/read/events требуют R,
keyset UUID default 50/max 200, status enum. Лимит 20 pending jobs/project атомарен.

Единственный handler — явно synthetic `system.checkpoint`: schema_version=1,
synthetic=true, units 1–10000, batch_size 1–100, nullable aware deadline_at (default null).
Это диагностика движка, не SEO-аудит. Arbitrary fields/types/URL/shell отвергаются.
Snapshot: typed status, progress processed/discovered/elapsed_seconds/eta_seconds=null,
cancel_requested, error_code, retry_of, result_ref и UTC lifecycle times. Cost/quote — T03.
Queued/retry_wait cancel немедленный, running — cooperative после batch. Retry создает
новую job только для failed/partial; input и явный deadline сохраняются. Изменение
input требует новой job. Canceled/succeeded не повторяются. Unknown external outcome
всегда блокирует resubmit (409 PROVIDER_OUTCOME_UNKNOWN).

SSE — finite bounded replay с id=seq, event=job.*, retry=1000. Каждый reconnect с
Last-Event-ID заново проверяет scope; SQL connection не удерживается между запросами.
Poll: after>=0, limit<=200, items/next_cursor. При полном чтении клиент запоминает
последний seq. Пустой SSE содержит keep-alive comment. Snapshot доступен отдельно.
Browser jobs drawer/reconnect UX — T04.

GET/POST `/p/schedules`, PATCH `/p/schedules/{id}`: R/owner/owner, PATCH If-Match,
response ETag. Typed job, interval_seconds 60–2678400, aware next_run_at, IANA timezone,
enabled=false default. Интервалы UTC; timezone для отображения. Пропущенные окна
coalesce в один запуск; cadence сохраняется. Schedule ID + сохраненное окно дают
unique run key вместе с version; изменение конфигурации с прежним окном — новый
versioned intent. Job/outbox и next_run_at/version меняются атомарно под row lock.
Cron/calendar DST и paid schedule types пока отсутствуют — явное уточнение каталога.

### T03: synthetic provider gateway и бюджеты (07.12.2026)

Единственный provider `fixture`, capability `check`, model `fixture-check-v1`.
Все quote, usage, ledger и cost помечены `mode: synthetic`. Rate card —
[fixture_rates.json](./packages/backend/src/seo_optimus_backend/usage/fixture_rates.json):
тестовый тариф, не цена реального поставщика. `SEO_MOCK_PROVIDER_ENABLED=false`
по умолчанию; paid/live/CMS flags остаются выключенными.
`/p` = `/api/v1/projects/{project_id}`, `/w` = `/api/v1/workspaces/{workspace_id}`.
R — reader, E — editor, O — owner.

| Метод и путь | Права | Контракт |
|---|---|---|
| GET `/p/providers` | R | capabilities, mode, enabled, model/rate version, max units; без секретов |
| POST `/p/jobs/quote` | E | `{model,units,scenario?}`; 201 `{id,request,mode,rate_version,estimate_low_usd,estimate_high_usd,expires_at,month_utc}` |
| POST `/p/jobs` | E | 202 + Location, UUID Idempotency-Key; `{type:"provider.fixture",quote_id,request,deadline_at?}` |
| GET `/p/usage`, GET `/w/usage` | R / O | UTC month, budget, held, unknown held, known actual, nullable actual, complete, local kill flag |
| GET `/p/usage/ledger`, GET `/p/usage/notices` | R | UUID cursor, default 50/max 200; persistent 80/100% notices |
| PUT `/p/budget`, PUT `/w/budget` | O | full `{monthly_budget_usd,operations_stopped}`, If-Match, settings version/ETag, audit |
| POST `/p/jobs/{id}/reconcile` | O | receipt lookup only, не отправляет новую операцию; settled replay идемпотентен |
| POST `/p/jobs/{id}/retry` | E | provider job требует новый quote/body и тот же request; uncertain original блокирует retry |

`units` 1–100; explicitly synthetic scenarios: success, partial, rate_limit_once,
unauthorized_once, forbidden, unknown, timeout_after_accept, malformed. URL/prompt/
HTTP/project scope/credential fields запрещены. Schedules пока только checkpoint.
Provider progress stage — `provider`; cost содержит reserved/held/nullable actual/state.
Decimal money возвращается строками.

Quote имеет expiry ≤600 секунд, canonical request hash, rate snapshot и UTC month;
потребляется один раз, сам по себе не резервирует средства. Job, reservation, ledger,
consumed quote, event и outbox коммитятся вместе. Идемпотентный replay job работает
после expiry quote. Caps default zero: quote/submit требуют оба положительных cap,
headroom и выключенные kill switches. Снижение cap ниже exposure запрещено также
через старые settings endpoints. At most 200 active unconsumed quotes/project.
Workspace usage owner-only; editors получают только admission/threshold, без сумм
и ledger других проектов. Notices — persistent API records, доставка/UI позже.

Stable codes: `PROVIDER_DISABLED`, `PROVIDER_CAPABILITY_UNAVAILABLE`, `QUOTE_EXPIRED`,
`QUOTE_CONSUMED`, `QUOTE_MISMATCH`, `BUDGET_PERIOD_CHANGED`, `PROJECT_BUDGET_EXCEEDED`,
`WORKSPACE_BUDGET_EXCEEDED`, `BUDGET_BELOW_EXPOSURE`, `OPERATIONS_STOPPED`,
`NEW_QUOTE_REQUIRED`, `QUOTE_QUOTA_EXCEEDED`, `PROVIDER_RATE_LIMIT`, `CREDENTIAL_EXPIRED`,
`PROVIDER_FORBIDDEN`, `PROVIDER_OUTCOME_UNKNOWN`, `PROVIDER_COST_EXCEEDED`.

Unknown receipt/cost остаётся null и reserved, включая cancel/kill/revocation/new month.
Automatic reconciliation bounded; exhaustion завершает job failed/unknown с hold.
Owner может позже сверить тот же job даже с отключённым provider/kill: только receipt
lookup, новые job events, без submit. Actual выше quote сохраняется достоверно, job
fails, admission блокирует превышение cap. Реальные тарифы/API требуют своих spikes.

### Каталог остальных endpoints (план)

R=viewer and above, E=editor/owner (approver can read and approve; editing only if separately granted), A=approver/owner, O=owner. Actual check is permission set, not role ordering. Async endpoints use Jobs.

| Method + path | Permission | Request / response |
|---|---|---|
| GET /workspaces | R | list memberships |
| POST /workspaces | authenticated | name, timezone → workspace |
| GET/POST /workspaces/{id}/projects | R/O | list / name,primary_url,locale,timezone,budget → project |
| GET/PATCH /p | R/O | project settings, ETag |
| GET/POST /p/markets | R/O | engine,country,location_code,language,device |
| GET/POST /p/domains | R/O | hostname,scope → verification challenge |
| POST /p/domains/{id}/verify | O | DNS TXT or safe file verification → status |
| GET /p/integrations | R | capabilities, status, masked label |
| POST /p/integrations/{provider}/connect | O | OAuth start or secure credential input → authorization URL/status |
| GET /oauth/{provider}/callback | OAuth state | state/code → server callback + safe redirect |
| DELETE /p/integrations/{id} | O | disconnect/revoke, stop dependent schedules |
| GET /p/integrations/{id}/properties | O | allowed GSC properties |
| PATCH /p/integrations/{id} | O | select property/capabilities/config |
| POST /p/jobs/quote | E | type,payload → estimate range,reservation,expires_at |
| GET /p/jobs | R | status,type,cursor |
| GET /p/jobs/{id} | R | job + coverage + cost |
| GET /p/jobs/{id}/events | R | SSE Last-Event-ID; polling fallback |
| POST /p/jobs/{id}/cancel | E | cooperative cancel |
| POST /p/jobs/{id}/retry | E | new authorized job linked to prior; unknown external outcome blocked |
| POST /p/audits | E | mode (full default, quick optional), limits, quote_id → job |
| POST /p/audits/{id}/resume | E | revised limits, quote_id → new linked continuation job; preserve checkpoint and previous report |
| GET /p/audits | R | history |
| GET /p/audits/{id} | R | summary,coverage,issues counts |
| GET /p/audits/{id}/issues | R | severity,rule,priority,status,page,cursor |
| GET /p/pages | R | search,indexability,language |
| GET /p/pages/{id}/snapshots | R | crawl observations |
| POST /p/gsc/sync | O (T10), E план | integration_id,start_date,end_date,grains → job |
| GET /p/overview | R | source, integration_id, start, end → GSC, аудит, открытые проблемы |
| GET /p/gsc/metrics | R | integration,period,grain,filters → series,totals,coverage |
| GET /p/gsc/reports | R | group_by, периоды, фильтры, cursor → строки и аномалии |
| GET /p/gsc/inspection-pages | O | integration_id, after → доступные страницы |
| GET /p/gsc/inspections/{job_id} | R | сохранённые результаты URL Inspection |
| POST /p/gsc/inspect | O (T11), E план | integration_id, page_ids, critical? → job |
| POST /p/keywords/import | E | CSV upload ref, market, source → job |
| POST /p/keywords/research | E | seeds,market,provider,quote_id → job |
| GET/PATCH /p/keywords[/{id}] | R/E | list or manual intent/target override |
| POST /p/clusters/rebuild | E | market,method,quote_id → job |
| GET /p/clusters | R | version,provisional,market |
| PATCH /p/clusters/{id} | E | target, label, membership overrides |
| POST /p/opportunities/run | E | market,date_window → job |
| GET /p/opportunities | R | type,score,confidence,market |
| POST /p/briefs | E | cluster_id,target_url,locale,quote_id → job |
| GET/PATCH /p/briefs[/{id}] | R/E | brief list/detail or new version |
| POST /p/drafts | E | brief_id,knowledge_scope,quote_id → job |
| GET/PATCH /p/drafts[/{id}] | R/E | detail or new version |
| POST /p/drafts/{id}/qa | E | version → job |
| GET/POST /p/knowledge | R/E | list or upload + approval workflow |
| POST /p/knowledge/{id}/approve | A | version → approved source |
| POST /p/schema/generate | E | page_ids,quote_id → job |
| GET /p/schema/proposals | R | page_id,status |
| POST /p/schema/{id}/validate | E | exact version → validation |
| POST /p/links/analyze | E | crawl_run_id,limit → job |
| GET /p/links/suggestions | R | donor,target,score,status |
| POST /p/serp/checks | E | keyword_ids or saved selection,market_ids,depth,quote_id → job |
| GET /p/serp/positions | R | keyword,market,date,brand → history/status |
| GET /p/serp/checks/{id} | R | snapshot + observed features |
| GET/POST /p/brands | R/E | domains,aliases,is_own |
| GET/POST /p/radar/prompts | R/E | prompt,locale,category,version |
| POST /p/radar/checks | E | prompt_ids,model_configs,repeats,quote_id → job |
| GET /p/radar/metrics | R | date,model,mode,locale,brand → denominator + rates |
| GET /p/radar/checks/{id} | R | response,mentions,citations,metadata |
| POST /p/geo/assess | E | page_ids,quote_id → job |
| GET /p/geo/assessments | R | page,technical/editorial findings |
| GET/POST /p/schedules | R/O | type,cron/timezone,config,budget |
| PATCH /p/schedules/{id} | O | enabled/config |
| GET/POST /p/tasks | R/E | list/create |
| PATCH /p/tasks/{id} | E | status,assignee,priority |
| POST /p/tasks/{id}/comments | E | text |
| GET/POST /p/changes | R/E | list/create from approved artifact reference, not arbitrary code |
| POST /p/changes/{id}/validate | E | exact version → report |
| POST /p/changes/{id}/submit | E | exact hash → pending approval |
| POST /p/changes/{id}/approve | A | hash,decision,reason → approval |
| POST /p/changes/{id}/apply | A | hash,quote_id → CMS job |
| POST /p/changes/{id}/rollback | A | create new rollback change set, not immediate write |
| GET /p/usage | R | reserved,actual,unknown,provider,month |
| PATCH /p/budget | O | monthly cap/kill switch |
| POST /p/agent/runs | E | message,context,quote_id → job |
| GET /p/agent/runs/{id} | R | plan,steps,artifacts,evidence |
| POST /p/exports | R | type,filters,format → job + authorized signed URL |

`[/{id}]` denotes two explicit routes (list GET and resource GET/PATCH) when applicable. Membership invite/remove endpoints under `/workspaces/{id}/members` owner only; self info `/me`. CSV imports via signed upload (size/type limits), finalize by hash. Exports protect spreadsheet formula injection.

## 3. Example contracts
### Full audit (default)
```http
POST /api/v1/projects/{project_id}/audits
Idempotency-Key: 71be4de9-a252-4735-ac86-79a517f07f74
Content-Type: application/json
```
```json
{"mode":"full","limits":{"max_urls":5000,"max_js_pages":100,"max_psi_samples":20,"deadline_seconds":null},"quote_id":"uuid"}
```
```json
{"job_id":"uuid","status":"queued","audit_id":"uuid","estimated_cost_usd":"0.25"}
```
Job response:
```json
{"id":"uuid","type":"audit","status":"partial","stage":"report","progress":{"processed":420,"discovered":500},"coverage":{"fetched":420,"discovered":500,"ratio":0.84,"skipped_reasons":{"url_limit":80}},"result_ref":{"type":"audit","id":"uuid"},"cost":{"reserved_usd":"0.25","actual_usd":"0.12"},"error_code":"CRAWL_SCOPE_LIMIT"}
```
`deadline_seconds` is nullable and defaults to null for audits; numeric limits are examples, validated against project safety policy. `quick` uses a smaller agreed scope, not a mandatory runtime. Progress includes `elapsed_seconds`, `eta_seconds` (nullable), current stage and coverage; resume is idempotent, requires a new quote if paid, and carries forward checkpoint/evidence lineage. A cancelled run may retain partial evidence; its terminal state remains canceled.

Issue response fields: `id,rule_id,rule_version,severity,priority,score,confidence,affected_count,evidence[],recommendation,status`; evidence `{snapshot_id,url,field,observed,expected,observed_at}`. `observed` may be null; never fabricate. SSE event `id: 42`, `event: job.progress`, `data: {"job_id":"uuid","stage":"crawl","processed":120,"discovered":500}`. Resume by Last-Event-ID, if purged GET current snapshot.

### GSC metrics
`GET /p/gsc/metrics?integration_id=...&grain=page&start=2026-10-01&end=2026-10-31&search_type=web` returns `grain,filters,source,series[],totals,coverage{latest_final_date,partial_dates,limitations}`. Rows `date,page,clicks,impressions,ctr,position`; CTR decimal fraction, position weighted. Unsupported grain/filter 422; no silent substitute.

### Change approval
```json
{"operation":"update_page_meta","artifact_ref":{"type":"draft","id":"uuid","version":2},"target_page_id":"uuid","integration_id":"uuid","base_hash":"sha256:..."}
```
Create returns `id,version,patch_hash,status,diff,risk_class,validation`. Approval `{"patch_hash":"sha256:...","decision":"approve","reason":"Reviewed exact diff"}`. Apply checks permissions/expiry/base revision/kill switch again. Stale version 409, unknown external outcome blocks retry, receipt visible. Never allow arbitrary HTML scripts through patch; safe JSON-LD adapter only.

## 4. Provider integrations and spikes
| Provider | Contract / official source | MVP behavior |
|---|---|---|
| OpenAI | Responses API `/v1/responses`, function calling + strict structured output; embeddings endpoint | Config model IDs from account, token caps, schema validation, refusal handling. ChatGPT subscription separate. https://developers.openai.com/api/reference/responses/overview |
| GSC | OAuth readonly `https://www.googleapis.com/auth/webmasters.readonly`; `GET /webmasters/v3/sites`; POST `/webmasters/v3/sites/{encodedSiteUrl}/searchAnalytics/query`; URL Inspection `POST https://searchconsole.googleapis.com/v1/urlInspection/index:inspect` | Explicit property, paginate `startRow`/`rowLimit` per docs, daily incremental/reimport; provider limits configurable. URL Inspection not indexing request. https://developers.google.com/webmaster-tools/v1/api_reference_index ; https://developers.google.com/webmaster-tools/limits |
| DataForSEO | `POST https://api.dataforseo.com/v3/serp/google/organic/task_post`, corresponding task_get advanced per docs; Basic auth via vault | Standard queue, batch by provider limit, receipt polling, per-task status, quote, market registry; supported location/language/device discovered. https://docs.dataforseo.com/v3/serp/google/organic/task_post/ |
| Keyword providers | DataForSEO Labs/Keywords Data, Google Ads, Wordstat | CSV fallback; volume/CPC/KD source semantics; permissions, costs, geos and rate limits tested before enablement. https://docs.dataforseo.com/ ; https://developers.google.com/google-ads/api/docs/keyword-planning/overview ; https://yandex.ru/dev/wordstat/ |
| PageSpeed | `GET https://www.googleapis.com/pagespeedonline/v5/runPagespeed` | small sample, lab vs field flags, missing values not fail. https://developers.google.com/speed/docs/insights/v5/get-started |
| WordPress | REST `/wp-json/wp/v2/posts` and `/pages`, create/update status draft; plugin-specific meta requires explicit registered REST fields | sandbox + restricted application credential; draft readback, revision/backup capability checked. https://developer.wordpress.org/rest-api/reference/posts/ |
| Tilda/Bitrix/Webflow | adapter capability spike | export HTML/JSON-LD/metadata patches until validated supported mutation API; no claim of universal write support |
| Claude/Gemini/DeepSeek | official model APIs; search/grounding availability depends on provider/account/model | provider-specific adapter, store observed model identifier + mode, raw citations and costs. https://docs.anthropic.com/ ; https://ai.google.dev/gemini-api/docs ; https://api-docs.deepseek.com/ |
| Yandex SERP | SEO provider with verified region/device coverage | no direct prohibited scraping; feature disabled until contract test |

GSC API does not guarantee complete query rows. Google guide documents top-row limits (currently 50K/day/search type in guidance), verify account/runtime; no synthetic fill. Source: https://developers.google.com/webmaster-tools/v1/how-tos/all-your-data. Provider prices/limits are deliberately not fixed in this spec; quote service versioned rate card plus actual ledger.

## 5. API tests
Generate OpenAPI and TS SDK in CI, validate schema drift. Contract fixtures for provider success/empty/partial/429/401/timeout/malformed/unknown receipt. Tests: idempotency same/different body, cross-tenant, cursor stability, invalid filter, budget concurrency, SSE reconnect, cancellation, approval expiry/stale hash, publish conflict/readback/rollback, export sanitization. Live smoke tests explicitly gated by environment and small budget; no external paid calls in default CI.

### T04 — browser shell (08.12.2026)

`GET /api/v1/projects/{project_id}/access` возвращает текущие `role` и
`permissions` после обычных membership/project assignment/RLS проверок.
READ достаточно; чужой/отозванный scope — 404, без сессии — 401.
Это данные для UI, каждая последующая операция повторно авторизуется сервером.
Изменений DB schema нет.

Same-origin Next BFF `/api/projects/:id/jobs` допускает только GET list,
GET `/:job`, GET `/:job/events` (finite SSE), GET `/:job/events/poll` и
POST `/:job/cancel`. UUID/status/cursor/after валидируются, page size = 50;
нет generic proxy, enqueue/retry/provider writes. Cookie переводится в Bearer
только на сервере, upstream error body/headers не пересылаются. Все ответы
no-store; события сохраняют seq, Last-Event-ID и повторную авторизацию.
POST требует точный configured loopback Origin; backend снова проверяет EDIT.
`POST /api/preferences` принимает только `{theme: light|dark}` с тем же Origin
и сохраняет HttpOnly/SameSite=Strict preference cookie (local HTTP Secure=false).

Canonical UI: `/projects/:id/overview|jobs|settings?lang=ru|en`; jobs query
`status`, `cursor`, `job` не содержит credentials. При смене проекта job/cursor
сбрасываются. Выбор проекта ограничен первой страницей плюс текущий deep link;
полный cursor selector доступен через `/workspaces`.

### T05 — safety boundary (09.12.2026)

Новых public business endpoints нет; OpenAPI/client дополнены общими Problem
ответами 400/403/408/413/414/500 для транспортных границ. API выдаёт
server request ID/no-store/nosniff/DENY/no-referrer и CSP `default-src 'none'`.
Unsafe requests с присутствующим чужим Origin → 403 ORIGIN_INVALID; Bearer CLI
без Origin сохраняется. Cookie mutations BFF требуют точного local web Origin.
JSON body stream ограничен 64 KiB/10 s, query — 8192 bytes; ошибки 408/413/414
санитизированы. Неожиданная ошибка → 500 INTERNAL_ERROR без exception text.
Preference payload ограничен 1024 bytes. Next page CSP получает новый nonce на
каждый request, script strict-dynamic, frame/object/base restrictions; в production
build нет unsafe-inline/unsafe-eval. Local HTTP не получает HSTS/upgrade-to-HTTPS.

Safe fetch и private object storage — внутренние server adapters, не AI tools
или arbitrary URL/upload endpoints. Policy/ref должны быть связаны с проверенным
project context. Signed object GET после membership/role/metadata recheck,
TTL <=300 s и остатка retention; link — bearer capability до expiry, не логировать.
DB/object reference persistence и robots/frontier orchestration добавит T06;
браузерный JS adapter не зарегистрирован до изолированного egress в T07.

### T06 — HTML crawler

Typed crawl.html добавлен в /p/jobs и POST /p/crawls:
{source:public|synthetic,mode:full|quick,limits?,deadline_at?,resumed_from_id?},
schema_version1, forbid unknown fields. URL/host/project scope не аргументы.
Сервер выбирает seed/allowlist. Public до consent T13 возвращает 409
CRAWL_LIVE_DISABLED; synthetic — закрытый fixture без DNS/socket.
Editor/owner, UUID Idempotency-Key, 202 + Location на job. Cancel/SSE/poll — job API;
generic retry возвращает CRAWL_RESUME_REQUIRED.

Limits: max_urls default5000/max50000, max_depth20/max100, max_bytes64MiB/max512MiB,
max_documents100/max1000; quick effective max_urls=min(config,500), deadline=null.
Body<=2MiB. Hard frontier cap50000: partial с omitted; continuation с потерянным
frontier блокируется CRAWL_FRONTIER_EXHAUSTED до review policy.

READ: GET /p/crawls[/{id}], GET /p/crawls/{id}/frontier и /snapshots.
UUID cursor default50/max200. Report: source/synthetic/mode/status/resumed_from_id,
discovered/fetched/blocked/failed/deferred/pending/omitted, bytes_received,
nullable coverage, limits/error_code. Coverage только обнаруженного eligible scope,
не всего неизвестного сайта. Snapshots: fetched_at/status_code/content_type/raw,
observations/raw_artifact_id; HTML не рендерится.

POST /p/crawls/{id}/resume: E, Idempotency-Key, {limits,deadline_at?} → новый job/run;
partial/failed/canceled only, limits не уменьшаются, source/mode/project сохраняются.
Завершённые observations/raw refs наследуются, pending продолжаются, исходный отчёт
immutable. Unknown PUT только readback. POST /p/crawls/{id}/artifacts/{artifact_id}/link:
READ recheck + ready checksum ref, signed attachment <=300s; foreign404,
missing/expired raw503. Audit rules/issues/UX — T08/T09.

### T07 — selective JS/PSI enrichment

POST /p/enrichments (E, UUID Idempotency-Key) → 202 JobOut + Location:
{crawl_run_id,limits?,strategy:mobile|desktop=mobile,deadline_at?:aware|null=null}.
Job crawl.enrich, progress.stage=enrichment, synthetic=true, cost=null.
No URL/host/project/credential/provider arguments. Parent must be terminal,
same-project, source=synthetic. Live/paid PSI adapters are not registered.
GET /p/enrichments/{id}: source_complete, sampled=true, selection_version=t07-v1,
candidates/selected/processed/succeeded/partial/failed/deferred, limits/strategy/error.
GET /p/enrichments/{id}/items: UUID cursor default50/max200; source_snapshot_id,
method/state/url/template/reason/observed_at, nullable result/error_code/raw_available.
Processed counts terminal dispositions including deferred; selected excludes deferred.
POST /p/enrichments/{id}/items/{item_id}/raw-link (R): reauthorization/checksum,
signed attachment <=300s; foreign404, missing/unknown/expired503.

Limits: max_js_pages100/max200, max_psi_samples20/max50; quick parent effective20/5;
zero/selection limit persists deferred items and partial. page_timeout_ms5000,
range500–10000; settle_ms300/range0–1000. No overall deadline by default.
JS reason: scripts, sparse (<30 words) or unknown raw content. PSI: first normalized
URL per heuristic path template, numeric IDs collapsed, query ignored; explicit sample,
not site-wide coverage. JS result stores rendered observations/links and raw/rendered
diff. PSI stores lab separately from URL and origin field data, version/time/strategy/
source=synthetic. Missing field data remain null, site_wide_cwv=null. Succeeded
measurement does not mean SEO rule pass; missing lab/runtime error/timeout → partial/error.
Original T06 report/snapshots/graph stay immutable. Job cancel/SSE/poll apply;
generic retry creates a linked enrichment, inherits success and reconciles uncertain
raw identity by readback only. Live/paid requires T03 admission before registration.
Codes: ENRICH_SOURCE_NOT_TERMINAL, ENRICH_LIVE_DISABLED, ENRICH_SELECTION_LIMIT,
ENRICH_DEADLINE, ENRICH_INCOMPLETE, ENRICH_ROBOTS_UNAVAILABLE, ENRICH_RAW_UNAVAILABLE,
ENRICH_STORAGE_OUTCOME_UNKNOWN, JS_RENDERER_UNAVAILABLE, JS_TIMEOUT,
JS_RESOURCE_BLOCKED, JS_SCRIPT_ERROR, PSI_TIMEOUT, PSI_MISSING_LAB,
PSI_RUNTIME_ERROR, PSI_INVALID_RESPONSE. Audit rules are implemented in T08 below;
the audit UI remains T09.

### T08 — deterministic audit reports (13.12.2026)

The earlier full-audit JSON example describes the product contract; the current
coordinated T09 fixture implementation is specified below.
Current standalone computation consumes existing terminal T06/T07 observations:
no new crawl, network, LLM or paid calls; no quote for this local unbilled job.

| Endpoint | Permission / contract |
|---|---|
| POST `/p/audits` | E, UUID Idempotency-Key, `{crawl_run_id,enrichment_id?:UUID|null,resumed_from_id?:UUID|null,deadline_at?:aware|null}`; schema1/type=audit.rules; 202 JobOut + Location |
| GET `/p/audits[/{id}]` | R, history/summary; UUID cursor default50/max200 |
| GET `/p/audits/{id}/rules` | R, immutable registry snapshot: id/version/required/severity/fields/expected/recommendation |
| GET `/p/audits/{id}/findings` | R, all four result states; bounded UUID cursor; filters result/rule_id/severity |
| GET `/p/audits/{id}/issues[/{issue_id}]` | R, grouped failures; severity/priority/rule_id filters; bounded UUID cursor; representative evidence, affected_count, score/components/version |
| GET `/p/audits/{id}/compare/{baseline_id}` | R on both same-project terminal reports; default50/max200, SHA256 cursor; matched normalized URL/rule/version |
| POST `/p/audits/{id}/resume` | E, UUID Idempotency-Key, `{deadline_at?:aware|null}`; new linked rule run over the same immutable source |

Admission only source=synthetic; enrichment must reference this exact crawl and be
terminal. Progress.stage=rules; processed/discovered = frontier subjects + final
aggregate. Elapsed observed, ETA/cost nullable, deadline=null by default. Generic
cancel/SSE/poll/retry apply. Resume/retry recomputes local rules with no external
side effects; original reports remain immutable. Additional URL collection requires
separate crawl continuation and a new audit over its source.

Registry t08-v2 covers status/redirects, robots/sitemap observations, canonical,
Google-applicable robots meta/X-Robots-Tag, hreflang format/targets/reciprocity,
title/description/H1, exact text duplicate candidates, internal link status,
sitemap orphan candidates, technical indexability signals and JSON-LD syntax.
Named HTTP bot directives apply only to that bot: e.g. `robots: noindex` is not
a generic Googlebot directive; unprefixed `noindex` and `googlebot: noindex` are.
JS consistency binds exact enrichment items; PSI lab samples stay separate from
missing field/GSC evidence. No actual indexing or site-wide CWV verdict. Schema
vocabulary/visible facts/rich-result eligibility remain T20. H1/duplicate/orphan
findings are review heuristics; absent optional canonical/Schema/alternates can be NA.

Finding: fingerprint, rule/version, result/reason, severity, nullable confidence,
recommendation, observed/evaluated times, evidence with scoped frontier/snapshot/
enrichment IDs, fields/observed/expected. Excerpts bounded20 entries/2000 chars/depth6;
exact source stays linked. Issue group=rule/version; affected URLs are failed findings
with that rule. Confidence=min evidence, reach=equal-weight affected/discovered URL
fraction (business importance unavailable); impact/ease=versioned rule heuristics.
PRD formula uses nonnegative half-up rounding, with persisted inputs/reasons/version.
P0 only for complete full discovered eligible HTML noindex: >=2 pages, root included,
all eligible HTML excluded, no uncertain/changed JS sample. Never authorizes a write.

Coverage: subjects/processed, expected/evaluated checks, four state counts,
known-results ratio, source_complete, complete/reasons. Optional GSC/PSI unknown
can coexist with complete core coverage; unknown and ratio remain visible. Missing
required evidence/source gaps/cancel/deadline prevent complete. Complete refers to
evaluation of the agreed discovered scope, not absence of issues or unknown site URLs.

Comparison: before/after, finding IDs, introduced/resolved/persisting/unchanged/
inconclusive. Only matched pass/fail can resolve/introduce. Missing URL, unknown,
NA or mode/registry/enrichment configuration mismatch is inconclusive; a partial
run cannot resolve an absent URL. Sources keep original coverage.
Codes: AUDIT_LIVE_DISABLED, AUDIT_SOURCE_NOT_TERMINAL, AUDIT_ENRICHMENT_MISMATCH,
AUDIT_NOT_RESUMABLE, AUDIT_RESUME_MISMATCH, AUDIT_COMPARE_NOT_TERMINAL,
AUDIT_REGISTRY_UNAVAILABLE, AUDIT_DEADLINE, AUDIT_INCOMPLETE; foreign404, role403,
idempotency conflict409. The coordinated fixture UI/tasks/export/retest are described below.

Rule semantics checked against primary references on13.12.2026:
[Google robots meta/X-Robots-Tag](https://developers.google.com/search/docs/crawling-indexing/robots-meta-tag),
[canonical signals](https://developers.google.com/search/docs/crawling-indexing/consolidate-duplicate-urls),
[HTTP status and indexing](https://developers.google.com/crawling/docs/troubleshooting/http-status-codes),
[structured data guidelines](https://developers.google.com/search/docs/appearance/structured-data/sd-policies).

Interrupted reports retain individual findings. Grouped issues finalize only after
all rule subjects are traversed; consumers must treat issue groups as pending while
coverage.processed < coverage.subjects, including cancel/deadline interruptions.

### T09 — audit export and report slice

`GET /p/audits/{id}/export`: R; UUID cursor and limit default50/max200, optional
severity/priority/rule_id/exact observed URL/task_status filters identical to issue
listing. URL is compared with saved failed findings and is never fetched. UTF-8 CSV is an
attachment, no-store, nosniff; `X-Next-Cursor` is present only if another page
exists. The export contains one bounded page of grouped issue metadata. Formula
prefixes, including after whitespace/BOM, are escaped with an apostrophe; RFC CSV
quoting protects commas, quotes and newlines. The browser proxy exposes a page of
50 and requires the same authorized project session; it does not expose credentials.
The UI labels fixture reports and preserves partial/unknown states; export covers
one bounded page, not an unbounded complete dataset.

### T09 — task slice

`POST /p/tasks` (E) accepts `{issue_id}` and creates at most one task per project
and issue; a repeated request returns the existing task. The issue is resolved in
the caller's project and its rule/priority are copied; input cannot set tenant,
creator, priority or evidence. `GET /p/tasks` (R) supports status/issue_id and
UUID cursor default50/max200; `GET /p/tasks/{id}` (R) returns ETag `"version"`.
`PATCH /p/tasks/{id}` (E) requires `If-Match` and `{status,assignee_id}`; status
open/in_progress/done, nullable assignee must be an active member of this project.
Missing precondition428, stale409, inaccessible404, role403, invalid assignee422.
`POST /p/tasks/{id}/comments` (E) requires UUID Idempotency-Key and nonblank text
up to4000 characters; same key/body/author/task replays, different request409.
`GET .../comments` (R) uses UUID cursor default50/max200. Comments are plain text.
UI connects a task to its issue, allows status/assignee/comment edits for editors,
and paginates comments and tasks. Task output includes the associated `audit_id`.

### T09 — coordinated synthetic audit flow

`POST /p/audit-flows/quote` (E) validates the fixture request and returns effective
HTML/JS/PSI limits; quick mode caps them at 500/20/5. This is an informational
unbilled estimate, with unknown cost (`null`) and paid providers disabled; it is
not a paid-provider quote or reservation. `POST /p/audit-flows` (E) requires a
UUID Idempotency-Key and returns 202 with a durable parent job. The request accepts
only `synthetic: true`, mode, bounded crawl/enrichment limits, strategy and an
optional timezone-aware deadline. Full is the default; there is no default overall
deadline. The parent orchestrates scoped crawl, enrichment and rule jobs; generic
job status, progress, events and cancellation apply. Parent `result_ref` records
stage, settings and child IDs, including the resulting `audit_id`.

Resume creates a new parent using `resumed_from_id`; mode, strategy and retest
identity must match, limits cannot decrease, and the previous parent and children
must be terminal. Successful work is reused or continued through existing child
lineage; a potentially uncertain enrichment artifact produces
`FLOW_RECONCILE_REQUIRED` instead of blindly repeating it. Generic job retry rejects
flow parents with `FLOW_RESUME_REQUIRED`. An optional `retest_issue_id` identifies
an issue in a terminal report in the same project and records its baseline audit;
retest runs a new fixture audit and comparison retains inconclusive/unknown results.
This fixture flow does not enable a live crawl, paid adapter or CMS write.

### T10 — local GSC connection (15.12.2026)

The dev-only owner simulator uses a separate prefix `/p/gsc/fixture` to prevent
confusion with live OAuth. GET returns synthetic connection status. POST /connect
accepts an S256 challenge and issues a synthetic code/state for the server action.
POST /callback verifies both plus the verifier and returns allowed fixture
properties. PATCH /{integration_id} selects an exact property once; DELETE
/{integration_id} disconnects. Both require If-Match with the quoted version
(428 missing, 409 stale). Live integration endpoints above are not enabled.

### T10 — GSC fixture sync (0010)

Dev only: `POST /api/v1/projects/{project_id}/gsc/fixture/sync` requires ADMIN,
a selected fixture property and Idempotency-Key. Body: integration_id,
start_date and end_date (inclusive, 1–31 days), grains (1–5 distinct);
type=gsc.fixture.sync, synthetic=true. Returns 202 with job and Location.
Poll Jobs for progress and per-grain watermark/lag within this run.
Generic job creation/retry cannot start this import. This is not live GSC sync.

### T10 — Google OAuth (серверный контракт, выключен по умолчанию)

При явно переданном GoogleOAuth и аутентификации владельца проекта:
- POST /api/v1/projects/{project_id}/integrations/gsc/connect → 200
  {authorization_url}, cookie __Host-gsc-session (Secure, HttpOnly,
  SameSite=Lax, Path=/, 600 секунд). В браузере активна одна попытка.
- GET /api/v1/oauth/gsc/callback?state=…&code=… → 303 на
  /projects/{project_id}/settings, cookie удаляется. Повтор state, подмена
  сессии, неоднозначные параметры отклоняются. Токены не возвращаются.

Оба запроса требуют одного Bearer. Будущий HTTPS BFF должен передавать
Bearer из серверной сессии и cookie, не журналировать query и не следовать
303 автоматически. Прямая навигация Google к API без BFF не авторизует
пользователя. Без адаптера для авторизованного запроса — 404.

### T10 — HTTPS BFF Google OAuth

Включается только при заданном серверном GSC_WEB_ORIGIN (канонический
HTTPS origin без пути и завершающего слеша, переменная процесса web).
POST /oauth/gsc/connect?project={uuid} требует совпадения Origin и Host,
возвращает только проверенный URL Google и отдельную HttpOnly cookie.
Redirect URI адаптера: {GSC_WEB_ORIGIN}/oauth/gsc/callback. GET этого
адреса отдаёт промежуточную страницу, POST принимает форму того же сайта
и вызывает GET API с Bearer и одноразовой cookie. В браузер возвращается
303 только в настройки проекта, при ошибке с gsc_error=1.
Локальный клиент API остаётся на фиксированном loopback; backend-адаптер
настраивается отдельно и по умолчанию выключен.

### T10 — восстановление SQL-реестра Google

POST /api/v1/projects/{project_id}/integrations/gsc/recover?after={uuid}
(ADMIN, настроенный OAuth-адаптер). Необязательный after — исключающий
курсор по UUID. 200: checked, changed, next_cursor (null в конце).
До 25 неотозванных записей за вызов. Без обмена кода и запросов к Google.
Отсутствующий секрет не активирует pending; утрата активного секрета
переводит запись в quarantined. Подтверждённый отзыв даёт revoked.

### T10 — отзыв OAuth через проектный реестр

База /api/v1/projects/{project_id}/integrations/gsc, ADMIN, адаптер включён.
GET /grants?after={uuid} → items (до 25 пар id/status), next_cursor.
DELETE /grants/{grant_id} → 200 {id,status}; удаляется доступ, а не строка.
pending → 409 GSC_GRANT_PENDING. Только revoked подтверждает отзыв.
quarantined означает локальную блокировку без подтверждения провайдера.
Повтор DELETE не переотправляет отзыв. POST /recover также проверяет
доверенные подтверждения для изолированных токенов; новые попытки отзыва
не выполняются. Параметра для подтверждения со стороны клиента нет.

### T10 — настройки подключений GSC

При настроенном GSC_WEB_ORIGIN веб-сервер запрашивает список grant через
сессионный клиент API только для ADMIN. Параметр grant_after — курсор UUID.
DELETE /oauth/gsc/grants?project={uuid}&grant={uuid} требует HTTPS, совпадения
Host/Origin, сессии и однозначных параметров. BFF возвращает только id и
статус revoked или quarantined того же grant. Неопределённый результат
не трактуется как успех и не запускает автоматический повтор.

### T10 — выбор property активного Google grant

База /api/v1/projects/{project_id}/integrations/gsc/grants/{grant_id}.
GET /properties?offset=0 → items (до 25 точных siteUrl), next_offset или null.
PATCH /property с {property_id} повторно читает доступные сайты до первой
записи. Повтор того же выбора идемпотентен, другой → 409, недоступный → 422.
GET списка grant возвращает также property_id. Только ADMIN и active.
Адаптер Sites задаётся сервером отдельно, по умолчанию выключен.
Контракт: https://developers.google.com/webmaster-tools/v1/sites/list
и https://developers.google.com/webmaster-tools/v1/sites

### T10 — Search Analytics по OAuth grant

POST /api/v1/projects/{project_id}/gsc/sync с Idempotency-Key →
202 JobOut и Location. integration_id — UUID активного grant с выбранным
property; start_date/end_date включительно (1–31 день), grains — 1–5
различных срезов. type=gsc.sync, synthetic=false. Пока grant и секреты
доступны только владельцу, нужен ADMIN, а не E из целевого контракта.
Маршруты общего запуска и повтора Jobs не принимают этот тип. При
отключённом транспорте запуск недоступен. Статус и прогресс — через Jobs.
Источник: https://developers.google.com/webmaster-tools/v1/searchanalytics/query

### T10 — готовность локального адаптера GSC

При GSC_ENABLED=1 GET /health/ready API и web, а также worker health ready
добавляют checks.gsc (up/down). Проверяются конфигурация, доступность
локального процесса по PID, совпадение подписанной отметки worker и запись
в приватный каталог. Это не проверка прав Google или доступности сайта.
При несовпадении ready возвращает 503, live не зависит от этой проверки.
POST /api/v1/projects/{project_id}/gsc/sync при неготовности worker возвращает
503 GSC_WORKER_NOT_READY до постановки в очередь. По умолчанию адаптер
отключён, checks.gsc отсутствует. Внешних запросов при проверке нет.

### T10 — ограничение запросов импорта GSC

POST /api/v1/projects/{project_id}/gsc/sync без настроенных лимитов →
503 GSC_QUOTA_NOT_CONFIGURED, задание не создаётся. При выполнении
GSC_IMPORT_LIMITED означает исчерпание локального лимита,
GSC_QUOTA_UNAVAILABLE — невозможность проверить счётчики. Задание
завершается failed до первого завершённого среза или partial после него.
Предыдущие факты незавершённого среза не заменяются. Ответ Google 429 на
Search Analytics остаётся отдельным состоянием partial / GSC_LIMITED.
Клиент не задаёт квоты и не получает счётчики других проектов.

### T10 — ротация ключа grant

POST /api/v1/projects/{project_id}/integrations/gsc/grants/{grant_id}/rotate-key
(ADMIN, без тела). Целевую версию определяет только сервер. 200
{rotated:true} — файл обновлён; {rotated:false} — текущая версия проверена.
409 — ротация отключена, статус не active/quarantined или конфликт файлов.
503 — worker не готов или ключ/запись недоступны. Для повтора используется
тот же UUID. Не выдаёт ключи, токен или имя файла. Аудит gsc.oauth.key_verified
означает успешную проверку, не обязательно новую запись.

### T10 — недоступность AWS KMS

Google OAuth маршруты описывают 503 Problem. GSC_VAULT_UNAVAILABLE не
означает отзыв доступа. Если защита ключа не удалась до обмена кода,
одноразовый state уже использован: начать новый connect после восстановления.
Если зашифрованный grant записан, но его чтение не удалось, сохраняется
pending. После восстановления выполнить POST /recover в контексте проекта;
повторный обмен кода не требуется. При ошибке rotate-key повторить операцию
после восстановления с тем же grant_id. Ключи и ARN через API не передаются.

### T10 — сверка подписанных событий отзыва

POST /api/v1/projects/{project_id}/integrations/gsc/recover использует
опциональный серверный источник Google RISC. Формат запроса не меняется;
источник, путь и JWT клиент не передаёт. При недоступности каталога —
503 GSC_RECEIPT_UNAVAILABLE, при некорректной подписи или повреждённом
событии — 409 GSC_RECEIPT_INVALID. Отсутствие файла в доступном каталоге
или событие для другого токена не снимает карантин. Только проверенное
подтверждение меняет статус на revoked. После отказа повторная сверка
безопасна и не повторяет запрос отзыва.

### T10 — браузерная сессия через OIDC-шлюз

- Web POST /auth/session: только same-origin HTTPS через доверенный шлюз.
  BFF берёт подписанное подтверждение из X-SEO-OIDC-Assertion, не из формы
  или query. Успех — 204 и защищённая cookie, без токена в теле.
- Внутренний POST /api/v1/auth/session: Bearer содержит одноразовое
  подтверждение шлюза. 200 {handle, expires_in} только для BFF. Повтор,
  неверная подпись, отсутствие MFA или истечение срока → 401. Лимит входа → 429.
- В режиме GSC_OIDC_ISSUER BFF передаёт handle как Bearer и для обычных
  запросов, и для обеих стадий OAuth. Другой сеанс того же пользователя
  не может завершить callback. DELETE /api/v1/auth/session → 204, повтор
  безопасен. Redis недоступен → 503 SESSION_UNAVAILABLE.
- При выключенном режиме обмен и отзыв сессии недоступны. Локальный
  /auth/dev-session не является резервным способом входа.

### T11 — сравнение дневных показателей, 17.12.2026

GET /api/v1/projects/{project_id}/gsc/metrics (READ) читает только сохранённые
факты одного подключения. GET /api/v1/projects/{project_id}/gsc/fixture/metrics
(только dev, ADMIN) читает только симулятор. Без запросов к провайдеру.
Нет сохранённых фактов подключения в данном проекте и источнике → 404;
отсутствие наблюдения за конкретный день в известной интеграции → missing.

Обязательные параметры: integration_id, grain, start, end (включительно,
1–93 дня). search_type=web. По умолчанию берётся непосредственно предшествующий
период той же длины. Можно передать обе границы compare_start и compare_end.
Точное совпадение фильтров page, query, country, device применяется к обоим
периодам. Разрешены только измерения выбранного grain, country — три строчные
латинские буквы, device — DESKTOP/MOBILE/TABLET. Неверные параметры → 422.

В ответе source, integration_id, grain, search_type, filters, start/end,
series, totals, coverage, previous и delta (текущий минус предыдущий).
Первый срез агрегирует измерения в одну строку на дату, а не возвращает
отдельные URL и запросы: для них есть маршрут reports ниже. Источники
google_search_console и fixture не объединяются. Дневной status: final,
provisional либо missing. coverage содержит latest_final_date в пределах
периода, missing_dates, partial_dates и limitations. saved_snapshot означает
последний сохранённый срез, не подтверждение свежести синхронизации.
Для разрезов, кроме total, top_rows_only напоминает об ограничении выдачи.

CTR — доля, позиция — сумма взвешенных позиций / сумма показов. При нулевых
показах обе метрики null. Неизвестная позиция при ненулевых показах делает
неизвестной итоговую позицию, но не CTR. Если есть пропуск или предварительная
дата, все итоги этого периода null. Дельта доступна только при наличии обоих
значений. Предварительные значения остаются видны в дневных строках.

### T11 — отчёты по запросам и страницам, 17.12.2026

GET /api/v1/projects/{project_id}/gsc/reports (READ) и отдельный
GET /api/v1/projects/{project_id}/gsc/fixture/reports (dev/ADMIN).
Параметры диапазона, integration_id, search_type, grain и фильтры — как в
metrics. Обязательный group_by=query или page должен входить в измерения
grain. Для query_page и query_page_country_device можно группировать по
любому из двух полей. Для total детализация недоступна. Например:

```text
GET /api/v1/projects/{project_id}/gsc/reports?integration_id={uuid}&grain=query_page&group_by=page&query=example&start=2026-12-01&end=2026-12-07&limit=25
```

items содержит объединение ключей обоих периодов. У строки есть label,
current, previous и delta. observed — показатели за фактически полученные
дни, включая предварительные. observed_days и provisional_days показывают
покрытие. status=missing — нет строки и все значения null; incomplete —
не все дни представлены либо есть предварительные; final — все дни
представлены и финальны. delta считается только для двух final, по каждому
доступному показателю. CTR в долях, позиция взвешенная. Ограничение
top_rows_only остаётся даже для final: отсутствие строки не означает ноль.

Сортировка: наблюдаемые клики текущего периода по убыванию, затем
минимальный dimension_key по возрастанию; строки только прошлого периода
идут после нулевых кликов. limit=50 по умолчанию, 1–200. Передавать
next_cursor как cursor при неизменных проекте, источнике, интеграции,
группировке, фильтрах и датах. Разрешено менять limit. Ошибка привязки
или неподдерживаемый фильтр → 422. После переимпорта начинать с первой
страницы: между запросами неизменяемый снимок не фиксируется.

### T11 — сигналы изменений GSC, 17.12.2026

Ответ metrics и каждая строка reports (включая fixture) содержат anomalies:
rule_version, status, min_impressions, skipped и signals. Изменений параметров
запросов, прав и области данных нет. Анализ выполняется по тем же агрегатам
двух периодов, отдельно для каждой группы, до отображения. Нет обращения
к провайдеру, новой таблицы или фоновой задачи.

Правила приложения gsc-change-v1 — эвристика, не статистическая значимость,
не рекомендация Google и не вывод о причинах. Порядок проверок:

1. incomplete — хотя бы один день отсутствует или предварительный;
   invalid_order — предыдущий период не завершился до начала текущего;
   low_volume — в предыдущем периоде меньше 100 показов. При этих статусах
   signals пуст, все четыре метрики в skipped. Это не отрицательный результат.
2. evaluated — хотя бы одна метрика проверена. Изменение считается как
   текущее значение минус предыдущее. Порог включительно по модулю:
   клики — максимум из 10 и 30% прошлых кликов, показы — максимум из 100
   и 30% прошлых показов (округление вверх до целого). При нуле прошлых
   кликов относительная проверка кликов пропускается. Фактическое падение
   до нуля учитывается в счётчиках, если данные финальные.
3. CTR и позиция проверяются при ≥100 показов в каждом периоде и наличии
   обоих значений. Порог CTR 0,02 (2 п. п.), позиции — 3. Снижение номера
   позиции означает улучшение. Недоступные проверки перечислены в skipped.

Каждый сигнал содержит metric, previous, current, change, threshold и impact
(improved/declined). Единицы совпадают со значениями в metrics, CTR — доля.
Даты, фильтры, источник, ограничения и идентификатор подключения берутся из
родительского ответа. Пустой signals при evaluated означает отсутствие
срабатываний только среди проверенных показателей. Порядок и курсоры
reports не меняются; сигналы возвращаются для строк текущей страницы.

### T11 — выборочная проверка индексации, 17.12.2026

База /api/v1/projects/{project_id}/gsc. Для запуска и выбора страниц
нужен ADMIN (владелец): как и при импорте, плановая роль E не имеет
доступа к OAuth grant. Чтение сохранённых результатов — READ.

- GET /inspection-pages?integration_id={uuid}&after={uuid} — items с
  page_id и url, next_cursor или null. Необязательный after исключающий.
  До 50 кандидатов за запрос, после проверки URL возможна неполная или
  пустая страница с продолжением.
- POST /inspect с Idempotency-Key, телом {integration_id, page_ids,
  critical?}. От 1 до 100 различных UUID; critical — подмножество page_ids,
  обрабатывается первым. Нельзя подставлять URL или property. Ответ 202,
  Location и задание gsc.inspect. 503 GSC_INSPECTION_DISABLED при отсутствии
  транспорта или настроенных квот. Общие Jobs create/retry не запускают
  эту операцию.
- GET /inspections/{job_id} — до 100 сохранённых результатов задания.
  observed — вердикт PASS, FAIL или NEUTRAL; unknown — нет однозначного
  вердикта; deferred — квота исчерпана; already_reserved — повторная бронь;
  error — ошибка с кодом. Необработанные URL не получают вымышленных строк;
  сверять progress и status задания. Поля могут быть null. Ответ 429 Google
  останавливает задание с partial / GSC_RATE_LIMITED без повтора.
  Это чтение состояния индекса, не запрос индексации и не живая проверка URL.

Источники: [Google URL Inspection](https://developers.google.com/webmaster-tools/v1/urlInspection.index/inspect),
[поля результата](https://developers.google.com/webmaster-tools/v1/urlInspection.index/UrlInspectionResult).

### T11 — обзор проекта, 17.12.2026

GET /api/v1/projects/{project_id}/overview (READ). Параметры source
(google_search_console по умолчанию, fixture только при dev-auth),
integration_id, start и end необязательны. Обе даты передаются вместе,
1–93 дня включительно. Ошибка периода → 422, недоступное подключение
или запрещённый источник → 404. Нет обращения к внешним провайдерам.

- sites — до 50 подключений с доступными итогами total для Web, даты первой
  и последней записи. Выбранное подключение идёт первым. По умолчанию
  выбирается самое свежее по дате наблюдения, при совпадении — по UUID.
- gsc — Comparison из metrics для одного подключения. По умолчанию до 28 дней
  до последней записи включительно, не раньше первой записи; предыдущий период
  той же длины. Явные даты не обрезаются. Без сохранённых итогов gsc=null,
  данные query и page не подставляются. Пропуски и предварительные дни
  исключают выдачу итогов периода, нулевые наблюдения остаются нулевыми.
- audit — самый новый по created_at и UUID отчёт со статусом succeeded
  или partial для соответствующего источника обхода. Покрытие обхода
  относится именно к этому аудиту. При отсутствии отчёта audit=null.
  open_count — число групп проблем без задачи со статусом done, не число URL.
  До завершения группировки open_count=null. top_issues — до пяти таких групп
  по приоритету, убыванию score и UUID. Завершённая задача не меняет факт
  обнаружения проблемы и не подтверждает устранение без повторной проверки.
