"""One authorized transaction per request/action; GUCs never survive commit/rollback."""

import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from uuid import UUID, uuid4

import psycopg
from sqlalchemy import Engine, create_engine, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from seo_optimus_backend.identity.auth import Principal
from seo_optimus_backend.identity.models import (
    AuditEvent,
    Domain,
    Market,
    Membership,
    Project,
    ProjectMember,
    User,
    Workspace,
)
from seo_optimus_backend.identity.schemas import (
    PERMISSIONS,
    DomainInput,
    MarketInput,
    MemberInput,
    Permission,
    ProjectInput,
    Role,
    WorkspaceInput,
)
from seo_optimus_backend.local import APP_ROLE, LocalServices
from seo_optimus_backend.telemetry import (
    AUDIT_ACTIONS,
    Operation,
    correlation,
    telemetry,
    verified_scope,
)


class AccessError(Exception):
    def __init__(self, code: str = "RESOURCE_NOT_FOUND", status: int = 404) -> None:
        self.code = code
        self.status = status
        super().__init__(code)


@lru_cache(maxsize=1)
def local_engine() -> Engine:
    settings = LocalServices()

    def connect() -> psycopg.Connection[tuple[object, ...]]:
        return psycopg.connect(
            host="127.0.0.1",
            port=settings.config.postgres_port,
            dbname="seo_optimus",
            user=APP_ROLE,
            password=settings.app_password(),
            connect_timeout=2,
            options="-c timezone=UTC",
        )

    return create_engine(
        "postgresql+psycopg://",
        creator=connect,
        pool_size=5,
        max_overflow=0,
        pool_pre_ping=True,
        hide_parameters=True,
    )


def set_scope(
    session: Session,
    *,
    actor: UUID,
    workspace: UUID | None = None,
    project: UUID | None = None,
) -> None:
    session.execute(
        text(
            "SELECT set_config('app.actor_id', :actor, true), "
            "set_config('app.workspace_id', :workspace, true), "
            "set_config('app.project_id', :project, true)"
        ),
        {
            "actor": str(actor),
            "workspace": str(workspace) if workspace else "",
            "project": str(project) if project else "",
        },
    )


@dataclass
class Repository:
    session: Session
    actor: UUID
    request_id: UUID
    workspace_id: UUID | None = None
    project_id: UUID | None = None

    def scope(self, workspace: UUID, project: UUID | None = None) -> None:
        self.workspace_id, self.project_id = workspace, project
        set_scope(self.session, actor=self.actor, workspace=workspace, project=project)

    def workspace(
        self, workspace_id: UUID, permission: Permission = Permission.READ
    ) -> Workspace:
        self.scope(workspace_id)
        workspace = self.session.scalar(
            select(Workspace).where(
                Workspace.id == workspace_id, Workspace.status == "active"
            )
        )
        member = self.session.scalar(
            select(Membership).where(
                Membership.workspace_id == workspace_id,
                Membership.user_id == self.actor,
                Membership.status == "active",
            )
        )
        if workspace is None or member is None:
            raise AccessError()
        if permission not in PERMISSIONS[Role(member.role)]:
            raise AccessError("PERMISSION_DENIED", 403)
        verified_scope(workspace.id, None, self.actor)
        return workspace

    def project(
        self, project_id: UUID, permission: Permission = Permission.READ
    ) -> Project:
        workspace_id = self.session.scalar(
            text("SELECT public.project_workspace(:id)"), {"id": project_id}
        )
        if not isinstance(workspace_id, UUID):
            raise AccessError()
        self.workspace(workspace_id, Permission.READ)
        self.scope(workspace_id, project_id)
        project = self.session.scalar(
            select(Project).where(
                Project.id == project_id,
                Project.workspace_id == workspace_id,
                Project.deleted_at.is_(None),
                Project.status == "active",
            )
        )
        if project is None:
            raise AccessError()
        member = self.session.scalar(
            select(Membership).where(
                Membership.workspace_id == workspace_id,
                Membership.user_id == self.actor,
                Membership.status == "active",
            )
        )
        if member is None or permission not in PERMISSIONS[Role(member.role)]:
            raise AccessError("PERMISSION_DENIED", 403)
        verified_scope(project.workspace_id, project.id, self.actor)
        return project

    def audit(
        self, action: str, resource_id: UUID, *, occurred_at: datetime | None = None
    ) -> None:
        if self.workspace_id is None or action not in AUDIT_ACTIONS:
            raise AccessError()
        self.session.add(
            AuditEvent(
                id=uuid4(),
                workspace_id=self.workspace_id,
                project_id=self.project_id,
                actor_id=self.actor,
                action=action,
                resource_id=resource_id,
                occurred_at=occurred_at,
                request_id=self.request_id,
            )
        )
        verified_scope(self.workspace_id, self.project_id, self.actor)
        telemetry().event(Operation.AUDIT, "attempted")

    def create_workspace(self, data: WorkspaceInput) -> Workspace:
        workspace = Workspace(id=uuid4(), owner_id=self.actor, **data.model_dump())
        self.session.add(workspace)
        self.session.flush()
        self.scope(workspace.id)
        self.session.add(
            Membership(
                workspace_id=workspace.id,
                user_id=self.actor,
                role="owner",
                status="active",
            )
        )
        self.session.flush()
        self.audit("workspace.created", workspace.id)
        return workspace

    def create_project(self, workspace_id: UUID, data: ProjectInput) -> Project:
        self.workspace(workspace_id, Permission.ADMIN)
        project = Project(id=uuid4(), workspace_id=workspace_id, **data.model_dump())
        self.session.add(project)
        self.session.flush()
        self.scope(workspace_id, project.id)
        self.audit("project.created", project.id)
        return project

    def save_member(self, workspace_id: UUID, data: MemberInput) -> Membership:
        workspace = self.workspace(workspace_id, Permission.ADMIN)
        from seo_optimus_backend.usage.service import budget_lock

        budget_lock(self, workspace_id)
        if (
            data.user_id == workspace.owner_id
            and (data.role != Role.OWNER or data.status != "active")
        ) or (data.user_id != workspace.owner_id and data.role == Role.OWNER):
            raise AccessError("OWNER_IMMUTABLE", 409)
        statement = (
            insert(Membership)
            .values(workspace_id=workspace_id, **data.model_dump())
            .on_conflict_do_update(
                index_elements=[Membership.workspace_id, Membership.user_id],
                set_={
                    "role": data.role,
                    "status": data.status,
                    "updated_at": datetime.now(UTC),
                },
            )
            .returning(Membership)
        )
        member = self.session.scalars(statement).one()
        self.audit("membership.updated", data.user_id)
        return member

    def assign(self, project_id: UUID, user_id: UUID, remove: bool = False) -> None:
        project = self.project(project_id, Permission.ADMIN)
        from seo_optimus_backend.usage.service import budget_lock

        budget_lock(self, project.workspace_id)
        member = self.session.scalar(
            select(Membership).where(
                Membership.workspace_id == project.workspace_id,
                Membership.user_id == user_id,
                Membership.status == "active",
            )
        )
        if member is None:
            raise AccessError()
        existing = self.session.get(
            ProjectMember, (project.workspace_id, project.id, user_id)
        )
        if remove:
            if existing:
                self.session.delete(existing)
        elif existing is None:
            self.session.add(
                ProjectMember(
                    workspace_id=project.workspace_id,
                    project_id=project.id,
                    user_id=user_id,
                )
            )
        self.audit(
            "project_member.removed" if remove else "project_member.added", user_id
        )

    def domain(self, project_id: UUID, data: DomainInput) -> Domain:
        project = self.project(project_id, Permission.ADMIN)
        domain = Domain(
            id=uuid4(),
            workspace_id=project.workspace_id,
            project_id=project.id,
            **data.model_dump(),
            verified_at=None,
            verification_token=secrets.token_hex(32),
        )
        self.session.add(domain)
        self.session.flush()
        self.audit("domain.created", domain.id)
        return domain

    def market(self, project_id: UUID, data: MarketInput) -> Market:
        project = self.project(project_id, Permission.ADMIN)
        market = Market(
            id=uuid4(),
            workspace_id=project.workspace_id,
            project_id=project.id,
            **data.model_dump(),
        )
        self.session.add(market)
        self.session.flush()
        self.audit("market.created", market.id)
        return market


@contextmanager
def authorized_repository(
    engine: Engine, principal: Principal, request_id: UUID
) -> Iterator[Repository]:
    with Session(engine, expire_on_commit=False) as session, session.begin():
        set_scope(session, actor=principal.user_id)
        session.execute(
            insert(User)
            .values(
                id=principal.user_id,
                issuer=principal.issuer,
                oidc_sub=principal.subject,
            )
            .on_conflict_do_nothing(index_elements=[User.id])
        )
        user = session.get(User, principal.user_id)
        if user is None or user.status != "active":
            raise AccessError("AUTHENTICATION_REQUIRED", 401)
        # FastAPI sync dependency setup/teardown may use different Context copies.
        # Never carry a ContextVar token across this yield; middleware owns it.
        yield Repository(session, principal.user_id, request_id)


@contextmanager
def worker_repository(
    engine: Engine,
    *,
    actor_id: UUID,
    project_id: UUID,
    permission: Permission,
    request_id: UUID,
) -> Iterator[Repository]:
    """Only stored job fields may supply IDs here; no LLM/tool-supplied scope."""
    with Session(engine, expire_on_commit=False) as session, session.begin():
        set_scope(session, actor=actor_id)
        repository = Repository(session, actor_id, request_id)
        with correlation(request_id=request_id, actor_id=actor_id):
            repository.project(project_id, permission)
            yield repository
