"""Real scoped SQL/worker lifecycle, synthetic closed crawler and no paid calls."""

import os
from datetime import timedelta
from time import monotonic, sleep
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select
from test_crawl_runtime import cleanup_artifacts
from test_tenant_isolation import PROJECT, auth, client_for, job_project
from test_tenant_isolation import identity_engine as identity_engine
from test_tenant_isolation import jobs_control as jobs_control

from seo_optimus_backend.audit import flow as flow_module
from seo_optimus_backend.enrichment.models import Item
from seo_optimus_backend.identity.repository import worker_repository
from seo_optimus_backend.identity.schemas import Permission
from seo_optimus_backend.jobs.models import Job, JobStep
from seo_optimus_backend.jobs.runtime import execute
from seo_optimus_backend.jobs.service import clock, get_job, recover
from seo_optimus_backend.storage import BUCKET, Kind, ObjectRef, ScopedStorage, local_s3

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LOCAL_MIGRATION_TESTS") != "1",
    reason="Disposable local stack required",
)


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


def drain(
    client: TestClient, project: str, flow: UUID, engine: Engine, control: Engine
) -> dict[str, object]:
    started = monotonic()
    while monotonic() - started < 100:
        execute(flow, engine, control)
        result = client.get(
            f"/api/v1/projects/{project}/jobs/{flow}", headers=auth("owner")
        ).json()
        if result["status"] in {"succeeded", "partial", "failed", "canceled"}:
            return dict(result)
        ref = result["result_ref"] or {}
        for key in ("crawl_id", "enrichment_id", "audit_id"):
            if key in ref:
                execute(UUID(ref[key]), engine, control)
        sleep(0.04)
    ref = result["result_ref"] or {}
    states = {
        key: client.get(
            f"/api/v1/projects/{project}/jobs/{ref[key]}", headers=auth("owner")
        ).json()
        for key in ("crawl_id", "enrichment_id", "audit_id")
        if key in ref
    }
    raise AssertionError(f"Synthetic flow watchdog: {result}, children={states}")


def test_quote_idempotency_partial_resume_and_scope(
    identity_engine: Engine, jobs_control: Engine
) -> None:
    with client_for(identity_engine) as client:
        wid, pid, actor = job_project(client)
        try:
            base = f"/api/v1/projects/{pid}/audit-flows"
            payload = {
                "mode": "quick",
                "crawl_limits": {"max_urls": 1},
                "enrichment_limits": {"max_js_pages": 0, "max_psi_samples": 0},
            }
            estimate = client.post(base + "/quote", headers=auth("owner"), json=payload)
            assert (
                estimate.status_code == 200
                and estimate.json()["estimated_cost"] is None
            )
            assert (
                estimate.json()["max_html_urls"] == 1 and estimate.json()["synthetic"]
            )
            headers = {**auth("owner"), "Idempotency-Key": str(uuid4())}
            response = client.post(base, headers=headers, json=payload)
            assert response.status_code == 202, response.text
            flow = UUID(response.json()["id"])
            assert response.json()["progress"]["stage"] == "crawl"
            assert client.post(base, headers=headers, json=payload).json()["id"] == str(
                flow
            )
            assert (
                client.post(
                    base, headers=headers, json={**payload, "mode": "full"}
                ).status_code
                == 409
            )
            result = drain(client, pid, flow, identity_engine, jobs_control)
            progress = result["progress"]
            assert isinstance(progress, dict)
            assert result["status"] == "partial" and progress["processed"] == 3
            ref = result["result_ref"]
            assert isinstance(ref, dict) and set(ref) >= {
                "crawl_id",
                "enrichment_id",
                "audit_id",
            }
            with worker_repository(
                identity_engine,
                actor_id=actor,
                project_id=UUID(pid),
                permission=Permission.READ,
                request_id=uuid4(),
            ) as repo:
                counts = dict(
                    repo.session.execute(
                        select(Job.type, func.count())
                        .where(Job.project_id == UUID(pid))
                        .group_by(Job.type)
                    ).all()
                )
                assert counts.get("crawl.html") == 1
                assert counts.get("crawl.enrich") == 1
                assert counts.get("audit.rules") == 1
            old = client.get(
                f"/api/v1/projects/{pid}/audits/{ref['audit_id']}",
                headers=auth("owner"),
            ).json()
            assert not old["coverage"]["complete"]
            previous = client.get(
                f"/api/v1/projects/{pid}/jobs/{flow}", headers=auth("owner")
            ).json()
            resumed_payload = {
                **payload,
                "crawl_limits": {"max_urls": 50},
                "resumed_from_id": str(flow),
            }
            resumed = client.post(
                base,
                headers={**auth("owner"), "Idempotency-Key": str(uuid4())},
                json=resumed_payload,
            )
            assert resumed.status_code == 202, resumed.text
            resumed_result = drain(
                client, pid, UUID(resumed.json()["id"]), identity_engine, jobs_control
            )
            assert (
                resumed_result["status"] == "partial"
            )  # JS/PSI sampling deliberately disabled
            new_ref = resumed_result["result_ref"]
            assert isinstance(new_ref, dict) and new_ref["crawl_id"] != ref["crawl_id"]
            new_crawl = client.get(
                f"/api/v1/projects/{pid}/crawls/{new_ref['crawl_id']}",
                headers=auth("owner"),
            ).json()
            assert new_crawl["resumed_from_id"] == ref["crawl_id"]
            assert (
                client.get(
                    f"/api/v1/projects/{pid}/audits/{ref['audit_id']}",
                    headers=auth("owner"),
                ).json()
                == old
            )
            assert (
                client.get(
                    f"/api/v1/projects/{pid}/jobs/{flow}", headers=auth("owner")
                ).json()
                == previous
            )
            issues = client.get(
                f"/api/v1/projects/{pid}/audits/{new_ref['audit_id']}/issues",
                headers=auth("owner"),
            ).json()["items"]
            assert issues
            issue_id = issues[0]["id"]
            retest_payload = {
                **payload,
                "crawl_limits": {"max_urls": 50},
                "retest_issue_id": issue_id,
            }
            assert (
                client.post(
                    base + "/quote",
                    headers=auth("owner"),
                    json={**retest_payload, "mode": "full"},
                ).status_code
                == 409
            )
            retest = client.post(
                base,
                headers={**auth("owner"), "Idempotency-Key": str(uuid4())},
                json=retest_payload,
            )
            assert retest.status_code == 202, retest.text
            retest_ref = retest.json()["result_ref"]
            assert retest_ref["baseline_audit_id"] == new_ref["audit_id"]
            assert retest_ref["retest_issue_id"] == issue_id
            retest_result = drain(
                client, pid, UUID(retest.json()["id"]), identity_engine, jobs_control
            )
            assert retest_result["status"] == "partial"
            final_ref = retest_result["result_ref"]
            assert isinstance(final_ref, dict)
            assert final_ref["baseline_audit_id"] == new_ref["audit_id"]
            comparison = client.get(
                f"/api/v1/projects/{pid}/audits/{final_ref['audit_id']}/compare/{new_ref['audit_id']}",
                headers=auth("owner"),
                params={"limit": 200},
            )
            assert comparison.status_code == 200
            assert any(
                row["rule_id"] == issues[0]["rule_id"]
                for row in comparison.json()["items"]
            )
            other = client.post(
                f"/api/v1/workspaces/{wid}/projects",
                headers=auth("owner"),
                json=PROJECT,
            ).json()["id"]
            assert (
                client.post(
                    f"/api/v1/projects/{other}/audit-flows",
                    headers={**auth("owner"), "Idempotency-Key": str(uuid4())},
                    json=resumed_payload,
                ).status_code
                == 404
            )
            assert (
                client.post(
                    f"/api/v1/projects/{other}/audit-flows/quote",
                    headers=auth("owner"),
                    json=retest_payload,
                ).status_code
                == 404
            )
            assert (
                client.post(
                    base,
                    headers={**auth("owner"), "Idempotency-Key": str(uuid4())},
                    json={**payload, "synthetic": False},
                ).status_code
                == 422
            )
        finally:
            cleanup(identity_engine, actor, pid)


def test_crash_rollback_recovery_and_cancel_child(
    identity_engine: Engine, jobs_control: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    with client_for(identity_engine) as client:
        _, pid, actor = job_project(client)
        try:
            base = f"/api/v1/projects/{pid}/audit-flows"
            response = client.post(
                base,
                headers={**auth("owner"), "Idempotency-Key": str(uuid4())},
                json={},
            )
            assert response.status_code == 202
            flow = UUID(response.json()["id"])
            advance = flow_module._advance

            def crash(*args: object, **kwargs: object) -> bool:
                advance(*args, **kwargs)  # type: ignore[arg-type]
                raise RuntimeError("synthetic rollback")

            monkeypatch.setattr(flow_module, "_advance", crash)
            with pytest.raises(RuntimeError, match="synthetic rollback"):
                execute(flow, identity_engine, jobs_control)
            monkeypatch.setattr(flow_module, "_advance", advance)
            with worker_repository(
                identity_engine,
                actor_id=actor,
                project_id=UUID(pid),
                permission=Permission.EDIT,
                request_id=uuid4(),
            ) as repo:
                job = get_job(repo, UUID(pid), flow, edit=True)
                assert (job.result_ref or {}).get("crawl_id") is None
                assert (
                    repo.session.scalar(
                        select(func.count())
                        .select_from(Job)
                        .where(Job.project_id == UUID(pid))
                    )
                    == 1
                )
                current = repo.session.scalar(
                    select(JobStep).where(JobStep.job_id == flow)
                )
                assert current is not None
                current.lease_until = clock(repo) - timedelta(seconds=1)
                repo.session.flush()
                recover(repo, job)
                job.available_at = clock(repo)
            execute(flow, identity_engine, jobs_control)
            state = client.get(
                f"/api/v1/projects/{pid}/jobs/{flow}", headers=auth("owner")
            ).json()
            crawl_id = state["result_ref"]["crawl_id"]
            execute(flow, identity_engine, jobs_control)
            assert (
                client.get(
                    f"/api/v1/projects/{pid}/jobs/{flow}", headers=auth("owner")
                ).json()["result_ref"]["crawl_id"]
                == crawl_id
            )
            assert (
                client.post(
                    f"/api/v1/projects/{pid}/jobs/{flow}/cancel", headers=auth("owner")
                ).json()["status"]
                == "canceled"
            )
            assert (
                client.get(
                    f"/api/v1/projects/{pid}/jobs/{crawl_id}", headers=auth("owner")
                ).json()["status"]
                == "canceled"
            )
        finally:
            cleanup(identity_engine, actor, pid)


def test_resume_rejects_uncertain_enrichment_write(
    identity_engine: Engine, jobs_control: Engine
) -> None:
    with client_for(identity_engine) as client:
        _, pid, actor = job_project(client)
        try:
            base = f"/api/v1/projects/{pid}/audit-flows"
            payload = {
                "mode": "quick",
                "crawl_limits": {"max_urls": 2},
                "enrichment_limits": {"max_js_pages": 0, "max_psi_samples": 1},
            }
            response = client.post(
                base,
                headers={**auth("owner"), "Idempotency-Key": str(uuid4())},
                json=payload,
            )
            assert response.status_code == 202
            flow = UUID(response.json()["id"])
            enrichment = None
            for _ in range(100):
                execute(flow, identity_engine, jobs_control)
                state = client.get(
                    f"/api/v1/projects/{pid}/jobs/{flow}", headers=auth("owner")
                ).json()
                ref = state["result_ref"]
                if ref.get("enrichment_id"):
                    enrichment = UUID(ref["enrichment_id"])
                    break
                if ref.get("crawl_id"):
                    execute(UUID(ref["crawl_id"]), identity_engine, jobs_control)
                sleep(0.04)
            assert enrichment is not None
            canceled = client.post(
                f"/api/v1/projects/{pid}/jobs/{flow}/cancel", headers=auth("owner")
            )
            assert canceled.status_code == 200
            with worker_repository(
                identity_engine,
                actor_id=actor,
                project_id=UUID(pid),
                permission=Permission.EDIT,
                request_id=uuid4(),
            ) as repo:
                item = repo.session.scalar(
                    select(Item).where(
                        Item.enrichment_id == enrichment, Item.state == "queued"
                    )
                )
                assert item is not None
                body = b"synthetic pending write"
                storage = ScopedStorage(repo, UUID(pid), local_s3())
                ref = storage.prepare(uuid4(), Kind.RAW, body)
                item.ref = ref.model_dump(mode="json")
                item.body = body
                item.state = "sending"
            refused = client.post(
                base,
                headers={**auth("owner"), "Idempotency-Key": str(uuid4())},
                json={**payload, "resumed_from_id": str(flow)},
            )
            assert refused.status_code == 409
            assert refused.json()["code"] == "FLOW_RECONCILE_REQUIRED"
        finally:
            cleanup(identity_engine, actor, pid)


def test_revoked_actor_cannot_advance_parent_or_child(
    identity_engine: Engine,
    jobs_control: Engine,
) -> None:
    with client_for(identity_engine) as client:
        wid, pid, actor = job_project(client)
        try:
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
            base = f"/api/v1/projects/{pid}/audit-flows"
            assert (
                client.post(
                    base + "/quote", headers=auth("colleague"), json={}
                ).status_code
                == 403
            )
            assert (
                client.put(
                    members,
                    headers=auth("owner"),
                    json={"user_id": colleague, "role": "editor"},
                ).status_code
                == 200
            )
            response = client.post(
                base,
                headers={**auth("colleague"), "Idempotency-Key": str(uuid4())},
                json={},
            )
            assert response.status_code == 202
            flow = UUID(response.json()["id"])
            execute(flow, identity_engine, jobs_control)
            saved = client.get(
                f"/api/v1/projects/{pid}/jobs/{flow}", headers=auth("owner")
            ).json()
            crawl = UUID(saved["result_ref"]["crawl_id"])
            client.delete(
                f"/api/v1/projects/{pid}/members/{colleague}", headers=auth("owner")
            )
            execute(flow, identity_engine, jobs_control)
            execute(crawl, identity_engine, jobs_control)
            for resource in (flow, crawl):
                denied = client.get(
                    f"/api/v1/projects/{pid}/jobs/{resource}", headers=auth("owner")
                ).json()
                assert (
                    denied["status"] == "failed"
                    and denied["error_code"] == "JOB_PERMISSION_REVOKED"
                )
        finally:
            cleanup(identity_engine, actor, pid)
