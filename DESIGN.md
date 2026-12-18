# UX/UI SEO Optimus AI

Версия 1.1 | Продуктовый дизайн, текстовая спецификация (не Figma-макет)

## 1. Принципы
Рабочий инструмент SEO-специалиста: плотные данные, быстрое переключение проектов, прозрачные доказательства, минимум декоративных метрик. Desktop-first (1440 и 1280), responsive до 375px; mobile — мониторинг/согласование, большие таблицы со скроллом. Русский/английский интерфейс, content locales независимы. Светлая и темная темы, WCAG 2.2 AA; цвет не единственный носитель статуса. Не использовать фиктивные живые графики: demo mode banner и отдельный workspace.

## 2. Design system
| Token | Light | Dark |
|---|---|---|
| background | #F8FAFC | #10151E |
| surface | #FFFFFF | #171E29 |
| text | #172033 | #E5EDF7 |
| muted text | #526177 | #A6B3C5 |
| border | #DCE3EC | #334155 |
| primary | #15803D | #4ADE80 |
| danger | #B91C1C | #FCA5A5 |
| warning | #92400E | #FCD34D |

Typography Inter or system sans, numbers tabular; body 14px, table 13px, page title 24px, section 18px. Spacing 4/8/12/16/24/32; radius 6–12px. Accessible contrast measured in UI tests, especially text on colored fills. Components: button (primary/secondary/destructive), tabs, filter toolbar, data table (sticky header, column visibility, sort, cursor pagination, selection), status label + icon, source badge, chart with accessible table alternative, drawer for evidence, diff viewer, command/chat panel, job progress, modal confirmation, toast, skeleton, empty/error state. No destructive action as primary default.

## 3. Information architecture
Sidebar width 240px expanded, 64px collapsed. Top bar workspace/project selector, market selector, date range, jobs indicator, notifications, account. URLs preserve project and filters; shareable deep links without secret credentials.

| Route (project prefix `/projects/:id`) | Screen | Key data/actions |
|---|---|---|
| /overview | Dashboard | GSC clicks/impressions/CTR/position with date, latest crawl coverage, open issues, opportunities, SERP visibility, AI visibility if connected; CTA next task |
| /agent | AI Agent | chat, plan, tool execution timeline, evidence, task/artifact cards, cost estimate, cancel; no direct publish |
| /audit | Site Audit | run full (default)/quick (optional), compare runs, severity counts, filter rule/URL/priority, coverage, issues table |
| /audit/:run/issues/:issue | Issue detail | evidence, affected URLs, observed vs expected, recommendation, task, retest |
| /pages | Site inventory | URL, status, canonical, indexability, language, title, inlinks, last crawl; snapshot detail |
| /analytics | GSC | performance, period comparison, top queries/pages, filters, data lag, sync/inspection |
| /keywords | Keywords | import/research, volume, KD, CPC, intent, source, confidence, market, target URL |
| /clusters | Clusters | tree/table, unassigned, overlapping SERP, edit mapping, provisional, brief CTA |
| /opportunities | Hidden Gems | type, score breakdown, confidence, evidence, action, dismiss/assign |
| /content | Content | list/board by status, briefs/drafts, edit, sources, QA, versions, preview |
| /schema | Schema | current vs proposed graph, JSON editor, validation, copy/export/change set |
| /links | Internal links | table donor/target/anchor, graph, orphan candidates, diff preview |
| /serp | Rank Tracker | trend, keywords, competitors, markets, depth, not checked vs not in depth, frequency, budget |
| /radar | ChatRadar | model/mode/locale filters, mentions/citations/recommendations, valid denominator, raw responses, prompt sets |
| /geo | GEO/AEO | crawlability, entity coverage, source/fact quality, experiment exports, technical vs heuristic |
| /changes | Change center | immutable diff, validation, approvals, apply, verify, backup, rollback |
| /tasks | Tasks | list/board, status, priority, assignee, evidence, filter |
| /integrations | Integrations | providers, capability, connect/reconnect, last sync, scopes, disconnect |
| /settings | Project settings | domain verification, markets, RBAC links, budgets, schedules, retention, kill switch |

Outside project: `/login`, `/workspaces`, `/settings/members`, `/settings/security`. P1/P2/P3 navigation disabled or hidden until feature flags enable; no empty fake features.

## 4. Screen wireframes (schematic)
Dashboard (desktop):
```text
┌─────────────┬────────────────────────────────────────────────────────┐
│ Workspace ▾ │ Project ▾  Market ▾  Last 28 days ▾    Jobs · Profile │
├─────────────┼────────────────────────────────────────────────────────┤
│ Overview    │ Overview                                Run audit    │
│ AI Agent    │ [Clicks] [Impressions] [CTR] [Avg position]           │
│ Site Audit  │ [Organic performance trend + comparison]             │
│ Analytics   │ [Audit coverage / open issues] [Hidden Gems]          │
│ Keywords    │ [Tasks needing attention / evidence / owner]          │
│ ...         │ [Agent input: Ask about this project]                 │
└─────────────┴────────────────────────────────────────────────────────┘
```
Audit detail: title + run mode/date/coverage; status and duration; issue table with severity, priority, rule, URLs, confidence, status, create task. Click issue opens drawer with evidence (URL, snapshot/time, observed value, expected, raw excerpt safely escaped), suggested fix, affected list and retest. Partial banner shows e.g. 420/500 discovered, skipped reason, resume with revised scope/budget CTA; unknown remains unknown. Show elapsed time, live stage and coverage, ETA only when estimable. Clearly label quick as scoped, not complete-site coverage. No countdown by default.

T09: synthetic full/quick scope estimate and launch, cancellation and
linked resume are available. Reports show coverage/reasons, elapsed/nullable ETA,
filtered issue groups, escaped evidence and affected URLs. Comparison preserves
unknown outcomes; retest starts a new fixture audit. CSV downloads one bounded page.
Tasks can be created from issues, assigned, updated, commented on and listed.
Public crawl admission remains a separate T13 gate.

Content editor: left brief and sources, center rich-text/Markdown editor (sanitized), right QA checklist and metadata/Schema/link suggestions. Autosave creates draft version; show saved state, conflict if ETag changed. Diff mode before/after with added/removed text and explicit page URL; preview sandbox; no arbitrary script. CTA Submit for review, Approve, Apply separated by role. QA blocked must show exact claim and source missing; no publish button while blocked.

Rank tracker: trend line by keyword/competitor, filters market/device/time, grouped table with previous/current/delta/checked_at; display dash for unknown, `>N` only successful not-in-depth. Export current filtered dataset. Schedule settings: count expanded check units per month and quote range before save.

ChatRadar: KPI cards with n_success/n_attempted and mode/model, trend only same cohort, breakdown by model/locale, prompt table with last run/brand mention/citation/response drawer; citation source URL explicitly observed. Banner “API sample, not real-user share”. If model changes, annotate discontinuity. Prompt editor shows repeats and quote, no secret content. GEO score label “internal heuristic”, drilldown rule and evidence.

## 5. Flows and interaction
Onboarding: create project → enter URL/languages/markets → domain verification if CMS writes desired → connect GSC (optional) → confirm property → first full audit → report/task. If OAuth fails, preserve project and reconnect; not force credentials to use crawl. Audit flow: mode → scope/max URLs/optional deadline/quote → run → stage/progress/coverage → cancel or terminal → results, resume partial run, retest. Agent flow: chat request → plan and authorized read tools; paid tasks display quote confirmation; progress event + result card; artifact links deep-linked. No hidden action or invented completion. Publishing: edit → validate → submit exact version → reviewer sees diff + risk + evidence → approval → apply confirmation → verify → receipt or conflict → rollback proposal. High-risk reviewer must be different user. Kill switch prominent in settings + changes.

## 6. State and accessibility contracts
Every data component: loading, success, empty (not configured vs zero results), partial, stale, error with retry, forbidden. Persistent filters (URL query), keyboard navigation, visible focus, screen-reader labels, dialogs focus trap, chart data alternative, reduced motion. Tables virtualized or paginated, no client load of 10K rows. Display locale dates/currency, UTC in technical details; exact provider market; no misleading relative time. Mobile: stacked cards, horizontal scroll table, drawer full screen. Show cost with estimate vs actual vs unknown. Toast “queued” not “published”; success only after verification. Use confirmations for disconnect, delete, apply, kill switch change. Never expose API key once stored.

## 7. Acceptance
T01 реализует `/login` и `/workspaces`: явный local mock banner, RU/EN copy в
[identity-copy](./apps/web/src/lib/identity-copy.ts), native accessible forms,
workspace/project selector с UUID в URL, create forms, реальные settings/domain/market
reads, ошибки/empty states. Admin forms скрыты для non-owner; API все равно проверяет
каждую операцию. Selector списки используют bounded cursor pagination.
Полный dashboard/nav/themes/jobs drawer и остальные UX gates относятся к T04+.
T01 не отображает SEO-метрики до появления наблюдаемых данных.

Figma/design assets optional, implementation by shadcn tokens. E2E at 1440, 768, 375 widths: onboarding, full audit with partial/resume, issue-to-task, GSC reconnect, keyword edit, quote/cancel, draft/approval conflict, rank unknown, radar partial, kill switch; no horizontal overflow outside tables, no broken deep links. Axe checks automated and manual keyboard/screen reader review of core flows; no critical accessibility violations. Screens backed by real APIs or explicit mock mode. Match all PRD data states; loading skeleton not numeric placeholder. UX copy RU and EN in locale files, no hardcoded translation keys in pages.

T04 реализует общий shell, tokens/light/dark, RU/EN, responsive navigation,
канонические overview/settings/jobs, bounded status filter/table/cursor и native
modal jobs drawer. Overview честно показывает not-configured, settings читает
сохранённые данные; управление ведёт к существующим T01 forms. Market/date,
SEO modules и notifications скрыты до появления соответствующих источников.
Job details показывают synthetic label, partial/error/cancel, progress/elapsed,
nullable ETA и reserved/held/actual/unknown раздельно, суммы без float rounding.
Панель обновляет SQL snapshot и finite SSE cursor, при обрыве использует poll;
stale сохраняет явно помеченные данные, 401/403/404 очищает их. Проектная смена
размонтирует прежнюю панель и abort-ит её запросы. Отмена не повторяется
автоматически при неизвестном ответе. Drawer имеет native modal focus trap,
Escape и возврат фокуса. Таблица скроллится отдельно от страницы.
Автоматический axe не заменяет полную ручную WCAG/assistive-technology проверку.

### T10 — Google Search Console в настройках

Владелец видит UUID и статус каждого подключения. Для active доступно
подтверждение отзыва с отменой; pending, quarantined и revoked не предлагают
отзыв. Карантин означает локальную блокировку без подтверждения Google.
Если результат запроса неизвестен, пользователь может обновить список.
Список реальных подключений и ошибки симулятора отображаются раздельно.

В настройках владелец явно запрашивает список подходящих сайтов активного
grant, выбирает и подтверждает привязку. Нет автоматического выбора первой
строки. Пустой список отличается от ошибки доступа. После привязки виден
сохранённый идентификатор вместо формы повторного выбора.

У активного подключения с выбранным сайтом владелец может выбрать день
Search Analytics и запустить импорт total/page/query/query_page. После
202 открывается задание. При неопределённом исходе показано предложение
проверить задания; повтор той же даты в форме использует тот же ключ.

Если лимиты импорта Google не настроены, форма сообщает об отключённом
импорте. В деталях задания отдельно показаны исчерпание лимита и
недоступность проверки квоты. Нет автоматического повторного запуска.

Для GSC_OIDC_ISSUER экран входа показывает кнопку входа через организацию
и требование MFA вместо тестового выбора роли. Ошибка подтверждения не
открывает рабочую область. При выходе без подтверждения серверного отзыва
пользователь видит предупреждение; при истечении сессии нужен новый вход.

### T11 — сравнение периодов

Настройки → выбранный сайт → «Сравнить периоды» открывает сравнение в обзоре.
В первом срезе выбираются даты и один из пяти срезов Web. Таблица показывает
текущий и предыдущий равный период, разницу (для CTR — процентные пункты)
и раскрываемые дневные строки. Пропуски и предварительные даты подписаны
отдельно. Прочерк не означает ноль. Симулятор помечен как тестовые данные.
Для срезов с URL или запросом под дневным сравнением доступна детализация.
В составном срезе можно переключать группировку и задавать точные фильтры.
В расширенном срезе доступны также устройство и страна. Значения строки
показаны за наблюдаемые дни с числом дней и отметкой предварительных данных;
изменение скрыто при неполном периоде. Страница содержит до 25 групп,
ссылки на первую и следующую страницы сохраняют условия отчёта. Новое
применение фильтров сбрасывает курсор. Сводный дашборд описан ниже.

### T11 — аномалии GSC

В обзоре и в каждой группе отчёта показывается результат проверки изменений.
Для сработавших правил видны направление, прежнее и текущее значения,
разница и порог по модулю. CTR отображается в процентах, его изменение и
порог — в процентных пунктах. Меньшая позиция лучше. У групп с сигналами
детали раскрываются без дополнительного запроса. Если данных недостаточно,
интерфейс сообщает причину, а не утверждает отсутствие аномалий.

### T11 — URL Inspection

Настройки → подключение с выбранным сайтом → «Выбрать страницы».
Отметки сохраняются между страницами списка. До 100 URL за задание.
Проверка запускается явной кнопкой и ведёт в Jobs. У завершённого задания
кнопка «Результаты проверки URL» открывает статус каждого обработанного URL,
покрытие, дату проверки и последнего обхода Google, оба canonical.
Отсутствие вердикта, повторная бронь, исчерпание квоты и ошибка не
показываются как отсутствие страницы в индексе. Интерфейс RU/EN.


### T11 — сводный дашборд

На странице обзора видны источник, одно выбранное подключение, даты,
клики, показы, CTR и средняя позиция. Разница относительно предыдущего
периода дана в единицах метрики, для CTR — в процентных пунктах.
График по дням показывает пропуски крестиками, предварительные дни
выделены цветом и перечислены отдельно. Даты и подключение сохраняются
при смене языка и переходе в детализацию, но не при смене проекта.

Карточки последнего аудита и открытых групп проблем дают переходы в отчёт,
конкретную проблему и задачи. Приведены режим, дата, покрытие обхода и
проверок, число заблокированных URL и неизвестных результатов. При отсутствии
отчёта нет фиктивного нуля. Сводка не имитирует будущие модули SERP и AI.
