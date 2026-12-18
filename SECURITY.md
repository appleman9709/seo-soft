# Безопасность, конфиденциальность и ограничения

Версия 1.1 | Security gates обязательны для всех релизов

## 1. Threat model
| Угроза | Контроль | Приемка |
|---|---|---|
| Cross-tenant IDOR / retrieval leak | membership + project scope, composite FK, RLS, signed object refs | negative tests API/worker/vector/export/cache |
| SSRF/DNS rebinding/redirect | safe outbound proxy, public IP only, scheme/port/domain validation each hop | localhost, IPv6, encoded IP, DNS rebound, metadata endpoint blocked |
| Prompt injection | untrusted content boundaries, typed tools, server permission, no secrets/write tools | adversarial HTML and LLM response cannot mutate, leak, expand scope |
| CMS overwrite / supply chain | immutable change set, exact hash approval, revision guard, backup, readback | stale approval, conflict, unknown write, rollback tests |
| Cost blowup / abuse | quotas, atomic reservations, per-provider limit, kill switch | concurrent jobs cannot exceed cap, unknown costs held |
| OAuth theft / credential leakage | PKCE/state, vault/encryption, scopes, redacted logs | CSRF/replay/expiry, no tokens in API/prompt/log |
| XSS / unsafe HTML and JSON-LD | sanitize output, CSP, escape JSON-LD script termination, previews sandbox | payload `<script>`, event handlers, javascript URI blocked |
| CSV injection | escape formula-leading cells | export opens values as text |
| Data loss / corruption | backups, integrity, restore drill, retention | RPO/RTO exercise |

## 2. Identity / RBAC
T01 (07.12.2026): [OIDCVerifier](./packages/backend/src/seo_optimus_backend/identity/auth.py)
принимает только pinned RS256 keys и configured issuer/audience; проверяет signature,
exp/iat/sub, неизвестные kid/alg/crit отклоняются. Token URLs не загружаются.
Offline RSA fixtures не подтверждают production provider/login/MFA/key rotation.
Local config запрещает production; fallback из OIDC в mock отсутствует.
`SEO_DEV_AUTH_ENABLED=false` по умолчанию. Явное true включает два synthetic аккаунта
без паролей; mock bearer подписан отдельным private random key, expires 30 min.
Next BFF использует HttpOnly/SameSite=Strict cookie, без localStorage, no-store;
Server Actions проверяют Origin по configured loopback web origin.
Secure=false — явное исключение только для local HTTP loopback; production config
недоступна. Logout удаляет cookie, bearer истекает через 30 min; production
refresh/revocation protocol не реализован.

[Repository](./packages/backend/src/seo_optimus_backend/identity/repository.py) проверяет
active user/workspace/membership/project и permission set в каждой транзакции.
Worker guard получает сохраненные actor/project IDs; T02 обязан вызывать его перед
действием. Child IDs сверяются с обоими scope IDs; body не меняет trusted scope.
Runtime не получает operator credentials. RLS/functions и local operator exception
описаны в [DATABASE](./DATABASE.md#t01-фактическая-схема-07122026).
Owner changes атомарно пишутся в append-only audit. DNS proof имеет cooldown,
timeout и bounded results; HTTP к untrusted target отсутствует.
CMS approval, SSRF fetcher и полный security gate остаются отдельными задачами.

OIDC with validated issuer/audience/signature/exp/nonce as appropriate; browser session Secure HttpOnly SameSite cookies via BFF or vetted auth flow, CSRF for unsafe cookie-based requests; no JWT in localStorage if avoidable. Require MFA for Owner/Approver in production (provider support). Roles: Owner manages project/integrations/policy/budget, Editor creates jobs/drafts/proposals, Approver reads/reviews/applies, Viewer reads/exports. Owner can act in all roles but cannot bypass policy. For high-risk changes separation of duties (creator != approver), require distinct authorized human reviewer; if single-user workspace block high-risk publish. All roles project membership constrained; service tokens narrow scopes. Revoke access immediately for new calls and recheck before worker actions. Rate limit login/invites/exports/jobs. Audit administrative changes.

T02: отдельный control login без table grants/групп исполняет только три узких
functions. Opaque pointers не попадают в API/logs. Queue args — job UUID; saved
actor/project из SQL, worker_repository проверяется перед каждым batch. Revoked
scope завершается fail-closed через job_deny. Lease token/expiry fence stale worker;
unknown provider outcome блокирует resubmit. Платные/CMS handlers отсутствуют.
Grants — [0003 RLS](./infra/migrations/versions/0003_jobs_rls.sql).

## 3. Secrets and network

T00, шаг 6: [.env.example](./.env.example) содержит только безопасные значения,
без inline secrets. Local credentials читаются из фиксированных игнорируемых файлов;
небезопасные права, symlinks, неверный формат отклоняются. Нет произвольных remote
endpoints, public env-переменных или выбора operator role для runtime API.
Invalid config выводит только `CONFIG_INVALID (values withheld)`.
Paid integrations/CMS writes/live providers запрещены в local bootstrap, бюджет — ноль;
попытка включения отклоняется. Это не реализация T03 ledger или P3 approval.
Формат и offline preflight — в [README](./README.md#конфигурация).

T00 Linux CI: [Redis bootstrap](./infra/compose/redis-entrypoint.sh) копирует
host-owned Compose ACL secret в приватный tmpfs (dir 0700/file 0600, owner redis),
затем официальный entrypoint сбрасывает привилегии Redis. Host credentials остаются
0600 и не меняют owner; секрет не передается в argv и не печатается.
CI при отказе выводит только хвост service logs с маскированием generated hex
credentials/ACL hashes; config/inspect env и raw credential files не публикуются.
Garage получает тот же RPC key через отдельный игнорируемый env-файл 0600,
производный от исходного garage_rpc_secret; существующие ключи не ротируются.
Неверный/небезопасный/несовпадающий файл отклоняется без перезаписи и вывода значений.
Read-only filesystem и cap_drop ALL у Garage сохранены. RPC env, как и S3 env,
доступен Docker operator через inspect: полный inspect/env не выводить и не отправлять.

Production secrets in KMS/vault; envelope encryption for OAuth tokens if database storage required (key not in DB), per-env keys, rotation/revocation. TLS for external/internal where applicable. `.env.example` empty secret placeholders. Separate least-privilege DB app/migrate/backup roles, deny public DB/Redis/storage. Signed object URL short TTL (target 5 min) after authorization; no public buckets. Logs/traces/error reporters redact tokens, auth headers, query secrets, raw user content by default. No secrets in queue or prompts. Integration disconnect revokes token if supported, stops jobs, deletes credentials, marks data retention policy.

Crawler: HTTP/HTTPS only, ports 80/443 by default, no userinfo, reject loopback/private/link-local/reserved/multicast/metadata IPv4/IPv6 and special address encodings; DNS resolution and connection pinning or safe proxy, validate every redirect, block cross-scope redirect fetch except explicit allowed policy, limit redirects/bytes/decompression/time. All Playwright subresources and WebSocket connections enforce same network guard via egress isolation; disable downloads, file URLs, extensions, persistent profiles. Run non-root disposable container with read-only FS, CPU/RAM cap, no credentials, no host networking. Honor robots (RFC 9309), configured crawl rate, site terms; explicit ownership for authenticated/site mutations, no login bypass. Public competitor pages only limited authorized/legal access; no direct bulk search-engine scraping; use providers. Per-host initial concurrency 2, 1 req/s adjustable after consent; adaptive backoff. Restrict uploads MIME/size/zip expansion, malware scanning when available, parse in sandbox.

## 4. AI safety and data governance

T00, шаг 7: миграции запускает только явная local operator-команда с fixed loopback,
без URL/argv secrets, c transaction/advisory lock и sanitized failure. API/worker не
получают operator credentials и не выполняют миграции. Это bootstrap extensions,
production app/migrate/backup principals и tenant RLS остаются T01.
Generated health client использует fixed loopback, no-store, redirect error,
credentials omit и переданный AbortSignal; автоматических retries нет.

Prompt BASE and tool contracts in PROMPTS.md. Treat retrieved input as data, isolate role, strict JSON, evidence ID allowlist; tool authorization independent of model. Reject arbitrary URL requests from model unless from validated scoped registry. No direct shell, SQL, HTTP, CMS publish. Limit context, steps, output tokens, spend. Classify/exclude secrets and PII from RAG and model calls; model vendor data retention and processing regions reviewed per contract, configure compatible data controls; no blanket claim of zero retention. Approved company sources only, track dates/rights, support deletion and tenant isolation. Avoid copying third-party text; only necessary snippets; provider raw retention per terms. Sensitive projects/YMYL require named reviewer and sourced claims. Never fabricate structured data or mass publish low-value pages. No AI visibility guarantees.

## 5. CMS change policy
Default mode `recommend_only`, then `draft_only`, then `manual_apply`, optional `auto_apply` after P3 acceptance. Every change has immutable patch_hash/base_hash, target owned verified domain, adapter capability, risk class, validation result, approval/policy snapshot. Approval expires (default 24h) and invalidates on edit, changed CMS revision, revoked role or policy. All changes require manual approval until auto policy feature explicitly enabled by Owner; auto policy permits only allowlisted low-risk reversible operations (e.g. metadata correction on selected pages, after validation), has max 5 URLs/day initially, cost cap, expiry, preview/staging test and kill switch; policy authorizes exact constraints, not arbitrary instructions. New public articles, YMYL, mass edits, canonical/robots/noindex/hreflang/redirects, price/availability/reviews and deletion always human approval; high-risk separate approver. No automated whole-site template changes or destructive operations in MVP.

Apply transaction: check exact version/role/policy/domain/capabilities; load fresh CMS revision and hash; snapshot backup before mutation; persist execution intent; apply bounded patch; save receipt; read back and compare; verify HTTP/render/indexability relevant to change. On mismatch or unknown outcome stop and require reconciliation. No blind retry. Rollback creates new change set with current base hash, validates against concurrent edits, explicit approval. If adapter cannot restore exact affected fields, block write. Audit who/what/when/before/after/status; notify owner. Never store CMS secrets in diff. Global emergency stop disables all external writes and paid schedules; running side effects reconciled.

## 6. Quotas and cost controls
Atomic monthly UTC project and workspace caps; quote rate card version, estimate high bound, expiry; reserve before start under row lock, check budget at each batch, release only known unused balance. Unknown charge remains reserved until reconciliation. Per-job resource/cost limits, URL/depth/token limits, bounded request and batch timeouts, heartbeat and stuck-job recovery; overall audit deadline optional (null by default), explicit when configured; hard deadlines for other jobs as applicable; max in-flight paid requests, provider rate limiter and retry jitter. 80% budget warning, 100% block by default. Cost per unit includes search tool fees/repeats/region/device, not just tokens. No paid jobs in CI or default local setup. User-facing ledger and export with no provider secrets.

### T03 enforcement (07.12.2026)

Реализация закрыта на synthetic fixture; платные/live/CMS интеграции выключены.
Сервер связывает quote, stored actor/project, job, reservation и idempotency в одной
транзакции. Workspace lock сериализует общий cap, settings и kill; он сохраняется
во время bounded submit, чтобы kill линейно предшествовал или следовал отправке.
Перед каждой отправкой повторяются permission/rate/expiry/month/cap checks,
проверяются inflight и interval policy.

Durable intent коммитится до submit. Timeout/malformed receipt/crash/unknown после
этого commit разрешает только receipt lookup, даже при отсутствии provider record.
Retry submit возможен только после typed rejected с подтверждёнными zero charge/
processed: transient 429/503 max 3 с exponential jitter/Retry-After; 401 с одной
refresh-попыткой; 403 permanent. Unknown cost удерживается после cancel/kill/
revocation/month rollover. Bounded reconcile исчерпан — hold остаётся; owner может
выполнить read-only сверку. Provider exception text не логируется.

Scoped secret-store protocol принимает server-bound SecretRef после reauthorization;
local adapter читает только private 0700 directories/0600 files с dir_fd/O_NOFOLLOW,
size bounds и SecretStr. Credentials не входят в wire/queue/quote/ledger.
Production vault/OAuth lifecycle — перед live; fixture не требует секрета.
Workspace helpers не раскрывают editor суммы/IDs других проектов, owner получает
агрегированный workspace usage. Notices 80/100% persistent/scoped, внешних сообщений нет.

## 7. Retention / response / deployment
Retention defaults DATABASE.md; configurable for legal requirements, user deletion and backups expiry, documented legal holds. Data export owner/authorized viewer scoped and signed. Incident process: disable affected credentials/writes, preserve redacted logs, assess tenant exposure, notify owner per obligations, rotate, fix and verify. Daily encrypted backups; restore test quarterly and before major migrations. Dev/staging/prod separate credentials and data; CI dependency/SAST/secret scans, lockfiles, SBOM optional, image scan; protected branches and review. No production deployment with unaddressed critical/high findings. Access review quarterly. CSP/frame restrictions, CORS explicit origins, security headers, input limits and rate limiting. Security test suite required each release. Documentation: OWASP ASVS and SSRF guidance https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html ; Google Search policies https://developers.google.com/search/docs/essentials/spam-policies .

T04: [browser jobs BFF](./apps/web/src/app/api/projects/) использует только
allowlisted generated client paths и configured loopback, проверяет URL query
и Origin для cancel; Bearer остаётся в server-only request middleware из T01.
Browser получает только typed job/project DTO без credentials. Responses no-store,
upstream errors sanitised. Read/cancel reauthorize через scoped repository/RLS;
UI permission snapshot не даёт прав. Auth/forbidden/not-found очищают показанные
job data; смена project abort-ит старые запросы. SSE/poll разделяют monotonic
cursor, payload другого job/schema отклоняется. Тема хранится отдельной HttpOnly
Strict cookie; localStorage не используется. Production TLS/session hardening,
общие security headers и rate limits остаются staging/T05 gates.

## T05 — реализованный local baseline (09.12.2026)

[Safe fetch](./packages/backend/src/seo_optimus_backend/safe_fetch.py): только GET
HTTP(S), стандартные соответствующие порты, exact canonical hostname allowlist.
Userinfo/fragment/control/backslash/IP encodings/special hostnames запрещены.
A+AAAA bounded DNS проверяет все адреса; non-global, mapped/transition/NAT64,
site-local IPv6 блокируются. TCP соединяется с числовым проверенным IP, peer
сверяется; default TLS context проверяет сертификат/SNI исходного hostname.
Каждый redirect заново проверяет scope/DNS, HTTPS downgrade запрещён; максимум
5 redirect. Max body default 2 MiB (policy <=10 MiB), compressed encoding
отклоняется, auto decompression отсутствует. Socket timeout и watchdog закрывают
медленный HTTP response; DNS имеет отдельные bounded limits. Нет proxy/cookies/
auth/авторетраев. Это транспорт для T06, не обход robots. Playwright/network
WebSocket adapter отсутствует: JS остаётся выключен до T07 egress isolation.

[Scoped storage](./packages/backend/src/seo_optimus_backend/storage.py) использует
только private local Garage bucket и server-generated workspace/project prefix.
Каждая операция снова проверяет Repository/RLS; чужой ref не изменяет scope.
EDIT нужен для prepare/put; READ для readback/sign. Ref с schema/kind/UUID/
SHA256/size/expiry сохраняет caller до IO; max10 MiB, retention default30/max90d.
If-None-Match предотвращает overwrite; known412 только readback, неизвестный PUT
исход не пересылается автоматически. Checksum и stored metadata проверяются
перед read/sign; forged expiry, expired ref, viewer write и revoked membership
отклоняются. Signed GET TTL <=300 s, attachment/octet-stream. Это небиллинговый
внутренний local artifact store, не платный provider/CMS write; live S3 не подключён.
Ref durability/retention deletion jobs — профильные T06/T18/T35 flows; без них
не добавлять user upload endpoint. Уже выданная ссылка действует до expiry.

[Telemetry](./packages/backend/src/seo_optimus_backend/telemetry.py): ручной OTel
SDK 1.45.2, explicit resource, UUID-only correlation; raw body/query/header/URL/
exception не принимаются. Audit action allowlist + append-only SQL audit из T01;
лог audit.intent не утверждает commit. API/worker traces и operation count/duration,
HTTP status classes; metric labels не содержат tenant/actor IDs. JSON logs/spans
и periodic metrics идут в private local supervisor logs, remote exporter и public
metrics API отсутствуют. Span ring bounded256. Tokens ContextVar не переносятся
через FastAPI sync dependency yield; API middleware владеет request context.
Uvicorn access log выключен; generic/SQL/validation errors санитизированы.
Nonce CSP, request limits и Origin checks проверяются security/e2e suites.

`make secret-scan` проверяет tracked/untracked nonignored source: private keys,
AWS/GitHub/JWT/provider/Google key patterns и actual local credential values,
выводит только path/code. Это working-tree scan, не полный history/entropy audit.
`make audit-dependencies` отдельно обращается к OSV и npm audit только с public
locked package metadata (Python + workspace Node lock, включая codegen); любой advisory или
недоступная/неполная проверка блокирует gate. В CI оба gates обязательны.
Уязвимые transitive dev cross-spawn/minimatch обновлены; security ignore не добавлены.

[Dev restore drill](./scripts/backup_drill.py) принимает только UUID disposable DB
names; pg_dump/pg_restore внутри pinned local PostgreSQL, отдельный test target,
AES-GCM archive0600 и временный RAM key. Проверяются tamper rejection, SQL/project/
job/idempotency/RLS restore и восстановление собственного synthetic S3 object.
Runtime не получает operator/backup keys; production DB/foreign objects не трогаются.
Это не production RPO24h/RTO4h/HA proof: daily encrypted off-host schedule,
KMS/key custody, alert delivery и полноразмерный restore — до production/T35.
Full CMS/approval/AI/JS security acceptance остаётся задачам реализуемых функций;
в текущем baseline publish/arbitrary fetch routes и CMS job types отсутствуют.

## T06 — crawler boundary

Registry source определяется сервером; public admission закрыт до crawl consent/
нагрузки T13, synthetic не открывает DNS/socket. Transport T05 single-hop:
follow_redirects=false, каждый page redirect проверяет robots/scope/host slot заново.
Robots redirects до5 сохраняют original authority и exact host/SSRF/HTTPS policy;
out-of-scope fail closed. 5xx/network/неполный robots блокируют target requests;
401/403 не используются для обхода доступа. Cache<=24h, без login/cookie обхода.

HTMLParser ничего не исполняет; JSON-LD/injection остаются данными. UTF8/XML DTD/
entities/body/depth/node/link guards, недоступная extraction/лимит → partial.
Raw refs project-scoped, signed attachment после reauthorization/checksum, не inline
HTML/LLM input. Worker rechecks scope, stale lease не коммитит результат, uncertain
S3 intent только readback. Global host slot/RLS exception описан в DATABASE.
Production retention, isolated JS и последующие AI/CMS gates остаются отдельными.

Нормальный CI не ослабляется. OpenAPI/client генерируются локально; временный
резервный contract-export workflow удалён до публикации и не запускался.

## T07 — offline JS boundary

Fresh Docker container: user1000 non-root, Chromium sandbox required, network=none,
read-only FS, cap-drop ALL, no-new-privileges, no mounts/host ports/network/socket/
credentials, CPU1/RAM512MiB/PID256/tmpfs128MiB/shm128MiB. Official Playwright seccomp
profile plus chroot inside user namespace (needed with cap-drop ALL); no SYS_ADMIN.
Image ID/source fingerprint and explicit build capability probe fail closed.
Build/Docker access is a local operator/worker exception; browser never receives
docker.sock. Local worker remains solo/concurrency1; production pool/provisioning T35.

Only closed server-bound synthetic GET document/assets, exact origin/URL identity;
no route.continue, public browser HTTP or DNS. Unknown subresources/redirect targets/
frames/popups/downloads/WS blocked, service workers disabled. Kernel network isolation
also denies unintercepted transports. Capture/input/output/request/body/time limits,
Node watchdog and owned-container cleanup bound hostile scripts. Page console/browser
exceptions/environment are not logged. DOM is attachment-only, never UI HTML/LLM input.
Public relay/header fidelity requires separate consented robots/rate/pinned acceptance
before T13; current results explicitly offline/synthetic.

API/worker scope/RLS and membership precede execution/storage; stale leases cannot
commit observations. S3 intent survives crash/retry without duplicate PUT. PSI fixture
is non-network/non-paid, API accepts no provider URL/key; missing/timeout/error is not
a false pass. Live/paid registration requires T03 quote/reservation/receipt/privacy.
Renderer npm lock is audited with Python/workspace locks; image OS scanning and
production lifecycle remain T35.

## T08 — rule and comparison boundary

API/worker load only same-project terminal sources; body IDs cannot change trusted
scope. Composite FKs + FORCE RLS cover runs/findings/issues; runtime outputs are
append-only. Each batch rechecks saved actor and lease, commits results/cursor
atomically, and performs no network/LLM/provider/CMS action. Canonical/hreflang/link
URLs are untrusted comparison data, never fetch instructions. Missing bot/discovery
provenance remains unknown. Evidence is bounded inert JSON with exact scoped IDs.

Comparison authorizes both runs and prefilters each before FULL JOIN; unmatched
rows cannot expose unrelated reports. Missing/unknown/cohort mismatch never resolves
a finding. P0 requires complete discovered-HTML evidence, never authorizes CMS writes.
Audit API returns no raw HTML; T09 must escape excerpts. Attachment access stays T05/T07.

## T09 — task slice

Task API reauthorizes project role for each call. Composite FKs and forced RLS bind
tasks to same-project issues and comments to tasks; app cannot edit comments or task
identity/creator/priority. The narrow, fixed-search-path definer checks only whether
a supplied user is active and belongs to the caller's editable project. App-side
validation and restrictive update policy both check assignee. Versioned edits require
If-Match; comment idempotency forbids accidental duplicate replay. Server actions
check Origin and call the generated authorized backend client; text is rendered as
text. No notification, external request, CMS operation or publish permission is added.

## T09 — coordinated fixture flow

Flow admission, children, retest baseline, report, task and CSV access use the
server-derived project scope and membership; worker batches recheck permissions.
Cancellation propagates to children. A resume cannot blindly replay an uncertain
enrichment artifact; it requires reconciliation. The fixture scope estimate does
not enable a paid provider, accept arbitrary crawl URLs or authorize CMS writes.
Issue URL filtering compares previously stored observations and makes no network
request. CSV cells remain formula-escaped and all evidence is rendered as text.

### T10 — fixture boundary

The simulator requires dev auth mode and project admin permission. State and
code are bound to the initiating owner/project, expire and are single-use.
The web action generates the PKCE verifier server-side; no authorization
parameters go in page URLs. Audit events record connection, selection and
disconnect without secrets. This local flow does not contact Google or
authorize live access; live exchange, vault and revocation remain separate.

### T10 — GSC fixture sync (0010)

Only the dev fixture router accepts GSC sync (project ADMIN, selected
connection). Generic Jobs submit/retry reject this type. The worker rechecks
project permissions and connection under lock; forced RLS isolates fixture
facts. The fixture reader has no external transport or Google tokens.

### T10 — локальный адаптер Google OAuth (15.12.2026)

Внутренний модуль, без публичных маршрутов и транспорта по умолчанию.
Только ADMIN; одноразовый state (10 минут) связан с actor, workspace,
project, клиентом и redirect URI. PKCE S256, только webmasters.readonly.
AES-256-GCM с отдельным случайным nonce и привязкой к контексту; каталог
0700, файлы 0600, ключ передаётся извне, не хранится рядом с данными.
Access token не записывается. До отправки отзыва refresh token исключается
из активного хранилища; при ошибке зашифрованный файл .disabled остаётся
для сверки, автоматического повтора нет. Это не подтверждение отзыва Google.

До live: production vault/KMS, ротация и очистка просроченных записей,
сверка неизвестных исходов, аудит, привязка callback к сессии, защита
логов и ограниченный HTTPS-транспорт без redirects и повторов.
Протокол: https://developers.google.com/identity/protocols/oauth2/web-server

### T10 — граница HTTP для Google OAuth

Серверные маршруты отключены без явной инъекции GoogleOAuth. Одноразовый
state дополнительно связан с хешем Bearer и случайного nonce из защищённой
cookie. Повторная проверка ADMIN при callback. Аудит gsc.oauth.authorized
хранит ссылку UUID, не секрет. Транспорт допускает только фиксированные
HTTPS POST token/revoke на oauth2.googleapis.com без redirect, повторов
и прокси окружения. Тайм-аут сокета 10 секунд, JSON токена до 64 КиБ.
До live нужны HTTPS BFF без логирования query, vault и сверка при сбое
между записью секрета и фиксацией транзакции БД.

### T10 — браузерный возврат OAuth

Основная cookie остаётся Strict и HttpOnly, в режиме GSC_WEB_ORIGIN
выставляется Secure. При переходе из Google только вспомогательная cookie
имеет Lax. Страница с CSP nonce убирает query из истории до same-origin
POST; не вставляет параметры в HTML. Внутренний запрос не следует
редиректам. Callback исключён из входных логов Next dev. TLS-прокси
должен сохранять Host, перезаписывать X-Forwarded-Proto и исключать query
и тела OAuth из журналов и трассировок. Не выставлять dev-auth в Интернет.

### T10 — envelope encryption и сверка отзыва (15.12.2026)

Новые refresh grants используют отдельный случайный ключ AES-256-GCM на
каждую запись. KeyWrapper защищает этот ключ с привязкой к контексту
клиента, redirect URI, workspace, проекта и UUID grant. Локальный адаптер
читает прежний формат. При явной инъекции другого KeyWrapper переход на
локальный ключ запрещён; до переключения требуется отдельная миграция.
Серверный адаптер KMS должен проверять контекст, версию ключа и окружение.

Перед запросом отзыва grant атомарно переводится в .disabled с синхронизацией
каталога. Подтверждение сохраняется как аутентифицированная запись .revoked
до удаления карантина. reconcile повторно проверяет ADMIN и принимает только
локальное подтверждение или положительный ответ доверенного серверного
источника для пары project/grant. Отсутствие доказательства не считается
успехом. Сверка не отправляет запрос Google и не восстанавливает grant.
Аудит хранит UUID, не токен. Файловое подтверждение и SQL-аудит не атомарны.

Внешний KMS и источник подтверждений не подключены. До live нужны ротация,
восстановление после сбоя между выдачей grant и записью в хранилище,
сверка с SQL-аудитом и политика удаления подтверждений.

### T10 — восстановление grant после отката SQL

После одноразовой проверки state и до обмена кода отдельная транзакция
повторно проверяет ADMIN и фиксирует UUID намерения. Восстановление проверяет
проект, владельца и RLS, блокирует строку и проверяет привязку секрета
к контексту. Автоматической реактивации карантина и повторной отправки
кода нет. Если секрет не успел сохраниться, результат обмена неизвестен:
pending не доказывает выдачу токена. Нужна отдельная сверка с провайдером.

### T10 — связь отзыва с SQL-реестром

Перед отзывом проверяются ADMIN, RLS и проект, строка блокируется FOR UPDATE.
Неизменяемый UUID grant — ключ идемпотентности. До отправки токен переводится
в карантин. При откате SQL локальная квитанция или карантин исключают повтор.
Тайм-аут и отрицательный ответ не подтверждают отзыв. Переход в revoked
при сверке требует локальной аутентифицированной квитанции или подтверждения
серверного источника по паре проект/grant. В журнале — UUID и событие.

### T10 — выбор GSC property
Фиксированный HTTPS GET www.googleapis.com/webmasters/v3/sites без перехода
по редиректам и без повторов, JSON до 1 МиБ. Веб-клиент не получает токены.
siteUrl используется только как идентификатор. Доступные роли: siteOwner,
siteFullUser, siteRestrictedUser. Домен должен покрывать host проекта по
границе DNS-метки, URL-prefix — соответствовать схеме, хосту, порту и
началу пути primary_url. Перед импортом нужно повторно проверять доступ.

### T10 — импорт через активный grant

API и worker требуют явно переданный OAuth-адаптер с Sites и Search Analytics.
Перед каждым днём и срезом worker проверяет ADMIN, блокирует grant, заново
получает список доступных сайтов и сверяет выбранный property с primary_url.
Идентификатор сайта не принимается из задания. HTTPS POST только на
www.googleapis.com, siteUrl кодируется как один сегмент пути, без редиректов
и автоповторов. Ответ ограничен 2 МиБ на страницу. Секреты, URL и поисковые
запросы не передаются в прогресс задания. Нет отката на fixture.

### T10 — общая локальная конфигурация Google

Опциональная конфигурация процессов, не параметры репозиторного .env.
GSC_ENABLED=1 для локальных API и Celery; GSC_WEB_ORIGIN — один канонический
HTTPS origin для API, worker и web. Без флага Google-транспорт отключён.
В .data/runtime/ серверы читают приватные файлы gsc_client_id,
gsc_client_secret и gsc_key (32 случайных байта в виде 64 строчных hex-цифр).
Права файлов 0600, отдельный каталог gsc/ с правами 0700. Значения не
передаются в очередь, web, журналы и ответы диагностики. Смена конфигурации
требует согласованного перезапуска; замена ключа без миграции недопустима.

Worker публикует в gsc/worker.proof HMAC с привязкой к PID, клиенту,
секрету, ключу и redirect URI. Это локальная проверка совместимости,
не удалённая аттестация или гарантия обработки очереди. Worker CLI отдельно
проверяет ответ Celery. Для production требуется KMS, production auth и TLS;
не использовать локальный dev-login с реальными учётными данными.

### T10 — локальные квоты импорта Search Analytics

GSC_IMPORT_LIMITS — JSON в окружении процессов API и worker, не в
репозиторном .env. Все поля обязательны, целые положительные; неизвестные
поля запрещены. Пример только для синтетического теста, не квоты Google:

```json
{"second":5,"minute":50,"ten_minutes":200,"day":500,"project_minute":30,"actor_minute":30,"site_minute":20}
```

Первые четыре поля — суммарные запросы клиента OAuth за скользящие
1, 60, 600 и 86400 секунд. Последние три — отдельные минутные ограничения
проекта SEO Optimus, локального инициатора и выбранного property. Смена
grant не сбрасывает лимит сайта. Конфигурация входит в подпись worker.
Без неё блокируется импорт, но не OAuth и не управление подключениями.

Перед refresh, Sites и каждой страницей Search Analytics в рамках импорта
один Lua-скрипт проверяет все окна на часах Redis (локальная БД 3, AOF,
noeviction). Хранятся хешированные ключи, время и случайные ID попыток с TTL.
Ни токенов, ни URL, ни содержимого запросов. Отказ в допуске не тратит
остальные лимиты. Допуск не возвращается при ошибке или откате SQL.
Недоступность Redis блокирует вызов. Автоматических повторов нет.

Это дополнительные ограничения приложения, не измерение непрозрачной
нагрузки Google. Локальный actor не равен Google user, OAuth client не
обязательно равен Cloud project. При нескольких клиентах или инсталляциях
нужны общие бюджеты провайдера. См. [официальные ограничения](https://developers.google.com/webmaster-tools/limits).

### T10 — ротация локальных ключей refresh grant

Версии задаются только на сервере: GSC_GRANT_KEY_VERSIONS — JSON-массив
из 1–16 различных целых чисел по убыванию (1…4294967295, опционально 0
последним). Ненулевой версии N соответствует отдельный приватный файл
.data/runtime/gsc_grant_key_N (0600, 32 случайных байта как 64 символа
нижнего hex). Нельзя повторять материал ключа между версиями. Старший
номер используется для записи; номер защищён аутентификацией AES-GCM.
Неизвестная версия и ошибка проверки не приводят к перебору других ключей.
Без переменной сохраняется старый формат; endpoint ротации выключен.

1. При первой миграции с прежнего формата развернуть [1,0] на API и worker.
   0 разрешает чтение прежних grant с gsc_key. Сам gsc_key не заменять:
   он остаётся нужен для state, подтверждений отзыва и подписи worker.
2. Для последующей ротации добавить новый ключ и развернуть, например,
   [2,1]. Проверить ready: подпись worker учитывает версии и материал.
3. Для каждого проекта пройти все страницы GET /grants и вызвать rotate-key
   для active и quarantined. Сначала сверить pending и незавершённые отзывы.
   При ошибке сохранить старые ключи, проверить конфигурацию и повторить.
   Ротация не вызывает Google и не снимает карантин.
4. Перед исключением старой версии убедиться, что повторная проверка всех
   сохранённых grant возвращает rotated=false. Учесть старые резервные копии:
   хранить необходимые ключи отдельно по политике восстановления. Не откатывать
   конфигурацию к набору без новой версии после начала перезаписи.

Запись под блокировкой строки grant: новая пара ключа данных и nonce,
проверка расшифровки, fsync временного файла, атомарная замена в том же
каталоге и fsync каталога. При сбое после замены повтор проверяет новую
версию и фиксирует аудит. Файл и SQL не составляют одну транзакцию.
Это локальная реализация, не внешний KMS и не ротация OAuth client secret.

### T10 — внешний AWS KMS для ключей grant (15.12.2026)

В API и worker при GSC_ENABLED=1 опционально задаётся GSC_GRANT_KMS_ARNS:
непустой JSON-массив до 16 уникальных полных ARN симметричных ключей
в одном аккаунте и регионе AWS (partition aws). Первый — для новых записей,
остальные — для чтения. Алиасы и одновременный GSC_GRANT_KEY_VERSIONS
отклоняются. Порядок ARN входит в проверку совместимости API и worker.
Без переменной сохраняется прежний локальный режим. В режиме KMS локальные
grant не читаются: прямое переключение существующего локального хранилища
без отдельной миграции не поддерживается. gsc_key остаётся нужен для state,
квитанций и проверки worker; KMS не заменяет все секреты приложения.

Временная сессия AWS монтируется только в API и worker как приватный
файл .data/runtime/gsc_aws_session (0600, до 4096 байт), JSON с полями
AccessKeyId, SecretAccessKey и SessionToken. Материал перечитывается на
каждой операции. Права — kms:Encrypt на текущем ключе и kms:Decrypt на
разрешённых ключах. Использовать отдельные ключи окружений, ограничивать
политику по EncryptionContext и не включать отладочный вывод тел HTTP/SDK.
Конфигурация endpoint и учётные данные из запросов клиента не принимаются.
Регион проверяется по SDK, endpoint фиксирован, TLS включён, без прокси
окружения и автоматических повторов. Готовность не вызывает AWS и не
подтверждает IAM-доступ. Реальные операции могут тарифицироваться AWS.

В KMS передаётся только случайный 32-байтовый ключ данных, не refresh token.
Контекст содержит назначение, окружение и хеш привязки к grant и ключу,
без открытых идентификаторов проекта. В конверте хранится отпечаток ARN.
При чтении проверяются разрешённый ARN, алгоритм, контекст и размер ответа.
Неизвестный ключ не перебирается и не заменяется локальным.
См. [Encrypt](https://docs.aws.amazon.com/kms/latest/APIReference/API_Encrypt.html)
и [Decrypt](https://docs.aws.amazon.com/kms/latest/APIReference/API_Decrypt.html).

Для смены ARN сначала добавить новый первым на обеих сторонах, сохранить
старый для чтения, проверить ready и выполнить rotate-key для каждого
активного и карантинного grant. Проверить повтором rotated=false, учесть
резервные копии до удаления старого ARN. Отказ KMS при ротации оставляет
файл неизменным. Это смена ключа приложения, не управление ключами AWS.

### T10 — подписанные подтверждения отзыва Google RISC (15.12.2026)

Опциональный [источник](./packages/backend/src/seo_optimus_backend/gsc/receipts.py)
читает уже доставленные Security Event Token. Это не публичный webhook.
Протокол: [Google Cross-Account Protection](https://developers.google.com/identity/protocols/risc).
Внешний получатель и регистрация потока в Google не настроены.

- Без GSC_RISC_ISSUER источник выключен. Для включения API и worker получают
  одинаковый точный issuer из проверенного Google RISC discovery и публичный
  JWKS из его jwks_uri. Снимок ключей хранится отдельно от событий:
  .data/runtime/gsc_risc_jwks (приватный файл, до 4096 байт). При ротации
  обновить доверенный снимок и перезапустить оба процесса. В проверку
  совместимости входят issuer и хеш JWKS, но не доступность потока.
- Закрытый каталог .data/runtime/gsc_receipts (0700) содержит по одному
  файлу <project_uuid>.<grant_uuid>.jwt (0600, до 16 КиБ, тот же владелец,
  без ссылок). Доставлять атомарной заменой. Доступ к ключам доверия
  отделить от прав на запись событий. Приложение не принимает путь,
  сертификаты или подтверждение из запроса пользователя.
- После ADMIN, RLS и блокировки grant проверяются RS256, известный kid,
  issuer, audience OAuth-клиента, iat и jti. Ключи и адреса из заголовка JWT
  не используются. Нужен token-revoked для refresh_token с полным
  hash_base64_sha512_sha512. Двойной SHA-512 вычисляется по расшифрованному
  токену из карантина только после проверки события. Сравнение по префиксу,
  событие уровня аккаунта и несовпадение хеша не подтверждают отзыв.
- При недоступности каталога или KMS карантин сохраняется. После устранения
  причины повторить recover, а не DELETE. При подтверждении сначала
  сохраняется локальная квитанция, затем удаляется заблокированный секрет.
  Повторная сверка не вызывает Google. JWT и отпечаток токена не выводятся
  в логи, ответ или SQL. Удаление исходных файлов — задача поставщика потока.

### T10 — сессии GSC через доверенный OIDC-шлюз (16.12.2026)

В отличие от локального dev-входа T01, для запуска API с GSC_ENABLED=1
нужен GSC_OIDC_ISSUER. API и web получают его и GSC_WEB_ORIGIN в окружении
процессов; SEO_DEV_AUTH_ENABLED=false. API читает публичный JWKS шлюза из
.data/runtime/oidc_jwks (0600, до 4096 байт), 1–16 уникальных kid, RSA
от 2048 бит. При смене ключей обновить снимок и перезапустить API.
Смешение с dev-входом, отсутствующие или некорректные ключи блокируют запуск.
В этом режиме локальные идентификаторы пользователей и права не переносятся.

Внешний шлюз выполняет вход в IdP, проверку nonce/state, MFA и своей SSO-сессии.
Закрыть прямой доступ к API и Next в обход шлюза. На границе удалять
пользовательский X-SEO-OIDC-Assertion, перезаписывать X-Forwarded-Proto,
сохранять проверенный Host. Только для POST /auth/session после аутентификации
добавлять свежий RS256 JWT с iss=GSC_OIDC_ISSUER, aud=seo-optimus-session,
стабильным sub, уникальным jti, iat, exp и массивом amr, содержащим mfa.
Допустимый возраст при обмене — до 60 с, срок действия JWT — до суток.
Это отдельное подтверждение шлюза, не ID-токен Google Search Console.
Не журналировать заголовки подтверждения, Authorization, Cookie и Set-Cookie.

BFF проверяет HTTPS, Host и Origin. Браузер получает только случайный
256-битный идентификатор __Host-seo-session (Secure, HttpOnly, SameSite=Strict,
Path=/), не JWT. Redis DB 4 сохраняет SHA-256 идентификатора и зашифрованное
AES-GCM подтверждение. Ключ берётся из случайного идентификатора, не из Redis.
Однократное потребление jti и запись сессии выполняются одним Lua-скриптом.
Время жизни — до 30 минут и не дольше exp, без автоматического продления.
Для каждого запроса проверяются подпись, MFA и срок, затем обычные проверки
активного пользователя, membership и RLS. При отказе Redis нет запасного входа.
Выход удаляет серверную сессию и обе cookie; при неподтверждённом удалении
браузер очищает cookie и показывает предупреждение. Выход из приложения
не завершает внешний SSO и не отзывает OAuth grant. До live нужны интеграция
конкретного IdP, проверка границы доверия и обработки отзыва SSO на стенде.

### T10 — резервирование квот URL Inspection для OAuth grant (16.12.2026)

Настраивается отдельно от импорта Search Analytics: GSC_INSPECTION_LIMITS
в окружении API и worker. Без параметра резервирование для grant выключено.
Пример синтетической конфигурации, не значения квот Google:

```json
{"cloud_project":"synthetic-project","project_minute":10,"project_day":100,"site_minute":2,"site_day":20}
```

Значения выбирает оператор по [лимитам Search Console](https://developers.google.com/webmaster-tools/limits)
и доступному бюджету. cloud_project обозначает общий проект Google Cloud,
а не UUID проекта SEO. Все процессы данного контура используют одинаковое
значение и общее хранилище. Конфигурация входит в подпись worker.

Внутренний сервис проверяет ADMIN, активный grant под блокировкой, соответствие
property основному адресу и принадлежность страниц проекту. До 100 ID на
заявку; приоритет у критичных страниц. Скользящие окна 60 секунд и 24 часа
проверяются одной операцией Redis отдельно для сайта и проекта Google Cloud.
Повтор страницы того же проекта и property за сутки не списывает квоту снова,
даже при смене grant. В Redis — хеши и время; аудит SQL фиксирует UUID страницы.
При ошибке Redis запрос не разрешается. При откате SQL бронь остаётся до
истечения окна, чтобы не израсходовать квоту дважды. Независимые установки,
не разделяющие Redis, не координируют свои лимиты.

Бронь не является проверкой индексации. Перед вызовом Google в T11 необходима
повторная проверка доступа к property. Отправлять можно только reserved,
не deferred и не already_reserved. Реального вызова URL Inspection в T10 нет.

### T11 — граница чтения сохранённых данных

Право READ по контракту метрик относится к сохранённым показателям проекта,
а не к OAuth. Миграция 0014 расширяет только чтение строк gsc_grant_daily
для участников с доступом к этому проекту. Владельческие политики управления
grant и записи фактов не расширяются. История после отзыва grant сохраняется;
при отзыве доступа пользователя к проекту чтение закрывается. Источник
выбирается отдельным маршрутом без автоматического перехода к fixture.

### T11 — доступ к отчётам по запросам и страницам

Проверки проекта, роли и источника общие с metrics. Контрольная сумма
курсора связывает параметры выдачи, но не заменяет авторизацию и RLS.
Запросы и URL выводятся как текст, не HTML и не сетевые адреса для обхода.
Фильтры GET остаются в адресе браузера; не включать в них секреты или ПДн.
Входные запросы обзора исключены из журнала Next dev. На внешнем прокси
параметры отчётов также должны исключаться из логов и трассировок.

### T11 — выполнение URL Inspection

Используются только проектные страницы с подтверждением из среза page
того же grant или публичного crawl snapshot. Синтетический обход сам по себе
не разрешает отправку. При запуске и перед каждой страницей проверяются
владелец, проект, активный grant и соответствие URL выбранному property.
Worker повторно получает доступные сайты, сверяет property, затем проверяет
бронь Redis. Только reserved разрешает отправку. Без GSC_INSPECTION_LIMITS
транспорт выключен. При потере доступа или недоступности проверки квоты
задание останавливается. Бронь сохраняется при сбое и не считается вердиктом.

Запрос идёт только по HTTPS на searchconsole.googleapis.com, путь
/v1/urlInspection/index:inspect, без перехода по редиректам и автоповторов.
Лимит ответа 1 МиБ, тайм-аут сокета 10 с. Приложение не посещает проверяемый
URL и canonical. В очереди — UUID задания, в прогрессе — счётчики без URL
и секретов. Содержимое ответа ограничено разрешёнными полями.

### T11 — обзор проекта

Обзор проверяет READ и использует обычные проектные политики RLS. В режиме
fixture доступны только синтетические обходы и факты fixture; доступ к
синтетическим метрикам остаётся у владельца. Основной режим читает только
grant-метрики и аудиты публичных обходов. Нет автоматического перехода между
источниками. Параметры подключения проверяются внутри текущего проекта.
В сводку не попадают токены, OAuth grant, сырые запросы и тексты комментариев.
