# Модель данных SEO Optimus AI

Версия 1.1 | PostgreSQL + pgvector | Проект логической схемы и миграций, не готовая SQL-миграция

T00, шаг 5 (01.12.2026): [init_local_probe.py](./scripts/init_local_probe.py) создает
локальную login role `seo_optimus_probe`: NOSUPERUSER, NOBYPASSRLS, NOCREATEDB,
NOCREATEROLE, NOINHERIT, NOREPLICATION; GRANT CONNECT на `seo_optimus`. Только SELECT 1
в readiness; CREATE TABLE в public запрещен (integration negative case).
Стандартные PUBLIC privileges, включая TEMP, не меняются: это не утверждение
«только CONNECT» и не замена tenant policies. Пароль локальный в ignored файле 0600,
повторный setup не ротирует его. Operator password читает только setup, не API/worker.
Это local operator bootstrap без прикладной схемы. Шаг 7 (02.12.2026) добавляет
[Alembic](./infra/migrations/alembic.ini) и [0001_bootstrap](./infra/migrations/versions/0001_bootstrap.py):
pgcrypto/vector в public и служебную `alembic_version`. Product tables отсутствуют;
identity, app/migrate/backup roles и RLS — T01, jobs — T02.
Миграцию запускает только [local operator CLI](./scripts/migrate_local.py); API/worker
продолжают использовать probe role, operator password им не передается. Это локальное
исключение bootstrap для установки extensions; production migration principal не реализован.
Транзакция/advisory lock сериализуют команды; unknown revision/DDL failure дают rollback.
Downgrade ниже первой ревизии запрещен: нельзя удалять extensions, существовавшие до нее.
Fresh migration, повторный upgrade, preservation и rollback/recovery проверяются на
UUID-БД из template0 с cleanup; previous revision отсутствует (N/A). Команды —
в [README](./README.md#миграции-и-контракты).

## T01: фактическая схема (07.12.2026)

[0002_identity](./infra/migrations/versions/0002_identity.py) применяет immutable
[DDL snapshot](./infra/migrations/versions/0002_identity_schema.sql) и
[RLS](./infra/migrations/versions/0002_identity_rls.sql).
ORM [models](./packages/backend/src/seo_optimus_backend/identity/models.py),
`alembic check` сравнивает identity metadata. Таблицы: users, workspaces,
memberships, projects, project_members, markets, project_domains, audit_events.
UUID генерирует серверный код; timestamps UTC; numeric(18,6) budgets;
workspace/project version для If-Match. Дополнительные поля логической схемы ниже
(settings JSONB, email/profile, полный event_meta) пока не созданы.
Identity уникальна по issuer+oidc_sub, email не объединяет аккаунты.
Домены имеют random verification_token и nullable verified_at/verification_attempted_at.
Клиент не задает verification state или tenant IDs в mutation body.

Восемь таблиц используют ENABLE + FORCE RLS. Composite FK связывают project children
и project_members с workspace/project/membership. Runtime `seo_optimus_runtime`
наследует `seo_optimus_app`; таблицы принадлежат NOLOGIN `seo_optimus_migrate`.
Эти роли и scoped read-only `seo_optimus_backup` без superuser/BYPASSRLS/CREATEDB/
CREATEROLE/REPLICATION. Backup group не обходит RLS и не заменяет restore drill.
Probe role остается health-only, business repository использует runtime login.

Каждая API/worker transaction задает actor/workspace/project через SET LOCAL semantics
set_config; membership/permission recheck дополняет RLS. Missing project scope закрыт;
commit/rollback очищают GUCs, включая повторное использование pooled connection.
Project lists требуют workspace, children — workspace/project; users self-only,
workspace listing авторизуется membership по actor. Workspace bootstrap — свой owner.
Read-only SECURITY DEFINER helpers имеют fixed search_path, без dynamic SQL,
EXECUTE отозван у PUBLIC. Они устраняют recursive membership RLS.
В local bootstrap helpers создает PostgreSQL operator; runtime ими не владеет,
не может SET ROLE migrate или выполнять DDL. Production principal provisioning —
до staging вместе с vault; local operator CLI не production migration runner.
Audit append-only: runtime UPDATE/DELETE запрещены. Миграции явные, не при startup.
Fresh install, upgrade 0001→0002, rollback/recovery проверяются в UUID-БД.
Destructive downgrade 0002 запрещен; backout требует reviewed forward migration.

## T02: фактические jobs (07.12.2026)

[0003_jobs](./infra/migrations/versions/0003_jobs.py) добавляет jobs/job_steps/job_events/
outbox/schedules, immutable DDL/RLS snapshots; [ORM](./packages/backend/src/seo_optimus_backend/jobs/models.py)
в Alembic metadata. Composite scope FK, ENABLE/FORCE RLS, owner migrate; runtime
SELECT/INSERT/UPDATE только authorized project, mutations editor/owner. Events
append-only; backup scoped read-only. Provider reservation/ledger остаются T03.
Job: typed input JSONB, saved actor/request, canonical hash/key, composite retry_of,
processed/event_seq/recoveries/available_at и lifecycle times. Step: lease token/expiry,
attempts/input_hash/status/error. Unknown outcome — отдельный guard для запрета retry.
Progress вычисляется из checkpoint/input. Outbox содержит только job FK/times/attempts;
event type фиксирован engine. Schedule хранит typed job, interval/timezone/version.
Это явное уточнение логической схемы ниже; provider_ref и произвольные payload не нужны.

LOGIN seo_optimus_control без групп/superuser/BYPASSRLS/DDL/прямых table grants.
Только job_pointers (max 200 opaque pointers), job_pointer(UUID), job_deny(kind,UUID).
PUBLIC/app execution отозван. job_deny проверяет saved actor и может лишь fail revoked
work, очистить lease, append finished event, закрыть outbox/disable revoked schedule.
Авторизованные jobs функция не меняет. Functions fixed search_path, local operator
ownership; production principal provisioning остается отдельным gate. Control secret
private ignored runtime/control_password читает worker, не API. Downgrade требует review.

## T03: фактические расходы (07.12.2026)

[0004_usage](./infra/migrations/versions/0004_usage.py) добавляет workspace/project
`operations_stopped=false` и шесть project-scoped таблиц с FORCE RLS:

| Таблица | Назначение / уникальность |
|---|---|
| usage_quotes | request/hash/rate snapshot/expiry/UTC month; consumed_by job с composite FK |
| usage_reservations | одна на job и quote; reserved/unknown/settled/released, reserved и nullable actual Numeric(18,6) |
| usage_ledger | одна на job, unique(project,provider,receipt_key); mode/rate/model/units/observed cost |
| provider_calls | durable prepared/unknown/rejected/settled; attempts, refresh-once, reconcile attempts; reference=job UUID |
| provider_fixture_receipts | synthetic external state, отдельный commit для receipt-gap тестов; unique(project,client_reference) |
| usage_notices | append-only 80/100%, dedupe(project,month,mode,scope,threshold) |

Job/quote/project FK составные. Quote/reservation/ledger/notices ограничены synthetic
mode. Ledger отражает текущий accounting outcome; job transitions — append-only
events, budget edits — owner audit. DELETE app role не выдан. Старые миграции immutable.

Workspace transaction advisory lock берётся до job/outbox/resource locks при
reserve/settle/cancel/revoke/budget. Exposure = known actual текущего UTC месяца
+ все reserved/unknown holds любых месяцев. Settled cost относится к исходному
месяцу reservation; отсутствие receipt/cost не становится нулём. Снижение cap ниже
exposure запрещено. Kill влияет на submits; receipt lookup разрешён.

SECURITY DEFINER `usage_workspace_check` агрегирует общий cap только для admission/
threshold: editor обязан иметь доступ к scoped project, суммы/IDs других проектов
не выдаются. `usage_workspace_totals` — только owner с matching workspace scope.
Это узкие исключения RLS для общего cap и owner-агрегата; межпроектное чтение ledger
не разрешается. Control `job_deny` под тем же lock освобождает только unsent/rejected
holds; uncertain intent сохраняется. Fresh и upgrade с 0003 проверяются отдельно.

## 1. Соглашения
UUID PK (`gen_random_uuid()`), `timestamptz` UTC, даты GSC — `date` в календаре провайдера. Money: `numeric(18,6)` USD, original currency/amount separately; counts `bigint`, position `numeric(10,4)`, URL/text UTF-8. JSONB для evidence, provider extensions и версионированных схем, не для основных связей. Все таблицы проекта включают `workspace_id`, `project_id`, `created_at`; изменяемые также `updated_at`. В таблицах ниже эти поля опущены. Обязательны NOT NULL кроме полей с `?`; `UQ` unique; `FK` foreign key. Для scoped FK использовать `(workspace_id,project_id,id)` с составным UQ, исключая cross-tenant references. Секреты — только `secret_ref`, не токены. Soft-delete на projects, физическое удаление по retention job. Immutable observations/versions не изменяются кроме статусов и retention.

## 2. Identity и проект
| Таблица | Поля (кроме общих) | Ключи / ограничения |
|---|---|---|
| users | id, oidc_sub, email?, display_name?, status | UQ oidc_sub; issuer+sub при нескольких issuer |
| workspaces | id, name, owner_id, status, monthly_budget_usd, timezone | FK owner, budget >=0 |
| memberships | workspace_id, user_id, role, status | PK workspace_id,user_id; role owner/editor/approver/viewer |
| projects | id, workspace_id, name, primary_url, timezone, default_locale, status, monthly_budget_usd, settings jsonb, deleted_at? | UQ workspace_id,id |
| project_members | workspace_id,project_id,user_id | FK membership и project, composite PK; owner implicit |
| project_domains | id, hostname, verified_at?, scope, verification_method? | UQ project,hostname; scope owned/competitor; write только owned verified |
| markets | id, engine, country, location_code, language, device, enabled | UQ project,engine,country,location_code,language,device |
| integrations | id, provider, account_label, property_id?, secret_ref?, scopes jsonb, capabilities jsonb, status, checked_at? | UQ project,provider,account_label; one explicit property per GSC integration |
| brand_entities | id, name, domains jsonb, aliases jsonb, is_own, active | UQ project,name |
| knowledge_docs | id, title, source_uri?, sha256, version, object_key, approval_status, verified_at?, valid_until?, approved_by? | UQ project,id,version; immutable versions may use logical_doc_id + version |
| knowledge_chunks | id, doc_id, ordinal, text, embedding?, embedding_model?, metadata jsonb | UQ doc_id,ordinal; FK approved source; vectors versioned |

## 3. Jobs и стоимость
| Таблица | Поля | Ключи / ограничения |
|---|---|---|
| jobs | id, type, status, payload jsonb, result_ref?, requested_by?, idempotency_key, request_hash, progress jsonb, deadline_at?, started_at?, finished_at?, heartbeat_at?, cancel_requested, error_code? | UQ project,idempotency_key; index status,heartbeat_at |
| job_steps | id, job_id, step_key, status, attempts, lease_until?, provider_ref?, input_hash, result_ref?, error_code? | UQ job_id,step_key |
| job_events | id, job_id, seq bigint, event_type, payload jsonb | UQ job_id,seq; append-only |
| schedules | id, type, config jsonb, timezone, next_run_at, enabled | index enabled,next_run_at |
| outbox | id, workspace_id, project_id, aggregate_id, event_type, payload, published_at?, attempts | index unpublished; never include credentials |
| usage_reservations | id, job_id, month_utc, reserved_usd, actual_usd, status | UQ job_id; nonnegative |
| usage_ledger | id, job_id, step_id?, provider, receipt_key, units jsonb, cost_usd?, currency?, rate_version, state | UQ project,provider,receipt_key; cost null if unknown |
| agent_runs | id, job_id, agent_name, model_id, prompt_version, input_hash, output_ref?, status, token_usage jsonb, evidence_ids jsonb | index job_id |

## 4. Crawl / audit / граф
| Таблица | Поля | Ключи / ограничения |
|---|---|---|
| pages | id, normalized_url, url_hash, original_url, language?, discovered_at, last_seen_at, business_weight | UQ project,url_hash; collision check URL equality |
| crawl_runs | id, job_id, mode, config jsonb, resumed_from_id?, discovered_count, fetched_count, coverage?, status, completed_at? | UQ job_id; same-project FK for resumed_from_id |
| crawl_frontier | id, crawl_run_id, normalized_url, state, depth, attempts, lease_until?, last_error?, observation_ref? | UQ crawl_run_id,normalized_url; index run,state,lease_until; preserve checkpoint lineage across continuations |
| page_snapshots | id, crawl_run_id, page_id, fetched_at, status_code?, fetch_state, final_url?, content_type?, canonical?, robots jsonb, indexability, title?, description?, headings jsonb, hreflang jsonb, content_hash?, text_ref?, html_ref?, schema jsonb, render_mode, word_count?, timings jsonb | UQ crawl_run_id,page_id,render_mode |
| link_edges | id, crawl_run_id, source_page_id, target_page_id?, target_url, anchor?, rel jsonb, placement, occurrences | UQ crawl_run_id,source_page_id,target_url,anchor,placement (null-safe); only internal targets FK pages |
| audit_issues | id, crawl_run_id, rule_id, rule_version, fingerprint, severity, priority, score?, confidence, evidence jsonb, affected_count, recommendation, status | UQ crawl_run_id,fingerprint; index severity,score |
| issue_pages | issue_id, page_id, snapshot_id?, observation jsonb | PK issue_id,page_id; scoped FK |
| seo_tasks | id, issue_id?, type, title, description, priority, status, assignee_id?, due_at?, evidence_refs jsonb | index project,status,priority |
| task_comments | id, task_id, author_id, body | append-only |
| link_suggestions | id, donor_page_id, target_page_id, crawl_run_id, anchor, context_excerpt, base_hash, score?, evidence jsonb, status | UQ run,donor,target,anchor |
| schema_proposals | id, page_id, snapshot_id, version, jsonld jsonb, validation jsonb, evidence jsonb, status | UQ page_id,version |

## 5. GSC и семантика
| Таблица | Поля | Ключи / ограничения |
|---|---|---|
| gsc_sync_runs | id, integration_id, job_id, grain, start_date,end_date, search_type, watermark?, completeness, rows, provider_meta jsonb | index integration,grain,date |
| gsc_daily | id, integration_id, date, search_type, grain, dimensions jsonb, dimension_key, clicks, impressions, position_weighted_sum?, is_final, sync_run_id | UQ integration,date,search_type,grain,dimension_key; index project,date,grain; CTR derived |
| gsc_inspections | id, integration_id, page_id, inspected_at, verdict?, coverage_state?, google_canonical?, user_canonical?, result jsonb | index page_id,inspected_at desc |
| keywords | id, normalized_text, raw_text, language, intent_primary?, intent_secondary?, confidence?, intent_override?, target_page_id?, status | UQ project,language,normalized_text |
| keyword_observations | id, keyword_id, market_id, provider, observed_date, search_volume?, cpc?, cpc_currency?, seo_kd?, ads_competition?, provenance jsonb | UQ keyword,market,provider,observed_date |
| keyword_clusters | id, market_id, label, intent, version, target_page_id?, method, provisional, parent_cluster_id? | index project,market |
| cluster_members | id, cluster_id, keyword_id, similarity?, common_serp_urls?, manual_override | UQ cluster_id,keyword_id |
| opportunities | id, keyword_id, market_id, type, window_start,window_end, score?, confidence, features jsonb, score_version, evidence jsonb, status | UQ keyword,market,type,window_start,window_end,score_version |

GSC grains: `total`, `page`, `query`, `query_page`, `query_page_country_device` (optional); dimensions canonical JSON key hash, exact dimensions verified on collision. Country/device filters encoded in dimension_key if requested. Store each grain separately and never sum across grains. `position_weighted_sum = avg_position × impressions` if available. Zero impressions yields CTR/position null. Partition large facts by date after benchmark; partitioned unique keys include date. User-facing lag/completeness derived from sync runs, not assumed from row count.

## 6. Content / SERP / Radar
| Таблица | Поля | Ключи / ограничения |
|---|---|---|
| content_briefs | id, logical_id, version, cluster_id?, page_id?, target_url, locale, body jsonb, evidence jsonb, status, created_by | UQ logical_id,version |
| content_drafts | id, logical_id, version, brief_id, title, slug, body_ref, body_hash, meta jsonb, qa jsonb, risk_class, status | UQ logical_id,version |
| serp_checks | id, keyword_id, market_id, schedule_id?, check_window, depth, status, provider, provider_ref?, checked_at?, raw_ref?, error_code? | UQ keyword_id,market_id,check_window,depth,provider; index market_id,checked_at |
| serp_results | id, check_id, item_key, item_type, organic_rank?, absolute_rank?, url?, domain?, title?, snippet?, features jsonb | UQ check_id,item_key; index check_id,domain |
| rank_observations | id, check_id, brand_id, rank?, matched_url?, status | UQ check_id,brand_id; status found/not_in_depth/unknown |
| ai_prompts | id, logical_id, version, prompt_text, language, locale, active, category | UQ logical_id,version |
| ai_checks | id, prompt_id, provider, model_id, mode, locale, repeat_no, check_window, status, response_ref?, response_hash?, response_meta jsonb, checked_at?, error_code? | UQ prompt_id,provider,model_id,mode,locale,repeat_no,check_window |
| ai_mentions | id, check_id, brand_id, evidence jsonb, mention_order?, recommendation?, sentiment?, confidence | UQ check_id,brand_id |
| ai_citations | id, check_id, url, domain, evidence jsonb, citation_type | UQ check_id,url; only observed not inferred links |
| geo_assessments | id, snapshot_id, rule_version, score?, findings jsonb, evidence jsonb | UQ snapshot_id,rule_version |

## 7. Внедрение и безопасность
| Таблица | Поля | Ключи / ограничения |
|---|---|---|
| change_sets | id, logical_id, version, target_page_id?, integration_id?, operation, patch jsonb, base_hash?, patch_hash, risk_class, validation jsonb, status, created_by, rollback_of? | UQ logical_id,version; immutable patch |
| approvals | id, change_set_id, approver_id, patch_hash, decision, expires_at, decided_at, reason? | UQ change_set_id,approver_id; authorization recheck at execution |
| cms_executions | id, change_set_id, job_id, status, external_id?, external_revision?, backup_ref?, receipt_key, verification jsonb, error_code? | UQ change_set_id (one logical execution), receipt_key; separate attempt logs |
| audit_events | id, workspace_id, project_id?, actor_id?, actor_type, action, resource_type, resource_id?, request_id, event_meta jsonb, occurred_at | append-only, index workspace_id,occurred_at |

State change_sets: draft → validated → pending_approval → approved → applying → applied / conflict / failed / unknown / rejected / expired. Edit = new version + invalidate old approval. Rollback is new change set. No direct arbitrary page updates from AI.

## 8. SQL pattern (illustrative T01+ schema, not the T00 bootstrap revision)
```sql
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE workspaces (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), name text NOT NULL,
 monthly_budget_usd numeric(18,6) NOT NULL CHECK(monthly_budget_usd>=0),
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE projects (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), workspace_id uuid NOT NULL REFERENCES workspaces(id),
 name text NOT NULL, primary_url text NOT NULL,
 UNIQUE(workspace_id,id)
);
CREATE TABLE pages (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), workspace_id uuid NOT NULL,
 project_id uuid NOT NULL, normalized_url text NOT NULL, url_hash text NOT NULL,
 FOREIGN KEY(workspace_id,project_id) REFERENCES projects(workspace_id,id),
 UNIQUE(workspace_id,project_id,id), UNIQUE(project_id,url_hash)
);
ALTER TABLE pages ENABLE ROW LEVEL SECURITY;
ALTER TABLE pages FORCE ROW LEVEL SECURITY;
CREATE POLICY pages_scope ON pages
 USING (workspace_id = nullif(current_setting('app.workspace_id',true),'')::uuid
 AND project_id = nullif(current_setting('app.project_id',true),'')::uuid)
 WITH CHECK (workspace_id = nullif(current_setting('app.workspace_id',true),'')::uuid
 AND project_id = nullif(current_setting('app.project_id',true),'')::uuid);
```
Set local scope from verified server auth inside every transaction; app role is not owner and has no BYPASSRLS. RLS is defense in depth, not substitute for membership authorization. Worker service roles scoped per job; admin migrations separate. Tests include missing scope, cross-project FK, cross-workspace requests, pool reuse, exports.

## 9. Storage and lifecycle
Raw HTML/LLM/provider JSON/backup/export objects in private bucket scoped by project, signed short-lived access after authorization, checksum. Default raw 30d, raw AI responses and SERP 90d, normalized facts 24mo, audit events 12mo, CMS backups 90d (configurable); knowledge retained until deletion. Maintain deletion job for relational data, vectors, objects, caches, backups expiry; legal holds explicit. Aggregate rollups by day/market and provider; index pgvector HNSW only after embedding dimension fixed, filtered retrieval and recall tests. Migrations expand/contract; CI fresh install + migrate prior version + integrity tests + restore test. No production destructive migrations without approval.

T05 DB schema не меняется. Audit action registry ограничен кодом, SQL audit остаётся
append-only/RLS из T01. ObjectRef typed/immutable-by-write (kind/UUID/checksum/size/
expiry) передаётся внутренним caller и должен сохраняться в durable artifact/job
record до S3 IO в соответствующем T06+ workflow; T05 не добавляет upload API или
универсальную таблицу произвольных объектов. Доступ к ключу всегда reauthorize и
server workspace/project namespace, stored S3 metadata сверяется с ref.
Dev pg_dump/pg_restore упражняется только на synthetic UUID DBs с сохранением
owners/grants/RLS, jobs/idempotency и private object readback. Production backup
principal/key custody и полный lifecycle/retention gate остаются перед production.

## T06 — durable HTML crawl

[0005_crawl](./infra/migrations/versions/0005_crawl.py) — forward migration после0004.
Шесть tenant tables с FORCE RLS/composite scope FK/migrate owner/app READ-EDIT:
crawl_runs, crawl_frontier, crawl_artifacts, pages, page_snapshots, link_edges.
Run id=job id, same-project resumed_from; pages UQ(project,url_hash) + URL collision
check; frontier UQ(run,kind,url_hash), typed kind/state/depth/attempts/available_at.
Snapshots UQ(run,page), edges fingerprint(run,source,target,anchor,placement,rel)
+occurrences; app UPDATE snapshots/edges запрещён. JobStatus — общий domain enum.

Artifact UQ(frontier,attempt), ObjectRef JSON, prepared→sending→ready, HTTP metadata
и temporary bytea<=2MiB. Ref/body durable до PUT; sending после crash — readback
того же identity/checksum. Ready очищает SQL body. Неизвестный результат остаётся
partial с ref, без автоматического PUT. Raw identities сохраняются и при retries/
robots refresh. Continuation наследует same-project immutable observations/refs.
TTL ref30d; production deletion/pending-body retention — lifecycle gate T35.

crawl_host_slots — FORCE RLS, без tenant/content data и app/control/backup SELECT.
Local operator-owned definer crawl_host_slot принимает authorized frontier +
active job lease, выводит hostname из saved URL, атомарно даёт slot/wait timestamp.
Это узкое исключение для общего host rate/concurrency, не tenant retrieval.
Lease15s покрывает bounded DNS+single-hop HTTP; stale token не освобождает новый slot.
Production definer provisioning остаётся отдельным gate.

## T07 — enrichment observations

[0006_enrichment](./infra/migrations/versions/0006_enrichment.py), after0005, adds
crawl_enrichments (job/crawl FK, immutable source completeness/selection counts) and
crawl_enrichment_items (exact raw snapshot FK, method/state/template/reason,
observed_at, nullable result/error, raw ref/body/outcome). FORCE RLS, composite
workspace/project FK, migrate owner, scoped READ/EDIT, backup scoped READ.
UQ(job), UQ(enrichment,snapshot,method). Run has no app UPDATE; item UPDATE policy
admits only queued/prepared/sending rows, terminal observations immutable. No app DELETE.

Raw DOM/PSI<=2MiB: durable ObjectRef/body before prepared→sending commit/PUT;
checksum readback clears SQL body and commits succeeded/partial. Unknown keeps
ref/body; crash recovery/explicit linked retry only readback, same identity, no repeat
PUT. Successful items reuse refs. Original raw page_snapshots/graph are unchanged:
the enrichment item is the versioned rendered/PSI observation surface. Retention raw30d;
production deletion/pending-body lifecycle remains T35.

## T08 — immutable audit reports

[0007_audit](./infra/migrations/versions/0007_audit.py) follows0006. Adds audit_runs
(job/crawl/optional enrichment/continuation FKs, registry snapshot/version, source
completeness, subjects/expected checks), audit_findings (all four results, stable
URL/rule/version fingerprint, confidence/evidence/recommendation/timestamps, scoped
frontier/snapshot/enrichment item FKs), audit_issues (one group per rule/version,
representative finding, affected count, severity, priority, score/components).
All three FORCE RLS, composite workspace/project FKs, migrate owner, scoped app
SELECT/INSERT and backup SELECT; runtime UPDATE/DELETE not granted.

One frontier subject per fenced SQL batch. Findings + job cursor/count/event/outbox
commit together; final aggregate/issue grouping + terminal state are atomic. Crash
rollback resumes from durable cursor, duplicate delivery cannot append outputs.
Target observations preload in a bounded scoped query. Linked retry/resume creates
a new report, safely recomputes local rules, and preserves original source lineage.

Adds nullable crawl_frontier.discovery (seed/link/sitemap/redirect) for orphan
provenance. Previous rows remain null/unknown, without invented backfill. New HTML
facts include robots_google separately from historical combined directives; old
snapshots without agent provenance are unknown. Raw/enrichment facts are not rewritten.
Fresh/0006→0007/data preservation/metadata drift are gates; normalized retention24mo,
production deletion remains T35.

## T09 — tasks

[0008_tasks](./infra/migrations/versions/0008_tasks.py) adds `seo_tasks` and
`task_comments`, both project-scoped FORCE RLS with composite FKs to the issue/task.
One task per project/issue; status/assignee update has optimistic version. Runtime
UPDATE is limited to status/assignee/version/updated_at; comments append-only, keyed
by project/idempotency_key. A narrow `task_assignee_allowed` definer function returns
only whether a specified active user is eligible in the caller's authorized project;
the RLS update policy also invokes it. No cross-project lists or task deletion grant.
The original immutable audit report stays unchanged. Fresh/previous upgrade and
metadata drift are migration gates; production role provisioning remains T35.

### T09 flow provenance

The durable parent job stores its stage, limits, child job IDs and optional retest
baseline in `result_ref`; child creation and parent checkpoint update share one
fenced transaction. Access to referenced jobs and audit/issue records is checked
against the server-scoped project and RLS. Task output's `audit_id` is derived from
its scoped issue join; it does not add a second independent audit foreign key.

### T10 — local authorization

Migration 0009 adds gsc_fixture_connections, one row per project, composite project
FK, owner/actor-only forced RLS. Pending state and code are SHA-256 digests with
a five-minute expiry. Callback clears them and the challenge under a row lock.
Disconnect removes the fixture row. No real OAuth tokens or imported facts.

### T10 — GSC fixture sync (0010)

Migration 0010 adds `gsc_fixture_daily` with forced RLS and scoped job and
connection references. Unique key: integration, day, search type, grain,
SHA-256 of canonical dimensions. The worker locks the connection and replaces
one complete or provisional slice atomically with job progress. Missing or
partial reads do not erase facts. Disconnect cascades to synthetic facts only.
Checkpoint: jobs.processed; run-specific watermark and lag: jobs.result_ref.

Fixture Inspection reservations use existing project-scoped audit_events
(action gsc.fixture.inspection_reserved, resource_id = page ID, occurred_at =
database clock after connection lock). Count all project reservations over
rolling 60 s and 24 h, including before reconnect. These are not verdicts
or live Google quota records. No schema change.

### T10 — 0011_gsc_grants

gsc_grants: непрозрачный UUID ссылки на секрет, workspace_id, project_id,
actor_id, status, created_at, updated_at. Составной FK проекта и принудительный
RLS владельца. INSERT только pending от текущего actor. Приложение может
обновлять только status и updated_at. Токенов, code и verifier в таблице нет.
До обмена кода отдельная транзакция фиксирует pending. Проверка зашифрованного
grant, переход в active и аудит выполняются при завершении callback.
Есть несколько grant на проект; active не означает выбор property.

### T10 — 0012_gsc_property
gsc_grants.property_id varchar(2048) nullable: точный siteUrl или NULL
до выбора. Существующий forced RLS сохранён. Выбор под блокировкой grant,
аудит gsc.oauth.property_selected по UUID без списка доступных сайтов.

### T10 — 0013_gsc_daily

gsc_grant_daily отделена от gsc_fixture_daily. Составные FK к gsc_grants
и jobs в том же workspace/project, forced RLS владельца. Уникальность:
grant, день, тип поиска, grain, хеш измерений. Снимок одного дня и среза
заменяется вместе с checkpoint только после полного чтения страниц.
Предварительные данные отмечены is_final=false; missing и ошибки не стирают
историю. Отзыв grant не удаляет факты. Полное чтение ответа не гарантирует
полноты поисковых запросов (ограничение top rows).

### T10 — счётчики URL Inspection при приёмке

Для grant счётчики Redis DB 3 не пересекаются с Search Analytics и SQL
фикстурами. Два sorted set на запрос: хеш идентификатора Cloud-проекта и
хеш property. Член — хеш проекта SEO, property и UUID страницы; score —
время Redis. Окна 60 с и 24 ч, TTL 86401 с после последней брони.
Новые брони отражаются в audit_events как gsc.inspection_reserved.
Квота резервируется до вызова и не возвращается автоматически при откате SQL.
Новых таблиц и результатов проверки URL этот этап не создаёт.

### T11 — 0014_gsc_metrics

Дополнительная политика SELECT на gsc_grant_daily для seo_optimus_app:
совпадение workspace_scope и project_scope и успешный can_project.
Принудительный RLS сохраняется. Политики записи, gsc_grants и тестового
источника не меняются. Агрегация обоих диапазонов выполняется в одном
SQL-запросе с фильтрами проекта, подключения, типа поиска, среза и измерений.
Новые таблицы, копии токенов, вычисленные CTR и позиции не сохраняются.

### T11 — группировка Search Analytics

Отчёты используют те же RLS и таблицы, что и дневные показатели. Один SQL
GROUP BY по выбранному измерению JSONB объединяет оба периода; FILTER
разделяет суммы, число уникальных дат и дни с предварительными строками.
Применяются общие фильтры до группировки. HAVING и LIMIT + 1 ограничивают
выдачу по курсору. Признак отсутствия позиции при ненулевых показах не
позволяет подменить её нулём. Новые таблицы и миграции не нужны.

### T11 — 0015_gsc_inspections

Добавлена таблица gsc_inspections: составные FK на проектные grant,
страницу и задание. Уникальность (job_id, page_id), индекс по проекту,
странице и времени проверки. Принудительный RLS: чтение в доступном
проекте, добавление владельцем; UPDATE/DELETE приложению не выданы.
Сохраняются статус, время ответа, вердикт, покрытие и canonical, в result
— снимок URL, время последнего обхода и код ошибки, не сырой ответ Google.
Запись и прогресс одной страницы фиксируются в одной транзакции.

При импорте grant-среза page нормализованные URL регистрируются в pages
без дублирования. Это не создаёт crawl snapshot. Для исторических импортов
без страницы требуется повторный импорт page или публичный обход.
