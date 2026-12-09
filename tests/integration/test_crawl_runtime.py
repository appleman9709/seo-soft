"""Real PostgreSQL/RLS/S3 with a closed synthetic transport; no public requests."""

import os
from datetime import timedelta
from time import monotonic, sleep
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from test_tenant_isolation import PROJECT, auth, client_for, job_project
from test_tenant_isolation import identity_engine as identity_engine
from test_tenant_isolation import jobs_control as jobs_control

from seo_optimus_backend.crawl import fixture
from seo_optimus_backend.crawl.models import Artifact, Edge, Frontier, Run, Snapshot
from seo_optimus_backend.crawl.runtime import host_slot
from seo_optimus_backend.crawl.schemas import Kind, StorageState
from seo_optimus_backend.identity.repository import (
    AccessError,
    set_scope,
    worker_repository,
)
from seo_optimus_backend.identity.schemas import Permission
from seo_optimus_backend.jobs.models import JobStep
from seo_optimus_backend.jobs.runtime import execute
from seo_optimus_backend.jobs.service import claim, clock, get_job, recover
from seo_optimus_backend.safe_fetch import Fetched
from seo_optimus_backend.storage import (
    BUCKET,
    ObjectRef,
    ScopedStorage,
    StorageError,
    local_s3,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LOCAL_MIGRATION_TESTS") != "1",
    reason="Requires disposable local infrastructure opt-in",
)


def enqueue(
    client: TestClient, project: str, **body: object
) -> tuple[UUID, dict[str, str]]:
    headers = {**auth("owner"), "Idempotency-Key": str(uuid4())}
    result = client.post(
        f"/api/v1/projects/{project}/crawls",
        headers=headers,
        json={"source": "synthetic", **body},
    )
    assert result.status_code == 202, result.text
    assert (
        result.json()["synthetic"] is True
        and result.json()["progress"]["stage"] == "crawl"
    )
    return UUID(result.json()["id"]), headers


def drive(
    client: TestClient,
    project: str,
    job: UUID,
    engine: Engine,
    control: Engine,
    *,
    transport: object = None,
) -> dict[str, object]:
    # This is a fixture watchdog, not a runtime/global crawl deadline.
    started = monotonic()
    while monotonic() - started < 90:
        execute(
            job,
            engine,
            control,
            crawl_transport=transport if callable(transport) else None,
        )
        result = client.get(
            f"/api/v1/projects/{project}/jobs/{job}", headers=auth("owner")
        )
        assert result.status_code == 200, result.text
        data = result.json()
        if data["status"] in {"succeeded", "partial", "failed", "canceled"}:
            return dict(data)
        sleep(0.1)
    raise AssertionError("Synthetic crawl did not reach a terminal state")


def cleanup_artifacts(engine: Engine, actor: UUID, project: str) -> None:
    # Delete only exact refs created in this disposable project. No prefix delete,
    # external bucket, application volume or unrelated object is touched.
    with worker_repository(
        engine,
        actor_id=actor,
        project_id=UUID(project),
        permission=Permission.EDIT,
        request_id=uuid4(),
    ) as repo:
        storage = ScopedStorage(repo, UUID(project), local_s3())
        refs = [
            ObjectRef.model_validate(a.ref)
            for a in repo.session.scalars(select(Artifact))
        ]
        for ref in refs:
            storage.client.delete_object(Bucket=BUCKET, Key=storage.key(ref))


def test_crawl_complete_scope_redirects_snapshots_and_raw(
    identity_engine: Engine, jobs_control: Engine
) -> None:
    with client_for(identity_engine) as client:
        wid, pid, actor = job_project(client)
        try:
            path = f"/api/v1/projects/{pid}/crawls"
            disabled = client.post(
                path,
                headers={**auth("owner"), "Idempotency-Key": str(uuid4())},
                json={},
            )
            assert (
                disabled.status_code == 409
                and disabled.json()["code"] == "CRAWL_LIVE_DISABLED"
            )
            job, headers = enqueue(client, pid)
            replay = client.post(path, headers=headers, json={"source": "synthetic"})
            assert replay.status_code == 202 and replay.json()["id"] == str(job)
            assert (
                client.post(
                    path, headers=headers, json={"source": "synthetic", "mode": "quick"}
                ).status_code
                == 409
            )
            calls: list[tuple[str, float]] = []

            def transport(url: str, attempt: int) -> Fetched:
                calls.append((url, monotonic()))
                assert url.startswith(fixture.START) and "/private" not in url
                return fixture.response(url, attempt)

            assert (
                drive(
                    client, pid, job, identity_engine, jobs_control, transport=transport
                )["status"]
                == "succeeded"
            )
            assert calls[0][0].endswith("robots.txt")
            assert all(
                b[1] - a[1] >= 0.95 for a, b in zip(calls, calls[1:], strict=False)
            )
            report = client.get(path + f"/{job}", headers=auth("owner")).json()
            assert (
                report["discovered"] == 7
                and report["fetched"] == 6
                and report["blocked"] == 1
            )
            assert (
                report["coverage"] == 1.0
                and report["pending"] == 0
                and report["failed"] == 0
            )
            assert (
                client.get(path + f"/{job}", headers=auth("colleague")).status_code
                == 404
            )
            frontier = client.get(
                path + f"/{job}/frontier", headers=auth("owner")
            ).json()["items"]
            private = next(r for r in frontier if r["url"].endswith("/private"))
            assert private["state"] == "blocked" and private["attempts"] == 0
            snapshots = client.get(
                path + f"/{job}/snapshots", headers=auth("owner")
            ).json()["items"]
            assert len(snapshots) == 6
            home = next(r for r in snapshots if r["url"] == fixture.START)
            assert home["observations"]["title"] == "Synthetic home"
            artifact = home["raw_artifact_id"]
            link_path = path + f"/{job}/artifacts/{artifact}/link"
            assert client.post(link_path, headers=auth("owner")).status_code == 200
            assert client.post(link_path, headers=auth("colleague")).status_code == 404
            with worker_repository(
                identity_engine,
                actor_id=actor,
                project_id=UUID(pid),
                permission=Permission.EDIT,
                request_id=job,
            ) as repo:
                assert (
                    repo.session.scalar(select(func.count()).select_from(Snapshot)) == 6
                )
                assert (
                    repo.session.scalar(
                        select(Edge.occurrences).where(Edge.anchor == "Page A")
                    )
                    == 2
                )
                assert all(
                    a.body is None and a.state == StorageState.READY
                    for a in repo.session.scalars(select(Artifact))
                )
                rls = repo.session.execute(
                    text(
                        "SELECT relname,relrowsecurity,relforcerowsecurity "
                        "FROM pg_class WHERE relname IN ('crawl_runs',"
                        "'crawl_frontier','crawl_artifacts','pages',"
                        "'page_snapshots','link_edges','crawl_host_slots')"
                    )
                ).all()
                assert len(rls) == 7 and all(r[1] and r[2] for r in rls)
            with Session(identity_engine) as session, session.begin():
                set_scope(session, actor=actor, workspace=None, project=None)
                assert session.scalar(select(func.count()).select_from(Run)) == 0
            with (
                Session(identity_engine) as session,
                session.begin(),
                pytest.raises(DBAPIError),
            ):
                session.execute(text("SELECT * FROM crawl_host_slots"))
        finally:
            cleanup_artifacts(identity_engine, actor, pid)


def test_crawl_partial_continuation_preserves_original_and_cancellation(
    identity_engine: Engine, jobs_control: Engine
) -> None:
    with client_for(identity_engine) as client:
        _, pid, actor = job_project(client)
        try:
            job, _ = enqueue(client, pid, limits={"max_urls": 1})
            assert (
                drive(client, pid, job, identity_engine, jobs_control)["status"]
                == "partial"
            )
            path = f"/api/v1/projects/{pid}/crawls"
            old = client.get(path + f"/{job}", headers=auth("owner")).json()
            assert old["deferred"] > 0 and old["fetched"] == 1
            with worker_repository(
                identity_engine,
                actor_id=actor,
                project_id=UUID(pid),
                permission=Permission.EDIT,
                request_id=job,
            ) as repo:
                preserved = set(
                    repo.session.scalars(
                        select(Snapshot.artifact_id).where(Snapshot.run_id == job)
                    )
                )
            headers = {**auth("owner"), "Idempotency-Key": str(uuid4())}
            resumed = client.post(
                path + f"/{job}/resume",
                headers=headers,
                json={"limits": {"max_urls": 50}},
            )
            assert resumed.status_code == 202, resumed.text
            continuation = UUID(resumed.json()["id"])
            assert client.post(
                path + f"/{job}/resume",
                headers=headers,
                json={"limits": {"max_urls": 50}},
            ).json()["id"] == str(continuation)
            assert (
                drive(client, pid, continuation, identity_engine, jobs_control)[
                    "status"
                ]
                == "succeeded"
            )
            assert client.get(path + f"/{job}", headers=auth("owner")).json() == old
            new = client.get(path + f"/{continuation}", headers=auth("owner")).json()
            assert new["resumed_from_id"] == str(job) and new["coverage"] == 1.0
            with worker_repository(
                identity_engine,
                actor_id=actor,
                project_id=UUID(pid),
                permission=Permission.EDIT,
                request_id=job,
            ) as repo:
                inherited = set(
                    repo.session.scalars(
                        select(Snapshot.artifact_id).where(
                            Snapshot.run_id == continuation
                        )
                    )
                )
                assert preserved <= inherited
            canceled, _ = enqueue(client, pid)
            assert (
                client.post(
                    f"/api/v1/projects/{pid}/jobs/{canceled}/cancel",
                    headers=auth("owner"),
                ).json()["status"]
                == "canceled"
            )
            execute(canceled, identity_engine, jobs_control)
            assert (
                client.get(path + f"/{canceled}", headers=auth("owner")).json()[
                    "fetched"
                ]
                == 0
            )
        finally:
            cleanup_artifacts(identity_engine, actor, pid)


def test_crawl_crash_after_put_reconciles_without_reput(
    identity_engine: Engine, jobs_control: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    with client_for(identity_engine) as client:
        _, pid, actor = job_project(client)
        original = ScopedStorage.put
        writes: list[UUID] = []

        def crash(storage: ScopedStorage, ref: ObjectRef, body: bytes) -> None:
            writes.append(ref.object_id)
            original(storage, ref, body)
            if len(writes) == 1:
                raise RuntimeError("synthetic process crash after S3 response")

        monkeypatch.setattr(ScopedStorage, "put", crash)
        try:
            job, _ = enqueue(client, pid)
            with pytest.raises(RuntimeError, match="synthetic process crash"):
                execute(job, identity_engine, jobs_control)
            with worker_repository(
                identity_engine,
                actor_id=actor,
                project_id=UUID(pid),
                permission=Permission.EDIT,
                request_id=job,
            ) as repo:
                row = get_job(repo, UUID(pid), job, edit=True)
                current = repo.session.scalar(
                    select(JobStep).where(JobStep.job_id == job)
                )
                assert current is not None
                stale = current.lease_token
                current.lease_until = clock(repo) - timedelta(seconds=1)
                recover(repo, row)
                row.available_at = clock(repo)
                assert current.lease_token != stale
                assert (
                    repo.session.scalar(select(Artifact.state)) == StorageState.SENDING
                )
            execute(job, identity_engine, jobs_control)
            assert len(writes) == 1
            assert (
                drive(client, pid, job, identity_engine, jobs_control)["status"]
                == "succeeded"
            )
            assert len(writes) == len(set(writes))
        finally:
            cleanup_artifacts(identity_engine, actor, pid)


def test_unknown_object_outcome_stays_partial_and_resume_only_reads(
    identity_engine: Engine, jobs_control: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    with client_for(identity_engine) as client:
        _, pid, actor = job_project(client)
        writes: list[UUID] = []

        def unknown(storage: ScopedStorage, ref: ObjectRef, body: bytes) -> None:
            writes.append(ref.object_id)
            raise StorageError("STORAGE_OUTCOME_UNKNOWN")

        monkeypatch.setattr(ScopedStorage, "put", unknown)
        try:
            job, _ = enqueue(client, pid)
            result = drive(client, pid, job, identity_engine, jobs_control)
            assert result["status"] == "partial" and len(writes) == 1
            resumed = client.post(
                f"/api/v1/projects/{pid}/crawls/{job}/resume",
                headers={**auth("owner"), "Idempotency-Key": str(uuid4())},
                json={"limits": {}},
            )
            assert resumed.status_code == 202, resumed.text
            next_job = UUID(resumed.json()["id"])
            assert (
                drive(client, pid, next_job, identity_engine, jobs_control)["status"]
                == "partial"
            )
            assert len(writes) == 1
        finally:
            cleanup_artifacts(identity_engine, actor, pid)


def test_shared_host_slot_requires_scoped_active_lease(
    identity_engine: Engine, jobs_control: Engine
) -> None:
    with client_for(identity_engine) as client:
        _, pid, actor = job_project(client)
        _, other_pid, _ = job_project(client)
        first, _ = enqueue(client, pid)
        second, _ = enqueue(client, other_pid)
        for job_id, project_id in ((first, pid), (second, other_pid)):
            with worker_repository(
                identity_engine,
                actor_id=actor,
                project_id=UUID(project_id),
                permission=Permission.EDIT,
                request_id=job_id,
            ) as repo:
                row = get_job(repo, UUID(project_id), job_id, edit=True)
                lease = claim(repo, row)
                assert lease is not None
                item = repo.session.scalar(
                    select(Frontier).where(
                        Frontier.run_id == job_id, Frontier.kind == Kind.ROBOTS
                    )
                )
                assert item is not None
                wait = host_slot(repo, item, lease, 1.0)
                assert (wait is None) if job_id == first else (wait is not None)
        with (
            worker_repository(
                identity_engine,
                actor_id=actor,
                project_id=UUID(pid),
                permission=Permission.EDIT,
                request_id=first,
            ) as repo,
            pytest.raises(DBAPIError),
        ):
            assert item is not None
            repo.session.execute(
                text("SELECT public.crawl_host_slot(:id,:token,1,false)"),
                {"id": item.id, "token": uuid4()},
            )


def test_crawl_cross_project_roles_fk_and_worker_revocation(
    identity_engine: Engine, jobs_control: Engine
) -> None:
    with client_for(identity_engine) as client:
        wid, pid, actor = job_project(client)
        foreign = client.post(
            f"/api/v1/workspaces/{wid}/projects", headers=auth("owner"), json=PROJECT
        ).json()["id"]
        job, _ = enqueue(client, pid)
        other_job, _ = enqueue(client, foreign)
        foreign_path = f"/api/v1/projects/{foreign}/crawls/{job}"
        for suffix in ("", "/frontier", "/snapshots"):
            assert (
                client.get(foreign_path + suffix, headers=auth("owner")).status_code
                == 404
            )
        assert (
            client.post(
                foreign_path + "/resume",
                headers={**auth("owner"), "Idempotency-Key": str(uuid4())},
                json={"limits": {}},
            ).status_code
            == 404
        )
        with worker_repository(
            identity_engine,
            actor_id=actor,
            project_id=UUID(pid),
            permission=Permission.EDIT,
            request_id=job,
        ) as repo:
            assert set(repo.session.scalars(select(Run.id))) == {job}
            saved = repo.session.scalar(select(Frontier).where(Frontier.run_id == job))
            assert saved is not None
            values = {
                c.name: getattr(saved, c.name)
                for c in Frontier.__table__.columns
                if c.name not in {"id", "created_at", "updated_at"}
            }
            values.update(id=uuid4(), run_id=other_job)
            with pytest.raises(DBAPIError), repo.session.begin_nested():
                repo.session.add(Frontier(**values))
                repo.session.flush()
        colleague = client.get("/api/v1/me", headers=auth("colleague")).json()["id"]
        member_path = f"/api/v1/workspaces/{wid}/members"
        assert (
            client.put(
                member_path,
                headers=auth("owner"),
                json={"user_id": colleague, "role": "viewer"},
            ).status_code
            == 200
        )
        assert (
            client.put(
                f"/api/v1/projects/{pid}/members",
                headers=auth("owner"),
                json={"user_id": colleague},
            ).status_code
            == 204
        )
        path = f"/api/v1/projects/{pid}/crawls"
        assert (
            client.get(path + f"/{job}", headers=auth("colleague")).status_code == 200
        )
        assert (
            client.post(
                path,
                headers={**auth("colleague"), "Idempotency-Key": str(uuid4())},
                json={"source": "synthetic"},
            ).status_code
            == 403
        )
        assert (
            client.put(
                member_path,
                headers=auth("owner"),
                json={"user_id": colleague, "role": "editor"},
            ).status_code
            == 200
        )
        submitted = client.post(
            path,
            headers={**auth("colleague"), "Idempotency-Key": str(uuid4())},
            json={"source": "synthetic"},
        )
        assert submitted.status_code == 202, submitted.text
        revoked = UUID(submitted.json()["id"])
        assert (
            client.delete(
                f"/api/v1/projects/{pid}/members/{colleague}", headers=auth("owner")
            ).status_code
            == 204
        )
        execute(
            revoked,
            identity_engine,
            jobs_control,
            crawl_transport=lambda *_: pytest.fail("Revoked worker must not fetch"),
        )
        result = client.get(
            f"/api/v1/projects/{pid}/jobs/{revoked}", headers=auth("owner")
        ).json()
        assert (
            result["status"] == "failed"
            and result["error_code"] == "JOB_PERMISSION_REVOKED"
        )
        with (
            pytest.raises(AccessError),
            worker_repository(
                identity_engine,
                actor_id=UUID(colleague),
                project_id=UUID(pid),
                permission=Permission.READ,
                request_id=uuid4(),
            ),
        ):
            pytest.fail("Revoked scope must fail before repository access")


def test_robots_redirect_and_page_redirect_reauthorize_before_target(
    identity_engine: Engine, jobs_control: Engine
) -> None:
    with client_for(identity_engine) as client:
        _, pid, actor = job_project(client)
        calls: list[str] = []

        def transport(url: str, attempt: int) -> Fetched:
            calls.append(url)
            if url.endswith("/robots.txt"):
                return Fetched(
                    url, 301, "text/plain", b"", (("location", "/rules.txt"),)
                )
            if url.endswith("/rules.txt"):
                return Fetched(
                    url, 200, "text/plain", b"User-agent: *\nDisallow: /private\n"
                )
            if url == fixture.START:
                return Fetched(url, 302, "text/html", b"", (("location", "/private"),))
            if url.endswith("/sitemap.xml"):
                return Fetched(url, 404, "text/plain", b"synthetic missing")
            raise AssertionError("Redirect target must be blocked by robots")

        try:
            job, _ = enqueue(client, pid)
            assert (
                drive(
                    client, pid, job, identity_engine, jobs_control, transport=transport
                )["status"]
                == "succeeded"
            )
            assert fixture.START + "private" not in calls
            report = client.get(
                f"/api/v1/projects/{pid}/crawls/{job}", headers=auth("owner")
            ).json()
            assert report["discovered"] == 2 and report["blocked"] == 1
        finally:
            cleanup_artifacts(identity_engine, actor, pid)
