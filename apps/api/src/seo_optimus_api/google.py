"""Opt-in Google OAuth endpoints behind an authenticated same-origin BFF."""

import asyncio
import hashlib
import secrets
from typing import Annotated, Literal, cast
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import Field, SecretStr
from sqlalchemy import select

from seo_optimus_api.identity import Credentials, Repo
from seo_optimus_api.jobs import Key, accepted
from seo_optimus_backend.config import ConfigurationError
from seo_optimus_backend.crawl.models import Page
from seo_optimus_backend.gsc import registry
from seo_optimus_backend.gsc.analytics import selected
from seo_optimus_backend.gsc.importer import GrantSyncInput
from seo_optimus_backend.gsc.inspect_worker import candidates, eligible
from seo_optimus_backend.gsc.inspection_schemas import (
    Candidate,
    Candidates,
    InspectInput,
    InspectionResults,
    InspectionView,
)
from seo_optimus_backend.gsc.metrics import Comparison, MetricsQuery, metrics
from seo_optimus_backend.gsc.models import GoogleGrant, Inspection
from seo_optimus_backend.gsc.oauth import GoogleOAuth
from seo_optimus_backend.gsc.properties import properties
from seo_optimus_backend.gsc.reports import ReportPage, ReportQuery, report
from seo_optimus_backend.identity.repository import AccessError
from seo_optimus_backend.identity.schemas import Permission, Problem, Wire
from seo_optimus_backend.jobs.schemas import JobOut, JobType
from seo_optimus_backend.jobs.service import get_job, submit

router = APIRouter(prefix="/api/v1", responses={503: {"model": Problem}})
COOKIE = "__Host-gsc-session"
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


class Authorization(Wire):
    authorization_url: str


def flow(request: Request) -> GoogleOAuth:
    adapter = request.app.state.google_oauth
    if not isinstance(adapter, GoogleOAuth):
        raise AccessError()
    return adapter


def binding(credentials: Credentials, nonce: str) -> str:
    if not credentials or len(nonce) != 43:
        raise AccessError("GSC_SESSION_INVALID", 403)
    return hashlib.sha256((credentials.credentials + ":" + nonce).encode()).hexdigest()


@router.post(
    "/projects/{project_id}/integrations/gsc/connect", operation_id="connectGoogleGsc"
)
def connect(
    project_id: UUID,
    request: Request,
    response: Response,
    repo: Repo,
    credentials: Credentials,
) -> Authorization:
    nonce = secrets.token_urlsafe(32)
    url = flow(request).start(repo, project_id, binding=binding(credentials, nonce))
    response.headers.update(HEADERS)
    response.set_cookie(
        COOKIE,
        f"{project_id}.{nonce}",
        max_age=600,
        secure=True,
        httponly=True,
        samesite="lax",
    )
    return Authorization(authorization_url=url)


@router.get(
    "/oauth/gsc/callback",
    operation_id="callbackGoogleGsc",
    status_code=303,
    response_class=RedirectResponse,
)
def callback(
    request: Request, repo: Repo, credentials: Credentials, state: str, code: SecretStr
) -> RedirectResponse:
    adapter = flow(request)
    project, _, nonce = request.cookies.get(COOKIE, "").partition(".")
    try:
        project_id = UUID(project)
    except ValueError:
        raise AccessError("GSC_SESSION_INVALID", 403) from None
    params = request.query_params
    if (
        len(params.getlist("state")) != 1
        or len(params.getlist("code")) != 1
        or "error" in params
        or len(state) != 43
    ):
        raise AccessError("GSC_CALLBACK_INVALID", 400)
    ref = asyncio.run(
        adapter.callback(
            repo,
            project_id,
            state,
            code,
            binding=binding(credentials, nonce),
            reserve=lambda ref: registry.reserve(repo, project_id, ref),
        )
    )
    if registry.recover(repo, project_id, ref, adapter) != "active":
        raise AccessError("GSC_GRANT_UNAVAILABLE", 503)
    response = RedirectResponse(
        f"/projects/{project_id}/settings", status_code=303, headers=HEADERS
    )
    response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="lax")
    return response


class RecoveryPage(Wire):
    checked: int
    changed: int
    next_cursor: UUID | None


@router.post(
    "/projects/{project_id}/integrations/gsc/recover",
    operation_id="recoverGoogleGrants",
    responses={409: {"model": Problem}},
)
def recover_grants(
    project_id: UUID, request: Request, repo: Repo, after: UUID | None = None
) -> RecoveryPage:
    adapter = flow(request)
    repo.project(project_id, Permission.ADMIN)
    query = select(GoogleGrant.id, GoogleGrant.status).where(
        GoogleGrant.project_id == project_id, GoogleGrant.status != "revoked"
    )
    if after is not None:
        query = query.where(GoogleGrant.id > after)
    rows = repo.session.execute(query.order_by(GoogleGrant.id).limit(26)).all()
    changed = sum(
        registry.recover(repo, project_id, ref, adapter, check_receipt=True) != status
        for ref, status in rows[:25]
    )
    return RecoveryPage(
        checked=min(len(rows), 25),
        changed=changed,
        next_cursor=rows[24].id if len(rows) > 25 else None,
    )


GrantStatus = Literal["pending", "active", "quarantined", "revoked"]


class GrantView(Wire):
    id: UUID
    status: GrantStatus
    property_id: str | None = None


class GrantPage(Wire):
    items: list[GrantView]
    next_cursor: UUID | None


@router.get(
    "/projects/{project_id}/integrations/gsc/grants", operation_id="listGoogleGrants"
)
def grants(
    project_id: UUID, request: Request, repo: Repo, after: UUID | None = None
) -> GrantPage:
    flow(request)
    repo.project(project_id, Permission.ADMIN)
    query = select(GoogleGrant).where(GoogleGrant.project_id == project_id)
    if after is not None:
        query = query.where(GoogleGrant.id > after)
    rows = repo.session.scalars(query.order_by(GoogleGrant.id).limit(26)).all()
    return GrantPage(
        items=[
            GrantView(
                id=row.id,
                status=cast(GrantStatus, row.status),
                property_id=row.property_id,
            )
            for row in rows[:25]
        ],
        next_cursor=rows[24].id if len(rows) > 25 else None,
    )


@router.delete(
    "/projects/{project_id}/integrations/gsc/grants/{grant_id}",
    operation_id="revokeGoogleGrant",
)
def revoke_grant(
    project_id: UUID, grant_id: UUID, request: Request, repo: Repo
) -> GrantView:
    return GrantView(
        id=grant_id,
        status=cast(
            GrantStatus, registry.revoke(repo, project_id, grant_id, flow(request))
        ),
    )


class PropertyPage(Wire):
    items: list[str]
    next_offset: int | None


class PropertySelection(Wire):
    property_id: str = Field(min_length=1, max_length=2048)


@router.get(
    "/projects/{project_id}/integrations/gsc/grants/{grant_id}/properties",
    operation_id="listGoogleProperties",
)
def list_properties(
    project_id: UUID, grant_id: UUID, request: Request, repo: Repo, offset: int = 0
) -> PropertyPage:
    if not 0 <= offset <= 1048576:
        raise AccessError("GSC_OFFSET_INVALID", 422)
    sites = properties(repo, project_id, grant_id, flow(request))
    return PropertyPage(
        items=sites[offset : offset + 25],
        next_offset=offset + 25 if len(sites) > offset + 25 else None,
    )


@router.patch(
    "/projects/{project_id}/integrations/gsc/grants/{grant_id}/property",
    operation_id="selectGoogleProperty",
)
def select_property(
    project_id: UUID,
    grant_id: UUID,
    request: Request,
    repo: Repo,
    data: PropertySelection,
) -> PropertySelection:
    properties(repo, project_id, grant_id, flow(request), data.property_id)
    return data


@router.post(
    "/projects/{project_id}/gsc/sync",
    operation_id="syncGoogleGsc",
    status_code=202,
)
def sync_grant(
    project_id: UUID,
    data: GrantSyncInput,
    request: Request,
    response: Response,
    repo: Repo,
    idempotency_key: Key,
) -> JobOut:
    repo.project(project_id, Permission.ADMIN)
    adapter = flow(request)
    if not adapter.sites or not adapter.analytics:
        raise AccessError("GSC_ANALYTICS_DISABLED", 503)
    if adapter.quota is None:
        raise AccessError("GSC_QUOTA_NOT_CONFIGURED", 503)
    require_ready_worker(request)
    return accepted(response, submit(repo, project_id, data, idempotency_key), repo)


class RotationResult(Wire):
    rotated: bool


@router.post(
    "/projects/{project_id}/integrations/gsc/grants/{grant_id}/rotate-key",
    operation_id="rotateGoogleGrantKey",
    responses={409: {"model": Problem}},
)
def rotate_key(
    project_id: UUID, grant_id: UUID, request: Request, repo: Repo
) -> RotationResult:
    repo.project(project_id, Permission.ADMIN)
    adapter = flow(request)
    require_ready_worker(request)
    return RotationResult(rotated=registry.rotate(repo, project_id, grant_id, adapter))


def require_ready_worker(request: Request) -> None:
    runtime = request.app.state.google_runtime
    if runtime is not None:
        try:
            runtime.check()
        except ConfigurationError:
            raise AccessError("GSC_WORKER_NOT_READY", 503) from None


@router.get("/projects/{project_id}/gsc/metrics", operation_id="getGscMetrics")
def daily_metrics(
    project_id: UUID, params: Annotated[MetricsQuery, Query()], repo: Repo
) -> Comparison:
    return metrics(repo, project_id, params, fixture=False)


@router.get("/projects/{project_id}/gsc/reports", operation_id="getGscReport")
def dimension_report(
    project_id: UUID, params: Annotated[ReportQuery, Query()], repo: Repo
) -> ReportPage:
    return report(repo, project_id, params, fixture=False)


@router.get(
    "/projects/{project_id}/gsc/inspection-pages", operation_id="listInspectionPages"
)
def inspection_pages(
    project_id: UUID, integration_id: UUID, repo: Repo, after: UUID | None = None
) -> Candidates:
    site = selected(repo, project_id, integration_id)
    statement = candidates(project_id, integration_id)
    if after:
        statement = statement.where(Page.id > after)
    pages = repo.session.scalars(statement.order_by(Page.id).limit(51)).all()
    return Candidates(
        items=[
            Candidate(page_id=p.id, url=p.normalized_url)
            for p in pages[:50]
            if eligible(site, p.normalized_url)
        ],
        next_cursor=pages[49].id if len(pages) > 50 else None,
    )


@router.post(
    "/projects/{project_id}/gsc/inspect",
    operation_id="inspectGoogleUrls",
    status_code=202,
)
def inspect_urls(
    project_id: UUID,
    data: InspectInput,
    request: Request,
    response: Response,
    repo: Repo,
    idempotency_key: Key,
) -> JobOut:
    repo.project(project_id, Permission.ADMIN)
    adapter = flow(request)
    if not adapter.inspection or not adapter.inspect_url or not adapter.sites:
        raise AccessError("GSC_INSPECTION_DISABLED", 503)
    require_ready_worker(request)
    return accepted(response, submit(repo, project_id, data, idempotency_key), repo)


@router.get(
    "/projects/{project_id}/gsc/inspections/{job_id}",
    operation_id="getInspectionResults",
)
def inspection_results(project_id: UUID, job_id: UUID, repo: Repo) -> InspectionResults:
    job = get_job(repo, project_id, job_id)
    if job.type != JobType.GSC_INSPECT:
        raise AccessError()
    rows = repo.session.scalars(
        select(Inspection)
        .where(
            Inspection.project_id == project_id,
            Inspection.job_id == job_id,
        )
        .order_by(Inspection.created_at, Inspection.id)
        .limit(100)
    )
    return InspectionResults(
        job_id=job_id,
        items=[
            InspectionView.model_validate(
                {
                    "page_id": row.page_id,
                    "url": row.result["url"],
                    "status": row.status,
                    "inspected_at": row.inspected_at,
                    "verdict": row.verdict,
                    "coverage_state": row.coverage_state,
                    "google_canonical": row.google_canonical,
                    "user_canonical": row.user_canonical,
                    "last_crawl_time": row.result.get("last_crawl_time"),
                    "error_code": row.result.get("error_code"),
                }
            )
            for row in rows
        ],
    )
