from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, Index, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from seo_optimus_backend.crawl.models import scoped_fk
from seo_optimus_backend.identity.models import Base, ProjectChild


class Audit(ProjectChild, Base):
    __tablename__ = "audit_runs"
    __table_args__ = (
        scoped_fk("jobs", "job_id"),
        scoped_fk("crawl_runs", "crawl_run_id"),
        scoped_fk("crawl_enrichments", "enrichment_id"),
        scoped_fk("audit_runs", "resumed_from_id"),
        UniqueConstraint("workspace_id", "project_id", "id"),
        UniqueConstraint("job_id"),
        CheckConstraint("subjects >= 1 AND expected >= 1"),
    )
    job_id: Mapped[UUID]
    crawl_run_id: Mapped[UUID]
    enrichment_id: Mapped[UUID | None]
    resumed_from_id: Mapped[UUID | None]
    registry_version: Mapped[str] = mapped_column(String(64))
    mode: Mapped[str] = mapped_column(String(16))
    source_complete: Mapped[bool]
    subjects: Mapped[int]
    expected: Mapped[int]
    rules_snapshot: Mapped[list[dict[str, object]]] = mapped_column(JSONB)


class Finding(ProjectChild, Base):
    __tablename__ = "audit_findings"
    __table_args__ = (
        scoped_fk("audit_runs", "audit_id"),
        scoped_fk("crawl_frontier", "frontier_id"),
        scoped_fk("page_snapshots", "snapshot_id"),
        scoped_fk("crawl_enrichment_items", "enrichment_item_id"),
        UniqueConstraint("workspace_id", "project_id", "id"),
        UniqueConstraint("audit_id", "fingerprint"),
        CheckConstraint("result IN ('pass','fail','unknown','not_applicable')"),
        CheckConstraint("confidence BETWEEN 0 AND 1"),
        Index("ix_audit_findings_rule_result", "audit_id", "rule_id", "result"),
    )
    audit_id: Mapped[UUID]
    frontier_id: Mapped[UUID | None]
    snapshot_id: Mapped[UUID | None]
    enrichment_item_id: Mapped[UUID | None]
    fingerprint: Mapped[str] = mapped_column(String(64))
    rule_id: Mapped[str] = mapped_column(String(64))
    rule_version: Mapped[str] = mapped_column(String(32))
    url: Mapped[str] = mapped_column(String(8192))
    result: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str] = mapped_column(String(64))
    severity: Mapped[str] = mapped_column(String(16))
    confidence: Mapped[float | None]
    evidence: Mapped[list[dict[str, object]]] = mapped_column(JSONB)
    recommendation: Mapped[str] = mapped_column(String(2000))
    observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Issue(ProjectChild, Base):
    __tablename__ = "audit_issues"
    __table_args__ = (
        scoped_fk("audit_runs", "audit_id"),
        scoped_fk("audit_findings", "finding_id"),
        UniqueConstraint("workspace_id", "project_id", "id"),
        UniqueConstraint("audit_id", "fingerprint"),
        CheckConstraint("score BETWEEN 0 AND 100 AND confidence BETWEEN 0 AND 1"),
        CheckConstraint("affected_count > 0"),
        CheckConstraint("priority IN ('P0','P1','P2','P3')"),
        Index("ix_audit_issues_priority", "audit_id", "severity", "priority"),
    )
    audit_id: Mapped[UUID]
    finding_id: Mapped[UUID]
    rule_id: Mapped[str] = mapped_column(String(64))
    rule_version: Mapped[str] = mapped_column(String(32))
    fingerprint: Mapped[str] = mapped_column(String(64))
    severity: Mapped[str] = mapped_column(String(16))
    priority: Mapped[str] = mapped_column(String(4))
    score: Mapped[int]
    confidence: Mapped[float]
    affected_count: Mapped[int]
    components: Mapped[dict[str, object]] = mapped_column(JSONB)
