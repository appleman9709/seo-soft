"""T08 real SQL/RLS/checkpoint/compare over explicitly synthetic local evidence."""

import os
from collections.abc import Callable
from datetime import timedelta
from time import monotonic, sleep
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from test_crawl_runtime import cleanup_artifacts, drive, enqueue
from test_tenant_isolation import PROJECT, auth, client_for, job_project
from test_tenant_isolation import identity_engine as identity_engine
from test_tenant_isolation import jobs_control as jobs_control

from seo_optimus_backend.audit import service
from seo_optimus_backend.audit.models import Audit, Finding, Issue
from seo_optimus_backend.audit.rules import VERSION
from seo_optimus_backend.identity.repository import worker_repository
from seo_optimus_backend.identity.schemas import Permission
from seo_optimus_backend.jobs.models import JobStep
from seo_optimus_backend.jobs.runtime import execute
from seo_optimus_backend.jobs.service import clock, get_job, recover
from seo_optimus_backend.safe_fetch import Fetched

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LOCAL_MIGRATION_TESTS") != "1",
    reason="Disposable PostgreSQL/Garage infrastructure opt-in required",
)

ROOT = "https://example.com/"
GOOD = b"""<html><head><title>Synthetic fixture</title>
<meta name="description" content="Synthetic audit evidence">
<link rel="canonical" href="SELF"></head><body><h1>Fixture heading</h1>
<p>This synthetic document supplies enough observed words for deterministic
testing without a required JavaScript sample. It makes no claims about real
traffic positions people prices or search engine indexing. The fixture uses
only closed local code with no external network requests.</p><a href="/a">A</a>
</body></html>"""


def transport(*, noindex: bool = False) -> Callable[[str, int], Fetched]:
    def fetch(url: str, attempt: int) -> Fetched:
        del attempt
        if url.endswith("robots.txt"):
            return Fetched(url, 200, "text/plain", b"User-agent: *\nAllow: /\n", ())
        if url.endswith("sitemap.xml"):
            return Fetched(
                url,
                200,
                "application/xml",
                b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://example.com/</loc></url><url><loc>https://example.com/a</loc></url></urlset>',
                (),
            )
        assert url in {ROOT, ROOT + "a"}, "Closed synthetic registry only"
        body = GOOD.replace(b"SELF", url.encode())
        if noindex:
            body = body.replace(
                b"</head>", b'<meta name="robots" content="noindex"></head>'
            )
        return Fetched(url, 200, "text/html", body, ())

    return fetch


def crawl(
    client: TestClient,
    pid: str,
    engine: Engine,
    control: Engine,
    *,
    noindex: bool = False,
    limited: bool = False,
) -> UUID:
    job, _ = enqueue(client, pid, **({"limits": {"max_urls": 1}} if limited else {}))
    result = drive(
        client, pid, job, engine, control, transport=transport(noindex=noindex)
    )
    assert result["status"] == ("partial" if limited else "succeeded")
    return job


def start(client: TestClient, pid: str, source: UUID) -> UUID:
    result = client.post(
        f"/api/v1/projects/{pid}/audits",
        headers={**auth("owner"), "Idempotency-Key": str(uuid4())},
        json={"crawl_run_id": str(source)},
    )
    assert result.status_code == 202, result.text
    assert (
        result.json()["type"] == "audit.rules"
        and result.json()["progress"]["stage"] == "rules"
    )
    assert result.json()["deadline_at"] is None and result.json()["cost"] is None
    return UUID(result.json()["id"])


def drain(
    client: TestClient, pid: str, job: UUID, engine: Engine, control: Engine
) -> dict[str, object]:
    began = monotonic()
    while monotonic() - began < 30:
        execute(job, engine, control)
        result = client.get(
            f"/api/v1/projects/{pid}/jobs/{job}", headers=auth("owner")
        ).json()
        if result["status"] in {"succeeded", "partial", "canceled", "failed"}:
            return dict(result)
        sleep(0.02)
    raise AssertionError("Synthetic audit did not finish")


def test_full_coverage_group_priority_and_comparison(
    identity_engine: Engine, jobs_control: Engine
) -> None:
    with client_for(identity_engine) as client:
        _, pid, actor = job_project(client)
        try:
            source = crawl(client, pid, identity_engine, jobs_control, noindex=True)
            old = start(client, pid, source)
            assert (
                drain(client, pid, old, identity_engine, jobs_control)["status"]
                == "succeeded"
            )
            path = f"/api/v1/projects/{pid}/audits/{old}"
            before = client.get(path, headers=auth("owner")).json()
            coverage = before["coverage"]
            assert (
                coverage["complete"] and coverage["evaluated"] == coverage["expected"]
            )
            assert coverage["unknown"] == 2  # optional actual GSC indexing only
            assert coverage["ratio"] < 1
            rules = client.get(path + "/rules", headers=auth("owner")).json()
            assert len(rules) == 21 and all(r["version"] == VERSION for r in rules)
            issues = client.get(path + "/issues", headers=auth("owner")).json()["items"]
            csv_page = client.get(
                path + "/export", headers=auth("owner"), params={"limit": 1}
            )
            assert csv_page.status_code == 200
            assert csv_page.headers["content-type"].startswith("text/csv")
            assert (
                csv_page.headers["content-disposition"]
                == 'attachment; filename="audit-issues.csv"'
            )
            assert csv_page.headers["cache-control"] == "no-store"
            assert len(csv_page.text.splitlines()) == 2
            assert UUID(csv_page.headers["x-next-cursor"])
            assert (
                client.get(
                    path + "/export", headers=auth("owner"), params={"limit": 201}
                ).status_code
                == 422
            )
            assert client.get(path + "/export").status_code == 401
            systemic = next(i for i in issues if i["rule_id"] == "site.noindex")
            assert systemic["priority"] == "P0" and systemic["components"]["systemic"]
            noindex = next(i for i in issues if i["rule_id"] == "html.robots")
            assert (
                noindex["affected_count"] == 2
                and noindex["components"]["version"] == "prd-v1-half-up"
            )
            assert noindex["evidence"][0]["snapshot_id"]
            assert (
                client.get(
                    path + f"/issues/{noindex['id']}", headers=auth("owner")
                ).json()
                == noindex
            )
            fixed_source = crawl(client, pid, identity_engine, jobs_control)
            new = start(client, pid, fixed_source)
            assert (
                drain(client, pid, new, identity_engine, jobs_control)["status"]
                == "succeeded"
            )
            compare = f"/api/v1/projects/{pid}/audits/{new}/compare/{old}"
            rows = []
            cursor = None
            while True:
                page = client.get(
                    compare,
                    headers=auth("owner"),
                    params={"limit": 3, **({"cursor": cursor} if cursor else {})},
                ).json()
                assert page["comparable"]
                rows.extend(page["items"])
                cursor = page["next_cursor"]
                if cursor is None:
                    break
            assert (
                len({r["fingerprint"] for r in rows})
                == len(rows)
                == coverage["expected"]
            )
            assert {r["change"] for r in rows if r["rule_id"] == "html.robots"} == {
                "resolved"
            }
            assert {r["change"] for r in rows if r["rule_id"] == "gsc.indexing"} == {
                "inconclusive"
            }
            assert client.get(path, headers=auth("owner")).json() == before
            # Duplicate deliveries cannot append another batch or another issue.
            execute(old, identity_engine, jobs_control)
            assert client.get(path, headers=auth("owner")).json() == before
            assert (
                client.get(
                    compare, headers=auth("owner"), params={"limit": 201}
                ).status_code
                == 422
            )
        finally:
            cleanup_artifacts(identity_engine, actor, pid)


def test_partial_missing_urls_cancel_resume_and_deadline(
    identity_engine: Engine, jobs_control: Engine
) -> None:
    with client_for(identity_engine) as client:
        _, pid, actor = job_project(client)
        try:
            full = crawl(client, pid, identity_engine, jobs_control, noindex=True)
            baseline = start(client, pid, full)
            drain(client, pid, baseline, identity_engine, jobs_control)
            limited = crawl(client, pid, identity_engine, jobs_control, limited=True)
            job = start(client, pid, limited)
            assert (
                drain(client, pid, job, identity_engine, jobs_control)["status"]
                == "partial"
            )
            path = f"/api/v1/projects/{pid}/audits/{job}"
            report = client.get(path, headers=auth("owner")).json()
            assert (
                not report["coverage"]["complete"]
                and "CRAWL_INCOMPLETE" in report["coverage"]["reasons"]
            )
            comparison = client.get(
                path + f"/compare/{baseline}",
                headers=auth("owner"),
                params={"limit": 200},
            ).json()
            assert all(
                r["change"] == "inconclusive"
                for r in comparison["items"]
                if r["url"] == ROOT + "a"
            )
            assert not any(
                i["priority"] == "P0"
                for i in client.get(path + "/issues", headers=auth("owner")).json()[
                    "items"
                ]
            )
            canceled = start(client, pid, full)
            execute(canceled, identity_engine, jobs_control)
            client.post(
                f"/api/v1/projects/{pid}/jobs/{canceled}/cancel", headers=auth("owner")
            )
            drain(client, pid, canceled, identity_engine, jobs_control)
            canceled_path = f"/api/v1/projects/{pid}/audits/{canceled}"
            previous = client.get(canceled_path, headers=auth("owner")).json()
            assert (
                previous["status"] == "canceled"
                and not previous["coverage"]["complete"]
            )
            headers = {**auth("owner"), "Idempotency-Key": str(uuid4())}
            resumed = client.post(canceled_path + "/resume", headers=headers, json={})
            assert resumed.status_code == 202, resumed.text
            new = UUID(resumed.json()["id"])
            assert client.post(
                canceled_path + "/resume", headers=headers, json={}
            ).json()["id"] == str(new)
            assert (
                drain(client, pid, new, identity_engine, jobs_control)["status"]
                == "succeeded"
            )
            assert client.get(canceled_path, headers=auth("owner")).json() == previous
            deadline = client.post(
                f"/api/v1/projects/{pid}/audits",
                headers={**auth("owner"), "Idempotency-Key": str(uuid4())},
                json={"crawl_run_id": str(full), "deadline_at": "2020-01-01T00:00:00Z"},
            )
            assert deadline.status_code == 202
            expired = UUID(deadline.json()["id"])
            assert (
                drain(client, pid, expired, identity_engine, jobs_control)["error_code"]
                == "AUDIT_DEADLINE"
            )
        finally:
            cleanup_artifacts(identity_engine, actor, pid)


def test_rollback_checkpoint_stale_lease_and_recovery(
    identity_engine: Engine, jobs_control: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    with client_for(identity_engine) as client:
        _, pid, actor = job_project(client)
        try:
            source = crawl(client, pid, identity_engine, jobs_control)
            job_id = start(client, pid, source)
            save = service.save

            def crash(*args: object, **kwargs: object) -> None:
                save(*args, **kwargs)  # type: ignore[arg-type]
                raise RuntimeError("synthetic transaction crash")

            monkeypatch.setattr(service, "save", crash)
            with pytest.raises(RuntimeError, match="synthetic transaction crash"):
                execute(job_id, identity_engine, jobs_control)
            monkeypatch.setattr(service, "save", save)
            with worker_repository(
                identity_engine,
                actor_id=actor,
                project_id=UUID(pid),
                permission=Permission.EDIT,
                request_id=uuid4(),
            ) as repo:
                job = get_job(repo, UUID(pid), job_id, edit=True)
                assert job.processed == 0
                assert (
                    repo.session.scalar(
                        select(func.count())
                        .select_from(Finding)
                        .where(Finding.audit_id == job_id)
                    )
                    == 0
                )
                step = repo.session.scalar(
                    select(JobStep).where(JobStep.job_id == job.id)
                )
                assert step is not None and step.lease_token
                old_token = step.lease_token
                step.lease_until = clock(repo) - timedelta(seconds=1)
                repo.session.flush()
                service.batch(repo, job, old_token)
                assert job.processed == 0
                recover(repo, job)
                job.available_at = clock(repo)
            assert (
                drain(client, pid, job_id, identity_engine, jobs_control)["status"]
                == "succeeded"
            )
            with worker_repository(
                identity_engine,
                actor_id=actor,
                project_id=UUID(pid),
                permission=Permission.READ,
                request_id=uuid4(),
            ) as repo:
                run = service.get_audit(repo, UUID(pid), job_id)
                assert (
                    repo.session.scalar(
                        select(func.count())
                        .select_from(Finding)
                        .where(Finding.audit_id == job_id)
                    )
                    == run.expected
                )
        finally:
            cleanup_artifacts(identity_engine, actor, pid)


def test_scope_roles_idempotency_fk_and_worker_revocation(
    identity_engine: Engine, jobs_control: Engine
) -> None:
    with client_for(identity_engine) as client:
        wid, pid, actor = job_project(client)
        try:
            source = crawl(client, pid, identity_engine, jobs_control)
            job = start(client, pid, source)
            drain(client, pid, job, identity_engine, jobs_control)
            base = f"/api/v1/projects/{pid}/audits"
            second = client.post(
                f"/api/v1/workspaces/{wid}/projects",
                headers=auth("owner"),
                json=PROJECT,
            ).json()["id"]
            foreign = f"/api/v1/projects/{second}/audits/{job}"
            for suffix in (
                "",
                "/rules",
                "/findings",
                "/issues",
                "/export",
                f"/compare/{job}",
            ):
                assert (
                    client.get(foreign + suffix, headers=auth("owner")).status_code
                    == 404
                )
            assert (
                client.post(
                    f"/api/v1/projects/{second}/audits",
                    headers={**auth("owner"), "Idempotency-Key": str(uuid4())},
                    json={"crawl_run_id": str(source)},
                ).status_code
                == 404
            )
            header = {**auth("owner"), "Idempotency-Key": str(uuid4())}
            first = client.post(
                base, headers=header, json={"crawl_run_id": str(source)}
            )
            assert (
                client.post(
                    base, headers=header, json={"crawl_run_id": str(source)}
                ).json()["id"]
                == first.json()["id"]
            )
            assert (
                client.post(
                    base,
                    headers=header,
                    json={
                        "crawl_run_id": str(source),
                        "deadline_at": "2020-01-01T00:00:00Z",
                    },
                ).status_code
                == 409
            )
            assert (
                client.post(
                    base,
                    headers=header,
                    json={"crawl_run_id": str(source), "project_id": second},
                ).status_code
                == 422
            )
            with Session(identity_engine) as session, session.begin():
                assert session.scalar(select(func.count()).select_from(Finding)) == 0
                assert session.scalar(select(func.count()).select_from(Audit)) == 0
                assert session.scalar(select(func.count()).select_from(Issue)) == 0
            with pytest.raises(DBAPIError):
                with worker_repository(
                    identity_engine,
                    actor_id=actor,
                    project_id=UUID(pid),
                    permission=Permission.EDIT,
                    request_id=uuid4(),
                ) as repo:
                    repo.session.execute(
                        update(Finding)
                        .where(Finding.audit_id == job)
                        .values(reason="tamper")
                    )
            with pytest.raises(DBAPIError):
                with worker_repository(
                    identity_engine,
                    actor_id=actor,
                    project_id=UUID(second),
                    permission=Permission.EDIT,
                    request_id=uuid4(),
                ) as repo:
                    repo.session.add(
                        Audit(
                            id=uuid4(),
                            job_id=job,
                            workspace_id=UUID(wid),
                            project_id=UUID(second),
                            crawl_run_id=source,
                            registry_version=VERSION,
                            mode="full",
                            source_complete=True,
                            subjects=1,
                            expected=1,
                            rules_snapshot=[],
                        )
                    )
                    repo.session.flush()
            colleague = client.get("/api/v1/me", headers=auth("colleague")).json()["id"]
            members = f"/api/v1/workspaces/{wid}/members"
            client.put(
                members,
                headers=auth("owner"),
                json={"user_id": colleague, "role": "viewer"},
            )
            client.put(
                f"/api/v1/projects/{pid}/members",
                headers=auth("owner"),
                json={"user_id": colleague},
            )
            assert (
                client.get(
                    base + f"/{job}/findings", headers=auth("colleague")
                ).status_code
                == 200
            )
            assert (
                client.post(
                    base,
                    headers={**auth("colleague"), "Idempotency-Key": str(uuid4())},
                    json={"crawl_run_id": str(source)},
                ).status_code
                == 403
            )
            client.put(
                members,
                headers=auth("owner"),
                json={"user_id": colleague, "role": "editor"},
            )
            queued = client.post(
                base,
                headers={**auth("colleague"), "Idempotency-Key": str(uuid4())},
                json={"crawl_run_id": str(source)},
            )
            assert queued.status_code == 202
            revoked = UUID(queued.json()["id"])
            client.delete(
                f"/api/v1/projects/{pid}/members/{colleague}", headers=auth("owner")
            )
            execute(revoked, identity_engine, jobs_control)
            assert (
                client.get(
                    f"/api/v1/projects/{pid}/jobs/{revoked}", headers=auth("owner")
                ).json()["error_code"]
                == "JOB_PERMISSION_REVOKED"
            )
        finally:
            cleanup_artifacts(identity_engine, actor, pid)


def test_real_enrichment_findings_are_sampled_and_missing_is_partial(
    identity_engine: Engine,
    jobs_control: Engine,
) -> None:
    from test_enrichment_runtime import cleanup, enrich
    from test_enrichment_runtime import drain as drain_enrichment
    from test_enrichment_runtime import source as source_crawl

    with client_for(identity_engine) as client:
        _, pid, actor = job_project(client)
        try:
            source_id = source_crawl(client, pid, identity_engine, jobs_control)
            enriched = enrich(client, pid, source_id)
            drain_enrichment(client, pid, enriched, identity_engine, jobs_control)
            base = f"/api/v1/projects/{pid}/audits"
            response = client.post(
                base,
                headers={**auth("owner"), "Idempotency-Key": str(uuid4())},
                json={"crawl_run_id": str(source_id), "enrichment_id": str(enriched)},
            )
            assert response.status_code == 202, response.text
            job_id = UUID(response.json()["id"])
            assert (
                drain(client, pid, job_id, identity_engine, jobs_control)["status"]
                == "partial"
            )
            path = base + f"/{job_id}"
            report = client.get(path, headers=auth("owner")).json()
            assert not report["coverage"]["complete"]
            js = client.get(
                path + "/findings",
                headers=auth("owner"),
                params={"rule_id": "js.consistency"},
            ).json()["items"]
            root = next(r for r in js if r["url"] == ROOT)
            a = next(r for r in js if r["url"] == ROOT + "a")
            assert root["result"] == "unknown" and root["reason"] == "JS_INCOMPLETE"
            assert a["result"] == "fail" and a["evidence"][0]["enrichment_item_id"]
            psi = client.get(
                path + "/findings", headers=auth("owner"), params={"rule_id": "psi.lab"}
            ).json()["items"]
            measured = [r for r in psi if r["result"] == "pass"]
            assert measured and all(
                r["evidence"][0]["observed"]["site_wide_cwv"] is None for r in measured
            )
            # An enrichment from another exact crawl cannot be overlaid.
            other = crawl(client, pid, identity_engine, jobs_control)
            mismatch = client.post(
                base,
                headers={**auth("owner"), "Idempotency-Key": str(uuid4())},
                json={"crawl_run_id": str(other), "enrichment_id": str(enriched)},
            )
            assert (
                mismatch.status_code == 409
                and mismatch.json()["code"] == "AUDIT_ENRICHMENT_MISMATCH"
            )
        finally:
            cleanup(identity_engine, actor, pid)
