"""Jobs and children use composite tenant FKs and forced RLS."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from seo_optimus_backend.identity.models import Base, ProjectChild

STATES = (
    "status IN ('queued','running','retry_wait',"
    "'succeeded','partial','failed','canceled')"
)


class Job(ProjectChild, Base):
    __tablename__ = "jobs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "project_id"], ["projects.workspace_id", "projects.id"]
        ),
        ForeignKeyConstraint(
            ["workspace_id", "project_id", "retry_of"],
            ["jobs.workspace_id", "jobs.project_id", "jobs.id"],
        ),
        UniqueConstraint("workspace_id", "project_id", "id"),
        UniqueConstraint("project_id", "idempotency_key"),
        CheckConstraint(STATES),
        CheckConstraint("processed >= 0 AND event_seq >= 0 AND recoveries >= 0"),
        Index("ix_jobs_recovery", "status", "available_at"),
    )
    type: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))
    payload: Mapped[dict[str, object]] = mapped_column(JSONB)
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    request_id: Mapped[UUID]
    idempotency_key: Mapped[UUID]
    request_hash: Mapped[str] = mapped_column(String(64))
    retry_of: Mapped[UUID | None]
    processed: Mapped[int] = mapped_column(server_default="0")
    event_seq: Mapped[int] = mapped_column(server_default="0")
    recoveries: Mapped[int] = mapped_column(server_default="0")
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_requested: Mapped[bool] = mapped_column(server_default="false")
    provider_outcome_unknown: Mapped[bool] = mapped_column(server_default="false")
    error_code: Mapped[str | None] = mapped_column(String(64))
    result_ref: Mapped[dict[str, int | str] | None] = mapped_column(JSONB)


def job_fk() -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["workspace_id", "project_id", "job_id"],
        ["jobs.workspace_id", "jobs.project_id", "jobs.id"],
    )


class JobStep(ProjectChild, Base):
    __tablename__ = "job_steps"
    __table_args__ = (
        job_fk(),
        UniqueConstraint("job_id", "step_key"),
        CheckConstraint(STATES),
    )
    job_id: Mapped[UUID]
    step_key: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))
    attempts: Mapped[int] = mapped_column(server_default="1")
    lease_token: Mapped[UUID | None]
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    input_hash: Mapped[str] = mapped_column(String(64))
    error_code: Mapped[str | None] = mapped_column(String(64))


class JobEvent(ProjectChild, Base):
    __tablename__ = "job_events"
    __table_args__ = (job_fk(), UniqueConstraint("job_id", "seq"))
    job_id: Mapped[UUID]
    seq: Mapped[int]
    event_type: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, int | str | bool]] = mapped_column(JSONB)


class Outbox(ProjectChild, Base):
    __tablename__ = "outbox"
    __table_args__ = (
        job_fk(),
        Index("ix_outbox_unpublished", "published_at", "created_at"),
    )
    job_id: Mapped[UUID]
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(server_default="0")


class Schedule(ProjectChild, Base):
    __tablename__ = "schedules"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "project_id"], ["projects.workspace_id", "projects.id"]
        ),
        CheckConstraint("interval_seconds BETWEEN 60 AND 2678400"),
        Index("ix_schedules_due", "enabled", "next_run_at"),
    )
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    job: Mapped[dict[str, object]] = mapped_column(JSONB)
    interval_seconds: Mapped[int]
    timezone: Mapped[str] = mapped_column(String(64))
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    enabled: Mapped[bool] = mapped_column(server_default="false")
    version: Mapped[int] = mapped_column(server_default="1")
