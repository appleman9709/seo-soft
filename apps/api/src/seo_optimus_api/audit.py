from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response
from sqlalchemy import Select, select

from seo_optimus_api.identity import Cursor, Limit, Repo
from seo_optimus_api.jobs import Key, accepted
from seo_optimus_backend.audit.export import issue_csv
from seo_optimus_backend.audit.models import Audit, Finding, Issue
from seo_optimus_backend.audit.schemas import (
    AuditInput,
    AuditOut,
    AuditResume,
    ComparisonOut,
    FindingOut,
    IssueOut,
    Priority,
    Result,
    RuleOut,
    Severity,
)
from seo_optimus_backend.audit.service import (
    compare,
    finding_output,
    get_audit,
    issue_output,
    output,
)
from seo_optimus_backend.identity.repository import AccessError
from seo_optimus_backend.identity.schemas import Page, Problem
from seo_optimus_backend.jobs.models import Job
from seo_optimus_backend.jobs.schemas import JobOut
from seo_optimus_backend.jobs.service import submit
from seo_optimus_backend.tasks.models import Task
from seo_optimus_backend.tasks.schemas import Status as TaskStatus

router = APIRouter(
    prefix="/api/v1/projects/{project_id}",
    responses={
        code: {"model": Problem} for code in (401, 403, 404, 409, 422, 429, 503)
    },
)
RuleFilter = Annotated[str | None, Query(max_length=64, pattern=r"^[a-z]+\.[a-z]+$")]
URLFilter = Annotated[str | None, Query(min_length=1, max_length=2048)]


def issue_query(
    run_id: UUID,
    cursor: UUID | None,
    severity: Severity | None,
    priority: Priority | None,
    rule_id: str | None,
    url: str | None,
    task_status: TaskStatus | None,
) -> Select[Issue]:
    query = select(Issue).where(Issue.audit_id == run_id)
    if cursor:
        query = query.where(Issue.id > cursor)
    if severity:
        query = query.where(Issue.severity == severity)
    if priority:
        query = query.where(Issue.priority == priority)
    if rule_id:
        query = query.where(Issue.rule_id == rule_id)
    if url:
        query = query.where(
            select(Finding.id)
            .where(
                Finding.audit_id == Issue.audit_id,
                Finding.rule_id == Issue.rule_id,
                Finding.result == Result.FAIL,
                Finding.url == url,
            )
            .exists()
        )
    if task_status:
        query = query.where(
            select(Task.id)
            .where(
                Task.issue_id == Issue.id,
                Task.project_id == Issue.project_id,
                Task.status == task_status,
            )
            .exists()
        )
    return query


@router.post(
    "/audits", response_model=JobOut, status_code=202, operation_id="createAudit"
)
def create(
    project_id: UUID,
    data: AuditInput,
    repo: Repo,
    response: Response,
    idempotency_key: Key,
) -> JobOut:
    return accepted(response, submit(repo, project_id, data, idempotency_key), repo)


@router.get("/audits", response_model=Page[AuditOut], operation_id="listAudits")
def history(
    project_id: UUID, repo: Repo, limit: Limit = 50, cursor: Cursor = None
) -> Page[AuditOut]:
    repo.project(project_id)
    query = select(Audit).where(Audit.project_id == project_id)
    if cursor:
        query = query.where(Audit.id > cursor)
    rows = list(repo.session.scalars(query.order_by(Audit.id).limit(limit + 1)))
    return Page(
        items=[output(repo, row) for row in rows[:limit]],
        next_cursor=rows[limit - 1].id if len(rows) > limit else None,
    )


@router.get("/audits/{audit_id}", response_model=AuditOut, operation_id="getAudit")
def read(project_id: UUID, audit_id: UUID, repo: Repo) -> AuditOut:
    return output(repo, get_audit(repo, project_id, audit_id))


@router.get(
    "/audits/{audit_id}/rules", response_model=list[RuleOut], operation_id="auditRules"
)
def registry(project_id: UUID, audit_id: UUID, repo: Repo) -> list[RuleOut]:
    return [
        RuleOut.model_validate(r)
        for r in get_audit(repo, project_id, audit_id).rules_snapshot
    ]


@router.post(
    "/audits/{audit_id}/resume",
    response_model=JobOut,
    status_code=202,
    operation_id="resumeAudit",
)
def resume(
    project_id: UUID,
    audit_id: UUID,
    data: AuditResume,
    repo: Repo,
    response: Response,
    idempotency_key: Key,
) -> JobOut:
    run = get_audit(repo, project_id, audit_id)
    job = repo.session.get(Job, run.job_id)
    assert job is not None
    original = AuditInput.model_validate(job.payload)
    request = original.model_copy(
        update={"resumed_from_id": run.id, "deadline_at": data.deadline_at}
    )
    return accepted(response, submit(repo, project_id, request, idempotency_key), repo)


@router.get(
    "/audits/{audit_id}/findings",
    response_model=Page[FindingOut],
    operation_id="auditFindings",
)
def findings(
    project_id: UUID,
    audit_id: UUID,
    repo: Repo,
    limit: Limit = 50,
    cursor: Cursor = None,
    result: Result | None = None,
    rule_id: RuleFilter = None,
    severity: Severity | None = None,
) -> Page[FindingOut]:
    run = get_audit(repo, project_id, audit_id)
    query = select(Finding).where(Finding.audit_id == run.id)
    if cursor:
        query = query.where(Finding.id > cursor)
    if result:
        query = query.where(Finding.result == result)
    if rule_id:
        query = query.where(Finding.rule_id == rule_id)
    if severity:
        query = query.where(Finding.severity == severity)
    rows = list(repo.session.scalars(query.order_by(Finding.id).limit(limit + 1)))
    return Page(
        items=[finding_output(row) for row in rows[:limit]],
        next_cursor=rows[limit - 1].id if len(rows) > limit else None,
    )


@router.get(
    "/audits/{audit_id}/issues",
    response_model=Page[IssueOut],
    operation_id="auditIssues",
)
def issues(
    project_id: UUID,
    audit_id: UUID,
    repo: Repo,
    limit: Limit = 50,
    cursor: Cursor = None,
    severity: Severity | None = None,
    priority: Priority | None = None,
    rule_id: RuleFilter = None,
    url: URLFilter = None,
    task_status: TaskStatus | None = None,
) -> Page[IssueOut]:
    run = get_audit(repo, project_id, audit_id)
    query = issue_query(run.id, cursor, severity, priority, rule_id, url, task_status)
    rows = list(repo.session.scalars(query.order_by(Issue.id).limit(limit + 1)))
    return Page(
        items=[issue_output(repo, row) for row in rows[:limit]],
        next_cursor=rows[limit - 1].id if len(rows) > limit else None,
    )


@router.get(
    "/audits/{audit_id}/issues/{issue_id}",
    response_model=IssueOut,
    operation_id="getAuditIssue",
)
def issue(project_id: UUID, audit_id: UUID, issue_id: UUID, repo: Repo) -> IssueOut:
    run = get_audit(repo, project_id, audit_id)
    row = repo.session.scalar(
        select(Issue).where(Issue.audit_id == run.id, Issue.id == issue_id)
    )
    if row is None:
        raise AccessError()
    return issue_output(repo, row)


@router.get(
    "/audits/{audit_id}/export",
    response_class=Response,
    operation_id="exportAuditIssues",
    responses={
        200: {
            "content": {"text/csv": {"schema": {"type": "string"}}},
            "headers": {
                "X-Next-Cursor": {"schema": {"type": "string", "format": "uuid"}}
            },
        }
    },
)
def export_issues(
    project_id: UUID,
    audit_id: UUID,
    repo: Repo,
    limit: Limit = 50,
    cursor: Cursor = None,
    severity: Severity | None = None,
    priority: Priority | None = None,
    rule_id: RuleFilter = None,
    url: URLFilter = None,
    task_status: TaskStatus | None = None,
) -> Response:
    """Export one bounded page; cursor points to the next page if present."""
    run = get_audit(repo, project_id, audit_id)
    query = issue_query(run.id, cursor, severity, priority, rule_id, url, task_status)
    rows = list(repo.session.scalars(query.order_by(Issue.id).limit(limit + 1)))
    headers = {
        "Content-Disposition": 'attachment; filename="audit-issues.csv"',
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    }
    if len(rows) > limit:
        headers["X-Next-Cursor"] = str(rows[limit - 1].id)
    return Response(issue_csv(rows[:limit]), media_type="text/csv", headers=headers)


@router.get(
    "/audits/{audit_id}/compare/{baseline_id}",
    response_model=ComparisonOut,
    operation_id="compareAudits",
)
def comparison(
    project_id: UUID,
    audit_id: UUID,
    baseline_id: UUID,
    repo: Repo,
    limit: Limit = 50,
    cursor: Annotated[str | None, Query(pattern=r"^[0-9a-f]{64}$")] = None,
) -> ComparisonOut:
    current = get_audit(repo, project_id, audit_id)
    baseline = get_audit(repo, project_id, baseline_id)
    return compare(repo, current, baseline, limit, cursor)
