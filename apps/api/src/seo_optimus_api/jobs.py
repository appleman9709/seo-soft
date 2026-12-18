"""Bounded durable job API. Job UI shell is T04."""

import json
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request, Response
from sqlalchemy import select

from seo_optimus_api.identity import Cursor, Limit, Match, Repo
from seo_optimus_backend.audit.schemas import AuditInput
from seo_optimus_backend.enrichment.schemas import EnrichInput
from seo_optimus_backend.gsc.importer import GrantSyncInput, SyncInput
from seo_optimus_backend.gsc.inspection_schemas import InspectInput
from seo_optimus_backend.identity.repository import AccessError
from seo_optimus_backend.identity.schemas import Page, Permission, Problem
from seo_optimus_backend.jobs.models import Job, JobEvent, Schedule
from seo_optimus_backend.jobs.schemas import (
    CheckpointInput,
    EventOut,
    EventPage,
    JobInput,
    JobOut,
    JobStatus,
    JobType,
    ProviderJobInput,
    ScheduleInput,
    ScheduleOut,
)
from seo_optimus_backend.jobs.service import (
    bounded,
    cancel,
    clock,
    get_job,
    snapshot,
    submit,
)

router = APIRouter(
    prefix="/api/v1/projects/{project_id}",
    responses={
        code: {"model": Problem} for code in (401, 403, 404, 409, 422, 428, 429, 503)
    },
)
Key = Annotated[UUID, Header(alias="Idempotency-Key")]


def accepted(response: Response, job: Job, repo: Repo) -> JobOut:
    response.headers["Location"] = f"/api/v1/projects/{job.project_id}/jobs/{job.id}"
    return snapshot(job, repo)


@router.post("/jobs", response_model=JobOut, status_code=202, operation_id="createJob")
def create_job(
    project_id: UUID,
    data: JobInput,
    repo: Repo,
    response: Response,
    idempotency_key: Key,
    request: Request,
) -> JobOut:
    if isinstance(data, (GrantSyncInput, InspectInput)):
        raise AccessError("GSC_ROUTE_REQUIRED", 409)
    if isinstance(data, SyncInput):
        raise AccessError("GSC_FIXTURE_ROUTE_REQUIRED", 409)
    return accepted(
        response,
        submit(
            repo,
            project_id,
            data,
            idempotency_key,
            registry=request.app.state.provider_registry,
        ),
        repo,
    )


@router.get("/jobs", response_model=Page[JobOut], operation_id="listJobs")
def jobs(
    project_id: UUID,
    repo: Repo,
    limit: Limit = 50,
    cursor: Cursor = None,
    status: JobStatus | None = None,
) -> Page[JobOut]:
    project = repo.project(project_id)
    query = select(Job).where(
        Job.workspace_id == project.workspace_id, Job.project_id == project_id
    )
    if cursor:
        query = query.where(Job.id > cursor)
    if status:
        query = query.where(Job.status == status)
    rows = list(repo.session.scalars(query.order_by(Job.id).limit(limit + 1)))
    return Page(
        items=[snapshot(row, repo) for row in rows[:limit]],
        next_cursor=rows[limit - 1].id if len(rows) > limit else None,
    )


@router.get("/jobs/{job_id}", response_model=JobOut, operation_id="getJob")
def job(project_id: UUID, job_id: UUID, repo: Repo) -> JobOut:
    return snapshot(get_job(repo, project_id, job_id), repo)


@router.post("/jobs/{job_id}/cancel", response_model=JobOut, operation_id="cancelJob")
def cancel_job(project_id: UUID, job_id: UUID, repo: Repo) -> JobOut:
    row = get_job(repo, project_id, job_id, edit=True)
    cancel(repo, row)
    repo.session.flush()
    return snapshot(row, repo)


@router.post(
    "/jobs/{job_id}/retry",
    response_model=JobOut,
    status_code=202,
    operation_id="retryJob",
)
def retry_job(
    project_id: UUID,
    job_id: UUID,
    repo: Repo,
    response: Response,
    idempotency_key: Key,
    request: Request,
    data: ProviderJobInput | None = None,
) -> JobOut:
    original = get_job(repo, project_id, job_id)
    if original.type == JobType.CRAWL:
        raise AccessError("CRAWL_RESUME_REQUIRED", 409)
    if original.type in {JobType.GSC_GRANT, JobType.GSC_INSPECT}:
        raise AccessError("GSC_ROUTE_REQUIRED", 409)
    if original.type == JobType.GSC:
        raise AccessError("GSC_FIXTURE_ROUTE_REQUIRED", 409)
    if original.type == JobType.FLOW:
        raise AccessError("FLOW_RESUME_REQUIRED", 409)
    payload: JobInput = (
        CheckpointInput.model_validate(original.payload)
        if original.type == JobType.CHECKPOINT
        else EnrichInput.model_validate(original.payload)
        if original.type == JobType.ENRICH
        else AuditInput.model_validate(original.payload)
        if original.type == JobType.AUDIT
        else ProviderJobInput.model_validate(original.payload)
    )
    if isinstance(payload, ProviderJobInput):
        if data is None:
            raise AccessError("NEW_QUOTE_REQUIRED", 409)
        if payload.request != data.request:
            raise AccessError("RETRY_PAYLOAD_MISMATCH", 409)
        payload = data
    elif data is not None:
        raise AccessError("RETRY_PAYLOAD_MISMATCH", 409)
    return accepted(
        response,
        submit(
            repo,
            project_id,
            payload,
            idempotency_key,
            retry_of=job_id,
            registry=request.app.state.provider_registry,
        ),
        repo,
    )


@router.get(
    "/jobs/{job_id}/events",
    response_class=Response,
    responses={200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}},
    operation_id="jobEvents",
)
def events(
    project_id: UUID,
    job_id: UUID,
    repo: Repo,
    last_event_id: Annotated[int, Header(alias="Last-Event-ID", ge=0)] = 0,
    limit: Limit = 50,
) -> Response:
    page = event_page(repo, project_id, job_id, last_event_id, limit)
    # A finite SSE replay releases DB connection promptly. EventSource reconnects;
    # every reconnect reauthorizes. Poll endpoint shares the same sequence cursor.
    body = "retry: 1000\n\n" + "".join(
        f"id: {row.seq}\nevent: {row.event_type}\n"
        f"data: {json.dumps(row.payload, separators=(',', ':'))}\n\n"
        for row in page.items
    )
    if not page.items:
        body += ": keep-alive\n\n"
    return Response(
        body, media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
    )


def event_page(
    repo: Repo, project_id: UUID, job_id: UUID, after: int, limit: int
) -> EventPage:
    job = get_job(repo, project_id, job_id)
    rows = list(
        repo.session.scalars(
            select(JobEvent)
            .where(
                JobEvent.workspace_id == job.workspace_id,
                JobEvent.project_id == project_id,
                JobEvent.job_id == job_id,
                JobEvent.seq > after,
            )
            .order_by(JobEvent.seq)
            .limit(limit + 1)
        )
    )
    return EventPage(
        items=[
            EventOut.model_validate(row, from_attributes=True) for row in rows[:limit]
        ],
        next_cursor=rows[limit - 1].seq if len(rows) > limit else None,
    )


@router.get(
    "/jobs/{job_id}/events/poll", response_model=EventPage, operation_id="pollJobEvents"
)
def poll_events(
    project_id: UUID,
    job_id: UUID,
    repo: Repo,
    after: Annotated[int, Query(ge=0)] = 0,
    limit: Limit = 50,
) -> EventPage:
    return event_page(repo, project_id, job_id, after, limit)


@router.get(
    "/schedules", response_model=Page[ScheduleOut], operation_id="listSchedules"
)
def schedules(
    project_id: UUID, repo: Repo, limit: Limit = 50, cursor: Cursor = None
) -> Page[ScheduleOut]:
    repo.project(project_id)
    query = select(Schedule).where(Schedule.project_id == project_id)
    if cursor:
        query = query.where(Schedule.id > cursor)
    rows = list(repo.session.scalars(query.order_by(Schedule.id).limit(limit + 1)))
    return Page(
        items=[
            ScheduleOut.model_validate(row, from_attributes=True)
            for row in rows[:limit]
        ],
        next_cursor=rows[limit - 1].id if len(rows) > limit else None,
    )


@router.post(
    "/schedules",
    response_model=ScheduleOut,
    status_code=201,
    operation_id="createSchedule",
)
def create_schedule(
    project_id: UUID, data: ScheduleInput, repo: Repo, response: Response
) -> ScheduleOut:
    project = repo.project(project_id, Permission.ADMIN)
    row = Schedule(
        workspace_id=project.workspace_id,
        project_id=project_id,
        requested_by=repo.actor,
        **data.model_dump(mode="json", exclude={"next_run_at"}),
        next_run_at=data.next_run_at,
    )
    repo.session.add(row)
    repo.session.flush()
    repo.audit("schedule.created", row.id)
    response.headers["ETag"] = f'"{row.version}"'
    return ScheduleOut.model_validate(row, from_attributes=True)


@router.patch(
    "/schedules/{schedule_id}",
    response_model=ScheduleOut,
    operation_id="updateSchedule",
)
def update_schedule(
    project_id: UUID,
    schedule_id: UUID,
    data: ScheduleInput,
    repo: Repo,
    response: Response,
    if_match: Match = None,
) -> ScheduleOut:
    repo.project(project_id, Permission.ADMIN)
    bounded(repo)
    row = repo.session.scalar(
        select(Schedule)
        .where(Schedule.project_id == project_id, Schedule.id == schedule_id)
        .with_for_update()
    )
    if row is None:
        raise AccessError()
    if if_match is None:
        raise AccessError("PRECONDITION_REQUIRED", 428)
    if if_match != f'"{row.version}"':
        raise AccessError("STALE_VERSION", 409)
    for key, value in data.model_dump(mode="json", exclude={"next_run_at"}).items():
        setattr(row, key, value)
    row.next_run_at = data.next_run_at
    row.requested_by = repo.actor
    row.version += 1
    row.updated_at = clock(repo)
    repo.audit("schedule.updated", row.id)
    repo.session.flush()
    response.headers["ETag"] = f'"{row.version}"'
    return ScheduleOut.model_validate(row, from_attributes=True)
