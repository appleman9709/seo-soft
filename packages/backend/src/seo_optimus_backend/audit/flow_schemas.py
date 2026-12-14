"""Coordinated fixture audit: no external paid integration is admitted."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field, field_validator

from seo_optimus_backend.crawl.schemas import CrawlInput
from seo_optimus_backend.crawl.schemas import Limits as CrawlLimits
from seo_optimus_backend.enrichment.schemas import Limits as EnrichmentLimits
from seo_optimus_backend.identity.schemas import Wire


class FlowInput(Wire):
    schema_version: Literal[1] = 1
    type: Literal["audit.flow"] = "audit.flow"
    synthetic: Literal[True] = True
    mode: Literal["full", "quick"] = "full"
    crawl_limits: CrawlLimits = Field(default_factory=CrawlLimits)
    enrichment_limits: EnrichmentLimits = Field(default_factory=EnrichmentLimits)
    strategy: Literal["mobile", "desktop"] = "mobile"
    resumed_from_id: UUID | None = None
    retest_issue_id: UUID | None = None
    deadline_at: datetime | None = None

    @field_validator("deadline_at")
    @classmethod
    def aware(cls, value: datetime | None) -> datetime | None:
        return CrawlInput.aware(value)


class FlowQuote(Wire):
    synthetic: Literal[True] = True
    mode: Literal["full", "quick"]
    max_html_urls: int
    max_js_pages: int
    max_psi_samples: int
    deadline_at: datetime | None
    estimated_cost: None = None
    paid_provider_enabled: Literal[False] = False
    description: Literal["fixture_only_unbilled"] = "fixture_only_unbilled"
