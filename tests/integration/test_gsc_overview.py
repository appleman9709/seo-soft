"""T11 acceptance: combine a saved audit with two full synthetic GSC periods."""

import os
from datetime import date, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine
from test_audit_runtime import crawl, drain, start
from test_crawl_runtime import cleanup_artifacts
from test_gsc_sync import _connect
from test_tenant_isolation import auth, client_for, job_project
from test_tenant_isolation import identity_engine as identity_engine
from test_tenant_isolation import jobs_control as jobs_control

from seo_optimus_backend.gsc import sync

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_LOCAL_MIGRATION_TESTS") != "1",
    reason="Local PostgreSQL and synthetic crawl required",
)


def test_overview_uses_only_the_selected_source(
    identity_engine: Engine, jobs_control: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = date(2026, 10, 1)
    split = first + timedelta(days=28)

    async def response(body: dict[str, object]) -> object:
        day = date.fromisoformat(str(body["startDate"]))
        assert body["dimensions"] == ["date"]
        # Heavier days must dominate the position, not count as one equal vote.
        heavy = (day - first).days % 2 == 0
        return {
            "responseAggregationType": "byProperty",
            "rows": [
                {
                    "keys": [day.isoformat()],
                    "clicks": 1 if day < split else 2,
                    "impressions": 90 if heavy else 10,
                    "position": 2 if heavy else 12,
                }
            ],
        }

    monkeypatch.setattr(sync, "fixture_query", response)
    with client_for(identity_engine) as client:
        _, project, actor = job_project(client)
        root = f"/api/v1/projects/{project}"
        fixture = root + "/gsc/fixture"
        headers = auth("owner")
        try:
            run = crawl(client, project, identity_engine, jobs_control, noindex=True)
            audit = start(client, project, run)
            drain(client, project, audit, identity_engine, jobs_control)
            ref = _connect(client, fixture, headers)
            assert (
                client.patch(
                    f"{fixture}/{ref}",
                    headers={**headers, "If-Match": '"1"'},
                    json={"property_id": "sc-domain:example.com"},
                ).status_code
                == 200
            )
            for begin in (first, split):
                job = client.post(
                    fixture + "/sync",
                    headers={**headers, "Idempotency-Key": str(uuid4())},
                    json={
                        "integration_id": ref,
                        "grains": ["total"],
                        "start_date": begin.isoformat(),
                        "end_date": (begin + timedelta(days=27)).isoformat(),
                    },
                )
                assert job.status_code == 202
                result = drain(
                    client,
                    project,
                    UUID(job.json()["id"]),
                    identity_engine,
                    jobs_control,
                )
                assert result["status"] == "succeeded"

            url = root + "/overview"
            dashboard = client.get(
                url, params={"source": "fixture"}, headers=headers
            ).json()
            report = dashboard["gsc"]
            assert report["start"] == split.isoformat()
            assert report["previous"]["start"] == first.isoformat()
            assert report["totals"] == {
                "clicks": 56,
                "impressions": 1400,
                "ctr": 0.04,
                "position": 3,
            }
            assert report["previous"]["totals"]["clicks"] == 28
            assert [s["metric"] for s in report["anomalies"]["signals"]] == [
                "clicks",
                "ctr",
            ]
            assert dashboard["audit"]["id"] == str(audit)
            assert dashboard["audit"]["open_count"] > 0
            separate = client.get(url, headers=headers).json()
            assert separate["audit"] is None and separate["gsc"] is None
        finally:
            cleanup_artifacts(identity_engine, actor, project)
