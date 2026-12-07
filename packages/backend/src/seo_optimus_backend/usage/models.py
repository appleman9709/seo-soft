"""Tenant FK/RLS protected quotes, reservations, receipts and notifications."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from seo_optimus_backend.identity.models import Base, ProjectChild


def project_fk() -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["workspace_id", "project_id"], ["projects.workspace_id", "projects.id"]
    )


def job_fk() -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["workspace_id", "project_id", "job_id"],
        ["jobs.workspace_id", "jobs.project_id", "jobs.id"],
    )


class Quote(ProjectChild, Base):
    __tablename__ = "usage_quotes"
    __table_args__ = (
        project_fk(),
        ForeignKeyConstraint(
            ["workspace_id", "project_id", "consumed_by"],
            ["jobs.workspace_id", "jobs.project_id", "jobs.id"],
        ),
        UniqueConstraint("workspace_id", "project_id", "id"),
        CheckConstraint("estimate_high_usd >= 0"),
        CheckConstraint("mode='synthetic'"),
    )
    request: Mapped[dict[str, object]] = mapped_column(JSONB)
    request_hash: Mapped[str] = mapped_column(String(64))
    rate_card: Mapped[dict[str, object]] = mapped_column(JSONB)
    mode: Mapped[str] = mapped_column(String(16))
    estimate_high_usd: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    month_utc: Mapped[date]
    consumed_by: Mapped[UUID | None]


class Reservation(ProjectChild, Base):
    __tablename__ = "usage_reservations"
    __table_args__ = (
        job_fk(),
        ForeignKeyConstraint(
            ["workspace_id", "project_id", "quote_id"],
            ["usage_quotes.workspace_id", "usage_quotes.project_id", "usage_quotes.id"],
        ),
        UniqueConstraint("job_id"),
        UniqueConstraint("quote_id"),
        CheckConstraint(
            "reserved_usd >= 0 AND (actual_usd IS NULL OR actual_usd >= 0)"
        ),
        CheckConstraint("status IN ('reserved','unknown','settled','released')"),
        CheckConstraint("mode='synthetic'"),
        Index("ix_usage_exposure", "workspace_id", "mode", "status", "month_utc"),
    )
    job_id: Mapped[UUID]
    quote_id: Mapped[UUID]
    month_utc: Mapped[date]
    mode: Mapped[str] = mapped_column(String(16))
    reserved_usd: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    actual_usd: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    status: Mapped[str] = mapped_column(String(16))


class Ledger(ProjectChild, Base):
    __tablename__ = "usage_ledger"
    __table_args__ = (
        job_fk(),
        UniqueConstraint("job_id"),
        UniqueConstraint("project_id", "provider", "receipt_key"),
        CheckConstraint("actual_usd IS NULL OR actual_usd >= 0"),
        CheckConstraint("mode='synthetic'"),
        CheckConstraint("state IN ('reserved','unknown','settled','released')"),
    )
    job_id: Mapped[UUID]
    provider: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(80))
    mode: Mapped[str] = mapped_column(String(16))
    month_utc: Mapped[date]
    receipt_key: Mapped[str | None] = mapped_column(String(128))
    rate_version: Mapped[str] = mapped_column(String(80))
    state: Mapped[str] = mapped_column(String(16))
    actual_usd: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    units: Mapped[int] = mapped_column(server_default="0")


class ProviderCall(ProjectChild, Base):
    __tablename__ = "provider_calls"
    __table_args__ = (
        job_fk(),
        UniqueConstraint("job_id"),
        CheckConstraint("status IN ('prepared','unknown','rejected','settled')"),
    )
    job_id: Mapped[UUID]
    status: Mapped[str] = mapped_column(String(16))
    attempts: Mapped[int] = mapped_column(server_default="1")
    reconcile_attempts: Mapped[int] = mapped_column(server_default="0")
    refreshed: Mapped[bool] = mapped_column(server_default="false")
    receipt_key: Mapped[str | None] = mapped_column(String(128))
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class FixtureReceipt(ProjectChild, Base):
    """Explicit mock provider state, committed separately from gateway receipt."""

    __tablename__ = "provider_fixture_receipts"
    __table_args__ = (project_fk(), UniqueConstraint("project_id", "client_reference"))
    client_reference: Mapped[UUID]
    attempts: Mapped[int]
    observation: Mapped[dict[str, object]] = mapped_column(JSONB)


class Notice(ProjectChild, Base):
    __tablename__ = "usage_notices"
    __table_args__ = (
        project_fk(),
        UniqueConstraint("project_id", "month_utc", "mode", "scope_kind", "threshold"),
        CheckConstraint("threshold IN (80,100)"),
        CheckConstraint("scope_kind IN ('workspace','project') AND mode='synthetic'"),
    )
    scope_kind: Mapped[str] = mapped_column(String(16))
    month_utc: Mapped[date]
    mode: Mapped[str] = mapped_column(String(16))
    threshold: Mapped[int]
