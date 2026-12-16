"""Grant intent survives callback rollback. Recovery never replays Google requests."""

import asyncio
from uuid import UUID

from sqlalchemy import select

from seo_optimus_backend.gsc.models import GoogleGrant
from seo_optimus_backend.gsc.oauth import GoogleOAuth
from seo_optimus_backend.identity.repository import (
    AccessError,
    Repository,
    worker_repository,
)
from seo_optimus_backend.identity.schemas import Permission
from seo_optimus_backend.jobs.service import clock


def reserve(repo: Repository, project: UUID, ref: UUID) -> None:
    workspace = repo.project(project, Permission.ADMIN).workspace_id
    # Commit only the opaque intent, never the outer request's transaction.
    with worker_repository(
        repo.session.get_bind().engine,
        actor_id=repo.actor,
        project_id=project,
        permission=Permission.ADMIN,
        request_id=repo.request_id,
    ) as scoped:
        scoped.session.add(
            GoogleGrant(
                id=ref,
                workspace_id=workspace,
                project_id=project,
                actor_id=repo.actor,
                status="pending",
            )
        )
        scoped.audit("gsc.oauth.pending", ref)


def _locked(repo: Repository, project: UUID, ref: UUID) -> GoogleGrant:
    repo.project(project, Permission.ADMIN)
    grant = repo.session.scalar(
        select(GoogleGrant)
        .where(GoogleGrant.project_id == project, GoogleGrant.id == ref)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if grant is None:
        raise AccessError()
    return grant


def recover(
    repo: Repository,
    project: UUID,
    ref: UUID,
    adapter: GoogleOAuth,
    *,
    check_receipt: bool = False,
) -> str:
    grant = _locked(repo, project, ref)
    if grant.status == "revoked":
        return grant.status
    status = adapter.stored_status(repo, project, ref, check_receipt=check_receipt)
    if status == "missing":
        if grant.status == "pending":
            return grant.status
        status = "quarantined"
    if grant.status == "quarantined" and status == "active":
        raise AccessError("GSC_GRANT_CONFLICT", 409)
    if grant.status != status:
        grant.status = status
        grant.updated_at = clock(repo)
        repo.audit(
            {
                "active": "gsc.oauth.authorized",
                "quarantined": "gsc.oauth.quarantined",
                "revoked": "gsc.oauth.reconciled",
            }[status],
            ref,
        )
        repo.session.flush()
    return grant.status


def revoke(repo: Repository, project: UUID, ref: UUID, adapter: GoogleOAuth) -> str:
    """One attempt per grant; local evidence survives SQL rollback."""
    grant = _locked(repo, project, ref)
    if grant.status == "pending":
        raise AccessError("GSC_GRANT_PENDING", 409)
    if grant.status != "active":
        return grant.status
    # A previous transaction may have rolled back after dispatch.
    if adapter.stored_status(repo, project, ref) != "active":
        return recover(repo, project, ref, adapter)
    try:
        asyncio.run(adapter.revoke(repo, project, ref))
    except AccessError as exc:
        if exc.code not in {"GSC_OAUTH_OUTCOME_UNKNOWN", "GSC_OAUTH_REJECTED"}:
            raise
        grant.status = "quarantined"
        repo.audit("gsc.oauth.quarantined", ref)
    else:
        grant.status = "revoked"
    grant.updated_at = clock(repo)
    repo.session.flush()
    return grant.status


def rotate(repo: Repository, project: UUID, ref: UUID, adapter: GoogleOAuth) -> bool:
    grant = _locked(repo, project, ref)
    if grant.status not in {"active", "quarantined"}:
        raise AccessError("GSC_GRANT_INACTIVE", 409)
    changed = adapter.rotate(repo, project, ref)
    # Repeated verification also records a successful retry after a SQL rollback.
    repo.audit("gsc.oauth.key_verified", ref)
    return changed
