"""Durable, local-only coordinator over existing fenced child jobs.

Each child and its reference commit in the same SQL transaction. A redelivery
therefore either finds the exact child or creates it; no in-memory state is used.
"""

from uuid import UUID, uuid4

from sqlalchemy import func, select

from seo_optimus_backend.audit.flow_schemas import FlowInput, FlowQuote
from seo_optimus_backend.audit.models import Audit, Issue
from seo_optimus_backend.audit.schemas import AuditInput
from seo_optimus_backend.crawl.models import Artifact
from seo_optimus_backend.crawl.schemas import CrawlInput, Source
from seo_optimus_backend.crawl.service import valid_lease
from seo_optimus_backend.enrichment.models import Item
from seo_optimus_backend.enrichment.schemas import EnrichInput
from seo_optimus_backend.identity.repository import AccessError, Repository
from seo_optimus_backend.jobs.models import Job
from seo_optimus_backend.jobs.schemas import TERMINAL, EventType, JobType
from seo_optimus_backend.jobs.service import (
    cancel,
    clock,
    event,
    finish,
    get_job,
    step,
    submit,
    wake,
)
from seo_optimus_backend.jobs.states import JobStatus


def quote(data: FlowInput) -> FlowQuote:
    return FlowQuote(
        mode=data.mode,
        max_html_urls=min(data.crawl_limits.max_urls, 500)
        if data.mode == "quick"
        else data.crawl_limits.max_urls,
        max_js_pages=min(data.enrichment_limits.max_js_pages, 20)
        if data.mode == "quick"
        else data.enrichment_limits.max_js_pages,
        max_psi_samples=min(data.enrichment_limits.max_psi_samples, 5)
        if data.mode == "quick"
        else data.enrichment_limits.max_psi_samples,
        deadline_at=data.deadline_at,
    )


def child(repo: Repository, job: Job, name: str) -> Job | None:
    value = (job.result_ref or {}).get(name)
    if value is None:
        return None
    try:
        resource = UUID(str(value))
    except ValueError:
        raise AccessError("FLOW_CHECKPOINT_INVALID", 409) from None
    row = get_job(repo, job.project_id, resource)
    expected = {
        "crawl_id": JobType.CRAWL,
        "enrichment_id": JobType.ENRICH,
        "audit_id": JobType.AUDIT,
    }[name]
    if row.type != expected:
        raise AccessError("FLOW_CHECKPOINT_INVALID", 409)
    return row


def initialize(repo: Repository, job: Job, data: FlowInput) -> None:
    active = (
        repo.session.scalar(
            select(func.count())
            .select_from(Job)
            .where(
                Job.project_id == job.project_id,
                Job.type == JobType.FLOW,
                Job.status.not_in(TERMINAL),
            )
        )
        or 0
    )
    if active > 10:
        raise AccessError("FLOW_QUOTA_EXCEEDED", 429)
    if data.resumed_from_id:
        previous = get_job(repo, job.project_id, data.resumed_from_id)
        if previous.type != JobType.FLOW or previous.status not in {
            JobStatus.PARTIAL,
            JobStatus.FAILED,
            JobStatus.CANCELED,
        }:
            raise AccessError("FLOW_NOT_RESUMABLE", 409)
        prior = FlowInput.model_validate(previous.payload)
        if (
            prior.mode != data.mode
            or prior.strategy != data.strategy
            or prior.retest_issue_id != data.retest_issue_id
        ):
            raise AccessError("FLOW_RESUME_MISMATCH", 409)
        for model, old, new in (
            (type(data.crawl_limits), prior.crawl_limits, data.crawl_limits),
            (
                type(data.enrichment_limits),
                prior.enrichment_limits,
                data.enrichment_limits,
            ),
        ):
            for key in model.model_fields:
                if getattr(new, key) < getattr(old, key):
                    raise AccessError("FLOW_LIMITS_MUST_NOT_SHRINK", 409)
        for name in ("crawl_id", "enrichment_id", "audit_id"):
            old_child = child(repo, previous, name)
            if old_child and old_child.status not in TERMINAL:
                raise AccessError("FLOW_CHILD_STILL_RUNNING", 409)
        # Unknown S3 outcomes from any stage must reconcile, not be resubmitted
        # through a new crawl/enrichment identity on continuation.
        old_crawl = child(repo, previous, "crawl_id")
        old_enrich = child(repo, previous, "enrichment_id")
        if old_crawl:
            from seo_optimus_backend.crawl.models import Frontier

            uncertain = repo.session.scalar(
                select(Artifact.id)
                .join(Frontier, Frontier.id == Artifact.frontier_id)
                .where(Frontier.run_id == old_crawl.id, Artifact.state != "ready")
                .limit(1)
            )
            if uncertain:
                # T06 continuation reconciles exactly this persisted identity.
                # Reuse is safe only when the old crawl itself is continued.
                if old_crawl.status == JobStatus.SUCCEEDED:
                    raise AccessError("FLOW_RECONCILE_REQUIRED", 409)
        if old_enrich and repo.session.scalar(
            select(Item.id)
            .where(
                Item.enrichment_id == old_enrich.id,
                Item.ref.is_not(None),
                Item.body.is_not(None),
            )
            .limit(1)
        ):
            raise AccessError("FLOW_RECONCILE_REQUIRED", 409)
    baseline = retest_baseline(repo, job.project_id, data)
    job.result_ref = {
        "type": "audit_flow",
        "stage": "crawl",
        "discovered": 3,
        "mode": data.mode,
        "strategy": data.strategy,
        "max_urls": data.crawl_limits.max_urls,
        "max_depth": data.crawl_limits.max_depth,
        "max_bytes": data.crawl_limits.max_bytes,
        "max_documents": data.crawl_limits.max_documents,
        "max_js_pages": data.enrichment_limits.max_js_pages,
        "max_psi_samples": data.enrichment_limits.max_psi_samples,
        "page_timeout_ms": data.enrichment_limits.page_timeout_ms,
        "settle_ms": data.enrichment_limits.settle_ms,
    }
    if baseline:
        job.result_ref = {
            **job.result_ref,
            "baseline_audit_id": str(baseline),
            "retest_issue_id": str(data.retest_issue_id),
        }


def retest_baseline(repo: Repository, project: UUID, data: FlowInput) -> UUID | None:
    if data.retest_issue_id is None:
        return None
    issue = repo.session.scalar(
        select(Issue).where(
            Issue.project_id == project, Issue.id == data.retest_issue_id
        )
    )
    if issue is None:
        raise AccessError()
    run = repo.session.scalar(
        select(Audit).where(Audit.project_id == project, Audit.id == issue.audit_id)
    )
    if run is None:
        raise AccessError()
    source_job = get_job(repo, project, run.job_id)
    if source_job.status not in TERMINAL:
        raise AccessError("FLOW_RETEST_NOT_TERMINAL", 409)
    if run.mode != data.mode:
        raise AccessError("FLOW_RETEST_MODE_MISMATCH", 409)
    return run.id


def cancel_child(repo: Repository, job: Job) -> None:
    for name in ("crawl_id", "enrichment_id", "audit_id"):
        existing = child(repo, job, name)
        if existing and existing.status not in TERMINAL:
            cancel(repo, get_job(repo, job.project_id, existing.id, edit=True))


def _submit(
    repo: Repository,
    job: Job,
    data: CrawlInput | EnrichInput | AuditInput,
    *,
    retry_of: UUID | None = None,
) -> Job:
    return submit(repo, job.project_id, data, uuid4(), retry_of=retry_of)


def _advance(repo: Repository, job: Job, data: FlowInput) -> bool:
    """Return true only after an audit report has reached a terminal state."""
    ref = dict(job.result_ref or {})
    previous = (
        get_job(repo, job.project_id, data.resumed_from_id)
        if data.resumed_from_id
        else None
    )
    old_crawl = child(repo, previous, "crawl_id") if previous else None
    crawl = child(repo, job, "crawl_id")
    if crawl is None:
        if old_crawl and old_crawl.status == JobStatus.SUCCEEDED:
            crawl = old_crawl
        else:
            crawl = _submit(
                repo,
                job,
                CrawlInput(
                    source=Source.SYNTHETIC,
                    mode=data.mode,
                    limits=data.crawl_limits,
                    deadline_at=data.deadline_at,
                    resumed_from_id=old_crawl.id if old_crawl else None,
                ),
            )
        ref["crawl_id"] = str(crawl.id)
        job.result_ref = dict(ref)
    if crawl.status not in TERMINAL:
        return False
    ref["stage"], job.processed = "enrichment", 1
    job.result_ref = dict(ref)
    enrichment = child(repo, job, "enrichment_id")
    old_enrichment = child(repo, previous, "enrichment_id") if previous else None
    if enrichment is None:
        if (
            old_crawl
            and crawl.id == old_crawl.id
            and old_enrichment
            and old_enrichment.status == JobStatus.SUCCEEDED
        ):
            enrichment = old_enrichment
        else:
            retry = (
                old_enrichment.id
                if old_crawl
                and crawl.id == old_crawl.id
                and old_enrichment
                and old_enrichment.status in {JobStatus.PARTIAL, JobStatus.FAILED}
                else None
            )
            enrichment = _submit(
                repo,
                job,
                EnrichInput(
                    crawl_run_id=crawl.id,
                    limits=data.enrichment_limits,
                    strategy=data.strategy,
                    deadline_at=data.deadline_at,
                ),
                retry_of=retry,
            )
        ref["enrichment_id"] = str(enrichment.id)
        job.result_ref = dict(ref)
    if enrichment.status not in TERMINAL:
        return False
    ref["stage"], job.processed = "rules", 2
    job.result_ref = dict(ref)
    audit = child(repo, job, "audit_id")
    if audit is None:
        audit = _submit(
            repo,
            job,
            AuditInput(
                crawl_run_id=crawl.id,
                enrichment_id=enrichment.id,
                deadline_at=data.deadline_at,
            ),
        )
        ref["audit_id"] = str(audit.id)
        job.result_ref = dict(ref)
    if audit.status not in TERMINAL:
        return False
    job.processed = 3
    incomplete = any(
        x.status != JobStatus.SUCCEEDED for x in (crawl, enrichment, audit)
    )
    finish(
        repo,
        job,
        JobStatus.PARTIAL if incomplete else JobStatus.SUCCEEDED,
        "FLOW_INCOMPLETE" if incomplete else None,
    )
    return True


def batch(repo: Repository, job: Job, token: UUID) -> None:
    if not valid_lease(repo, job, token):
        return
    if job.cancel_requested:
        cancel_child(repo, job)
        finish(repo, job, JobStatus.CANCELED)
        return
    data = FlowInput.model_validate(job.payload)
    try:
        # A rejected child submission must roll back the child and all of its
        # side effects, not leave an orphan without its step/outbox.
        with repo.session.begin_nested():
            done = _advance(repo, job, data)
    except AccessError as exc:
        if exc.code != "JOB_QUOTA_EXCEEDED":
            finish(repo, job, JobStatus.PARTIAL, exc.code)
            return
        done = False
    if done:
        return
    if not valid_lease(repo, job, token):
        raise RuntimeError("FLOW_LEASE_EXPIRED")
    job.heartbeat_at = clock(repo)
    event(repo, job, EventType.PROGRESS)
    job.status, job.available_at = JobStatus.QUEUED, clock(repo)
    current = step(repo, job)
    current.status, current.lease_token, current.lease_until = (
        JobStatus.QUEUED,
        None,
        None,
    )
    wake(repo, job)
