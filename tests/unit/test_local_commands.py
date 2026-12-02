"""Safe setup preservation, Make failures and process-group cleanup."""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from scripts.configure_local import ROOT, configure_environment
from scripts.dev import terminate
from scripts.init_local_infra import configure_garage_rpc

from seo_optimus_backend.config import ConfigurationError


def test_garage_rpc_env_preserves_synthetic_key_and_is_idempotent(
    tmp_path: Path,
) -> None:
    source = tmp_path / "garage_rpc_secret"
    source.write_text("a" * 64 + "\n")
    source.chmod(0o600)
    before = source.read_bytes(), source.stat().st_mtime_ns
    configure_garage_rpc(tmp_path)
    target = tmp_path / "garage-rpc.env"
    assert target.read_text() == f"GARAGE_RPC_SECRET={'a' * 64}\n"
    assert target.stat().st_mode & 0o077 == 0
    timestamp = target.stat().st_mtime_ns
    configure_garage_rpc(tmp_path)
    assert target.stat().st_mtime_ns == timestamp
    assert (source.read_bytes(), source.stat().st_mtime_ns) == before


@pytest.mark.parametrize("invalid", ["format", "permissions", "symlink"])
def test_garage_rpc_rejects_invalid_synthetic_source(
    tmp_path: Path, invalid: str
) -> None:
    source = tmp_path / "garage_rpc_secret"
    source.write_text("a" * 64 + "\n")
    source.chmod(0o600)
    if invalid == "format":
        source.write_text("synthetic-private")
    elif invalid == "permissions":
        source.chmod(0o644)
    else:
        original = tmp_path / "original"
        source.rename(original)
        source.symlink_to(original)
    with pytest.raises(SystemExit, match="values withheld"):
        configure_garage_rpc(tmp_path)
    assert not (tmp_path / "garage-rpc.env").exists()


@pytest.mark.parametrize("symlink", [False, True])
def test_garage_rpc_never_overwrites_invalid_existing_target(
    tmp_path: Path, symlink: bool
) -> None:
    source = tmp_path / "garage_rpc_secret"
    source.write_text("a" * 64 + "\n")
    source.chmod(0o600)
    target = tmp_path / "garage-rpc.env"
    if symlink:
        target.symlink_to(source)
    else:
        target.write_text("synthetic-private")
        target.chmod(0o600)
    before = target.read_bytes()
    with pytest.raises(SystemExit, match="values withheld"):
        configure_garage_rpc(tmp_path)
    assert target.read_bytes() == before


def test_setup_creates_private_env_and_preserves_existing_values(
    tmp_path: Path,
) -> None:
    (tmp_path / ".env.example").write_text("SEO_API_PORT=18100\n")
    configure_environment(tmp_path)
    path = tmp_path / ".env"
    assert path.read_text() == "SEO_API_PORT=18100\n"
    assert path.stat().st_mode & 0o077 == 0
    path.write_text("SEO_API_PORT=18200\n")
    configure_environment(tmp_path)
    assert path.read_text() == "SEO_API_PORT=18200\n"


def test_setup_rejects_symlink_without_modifying_target(tmp_path: Path) -> None:
    original = tmp_path / "original"
    original.write_text("synthetic-private\n")
    (tmp_path / ".env").symlink_to(original)
    with pytest.raises(ConfigurationError):
        configure_environment(tmp_path)
    assert original.read_text() == "synthetic-private\n"


@pytest.mark.parametrize(
    "target,override", [("test", "UV=false"), ("openapi", "PNPM=false")]
)
def test_make_propagates_command_failure(target: str, override: str) -> None:
    result = subprocess.run(
        ["make", "--no-print-directory", target, override],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=5,
    )
    assert result.returncode != 0


def test_terminate_stops_descendant_after_leader_exit() -> None:
    process = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import subprocess,sys; "
            "p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']); "
            "print(p.pid,flush=True)",
        ],
        start_new_session=True,
        stdout=subprocess.PIPE,
    )
    assert process.stdout is not None
    child = int(process.stdout.readline())
    process.wait(timeout=5)
    try:
        terminate(process)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                os.kill(child, 0)
            except ProcessLookupError:
                return
            state = subprocess.run(
                ["ps", "-o", "stat=", "-p", str(child)],
                capture_output=True,
                text=True,
                timeout=2,
            )
            if not state.stdout.strip() or state.stdout.strip().startswith("Z"):
                return
            time.sleep(0.02)
        pytest.fail("Owned descendant remained alive")
    finally:
        process.stdout.close()
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def test_repeated_sigterm_does_not_interrupt_cleanup() -> None:
    source = """
import signal, time
from scripts.dev import interrupted
signal.signal(signal.SIGTERM, interrupted)
print('READY', flush=True)
try:
    time.sleep(10)
except KeyboardInterrupt:
    print('CLEANING', flush=True)
    time.sleep(.2)
    print('CLEANED', flush=True)
"""
    process = subprocess.Popen(
        [sys.executable, "-c", source],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert process.stdout is not None
    try:
        assert process.stdout.readline().strip() == "READY"
        process.send_signal(signal.SIGTERM)
        assert process.stdout.readline().strip() == "CLEANING"
        process.send_signal(signal.SIGTERM)
        output, _ = process.communicate(timeout=5)
        assert process.returncode == 0
        assert output.strip() == "CLEANED"
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
        process.stdout.close()
