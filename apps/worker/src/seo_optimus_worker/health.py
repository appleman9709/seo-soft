"""Local CLI health: process-only live, dependencies + worker control reply ready."""

import argparse
import asyncio
import json
import os

from seo_optimus_backend.config import ConfigurationError
from seo_optimus_backend.gsc.runtime import google_runtime
from seo_optimus_backend.health import ReadinessMonitor, local_monitor
from seo_optimus_backend.local import WORKER_NAME, LocalServices


def is_alive(settings: LocalServices) -> bool:
    try:
        pid = int(settings.worker_pidfile.read_text().strip())
        if pid <= 0:
            return False
        os.kill(pid, 0)
        return True
    except (OSError, ValueError):
        return False


def readiness(settings: LocalServices) -> ReadinessMonitor:
    from seo_optimus_worker.app import create_celery

    async def worker() -> None:
        if not is_alive(settings):
            raise RuntimeError("WORKER_UNAVAILABLE")
        # Fail before starting blocking control traffic when the broker is down.
        await local_monitor(settings).probes["redis"]()

        def ping() -> None:
            with create_celery(settings) as app:
                replies = app.control.ping(timeout=0.75, destination=[WORKER_NAME])
            if not any(
                reply.get(WORKER_NAME) == {"ok": "pong"} for reply in replies or []
            ):
                raise RuntimeError("WORKER_UNAVAILABLE")

        await asyncio.to_thread(ping)

    monitor = ReadinessMonitor({**local_monitor(settings).probes, "worker": worker})
    runtime = google_runtime(settings)
    if runtime:
        monitor.probes["gsc"] = runtime.probe
    return monitor


async def check_ready(settings: LocalServices) -> int:
    report = await readiness(settings).check()
    print(report.model_dump_json())
    return 0 if report.status == "ready" else 1


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["live", "ready"])
    args = parser.parse_args()
    settings = LocalServices()
    if args.mode == "live":
        alive = is_alive(settings)
        print(json.dumps({"status": "alive" if alive else "not_alive"}))
        raise SystemExit(0 if alive else 1)
    raise SystemExit(asyncio.run(check_ready(settings)))


if __name__ == "__main__":
    try:
        main()
    except ConfigurationError:
        raise SystemExit("CONFIG_INVALID (values withheld)") from None
