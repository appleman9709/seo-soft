"""T01 typed identity models; all tenant-owned references are composite."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Timestamped:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class User(Timestamped, Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("issuer", "oidc_sub"),
        CheckConstraint("status IN ('active','disabled')"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    issuer: Mapped[str] = mapped_column(String(512))
    oidc_sub: Mapped[str] = mapped_column(String(256))
    status: Mapped[str] = mapped_column(
        String(16), default="active", server_default="active"
    )


class Workspace(Timestamped, Base):
    __tablename__ = "workspaces"
    __table_args__ = (
        CheckConstraint("monthly_budget_usd >= 0"),
        CheckConstraint("status IN ('active','disabled')"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    name: Mapped[str] = mapped_column(String(120))
    timezone: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(
        String(16), default="active", server_default="active"
    )
    monthly_budget_usd: Mapped[Decimal] = mapped_column(
        Numeric(18, 6), server_default="0"
    )
    version: Mapped[int] = mapped_column(server_default="1")
    operations_stopped: Mapped[bool] = mapped_column(server_default="false")


class Membership(Timestamped, Base):
    __tablename__ = "memberships"
    __table_args__ = (
        CheckConstraint("role IN ('owner','editor','approver','viewer')"),
        CheckConstraint("status IN ('active','disabled')"),
    )
    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id"), primary_key=True
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), primary_key=True)
    role: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), server_default="active")


class Project(Timestamped, Base):
    __tablename__ = "projects"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id"),
        CheckConstraint("monthly_budget_usd >= 0"),
        CheckConstraint("status IN ('active','disabled')"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"))
    name: Mapped[str] = mapped_column(String(120))
    primary_url: Mapped[str] = mapped_column(String(2048))
    timezone: Mapped[str] = mapped_column(String(64))
    default_locale: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), server_default="active")
    monthly_budget_usd: Mapped[Decimal] = mapped_column(
        Numeric(18, 6), server_default="0"
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(server_default="1")
    operations_stopped: Mapped[bool] = mapped_column(server_default="false")


class ProjectMember(Timestamped, Base):
    __tablename__ = "project_members"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "project_id"], ["projects.workspace_id", "projects.id"]
        ),
        ForeignKeyConstraint(
            ["workspace_id", "user_id"],
            ["memberships.workspace_id", "memberships.user_id"],
        ),
    )
    workspace_id: Mapped[UUID] = mapped_column(primary_key=True)
    project_id: Mapped[UUID] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(primary_key=True)


class ProjectChild(Timestamped):
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column()
    project_id: Mapped[UUID] = mapped_column()


class Domain(ProjectChild, Base):
    __tablename__ = "project_domains"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "project_id"], ["projects.workspace_id", "projects.id"]
        ),
        UniqueConstraint("project_id", "hostname"),
        CheckConstraint("scope IN ('owned','competitor')"),
    )
    hostname: Mapped[str] = mapped_column(String(253))
    scope: Mapped[str] = mapped_column(String(16))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verification_token: Mapped[str] = mapped_column(String(64))
    verification_attempted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )


class Market(ProjectChild, Base):
    __tablename__ = "markets"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "project_id"], ["projects.workspace_id", "projects.id"]
        ),
        UniqueConstraint(
            "project_id", "engine", "country", "location_code", "language", "device"
        ),
        CheckConstraint("engine IN ('google','yandex')"),
        CheckConstraint("device IN ('desktop','mobile')"),
    )
    engine: Mapped[str] = mapped_column(String(16))
    country: Mapped[str] = mapped_column(String(2))
    location_code: Mapped[str] = mapped_column(String(120))
    language: Mapped[str] = mapped_column(String(32))
    device: Mapped[str] = mapped_column(String(16))
    enabled: Mapped[bool] = mapped_column(server_default="true")


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "project_id"], ["projects.workspace_id", "projects.id"]
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"))
    project_id: Mapped[UUID | None] = mapped_column()
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(64))
    resource_id: Mapped[UUID] = mapped_column()
    request_id: Mapped[UUID] = mapped_column()
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
