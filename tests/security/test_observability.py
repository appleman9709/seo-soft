import json
import logging
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from seo_optimus_api.main import create_app
from seo_optimus_backend.jobs.schemas import job_input
from seo_optimus_backend.telemetry import (
    Operation,
    Telemetry,
    correlation,
    verified_scope,
)


def test_telemetry_drops_secrets_exceptions_and_cross_project_context(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="seo.telemetry")
    recorder = Telemetry()
    first, second, workspace = uuid4(), uuid4(), uuid4()
    canary = "synthetic-only-secret-MUST-NOT-APPEAR"
    try:
        with pytest.raises(RuntimeError):
            with correlation(request_id=uuid4()), recorder.observe(Operation.HTTP):
                verified_scope(workspace, first)
                raise RuntimeError(
                    f"Authorization: Bearer {canary} https://example.com/?token={canary}"
                )
        with correlation(request_id=uuid4()), recorder.observe(Operation.HTTP):
            verified_scope(workspace, second)
        spans = list(recorder.spans.items)
        assert spans[0].attributes and spans[0].attributes["project_id"] == str(first)
        assert spans[1].attributes and spans[1].attributes["project_id"] == str(second)
        assert all(not span.events for span in spans)
        data = recorder.reader.get_metrics_data()
        assert data is not None
        serialized = data.to_json()
        assert str(first) not in serialized and str(second) not in serialized
        assert canary not in caplog.text and canary not in str(spans)
        rows = [
            json.loads(r.message)
            for r in caplog.records
            if r.name == "seo.telemetry"
            and json.loads(r.message).get("event") == "seo.operation"
        ]
        assert [row["project_id"] for row in rows[-2:]] == [str(first), str(second)]
    finally:
        recorder.close()


def test_api_errors_headers_csrf_and_stream_size_do_not_reflect_input(
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = create_app(dev_auth_enabled=True)
    canary = "synthetic-only-request-secret"

    @app.get("/synthetic-fault")
    def fault() -> None:
        raise RuntimeError(canary)

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post(
            "/api/v1/auth/dev-session",
            headers={"Origin": "https://evil.com"},
            json={"account": "owner"},
        )
        assert (
            response.status_code == 403 and response.json()["code"] == "ORIGIN_INVALID"
        )
        response = client.post("/api/v1/auth/dev-session", json={"account": canary})
        assert response.status_code == 422 and canary not in response.text
        response = client.post(
            "/api/v1/auth/dev-session",
            content=iter([b'"' + b"x" * 32768, b"x" * 32768 + b'"']),
        )
        assert response.status_code == 413, response.text
        response = client.get(
            f"/not-found?token={canary}",
            headers={"X-Request-ID": canary, "Authorization": f"Bearer {canary}"},
        )
        assert response.status_code == 404 and canary not in response.text
        assert response.headers["x-request-id"] != canary
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["x-frame-options"] == "DENY"
        assert response.headers["cache-control"] == "no-store"
        response = client.get("/synthetic-fault")
        assert response.status_code == 500
        assert response.json()["code"] == "INTERNAL_ERROR"
        assert canary not in response.text
    assert canary not in caplog.text


def test_unimplemented_publish_and_arbitrary_network_tools_have_no_bypass() -> None:
    project, resource = uuid4(), uuid4()
    with TestClient(create_app(dev_auth_enabled=True)) as client:
        for path in (
            f"/api/v1/projects/{project}/changes/{resource}/apply",
            f"/api/v1/projects/{project}/publish",
            f"/api/v1/projects/{project}/fetch",
        ):
            assert (
                client.post(
                    path, json={"url": "http://169.254.169.254/", "approved": True}
                ).status_code
                == 404
            )
    with pytest.raises(ValidationError):
        job_input.validate_python({"type": "cms.publish", "approved": True})


def test_workspace_scope_clears_earlier_project_from_span() -> None:
    recorder = Telemetry()
    project, workspace = uuid4(), uuid4()
    try:
        with correlation(request_id=uuid4()), recorder.observe(Operation.HTTP):
            verified_scope(uuid4(), project)
            verified_scope(workspace, None)
        attributes = recorder.spans.items[-1].attributes
        assert attributes and attributes["workspace_id"] == str(workspace)
        assert attributes["project_id"] == ""
    finally:
        recorder.close()
