# Проверки

T03: [unit gateway](./unit/test_usage.py) проверяет closed capabilities, receipt
validation, synthetic flag и private scoped secret store. [Accounting integration](./integration/test_usage_accounting.py)
использует disposable PostgreSQL и явно synthetic fixture: project/workspace cap
races, quote/idempotency/expiry/rate/month, RLS/roles/revocation, cancel/kill, inflight/
interval bounds, retry/refresh, неизвестную стоимость, commit gaps и no blind submit.
[Migration suite](./integration/test_local_migrations.py) отдельно проверяет upgrade
0003→0004 с сохранённым job. [Runtime suite](./integration/test_local_runtime.py)
включает настоящий Celery/Redis round-trip fixture с потерянным ответом и receipt
reconciliation. Никаких paid/live API. Полные команды/evidence — [Plan 4.15](../Plan.md#415-t03--provider-gateway-и-контроль-расходов).

T01: [unit identity](./unit/test_identity.py) проверяет synthetic RSA JWT validation,
key/algorithm/claim confusion, auth disabled/missing, permission sets, input validation
и exact DNS proof. [Tenant isolation integration](./integration/test_tenant_isolation.py)
использует настоящую runtime DB role на собственных UUID-БД из template0:
upgrade 0001→0002 и schema drift, RLS FORCE/ownership, API IDOR/membership/revocation,
worker permission recheck, missing scope/pool reuse, UQ/FK, If-Match, domain proof,
pagination и soft-delete. DNS resolver инъецирован fixture; live DNS в тестах отсутствует.
Запуск: `RUN_LOCAL_MIGRATION_TESTS=1 uv run --locked --all-packages pytest tests/integration/test_tenant_isolation.py`.
Нужны `make infra-up` и locked setup; disposable databases удаляются в finally.
Bootstrap migration тест сохраняет проверки конкретной ревизии 0001; head теперь 0002.

[Identity e2e](./e2e/identity.spec.ts): native browser mock login, HttpOnly cookie,
workspace/project create/switch, reload, EN, foreign-project rejection на 1440/768/375;
никаких external subresources. Тестовые пространства отключаются в afterEach;
`make test-e2e` сначала выполняет explicit migration и после запуска требует
LOCAL_APPS_STOPPED. Финальные counts, ошибки/повторные проверки — в
[Plan](../Plan.md#413-t01--auth-и-tenant-boundaries).
Эти проверки не подтверждают production OIDC/MFA, полный SSRF/CMS/axe/SLO gate.

## История bootstrap T00

Каталоги зарезервированы по [архитектуре](../ARCHITECTURE.md):

- [unit/](./unit/), [integration/](./integration/), [contract/](./contract/).
- [e2e/](./e2e/), [security/](./security/), [load/](./load/), [evals/](./evals/).
- [fixtures/](./fixtures/) — только явно помеченные синтетические или разрешенные данные.

В [unit/test_validation.py](./unit/test_validation.py) реализованы 7 синтетических
проверок базовой Pydantic-модели: корректный JSON, запрещенные coercions, неизвестное
и отсутствующее обязательное поле. Запуск: `uv run --locked --all-packages pytest`.
Pytest использует strict config/markers; предупреждения считаются ошибками.

На шаге 4 добавлен [local infra smoke](./integration/test_local_infra.py):
7 integration checks, включая отдельный opt-in recreate/persistence test.
Команды, предусловия и границы — в [infra README](../infra/README.md#проверки).
Тесты используют реальные локальные сервисы и явно синтетические fixtures с UUID;
без `RUN_LOCAL_INFRA_TESTS=1` файл пропускается. Пересоздание контейнеров требует
`RUN_LOCAL_INFRA_RECREATE=1`. Credentials не выводятся; volumes не удаляются.

Полные business integration/contract/e2e/security/load/evals появятся в следующих шагах и задачах.
Текущие unit tests не подтверждают tenant isolation, jobs, CMS approval или бизнес-приемку.
Команды lint/typecheck и установки описаны в [README](../README.md).
Default CI не должен обращаться к платным провайдерам.

Шаг 8: единый интерфейс [Makefile](../Makefile). `make test` — unit/Node;
`make test-integration` — все реальные локальные infra/migration/runtime cases с
failure/recovery flags; `make test-e2e` — Playwright Chromium с real web/API/worker.
Перед e2e выполнить `make browser-install`; targets integration/e2e готовят Compose/build.
`make dev` необходимо остановить, чтобы не делить bootstrap worker с fixture.

Шаг 5: 8 [Python health unit cases](./unit/test_health.py) (всего 15 unit),
7 [Node cases](../apps/web/src/lib/health.test.ts) и 7 [runtime smoke cases](./integration/test_local_runtime.py).
Unit fixtures синтетические: liveness, 503, timeout/recovery, redaction, missing
credentials/PID, malformed API payload и unknown. Node: `pnpm --filter @seo-optimus/web test`.

Runtime smoke требует locked setup, healthy Compose, подготовленную probe role и
`NEXT_TELEMETRY_DISABLED=1 pnpm build`. Порты API/web и bootstrap worker должны быть свободны.
Тест запускает реальные процессы, завершает свои process groups в teardown и проверяет
отсутствие secrets в логах. Логи — в игнорируемом `.cache/runtime-smoke-*`.

```bash
DOCKER_CONTEXT=colima-seo-optimus RUN_LOCAL_RUNTIME_TESTS=1 uv run --locked --all-packages pytest tests/integration/test_local_runtime.py -v
```

Три failure cases требуют отдельного флага: они поочередно **останавливают и запускают
локальные PostgreSQL/Redis/storage**, сохраняя volumes и восстанавливая сервис в finally:

```bash
DOCKER_CONTEXT=colima-seo-optimus RUN_LOCAL_RUNTIME_TESTS=1 RUN_LOCAL_RUNTIME_FAILURE_TESTS=1 uv run --locked --all-packages pytest tests/integration/test_local_runtime.py -v
```

Проверяются HTTP/HTML, реальный queue receipt, запрет DDL для probe role, 503 в API/web
и exit 1 в worker ready при отказе каждого сервиса, успешная liveness и восстановление. Последний case
останавливает только worker fixture и требует неуспешный queue check. Без флагов файл
пропускается. HTTP smoke и ручная browser-проверка не заменяют полные browser e2e/axe,
tenant isolation, durable jobs или CI acceptance.

Шаг 6: 39 [Python configuration cases](./unit/test_config.py) (всего 54 unit) и
35 [Node configuration cases](../apps/web/src/lib/config.test.ts) (всего 42 Node).
Проверяются defaults/example, process precedence, пустые/неизвестные ключи,
порты, запрещенные paid/write/live flags и ненулевой бюджет, формат/лимит `.env`,
symlinks, права/содержимое credential files и безопасный отказ API/worker при startup.
Все негативные credentials синтетические. Runtime smoke запускает приложения
на 18100/13100 через process overrides, подтверждая использование настроек API/web.
Порты локальных зависимостей берутся из общей конфигурации.

Шаг 7: 5 [offline migration cases](./unit/test_migrations.py),
3 [OpenAPI cases](./unit/test_openapi.py); всего 62 Python unit. Schema export не
вызывает probes, проверяется детерминизм/совпадение served schema и negative drift.
4 [client cases](../packages/contracts/src/client.test.ts) вместе с web дают 46 Node tests.

```bash
RUN_LOCAL_MIGRATION_TESTS=1 uv run --locked --all-packages pytest tests/integration/test_local_migrations.py -v --tb=short
```

Требуются healthy PostgreSQL и probe role. 5 cases создают UUID-БД из template0,
проверяют fresh bootstrap, idempotency/preexisting extensions, transaction rollback/recovery,
unknown revision и denied extension install для probe. Teardown удаляет только собственные
временные БД; основная dev-БД/volumes не удаляются. Для первой ревизии previous-version
upgrade неприменим; downgrade bootstrap блокируется. Default tests сеть не вызывают.

[Unit commands tests](./unit/test_local_commands.py) проверяют сохранность `.env`,
symlink rejection, реальный nonzero Make exit при failed command и cleanup потомка
после выхода process-group leader, повторный SIGTERM во время cleanup.
Всего 68 Python unit; Node — 46.
[Browser smoke](./e2e/bootstrap.spec.ts): реальные ready/dependency states, refresh,
Tab focus, отсутствие overflow на 1440/375 и page errors; внешние subresources блокируются.
Playwright закреплен на 1.65.1 (релиз 13.11.2026), retries=0/reuseExistingServer=false.
Playwright запускает supervisor напрямую через locked `.venv/bin/python` с shell exec;
повторные сигналы не прерывают cleanup. Make target дополнительно требует
`LOCAL_APPS_STOPPED`, проверяя worker PID и освобождение API/web ports.
[Security](./security/test_bootstrap_security.py): 4 synthetic config/redaction/request-ID
checks; [load](./load/test_bootstrap_load.py): 200 concurrent ready/failure checks и recovery,
402 probe calls с semaphore=8. Это не tenant/SSRF/CMS acceptance и не throughput/SLO benchmark.

CI workflow запускает те же Make targets; gate T00 закрыт
[успешным run 46905902356](https://github.com/appleman9709/seo-soft/actions/runs/46905902356).

Шаг 9: итоговая локальная приемка — 20 integration без skips при
`RUN_LOCAL_INFRA_RECREATE=1 make test-integration`, затем 2 Chromium e2e и
LOCAL_APPS_STOPPED. В [runtime suite](./integration/test_local_runtime.py) добавлен
восьмой case: активный loopback listener отклоняется preflight, закрытое соединение
в TIME_WAIT допускает немедленный повторный bind. Supervisor и runtime fixture используют
одинаковый SO_REUSEADDR preflight; существующий процесс не останавливается.
Чистый source snapshot прошел locked setup/check; подробные команды, результаты,
первоначальный e2e startup failure и CI blocker — [Plan.md](../Plan.md#411-выполнение-шага-9--итоговая-приемка-t00).

Продолжение шага 9: Linux CI выявил private file ownership у Redis/Garage.
Добавлены 1 infra regression (ACL owner/mode/readability после drop capabilities)
и 6 synthetic unit cases (RPC env derivation, idempotency, invalid source/permissions,
symlink и запрет overwrite). Итог: **74 unit, 46 Node**, локально **21 integration
без skips** с recreate; Ubuntu CI **20 integration/1 recreate skip**, **2 e2e**,
4 security/1 load, строгие checks/build/drift — passed. Единственный skip пройден
локально отдельным явным флагом. Логи/команды/errors/final evidence —
[Plan.md](../Plan.md#412-завершение-шага-9--github-ci).

T04: [shell e2e](./e2e/shell.spec.ts) использует собственные synthetic
workspace/projects и real local API/worker; cleanup удаляет только свои данные.
Покрывает 1440/768/375, light/dark axe, RU/EN, persistent filter, partial/unknown
ETA, project switch, native dialog keyboard trap/Escape/focus return, SSE replay
cursor/poll fallback, stale vs forbidden clearing, cancel/Origin/foreign scope.
Outage interception явно synthetic; SEO/provider data не подменяются live-данными.
[Node boundaries](../apps/web/src/lib/jobs.test.ts) проверяют DTO scope/schema,
nullable money, monotonic events, allowlisted routes и locale parity.
Tenant integration дополнена current permission read/role/revocation checks.

T05: [safe-fetch security](./security/test_safe_fetch.py) покрывает URL/IP encodings,
IPv6/mixed DNS/rebinding/peer/TLS host, redirects, byte/compression/time bounds
на synthetic loopback transport, без внешних сайтов. [Telemetry/API](./security/test_observability.py)
проверяет redaction/correlation/low-cardinality metrics, origin, streamed body limit,
санитизированные errors и отсутствие publish/fetch/CMS job bypass. [Scans](./security/test_source_scans.py)
проверяют secret patterns и public-only package metadata.
[Browser security](./e2e/security.spec.ts): nonce rotation, CSP violation от inline
handler, работающий hydration, missing/foreign Origin и oversized preference.
[Tenant integration](./integration/test_tenant_isolation.py) дополнена real private
S3 conditional replay/ref/checksum/expiry/role/revoke checks и encrypted disposable
pg_dump/restore с SQL/idempotency/RLS/object readback. Только свои UUID DB/object
fixtures; cleanup не удаляет application DB/foreign objects/volumes.
`make secret-scan` offline, входит make check; `make audit-dependencies` explicit
online (OSV + npm, без private input), отдельный обязательный CI step.

T06 добавляет tests/unit/test_crawl.py, tests/security/test_crawl_boundaries.py и
опциональный tests/integration/test_crawl_runtime.py (RUN_LOCAL_MIGRATION_TESTS=1).
Transport — closed synthetic fixture, DB/S3 настоящие disposable scoped ресурсы;
проверяются throttle/robots/redirect, unknown PUT/restart, continuation и raw auth.
Fresh/previous0004→0005 migration и metadata drift обязательны; результат — Plan4.18.

## T07 JS/PSI

[Unit](./unit/test_enrichment.py): bounds, deterministic selection/templates,
diff/missing handling, PSI lab/field/malformed, container command constraints.
[Integration](./integration/test_enrichment_runtime.py): real network-none non-root
Chromium sandbox + scoped PostgreSQL/S3; assets/diff, private/IPv6/metadata/file/
subresource/WS/navigation attacks, infinite JS watchdog, missing/timeout PSI,
crash/unknown PUT readback, original/terminal immutability, RLS/FK/idempotency/
viewer/revocation. No live HTTP/Google calls. make test-integration builds/probes
renderer; offline make check never opens Docker. Capability failure fails the gate,
not an ignored test. Migration suite includes fresh and previous0005→0006 preservation.

## T08 deterministic audit

[Golden rules](./unit/test_audit_rules.py): missing/NA, bot scopes, canonical conflict/
base, hreflang, HTTP/redirect loops, duplicate/orphan candidates, JSON-LD syntax,
JS/PSI unknown, PRD score thresholds and no false comparison resolution.
[Integration](./integration/test_audit_runtime.py): actual SQL/RLS/S3 source crawl,
all result coverage, systemic P0/partial guard, grouped priority evidence, bounded
comparison, cancel/resume/deadline, crash rollback/lease recovery/duplicate delivery,
idempotency/roles/FK/missing scope/worker revocation; real T06→T07→T08 observations.
Fresh and previous0006→0007 preserve enrichment/frontier and unknown legacy provenance.
All fixtures explicitly synthetic, no live providers/LLM/CMS; audit UI E2E is T09.
