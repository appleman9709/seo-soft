SHELL := /bin/sh
.DEFAULT_GOAL := help
.DELETE_ON_ERROR:
# Tests and dev share the bootstrap worker/Compose; never mutate them concurrently.
.NOTPARALLEL:

UV ?= uv
PNPM ?= pnpm
DEV_ARGS ?=
ifeq ($(shell uname -s),Darwin)
DOCKER_CONTEXT ?= colima-seo-optimus
else
DOCKER_CONTEXT ?= default
endif
export DOCKER_CONTEXT
export NEXT_TELEMETRY_DISABLED := 1

PYRUN = $(UV) run --locked --all-packages

.PHONY: help setup dev infra-up migrate lint typecheck test test-integration test-e2e test-security test-load openapi openapi-check build browser-install check
.PHONY: secret-scan audit-dependencies
.PHONY: renderer-build

help:
	@printf '%s\n' 'setup: locked dependencies + safe local config (no services)' 'dev: Compose + web/API/worker; Ctrl+C stops owned apps' 'infra-up / migrate: local services / explicit bootstrap migration' 'lint / typecheck / test: offline source checks' 'test-integration: local DB/Redis/S3/runtime, includes dependency stop/recovery' 'browser-install / test-e2e: Chromium / real local browser smoke' 'test-security / test-load: bootstrap-only synthetic checks' 'openapi: generate and compare; openapi-check: compare only' 'check: offline lint/typecheck/test/security/load/contracts/build'

setup:
	$(UV) sync --locked --all-packages
	$(PNPM) install --frozen-lockfile --ignore-scripts
	$(PYRUN) python -m scripts.configure_local

infra-up:
	$(PYRUN) python -m scripts.dev --infra-only

dev:
	$(PYRUN) python -m scripts.dev $(DEV_ARGS)

migrate:
	$(PYRUN) python -m scripts.migrate_local upgrade

lint:
	$(PYRUN) ruff check .
	$(PYRUN) ruff format --check .
	$(PNPM) lint

typecheck:
	$(PYRUN) mypy
	$(PNPM) typecheck

test:
	$(PYRUN) pytest tests/unit
	$(PNPM) --filter @seo-optimus/contracts test
	$(PNPM) --filter @seo-optimus/web test

build:
	$(PNPM) build

renderer-build:
	$(PYRUN) python -m scripts.build_renderer

test-integration: infra-up migrate build renderer-build
	RUN_LOCAL_INFRA_TESTS=1 RUN_LOCAL_MIGRATION_TESTS=1 RUN_LOCAL_RUNTIME_TESTS=1 RUN_LOCAL_RUNTIME_FAILURE_TESTS=1 $(PYRUN) pytest tests/integration

browser-install:
	$(PNPM) exec playwright install chromium

test-e2e: infra-up migrate build
	$(PNPM) exec playwright test --config tests/e2e/playwright.config.ts
	SEO_API_PORT=18100 SEO_WEB_PORT=13100 $(PYRUN) python -m scripts.check_local_stopped

test-security:
	$(PYRUN) pytest tests/security

test-load:
	$(PYRUN) pytest tests/load

openapi:
	$(PNPM) openapi
	$(PNPM) openapi:check

openapi-check:
	$(PNPM) openapi:check

secret-scan:
	$(PYRUN) python -m scripts.scan_secrets

audit-dependencies:
	$(PYRUN) python -m scripts.audit_dependencies

check: lint typecheck test test-security test-load secret-scan openapi-check build
