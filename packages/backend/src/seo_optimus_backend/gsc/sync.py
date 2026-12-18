"""Scoped daily checkpoints: one SQL transaction per day and grain."""

import asyncio
import hashlib
import json
from datetime import timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from seo_optimus_backend.crawl.models import Page
from seo_optimus_backend.crawl.service import valid_lease
from seo_optimus_backend.crawl.urls import digest, normalize
from seo_optimus_backend.gsc.analytics import read
from seo_optimus_backend.gsc.importer import (
    Day,
    GrantSyncInput,
    Outcome,
    SyncInput,
    fetch_day,
)
from seo_optimus_backend.gsc.models import Daily, FixtureConnection, GrantDaily
from seo_optimus_backend.gsc.oauth import GoogleOAuth
from seo_optimus_backend.identity.repository import AccessError, Repository
from seo_optimus_backend.identity.schemas import Permission
from seo_optimus_backend.jobs.models import Job
from seo_optimus_backend.jobs.schemas import EventType, JobStatus, JobType
from seo_optimus_backend.jobs.service import (
    LEASE_SECONDS,
    clock,
    event,
    finish,
    step,
    wake,
)
from seo_optimus_backend.safe_fetch import FetchError


def connected(repo: Repository, project: UUID, integration: UUID) -> bool:
    repo.project(project, Permission.ADMIN)
    return (
        repo.session.scalar(
            select(FixtureConnection.id)
            .where(
                FixtureConnection.project_id == project,
                FixtureConnection.id == integration,
                FixtureConnection.property_id.is_not(None),
                FixtureConnection.state_hash.is_(None),
            )
            .with_for_update()
        )
        is not None
    )


async def fixture_query(request: dict[str, object]) -> object:
    """Closed synthetic Search Analytics response. Never generate live values."""
    dimensions = request["dimensions"]
    assert isinstance(dimensions, list)
    sample = {
        "date": request["startDate"],
        "page": "https://example.com/",
        "query": "synthetic fixture",
        "country": "usa",
        "device": "DESKTOP",
    }
    return {
        "responseAggregationType": request["aggregationType"],
        "rows": [
            {
                "keys": [sample[key] for key in dimensions],
                "clicks": 1,
                "impressions": 4,
                "position": 2.5,
            }
        ]
        if request["startRow"] == 0
        else [],
    }


def replace_day[T: (Daily, GrantDaily)](
    repo: Repository, job: Job, result: Outcome, model: type[T]
) -> None:
    """Called under the integration lock. Keep row IDs for unchanged keys."""
    scope = result.scope
    assert job.heartbeat_at is not None
    existing = {
        r.dimension_key: r
        for r in repo.session.scalars(
            select(model).where(
                model.project_id == job.project_id,
                model.integration_id == scope.integration_id,
                model.day == scope.day,
                model.grain == scope.grain,
                model.search_type == scope.search_type,
            )
        )
    }
    pages = []
    for row in result.rows:
        dimensions = dict(zip(scope.grain.dimensions, row.keys, strict=True))
        if model is GrantDaily and scope.grain == "page":
            url = dimensions["page"]
            try:
                if normalize(url) == url:
                    pages.append(
                        dict(
                            project_id=job.project_id,
                            workspace_id=job.workspace_id,
                            normalized_url=url,
                            original_url=url,
                            url_hash=digest(url),
                        )
                    )
            except (FetchError, ValueError):
                pass  # Retain the metric but never offer an unsafe URL for inspection.
        key = hashlib.sha256(
            json.dumps(dimensions, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        fact = existing.pop(key, None)
        if fact is None:
            fact = model(
                workspace_id=job.workspace_id,
                project_id=job.project_id,
                integration_id=scope.integration_id,
                day=scope.day,
                grain=scope.grain,
                search_type=scope.search_type,
                dimensions=dimensions,
                dimension_key=key,
            )
            repo.session.add(fact)
        elif fact.dimensions != dimensions:
            raise AccessError("GSC_DIMENSION_COLLISION", 409)
        fact.job_id = job.id
        fact.clicks = row.clicks
        fact.impressions = row.impressions
        fact.position_weighted_sum = row.weighted_position
        fact.is_final = result.status == "final"
        fact.updated_at = job.heartbeat_at
    if pages:
        repo.session.execute(
            insert(Page).on_conflict_do_nothing(
                index_elements=["project_id", "url_hash"]
            ),
            pages,
        )
    for stale in existing.values():
        repo.session.delete(stale)


def batch(
    repo: Repository, job: Job, token: UUID, adapter: GoogleOAuth | None = None
) -> None:
    if not valid_lease(repo, job, token):
        return
    live = job.type == JobType.GSC_GRANT
    data = (
        GrantSyncInput.model_validate(job.payload)
        if live
        else SyncInput.model_validate(job.payload)
    )
    if job.cancel_requested:
        finish(repo, job, JobStatus.CANCELED)
        return
    if not live and not connected(repo, job.project_id, data.integration_id):
        finish(repo, job, JobStatus.FAILED, "GSC_DISCONNECTED")
        return
    offset, index = divmod(job.processed, len(data.grains))
    scope = Day(
        project_id=job.project_id,
        integration_id=data.integration_id,
        day=data.start_date + timedelta(days=offset),
        grain=data.grains[index],
    )

    def heartbeat() -> None:
        if not valid_lease(repo, job, token):
            raise AccessError("GSC_LEASE_EXPIRED", 409)
        step(repo, job).lease_until = clock(repo) + timedelta(seconds=LEASE_SECONDS)

    try:
        result = (
            read(repo, scope, adapter, heartbeat)
            if live
            else asyncio.run(fetch_day(scope, fixture_query))
        )
    except AccessError as exc:
        finish(
            repo,
            job,
            JobStatus.PARTIAL if job.processed else JobStatus.FAILED,
            exc.code,
        )
        return
    ref = dict(job.result_ref or {})
    ref.update(
        {
            "type": "gsc_grant" if live else "gsc_fixture",
            "day": scope.day.isoformat(),
            "grain": scope.grain,
            "status": result.status,
        }
    )
    job.result_ref = dict(ref)
    if result.status not in {"final", "provisional"}:
        finish(repo, job, JobStatus.PARTIAL, "GSC_" + result.status.upper())
        return
    job.heartbeat_at = clock(repo)
    if live:
        replace_day(repo, job, result, GrantDaily)
    else:
        replace_day(repo, job, result, Daily)
    if result.status == "final" and f"lag_{scope.grain}" not in ref:
        ref[f"watermark_{scope.grain}"] = scope.day.isoformat()
    elif result.status == "provisional":
        ref.setdefault(f"lag_{scope.grain}", scope.day.isoformat())
    job.result_ref = ref
    job.processed += 1
    repo.session.flush()
    if not valid_lease(repo, job, token):
        raise RuntimeError("GSC_LEASE_EXPIRED")
    event(repo, job, EventType.PROGRESS)
    if job.processed == data.units:
        if any(k.startswith("lag_") for k in ref):
            finish(repo, job, JobStatus.PARTIAL, "GSC_PROVISIONAL")
        else:
            finish(repo, job, JobStatus.SUCCEEDED)
        return
    current = step(repo, job)
    job.status = current.status = JobStatus.QUEUED
    job.available_at = current.updated_at = clock(repo)
    current.lease_token = current.lease_until = None
    wake(repo, job)
