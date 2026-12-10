from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import Field, field_validator

from seo_optimus_backend.crawl.schemas import CrawlInput
from seo_optimus_backend.identity.schemas import Wire
from seo_optimus_backend.jobs.states import JobStatus


class Method(StrEnum):
    JS = "js"
    PSI = "psi"


class State(StrEnum):
    QUEUED = "queued"
    PREPARED = "prepared"
    SENDING = "sending"
    SUCCEEDED = "succeeded"
    PARTIAL = "partial"
    FAILED = "failed"
    DEFERRED = "deferred"


TERMINAL_ITEMS = frozenset(
    {State.SUCCEEDED, State.PARTIAL, State.FAILED, State.DEFERRED}
)


class Limits(Wire):
    max_js_pages: int = Field(default=100, ge=0, le=200, strict=True)
    max_psi_samples: int = Field(default=20, ge=0, le=50, strict=True)
    page_timeout_ms: int = Field(default=5000, ge=500, le=10000, strict=True)
    settle_ms: int = Field(default=300, ge=0, le=1000, strict=True)


class EnrichInput(Wire):
    schema_version: Literal[1] = 1
    type: Literal["crawl.enrich"] = "crawl.enrich"
    crawl_run_id: UUID
    limits: Limits = Field(default_factory=Limits)
    strategy: Literal["mobile", "desktop"] = "mobile"
    deadline_at: datetime | None = None

    @field_validator("deadline_at")
    @classmethod
    def aware(cls, value: datetime | None) -> datetime | None:
        return CrawlInput.aware(value)

    @property
    def synthetic(self) -> bool:
        # Only the server's closed synthetic crawl registry is admitted in T07.
        return True


class EnrichOut(Wire):
    schema_version: Literal[1] = 1
    id: UUID
    project_id: UUID
    crawl_run_id: UUID
    synthetic: Literal[True] = True
    sampled: Literal[True] = True
    selection_version: Literal["t07-v1"] = "t07-v1"
    status: JobStatus
    source_complete: bool
    candidates: int
    selected: int
    processed: int
    succeeded: int
    partial: int
    failed: int
    deferred: int
    limits: Limits
    strategy: Literal["mobile", "desktop"]
    error_code: str | None


class ItemOut(Wire):
    id: UUID
    source_snapshot_id: UUID
    method: Method
    state: State
    url: str
    template: str
    reason: str
    error_code: str | None
    observed_at: datetime | None
    result: dict[str, object] | None
    raw_available: bool
