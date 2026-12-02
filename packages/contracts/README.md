# Общие API-контракты

Локальный пакет `@seo-optimus/contracts` подключен к web через `workspace:*`.
Экспортируются `./client` (openapi-fetch) и `./schema` (generated wire types), а также metadata.

Шаг 7: [OpenAPI JSON](./schemas/openapi.json) — детерминированный offline export
реализованного FastAPI 3.1. Только `/health/live` и `/health/ready` (200/503), stable
operation IDs `healthLive`/`healthReady`. [Generated types](./src/schema.ts) создаются
openapi-typescript; [client](./src/client.ts) принимает loopback port, без произвольных URL.
Клиент используется web; типы не заменяют runtime validation remote JSON.

Из корня: `pnpm openapi` генерирует JSON/types; `pnpm openapi:check` проверяет оба
артефакта без перезаписи (exit 1 при drift). Нужны locked dev dependencies, сервисы и
credentials не нужны. Не редактировать generated files и не копировать wire types вручную.
`pnpm --filter @seo-optimus/contracts typecheck` и `test` проверяют типы и synthetic fetch:
safe request options, 503 без retry, abort, invalid port.

openapi-typescript 7.13.0 требует peer TypeScript ^5.x, поэтому закреплен с 5.9.3
в [tools/openapi](../../tools/openapi/package.json). Приложения/contracts используют
TypeScript 6.0.3; peer checks сохранены. Клиент — openapi-fetch 0.17.0.
Официальные [CLI docs](https://openapi-ts.dev/cli) и
[client docs](https://openapi-ts.dev/openapi-fetch/). Business routes добавляются в T01+.

Структура monorepo и текущие проверки описаны в [корневом README](../../README.md).
