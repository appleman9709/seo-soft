"""Project-scoped crawl observations and durable per-request artifact intents."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    LargeBinary,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from seo_optimus_backend.identity.models import Base, ProjectChild


def scoped_fk(table: str, column: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["workspace_id", "project_id", column],
        [f"{table}.workspace_id", f"{table}.project_id", f"{table}.id"],
    )


class Run(ProjectChild, Base):
    __tablename__ = "crawl_runs"
    __table_args__ = (
        scoped_fk("jobs", "job_id"),
        scoped_fk("crawl_runs", "resumed_from_id"),
        UniqueConstraint("workspace_id", "project_id", "id"),
        UniqueConstraint("job_id"),
        CheckConstraint("bytes_received >= 0 AND omitted >= 0 AND errors >= 0"),
    )
    job_id: Mapped[UUID]
    resumed_from_id: Mapped[UUID | None]
    start_url: Mapped[str] = mapped_column(String(8192))
    hosts: Mapped[list[str]] = mapped_column(JSONB)
    source: Mapped[str] = mapped_column(String(16))
    mode: Mapped[str] = mapped_column(String(16))
    limits: Mapped[dict[str, object]] = mapped_column(JSONB)
    robots: Mapped[dict[str, object]] = mapped_column(JSONB, server_default="{}")
    bytes_received: Mapped[int] = mapped_column(server_default="0")
    omitted: Mapped[int] = mapped_column(server_default="0")
    errors: Mapped[int] = mapped_column(server_default="0")
    frontier_count: Mapped[int] = mapped_column(server_default="0")
    discovered: Mapped[int] = mapped_column(server_default="0")


class Frontier(ProjectChild, Base):
    __tablename__ = "crawl_frontier"
    __table_args__ = (
        scoped_fk("crawl_runs", "run_id"),
        UniqueConstraint("workspace_id", "project_id", "id"),
        UniqueConstraint("run_id", "kind", "url_hash"),
        CheckConstraint("state IN ('queued','done','blocked','failed','deferred')"),
        CheckConstraint("kind IN ('robots','sitemap','page')"),
        CheckConstraint("depth >= 0 AND attempts >= 0 AND redirects BETWEEN 0 AND 5"),
        Index("ix_crawl_frontier_ready", "run_id", "state", "kind", "available_at"),
    )
    run_id: Mapped[UUID]
    url: Mapped[str] = mapped_column(String(8192))
    url_hash: Mapped[str] = mapped_column(String(64))
    fetch_url: Mapped[str] = mapped_column(String(8192))
    origin: Mapped[str] = mapped_column(String(300))
    kind: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(16), server_default="queued")
    depth: Mapped[int]
    discovery: Mapped[str | None] = mapped_column(String(16))
    attempts: Mapped[int] = mapped_column(server_default="0")
    redirects: Mapped[int] = mapped_column(server_default="0")
    optional: Mapped[bool] = mapped_column(server_default="false")
    reason: Mapped[str | None] = mapped_column(String(64))
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status_code: Mapped[int | None]
    fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Artifact(ProjectChild, Base):
    __tablename__ = "crawl_artifacts"
    __table_args__ = (
        scoped_fk("crawl_frontier", "frontier_id"),
        UniqueConstraint("workspace_id", "project_id", "id"),
        UniqueConstraint("frontier_id", "attempt"),
        CheckConstraint("state IN ('prepared','sending','ready')"),
        CheckConstraint("octet_length(body) <= 2097152"),
    )
    frontier_id: Mapped[UUID]
    attempt: Mapped[int]
    state: Mapped[str] = mapped_column(String(16))
    ref: Mapped[dict[str, object]] = mapped_column(JSONB)
    body: Mapped[bytes | None] = mapped_column(LargeBinary)
    status_code: Mapped[int]
    content_type: Mapped[str] = mapped_column(String(128))
    headers: Mapped[dict[str, str]] = mapped_column(JSONB)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Page(ProjectChild, Base):
    __tablename__ = "pages"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "project_id"], ["projects.workspace_id", "projects.id"]
        ),
        UniqueConstraint("workspace_id", "project_id", "id"),
        UniqueConstraint("project_id", "url_hash"),
    )
    normalized_url: Mapped[str] = mapped_column(String(8192))
    original_url: Mapped[str] = mapped_column(String(8192))
    url_hash: Mapped[str] = mapped_column(String(64))


class Snapshot(ProjectChild, Base):
    __tablename__ = "page_snapshots"
    __table_args__ = (
        scoped_fk("crawl_runs", "run_id"),
        scoped_fk("pages", "page_id"),
        scoped_fk("crawl_artifacts", "artifact_id"),
        UniqueConstraint("workspace_id", "project_id", "id"),
        UniqueConstraint("run_id", "page_id"),
    )
    run_id: Mapped[UUID]
    page_id: Mapped[UUID]
    artifact_id: Mapped[UUID]
    observations: Mapped[dict[str, object]] = mapped_column(JSONB)


class Edge(ProjectChild, Base):
    __tablename__ = "link_edges"
    __table_args__ = (
        scoped_fk("crawl_runs", "run_id"),
        scoped_fk("pages", "source_page_id"),
        scoped_fk("pages", "target_page_id"),
        UniqueConstraint("run_id", "fingerprint"),
        CheckConstraint("occurrences > 0"),
    )
    run_id: Mapped[UUID]
    source_page_id: Mapped[UUID]
    target_page_id: Mapped[UUID | None]
    target_url: Mapped[str] = mapped_column(String(8192))
    anchor: Mapped[str] = mapped_column(String(500))
    placement: Mapped[str] = mapped_column(String(16))
    rel: Mapped[list[str]] = mapped_column(JSONB)
    fingerprint: Mapped[str] = mapped_column(String(64))
    occurrences: Mapped[int]


class HostSlot(Base):
    """No tenant data; only narrow definer functions can access this rate guard."""

    __tablename__ = "crawl_host_slots"
    hostname: Mapped[str] = mapped_column(String(253), primary_key=True)
    next_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    lease_until: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    token: Mapped[UUID]
