"""Durable provider intent, fenced execution and read-only receipt recovery."""

import asyncio
import random
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy import Engine, func, select

from seo_optimus_backend.identity.repository import (
    AccessError,
    Repository,
    worker_repository,
)
from seo_optimus_backend.identity.schemas import Permission
from seo_optimus_backend.jobs.models import Job
from seo_optimus_backend.jobs.schemas import (
    TERMINAL,
    EventType,
    JobStatus,
    ProviderJobInput,
)
from seo_optimus_backend.jobs.service import (
    LEASE_SECONDS,
    clock,
    event,
    finish,
    get_job,
    step,
)
from seo_optimus_backend.usage.contracts import (
    CallState,
    RateCard,
    Receipt,
    ReceiptState,
    ReservationState,
)
from seo_optimus_backend.usage.gateway import CallContext, Registry
from seo_optimus_backend.usage.models import ProviderCall, Quote
from seo_optimus_backend.usage.service import call, gates, ledger, month, reservation


@dataclass(frozen=True)
class Lease:
    token: UUID
    submit: bool


def before_submit(repo: Repository, job: Job, registry: Registry) -> RateCard:
    data = ProviderJobInput.model_validate(job.payload)
    project = repo.project(job.project_id, Permission.EDIT)
    rate, _ = registry.quote(data.request)
    row = reservation(repo, job)
    quote = repo.session.get(Quote, row.quote_id)
    if quote is None or quote.rate_card != rate.model_dump(mode="json"):
        raise AccessError("QUOTE_MISMATCH", 409)
    if quote.expires_at <= clock(repo):
        raise AccessError("QUOTE_EXPIRED", 409)
    if row.month_utc != month(repo):
        raise AccessError("BUDGET_PERIOD_CHANGED", 409)
    gates(repo, project)
    return rate


def prepare(
    repo: Repository, job: Job, registry: Registry, *, manual: bool = False
) -> Lease | None:
    current, now = step(repo, job), clock(repo)
    existing = call(repo, job)
    uncertain = existing is not None and existing.status in {
        CallState.PREPARED,
        CallState.UNKNOWN,
    }
    if manual and not uncertain:
        return None
    if (
        job.status == JobStatus.RUNNING
        and current.lease_until
        and current.lease_until > now
    ):
        return None
    if not manual and (job.status in TERMINAL or job.available_at > now):
        return None
    if not uncertain:
        if job.cancel_requested:
            finish(repo, job, JobStatus.CANCELED)
            return None
        if job.deadline_at and job.deadline_at <= now:
            finish(repo, job, JobStatus.PARTIAL, "JOB_DEADLINE")
            return None
        try:
            rate = before_submit(repo, job, registry)
        except AccessError as error:
            finish(repo, job, JobStatus.FAILED, error.code)
            return None
        active = (
            repo.session.scalar(
                select(func.count())
                .select_from(ProviderCall)
                .where(
                    ProviderCall.project_id == job.project_id,
                    ProviderCall.status.in_([CallState.PREPARED, CallState.UNKNOWN]),
                )
            )
            or 0
        )
        latest = repo.session.scalar(
            select(func.max(ProviderCall.sent_at)).where(
                ProviderCall.project_id == job.project_id
            )
        )
        if active >= rate.max_in_flight or (
            latest and latest + timedelta(seconds=rate.min_interval_seconds) > now
        ):
            job.available_at = now + timedelta(
                seconds=max(1, rate.min_interval_seconds)
            )
            job.status = current.status = JobStatus.RETRY_WAIT
            event(repo, job, EventType.RETRY_WAIT)
            return None
        if existing is None:
            existing = ProviderCall(
                workspace_id=job.workspace_id,
                project_id=job.project_id,
                job_id=job.id,
                status=CallState.PREPARED,
                attempts=1,
                sent_at=now,
            )
            repo.session.add(existing)
        else:
            existing.status, existing.sent_at = CallState.PREPARED, now
            existing.attempts += 1
        # A committed intent is treated as unknown even if the process dies before
        # submit. Recovery only reconciles its stable client reference.
        job.provider_outcome_unknown = True
    current.lease_token = uuid4()
    current.lease_until = now + timedelta(seconds=LEASE_SECONDS)
    current.status = job.status = JobStatus.RUNNING
    job.started_at = job.started_at or now
    job.finished_at = None
    job.heartbeat_at = now
    event(repo, job, EventType.STARTED)
    repo.session.flush()
    return Lease(current.lease_token, submit=not uncertain)


def wait(repo: Repository, job: Job, code: str, delay: float) -> None:
    current = step(repo, job)
    current.lease_token = current.lease_until = None
    job.status = current.status = JobStatus.RETRY_WAIT
    job.error_code = code
    job.available_at = clock(repo) + timedelta(seconds=delay)
    event(repo, job, EventType.RETRY_WAIT)


def unknown(repo: Repository, job: Job, rate: RateCard) -> None:
    current = call(repo, job)
    assert current is not None
    current.status = CallState.UNKNOWN
    reservation(repo, job).status = ReservationState.UNKNOWN
    ledger(repo, job).state = ReservationState.UNKNOWN
    job.provider_outcome_unknown = True
    if current.reconcile_attempts >= rate.max_reconcile_attempts:
        finish(repo, job, JobStatus.FAILED, "PROVIDER_OUTCOME_UNKNOWN")
    else:
        wait(repo, job, "PROVIDER_OUTCOME_UNKNOWN", 2**current.reconcile_attempts)


def observe(
    repo: Repository,
    job: Job,
    receipt: Receipt,
    rate: RateCard,
    *,
    submitted: bool,
    refreshed: bool = False,
) -> None:
    current = call(repo, job)
    assert current is not None
    data = ProviderJobInput.model_validate(job.payload)
    if receipt.processed > data.units or (
        receipt.state == ReceiptState.SUCCESS and receipt.processed != data.units
    ):
        unknown(repo, job, rate)
        return
    if receipt.state == ReceiptState.REJECTED:
        current.status = CallState.REJECTED
        job.provider_outcome_unknown = False
        retry = receipt.error_code in {"PROVIDER_RATE_LIMIT", "PROVIDER_UNAVAILABLE"}
        if receipt.error_code == "CREDENTIAL_EXPIRED":
            retry = refreshed
        # Only a confirmed non-acceptance can authorize another submit. Polling an
        # unknown intent never silently becomes an automatic submission.
        if (
            submitted
            and retry
            and current.attempts < rate.max_attempts
            and not job.cancel_requested
        ):
            delay = max(
                receipt.retry_after_seconds, 2**current.attempts
            ) + random.SystemRandom().uniform(0, 1)
            wait(repo, job, receipt.error_code or "PROVIDER_REJECTED", delay)
        else:
            finish(
                repo,
                job,
                JobStatus.CANCELED if job.cancel_requested else JobStatus.FAILED,
                receipt.error_code or "PROVIDER_REJECTED",
            )
        return
    if receipt.state == ReceiptState.PENDING or receipt.actual_usd is None:
        unknown(repo, job, rate)
        return
    row, record = reservation(repo, job), ledger(repo, job)
    row.status, row.actual_usd = ReservationState.SETTLED, receipt.actual_usd
    record.state, record.actual_usd, record.receipt_key, record.units = (
        row.status,
        row.actual_usd,
        receipt.receipt_key,
        receipt.processed,
    )
    current.status, current.receipt_key = CallState.SETTLED, receipt.receipt_key
    job.provider_outcome_unknown = False
    job.processed = receipt.processed
    job.result_ref = {
        "type": "synthetic_provider_receipt",
        "processed": receipt.processed,
    }
    code = "PROVIDER_COST_EXCEEDED" if receipt.actual_usd > row.reserved_usd else None
    state = (
        JobStatus.FAILED
        if code
        else JobStatus.CANCELED
        if job.cancel_requested
        else JobStatus.PARTIAL
        if receipt.state == ReceiptState.PARTIAL
        else JobStatus.SUCCEEDED
    )
    finish(repo, job, state, code)


async def perform(
    repo: Repository, job: Job, lease: Lease, registry: Registry, engine: Engine
) -> None:
    current, now = step(repo, job), clock(repo)
    if (
        current.lease_token != lease.token
        or current.lease_until is None
        or current.lease_until <= now
        or job.status != JobStatus.RUNNING
    ):
        return
    intent = call(repo, job)
    assert intent is not None
    # Registry/rate snapshot has been server validated at reservation time.
    quote = repo.session.get(Quote, reservation(repo, job).quote_id)
    assert quote is not None
    rate = RateCard.model_validate(quote.rate_card)
    context = CallContext(engine, repo.actor, job.project_id, job.id)
    if lease.submit:
        try:
            rate = before_submit(repo, job, registry)
            if job.cancel_requested or (job.deadline_at and job.deadline_at <= now):
                raise AccessError("JOB_CANCELED_BEFORE_SUBMIT", 409)
        except AccessError as error:
            intent.status = CallState.REJECTED  # This owner still has the unsent lease.
            finish(
                repo,
                job,
                JobStatus.CANCELED if job.cancel_requested else JobStatus.FAILED,
                error.code,
            )
            return
    else:
        intent.reconcile_attempts += 1
    try:
        async with asyncio.timeout(rate.timeout_seconds):
            observation = (
                await registry.adapter.submit(
                    context, ProviderJobInput.model_validate(job.payload).request, rate
                )
                if lease.submit
                else await registry.adapter.reconcile(context)
            )
        receipt = Receipt.model_validate(observation)
    except Exception:
        # Do not log exception messages: provider errors can include credentials.
        unknown(repo, job, rate)
        return
    refreshed = False
    if (
        lease.submit
        and receipt.error_code == "CREDENTIAL_EXPIRED"
        and not intent.refreshed
    ):
        intent.refreshed = True
        try:
            async with asyncio.timeout(rate.timeout_seconds):
                refreshed = await registry.adapter.refresh_credentials(context)
        except Exception:
            refreshed = False
    observe(repo, job, receipt, rate, submitted=lease.submit, refreshed=refreshed)


def run(
    engine: Engine,
    actor: UUID,
    project: UUID,
    job_id: UUID,
    lease: Lease,
    registry: Registry,
) -> None:
    with worker_repository(
        engine,
        actor_id=actor,
        project_id=project,
        permission=Permission.EDIT,
        request_id=job_id,
    ) as repo:
        job = get_job(repo, project, job_id, edit=True)
        # Workspace lock stays held during this bounded adapter action so a kill
        # switch linearizes before or after a submit, never in its middle.
        asyncio.run(perform(repo, job, lease, registry, engine))
