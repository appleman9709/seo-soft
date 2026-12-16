"""Local import request budgets, independent of SQL job rollback and retries."""

import hashlib
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, PositiveInt
from redis import Redis
from redis.backoff import NoBackoff
from redis.retry import Retry

from seo_optimus_backend.identity.repository import AccessError
from seo_optimus_backend.local import LocalServices


class ImportLimits(BaseModel):
    """Operator limits, not estimates of Google's opaque load quotas."""

    model_config = ConfigDict(
        strict=True, extra="forbid", frozen=True, hide_input_in_errors=True
    )
    second: PositiveInt
    minute: PositiveInt
    ten_minutes: PositiveInt
    day: PositiveInt
    project_minute: PositiveInt
    actor_minute: PositiveInt
    site_minute: PositiveInt


# One Redis clock and one atomic all-or-none admission across the four scopes.
# Members are random request IDs, not job IDs: every actual attempt counts.
_RESERVE = """
local t = redis.call('TIME')
local now = tonumber(t[1])*1000000 + tonumber(t[2])
local windows = {1,60,600,86400,60,60,60}
local scopes = {1,1,1,1,2,3,4}
for i, seconds in ipairs(windows) do
    local cutoff = '(' .. string.format('%.0f',now-seconds*1000000)
    local n = redis.call('ZCOUNT', KEYS[scopes[i]], cutoff, '+inf')
    if n >= tonumber(ARGV[i]) then return 0 end
end
for i, key in ipairs(KEYS) do
    local ttl = i == 1 and 86400 or 60
    redis.call('ZREMRANGEBYSCORE',key,'-inf',string.format('%.0f',now-ttl*1000000))
    redis.call('ZADD',key,string.format('%.0f',now),ARGV[8])
    redis.call('EXPIRE',key,ttl+1)
end
return 1
"""


def quota_store(settings: LocalServices) -> Redis:
    return Redis(
        host="127.0.0.1",
        port=settings.config.redis_port,
        db=3,
        password=settings.redis_password(),
        socket_timeout=1,
        socket_connect_timeout=1,
        retry=Retry(NoBackoff(), 0),
    )


class ImportQuota:
    def __init__(self, settings: LocalServices, limits: ImportLimits, client_id: str):
        self.limits = limits
        self.prefix = "gsc:import:v1:" + hashlib.sha256(client_id.encode()).hexdigest()
        self.redis = quota_store(settings)

    def keys(self, project: UUID, actor: UUID, site: str) -> list[str]:
        return [
            self.prefix,
            *[
                self.prefix + ":" + hashlib.sha256(value.encode()).hexdigest()
                for value in (f"project:{project}", f"actor:{actor}", f"site:{site}")
            ],
        ]

    def reserve(self, project: UUID, actor: UUID, site: str) -> None:
        keys = self.keys(project, actor, site)
        limits = self.limits
        try:
            result = self.redis.eval(
                _RESERVE,
                len(keys),
                *keys,
                limits.second,
                limits.minute,
                limits.ten_minutes,
                limits.day,
                limits.project_minute,
                limits.actor_minute,
                limits.site_minute,
                uuid4().hex,
            )
        except Exception:
            raise AccessError("GSC_QUOTA_UNAVAILABLE", 503) from None
        if result != 1:
            raise AccessError("GSC_IMPORT_LIMITED", 429)
