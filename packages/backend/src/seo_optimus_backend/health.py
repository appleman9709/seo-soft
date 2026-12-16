"""Bounded, uncached readiness with sanitized per-dependency results."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Literal

import boto3
from botocore.config import Config
from psycopg import AsyncConnection
from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff

from seo_optimus_backend.local import PROBE_ROLE, LocalServices
from seo_optimus_backend.schemas import StrictModel

Dependency = Literal["postgres", "redis", "storage", "worker", "gsc"]
Probe = Callable[[], Awaitable[None]]
CheckState = Literal["up", "down"]


class Liveness(StrictModel):
    status: Literal["alive"] = "alive"


class Readiness(StrictModel):
    status: Literal["ready", "not_ready"]
    code: Literal["READY", "DEPENDENCY_UNAVAILABLE"]
    checks: dict[Dependency, CheckState]


class ReadinessMonitor:
    def __init__(self, probes: dict[Dependency, Probe], timeout: float = 2.0) -> None:
        if not probes or timeout <= 0:
            raise ValueError("HEALTH_MONITOR_INVALID")
        self.probes = probes
        self.timeout = timeout

    async def check(self) -> Readiness:
        async def check_one(probe: Probe) -> CheckState:
            try:
                async with asyncio.timeout(self.timeout):
                    await probe()
                return "up"
            except Exception:
                # Errors may contain DSNs, credentials or remote bodies. No raw logs.
                return "down"

        states = await asyncio.gather(*(check_one(p) for p in self.probes.values()))
        checks = dict(zip(self.probes, states, strict=True))
        ready = all(state == "up" for state in states)
        return Readiness(
            status="ready" if ready else "not_ready",
            code="READY" if ready else "DEPENDENCY_UNAVAILABLE",
            checks=checks,
        )


def local_monitor(settings: LocalServices | None = None) -> ReadinessMonitor:
    settings = settings or LocalServices()

    async def postgres() -> None:
        async with await AsyncConnection.connect(
            host="127.0.0.1",
            port=settings.config.postgres_port,
            dbname="seo_optimus",
            user=PROBE_ROLE,
            password=settings.postgres_password(),
            connect_timeout=1,
            options="-c statement_timeout=750",
            autocommit=True,
        ) as connection:
            cursor = await connection.execute("SELECT 1")
            if await cursor.fetchone() != (1,):
                raise RuntimeError("POSTGRES_PROBE_FAILED")

    async def redis() -> None:
        async with Redis(
            host="127.0.0.1",
            port=settings.config.redis_port,
            db=0,
            password=settings.redis_password(),
            socket_connect_timeout=0.5,
            socket_timeout=0.5,
            retry=Retry(NoBackoff(), 0),
        ) as client:
            if not await client.ping():
                raise RuntimeError("REDIS_PROBE_FAILED")

    def storage_head() -> None:
        access, secret = settings.storage_credentials()
        # Explicit credentials/region/endpoint: no metadata or AWS credential lookup.
        client = boto3.session.Session().client(
            "s3",
            endpoint_url=f"http://127.0.0.1:{settings.config.storage_port}",
            region_name="garage",
            aws_access_key_id=access,
            aws_secret_access_key=secret,
            config=Config(
                signature_version="s3v4",
                connect_timeout=0.5,
                read_timeout=0.5,
                retries={"total_max_attempts": 1},
                proxies={},
                s3={"addressing_style": "path"},
            ),
        )
        try:
            client.head_bucket(Bucket="seo-optimus-local")
        finally:
            client.close()

    async def storage() -> None:
        await asyncio.to_thread(storage_head)

    return ReadinessMonitor({"postgres": postgres, "redis": redis, "storage": storage})
