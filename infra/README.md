# Локальная инфраструктура

Шаг 4 T00: [Compose](./compose/compose.yaml) запускает реальные локальные сервисы.
API/web/worker entrypoints добавлены в шаге 5; запуск — в [README](../README.md). Данные smoke — синтетические;
внешние SEO/LLM/GSC API и production CMS не используются.

| Сервис | Закрепленный образ | Адрес с хоста | Данные |
|---|---|---|---|
| PostgreSQL 17.12 + pgvector 0.8.7 | pgvector/pgvector:0.8.7-pg17-bookworm | 127.0.0.1:15432 | postgres_data |
| Redis 8.2.11 | redis:8.2.11-alpine | 127.0.0.1:16379 | redis_data, AOF, fsync always, noeviction |
| Garage 2.6.0 / S3 | dxflrs/garage:v2.6.0 | http://127.0.0.1:13900 | garage_data, metadata + objects |

В [Compose](./compose/compose.yaml) закреплены multiarch manifest digests;
проверен linux/arm64. Общий лимит RAM сервисов — 1472 MiB, Docker VM — 4 GiB.
В таблице default ports; переопределения `SEO_POSTGRES_PORT`, `SEO_REDIS_PORT`,
`SEO_STORAGE_PORT` общие для приложений и Compose. При конфликте сначала выяснить
владельца порта; публикация всегда 127.0.0.1. Внутри Compose адреса postgres:5432,
redis:6379, storage:3900 остаются фиксированными.

## Запуск

Из корня репозитория, с установленными Python, Docker и Compose:

```bash
python3 scripts/init_local_infra.py
uv run --locked --all-packages python scripts/check_config.py
DOCKER_CONTEXT=colima-seo-optimus docker compose -f infra/compose/compose.yaml config --quiet
DOCKER_CONTEXT=colima-seo-optimus docker compose -f infra/compose/compose.yaml up -d --wait --wait-timeout 120
DOCKER_CONTEXT=colima-seo-optimus docker compose -f infra/compose/compose.yaml ps
```

Для другого локального Docker runtime задайте его context. Команды рассчитаны на
локальный dev daemon. Глобальный context не переключается. Colima seo-optimus
подготовлена на шаге 1; если VM остановлена, запустите `colima start seo-optimus`.
`--wait-timeout` ограничивает ожидание запуска инфраструктуры, не длительность аудита.

Контракт `.env` и process overrides — в [README](../README.md#конфигурация).
При использовании корневого `.env` добавляйте `--env-file .env` после `docker compose`
во всех командах, чтобы явно выбрать тот же файл. Без `.env` действуют defaults.
Перед Compose запускайте `check_config.py`: собственная подстановка Compose не заменяет
валидацию конфигурации приложений. Изменение опубликованных портов требует повторного
`up -d --wait` и перезапуска приложений; credential files/volumes сохраняются.

Генератор создает случайные credentials только один раз в игнорируемом
каталоге `.data/compose` (0700, файлы 0600), не выводит значения и не заменяет
существующие. Частичный набор, symlinks или небезопасные права вызывают ошибку.
Нужно восстановить исходные файлы; повторная генерация поверх существующих volumes
не является ротацией. Храните эти файлы вместе с локальными данными.

Postgres использует Compose secret/password file, Redis — ACL с SHA-256 password hash
и отдельный password file для health/smoke. Garage получает default S3 key через
локальный env_file, RPC secret — через файл. Env_file доступен администратору Docker
в metadata контейнера; это dev-механизм, production требует vault/KMS.
Не сохраняйте вывод полного `docker compose config` или полного `docker inspect`:
они могут раскрыть environment. Для валидации используйте `config --quiet`.
Compose secrets здесь — локальные file mounts, а не зашифрованный vault.

## Проверки

```bash
DOCKER_CONTEXT=colima-seo-optimus RUN_LOCAL_INFRA_TESTS=1 uv run --locked --all-packages pytest tests/integration/test_local_infra.py -v
```

[Integration smoke](../tests/integration/test_local_infra.py) проверяет фактические
Engine mappings и доступность localhost-портов, health и named volumes,
pgvector distance внутри откатываемой транзакции, успешную авторизацию и отказ с
неверным паролем PostgreSQL/Redis, S3 PUT/GET/DELETE, отказ анонимного чтения/list
и неверной подписи, права файлов/idempotent setup, отсутствие секретов в service logs.
Нужен curl с `--aws-sigv4` (доступен с 7.75); подпись выполняет curl, credentials
передаются через stdin. Proxy и curlrc отключены для локальных запросов.
Без флага весь integration-файл пропускается; default unit tests сеть не используют.

Отдельная проверка сохранности **пересоздает три dev-контейнера**:

```bash
DOCKER_CONTEXT=colima-seo-optimus RUN_LOCAL_INFRA_TESTS=1 RUN_LOCAL_INFRA_RECREATE=1 uv run --locked --all-packages pytest tests/integration/test_local_infra.py -v
```

Она записывает синтетические SQL row/Redis key/S3 object, проверяет смену container IDs
и readback из тех же volumes, затем удаляет только собственные fixtures с UUID.
Обычный smoke не пересоздает контейнеры. Остальные данные и bucket не удаляются.

## Хранилище и границы

На native Linux Compose file secrets сохраняют UID владельца host-файла.
[Redis entrypoint](./compose/redis-entrypoint.sh) перед privilege drop копирует
ACL в приватный tmpfs `/run/seo-redis` (0700/0600, owner redis), затем вызывает
официальный entrypoint. Это не меняет host credentials/права и не пишет secrets
в Redis data volume. Integration проверяет чтение ACL после сброса capabilities.

Garage с cap_drop ALL получает RPC key через отдельный `.data/compose/garage-rpc.env`
(0600). Setup создает его из существующего `garage_rpc_secret` без смены ключа;
несовпадающий или небезопасный файл требует восстановления исходной конфигурации.
RPC env-файл, как и S3 env-файл, не выводить, не коммитить и не включать в inspect/logs.
Поддержка GARAGE_RPC_SECRET сверена с [официальным руководством Garage](https://github.com/deuxfleurs-org/garage/blob/main-v2/doc/book/reference-manual/configuration.md).

S3: region `garage`, path-style addressing, private bucket `seo-optimus-local`.
Access/secret key находятся в `.data/compose/garage.env`; не коммитить и не копировать
их в prompt/logs. Public website и admin HTTP отключены, RPC слушает только loopback
внутри storage-контейнера. Включены read-only root filesystem и drop ALL capabilities
для Garage. Сервисы используют отдельную bridge-сеть; это не egress sandbox краулера.
`internal: true` проверен и отклонен: на данном Engine он убирает фактическую
публикацию localhost-портов, необходимых будущим приложениям с хоста.

Postgres DB `seo_optimus`, роль `postgres` — bootstrap operator, не runtime app role.
С шага 5 [setup](../scripts/init_local_probe.py) создает `seo_optimus_probe` для SELECT 1,
пароль — `.data/runtime/postgres_password` (0600); API не читает operator password.
С шага 7 [миграция](./migrations/versions/0001_bootstrap.py) постоянно включает
pgcrypto/vector; команды — в [README](../README.md#миграции-и-контракты).
Business app/migrate/backup roles и tenant RLS еще не реализованы. Infra smoke
по-прежнему выполняет свои изменения внутри ROLLBACK.
Redis не является source of truth jobs. Scoped object permissions/signed URLs,
tenant isolation, durable jobs, backup/restore и production HA проверяются в T01/T02/T05+.

Garage выбран по [официальному quick start](https://garagehq.deuxfleurs.fr/documentation/quick-start/),
поскольку [MinIO Community больше не поддерживается](https://github.com/minio/minio).
Проверены только перечисленные S3-возможности; полный AWS S3 parity не заявляется.
Образы: [pgvector](https://github.com/pgvector/pgvector#docker),
[Redis](https://hub.docker.com/_/redis); механизм [Compose secrets](https://docs.docker.com/reference/compose-file/secrets/).

## Остановка и диагностика

```bash
DOCKER_CONTEXT=colima-seo-optimus docker compose -f infra/compose/compose.yaml stop
DOCKER_CONTEXT=colima-seo-optimus docker compose -f infra/compose/compose.yaml up -d --wait --wait-timeout 120
```

`stop`, `down` без `--volumes` и пересоздание контейнеров сохраняют named volumes.
`down --volumes`, удаление volumes или credential files приводит к потере данных
или доступа; автоматический reset не предусмотрен. Smoke не удаляет volumes.
Health checks: SQL SELECT 1, authenticated Redis PING, доступ к metadata private bucket
через Garage RPC; отдельный S3 readback подтверждает HTTP/data path.
При unhealthy проверьте `compose ps`, приватные credentials, свободные порты и ресурсы VM.
Для просмотра service logs используйте `compose logs --tail 100`; не включайте shell tracing
или verbose HTTP с credentials. Ошибки sandbox требуют штатного разрешения выполнения,
а не переустановки Developer Tools. С шага 8 доступны `make infra-up`, `make dev`,
`make migrate`, `make test-integration` и `make test-e2e`; инструкции и troubleshooting —
в [README](../README.md#ci-и-troubleshooting). Ctrl+C завершает только приложения supervisor,
Compose остается работать. Volumes/credentials автоматически не удаляются.

Другие каталоги: [migrations/](./migrations/) — bootstrap Alembic; [deployment/](./deployment/) —
будущий staging/production; [observability/](./observability/) — T05.

T05 observability пишет metadata-only JSON logs/spans и OTel count/duration/status
metrics в private supervisor logs. Нет public/global metrics endpoint или remote
collector с tenant IDs; для production нужны отдельные restricted collector,
rotation/retention/alert delivery и проверка key custody. `make test-integration`
включает encrypted disposable SQL/object restore; local Garage conditional PUT,
private signed GET/anonymous deny и readback проверяются реально. Production
backup/RPO/RTO/HA и изолированный browser egress этими fixtures не подтверждаются.

T06: новая forward revision0005_crawl, metadata/RLS/host slot. Существующие DDL
snapshots/credentials/volumes не меняются. Применение локально: make migrate.
Production provisioning и operator-owned definer role остаются отдельным gate.

## T07 isolated renderer

make renderer-build builds [renderer](./renderer/Dockerfile), pinned official
Playwright1.65.1 multiarch base, minimal npm lock audited with dependencies.
Private ignored .data/runtime/renderer.json binds source fingerprint/image ID;
no image binary committed. Runtime flags/seccomp rationale in [SECURITY](../SECURITY.md).
Fresh/previous0005→0006 migration preserve existing crawl rows.
