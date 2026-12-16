"""Fixed-origin read-only Search Analytics. No redirects or automatic retries."""

import asyncio
import json
from collections.abc import Callable
from http.client import HTTPSConnection
from urllib.parse import quote
from uuid import UUID

from pydantic import SecretStr

from seo_optimus_backend.gsc.importer import Day, Outcome, ProviderError, fetch_day
from seo_optimus_backend.gsc.oauth import GoogleOAuth
from seo_optimus_backend.gsc.properties import accessible
from seo_optimus_backend.gsc.registry import _locked
from seo_optimus_backend.identity.repository import AccessError, Repository


def google_query(access: SecretStr, site: str, body: dict[str, object]) -> object:
    connection = HTTPSConnection("www.googleapis.com", timeout=10)
    try:
        path = "/webmasters/v3/sites/" + quote(site, safe="") + "/searchAnalytics/query"
        connection.request(
            "POST",
            path,
            body=json.dumps(body),
            headers={
                "Authorization": "Bearer " + access.get_secret_value(),
                "Content-Type": "application/json",
            },
        )
        response = connection.getresponse()
        if response.status != 200:
            raise ProviderError(response.status)
        raw = response.read(2097153)
        if (
            len(raw) > 2097152
            or response.headers.get_content_type() != "application/json"
        ):
            raise ProviderError(502)
        return json.loads(raw)
    finally:
        connection.close()


def selected(repo: Repository, project: UUID, ref: UUID) -> str:
    grant = _locked(repo, project, ref)
    if grant.status != "active" or not grant.property_id:
        raise AccessError("GSC_PROPERTY_UNAVAILABLE", 409)
    return grant.property_id


def read(
    repo: Repository,
    scope: Day,
    adapter: GoogleOAuth | None,
    heartbeat: Callable[[], None],
) -> Outcome:
    if not adapter or not adapter.analytics:
        raise AccessError("GSC_ANALYTICS_DISABLED", 503)
    transport = adapter.analytics
    site = selected(repo, scope.project_id, scope.integration_id)
    quota = adapter.quota
    if quota is None:
        raise AccessError("GSC_QUOTA_NOT_CONFIGURED", 503)

    def reserve() -> None:
        heartbeat()
        quota.reserve(scope.project_id, repo.actor, site)

    access, sites = accessible(
        repo, scope.project_id, scope.integration_id, adapter, before_request=reserve
    )
    if site not in sites:
        raise AccessError("GSC_PROPERTY_UNAVAILABLE", 409)

    async def query(body: dict[str, object]) -> object:
        reserve()
        try:
            return transport(access, site, body)
        except ProviderError:
            raise
        except Exception:
            raise ProviderError(502) from None

    return asyncio.run(fetch_day(scope, query))
