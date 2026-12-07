"""Synthetic quotes/costs, owner budgets and read-only receipt reconciliation."""

import asyncio
from uuid import UUID

from fastapi import APIRouter, Request, Response
from sqlalchemy import Engine, select

from seo_optimus_api.identity import Cursor, Limit, Match, Repo, version_lock
from seo_optimus_backend.identity.schemas import (
    Page,
    Permission,
    Problem,
    ProjectOut,
    WorkspaceOut,
)
from seo_optimus_backend.jobs.schemas import JobOut
from seo_optimus_backend.jobs.service import get_job, snapshot
from seo_optimus_backend.usage.contracts import (
    BudgetInput,
    CapabilityOut,
    LedgerOut,
    NoticeOut,
    ProviderRequest,
    QuoteOut,
    UsageOut,
)
from seo_optimus_backend.usage.models import Ledger, Notice
from seo_optimus_backend.usage.runtime import perform, prepare
from seo_optimus_backend.usage.service import budget_lock, guard_budget, quote, usage

router = APIRouter(
    prefix="/api/v1",
    responses={
        code: {"model": Problem} for code in (401, 403, 404, 409, 422, 428, 429, 503)
    },
)


@router.get(
    "/projects/{project_id}/providers",
    response_model=list[CapabilityOut],
    operation_id="providerCapabilities",
)
def capabilities(project_id: UUID, repo: Repo, request: Request) -> list[CapabilityOut]:
    repo.project(project_id)
    return request.app.state.provider_registry.capabilities()  # type: ignore[no-any-return]


@router.post(
    "/projects/{project_id}/jobs/quote",
    response_model=QuoteOut,
    status_code=201,
    operation_id="quoteProviderJob",
)
def create_quote(
    project_id: UUID, data: ProviderRequest, repo: Repo, request: Request
) -> QuoteOut:
    return quote(repo, project_id, data, request.app.state.provider_registry)


@router.get(
    "/projects/{project_id}/usage", response_model=UsageOut, operation_id="projectUsage"
)
def project_usage(project_id: UUID, repo: Repo) -> UsageOut:
    return usage(repo, repo.project(project_id))


@router.get(
    "/workspaces/{workspace_id}/usage",
    response_model=UsageOut,
    operation_id="workspaceUsage",
)
def workspace_usage(workspace_id: UUID, repo: Repo) -> UsageOut:
    return usage(repo, repo.workspace(workspace_id, Permission.ADMIN))


@router.put(
    "/projects/{project_id}/budget",
    response_model=ProjectOut,
    operation_id="setProjectBudget",
)
def project_budget(
    project_id: UUID,
    data: BudgetInput,
    repo: Repo,
    response: Response,
    if_match: Match = None,
) -> ProjectOut:
    row = repo.project(project_id, Permission.ADMIN)
    budget_lock(repo, row.workspace_id)
    version_lock(repo, row, if_match)
    guard_budget(repo, row, data.monthly_budget_usd)
    row.monthly_budget_usd, row.operations_stopped = (
        data.monthly_budget_usd,
        data.operations_stopped,
    )
    repo.audit("project.budget_updated", row.id)
    repo.session.flush()
    response.headers["ETag"] = f'"{row.version}"'
    return ProjectOut.model_validate(row, from_attributes=True)


@router.put(
    "/workspaces/{workspace_id}/budget",
    response_model=WorkspaceOut,
    operation_id="setWorkspaceBudget",
)
def workspace_budget(
    workspace_id: UUID,
    data: BudgetInput,
    repo: Repo,
    response: Response,
    if_match: Match = None,
) -> WorkspaceOut:
    row = repo.workspace(workspace_id, Permission.ADMIN)
    budget_lock(repo, row.id)
    version_lock(repo, row, if_match)
    guard_budget(repo, row, data.monthly_budget_usd)
    row.monthly_budget_usd, row.operations_stopped = (
        data.monthly_budget_usd,
        data.operations_stopped,
    )
    repo.audit("workspace.budget_updated", row.id)
    repo.session.flush()
    response.headers["ETag"] = f'"{row.version}"'
    return WorkspaceOut.model_validate(row, from_attributes=True)


@router.get(
    "/projects/{project_id}/usage/ledger",
    response_model=Page[LedgerOut],
    operation_id="usageLedger",
)
def usage_ledger(
    project_id: UUID, repo: Repo, limit: Limit = 50, cursor: Cursor = None
) -> Page[LedgerOut]:
    repo.project(project_id)
    query = select(Ledger).where(Ledger.project_id == project_id)
    if cursor:
        query = query.where(Ledger.id > cursor)
    rows = list(repo.session.scalars(query.order_by(Ledger.id).limit(limit + 1)))
    return Page(
        items=[LedgerOut.model_validate(r, from_attributes=True) for r in rows[:limit]],
        next_cursor=rows[limit - 1].id if len(rows) > limit else None,
    )


@router.get(
    "/projects/{project_id}/usage/notices",
    response_model=Page[NoticeOut],
    operation_id="usageNotices",
)
def usage_notices(
    project_id: UUID, repo: Repo, limit: Limit = 50, cursor: Cursor = None
) -> Page[NoticeOut]:
    repo.project(project_id)
    query = select(Notice).where(Notice.project_id == project_id)
    if cursor:
        query = query.where(Notice.id > cursor)
    rows = list(repo.session.scalars(query.order_by(Notice.id).limit(limit + 1)))
    return Page(
        items=[NoticeOut.model_validate(r, from_attributes=True) for r in rows[:limit]],
        next_cursor=rows[limit - 1].id if len(rows) > limit else None,
    )


@router.post(
    "/projects/{project_id}/jobs/{job_id}/reconcile",
    response_model=JobOut,
    operation_id="reconcileProviderJob",
)
def reconcile(project_id: UUID, job_id: UUID, repo: Repo, request: Request) -> JobOut:
    repo.project(project_id, Permission.ADMIN)
    job = get_job(repo, project_id, job_id, edit=True)
    lease = prepare(repo, job, request.app.state.provider_registry, manual=True)
    if lease:
        engine = repo.session.get_bind()
        assert isinstance(engine, Engine)
        asyncio.run(
            perform(
                repo,
                job,
                lease,
                request.app.state.provider_registry,
                engine,
            )
        )
    repo.session.flush()
    return snapshot(job, repo)
