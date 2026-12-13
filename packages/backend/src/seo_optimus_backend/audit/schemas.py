from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import field_validator

from seo_optimus_backend.crawl.schemas import CrawlInput
from seo_optimus_backend.identity.schemas import Wire
from seo_optimus_backend.jobs.states import JobStatus


class Result(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    UNKNOWN = "unknown"
    NA = "not_applicable"


class Severity(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


class Priority(StrEnum):
    P0 = "P0"
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"


class AuditInput(Wire):
    schema_version: Literal[1] = 1
    type: Literal["audit.rules"] = "audit.rules"
    crawl_run_id: UUID
    enrichment_id: UUID | None = None
    resumed_from_id: UUID | None = None
    deadline_at: datetime | None = None

    @field_validator("deadline_at")
    @classmethod
    def aware(cls, value: datetime | None) -> datetime | None:
        return CrawlInput.aware(value)

    @property
    def synthetic(self) -> bool:
        return True  # T08 admission accepts only the closed synthetic source.


class AuditResume(Wire):
    deadline_at: datetime | None = None

    @field_validator("deadline_at")
    @classmethod
    def aware(cls, value: datetime | None) -> datetime | None:
        return CrawlInput.aware(value)


class Coverage(Wire):
    subjects: int
    processed: int
    expected: int
    evaluated: int
    passed: int
    failed: int
    unknown: int
    not_applicable: int
    ratio: float | None
    source_complete: bool
    complete: bool
    reasons: list[str]
    scope: Literal["discovered_urls"] = "discovered_urls"


class AuditOut(Wire):
    schema_version: Literal[1] = 1
    id: UUID
    project_id: UUID
    crawl_run_id: UUID
    enrichment_id: UUID | None
    resumed_from_id: UUID | None
    registry_version: str
    source: Literal["synthetic"] = "synthetic"
    mode: Literal["full", "quick"]
    status: JobStatus
    coverage: Coverage
    issues: int
    error_code: str | None
    created_at: datetime


class RuleOut(Wire):
    id: str
    version: str
    required: bool
    severity: Severity
    fields: list[str]
    expected: str
    recommendation: str


class FindingOut(Wire):
    id: UUID
    fingerprint: str
    rule_id: str
    rule_version: str
    url: str
    result: Result
    reason: str
    severity: Severity
    confidence: float | None
    evidence: list[dict[str, object]]
    recommendation: str
    observed_at: datetime | None
    evaluated_at: datetime


class IssueOut(Wire):
    id: UUID
    rule_id: str
    rule_version: str
    fingerprint: str
    severity: Severity
    priority: Priority
    score: int
    confidence: float
    affected_count: int
    components: dict[str, object]
    recommendation: str
    evidence: list[dict[str, object]]


class Change(StrEnum):
    INTRODUCED = "introduced"
    RESOLVED = "resolved"
    PERSISTING = "persisting"
    UNCHANGED = "unchanged"
    INCONCLUSIVE = "inconclusive"


class ComparisonItem(Wire):
    fingerprint: str
    rule_id: str
    url: str
    before: Result | None
    after: Result | None
    change: Change
    reason: str
    before_finding_id: UUID | None
    after_finding_id: UUID | None


class ComparisonOut(Wire):
    baseline_id: UUID
    current_id: UUID
    comparable: bool
    reasons: list[str]
    items: list[ComparisonItem]
    next_cursor: str | None
