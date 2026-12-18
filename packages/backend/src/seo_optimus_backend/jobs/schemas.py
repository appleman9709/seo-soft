"""Versioned, bounded job contracts; no arbitrary executable payloads."""

from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import Field, TypeAdapter, field_validator

from seo_optimus_backend.audit.flow_schemas import FlowInput
from seo_optimus_backend.audit.schemas import AuditInput
from seo_optimus_backend.crawl.schemas import CrawlInput
from seo_optimus_backend.enrichment.schemas import EnrichInput
from seo_optimus_backend.gsc.importer import GrantSyncInput, SyncInput
from seo_optimus_backend.gsc.inspection_schemas import InspectInput
from seo_optimus_backend.identity.schemas import Wire
from seo_optimus_backend.jobs.states import JobStatus as JobStatus
from seo_optimus_backend.usage.contracts import CostOut, ProviderRequest


class JobType(StrEnum):
    CHECKPOINT = "system.checkpoint"
    PROVIDER = "provider.fixture"
    CRAWL = "crawl.html"
    ENRICH = "crawl.enrich"
    AUDIT = "audit.rules"
    GSC = "gsc.fixture.sync"
    GSC_GRANT = "gsc.sync"
    GSC_INSPECT = "gsc.inspect"
    FLOW = "audit.flow"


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
    type: Literal[JobType.CHECKPOINT] = JobType.CHECKPOINT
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


class ProviderJobInput(Wire):
    schema_version: Literal[1] = 1
    type: Literal[JobType.PROVIDER]
    synthetic: Literal[True] = True
    quote_id: UUID
    request: ProviderRequest
    deadline_at: datetime | None = None

    @field_validator("deadline_at")
    @classmethod
    def aware(cls, value: datetime | None) -> datetime | None:
        return CheckpointInput.aware(value)

    @property
    def units(self) -> int:
        return self.request.units


JobInput = (
    CheckpointInput
    | ProviderJobInput
    | CrawlInput
    | EnrichInput
    | AuditInput
    | FlowInput
    | SyncInput
    | GrantSyncInput
    | InspectInput
)
job_input = TypeAdapter(JobInput)


class Progress(Wire):
    stage: Literal["checkpoint", "provider", "crawl", "enrichment", "rules", "gsc"] = (
        "checkpoint"
    )
    processed: int
    discovered: int
    elapsed_seconds: float
    eta_seconds: float | None = None


class JobOut(Wire):
    cost: CostOut | None = None
    schema_version: Literal[1] = 1
    id: UUID
    project_id: UUID
    type: JobType
    synthetic: bool = True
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
