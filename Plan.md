# План реализации SEO Optimus AI

Обновлено: 18.12.2026. T00–T11 DONE. Приёмка T11 — 4.23. Следующая задача — T12 (TODO).

## 1. Основание и текущее состояние

Снимок T00 ниже относится к 02.12.2026 и сохранен для истории. Актуальная
реализация identity/roles/RLS и приемка T01 — в 4.13.

План составлен после чтения [AGENTS.md](./AGENTS.md), [PRD.md](./PRD.md), [ARCHITECTURE.md](./ARCHITECTURE.md), [DATABASE.md](./DATABASE.md), [API.md](./API.md), [SECURITY.md](./SECURITY.md), [PROMPTS.md](./PROMPTS.md), [DESIGN.md](./DESIGN.md), [ROADMAP.md](./ROADMAP.md) и [TASKS.md](./TASKS.md).

При исходном осмотре обнаружены только десять исходных Markdown-документов и служебный файл macOS; затем добавлен этот план. Сейчас подготовлены окружение, monorepo, locked dependencies, Compose, web/API/worker с health, безопасная конфигурация, Alembic, generated client, Makefile и CI workflow. Финальные проверки: 74 Python unit, 46 Node cases, 4 bootstrap security, 1 deterministic load; локально 21 integration без skips с recreate/readback. На Ubuntu CI — 20 integration + 1 явно отключенный recreate (он пройден локально), 2 Chromium e2e и LOCAL_APPS_STOPPED; strict checks/build/drift и fresh migration успешны. Исправлены TIME_WAIT preflight и Linux-доступ Redis/Garage к private config без ротации credentials. Пользователь разрешил публичную публикацию: origin appleman9709/seo-soft, ветка codex/t00-bootstrap, PR #23. Оба jobs CI успешны на b3d29e8f0fffd5c2e8e6de7bd9539deba7d4197e (см. 4.12). T00 DONE; product schema/roles/RLS и полные business/security/load/evals впереди; T01–T36 TODO.

Первичная проверка внутри песочницы выявила ограничения, которые уточнены повторной проверкой вне песочницы (см. раздел 4.3):

- В первичной сессии `node`, `pnpm` и `docker` не находились в PATH. Повторный запуск Node.js успешен; pnpm и Docker действительно отсутствовали вне песочницы и установлены при выполнении шага 1.
- Ошибки `python3`, `make`, `git` и `xcode-select` внутри песочницы не подтвердили отсутствие Developer Tools на компьютере. Вне песочницы эти инструменты работают; переустановка Developer Tools не потребовалась.
- История Git не проверялась: локальный каталог Git отсутствует, инициализация в шагах 1–3 не проводилась.

Завершены шаги 1–9 раздела 4.1. История T00 — 4.3–4.12; T01 — 4.13; T02 — 4.14; T03 — 4.15; T04 — 4.16; реализация и приёмка T05 — 4.17. Статусы и evidence — в [TASKS.md](./TASKS.md).

## 2. Цель и границы поставки

Первая продуктовая поставка — R1 / P0 после завершения R0: пользователь создает проект, запускает асинхронный аудит, изучает доказательства, создает SEO-задачу, подключает GSC только на чтение и получает объяснения через разрешенные инструменты оркестратора. Длительные операции продолжаются после закрытия вкладки.

В P0 входят FR-01, FR-02, FR-03, FR-14, FR-15 и FR-16 из [PRD.md](./PRD.md). Семантика и контент относятся к P1, SERP/ChatRadar/GEO — к P2, запись в CMS — к P3. Полноценный SaaS billing, marketplace, white label и onboarding внешних клиентов не входят в первую версию.

Порядок разрешения требований: продуктовая приемка — [PRD.md](./PRD.md), безопасность — [SECURITY.md](./SECURITY.md), контракты — [API.md](./API.md) и [DATABASE.md](./DATABASE.md). При обнаружении противоречия сначала зафиксировать решение и согласовать затронутые документы в одном изменении. Этот план не заменяет их требования.

## 3. Правила выполнения

1. Выполнять по одной небольшой вертикальной задаче Txx с соблюдением всех Depends; завершение этапа проверять отдельным release gate.
2. Начинать с серверного контракта, модели данных и негативных сценариев, затем реализовывать сервис, worker, API/client и UI в пределах задачи.
3. Использовать modular monolith: Next.js/TypeScript, FastAPI/Python, SQLAlchemy/Alembic, PostgreSQL/pgvector, Redis/Celery и приватное S3-compatible хранилище по [ARCHITECTURE.md](./ARCHITECTURE.md). Версии выбирать и закреплять lockfiles при bootstrap.
4. Все project-scoped операции защищать membership, permission set, scoped repository, составными FK и RLS; worker повторно проверяет права. Недоступный ресурс возвращает 404. Scope модели не доверять.
5. Вычисления, обход, HTTP, графы, валидацию и метрики выполнять кодом. LLM получает разрешенные typed tools и реестр evidence; произвольный SQL, shell, HTTP и публикация недоступны.
6. Для платных задач и provider writes применять quote, атомарную reservation, idempotency и reconciliation. Не повторять отправку при неизвестном внешнем исходе; неизвестную стоимость сохранять зарезервированной.
7. По умолчанию использовать явно помеченные синтетические fixtures/mock, нулевой платный бюджет и выключенные новые платные интеграции и CMS writes. В production — только наблюдаемые данные; missing остается null/unknown.
8. Live-smoke проводить только с разрешением, тестовым бюджетом и `LIVE_PROVIDER_TESTS=1`; доступы, цены и возможности проверять по актуальной официальной документации и capability tests. Исходное планирование внешние API не использовало; подготовка окружения включает загрузку инструментов и тестового контейнерного образа, без live SEO/LLM/GSC/CMS-интеграций.

## 4. T00 — bootstrap: реализация и приемка

Цель T00: воспроизводимый локальный каркас с работающими web/API/worker, инфраструктурой и проверками. Бизнес-функции T01+ не включать.

### 4.1. Последовательность

| Шаг | Действие | Проверяемый результат | Статус |
|---|---|---|---|
| 1 | Проверить Python, Node.js, pnpm, Docker Compose, Make и Git; устранить ограничения окружения | Зафиксированы версии и команды; недоступные инструменты указаны как блокеры | DONE, 27.11.2026; см. 4.3 |
| 2 | Создать каркас monorepo согласно архитектуре: web, API, worker, общий backend, contracts, infra, tests и scripts | Приложения используют общие пакеты; структура и запуск описаны | DONE, 27.11.2026; см. 4.4 |
| 3 | Настроить зависимости и строгие проверки: Pydantic, ruff, mypy, pytest, TypeScript strict, ESLint | Зависимости закреплены lockfiles; установка воспроизводима | DONE, 27.11.2026; см. 4.5 |
| 4 | Создать локальный Docker Compose: PostgreSQL с pgvector, Redis, S3-compatible storage | Сервисы проходят health checks; DB/Redis/storage не открыты публично | DONE, 01.12.2026; см. 4.6 |
| 5 | Добавить минимальные web/API/worker entrypoints, liveness/readiness и локальную проверку очереди | Видна фактическая доступность зависимостей; отказ зависимости не маскируется успешной readiness | DONE, 01.12.2026; см. 4.7 |
| 6 | Подготовить конфигурацию и безопасный пример переменных окружения | Секреты не включены; ошибочная конфигурация отклоняется; платные вызовы и writes отключены | DONE, 01.12.2026; см. 4.8 |
| 7 | Подготовить Alembic и генерацию OpenAPI/TypeScript client для доступных API | Базовая миграция и схема воспроизводимы; модели identity и jobs остаются задачами T01/T02 | DONE, 02.12.2026; см. 4.9 |
| 8 | Реализовать Makefile и CI lint/typecheck/test; описать setup и troubleshooting | Команды выполняют реальные проверки, ошибки приводят к ненулевому exit code | DONE, 02.12.2026; см. 4.10 |
| 9 | Пройти приемку T00 и внести дату, статус, результаты и ограничения в [TASKS.md](./TASKS.md) | DONE допустим только при выполнении обязательной приемки | DONE, 02.12.2026; local + remote CI SUCCESS, см. 4.11–4.12 |

Структура каталогов создана в шаге 2; runtime-функции добавляются в последующих шагах:

```text
apps/web/              Next.js
apps/api/              FastAPI
apps/worker/           Celery entrypoint
packages/backend/      Общий Python backend
packages/contracts/    OpenAPI client и JSON Schemas
infra/                 Compose, миграции, эксплуатационная конфигурация
tests/                 Unit, integration, contract, e2e, security, load, evals
scripts/               Установка и проверки
```

### 4.2. Команды и приемка T00

Создать полный интерфейс команд из [AGENTS.md](./AGENTS.md):

```bash
make setup
make dev
make migrate
make lint
make typecheck
make test
make test-integration
make test-e2e
make test-security
make test-load
make openapi
```

Все эти команды реализованы и проверены локально в шаге 8. Они проверяют имеющийся каркас; будущие бизнес-сценарии добавляются в соответствующих задачах. Отсутствие бизнес-тестов не засчитывать как прохождение будущей приемки. CI workflow проверен actionlint и реальным успешным Ubuntu run в шаге 9 (4.12); gate T00 закрыт.

Обязательные доказательства T00:

- Чистая установка locked dependencies, запуск стека и успешная проверка web/API/worker без live API.
- Unit/smoke tests для конфигурации и health/readiness, integration smoke для локальных зависимостей и очереди, минимальный web e2e.
- Успешные lint/typecheck/test в CI; проверка генерации контрактов без необъясненного drift.
- Проверка миграции на пустой БД. Upgrade с предыдущей версии проверять, когда она появится; для первой миграции явно отметить неприменимость такого сценария.
- Инструкция воспроизведения, безопасная конфигурация и запись evidence под T00. Локальная проверка без доступного CI не подтверждает зеленый CI.

Если инструменты окружения недоступны, выполнить доступную часть, записать точные ошибки и оставшиеся команды. Не отмечать T00 DONE до закрытия обязательной приемки и не начинать зависимые задачи.

### 4.3. Выполнение шага 1 — окружение

Дата: 27.11.2026. Исполнитель: Codex. Статус: **DONE для шага 1**. Проверки завершены; обязательные инструменты доступны вне песочницы. T00 в целом — **IN_PROGRESS**. Подтверждение Docker/Compose: запуск 27.11.2026 в 07:24–07:25 UTC (15:24–15:25 Asia/Makassar).

Под «пунктом 1» в текущем запуске понимается исполняемый шаг 1 таблицы 4.1. Проверки проводились в macOS 27.2.1 (build 26B131), arm64. Доступные CPU/RAM/диск проверены до запуска VM: RAM 24 GiB, свободное место около 824 GiB на момент проверки.

| Инструмент | Проверка вне песочницы | Наблюдаемый результат |
|---|---|---|
| Python | `python3 --version`; импорт `ssl`, `sqlite3`, `venv` | Python 3.15.2; импорты успешны; OpenSSL 4.1.0 |
| Node.js | `node --version`; выполнение выражения через `node -e` | v26.13.0, darwin arm64; выполнение успешно |
| npm | `npm --version` | 11.20.0 |
| pnpm | `pnpm --version` после установки | 12.23.0 |
| Make | `make --version`; `printf 'preflight:\n\t@true\n' \| make -f - preflight` | GNU Make 3.81; временная цель выполнена без Makefile проекта |
| Git | `git --version` | 2.54.0 (Apple Git-157) |
| Developer Tools | `xcode-select -p` | Активный каталог `/Library/Developer/CommandLineTools`; системная установка исправна |
| Homebrew | `brew --version` | 7.0.15 |
| Docker CLI / Engine | `docker --context colima-seo-optimus version` | Client 29.10.1, Server 29.5.2, linux/arm64; API negotiated 1.54 |
| Docker Compose | `docker compose version` | 5.8.0, команда доступна после подключения plugin |
| Docker Buildx | `docker buildx version` | v0.39.1 Homebrew |
| Colima / Lima | `colima status --profile seo-optimus`; Docker/Compose smoke | Colima 0.10.3, Lima 2.3.0; профиль running, aarch64, Docker runtime, virtiofs; smoke успешен |

Выполненные изменения окружения:

1. `npm install --global pnpm@latest` завершилась ошибкой EACCES; вместо изменения прав системного каталога успешно выполнена `brew install pnpm`.
2. Успешно выполнена `brew install colima docker docker-compose docker-buildx` с зависимостью Lima. Сверены [официальная инструкция pnpm](https://pnpm.io/installation), [Homebrew formula pnpm](https://formulae.brew.sh/formula/pnpm) и [инструкция Colima](https://colima.run/docs/installation/).
3. Созданы пользовательские symlink для Compose и Buildx в Docker CLI plugins; существующий Docker config не переписывался. Команды `docker compose version` и `docker buildx version` после этого успешны.
4. Создан и запущен профиль Colima `seo-optimus` с Docker runtime: 2 CPU, 4 GiB RAM, data disk 20 GiB, root disk по умолчанию 20 GiB, native VZ/arm64. В VM передается только каталог проекта с правом записи, генерация SSH config и переключение глобального context отключены.
5. Успешно выполнен Compose smoke с официальным `hello-world:latest`: образ загружен, контейнер вывел `Hello from Docker!`, завершился без ошибки и удален через `--rm`. Временные контейнеры проекта `seo-optimus-preflight` после проверки отсутствуют. Контейнер запускался без сети, bind mounts и опубликованных портов; YAML передавался через stdin, файлы приложения не создавались.

Команда запуска VM:

```bash
colima start seo-optimus --runtime docker --cpus 2 --memory 4 --disk 20 \
  --vm-type vz --mount '/Users/macbook/Documents/SEO AI Agent:w' \
  --ssh-config=false --activate=false
```

Воспроизведение финального Docker smoke (выполнен успешно, exit 0):

```bash
set -e
colima status --profile seo-optimus
docker --context colima-seo-optimus version
docker --context colima-seo-optimus compose version
printf 'services:\n  hello:\n    image: hello-world:latest\n    network_mode: none\n' | \
  docker --context colima-seo-optimus compose \
    --project-name seo-optimus-preflight -f - run --rm --no-deps hello
docker --context colima-seo-optimus ps -a \
  --filter label=com.docker.compose.project=seo-optimus-preflight \
  --format '{{.Names}} {{.Status}}'
docker context show
```

Глобальный context остался `default`. Для дальнейшего локального стека использовать `docker --context colima-seo-optimus …` или переменную `DOCKER_CONTEXT=colima-seo-optimus`. VM оставлена работающей; при необходимости остановить командой `colima stop seo-optimus`, повторно запустить — `colima start seo-optimus --activate=false`. Автозапуск при входе в macOS не настраивался. Локальный образ hello-world остается в cache Docker.

Ошибки и их состояние:

| Наблюдение | Причина / действие | Состояние |
|---|---|---|
| `xcode-select: error: No developer tools were found…` при `python3`, `make`, `git` внутри песочницы; `xcode-select -p` exit 2 | Ограниченный доступ сессии; повторные проверки вне песочницы успешны | Не является отсутствием Developer Tools; дальнейшие команды с этими инструментами могут требовать разрешения вне песочницы |
| `zsh: operation not permitted` для npm/pnpm/corepack/docker внутри песочницы | Проверено вне песочницы: npm установлен, pnpm/corepack/docker на исходный момент не найдены | pnpm и Docker установлены; Corepack не требуется для прямого запуска pnpm |
| `npm error code EACCES`, mkdir системного каталога глобальных пакетов; exit 243 | Глобальная установка npm не получила права записи; использован Homebrew | Исправлено; pnpm запускается |
| `docker: unknown command: docker compose` / `docker buildx` после установки formulae | Docker CLI не находил plugins; созданы пользовательские symlink | Исправлено; обе команды версии успешны |
| `colima status`: `error retrieving current runtime: empty value` во время первоначального provisioning | Проверка статуса выполнена до завершения `colima start` | Повторная финальная проверка успешна: профиль running и Engine доступен |
| Дополнительная проверка cache по пути `~/.cache/colima`: `No such file or directory` | Для этой macOS-установки cache находится в `~/Library/Caches/colima`, что видно в логе загрузки | Ошибка диагностического пути, не блокер; образ скачан и VM запущена |
| Информационное сообщение Lima об усечении ext4 label | Имя диска длиннее лимита label; Lima идентифицирует диск независимо от label | По сообщению Lima диск не затронут; итоговый Docker/Compose smoke успешен |

Блокеров готовности toolchain на компьютере после исправлений не осталось. Ограничение песочницы сохраняется: успешность команд вне нее не означает, что они разрешены внутри; дальнейшие необходимые обращения выполнять через штатное разрешение, не ослабляя sandbox.

На момент завершения шага 1 проверки приложения (`make setup/dev/test`, lint/typecheck, миграции, integration/e2e/security/load и CI) не выполнялись: каркас и Makefile еще не были созданы. Наблюдаемые версии toolchain не закрепляют версии проекта; совместимость зависимостей и lockfiles проверяется в шаге 3. Live SEO/LLM/GSC API, production CMS и платные задачи не использовались. Результаты следующего запуска, шага 2, приведены ниже.

### 4.4. Выполнение шага 2 — каркас monorepo

Дата: 27.11.2026. Исполнитель: Codex. Статус: **DONE для шага 2**; T00 остается **IN_PROGRESS**. Выполнен только следующий шаг 4.1; шаги 3–9 и T01+ не начаты.

Ниже сохранено состояние на момент завершения шага 2. Результаты последующего шага 3 — в разделе 4.5.

Реализованная приемка:

- Созданы web/API/worker, общий backend, contracts, инфраструктурные каталоги, области тестов и scripts по [ARCHITECTURE.md](./ARCHITECTURE.md). Пустые области сохранены через `.gitkeep` и явно описаны как будущие реализации.
- API и worker импортируют общий `seo_optimus_backend`; каждый Python-пакет имеет `src` layout и PEP 621-манифест. Локальные editable inputs объединены в [requirements.in](./requirements.in). Setuptools выбран как стандартный build backend; установка и фиксация build/runtime-зависимостей остаются шагом 3.
- Web использует `@seo-optimus/contracts` через `workspace:*`; разрешение импорта проверено через pnpm-связь. Общие значения подтверждают только связность каркаса. SDK/JSON Schemas не подменены ручными API-типами и еще не генерировались.
- В [README.md](./README.md) описаны структура, текущие smoke-команды, границы пакетов и последовательность подготовки полного запуска. Make-команды, web/API/worker-серверы пока недоступны; это следующие шаги T00.

Созданные файлы и области:

| Область | Файлы / каталоги |
|---|---|
| Root workspace | [package.json](./package.json), [pnpm-workspace.yaml](./pnpm-workspace.yaml), [pnpm-lock.yaml](./pnpm-lock.yaml), [requirements.in](./requirements.in) |
| Web | [package.json](./apps/web/package.json), [workspace.ts](./apps/web/src/lib/workspace.ts), [app/](./apps/web/src/app/) |
| Python API / worker | [API-манифест](./apps/api/pyproject.toml), [API-пакет](./apps/api/src/seo_optimus_api/__init__.py), [worker-манифест](./apps/worker/pyproject.toml), [worker-пакет](./apps/worker/src/seo_optimus_worker/__init__.py) |
| Общий backend | [pyproject.toml](./packages/backend/pyproject.toml), [Python-пакет](./packages/backend/src/seo_optimus_backend/__init__.py) |
| Contracts | [package.json](./packages/contracts/package.json), [README.md](./packages/contracts/README.md), [src/](./packages/contracts/src/), [schemas/](./packages/contracts/schemas/) |
| Инфраструктура / проверки / scripts | [infra/](./infra/), [tests/](./tests/), [scripts/](./scripts/) с README и placeholder-каталогами |
| Соглашения и документация | [.gitignore](./.gitignore), [.editorconfig](./.editorconfig), [README.md](./README.md); обновлены этот план и [TASKS.md](./TASKS.md) |

Проверки и результаты:

| Команда / проверка | Результат |
|---|---|
| `pnpm install --offline --ignore-scripts --no-lockfile` — первичная связка | PASS, exit 0; распознаны все 3 workspace-проекта, без внешних зависимостей приложения |
| Inline-проверка JSON и путей через `node --input-type=module` | PASS вне песочницы, exit 0: 3 приватных манифеста, уникальные имена, `workspace:*`, export метаданных contracts и 19 ожидаемых каталогов |
| `pnpm -r list --depth -1` | PASS: root, contracts и web найдены; Python-пакеты не ошибочно включены в pnpm workspace |
| `pnpm --filter @seo-optimus/web exec node …` | PASS: TypeScript-модуль импортирует метаданные локального contracts; выведено `@seo-optimus/contracts` |
| Inline `tomllib` / `ast` и source imports: `PYTHONPATH=packages/backend/src:apps/api/src:apps/worker/src python3 -B -` | PASS, exit 0: 3 TOML-манифеста, внутренние зависимости, editable inputs и Python-синтаксис корректны; импортированы исходники нужных локальных пакетов; API/worker используют общий backend |
| `pnpm install --offline --frozen-lockfile --ignore-scripts` | PASS, exit 0; сохраненный инструментом lockfile согласован, разрешение зависимостей не потребовалось |
| Команда Node.js из обновленного [README.md](./README.md), импорт `./apps/web/src/lib/workspace.ts` | PASS, exit 0; `@seo-optimus/contracts` разрешен без pnpm exec |

Ошибки, наблюдения и ограничения:

| Наблюдение | Действие / итог |
|---|---|
| Первичная inline-проверка Node внутри песочницы: `OpenSSL configuration error`, `Operation not permitted` при чтении `/System/Library/OpenSSL//openssl.cnf`, exit 1 | Повторена с разрешением вне песочницы, exit 0. Sandbox не ослаблялся; ограничение запуска системных инструментов сохраняется |
| pnpm exec автоматически создал lockfile, несмотря на `--no-lockfile` в отдельной предыдущей install-команде | Сохранен результат генератора: в нем пакетный менеджер и локальная связь web → contracts. Frozen/offline-проверка прошла; README приведен к фактическому состоянию. Это не lock всех будущих зависимостей приложения |
| Next.js/FastAPI/Celery, TypeScript compiler, Pydantic и linters еще не установлены | По границам плана зависимости/strict config относятся к шагу 3, серверные entrypoints — к шагу 5. Native TypeScript smoke не является typecheck |
| Python-пакеты проверены через исходные пути | Editable install, wheel build и dependency resolution в чистом окружении еще не выполнены; не засчитываются как пройденные |

Блокеров приемки шага 2 не осталось. Полные unit/integration/e2e/security/load/evals, lint/typecheck, миграции, запуск приложения и CI не проводились: их реализации пока нет. Новые тесты, имитирующие проверку бизнес-функций, не добавлялись. Live SEO/LLM/GSC/CMS-вызовы, секреты, платные операции и production-подключения отсутствуют. Следующий шаг — **3 раздела 4.1**, настройка зависимостей, lockfiles и строгих проверок.

### 4.5. Выполнение шага 3 — зависимости и строгие проверки

Дата: 27.11.2026. Исполнитель: Codex. Статус: **DONE для шага 3**; T00 — **IN_PROGRESS**. Шаги 4–9 и T01+ не начаты.

Реализованная приемка:

- Три Python-пакета объединены в uv workspace. Установлен uv 0.13.10, версия проверяется конфигурацией. Backend разрешается локально через workspace sources. [uv.lock](./uv.lock) фиксирует runtime/dev-зависимости и hashes; setuptools точно закреплен в трех build-system и общих build constraints. Editable install и сборка/импорт wheels с `py.typed` проверены.
- В [pnpm-lock.yaml](./pnpm-lock.yaml) закреплены JS/TS-зависимости; прямые версии точные, `strictPeerDependencies: true`. Совместимость проверена по актуальным metadata PyPI/npm, затем resolver и инструментами.
- Настроены ruff check/format, mypy strict с Pydantic plugin, pytest strict config/markers и warnings-as-errors. Общая `StrictModel` запрещает extra fields и implicit coercion; 7 синтетических тестов проверяют границы ввода. Ресурсные HTTP-схемы относятся к следующим задачам.
- Настроены TypeScript strict, noUncheckedIndexedAccess, exactOptionalPropertyTypes, проверки unused/returns/override, bundler resolution, erasable syntax и rewrite extensions; `skipLibCheck: false`. Typed ESLint использует strictTypeChecked. Scripts `lint`, `typecheck`, `build` работают; build компилирует текущий TS-каркас.
- Выбор Python tooling добавлен как A10 в [ARCHITECTURE.md](./ARCHITECTURE.md). Compose и серверные entrypoints не реализовывались.

Зафиксированные версии (проверены 27.11.2026):

| Область | Версии |
|---|---|
| Toolchain | CPython 3.15.2, Node.js 26.13.0, uv 0.13.10, pnpm 12.23.0 |
| Python runtime | Pydantic 2.14.4, FastAPI 0.165.0, Uvicorn 0.54.0, Celery 5.7.0 с Redis extra |
| Python dev/build | ruff 0.17.6, mypy 2.4.1, pytest 9.2.0, build 1.6.1, setuptools 84.2.1 |
| TS / lint | TypeScript 6.0.3, ESLint 10.15.0, typescript-eslint 8.74.0 |
| Web runtime | Next.js 16.4.6, React / React DOM 19.3.1 |

Проверено на macOS arm64, Python 3.15.2 и Node.js 26.13.0. Минимум Node в манифесте повышен до 24 по совместимости toolchain; точные проверенные версии записаны в [.node-version](./.node-version) и [.python-version](./.python-version). Python metadata допускают >=3.13,<3.16; другие Python/платформы в этом шаге не проверены.

Проверки и результаты:

| Команда / сценарий | Результат |
|---|---|
| `uv lock`; `uv sync --locked --all-packages` | PASS: разрешено 48 записей, установлены 45 пакетов для текущей платформы; локальные пакеты установлены editable |
| `uv lock --check` | PASS, манифесты и lockfile согласованы |
| `uv run --locked --all-packages ruff check .`; `ruff format --check .` | PASS; generated build/cache исключены, исходники проверяются |
| `uv run --locked --all-packages mypy` | PASS: no issues in 5 source files, strict и Pydantic plugin включены |
| `uv run --locked --all-packages pytest` | PASS: 7 passed, 0.09 s; синтетические проверки валидации |
| `pnpm lint`, `pnpm typecheck`, `pnpm build` | PASS, exit 0: typed ESLint без warnings, strict tsc, компиляция имеющихся TS-исходников |
| `UV_PROJECT_ENVIRONMENT=<новый каталог> uv sync --locked --offline --all-packages` | PASS: чистая venv, 45 пакетов из cache |
| `uv build --offline --all-packages --wheel …`; offline install трех wheels; `uv pip check --python …` | PASS: все 3 wheels собраны с `py.typed`, установлены; 45 зависимостей совместимы |
| Python `-I` в чистой venv | PASS: API/worker/backend импортированы из site-packages wheels; FastAPI/Celery/Uvicorn/Pydantic импортируются без запуска сервисов |
| `pnpm install --offline --frozen-lockfile --ignore-scripts` в новой копии workspace | PASS: 124 пакета из cache, downloaded 0; локальный contracts импортирован |
| Временный TS probe: `string = null` и небезопасное присваивание из JSON.parse | PASS отрицательной проверки: `pnpm typecheck` exit 1 с TS2322, `pnpm lint` exit 1 с no-unsafe-assignment; probe удален, положительные lint/typecheck повторно прошли |
| SHA-256 обоих lockfiles до/после проверки чистых окружений | PASS: содержимое не изменилось |

Чистые окружения и wheels создавались в игнорируемом cache `.cache/step3-fchu0n6d`; это промежуточные данные для локальной проверки. Setup и команды воспроизведения описаны в [README.md](./README.md).

Ошибки и наблюдения:

| Наблюдение | Решение / состояние |
|---|---|
| Latest TypeScript 7.0.2 выходит за peer-диапазон typescript-eslint 8.74.0 (`>=4.8.4 <6.1.0`) | Предотвращен конфликт: выбран совместимый TypeScript 6.0.3; peer checks сохранены |
| Дочерний uv sync предупредил о несовпадении унаследованного `VIRTUAL_ENV=.venv` и явно заданного `UV_PROJECT_ENVIRONMENT` | uv выбрал заданную чистую venv; успешная установка и импорт wheels из нее подтверждены |
| Негативный TS probe вызвал ошибки tsc/ESLint | Ожидаемое поведение проверок; временный файл удален, постоянные исходники проходят проверки |
| Первый общий патч статусов отклонен из-за несовпадения контекста в TASKS | Проверено, что файлы не изменились; патч применен повторно с точным контекстом, документы проверяются после изменения |

Измененные файлы: [pyproject.toml](./pyproject.toml), [uv.lock](./uv.lock), манифесты [API](./apps/api/pyproject.toml), [worker](./apps/worker/pyproject.toml), [backend](./packages/backend/pyproject.toml), их `py.typed`, [schemas.py](./packages/backend/src/seo_optimus_backend/schemas.py), [test_validation.py](./tests/unit/test_validation.py), [requirements.in](./requirements.in), [.python-version](./.python-version), [.node-version](./.node-version), [package.json](./package.json), [web package.json](./apps/web/package.json), [pnpm-workspace.yaml](./pnpm-workspace.yaml), [pnpm-lock.yaml](./pnpm-lock.yaml), [tsconfig.json](./tsconfig.json), [web tsconfig.json](./apps/web/tsconfig.json), [eslint.config.mjs](./eslint.config.mjs), [ARCHITECTURE.md](./ARCHITECTURE.md), [README.md](./README.md), [tests README](./tests/README.md), [scripts README](./scripts/README.md), этот план и [TASKS.md](./TASKS.md).

Официальные источники: [uv workspace](https://docs.astral.sh/uv/concepts/projects/workspaces/), [build constraints](https://docs.astral.sh/uv/reference/settings/#build-constraint-dependencies), [typed ESLint](https://typescript-eslint.io/getting-started/typed-linting/), [Pydantic config](https://docs.pydantic.dev/latest/api/config/). Metadata PyPI/npm дополнительно проверены непосредственно при выборе версий.

Блокеров шага 3 нет. Полная приемка T00, `make setup/dev/test`, CI, integration/e2e/security/load/evals, миграции, Next.js app build и запуск web/API/worker впереди. Live SEO/LLM/GSC API, CMS и платные задачи не запускались. Следующий шаг — **4 раздела 4.1**, локальный Compose.

### 4.6. Выполнение шага 4 — локальный Compose

Дата: 01.12.2026, Asia/Ho_Chi_Minh. Исполнитель: Codex. Статус: **DONE для шага 4**.
T00 остается **IN_PROGRESS**; шаги 5–9 не начаты. Read-only snapshot `.editorconfig`
из вложения не изменялся.

Реализованы [Compose](./infra/compose/compose.yaml), [Redis config](./infra/compose/redis.conf),
[Garage config](./infra/compose/garage.toml), [генератор локальных credentials](./scripts/init_local_infra.py)
и [integration smoke](./tests/integration/test_local_infra.py). Setup, запуск, остановка,
проверки и восстановление описаны в [infra README](./infra/README.md).

| Сервис | Наблюдаемая версия / закрепление | Результат |
|---|---|---|
| PostgreSQL + pgvector | PostgreSQL 17.12, pgvector 0.8.7; `0.8.7-pg17-bookworm`, manifest digest `b513c48566e4777cd3370451400000c78eda6a08131d68f4c31d4a76f27bd8fd` | healthy; SQL и vector distance 5 проверены; неверный password отклонен |
| Redis | `8.2.11-alpine`, manifest digest `da23c2478319ceb4903857d77a2fd7aa5137d9e9d4c8165dafbacedac6403e95` | healthy; authenticated PING; NOAUTH/WRONGPASS; AOF readback |
| Garage S3 | `v2.6.0`, manifest digest `4b5a318fc9fe2fbec5d3af590eeafe05d83492e6411266fa0b9e215c20264013` | healthy; private bucket; PUT/GET/DELETE и отказ anonymous/invalid signature |

Все образы проверены через `docker --context colima-seo-optimus buildx imagetools inspect`;
подтвержден linux/arm64, также опубликован amd64 (его запуск не проверялся).
Использован существующий Colima profile seo-optimus, Engine 29.5.2, Compose 5.8.0;
глобальный Docker context не менялся. Контейнеры оставлены запущенными.
Публичного DB/Redis/storage listener нет: фактические Engine bindings и macOS `lsof`
показали только `127.0.0.1:15432`, `127.0.0.1:16379`, `127.0.0.1:13900`.
Admin HTTP/website storage отключены, RPC loopback внутри контейнера, bucket private.

Credentials случайные, только локальные: игнорируемый `.data/compose`, каталог 0700,
файлы 0600. Повторный setup не меняет hashes; неполные файлы/права/symlinks отклоняются.
Postgres/Redis/RPC используют file secrets; Garage S3 env_file доступен Docker admin
в metadata и не считается production vault. Значения не печатались, их отсутствие
в service logs проверено автоматически. External provider credentials отсутствуют.
Для Redis включены AOF/fsync always/noeviction, для Garage — persistent metadata/data
и fsync, для всех сервисов — named volumes, health checks, RAM/CPU/log limits.

Проверки и команды (из корня, вне песочницы):

| Команда / проверка | Результат |
|---|---|
| `python3 scripts/init_local_infra.py` через рабочий Homebrew Python | PASS: credentials созданы; повторный запуск из integration test сохранил hashes и права |
| `docker --context colima-seo-optimus compose -f infra/compose/compose.yaml config --quiet` | PASS: синтаксис/конфигурация валидны, секреты не выводились |
| `docker --context colima-seo-optimus compose -f infra/compose/compose.yaml up -d --wait --wait-timeout 120` | PASS: три сервиса healthy |
| `DOCKER_CONTEXT=colima-seo-optimus RUN_LOCAL_INFRA_TESTS=1 RUN_LOCAL_INFRA_RECREATE=1 uv run --locked --all-packages pytest tests/integration/test_local_infra.py -v --tb=short` | PASS: первоначальные 6 checks, 6 passed за 7.76 s, включая пересоздание и сохранность SQL row/Redis key/S3 object; container IDs сменились, собственные fixtures удалены |
| После добавления проверки service logs: `DOCKER_CONTEXT=colima-seo-optimus RUN_LOCAL_INFRA_TESTS=1 uv run --locked --all-packages pytest tests/unit tests/integration/test_local_infra.py -v --tb=short` | PASS: 13 passed, 1 skipped за 0.98 s; skip относится к ранее пройденному recreate test без повторного opt-in. Итого каждый из 7 infra checks пройден в этой сессии |
| `uv run --locked --all-packages ruff check .`; `ruff format --check .` через uv | PASS после исправления двух E501; 7 Python files formatted |
| `uv run --locked --all-packages mypy`; отдельный mypy двух новых файлов | PASS: сначала 5 исходных + 2 новых файла; после расширения постоянного scope итоговый mypy прошел для всех 7 файлов |
| `lsof -nP -iTCP:15432 -iTCP:16379 -iTCP:13900 -sTCP:LISTEN` | PASS: все три слушателя macOS только на 127.0.0.1 |

Ошибки и решения:

| Наблюдение | Решение / состояние |
|---|---|
| Первый запуск системного `python3` в sandbox завершился ошибкой xcode-select; следующий Compose не нашел еще не созданный env_file | Генератор выполнен `/opt/homebrew/bin/python3` со штатным разрешением вне sandbox; config/up повторены успешно. Developer Tools не переустанавливались |
| `internal: true` дал healthy контейнеры, но фактические published ports отсутствовали; curl к S3 вернул connection refused | Выбрана отдельная bridge-сеть с явными loopback bindings. Только сеть/контейнеры пересозданы через down без удаления volumes. Engine mappings, host sockets и HTTP readback после исправления прошли |
| Ruff нашел две строки E501 после первого форматирования | Строки разделены, lint и format повторены успешно |
| Общий патч документации отклонен: два действия над одним infra README | Патч не применился; повторен как отдельные Update File с корректным контекстом |
| MinIO Community официально не поддерживается, репозиторий архивирован | Выбран поддерживаемый Garage по официальным docs, решение A11 добавлено в архитектуру |

Официальные источники проверены 01.12.2026:
[pgvector Docker](https://github.com/pgvector/pgvector#docker),
[Redis official image](https://hub.docker.com/_/redis),
[Garage quick start](https://garagehq.deuxfleurs.fr/documentation/quick-start/),
[Garage configuration](https://garagehq.deuxfleurs.fr/documentation/reference-manual/configuration/),
[MinIO notice](https://github.com/minio/minio),
[Compose secrets](https://docs.docker.com/reference/compose-file/secrets/),
[curl SigV4](https://curl.se/docs/manpage.html#--aws-sigv4).

Измененные файлы: три файла [compose/](./infra/compose/), [init_local_infra.py](./scripts/init_local_infra.py),
[test_local_infra.py](./tests/integration/test_local_infra.py), scope mypy в [pyproject.toml](./pyproject.toml),
[ARCHITECTURE.md](./ARCHITECTURE.md), [README.md](./README.md), [infra README](./infra/README.md),
[tests README](./tests/README.md), [scripts README](./scripts/README.md), этот план и [TASKS.md](./TASKS.md).
Зависимости/lockfiles не менялись. Runtime data и credentials игнорируются.

Блокеров шага 4 нет. Проверены локальные зависимости и границы их публикации;
это не полная security/tenant/backup приемка. Bootstrap postgres superuser предназначен
для оператора/smoke, не API/worker; отдельные app/migrate/backup roles и RLS впереди.
Миграции не создавались; extension smoke откатывается. Garage single-node не production HA,
не заявляется полная AWS S3 совместимость. Liveness/readiness приложений, очередь Celery,
Makefile, CI и полная T00 приемка не выполнялись. Следующий шаг — **5 раздела 4.1**.

### 4.7. Выполнение шага 5 — entrypoints, health и очередь

Дата: 01.12.2026, Asia/Ho_Chi_Minh. Исполнитель: Codex. Статус: **DONE для шага 5**;
T00 — **IN_PROGRESS**, шаги 6–9 не начаты. Read-only snapshot `.editorconfig` не изменялся.

Реализованы:

- [FastAPI entrypoint](./apps/api/src/seo_optimus_api/main.py): `/health/live` без I/O,
  `/health/ready` — SQL SELECT 1, Redis PING, authenticated S3 HEAD; parallel probes,
  timeout каждого 2 s, без cache, sanitized `up/down`, 200/503, server request ID.
- Общие [health adapters](./packages/backend/src/seo_optimus_backend/health.py) и
  [local bootstrap settings](./packages/backend/src/seo_optimus_backend/local.py).
  Адреса только loopback, credentials читаются локально, нет vendor API/user URL.
- [Probe setup](./scripts/init_local_probe.py): отдельный неадминистративный SQL login
  без SUPERUSER/BYPASSRLS/CREATEDB/CREATEROLE/REPLICATION. CREATE TABLE в public запрещен.
  Пароль в ignored `.data/runtime/postgres_password`, 0600; API не читает operator password.
  PUBLIC privileges, включая TEMP, не меняются; это не полная tenant DB policy.
- [Celery bootstrap app](./apps/worker/src/seo_optimus_worker/app.py),
  [entrypoint](./apps/worker/src/seo_optimus_worker/__main__.py),
  [worker health CLI](./apps/worker/src/seo_optimus_worker/health.py) и
  [queue check](./scripts/check_local_queue.py). Только synthetic UUID echo, queue bootstrap,
  JSON, task expires 15 s, receipt TTL 60 s, без publish retry. Успех требует результата
  реального worker, не только submit. Liveness — PID/process; readiness — control pong
  конкретного node и три зависимости. API readiness отдельно проверяет свои зависимости.
- [Next.js page](./apps/web/src/app/page.tsx), layout/CSS, web health routes,
  [health validation](./apps/web/src/lib/health.ts). Потеря API дает `unknown`, не ложный `up`;
  malformed/contradictory JSON/HTTP отклоняются, cache/redirects отключены. Это T00
  diagnostics без product metrics, auth или business jobs.

Решения и зависимости: для реальных SQL/S3 probes добавлены Psycopg[binary] 3.3.9,
Boto3 1.44.15, существующий Redis client 8.2.0 объявлен явно. Dev: boto3-stubs[s3]
1.44.15, celery-types 0.26.0, httpx2 2.17.0. SDK/stubs выбраны по registry metadata,
методы проверены на реальных локальных сервисах; psycopg binary wheel cp315 arm64 доступен.
Обновлен [uv.lock](./uv.lock), `uv pip check` подтвердил 60 совместимых installed packages.
JS dependencies не менялись; frozen offline install по pnpm-lock успешен.
Использован typescript-setup skill с учетом существующего workspace и Next bundler:
без переинициализации strict TS, Next noEmit/typegen/build, web lib ES2024 для declaration
PromiseWithResolvers, target ES2022 и skipLibCheck=false сохранены.

Проверки (macOS arm64, Python 3.15.2 / Node 26.13.0; команды из корня вне sandbox):

| Команда / проверка | Результат |
|---|---|
| `uv lock`; `uv sync --locked --all-packages` | PASS: locked runtime/dev dependencies установлены |
| `uv run --locked --all-packages python scripts/init_local_probe.py` | PASS: первая настройка и повторный запуск; пароль не ротируется, login SELECT 1 успешен |
| `uv run --locked --all-packages ruff check .`; `ruff format --check .` через uv | PASS, 17 Python files formatted |
| `uv run --locked --all-packages mypy` | PASS, 17 source files, strict + third-party stubs |
| `uv run --locked --all-packages pytest` | PASS, 15 unit за 0.67 s, без внешних сервисов |
| `uv run --locked --all-packages pytest tests/unit tests/integration` без flags | PASS: 15 passed, 14 skipped за 0.32 s; opt-in guards не запускают integration сеть/процессы |
| `pnpm install --offline --frozen-lockfile --ignore-scripts` | PASS, lockfile up to date, resolution skipped |
| `NEXT_TELEMETRY_DISABLED=1 pnpm typecheck`; `pnpm lint` | PASS: Next route types + strict tsc, ESLint без ослабления правил |
| `pnpm --filter @seo-optimus/web test` | PASS, 7 Node tests: success, 503, unavailable API, malformed data, contradictory status |
| `NEXT_TELEMETRY_DISABLED=1 pnpm build` | PASS, настоящий production Next build, routes `/`, `/health/live`, `/health/ready` |
| `DOCKER_CONTEXT=colima-seo-optimus RUN_LOCAL_RUNTIME_TESTS=1 RUN_LOCAL_RUNTIME_FAILURE_TESTS=1 uv run --locked --all-packages pytest tests/integration/test_local_runtime.py -v --tb=short` | PASS, 7 cases за 32.56 s: реальные процессы/HTTP/HTML, queue receipt, SQL role negative DDL, остановка/восстановление каждой зависимости, неуспешный queue check без worker |
| `DOCKER_CONTEXT=colima-seo-optimus RUN_LOCAL_INFRA_TESTS=1 uv run --locked --all-packages pytest tests/integration/test_local_infra.py -v --tb=short` | PASS: 6 passed, 1 skipped за 0.77 s; recreate уже пройден в шаге 4. Log check расширен на новый probe password |
| `uv pip check`; итоговый `docker --context colima-seo-optimus compose -f infra/compose/compose.yaml ps` | PASS: dependency compatibility; все три Compose сервиса healthy, только loopback ports |
| Integrated browser + production web/API | PASS: ready page; после остановки API — «не готова», API unavailable, остальные «не проверен». На ширине 375 px нет horizontal overflow, Tab фокусирует refresh link |

Runtime smoke управляет только собственными process groups и восстанавливает Compose
сервисы в finally. Логи в ignored `.cache/runtime-smoke-*`; отсутствие credentials
в runtime и service logs проверено. После smoke и browser-проверки временные приложения
остановлены, Compose оставлен healthy. Это HTTP smoke + ручная browser-проверка,
не полные Playwright/axe/business acceptance или CI.

Ошибки и решения:

| Наблюдение | Решение / состояние |
|---|---|
| Mypy: S3Client не имеет context-manager API; control ping может вернуть None | S3 client закрывается через try/finally + close, None обработан; strict mypy прошел |
| Next declarations: TS2304 PromiseWithResolvers с lib ES2022 | Web lib ES2024; target/strict/skipLibCheck не ослаблены; typecheck/build успешны |
| Starlette TestClient с httpx вызвал deprecation warning, warnings-as-errors остановил collection | По installed source и официальному PyPI выбран httpx2 2.17.0; lock обновлен, warning filter не менялся, 15 unit passed |
| ESLint: floating Node test promises и async mocks без await | Top-level await test и Promise.resolve/reject; ESLint прошел без отключения правил |
| Общий docs patch не нашел ожидаемый blank-line context API | Патч не применился; повторен меньшими Update File с точным контекстом |
| После browser-проверки SIGTERM дал exit 143, pnpm wrapper exit 1 | Ожидаемая остановка временных процессов; это не ошибка production build |

Контракты обновлены в [API.md](./API.md), [DATABASE.md](./DATABASE.md),
[ARCHITECTURE.md](./ARCHITECTURE.md). Команды — [README](./README.md),
условия smoke — [tests README](./tests/README.md). Также изменены API/worker package
docstrings, [Python manifest](./packages/backend/pyproject.toml), root pyproject/uv.lock,
[web manifest](./apps/web/package.json), [web tsconfig](./apps/web/tsconfig.json),
[Next config](./apps/web/next.config.mjs), ESLint/.gitignore для generated next-env,
[unit tests](./tests/unit/test_health.py), [Node tests](./apps/web/src/lib/health.test.ts),
[runtime tests](./tests/integration/test_local_runtime.py), infra log test и README,
scripts README, этот план и [TASKS.md](./TASKS.md). Бинарные outputs/credentials не включены.

Источники: [Next installation](https://nextjs.org/docs/app/getting-started/installation),
[Next TypeScript](https://nextjs.org/docs/app/api-reference/config/typescript),
[FastAPI testing](https://fastapi.tiangolo.com/advanced/testing-events/),
[Psycopg async](https://www.psycopg.org/psycopg3/docs/advanced/async.html),
[Celery Redis](https://docs.celeryq.dev/en/stable/getting-started/backends-and-brokers/redis.html),
[S3 HEAD bucket](https://docs.aws.amazon.com/boto3/latest/reference/services/s3/client/head_bucket.html),
[httpx2](https://github.com/pydantic/httpx2), official PyPI metadata. Starlette docs fetch
вернул 502; требование httpx2 дополнительно подтверждено установленным исходником.

Блокеров шага 5 нет. Полная конфигурация/fail-fast/env example — шаг 6; Alembic/schema,
app/migrate/backup roles, generated client — шаг 7/T01; durable jobs — T02.
Makefile/CI и полная T00 приемка не реализованы. Worker PID liveness только local dev;
он не заменяет supervisor/lease/heartbeat. Live SEO/LLM/GSC, CMS и платных вызовов не было.
Следующий шаг — **6 раздела 4.1**.

### 4.8. Выполнение шага 6 — конфигурация и безопасный env example

Дата: 01.12.2026 (Asia/Ho_Chi_Minh). Статус: **DONE для шага 6**.
T00 в целом — **IN_PROGRESS**. Выполнен только следующий шаг таблицы 4.1;
миграции, SDK, CI/Makefile и задачи T01+ не начинались.

Реализовано:

- [.env.example](./.env.example) с безопасными default ports, `local`, false paid/CMS
  flags, нулевым бюджетом и `LIVE_PROVIDER_TESTS=0`. Inline credentials отсутствуют;
  существующие credential files сохранены. `.env` остается необязательным.
- [Pydantic settings](./packages/backend/src/seo_optimus_backend/config.py) и
  [server-side web settings](./apps/web/src/lib/config.ts): typed immutable snapshots,
  process environment выше `.env`, fail-fast без вывода входных значений. Формат —
  ограниченные UTF-8 `KEY=value`, максимум 16 KiB; без shell, expansion, дубликатов,
  неизвестных keys, symlink и public env. Полный контракт — [README](./README.md#конфигурация).
- Пять различных портов 1024–65535; host всегда 127.0.0.1. DB/user/bucket и пути
  credentials фиксированы. API запускается через [module entrypoint](./apps/api/src/seo_optimus_api/__main__.py),
  web — через [wrapper](./apps/web/run-next.mjs); worker/probes и [Compose](./infra/compose/compose.yaml)
  используют те же параметры. `SEO_LOCAL_ROOT` — только абсолютный process override.
- Paid integrations/CMS writes/live providers и ненулевой бюджет отклоняются:
  включить несуществующий T03/P3 execution path через env нельзя. Внешние
  credentials, model IDs и цены не добавлялись; новые зависимости не понадобились.
- [Private-file readers](./packages/backend/src/seo_optimus_backend/local.py) проверяют
  format/size/permissions/symlinks; API не получает operator password. Структурная ошибка
  прерывает startup с `CONFIG_INVALID (values withheld)`; отсутствие/повреждение
  credential files отражается в readiness, сохраняя независимую liveness.
- [Offline preflight](./scripts/check_config.py) и `--check-secrets`, синтетические
  [Python](./tests/unit/test_config.py)/[Node](./apps/web/src/lib/config.test.ts) негативные cases.
  [Runtime smoke](./tests/integration/test_local_runtime.py) теперь использует API 18100
  и web 13100 вместо defaults: HTTP/SSR подтверждают реальную передачу конфигурации.
- Согласованы [API](./API.md), A12 в [ARCHITECTURE](./ARCHITECTURE.md),
  [SECURITY](./SECURITY.md), root/infra/scripts/tests README и [TASKS](./TASKS.md).
  Прикладная DB schema не менялась; Alembic fresh/upgrade относятся к шагу 7.

Проверки и наблюдаемые результаты (locked dependencies, вне sandbox):

| Проверка | Результат |
|---|---|
| `uv run --locked --all-packages ruff check .` / `ruff format --check .` | Passed; 21 Python files formatted |
| `uv run --locked --all-packages mypy` | Passed, 21 source files |
| `uv run --locked --all-packages pytest` | 54 passed, 0.58 s; включая отказ startup API/worker |
| `uv run --locked --all-packages pytest tests/unit tests/integration` без opt-in | 54 passed, 14 skipped, 0.48 s; default не вызывает сеть |
| `pnpm lint` / `NEXT_TELEMETRY_DISABLED=1 pnpm typecheck` | Passed, typed ESLint/strict TS/Next route typegen |
| `pnpm --filter @seo-optimus/web test` | 42 passed; 35 configuration + 7 health |
| `NEXT_TELEMETRY_DISABLED=1 pnpm build` | Passed, production Next build |
| `python scripts/check_config.py` / `--check-secrets` через locked uv | `CONFIG_VALID` / `CONFIG_AND_LOCAL_FILES_VALID`, exit 0, без значений |
| Web wrapper с synthetic invalid flags/public secret | exit 1, `CONFIG_INVALID`; synthetic value отсутствует в stderr; сервер не запускается |
| `RUN_LOCAL_INFRA_TESTS=1` с context colima-seo-optimus | 6 passed, 1 skipped, 0.77 s; ранее пройденный recreate не повторялся |
| `RUN_LOCAL_RUNTIME_TESTS=1 RUN_LOCAL_RUNTIME_FAILURE_TESTS=1` с тем же context | 7 passed, 32.07 s: порты 18100/13100, real receipt, denied DDL, отказы SQL/Redis/S3, recovery и остановленный worker |
| `docker compose … config --quiet`, `ps` после smoke | exit 0; postgres/redis/storage healthy |

В обеих opt-in командах: `DOCKER_CONTEXT=colima-seo-optimus uv run --locked
--all-packages pytest tests/integration/test_local_infra.py` либо
`tests/integration/test_local_runtime.py -v --tb=short`; полные flags — выше.
Runtime fixture завершила свои process groups; smoke проверил отсутствие local credentials
в runtime/service logs. Read-only attachment не редактировалось.

Ошибки и исправления:

1. Next дополняет `NodeJS.ProcessEnv` обязательным `NODE_ENV`, поэтому синтетические
   test maps не подходили для первоначального аргумента loader. Контракт аргумента
   уточнен до `Readonly<Record<string, string | undefined>>`; runtime validation сохранена.
2. Typed ESLint отклонил number в имени synthetic test через template expression.
   Добавлено явное `String(...)`; повторные lint/typecheck прошли без отключения правил.
3. Ruff исправил порядок новых импортов; formatter применен. Итоговые check/format/mypy
   успешны. Незакрытых ошибок шага 6 нет.

Ограничения: конфигурация только local bootstrap; production secrets/vault,
provider gateway/cost ledger/approval не реализованы. Изменение env требует restart.
CI, Alembic, generated client и полная приемка T00 впереди. No live SEO/LLM/GSC/CMS
или платных вызовов. Следующий шаг — **7 раздела 4.1**.

### 4.9. Выполнение шага 7 — Alembic и generated OpenAPI client

Дата: 02.12.2026 (Asia/Ho_Chi_Minh). Статус: **DONE для шага 7**.
T00 — **IN_PROGRESS**; шаги 8–9 и задачи T01+ не начинались.

Контракт и изменения:

- [Alembic environment](./infra/migrations/env.py), [config](./infra/migrations/alembic.ini),
  revision template и [0001_bootstrap](./infra/migrations/versions/0001_bootstrap.py).
  Реальная первая ревизия устанавливает pgcrypto/vector в public; единственная таблица —
  служебная `alembic_version`. Identity/jobs и product schema остаются T01/T02.
- [Local operator CLI](./scripts/migrate_local.py): offline `sql`, online `upgrade`,
  `current` с проверкой head и `check` для metadata drift. Fixed loopback/DB/user;
  credential file вместо URL/argv/config secrets, echo=false, hide_parameters,
  NullPool, transaction/advisory lock, lock timeout 5 s и statement timeout 30 s.
  Нет startup migrations в API/worker. CLI error — `MIGRATION_FAILED (details withheld)`.
- Bootstrap extensions могут требовать operator privileges. Только local CLI использует
  operator account; runtime остается probe role. Production app/migrate/backup principals
  и RLS не заявлены реализованными. Это явно описано в [DATABASE](./DATABASE.md),
  [SECURITY](./SECURITY.md) и [ARCHITECTURE](./ARCHITECTURE.md).
- Downgrade ниже bootstrap запрещен (`BOOTSTRAP_DOWNGRADE_UNSUPPORTED`): нельзя удалять
  extensions, которые могли существовать до миграции. Transaction rollback при сбое
  проверен; previous-version upgrade для первой ревизии — **N/A**, предыдущей нет.
  Иллюстративный SQL identity/pages в DATABASE явно отнесен к T01+, согласно границе шага 7.
- [FastAPI](./apps/api/src/seo_optimus_api/main.py) имеет stable operation IDs
  `healthLive`/`healthReady`; [offline exporter](./scripts/export_openapi.py) формирует
  canonical [OpenAPI JSON](./packages/contracts/schemas/openapi.json), только текущие
  health paths, включая 503. Сеть/credential reads/probes не нужны.
- [Generation runner](./scripts/openapi.mjs): `pnpm openapi`, `pnpm openapi:check`.
  [Generated types](./packages/contracts/src/schema.ts) +
  [typed fetch client](./packages/contracts/src/client.ts) используются в
  [web readiness](./apps/web/src/lib/health.ts). Remote JSON по-прежнему проходит runtime
  validation; timeout/no-store/redirect error сохранены, credentials omit, без retries.
  Check mode не перезаписывает JSON/types и дает exit 1 при drift.
- Закреплены Alembic 1.20.1 / SQLAlchemy 2.1.9 (Python dev), openapi-fetch 0.17.0
  (contracts runtime), openapi-typescript 7.13.0 (dev generator). Генератор требует
  TypeScript ^5.x: отдельный [tool workspace](./tools/openapi/package.json) с 5.9.3;
  приложения/contracts остаются на 6.0.3. Strict peer/TS/lint checks не отключались.
  Manifests, [uv.lock](./uv.lock), [pnpm-lock.yaml](./pnpm-lock.yaml), workspace и scope mypy согласованы.
- Тесты: [offline migration](./tests/unit/test_migrations.py),
  [OpenAPI](./tests/unit/test_openapi.py), [fresh DB migration](./tests/integration/test_local_migrations.py),
  [client](./packages/contracts/src/client.test.ts); root/contracts/infra/scripts/tests README,
  API/DATABASE/SECURITY/ARCHITECTURE и TASKS обновлены.

Проверки и наблюдаемые результаты (locked dependencies, macOS arm64):

| Команда / сценарий | Результат |
|---|---|
| `uv run --locked --all-packages ruff check .` / `ruff format --check .` | Passed; 29 Python files formatted |
| `uv run --locked --all-packages mypy` | Passed, 29 source files; migrations включены |
| `uv run --locked --all-packages pytest tests/unit tests/integration` без flags | 62 passed, 19 skipped, 1.25 s; network checks opt-in |
| `RUN_LOCAL_MIGRATION_TESTS=1 uv run --locked --all-packages pytest tests/integration/test_local_migrations.py -v --tb=short` | 5 passed, 0.41 s; UUID DB from template0, fresh/extensions/no product tables, repeat/preexisting OID, rollback/recovery, unknown revision и denied probe install |
| `python scripts/migrate_local.py upgrade/current/check` через locked uv | Dev DB на `0001_bootstrap (head)`; MIGRATION_OK; no new upgrade operations |
| `pnpm --filter @seo-optimus/contracts test` / `pnpm --filter @seo-optimus/web test` | 4 + 42 passed, synthetic fetch/config/health |
| `pnpm typecheck` / `pnpm lint` | Passed; contracts + web, strict TS/typed ESLint |
| `NEXT_TELEMETRY_DISABLED=1 pnpm build` | Passed, production Next build с generated client |
| `pnpm openapi` / `pnpm openapi:check` | Generated; повторная генерация/сравнение — OPENAPI_AND_CLIENT_CURRENT |
| Synthetic JSON drift unit / временный client drift probe | exit 1 / OPENAPI_DRIFT и OPENAPI_CLIENT_DRIFT; без перезаписи; исходный client восстановлен byte-for-byte, затем check прошел |
| `pnpm install --offline --frozen-lockfile --ignore-scripts` | Passed, 4 workspace projects; lockfile up to date, strict peers |
| `uv pip check` | 64 installed packages compatible |
| `DOCKER_CONTEXT=colima-seo-optimus RUN_LOCAL_RUNTIME_TESTS=1 RUN_LOCAL_RUNTIME_FAILURE_TESTS=1 uv run --locked --all-packages pytest tests/integration/test_local_runtime.py -v --tb=short` | 7 passed, 31.85 s; generated client SSR/ready, real queue, negative DDL, dependency loss/recovery, stopped worker |
| `DOCKER_CONTEXT=colima-seo-optimus RUN_LOCAL_INFRA_TESTS=1 uv run --locked --all-packages pytest tests/integration/test_local_infra.py -v --tb=short` | 6 passed, 1 skipped, 0.74 s; ранее пройденный recreate не повторялся |

Временные UUID-БД удалены fixture teardown; volumes и credentials сохранены.
Runtime process groups остановлены fixture; runtime/service log checks не нашли local
secret values. Production CMS/live SEO/LLM/GSC/paid calls не использовались.

Ошибки и исправления:

1. `uv`/`pnpm` внутри sandbox дали operation not permitted: выполнена штатная escalation.
2. Первая установка генератора в root отклонена strict peer check: TypeScript 6.0.3
   не удовлетворяет ^5.x. Генератор изолирован с 5.9.3, повторная frozen/offline установка
   и проверки прошли; root compiler не понижен, peer override не добавлялся.
3. Первые Python checks обнаружили длинные строки, module alias/pytest import errors
   для scripts и два mypy errors (`Config.stdout`, annotation SQL result).
   Добавлены scripts package marker и pytest pythonpath корня; stdout override удален,
   SQL result типизирован, imports/format исправлены. Итоговые strict checks успешны.
4. Первый migration integration run: 5 setup errors (connection refused) — Colima VM
   была остановлена. Запущен существующий профиль `seo-optimus` с activate=false и
   ssh-config=false; Compose healthy, глобальный Docker context не переключался.
   Startup warning о занятом DNS port 53 не помешал dev-сервисам и последующим smoke.
5. После восстановления PostgreSQL: 4 passed / 1 failed из-за deprecated Result.tuples()
   в SQLAlchemy 2.1. Использован текущий Row API; warnings-as-errors сохранены.
   Повторный migration run — 5 passed. Незакрытых ошибок шага 7 нет.

Ограничения: только bootstrap migration и operational SDK; tenant models/roles/RLS,
jobs, production migration principal и полноценные business contracts не реализованы.
CI/Makefile и полная приемка T00 остаются впереди. Следующий шаг — **8 раздела 4.1**.

Официальные источники, сверенные 02.12.2026:
[Alembic shared Connection](https://alembic.sqlalchemy.org/en/latest/cookbook.html#sharing-a-connection-across-one-or-more-programmatic-migration-commands),
[Alembic commands](https://alembic.sqlalchemy.org/en/latest/api/commands.html),
[SQLAlchemy engine](https://docs.sqlalchemy.org/en/21/core/engines.html),
[openapi-typescript CLI](https://openapi-ts.dev/cli),
[openapi-fetch](https://openapi-ts.dev/openapi-fetch/).

### 4.10. Выполнение шага 8 — Makefile, CI и эксплуатация dev

Дата: 02.12.2026 (Asia/Ho_Chi_Minh). Статус: **DONE для реализации шага 8**.
T00 — **IN_PROGRESS**. Шаг 9 не начат; remote CI green не заявляется.

Реализовано:

- [Makefile](./Makefile), совместимый с проверенным GNU Make 3.81: все 11 команд
  из AGENTS плюс infra-up/build/browser-install/check/openapi-check/help.
  Recipes останавливаются при ошибке; negative Make probes возвращают nonzero.
  `.NOTPARALLEL` предотвращает конкурирующие targets внутри одного Make invocation;
  отдельные dev/integration/e2e запуски нельзя выполнять одновременно.
- [Setup](./scripts/configure_local.py): locked installs, безопасный отсутствующий
  `.env` (0600), валидация и idempotent local credential setup. Существующие значения,
  credentials и volumes не перезаписываются; setup не запускает сервисы.
- [Dev supervisor](./scripts/dev.py): healthy Compose/probe setup, реальные API/worker/web,
  bounded readiness, queue smoke, свои process groups, private logs и secret check.
  Existing worker/занятые порты не захватываются. SIGINT/SIGTERM или child failure
  приводят к cleanup только собственных приложений; Compose сохраняется.
  Default context macOS — colima-seo-optimus, Linux — default, explicit override выше.
  Global Docker context не переключается. Миграция — отдельный `make migrate`.
- [CI workflow](./.github/workflows/ci.yml): push/PR/manual, ubuntu-24.04, jobs `checks`
  (`make setup`, `make check`) и `local-stack` (setup/Chromium/migrate/integration/e2e/cleanup).
  Полные action commit SHA сверены через official GitHub release refs 02.12.2026:
  checkout v7.0.1, setup-python v7.1.0, setup-node v7.2.0, setup-uv v10.4.1,
  pnpm/action-setup v6.1.1. Token contents:read, persist-credentials:false;
  provider credentials, secret/log uploads и публикация отсутствуют.
- Playwright **1.65.1**, опубликованный 13.11.2026, закреплен в manifest/lockfile.
  [Browser smoke](./tests/e2e/bootstrap.spec.ts): real ready/dependencies, refresh,
  keyboard focus, 1440/375 без overflow/page errors, external subresources blocked.
  Retries=0, reuseExistingServer=false; свои API/web на 18100/13100.
  [Teardown observer](./scripts/check_local_stopped.py) обязателен в Make target:
  worker/порты должны быть остановлены, иначе target fails даже при успешных UI assertions.
- [Bootstrap security](./tests/security/test_bootstrap_security.py): synthetic config
  rejection, secret/exception/request-ID nonreflection. [Deterministic load](./tests/load/test_bootstrap_load.py):
  100 ready + 100 failed concurrent reports и recovery, 402 probe calls, semaphore=8,
  без network/throughput/SLO claims. Это ограниченный T00 scope, не полная NFR/security приемка.
- [Commands unit](./tests/unit/test_local_commands.py): safe env preservation/symlink guard,
  real Make failure propagation, descendant cleanup после leader exit, repeated SIGTERM regression.
- Next dev/build используют разные strict type includes через [Next config](./apps/web/next.config.mjs),
  [dev tsconfig](./apps/web/tsconfig.dev.json) и [production tsconfig](./apps/web/tsconfig.json).
  Source strictness/skipLibCheck=false/production type checking сохранены.
- Обновлены root/infra/scripts/tests README (setup, commands, CI limits и troubleshooting),
  [ARCHITECTURE](./ARCHITECTURE.md), package/lock, mypy/typecheck scope и TASKS.
  Для local workflow validation установлен Homebrew actionlint 1.7.12
  (зависимости shellcheck 0.11.0, gmp 6.3.0); app runtime их не использует.

Проверки и результаты:

| Команда / сценарий | Наблюдаемый результат |
|---|---|
| `make setup` | Locked Python/JS install и LOCAL_CONFIG_READY; существующие credentials сохранены |
| Повторный `make setup` + SHA snapshots и post-e2e PID/port audit | SETUP_IDEMPOTENT; CONFIG_AND_CREDENTIALS_UNCHANGED; OWNED_APPS_STOPPED |
| `make dev DEV_ARGS=--smoke` | DEV_READY, реальный QUEUE_ROUNDTRIP_OK, DEV_SMOKE_OK; свои приложения остановлены |
| `make migrate` | MIGRATION_OK на существующей локальной bootstrap DB |
| `make openapi` | Generated JSON/types + OPENAPI_AND_CLIENT_CURRENT; CI использует compare-only |
| `make check` | Exit 0: Ruff check/format (35 files), typed ESLint, strict mypy (35), TS contracts/web/e2e, production Next build, drift |
| `make test` в составе check | 68 Python unit passed (1.65 s); 4 contracts + 42 web Node cases passed |
| `make test-security` / `make test-load` в составе check | 4 passed (0.20 s) / 1 passed (0.14 s) |
| `make test-integration` | 18 passed, 1 skipped, 32.80 s; 6 infra + 5 fresh migration + 7 runtime с dependency stop/recovery; recreate отдельно opt-in |
| `make browser-install` / `make test-e2e` | Chromium установлен; 2 passed (2.8 s), затем LOCAL_APPS_STOPPED; реальный local stack |
| `actionlint .github/workflows/ci.yml` | Exit 0, без diagnostics; Homebrew 1.7.12 + shellcheck |
| Negative Make probes (`UV=false` / `PNPM=false`) | Nonzero target exit, без маскирования ошибки |

Git/remote отсутствуют: workflow не отправлялся в GitHub, remote CI и Linux runner
еще не проверены. Локальные commands/actionlint не являются доказательством CI green.
Это обязательный оставшийся gate шага 9/T00; T01 не начинается.

Ошибки и исправления:

1. Ruff выявил длинные строки/import formatting; исправлены без отключения правил.
2. pnpm предложил age-exceptions для свежего Playwright 1.65.2 (01.12.2026).
   Выбран зрелый 1.65.1; автоматически добавленные minimumReleaseAgeExclude удалены,
   strict peer/supply-chain policies сохранены. Не обновлялись Python runtime dependencies.
3. Реальный порядок dev → production build дал duplicate `LayoutProps`: одновременно
   включались `.next/dev/types` и `.next/types`. Разделены tsconfig по Next phase;
   повторные dev smoke → production/integration успешно прошли. Cache не удалялся,
   skipLibCheck/ignoreBuildErrors не включались.
4. Первый Playwright запуск трактовал config как CommonJS: import.meta syntax error.
   Добавлена локальная ESM boundary [package marker](./tests/e2e/package.json), пути
   с пробелами декодируются fileURLToPath. Browser tests затем прошли.
5. Post-e2e audit обнаружил оставшиеся собственные API/worker: повторный SIGTERM от
   wrapper/process group прерывал cleanup. После проверки module/PID/group остановлены
   только эти процессы. Handler теперь игнорирует повторные сигналы во время cleanup;
   Playwright запускает locked Python через shell exec. Добавлены regression unit и
   обязательный observer после browser suite. Итоговый e2e: 2 passed + LOCAL_APPS_STOPPED.
6. Nonfatal Node warning NO_COLOR/FORCE_COLOR от inherited test environment не влияет
   на assertions. Незакрытых функциональных ошибок шага 8 нет; remote CI не выполнялся.

Ограничения: POSIX/macOS local verification; Linux CI пока только конфигурация.
Bootstrap security/load/browser smoke не заменяют tenant/SSRF/CMS/full axe/business
acceptance. Volumes/credentials сохранены, live providers/CMS/paid calls не вызывались.
Следующий шаг — **9 раздела 4.1**, окончательная приемка T00 и фактический CI run.

Сверены официальные источники:
[GitHub secure workflows](https://docs.github.com/en/actions/reference/security/secure-use),
[Playwright webServer](https://playwright.dev/docs/test-webserver),
[Playwright CI](https://playwright.dev/docs/ci),
[Next TypeScript config](https://nextjs.org/docs/app/api-reference/config/next-config-js/typescript),
[Next typegen phase](https://nextjs.org/docs/app/api-reference/cli/next).

### 4.11. Выполнение шага 9 — итоговая приемка T00

Дата: 02.12.2026. Исполнитель: Codex. Исторический результат первого запуска шага 9; последующее закрытие blocker — в 4.12. Локальная часть приемки пройдена.
Статус шага 9 и T00: **BLOCKED** — требуется целевой GitHub-репозиторий
и фактический зеленый CI. Обязательное условие не ослаблено; T01 не начат.

Приемка выполнена на macOS arm64, Python 3.15.2, Node 26.13.0; инфраструктура
linux/arm64 в существующем context `colima-seo-optimus`. Live SEO/LLM/GSC/CMS
и платные вызовы не выполнялись, бюджет остается нулевым.

| Gate / команда | Результат 02.12.2026 |
|---|---|
| `make setup` | Exit 0, locked deps, существующие local credentials сохранены |
| Чистый source snapshot → `make setup` и `make check` | Exit 0; новая .venv (64 пакета), новый node_modules (158 пакетов), 120 исходных файлов по gitignore; без копирования .env/.data/caches/build outputs. Проверка до исправления preflight; зависимости после нее не менялись |
| Проверка исходников и сохранности конфигурации | Значения локальных credential files отсутствуют в source snapshot; hashes исходных .env/.data до/после проверки совпали. Временная копия удалена |
| `uv run --locked --all-packages python -m scripts.check_config --check-secrets` | CONFIG_AND_LOCAL_FILES_VALID |
| `make check` после изменения preflight | Exit 0: Ruff/format, mypy 35 files, typed ESLint, strict TS contracts/web/e2e, production build, OPENAPI_AND_CLIENT_CURRENT |
| Unit / Node / security / load в составе check | 68 passed (1.78 s) / 46 passed / 4 passed (0.20 s) / 1 passed (0.13 s); синтетика, bootstrap scope |
| `RUN_LOCAL_INFRA_RECREATE=1 make test-integration` после исправления | **20 passed, 0 skipped, 41.87 s**: 7 infra с recreate/readback, 5 migrations, 8 runtime/preflight с failure/recovery |
| `make test-e2e` непосредственно после integration | **2 passed (2.8 s)**, Chromium 1440/375, затем обязательный LOCAL_APPS_STOPPED |
| `make dev DEV_ARGS=--smoke` | DEV_READY, QUEUE_ROUNDTRIP_OK с реальным worker, DEV_SMOKE_OK; свои apps остановлены |
| `make migrate` | MIGRATION_OK; fresh/rollback/preexisting extensions/unknown revision/denied probe дополнительно проверены migration integration cases |
| Upgrade с предыдущей ревизии | N/A: существует только первая 0001_bootstrap; повторный upgrade идемпотентен |
| `actionlint .github/workflows/ci.yml` | Exit 0; фактического Linux/GitHub CI run нет |
| Финальный аудит после всех правок | Ruff check/format двух измененных Python files и mypy 35 files — exit 0; relative doc links valid; worker и порты 18000/13000/18100/13100 свободны; postgres/redis/storage healthy |
| Удаленный CI | **НЕ ПРОЙДЕН**: нет подтвержденного remote, run URL и проверенного commit SHA |

Исправление и журнал ошибок:

1. Первый итоговый integration run прошел (19 passed, 40.30 s), но последующий
   e2e не запустил supervisor: DEV_FAILED/exit 1 до появления новых app logs.
   После сбоя worker/четыре app-порта проверены: оставшихся apps нет.
2. Изолированный loopback reproduction выявил дефект bind preflight:
   после active close соединения обычный bind дает EADDRINUSE из-за TIME_WAIT,
   а bind с SO_REUSEADDR успешен. Это согласуется с исходным сбоем;
   исходный raw errno не логировался, поэтому его точная причина не подтверждена.
3. [Supervisor](./scripts/dev.py) теперь проверяет порты через SO_REUSEADDR
   и возвращает стабильный DEV_PORT_UNAVAILABLE при отказе bind. Действующий
   listener по-прежнему блокирует запуск. [Runtime tests](./tests/integration/test_local_runtime.py)
   используют тот же preflight; новый реальный TCP regression проверяет отказ
   для активного listener и немедленный перезапуск после active close.
   Полный повтор integration → e2e после исправления успешен, retries=0.
4. В чистой копии uv предупреждал о несовпадении inherited VIRTUAL_ENV;
   явно выбрал новую project .venv, не исходное окружение. Проверка успешна.
   Nonfatal NO_COLOR/FORCE_COLOR warning Chromium runner сохраняется.

CI blocker и точное условие завершения:

- Через подключенный GitHub проверен список доступных репозиториев и содержимое
  [appleman9709/seo-soft](https://github.com/appleman9709/seo-soft): публичный,
  на default branch только .gitkeep. Это кандидат, а не подтвержденный remote.
- Пользователю задан вопрос о целевом репозитории. Ответ пока отсутствует;
  публикация исходников, Git init/remote и GitHub writes не выполнялись.
- После выбора репозитория подготовить проверяемую ветку/commit с исходниками
  без ignored config/credentials/artifacts; для публичного размещения получить
  подтверждение публикации, если оно не дано в ответе. Запустить имеющийся
  [workflow](./.github/workflows/ci.yml), устранить реальные ошибки Linux runner,
  записать commit SHA, run URL и результаты обоих jobs (`checks`, `local-stack`).
  Только после зеленого run перевести шаг 9/T00 в DONE; затем следующий ID — T01.

Изменены: [dev supervisor](./scripts/dev.py), [runtime integration tests](./tests/integration/test_local_runtime.py),
[README](./README.md), [architecture](./ARCHITECTURE.md), [tests README](./tests/README.md),
этот план и [TASKS.md](./TASKS.md). Lockfiles, зависимости, API/schema/client и
миграции не менялись. Bootstrap smoke не заменяет будущую tenant/SSRF/CMS/axe/SLO приемку.

### 4.12. Завершение шага 9 — GitHub CI

Дата: 02.12.2026. Пользователь выбрал [appleman9709/seo-soft](https://github.com/appleman9709/seo-soft)
и явно разрешил публичное размещение кода. Итог: **шаг 9 и T00 DONE** после зеленого CI.
В начале запуска T00 вернулся в IN_PROGRESS. Результаты 4.11 сохраняют историю
предыдущего запуска, где согласованного remote еще не было.

Локальный Git и origin созданы; история main прочитана без изменения исходников.
Исходный main: b7796b1ddbbfb201d12d99033b9962eaee438f10, единственный файл .gitkeep.
Публикуется отдельная ветка `codex/t00-bootstrap` с сохранением исходного main;
локальные config/credentials/build/cache исключаются по gitignore и проверяются
до передачи GitHub. Результат CI еще не подтвержден; DONE не заявляется.

Опубликован bootstrap commit `1c830ef335c4f02b6aa7977ab41a35a4304c9ec1`,
открыт [PR #23](https://github.com/appleman9709/seo-soft/pull/23).
[Первый run](https://github.com/appleman9709/seo-soft/actions/runs/46901171880):
`checks` SUCCESS (68 unit, 46 Node, 4 security, 1 load, strict checks/build/drift),
`local-stack` FAILURE на `make infra-up`: Redis unhealthy. Миграция/runtime/e2e
не выполнялись. Лог не содержал raw Redis startup cause; native Linux permissions
для host-owned 0600 ACL после drop UID определены как вероятная причина.

Добавлен private tmpfs ACL bootstrap с сохранением host permissions и официального
privilege drop; новый integration case проверяет owner/mode/readability при
сброшенных capabilities. Локально после исправления: **21 passed, 0 skipped,
40.66 s**, включая recreate/readback. Ruff нового test и shellcheck entrypoint passed.
В CI установка Chromium перенесена после integration; при отказе добавлен хвост
service logs с маскированием generated credentials/ACL hashes. Повтор CI впереди.

[Повторный run](https://github.com/appleman9709/seo-soft/actions/runs/46904428214)
для `c0ad6c0e543bff37d53de1830a6e606b67b202e1`: `checks` SUCCESS, Redis healthy,
`local-stack` FAILURE на Garage. Sanitized diagnostics подтвердили `Permission denied
(os error 13)` при чтении host-owned RPC secret с cap_drop ALL. Garage поддерживает
GARAGE_RPC_SECRET согласно [официальной документации](https://github.com/deuxfleurs-org/garage/blob/main-v2/doc/book/reference-manual/configuration.md).
Setup теперь производит отдельный игнорируемый 0600 env-файл из существующего RPC key;
он не меняет исходные credentials/volumes. Недопустимые source/target/symlink/permissions
и несовпадение отклоняются; добавлено 6 синтетических unit cases. Cap_drop ALL и
read-only filesystem сохранены, никаких дополнительных capabilities не выдано.
Локальный `make setup` и `make check` прошли: **74 unit (1.72 s)**, 46 Node,
4 security (0.20 s), 1 load (0.14 s), strict checks/build/drift. Повтор CI впереди.
После изменения Garage локальный integration с recreate/readback: **21 passed,
0 skipped, 39.98 s**; исходный RPC key и данные существующих volumes сохранены.

Итоговое acceptance evidence, 02.12.2026:

| Gate | Фактический результат |
|---|---|
| Проверенный code commit | [b3d29e8f0fffd5c2e8e6de7bd9539deba7d4197e](https://github.com/appleman9709/seo-soft/commit/b3d29e8f0fffd5c2e8e6de7bd9539deba7d4197e) |
| GitHub CI | [run 46905902356](https://github.com/appleman9709/seo-soft/actions/runs/46905902356), pull_request, completed/success, 02.12.2026 14:46:55 UTC; head_sha совпадает с code commit |
| `checks` | SUCCESS, job 143547863966: clean locked setup, Ruff/format, mypy 35 files, ESLint/strict TS, **74 unit (6.39 s)**, **46 Node**, **4 security (0.50 s)**, **1 load (0.34 s)**, OPENAPI_AND_CLIENT_CURRENT, production build |
| `local-stack` | SUCCESS, job 143548793000: три сервиса healthy, MIGRATION_OK, **20 integration passed + 1 skipped (36.28 s)**, **2 Chromium e2e passed (5.4 s)**, LOCAL_APPS_STOPPED, Compose cleanup SUCCESS |
| Единственный CI skip | Recreate требует RUN_LOCAL_INFRA_RECREATE=1. Он отдельно пройден локально вместе со всеми остальными cases: **21 passed, 0 skipped (39.98 s)**; это не непроверенная приемка |
| Миграции | Fresh UUID DB, repeat/preexisting extensions/rollback recovery/unknown revision/denied probe прошли; upgrade previous N/A для первой ревизии |
| Сохранность конфигурации | Повторный setup после Linux-исправлений: SETUP_IDEMPOTENT; SHA snapshots .env и всех исходных/производных credentials совпали, CONFIG_AND_CREDENTIALS_UNCHANGED |
| Публикация | [PR #23](https://github.com/appleman9709/seo-soft/pull/23), codex/t00-bootstrap → main; Git initialized, origin/tracking настроены. Main сохранен, merge не выполнялся |

Обе ошибки Linux CI исправлены и закрыты успешным полным run. Правила проверок,
host file permissions, Garage cap_drop ALL/read-only, feature flags и нулевой бюджет
не ослаблялись. В публичный Git не включены .env, .data, node_modules, caches,
build output или credential values; исходные lockfiles/dependency versions/API/client/DB
schema не менялись. Диагностические service logs маскируют сгенерированные secrets.

Изменения текущего продолжения: [Compose](./infra/compose/compose.yaml),
[Redis config](./infra/compose/redis.conf)/[entrypoint](./infra/compose/redis-entrypoint.sh),
[Garage config](./infra/compose/garage.toml), [bootstrap](./scripts/init_local_infra.py),
[unit](./tests/unit/test_local_commands.py)/[infra regression](./tests/integration/test_local_infra.py),
[workflow](./.github/workflows/ci.yml), README/infra/scripts/tests docs,
[SECURITY](./SECURITY.md), [ARCHITECTURE](./ARCHITECTURE.md), этот план и [TASKS](./TASKS.md).
После code acceptance обновляется только документация, без изменения runtime/contracts.
Следующий ID — **T01**; он не начат в этом запуске. Полные product/tenant/SSRF/CMS/axe/SLO
gates остаются в своих задачах и не засчитываются как выполненные bootstrap smoke.

### 4.13. T01 — auth и tenant boundaries

Дата: 07.12.2026. Исполнитель: Codex. **Статус: DONE** — локальная приемка и оба
jobs remote CI успешны. T02 не начат.

**Реализация:** уточнены [API](./API.md), [DATABASE](./DATABASE.md) и [SECURITY](./SECURITY.md).
Typed SQLAlchemy identity models, migration 0002 и composite FK; восемь таблиц с
ENABLE/FORCE RLS. Неадминистративный runtime login, NOLOGIN app/migrate/backup groups,
transaction-local scope, permission sets, повторная проверка worker и pool reuse.
Pinned RS256 OIDC validator проверяет issuer/audience/signature/exp/iat/sub;
production provider не подключен. Mock owner/colleague включается только явным
SEO_DEV_AUTH_ENABLED=true (default false), key в private ignored file. User identity
issuer+sub без email/PII. CRUD workspace/project/domain/market, role/assignment/revocation,
settings/budgets, bounded cursor 50/max 200, If-Match + row lock, sanitized errors и
атомарный append-only audit. DNS TXT proof с timeout/results/cooldown; edit сбрасывает proof.
Generated OpenAPI/client обновлены; Next /login и /workspaces: RU/EN, create/select,
URL scope, реальные settings/domains/markets, empty/error и owner-only admin forms.
BFF cookie HttpOnly/SameSite=Strict, Origin check; без localStorage.

| Финальная локальная проверка | Результат |
|---|---|
| `make check` | PASS: Ruff/format, mypy 46 files, typed ESLint/strict TS, 95 Python unit (2.41 s), 49 Node, 4 bootstrap security, 1 deterministic load, build и schema/client drift |
| `RUN_LOCAL_INFRA_RECREATE=1 make test-integration` | **25 passed / 0 skipped, 40.81 s**: infra recreate/readback, fresh/0001→0002 migration, rollback/recovery, schema drift, API/worker/DB boundaries |
| Focused tenant suite | 4 scenarios; assignment removal/revocation, permission sets, missing scope/pool reuse, scoped CRUD, proof reset/mismatch; composite FK SQLSTATE 23503 отдельно под operator |
| `make test-e2e` | **6 passed, 6.9 s**: bootstrap + identity на 1440/768/375, cookie/create/switch/reload/RU-EN/foreign project, отдельный regression с 51 workspace + 51 project за первой cursor page, **LOCAL_APPS_STOPPED** |
| Repeated setup + migration | LOCAL_IDENTITY_READY, existing credentials preserved, MIGRATION_OK; runtime login не владеет таблицами/DDL, группы без опасных flags/inherited roles |
| Remote CI | [Run 47765158818](https://github.com/appleman9709/seo-soft/actions/runs/47765158818), completed/success; checks + local-stack SUCCESS на code SHA e2eb0722208b5927742d435671aee62a7e596c15 |

**Ошибки и исправления:**

| Наблюдение | Исправление / результат |
|---|---|
| Sandbox xcode-select error; Colima остановлен | Штатное разрешение toolchain вне sandbox, запуск существующего профиля. Developer Tools не переустанавливались; глобальный Docker context остается default |
| Старые tests ожидали head 0001 и только health paths | Исторический bootstrap test привязан к 0001, добавлены identity SQL/schema/auth assertions; проверки не отключены |
| Первый owner membership INSERT нарушал RLS | Явное owner read policy устранило зависимость от создаваемой тем же statement строки; cross-tenant tests passed |
| Два Python modules test_identity конфликтовали | Integration переименован в test_tenant_isolation; strict mypy сохранен |
| exactOptionalPropertyTypes отклонил cursor: undefined | Отсутствующее query field не передается, strict setting сохранен |
| Chromium: select label timeout, stale URL после redirect, cleanup маскировал timeout | Role-based combobox locator, URL waits, bounded locator timeout, afterEach cleanup; два полных повтора 5/5 PASS |
| Разовый PermissionError в прежнем process-group unit | Последующие полные повторы прошли без изменения supervisor/ослабления теста; причина первого errno не установлена |
| Новый FK test использовал нетипизированный Table.insert | Typed insert(Model), финальный mypy и runtime FK test passed |
| Разрешенный deep link за первой страницей selector считался недоступным | Direct scoped workspace GET и добавление текущего selection; отдельный 51/51 browser regression passed |
| Новый browser fixture использовал toSorted вне ES2022 test lib | Copy + sort, без изменения target/lib или ослабления TS/ESLint |

**Файлы:** [identity backend](./packages/backend/src/seo_optimus_backend/identity/),
[API router](./apps/api/src/seo_optimus_api/identity.py)/[app](./apps/api/src/seo_optimus_api/main.py),
[migration + SQL snapshots](./infra/migrations/versions/), [Alembic](./infra/migrations/env.py),
[role bootstrap](./scripts/init_local_identity.py)/[supervisor](./scripts/dev.py),
config/local adapters, backend manifest/uv.lock, .env.example и Makefile;
[login](./apps/web/src/app/login/), [workspace UI/actions](./apps/web/src/app/workspaces/),
web identity/copy/config/tests/CSS/home; [contracts](./packages/contracts/),
unit/integration/e2e suites и config tests; README/tests README,
API/DATABASE/SECURITY/ARCHITECTURE/DESIGN, Plan/TASKS.

**Границы:** production issuer/login/MFA/key rotation, TLS Secure cookies и production
migration principal требуют staging acceptance. Secure=false — только HTTP loopback;
production environment запрещен config. Backup group не заменяет restore drill.
Full UI shell/axe/SSRF/storage/jobs/CMS — T02/T04/T05+. Новые deps обоснованы:
PyJWT[crypto] 2.15.1 вместо собственной JWT-криптографии; dnspython 2.9.2 для bounded TXT,
SQLAlchemy 2.1.9 теперь runtime. Official library docs проверены 07.12.2026 (ARCHITECTURE).
Live SEO/LLM/GSC/CMS, paid calls, production и live DNS/site verification не выполнялись;
tests используют synthetic resolver. Поставка — [draft PR #24](https://github.com/appleman9709/seo-soft/pull/24),
ветка codex/t01-auth-tenant-boundaries поверх T00, без merge. **Следующий ID — T02.**

**Remote acceptance:** [code commit e2eb072](https://github.com/appleman9709/seo-soft/commit/e2eb0722208b5927742d435671aee62a7e596c15).
CI checks: 95 unit (7.70 s), 49 Node, 4 security (0.79 s), 1 load (0.38 s),
lint/format/mypy 46/strict TS/build/drift passed. Local-stack: MIGRATION_OK,
**24 integration passed / 1 explicit recreate skip, 45.87 s**; skip закрыт локальным
RUN_LOCAL_INFRA_RECREATE=1 (25/0). Chromium **6 passed, 13.1 s**, LOCAL_APPS_STOPPED,
service cleanup SUCCESS. Локальные fixtures первого failed browser run (3 пространства)
также отключены scoped repository cleanup; текущие browser fixtures закрывает afterEach.
После code acceptance меняется только итоговая документация; обязательные gates не ослаблены.

### 4.14. T02 — durable job engine

Дата: 07.12.2026. Статус: **DONE**: локальная/remote приемка PASS, включая
regression для изменения расписания с прежним окном.
Повторные local lint/typecheck/build/integration PASS: 29 passed + 1 recreate skip,
39.11 s; recreate ранее отдельно PASS. Финальный remote CI также PASS.

Срез: PostgreSQL jobs/steps/events/outbox/schedules, migration 0003 с forced RLS,
canonical idempotency и pending quota, сохраненные actor/project, worker permission
recheck, lease/heartbeat/token fencing, reaper с bounded recovery, cooperative cancel,
linked retry с запретом unknown outcome, finite SSE replay/JSON poll, interval scheduler.
Единственный handler — явно synthetic system.checkpoint; внешние/платные/CMS вызовы
отсутствуют. Control login имеет только bounded opaque discovery/revocation functions.
Cron/calendar DST отложены явно; timezone используется для отображения UTC cadence.
Контракты согласованы в API/DATABASE/ARCHITECTURE/SECURITY; UI drawer остается T04.

Реализованная приемка:

- [Модели/сервис/runtime](./packages/backend/src/seo_optimus_backend/jobs/): atomic
  enqueue/event/outbox, pending cap 20, canonical UUID key/hash, saved actor scope,
  row locks, token fencing, bounded SQL statement/lock timeout (не общий deadline),
  heartbeat/checkpoints, lost-message redrive, retry_wait 2/4/8 s, recovery exhaustion.
- [API](./apps/api/src/seo_optimus_api/jobs.py): 202 + Location, bounded list/snapshot,
  cancel, linked retry, unknown-outcome guard, SSE sequence/reconnect и JSON polling;
  typed interval schedules с If-Match, UTC cadence, coalesced missed windows.
- [Миграция](./infra/migrations/versions/0003_jobs.py): пять таблиц, composite FK,
  FORCE RLS, append-only events, restricted control discovery/revocation cleanup.
  [Local setup](./scripts/init_local_identity.py) сохраняет существующие credentials,
  создает отдельный private control password и проверяет оба непривилегированных login.
- [Worker](./apps/worker/src/seo_optimus_worker/): Celery IDs only, late ack,
  bounded synthetic batches, restartable outbox/reaper/scheduler control loop;
  SQL/Redis exceptions не выводят raw credentials/payload.
- [Контракты](./packages/contracts/) regenerated; API/DATABASE/ARCHITECTURE/SECURITY/
  README согласованы. [Makefile](./Makefile) мигрирует локальную схему перед integration.

| Проверка | Результат 07.12.2026 |
|---|---|
| `make infra-up migrate openapi` | PASS; migration 0003, schema/client generated + drift check |
| `make lint typecheck test` | PASS; ruff/format/ESLint, mypy 54 files, strict TS; 110 Python unit + 49 Node |
| `make test-security test-load` | PASS; 4 bootstrap security + 1 deterministic bootstrap load |
| `RUN_LOCAL_INFRA_RECREATE=1 make test-integration` | PASS; 30 tests, 45.89 s, без skips, recreate/readback |
| `make test-e2e` | PASS; 6 Chromium, 7.0 s, LOCAL_APPS_STOPPED |
| Fresh/0002→0003 upgrade, repeat upgrade, Alembic check | PASS в disposable UUID DB; сохранен user из предыдущей schema и preexisting value |
| Crash/duplicates/reconnect/cancel/roles/control | PASS в integration: abrupt subprocess exit после commit lease, resume с checkpoint, stale token rejected, publish/commit gap, repeated deliveries, cancel running, max recovery, unknown outcome, concurrent same-key submissions, quota, revoked scope |
| Remote CI Ubuntu 24.04 x64 | PASS; checks + local-stack, [run 47805506055](https://github.com/appleman9709/seo-soft/actions/runs/47805506055), final code SHA 216ddb0263ee40794c2103e7c3de17e554dec9f3 |

Remote evidence: 110 Python unit, 49 Node, 4 security/1 load, strict checks/
build/drift; 29 integration PASS + 1 явно отключенный recreate (52.42 s), 6 Chromium
e2e (13.5 s), LOCAL_APPS_STOPPED. Recreate/readback отдельно PASS локально, поэтому
CI skip не скрывает непроведенную обязательную проверку. Первый
[run 47798615587](https://github.com/appleman9709/seo-soft/actions/runs/47798615587)
прошел до финального review; последняя версия включает исправление schedule key.
Блокеров приемки T02 нет. После code acceptance меняется только документация.
Source credential scan для 30 измененных файлов PASS, editor diagnostics без ошибок.
[Draft PR #25](https://github.com/appleman9709/seo-soft/pull/25), ветка
codex/t02-durable-jobs поверх T01; merge/production deploy не выполнялись.
Финальный review обнаружил idempotency conflict при редактировании schedule с тем же
окном и иным input. Исправление: schedule version входит в run key; regression
проверяет новый запуск измененной версии и отсутствие дубля при повторном tick;
regression и полный local integration PASS.

Ошибки и исправления:

| Наблюдение | Состояние / решение |
|---|---|
| Первичный lint выявил длинные строки и порядок imports; mypy — неверную ignore-аннотацию DB clock | Исправлено форматированием/разбиением строк и явной проверкой datetime; итоговые strict checks PASS, проверки не ослаблялись |
| Первый focused integration вызван без opt-in env и дал 8 skips | Не засчитан; повтор с RUN_LOCAL_MIGRATION_TESTS=1 дал 8 PASS, финальный полный запуск дал 30 PASS без skips |
| Lock project row потребовал бы editor UPDATE settings | До приемки заменен на транзакционный advisory lock; concurrent enqueue и role tests PASS |
| Промежуточный полный прогон остановился на одной длинной SQL fixture строке | Строка разделена; финальный полный прогон PASS |
| Изменение schedule input с прежним next_run_at могло оставить schedule на idempotency conflict | Исправлено: version в run key; regression, повторные local strict checks/build/integration и финальный CI PASS |

Ограничения: приемка engine использует только явные synthetic diagnostics, без SEO,
LLM, GSC, paid submit или CMS. Provider quote/reservation/reconciliation — T03;
UI jobs drawer/reconnect UX — T04; cron/calendar DST и production supervisor не
реализованы. Bootstrap security/load не подтверждают будущие SSRF/AI/CMS/SLO gates.
Состояния и контрольные точки сохраняются в SQL; production HA/restore не заявляются.
Следующий ID — **T03**; зависимые задачи не начинались.

### 4.15. T03 — provider gateway и контроль расходов

Начало / завершение: 07.12.2026. Исполнитель: Codex. Статус: **DONE**.
Зависимость T02 и обязательная local/remote приёмка T03 закрыты; T04 не начат.

Реализация: закрытый capability registry; конфигурационный synthetic rate card;
scoped secret-store abstraction; quote с expiry/hash/rate version; атомарные
workspace/project caps, reservation и ledger в одной транзакции с job/outbox;
owner kill switches с If-Match; уведомления 80/100%; bounded usage/ledger/notices;
durable provider intent, fencing, retry только после подтверждённого отказа,
read-only reconciliation. Unknown стоимость остаётся null и удерживает резерв
включая следующий UTC месяц, отмену и отзыв прав. Live providers/CMS выключены.

Локальная и обязательная remote приёмка завершены; блокеров T03 нет.

| Проверка 07.12.2026 | Результат |
|---|---|
| `make check` | PASS: lint/format, mypy (65 files), strict TS, 123 Python unit, 50 Node, 4 security, 1 load, OpenAPI drift и production build |
| `RUN_LOCAL_INFRA_RECREATE=1 make test-integration` | 46 passed / 0 skipped, 56.26 s; fresh migration, explicit 0003→0004 с сохранением job, recreate/readback и реальные API/web/worker |
| T03 integration внутри общего прогона | 14 scenarios: project/workspace cap races, quote/idempotency/expiry/rate/month, forced RLS/roles/revocation, kill/cancel, retry/refresh/inflight/rate interval, unknown hold и receipt/commit gaps, overcharge |
| `make test-e2e` | 6 Chromium passed, 7.1 s; 1440/768/375, project switch/deep links, cleanup LOCAL_APPS_STOPPED |
| `git diff --check`, credential scan 42 source files | PASS; actual local credentials в исходниках отсутствуют; .env/.data/build/cache не публикуются |
| Editor diagnostics изменённого web config | No errors |
| Backend wheel, `T03_WHEEL_RESOURCE_OK` | PASS: packaged synthetic rate card точно совпадает с исходником; binary остаётся ignored cache |
| GitHub CI checks / local-stack | Оба SUCCESS, [run 47830981234](https://github.com/appleman9709/seo-soft/actions/runs/47830981234); code SHA [efc8f0ce051b872cdfa1e4f250b326841950e4f3](https://github.com/appleman9709/seo-soft/commit/efc8f0ce051b872cdfa1e4f250b326841950e4f3) |

Remote Ubuntu evidence: checks — 123 unit, 50 Node, 4 security, 1 load,
lint/types/build/drift PASS; local-stack — 45 integration + 1 explicit recreate
skip (он PASS локально в 46/0), 70.45 s; 6 Chromium e2e, 13.4 s,
LOCAL_APPS_STOPPED и runner cleanup SUCCESS. [Draft PR #26](https://github.com/appleman9709/seo-soft/pull/26)
поверх T02; ветка `codex/t03-provider-gateway-cost`. Merge/deploy не выполнялись.
После code acceptance закрывающий commit меняет только Plan/TASKS; финальный CI
этой ветки проверяется отдельно, ссылки доступны в PR.

Основные файлы: [gateway/accounting/runtime](./packages/backend/src/seo_optimus_backend/usage/),
[API](./apps/api/src/seo_optimus_api/usage.py), [jobs integration](./packages/backend/src/seo_optimus_backend/jobs/),
[migration 0004](./infra/migrations/versions/0004_usage.py), generated
[OpenAPI](./packages/contracts/schemas/openapi.json)/[TS client](./packages/contracts/src/schema.ts),
[unit](./tests/unit/test_usage.py), [accounting integration](./tests/integration/test_usage_accounting.py),
[real runtime](./tests/integration/test_local_runtime.py), [migration tests](./tests/integration/test_local_migrations.py),
identity settings/locks/config, API/DATABASE/SECURITY/ARCHITECTURE/README/tests docs.
Новых dependencies нет; существующие local volumes/credentials сохранены.

| Ошибка / замечание | Решение / состояние |
|---|---|
| Sandbox git → xcode-select | Вне sandbox Git работает; повторного install не требовалось |
| Duplicate test module name, отсутствующие imports, mypy annotations | Integration module переименован; imports/types исправлены; итоговые Ruff/mypy PASS |
| Expected Alembic head ещё 0003, длинная SQL-строка | Тесты закрепляют новый head 0004; SQL перенесён; migration/rollback/previous upgrade PASS |
| Возможный порядок outbox→workspace против workspace→outbox | Self-review: dispatch переведён на workspace→job→outbox, общий integration прогон PASS |
| Ожидание инструмента `make check` не вернуло результат | Ожидание остановлено; проверены только имена процессов, активного make не было; повторный make check PASS |
| NO_COLOR/FORCE_COLOR warning в Playwright | Не ошибка продукта; 6 tests и cleanup PASS |

Ограничения: fixture/provider prices явно synthetic, default flag false; production
vault, реальный credential/OAuth lifecycle и live adapters не реализуются в T03.
Notices — persistent scoped API records без внешней доставки; UI shell — T04.
Schedules остаются checkpoint-only; paid schedule policy — T23+. При неизвестном
исходе до фактического submit (crash после intent) резерв консервативно удерживается
до достоверной сверки: отсутствие provider record не разрешает повторную отправку.
Production/CMS/live API не подключались. Следующий ID — T04 (TODO).

### 4.16. T04 — UI shell

**Status:** DONE, Codex, начало / завершение 08.12.2026. Local acceptance и
оба jobs remote CI PASS. Зависимости T01/T02 закрыты; T05 не начат.

План среза: общий responsive shell с RU/EN и светлой/тёмной темой;
canonical project overview/settings/jobs, scoped permission read contract;
typed browser BFF для bounded jobs/events/cancel, таблица/фильтры/drawer,
SSE replay с poll fallback и восстановлением; проверки tenant/CSRF,
keyboard/axe, размеров 1440/768/375, regression suites и CI.
Незавершённые SEO-модули скрыты; данные только из текущего API, synthetic
diagnostics помечены. Live API/CMS/платные вызовы не запускаются.

Реализация: [shell](./apps/web/src/components/shell.tsx),
[jobs panel](./apps/web/src/components/jobs-panel.tsx),
[project pages](./apps/web/src/app/projects/),
[tokens](./apps/web/src/app/globals.css), RU/EN [copy](./apps/web/src/lib/shell-copy.ts),
[DTO/event guards](./apps/web/src/lib/jobs.ts), [route allowlist](./apps/web/src/lib/jobs-route.ts),
[BFF](./apps/web/src/app/api/projects/) и [theme cookie](./apps/web/src/app/api/preferences/route.ts).
Sidebar 240/64 с mobile navigation, доступный modal drawer/Tab/Escape/focus return,
bounded 50-row status/cursor table, deep-linked details, abort при смене проекта,
SQL snapshot + finite SSE/Last-Event-ID + poll fallback/reconnect. Stale сохраняет
помеченные данные, auth/forbidden/not-found их очищает. Exact decimal strings,
unknown cost/ETA не превращаются в ноль. Отмена выполняется однократно с server
permission/Origin recheck, автоматического повтора неизвестного ответа нет.

Контракт [access API](./apps/api/src/seo_optimus_api/identity.py) возвращает
текущие permission set после scope/RLS; OpenAPI/client регенерированы.
DB schema не менялась. Runtime deps не добавлены; pinned dev-only
`@axe-core/playwright 4.14.1` установлен для обязательного automated axe gate,
версия сверена npm, способ использования — [официальная документация Playwright](https://playwright.dev/docs/accessibility-testing).

Проверки на текущем срезе:

- `make check` PASS: Ruff/format, mypy 65 files, typed ESLint/strict TS,
  **123 Python unit + 54 Node (4 contracts / 50 web)**, 4 bootstrap security,
  1 deterministic bootstrap load, OpenAPI drift и production build.
- `RUN_LOCAL_INFRA_RECREATE=1 make test-integration`: **46 passed, 0 skipped,
  56.62 s**. Fresh/previous migration/readback, roles/revocation/RLS, real worker
  recovery/accounting и сохранение volumes пройдены. Новый access contract
  проверен для owner/viewer/editor/approver, foreign/unauth/revoked.
- Итоговый `make test-e2e`: **12 passed, 46.6 s + LOCAL_APPS_STOPPED**;
  1440/768/375, RU/EN, обе темы, axe (0 violations в проверенных состояниях),
  keyboard drawer, project switch, SSE cursor/poll, stale/404 и cancel/CSRF.
  Pagination 50/2 rows и direct detail вне первой страницы, 401 clearing и
  collapsed 64px sidebar также PASS. Первые 11 scenarios — 34.4 s PASS.
- Визуально просмотрены desktop/mobile dark screenshots; overflow нет.
  Editor diagnostics: No errors found. Credential scan всех 32 изменённых
  source files PASS; diff whitespace check PASS.

Remote acceptance: [draft PR #27](https://github.com/appleman9709/seo-soft/pull/27),
ветка `codex/t04-ui-shell`, base `codex/t03-provider-gateway-cost` (PR #26),
code SHA [d93ac0463b0c7f2a771e7ef67cf21a3c9dae6574](https://github.com/appleman9709/seo-soft/commit/d93ac0463b0c7f2a771e7ef67cf21a3c9dae6574).
[CI run 47991004535](https://github.com/appleman9709/seo-soft/actions/runs/47991004535):
`checks` (147222951961) и `local-stack` (147223542119) completed/success.
Ubuntu: locked setup, 123 unit / 54 Node / 4 security / 1 load, strict checks,
OpenAPI drift/build; MIGRATION_OK, **45 integration passed / 1 explicit recreate
skip, 57.52 s**, **12 Chromium e2e, 50.9 s**, LOCAL_APPS_STOPPED и service cleanup
PASS. Единственный skip закрыт local recreate 46/0. Блокеров приёмки нет;
после code acceptance закрывающий commit меняет только Plan/TASKS.

Исправленные ошибки: Python import ordering; TS parameter property запрещён
`erasableSyntaxOnly` (заменён явным полем); lint учитывает меняющийся async abort
через функцию; неправильная глубина relative import BFF исправлена до build.
Первый e2e: 6 old PASS / 5 new FAIL. Реальный focus-cycle defect drawer исправлен
явным Tab/Shift+Tab wrap; тестовые alert locators ограничены main, чтобы исключить
Next route announcer; повтор 11/11 PASS. Расширенный pagination fixture сначала
получил 429 на реальном MAX_PENDING=20 (11 PASS / 1 FAIL); исправлен ожиданием
terminal jobs между партиями по 10, квота не ослаблена; итог 12/12 PASS.
Состояние обновлений списка отдельно
помечено как polling, без ложного SSE indicator. Песочница снова даёт git
xcode-select error; штатная проверка вне песочницы успешна, переустановка не нужна.

Ограничения: только реализованные overview/settings/jobs, management через T01
forms; market/date/notifications/SEO navigation скрыты до соответствующих задач.
Project dropdown bounded + current deep link, полный selector с cursor в
workspaces. Locale UI отделён от content locale; timestamps в техническом job
view — явный UTC. Local HTTP cookies Secure=false, production auth/TLS и общая
security/observability baseline остаются staging/T05. Axe и keyboard проверки
не являются полной сертификацией WCAG/VoiceOver. Audit/issue/resume, provider
quote UI и прочие будущие SEO flows относятся к T09+. T05 не начат.

### 4.17. T05 — security и observability baseline

**Status:** DONE, Codex, 09.12.2026. Зависимости T00–T04 закрыты;
исходный checkout чистый, base ffaf3c09a2a71d0fa19cffefd2e4430d48512807.

План: (1) SSRF safe GET fetcher: exact host scope, public DNS/IP pinning,
TLS hostname verification, redirects и защитные byte/time limits;
(2) scoped private S3 wrapper, immutable conditional writes/readback/checksum,
short-lived authorized links; (3) metadata-only audit + OTel logs/traces/metrics
без raw URL/query/header/body/exception; (4) auth/CSRF/security headers и
offline secret scan + explicit online locked dependency scan;
(5) encrypted disposable DB/object backup restore drill, negative tests,
local/CI gates и итоговый evidence. JS crawling и production deployment
не включаются; live/paid/CMS выключены. T06 не начинать до полной приёмки T05.

Реализация:

- [safe_fetch](./packages/backend/src/seo_optimus_backend/safe_fetch.py): HTTP(S) GET,
  exact domain policy, все DNS addresses public, numeric TCP pin/peer check,
  default TLS hostname verification, повторная проверка redirect, bounded bytes/
  DNS/HTTP/watchdog, compressed responses отклоняются. Нет proxy/auth/cookies,
  arbitrary API tool или JS handler; robots/frontier — T06, browser egress — T07.
- [storage](./packages/backend/src/seo_optimus_backend/storage.py): Repository/RLS
  recheck + server workspace/project key, typed ref/kind/hash/size/expiry,
  private local S3 conditional PUT и readback, no blind retry unknown outcome,
  READ/EDIT/revocation guards и authorized GET link <=300s. Caller обязан сохранить
  ref до IO в durable workflow; T05 не создаёт произвольный upload endpoint.
- [telemetry](./packages/backend/src/seo_optimus_backend/telemetry.py): OTel1.45.2,
  metadata-only audit/log/span/counter/duration/status-class, bounded256 span ring,
  periodic local metrics, UUID-only context и explicit resource, без raw URLs/
  bodies/headers/exceptions/tenant metric labels. [API](./apps/api/src/seo_optimus_api/main.py)
  санитизирует unexpected errors, имеет Origin/query/body bounds и headers;
  [Next proxy](./apps/web/src/proxy.ts) создаёт nonce CSP. Access log выключен.
- [secret scan](./scripts/scan_secrets.py) offline в make check;
  [dependency audit](./scripts/audit_dependencies.py) explicit OSV + npm для
  Python и общего Node workspace lock (включая codegen), mandatory CI,
  fail-closed, без ignore списков.
- [backup drill](./scripts/backup_drill.py) + [integration](./tests/integration/test_tenant_isolation.py):
  own UUID DB pg_dump/restore, private AES-GCM file/RAM key, tamper rejection,
  preserved SQL/project/job/idempotency/RLS и recovery собственного private object.
  DB schema не менялась, миграция не требуется. OpenAPI/client дополнены общими
  transport Problem responses (400/403/408/413/414/500). Контракты согласованы в
  API/DATABASE/SECURITY/ARCHITECTURE и README/test/infra/scripts docs.

Проверки: локальный `make check` PASS: **123 Python unit, 54 Node, 53 security,
1 load**, Ruff/format, mypy75, typed ESLint/strict TS, production build,
OpenAPI/client drift и SECRET_SCAN_OK. Включены IPv6/bypass/context regressions.
`make audit-dependencies`
PASS: Python advisory IDs=[], все Node severity counts=0 (workspace/codegen).
`RUN_LOCAL_INFRA_RECREATE=1 make test-integration`: **47 passed, 0 skipped,
56.82s**; `make test-e2e`: **14 passed, 48.6s + LOCAL_APPS_STOPPED**, включая
1440/768/375/theme/axe/project/reconnect и CSP/CSRF/XSS/body bounds.
После CI fix: `make lint typecheck test-security secret-scan` PASS,
**54 security**, включая fresh-setup regression; проверки не отключались.
Editor diagnostics: No errors found, diff whitespace PASS. Draft [PR #28](https://github.com/appleman9709/seo-soft/pull/28),
base T04; первый CI [run 48238172150](https://github.com/appleman9709/seo-soft/actions/runs/48238172150)
обнаружил несовместимость secret scan с setup до миграции (см. ошибку 10).
Финальная реализация [ca8c9ca8153ea4d0e675c2132805770ef4281a27](https://github.com/appleman9709/seo-soft/commit/ca8c9ca8153ea4d0e675c2132805770ef4281a27):
оба jobs checks/local-stack **SUCCESS**, [run 48238854588](https://github.com/appleman9709/seo-soft/actions/runs/48238854588).
Ubuntu: 123 unit / 54 Node / **54 security** / 1 load, lint/types/build/drift,
SECRET_SCAN_OK и audit без advisories; **46 integration + 1 skipped (58.34s)**,
**14 Chromium e2e (50.1s)** + LOCAL_APPS_STOPPED. Skip — явный opt-in recreate,
проверенный локально в полном прогоне 47/0; restore drill прошёл и на Ubuntu.
Изменения: [35 файлов](https://github.com/appleman9709/seo-soft/pull/28/files).
После code acceptance меняется только итоговый статус/evidence в Plan/TASKS;
CI итогового documentation commit проверяется отдельно в PR.

Ошибки и решения:

1. OTel latest1.46.1 проверен в PyPI, но FastAPI0.165 импортирует deprecated
   `_logs`; strict warnings остановили collection. Закреплён совместимый
   SDK/API1.45.2, semconv0.66b2; warnings/checks не отключались.
2. Scope ContextVar token нельзя переносить через sync FastAPI dependency yield:
   teardown может выполняться в другой Context. API request context принадлежит
   middleware, verified scope записывается после auth; worker sync guard reset
   остаётся локальным. Отдельно очищается прежний project attr при workspace-only
   scope, в том числе из span exporter. Generic HTTP500 outcome typed отдельно.
3. Исправлены format/import/strict typing issues, timer closure/socket close race,
   closed capture stream в metrics exporter; exporter использует stable stderr и
   sanitized JSON, не пишет traceback/exception body.
4. Первый online audit: 1 critical / 2 high / 1 low — cross-spawn7.0.6 и
   minimatch11.0.9. Advisory GHSA-ghv9-86vm-4v8m, GHSA-m6qr-m48x-3xhh,
   GHSA-w3gc-668g-rf8f, GHSA-3924-r96c-gp9w. Только совместимый transitive update:
   cross-spawn7.1.2, minimatch11.0.11/5.1.9; повтор audit нулевой, ignore нет.
5. Focused backup initially failed: Docker default context вместо local Colima.
   Явный platform context без глобального switch исправил dump/restore; focused
   drill PASS 1.46s, затем full47/0. HTTPError response fixture закрывается явно.
6. Первый expanded e2e: 13 PASS / 1 FAIL — неверный XSS probe использовал trusted
   CDP-inserted dynamic script (strict-dynamic намеренно наследует доверие).
   Корректный untrusted inline event handler вызывает securitypolicyviolation и
   не исполняется; nonce/hydration сохраняются; итог14/14 PASS. CSP не ослаблена.
7. Часть escalated tool calls долго не возвращала output; их result не выдавался
   за PASS. Реальные make/tests затем выполнены штатно. Sandbox запрещает Python/
   git runtime; проверки выполняются с разрешённым запуском вне песочницы.
8. Уточнён audit scope по актуальному pnpm-workspace: codegen — отдельный пакет
   TypeScript5, но lockfile общий. Повторный запрос из tools/openapi исключён;
   root audit сканирует весь workspace lock, включая codegen. Отдельного
   codegen lockfile нет; docs исправлены, покрытие не сужалось.
9. Новые transport errors явно внесены в OpenAPI и generated client, хотя новых
   business endpoints нет; DB schema остаётся без изменений.
10. Первый Ubuntu CI остановился на SECRET_SCAN_UNAVAILABLE: `make setup` создаёт
    Compose credentials, runtime role/auth credentials появляются только после
    миграции. Scanner ошибочно требовал их уже на checks job. Теперь сканируются
    все существующие известные credentials (включая Garage RPC); каждый найденный
    файл проходит прежнюю private/symlink/format validation. Отсутствие ещё не
    созданных runtime файлов допустимо; malformed/insecure файлы не игнорируются.
    Regression воспроизводит fresh setup, появление runtime key, malformed и
    dangling symlink. Проверка остаётся mandatory/fail-closed.

Официальные источники сверены: [OWASP SSRF](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html),
[OTel instrumentation](https://opentelemetry.io/docs/languages/python/instrumentation/),
[SDK1.45.2](https://pypi.org/project/opentelemetry-sdk/1.45.2/),
[S3 conditional PUT](https://docs.aws.amazon.com/boto3/latest/reference/services/s3/bucket/put_object.html),
[PostgreSQL dump](https://www.postgresql.org/docs/17/backup-dump.html),
[AES-GCM](https://cryptography.io/en/latest/hazmat/primitives/aead/),
[OSV API](https://google.github.io/osv.dev/api/), [pnpm update](https://pnpm.io/cli/update).
Next headers/CSP/proxy API сверены с установленными docs16.4.6 до изменения.

Ограничения: local baseline, не production security certification/penetration test.
Нет live sites/providers/CMS/JS renderer; будущие approval/AI/browser gates не
считаются пройденными. RPO24h/RTO4h на реальном объёме, daily off-host backups,
KMS/rotation, external collector/alerts/log retention — до production/T35.
ObjectRef durable persistence/retention workflows — профильные T06/T18/T35;
выданный signed URL работает до expiry. Source secret scan не сканирует всю Git
history/произвольную энтропию. Credentials/volumes сохранены, merge/deploy нет.
Незакрытых блокеров обязательной приёмки T05 нет. T06 не начат.

### 4.18. T06 — HTML crawler

**Status:** DONE, Codex, 09.12.2026. Base T05 `0aa114e`; исходный checkout был чистым.
План: typed crawl job/API и новая миграция с forced RLS; durable frontier,
нормализация, RFC9309 robots и bounded sitemap index; извлечение HTML observations/
ссылок, private raw refs до S3 IO; lease-fenced batch/recovery/cancel/continuation,
per-host throttle; негативные fixtures, migration/integration/security/client/CI.
Full без общего deadline; защитные лимиты дают partial. Только закрытый synthetic
fixture включён до разрешённого пилота T13; public transport есть, live admission
закрыт. JS/PSI/rules/UI аудита — T07/T08/T09. ADR A08 уточняется: используем pinned
transport T05 + stdlib parser вместо нового Scrapy HTTP stack.
Подготовлены [backend](./packages/backend/src/seo_optimus_backend/crawl/),
[API](./apps/api/src/seo_optimus_api/crawl.py), [миграция](./infra/migrations/versions/0005_crawl.py),
unit/security/integration fixtures, browser job type/label. Нормальный CI не ослаблен.
Контракт public admission остаётся выключенным; protected transport testable отдельно.

Проверки: локальные Python/Git запускаются через штатное разрешение sandbox.
OpenAPI/client сгенерированы локально; резервный contract-export workflow удалён
до публикации, не запускался. `make check` PASS: Ruff/ESLint/mypy/TS, 151 Python
unit, 4 contracts + 51 web tests, 57 security, 1 deterministic load, secret scan,
OpenAPI drift и production build. Editor diagnostics: No errors. Сверка текущих
локальных credentials с исходниками PASS, значения не выводились.
`make test-integration` PASS: 54 passed, 1 skipped (отдельный opt-in container
recreation; Docker/volumes в этом срезе не менялись). Все 7 crawler tests пройдены:
полный fixture, лимит/новое continuation, crash-after-PUT, unknown PUT без повторной
записи, throttle между проектами, RLS/FK/viewer/revocation и robots redirects.
Fresh/0004→0005 upgrade/metadata drift пройдены. `make test-e2e`: 14 passed,
LOCAL_APPS_STOPPED. `make audit-dependencies`: OSV/npm без advisory (все severity=0).
GitHub CI на code SHA [`39c1c4d`](https://github.com/appleman9709/seo-soft/commit/39c1c4d6e26af178691a3eb52718e61f0e5aa742):
[run 48338342507](https://github.com/appleman9709/seo-soft/actions/runs/48338342507),
`checks` / `local-stack` SUCCESS. По logs: те же 151 unit + 4 contracts + 51 web +
57 security + 1 load; integration 54 passed/1 opt-in skipped (110.12s), E2E
14 passed (52.7s), LOCAL_APPS_STOPPED и runner cleanup SUCCESS. Dependency audit
0 advisory; обязательная приёмка T06 закрыта. Итоговая запись статуса публикуется
отдельным documentation commit; CI итогового HEAD доступен в PR.

[Draft PR #29](https://github.com/appleman9709/seo-soft/pull/29),
`codex/t06-html-crawler` → `codex/t05-security-observability` (#28), 42 файла.
Публикуются только исходники; текущие 9 local credentials сверены со всеми
publishable files без вывода значений. Live/paid/CMS, merge и deploy не выполнялись.

Ошибки/решения: исправлены Ruff imports/format/long lines, floating promise в TS
тесте, одинаковые имена unit/integration модулей и mypy ошибки enum/optional/kwargs;
закрыт цикл ожидания при deferred robots;
pending raw intent наследуется и для robots, новые runs не повторяют unknown PUT.
Matching robots использует literal segment scan без regex backtracking; XML DTD/
entities и JSON NaN отклоняются. Oversized href/Location не превращаются в другой
target усечением; объявленный отсутствующий sitemap не считается optional success.
Негативные сценарии дополнены cross-project RLS/composite FK, viewer/revocation и
общим host throttle между проектами.
Ограничения: public/live admission выключен до согласованного сайта/нагрузки T13;
JS/PSI, audit rules и UI аудита — T07/T08/T09. Benchmark 500/5000 URL — gate T13,
не заявлен результатом маленького fixture. Hard frontier cap с потерянным discovery
не допускает resume без policy review. Production retention/definer provisioning —
T35. Новых runtime зависимостей нет; ADR A08 и API/DB/security согласованы.
Источники: [RFC9309](https://www.rfc-editor.org/rfc/rfc9309.html),
[Sitemap protocol](https://www.sitemaps.org/protocol.html),
[HTMLParser](https://docs.python.org/3/library/html.parser.html),
[XML security](https://docs.python.org/3/library/xml.html#xml-security).

### 4.19. T07 — JS + PSI sampling

**Status:** DONE, Codex, 10.12.2026; base T06 `0d44c23`, исходный checkout был чистым.
Зависимости T06/T03 DONE. План: отдельный typed enrichment job над immutable raw
snapshots; deterministic JS/template PSI selection с full/quick caps; Docker
Playwright non-root/read-only/resource caps/Chromium sandbox/network=none,
server-bound offline resources и deny-by-default subresources/WS; raw/rendered diff;
PSI adapter с provenance, lab/field/missing раздельно; durable results/raw intents,
lease/recovery/cancel, scoped API/RLS; negative SSRF/timeout/missing tests и CI.
Live crawl/PSI, платные calls и CMS выключены; T08 не начинается.
Проверки: make check PASS: Ruff/ESLint/mypy/TS, 159 Python unit, 4 contracts + 52 web,
57 security, 1 load; secret scan, OpenAPI drift и production build. Integration
61 passed/1 opt-in container recreation skipped (177.57s), все 6 T07 scenarios PASS;
fresh/previous0005→0006/metadata drift PASS. make test-e2e: 14 passed (47.4s),
LOCAL_APPS_STOPPED. make renderer-build: sandbox/network-none probe PASS. OSV/npm,
включая renderer lock: 0 advisory. Editor diagnostics No errors.
Code SHA [`b87887b`](https://github.com/appleman9709/seo-soft/commit/b87887bf3eefc457dda2f92ea084665e81a19bd3):
[push CI 48491566490](https://github.com/appleman9709/seo-soft/actions/runs/48491566490)
и [PR CI 48491576204](https://github.com/appleman9709/seo-soft/actions/runs/48491576204),
checks/local-stack SUCCESS в обоих. Logs: sandbox/network-none capability probe PASS;
159 unit, 4 contracts/52 web, 57 security, 1 load; integration61 passed/1 opt-in skipped
(230.21s/229.22s), E2E14 (57.9s/57.6s), LOCAL_APPS_STOPPED и runner cleanup SUCCESS.
Обязательная приёмка T07 закрыта, незакрытых code blockers нет.
[Draft PR #30](https://github.com/appleman9709/seo-soft/pull/30),
codex/t07-js-psi-sampling → codex/t06-html-crawler (#29), 50 файлов.
Публикуются только исходники; 9 local credentials сверены со всеми publishable files
без вывода значений. Итоговая документация публикуется отдельным commit, его CI
проверяется отдельно и доступен в PR. Live/paid/CMS/merge/deploy не выполнялись.

Ошибки/решения: исходный sandbox отказал на sys_chroot при cap-drop ALL; точечно
разрешён chroot внутри user namespace, без capabilities/отключения sandbox.
Исправлены mypy context/dict/import/ORM types и Ruff long literals; RLS UPDATE
скрытого terminal row возвращает 0 rows, тест исправлен на пустой RETURNING.
Focused suite 13 PASS, затем полный integration PASS. Текущих local failures нет.

Уточнение: отдельный enrichment surface с exact raw snapshot FK, не перезапись T06.
Renderer — offline synthetic replay/server asset bundle, не public browser; blocked
resources/nav/WS/script errors → partial/error. PSI async/strict, synthetic-only;
lab/URL-field/origin-field раздельно, missing=null, site_wide_cwv=null. Rules/UI —
T08/T09; benchmarks/consented public relay/header fidelity — T13, production pool/
image OS scan/retention — T35. Новых Python deps нет; minimal renderer npm lock
использует существующую1.65.1 пару. Official Playwright1.65.1 manifest проверен в MCR;
версия совпадает с существующим Node lock, base digest закреплён. Docker sandbox
capability проверяется до регистрации renderer; fallback без sandbox не допускается.
Sources: [Playwright Docker](https://playwright.dev/docs/docker),
[routing](https://playwright.dev/docs/api/class-browsercontext#browser-context-route),
[WebSockets](https://playwright.dev/docs/api/class-browsercontext#browser-context-route-web-socket),
[PSI API](https://developers.google.com/speed/docs/insights/v5/reference/pagespeedapi/runpagespeed),
[lab/field and CrUX change](https://developers.google.com/speed/docs/insights/v5/get-started).

### 4.20. T08 — audit rule engine

Дата: 13.12.2026. Исполнитель: Codex. Статус: **DONE**.

Реализован [audit engine](./packages/backend/src/seo_optimus_backend/audit/):
21 deterministic rule IDs, immutable registry **t08-v2**, FR-02 checks для HTTP/
redirect/robots/sitemap/canonical/hreflang/meta/H1/duplicate hash/links/indexability/
JSON-LD syntax, exact sampled JS/PSI evidence. Все pass/fail/unknown/not_applicable
сохраняются с rule/version, observation time, confidence, scoped evidence и fix.
Отсутствие raw/JS/provenance не превращается в pass. Legacy combined robots и
discovery без provenance остаются unknown; исходные T06/T07 reports не меняются.

Grouped issues по rule/version, affected count и representative evidence; PRD score
с persisted components/reasons, nonnegative half-up rounding. Reach — равный вес
наблюдаемых URL, business importance unavailable; impact/ease — versioned heuristic.
P0 требует complete full discovered eligible HTML noindex: >=2 pages, root included,
нет uncertain/changed JS. Это не фактический GSC indexing или прогноз трафика.

Bounded SQL batches + lease/checkpoint/event/outbox atomic commit; restart/replay
не дублируют findings, canceled/partial resume создаёт новый linked report. Явный
deadline optional/null, без общего fixed default. History/rules/findings/issues/
compare/resume [API](./apps/api/src/seo_optimus_api/audit.py), generated client и
job label RU/EN; [0007](./infra/migrations/versions/0007_audit.py) — FORCE RLS,
composite scope FK, append-only runs/findings/issues. Worker reauthorizes scope.
Comparison prefilters both runs before FULL JOIN, bounded cursor; missing/unknown/
NA и version/mode/enrichment cohort mismatch не считаются resolved.

| Проверка | Результат |
|---|---|
| Final make check | PASS: Ruff/format112, ESLint, mypy112/TS, Python unit194, contracts4+web53, security57, load1, source secrets/OpenAPI drift/build |
| Golden rules | 34 PASS, включая critical noindex/canonical/robots, partial/missing, HTML base, named HTTP bot scope и score/compare |
| Local full integration | 67 PASS/1 existing opt-in container recreation skipped,229.99s; final focused T08 cases5 PASS,49.78s; v2 полная приемка повторена в CI |
| DB/renderer | Fresh/previous0006→0007 data preservation/metadata drift PASS; real non-root sandbox/network-none capability probe PASS |
| Local E2E | 14 PASS,47.6s; LOCAL_APPS_STOPPED |
| Dependency/secret gates | OSV/npm/workspace+renderer advisory0; actual9 private credentials absent from publishable source; whitespace PASS; editor diagnostics0 |
| Remote v2 CI | [push49108888789](https://github.com/appleman9709/seo-soft/actions/runs/49108888789) и [PR49108892055](https://github.com/appleman9709/seo-soft/actions/runs/49108892055): checks/local-stack SUCCESS; full integration67/1opt-in skip, E2E14, renderer probe и cleanup |

Поставка: stacked draft [PR31](https://github.com/appleman9709/seo-soft/pull/31),
baseT07, code SHA88a213d05413ebe66ac412ec71a7e0c00b050b0b. Закрывающий docs-only
commit проходит обычный CI; актуальные проверки доступны в PR. Merge/deploy нет.

Ошибки исправлены: reserved SQLAlchemy registry field, strict mypy types,
keyword-only fixture transport и formatting. Relative canonical/hreflang учитывают
HTML base. Final review: X-Robots-Tag с named bot=robots ошибочно считался общим;
allowlist исправлен, regression case добавлен, registry повышена сv1 доv2 для
защиты старых checkpoints от смешивания алгоритмов. Current local/CI failures0.

Ограничения: только явно synthetic сохранённые observations, live providers/LLM/
GSC/PSI/CMS не подключены. Schema — syntax baseline; vocabulary/visible facts/rich
results остаются T20. Optional GSC unknown и sampled PSI не site-wide CWV. Coverage
complete означает все обязательные проверки согласованного discovered scope, а не
отсутствие issues или все неизвестные URL сайта; optional unknown остаётся в ratio.
Interrupted runs сохраняют findings; issue groups финализируются после rule traversal.
Coordinated audit UI/tasks/CSV/retest — T09; 500/5000 benchmarks/live consent — T13;
production lifecycle — T35. Следующий **T09 (TODO)**, не начат.

### 4.21. T09 — audit UI и задачи

Дата: 13.12.2026. Исполнитель: Codex. Статус: **IN_PROGRESS**.

План: согласовать контракты текущего pipeline с UX; добавить безопасный bounded
CSV export и экраны отчёта, затем выполнить полный audit flow, задачи, retest,
проверки доступности и изоляции. Отмечать отдельно незакрытые критерии и ошибки.
Live crawl/providers/CMS остаются выключены; следующий T10 не начинать.

Реализован частичный вертикальный срез: read-only экран synthetic отчёта,
постраничная история и проблемы с фильтром severity, статус/coverage/elapsed/ETA,
детали evidence/recommendation, CSV текущей страницы. Endpoint экспорта повторно
авторизует проект, ограничивает страницы 200 и фильтры, CSV экранирует формулы;
browser proxy ограничивает страницы 50, session остаётся server-side. API и
generated OpenAPI client обновлены. Экраны безопасно отображают evidence как текст.

Проверки 13.12.2026: focused unit+integration — **16 passed**, включая CSV injection,
пагинацию, 401/404/cross-project и существующие T08 сценарии; `make test-e2e` —
**15 passed**, включая synthetic partial report/evidence/CSV/axe 375 px;
LOCAL_APPS_STOPPED. `make typecheck`, `pnpm lint`, `make openapi-check`,
`make test-security` (57), `make test-load` (1), `make secret-scan`, build из E2E
и editor diagnostics — PASS. Миграции не добавлялись.

Ошибки: ESLint no-base-to-string для evidence исправлен явной проверкой типов;
первый новый E2E не дождался login redirect — исправлено, полный E2E повторно PASS.
`make check` трижды: **204 passed, 1 failed** — существующий
`tests/unit/test_local_commands.py::test_terminate_stops_descendant_after_leader_exit`
получает `PermissionError: [Errno 1] Operation not permitted` при `os.killpg`; тот же
тест отдельно прошёл. Проблема не устранена, полный check и CI не заявляются зелёными.

Не закрыты обязательные критерии T09: coordinated full/quick quote и запуск pipeline,
возобновление crawl с изменёнными лимитами, операции задач (создание/назначение/
статус/комментарии), retest, UI сравнения, остальные фильтры и E2E issue-to-task.
Текущий CSV — отдельная ограниченная страница, не весь объём; status **IN_PROGRESS**.
Изменения остаются в рабочем дереве, PR/commit для T09 не создавался. Следующий
шаг — завершить эти критерии и повторить полный check/integration/E2E/CI.

#### Продолжение T09 — задачи из находок (13.12.2026)

Добавлены [task API](./apps/api/src/seo_optimus_api/tasks.py),
[модели и схемы](./packages/backend/src/seo_optimus_backend/tasks/) и
[миграция 0008](./infra/migrations/versions/0008_tasks.py): одна задача на issue,
создание, bounded list, статус/назначение с `If-Match`, append-only комментарии с
idempotency key. Изоляция: scoped composite FK/FORCE RLS, ограниченный UPDATE,
повторная проверка роли, узкая проверка активного назначения и на уровне RLS.
Из evidence UI можно создать задачу, изменить её статус/исполнителя и добавлять/
листать комментарии; server actions проверяют Origin, текст выводится без HTML.
Исходные отчёты не изменяются. Контракты API/DATABASE/SECURITY/DESIGN уточнены.

Проверки этого среза: `make check` **PASS** — 205 Python unit, 4 contracts +53 web,
57 security, 1 load, lint/typecheck/OpenAPI/secret-scan/build. Ранее возникший
`PermissionError` теста процесса на повторном полном запуске не воспроизвёлся;
причина не установлена. Интеграционные тесты задач и миграций **11 passed**,
включая fresh/0007→0008, drift, RLS, чужой проект, viewer/editor, stale version,
некорректное назначение, повтор комментария и неизменность исходного отчёта.
`make test-e2e` **15 passed** на сборке с issue-to-task; затем focused E2E на
финальной сборке **1 passed**, LOCAL_APPS_STOPPED. `make test-integration` —
**69 passed, 1 skipped** (239 с); opt-in пересоздание контейнеров пропущено,
renderer sandbox/network-none probe PASS. CI для незавершённого T09 не запускался.

Ещё не закрыты coordinated full/quick quote/start/resume, retest, UI сравнения,
полный список задач/оставшиеся фильтры и общий CI; CSV по-прежнему по странице.
Статус T09 остаётся **IN_PROGRESS**, T10 не начат. Изменения в рабочем дереве;
публикация/merge/deploy в этом срезе не выполнялись.

#### Продолжение T09 — координация аудита и retest (14.12.2026)

Добавлен durable synthetic-only `audit.flow`: предварительная оценка full/quick
без выдуманной цены, запуск и наблюдение стадий crawl/enrichment/rules, отмена и
новое связанное продолжение с сохранением исходного отчёта. Создание дочернего
задания и запись его ID атомарны; worker повторно проверяет права, а неопределённая
запись enrichment останавливает resume до reconciliation. Добавлены retest исходной
находки, сравнение отчётов с unknown/inconclusive, отдельный список задач и фильтры
severity/priority/rule/URL/статус задачи; CSV применяет те же фильтры и остаётся
постраничным. Detail показывает evidence и постраничный список затронутых URL.
Контракты API, архитектуры, БД, безопасности и UX обновлены; API/client сгенерированы.

Проверки: итоговый `make check` **PASS** после UI-дополнения и всех тестов:
207 Python unit, 4 contracts + 54 web, security57, load1, lint/types/OpenAPI,
secret-scan и build; editor diagnostics без ошибок. Focused integration
coordinator/task/filter — **4 passed**, включая partial,
resume, ретест, изоляцию, отзыв прав, crash/recovery, отмену и совпадение фильтров
таблицы/CSV. Отдельная проверка неопределённой записи: **1 passed**, resume
отклонён с `FLOW_RECONCILE_REQUIRED` без повторной записи. Полный
`make test-integration` — **72 passed, 1 skipped** (273,60 с), включая миграцию,
fresh/upgrade и renderer sandbox/network-none; пересоздание контейнеров требует
явного opt-in. Новая проверка неопределённой записи добавлена после начала этого
полного прогона и выполнена отдельно. Повторный `make test-e2e` — **15 passed**,
LOCAL_APPS_STOPPED; аудит с axe и проверкой отсутствия горизонтального overflow
на 1440/768/375 px, включая quote, partial, comparison, issue-to-task и retest.

Ошибки, исправленные при разработке: потеря JSON checkpoint после SQL flush могла
создавать повторные дочерние задания — ссылки теперь сохраняются новым dict в той
же транзакции, regression проверяет единственность каждого child; первый браузерный
тест не находил select по label и зависал на cleanup — селектор и таймаут cleanup
исправлены. В первом полном E2E после добавления фильтра статус задачи тест выбрал
фильтр вместо поля задачи: **14 passed, 1 failed**; селектор уточнён, повторный
полный прогон прошёл. Первая финальная проверка остановилась на форматировании нового теста;
ruff format исправил файл и следующий `make check` прошёл. Предыдущий intermittent
`PermissionError` теста process group в этом полном запуске не воспроизвёлся;
причина прежнего сбоя остаётся неизвестной.

T09 остаётся **IN_PROGRESS** до завершения обязательной приёмки и CI; для этого
среза remote CI не запускался. Доступен только явно помеченный synthetic flow:
live crawl/провайдеры и CMS не включены; допуск публичного обхода относится к T13.
CSV выдаёт ограниченную страницу. Изменения находятся в рабочем дереве, PR/commit
не создавался; merge/deploy не выполнялись. Задача T10 не начата.

#### Приёмка T09 (14.12.2026)

Перед публикацией проверены состав изменений (48 файлов), отсутствие локальных
секретов и точное совпадение дерева Git с проверенной локальной версией.
[Draft PR №32](https://github.com/appleman9709/seo-soft/pull/32) открыт поверх T08;
коммит реализации — `0499926484100aaa27ab1cb5daba0d25eb62de15`.

Дополнительная локальная проверка в Chromium: full-аудит с лимитом 2 HTML и без
JS/PSI дошёл до partial. По ссылке «Продолжить» сохранены ID и режим; после
увеличения лимита до 4, новой оценки и запуска получены новые ID задания и
отчёта. Ответ API для исходного отчёта совпал с сохранённым до продолжения.
**1 passed** (59,4 с), `MIGRATION_OK`, `LOCAL_APPS_STOPPED`. Первый запуск
окружения остановился из-за отсутствующего сокета выключенной Colima; существующий
профиль запущен. Временной конфигурации Playwright требовался режим ES modules;
после его включения сценарий прошёл без изменений приложения.

**Статус: DONE, 14.12.2026.** Для коммита реализации прошли
[CI ветки](https://github.com/appleman9709/seo-soft/actions/runs/49259673595) и
[CI PR](https://github.com/appleman9709/seo-soft/actions/runs/49259702253):
в каждом `checks` и `local-stack` завершились с **success**. Ubuntu: 207 Python unit,
4 contracts, 54 web, 57 security, 1 load; сборка, OpenAPI, проверка секретов и
зависимостей прошли. В полном интеграционном наборе **73 passed, 1 skipped**:
это включает регрессию неопределённой записи; пропущено только opt-in пересоздание
контейнеров. Renderer probe прошёл, Chromium E2E — **15 passed**, локальные
процессы тестов остановлены. Новых ошибок приложения при финальной приёмке нет.

Границы приёмки: полный и быстрый режимы проверены на явно синтетических данных;
CSV экспортирует отфильтрованную страницу. Live-пилот остаётся в T13. PR открыт
черновиком, без merge/deploy. Следующий ID — **T10 (TODO)**, не начат.

### 4.22. T10 — GSC OAuth и импорт

15.12.2026 · Codex · **IN_PROGRESS**. Зависимости T03/T05 закрыты.
Первый срез — [чтение одного дня](./packages/backend/src/seo_optimus_backend/gsc/importer.py)
через переданную асинхронную функцию. Без обращения к аккаунту Google.
Раздельные total, page, query, query_page и query_page_country_device для web;
ограниченные страницы, проверка даты и размерности, взвешенная позиция.
Пустой день не становится нулём. Повтор ключа, исчерпание лимита или ошибка
посередине чтения не выдают префикс за полный день. 401 требует переподключения,
429 помечается отдельно. Даже final относится только к доступным верхним строкам.

Исправления: после сверки с [Search Analytics](https://developers.google.com/webmaster-tools/v1/searchanalytics/query)
добавлена обязательная группировка по date для first_incomplete_date; дата проверяется
и снимается с ключа измерений. Исходные замечания Ruff (импорты и длина строк)
исправлены. [Тесты](./tests/unit/test_gsc_importer.py): 6 passed на синтетических
ответах. Итоговый `make check` PASS: 213 Python, 4 contracts, 54 web, 57 security,
1 load, lint/types/OpenAPI/secret-scan/build. Миграции, интеграционные, E2E и
удалённый CI этого среза не запускались.

#### Подключение тестового ресурса (15.12.2026)

**T10 IN_PROGRESS.** Реализован отдельный [локальный симулятор](./apps/api/src/seo_optimus_api/gsc.py)
readonly-подключения и [выбор ресурса в настройках](./apps/web/src/components/gsc-fixture.tsx).
Доступ только владельцу в режиме dev auth. Одноразовые state и code, PKCE S256,
срок 5 минут, блокировка строки, выбор только из разрешённых ресурсов, версия
при изменении и отключении, журнал действий. Миграция 0009: составной FK проекта,
FORCE RLS. Обновлены API, DATABASE, SECURITY, OpenAPI и клиент.

Проверки: make migrate PASS; 12 интеграционных тестов подключения и миграций
прошли (fresh, 0008→0009, drift, чужой проект, подмена, истечение, replay,
неверный ресурс и устаревшая версия). Chromium gsc.spec.ts — 1 passed:
подключение, выбор и отключение; LOCAL_APPS_STOPPED. make check PASS
(213 Python, 4 contracts, 54 web, 57 security, 1 load, lint/types/build,
OpenAPI/secret scan). Полные integration/E2E и remote CI этого среза не запускались.

Ошибки исправлены: запрос времени вызывал преждевременный SQL flush до заполнения
expires_at; время теперь получаем перед изменениями. Исправлены форматирование
миграции/теста и лишнее условие TypeScript. Повторные проверки прошли.

#### 15.12.2026 — дневной импорт GSC (fixture), T10 IN_PROGRESS

Владелец запускает из настроек импорт за день и видит прогресс в Jobs.
API допускает 1–31 день и до пяти разных срезов. Worker фиксирует один
день и срез вместе с checkpoint. Повторная доставка не удваивает метрики;
новый импорт заменяет исправленные значения. В пределах задания watermark
ведётся отдельно по срезам до первого предварительного дня. При 429 или
неполном чтении прежние факты сохраняются. Это только синтетические данные.

Проверки: `make migrate`, `make openapi`, `make check` прошли (213 Python,
4 contracts, 54 web, 57 security, 1 load; lint, typecheck и сборка).
PostgreSQL: 14 тестов подключения, импорта и миграций, включая чистую БД,
0009 → 0010, проверку схемы, RLS, повторную доставку, исправление значений,
429 и отключение. Playwright GSC: 1 прошёл, прогресс 4/4. `git diff --check` прошёл.

Ошибки: mypy обнаружил возможный пустой heartbeat при записи; добавлена
проверка перед использованием. Форматирование Ruff исправлено. Повторные
локальные проверки прошли. Удалённый CI и live smoke не запускались.

#### 15.12.2026 — квоты URL Inspection (fixture), T10 IN_PROGRESS

Внутренний [сервис резервирования](./packages/backend/src/seo_optimus_backend/gsc/inspection.py)
проверяет права владельца, проект и выбранный property. Критичные страницы
идут первыми. Лимиты на скользящие 60 секунд и 24 часа задаются сервером,
по умолчанию равны нулю. Блокировка подключения и журнал проекта защищают
от двойного расхода; повтор страницы в течение суток не списывает квоту.

Проверки: `make migrate`, `make check` (213 Python, 4 contracts, 54 web,
57 security, 1 load, lint, typecheck, build), `git diff --check` прошли.
PostgreSQL: 2 теста GSC прошли, включая одновременные заявки, приоритет,
оба окна и их истечение, чужой домен и неизвестный ID.
Ошибки: Ruff исправил порядок импортов, mypy выявил обращение к clock
через неэкспортирующий модуль теста; исправлено прямым импортом.
Повторные проверки прошли. Удалённый CI и live smoke не запускались.

#### 15.12.2026 — серверный адаптер Google OAuth, T10 IN_PROGRESS

[Адаптер](./packages/backend/src/seo_optimus_backend/gsc/oauth.py) формирует
URL согласия readonly с PKCE S256, однократно принимает state (10 минут),
обменивает код, обновляет access token и обрабатывает отзыв. Локальный
refresh token хранится под AES-256-GCM с внешним ключом. При неизвестном
исходе отзыва он заблокирован без автоповтора. См. [ограничения](./SECURITY.md).
cryptography объявлена прямой зависимостью без изменения версии.

Проверки: 2 теста с синтетическим транспортом прошли (PKCE, границы проекта
и пользователя, replay, expiry, шифрование, refresh, отзыв и timeout).
Они входят в make check: 215 Python, 4 contracts, 54 web, 57 security,
1 load; lint, mypy, typecheck и сборка прошли. git diff --check прошёл.
Ошибка Ruff E501 устранена. Изменений схемы БД и API нет; интеграционные,
E2E, удалённый CI и live smoke не запускались.

#### 15.12.2026 — маршруты OAuth и HTTPS-транспорт, T10 IN_PROGRESS

Добавлены [connect/callback](./apps/api/src/seo_optimus_api/google.py),
привязка state к Bearer и защищённой одноразовой cookie, повторная проверка
ADMIN, аудит ссылки на grant и фиксированный 303 в настройки. Обновлены
OpenAPI, клиент и [контракт](./API.md). [Транспорт](./packages/backend/src/seo_optimus_backend/gsc/google_transport.py)
не принимает сторонние адреса и не повторяет POST. Адаптер отключён по умолчанию.

Проверки: make migrate, make openapi, git diff --check; 6 профильных тестов
(3 unit, 3 PostgreSQL) прошли, включая подмену cookie, replay, запрет
редиректов и лимит ответа. На одном прогоне make check тест остановки
дочернего процесса получил PermissionError от os.killpg. Изолированный
повтор прошёл без изменения теста; причина разового сбоя не установлена.
Полный повтор make check прошёл: 216 Python, 4 contracts, 54 web,
57 security, 1 load, lint, typecheck и сборка.

#### 15.12.2026 — HTTPS BFF для Google OAuth, T10 IN_PROGRESS

Добавлены кнопка владельца в настройках, [BFF](./apps/web/src/lib/google-bff.ts)
и маршруты connect/callback. Включение — только через GSC_WEB_ORIGIN
в процессе web. Проверяются HTTPS, Host, Origin, URL Google и адрес возврата.
Основная сессия остаётся Strict; промежуточная страница очищает адрес
и выполняет same-origin POST. Входной callback исключён из журналов Next dev.
Условия для прокси и API описаны в SECURITY.md и API.md.

Проверки: полный повтор make check прошёл (216 Python, 4 contracts,
57 web, 57 security, 1 load, lint, typecheck, build); git diff --check прошёл.
Разовая проверка Chromium через локальный TLS-прокси и синтетический API:
переход с другого сайта без Strict cookie → POST с сессией → 303 в настройки;
один вызов callback, тестового кода в stdout/stderr Next start нет.
Ошибки: исправлены ESLint и 403 из-за Origin: null при no-referrer —
после очистки URL применяется same-origin. Тест остановки дочернего
процесса один раз упал, полный повтор прошёл без изменения этого теста.

#### 15.12.2026 — защита grant и сверка отзыва, T10 IN_PROGRESS

[Хранилище](./packages/backend/src/seo_optimus_backend/gsc/grants.py):
отдельный ключ AES-256-GCM на каждый refresh token, интерфейс для внешней
защиты ключа, запрет отката на локальный ключ при ошибке внешнего адаптера.
[Сверка](./packages/backend/src/seo_optimus_backend/gsc/oauth.py) сохраняет
подтверждение до удаления карантина. Неизвестный исход после перезапуска
не приводит к новому запросу или разблокировке. Аудит — только по UUID.

Проверки: make migrate, 3 PostgreSQL-теста GSC, git diff --check прошли.
Полный повтор make check: 218 Python (включая 5 OAuth), 4 contracts, 57 web,
57 security, 1 load, lint, typecheck и сборка прошли. Проверены подмена
шифротекста и контекста, отказ хранилища, тайм-аут, повторная сверка.
Ошибка первого прогона: PermissionError в тесте остановки дочернего процесса;
повтор прошёл без изменения теста. Причина нестабильности не устранена.

#### 15.12.2026 — реестр OAuth и восстановление SQL, T10 IN_PROGRESS

Миграция 0011: проектные UUID grant под принудительным RLS, без токенов.
[Реестр](./packages/backend/src/seo_optimus_backend/gsc/registry.py) сохраняет
pending до обмена кода. После отката SQL владелец может восстановить active
по проверенному секрету через [API](./API.md) без повторного вызова Google.
Утрата активного секрета ведёт в карантин. Обновлён клиент OpenAPI.

Проверки: make migrate, make openapi, make check (218 Python, 4 contracts,
57 web, 57 security, 1 load, lint, typecheck и сборка), git diff --check.
17 PostgreSQL-тестов прошли: чистая БД, 0010 → 0011, проверка схемы,
RLS, отказ не-владельцу, откат после записи секрета, повторная сверка,
карантин и страницы 25+1. После расширения тестов Ruff и mypy прошли.
Ошибки: исправлен порядок импортов Ruff. Сбой callback 500 воспроизведён
намеренно; восстановление проверено. E2E и удалённый CI не запускались.

#### 15.12.2026 — отзыв OAuth через реестр, T10 IN_PROGRESS

Владелец может получить список grant и отозвать выбранный через [API](./API.md).
[Реестр](./packages/backend/src/seo_optimus_backend/gsc/registry.py) сериализует
запросы по UUID и учитывает локальное подтверждение после отката SQL.
При отказе или тайм-ауте статус quarantined, а не revoked. Сверка проверяет
доверенный источник без повторного отзыва. Обновлены OpenAPI и TS-клиент.

Проверки: make migrate, make openapi, make check (218 Python, 4 contracts,
57 web, 57 security, 1 load, lint, typecheck, build), git diff --check прошли.
7 тестов GSC на PostgreSQL прошли, включая запрет не-владельцу, параллельные
DELETE, тайм-аут, отказ, положительное подтверждение и откат после записи
квитанции. После расширения теста повторены Ruff и mypy.
Ошибки: исправлены порядок импортов и длина строки Ruff. HTTP 500 в тесте
отката вызван намеренно; повторный DELETE восстановил статус без отправки.

#### 15.12.2026 — управление подключениями GSC в настройках, T10 IN_PROGRESS

Добавлены [список](./apps/web/src/components/google-grants.tsx) с пагинацией,
статусы и подтверждение отзыва с отменой для владельца. HTTPS BFF проверяет
Origin, Host, сессию и UUID. Карантин показан отдельно от подтверждённого
отзыва; при неизвестном исходе предлагается обновить список без повтора
DELETE. Ошибки симулятора отделены от OAuth. По умолчанию интерфейс выключен.

Проверки: make check прошёл (218 Python, 4 contracts, 59 web, 57 security,
1 load, lint, typecheck и сборка), git diff --check прошёл. Разовая проверка
Chromium через локальный HTTPS с синтетическим API: отмена — 0 DELETE,
подтверждение — 1 DELETE, карантин без повторной кнопки; для не-владельца
раздел скрыт. Ошибки ESLint (обработчики событий и проверка nullable)
исправлены. PostgreSQL, удалённый CI и live smoke не запускались.

#### 15.12.2026 — выбор сайта Search Console, T10 IN_PROGRESS

[Адаптер Sites](./packages/backend/src/seo_optimus_backend/gsc/properties.py)
и [форма выбора](./apps/web/src/components/google-property.tsx) для владельца.
Список ограничен подходящими сайту проекта Domain и URL-prefix property.
Перед первой записью сервер повторно проверяет доступ. Миграция 0012,
аудит, API и TS-клиент обновлены. Транспорт Sites по умолчанию выключен.

Проверки: make migrate, make openapi, make check (219 Python, 4 contracts,
59 web, 57 security, 1 load, lint, typecheck и сборка), git diff --check.
PostgreSQL: 14 проверок миграций (включая 0011 → 0012 и RLS) и 8 GSC
прошли. Проверены потеря прав, чужой домен, повторный выбор и отзыв grant.
Chromium с локальным HTTPS и синтетическим API: один PATCH, выбранный сайт
сохранился после обновления. Ошибки: исправлен порядок импортов Ruff,
открытых ошибок проверок нет. Удалённый CI и live smoke не запускались.

#### 15.12.2026 — Search Analytics для OAuth grant, T10 IN_PROGRESS

[Адаптер](./packages/backend/src/seo_optimus_backend/gsc/analytics.py),
POST /gsc/sync, задание gsc.sync, клиент и запуск из настроек. Перед каждым
днём и срезом worker проверяет ADMIN, активность grant, адрес проекта и доступ
к property. Миграция 0013: отдельная gsc_grant_daily с forced RLS.
Замена среза и checkpoint атомарны. При 429 и потере доступа история сохранена.
В отличие от целевой роли E запуск пока только для владельца (как и grant).

Проверки: make migrate, make openapi, make check (220 Python, 4 contracts,
60 web, 57 security, 1 load, lint, typecheck и сборка), git diff --check.
23 PostgreSQL-теста прошли: 15 миграционных (включая 0012 → 0013 и RLS)
и 8 GSC. Проверены повторный импорт, изоляция fixture, повторная доставка,
429, потеря прав и отзыв до старта. Chromium через локальный HTTPS
с синтетическим API: один запрос на четыре среза и переход в Jobs.
Ошибки: исправлены вывод общего типа ORM в mypy, сортировка импортов Ruff
и проверка типа даты формы в ESLint. Повторные проверки прошли.

#### 15.12.2026 — общая конфигурация и готовность GSC, T10 IN_PROGRESS

[Фабрика адаптера](./packages/backend/src/seo_optimus_backend/gsc/runtime.py)
используется локальными API и Celery. Worker получает адаптер внутри процесса,
без передачи ключей в очередь. По умолчанию Google выключен. При включении
API, web и CLI worker показывают checks.gsc. Несовпадение конфигурации
или отсутствие процесса блокирует запуск импорта (503 GSC_WORKER_NOT_READY).
Проверка локальная: она не подтверждает доступ к Google. Обновлены OpenAPI,
клиент, [контракт](./API.md) и [правила хранения](./SECURITY.md).

Проверки: make migrate, make openapi, make check (223 Python, 4 contracts,
61 web, 57 security, 1 load, lint, typecheck, сборка), git diff --check.
8 интеграционных тестов GSC прошли, включая отказ до постановки в очередь.
Разовая проверка на отдельных API, web и Celery с синтетическими ключами:
готовность up, реальная локальная очередь работает; при подмене отметки
worker — ready 503, CLI сообщает неготовность, live 200. Временные ключи
удалены, запущенные процессы и профиль Colima остановлены.

Ошибки: исправлены путь Redis в тестовой конфигурации, порядок импортов
и сравнение bytes со строкой в разовой проверке CLI. Повторные прогоны
успешны. Удалённый CI и live smoke Google не запускались.

#### 15.12.2026 — квоты импорта по OAuth grant, T10 IN_PROGRESS

[Ограничитель запросов](./packages/backend/src/seo_optimus_backend/gsc/quota.py)
проверяет в Redis скользящие окна клиента OAuth (секунда, минута, 10 минут,
сутки) и минутные лимиты проекта, инициатора и сайта. Допуск нужен перед
refresh, Sites и каждой страницей Search Analytics при импорте. Без
GSC_IMPORT_LIMITS запуск закрыт; при отказе Redis нет обращения к Google.
Настройки входят в подпись worker. Обновлены API, клиент и сообщения UI.
[Конфигурация и границы](./SECURITY.md): локальные счётчики не заменяют
квоты Cloud project, Google user и оценку нагрузки самим провайдером.

Проверки: make migrate (новой миграции нет), make openapi, make check
(224 Python, 4 contracts, 61 web, 57 security, 1 load, lint, typecheck,
сборка) и git diff --check прошли. 13 интеграционных тестов GSC на локальных
PostgreSQL и Redis прошли. Из 16 конкурентных попыток при лимите 1 прошла
одна. Проверены истечение окон, независимость лимитов, несовпадение настроек,
отказ Redis (имитация), остановка перед второй страницей без записи префикса.
Ошибки: исправлены форматирование Lua и импорты Ruff, тип элемента Redis
в тесте mypy. Повторные проверки прошли. E2E, удалённый CI и Google live
smoke не запускались. Локальные сервисы остановлены.

#### 15.12.2026 — ротация ключей OAuth grant, T10 IN_PROGRESS

Реализованы [версии локальных ключей](./packages/backend/src/seo_optimus_backend/gsc/grants.py)
и POST rotate-key для владельца проекта. API и worker сверяют набор ключей.
По умолчанию ротация выключена. Версию выбирает сервер, смена выполняется
атомарно под блокировкой grant, карантин сохраняется. Обновлены OpenAPI,
TS-клиент и [инструкция по восстановлению](./SECURITY.md).

Проверки: make migrate (без новой миграции), make openapi, git diff --check,
повтор make check (226 Python, 4 contracts, 61 web, 57 security, 1 load,
lint, typecheck и сборка) прошли. 15 интеграционных тестов GSC с PostgreSQL
и Redis прошли. Проверены переходы 0 → 1 → 2, недоступный старый ключ,
подмена версии, несовпадение API и worker, параллельные запросы, отказы
до замены и после неё, перезапуск без старой версии и сохранение карантина.

Ошибки: Ruff исправил порядок импортов. Первый make check остановился на
PermissionError в test_terminate_stops_descendant_after_leader_exit.
Изолированный и полный повторы прошли без изменения теста; причина
нестабильности не устранена. Сервисы остановлены. Реальные ключи не менялись.
E2E, удалённый CI и live smoke не запускались.

#### 15.12.2026 — адаптер AWS KMS и восстановление, T10 IN_PROGRESS

Добавлен [AWS KMS через KeyWrapper](./packages/backend/src/seo_optimus_backend/gsc/kms.py)
на уже установленном boto3. Адаптер выключен по умолчанию. API и worker
сверяют упорядоченный список разрешённых ключей. Ключ данных защищается
до обмена кода Google. При недоступности KMS нет перехода на локальный
ключ. После записи токена pending восстанавливается через recover без
повторного обмена. Ротация между ARN проверяет новую запись до замены.
Обновлены [настройки](./SECURITY.md), [контракт](./API.md), OpenAPI и TS-клиент.

Проверки: make migrate (без новой миграции), make openapi, make check
(228 Python, 4 contracts, 61 web, 57 security, 1 load, lint, typecheck,
сборка), git diff --check прошли. 16 интеграционных тестов GSC на PostgreSQL
и Redis прошли. Проверены отказ до обмена, отказ чтения после записи, повтор
сверки, отказ ротации, чтение только новым ключом, подмена контекста
и несовпадение конфигураций. AWS SDK проверен через Stubber, Google и KMS
в интеграционных тестах синтетические. Локальные сервисы остановлены.

Ошибки: mypy обнаружил несовместимость параметра конфигурации с типами
botocore и неточные типы тестового клиента. Endpoint задан явно и проверен
при подмене через окружение; типы исправлены. Ruff исправил порядок импортов.
Повторные проверки прошли. Реальные AWS/IAM и Google, E2E и удалённый CI
не проверялись. Автопереноса локальных grant в KMS нет.

#### 15.12.2026 — проверка подтверждений отзыва Google RISC, T10 IN_PROGRESS

[Источник подтверждений](./packages/backend/src/seo_optimus_backend/gsc/receipts.py)
читает подписанные события из закрытого каталога. Включается явно в API и
worker. Сверка проверяет RS256, доверенный ключ, issuer, OAuth client ID
и полный хеш refresh-токена из карантина. Префикс или событие об аккаунте
недостаточны. При недоступности источника ответ 503, при неверной подписи
409; секрет остаётся заблокированным. После восстановления повторный
recover сохраняет квитанцию и меняет статус без повторного отзыва.
Обновлены [контракт](./API.md), OpenAPI, TS-клиент и [настройки](./SECURITY.md).

Проверки: make migrate (без новой миграции), make openapi, make check
(230 Python, 4 contracts, 61 web, 57 security, 1 load, lint, typecheck,
сборка) и git diff --check прошли. 17 интеграционных тестов GSC на
PostgreSQL и Redis прошли. Синтетические RSA-подписи: проверены неверные
ключ, issuer, audience и хеш, изоляция проектов, отсутствие каталога,
восстановление, сохранность карантина и повтор после перезапуска.

Ошибки: Python 3.15 при строгих предупреждениях отклонил обычный Base64
с символом + при заданном альтернативном алфавите. Разделены Base64
и Base64url, смешанный и неканонический ввод отклоняется. Повторы прошли.
Сервисы остановлены. E2E, удалённый CI, реальные Google и AWS не запускались.
Внешняя доставка событий и обновление доверенных ключей пока не настроены.

#### 16.12.2026 — вход в GSC без dev-login, T10 IN_PROGRESS

[Серверные сессии](./packages/backend/src/seo_optimus_backend/identity/sessions.py)
и [HTTPS BFF](./apps/web/src/app/auth/session/route.ts) принимают одноразовое
подтверждение OIDC-шлюза с MFA. Проверяются issuer, audience, RS256, kid,
iat, exp, sub и jti. Redis ограничивает повторный обмен и хранит шифротекст;
браузер получает только защищённую cookie. Выход отзывает сессию.
Обновлены клиент OpenAPI, экран входа и [контракт доверия](./SECURITY.md).
Для GSC_ENABLED=1 API требует управляемую сессию, без fallback на dev-login.

Проверки: make migrate (без новой миграции), make openapi, make check
(231 Python, 4 contracts, 61 web, 57 security, 1 load, lint, typecheck
и сборка), git diff --check прошли. 18 интеграционных тестов с PostgreSQL
и Redis: проверены однократный обмен при гонке, отсутствие MFA, неверные
claims, привязка callback к сессии, отказ Redis, истечение и выход.
Разовая проверка Chromium через локальный TLS-прокси с синтетической
подписью: вход, атрибуты cookie, выход и отказ при повторном использовании
старой cookie. Отдельно прошёл Playwright gsc.spec.ts (1, fixture).

Ошибки: Ruff исправил порядок импортов. Повторная диагностика IDE не ответила;
проверки CLI, включая mypy и TypeScript, прошли. Реальный IdP и его MFA не подключены, production не развёрнут. Внешние
Google, AWS, RISC и удалённый CI не запускались. Локальные процессы остановлены.

#### 16.12.2026 — итоговая сверка T10 и регрессия

**Владелец: Codex. Статус: DONE, 16.12.2026.** Проверены критерии T10 из
[TASKS.md](./TASKS.md) и относящаяся к импорту часть FR-03. T11 не начат.

| Критерий | Результат локальной проверки |
|---|---|
| OAuth, PKCE, readonly | Проверены точный scope, S256, срок, повтор state, callback из другого проекта и другой сессии, выход и MFA. [OAuth](./tests/unit/test_google_oauth.py), [сессия](./tests/integration/test_browser_session.py). |
| Выбор property | Только активный grant владельца, доступные Domain/URL-prefix, повторная проверка при сохранении и импорте. [Интеграция](./tests/integration/test_google_routes.py). |
| Дневные данные, пагинация, lag | [Проверка пяти срезов](./tests/integration/test_gsc_sync.py) за два дня: неполный query не сдвинул watermark других срезов. После финализации сохранены все 10 ID, дублей нет. |
| Ошибки | [Импортёр](./tests/unit/test_gsc_importer.py): 401, 429, 503, повтор страницы, пустые и некорректные ответы. При незавершённом чтении старые факты не заменены. |
| URL Inspection | Помимо fixture добавлена [бронь для активного grant](./packages/backend/src/seo_optimus_backend/gsc/inspection.py). Проверены конкурентные подключения, приоритет критичных страниц, изоляция проектов, чужой URL, истечение окон и отзыв grant. Вызов Inspection и отчёты — T11. |

Изменения по итогам сверки: ограничения Inspection для сайта и Google Cloud
проекта задаются отдельно через GSC_INSPECTION_LIMITS; по умолчанию выключены.
Уточнено отличие от плановой роли E: запуск импорта в T10 ограничен владельцем
в соответствии с доступом к grant и RLS. Сканер исходников учитывает также
локальные ключи GSC, секрет OAuth и временную сессию AWS. Настройка —
[SECURITY.md](./SECURITY.md), команды — [README.md](./README.md).

**Локальная приёмка пройдена 16.12.2026.** Результаты финальных прогонов:

- `make check` — 232 Python, 4 contracts, 61 web, 58 security, 1 load;
  Ruff, ESLint, mypy, TypeScript, сборка, secret scan и OpenAPI без ошибок.
  `make openapi`, `make audit-dependencies` и `git diff --check` прошли.
  В аудите зависимостей Python, Node и renderer замечаний нет.
- `make test-integration` — 98 passed, 1 skipped (290,96 с), включая
  миграции с чистой БД и предыдущих версий, RLS, Redis, реальный worker,
  сбои сервисов и восстановление. Единственный пропуск — необязательное
  пересоздание контейнеров с RUN_LOCAL_INFRA_RECREATE=1. В исходном прогоне
  до добавления двух сценариев было 96 passed, 1 skipped.
- `make test-e2e` — 16 passed, LOCAL_APPS_STOPPED. После расширения
  [сценария GSC](./tests/e2e/gsc.spec.ts) повторно запущен только он:
  1 passed, RU/EN, 1440/768/375 px, проверены фокус, отсутствие горизонтального
  переполнения и axe. Результат не прибавляется к общему числу E2E.
- Отдельно 35 профильных проверок GSC, сессий и миграций прошли; это
  подмножество интеграционного набора. Локальные приложения и Colima остановлены.

Ошибки и ограничения: обнаружен и устранён пробел — прежнее резервирование
Inspection было только у fixture. Исправлен порядок импортов Ruff. Диагностика
IDE не ответила, CLI-проверки прошли. Все внешние провайдеры имитированы;
необязательные live smoke Google, IAM, OIDC и RISC не выполнялись.

#### 16.12.2026 — удалённая приёмка T10

Ветка `codex/t10-gsc-import` опубликована от T09 (`6d03c0d`) без merge и deploy.
[Коммит реализации](https://github.com/appleman9709/seo-soft/commit/43ab73440ae65ffa38a3c23443e3607656bba628)
и [CI ветки](https://github.com/appleman9709/seo-soft/actions/runs/49835429259).
Изменено 98 файлов. Перед публикацией проверены состав, git diff --check
и make secret-scan. Локальные секреты, кэш и бинарные файлы не включены.

Ошибка публикации: Git по HTTPS не нашёл учётные данные. Использован
авторизованный GitHub-коннектор. Он создал другой SHA коммита, поэтому
после fetch отдельно проверены родитель и идентичность деревьев:
локальный `80b8f84` и удалённый `43ab734` имеют одинаковый tree
`f0724d7fb863b5797f3a13f7ba3fc74a930ddd04`. Расхождений в файлах нет.

[checks](https://github.com/appleman9709/seo-soft/actions/runs/49835429259/job/153554442275)
— SUCCESS: 232 Python, 4 contracts, 61 web, 58 security, 1 load, статические
проверки, сборка, OpenAPI, сканирование секретов и аудит зависимостей.

[local-stack](https://github.com/appleman9709/seo-soft/actions/runs/49835429259/job/153555606462)
— SUCCESS на Ubuntu: 98 интеграционных тестов прошли (383,51 с), пропущен
один необязательный сценарий пересоздания контейнеров RUN_LOCAL_INFRA_RECREATE.
Все 16 сценариев Chromium прошли (1,8 мин), включая GSC с проверками axe.
Подтверждено LOCAL_APPS_STOPPED. Ошибок CI нет.

**T10 DONE, 16.12.2026.** Оба обязательных задания CI завершились успешно
для реализации 43ab734. Live smoke опционален; реальные Google, IdP, RISC,
AWS/IAM, production и CMS не подключались. Закрытие T10 не означает допуск
к production. PR, merge и deploy на этом шаге не выполнялись.

### 4.23. T11 — GSC analytics и обзор

**17.12.2026 · Codex · IN_PROGRESS** · ветка `codex/t11-gsc-analytics`.
T09 и T10 закрыты. Первый срез — сравнение равных периодов — выполнен.

- [Метрики](./packages/backend/src/seo_optimus_backend/gsc/metrics.py):
  один integration_id, web, один grain и общие фильтры для обоих периодов.
  CTR считается по суммам, позиция взвешивается по показам. Пропуски
  не заменяются нулями. Предварительные значения видны по дням; неполный
  период не выдаётся за полный, его итоги и разница недоступны.
- [Миграция 0014](./infra/migrations/versions/0014_gsc_metrics.py) согласует
  READ из API с RLS: читателю проекта доступны сохранённые показатели,
  но не OAuth grant и не запись. Fixture по-прежнему отдельно, только dev/ADMIN.
- [Сравнение](./apps/web/src/components/gsc-comparison.tsx) открывается
  из настроек выбранного сайта. RU/EN, дневные строки, статусы и разница
  CTR в процентных пунктах. Обновлены OpenAPI, TS-клиент и [API](./API.md).

Проверки: make migrate, make openapi, git diff --check и повтор make check
прошли (242 Python, 4 contracts, 61 web, 58 security, 1 load, lint, типы,
скан секретов и сборка). 46 профильных интеграционных тестов прошли:
чистая БД, 0013 → 0014, RLS, отзыв прав, изоляция источников, подключений,
проектов и срезов. [Playwright GSC](./tests/e2e/gsc.spec.ts) — 1 passed:
на тестовых данных CTR 25%, позиция 2,5; предыдущая дата отсутствует,
вместо дельт прочерки. Проверены смена языка, axe и мобильная ширина.

Ошибки: совпавшие имена модулей pytest/mypy устранены переименованием
интеграционного теста. Ruff исправил импорты. Первый make check и отдельный
запуск test_terminate_stops_descendant_after_leader_exit завершились
PermissionError при os.killpg на macOS. Полный повтор прошёл без изменения
этого теста; причина нестабильности не устранена. Диагностика IDE не ответила;
проверки типов CLI прошли. Сервисы остановлены.
Удалённый CI, весь набор E2E и live Google для этого среза не запускались.

#### 17.12.2026 — отчёты по запросам и страницам, T11 IN_PROGRESS

[Серверный отчёт](./packages/backend/src/seo_optimus_backend/gsc/reports.py)
группирует сохранённые данные по запросу или странице за два равных периода.
Отдельные маршруты для Google и fixture, общая область доступа с metrics.
Одинаковые фильтры применяются до группировки. Включены строки только
прошлого периода; отсутствие не становится нулём. Для неполной строки
показаны наблюдаемые дни без расчёта изменения. Курсор привязан к параметрам.
[Обзор](./apps/web/src/components/gsc-comparison.tsx) и [фильтры](./apps/web/src/components/gsc-filters.tsx)
поддерживают RU/EN, смену группировки, первую и следующую страницы.
Обновлены OpenAPI, TS-клиент и [контракт](./API.md).

Проверки: make migrate (без новой миграции), make openapi, повтор make check
(242 Python, 4 contracts, 61 web, 58 security, 1 load, lint, typecheck,
сборка, секреты и OpenAPI) и git diff --check прошли. 46 профильных
интеграционных тестов прошли: PostgreSQL, RLS, отзыв доступа, разные
источники, одинаковые клики на границе страниц, несовместимый курсор,
фильтры страны и устройства, расчёт CTR и позиции. Playwright gsc.spec.ts —
1 passed: запросы и страницы, точные фильтры, отсутствие строк, смена языка,
мобильная ширина и axe. Проверка пагинации — на API, а не на малом наборе UI.

Ошибки: исправлены аннотации типов агрегатов SQLAlchemy и сужение типа
устройства в TypeScript. Ruff исправил импорты. IDE не ответила; CLI прошли.
Сервисы остановлены. Весь набор E2E, удалённый CI и live Google не запускались.
Ограничения: только сохранённые верхние строки; после переимпорта начать
с первой страницы, поскольку данные между запросами могут меняться.

#### 17.12.2026 — аномалии GSC, T11 IN_PROGRESS

[Правила gsc-change-v1](./packages/backend/src/seo_optimus_backend/gsc/anomalies.py)
применяются к сводке и каждой строке отчёта отдельно. Используются только
равные финальные периоды с одинаковыми фильтрами, предыдущий строго раньше
текущего. Пропуски, предварительные данные, пересечение периодов и малая
выборка не выдают ложное «аномалий нет». Для каждого сигнала [интерфейс](./apps/web/src/components/gsc-anomalies.tsx)
показывает исходные значения, изменение и порог. Обновлены [API](./API.md),
OpenAPI, TS-клиент и DESIGN. Пороги — эвристика приложения, не доказательство
причины изменений. Для разрезов сохраняется ограничение верхних строк GSC.

Проверки: make migrate (новой миграции нет), make openapi, make check
(250 Python, 4 contracts, 61 web, 58 security, 1 load, lint, типы, сборка,
секреты и OpenAPI), git diff --check прошли. 46 профильных интеграционных
тестов прошли. Проверены точные пороги, падение до нуля, неизвестная позиция,
неполные периоды и противоположные изменения страниц при стабильной сводке.
Playwright GSC — 1 passed, включая RU/EN, неполные данные, axe. Дополнительно
Chromium на синтетической сводке (375 и 1440 px): CTR 10% → 7% показан
как −3 п. п., позиция 5,1 → 2,1 как улучшение. LOCAL_APPS_STOPPED.

Ошибки: Ruff исправил сортировку импортов. Диагностика IDE не ответила;
CLI-проверки прошли. Удалённый CI, полный E2E и live Google не запускались.
Новых блокирующих ошибок среза нет.

#### 17.12.2026 — выборочный URL Inspection, T11 IN_PROGRESS

[Обработчик](./packages/backend/src/seo_optimus_backend/gsc/inspect_worker.py)
проверяет один URL за транзакцию. Допускаются проектные страницы из среза
page выбранного grant или публичного обхода. Перед отправкой проверяются
права, активность подключения, доступность property и бронь Redis. Повтор
задания не дублирует результат. Неизвестный вердикт, пропуск и ошибка разделены.
[Миграция 0015](./infra/migrations/versions/0015_gsc_inspections.sql) —
история с составными FK, уникальностью job/page и forced RLS.
[Выбор страниц и результаты](./apps/web/src/components/google-inspection.tsx)
доступны в настройках и Jobs. Обновлены OpenAPI, клиент и документация.
Как и у импорта, запуск пока только владельцем, а не плановой ролью E:
право доступа к grant не расширялось. Результаты — для читателей проекта.

Проверки: make migrate, make openapi, повтор make check (255 Python,
4 contracts, 61 web, 58 security, 1 load; lint, типы, сборка, скан секретов
и OpenAPI) и git diff --check прошли. 48 профильных интеграционных тестов
прошли, включая 17 миграционных (чистая БД, 0014 → 0015, RLS).
[Сценарий проверки](./tests/integration/test_gsc_inspection.py): приоритет,
идемпотентность, повтор доставки, неизвестный вердикт, 429, исчерпание
квоты, чужой проект и отзыв доступа. Playwright GSC fixture — 1 passed.
Отдельный Chromium 375 px через HTTPS с синтетическим API: выбор URL,
один POST с ID, переход в Jobs и просмотр результата. LOCAL_APPS_STOPPED.

Ошибки: исправлены тип Select в SQLAlchemy, тип набора отрицательных тестов
mypy и сужение состояния ошибки TypeScript. Ruff исправил импорты.
Диагностика IDE не ответила, проверки CLI прошли. Весь E2E, удалённый CI
и live Google не запускались. Без конфигурации квот проверки выключены.
Для старых импортов без зарегистрированных page_id потребуется переимпорт
среза page. Отправки на индексацию нет.

#### 17.12.2026 — сводный дашборд проекта, T11 IN_PROGRESS

[Сводка](./packages/backend/src/seo_optimus_backend/overview.py) и
[страница обзора](./apps/web/src/components/project-overview.tsx) показывают
клики, показы, CTR, позицию, график по дням и покрытие периода. Используется
только total/Web одного подключения. По умолчанию — до 28 дней по последнюю
сохранённую дату. Пропуски и предварительные дни отмечены отдельно.
Fixture и реальные данные не объединяются. Последний завершённый или
частичный аудит показан с покрытием обхода и проверок. Счётчик и первые
пять открытых групп исключают задачи done без изменения исходного аудита.
Обновлены [API](./API.md), OpenAPI, TS-клиент, SECURITY и DESIGN.

Проверки: make migrate (новой миграции нет), make openapi, make check
(255 Python, 4 contracts, 61 web, 58 security, 1 load, lint, typecheck,
скан секретов и сборка), git diff --check прошли. 54 профильных теста
интеграции прошли: изоляция проектов и источников, выбор подключения,
неполный период, пустой обзор и пересчёт после закрытия задачи.
Playwright audit.spec.ts и gsc.spec.ts — 2 passed. Проверены переход
в отчёт, смена языка с сохранением дат, детализация, axe, отсутствие
горизонтального переполнения на ширинах 1440, 768 и 375 px.
LOCAL_APPS_STOPPED, профиль Colima остановлен.

Ошибки: при первой проверке тест сравнивал строковый UUID из JSON
с объектом UUID. Исправлено сравнение, повтор прошёл. Ruff исправил
форматирование. Диагностика IDE не ответила; CLI прошли. Весь набор
интеграции и E2E, удалённый CI и live-провайдеры в этом срезе не запускались.
Нагрузочный норматив p95 на production-объёме пока не подтверждён.

#### 18.12.2026 — итоговая сверка T11 и FR-03

**Codex · DONE, 18.12.2026.** Зависимости T09 и T10 закрыты. Проверены
критерии [T11](./TASKS.md) и [FR-03](./PRD.md) по сохранённым данным.

| Критерий | Локальная проверка |
|---|---|
| Подключение и повторный импорт | Сценарии T10: OAuth readonly, выбор property, повторная доставка, лимиты и отказ в доступе. Проверено разделение источников. |
| Сравнения и график | Одинаковая длина и фильтры, CTR по суммам, позиция с весом показов, пропуски и предварительные дни отдельно от наблюдаемых нулей. |
| Запросы и страницы | [API-тест](./tests/integration/test_gsc_metrics_api.py): разные grain и подключения не суммируются, курсор привязан к выборке, ключи прошлого периода не теряются. |
| Аномалии | [Граничные примеры](./tests/unit/test_gsc_anomalies.py): пороги и исходные значения, нет ложных выводов для малой выборки, неполных и перекрывающихся периодов. |
| URL Inspection | [Проверка worker](./tests/integration/test_gsc_inspection.py): критичные URL первыми, повторная проверка property, карантин доступа, дедупликация, 429, квота, неизвестный вердикт и сохранение результата. Запуск — только владелец, чтение — READ. |
| Обзор | [Новый сквозной тест](./tests/integration/test_gsc_overview.py): в одном проекте аудит с открытыми проблемами и два 28-дневных импорта. Получены 56 кликов против 28, CTR 4% против 2%, позиция 3 при дневных значениях 2 и 12 с весами 90 и 10. В режиме реальных источников эта выборка не видна. |

Дополнительный замер API через TestClient: один прогрев, затем 50
последовательных чтений обзора с синтетическими данными за 56 дней и аудитом.
Медиана 42,7 мс, p95 62,8 мс, максимум 128,4 мс. Это отдельный локальный
замер с постоянными данными, не доказательство NFR-02 при production-нагрузке.

Проверки: make check — 379 passed (255 Python, 4 contracts, 61 web,
58 security, 1 load), Ruff, ESLint, mypy, TypeScript, сборка, секреты и
OpenAPI прошли. make audit-dependencies — замечаний OSV/npm для проверенных
зависимостей нет. Новая проверка обзора прошла также отдельно в профильном
наборе из 26 тестов; пересекающиеся прогоны не суммируются.

**Локальная приёмка T11 пройдена 18.12.2026.**

- `make test-integration` — 102 passed, 1 skipped (295,47 с), включая
  свежие миграции и обновление до 0015, RLS, реальные локальные процессы,
  очередь и восстановление после отказов сервисов. Единственный пропуск —
  принудительное пересоздание контейнеров при RUN_LOCAL_INFRA_RECREATE=1,
  отключённое по умолчанию. Новый сквозной тест обзора добавлен после
  сбора этого набора и прошёл отдельно. Всего проверено 103 разных
  интеграционных сценария без учёта повторов.
- `make test-e2e` — 16 passed (1,8 мин), Chromium, включая отчёты,
  сравнение, обзор, переходы к аудиту, доступность axe и адаптивность.
  LOCAL_APPS_STOPPED. Профиль Colima остановлен.
- `git diff --check` и повторный скан секретов прошли. Проверены состав
  изменений и отсутствие локальных конфигураций и бинарных артефактов.

Ошибки: новых падений тестов не было. Диагностика IDE не ответила;
проверки Ruff и mypy повторены для добавленного теста, успешно. Историческая
ошибка os.killpg на macOS в этом прогоне не воспроизвелась. Реальные
Google, AWS, IdP и CMS не подключались.

#### 18.12.2026 — удалённая приёмка T11

После подтверждения пользователя опубликована ветка
[codex/t11-gsc-analytics](https://github.com/appleman9709/seo-soft/tree/codex/t11-gsc-analytics)
от T10 (`b03f5da`). Перед отправкой проверены состав 55 файлов,
`git diff --check` и `make secret-scan` — без замечаний.

Ошибка публикации: Git по HTTPS не нашёл учётные данные. Использован
подключённый GitHub-коннектор. После fetch подтверждено, что локальный
`4fb305f` и [опубликованный коммит](https://github.com/appleman9709/seo-soft/commit/b2cf7b4e973ef115f06985bb3ace6b60656e9a1a)
имеют одинакового родителя и дерево `a58f9699be3f195c22d5bd81b9aeb4c90a244b84`.
Различий в содержимом нет.

[CI ветки](https://github.com/appleman9709/seo-soft/actions/runs/50245648011):
[checks](https://github.com/appleman9709/seo-soft/actions/runs/50245648011/job/154968522301)
— SUCCESS. 379 тестов (255 Python, 4 contracts, 61 web, 58 security,
1 load), lint, типы, сборка, OpenAPI, скан секретов и аудит зависимостей прошли.

[local-stack](https://github.com/appleman9709/seo-soft/actions/runs/50245648011/job/154969355243)
— SUCCESS на Ubuntu. 103 интеграционных теста прошли за 324,56 с, включая
новый тест обзора. Пропущен только необязательный сценарий пересоздания
контейнеров (RUN_LOCAL_INFRA_RECREATE). Все 16 сценариев Chromium прошли
за 1,8 мин, подтверждено LOCAL_APPS_STOPPED.

**T11 DONE, 18.12.2026.** Оба обязательных задания CI зелёные на `b2cf7b4`.
Ошибок в CI нет. Внешние провайдеры имитировались. Live-доступ, IAM,
доставка RISC и production-нагрузка не проверялись. PR, merge и deploy
не выполнялись.

**Следующий шаг — T12 (TODO): OpenAI orchestrator, FR-14.** Зависимости
T03, T08 и T11 закрыты. Первый срез — контракт Responses-адаптера,
строгий формат ответа и проверка ссылок на проектные доказательства
на синтетических примерах, включая недопустимые ссылки и prompt injection.
Реализация T12 не начата.

## 5. Этапы реализации и условия перехода

Оценки взяты из [ROADMAP.md](./ROADMAP.md): для одного опытного разработчика с Codex, без календарных обязательств. Последовательный диапазон — 17–31 неделя; уточнять после T00 и первых измерений. Возможность независимых ветвей ниже описывает зависимости, а не поручение запускать несколько агентов.

| Этап | Задачи и порядок | Результат и gate | Ориентир |
|---|---|---|---|
| R0 Foundation | T00 → T01 → T02; затем T03 и T04; T05 после T00–T04 | Локальный стек/CI, изоляция tenants, durable jobs, бюджеты, UI shell, SSRF и observability baseline; negative cross-tenant, recovery и cost tests | 1–2 недели |
| R1 MVP / P0 | T06 → T07 → T08 → T09; GSC T10 → T11; T12 → T13 с учетом зависимостей ниже | Полезный аудит, GSC, задачи и чат; 500-URL complete fixture, 5 000-URL restart/resume, честный partial; GSC mock и разрешенный smoke для live-подключения; CMS writes отсутствуют | 3–5 недель |
| R2 Semantic / P1 | T14 → T15; затем T16 и T17 | Импорт и provenance, интенты, SERP-кластеры с overrides, Hidden Gems, версионированные briefs; 20 brief eval cases | 2–4 недели |
| R3 Content / P1 | T18 → T19; T20 и T21 по своим зависимостям; T22 после T19–T21 | Scoped RAG, draft/QA, Schema и link proposals, diff/export; неподтвержденные claims блокируют готовность; запись на сайт отсутствует | 3–5 недель |
| R4 Scale & GEO / P2 | T23 → T24/T25/T26; T26 → T27; затем T28 | 10K mock checks, resume и учет состояний ≥99% без повторного billed submit; Radar cohorts/denominators; GEO с evidence | 3–5 недель |
| R5 Controlled write / P3 | T29 → T30 → T31; затем T32 и опциональный T33 | WordPress sandbox, точная версия approval, backup/readback, conflict/reconciliation/rollback, kill switch; high-risk bypass исключен | 3–6 недель |
| R6 Production readiness | T34 → T35 → T36 при закрытых зависимостях включаемых функций | Staging, нагрузка, restore drill, security/privacy gate, разрешенный пилот и sign-off; включение функций по отдельности | 2–4 недели |

### 5.1. Уточненный порядок R0–R1

Для исполнения использовать столбец Depends в [TASKS.md](./TASKS.md), а не сокращенную строку critical path:

1. T01 начинается после T00; T02 — после T01.
2. T03 требует T02; T04 требует T01 и T02. T05 завершается только после T00–T04. Изоляцию, redaction и базовые проверки вводить в своих задачах до T05.
3. T06 требует T02 и T05. T07 — T06 и T03. T08 — T06 и T07. T09 — T04 и T08.
4. T10 требует T03 и T05; ветка GSC независима от завершения crawler UI. T11 требует T10 и T09.
5. T12 требует T03, T08 и T11. T13 — T09, T11 и T12.

Первый исполняемый срез — только T00. Дальше T01, затем T02; расширение первого спринта зависит от фактической приемки и доступной емкости.

### 5.2. Контроль зависимостей последующих этапов

- T14 требует T03/T10; T15 — T14/T12. Легкий SERP snapshot adapter для кластеризации входит в T15 и объединяется с общим адаптером в T23; не создавать зависимость T15 → T23 → T15.
- T16 требует T14/T15/T11; T17 — T15/T12. T18 можно выполнять после T05/T12, не дожидаясь всех задач семантики.
- T19 требует T17/T18; T20 — T08/T18/T12; T21 — T06/T15/T12; T22 — все T19–T21.
- T23 требует T03/T14/T15; T24 — T23/T04; T25 — T23; T26 — T03/T12/T23; T27 — T26; T28 — T20/T27/T08.
- T29 требует T22/T03/T05; T30 — T29; T31 — T30/T29; T32 — T29/T31; T33 — T31.
- T34 требует T13/T24/T27/T31; T35 — T34/T05/T33; T36 — T34/T35/T28. Если функция, включая auto policy T33, отложена, явно оформить ее исключение из релиза, выключенный флаг и применимость R6-gates по правилу [TASKS.md](./TASKS.md). Не считать отсутствующую реализацию прошедшей тесты.

## 6. Контракты, которые нужно закреплять до реализации модуля

| Область | Обязательный контракт | Когда |
|---|---|---|
| Identity и scope | OIDC validation; роли как permission sets; project membership; non-owner DB role без BYPASSRLS; transaction-local scope и защита от pool reuse | T01 |
| Jobs | PostgreSQL — source of truth; outbox, lease/heartbeat/reaper; `queued`, `running`, `retry_wait`, `succeeded`, `partial`, `failed`, `canceled`; cancel flag отдельно; SSE sequence и polling | T02 |
| Расходы | Quote с expiry/rate version, атомарные workspace/project caps, reservation/ledger, unknown receipt hold, kill switch | T03 |
| API/client | `/api/v1/projects/{project_id}/…`, Pydantic validation, stable error codes, cursor default 50/max 200, `Idempotency-Key`, `If-Match`, 202 + Location; client из OpenAPI | С T01, далее в каждой задаче |
| Аудит | `full` по умолчанию, общий deadline null; durable frontier; sampling обозначен; limit/missing coverage → partial; resume — новый связанный job с checkpoint lineage, исходный отчет сохраняется | T06–T09 |
| GSC | Раздельные grains/property totals, idempotent upsert, CTR по суммам, позиция взвешена по impressions; completeness/lag, missing ≠ 0 | T10–T11 |
| AI | Strict tool/output schemas, evidence allowlist, prompt/model/schema versions, scope сервера, шаги/токены/расходы ограничены; tool limit max 100 отдельно от API max 200 | T12 и последующие AI-задачи |
| Семантика/контент | Provenance, provisional при отсутствии SERP, ручные overrides, immutable versions, approved источники, claim binding и YMYL review | T14–T22 |
| SERP/Radar | Unknown отдельно от not_in_depth; model/mode/locale/repeats и cohorts раздельно; нулевой denominator дает null; citations только наблюдаемые | T23–T28 |
| CMS | Owned verified domain, capability, immutable patch/base hash, approval/expiry, свежая revision, backup, durable intent, receipt/readback; rollback — новое согласуемое изменение | T29–T33 |

Числа стоимости в примерах [API.md](./API.md) иллюстративны и не являются тарифами. SQL-пример из [DATABASE.md](./DATABASE.md) не заменяет полную миграцию.

До соответствующих задач требуется конкретизация контрактов, пока описанных укрупненно:

- T01: схемы CRUD/membership/domain verification/permission matrix закреплены в API/DATABASE/SECURITY (4.13); локальная и remote CI приемка пройдены.
- T02/T03: domain enums, quote/reservation связь и единая транзакция job/reservation закреплены в API/DATABASE и миграциях 0003/0004; приёмка закрыта (4.14–4.15).
- T08/T09: контракты сравнения аудитов, issue detail/retest, расширенная модель coverage и lineage продолжения.
- T18: безопасный upload/finalize, approval версий источников и удаление данных из vectors/objects/caches.
- T29–T33: типизированные patches, capability matrix адаптеров и представление ограниченной auto policy без обхода approval.

Уточнения вносить в исходные спецификации вместе с реализацией; не придумывать непроверенные внешние endpoints, цены, модели или возможности CMS.

## 7. Стратегия проверки и доказательства

Для каждой задачи запускать соответствующие проверки и сохранять команду, дату, результат и ограничения в [TASKS.md](./TASKS.md). Полная Definition of Done включает согласованные код/миграции/API/client/UX, тесты и документацию, зеленый CI и отсутствие открытых high/critical security defects.

| Уровень | Что проверять |
|---|---|
| Каждый срез | Lint/typecheck, unit и contract tests; стабильные ошибки, серверная валидация, OpenAPI drift; дополнительные проверки по измененной области |
| Данные и права | Fresh migration и upgrade previous, составные FK, RLS/missing scope, cross-tenant API/worker/storage/retrieval/export/cache; отзыв прав и pool reuse |
| Надежность/стоимость | Duplicate delivery, crash/restart, lease expiry, отмена, SSE reconnect, idempotency same/different payload, concurrent caps, unknown receipt и reconciliation |
| Crawler/security | Robots/redirects/DNS rebinding/IPv4/IPv6/metadata endpoints, Playwright subresources/WebSocket, bounds, secret redaction, XSS/CSV injection |
| UX | Loading/success/empty/partial/stale/error/forbidden, RU/EN, 1440/768/375 px, keyboard/focus, axe и ручная проверка основных сценариев |
| AI evals | Golden evidence и injection fixtures, refusal/malformed/invalid IDs/YMYL; valid schema ≥99% успешных outputs; ноль неразрешенных tools/утечек/выдуманных evidence/write bypass; 30 ручных примеров на major release, цель ≥90% acceptable |
| Пилот/эксплуатация | Разрешенные данные и бюджет, ручная проверка качества, реальные расходы, restore, runbooks и acceptance sign-off |

Ключевые численные gates из [PRD.md](./PRD.md):

- T13: 100% доступных URL закрытого fixture из 500 URL; ожидаемые проверки выполнены или обоснованно not_applicable. На 5 000 URL — restart/resume без дублирования результатов и оплаченных операций. Измерять runtime/throughput/memory/coverage без общего дедлайна по умолчанию.
- T24: 10K mock SERP checks с resume, ≥99% корректно учтенных состояний, без повторного billed submit.
- T34: списки проектов/задач p95 <500 мс при 20 параллельных пользователях и 100k issues; dashboard p95 <2 с; восстановление RPO 24h / RTO 4h. 99,5% месячной доступности API — целевой SLO после пилота, требует эксплуатационного измерения.
- T35: обязательные security integration suites проходят полностью; открытых critical/high defects нет.

## 8. Открытые решения и безопасные значения по умолчанию

| Решение | До какого момента | Если решение или доступ отсутствует |
|---|---|---|
| Рабочие инструменты и CI-репозиторий | T00 | Зафиксировать блокер; не подтверждать запуск и CI без проверки |
| Hosting/region и production auth | R0 / до staging | Локальный Compose, OIDC dev issuer/mock, production отсутствует |
| Rate cards, аккаунты и тестовые бюджеты | T03 и до каждого live adapter | Нулевой платный бюджет, явно помеченные mock providers |
| Первый сайт, право на crawl, нагрузка и GSC property | T10/T13 | Только fixtures; live-пилот не выполнен. Rentacars.kz, ServiceAuto.kz и Sber-Invest.kz — кандидаты без подтвержденного доступа |
| Keyword/SERP provider, рынки, устройства и Яндекс | T14/T15/T23/T25 | CSV fallback, provisional clusters; непроверенные платные возможности отключены |
| Model IDs, schema support и grounding/search | T12/T26 и при смене модели | Конфигурируемые mock; live capability выключена до проверки; regression eval перед включением |
| Утвержденные знания, права на источники, YMYL reviewer | T18/T19 | Не допускать неподтвержденные источники и claims к готовому контенту |
| CMS/plugin APIs и approver roles | T29/T30 | WordPress sandbox; остальные CMS export-only; high-risk блокируется без отдельного reviewer |
| Auto-apply policy | T33 | Выключено; только после P3 acceptance и отдельного решения Owner |
| Retention/резидентность/правовые условия | До production | Значения [SECURITY.md](./SECURITY.md) и [DATABASE.md](./DATABASE.md); чувствительные production-данные не подключать |

## 9. Завершение задач и следующий шаг

После каждого Txx обновлять шаблон статуса в [TASKS.md](./TASKS.md): status, owner, даты, acceptance evidence, измененные файлы, ограничения и следующая зависимость. При незакрытой обязательной приемке задача остается IN_PROGRESS или BLOCKED с объяснением; готовность отдельных частей не равна DONE.

**T00–T11 — DONE, 18.12.2026.**
Реализация, проверки, ошибки и ограничения T06 — 4.18; T07 — 4.19; T08 — 4.20; T09 — 4.21.
T10 — 4.22; T11 — 4.23. Локальная и удалённая приёмка пройдены. Следующий ID — **T12**, TODO.
Production/live providers/CMS не подключались;
merge/deploy не выполнялись.
