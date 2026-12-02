# Roadmap разработки

Версия 1.1 | Оценка для планирования, не обещание сроков. Зависит от одного опытного разработчика с Codex, доступов, инфраструктуры, CMS и внешних API; пилотная проверка уточняет диапазоны.

## 1. Этапы и release gates
| Этап | Цель | Задачи | Ориентир | Критерий выхода |
|---|---|---|---|---|
| R0 Foundation | Скелет, изоляция, jobs, бюджеты | T00–T05 | 1–2 недели | Локальный стек и CI, cross-tenant tests, idempotency/cost tests |
| R1 MVP / P0 | Аудит, GSC, задачи, чат | T06–T13 | 3–5 недель | 500-URL fixture complete; 5,000-URL restart/resume test, measured runtime without fixed deadline; partial truthful; GSC mock + authorized smoke; no CMS writes |
| R2 Semantic / P1 | Research, clusters, Hidden Gems, briefs | T14–T17 | 2–4 недели | Реальные provenance, clusters + overrides, opportunities, brief quality eval |
| R3 Content / P1 | RAG, drafts, QA, Schema, links | T18–T22 | 3–5 недель | Source binding, blocked unsupported claims, validated proposals, exports; read-only |
| R4 Scale & GEO / P2 | 10K SERP, ChatRadar, GEO | T23–T28 | 3–5 недель | 10K mock load, resume, no double charge; radar cohorts; GEO evidence |
| R5 Controlled write / P3 | WordPress sandbox → manual/optional low-risk automation | T29–T33 | 3–6 недель | approval/revision/backup/readback/rollback/kill switch; no high-risk bypass |
| R6 Production hardening | Pilot and operating readiness | T34–T36 | 2–4 недели | Restore drill, security gate, live pilot acceptance, docs/runbooks |

Этапы могут частично идти параллельно после foundation; последовательный ориентир 17–31 неделя. Не включено создание полноценного SaaS billing, поддержка всех CMS и onboarding внешних клиентов. Security/observability/testing начинаются с R0, а не откладываются до R6.

## 2. Release priorities
- P0: FR-01/02/03/14/15/16. Первое рабочее приложение; не тратить время на ChatRadar до стабильного job engine. На пилоте сначала crawl/GSC read-only.
- P1: FR-04/05/06/07/08/09. Поиск возможностей и выпуск черновиков с доказательствами. Экспорт вместо изменения CMS.
- P2: FR-10/11/13. Подключение внешних SERP/LLM с расходами; масштаб 10K; Яндекс и модели только при наличии рабочих контрактов.
- P3: FR-12. Контролируемая запись; WP sandbox первой; Tilda/Bitrix/Webflow отдельные spikes, могут остаться export-only. Автоматический режим выключен по умолчанию.

## 3. Pilot gates
Перед запуском: выбрать владельца проекта, разрешение на crawl, тестовый домен/макс нагрузку, GSC property, лимиты API, источник знаний и reviewer. Рекомендуемые сценарии: Rentacars.kz (мультиязычность и коммерческие страницы); ServiceAuto.kz (услуги/FAQ/Schema); Sber-Invest.kz (финансы, YMYL, источники). Это кандидаты, не подтвержденные доступы. Вначале один небольшой сайт, затем остальные. На каждом: аудит ручной выборки >=30 URL, проверка 20 запросов GSC/кластеров, 5 briefs/drafts, 10 link/schema proposals, record costs. Публикация только sandbox до sign-off. Отдельный контроль duplicate/noindex/canonical regression.

## 4. Стоимость и масштабирование
Стоимость = hosting + DB/storage + model tokens/tools + SERP checks + keyword data + ChatRadar checks + retries/repeats; billing и цены проверить в аккаунтах, не hardcode. Плановые check units = sum(keyword × markets × devices × frequency × depth units per provider). Для 10K keywords × 1 market/device × 30 дней ежедневных проверок = 300K check units до retries/depth; дополнительные markets умножают расход. Пример приоритизации: 1K daily, 3K every 3 days, 6K weekly ≈ 86K checks/30d (до округления расписания и повторов). Это объем, не цена. ChatRadar = prompts × provider configs × locale/mode × repeats × runs. Estimate range and monthly caps before enable. Reserve upper estimate, actual ledger. Measure CPU/RAM, queue time and DB size; scale worker queues horizontally; partition fact tables only if justified.

## 5. Launch checklist
R0–R5 gates completed per feature; R6 security tests and penetration review appropriate to risk; backup/restore drill; least privilege credentials; pricing verified; production/staging isolated; observability alerts tested; privacy/terms/vendor terms reviewed; release owner and incident procedure; migrations and rollback rehearsed; no open critical/high defects. Feature flags off for unfinished integrations. Monitor first week of live usage; weekly review acceptance precision, cost and failures. Do not enable auto_apply until separate owner decision and low-risk policy tests.

## 6. Open decisions (before relevant stage)
| Decision | Due | Default if not decided |
|---|---|---|
| Hosting/provider/region and auth | R0 | local Docker Compose, OIDC dev issuer, no prod |
| Budget / accounts / rate cards | R0 and R4 | zero paid budget, mock providers |
| First verified website + GSC property | R1 | fixture-only |
| Keyword/SERP provider geos, Yandex availability | R2/R4 | CSV/Google adapter disabled until smoke |
| Model IDs and grounded search capabilities | R4 | configurable mock, no claims of parity |
| CMS priority and meta plugin APIs | R5 | WordPress sandbox + export-only others |
| Auto-apply policy and approver roles | R5 | manual-only, high-risk block |
| Data retention/regions/legal terms | R6 | SECURITY defaults, no sensitive production data |
