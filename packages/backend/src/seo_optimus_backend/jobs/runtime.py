"""Control discovers opaque pointers; each action reauthorizes stored job scope."""

import logging
from collections.abc import Callable
from functools import lru_cache
from threading import Event
from uuid import UUID

import psycopg
from sqlalchemy import Engine, create_engine, select, text

from seo_optimus_backend.gsc.oauth import GoogleOAuth
from seo_optimus_backend.identity.repository import (
    AccessError,
    Repository,
    local_engine,
    worker_repository,
)
from seo_optimus_backend.identity.schemas import Permission
from seo_optimus_backend.jobs.models import Outbox, Schedule
from seo_optimus_backend.jobs.schemas import TERMINAL, CheckpointInput, JobType
from seo_optimus_backend.jobs.service import (
    bounded,
    checkpoint,
    claim,
    clock,
    get_job,
    recover,
    run_schedule,
)
from seo_optimus_backend.local import CONTROL_ROLE, LocalServices
from seo_optimus_backend.safe_fetch import Fetched
from seo_optimus_backend.usage.gateway import Registry, local_registry
from seo_optimus_backend.usage.runtime import prepare, run

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def control_engine() -> Engine:
    settings = LocalServices()

    def connect() -> psycopg.Connection[tuple[object, ...]]:
        return psycopg.connect(
            host="127.0.0.1",
            port=settings.config.postgres_port,
            dbname="seo_optimus",
            user=CONTROL_ROLE,
            password=settings.control_password(),
            connect_timeout=2,
            options="-c statement_timeout=5000 -c lock_timeout=2000 -c timezone=UTC",
        )

    return create_engine(
        "postgresql+psycopg://",
        creator=connect,
        pool_size=2,
        max_overflow=0,
        pool_pre_ping=True,
        hide_parameters=True,
    )


def execute(
    job_id: UUID,
    runtime: Engine,
    control: Engine,
    registry: Registry | None = None,
    *,
    google_oauth: GoogleOAuth | None = None,
    crawl_transport: Callable[[str, int], Fetched] | None = None,
) -> None:
    # The queue supplies only the job ID. Actor/project are loaded from SQL,
    # never from a Celery argument, tool payload or user-provided scope.
    with control.connect() as connection:
        pointer = connection.execute(
            text("SELECT * FROM public.job_pointer(:id)"), {"id": job_id}
        ).first()
    if pointer is None:
        return
    actor, project = pointer
    registry = registry or local_registry()
    try:
        with worker_repository(
            runtime,
            actor_id=actor,
            project_id=project,
            permission=Permission.EDIT,
            request_id=job_id,
        ) as repo:
            job = get_job(repo, project, job_id, edit=True)
            provider = job.type == JobType.PROVIDER
            crawler = job.type == JobType.CRAWL
            enrichment = job.type == JobType.ENRICH
            audit = job.type == JobType.AUDIT
            flow = job.type == JobType.FLOW
            lease = prepare(repo, job, registry) if provider else None
            token = None if provider else claim(repo, job)
            if not provider:
                if token is None:
                    return
                if job.type == JobType.GSC_INSPECT:
                    from seo_optimus_backend.gsc.inspect_worker import (
                        batch as inspect_batch,
                    )

                    inspect_batch(repo, job, token, google_oauth)
                    return
                if job.type in {JobType.GSC, JobType.GSC_GRANT}:
                    from seo_optimus_backend.gsc.sync import batch as sync_batch

                    sync_batch(repo, job, token, google_oauth)
                    return
                if not crawler and not enrichment and not audit and not flow:
                    data = CheckpointInput.model_validate(job.payload)
                    processed = min(job.processed + data.batch_size, data.units)
        if provider:
            if lease is not None:
                run(runtime, actor, project, job_id, lease, registry)
            return
        if crawler:
            from seo_optimus_backend.crawl.runtime import run as crawl_run

            assert token is not None
            crawl_run(runtime, actor, project, job_id, token, crawl_transport)
            return
        if enrichment:
            from seo_optimus_backend.enrichment.runtime import execute as enrich_run

            assert token is not None
            enrich_run(runtime, actor, project, job_id, token)
            return
        if audit:
            from seo_optimus_backend.audit.service import batch as audit_batch

            with worker_repository(
                runtime,
                actor_id=actor,
                project_id=project,
                permission=Permission.EDIT,
                request_id=job_id,
            ) as repo:
                job = get_job(repo, project, job_id, edit=True)
                assert token is not None
                audit_batch(repo, job, token)
            return
        if flow:
            from seo_optimus_backend.audit.flow import batch as flow_batch

            with worker_repository(
                runtime,
                actor_id=actor,
                project_id=project,
                permission=Permission.EDIT,
                request_id=job_id,
            ) as repo:
                job = get_job(repo, project, job_id, edit=True)
                assert token is not None
                flow_batch(repo, job, token)
            return
        # Only deterministic synthetic counting is registered. No external side
        # effects or user content; future handlers must define safe checkpoints.
        with worker_repository(
            runtime,
            actor_id=actor,
            project_id=project,
            permission=Permission.EDIT,
            request_id=job_id,
        ) as repo:
            job = get_job(repo, project, job_id, edit=True)
            assert token is not None
            checkpoint(repo, job, token, processed)
    except AccessError:
        deny(control, "job", job_id)


def deny(control: Engine, kind: str, resource: UUID) -> None:
    with control.begin() as connection:
        connection.execute(
            text("SELECT public.job_deny(:kind,:id)"), {"kind": kind, "id": resource}
        )


def dispatch(repo: Repository, resource: UUID, publish: Callable[[UUID], None]) -> None:
    bounded(repo)
    pointer = repo.session.get(Outbox, resource)
    if pointer is None:
        return
    # Same lock order as revocation/cancel/reconciliation: workspace, job, outbox.
    job = get_job(repo, pointer.project_id, pointer.job_id, edit=True)
    row = repo.session.scalar(
        select(Outbox).where(Outbox.id == resource).with_for_update(skip_locked=True)
    )
    if row is None or row.published_at is not None:
        return
    row.attempts += 1
    if job.status not in TERMINAL:
        publish(job.id)
    # Publish -> commit gap intentionally allows duplicates, never lost intent.
    row.published_at = clock(repo)
    row.updated_at = row.published_at


def tick(runtime: Engine, control: Engine, publish: Callable[[UUID], None]) -> None:
    with control.connect() as connection:
        pointers = connection.execute(text("SELECT * FROM public.job_pointers()")).all()
    for kind, resource, actor, project in pointers:
        try:
            with worker_repository(
                runtime,
                actor_id=actor,
                project_id=project,
                permission=Permission.EDIT,
                request_id=resource,
            ) as repo:
                bounded(repo)
                if kind == "outbox":
                    dispatch(repo, resource, publish)
                elif kind == "job":
                    job = get_job(repo, project, resource, edit=True)
                    recover(repo, job)
                    job.updated_at = clock(repo)
                elif kind == "schedule":
                    row = repo.session.scalar(
                        select(Schedule)
                        .where(Schedule.id == resource)
                        .with_for_update(skip_locked=True)
                    )
                    if row:
                        run_schedule(repo, row)
        except AccessError as error:
            if error.status in {403, 404}:
                deny(control, kind, resource)
            # Quota pressure leaves a due schedule intact until a slot opens.
        except Exception:
            # Never log SQL/Redis exception text, DSNs, payloads or credentials.
            logger.warning("JOB_CONTROL_ACTION_FAILED")


def control_loop(stop: Event, publish: Callable[[UUID], None]) -> None:
    while not stop.is_set():
        try:
            tick(local_engine(), control_engine(), publish)
        except Exception:
            logger.warning("JOB_CONTROL_UNAVAILABLE")
        stop.wait(1)
