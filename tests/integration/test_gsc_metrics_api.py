"""Synthetic records in a disposable PostgreSQL database, no provider calls."""

import json
import os
from datetime import date
from decimal import Decimal
from hashlib import sha256
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, select, update
from test_tenant_isolation import PROJECT, auth, client_for, job_project
from test_tenant_isolation import identity_engine as identity_engine

from seo_optimus_backend.gsc.models import GoogleGrant, GrantDaily
from seo_optimus_backend.identity.repository import worker_repository
from seo_optimus_backend.identity.schemas import Permission
from seo_optimus_backend.jobs.models import Job
from seo_optimus_backend.jobs.service import clock

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_LOCAL_MIGRATION_TESTS") != "1", reason="Local PostgreSQL required"
)


def test_scoped_daily_comparison(identity_engine: Engine) -> None:
    with client_for(identity_engine) as client:
        wid, pid, owner = job_project(client)
        headers = auth("owner")
        viewer = auth("colleague")
        colleague = client.get("/api/v1/me", headers=viewer).json()["id"]
        other = client.post(
            f"/api/v1/workspaces/{wid}/projects", headers=headers, json=PROJECT
        ).json()["id"]
        ref, another, job = uuid4(), uuid4(), uuid4()
        with worker_repository(
            identity_engine,
            actor_id=owner,
            project_id=UUID(pid),
            permission=Permission.ADMIN,
            request_id=uuid4(),
        ) as repo:
            for grant_id in (ref, another):
                grant = GoogleGrant(
                    id=grant_id,
                    workspace_id=UUID(wid),
                    project_id=UUID(pid),
                    actor_id=owner,
                    status="pending",
                )
                repo.session.add(grant)
                repo.session.flush()
                grant.status = "active"
                grant.property_id = "sc-domain:example.com"
            repo.session.add(
                Job(
                    id=job,
                    workspace_id=UUID(wid),
                    project_id=UUID(pid),
                    type="gsc.sync",
                    status="succeeded",
                    payload={},
                    requested_by=owner,
                    request_id=uuid4(),
                    idempotency_key=uuid4(),
                    request_hash="0" * 64,
                    available_at=clock(repo),
                )
            )
            repo.session.flush()

            def add(
                day: int,
                query: str,
                clicks: int,
                impressions: int,
                position: int | None,
                *,
                integration: UUID = ref,
                final: bool = True,
                page: str | None = None,
                device: str | None = None,
            ) -> None:
                dimensions = {"query": query} if query else {}
                if page:
                    dimensions["page"] = page
                if device:
                    dimensions.update(country="kaz", device=device)
                repo.session.add(
                    GrantDaily(
                        workspace_id=UUID(wid),
                        project_id=UUID(pid),
                        integration_id=integration,
                        job_id=job,
                        day=date(2026, 1, day),
                        grain="_".join(dimensions) if dimensions else "total",
                        search_type="web",
                        dimensions=dimensions,
                        dimension_key=sha256(
                            json.dumps(dimensions, sort_keys=True).encode()
                        ).hexdigest(),
                        clicks=clicks,
                        impressions=impressions,
                        position_weighted_sum=Decimal(position * impressions)
                        if position is not None
                        else None,
                        is_final=final,
                    )
                )

            add(1, "alpha", 0, 0, None)
            add(2, "alpha", 1, 10, 8)
            add(3, "alpha", 4, 10, 2)
            add(3, "beta", 3, 30, 6)
            add(4, "alpha", 1, 60, 10)
            add(4, "", 100, 200, 1)
            add(4, "", 10, 100, 6, integration=another)
            add(6, "", 0, 0, None, integration=another, final=False)
            add(4, "alpha", 50, 100, 2, integration=another)
            add(5, "alpha", 0, 10, None, final=False)
            a, b = "https://example.com/a", "https://example.com/b"
            add(2, "alpha", 1, 10, 4, page=a)
            add(2, "lost", 3, 6, 2, page=b)
            add(3, "alpha", 2, 10, 2, page=a)
            add(3, "alpha", 3, 30, 6, page=b)
            add(3, "new", 5, 30, 1, page=b)
            add(3, "zero", 0, 0, None, page=b)
            add(3, "alpha", 2, 10, 2, page=a, device="MOBILE")
            add(3, "alpha", 40, 50, 3, page=a, device="DESKTOP")
            add(2, "alpha", 1, 10, 4, page=a, device="MOBILE")
            add(2, "alpha", 30, 60, 1, page=a, device="DESKTOP")
            add(3, "", 40, 100, 7, page=a)
            add(2, "", 80, 200, 4, page=a)
            add(2, "", 40, 100, 7, page=b)
            add(3, "", 80, 200, 4, page=b)
        base = f"/api/v1/projects/{pid}"
        url = base + "/gsc/metrics"
        params = {
            "integration_id": str(ref),
            "grain": "query",
            "start": "2026-01-03",
            "end": "2026-01-04",
        }
        assert client.get(url, params=params).status_code == 401
        assert client.get(url, params=params, headers=viewer).status_code == 404
        assert (
            client.get(
                url.replace(pid, other), params=params, headers=headers
            ).status_code
            == 404
        )
        assert (
            client.get(
                base + "/gsc/fixture/metrics", params=params, headers=headers
            ).status_code
            == 404
        )
        assert (
            client.put(
                f"/api/v1/workspaces/{wid}/members",
                headers=headers,
                json={"user_id": colleague, "role": "viewer"},
            ).status_code
            == 200
        )
        assert (
            client.put(
                base + "/members", headers=headers, json={"user_id": colleague}
            ).status_code
            == 204
        )
        dash = base + "/overview"
        assert client.get(dash).status_code == 401
        assert client.get(dash.replace(pid, other), headers=viewer).status_code == 404
        assert (
            client.get(
                dash, headers=viewer, params={"integration_id": str(uuid4())}
            ).status_code
            == 404
        )
        assert (
            client.get(dash, headers=viewer, params={"source": "fixture"}).json()["gsc"]
            is None
        )
        latest = client.get(dash, headers=viewer).json()
        assert latest["audit"] is None
        assert latest["gsc"]["integration_id"] == str(another)
        assert latest["gsc"]["coverage"]["partial_dates"] == ["2026-01-06"]
        assert latest["gsc"]["coverage"]["missing_dates"] == ["2026-01-05"]
        assert latest["gsc"]["totals"]["clicks"] is None
        choice = client.get(
            dash, headers=viewer, params={"integration_id": str(ref)}
        ).json()
        assert choice["gsc"]["totals"] == {
            "clicks": 100,
            "impressions": 200,
            "ctr": 0.5,
            "position": 1,
        }
        assert choice["gsc"]["grain"] == "total"
        assert choice["gsc"]["source"] == "google_search_console"
        assert (
            client.get(dash, headers=viewer, params={"start": "2026-01-04"}).status_code
            == 422
        )
        assert (
            client.get(
                dash,
                headers=viewer,
                params={"start": "2025-01-01", "end": "2026-01-04"},
            ).status_code
            == 422
        )
        response = client.get(url, params=params, headers=viewer)
        assert response.status_code == 200, response.text
        report = response.json()
        assert report["source"] == "google_search_console"
        assert report["totals"] == {
            "clicks": 8,
            "impressions": 100,
            "ctr": 0.08,
            "position": 8.0,
        }
        assert report["previous"]["totals"]["clicks"] == 1
        assert report["delta"]["clicks"] == 7
        assert report["series"][0]["position"] == 5.0
        assert report["coverage"]["latest_final_date"] == "2026-01-04"
        filtered = client.get(
            url, params={**params, "query": "alpha"}, headers=viewer
        ).json()
        assert (
            filtered["totals"]["clicks"] == 5
            and filtered["previous"]["totals"]["clicks"] == 1
        )
        assert filtered["filters"] == {"query": "alpha"}
        incomplete = client.get(
            url,
            params={**params, "start": "2026-01-05", "end": "2026-01-06"},
            headers=viewer,
        ).json()
        assert incomplete["coverage"]["partial_dates"] == ["2026-01-05"]
        assert incomplete["coverage"]["missing_dates"] == ["2026-01-06"]
        assert incomplete["totals"]["clicks"] is None
        for invalid in (
            {"device": "MOBILE"},
            {"unknown": "bad"},
            {"compare_end": "2026-01-01"},
        ):
            assert (
                client.get(
                    url, params={**params, **invalid}, headers=viewer
                ).status_code
                == 422
            )
        reports = base + "/gsc/reports"
        common = {
            **params,
            "grain": "query_page",
            "group_by": "query",
            "start": "2026-01-03",
            "end": "2026-01-03",
            "limit": "1",
        }
        assert (
            client.get(
                reports.replace(pid, other), params=common, headers=headers
            ).status_code
            == 404
        )
        assert (
            client.get(
                base + "/gsc/fixture/reports", params=common, headers=headers
            ).status_code
            == 404
        )

        def read(**changes: str) -> dict[str, Any]:
            result = client.get(reports, params={**common, **changes}, headers=viewer)
            assert result.status_code == 200, result.text
            return dict(result.json())

        first = read()
        marker = first["next_cursor"]
        assert marker
        for bad in [
            {"cursor": marker, "page": a},
            {"cursor": marker, "group_by": "page"},
            {"limit": "201"},
            {"grain": "total"},
            {"grain": "page"},
            {"device": "DESKTOP"},
        ]:
            assert (
                client.get(
                    reports, params={**common, **bad}, headers=viewer
                ).status_code
                == 422
            )
        items = first["items"] + read(cursor=marker, limit="10")["items"]
        assert len(items) == 4
        assert {item["label"] for item in items[:2]} == {"alpha", "new"}
        assert [x["label"] for x in items[2:]] == ["zero", "lost"]
        indexed = {x["label"]: x for x in items}
        assert indexed["alpha"]["current"]["observed"] == {
            "clicks": 5,
            "impressions": 40,
            "ctr": 0.125,
            "position": 5,
        }
        assert indexed["alpha"]["delta"]["position"] == 1
        assert indexed["zero"]["current"]["observed"]["clicks"] == 0
        assert indexed["lost"]["current"]["observed"]["clicks"] is None
        assert indexed["new"]["previous"]["status"] == "missing"
        assert indexed["new"]["delta"]["clicks"] is None
        assert indexed["new"]["anomalies"]["status"] == "incomplete"
        assert indexed["new"]["anomalies"]["signals"] == []
        pages = read(group_by="page", query="alpha", limit="10")
        assert [x["label"] for x in pages["items"]] == [b, a]
        assert pages["items"][1]["delta"]["clicks"] == 1
        split = read(
            group_by="page",
            grain="query_page_country_device",
            country="kaz",
            device="MOBILE",
        )
        assert split["items"][0]["delta"]["clicks"] == 1
        by_page = read(grain="page", group_by="page", limit="10")
        assert [it["label"] for it in by_page["items"]] == [b, a]
        assert by_page["items"][1]["current"]["observed"]["clicks"] == 40
        for item, impact in zip(
            by_page["items"], ["improved", "declined"], strict=True
        ):
            signals = item["anomalies"]["signals"]
            assert [s["metric"] for s in signals] == [
                "clicks",
                "impressions",
                "position",
            ]
            assert all(s["impact"] == impact for s in signals)
        scope = {**params, "grain": "page", "start": "2026-01-03", "end": "2026-01-03"}
        summary = client.get(url, params=scope, headers=viewer).json()
        assert summary["anomalies"]["status"] == "evaluated"
        assert summary["anomalies"]["signals"] == []
        filtered_report = client.get(
            url, params={**scope, "page": a}, headers=viewer
        ).json()
        assert filtered_report["anomalies"] == by_page["items"][1]["anomalies"]
        partial = read(grain="query", start="2026-01-04", end="2026-01-05")["items"][0]
        assert partial["current"]["provisional_days"] == 1
        assert partial["current"]["status"] == "incomplete"
        assert partial["delta"]["clicks"] is None
        assert partial["anomalies"]["status"] == "incomplete"
        assert partial["anomalies"]["signals"] == []
        assert read(page="https://example.com/missing")["items"] == []
        with worker_repository(
            identity_engine,
            actor_id=UUID(colleague),
            project_id=UUID(pid),
            permission=Permission.READ,
            request_id=uuid4(),
        ) as repo:
            assert repo.session.scalar(select(GoogleGrant)) is None
            assert (
                repo.session.scalar(
                    update(GrantDaily).values(clicks=0).returning(GrantDaily.id)
                )
                is None
            )
        assert (
            client.delete(base + f"/members/{colleague}", headers=headers).status_code
            == 204
        )
        assert client.get(url, params=params, headers=viewer).status_code == 404
        assert client.get(reports, params=common, headers=viewer).status_code == 404
        assert client.get(dash, headers=viewer).status_code == 404
