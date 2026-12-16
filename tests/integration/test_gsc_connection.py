import os
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine
from test_tenant_isolation import PROJECT, auth, client_for, job_project
from test_tenant_isolation import identity_engine as identity_engine

from seo_optimus_api import gsc

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_LOCAL_MIGRATION_TESTS") != "1", reason="Local DB required"
)


def test_fixture_grant_lifecycle(
    identity_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    with client_for(identity_engine) as client:
        wid, pid, _ = job_project(client)
        headers = auth("owner")
        base = f"/api/v1/projects/{pid}/gsc/fixture"
        other = client.post(
            f"/api/v1/workspaces/{wid}/projects", headers=headers, json=PROJECT
        ).json()["id"]
        # RFC 7636 Appendix B, public test vector.
        verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
        challenge = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
        grant = client.post(
            base + "/connect", headers=headers, json={"challenge": challenge}
        ).json()
        assert "synthetic" in grant, grant.get("code")
        assert grant["synthetic"] and grant["scope"].endswith("/webmasters.readonly")
        body = {"state": grant["state"], "code": grant["code"], "verifier": verifier}
        path = base + "/callback"
        assert (
            client.post(
                path.replace(pid, other), headers=headers, json=body
            ).status_code
            == 409
        )
        for field in body:
            assert (
                client.post(
                    path, headers=headers, json={**body, field: "x" * 43}
                ).status_code
                == 409
            )
        with monkeypatch.context() as m:
            m.setattr(
                gsc, "clock", lambda repo: datetime.now(UTC) + timedelta(minutes=10)
            )
            assert client.post(path, headers=headers, json=body).status_code == 409
        result = client.post(path, headers=headers, json=body)
        assert result.status_code == 200, result.text
        assert client.post(path, headers=headers, json=body).status_code == 409
        assert all(value not in result.text for value in body.values())
        integration = base + "/" + result.json()["id"]
        version = {**headers, "If-Match": '"1"'}
        assert (
            client.patch(
                integration,
                headers=version,
                json={"property_id": "sc-domain:other.com"},
            ).status_code
            == 422
        )
        prop = result.json()["properties"][0]
        assert (
            client.patch(
                integration, headers=version, json={"property_id": prop}
            ).json()["version"]
            == 2
        )
        assert client.get(base, headers=headers).json()["property_id"] == prop
        assert client.get(base, headers=auth("colleague")).status_code == 404
        assert client.delete(integration, headers=version).status_code == 409
        assert (
            client.delete(
                integration, headers={**headers, "If-Match": '"2"'}
            ).status_code
            == 204
        )
        assert client.get(base, headers=headers).json()["id"] is None
