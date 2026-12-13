"""Immutable report inputs/results; job cursor and output commit atomically."""

from typing import Literal, cast
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import aliased

from seo_optimus_backend.audit.models import Audit, Finding, Issue
from seo_optimus_backend.audit.rules import (
    PAGE_RULES,
    RULES,
    VERSION,
    Context,
    Target,
    Verdict,
    bounded,
    change,
    evaluate,
    fingerprint,
    priority,
    verdict,
)
from seo_optimus_backend.audit.rules import (
    url as observation_url,
)
from seo_optimus_backend.audit.schemas import (
    AuditInput,
    AuditOut,
    ComparisonItem,
    ComparisonOut,
    Coverage,
    FindingOut,
    IssueOut,
    Priority,
    Result,
    Severity,
)
from seo_optimus_backend.crawl.models import Artifact, Edge, Frontier, Page, Snapshot
from seo_optimus_backend.crawl.schemas import Source
from seo_optimus_backend.crawl.service import get_run, valid_lease
from seo_optimus_backend.crawl.urls import digest
from seo_optimus_backend.enrichment.models import Item
from seo_optimus_backend.enrichment.service import get_enrichment
from seo_optimus_backend.identity.repository import AccessError, Repository
from seo_optimus_backend.identity.schemas import Permission
from seo_optimus_backend.jobs.models import Job
from seo_optimus_backend.jobs.schemas import TERMINAL, EventType
from seo_optimus_backend.jobs.service import clock, event, finish, step, wake
from seo_optimus_backend.jobs.states import JobStatus


def get_audit(repo: Repository, project: UUID, resource: UUID) -> Audit:
    repo.project(project)
    row = repo.session.scalar(
        select(Audit).where(Audit.project_id == project, Audit.id == resource)
    )
    if row is None:
        raise AccessError()
    return row


def initialize(repo: Repository, job: Job, data: AuditInput) -> None:
    repo.project(job.project_id, Permission.EDIT)
    crawl = get_run(repo, job.project_id, data.crawl_run_id)
    if crawl.source != Source.SYNTHETIC:
        raise AccessError("AUDIT_LIVE_DISABLED", 409)
    parent = repo.session.get(Job, crawl.job_id)
    assert parent is not None
    if parent.status not in TERMINAL:
        raise AccessError("AUDIT_SOURCE_NOT_TERMINAL", 409)
    if data.enrichment_id:
        enrichment = get_enrichment(repo, job.project_id, data.enrichment_id)
        enriched_job = repo.session.get(Job, enrichment.job_id)
        assert enriched_job is not None
        if enrichment.crawl_run_id != crawl.id:
            raise AccessError("AUDIT_ENRICHMENT_MISMATCH", 409)
        if enriched_job.status not in TERMINAL:
            raise AccessError("AUDIT_SOURCE_NOT_TERMINAL", 409)
    previous_id = job.retry_of or data.resumed_from_id
    if previous_id:
        previous = get_audit(repo, job.project_id, previous_id)
        old_job = repo.session.get(Job, previous.job_id)
        assert old_job is not None
        if old_job.status not in {
            JobStatus.PARTIAL,
            JobStatus.CANCELED,
            JobStatus.FAILED,
        }:
            raise AccessError("AUDIT_NOT_RESUMABLE", 409)
        if (
            previous.crawl_run_id != crawl.id
            or previous.enrichment_id != data.enrichment_id
        ):
            raise AccessError("AUDIT_RESUME_MISMATCH", 409)
    counts = dict(
        repo.session.execute(
            select(Frontier.kind, func.count())
            .where(Frontier.run_id == crawl.id)
            .group_by(Frontier.kind)
        ).all()
    )
    subjects = sum(counts.values()) + 1
    expected = (
        counts.get("page", 0) * len(PAGE_RULES)
        + counts.get("robots", 0)
        + counts.get("sitemap", 0)
        + 1
    )
    repo.session.add(
        Audit(
            id=job.id,
            job_id=job.id,
            workspace_id=job.workspace_id,
            project_id=job.project_id,
            crawl_run_id=crawl.id,
            enrichment_id=data.enrichment_id,
            resumed_from_id=previous_id,
            registry_version=VERSION,
            mode=crawl.mode,
            source_complete=parent.status == JobStatus.SUCCEEDED and crawl.omitted == 0,
            subjects=subjects,
            expected=expected,
            rules_snapshot=[r.output().model_dump(mode="json") for r in RULES.values()],
        )
    )
    repo.session.flush()
    job.result_ref = {"type": "audit", "id": str(job.id), "discovered": subjects}


def results(
    repo: Repository, run: Audit, *, required_only: bool = False
) -> dict[str, int]:
    query = select(Finding.result, func.count()).where(Finding.audit_id == run.id)
    if required_only:
        required = [str(r["id"]) for r in run.rules_snapshot if r["required"]]
        query = query.where(Finding.rule_id.in_(required))
    return dict(repo.session.execute(query.group_by(Finding.result)).all())


def coverage(repo: Repository, run: Audit) -> Coverage:
    job = repo.session.get(Job, run.job_id)
    assert job is not None
    counts = results(repo, run)
    known = sum(n for state, n in counts.items() if state != Result.UNKNOWN)
    reasons = []
    if not run.source_complete:
        reasons.append("CRAWL_INCOMPLETE")
    if job.processed < run.subjects:
        reasons.append("RULE_BATCHES_PENDING")
    if results(repo, run, required_only=True).get(Result.UNKNOWN, 0):
        reasons.append("REQUIRED_OBSERVATIONS_UNKNOWN")
    if sum(counts.values()) != run.expected:
        reasons.append("RULE_RESULTS_MISSING")
    if (
        job.status in {JobStatus.CANCELED, JobStatus.FAILED}
        or job.error_code == "AUDIT_DEADLINE"
    ):
        reasons.append("AUDIT_INTERRUPTED")
    return Coverage(
        subjects=run.subjects,
        processed=job.processed,
        expected=run.expected,
        evaluated=sum(counts.values()),
        passed=counts.get(Result.PASS, 0),
        failed=counts.get(Result.FAIL, 0),
        unknown=counts.get(Result.UNKNOWN, 0),
        not_applicable=counts.get(Result.NA, 0),
        ratio=known / run.expected if run.expected else None,
        source_complete=run.source_complete,
        complete=not reasons,
        reasons=reasons,
    )


def output(repo: Repository, run: Audit) -> AuditOut:
    job = repo.session.get(Job, run.job_id)
    assert job is not None
    return AuditOut(
        id=run.id,
        project_id=run.project_id,
        crawl_run_id=run.crawl_run_id,
        enrichment_id=run.enrichment_id,
        resumed_from_id=run.resumed_from_id,
        registry_version=run.registry_version,
        mode=cast(Literal["full", "quick"], run.mode),
        status=JobStatus(job.status),
        coverage=coverage(repo, run),
        error_code=job.error_code,
        created_at=run.created_at,
        issues=repo.session.scalar(
            select(func.count()).select_from(Issue).where(Issue.audit_id == run.id)
        )
        or 0,
    )


def finding_output(row: Finding) -> FindingOut:
    return FindingOut(
        id=row.id,
        fingerprint=row.fingerprint,
        rule_id=row.rule_id,
        rule_version=row.rule_version,
        url=row.url,
        result=Result(row.result),
        reason=row.reason,
        severity=Severity(row.severity),
        confidence=row.confidence,
        evidence=row.evidence,
        recommendation=row.recommendation,
        observed_at=row.observed_at,
        evaluated_at=row.created_at,
    )


def issue_output(repo: Repository, row: Issue) -> IssueOut:
    finding = repo.session.get(Finding, row.finding_id)
    assert finding is not None
    return IssueOut(
        id=row.id,
        rule_id=row.rule_id,
        rule_version=row.rule_version,
        fingerprint=row.fingerprint,
        severity=Severity(row.severity),
        priority=Priority(row.priority),
        score=row.score,
        confidence=row.confidence,
        affected_count=row.affected_count,
        components=row.components,
        recommendation=finding.recommendation,
        evidence=finding.evidence,
    )


def source(
    repo: Repository, run: Audit, row: Frontier
) -> tuple[Context, Snapshot | None, dict[str, Item]]:
    snapshot = repo.session.scalar(
        select(Snapshot)
        .join(Page, Page.id == Snapshot.page_id)
        .where(
            Snapshot.run_id == run.crawl_run_id,
            Page.url_hash == row.url_hash,
            Page.normalized_url == row.url,
        )
    )
    artifact = repo.session.get(Artifact, snapshot.artifact_id) if snapshot else None
    observations = snapshot.observations if snapshot else {}
    cache: dict[str, Target | None] = {}

    def target(value: str) -> Target | None:
        if value not in cache:
            saved = repo.session.execute(
                select(Artifact.status_code, Snapshot.observations)
                .select_from(Snapshot)
                .join(Page, Page.id == Snapshot.page_id)
                .join(Artifact, Artifact.id == Snapshot.artifact_id)
                .where(
                    Snapshot.run_id == run.crawl_run_id,
                    Page.url_hash == digest(value),
                    Page.normalized_url == value,
                )
            ).first()
            cache[value] = Target(saved[0], saved[1]) if saved else None
        return cache[value]

    # SQL aggregates operate on this immutable source run; no site-wide Python graph.
    duplicates = None
    if observations.get("text_hash"):
        duplicates = repo.session.scalar(
            select(func.count())
            .select_from(Snapshot)
            .join(Artifact, Artifact.id == Snapshot.artifact_id)
            .where(
                Snapshot.run_id == run.crawl_run_id,
                Snapshot.observations["text_hash"].astext == observations["text_hash"],
                Artifact.status_code >= 200,
                Artifact.status_code < 300,
            )
        )
    links = []
    incoming = 0
    if snapshot:
        links = list(
            repo.session.scalars(
                select(Edge.target_url)
                .where(
                    Edge.run_id == run.crawl_run_id,
                    Edge.source_page_id == snapshot.page_id,
                )
                .distinct()
                .limit(2001)
            )
        )
        incoming = (
            repo.session.scalar(
                select(func.count())
                .select_from(Edge)
                .where(
                    Edge.run_id == run.crawl_run_id,
                    Edge.target_url == row.url,
                    Edge.source_page_id != snapshot.page_id,
                )
            )
            or 0
        )
    crawl = get_run(repo, run.project_id, run.crawl_run_id)
    items = {}
    if run.enrichment_id and snapshot:
        items = {
            i.method: i
            for i in repo.session.scalars(
                select(Item).where(
                    Item.enrichment_id == run.enrichment_id,
                    Item.source_snapshot_id == snapshot.id,
                )
            )
        }
    js, psi = items.get("js"), items.get("psi")
    # Preload bounded target candidates in one scoped query, avoiding a SQL query
    # for each of up to 2,000 links / 500 alternates. Redirect hops stay bounded6.
    candidates = set(links)
    document_base = observation_url(observations.get("base"), row.url) or row.url
    for key in ("canonicals", "hreflang"):
        entries = observations.get(key)
        if isinstance(entries, list):
            for entry in entries:
                value = entry.get("url") if isinstance(entry, dict) else entry
                normalized = observation_url(value, document_base)
                if normalized:
                    candidates.add(normalized)
    location = observation_url(observations.get("location"), row.url)
    if location:
        candidates.add(location)
    cache.update({value: None for value in candidates})
    if candidates:
        for value, status, facts in repo.session.execute(
            select(Page.normalized_url, Artifact.status_code, Snapshot.observations)
            .select_from(Snapshot)
            .join(Page, Page.id == Snapshot.page_id)
            .join(Artifact, Artifact.id == Snapshot.artifact_id)
            .where(
                Snapshot.run_id == run.crawl_run_id,
                Page.url_hash.in_([digest(v) for v in candidates]),
            )
        ):
            if value in candidates:
                cache[value] = Target(status, facts)
    psi_result = (psi.result or {}).get("observations") if psi else None
    return (
        Context(
            url=row.url,
            kind=row.kind,
            state=row.state,
            reason=row.reason,
            status=artifact.status_code if artifact else row.status_code,
            optional=row.optional,
            observations=observations,
            extraction=str(observations["extraction"])
            if "extraction" in observations
            else None,
            target=target,
            duplicates=duplicates,
            links=[value for value in links if urlsplit(value).hostname in crawl.hosts],
            links_complete=len(links) <= 2000,
            incoming=incoming,
            sitemap_discovered=(row.discovery == "sitemap") if row.discovery else None,
            source_complete=run.source_complete,
            root=row.url == crawl.start_url,
            js_state=js.state if js else None,
            js_result=js.result if js else None,
            psi_state=psi.state if psi else None,
            psi_result=psi_result if isinstance(psi_result, dict) else None,
            enrichment_requested=run.enrichment_id is not None,
        ),
        snapshot,
        items,
    )


def save(
    repo: Repository,
    run: Audit,
    name: str,
    url: str,
    result: Verdict,
    *,
    row: Frontier | None = None,
    snapshot: Snapshot | None = None,
    item: Item | None = None,
) -> None:
    rule = RULES[name]
    observed_at = item.observed_at if item else row.fetched_at if row else None
    evidence: dict[str, object] = {
        "url": url,
        "crawl_run_id": str(run.crawl_run_id),
        "frontier_id": str(row.id) if row else None,
        "snapshot_id": str(snapshot.id) if snapshot else None,
        "enrichment_item_id": str(item.id) if item else None,
        "fields": list(rule.fields),
        "observed": bounded(result.observed),
        "expected": rule.expected,
        "observed_at": observed_at.isoformat() if observed_at else None,
        "excerpts_bounded": True,
    }
    repo.session.add(
        Finding(
            workspace_id=run.workspace_id,
            project_id=run.project_id,
            audit_id=run.id,
            frontier_id=row.id if row else None,
            snapshot_id=snapshot.id if snapshot else None,
            enrichment_item_id=item.id if item else None,
            fingerprint=fingerprint(name, url),
            rule_id=name,
            rule_version=rule.version,
            url=url,
            result=result.result,
            reason=result.reason,
            severity=rule.severity,
            confidence=result.confidence,
            evidence=[evidence],
            observed_at=observed_at,
            recommendation=rule.recommendation,
        )
    )


def systemic(repo: Repository, run: Audit) -> None:
    crawl = get_run(repo, run.project_id, run.crawl_run_id)
    eligible = (
        repo.session.scalar(
            select(func.count())
            .select_from(Snapshot)
            .join(Artifact, Artifact.id == Snapshot.artifact_id)
            .where(
                Snapshot.run_id == crawl.id,
                Artifact.status_code >= 200,
                Artifact.status_code < 300,
                Snapshot.observations["extraction"].astext == "html",
            )
        )
        or 0
    )
    excluded = (
        repo.session.scalar(
            select(func.count())
            .select_from(Finding)
            .where(
                Finding.audit_id == run.id,
                Finding.rule_id == "page.indexability",
                Finding.result == Result.FAIL,
                Finding.reason == "NOINDEX",
            )
        )
        or 0
    )
    root_excluded = (
        repo.session.scalar(
            select(Finding.id).where(
                Finding.audit_id == run.id,
                Finding.rule_id == "page.indexability",
                Finding.url == crawl.start_url,
                Finding.reason == "NOINDEX",
            )
        )
        is not None
    )
    confirmed = (
        run.source_complete
        and run.mode == "full"
        and eligible >= 2
        and eligible == excluded
        and root_excluded
    )
    js_uncertain = (
        repo.session.scalar(
            select(func.count())
            .select_from(Finding)
            .where(
                Finding.audit_id == run.id,
                Finding.rule_id == "js.consistency",
                Finding.result.in_([Result.FAIL, Result.UNKNOWN]),
            )
        )
        or 0
    )
    confirmed = confirmed and js_uncertain == 0
    if confirmed:
        result = verdict(
            Result.FAIL,
            "CONFIRMED_DISCOVERED_SCOPE_NOINDEX",
            eligible=eligible,
            noindex=excluded,
            source_complete=True,
        )
    elif (
        not run.source_complete
        or eligible == 0
        or (eligible == excluded and js_uncertain)
    ):
        result = verdict(
            Result.UNKNOWN,
            "SYSTEMIC_SCOPE_UNCONFIRMED",
            eligible=eligible,
            noindex=excluded,
            source_complete=run.source_complete,
        )
    else:
        result = verdict(
            Result.PASS,
            "NO_CONFIRMED_SYSTEMIC_NOINDEX",
            eligible=eligible,
            noindex=excluded,
        )
    save(repo, run, "site.noindex", crawl.start_url, result)


def group(repo: Repository, run: Audit) -> None:
    crawl = get_run(repo, run.project_id, run.crawl_run_id)
    denominator = max(crawl.discovered, 1)
    rows = repo.session.execute(
        select(Finding.rule_id, func.count(), func.min(Finding.confidence))
        .where(Finding.audit_id == run.id, Finding.result == Result.FAIL)
        .group_by(Finding.rule_id)
    ).all()
    for name, count, confidence in rows:
        rule = RULES[name]
        representative = repo.session.scalar(
            select(Finding)
            .where(
                Finding.audit_id == run.id,
                Finding.rule_id == name,
                Finding.result == Result.FAIL,
            )
            .order_by(Finding.id)
            .limit(1)
        )
        assert representative is not None and confidence is not None
        score, band, components = priority(
            rule.impact,
            min(count / denominator, 1),
            confidence,
            rule.ease,
            systemic=name == "site.noindex",
        )
        repo.session.add(
            Issue(
                workspace_id=run.workspace_id,
                project_id=run.project_id,
                audit_id=run.id,
                finding_id=representative.id,
                rule_id=name,
                rule_version=rule.version,
                fingerprint=digest(name + "\n" + rule.version),
                severity=rule.severity,
                priority=band,
                score=score,
                confidence=confidence,
                affected_count=count,
                components=components,
            )
        )


def batch(repo: Repository, job: Job, token: UUID) -> None:
    if not valid_lease(repo, job, token):
        return
    run = get_audit(repo, job.project_id, job.id)
    if run.registry_version != VERSION:
        finish(repo, job, JobStatus.FAILED, "AUDIT_REGISTRY_UNAVAILABLE")
        return
    query = select(Frontier).where(Frontier.run_id == run.crawl_run_id)
    cursor = (job.result_ref or {}).get("cursor")
    if cursor:
        query = query.where(Frontier.id > UUID(str(cursor)))
    row = repo.session.scalar(query.order_by(Frontier.id).limit(1))
    if row:
        context, snapshot, items = source(repo, run, row)
        names = PAGE_RULES if row.kind == "page" else ("discovery." + row.kind,)
        for name in names:
            save(
                repo,
                run,
                name,
                row.url,
                evaluate(name, context),
                row=row,
                snapshot=snapshot,
                item=items.get("js")
                if name == "js.consistency"
                else items.get("psi")
                if name == "psi.lab"
                else None,
            )
        job.result_ref = {**(job.result_ref or {}), "cursor": str(row.id)}
    else:
        systemic(repo, run)
    # The job lock and lease cover this bounded SQL-only batch. Nothing external
    # is submitted; a rollback discards both cursor and results.
    if not valid_lease(repo, job, token):
        raise RuntimeError("AUDIT_LEASE_EXPIRED")
    job.processed += 1
    repo.session.flush()
    job.heartbeat_at = clock(repo)
    event(repo, job, EventType.PROGRESS)
    if not row:
        group(repo, run)
        complete = coverage(repo, run).complete
        finish(
            repo,
            job,
            JobStatus.SUCCEEDED if complete else JobStatus.PARTIAL,
            None if complete else "AUDIT_INCOMPLETE",
        )
    else:
        job.status, job.available_at = JobStatus.QUEUED, clock(repo)
        current = step(repo, job)
        current.status, current.lease_token, current.lease_until = (
            JobStatus.QUEUED,
            None,
            None,
        )
        wake(repo, job)


def compare(
    repo: Repository, current: Audit, baseline: Audit, limit: int, cursor: str | None
) -> ComparisonOut:
    reasons = []
    a, b = repo.session.get(Job, current.job_id), repo.session.get(Job, baseline.job_id)
    assert a is not None and b is not None
    if a.status not in TERMINAL or b.status not in TERMINAL:
        raise AccessError("AUDIT_COMPARE_NOT_TERMINAL", 409)
    if current.registry_version != baseline.registry_version:
        reasons.append("RULE_VERSION_MISMATCH")
    if current.mode != baseline.mode:
        reasons.append("SCOPE_MODE_MISMATCH")
    cohorts = []
    for run in (current, baseline):
        enriched_job = (
            repo.session.get(Job, run.enrichment_id) if run.enrichment_id else None
        )
        cohorts.append(
            {k: enriched_job.payload.get(k) for k in ("strategy", "limits")}
            if enriched_job
            else None
        )
    if cohorts[0] != cohorts[1]:
        reasons.append("ENRICHMENT_COHORT_MISMATCH")
    before, after = aliased(Finding), aliased(Finding)
    # Run predicates inside subqueries are essential: a FULL JOIN ON predicate
    # would otherwise expose unmatched rows from other reports in this project.
    left = select(before).where(before.audit_id == baseline.id).subquery()
    right = select(after).where(after.audit_id == current.id).subquery()
    old, new = aliased(Finding, left), aliased(Finding, right)
    key = func.coalesce(old.fingerprint, new.fingerprint)
    query = select(old, new).select_from(
        left.join(right, old.fingerprint == new.fingerprint, full=True)
    )
    if cursor:
        query = query.where(key > cursor)
    rows = repo.session.execute(query.order_by(key).limit(limit + 1)).all()
    items = []
    for previous, following in rows[:limit]:
        row = following or previous
        prior = Result(previous.result) if previous else None
        following_result = Result(following.result) if following else None
        item_change = change(prior, following_result, not reasons)
        items.append(
            ComparisonItem(
                fingerprint=row.fingerprint,
                rule_id=row.rule_id,
                url=row.url,
                before=prior,
                after=following_result,
                change=item_change,
                reason="COHORT_MISMATCH"
                if reasons
                else "MISSING_OR_UNKNOWN_OBSERVATION"
                if item_change == "inconclusive"
                else "MATCHED_RULE_AND_URL",
                before_finding_id=previous.id if previous else None,
                after_finding_id=following.id if following else None,
            )
        )
    return ComparisonOut(
        baseline_id=baseline.id,
        current_id=current.id,
        comparable=not reasons,
        reasons=reasons,
        items=items,
        next_cursor=items[-1].fingerprint if len(rows) > limit else None,
    )
