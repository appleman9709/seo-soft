"""Read-only Sites adapter. Never navigate to provider-returned URLs."""

import asyncio
import json
from collections.abc import Callable
from http.client import HTTPSConnection
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import SecretStr

from seo_optimus_backend.gsc.oauth import GoogleOAuth
from seo_optimus_backend.gsc.registry import _locked
from seo_optimus_backend.identity.repository import AccessError, Repository
from seo_optimus_backend.identity.schemas import Permission
from seo_optimus_backend.jobs.service import clock


def google_sites(token: SecretStr) -> object:
    connection = HTTPSConnection("www.googleapis.com", timeout=10)
    try:
        connection.request(
            "GET",
            "/webmasters/v3/sites",
            headers={"Authorization": "Bearer " + token.get_secret_value()},
        )
        response = connection.getresponse()
        if response.status in {401, 403}:
            raise AccessError("GSC_RECONNECT_REQUIRED", 409)
        if response.status == 429:
            raise AccessError("GSC_RATE_LIMITED", 429)
        if (
            response.status != 200
            or response.headers.get_content_type() != "application/json"
        ):
            raise AccessError("GSC_SITES_UNAVAILABLE", 502)
        body = response.read(1048577)
        if len(body) > 1048576:
            raise AccessError("GSC_SITES_TOO_LARGE", 502)
        return json.loads(body)
    finally:
        connection.close()


def covers(site: str, primary: str) -> bool:
    if not 0 < len(site) <= 2048 or any(
        c.isspace() or not c.isprintable() for c in site
    ):
        return False
    target = urlsplit(primary)
    if site.startswith("sc-domain:"):
        domain = site.removeprefix("sc-domain:").lower()
        host = target.hostname or ""
        return bool(domain) and (host == domain or host.endswith("." + domain))
    try:
        prefix = urlsplit(site)
        return (
            prefix.scheme in {"http", "https"}
            and prefix.scheme == target.scheme
            and prefix.hostname == target.hostname
            and prefix.port == target.port
            and prefix.username is None
            and not prefix.query
            and not prefix.fragment
            and not any(c in site for c in "?#\\")
            and (target.path or "/").startswith(prefix.path or "/")
        )
    except ValueError:
        return False


def available(data: object, primary: str) -> list[str]:
    if not isinstance(data, dict) or not isinstance(data.get("siteEntry", []), list):
        raise AccessError("GSC_SITES_INVALID", 502)
    result = set()
    for row in data.get("siteEntry", []):
        if not isinstance(row, dict) or not isinstance(row.get("siteUrl"), str):
            raise AccessError("GSC_SITES_INVALID", 502)
        if row.get("permissionLevel") in (
            "siteOwner",
            "siteFullUser",
            "siteRestrictedUser",
        ) and covers(row["siteUrl"], primary):
            result.add(row["siteUrl"])
    return sorted(result)


def properties(
    repo: Repository,
    project: UUID,
    ref: UUID,
    adapter: GoogleOAuth,
    selection: str | None = None,
) -> list[str]:
    grant = _locked(repo, project, ref)
    if grant.status != "active":
        raise AccessError("GSC_GRANT_INACTIVE", 409)
    if selection is not None and grant.property_id is not None:
        if grant.property_id == selection:
            return [selection]
        raise AccessError("GSC_PROPERTY_ALREADY_SELECTED", 409)
    _, sites = accessible(repo, project, ref, adapter)
    if selection is not None:
        if selection not in sites:
            raise AccessError("GSC_PROPERTY_UNAVAILABLE", 422)
        grant.property_id = selection
        grant.updated_at = clock(repo)
        repo.audit("gsc.oauth.property_selected", ref)
        repo.session.flush()
    return sites


def accessible(
    repo: Repository,
    project: UUID,
    ref: UUID,
    adapter: GoogleOAuth,
    *,
    before_request: Callable[[], None] | None = None,
) -> tuple[SecretStr, list[str]]:
    if adapter.sites is None:
        raise AccessError("GSC_SITES_DISABLED", 503)
    primary = repo.project(project, Permission.ADMIN).primary_url
    if before_request:
        before_request()
    token = asyncio.run(adapter.refresh(repo, project, ref))
    if before_request:
        before_request()
    try:
        sites = available(adapter.sites(token), primary)
    except AccessError:
        raise
    except Exception:
        raise AccessError("GSC_SITES_UNAVAILABLE", 502) from None
    return token, sites
