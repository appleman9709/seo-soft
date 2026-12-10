import asyncio
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import Engine, select

from seo_optimus_backend.crawl import robots
from seo_optimus_backend.crawl.models import Artifact, Run, Snapshot
from seo_optimus_backend.crawl.service import valid_lease
from seo_optimus_backend.crawl.urls import origin
from seo_optimus_backend.enrichment import renderer
from seo_optimus_backend.enrichment.models import Enrichment, Item
from seo_optimus_backend.enrichment.psi import (
    EnrichError,
    PSIAdapter,
    SyntheticPSI,
    parse,
)
from seo_optimus_backend.enrichment.schemas import EnrichInput, Limits, Method, State
from seo_optimus_backend.enrichment.selection import difference
from seo_optimus_backend.enrichment.service import checkpoint
from seo_optimus_backend.identity.repository import Repository, worker_repository
from seo_optimus_backend.identity.schemas import Permission
from seo_optimus_backend.jobs.service import clock, get_job
from seo_optimus_backend.storage import (
    Kind,
    ObjectRef,
    ScopedStorage,
    StorageError,
    local_s3,
)

Render = Callable[[str, bytes, list[dict[str, str]], Limits], renderer.Rendered]


async def measure(adapter: PSIAdapter, url: str, strategy: str) -> bytes:
    try:
        return await asyncio.wait_for(adapter.measure(url, strategy), timeout=5)
    except TimeoutError:
        raise EnrichError("PSI_TIMEOUT") from None


def execute(
    runtime: Engine,
    actor: UUID,
    project: UUID,
    job_id: UUID,
    token: UUID,
    render: Render | None = None,
    psi: PSIAdapter | None = None,
) -> None:
    def repository() -> AbstractContextManager[Repository]:
        return worker_repository(
            runtime,
            actor_id=actor,
            project_id=project,
            permission=Permission.EDIT,
            request_id=job_id,
        )

    with repository() as repo:
        job = get_job(repo, project, job_id, edit=True)
        if not valid_lease(repo, job, token):
            return
        run = repo.session.get(Enrichment, job.id)
        assert run is not None
        if job.cancel_requested:
            checkpoint(repo, job, run)
            return
        item = repo.session.scalar(
            select(Item)
            .where(
                Item.enrichment_id == run.id,
                Item.state.in_([State.QUEUED, State.PREPARED, State.SENDING]),
            )
            .order_by(Item.id)
            .limit(1)
        )
        if item is None:
            checkpoint(repo, job, run)
            return
        data = EnrichInput.model_validate(job.payload)
        item_id, target, method, state = item.id, item.url, item.method, item.state
        snapshot = repo.session.get(Snapshot, item.source_snapshot_id)
        parent = repo.session.get(Run, run.crawl_run_id)
        assert snapshot is not None and parent is not None
        raw = repo.session.get(Artifact, snapshot.artifact_id)
        assert raw is not None
        original = snapshot.observations
        cached = parent.robots.get(origin(target))
        if state == State.QUEUED and (
            not isinstance(cached, dict)
            or cached.get("failed")
            or clock(repo) - datetime.fromisoformat(str(cached["at"]))
            > timedelta(hours=24)
            or not robots.parse(str(cached["text"])).allowed(target)
        ):
            item.state, item.error_code = State.FAILED, "ENRICH_ROBOTS_UNAVAILABLE"
            checkpoint(repo, job, run)
            return
        robot_text = str(cached["text"]) if isinstance(cached, dict) else ""
        try:
            body = (
                ScopedStorage(repo, project, local_s3()).readback(
                    ObjectRef.model_validate(raw.ref)
                )
                if state == State.QUEUED and method == Method.JS
                else b""
            )
        except StorageError:
            item.state, item.error_code = State.FAILED, "ENRICH_RAW_UNAVAILABLE"
            checkpoint(repo, job, run)
            return
    if state == State.QUEUED:
        error = None
        result: dict[str, object] | None = None
        content: bytes | None = None
        try:
            if method == Method.JS:
                rendered = (render or renderer.render)(
                    target,
                    body,
                    renderer.fixture_assets(target, robot_text),
                    data.limits,
                )
                observed, content = renderer.observations(rendered)
                error = rendered.error_code
                if observed.get("extraction_limited"):
                    error = "JS_EXTRACTION_LIMIT"
                result = {
                    "render_mode": "rendered",
                    "observations": observed,
                    "diff": difference(original, observed),
                    "error_code": error,
                }
            else:
                content = asyncio.run(
                    measure(psi or SyntheticPSI(), target, data.strategy)
                )
                observed, error = parse(content, target, data.strategy)
                result = {"observations": observed, "error_code": error}
        except EnrichError as failure:
            error = failure.code
        with repository() as repo:
            job = get_job(repo, project, job_id, edit=True)
            if not valid_lease(repo, job, token):
                return
            item, run = (
                repo.session.get(Item, item_id),
                repo.session.get(Enrichment, job.id),
            )
            assert item is not None and run is not None
            item.error_code, item.result, item.observed_at = error, result, clock(repo)
            if content is None or result is None:
                item.state = State.FAILED
                checkpoint(repo, job, run)
                return
            ref = ScopedStorage(repo, project, local_s3()).prepare(
                uuid4(), Kind.RAW, content
            )
            item.ref, item.body = ref.model_dump(mode="json"), content
            item.state, item.outcome = (
                State.PREPARED,
                State.PARTIAL if error else State.SUCCEEDED,
            )
    # Commit the exact raw identity BEFORE the one permitted external write.
    with repository() as repo:
        job = get_job(repo, project, job_id, edit=True)
        if not valid_lease(repo, job, token):
            return
        item = repo.session.get(Item, item_id)
        assert item is not None
        will_put = item.state == State.PREPARED
        item.state = State.SENDING
    with repository() as repo:
        job = get_job(repo, project, job_id, edit=True)
        if not valid_lease(repo, job, token):
            return
        item, run = (
            repo.session.get(Item, item_id),
            repo.session.get(Enrichment, job.id),
        )
        assert item is not None and run is not None
        storage, ref = (
            ScopedStorage(repo, project, local_s3()),
            ObjectRef.model_validate(item.ref),
        )
        try:
            if will_put:
                assert item.body is not None
                storage.put(ref, item.body)
            storage.readback(ref)
        except StorageError:
            item.state, item.error_code = (
                State.PARTIAL,
                "ENRICH_STORAGE_OUTCOME_UNKNOWN",
            )
            checkpoint(repo, job, run)
            return
        if not valid_lease(repo, job, token):
            return  # Saved SENDING intent remains available for readback only.
        item.state, item.body = item.outcome or State.PARTIAL, None
        saved_error = (item.result or {}).get("error_code")
        item.error_code = saved_error if isinstance(saved_error, str) else None
        checkpoint(repo, job, run)
