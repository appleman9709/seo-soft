from datetime import datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from seo_optimus_backend.identity.schemas import Wire


class InspectInput(Wire):
    schema_version: Literal[1] = 1
    type: Literal["gsc.inspect"] = "gsc.inspect"
    synthetic: Literal[False] = False
    deadline_at: None = None
    integration_id: UUID
    page_ids: list[UUID] = Field(min_length=1, max_length=100)
    critical: list[UUID] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def ordered(self) -> Self:
        priority = set(self.critical)
        if len(set(self.page_ids)) != len(self.page_ids) or not priority.issubset(
            self.page_ids
        ):
            raise ValueError("Expected distinct pages and matching critical IDs")
        self.page_ids.sort(key=lambda page: page not in priority)
        return self

    @property
    def units(self) -> int:
        return len(self.page_ids)


class Candidate(Wire):
    page_id: UUID
    url: str


class Candidates(Wire):
    items: list[Candidate]
    next_cursor: UUID | None


class InspectionView(Candidate):
    status: Literal["observed", "unknown", "deferred", "already_reserved", "error"]
    inspected_at: datetime | None
    verdict: str | None
    coverage_state: str | None
    google_canonical: str | None
    user_canonical: str | None
    last_crawl_time: str | None
    error_code: str | None


class InspectionResults(Wire):
    job_id: UUID
    items: list[InspectionView]
