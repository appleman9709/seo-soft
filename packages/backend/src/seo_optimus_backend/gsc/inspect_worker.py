"""One quota-guarded URL per SQL checkpoint. No target URL is fetched."""

import json
from datetime import timedelta
from http.client import HTTPSConnection
from uuid import UUID

from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import or_, select
from sqlalchemy.sql import Select

from seo_optimus_backend.crawl.models import Page, Run, Snapshot
from seo_optimus_backend.crawl.service import valid_lease
from seo_optimus_backend.crawl.urls import normalize
from seo_optimus_backend.gsc.analytics import selected
from seo_optimus_backend.gsc.importer import ProviderError
from seo_optimus_backend.gsc.inspection import Sample
from seo_optimus_backend.gsc.inspection_schemas import InspectInput
from seo_optimus_backend.gsc.models import GrantDaily, Inspection
from seo_optimus_backend.gsc.oauth import GoogleOAuth
from seo_optimus_backend.gsc.properties import accessible, covers
from seo_optimus_backend.identity.repository import AccessError, Repository
from seo_optimus_backend.jobs.models import Job
from seo_optimus_backend.jobs.schemas import EventType, JobStatus
from seo_optimus_backend.jobs.service import (
    LEASE_SECONDS,
    clock,
    event,
    finish,
    step,
    wake,
)
from seo_optimus_backend.safe_fetch import FetchError


class IndexStatus(BaseModel, hide_input_in_errors=True):
    verdict: str | None = Field(None, max_length=40)
    coverageState: str | None = Field(None, max_length=1024)
    googleCanonical: str | None = Field(None, max_length=8192)
    userCanonical: str | None = Field(None, max_length=8192)
    lastCrawlTime: str | None = Field(None, max_length=64)


def google_inspect(access: SecretStr, site: str, url: str) -> object:
    client = HTTPSConnection("searchconsole.googleapis.com", timeout=10)
    try:
        client.request(
            "POST",
            "/v1/urlInspection/index:inspect",
            body=json.dumps({"inspectionUrl": url, "siteUrl": site}),
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + access.get_secret_value(),
            },
        )
        response = client.getresponse()
        if response.status != 200:
            raise ProviderError(response.status)
        raw = response.read(1048577)
        if (
            len(raw) > 1048576
            or response.headers.get_content_type() != "application/json"
        ):
            raise ProviderError(502)
        return json.loads(raw)
    finally:
        client.close()


def candidates(project: UUID, ref: UUID) -> Select[Page]:
    imported = select(GrantDaily.dimensions["page"].astext).where(
        GrantDaily.project_id == project,
        GrantDaily.integration_id == ref,
        GrantDaily.grain == "page",
    )
    public = (
        select(Snapshot.page_id)
        .join(Run, Run.id == Snapshot.run_id)
        .where(
            Run.project_id == project,
            Snapshot.project_id == project,
            Run.source == "public",
        )
    )
    return select(Page).where(
        Page.project_id == project,
        or_(Page.normalized_url.in_(imported), Page.id.in_(public)),
    )


def eligible(site: str, url: str) -> bool:
    try:
        return normalize(url) == url and covers(site, url)
    except (FetchError, ValueError):
        return False


def validate_pages(
    repo: Repository, project: UUID, ref: UUID, ids: list[UUID]
) -> tuple[str, dict[UUID, str]]:
    site = selected(repo, project, ref)
    rows = repo.session.scalars(
        candidates(project, ref).where(Page.id.in_(ids)).with_for_update()
    )
    urls = {page.id: page.normalized_url for page in rows}
    if len(urls) != len(ids) or not all(eligible(site, url) for url in urls.values()):
        raise AccessError("GSC_PAGE_UNAVAILABLE", 404)
    return site, urls


def parse_status(data: object) -> IndexStatus:
    if not isinstance(data, dict) or not isinstance(data.get("inspectionResult"), dict):
        raise ValueError
    result = IndexStatus.model_validate(
        data["inspectionResult"].get("indexStatusResult", {})
    )
    for value in result.model_dump(exclude_none=True).values():
        if "\x00" in value:
            raise ValueError
        value.encode("utf-8")
    return result


def batch(repo: Repository, job: Job, token: UUID, adapter: GoogleOAuth | None) -> None:
    if not valid_lease(repo, job, token):
        return
    data = InspectInput.model_validate(job.payload)
    ref = data.integration_id
    page = data.page_ids[job.processed]
    if not adapter or not adapter.inspection or not adapter.inspect_url:
        finish(repo, job, JobStatus.FAILED, "GSC_INSPECTION_DISABLED")
        return

    def renew() -> None:
        if not valid_lease(repo, job, token):
            raise AccessError("GSC_LEASE_EXPIRED", 409)
        step(repo, job).lease_until = clock(repo) + timedelta(seconds=LEASE_SECONDS)

    try:
        site, urls = validate_pages(repo, job.project_id, ref, [page])
        access, sites = accessible(
            repo, job.project_id, ref, adapter, before_request=renew
        )
        if site not in sites:
            raise AccessError("GSC_PROPERTY_UNAVAILABLE", 409)
        renew()
        allocation = adapter.inspection.reserve(
            repo, job.project_id, ref, Sample(page_ids=[page])
        )
    except AccessError as exc:
        finish(
            repo,
            job,
            JobStatus.PARTIAL if job.processed else JobStatus.FAILED,
            exc.code,
        )
        return

    outcome = "deferred" if allocation.deferred else "already_reserved"
    status = IndexStatus()
    error = None
    inspected = None
    if page in allocation.reserved:
        try:
            status = parse_status(adapter.inspect_url(access, site, urls[page]))
            outcome = (
                "observed"
                if status.verdict in {"PASS", "FAIL", "NEUTRAL"}
                else "unknown"
            )
        except ProviderError as exc:
            error = {
                401: "GSC_RECONNECT_REQUIRED",
                403: "GSC_ACCESS_DENIED",
                429: "GSC_RATE_LIMITED",
            }.get(exc.status, "GSC_INSPECTION_FAILED")
        except ValueError:
            error = "GSC_INSPECTION_INVALID"
        except Exception:
            error = "GSC_INSPECTION_UNAVAILABLE"
        else:
            inspected = clock(repo)
    if error:
        outcome = "error"
    row = Inspection(
        workspace_id=job.workspace_id,
        project_id=job.project_id,
        integration_id=ref,
        page_id=page,
        job_id=job.id,
        status=outcome,
        inspected_at=inspected,
        verdict=status.verdict if outcome == "observed" else None,
        coverage_state=status.coverageState,
        google_canonical=status.googleCanonical,
        user_canonical=status.userCanonical,
        result={
            "url": urls[page],
            "last_crawl_time": status.lastCrawlTime,
            "error_code": error,
        },
    )
    repo.session.add(row)
    counts = dict(job.result_ref or {})
    counts["type"] = "gsc_inspection"
    counts[outcome] = int(counts.get(outcome, 0)) + 1
    job.result_ref = counts
    job.processed += 1
    job.heartbeat_at = clock(repo)
    repo.session.flush()
    if not valid_lease(repo, job, token):
        raise RuntimeError("GSC_LEASE_EXPIRED")
    event(repo, job, EventType.PROGRESS)
    if error:
        finish(repo, job, JobStatus.PARTIAL, error)
    elif job.processed == data.units:
        if counts.get("observed") == data.units:
            finish(repo, job, JobStatus.SUCCEEDED)
        else:
            finish(repo, job, JobStatus.PARTIAL, "GSC_INSPECTION_INCOMPLETE")
    else:
        current = step(repo, job)
        job.status = current.status = JobStatus.QUEUED
        job.available_at = current.updated_at = clock(repo)
        current.lease_token = current.lease_until = None
        wake(repo, job)
