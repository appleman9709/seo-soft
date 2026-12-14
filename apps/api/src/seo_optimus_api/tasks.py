"""Small, scoped task API; no site mutation or external notifications."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import APIRouter, Response
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert

from seo_optimus_api.identity import Cursor, Limit, Match, Repo
from seo_optimus_api.jobs import Key
from seo_optimus_backend.audit.models import Issue
from seo_optimus_backend.audit.schemas import Priority
from seo_optimus_backend.identity.repository import AccessError
from seo_optimus_backend.identity.schemas import Page, Permission, Problem
from seo_optimus_backend.tasks.models import Comment, Task
from seo_optimus_backend.tasks.schemas import (
    CommentInput,
    CommentOut,
    Status,
    TaskCreate,
    TaskOut,
    TaskPatch,
)

router = APIRouter(
    prefix="/api/v1/projects/{project_id}/tasks",
    responses={code: {"model": Problem} for code in (401, 403, 404, 409, 422, 428)},
)


def output(task: Task, audit_id: UUID) -> TaskOut:
    return TaskOut(
        id=task.id,
        issue_id=task.issue_id,
        audit_id=audit_id,
        title=task.title,
        status=Status(task.status),
        priority=Priority(task.priority),
        assignee_id=task.assignee_id,
        created_by=task.created_by,
        version=task.version,
        created_at=task.created_at,
        updated_at=task.updated_at,
    )


def task_output(repo: Repo, task: Task) -> TaskOut:
    issue = repo.session.scalar(select(Issue).where(Issue.id == task.issue_id))
    if issue is None:
        raise AccessError()
    return output(task, issue.audit_id)


def get_task(
    repo: Repo, project_id: UUID, task_id: UUID, *, edit: bool = False
) -> Task:
    repo.project(project_id, Permission.EDIT if edit else Permission.READ)
    query = select(Task).where(Task.project_id == project_id, Task.id == task_id)
    if edit:
        query = query.with_for_update()
    task = repo.session.scalar(query)
    if task is None:
        raise AccessError()
    return task


@router.post("", response_model=TaskOut, status_code=201, operation_id="createSeoTask")
def create(
    project_id: UUID, data: TaskCreate, repo: Repo, response: Response
) -> TaskOut:
    project = repo.project(project_id, Permission.EDIT)
    issue = repo.session.scalar(
        select(Issue).where(Issue.project_id == project_id, Issue.id == data.issue_id)
    )
    if issue is None:
        raise AccessError()
    repo.session.execute(
        insert(Task)
        .values(
            id=uuid4(),
            workspace_id=project.workspace_id,
            project_id=project_id,
            issue_id=issue.id,
            title=issue.rule_id,
            status=Status.OPEN,
            priority=issue.priority,
            created_by=repo.actor,
            version=1,
        )
        .on_conflict_do_nothing(index_elements=["project_id", "issue_id"])
    )
    task = repo.session.scalar(
        select(Task).where(Task.project_id == project_id, Task.issue_id == issue.id)
    )
    assert task is not None
    response.headers["ETag"] = f'"{task.version}"'
    return output(task, issue.audit_id)


@router.get("", response_model=Page[TaskOut], operation_id="listSeoTasks")
def list_tasks(
    project_id: UUID,
    repo: Repo,
    limit: Limit = 50,
    cursor: Cursor = None,
    status: Status | None = None,
    issue_id: UUID | None = None,
) -> Page[TaskOut]:
    repo.project(project_id)
    query = (
        select(Task, Issue.audit_id)
        .join(Issue, Issue.id == Task.issue_id)
        .where(Task.project_id == project_id)
    )
    if cursor:
        query = query.where(Task.id > cursor)
    if status:
        query = query.where(Task.status == status)
    if issue_id:
        query = query.where(Task.issue_id == issue_id)
    rows = list(repo.session.execute(query.order_by(Task.id).limit(limit + 1)))
    return Page(
        items=[output(task, audit_id) for task, audit_id in rows[:limit]],
        next_cursor=rows[limit - 1][0].id if len(rows) > limit else None,
    )


@router.get("/{task_id}", response_model=TaskOut, operation_id="getSeoTask")
def read(project_id: UUID, task_id: UUID, repo: Repo, response: Response) -> TaskOut:
    task = get_task(repo, project_id, task_id)
    response.headers["ETag"] = f'"{task.version}"'
    return task_output(repo, task)


@router.patch("/{task_id}", response_model=TaskOut, operation_id="updateSeoTask")
def update(
    project_id: UUID,
    task_id: UUID,
    data: TaskPatch,
    repo: Repo,
    response: Response,
    match: Match = None,
) -> TaskOut:
    task = get_task(repo, project_id, task_id, edit=True)
    if match is None:
        raise AccessError("PRECONDITION_REQUIRED", 428)
    if match != f'"{task.version}"':
        raise AccessError("STALE_VERSION", 409)
    if data.assignee_id is not None:
        allowed = repo.session.scalar(
            text("SELECT public.task_assignee_allowed(:w,:p,:u)"),
            {"w": task.workspace_id, "p": project_id, "u": data.assignee_id},
        )
        if not allowed:
            raise AccessError("TASK_ASSIGNEE_INVALID", 422)
    task.status, task.assignee_id = data.status, data.assignee_id
    task.version += 1
    task.updated_at = datetime.now(UTC)
    repo.session.flush()
    response.headers["ETag"] = f'"{task.version}"'
    return task_output(repo, task)


@router.post(
    "/{task_id}/comments",
    response_model=CommentOut,
    status_code=201,
    operation_id="createTaskComment",
)
def comment(
    project_id: UUID,
    task_id: UUID,
    data: CommentInput,
    repo: Repo,
    idempotency_key: Key,
) -> CommentOut:
    task = get_task(repo, project_id, task_id, edit=True)
    repo.session.execute(
        insert(Comment)
        .values(
            id=uuid4(),
            workspace_id=task.workspace_id,
            project_id=project_id,
            task_id=task.id,
            author_id=repo.actor,
            idempotency_key=idempotency_key,
            body=data.body,
        )
        .on_conflict_do_nothing(index_elements=["project_id", "idempotency_key"])
    )
    row = repo.session.scalar(
        select(Comment).where(
            Comment.project_id == project_id, Comment.idempotency_key == idempotency_key
        )
    )
    assert row is not None
    if row.task_id != task.id or row.author_id != repo.actor or row.body != data.body:
        raise AccessError("IDEMPOTENCY_CONFLICT", 409)
    return CommentOut.model_validate(row, from_attributes=True)


@router.get(
    "/{task_id}/comments",
    response_model=Page[CommentOut],
    operation_id="listTaskComments",
)
def comments(
    project_id: UUID,
    task_id: UUID,
    repo: Repo,
    limit: Limit = 50,
    cursor: Cursor = None,
) -> Page[CommentOut]:
    task = get_task(repo, project_id, task_id)
    query = select(Comment).where(Comment.task_id == task.id)
    if cursor:
        query = query.where(Comment.id > cursor)
    rows = list(repo.session.scalars(query.order_by(Comment.id).limit(limit + 1)))
    return Page(
        items=[
            CommentOut.model_validate(row, from_attributes=True) for row in rows[:limit]
        ],
        next_cursor=rows[limit - 1].id if len(rows) > limit else None,
    )
