"""Opt-in checks of real local services using synthetic, isolated fixture data.

RUN_LOCAL_INFRA_RECREATE=1 additionally recreates the three local containers.
No live providers, SDK dependencies, real project data or volume deletion.
"""

import hashlib
import json
import os
import socket
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest

from seo_optimus_backend.config import load_settings

ROOT = Path(__file__).resolve().parents[2]
CONFIG = load_settings(ROOT)
CREDENTIALS = ROOT / ".data" / "compose"
COMPOSE = [
    "docker",
    "compose",
    "-f",
    str(ROOT / "infra" / "compose" / "compose.yaml"),
]
pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LOCAL_INFRA_TESTS") != "1",
    reason="Requires explicitly enabled local Compose; no default network tests",
)


def run(args: list[str], stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args, input=stdin, text=True, capture_output=True, cwd=ROOT, timeout=180
    )


def compose(*args: str, stdin: str | None = None) -> str:
    result = run([*COMPOSE, *args], stdin)
    assert result.returncode == 0, f"Compose failed: {args[:3]} (output withheld)"
    return result.stdout.strip()


def sql(query: str) -> str:
    return compose(
        "exec",
        "-T",
        "postgres",
        "sh",
        "-ec",
        'export PGPASSWORD="$(cat /run/secrets/postgres_password)"; '
        "exec psql -h 127.0.0.1 -U postgres -d seo_optimus -v ON_ERROR_STOP=1 -At",
        stdin=query,
    )


def redis(*args: str) -> str:
    return compose(
        "exec",
        "-T",
        "redis",
        "sh",
        "-ec",
        'export REDISCLI_AUTH="$(cat /run/secrets/redis_password)"; '
        'exec redis-cli --no-auth-warning --raw -e "$@"',
        "fixture",
        *args,
    )


def s3(method: str, key: str, *, auth: str = "valid") -> tuple[int, str]:
    # Credentials go through stdin, never command arguments or console output.
    # curl handles SigV4; this fixture does not implement its own signing scheme.
    config = [
        f'url="http://127.0.0.1:{CONFIG.storage_port}/seo-optimus-local/{key}"',
        f'request="{method}"',
    ]
    if auth != "anonymous":
        values = dict(
            line.split("=", 1)
            for line in (CREDENTIALS / "garage.env").read_text().splitlines()
        )
        secret = values["GARAGE_DEFAULT_SECRET_KEY"] if auth == "valid" else "invalid"
        config.extend(
            [
                'aws-sigv4="aws:amz:garage:s3"',
                f'user="{values["GARAGE_DEFAULT_ACCESS_KEY"]}:{secret}"',
            ]
        )
    if method == "PUT":
        config.append('data="synthetic-t00-fixture"')
    result = run(
        [
            "curl",
            "--disable",
            "--silent",
            "--show-error",
            "--noproxy",
            "*",
            "--connect-timeout",
            "3",
            "--max-time",
            "15",
            "--config",
            "-",
            "--write-out",
            "\n%{http_code}",
        ],
        "\n".join(config) + "\n",
    )
    assert result.returncode == 0, "Local S3 request failed (output withheld)"
    body, _, status = result.stdout.rpartition("\n")
    return int(status), body


def test_health_loopback_ports_and_persistent_mounts() -> None:
    for service, target, published in (
        ("postgres", "5432/tcp", CONFIG.postgres_port),
        ("redis", "6379/tcp", CONFIG.redis_port),
        ("storage", "3900/tcp", CONFIG.storage_port),
    ):
        container = compose("ps", "-q", service)
        assert container
        result = run(
            [
                "docker",
                "inspect",
                "--format",
                "{{json .State.Health.Status}}\n{{json .NetworkSettings.Ports}}\n"
                "{{json .Mounts}}",
                container,
            ]
        )
        assert result.returncode == 0
        state, ports, mounts = map(json.loads, result.stdout.splitlines())
        assert state == "healthy"
        # Check actual Engine mappings, not just the requested Compose settings.
        bindings = {key: value for key, value in ports.items() if value}
        assert bindings == {
            target: [{"HostIp": "127.0.0.1", "HostPort": str(published)}]
        }
        assert any(mount["Type"] == "volume" and mount["RW"] for mount in mounts)
        with socket.create_connection(("127.0.0.1", published), timeout=3):
            pass


def test_postgres_vector_and_authentication() -> None:
    output = sql(
        "BEGIN; CREATE EXTENSION IF NOT EXISTS vector; "
        "SELECT '[1,2]'::vector <-> '[4,6]'::vector; ROLLBACK;"
    )
    assert "5" in output.splitlines()
    denied = run(
        [
            *COMPOSE,
            "exec",
            "-T",
            "postgres",
            "env",
            "PGPASSWORD=invalid",
            "psql",
            "-h",
            "127.0.0.1",
            "-U",
            "postgres",
            "-d",
            "seo_optimus",
            "-c",
            "SELECT 1",
        ]
    )
    assert denied.returncode != 0
    assert "password authentication failed" in denied.stderr


def test_redis_requires_authentication() -> None:
    assert redis("PING") == "PONG"
    for prefix, expected in (
        ([], "NOAUTH"),
        (["env", "REDISCLI_AUTH=invalid"], "WRONGPASS"),
    ):
        denied = run(
            [*COMPOSE, "exec", "-T", "redis", *prefix, "redis-cli", "-e", "PING"]
        )
        assert denied.returncode != 0
        assert expected in denied.stdout + denied.stderr


def test_redis_acl_is_private_and_readable_after_privilege_drop() -> None:
    output = compose(
        "exec",
        "-T",
        "redis",
        "sh",
        "-ec",
        'test "$(stat -c %u /run/seo-redis/users.acl)" = "$(id -u redis)"; '
        'test "$(stat -c %a /run/seo-redis/users.acl)" = 600; '
        'test "$(stat -c %a /run/seo-redis)" = 700; '
        "/bin/setpriv --reuid redis --regid redis --clear-groups "
        "--bounding-set=-all test -r /run/seo-redis/users.acl; "
        "echo PRIVATE_ACL_READABLE",
    )
    assert output == "PRIVATE_ACL_READABLE"


def test_s3_object_readback_and_private_bucket() -> None:
    key = f"fixtures/t00/{uuid4().hex}"
    try:
        assert s3("PUT", key)[0] == 200
        assert s3("GET", key) == (200, "synthetic-t00-fixture")
        assert s3("GET", key, auth="anonymous")[0] == 403
        assert s3("GET", "", auth="anonymous")[0] == 403
        assert s3("GET", key, auth="invalid")[0] == 403
    finally:
        assert s3("DELETE", key)[0] == 204


def test_local_credentials_are_private_and_initialization_is_idempotent() -> None:
    before = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in CREDENTIALS.iterdir()
    }
    assert CREDENTIALS.stat().st_mode & 0o077 == 0
    assert all(path.stat().st_mode & 0o077 == 0 for path in CREDENTIALS.iterdir())
    result = run([sys.executable, "scripts/init_local_infra.py"])
    assert result.returncode == 0
    after = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in CREDENTIALS.iterdir()
    }
    assert before == after


def test_service_logs_do_not_contain_local_secrets() -> None:
    logs = compose("logs", "--no-color")
    values = [
        (CREDENTIALS / name).read_text().strip()
        for name in ("postgres_password", "redis_password", "garage_rpc_secret")
    ]
    probe_password = ROOT / ".data" / "runtime" / "postgres_password"
    if probe_password.is_file():
        values.append(probe_password.read_text().strip())
    values.extend(
        line.split("=", 1)[1]
        for line in (CREDENTIALS / "garage.env").read_text().splitlines()
        if line.startswith("GARAGE_DEFAULT_SECRET_KEY=")
    )
    if any(value in logs for value in values):
        pytest.fail("Local credentials found in service logs (values withheld)")


@pytest.mark.skipif(
    os.environ.get("RUN_LOCAL_INFRA_RECREATE") != "1",
    reason="Explicit opt-in required to recreate the running local containers",
)
def test_synthetic_data_survives_container_recreation() -> None:
    suffix = uuid4().hex
    table = f"t00_fixture_{suffix}"
    key = f"fixtures:t00:{suffix}"
    object_key = f"fixtures/t00/{suffix}"
    try:
        sql(
            f"CREATE TABLE {table} (value text); "
            f"INSERT INTO {table} VALUES ('synthetic');"
        )
        assert redis("SET", key, "synthetic", "EX", "3600") == "OK"
        assert s3("PUT", object_key)[0] == 200
        before = compose("ps", "-q").splitlines()
        compose("up", "-d", "--force-recreate", "--wait", "--wait-timeout", "120")
        assert set(before).isdisjoint(compose("ps", "-q").splitlines())
        assert sql(f"SELECT value FROM {table};") == "synthetic"
        assert redis("GET", key) == "synthetic"
        assert s3("GET", object_key) == (200, "synthetic-t00-fixture")
    finally:
        # Only this invocation's synthetic fixtures; never delete volumes/buckets.
        sql(f"DROP TABLE IF EXISTS {table};")
        redis("DEL", key)
        assert s3("DELETE", object_key)[0] == 204
