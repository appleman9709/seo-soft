"""Real local processes and synthetic queue traffic. No provider/CMS calls.

Opt in with RUN_LOCAL_RUNTIME_TESTS=1; failure tests additionally stop/restart
one local Compose service at a time with RUN_LOCAL_RUNTIME_FAILURE_TESTS=1.
All subprocess groups are owned by this fixture and stopped on teardown.
"""

import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import httpx2
import psycopg
import pytest
from scripts.dev import DevError, check_ports_available

from seo_optimus_backend.config import load_settings
from seo_optimus_backend.local import PROBE_ROLE, LocalServices

ROOT = Path(__file__).resolve().parents[2]
ENV = {
    **os.environ,
    "SEO_LOCAL_ROOT": str(ROOT),
    "NEXT_TELEMETRY_DISABLED": "1",
    "SEO_API_PORT": "18100",
    "SEO_WEB_PORT": "13100",
    "SEO_DEV_AUTH_ENABLED": "true",
    "SEO_MOCK_PROVIDER_ENABLED": "true",
}
CONFIG = load_settings(ROOT, ENV)
API_ORIGIN = f"http://127.0.0.1:{CONFIG.api_port}"
WEB_ORIGIN = f"http://127.0.0.1:{CONFIG.web_port}"
pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LOCAL_RUNTIME_TESTS") != "1",
    reason="Opt-in real local web/API/worker processes required",
)


def command(*args: str, timeout: float = 15) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(args), cwd=ROOT, env=ENV, text=True, capture_output=True, timeout=timeout
    )


def worker_health(mode: str) -> subprocess.CompletedProcess[str]:
    return command(sys.executable, "-m", "seo_optimus_worker.health", mode)


def compose(*args: str) -> None:
    result = command(
        "docker", "compose", "-f", "infra/compose/compose.yaml", *args, timeout=90
    )
    assert result.returncode == 0, "Local Compose operation failed (output withheld)"


def stop(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is None:
        os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=5)


def wait_http(client: httpx2.Client, url: str, expected: int) -> None:
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        try:
            if client.get(url).status_code == expected:
                return
        except httpx2.HTTPError:
            pass
        time.sleep(0.1)
    pytest.fail(f"Local endpoint did not reach HTTP {expected}: {url}")


@pytest.fixture(scope="module")
def runtime() -> Iterator[tuple[httpx2.Client, subprocess.Popen[bytes]]]:
    check_ports_available((CONFIG.api_port, CONFIG.web_port))
    from seo_optimus_worker.health import is_alive

    assert not is_alive(LocalServices(ROOT)), (
        "An existing bootstrap worker must be stopped first"
    )
    assert (ROOT / "apps/web/.next/BUILD_ID").is_file(), "Run pnpm build first"
    (ROOT / ".cache").mkdir(exist_ok=True)
    logs = Path(tempfile.mkdtemp(prefix="runtime-smoke-", dir=ROOT / ".cache"))
    processes: list[subprocess.Popen[bytes]] = []

    def start(name: str, args: list[str]) -> subprocess.Popen[bytes]:
        with (logs / f"{name}.log").open("wb") as stream:
            process = subprocess.Popen(
                args,
                cwd=ROOT,
                env=ENV,
                stdin=subprocess.DEVNULL,
                stdout=stream,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        processes.append(process)
        return process

    try:
        start(
            "api",
            [
                sys.executable,
                "-m",
                "seo_optimus_api",
            ],
        )
        worker = start("worker", [sys.executable, "-m", "seo_optimus_worker"])
        start("web", ["pnpm", "--filter", "@seo-optimus/web", "start"])
        with httpx2.Client(timeout=5, trust_env=False) as client:
            wait_http(client, f"{API_ORIGIN}/health/ready", 200)
            wait_http(client, f"{WEB_ORIGIN}/health/ready", 200)
            deadline = time.monotonic() + 20
            while worker_health("ready").returncode != 0:
                assert worker.poll() is None, (
                    "Local worker exited (see ignored runtime logs)"
                )
                assert time.monotonic() < deadline, "Local worker did not become ready"
                time.sleep(0.1)
            yield client, worker
    finally:
        for process in reversed(processes):
            stop(process)
        values = [
            LocalServices(ROOT).postgres_password(),
            LocalServices(ROOT).redis_password(),
            LocalServices(ROOT).storage_credentials()[1],
            LocalServices(ROOT).app_password(),
            LocalServices(ROOT).control_password(),
            LocalServices(ROOT).auth_key(),
        ]
        if any(
            value in path.read_text() for path in logs.iterdir() for value in values
        ):
            pytest.fail("Runtime log contains a local credential (values withheld)")


def test_live_ready_and_rendered_page(
    runtime: tuple[httpx2.Client, subprocess.Popen[bytes]],
) -> None:
    client, _ = runtime
    for port in (CONFIG.api_port, CONFIG.web_port):
        response = client.get(f"http://127.0.0.1:{port}/health/live")
        assert response.status_code == 200
        assert response.json() == {"status": "alive"}
        assert response.headers["cache-control"] == "no-store"
        ready = client.get(f"http://127.0.0.1:{port}/health/ready")
        assert ready.status_code == 200
        assert set(ready.json()["checks"].values()) == {"up"}
    page = client.get(f"{WEB_ORIGIN}/")
    assert page.status_code == 200
    assert "SEO Optimus AI" in page.text
    assert "Среда готова к работе" in page.text
    assert worker_health("live").returncode == 0


def test_port_preflight_allows_closed_connections_but_rejects_listener() -> None:
    with socket.socket() as server:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("127.0.0.1", 0))
        port = server.getsockname()[1]
        server.listen()
        with pytest.raises(DevError, match="^DEV_PORT_UNAVAILABLE$"):
            check_ports_available((port,))
        with socket.create_connection(("127.0.0.1", port), timeout=2) as client:
            accepted, _ = server.accept()
            accepted.close()
            assert client.recv(1) == b""
    # The accepted connection can remain in TIME_WAIT after both sockets close.
    check_ports_available((port,))


def test_roundtrip_uses_a_real_worker(
    runtime: tuple[httpx2.Client, subprocess.Popen[bytes]],
) -> None:
    result = command(sys.executable, "scripts/check_local_queue.py")
    assert result.returncode == 0, "QUEUE_ROUNDTRIP_FAILED (output withheld)"
    assert "QUEUE_ROUNDTRIP_OK" in result.stdout


def test_probe_role_cannot_create_tables(
    runtime: tuple[httpx2.Client, subprocess.Popen[bytes]],
) -> None:
    with psycopg.connect(
        host="127.0.0.1",
        port=CONFIG.postgres_port,
        dbname="seo_optimus",
        user=PROBE_ROLE,
        password=LocalServices(ROOT).postgres_password(),
        connect_timeout=2,
    ) as connection:
        assert connection.execute(
            "SELECT rolsuper, rolbypassrls, rolcreatedb, rolcreaterole, rolreplication "
            "FROM pg_roles WHERE rolname=current_user"
        ).fetchone() == (False, False, False, False, False)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute(f"CREATE TABLE t00_fixture_{uuid4().hex} (id integer)")


@pytest.mark.skipif(
    os.environ.get("RUN_LOCAL_RUNTIME_FAILURE_TESTS") != "1",
    reason="Explicit opt-in required to stop/restart local services",
)
@pytest.mark.parametrize("service", ["postgres", "redis", "storage"])
def test_dependency_loss_is_visible_and_recovers(
    runtime: tuple[httpx2.Client, subprocess.Popen[bytes]],
    service: str,
) -> None:
    client, _ = runtime
    try:
        compose("stop", service)
        for port in (CONFIG.api_port, CONFIG.web_port):
            assert client.get(f"http://127.0.0.1:{port}/health/live").status_code == 200
            response = client.get(f"http://127.0.0.1:{port}/health/ready")
            assert response.status_code == 503
            assert response.json()["checks"][service] == "down"
        assert worker_health("live").returncode == 0
        assert worker_health("ready").returncode == 1
        assert "Среда пока не готова" in client.get(f"{WEB_ORIGIN}/").text
    finally:
        compose("up", "-d", "--wait", "--wait-timeout", "60", service)
    wait_http(client, f"{API_ORIGIN}/health/ready", 200)
    wait_http(client, f"{WEB_ORIGIN}/health/ready", 200)
    assert worker_health("ready").returncode == 0


def test_durable_job_roundtrip_and_duplicate_delivery(
    runtime: tuple[httpx2.Client, subprocess.Popen[bytes]],
) -> None:
    from seo_optimus_backend.identity.auth import DevVerifier
    from seo_optimus_worker.app import create_celery

    client, _ = runtime
    headers = {
        "Authorization": "Bearer "
        + DevVerifier(LocalServices(ROOT).auth_key()).issue("owner")
    }
    workspace = client.post(
        API_ORIGIN + "/api/v1/workspaces",
        headers=headers,
        json={"name": "Synthetic durable job"},
    )
    assert workspace.status_code == 201, workspace.text
    wid = workspace.json()["id"]
    try:
        project = client.post(
            API_ORIGIN + f"/api/v1/workspaces/{wid}/projects",
            headers=headers,
            json={
                "name": "Synthetic job fixture",
                "primary_url": "https://example.com/",
                "default_locale": "ru-KZ",
            },
        )
        assert project.status_code == 201, project.text
        path = API_ORIGIN + f"/api/v1/projects/{project.json()['id']}/jobs"
        result = client.post(
            path,
            headers={**headers, "Idempotency-Key": str(uuid4())},
            json={"units": 301, "batch_size": 100},
        )
        assert result.status_code == 202, result.text
        jid = result.json()["id"]
        app = create_celery(LocalServices(ROOT))
        for _ in range(2):
            app.send_task("jobs.execute", args=[jid], queue="control", retry=False)
        deadline = time.monotonic() + 20
        while True:
            current = client.get(path + "/" + jid, headers=headers).json()
            if current["status"] == "succeeded":
                break
            assert current["status"] in {"queued", "running"}, current
            assert time.monotonic() < deadline, "Durable SQL outbox job did not finish"
            time.sleep(0.1)
        assert current["progress"]["processed"] == 301
        events = client.get(path + "/" + jid + "/events/poll", headers=headers).json()[
            "items"
        ]
        assert [e["seq"] for e in events] == list(range(1, len(events) + 1))
        assert sum(e["event_type"] == "job.finished" for e in events) == 1
    finally:
        assert (
            client.delete(
                API_ORIGIN + f"/api/v1/workspaces/{wid}",
                headers={**headers, "If-Match": '"1"'},
            ).status_code
            == 204
        )


def test_synthetic_provider_roundtrip_through_real_celery(
    runtime: tuple[httpx2.Client, subprocess.Popen[bytes]],
) -> None:
    from decimal import Decimal

    from seo_optimus_backend.identity.auth import DevVerifier
    from seo_optimus_worker.app import create_celery

    client, _ = runtime
    headers = {
        "Authorization": "Bearer "
        + DevVerifier(LocalServices(ROOT).auth_key()).issue("owner")
    }
    workspace = client.post(
        API_ORIGIN + "/api/v1/workspaces",
        headers=headers,
        json={"name": "Synthetic provider worker", "monthly_budget_usd": "1"},
    )
    assert workspace.status_code == 201, workspace.text
    wid = workspace.json()["id"]
    try:
        project = client.post(
            API_ORIGIN + f"/api/v1/workspaces/{wid}/projects",
            headers=headers,
            json={
                "name": "Synthetic provider fixture",
                "primary_url": "https://example.com/",
                "default_locale": "ru-KZ",
                "monthly_budget_usd": "1",
            },
        )
        assert project.status_code == 201, project.text
        path = API_ORIGIN + f"/api/v1/projects/{project.json()['id']}"
        request = {
            "model": "fixture-check-v1",
            "units": 5,
            "scenario": "timeout_after_accept",
        }
        quote = client.post(path + "/jobs/quote", headers=headers, json=request)
        assert quote.status_code == 201, quote.text
        result = client.post(
            path + "/jobs",
            headers={**headers, "Idempotency-Key": str(uuid4())},
            json={
                "type": "provider.fixture",
                "request": request,
                "quote_id": quote.json()["id"],
            },
        )
        assert result.status_code == 202, result.text
        jid = result.json()["id"]
        celery = create_celery(LocalServices(ROOT))
        for _ in range(2):
            celery.send_task("jobs.execute", args=[jid], queue="control", retry=False)
        deadline = time.monotonic() + 20
        while True:
            out = client.get(path + f"/jobs/{jid}", headers=headers).json()
            if out["status"] == "succeeded":
                break
            assert out["status"] in {"queued", "running", "retry_wait"}, out
            assert time.monotonic() < deadline, (
                "Synthetic receipt reconciliation did not finish"
            )
            time.sleep(0.1)
        assert Decimal(out["cost"]["actual_usd"]) == Decimal("0.05")
        assert Decimal(out["cost"]["held_usd"]) == 0
        ledger = client.get(path + "/usage/ledger", headers=headers).json()["items"]
        assert len(ledger) == 1 and ledger[0]["mode"] == "synthetic"
    finally:
        assert (
            client.delete(
                API_ORIGIN + f"/api/v1/workspaces/{wid}",
                headers={**headers, "If-Match": '"1"'},
            ).status_code
            == 204
        )


def test_stopped_worker_cannot_produce_a_successful_queue_receipt(
    runtime: tuple[httpx2.Client, subprocess.Popen[bytes]],
) -> None:
    client, worker = runtime
    stop(worker)
    assert worker_health("live").returncode == 1
    assert worker_health("ready").returncode == 1
    result = command(sys.executable, "scripts/check_local_queue.py")
    assert result.returncode == 1
    assert "QUEUE_ROUNDTRIP_FAILED" in result.stderr
    # HTTP service readiness is separate from the worker's operational readiness.
    assert client.get(f"{API_ORIGIN}/health/ready").status_code == 200
