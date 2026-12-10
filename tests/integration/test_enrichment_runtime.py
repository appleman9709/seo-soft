"""Real isolated Chromium + scoped PostgreSQL/S3, closed synthetic website only."""

import json
import os
from datetime import timedelta
from time import monotonic, sleep
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, update
from sqlalchemy.exc import DBAPIError
from test_crawl_runtime import cleanup_artifacts, drive, enqueue
from test_tenant_isolation import PROJECT, auth, client_for, job_project
from test_tenant_isolation import identity_engine as identity_engine
from test_tenant_isolation import jobs_control as jobs_control

from seo_optimus_backend.enrichment import renderer as renderer_module
from seo_optimus_backend.enrichment import runtime as enrichment_runtime
from seo_optimus_backend.enrichment.models import Enrichment, Item
from seo_optimus_backend.enrichment.psi import EnrichError
from seo_optimus_backend.enrichment.renderer import render
from seo_optimus_backend.enrichment.schemas import Limits
from seo_optimus_backend.identity.repository import worker_repository
from seo_optimus_backend.identity.schemas import Permission
from seo_optimus_backend.jobs.models import JobStep
from seo_optimus_backend.jobs.runtime import execute
from seo_optimus_backend.jobs.service import clock, get_job, recover
from seo_optimus_backend.storage import (
    BUCKET,
    ObjectRef,
    ScopedStorage,
    StorageError,
    local_s3,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LOCAL_MIGRATION_TESTS") != "1",
    reason="Disposable local infrastructure + isolated renderer opt-in required",
)


def enrich(client: TestClient, pid: str, crawl: UUID, **extra: object) -> UUID:
    result = client.post(
        f"/api/v1/projects/{pid}/enrichments",
        headers={**auth("owner"), "Idempotency-Key": str(uuid4())},
        json={"crawl_run_id": str(crawl), **extra},
    )
    assert result.status_code == 202, result.text
    assert result.json()["progress"]["stage"] == "enrichment"
    return UUID(result.json()["id"])


def drain(
    client: TestClient, pid: str, job: UUID, engine: Engine, control: Engine
) -> dict[str, object]:
    started = monotonic()
    while monotonic() - started < 90:
        execute(job, engine, control)
        result = client.get(
            f"/api/v1/projects/{pid}/jobs/{job}", headers=auth("owner")
        ).json()
        if result["status"] in {"succeeded", "partial", "failed", "canceled"}:
            return dict(result)
        sleep(0.05)
    raise AssertionError("Synthetic enrichment did not finish")


def cleanup(engine: Engine, actor: UUID, pid: str) -> None:
    with worker_repository(
        engine,
        actor_id=actor,
        project_id=UUID(pid),
        permission=Permission.EDIT,
        request_id=uuid4(),
    ) as repo:
        storage = ScopedStorage(repo, UUID(pid), local_s3())
        for item in repo.session.scalars(select(Item)):
            if item.ref:
                storage.client.delete_object(
                    Bucket=BUCKET, Key=storage.key(ObjectRef.model_validate(item.ref))
                )
    cleanup_artifacts(engine, actor, pid)


def source(client: TestClient, pid: str, engine: Engine, control: Engine) -> UUID:
    crawl, _ = enqueue(client, pid)
    assert drive(client, pid, crawl, engine, control)["status"] == "succeeded"
    return crawl


def test_enrichment_real_renderer_diff_sampling_scope_and_original_immutable(
    identity_engine: Engine, jobs_control: Engine
) -> None:
    with client_for(identity_engine) as client:
        wid, pid, actor = job_project(client)
        try:
            crawl = source(client, pid, identity_engine, jobs_control)
            old = client.get(
                f"/api/v1/projects/{pid}/crawls/{crawl}", headers=auth("owner")
            ).json()
            job = enrich(client, pid, crawl)
            assert (
                drain(client, pid, job, identity_engine, jobs_control)["status"]
                == "partial"
            )
            path = f"/api/v1/projects/{pid}/enrichments/{job}"
            report = client.get(path, headers=auth("owner")).json()
            assert (
                report["sampled"]
                and report["source_complete"]
                and report["selected"] == 8
            )
            rows = client.get(path + "/items", headers=auth("owner")).json()["items"]
            rendered = next(
                i for i in rows if i["method"] == "js" and i["url"].endswith("/a")
            )
            assert rendered["state"] == "succeeded" and rendered["raw_available"]
            assert rendered["result"]["diff"]["title"] == {
                "raw": "Synthetic page",
                "rendered": "Synthetic rendered page",
            }
            assert rendered["result"]["observations"]["render_mode"] == "rendered"
            root = next(
                i
                for i in rows
                if i["method"] == "js" and i["url"] == "https://example.com/"
            )
            assert (
                root["state"] == "partial" and root["error_code"] == "JS_SCRIPT_ERROR"
            )
            psi = next(i for i in rows if i["method"] == "psi")
            assert psi["result"]["observations"]["field_status"] == "missing"
            assert psi["result"]["observations"]["site_wide_cwv"] is None
            assert (
                client.post(
                    path + f"/items/{rendered['id']}/raw-link", headers=auth("owner")
                ).status_code
                == 200
            )
            assert (
                client.get(
                    f"/api/v1/projects/{pid}/crawls/{crawl}", headers=auth("owner")
                ).json()
                == old
            )
            foreign = client.post(
                f"/api/v1/workspaces/{wid}/projects",
                headers=auth("owner"),
                json=PROJECT,
            ).json()["id"]
            assert (
                client.get(
                    f"/api/v1/projects/{foreign}/enrichments/{job}",
                    headers=auth("owner"),
                ).status_code
                == 404
            )
            assert (
                client.post(
                    f"/api/v1/projects/{foreign}/enrichments",
                    headers={**auth("owner"), "Idempotency-Key": str(uuid4())},
                    json={"crawl_run_id": str(crawl)},
                ).status_code
                == 404
            )
            assert client.get(path, headers=auth("colleague")).status_code == 404
            assert (
                client.get(path + "/items?limit=201", headers=auth("owner")).status_code
                == 422
            )
            with worker_repository(
                identity_engine,
                actor_id=actor,
                project_id=UUID(pid),
                permission=Permission.EDIT,
                request_id=job,
            ) as repo:
                assert set(repo.session.scalars(select(Enrichment.id))) == {job}
                with repo.session.begin_nested():
                    changed = repo.session.execute(
                        update(Item)
                        .where(Item.id == UUID(rendered["id"]))
                        .values(result={"forged": True})
                        .returning(Item.id)
                    ).all()
                    assert (
                        changed == []
                    )  # RLS hides immutable terminal rows from UPDATE.
        finally:
            cleanup(identity_engine, actor, pid)


def test_missing_and_timeout_psi_are_partial_not_false_pass(
    identity_engine: Engine, jobs_control: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    with client_for(identity_engine) as client:
        _, pid, actor = job_project(client)
        try:
            crawl = source(client, pid, identity_engine, jobs_control)

            class Missing:
                async def measure(self, url: str, strategy: str) -> bytes:
                    return json.dumps({"id": url}).encode()

            class Timeout:
                async def measure(self, url: str, strategy: str) -> bytes:
                    raise TimeoutError("synthetic only")

            for adapter, code in (
                (Missing, "PSI_MISSING_LAB"),
                (Timeout, "PSI_TIMEOUT"),
            ):
                monkeypatch.setattr(enrichment_runtime, "SyntheticPSI", adapter)
                job = enrich(client, pid, crawl, limits={"max_js_pages": 0})
                assert (
                    drain(client, pid, job, identity_engine, jobs_control)["status"]
                    == "partial"
                )
                rows = client.get(
                    f"/api/v1/projects/{pid}/enrichments/{job}/items",
                    headers=auth("owner"),
                ).json()["items"]
                assert all(
                    i["error_code"] == code for i in rows if i["method"] == "psi"
                )
                assert all(i["state"] != "succeeded" for i in rows)
        finally:
            cleanup(identity_engine, actor, pid)


def test_enrichment_crash_reconciles_same_artifact_without_put(
    identity_engine: Engine, jobs_control: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    with client_for(identity_engine) as client:
        _, pid, actor = job_project(client)
        try:
            crawl = source(client, pid, identity_engine, jobs_control)
            original = ScopedStorage.put
            writes: list[UUID] = []

            def crash(storage: ScopedStorage, ref: ObjectRef, body: bytes) -> None:
                writes.append(ref.object_id)
                original(storage, ref, body)
                if len(writes) == 1:
                    raise RuntimeError("synthetic post-PUT crash")

            monkeypatch.setattr(ScopedStorage, "put", crash)
            job = enrich(client, pid, crawl, limits={"max_js_pages": 0})
            with pytest.raises(RuntimeError, match="synthetic post-PUT"):
                execute(job, identity_engine, jobs_control)
            with worker_repository(
                identity_engine,
                actor_id=actor,
                project_id=UUID(pid),
                permission=Permission.EDIT,
                request_id=job,
            ) as repo:
                saved = get_job(repo, UUID(pid), job, edit=True)
                lease = repo.session.scalar(
                    select(JobStep).where(JobStep.job_id == job)
                )
                assert lease is not None
                lease.lease_until = clock(repo) - timedelta(seconds=1)
                recover(repo, saved)
                saved.available_at = clock(repo)
            execute(job, identity_engine, jobs_control)
            assert len(writes) == 1
            assert (
                drain(client, pid, job, identity_engine, jobs_control)["status"]
                == "partial"
            )
            assert len(writes) == len(set(writes))
        finally:
            cleanup(identity_engine, actor, pid)


def test_unknown_enrichment_put_explicit_retry_only_reads(
    identity_engine: Engine, jobs_control: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    with client_for(identity_engine) as client:
        _, pid, actor = job_project(client)
        try:
            crawl = source(client, pid, identity_engine, jobs_control)
            writes: list[UUID] = []

            def unknown(storage: ScopedStorage, ref: ObjectRef, body: bytes) -> None:
                writes.append(ref.object_id)
                raise StorageError("STORAGE_OUTCOME_UNKNOWN")

            monkeypatch.setattr(ScopedStorage, "put", unknown)
            job = enrich(client, pid, crawl, limits={"max_js_pages": 0})
            assert (
                drain(client, pid, job, identity_engine, jobs_control)["status"]
                == "partial"
            )
            count = len(writes)
            retried = client.post(
                f"/api/v1/projects/{pid}/jobs/{job}/retry",
                headers={**auth("owner"), "Idempotency-Key": str(uuid4())},
            )
            assert retried.status_code == 202, retried.text
            assert (
                drain(
                    client,
                    pid,
                    UUID(retried.json()["id"]),
                    identity_engine,
                    jobs_control,
                )["status"]
                == "partial"
            )
            assert len(writes) == count
        finally:
            cleanup(identity_engine, actor, pid)


def test_real_renderer_blocks_subresources_ws_navigation_and_infinite_script() -> None:
    attack = b"""<html><body><h1>Synthetic hostile fixture</h1><script>
    for (const url of ['http://127.0.0.1/','http://169.254.169.254/latest',
      'http://[::1]/','https://outside.example.org/',
      'https://example.com/private','file:///etc/passwd']) {
      fetch(url).catch(()=>{}); const i=new Image(); i.src=url;
    }
    new WebSocket('ws://127.0.0.1/');
    const f=document.createElement('iframe');f.src='http://127.0.0.1/';document.body.append(f);
    window.open('http://169.254.169.254/');
    </script></body></html>"""
    result = render("https://example.com/a", attack, [], Limits())
    assert result.blocked >= 10 and result.error_code == "JS_RESOURCE_BLOCKED"
    started = monotonic()
    with pytest.raises(EnrichError) as error:
        render(
            "https://example.com/a",
            b"<script>while(true){}</script>",
            [],
            Limits(page_timeout_ms=500, settle_ms=0),
        )
    assert error.value.code == "JS_TIMEOUT" and monotonic() - started < 20


def test_enrichment_viewer_revocation_idempotency_and_composite_fk(
    identity_engine: Engine, jobs_control: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    with client_for(identity_engine) as client:
        wid, pid, actor = job_project(client)
        try:
            crawl = source(client, pid, identity_engine, jobs_control)
            path = f"/api/v1/projects/{pid}/enrichments"
            headers = {**auth("owner"), "Idempotency-Key": str(uuid4())}
            data = {"crawl_run_id": str(crawl)}
            created = client.post(path, headers=headers, json=data)
            assert created.status_code == 202, created.text
            job = UUID(created.json()["id"])
            assert client.post(path, headers=headers, json=data).json()["id"] == str(
                job
            )
            assert (
                client.post(
                    path, headers=headers, json={**data, "strategy": "desktop"}
                ).status_code
                == 409
            )
            rows = client.get(path + f"/{job}/items", headers=auth("owner")).json()[
                "items"
            ]
            foreign = client.post(
                f"/api/v1/workspaces/{wid}/projects",
                headers=auth("owner"),
                json=PROJECT,
            ).json()["id"]
            foreign_crawl, _ = enqueue(client, foreign)
            client.post(
                f"/api/v1/projects/{foreign}/jobs/{foreign_crawl}/cancel",
                headers=auth("owner"),
            )
            foreign_enrichment = enrich(client, foreign, foreign_crawl)
            with worker_repository(
                identity_engine,
                actor_id=actor,
                project_id=UUID(foreign),
                permission=Permission.EDIT,
                request_id=foreign_enrichment,
            ) as repo:
                with pytest.raises(DBAPIError), repo.session.begin_nested():
                    repo.session.add(
                        Item(
                            workspace_id=UUID(wid),
                            project_id=UUID(foreign),
                            enrichment_id=foreign_enrichment,
                            source_snapshot_id=UUID(rows[0]["source_snapshot_id"]),
                            method="js",
                            state="queued",
                            url="https://example.com/a",
                            template="synthetic",
                            reason="synthetic",
                        )
                    )
                    repo.session.flush()
            colleague = client.get("/api/v1/me", headers=auth("colleague")).json()["id"]
            members = f"/api/v1/workspaces/{wid}/members"
            assert (
                client.put(
                    members,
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
            assert (
                client.get(path + f"/{job}", headers=auth("colleague")).status_code
                == 200
            )
            assert (
                client.post(
                    path,
                    headers={**auth("colleague"), "Idempotency-Key": str(uuid4())},
                    json=data,
                ).status_code
                == 403
            )
            client.put(
                members,
                headers=auth("owner"),
                json={"user_id": colleague, "role": "editor"},
            )
            queued = client.post(
                path,
                headers={**auth("colleague"), "Idempotency-Key": str(uuid4())},
                json=data,
            )
            assert queued.status_code == 202, queued.text
            revoked = UUID(queued.json()["id"])
            client.delete(
                f"/api/v1/projects/{pid}/members/{colleague}", headers=auth("owner")
            )
            monkeypatch.setattr(
                renderer_module,
                "render",
                lambda *_: pytest.fail("Revoked worker must not render"),
            )
            execute(revoked, identity_engine, jobs_control)
            denied = client.get(
                f"/api/v1/projects/{pid}/jobs/{revoked}", headers=auth("owner")
            ).json()
            assert (
                denied["status"] == "failed"
                and denied["error_code"] == "JOB_PERMISSION_REVOKED"
            )
        finally:
            cleanup(identity_engine, actor, pid)
