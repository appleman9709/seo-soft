"""Synthetic failure/timeout fixtures: no external services or real credentials."""

import asyncio
import os
from pathlib import Path
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from seo_optimus_api.main import create_app
from seo_optimus_backend.health import (
    Dependency,
    Probe,
    ReadinessMonitor,
    local_monitor,
)
from seo_optimus_backend.local import LocalServices
from seo_optimus_worker.health import is_alive


async def up() -> None:
    pass


async def down() -> None:
    raise RuntimeError("synthetic-secret-must-not-leak")


def test_liveness_never_calls_dependency_probes() -> None:
    calls = 0

    async def counted() -> None:
        nonlocal calls
        calls += 1
        await down()

    with TestClient(create_app(ReadinessMonitor({"postgres": counted}))) as client:
        response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "alive"}
    assert response.headers["cache-control"] == "no-store"
    UUID(response.headers["x-request-id"])
    assert calls == 0


def test_readiness_all_up() -> None:
    with TestClient(create_app(ReadinessMonitor({"postgres": up}))) as client:
        response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "code": "READY",
        "checks": {"postgres": "up"},
    }


@pytest.mark.parametrize("failed", ["postgres", "redis", "storage"])
def test_each_dependency_failure_is_sanitized_and_returns_503(
    failed: Dependency,
) -> None:
    probes: dict[Dependency, Probe] = {"postgres": up, "redis": up, "storage": up}
    probes[failed] = down
    with TestClient(create_app(ReadinessMonitor(probes))) as client:
        response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json()["checks"][failed] == "down"
    assert response.json()["code"] == "DEPENDENCY_UNAVAILABLE"
    assert "synthetic-secret" not in response.text
    assert response.headers["cache-control"] == "no-store"


def test_readiness_timeout_and_recovery_without_cached_success() -> None:
    async def slow() -> None:
        await asyncio.sleep(10)

    monitor = ReadinessMonitor({"postgres": slow}, timeout=0.01)
    with TestClient(create_app(monitor)) as client:
        assert client.get("/health/ready").status_code == 503
        monitor.probes["postgres"] = up
        assert client.get("/health/ready").status_code == 200
        monitor.probes["postgres"] = down
        assert client.get("/health/ready").status_code == 503


def test_missing_credentials_fail_closed_but_api_stays_alive(tmp_path: Path) -> None:
    with TestClient(create_app(local_monitor(LocalServices(tmp_path)))) as client:
        assert client.get("/health/live").status_code == 200
        response = client.get("/health/ready")
    assert response.status_code == 503
    assert set(response.json()["checks"].values()) == {"down"}
    assert str(tmp_path) not in response.text


def test_worker_liveness_handles_missing_and_invalid_pidfile(tmp_path: Path) -> None:
    settings = LocalServices(tmp_path)
    assert not is_alive(settings)
    settings.worker_pidfile.parent.mkdir(parents=True)
    for value in ("invalid", "0", "-1", "999999999"):
        settings.worker_pidfile.write_text(value)
        assert not is_alive(settings)
    settings.worker_pidfile.write_text(str(os.getpid()))
    assert is_alive(settings)
