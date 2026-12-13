"""Durable discovery/observations. Every caller owns an authorized transaction."""

import json
from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy import func, select

from seo_optimus_backend.crawl import extract, fixture, robots
from seo_optimus_backend.crawl.models import (
    Artifact,
    Edge,
    Frontier,
    Page,
    Run,
    Snapshot,
)
from seo_optimus_backend.crawl.schemas import (
    CrawlInput,
    CrawlOut,
    Kind,
    Limits,
    Source,
    State,
    StorageState,
)
from seo_optimus_backend.crawl.urls import digest, normalize, origin
from seo_optimus_backend.identity.repository import AccessError, Repository
from seo_optimus_backend.identity.schemas import Permission
from seo_optimus_backend.jobs.models import Job
from seo_optimus_backend.jobs.schemas import EventType, JobStatus
from seo_optimus_backend.jobs.service import clock, event, finish, step, wake
from seo_optimus_backend.safe_fetch import FetchError, Policy

MAX_FRONTIER = 50000


def get_run(repo: Repository, project: UUID, run_id: UUID) -> Run:
    repo.project(project)
    row = repo.session.scalar(
        select(Run).where(Run.id == run_id, Run.project_id == project)
    )
    if row is None:
        raise AccessError()
    return row


def page(repo: Repository, run: Run, url: str, original: str | None = None) -> Page:
    row = repo.session.scalar(
        select(Page).where(
            Page.project_id == run.project_id, Page.url_hash == digest(url)
        )
    )
    if row:
        if row.normalized_url != url:
            raise AccessError("CRAWL_HASH_COLLISION", 409)
        return row
    row = Page(
        workspace_id=run.workspace_id,
        project_id=run.project_id,
        normalized_url=url,
        original_url=(original or url)[:8192],
        url_hash=digest(url),
    )
    repo.session.add(row)
    repo.session.flush()
    return row


def enqueue(
    repo: Repository,
    run: Run,
    value: str,
    kind: Kind,
    depth: int = 0,
    *,
    base: str | None = None,
    redirects: int = 0,
    optional: bool = False,
    discovery: str = "link",
) -> Frontier | None:
    try:
        url = normalize(value, base)
        Policy(frozenset(run.hosts)).target(url)
    except (FetchError, ValueError):
        return None
    prior = repo.session.scalar(
        select(Frontier).where(
            Frontier.run_id == run.id,
            Frontier.kind == kind,
            Frontier.url_hash == digest(url),
        )
    )
    if prior:
        if kind == Kind.PAGE and discovery == "sitemap":
            prior.discovery = "sitemap"
        if prior.url != url:
            raise AccessError("CRAWL_HASH_COLLISION", 409)
        if not optional:
            if (
                prior.optional
                and prior.state == State.DONE
                and prior.status_code == 404
            ):
                # A formerly optional default is now an explicit discovery source.
                # Its recorded absence cannot count as successful coverage.
                fail_item(run, prior, "CRAWL_SITEMAP_UNAVAILABLE")
            prior.optional = False
        if depth < prior.depth:
            prior.depth = depth
            if (
                prior.state == State.DEFERRED
                and prior.reason == "CRAWL_DEPTH_LIMIT"
                and depth <= Limits.model_validate(run.limits).max_depth
            ):
                prior.state, prior.reason = State.QUEUED, None
        return prior
    if run.frontier_count >= MAX_FRONTIER:
        run.omitted += 1
        return None
    now = clock(repo)
    row = Frontier(
        workspace_id=run.workspace_id,
        project_id=run.project_id,
        run_id=run.id,
        url=url,
        url_hash=digest(url),
        fetch_url=url,
        origin=origin(url),
        kind=kind,
        state=State.QUEUED,
        depth=depth,
        discovery=discovery if kind == Kind.PAGE else None,
        attempts=0,
        redirects=redirects,
        optional=optional,
        available_at=now,
    )
    repo.session.add(row)
    run.frontier_count += 1
    if kind == Kind.PAGE:
        run.discovered += 1
        page(repo, run, url, value)
    repo.session.flush()
    if kind != Kind.ROBOTS:
        enqueue(repo, run, origin(url) + "/robots.txt", Kind.ROBOTS)
    return row


def initialize(repo: Repository, job: Job, data: CrawlInput) -> None:
    repo.project(job.project_id, Permission.EDIT)
    if data.source != Source.SYNTHETIC:
        # No authorized site/load policy has been supplied. Admission remains
        # closed until T13 pilot consent; safe public transport is separately tested.
        raise AccessError("CRAWL_LIVE_DISABLED", 409)
    run = Run(
        id=job.id,
        job_id=job.id,
        workspace_id=job.workspace_id,
        project_id=job.project_id,
        start_url=fixture.START,
        hosts=["example.com"],
        source=data.source,
        mode=data.mode,
        limits=data.limits.model_dump(mode="json"),
        robots={},
        bytes_received=0,
        omitted=0,
        errors=0,
        frontier_count=0,
        discovered=0,
    )
    repo.session.add(run)
    repo.session.flush()
    if data.resumed_from_id:
        previous = get_run(repo, job.project_id, data.resumed_from_id)
        original_job = repo.session.get(Job, previous.job_id)
        if original_job is None or original_job.status not in {
            JobStatus.PARTIAL,
            JobStatus.FAILED,
            JobStatus.CANCELED,
        }:
            raise AccessError("CRAWL_NOT_RESUMABLE", 409)
        if previous.omitted:
            raise AccessError("CRAWL_FRONTIER_EXHAUSTED", 409)
        old_limits = Limits.model_validate(previous.limits)
        if any(
            getattr(data.limits, key) < getattr(old_limits, key)
            for key in Limits.model_fields
        ):
            raise AccessError("CRAWL_LIMITS_MUST_NOT_SHRINK", 409)
        if data.source != previous.source or data.mode != previous.mode:
            raise AccessError("CRAWL_RESUME_MISMATCH", 409)
        run.resumed_from_id = previous.id
        run.bytes_received = previous.bytes_received
        copy_frontier(repo, previous, run)
    else:
        enqueue(repo, run, run.start_url, Kind.PAGE, discovery="seed")
        enqueue(
            repo,
            run,
            origin(run.start_url) + "/sitemap.xml",
            Kind.SITEMAP,
            optional=True,
        )
    job.result_ref = {"type": "crawl", "id": str(run.id), "discovered": run.discovered}
    values = counts(repo, run)
    job.processed = sum(
        values.get(x, 0) for x in (State.DONE, State.BLOCKED, State.FAILED)
    )


def copy_frontier(repo: Repository, previous: Run, run: Run) -> None:
    # Copy immutable evidence and pending frontier into a NEW lineage. Old report
    # and artifact identities remain unchanged. No network or storage writes.
    for old in repo.session.scalars(
        select(Frontier).where(Frontier.run_id == previous.id).order_by(Frontier.id)
    ):
        row = Frontier(
            id=uuid4(),
            workspace_id=run.workspace_id,
            project_id=run.project_id,
            run_id=run.id,
            url=old.url,
            url_hash=old.url_hash,
            fetch_url=old.fetch_url,
            origin=old.origin,
            kind=old.kind,
            state=old.state,
            depth=old.depth,
            discovery=old.discovery,
            attempts=old.attempts,
            redirects=old.redirects,
            optional=old.optional,
            reason=old.reason,
            available_at=clock(repo),
            status_code=old.status_code,
            fetched_at=old.fetched_at,
        )
        if (
            old.state in {State.DEFERRED, State.FAILED, State.BLOCKED}
            or old.kind == Kind.ROBOTS
        ):
            row.state, row.reason = State.QUEUED, None
            if old.kind == Kind.ROBOTS:
                row.fetch_url, row.redirects = row.url, 0
        repo.session.add(row)
        repo.session.flush()
        run.frontier_count += 1
        if row.kind == Kind.PAGE:
            run.discovered += 1
        # Incomplete S3 intent must be reconciled, never blindly re-PUT.
        pending = repo.session.scalar(
            select(Artifact)
            .where(Artifact.frontier_id == old.id, Artifact.state != StorageState.READY)
            .order_by(Artifact.attempt.desc())
            .limit(1)
        )
        if pending:
            row.fetch_url, row.redirects = old.fetch_url, old.redirects
            repo.session.add(
                Artifact(
                    workspace_id=run.workspace_id,
                    project_id=run.project_id,
                    frontier_id=row.id,
                    attempt=pending.attempt,
                    state=pending.state,
                    ref=pending.ref,
                    body=pending.body,
                    status_code=pending.status_code,
                    content_type=pending.content_type,
                    headers=pending.headers,
                    fetched_at=pending.fetched_at,
                )
            )
    inherited: set[UUID] = set()
    for saved in repo.session.scalars(
        select(Snapshot).where(Snapshot.run_id == previous.id)
    ):
        # Only completed observations are inherited. Failed items will get a fresh
        # observation on explicit continuation; original evidence stays available.
        old_frontier = repo.session.scalar(
            select(Frontier)
            .join(Artifact, Artifact.frontier_id == Frontier.id)
            .where(Artifact.id == saved.artifact_id)
        )
        if old_frontier is not None and old_frontier.state == State.DONE:
            inherited.add(saved.page_id)
            repo.session.add(
                Snapshot(
                    workspace_id=run.workspace_id,
                    project_id=run.project_id,
                    run_id=run.id,
                    page_id=saved.page_id,
                    artifact_id=saved.artifact_id,
                    observations=saved.observations,
                )
            )
    for saved_edge in repo.session.scalars(
        select(Edge).where(Edge.run_id == previous.id)
    ):
        if saved_edge.source_page_id not in inherited:
            continue
        repo.session.add(
            Edge(
                workspace_id=run.workspace_id,
                project_id=run.project_id,
                run_id=run.id,
                source_page_id=saved_edge.source_page_id,
                target_page_id=saved_edge.target_page_id,
                target_url=saved_edge.target_url,
                anchor=saved_edge.anchor,
                placement=saved_edge.placement,
                rel=saved_edge.rel,
                fingerprint=saved_edge.fingerprint,
                occurrences=saved_edge.occurrences,
            )
        )
    repo.session.flush()


def counts(repo: Repository, run: Run) -> dict[str, int]:
    return {
        state: count
        for state, count in repo.session.execute(
            select(Frontier.state, func.count())
            .where(Frontier.run_id == run.id, Frontier.kind == Kind.PAGE)
            .group_by(Frontier.state)
        )
    }


def output(repo: Repository, run: Run) -> CrawlOut:
    values = counts(repo, run)
    job = repo.session.get(Job, run.job_id)
    assert job is not None
    fetched = values.get(State.DONE, 0)
    blocked, failed, deferred = (
        values.get(x, 0) for x in (State.BLOCKED, State.FAILED, State.DEFERRED)
    )
    eligible = run.discovered - blocked
    return CrawlOut(
        id=run.id,
        job_id=job.id,
        project_id=run.project_id,
        source=Source(run.source),
        synthetic=run.source == Source.SYNTHETIC,
        mode=CrawlInput.model_validate(job.payload).mode,
        status=JobStatus(job.status),
        resumed_from_id=run.resumed_from_id,
        discovered=run.discovered,
        fetched=fetched,
        blocked=blocked,
        failed=failed,
        deferred=deferred,
        pending=values.get(State.QUEUED, 0),
        omitted=run.omitted,
        bytes_received=run.bytes_received,
        coverage=fetched / eligible if eligible else None,
        limits=Limits.model_validate(run.limits),
        error_code=job.error_code,
    )


def valid_lease(repo: Repository, job: Job, token: UUID) -> bool:
    current = step(repo, job)
    return (
        job.status == JobStatus.RUNNING
        and current.lease_token == token
        and current.lease_until is not None
        and current.lease_until > clock(repo)
    )


def yield_batch(
    repo: Repository, job: Job, run: Run, *, available_at: timedelta = timedelta(0)
) -> None:
    repo.session.flush()
    values = counts(repo, run)
    job.processed = sum(
        values.get(x, 0) for x in (State.DONE, State.BLOCKED, State.FAILED)
    )
    job.result_ref = {"type": "crawl", "id": str(run.id), "discovered": run.discovered}
    job.heartbeat_at = clock(repo)
    event(repo, job, EventType.PROGRESS)
    if job.cancel_requested:
        finish(repo, job, JobStatus.CANCELED)
    elif job.deadline_at and job.deadline_at <= clock(repo):
        finish(repo, job, JobStatus.PARTIAL, "CRAWL_DEADLINE")
    elif not repo.session.scalar(
        select(Frontier.id)
        .where(Frontier.run_id == run.id, Frontier.state == State.QUEUED)
        .limit(1)
    ):
        incomplete = (
            run.errors
            or run.omitted
            or repo.session.scalar(
                select(Frontier.id)
                .where(
                    Frontier.run_id == run.id,
                    Frontier.state.in_([State.DEFERRED, State.FAILED]),
                )
                .limit(1)
            )
        )
        finish(
            repo,
            job,
            JobStatus.PARTIAL if incomplete else JobStatus.SUCCEEDED,
            "CRAWL_INCOMPLETE" if incomplete else None,
        )
    else:
        job.status = JobStatus.QUEUED
        job.available_at = clock(repo) + available_at
        current = step(repo, job)
        current.status, current.lease_token, current.lease_until = (
            JobStatus.QUEUED,
            None,
            None,
        )
        wake(repo, job)


def fail_item(run: Run, row: Frontier, code: str) -> None:
    row.state, row.reason = State.FAILED, code
    run.errors += 1
    if row.kind == Kind.ROBOTS:
        run.robots = {
            **run.robots,
            row.origin: {
                "text": "User-agent: *\nDisallow: /",
                "failed": True,
                "at": (row.fetched_at or row.created_at).isoformat(),
            },
        }


def process(
    repo: Repository, job: Job, run: Run, row: Frontier, artifact: Artifact, body: bytes
) -> None:
    headers = artifact.headers
    if artifact.status_code in {429, 500, 502, 503, 504} and row.attempts < 3:
        row.available_at = clock(repo) + timedelta(
            seconds=retry_delay(headers.get("retry-after"), row.attempts)
        )
        return
    if artifact.status_code in {301, 302, 303, 307, 308} and row.kind != Kind.PAGE:
        try:
            target = normalize(headers.get("location", ""), row.fetch_url)
            Policy(frozenset(run.hosts)).target(target)
            if (
                not headers.get("location")
                or row.redirects >= 5
                or (
                    row.fetch_url.startswith("https:")
                    and not target.startswith("https:")
                )
            ):
                raise FetchError("CRAWL_REDIRECT_LIMIT")
            row.fetch_url, row.redirects = target, row.redirects + 1
            return
        except (FetchError, ValueError):
            fail_item(run, row, "CRAWL_REDIRECT_BLOCKED")
            return
    row.state, row.reason = State.DONE, None
    if row.kind == Kind.ROBOTS:
        if 200 <= artifact.status_code < 300:
            text = body.decode("utf-8-sig")
        elif 400 <= artifact.status_code < 500 and artifact.status_code not in {
            401,
            403,
            429,
        }:
            text = ""
        else:
            fail_item(run, row, "CRAWL_ROBOTS_UNREACHABLE")
            return
        policy = robots.parse(text)
        run.robots = {
            **run.robots,
            row.origin: {
                "text": text,
                "at": artifact.fetched_at.isoformat(),
                "failed": False,
            },
        }
        for url in policy.sitemaps:
            enqueue(repo, run, url, Kind.SITEMAP, base=row.url)
    elif row.kind == Kind.SITEMAP:
        if artifact.status_code == 404 and row.optional:
            return
        if not 200 <= artifact.status_code < 300:
            fail_item(run, row, "CRAWL_SITEMAP_UNAVAILABLE")
            return
        index, urls = extract.sitemap(body)
        for url in urls:
            enqueue(
                repo,
                run,
                url,
                Kind.SITEMAP if index else Kind.PAGE,
                base=row.fetch_url,
                discovery="sitemap",
            )
    else:
        source = page(repo, run, row.url)
        observations: dict[str, object] = {
            "schema_version": 1,
            "x_robots_tag": headers.get("x-robots-tag"),
            "extraction": "not_applicable",
        }
        if artifact.status_code in {301, 302, 303, 307, 308}:
            observations["location"] = headers.get("location")
            if row.redirects >= 5 or not headers.get("location"):
                fail_item(run, row, "CRAWL_REDIRECT_LIMIT")
            else:
                target = normalize(headers["location"], row.fetch_url)
                if row.url.startswith("https:") and not target.startswith("https:"):
                    fail_item(run, row, "CRAWL_REDIRECT_BLOCKED")
                elif (
                    enqueue(
                        repo,
                        run,
                        target,
                        Kind.PAGE,
                        row.depth,
                        redirects=row.redirects + 1,
                        discovery="redirect",
                    )
                    is None
                ):
                    fail_item(run, row, "CRAWL_REDIRECT_BLOCKED")
        elif artifact.content_type.split(";", 1)[0].strip().lower() in {
            "text/html",
            "application/xhtml+xml",
        }:
            parsed, links = extract.html(body, artifact.content_type)
            observations.update(parsed)
            observations["extraction"] = "html"
            if parsed["extraction_limited"]:
                fail_item(run, row, "CRAWL_EXTRACTION_LIMIT")
            base = (
                normalize(str(parsed["base"]), row.fetch_url)
                if parsed["base"]
                else row.fetch_url
            )
            grouped: dict[str, Edge] = {}
            for link in links:
                try:
                    target = normalize(str(link["href"]), base)
                except (FetchError, ValueError):
                    continue
                discovered = enqueue(repo, run, target, Kind.PAGE, row.depth + 1)
                target_page = page(repo, run, target) if discovered else None
                fingerprint = digest(
                    json.dumps(
                        [
                            str(source.id),
                            target,
                            link["anchor"],
                            link["placement"],
                            link["rel"],
                        ],
                        ensure_ascii=False,
                    )
                )
                if fingerprint in grouped:
                    grouped[fingerprint].occurrences += 1
                else:
                    grouped[fingerprint] = Edge(
                        workspace_id=run.workspace_id,
                        project_id=run.project_id,
                        run_id=run.id,
                        source_page_id=source.id,
                        target_page_id=target_page.id if target_page else None,
                        target_url=target,
                        anchor=str(link["anchor"]),
                        placement=str(link["placement"]),
                        rel=[str(x) for x in link["rel"]]
                        if isinstance(link["rel"], list)
                        else [],
                        fingerprint=fingerprint,
                        occurrences=1,
                    )
            # A failed/partial prior observation is never overwritten. Continuation
            # copied edges are already present, so skip exact inherited identities.
            for fingerprint, edge in grouped.items():
                if (
                    repo.session.scalar(
                        select(Edge.id).where(
                            Edge.run_id == run.id, Edge.fingerprint == fingerprint
                        )
                    )
                    is None
                ):
                    repo.session.add(edge)
        if artifact.status_code >= 500 or artifact.status_code == 429:
            fail_item(run, row, "CRAWL_HTTP_UNAVAILABLE")
        repo.session.add(
            Snapshot(
                workspace_id=run.workspace_id,
                project_id=run.project_id,
                run_id=run.id,
                page_id=source.id,
                artifact_id=artifact.id,
                observations=observations,
            )
        )


def retry_delay(value: str | None, attempt: int) -> float:
    from datetime import UTC, datetime
    from email.utils import parsedate_to_datetime

    delay = float(2 ** min(attempt, 3))
    if value:
        try:
            delay = max(
                delay,
                float(value)
                if value.isdigit()
                else (parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds(),
            )
        except (ValueError, TypeError, OverflowError):
            pass
    return min(3600.0, max(1.0, delay))
