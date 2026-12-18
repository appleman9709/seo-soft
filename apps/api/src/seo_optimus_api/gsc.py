"""Local read-only GSC simulator. No Google account, token or network."""

import base64
import hashlib
import secrets
from datetime import timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import Field
from sqlalchemy import select

from seo_optimus_api.identity import Match, Repo
from seo_optimus_api.jobs import Key, accepted
from seo_optimus_backend.gsc.importer import SyncInput
from seo_optimus_backend.gsc.metrics import Comparison, MetricsQuery, metrics
from seo_optimus_backend.gsc.models import FixtureConnection
from seo_optimus_backend.gsc.reports import ReportPage, ReportQuery, report
from seo_optimus_backend.identity.repository import AccessError
from seo_optimus_backend.identity.schemas import Permission, Wire
from seo_optimus_backend.jobs.schemas import JobOut
from seo_optimus_backend.jobs.service import clock, submit


def local_only(request: Request) -> None:
    if not request.app.state.dev_auth_enabled:
        raise AccessError()


router = APIRouter(
    prefix="/api/v1/projects/{project_id}/gsc/fixture",
    dependencies=[Depends(local_only)],
)
PROPERTIES = ("sc-domain:example.com", "https://example.com/")
Nonce = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{43}$")]


class Begin(Wire):
    challenge: Nonce


class Grant(Wire):
    synthetic: Literal[True] = True
    state: Nonce
    code: Nonce
    scope: Literal["https://www.googleapis.com/auth/webmasters.readonly"] = (
        "https://www.googleapis.com/auth/webmasters.readonly"
    )


class Callback(Wire):
    state: Nonce
    code: Nonce
    verifier: Nonce


class Selection(Wire):
    property_id: str = Field(min_length=1, max_length=256)


class Connection(Wire):
    synthetic: Literal[True] = True
    id: UUID | None = None
    version: int | None = None
    properties: list[str] = Field(default_factory=list)
    property_id: str | None = None


def digest(value: str) -> bytes:
    return hashlib.sha256(value.encode("ascii")).digest()


def lookup(
    repo: Repo, project_id: UUID, *, lock: bool = True
) -> FixtureConnection | None:
    repo.project(project_id, Permission.ADMIN)
    query = select(FixtureConnection).where(FixtureConnection.project_id == project_id)
    return repo.session.scalar(query.with_for_update() if lock else query)


def output(row: FixtureConnection | None) -> Connection:
    if row is None or row.state_hash is not None:
        return Connection()
    return Connection(
        id=row.id,
        version=row.version,
        properties=list(PROPERTIES),
        property_id=row.property_id,
    )


@router.get("", operation_id="getFixtureGsc")
def read(project_id: UUID, repo: Repo) -> Connection:
    return output(lookup(repo, project_id, lock=False))


@router.post("/connect", operation_id="beginFixtureGsc")
def begin(project_id: UUID, data: Begin, repo: Repo) -> Grant:
    row = lookup(repo, project_id)
    now = clock(repo)
    if row is None:
        row = FixtureConnection(
            workspace_id=repo.workspace_id, project_id=project_id, actor_id=repo.actor
        )
        repo.session.add(row)
    elif row.state_hash is None:
        raise AccessError("GSC_ALREADY_CONNECTED", 409)
    grant = Grant(state=secrets.token_urlsafe(32), code=secrets.token_urlsafe(32))
    row.state_hash = digest(grant.state).hex()
    row.code_hash = digest(grant.code).hex()
    row.challenge = data.challenge
    row.updated_at = now
    row.expires_at = row.updated_at + timedelta(minutes=5)
    repo.session.flush()
    return grant


@router.post("/callback", operation_id="finishFixtureGsc")
def callback(project_id: UUID, data: Callback, repo: Repo) -> Connection:
    row = lookup(repo, project_id)
    challenge = base64.urlsafe_b64encode(digest(data.verifier)).decode().rstrip("=")
    if (
        row is None
        or row.expires_at is None
        or row.expires_at <= clock(repo)
        or not secrets.compare_digest(row.state_hash or "", digest(data.state).hex())
        or not secrets.compare_digest(row.code_hash or "", digest(data.code).hex())
        or not secrets.compare_digest(row.challenge or "", challenge)
    ):
        raise AccessError("GSC_GRANT_INVALID", 409)
    row.state_hash = row.code_hash = row.challenge = None
    row.expires_at = None
    row.updated_at = clock(repo)
    repo.audit("gsc.connected", row.id)
    repo.session.flush()
    return output(row)


def current(
    repo: Repo, project_id: UUID, integration_id: UUID, match: str | None
) -> FixtureConnection:
    row = lookup(repo, project_id)
    if row is None or row.id != integration_id or row.state_hash is not None:
        raise AccessError()
    if match is None:
        raise AccessError("PRECONDITION_REQUIRED", 428)
    if match != f'"{row.version}"':
        raise AccessError("STALE_VERSION", 409)
    return row


@router.patch("/{integration_id}", operation_id="selectFixtureGsc")
def choose(
    project_id: UUID,
    integration_id: UUID,
    data: Selection,
    repo: Repo,
    match: Match = None,
) -> Connection:
    row = current(repo, project_id, integration_id, match)
    if data.property_id not in PROPERTIES:
        raise AccessError("GSC_PROPERTY_INVALID", 422)
    if row.property_id is not None:
        raise AccessError("GSC_PROPERTY_ALREADY_SELECTED", 409)
    row.property_id = data.property_id
    row.version += 1
    row.updated_at = clock(repo)
    repo.audit("gsc.selected", row.id)
    repo.session.flush()
    return output(row)


@router.delete("/{integration_id}", operation_id="removeFixtureGsc", status_code=204)
def remove(
    project_id: UUID, integration_id: UUID, repo: Repo, match: Match = None
) -> None:
    row = current(repo, project_id, integration_id, match)
    repo.audit("gsc.disconnected", row.id)
    repo.session.delete(row)
    repo.session.flush()


@router.post("/sync", operation_id="syncFixtureGsc", status_code=202)
def sync(
    project_id: UUID,
    data: SyncInput,
    repo: Repo,
    response: Response,
    idempotency_key: Key,
) -> JobOut:
    repo.project(project_id, Permission.ADMIN)
    return accepted(response, submit(repo, project_id, data, idempotency_key), repo)


@router.get("/metrics", operation_id="getFixtureGscMetrics")
def daily_metrics(
    project_id: UUID, params: Annotated[MetricsQuery, Query()], repo: Repo
) -> Comparison:
    return metrics(repo, project_id, params, fixture=True)


@router.get("/reports", operation_id="getFixtureGscReport")
def dimension_report(
    project_id: UUID, params: Annotated[ReportQuery, Query()], repo: Repo
) -> ReportPage:
    return report(repo, project_id, params, fixture=True)
