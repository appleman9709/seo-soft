"""Offline schema export and drift checks; no network or local credential reads."""

import json
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from scripts.export_openapi import render_openapi

from seo_optimus_api.main import create_app
from seo_optimus_backend.health import ReadinessMonitor

ROOT = Path(__file__).resolve().parents[2]


def test_export_is_deterministic_and_matches_committed_schema() -> None:
    result = render_openapi()
    assert result == render_openapi()
    assert result == (ROOT / "packages/contracts/schemas/openapi.json").read_text()
    schema = json.loads(result)
    assert schema["openapi"].startswith("3.1.")
    assert {
        "/health/live",
        "/health/ready",
        "/api/v1/me",
        "/api/v1/workspaces",
        "/api/v1/projects/{project_id}",
    } <= set(schema["paths"])
    assert schema["components"]["securitySchemes"]["HTTPBearer"]["scheme"] == "bearer"
    assert schema["paths"]["/api/v1/projects/{project_id}"]["get"]["security"] == [
        {"HTTPBearer": []}
    ]
    assert schema["paths"]["/health/live"]["get"]["operationId"] == "healthLive"
    assert schema["paths"]["/health/ready"]["get"]["operationId"] == "healthReady"
    assert "503" in schema["paths"]["/health/ready"]["get"]["responses"]
    for forbidden in ("postgres_password", "redis://", "secret_key", "127.0.0.1"):
        assert forbidden not in result


def test_served_schema_matches_offline_export() -> None:
    async def unreachable() -> None:
        raise AssertionError("Schema must not call probes")

    with TestClient(create_app(ReadinessMonitor({"postgres": unreachable}))) as client:
        assert client.get("/openapi.json").json() == json.loads(render_openapi())


def test_schema_check_fails_on_drift_without_overwriting(tmp_path: Path) -> None:
    path = tmp_path / "openapi.json"
    path.write_text("synthetic drift\n")
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/export_openapi.py"),
            "--check",
            "--output",
            str(path),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=5,
    )
    assert result.returncode != 0
    assert "OPENAPI_DRIFT" in result.stderr
    assert path.read_text() == "synthetic drift\n"
