"""Versioned, bounded job contracts; no arbitrary executable payloads."""

from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import Field, field_validator

from seo_optimus_backend.identity.schemas import Wire


class JobType(StrEnum):
    CHECKPOINT = "system.checkpoint"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    RETRY_WAIT = "retry_wait"
    SUCCEEDED = "succeeded"
    PARTIAL = "partial"
    FAILED = "failed"
    CANCELED = "canceled"


TERMINAL = frozenset(
    {JobStatus.SUCCEEDED, JobStatus.PARTIAL, JobStatus.FAILED, JobStatus.CANCELED}
)


class EventType(StrEnum):
    QUEUED = "job.queued"
    STARTED = "job.started"
    PROGRESS = "job.progress"
    CANCEL_REQUESTED = "job.cancel_requested"
    RETRY_WAIT = "job.retry_wait"
    FINISHED = "job.finished"


class CheckpointInput(Wire):
    schema_version: Literal[1] = 1
    type: JobType = JobType.CHECKPOINT
    synthetic: Literal[True] = True
    units: int = Field(default=100, ge=1, le=10000, strict=True)
    batch_size: int = Field(default=100, ge=1, le=100, strict=True)
    deadline_at: datetime | None = None

    @field_validator("deadline_at")
    @classmethod
    def aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.utcoffset() is None:
            raise ValueError("Timezone required")
        return value


class Progress(Wire):
    stage: Literal["checkpoint"] = "checkpoint"
    processed: int
    discovered: int
    elapsed_seconds: float
    eta_seconds: float | None = None


class JobOut(Wire):
    schema_version: Literal[1] = 1
    id: UUID
    project_id: UUID
    type: JobType
    synthetic: Literal[True] = True
    status: JobStatus
    progress: Progress
    cancel_requested: bool
    error_code: str | None
    retry_of: UUID | None
    result_ref: dict[str, int | str] | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    heartbeat_at: datetime | None
    deadline_at: datetime | None


class EventOut(Wire):
    seq: int
    event_type: EventType
    payload: dict[str, int | str | bool]
    created_at: datetime


class EventPage(Wire):
    items: list[EventOut]
    next_cursor: int | None


class ScheduleInput(Wire):
    job: CheckpointInput
    interval_seconds: int = Field(ge=60, le=2678400, strict=True)
    next_run_at: datetime
    timezone: str = Field(default="UTC", max_length=64)
    enabled: bool = Field(default=False, strict=True)

    @field_validator("next_run_at")
    @classmethod
    def aware(cls, value: datetime) -> datetime:
        if value.utcoffset() is None:
            raise ValueError("Timezone required")
        return value

    @field_validator("timezone")
    @classmethod
    def zone(cls, value: str) -> str:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Invalid timezone") from None
        return value


class ScheduleOut(ScheduleInput):
    id: UUID
    version: int
