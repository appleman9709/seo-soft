"""One bounded request per fenced job delivery. SQL remains the source of truth."""

from collections.abc import Callable
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import Engine, case, select, text

from seo_optimus_backend.crawl import fixture, robots
from seo_optimus_backend.crawl.models import Artifact, Frontier, Run
from seo_optimus_backend.crawl.schemas import CrawlInput, Kind, State, StorageState
from seo_optimus_backend.crawl.service import (
    counts,
    enqueue,
    fail_item,
    process,
    retry_delay,
    valid_lease,
    yield_batch,
)
from seo_optimus_backend.crawl.urls import origin
from seo_optimus_backend.identity.repository import Repository, worker_repository
from seo_optimus_backend.identity.schemas import Permission
from seo_optimus_backend.jobs.models import Job
from seo_optimus_backend.jobs.service import clock, get_job
from seo_optimus_backend.safe_fetch import Fetched, FetchError, Policy, fetch
from seo_optimus_backend.storage import Kind as ObjectKind
from seo_optimus_backend.storage import ObjectRef, ScopedStorage, StorageError, local_s3

Transport = Callable[[str, int], Fetched]


def public_transport(policy: Policy) -> Transport:
    """Single hop: crawler checks robots and rate admission before every redirect."""
    return lambda url, _attempt: fetch(url, policy, follow_redirects=False)


def host_slot(
    repo: Repository, row: Frontier, token: UUID, delay: float, *, release: bool = False
) -> datetime | None:
    value = repo.session.scalar(
        text("SELECT public.crawl_host_slot(:id,:token,:delay,:release)"),
        {"id": row.id, "token": token, "delay": delay, "release": release},
    )
    return value if isinstance(value, datetime) else None


def select_item(
    repo: Repository, job: Job, run: Run, token: UUID
) -> tuple[Frontier | None, float]:
    data = CrawlInput.model_validate(job.payload)
    row = repo.session.scalar(
        select(Frontier)
        .where(Frontier.run_id == run.id, Frontier.state == State.QUEUED)
        .order_by(
            case(
                (Frontier.kind == Kind.ROBOTS, 0),
                (Frontier.kind == Kind.SITEMAP, 1),
                else_=2,
            ),
            Frontier.available_at,
            Frontier.url,
        )
        .limit(1)
    )
    if row is None:
        yield_batch(repo, job, run)
        return None, 1.0
    now = clock(repo)
    if row.available_at > now:
        yield_batch(repo, job, run, available_at=row.available_at - now)
        return None, 1.0
    # Reconcile a saved response before new requests or changing its identity.
    pending = repo.session.scalar(
        select(Artifact.id)
        .where(Artifact.frontier_id == row.id, Artifact.state != StorageState.READY)
        .limit(1)
    )
    if pending:
        return row, 1.0
    values = counts(repo, run)
    processed = sum(values.get(x, 0) for x in (State.DONE, State.FAILED))
    documents = (
        repo.session.scalar(
            select(text("count(*)"))
            .select_from(Frontier)
            .where(
                Frontier.run_id == run.id,
                Frontier.kind != Kind.PAGE,
                Frontier.state == State.DONE,
            )
        )
        or 0
    )
    reason = None
    if run.bytes_received >= data.limits.max_bytes:
        reason = "CRAWL_BYTE_LIMIT"
    elif processed >= data.url_limit:
        reason = "CRAWL_URL_LIMIT"
    elif row.kind != Kind.PAGE and int(documents) >= data.limits.max_documents:
        reason = "CRAWL_DOCUMENT_LIMIT"
    elif row.kind == Kind.PAGE and row.depth > data.limits.max_depth:
        reason = "CRAWL_DEPTH_LIMIT"
    if reason:
        row.state, row.reason = State.DEFERRED, reason
        yield_batch(repo, job, run)
        return None, 1.0
    delay = 1.0
    if row.kind != Kind.ROBOTS:
        target_origin = origin(row.fetch_url)
        saved = run.robots.get(target_origin)
        if not isinstance(saved, dict):
            guard = enqueue(repo, run, target_origin + "/robots.txt", Kind.ROBOTS)
            if guard is None or guard.state == State.DEFERRED:
                row.state, row.reason = State.DEFERRED, "CRAWL_ROBOTS_UNAVAILABLE"
            yield_batch(repo, job, run)
            return None, delay
        observed = datetime.fromisoformat(str(saved["at"]))
        if now - observed > timedelta(hours=24) and not saved.get("failed"):
            guard = enqueue(repo, run, target_origin + "/robots.txt", Kind.ROBOTS)
            assert guard is not None
            guard.state, guard.fetch_url, guard.redirects = State.QUEUED, guard.url, 0
            run.robots = {k: v for k, v in run.robots.items() if k != target_origin}
            yield_batch(repo, job, run)
            return None, delay
        policy = robots.parse(str(saved["text"]))
        delay = policy.delay
        if not policy.allowed(row.fetch_url):
            row.state, row.reason = State.BLOCKED, "CRAWL_ROBOTS_BLOCKED"
            yield_batch(repo, job, run)
            return None, delay
    wait = host_slot(repo, row, token, delay)
    if wait:
        yield_batch(repo, job, run, available_at=max(timedelta(0), wait - clock(repo)))
        return None, delay
    row.attempts += 1
    return row, delay


def run(
    runtime: Engine,
    actor: UUID,
    project: UUID,
    job_id: UUID,
    token: UUID,
    transport: Transport | None = None,
) -> None:
    # Each context independently rechecks saved actor/project membership and RLS.
    with worker_repository(
        runtime,
        actor_id=actor,
        project_id=project,
        permission=Permission.EDIT,
        request_id=job_id,
    ) as repo:
        job = get_job(repo, project, job_id, edit=True)
        if not valid_lease(repo, job, token):
            return
        crawl = repo.session.get(Run, job.id)
        assert crawl is not None
        if job.cancel_requested:
            yield_batch(repo, job, crawl)
            return
        row, delay = select_item(repo, job, crawl, token)
        if row is None:
            return
        item_id, url, attempt = row.id, row.fetch_url, row.attempts
        pending = repo.session.scalar(
            select(Artifact.id)
            .where(Artifact.frontier_id == row.id, Artifact.state != StorageState.READY)
            .limit(1)
        )
        data = CrawlInput.model_validate(job.payload)
        remaining = data.limits.max_bytes - crawl.bytes_received
        policy = Policy(
            frozenset(crawl.hosts), max_bytes=min(2 * 1024 * 1024, max(1, remaining))
        )
        chosen = transport or (
            fixture.response if data.synthetic else public_transport(policy)
        )
    if not pending:
        result: Fetched | None = None
        code: str | None = None
        try:
            result = chosen(url, attempt)
            if len(result.body) > policy.max_bytes:
                raise FetchError("FETCH_BYTE_LIMIT")
        except FetchError as error:
            code = error.code
        with worker_repository(
            runtime,
            actor_id=actor,
            project_id=project,
            permission=Permission.EDIT,
            request_id=job_id,
        ) as repo:
            job = get_job(repo, project, job_id, edit=True)
            if not valid_lease(repo, job, token):
                return
            crawl, row = (
                repo.session.get(Run, job.id),
                repo.session.get(Frontier, item_id),
            )
            assert crawl is not None and row is not None
            if result is not None and result.status in {429, 500, 502, 503, 504}:
                delay = max(
                    delay, retry_delay(dict(result.headers).get("retry-after"), attempt)
                )
            host_slot(repo, row, token, delay, release=True)
            if code:
                if (
                    code in {"FETCH_UNAVAILABLE", "FETCH_DNS_FAILED", "FETCH_TIMEOUT"}
                    and row.attempts < 3
                ):
                    row.available_at = clock(repo) + timedelta(
                        seconds=retry_delay(None, row.attempts)
                    )
                else:
                    fail_item(crawl, row, code)
                yield_batch(repo, job, crawl)
                return
            assert result is not None
            ref = ScopedStorage(repo, project, local_s3()).prepare(
                uuid4(), ObjectKind.RAW, result.body
            )
            prepared = Artifact(
                id=uuid4(),
                workspace_id=job.workspace_id,
                project_id=project,
                frontier_id=row.id,
                attempt=row.attempts,
                state=StorageState.PREPARED,
                ref=ref.model_dump(mode="json"),
                body=result.body,
                status_code=result.status,
                content_type=result.content_type[:128],
                headers=dict(result.headers),
                fetched_at=clock(repo),
            )
            repo.session.add(prepared)
            repo.session.flush()
            pending = prepared.id
            crawl.bytes_received += len(result.body)
            row.status_code, row.fetched_at = result.status, prepared.fetched_at
    # Durable ref + body exist BEFORE PUT intent. A crash after SENDING permits
    # only readback. It never retries an external write with unknown outcome.
    with worker_repository(
        runtime,
        actor_id=actor,
        project_id=project,
        permission=Permission.EDIT,
        request_id=job_id,
    ) as repo:
        job = get_job(repo, project, job_id, edit=True)
        if not valid_lease(repo, job, token):
            return
        artifact = repo.session.get(Artifact, pending)
        assert artifact is not None
        will_put = artifact.state == StorageState.PREPARED
        artifact.state = StorageState.SENDING
    with worker_repository(
        runtime,
        actor_id=actor,
        project_id=project,
        permission=Permission.EDIT,
        request_id=job_id,
    ) as repo:
        job = get_job(repo, project, job_id, edit=True)
        if not valid_lease(repo, job, token):
            return
        crawl, row, artifact = (
            repo.session.get(Run, job.id),
            repo.session.get(Frontier, item_id),
            repo.session.get(Artifact, pending),
        )
        assert crawl is not None and row is not None and artifact is not None
        storage, ref = (
            ScopedStorage(repo, project, local_s3()),
            ObjectRef.model_validate(artifact.ref),
        )
        try:
            if will_put:
                assert artifact.body is not None
                storage.put(ref, artifact.body)
            body = storage.readback(ref)
        except StorageError:
            fail_item(crawl, row, "CRAWL_STORAGE_OUTCOME_UNKNOWN")
            yield_batch(repo, job, crawl)
            return
        artifact.state, artifact.body = StorageState.READY, None
        try:
            process(repo, job, crawl, row, artifact, body)
        except (FetchError, UnicodeError, ValueError) as error:
            fail_item(
                crawl,
                row,
                error.code if isinstance(error, FetchError) else "CRAWL_PARSE_FAILED",
            )
        yield_batch(repo, job, crawl)
