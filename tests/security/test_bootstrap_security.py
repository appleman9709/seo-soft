"""Synthetic bootstrap controls only; not tenant/SSRF/CMS acceptance."""

import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from seo_optimus_api.main import create_app
from seo_optimus_backend.config import ConfigurationError, load_settings
from seo_optimus_backend.health import ReadinessMonitor


@pytest.mark.parametrize(
    "key",
    ["SEO_CMS_WRITES_ENABLED", "SEO_PAID_INTEGRATIONS_ENABLED", "NEXT_PUBLIC_SECRET"],
)
def test_unsafe_configuration_never_exposes_synthetic_value(
    tmp_path: Path, key: str
) -> None:
    value = "synthetic-token-private"
    with pytest.raises(ConfigurationError) as failure:
        load_settings(tmp_path, {key: value})
    assert value not in str(failure.value)


def test_exception_and_caller_request_id_are_not_reflected() -> None:
    async def untrusted() -> None:
        await asyncio.sleep(0)
        raise RuntimeError("synthetic-token-private")

    with TestClient(create_app(ReadinessMonitor({"redis": untrusted}))) as client:
        response = client.get(
            "/health/ready", headers={"X-Request-ID": "synthetic-token-private"}
        )
    assert response.status_code == 503
    assert "synthetic-token-private" not in response.text
    assert response.headers["x-request-id"] != "synthetic-token-private"
    assert response.headers["cache-control"] == "no-store"
