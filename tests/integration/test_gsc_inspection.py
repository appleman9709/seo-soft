"""Actual jobs, scoped SQL and Redis. Synthetic OAuth and Google responses only."""

import os
from pathlib import Path
from typing import cast
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import Engine
from test_tenant_isolation import PROJECT, auth, client_for, job_project
from test_tenant_isolation import identity_engine as identity_engine
from test_tenant_isolation import jobs_control as jobs_control

from seo_optimus_backend.gsc.importer import ProviderError
from seo_optimus_backend.gsc.inspection import InspectionLimits, InspectionQuota
from seo_optimus_backend.gsc.oauth import SCOPE, GoogleOAuth
from seo_optimus_backend.gsc.quota import ImportLimits, ImportQuota
from seo_optimus_backend.jobs.runtime import execute
from seo_optimus_backend.local import LocalServices

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_LOCAL_MIGRATION_TESTS") != "1", reason="Local SQL/Redis required"
)


def test_inspection_job(
    identity_engine: Engine, jobs_control: Engine, tmp_path: Path
) -> None:
    suffix = uuid4().hex
    site = f"https://{suffix}.example.com/"
    urls = [site + key for key in ("a", "b", "c", "d", "e")]
    calls = []
    permission = "siteOwner"

    async def post(url: str, form: dict[str, str]) -> tuple[int, dict[str, object]]:
        return 200, {
            "scope": SCOPE,
            "access_token": "synthetic-access",
            "refresh_token": "synthetic-refresh",
        }

    def sites(token: SecretStr) -> object:
        return {"siteEntry": [{"siteUrl": site, "permissionLevel": permission}]}

    def analytics(token: SecretStr, prop: str, body: dict[str, object]) -> object:
        return {
            "responseAggregationType": "byPage",
            "rows": [
                {"keys": [body["startDate"], url], "clicks": 1, "impressions": 4}
                for url in urls
            ],
        }

    def inspect(token: SecretStr, prop: str, url: str) -> object:
        assert token.get_secret_value() == "synthetic-access" and prop == site
        calls.append(url)
        if url == urls[1]:
            return {"inspectionResult": {}}
        if url == urls[2]:
            raise ProviderError(429)
        return {
            "inspectionResult": {
                "indexStatusResult": {
                    "verdict": "PASS",
                    "coverageState": "Synthetic indexed",
                    "googleCanonical": url,
                    "ignored": "synthetic-private",
                }
            }
        }

    settings = LocalServices()
    quota = InspectionQuota(
        settings,
        InspectionLimits(
            cloud_project=suffix,
            project_minute=4,
            project_day=4,
            site_minute=4,
            site_day=4,
        ),
    )
    imports = ImportQuota(
        settings,
        ImportLimits.model_validate({key: 100 for key in ImportLimits.model_fields}),
        suffix,
    )
    tmp_path.chmod(0o700)
    with client_for(identity_engine) as client:
        wid, other, actor = job_project(client)
        headers = auth("owner")
        pid = client.post(
            f"/api/v1/workspaces/{wid}/projects",
            headers=headers,
            json={**PROJECT, "primary_url": site},
        ).json()["id"]
        root = f"https://testserver/api/v1/projects/{pid}"
        base = root + "/integrations/gsc"
        callback = "https://testserver/api/v1/oauth/gsc/callback"
        adapter = GoogleOAuth(
            tmp_path,
            os.urandom(32),
            "fixture",
            SecretStr("fake"),
            callback,
            post,
            sites=sites,
            analytics=analytics,
            quota=imports,
        )
        cast(FastAPI, client.app).state.google_oauth = adapter
        start = client.post(base + "/connect", headers=headers)
        state = parse_qs(urlsplit(start.json()["authorization_url"]).query)["state"][0]
        assert (
            client.get(
                callback,
                params={"state": state, "code": "synthetic"},
                headers=headers,
                follow_redirects=False,
            ).status_code
            == 303
        )
        grant = client.get(base + "/grants", headers=headers).json()["items"][0]["id"]
        endpoint = base + "/grants/" + grant
        assert (
            client.patch(
                endpoint + "/property", headers=headers, json={"property_id": site}
            ).status_code
            == 200
        )

        def key() -> dict[str, str]:
            return {**headers, "Idempotency-Key": str(uuid4())}

        def run(job: str) -> str:
            for _ in range(4):
                execute(UUID(job), identity_engine, jobs_control, google_oauth=adapter)
            return str(
                client.get(root + "/jobs/" + job, headers=headers).json()["status"]
            )

        def submit(ids: list[str]) -> str:
            h = key()
            body = {"integration_id": grant, "page_ids": ids, "critical": [ids[-1]]}
            response = client.post(root + "/gsc/inspect", headers=h, json=body)
            assert response.status_code == 202, response.text
            job = str(response.json()["id"])
            assert (
                client.post(root + "/gsc/inspect", headers=h, json=body).json()["id"]
                == job
            )
            return job

        results = root + "/gsc/inspections/"
        try:
            sync = client.post(
                root + "/gsc/sync",
                headers=key(),
                json={
                    "integration_id": grant,
                    "start_date": "2026-12-01",
                    "end_date": "2026-12-01",
                    "grains": ["page"],
                },
            )
            assert run(sync.json()["id"]) == "succeeded"
            candidates = client.get(
                root + "/gsc/inspection-pages",
                headers=headers,
                params={"integration_id": grant},
            )
            by_url = {p["url"]: p["page_id"] for p in candidates.json()["items"]}
            a, b, c, d, e = [by_url[url] for url in urls]
            payload = {"integration_id": grant, "page_ids": [a], "type": "gsc.inspect"}
            assert (
                client.post(
                    root + "/gsc/inspect", headers=key(), json=payload
                ).status_code
                == 503
            )
            adapter.inspection = quota
            adapter.inspect_url = inspect
            assert (
                client.post(root + "/jobs", headers=key(), json=payload).status_code
                == 409
            )
            assert (
                client.post(
                    root + "/gsc/inspect",
                    headers=key(),
                    json={**payload, "page_ids": [str(uuid4())]},
                ).status_code
                == 404
            )
            assert (
                client.post(
                    root + "/gsc/inspect",
                    headers=key(),
                    json={**payload, "page_ids": [a, a]},
                ).status_code
                == 422
            )
            job = submit([b, a])
            assert run(job) == "partial"
            assert calls == urls[:2]
            response = client.get(results + job, headers=headers)
            assert "synthetic-private" not in response.text
            observed, unknown = response.json()["items"]
            assert (
                observed["verdict"] == "PASS"
                and observed["google_canonical"] == urls[0]
            )
            assert unknown["status"] == "unknown" and unknown["verdict"] is None
            assert (
                client.get(
                    (results + job).replace(pid, other), headers=headers
                ).status_code
                == 404
            )
            assert (
                client.get(results + job, headers=auth("colleague")).status_code == 404
            )
            repeat = submit([a])
            assert run(repeat) == "partial"
            assert (
                client.get(results + repeat, headers=headers).json()["items"][0][
                    "status"
                ]
                == "already_reserved"
            )
            blocked = submit([c])
            permission = "siteUnverifiedUser"
            assert run(blocked) == "failed" and calls == urls[:2]
            permission = "siteOwner"
            limited = submit([c])
            assert run(limited) == "partial"
            assert (
                client.get(results + limited, headers=headers).json()["items"][0][
                    "error_code"
                ]
                == "GSC_RATE_LIMITED"
            )
            assert run(submit([d])) == "succeeded"
            denied = submit([e])
            assert run(denied) == "partial"
            assert (
                client.get(results + denied, headers=headers).json()["items"][0][
                    "status"
                ]
                == "deferred"
            )
            queued = submit([e])
            client.delete(endpoint, headers=headers)
            assert run(queued) == "failed" and calls == urls[:4]
        finally:
            quota.store.delete(*quota.keys(site), *imports.keys(UUID(pid), actor, site))
            quota.store.close()
            imports.redis.close()
