from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Index,
    LargeBinary,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from seo_optimus_backend.crawl.models import scoped_fk
from seo_optimus_backend.identity.models import Base, ProjectChild


class Enrichment(ProjectChild, Base):
    __tablename__ = "crawl_enrichments"
    __table_args__ = (
        scoped_fk("jobs", "job_id"),
        scoped_fk("crawl_runs", "crawl_run_id"),
        UniqueConstraint("workspace_id", "project_id", "id"),
        UniqueConstraint("job_id"),
        CheckConstraint("candidates >= 0 AND selected >= 0 AND selected <= candidates"),
    )
    job_id: Mapped[UUID]
    crawl_run_id: Mapped[UUID]
    source_complete: Mapped[bool]
    candidates: Mapped[int]
    selected: Mapped[int]


class Item(ProjectChild, Base):
    __tablename__ = "crawl_enrichment_items"
    __table_args__ = (
        scoped_fk("crawl_enrichments", "enrichment_id"),
        scoped_fk("page_snapshots", "source_snapshot_id"),
        UniqueConstraint("workspace_id", "project_id", "id"),
        UniqueConstraint("enrichment_id", "source_snapshot_id", "method"),
        CheckConstraint("method IN ('js','psi')"),
        CheckConstraint(
            "state IN ('queued','prepared','sending','succeeded',"
            "'partial','failed','deferred')"
        ),
        CheckConstraint("octet_length(body) <= 2097152"),
        Index("ix_enrichment_pending", "enrichment_id", "state"),
    )
    enrichment_id: Mapped[UUID]
    source_snapshot_id: Mapped[UUID]
    method: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(16))
    url: Mapped[str] = mapped_column(String(8192))
    template: Mapped[str] = mapped_column(String(128))
    reason: Mapped[str] = mapped_column(String(64))
    error_code: Mapped[str | None] = mapped_column(String(64))
    observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    result: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    ref: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    body: Mapped[bytes | None] = mapped_column(LargeBinary)
    outcome: Mapped[str | None] = mapped_column(String(16))
