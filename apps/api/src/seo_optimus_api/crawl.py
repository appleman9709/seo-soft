"""T06 typed crawl API; read-only observations, no arbitrary fetch endpoint."""

from uuid import UUID

from fastapi import APIRouter, Response
from sqlalchemy import select

from seo_optimus_api.identity import Cursor, Limit, Repo
from seo_optimus_api.jobs import Key, accepted
from seo_optimus_backend.crawl.models import (
    Artifact,
    Frontier,
    Run,
    Snapshot,
)
from seo_optimus_backend.crawl.models import (
    Page as CrawlPage,
)
from seo_optimus_backend.crawl.schemas import (
    CrawlInput,
    CrawlOut,
    FrontierOut,
    RawLink,
    ResumeInput,
    SnapshotOut,
    StorageState,
)
from seo_optimus_backend.crawl.service import get_run, output
from seo_optimus_backend.identity.repository import AccessError
from seo_optimus_backend.identity.schemas import Page, Problem
from seo_optimus_backend.jobs.models import Job
from seo_optimus_backend.jobs.schemas import JobOut
from seo_optimus_backend.jobs.service import submit
from seo_optimus_backend.storage import ObjectRef, ScopedStorage, StorageError, local_s3

router = APIRouter(
    prefix="/api/v1/projects/{project_id}",
    responses={
        code: {"model": Problem} for code in (401, 403, 404, 409, 422, 429, 503)
    },
)


@router.post(
    "/crawls", response_model=JobOut, status_code=202, operation_id="createCrawl"
)
def create(
    project_id: UUID,
    data: CrawlInput,
    repo: Repo,
    response: Response,
    idempotency_key: Key,
) -> JobOut:
    return accepted(response, submit(repo, project_id, data, idempotency_key), repo)


@router.get("/crawls", response_model=Page[CrawlOut], operation_id="listCrawls")
def runs(
    project_id: UUID, repo: Repo, limit: Limit = 50, cursor: Cursor = None
) -> Page[CrawlOut]:
    repo.project(project_id)
    query = select(Run).where(Run.project_id == project_id)
    if cursor:
        query = query.where(Run.id > cursor)
    rows = list(repo.session.scalars(query.order_by(Run.id).limit(limit + 1)))
    return Page(
        items=[output(repo, r) for r in rows[:limit]],
        next_cursor=rows[limit - 1].id if len(rows) > limit else None,
    )


@router.get("/crawls/{run_id}", response_model=CrawlOut, operation_id="getCrawl")
def read(project_id: UUID, run_id: UUID, repo: Repo) -> CrawlOut:
    return output(repo, get_run(repo, project_id, run_id))


@router.post(
    "/crawls/{run_id}/resume",
    response_model=JobOut,
    status_code=202,
    operation_id="resumeCrawl",
)
def resume(
    project_id: UUID,
    run_id: UUID,
    data: ResumeInput,
    repo: Repo,
    response: Response,
    idempotency_key: Key,
) -> JobOut:
    previous = get_run(repo, project_id, run_id)
    job = repo.session.get(Job, previous.job_id)
    assert job is not None
    original = CrawlInput.model_validate(job.payload)
    request = CrawlInput(
        source=original.source,
        mode=original.mode,
        limits=data.limits,
        deadline_at=data.deadline_at,
        resumed_from_id=previous.id,
    )
    return accepted(response, submit(repo, project_id, request, idempotency_key), repo)


@router.get(
    "/crawls/{run_id}/frontier",
    response_model=Page[FrontierOut],
    operation_id="crawlFrontier",
)
def frontier(
    project_id: UUID, run_id: UUID, repo: Repo, limit: Limit = 50, cursor: Cursor = None
) -> Page[FrontierOut]:
    run = get_run(repo, project_id, run_id)
    query = select(Frontier).where(Frontier.run_id == run.id)
    if cursor:
        query = query.where(Frontier.id > cursor)
    rows = list(repo.session.scalars(query.order_by(Frontier.id).limit(limit + 1)))
    return Page(
        items=[
            FrontierOut.model_validate(r, from_attributes=True) for r in rows[:limit]
        ],
        next_cursor=rows[limit - 1].id if len(rows) > limit else None,
    )


@router.get(
    "/crawls/{run_id}/snapshots",
    response_model=Page[SnapshotOut],
    operation_id="crawlSnapshots",
)
def snapshots(
    project_id: UUID, run_id: UUID, repo: Repo, limit: Limit = 50, cursor: Cursor = None
) -> Page[SnapshotOut]:
    run = get_run(repo, project_id, run_id)
    query = (
        select(Snapshot, CrawlPage, Artifact)
        .join(CrawlPage, CrawlPage.id == Snapshot.page_id)
        .join(Artifact, Artifact.id == Snapshot.artifact_id)
        .where(Snapshot.run_id == run.id)
    )
    if cursor:
        query = query.where(Snapshot.id > cursor)
    rows = list(repo.session.execute(query.order_by(Snapshot.id).limit(limit + 1)))
    return Page(
        items=[
            SnapshotOut(
                id=s.id,
                page_id=p.id,
                crawl_run_id=run.id,
                url=p.normalized_url,
                status_code=a.status_code,
                content_type=a.content_type,
                fetched_at=a.fetched_at,
                observations=s.observations,
                raw_artifact_id=a.id,
            )
            for s, p, a in rows[:limit]
        ],
        next_cursor=rows[limit - 1][0].id if len(rows) > limit else None,
    )


@router.post(
    "/crawls/{run_id}/artifacts/{artifact_id}/link",
    response_model=RawLink,
    operation_id="crawlRawLink",
)
def raw(project_id: UUID, run_id: UUID, artifact_id: UUID, repo: Repo) -> RawLink:
    run = get_run(repo, project_id, run_id)
    artifact = repo.session.scalar(
        select(Artifact)
        .join(Frontier, Frontier.id == Artifact.frontier_id)
        .where(Artifact.id == artifact_id, Frontier.run_id == run.id)
    )
    if artifact is None:
        # Explicit continuation may inherit an immutable same-project observation.
        artifact = repo.session.scalar(
            select(Artifact)
            .join(Snapshot, Snapshot.artifact_id == Artifact.id)
            .where(Artifact.id == artifact_id, Snapshot.run_id == run.id)
        )
    if artifact is None or artifact.state != StorageState.READY:
        raise AccessError()
    try:
        return RawLink(
            url=ScopedStorage(repo, project_id, local_s3()).signed_read(
                ObjectRef.model_validate(artifact.ref)
            )
        )
    except StorageError:
        raise AccessError("CRAWL_RAW_UNAVAILABLE", 503) from None
