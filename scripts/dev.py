"""Supervise owned local apps; leave existing Compose volumes/services intact."""

import argparse
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from types import FrameType

import httpx2

from scripts.configure_local import ROOT
from scripts.configure_local import main as configure_local
from seo_optimus_backend.config import local_root
from seo_optimus_backend.local import LocalServices
from seo_optimus_worker.health import is_alive


class DevError(RuntimeError):
    """Only locally defined constant codes may reach the CLI output."""


def compose_command(root: Path) -> list[str]:
    context = os.environ.get("DOCKER_CONTEXT") or (
        "colima-seo-optimus" if sys.platform == "darwin" else "default"
    )
    command = ["docker", "--context", context, "compose"]
    if (root / ".env").is_file():
        command.extend(["--env-file", str(root / ".env")])
    return [*command, "-f", str(root / "infra/compose/compose.yaml")]


def checked(command: list[str], timeout: float = 120) -> None:
    subprocess.run(command, cwd=ROOT, check=True, timeout=timeout)


def prepare_infra(settings: LocalServices) -> None:
    configure_local()
    command = compose_command(settings.root)
    checked([*command, "config", "--quiet"])
    checked([*command, "up", "-d", "--wait", "--wait-timeout", "90"])
    checked([sys.executable, "-m", "scripts.init_local_probe"])
    checked([sys.executable, "-m", "scripts.init_local_identity"])


def terminate(process: subprocess.Popen[bytes]) -> None:
    # A leader may exit before a descendant. Signal its owned process group anyway.
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait(timeout=5)
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def wait_ready(
    settings: LocalServices, processes: list[subprocess.Popen[bytes]]
) -> None:
    deadline = time.monotonic() + 45
    with httpx2.Client(timeout=2, trust_env=False) as client:
        while time.monotonic() < deadline:
            if any(process.poll() is not None for process in processes):
                raise DevError("DEV_CHILD_EXITED")
            try:
                responses = [
                    client.get(f"http://127.0.0.1:{port}/health/ready")
                    for port in (settings.config.api_port, settings.config.web_port)
                ]
                if all(response.status_code == 200 for response in responses):
                    health = subprocess.run(
                        [sys.executable, "-m", "seo_optimus_worker.health", "ready"],
                        cwd=ROOT,
                        capture_output=True,
                        timeout=8,
                    )
                    if health.returncode == 0:
                        return
            except httpx2.HTTPError:
                pass
            time.sleep(0.2)
    raise DevError("DEV_READINESS_TIMEOUT")


def check_ports_available(ports: tuple[int, ...]) -> None:
    for port in ports:
        with socket.socket() as listener:
            # Match the servers: closed connections in TIME_WAIT are reusable,
            # while an existing listening server must still prevent startup.
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                listener.bind(("127.0.0.1", port))
            except OSError:
                raise DevError("DEV_PORT_UNAVAILABLE") from None


def run_apps(settings: LocalServices, *, production: bool, smoke: bool) -> None:
    if is_alive(settings):
        raise DevError("DEV_WORKER_ALREADY_RUNNING")
    check_ports_available((settings.config.api_port, settings.config.web_port))
    values = [
        settings.postgres_password(),
        settings.redis_password(),
        *settings.storage_credentials(),
    ]
    (ROOT / ".cache").mkdir(exist_ok=True)
    logs = Path(tempfile.mkdtemp(prefix="dev-", dir=ROOT / ".cache"))
    commands = [
        ("api", [sys.executable, "-m", "seo_optimus_api"]),
        ("worker", [sys.executable, "-m", "seo_optimus_worker"]),
        (
            "web",
            ["pnpm", "--filter", "@seo-optimus/web", "start" if production else "dev"],
        ),
    ]
    processes: list[subprocess.Popen[bytes]] = []
    with ExitStack() as stack:
        try:
            for name, command in commands:
                stream = stack.enter_context((logs / f"{name}.log").open("wb"))
                processes.append(
                    subprocess.Popen(
                        command,
                        cwd=ROOT,
                        stdin=subprocess.DEVNULL,
                        stdout=stream,
                        stderr=subprocess.STDOUT,
                        start_new_session=True,
                        env={**os.environ, "NEXT_TELEMETRY_DISABLED": "1"},
                    )
                )
            wait_ready(settings, processes)
            print(
                f"DEV_READY http://127.0.0.1:{settings.config.web_port}; "
                f"logs: {logs.relative_to(ROOT)}",
                flush=True,
            )
            if smoke:
                checked([sys.executable, "-m", "scripts.check_local_queue"], timeout=15)
                print("DEV_SMOKE_OK", flush=True)
                return
            while all(process.poll() is None for process in processes):
                time.sleep(0.2)
            raise DevError("DEV_CHILD_EXITED")
        finally:
            for process in reversed(processes):
                terminate(process)
            if any(
                value in path.read_text(errors="replace")
                for path in logs.iterdir()
                for value in values
            ):
                raise DevError("DEV_LOG_REDACTION_FAILED")


def interrupted(_signal: int, _frame: FrameType | None) -> None:
    # uv and a process-group supervisor can deliver the same signal twice.
    # A second interrupt must never abort cleanup half way through.
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    raise KeyboardInterrupt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--infra-only", action="store_true")
    parser.add_argument("--no-infra", action="store_true")
    parser.add_argument("--production", action="store_true")
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    if local_root() != ROOT or (args.infra_only and args.no_infra):
        raise DevError("DEV_CONFIG_INVALID")
    settings = LocalServices(ROOT)
    if not args.no_infra:
        prepare_infra(settings)
    if args.infra_only:
        return
    run_apps(settings, production=args.production, smoke=args.smoke)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    try:
        main()
    except KeyboardInterrupt:
        print("DEV_STOPPED (owned apps stopped; Compose retained)")
    except Exception as error:
        code = str(error) if isinstance(error, DevError) else "DEV_FAILED"
        raise SystemExit(f"{code} (details withheld; see private local logs)") from None
