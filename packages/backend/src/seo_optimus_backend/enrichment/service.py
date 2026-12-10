from datetime import timedelta
from uuid import UUID

from sqlalchemy import func, select

from seo_optimus_backend.crawl.models import Artifact, Page, Snapshot
from seo_optimus_backend.crawl.schemas import Source
from seo_optimus_backend.crawl.service import get_run
from seo_optimus_backend.enrichment.models import Enrichment, Item
from seo_optimus_backend.enrichment.schemas import (
    TERMINAL_ITEMS,
    EnrichInput,
    EnrichOut,
    Method,
    State,
)
from seo_optimus_backend.enrichment.selection import render_reason, template
from seo_optimus_backend.identity.repository import AccessError, Repository
from seo_optimus_backend.identity.schemas import Permission
from seo_optimus_backend.jobs.models import Job
from seo_optimus_backend.jobs.schemas import EventType
from seo_optimus_backend.jobs.service import clock, event, finish, step, wake
from seo_optimus_backend.jobs.states import JobStatus


def get_enrichment(repo: Repository, project: UUID, resource: UUID) -> Enrichment:
    repo.project(project)
    row = repo.session.scalar(
        select(Enrichment).where(
            Enrichment.id == resource, Enrichment.project_id == project
        )
    )
    if row is None:
        raise AccessError()
    return row


def initialize(repo: Repository, job: Job, data: EnrichInput) -> None:
    repo.project(job.project_id, Permission.EDIT)
    parent = get_run(repo, job.project_id, data.crawl_run_id)
    if parent.source != Source.SYNTHETIC:
        raise AccessError("ENRICH_LIVE_DISABLED", 409)
    source_job = repo.session.get(Job, parent.job_id)
    assert source_job is not None
    if source_job.status in {JobStatus.QUEUED, JobStatus.RUNNING, JobStatus.RETRY_WAIT}:
        raise AccessError("ENRICH_SOURCE_NOT_TERMINAL", 409)
    run = Enrichment(
        id=job.id,
        job_id=job.id,
        workspace_id=job.workspace_id,
        project_id=job.project_id,
        crawl_run_id=parent.id,
        source_complete=source_job.status == JobStatus.SUCCEEDED,
        candidates=0,
        selected=0,
    )
    rows = repo.session.execute(
        select(Snapshot, Page)
        .join(Page, Page.id == Snapshot.page_id)
        .join(Artifact, Artifact.id == Snapshot.artifact_id)
        .where(
            Snapshot.run_id == parent.id,
            Artifact.status_code >= 200,
            Artifact.status_code < 300,
        )
        .order_by(Page.normalized_url)
    ).all()
    js_limit = (
        min(data.limits.max_js_pages, 20)
        if parent.mode == "quick"
        else data.limits.max_js_pages
    )
    psi_limit = (
        min(data.limits.max_psi_samples, 5)
        if parent.mode == "quick"
        else data.limits.max_psi_samples
    )
    js_count, psi_count = 0, 0
    seen: set[str] = set()
    previous = {}
    if job.retry_of:
        old = get_enrichment(repo, job.project_id, job.retry_of)
        previous = {
            (i.source_snapshot_id, i.method): i
            for i in repo.session.scalars(
                select(Item).where(Item.enrichment_id == old.id)
            )
        }
    pending: list[Item] = []
    for snapshot, page in rows:
        if snapshot.observations.get("extraction") != "html":
            continue
        group = template(page.normalized_url)
        reason = render_reason(snapshot.observations)
        methods = []
        if reason:
            methods.append((Method.JS, reason, js_count < js_limit))
            js_count += 1
        if group not in seen:
            seen.add(group)
            methods.append(
                (Method.PSI, "template_representative", psi_count < psi_limit)
            )
            psi_count += 1
        for method, selection, selected in methods:
            item = Item(
                workspace_id=job.workspace_id,
                project_id=job.project_id,
                enrichment_id=run.id,
                source_snapshot_id=snapshot.id,
                method=method,
                url=page.normalized_url,
                template=group,
                reason=selection,
                state=State.QUEUED if selected else State.DEFERRED,
                error_code=None if selected else "ENRICH_SELECTION_LIMIT",
            )
            old_item = previous.get((snapshot.id, method))
            if selected and old_item:
                if old_item.state == State.SUCCEEDED or (
                    old_item.ref and old_item.body is not None
                ):
                    item.state = (
                        State.SUCCEEDED
                        if old_item.state == State.SUCCEEDED
                        else State.SENDING
                    )
                    item.ref, item.body, item.result = (
                        old_item.ref,
                        old_item.body,
                        old_item.result,
                    )
                    item.outcome, item.observed_at = (
                        old_item.outcome,
                        old_item.observed_at,
                    )
            pending.append(item)
            run.candidates += 1
            run.selected += int(selected)
    repo.session.add(run)
    repo.session.flush()
    repo.session.add_all(pending)
    repo.session.flush()
    job.processed = sum(
        count for state, count in counts(repo, run).items() if state in TERMINAL_ITEMS
    )
    job.result_ref = {
        "type": "enrichment",
        "id": str(run.id),
        "discovered": run.candidates,
    }


def counts(repo: Repository, run: Enrichment) -> dict[str, int]:
    return dict(
        repo.session.execute(
            select(Item.state, func.count())
            .where(Item.enrichment_id == run.id)
            .group_by(Item.state)
        ).all()
    )


def output(repo: Repository, run: Enrichment) -> EnrichOut:
    job = repo.session.get(Job, run.job_id)
    assert job is not None
    values = counts(repo, run)
    data = EnrichInput.model_validate(job.payload)
    return EnrichOut(
        id=run.id,
        project_id=run.project_id,
        crawl_run_id=run.crawl_run_id,
        status=JobStatus(job.status),
        source_complete=run.source_complete,
        candidates=run.candidates,
        selected=run.selected,
        processed=job.processed,
        succeeded=values.get(State.SUCCEEDED, 0),
        partial=values.get(State.PARTIAL, 0),
        failed=values.get(State.FAILED, 0),
        deferred=values.get(State.DEFERRED, 0),
        limits=data.limits,
        strategy=data.strategy,
        error_code=job.error_code,
    )


def checkpoint(repo: Repository, job: Job, run: Enrichment) -> None:
    repo.session.flush()
    values = counts(repo, run)
    job.processed = sum(n for state, n in values.items() if state in TERMINAL_ITEMS)
    job.heartbeat_at = clock(repo)
    event(repo, job, EventType.PROGRESS)
    if job.cancel_requested:
        finish(repo, job, JobStatus.CANCELED)
    elif job.deadline_at and job.deadline_at <= clock(repo):
        finish(repo, job, JobStatus.PARTIAL, "ENRICH_DEADLINE")
    elif not any(
        values.get(state) for state in (State.QUEUED, State.PREPARED, State.SENDING)
    ):
        incomplete = not run.source_complete or any(
            values.get(state) for state in (State.PARTIAL, State.FAILED, State.DEFERRED)
        )
        finish(
            repo,
            job,
            JobStatus.PARTIAL if incomplete else JobStatus.SUCCEEDED,
            "ENRICH_INCOMPLETE" if incomplete else None,
        )
    else:
        job.status, job.available_at = JobStatus.QUEUED, clock(repo) + timedelta(0)
        current = step(repo, job)
        current.status, current.lease_token, current.lease_until = (
            JobStatus.QUEUED,
            None,
            None,
        )
        wake(repo, job)
