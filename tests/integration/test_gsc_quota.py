"""Real local Redis only. Each test owns a random, isolated client namespace."""

import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest

from seo_optimus_backend.gsc.quota import ImportLimits, ImportQuota
from seo_optimus_backend.identity.repository import AccessError
from seo_optimus_backend.local import LocalServices

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_LOCAL_MIGRATION_TESTS") != "1", reason="Local Redis required"
)


def test_atomic_and_scoped_quota() -> None:
    limits = ImportLimits(
        second=100,
        minute=100,
        ten_minutes=100,
        day=4,
        project_minute=1,
        actor_minute=1,
        site_minute=1,
    )
    client = uuid4().hex
    quota = ImportQuota(LocalServices(), limits, client)
    other = ImportQuota(LocalServices(), limits, client)
    first = (uuid4(), uuid4(), "sc-domain:example.com")
    second = (uuid4(), uuid4(), "https://example.com/")
    keys = set(quota.keys(*first) + quota.keys(*second))

    def attempt(i: int) -> bool:
        try:
            (quota if i % 2 else other).reserve(*first)
            return True
        except AccessError as exc:
            assert exc.code == "GSC_IMPORT_LIMITED"
            return False

    try:
        with ThreadPoolExecutor(8) as pool:
            assert sum(pool.map(attempt, range(16))) == 1
        for args in [
            (first[0], second[1], second[2]),
            (second[0], first[1], second[2]),
            (second[0], second[1], first[2]),
        ]:
            with pytest.raises(AccessError, match="GSC_IMPORT_LIMITED"):
                quota.reserve(*args)
        other.reserve(*second)
        assert quota.redis.zcard(quota.prefix) == 2
        assert all(
            "example.com" not in key and str(first[0]) not in key for key in keys
        )
        assert all(quota.redis.ttl(k) > 0 for k in keys)
    finally:
        quota.redis.delete(*keys)
        quota.redis.close()
        other.redis.close()


@pytest.mark.parametrize(
    "window,seconds",
    [("second", 1), ("minute", 60), ("ten_minutes", 600), ("day", 86400)],
)
def test_rolling_global_windows(window: str, seconds: int) -> None:
    limits = ImportLimits.model_validate(
        {key: 1 if key == window else 100 for key in ImportLimits.model_fields}
    )
    quota = ImportQuota(LocalServices(), limits, uuid4().hex)
    args = (uuid4(), uuid4(), "sc-domain:example.com")
    keys = quota.keys(*args)
    try:
        quota.reserve(*args)
        with pytest.raises(AccessError, match="GSC_IMPORT_LIMITED"):
            quota.reserve(*args)
        member = quota.redis.zrange(quota.prefix, 0, 0)[0]
        assert isinstance(member, bytes)
        quota.redis.zincrby(
            quota.prefix,
            -(seconds + 1) * 1000000,
            member,
        )
        quota.reserve(*args)
    finally:
        quota.redis.delete(*keys)
        quota.redis.close()
