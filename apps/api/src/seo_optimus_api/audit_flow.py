"""Synthetic coordinated audit admission and immutable continuation."""

from uuid import UUID

from fastapi import APIRouter, Response

from seo_optimus_api.identity import Repo
from seo_optimus_api.jobs import Key, accepted
from seo_optimus_backend.audit.flow import quote, retest_baseline
from seo_optimus_backend.audit.flow_schemas import FlowInput, FlowQuote
from seo_optimus_backend.identity.repository import AccessError
from seo_optimus_backend.identity.schemas import Permission, Problem
from seo_optimus_backend.jobs.schemas import JobOut, JobType
from seo_optimus_backend.jobs.service import get_job, submit

router = APIRouter(
    prefix="/api/v1/projects/{project_id}/audit-flows",
    responses={
        code: {"model": Problem} for code in (401, 403, 404, 409, 422, 429, 503)
    },
)


@router.post("/quote", response_model=FlowQuote, operation_id="quoteAuditFlow")
def estimate(project_id: UUID, data: FlowInput, repo: Repo) -> FlowQuote:
    repo.project(project_id, Permission.EDIT)
    retest_baseline(repo, project_id, data)
    if data.resumed_from_id:
        original = get_job(repo, project_id, data.resumed_from_id)
        if original.type != JobType.FLOW:
            raise AccessError()
    return quote(data)


@router.post("", response_model=JobOut, status_code=202, operation_id="createAuditFlow")
def create(
    project_id: UUID,
    data: FlowInput,
    repo: Repo,
    response: Response,
    idempotency_key: Key,
) -> JobOut:
    return accepted(response, submit(repo, project_id, data, idempotency_key), repo)
