from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from seo_optimus_backend.crawl.models import scoped_fk
from seo_optimus_backend.identity.models import Base, ProjectChild


class FixtureConnection(ProjectChild, Base):
    __tablename__ = "gsc_fixture_connections"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "project_id"], ["projects.workspace_id", "projects.id"]
        ),
        UniqueConstraint("workspace_id", "project_id", "id"),
        UniqueConstraint("project_id"),
    )
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    state_hash: Mapped[str | None] = mapped_column(String(64))
    code_hash: Mapped[str | None] = mapped_column(String(64))
    challenge: Mapped[str | None] = mapped_column(String(43))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    property_id: Mapped[str | None] = mapped_column(String(256))
    version: Mapped[int] = mapped_column(server_default="1")


class DailyFields(ProjectChild):
    integration_id: Mapped[UUID]
    job_id: Mapped[UUID]
    day: Mapped[date]
    grain: Mapped[str] = mapped_column(String(32))
    search_type: Mapped[str] = mapped_column(String(16))
    dimension_key: Mapped[str] = mapped_column(String(64))
    dimensions: Mapped[dict[str, str]] = mapped_column(JSONB)
    clicks: Mapped[int] = mapped_column(BigInteger)
    impressions: Mapped[int] = mapped_column(BigInteger)
    position_weighted_sum: Mapped[Decimal | None] = mapped_column(Numeric)
    is_final: Mapped[bool]


class Daily(DailyFields, Base):
    __tablename__ = "gsc_fixture_daily"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "project_id", "integration_id"],
            [
                "gsc_fixture_connections.workspace_id",
                "gsc_fixture_connections.project_id",
                "gsc_fixture_connections.id",
            ],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "project_id", "job_id"],
            ["jobs.workspace_id", "jobs.project_id", "jobs.id"],
        ),
        UniqueConstraint(
            "integration_id", "day", "search_type", "grain", "dimension_key"
        ),
        CheckConstraint("clicks >= 0 AND impressions >= 0"),
    )


class GrantDaily(DailyFields, Base):
    __tablename__ = "gsc_grant_daily"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "project_id", "integration_id"],
            [
                "gsc_grants.workspace_id",
                "gsc_grants.project_id",
                "gsc_grants.id",
            ],
        ),
        ForeignKeyConstraint(
            ["workspace_id", "project_id", "job_id"],
            ["jobs.workspace_id", "jobs.project_id", "jobs.id"],
        ),
        UniqueConstraint(
            "integration_id", "day", "search_type", "grain", "dimension_key"
        ),
        CheckConstraint("clicks >= 0 AND impressions >= 0"),
    )


class GoogleGrant(ProjectChild, Base):
    __tablename__ = "gsc_grants"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "project_id"], ["projects.workspace_id", "projects.id"]
        ),
        UniqueConstraint("workspace_id", "project_id", "id"),
        CheckConstraint("status IN ('pending','active','quarantined','revoked')"),
    )
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(16))
    property_id: Mapped[str | None] = mapped_column(String(2048))


class Inspection(ProjectChild, Base):
    __tablename__ = "gsc_inspections"
    __table_args__ = (
        scoped_fk("gsc_grants", "integration_id"),
        scoped_fk("pages", "page_id"),
        scoped_fk("jobs", "job_id"),
        UniqueConstraint("job_id", "page_id"),
        CheckConstraint(
            "status IN ('observed','unknown','deferred','already_reserved','error')"
        ),
        Index("ix_gsc_inspection_page", "project_id", "page_id", "inspected_at"),
    )
    integration_id: Mapped[UUID]
    page_id: Mapped[UUID]
    job_id: Mapped[UUID]
    inspected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(24))
    verdict: Mapped[str | None] = mapped_column(String(40))
    coverage_state: Mapped[str | None] = mapped_column(String(1024))
    google_canonical: Mapped[str | None] = mapped_column(String(8192))
    user_canonical: Mapped[str | None] = mapped_column(String(8192))
    result: Mapped[dict[str, object]] = mapped_column(JSONB)
