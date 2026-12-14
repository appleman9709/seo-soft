from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from seo_optimus_backend.crawl.models import scoped_fk
from seo_optimus_backend.identity.models import Base, ProjectChild


class Task(ProjectChild, Base):
    __tablename__ = "seo_tasks"
    __table_args__ = (
        scoped_fk("audit_issues", "issue_id"),
        UniqueConstraint("workspace_id", "project_id", "id"),
        UniqueConstraint("project_id", "issue_id"),
        CheckConstraint("status IN ('open','in_progress','done')"),
        CheckConstraint("priority IN ('P0','P1','P2','P3')"),
        CheckConstraint("version > 0"),
        Index("ix_seo_tasks_project_status", "project_id", "status"),
    )
    issue_id: Mapped[UUID]
    title: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(16), server_default="open")
    priority: Mapped[str] = mapped_column(String(4))
    assignee_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    created_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    version: Mapped[int] = mapped_column(server_default="1")


class Comment(ProjectChild, Base):
    __tablename__ = "task_comments"
    __table_args__ = (
        scoped_fk("seo_tasks", "task_id"),
        UniqueConstraint("workspace_id", "project_id", "id"),
        UniqueConstraint("project_id", "idempotency_key"),
        CheckConstraint("length(body) BETWEEN 1 AND 4000"),
        Index("ix_task_comments_task", "task_id", "id"),
    )
    task_id: Mapped[UUID]
    author_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    idempotency_key: Mapped[UUID]
    body: Mapped[str] = mapped_column(String(4000))
