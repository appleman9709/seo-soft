"""Local SQL/worker acceptance; no Google transport."""

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from hashlib import sha256
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session
from test_tenant_isolation import auth, client_for, job_project
from test_tenant_isolation import identity_engine as identity_engine
from test_tenant_isolation import jobs_control as jobs_control

from seo_optimus_backend.crawl.models import Page
from seo_optimus_backend.gsc import inspection, sync
from seo_optimus_backend.gsc.importer import Grain, ProviderError
from seo_optimus_backend.gsc.models import Daily
from seo_optimus_backend.identity.repository import AccessError, worker_repository
from seo_optimus_backend.identity.schemas import Permission
from seo_optimus_backend.jobs.runtime import execute
from seo_optimus_backend.jobs.service import clock

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_LOCAL_MIGRATION_TESTS") != "1", reason="Local DB required"
)


def _connect(client: TestClient, base: str, headers: dict[str, str]) -> str:
    grant = client.post(
        base + "/connect",
        headers=headers,
        json={"challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"},
    ).json()
    integration = client.post(
        base + "/callback",
        headers=headers,
        json={
            "state": grant["state"],
            "code": grant["code"],
            "verifier": "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk",
        },
    ).json()["id"]
    return str(integration)


def test_fixture_sync_reimport_and_failure(
    identity_engine: Engine, jobs_control: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    with client_for(identity_engine) as client:
        _, pid, actor = job_project(client)
        headers = auth("owner")
        root = f"/api/v1/projects/{pid}"
        base = root + "/gsc/fixture"
        integration = _connect(client, base, headers)
        payload = {
            "integration_id": integration,
            "grains": ["total", "query"],
            "start_date": "2026-12-01",
            "end_date": "2026-12-02",
        }

        def start() -> UUID:
            key = {**headers, "Idempotency-Key": str(uuid4())}
            result = client.post(base + "/sync", headers=key, json=payload)
            assert result.status_code == 202, result.text
            assert (
                client.post(base + "/sync", headers=key, json=payload).json()["id"]
                == result.json()["id"]
            )
            return UUID(result.json()["id"])

        def snapshot() -> dict[UUID, tuple[str, int]]:
            with worker_repository(
                identity_engine,
                actor_id=actor,
                project_id=UUID(pid),
                permission=Permission.ADMIN,
                request_id=uuid4(),
            ) as repo:
                return {
                    r.id: (r.grain, r.clicks)
                    for r in repo.session.scalars(select(Daily))
                }

        def run(job: UUID) -> str:
            for _ in range(5):
                execute(job, identity_engine, jobs_control)
            return str(
                client.get(root + f"/jobs/{job}", headers=headers).json()["status"]
            )

        assert (
            client.post(
                base + "/sync",
                headers={**headers, "Idempotency-Key": str(uuid4())},
                json=payload,
            ).status_code
            == 404
        )
        assert (
            client.patch(
                base + "/" + integration,
                headers={**headers, "If-Match": '"1"'},
                json={"property_id": "sc-domain:example.com"},
            ).status_code
            == 200
        )
        check_quota(identity_engine, UUID(pid), actor, UUID(integration), monkeypatch)
        first = start()
        execute(first, identity_engine, jobs_control)
        assert len(snapshot()) == 1
        assert run(first) == "succeeded"
        ref = client.get(root + f"/jobs/{first}", headers=headers).json()["result_ref"]
        assert ref["watermark_total"] == ref["watermark_query"] == "2026-12-02"
        initial = snapshot()
        assert len(initial) == 4 and set(initial.values()) == {
            ("query", 1),
            ("total", 1),
        }

        async def corrected(request: dict[str, object]) -> object:
            keys = [request["startDate"]]
            if request["dimensions"] == ["date", "query"]:
                keys.append("synthetic fixture")
            return {
                "responseAggregationType": "byProperty",
                "rows": [{"keys": keys, "clicks": 2, "impressions": 4}],
            }

        monkeypatch.setattr(sync, "fixture_query", corrected)
        assert run(start()) == "succeeded"
        revised = snapshot()
        assert revised.keys() == initial.keys() and all(
            v == 2 for _, v in revised.values()
        )

        async def limited(request: dict[str, object]) -> object:
            raise ProviderError(429)

        monkeypatch.setattr(sync, "fixture_query", limited)
        assert run(start()) == "partial" and snapshot() == revised
        with Session(identity_engine) as session:
            assert not list(session.scalars(select(Daily)))
        pending = start()
        assert (
            client.delete(
                base + "/" + integration, headers={**headers, "If-Match": '"2"'}
            ).status_code
            == 204
        )
        assert run(pending) == "failed" and not snapshot()


def check_quota(
    engine: Engine,
    project: UUID,
    actor: UUID,
    integration: UUID,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    low, high, other = uuid4(), uuid4(), uuid4()
    with worker_repository(
        engine,
        actor_id=actor,
        project_id=project,
        permission=Permission.ADMIN,
        request_id=uuid4(),
    ) as repo:
        for page, domain in [
            (low, "example.com"),
            (high, "example.com"),
            (other, "notexample.com"),
        ]:
            url = f"https://{domain}/{page}"
            repo.session.add(
                Page(
                    id=page,
                    workspace_id=repo.workspace_id,
                    project_id=project,
                    normalized_url=url,
                    original_url=url,
                    url_hash=sha256(url.encode()).hexdigest(),
                )
            )
        now = clock(repo)

    daily_limit = 2

    def allocate(ids: list[UUID]) -> inspection.Allocation:
        with worker_repository(
            engine,
            actor_id=actor,
            project_id=project,
            permission=Permission.ADMIN,
            request_id=uuid4(),
        ) as repo:
            return inspection.reserve_fixture(
                repo,
                project,
                integration,
                inspection.Sample(page_ids=ids, critical={high}),
                inspection.FixtureQuota(per_minute=1, per_day=daily_limit),
            )

    with pytest.raises(AccessError):
        allocate([low, other])
    with pytest.raises(AccessError):
        allocate([uuid4()])
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(allocate, [[low, high, high], [low, high]]))
    assert [page for result in results for page in result.reserved] == [high]
    assert all(result.deferred == [low] for result in results)
    assert sum(result.already_reserved == [high] for result in results) == 1
    daily_limit = 1
    with monkeypatch.context() as patch:
        patch.setattr(inspection, "clock", lambda repo: now + timedelta(hours=1))
        assert allocate([low]).deferred == [low]
        patch.setattr(inspection, "clock", lambda repo: now + timedelta(hours=25))
        assert allocate([low]).reserved == [low]


def test_all_grains_lag_then_final_and_reconnect(
    identity_engine: Engine, jobs_control: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two-day worker acceptance. Provisional query rows never taint property totals."""
    with client_for(identity_engine) as client:
        _, pid, actor = job_project(client)
        headers = auth("owner")
        root = f"/api/v1/projects/{pid}"
        base = root + "/gsc/fixture"
        integration = _connect(client, base, headers)
        assert (
            client.patch(
                base + "/" + integration,
                headers={**headers, "If-Match": '"1"'},
                json={"property_id": "sc-domain:example.com"},
            ).status_code
            == 200
        )
        first, last = "2026-12-01", "2026-12-02"
        payload = {
            "integration_id": integration,
            "grains": list(Grain),
            "start_date": first,
            "end_date": last,
        }
        original = sync.fixture_query
        provisional = True
        denied = False

        async def query(request: dict[str, object]) -> object:
            if denied:
                raise ProviderError(401)
            result = await original(request)
            assert isinstance(result, dict)
            if (
                provisional
                and request["dimensions"] == ["date", "query"]
                and request["startDate"] == last
            ):
                result["metadata"] = {"first_incomplete_date": last}
            return result

        monkeypatch.setattr(sync, "fixture_query", query)

        def run(expected: str, processed: int) -> dict[str, object]:
            key = {**headers, "Idempotency-Key": str(uuid4())}
            response = client.post(base + "/sync", headers=key, json=payload)
            assert response.status_code == 202
            job = UUID(response.json()["id"])
            assert (
                client.post(
                    base + "/sync", headers=key, json={**payload, "end_date": first}
                ).status_code
                == 409
            )
            for _ in range(2 * len(Grain) + 1):
                execute(job, identity_engine, jobs_control)
            result = client.get(root + f"/jobs/{job}", headers=headers).json()
            assert result["status"] == expected
            assert result["progress"]["processed"] == processed
            return dict(result["result_ref"])

        def facts() -> dict[tuple[str, str], tuple[UUID, bool]]:
            with worker_repository(
                identity_engine,
                actor_id=actor,
                project_id=UUID(pid),
                permission=Permission.ADMIN,
                request_id=uuid4(),
            ) as repo:
                rows = repo.session.scalars(select(Daily)).all()
                assert len(rows) == 2 * len(Grain)
                for row in rows:
                    assert set(row.dimensions) == set(Grain(row.grain).dimensions)
                return {
                    (row.day.isoformat(), row.grain): (row.id, row.is_final)
                    for row in rows
                }

        ref = run("partial", 10)
        assert ref["lag_query"] == last
        for grain in Grain:
            assert ref[f"watermark_{grain}"] == (
                first if grain == Grain.QUERY else last
            )
        before = facts()
        assert {key for key, (_, final) in before.items() if not final} == {
            (last, "query")
        }
        provisional = False
        ref = run("succeeded", 10)
        assert "lag_query" not in ref and ref["watermark_query"] == last
        final = facts()
        assert final == {key: (row_id, True) for key, (row_id, _) in before.items()}
        denied = True
        assert run("partial", 0)["status"] == "reconnect"
        assert facts() == final


def test_grant_inspection_quota_scope_and_concurrency(identity_engine: Engine) -> None:
    from test_tenant_isolation import PROJECT

    from seo_optimus_backend.gsc.models import GoogleGrant
    from seo_optimus_backend.local import LocalServices

    suffix = uuid4().hex
    site = "sc-domain:" + suffix + ".example.com"
    primary = f"https://{suffix}.example.com/"
    with client_for(identity_engine) as client:
        wid, other, actor = job_project(client)
        pid = UUID(
            client.post(
                f"/api/v1/workspaces/{wid}/projects",
                headers=auth("owner"),
                json={**PROJECT, "primary_url": primary},
            ).json()["id"]
        )
    first, second, third, foreign = uuid4(), uuid4(), uuid4(), uuid4()
    refs = [uuid4(), uuid4()]
    with worker_repository(
        identity_engine,
        actor_id=actor,
        project_id=pid,
        permission=Permission.ADMIN,
        request_id=uuid4(),
    ) as repo:
        for page, url in [
            (first, primary + "first"),
            (second, primary + "second"),
            (third, primary + "third"),
            (foreign, "https://other.example.com/"),
        ]:
            repo.session.add(
                Page(
                    id=page,
                    workspace_id=repo.workspace_id,
                    project_id=pid,
                    normalized_url=url,
                    original_url=url,
                    url_hash=sha256(url.encode()).hexdigest(),
                )
            )
        for ref in refs:
            grant = GoogleGrant(
                id=ref,
                workspace_id=repo.workspace_id,
                project_id=pid,
                actor_id=actor,
                status="pending",
            )
            repo.session.add(grant)
            repo.session.flush()
            grant.status = "active"
            grant.property_id = site
    limits = inspection.InspectionLimits(
        cloud_project=suffix, project_minute=2, project_day=2, site_minute=1, site_day=2
    )
    quota = inspection.InspectionQuota(LocalServices(), limits)
    keys = quota.keys(site)

    def allocate(
        ref: UUID, project: UUID = pid, page: UUID = first
    ) -> inspection.Allocation:
        with worker_repository(
            identity_engine,
            actor_id=actor,
            project_id=project,
            permission=Permission.ADMIN,
            request_id=uuid4(),
        ) as repo:
            return quota.reserve(
                repo,
                project,
                ref,
                inspection.Sample(page_ids=[page, second, second], critical={second}),
            )

    try:
        with pytest.raises(AccessError):
            allocate(refs[0], UUID(other))
        with pytest.raises(AccessError):
            allocate(refs[0], page=foreign)
        assert not quota.store.exists(*keys)
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(allocate, refs))
        assert [p for result in results for p in result.reserved] == [second]
        assert all(result.deferred == [first] for result in results)
        assert sum(result.already_reserved == [second] for result in results) == 1
        for key in keys:
            member = quota.store.zrange(key, 0, 0)[0]
            assert isinstance(member, bytes)
            quota.store.zincrby(key, -61_000_000, member)
        assert allocate(refs[0]).reserved == [first]
        assert all(quota.store.zcard(k) == 2 for k in keys)
        assert allocate(refs[1]).already_reserved == [second, first]
        # Minute slots have returned; the daily limit must still block a new URL.
        for key in keys:
            for member in quota.store.zrange(key, 0, -1):
                assert isinstance(member, bytes)
                quota.store.zincrby(key, -61_000_000, member)
        assert allocate(refs[1], page=third).deferred == [third]
        for key in keys:
            for member in quota.store.zrange(key, 0, -1):
                assert isinstance(member, bytes)
                quota.store.zincrby(key, -86400_000_000, member)
        assert allocate(refs[1], page=third).reserved == [second]
        with worker_repository(
            identity_engine,
            actor_id=actor,
            project_id=pid,
            permission=Permission.ADMIN,
            request_id=uuid4(),
        ) as repo:
            current = repo.session.get(GoogleGrant, refs[0])
            assert current
            current.status = "revoked"
        with pytest.raises(
            AccessError, match="GSC_GRANT_INACTIVE|GSC_PROPERTY_UNAVAILABLE"
        ):
            allocate(refs[0])
    finally:
        quota.store.delete(*keys)
        quota.store.close()
