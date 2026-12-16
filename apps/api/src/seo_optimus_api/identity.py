"""T01 synchronous DB operations run in FastAPI's bounded thread pool."""

from collections.abc import Iterator
from datetime import UTC, datetime
from secrets import token_hex
from threading import Lock
from time import monotonic
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select

from seo_optimus_backend.identity.auth import (
    DevVerifier,
    IdentityError,
    Principal,
    TokenVerifier,
)
from seo_optimus_backend.identity.domains import matches_proof, resolve_txt
from seo_optimus_backend.identity.models import (
    Domain,
    Market,
    Membership,
    Project,
    Workspace,
)
from seo_optimus_backend.identity.repository import (
    AccessError,
    Repository,
    authorized_repository,
    local_engine,
)
from seo_optimus_backend.identity.schemas import (
    PERMISSIONS,
    DevLogin,
    DomainInput,
    DomainOut,
    MarketInput,
    MarketOut,
    Me,
    MemberInput,
    MemberOut,
    Page,
    Permission,
    Problem,
    ProjectAccess,
    ProjectAssignment,
    ProjectInput,
    ProjectOut,
    Role,
    Token,
    Wire,
    WorkspaceInput,
    WorkspaceOut,
)
from seo_optimus_backend.identity.sessions import BrowserSessions
from seo_optimus_backend.local import LocalServices

router = APIRouter(
    prefix="/api/v1",
    responses={
        401: {"model": Problem},
        403: {"model": Problem},
        404: {"model": Problem},
        409: {"model": Problem},
        422: {"model": Problem},
        503: {"model": Problem},
    },
)
bearer = HTTPBearer(auto_error=False)
Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]
Limit = Annotated[int, Query(ge=1, le=200)]
Cursor = Annotated[UUID | None, Query()]
Match = Annotated[str | None, Header(alias="If-Match")]
_login_lock = Lock()
_login_window: tuple[float, int] = (0, 0)


def dev_verifier(request: Request) -> DevVerifier:
    if not getattr(request.app.state, "dev_auth_enabled", False):
        raise AccessError()
    configured = getattr(request.app.state, "token_verifier", None)
    if isinstance(configured, DevVerifier):
        return configured
    return DevVerifier(LocalServices().auth_key())


def principal(request: Request, credentials: Credentials) -> Principal:
    if credentials is None:
        raise AccessError("AUTHENTICATION_REQUIRED", 401)
    verifier: TokenVerifier | None = getattr(request.app.state, "token_verifier", None)
    if verifier is None and getattr(request.app.state, "dev_auth_enabled", False):
        verifier = dev_verifier(request)
    if verifier is None:
        raise AccessError("AUTHENTICATION_REQUIRED", 401)
    try:
        return verifier.verify(credentials.credentials)
    except IdentityError:
        raise AccessError("AUTHENTICATION_REQUIRED", 401) from None


def repository(
    request: Request, identity: Annotated[Principal, Depends(principal)]
) -> Iterator[Repository]:
    engine = getattr(request.app.state, "identity_engine", None) or local_engine()
    with authorized_repository(engine, identity, request.state.request_id) as scoped:
        yield scoped


Repo = Annotated[Repository, Depends(repository, scope="function")]


def version_lock(
    repo: Repository, resource: Project | Workspace, match: str | None
) -> None:
    from seo_optimus_backend.usage.service import budget_lock

    budget_lock(
        repo, resource.workspace_id if isinstance(resource, Project) else resource.id
    )
    if match is None:
        raise AccessError("PRECONDITION_REQUIRED", 428)
    repo.session.refresh(resource, with_for_update=True)
    if match != f'"{resource.version}"':
        raise AccessError("STALE_VERSION", 409)
    resource.version += 1
    resource.updated_at = datetime.now(UTC)


def limit_login() -> None:
    global _login_window
    with _login_lock:
        started, count = _login_window
        now = monotonic()
        if now - started >= 60:
            started, count = now, 0
        if count >= 30:
            raise AccessError("RATE_LIMITED", 429)
        _login_window = (started, count + 1)


class SessionOut(Wire):
    handle: str
    expires_in: int


@router.post(
    "/auth/session",
    operation_id="createBrowserSession",
    responses={429: {"model": Problem}},
)
def create_session(request: Request, credentials: Credentials) -> SessionOut:
    sessions = request.app.state.token_verifier
    if not isinstance(sessions, BrowserSessions):
        raise AccessError()
    limit_login()
    if not credentials:
        raise AccessError("AUTHENTICATION_REQUIRED", 401)
    try:
        handle, ttl = sessions.issue(credentials.credentials)
    except IdentityError:
        raise AccessError("AUTHENTICATION_REQUIRED", 401) from None
    return SessionOut(handle=handle, expires_in=ttl)


@router.delete("/auth/session", operation_id="revokeBrowserSession", status_code=204)
def revoke_session(request: Request, credentials: Credentials) -> None:
    sessions = request.app.state.token_verifier
    if not isinstance(sessions, BrowserSessions):
        raise AccessError()
    if not credentials:
        raise AccessError("AUTHENTICATION_REQUIRED", 401)
    try:
        sessions.revoke(credentials.credentials)
    except IdentityError:
        raise AccessError("AUTHENTICATION_REQUIRED", 401) from None


@router.post("/auth/dev-session", response_model=Token, operation_id="createDevSession")
def dev_session(data: DevLogin, request: Request) -> Token:
    verifier = dev_verifier(request)
    limit_login()
    return Token(access_token=verifier.issue(data.account))


@router.get("/me", response_model=Me, operation_id="getMe")
def me(repo: Repo, identity: Annotated[Principal, Depends(principal)]) -> Me:
    return Me(
        id=repo.actor,
        auth_mode="local_mock"
        if identity.issuer == "urn:seo-optimus:local-mock"
        else "oidc",
    )


@router.get(
    "/workspaces", response_model=Page[WorkspaceOut], operation_id="listWorkspaces"
)
def workspaces(
    repo: Repo, limit: Limit = 50, cursor: Cursor = None
) -> Page[WorkspaceOut]:
    query = select(Workspace).where(Workspace.status == "active")
    if cursor:
        query = query.where(Workspace.id > cursor)
    rows = list(repo.session.scalars(query.order_by(Workspace.id).limit(limit + 1)))
    return Page(
        items=[
            WorkspaceOut.model_validate(row, from_attributes=True)
            for row in rows[:limit]
        ],
        next_cursor=rows[limit - 1].id if len(rows) > limit else None,
    )


@router.post(
    "/workspaces",
    response_model=WorkspaceOut,
    status_code=201,
    operation_id="createWorkspace",
)
def create_workspace(
    data: WorkspaceInput, repo: Repo, response: Response
) -> WorkspaceOut:
    workspace = repo.create_workspace(data)
    response.headers["ETag"] = f'"{workspace.version}"'
    return WorkspaceOut.model_validate(workspace, from_attributes=True)


@router.get(
    "/workspaces/{workspace_id}",
    response_model=WorkspaceOut,
    operation_id="getWorkspace",
)
def workspace(workspace_id: UUID, repo: Repo, response: Response) -> WorkspaceOut:
    row = repo.workspace(workspace_id)
    response.headers["ETag"] = f'"{row.version}"'
    return WorkspaceOut.model_validate(row, from_attributes=True)


@router.patch(
    "/workspaces/{workspace_id}",
    response_model=WorkspaceOut,
    responses={428: {"model": Problem}},
    operation_id="updateWorkspace",
)
def update_workspace(
    workspace_id: UUID,
    data: WorkspaceInput,
    repo: Repo,
    response: Response,
    if_match: Match = None,
) -> WorkspaceOut:
    row = repo.workspace(workspace_id, Permission.ADMIN)
    version_lock(repo, row, if_match)
    from seo_optimus_backend.usage.service import guard_budget

    guard_budget(repo, row, data.monthly_budget_usd)
    for key, value in data.model_dump().items():
        setattr(row, key, value)
    repo.audit("workspace.updated", row.id)
    repo.session.flush()
    response.headers["ETag"] = f'"{row.version}"'
    return WorkspaceOut.model_validate(row, from_attributes=True)


@router.delete(
    "/workspaces/{workspace_id}", status_code=204, operation_id="disableWorkspace"
)
def disable_workspace(workspace_id: UUID, repo: Repo, if_match: Match = None) -> None:
    row = repo.workspace(workspace_id, Permission.ADMIN)
    version_lock(repo, row, if_match)
    repo.audit("workspace.disabled", row.id)
    repo.session.flush()
    row.status = "disabled"


@router.get(
    "/workspaces/{workspace_id}/members",
    response_model=Page[MemberOut],
    operation_id="listMembers",
)
def members(
    workspace_id: UUID, repo: Repo, limit: Limit = 50, cursor: Cursor = None
) -> Page[MemberOut]:
    repo.workspace(workspace_id, Permission.ADMIN)
    query = select(Membership).where(Membership.workspace_id == workspace_id)
    if cursor:
        query = query.where(Membership.user_id > cursor)
    rows = list(
        repo.session.scalars(query.order_by(Membership.user_id).limit(limit + 1))
    )
    return Page(
        items=[
            MemberOut.model_validate(row, from_attributes=True) for row in rows[:limit]
        ],
        next_cursor=rows[limit - 1].user_id if len(rows) > limit else None,
    )


@router.put(
    "/workspaces/{workspace_id}/members",
    response_model=MemberOut,
    operation_id="saveMember",
)
def save_member(workspace_id: UUID, data: MemberInput, repo: Repo) -> MemberOut:
    return MemberOut.model_validate(
        repo.save_member(workspace_id, data), from_attributes=True
    )


@router.get(
    "/workspaces/{workspace_id}/projects",
    response_model=Page[ProjectOut],
    operation_id="listProjects",
)
def projects(
    workspace_id: UUID, repo: Repo, limit: Limit = 50, cursor: Cursor = None
) -> Page[ProjectOut]:
    repo.workspace(workspace_id)
    query = select(Project).where(
        Project.workspace_id == workspace_id,
        Project.deleted_at.is_(None),
        Project.status == "active",
    )
    if cursor:
        query = query.where(Project.id > cursor)
    rows = list(repo.session.scalars(query.order_by(Project.id).limit(limit + 1)))
    return Page(
        items=[
            ProjectOut.model_validate(row, from_attributes=True) for row in rows[:limit]
        ],
        next_cursor=rows[limit - 1].id if len(rows) > limit else None,
    )


@router.post(
    "/workspaces/{workspace_id}/projects",
    response_model=ProjectOut,
    status_code=201,
    operation_id="createProject",
)
def create_project(
    workspace_id: UUID, data: ProjectInput, repo: Repo, response: Response
) -> ProjectOut:
    row = repo.create_project(workspace_id, data)
    response.headers["ETag"] = f'"{row.version}"'
    return ProjectOut.model_validate(row, from_attributes=True)


@router.get(
    "/projects/{project_id}", response_model=ProjectOut, operation_id="getProject"
)
def project(project_id: UUID, repo: Repo, response: Response) -> ProjectOut:
    row = repo.project(project_id)
    response.headers["ETag"] = f'"{row.version}"'
    return ProjectOut.model_validate(row, from_attributes=True)


@router.get(
    "/projects/{project_id}/access",
    response_model=ProjectAccess,
    operation_id="getProjectAccess",
)
def project_access(project_id: UUID, repo: Repo) -> ProjectAccess:
    project = repo.project(project_id)
    member = repo.session.scalar(
        select(Membership).where(
            Membership.workspace_id == project.workspace_id,
            Membership.user_id == repo.actor,
            Membership.status == "active",
        )
    )
    if member is None:
        raise AccessError()
    role = Role(member.role)
    return ProjectAccess(role=role, permissions=sorted(PERMISSIONS[role]))


@router.patch(
    "/projects/{project_id}",
    response_model=ProjectOut,
    responses={428: {"model": Problem}},
    operation_id="updateProject",
)
def update_project(
    project_id: UUID,
    data: ProjectInput,
    repo: Repo,
    response: Response,
    if_match: Match = None,
) -> ProjectOut:
    row = repo.project(project_id, Permission.ADMIN)
    version_lock(repo, row, if_match)
    from seo_optimus_backend.usage.service import guard_budget

    guard_budget(repo, row, data.monthly_budget_usd)
    for key, value in data.model_dump().items():
        setattr(row, key, value)
    repo.audit("project.updated", row.id)
    repo.session.flush()
    response.headers["ETag"] = f'"{row.version}"'
    return ProjectOut.model_validate(row, from_attributes=True)


@router.delete("/projects/{project_id}", status_code=204, operation_id="deleteProject")
def delete_project(project_id: UUID, repo: Repo, if_match: Match = None) -> None:
    row = repo.project(project_id, Permission.ADMIN)
    version_lock(repo, row, if_match)
    row.deleted_at = datetime.now(UTC)
    repo.audit("project.deleted", row.id)


@router.put(
    "/projects/{project_id}/members",
    status_code=204,
    operation_id="assignProjectMember",
)
def assign_project_member(
    project_id: UUID, data: ProjectAssignment, repo: Repo
) -> None:
    repo.assign(project_id, data.user_id)


@router.delete(
    "/projects/{project_id}/members/{user_id}",
    status_code=204,
    operation_id="removeProjectMember",
)
def remove_project_member(project_id: UUID, user_id: UUID, repo: Repo) -> None:
    repo.assign(project_id, user_id, remove=True)


@router.get(
    "/projects/{project_id}/domains",
    response_model=Page[DomainOut],
    operation_id="listDomains",
)
def domains(
    project_id: UUID, repo: Repo, limit: Limit = 50, cursor: Cursor = None
) -> Page[DomainOut]:
    row = repo.project(project_id)
    query = select(Domain).where(
        Domain.workspace_id == row.workspace_id, Domain.project_id == project_id
    )
    if cursor:
        query = query.where(Domain.id > cursor)
    rows = list(repo.session.scalars(query.order_by(Domain.id).limit(limit + 1)))
    return Page(
        items=[
            DomainOut.model_validate(row, from_attributes=True) for row in rows[:limit]
        ],
        next_cursor=rows[limit - 1].id if len(rows) > limit else None,
    )


@router.post(
    "/projects/{project_id}/domains",
    response_model=DomainOut,
    status_code=201,
    operation_id="createDomain",
)
def create_domain(project_id: UUID, data: DomainInput, repo: Repo) -> DomainOut:
    return DomainOut.model_validate(repo.domain(project_id, data), from_attributes=True)


@router.post(
    "/projects/{project_id}/domains/{domain_id}/verify",
    response_model=DomainOut,
    operation_id="verifyDomain",
)
def verify_domain(
    project_id: UUID, domain_id: UUID, repo: Repo, request: Request
) -> DomainOut:
    project = repo.project(project_id, Permission.ADMIN)
    domain = repo.session.scalar(
        select(Domain).where(
            Domain.workspace_id == project.workspace_id,
            Domain.project_id == project_id,
            Domain.id == domain_id,
        )
    )
    if domain is None:
        raise AccessError()
    if domain.scope != "owned":
        raise AccessError("DOMAIN_NOT_OWNED", 409)
    repo.session.refresh(domain, with_for_update=True)
    now = datetime.now(UTC)
    if (
        domain.verification_attempted_at
        and (now - domain.verification_attempted_at).total_seconds() < 60
    ):
        raise AccessError("RATE_LIMITED", 429)
    domain.verification_attempted_at = now
    resolver = getattr(request.app.state, "txt_resolver", None) or resolve_txt
    domain.verified_at = (
        now
        if matches_proof(domain.hostname, domain.verification_token, resolver)
        else None
    )
    repo.audit(
        "domain.verified" if domain.verified_at else "domain.proof_not_found", domain.id
    )
    repo.session.flush()
    return DomainOut.model_validate(domain, from_attributes=True)


@router.get(
    "/projects/{project_id}/markets",
    response_model=Page[MarketOut],
    operation_id="listMarkets",
)
def markets(
    project_id: UUID, repo: Repo, limit: Limit = 50, cursor: Cursor = None
) -> Page[MarketOut]:
    row = repo.project(project_id)
    query = select(Market).where(
        Market.workspace_id == row.workspace_id, Market.project_id == project_id
    )
    if cursor:
        query = query.where(Market.id > cursor)
    rows = list(repo.session.scalars(query.order_by(Market.id).limit(limit + 1)))
    return Page(
        items=[
            MarketOut.model_validate(row, from_attributes=True) for row in rows[:limit]
        ],
        next_cursor=rows[limit - 1].id if len(rows) > limit else None,
    )


@router.post(
    "/projects/{project_id}/markets",
    response_model=MarketOut,
    status_code=201,
    operation_id="createMarket",
)
def create_market(project_id: UUID, data: MarketInput, repo: Repo) -> MarketOut:
    return MarketOut.model_validate(repo.market(project_id, data), from_attributes=True)


@router.patch(
    "/projects/{project_id}/markets/{market_id}",
    response_model=MarketOut,
    operation_id="updateMarket",
)
def update_market(
    project_id: UUID, market_id: UUID, data: MarketInput, repo: Repo
) -> MarketOut:
    project = repo.project(project_id, Permission.ADMIN)
    row = repo.session.scalar(
        select(Market)
        .where(
            Market.workspace_id == project.workspace_id,
            Market.project_id == project_id,
            Market.id == market_id,
        )
        .with_for_update()
    )
    if row is None:
        raise AccessError()
    for key, value in data.model_dump().items():
        setattr(row, key, value)
    row.updated_at = datetime.now(UTC)
    repo.audit("market.updated", row.id)
    repo.session.flush()
    return MarketOut.model_validate(row, from_attributes=True)


@router.delete(
    "/projects/{project_id}/markets/{market_id}",
    status_code=204,
    operation_id="deleteMarket",
)
def delete_market(project_id: UUID, market_id: UUID, repo: Repo) -> None:
    project = repo.project(project_id, Permission.ADMIN)
    row = repo.session.scalar(
        select(Market).where(
            Market.workspace_id == project.workspace_id,
            Market.project_id == project_id,
            Market.id == market_id,
        )
    )
    if row is None:
        raise AccessError()
    repo.session.delete(row)
    repo.audit("market.deleted", row.id)


@router.patch(
    "/projects/{project_id}/domains/{domain_id}",
    response_model=DomainOut,
    operation_id="updateDomain",
)
def update_domain(
    project_id: UUID, domain_id: UUID, data: DomainInput, repo: Repo
) -> DomainOut:
    project = repo.project(project_id, Permission.ADMIN)
    row = repo.session.scalar(
        select(Domain)
        .where(
            Domain.workspace_id == project.workspace_id,
            Domain.project_id == project_id,
            Domain.id == domain_id,
        )
        .with_for_update()
    )
    if row is None:
        raise AccessError()
    row.hostname, row.scope = data.hostname, data.scope
    row.verification_token, row.verified_at, row.verification_attempted_at = (
        token_hex(32),
        None,
        None,
    )
    row.updated_at = datetime.now(UTC)
    repo.audit("domain.updated", row.id)
    repo.session.flush()
    return DomainOut.model_validate(row, from_attributes=True)


@router.delete(
    "/projects/{project_id}/domains/{domain_id}",
    status_code=204,
    operation_id="deleteDomain",
)
def delete_domain(project_id: UUID, domain_id: UUID, repo: Repo) -> None:
    project = repo.project(project_id, Permission.ADMIN)
    row = repo.session.scalar(
        select(Domain).where(
            Domain.workspace_id == project.workspace_id,
            Domain.project_id == project_id,
            Domain.id == domain_id,
        )
    )
    if row is None:
        raise AccessError()
    repo.session.delete(row)
    repo.audit("domain.deleted", row.id)
