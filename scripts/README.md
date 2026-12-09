# Служебные команды

Каталог для setup, seed, проверки конфигурации и генерации контрактов.
Шаг 8 T00: команды объединены [Makefile](../Makefile). Все targets выполняют
реальные проверки и возвращают nonzero при ошибке; низкоуровневые uv/pnpm команды сохранены.

Доступные сейчас команды проверки каркаса приведены в [README](../README.md).

На шаге 4 добавлен [init_local_infra.py](./init_local_infra.py): одноразовая
генерация случайных dev credentials для Compose. Повторный запуск сохраняет
исходные файлы; небезопасный или неполный набор отклоняется. Значения не печатаются.
Для Garage setup дополнительно создает приватный производный RPC env-файл из
существующего ключа; несовпадение/symlink/небезопасные права отклоняются без перезаписи.
Запуск и восстановление описаны в [infra README](../infra/README.md).

Шаг 5: [init_local_probe.py](./init_local_probe.py) создает локальную неадминистративную
DB роль для readiness; [check_local_queue.py](./check_local_queue.py) проверяет исполнение
синтетического UUID реальным bootstrap worker. Запуск через locked uv из корня.
Raw ошибки с DSN/credentials не печатаются; команды — в [README](../README.md).

Шаг 6: [check_config.py](./check_config.py) проверяет настройки offline, exit 0/1,
без вывода значений. `--check-secrets` дополнительно проверяет приватные файлы
runtime credentials; это не проверка доступности сервисов. При invalid configuration
возвращается `CONFIG_INVALID`. Формат и приоритеты — в [README](../README.md#конфигурация).

Шаг 7: [migrate_local.py](./migrate_local.py) — `sql`, `upgrade`, `current`, `check`.
Только fixed local operator; API/worker не запускают миграции. Alembic config без DSN
и secrets; downgrade bootstrap запрещен. [export_openapi.py](./export_openapi.py)
экспортирует текущие routes offline; [openapi.mjs](./openapi.mjs) связывает экспорт
с закрепленным генератором, `--check` отклоняет schema/client drift без перезаписи.
Команды и границы — в [README](../README.md#миграции-и-контракты).

[configure_local.py](./configure_local.py) создает отсутствующий `.env` из безопасного
примера, сохраняет существующие значения/credentials и отклоняет symlinks/invalid config.
[dev.py](./dev.py) управляет своим API/worker/web: Compose healthy/probe setup,
readiness, process-group cleanup при сигнале/сбое, private logs с redaction check.
Существующий worker или занятый порт не захватываются. `--infra-only` запускает только
Compose/probe setup; `--no-infra` используется Playwright с подготовленными сервисами;
`--production` выбирает Next start; `--smoke` проверяет очередь и завершает свои приложения.
Compose/volumes после остановки supervisor сохраняются. Это local dev supervisor, не T02 job engine.
[check_local_stopped.py](./check_local_stopped.py) проверяет worker PID и порты после
e2e, ничего не останавливает и дает nonzero при неполном teardown.

T05: `python -m scripts.scan_secrets` (offline working-tree scan) и
`python -m scripts.audit_dependencies` (explicit OSV/npm package metadata network)
используются Make/CI, выводят только sanitized result codes и advisory IDs/counts.
Backup primitives [backup_drill.py](./backup_drill.py) не являются production CLI:
принимают только generated UUID test DBs, используются integration fixture,
не умеют restore application DB. Docker context выбран явно для macOS/Ubuntu;
pg_dump/restore не передаёт credentials в argv. AES key живёт только в RAM fixture,
archive private0600 удаляется вместе со своим temporary directory.
