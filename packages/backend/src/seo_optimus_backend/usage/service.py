"""Atomic accounting. Serialize every budget mutation before locking any job."""

import hashlib
import json
from datetime import UTC, date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select, text

from seo_optimus_backend.identity.models import Project, Workspace
from seo_optimus_backend.identity.repository import AccessError, Repository
from seo_optimus_backend.identity.schemas import Permission
from seo_optimus_backend.jobs.models import Job
from seo_optimus_backend.jobs.service import bounded, clock
from seo_optimus_backend.usage.contracts import (
    CallState,
    CostOut,
    Mode,
    ProviderRequest,
    QuoteOut,
    ReservationState,
    UsageOut,
)
from seo_optimus_backend.usage.gateway import Registry
from seo_optimus_backend.usage.models import (
    Ledger,
    Notice,
    ProviderCall,
    Quote,
    Reservation,
)

ZERO = Decimal("0")


def budget_lock(repo: Repository, workspace_id: UUID) -> None:
    bounded(repo)
    repo.session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:id,0))"),
        {"id": f"budget:{workspace_id}"},
    )


def month(repo: Repository) -> date:
    return clock(repo).astimezone(UTC).date().replace(day=1)


def request_hash(request: ProviderRequest) -> str:
    return hashlib.sha256(
        json.dumps(
            request.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()


def totals(
    repo: Repository, *, workspace: bool = False
) -> tuple[Decimal, Decimal, Decimal]:
    current = month(repo)
    if workspace:
        row = repo.session.execute(
            text("SELECT * FROM public.usage_workspace_totals(:w,:m)"),
            {"w": repo.workspace_id, "m": current},
        ).one()
        return Decimal(row[0]), Decimal(row[1]), Decimal(row[2])
    rows = repo.session.execute(
        select(
            func.coalesce(
                func.sum(Reservation.reserved_usd).filter(
                    Reservation.status.in_(["reserved", "unknown"])
                ),
                0,
            ),
            func.coalesce(
                func.sum(Reservation.reserved_usd).filter(
                    Reservation.status == "unknown"
                ),
                0,
            ),
            func.coalesce(
                func.sum(Reservation.actual_usd).filter(
                    Reservation.month_utc == current
                ),
                0,
            ),
        ).where(Reservation.project_id == repo.project_id)
    ).one()
    assert rows[0] is not None and rows[1] is not None and rows[2] is not None
    return Decimal(rows[0]), Decimal(rows[1]), Decimal(rows[2])


def usage(repo: Repository, resource: Workspace | Project) -> UsageOut:
    held, unknown, actual = totals(repo, workspace=isinstance(resource, Workspace))
    return UsageOut(
        month_utc=month(repo),
        budget_usd=resource.monthly_budget_usd,
        held_usd=held,
        unknown_held_usd=unknown,
        known_actual_usd=actual,
        actual_usd=None if held else actual,
        complete=not held,
        operations_stopped=resource.operations_stopped,
    )


def guard_budget(repo: Repository, resource: Workspace | Project, cap: Decimal) -> None:
    budget_lock(
        repo, resource.id if isinstance(resource, Workspace) else resource.workspace_id
    )
    held, _, actual = totals(repo, workspace=isinstance(resource, Workspace))
    if cap < held + actual:
        raise AccessError("BUDGET_BELOW_EXPOSURE", 409)


def gates(
    repo: Repository, project: Project, amount: Decimal = ZERO
) -> tuple[int, int]:
    workspace = repo.session.get(Workspace, project.workspace_id)
    if workspace is None:
        raise AccessError()
    # Refresh after the workspace lock: another owner may have stopped operations.
    repo.session.refresh(project)
    repo.session.refresh(workspace)
    if workspace.operations_stopped or project.operations_stopped:
        raise AccessError("OPERATIONS_STOPPED", 409)
    held, _, actual = totals(repo)
    if (
        project.monthly_budget_usd <= 0
        or actual + held + amount > project.monthly_budget_usd
    ):
        raise AccessError("PROJECT_BUDGET_EXCEEDED", 409)
    gate = repo.session.execute(
        text("SELECT * FROM public.usage_workspace_check(:w,:m,:a)"),
        {"w": project.workspace_id, "m": month(repo), "a": amount},
    ).one()
    if not gate.allowed:
        raise AccessError("WORKSPACE_BUDGET_EXCEEDED", 409)
    exposure = actual + held + amount
    level = (
        100
        if exposure >= project.monthly_budget_usd
        else 80
        if exposure * 100 >= project.monthly_budget_usd * 80
        else 0
    )
    return level, int(gate.threshold)


def notify(repo: Repository, project: Project, levels: tuple[int, int]) -> None:
    for kind, level in zip(("project", "workspace"), levels, strict=True):
        for threshold in (80, 100):
            if threshold > level:
                continue
            from sqlalchemy.dialects.postgresql import insert

            repo.session.execute(
                insert(Notice)
                .values(
                    workspace_id=project.workspace_id,
                    project_id=project.id,
                    scope_kind=kind,
                    month_utc=month(repo),
                    mode=Mode.SYNTHETIC,
                    threshold=threshold,
                )
                .on_conflict_do_nothing()
            )


def quote(
    repo: Repository, project_id: UUID, request: ProviderRequest, registry: Registry
) -> QuoteOut:
    project = repo.project(project_id, Permission.EDIT)
    budget_lock(repo, project.workspace_id)
    active_quotes = (
        repo.session.scalar(
            select(func.count())
            .select_from(Quote)
            .where(
                Quote.project_id == project_id,
                Quote.expires_at > clock(repo),
                Quote.consumed_by.is_(None),
            )
        )
        or 0
    )
    if active_quotes >= 200:
        raise AccessError("QUOTE_QUOTA_EXCEEDED", 429)
    rate, amount = registry.quote(request)
    gates(repo, project, amount)
    from datetime import timedelta

    row = Quote(
        workspace_id=project.workspace_id,
        project_id=project_id,
        request=request.model_dump(mode="json"),
        request_hash=request_hash(request),
        rate_card=rate.model_dump(mode="json"),
        mode=rate.mode,
        estimate_high_usd=amount,
        expires_at=clock(repo) + timedelta(seconds=rate.quote_ttl_seconds),
        month_utc=month(repo),
    )
    repo.session.add(row)
    repo.session.flush()
    return QuoteOut(
        id=row.id,
        request=request,
        mode=rate.mode,
        rate_version=rate.version,
        estimate_low_usd=ZERO,
        estimate_high_usd=amount,
        expires_at=row.expires_at,
        month_utc=row.month_utc,
    )


def reserve(
    repo: Repository,
    job: Job,
    quote_id: UUID,
    request: ProviderRequest,
    registry: Registry,
) -> None:
    project = repo.project(job.project_id, Permission.EDIT)
    rate, amount = registry.quote(request)
    row = repo.session.scalar(
        select(Quote)
        .where(Quote.id == quote_id, Quote.project_id == job.project_id)
        .with_for_update()
    )
    if row is None:
        raise AccessError()
    if row.consumed_by is not None:
        raise AccessError("QUOTE_CONSUMED", 409)
    if row.expires_at <= clock(repo):
        raise AccessError("QUOTE_EXPIRED", 409)
    if row.month_utc != month(repo):
        raise AccessError("BUDGET_PERIOD_CHANGED", 409)
    if (
        row.request_hash != request_hash(request)
        or row.rate_card != rate.model_dump(mode="json")
        or amount != row.estimate_high_usd
    ):
        raise AccessError("QUOTE_MISMATCH", 409)
    levels = gates(repo, project, amount)
    row.consumed_by = job.id
    repo.session.add(
        Reservation(
            workspace_id=job.workspace_id,
            project_id=job.project_id,
            job_id=job.id,
            quote_id=row.id,
            month_utc=row.month_utc,
            mode=row.mode,
            reserved_usd=amount,
            status=ReservationState.RESERVED,
        )
    )
    repo.session.add(
        Ledger(
            workspace_id=job.workspace_id,
            project_id=job.project_id,
            job_id=job.id,
            provider=request.provider,
            model=request.model,
            mode=row.mode,
            month_utc=row.month_utc,
            rate_version=rate.version,
            state=ReservationState.RESERVED,
        )
    )
    notify(repo, project, levels)


def reservation(repo: Repository, job: Job) -> Reservation:
    return repo.session.scalars(
        select(Reservation).where(Reservation.job_id == job.id)
    ).one()


def call(repo: Repository, job: Job) -> ProviderCall | None:
    return repo.session.scalar(
        select(ProviderCall).where(ProviderCall.job_id == job.id)
    )


def ledger(repo: Repository, job: Job) -> Ledger:
    return repo.session.scalars(select(Ledger).where(Ledger.job_id == job.id)).one()


def cost(repo: Repository, job: Job) -> CostOut | None:
    row = repo.session.scalar(select(Reservation).where(Reservation.job_id == job.id))
    return (
        None
        if row is None
        else CostOut(
            mode=Mode(row.mode),
            reserved_usd=row.reserved_usd,
            held_usd=row.reserved_usd
            if row.status in {ReservationState.RESERVED, ReservationState.UNKNOWN}
            else ZERO,
            actual_usd=row.actual_usd,
            state=ReservationState(row.status),
        )
    )


def finalize(repo: Repository, job: Job) -> None:
    """Release only a proven unsent/rejected operation; uncertainty stays held."""
    row = repo.session.scalar(select(Reservation).where(Reservation.job_id == job.id))
    if row is None or row.status in {
        ReservationState.SETTLED,
        ReservationState.RELEASED,
    }:
        return
    current = call(repo, job)
    if current is not None and current.status != CallState.REJECTED:
        row.status = ReservationState.UNKNOWN
        job.provider_outcome_unknown = True
    else:
        row.status, row.actual_usd = ReservationState.RELEASED, ZERO
        job.provider_outcome_unknown = False
    record = ledger(repo, job)
    record.state, record.actual_usd = row.status, row.actual_usd
