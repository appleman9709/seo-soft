from datetime import datetime
from enum import StrEnum
from typing import Annotated
from uuid import UUID

from pydantic import Field

from seo_optimus_backend.audit.schemas import Priority
from seo_optimus_backend.identity.schemas import Wire

Text = Annotated[str, Field(min_length=1, max_length=4000, pattern=r"\S", strict=True)]


class Status(StrEnum):
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    DONE = "done"


class TaskCreate(Wire):
    issue_id: UUID


class TaskPatch(Wire):
    status: Status
    assignee_id: UUID | None


class TaskOut(Wire):
    id: UUID
    issue_id: UUID
    audit_id: UUID
    title: str
    status: Status
    priority: Priority
    assignee_id: UUID | None
    created_by: UUID
    version: int
    created_at: datetime
    updated_at: datetime


class CommentInput(Wire):
    body: Text


class CommentOut(Wire):
    id: UUID
    task_id: UUID
    author_id: UUID
    body: str
    created_at: datetime
