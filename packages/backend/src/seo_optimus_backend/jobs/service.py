"""All lifecycle mutations serialize on the job row; checkpoints fence stale work."""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import func, select, text

from seo_optimus_backend.audit.flow_schemas import FlowInput
from seo_optimus_backend.audit.schemas import AuditInput
from seo_optimus_backend.crawl.schemas import CrawlInput
from seo_optimus_backend.enrichment.schemas import EnrichInput
from seo_optimus_backend.gsc.importer import GrantSyncInput, SyncInput
from seo_optimus_backend.gsc.inspection_schemas import InspectInput
from seo_optimus_backend.identity.repository import AccessError, Repository
from seo_optimus_backend.identity.schemas import Permission
from seo_optimus_backend.jobs.models import Job, JobEvent, JobStep, Outbox, Schedule
from seo_optimus_backend.jobs.schemas import (
    TERMINAL,
    CheckpointInput,
    EventType,
    JobInput,
    JobOut,
    JobStatus,
    JobType,
    Progress,
    ProviderJobInput,
    job_input,
)

if TYPE_CHECKING:
    from seo_optimus_backend.usage.gateway import Registry

LEASE_SECONDS = 30
MAX_RECOVERIES = 3
MAX_PENDING = 20


def bounded(repo: Repository) -> None:
    # Per-statement/lock bounds, never a total job/audit deadline.
    repo.session.execute(
        text(
            "SELECT set_config('statement_timeout','5000',true), "
            "set_config('lock_timeout','2000',true)"
        )
    )


def clock(repo: Repository) -> datetime:
    value = repo.session.scalar(select(func.clock_timestamp()))
    if not isinstance(value, datetime):
        raise RuntimeError("DATABASE_CLOCK_INVALID")
    return value


def event(repo: Repository, job: Job, kind: EventType) -> None:
    job.event_seq += 1
    job.updated_at = clock(repo)
    repo.session.add(
        JobEvent(
            workspace_id=job.workspace_id,
            project_id=job.project_id,
            job_id=job.id,
            seq=job.event_seq,
            event_type=kind,
            payload={
                "job_id": str(job.id),
                "status": job.status,
                "processed": job.processed,
                "cancel_requested": job.cancel_requested,
                "error_code": job.error_code or "",
            },
        )
    )


def wake(repo: Repository, job: Job) -> None:
    repo.session.add(
        Outbox(workspace_id=job.workspace_id, project_id=job.project_id, job_id=job.id)
    )


def get_job(
    repo: Repository, project_id: UUID, job_id: UUID, *, edit: bool = False
) -> Job:
    bounded(repo)
    project = repo.project(project_id, Permission.EDIT if edit else Permission.READ)
    if edit:
        from seo_optimus_backend.usage.service import budget_lock

        budget_lock(repo, project.workspace_id)
    query = select(Job).where(
        Job.workspace_id == project.workspace_id,
        Job.project_id == project_id,
        Job.id == job_id,
    )
    if edit:
        query = query.with_for_update()
    job = repo.session.scalar(query)
    if job is None:
        raise AccessError()
    return job


def submit(
    repo: Repository,
    project_id: UUID,
    data: JobInput,
    key: UUID,
    *,
    retry_of: UUID | None = None,
    registry: "Registry | None" = None,
) -> Job:
    bounded(repo)
    project = repo.project(project_id, Permission.EDIT)
    from seo_optimus_backend.usage.service import budget_lock, reserve

    budget_lock(repo, project.workspace_id)
    # Serialize quota/idempotency without granting editors project UPDATE.
    repo.session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:id,0))"),
        {"id": str(project_id)},
    )
    payload = data.model_dump(mode="json")
    digest = hashlib.sha256(
        json.dumps(
            {"job": payload, "retry_of": str(retry_of) if retry_of else None},
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    prior = repo.session.scalar(
        select(Job).where(Job.project_id == project_id, Job.idempotency_key == key)
    )
    if prior:
        if prior.request_hash != digest:
            raise AccessError("IDEMPOTENCY_CONFLICT", 409)
        return prior
    if retry_of:
        original = get_job(repo, project_id, retry_of, edit=True)
        if original.provider_outcome_unknown:
            raise AccessError("PROVIDER_OUTCOME_UNKNOWN", 409)
        if original.status not in {JobStatus.FAILED, JobStatus.PARTIAL}:
            raise AccessError("JOB_NOT_RETRYABLE", 409)
    pending = repo.session.scalar(
        select(func.count())
        .select_from(Job)
        .where(Job.project_id == project_id, Job.status.not_in(TERMINAL))
    )
    if pending is not None and pending >= MAX_PENDING:
        raise AccessError("JOB_QUOTA_EXCEEDED", 429)
    job = Job(
        id=uuid4(),
        workspace_id=project.workspace_id,
        project_id=project_id,
        type=JobType(data.type),
        status=JobStatus.QUEUED,
        payload=payload,
        requested_by=repo.actor,
        request_id=repo.request_id,
        idempotency_key=key,
        request_hash=digest,
        retry_of=retry_of,
        available_at=clock(repo),
        deadline_at=data.deadline_at,
    )
    repo.session.add(job)
    repo.session.flush()
    if isinstance(data, ProviderJobInput):
        if registry is None:
            raise AccessError("PROVIDER_DISABLED", 409)
        reserve(repo, job, data.quote_id, data.request, registry)
    if isinstance(data, CrawlInput):
        from seo_optimus_backend.crawl.service import initialize

        initialize(repo, job, data)
    if isinstance(data, EnrichInput):
        from seo_optimus_backend.enrichment.service import (
            initialize as initialize_enrichment,
        )

        initialize_enrichment(repo, job, data)
    if isinstance(data, AuditInput):
        from seo_optimus_backend.audit.service import initialize as initialize_audit

        initialize_audit(repo, job, data)
    if isinstance(data, InspectInput):
        from seo_optimus_backend.gsc.inspect_worker import validate_pages

        validate_pages(repo, project_id, data.integration_id, data.page_ids)
    if isinstance(data, GrantSyncInput):
        from seo_optimus_backend.gsc.analytics import selected

        selected(repo, project_id, data.integration_id)
    if isinstance(data, SyncInput):
        from seo_optimus_backend.gsc.sync import connected

        if not connected(repo, project_id, data.integration_id):
            raise AccessError()
    if isinstance(data, FlowInput):
        from seo_optimus_backend.audit.flow import initialize as initialize_flow

        initialize_flow(repo, job, data)
    repo.session.add(
        JobStep(
            workspace_id=project.workspace_id,
            project_id=project_id,
            job_id=job.id,
            step_key="gsc"
            if isinstance(data, (SyncInput, GrantSyncInput, InspectInput))
            else "provider"
            if isinstance(data, ProviderJobInput)
            else "crawl"
            if isinstance(data, CrawlInput)
            else "enrichment"
            if isinstance(data, EnrichInput)
            else "rules"
            if isinstance(data, AuditInput)
            else "flow"
            if isinstance(data, FlowInput)
            else "checkpoint",
            status=JobStatus.QUEUED,
            input_hash=digest,
        )
    )
    event(repo, job, EventType.QUEUED)
    wake(repo, job)
    repo.session.flush()
    return job


def snapshot(job: Job, repo: Repository | None = None) -> JobOut:
    data = job_input.validate_python(job.payload)
    from seo_optimus_backend.usage.service import cost

    end = job.finished_at or datetime.now(UTC)
    elapsed = max(0.0, (end - (job.started_at or job.created_at)).total_seconds())
    return JobOut(
        synthetic=data.synthetic,
        cost=cost(repo, job) if repo and isinstance(data, ProviderJobInput) else None,
        id=job.id,
        project_id=job.project_id,
        type=JobType(data.type),
        status=JobStatus(job.status),
        progress=Progress(
            stage="gsc"
            if isinstance(data, (SyncInput, GrantSyncInput, InspectInput))
            else "provider"
            if isinstance(data, ProviderJobInput)
            else "crawl"
            if isinstance(data, CrawlInput)
            else "enrichment"
            if isinstance(data, EnrichInput)
            else "rules"
            if isinstance(data, AuditInput)
            else "enrichment"
            if isinstance(data, FlowInput)
            and (job.result_ref or {}).get("stage") == "enrichment"
            else "rules"
            if isinstance(data, FlowInput)
            and (job.result_ref or {}).get("stage") == "rules"
            else "crawl"
            if isinstance(data, FlowInput)
            else "checkpoint",
            processed=job.processed,
            discovered=int((job.result_ref or {}).get("discovered", 0))
            if isinstance(data, (CrawlInput, EnrichInput, AuditInput, FlowInput))
            else data.units,
            elapsed_seconds=elapsed,
        ),
        cancel_requested=job.cancel_requested,
        error_code=job.error_code,
        retry_of=job.retry_of,
        result_ref=job.result_ref,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        heartbeat_at=job.heartbeat_at,
        deadline_at=job.deadline_at,
    )


def step(repo: Repository, job: Job) -> JobStep:
    return repo.session.scalars(select(JobStep).where(JobStep.job_id == job.id)).one()


def finish(
    repo: Repository, job: Job, state: JobStatus, code: str | None = None
) -> None:
    if job.type == JobType.PROVIDER:
        from seo_optimus_backend.usage.service import finalize

        finalize(repo, job)
    job.status, job.error_code, job.finished_at = state, code, clock(repo)
    current = step(repo, job)
    current.status, current.error_code = state, code
    current.lease_until, current.lease_token = None, None
    current.updated_at = clock(repo)
    event(repo, job, EventType.FINISHED)


def cancel(repo: Repository, job: Job) -> None:
    if job.status in TERMINAL or job.cancel_requested:
        return
    if job.type == JobType.FLOW:
        from seo_optimus_backend.audit.flow import cancel_child

        cancel_child(repo, job)
    job.cancel_requested = True
    event(repo, job, EventType.CANCEL_REQUESTED)
    if job.status != JobStatus.RUNNING and not job.provider_outcome_unknown:
        finish(repo, job, JobStatus.CANCELED)


def claim(repo: Repository, job: Job) -> UUID | None:
    now = clock(repo)
    if (
        job.status in TERMINAL
        or job.status == JobStatus.RUNNING
        or job.available_at > now
    ):
        return None
    if job.provider_outcome_unknown:
        finish(repo, job, JobStatus.FAILED, "PROVIDER_OUTCOME_UNKNOWN")
        return None
    if job.cancel_requested:
        finish(repo, job, JobStatus.CANCELED)
        return None
    if job.deadline_at is not None and job.deadline_at <= now:
        if job.type == JobType.FLOW:
            from seo_optimus_backend.audit.flow import cancel_child

            cancel_child(repo, job)
        finish(
            repo,
            job,
            JobStatus.PARTIAL,
            "CRAWL_DEADLINE"
            if job.type == JobType.CRAWL
            else "ENRICH_DEADLINE"
            if job.type == JobType.ENRICH
            else "AUDIT_DEADLINE"
            if job.type == JobType.AUDIT
            else "JOB_DEADLINE",
        )
        return None
    data = job_input.validate_python(job.payload)
    if str(data.type) != job.type:
        finish(repo, job, JobStatus.FAILED, "JOB_PAYLOAD_INVALID")
        return None
    token = uuid4()
    current = step(repo, job)
    current.status, current.lease_token, current.lease_until = (
        JobStatus.RUNNING,
        token,
        now + timedelta(seconds=LEASE_SECONDS),
    )
    current.updated_at = now
    job.status, job.heartbeat_at = JobStatus.RUNNING, now
    job.started_at = job.started_at or now
    event(repo, job, EventType.STARTED)
    return token


def checkpoint(repo: Repository, job: Job, token: UUID, processed: int) -> bool:
    current, now = step(repo, job), clock(repo)
    if (
        job.status != JobStatus.RUNNING
        or current.lease_token != token
        or current.lease_until is None
        or current.lease_until <= now
    ):
        return False
    data = CheckpointInput.model_validate(job.payload)
    if processed != min(job.processed + data.batch_size, data.units):
        raise ValueError("CHECKPOINT_INVALID")
    job.processed, job.heartbeat_at = processed, now
    current.updated_at = now
    event(repo, job, EventType.PROGRESS)
    if job.cancel_requested:
        finish(repo, job, JobStatus.CANCELED)
    elif job.deadline_at is not None and job.deadline_at <= now:
        finish(repo, job, JobStatus.PARTIAL, "JOB_DEADLINE")
    elif processed == data.units:
        job.result_ref = {"type": "synthetic_checkpoint", "processed": processed}
        finish(repo, job, JobStatus.SUCCEEDED)
    else:
        job.status, job.available_at = JobStatus.QUEUED, now
        current.status, current.lease_token, current.lease_until = (
            JobStatus.QUEUED,
            None,
            None,
        )
        wake(repo, job)
    return True


def recover(repo: Repository, job: Job) -> None:
    now, current = clock(repo), step(repo, job)
    current.updated_at = now
    if (
        job.status == JobStatus.RUNNING
        and current.lease_until
        and current.lease_until <= now
    ):
        if job.type == JobType.PROVIDER and job.provider_outcome_unknown:
            job.status = current.status = JobStatus.RETRY_WAIT
            current.lease_token, current.lease_until = None, None
            job.available_at = now
            event(repo, job, EventType.RETRY_WAIT)
            return
        if job.provider_outcome_unknown:
            finish(repo, job, JobStatus.FAILED, "PROVIDER_OUTCOME_UNKNOWN")
        elif job.cancel_requested:
            finish(repo, job, JobStatus.CANCELED)
        elif job.recoveries >= MAX_RECOVERIES:
            if job.type == JobType.FLOW:
                from seo_optimus_backend.audit.flow import cancel_child

                cancel_child(repo, job)
            finish(repo, job, JobStatus.FAILED, "JOB_RECOVERY_EXHAUSTED")
        else:
            job.recoveries += 1
            current.attempts += 1
            job.status = current.status = JobStatus.RETRY_WAIT
            current.lease_token, current.lease_until = None, None
            job.available_at = now + timedelta(seconds=2**job.recoveries)
            event(repo, job, EventType.RETRY_WAIT)
    elif job.status == JobStatus.RETRY_WAIT and job.available_at <= now:
        job.status = current.status = JobStatus.QUEUED
        event(repo, job, EventType.QUEUED)
        wake(repo, job)
    elif job.status == JobStatus.QUEUED:
        # Recover a lost/acknowledged broker message from durable SQL truth.
        latest = repo.session.scalar(
            select(func.max(Outbox.created_at)).where(Outbox.job_id == job.id)
        )
        if latest is None or latest < now - timedelta(seconds=LEASE_SECONDS):
            wake(repo, job)


def run_schedule(repo: Repository, schedule: Schedule) -> None:
    now = clock(repo)
    if not schedule.enabled or schedule.next_run_at > now:
        return
    window = schedule.next_run_at
    from uuid import NAMESPACE_URL, uuid5

    key = uuid5(
        NAMESPACE_URL,
        f"schedule:{schedule.id}:{schedule.version}:{window.isoformat()}",
    )
    submit(repo, schedule.project_id, CheckpointInput.model_validate(schedule.job), key)
    # Coalesce missed windows; preserve cadence in UTC rather than unbounded catch-up.
    missed = int((now - window).total_seconds()) // schedule.interval_seconds + 1
    schedule.next_run_at = window + timedelta(
        seconds=missed * schedule.interval_seconds
    )
    schedule.updated_at = now
    schedule.version += 1
