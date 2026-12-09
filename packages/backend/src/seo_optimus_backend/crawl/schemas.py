from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import Field, field_validator

from seo_optimus_backend.identity.schemas import Wire
from seo_optimus_backend.jobs.states import JobStatus


class Source(StrEnum):
    PUBLIC = "public"
    SYNTHETIC = "synthetic"


class Kind(StrEnum):
    ROBOTS = "robots"
    SITEMAP = "sitemap"
    PAGE = "page"


class State(StrEnum):
    QUEUED = "queued"
    DONE = "done"
    BLOCKED = "blocked"
    FAILED = "failed"
    DEFERRED = "deferred"


class StorageState(StrEnum):
    PREPARED = "prepared"
    SENDING = "sending"
    READY = "ready"


class Limits(Wire):
    max_urls: int = Field(default=5000, ge=1, le=50000, strict=True)
    max_depth: int = Field(default=20, ge=0, le=100, strict=True)
    max_bytes: int = Field(
        default=64 * 1024 * 1024, ge=1024, le=512 * 1024 * 1024, strict=True
    )
    max_documents: int = Field(default=100, ge=1, le=1000, strict=True)


class CrawlInput(Wire):
    schema_version: Literal[1] = 1
    type: Literal["crawl.html"] = "crawl.html"
    source: Source = Source.PUBLIC
    mode: Literal["full", "quick"] = "full"
    limits: Limits = Field(default_factory=Limits)
    resumed_from_id: UUID | None = None
    deadline_at: datetime | None = None

    @field_validator("deadline_at")
    @classmethod
    def aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.utcoffset() is None:
            raise ValueError("Timezone required")
        return value

    @property
    def synthetic(self) -> bool:
        return self.source == Source.SYNTHETIC

    @property
    def url_limit(self) -> int:
        return (
            min(self.limits.max_urls, 500)
            if self.mode == "quick"
            else self.limits.max_urls
        )


class CrawlOut(Wire):
    schema_version: Literal[1] = 1
    id: UUID
    job_id: UUID
    project_id: UUID
    source: Source
    synthetic: bool
    mode: Literal["full", "quick"]
    status: JobStatus
    resumed_from_id: UUID | None
    discovered: int
    fetched: int
    blocked: int
    failed: int
    deferred: int
    pending: int
    omitted: int
    bytes_received: int
    coverage: float | None
    limits: Limits
    error_code: str | None


class FrontierOut(Wire):
    id: UUID
    url: str
    kind: Kind
    state: State
    depth: int
    attempts: int
    reason: str | None
    status_code: int | None
    fetched_at: datetime | None


class SnapshotOut(Wire):
    id: UUID
    page_id: UUID
    crawl_run_id: UUID
    url: str
    status_code: int
    content_type: str
    fetched_at: datetime
    render_mode: Literal["raw"] = "raw"
    observations: dict[str, object]
    raw_artifact_id: UUID


class ResumeInput(Wire):
    limits: Limits
    deadline_at: datetime | None = None

    @field_validator("deadline_at")
    @classmethod
    def aware(cls, value: datetime | None) -> datetime | None:
        return CrawlInput.aware(value)


class RawLink(Wire):
    url: str
    expires_in: int = 300
