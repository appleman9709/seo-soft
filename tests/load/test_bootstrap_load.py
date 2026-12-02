"""Deterministic concurrency fixture; no throughput/SLO or audit completeness claim."""

import asyncio

from seo_optimus_backend.health import ReadinessMonitor


def test_concurrent_readiness_does_not_mix_results_or_cache_success() -> None:
    async def exercise() -> None:
        semaphore = asyncio.Semaphore(8)
        calls = 0
        fail = False

        async def probe() -> None:
            nonlocal calls
            calls += 1
            await asyncio.sleep(0)
            if fail:
                raise RuntimeError("synthetic failure")

        monitor = ReadinessMonitor({"postgres": probe, "redis": probe})

        async def check() -> str:
            async with semaphore:
                return (await monitor.check()).status

        assert await asyncio.gather(*(check() for _ in range(100))) == ["ready"] * 100
        fail = True
        assert (
            await asyncio.gather(*(check() for _ in range(100))) == ["not_ready"] * 100
        )
        fail = False
        assert (await monitor.check()).status == "ready"
        assert calls == 402

    asyncio.run(exercise())
