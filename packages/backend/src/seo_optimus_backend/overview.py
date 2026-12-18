"""Project overview. Saved snapshots only; never aggregate across sources."""

from datetime import date, datetime, timedelta
from typing import Literal, Self
from uuid import UUID

from pydantic import model_validator
from sqlalchemy import and_, func, or_, select

from seo_optimus_backend.audit.models import Audit, Issue
from seo_optimus_backend.audit.schemas import Coverage
from seo_optimus_backend.audit.service import coverage
from seo_optimus_backend.crawl.models import Run
from seo_optimus_backend.crawl.schemas import Source
from seo_optimus_backend.crawl.service import output as crawl_output
from seo_optimus_backend.gsc.importer import Grain
from seo_optimus_backend.gsc.metrics import MAX_DAYS, Comparison, MetricsQuery, metrics
from seo_optimus_backend.gsc.models import Daily, GrantDaily
from seo_optimus_backend.identity.repository import AccessError, Repository
from seo_optimus_backend.identity.schemas import Permission, Wire
from seo_optimus_backend.jobs.models import Job
from seo_optimus_backend.jobs.states import JobStatus
from seo_optimus_backend.tasks.models import Task
from seo_optimus_backend.tasks.schemas import Status

Origin = Literal["fixture", "google_search_console"]


class OverviewQuery(Wire):
    source: Origin = "google_search_console"
    integration_id: UUID | None = None
    start: date | None = None
    end: date | None = None

    @model_validator(mode="after")
    def check_dates(self) -> Self:
        if self.start is None and self.end is None:
            return self
        if self.start is None or self.end is None:
            raise ValueError("Both dates required")
        days = (self.end - self.start).days + 1
        if not 1 <= days <= MAX_DAYS or self.start.toordinal() <= days:
            raise ValueError("Invalid overview range")
        return self


class SavedSite(Wire):
    integration_id: UUID
    first_day: date
    last_day: date


class OpenIssue(Wire):
    id: UUID
    rule_id: str
    priority: str
    affected_count: int
    task_status: Status | None


class LatestAudit(Wire):
    id: UUID
    created_at: datetime
    mode: str
    status: JobStatus
    source: Source
    coverage: Coverage
    crawl_coverage: float | None
    fetched: int
    discovered: int
    blocked: int
    open_count: int | None
    top_issues: list[OpenIssue]


class Overview(Wire):
    project_id: UUID
    source: Origin
    sites: list[SavedSite]
    gsc: Comparison | None
    audit: LatestAudit | None


def latest_audit(repo: Repository, project: UUID, source: Source) -> LatestAudit | None:
    result = repo.session.execute(
        select(Audit, Run, Job)
        .join(Run, Run.id == Audit.crawl_run_id)
        .join(Job, Job.id == Audit.job_id)
        .where(
            Audit.project_id == project,
            Run.project_id == project,
            Job.project_id == project,
            Run.source == source,
            Job.status.in_([JobStatus.SUCCEEDED, JobStatus.PARTIAL]),
        )
        .order_by(Audit.created_at.desc(), Audit.id.desc())
        .limit(1)
    ).first()
    if result is None:
        return None
    audit, crawl, job = result
    progress = coverage(repo, audit)
    crawl_stats = crawl_output(repo, crawl)
    top = []
    count = None
    # Issues are materialized only at the end of the grouping step.
    if progress.processed >= progress.subjects and job.error_code != "AUDIT_DEADLINE":
        rows = repo.session.execute(
            select(Issue, Task.status, func.count().over())
            .outerjoin(
                Task, and_(Task.project_id == project, Task.issue_id == Issue.id)
            )
            .where(
                Issue.project_id == project,
                Issue.audit_id == audit.id,
                or_(Task.status.is_(None), Task.status != Status.DONE),
            )
            .order_by(Issue.priority, Issue.score.desc(), Issue.id)
            .limit(5)
        ).all()
        count = int(rows[0][2]) if rows else 0
        top = [
            OpenIssue(
                id=issue.id,
                rule_id=issue.rule_id,
                priority=issue.priority,
                affected_count=issue.affected_count,
                task_status=Status(state) if state else None,
            )
            for issue, state, _ in rows
        ]
    return LatestAudit(
        id=audit.id,
        created_at=audit.created_at,
        mode=audit.mode,
        status=JobStatus(job.status),
        source=source,
        coverage=progress,
        crawl_coverage=crawl_stats.coverage,
        fetched=crawl_stats.fetched,
        discovered=crawl_stats.discovered,
        blocked=crawl_stats.blocked,
        open_count=count,
        top_issues=top,
    )


def overview(repo: Repository, project: UUID, params: OverviewQuery) -> Overview:
    repo.project(project, Permission.READ)
    fixture = params.source == "fixture"
    model = Daily if fixture else GrantDaily
    stmt = (
        select(model.integration_id, func.min(model.day), func.max(model.day))
        .where(
            model.project_id == project,
            model.search_type == "web",
            model.grain == Grain.TOTAL,
        )
        .group_by(model.integration_id)
    )
    if params.integration_id:
        stmt = stmt.order_by((model.integration_id == params.integration_id).desc())
    rows = repo.session.execute(
        stmt.order_by(func.max(model.day).desc(), model.integration_id).limit(50)
    )
    sites = [
        SavedSite(integration_id=ref, first_day=first, last_day=last)
        for ref, first, last in rows
    ]
    if params.integration_id and (
        not sites or sites[0].integration_id != params.integration_id
    ):
        raise AccessError()
    summary = None
    if sites:
        site = sites[0]
        end = params.end or site.last_day
        start = params.start or max(site.first_day, end - timedelta(days=27))
        summary = metrics(
            repo,
            project,
            MetricsQuery(
                integration_id=site.integration_id,
                grain=Grain.TOTAL,
                start=start,
                end=end,
            ),
            fixture=fixture,
        )
    return Overview(
        project_id=project,
        source=params.source,
        sites=sites,
        gsc=summary,
        audit=latest_audit(
            repo, project, Source.SYNTHETIC if fixture else Source.PUBLIC
        ),
    )
