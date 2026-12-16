"""Local sampling only. No provider request or inspection verdict."""

from datetime import timedelta
from hashlib import sha256
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, PositiveInt
from redis.exceptions import RedisError
from sqlalchemy import select

from seo_optimus_backend.crawl.models import Page
from seo_optimus_backend.gsc.analytics import selected
from seo_optimus_backend.gsc.models import FixtureConnection
from seo_optimus_backend.gsc.properties import covers
from seo_optimus_backend.gsc.quota import quota_store
from seo_optimus_backend.gsc.sync import connected
from seo_optimus_backend.identity.models import AuditEvent
from seo_optimus_backend.identity.repository import AccessError, Repository
from seo_optimus_backend.identity.schemas import Permission, Wire
from seo_optimus_backend.jobs.service import clock
from seo_optimus_backend.local import LocalServices

RESERVED = "gsc.fixture.inspection_reserved"


class FixtureQuota(Wire):
    # Injected by the worker, not accepted from the client. Disabled by default.
    per_minute: int = Field(default=0, ge=0, strict=True)
    per_day: int = Field(default=0, ge=0, strict=True)


class Sample(Wire):
    page_ids: list[UUID] = Field(min_length=1, max_length=100)
    critical: set[UUID] = Field(default_factory=set, max_length=100)


class Allocation(Wire):
    reserved: list[UUID]
    deferred: list[UUID]
    already_reserved: list[UUID]


def _pages(
    repo: Repository, project: UUID, sample: Sample, prop: str | None
) -> list[UUID]:
    ids = list(dict.fromkeys(sample.page_ids))
    urls = repo.session.scalars(
        select(Page.normalized_url).where(Page.project_id == project, Page.id.in_(ids))
    ).all()
    if not prop or len(urls) != len(ids) or not all(covers(prop, url) for url in urls):
        raise AccessError()
    return sorted(ids, key=lambda page: page not in sample.critical)


def reserve_fixture(
    repo: Repository,
    project: UUID,
    integration: UUID,
    sample: Sample,
    quota: FixtureQuota,
) -> Allocation:
    """Serialize on the selected connection. Only new reservations may be consumed."""
    if not connected(repo, project, integration):
        raise AccessError()
    prop = repo.session.scalar(
        select(FixtureConnection.property_id).where(
            FixtureConnection.id == integration, FixtureConnection.project_id == project
        )
    )
    ids = _pages(repo, project, sample, prop)
    now = clock(repo)
    # Project-wide rolling windows survive a fixture disconnect/reconnect.
    history = repo.session.execute(
        select(AuditEvent.resource_id, AuditEvent.occurred_at).where(
            AuditEvent.project_id == project,
            AuditEvent.action == RESERVED,
            AuditEvent.occurred_at > now - timedelta(days=1),
        )
    ).all()
    recent = sum(at > now - timedelta(minutes=1) for _, at in history)
    remaining = max(0, min(quota.per_minute - recent, quota.per_day - len(history)))
    seen = {page for page, _ in history}
    pending = [page for page in ids if page not in seen]
    for page in pending[:remaining]:
        repo.audit(RESERVED, page, occurred_at=now)
    repo.session.flush()
    return Allocation(
        reserved=pending[:remaining],
        deferred=pending[remaining:],
        already_reserved=[page for page in ids if page in seen],
    )


class InspectionLimits(BaseModel):
    model_config = ConfigDict(
        strict=True, extra="forbid", frozen=True, hide_input_in_errors=True
    )
    cloud_project: str = Field(pattern=r"^[a-z0-9-]{1,128}$")
    project_minute: PositiveInt
    project_day: PositiveInt
    site_minute: PositiveInt
    site_day: PositiveInt


# The two counters cover distinct scopes. Grant rotation must not reset either.
_ALLOCATE = """
local t = redis.call('TIME')
local now = tonumber(t[1])*1000000 + tonumber(t[2])
local day = string.format('%.0f',now-86400000000)
local minute = '(' .. string.format('%.0f',now-60000000)
local free = #ARGV - 4
for i, key in ipairs(KEYS) do
    redis.call('ZREMRANGEBYSCORE',key,'-inf',day)
    free = math.min(free,
        tonumber(ARGV[i*2-1])-redis.call('ZCOUNT',key,minute,'+inf'),
        tonumber(ARGV[i*2])-redis.call('ZCARD',key))
end
local results = {}
for i = 5,#ARGV do
    local id = ARGV[i]
    if redis.call('ZSCORE',KEYS[2],id) then
        results[i-4] = 2
    elseif free > 0 then
        for _,key in ipairs(KEYS) do
            redis.call('ZADD',key,string.format('%.0f',now),id)
            redis.call('EXPIRE',key,86401)
        end
        free = free-1
        results[i-4] = 1
    else
        results[i-4] = 0
    end
end
return results
"""


class InspectionQuota:
    def __init__(self, settings: LocalServices, limits: InspectionLimits):
        self.store = quota_store(settings)
        self.limits = limits

    def keys(self, site: str) -> tuple[str, str]:
        return (
            "gsc:inspect:project:"
            + sha256(self.limits.cloud_project.encode()).hexdigest(),
            "gsc:inspect:site:" + sha256(site.encode()).hexdigest(),
        )

    def reserve(
        self, repo: Repository, project: UUID, grant: UUID, sample: Sample
    ) -> Allocation:
        """Worker admission only. T11 must recheck provider access before dispatch."""
        site = selected(repo, project, grant)
        if not covers(site, repo.project(project, Permission.ADMIN).primary_url):
            raise AccessError("GSC_PROPERTY_UNAVAILABLE", 409)
        pages = _pages(repo, project, sample, site)
        ids = [
            sha256(f"{project}:{site}:{page}".encode()).hexdigest() for page in pages
        ]
        limits = self.limits
        try:
            result = self.store.eval(
                _ALLOCATE,
                2,
                *self.keys(site),
                limits.project_minute,
                limits.project_day,
                limits.site_minute,
                limits.site_day,
                *ids,
            )
        except RedisError:
            raise AccessError("GSC_QUOTA_UNAVAILABLE", 503) from None
        if (
            not isinstance(result, list)
            or len(result) != len(pages)
            or any(x not in (0, 1, 2) for x in result)
        ):
            raise AccessError("GSC_QUOTA_UNAVAILABLE", 503)
        allocation = Allocation(reserved=[], deferred=[], already_reserved=[])
        for page, state in zip(pages, result, strict=True):
            (allocation.deferred, allocation.reserved, allocation.already_reserved)[
                state
            ].append(page)
            if state == 1:
                repo.audit("gsc.inspection_reserved", page)
        repo.session.flush()
        return allocation
