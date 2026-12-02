"""Synthetic configuration and file fixtures; no service calls or real secrets."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from seo_optimus_backend.config import ConfigurationError, load_settings, parse_env
from seo_optimus_backend.local import LocalServices

ROOT = Path(__file__).resolve().parents[2]


def test_example_matches_safe_defaults(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text((ROOT / ".env.example").read_text())
    settings = load_settings(tmp_path, {})
    assert settings.api_port == 18000
    assert settings.environment == "local"
    assert settings.paid_integrations_enabled is False
    assert settings.cms_writes_enabled is False
    assert settings.live_provider_tests is False
    assert settings.paid_budget_usd == 0


def test_environment_overrides_file_and_empty_does_not_fall_back(
    tmp_path: Path,
) -> None:
    (tmp_path / ".env").write_text("SEO_API_PORT=18100\n")
    assert load_settings(tmp_path, {"SEO_API_PORT": "18101"}).api_port == 18101
    with pytest.raises(ConfigurationError):
        load_settings(tmp_path, {"SEO_API_PORT": ""})


@pytest.mark.parametrize(
    "name,value",
    [
        ("SEO_API_PORT", "abc"),
        ("SEO_API_PORT", "0"),
        ("SEO_API_PORT", "65536"),
        ("SEO_API_PORT", "18000.0"),
        ("SEO_API_PORT", "13000"),
        ("SEO_POSTGRES_PORT", "-1"),
        ("SEO_ENVIRONMENT", "production"),
        ("SEO_PAID_INTEGRATIONS_ENABLED", "true"),
        ("SEO_CMS_WRITES_ENABLED", "true"),
        ("SEO_CMS_WRITES_ENABLED", "1"),
        ("SEO_CMS_WRITES_ENABLED", "False"),
        ("LIVE_PROVIDER_TESTS", "1"),
        ("SEO_PAID_BUDGET_USD", "0.01"),
        ("SEO_PAID_BUDGET_USD", "NaN"),
        ("SEO_PAID_BUDGET_USD", "Infinity"),
        ("SEO_AP_PORT", "18000"),
        ("seo_api_port", "18000"),
        ("SEO_STORAGE_ENDPOINT", "https://example.invalid"),
        ("SEO_POSTGRES_USER", "postgres"),
        ("SEO_POSTGRES_PASSWORD", "synthetic-secret"),
        ("NEXT_PUBLIC_SECRET", "synthetic-secret"),
        ("SEO_LOCAL_ROOT", "relative/path"),
    ],
)
def test_invalid_environment_is_rejected_without_values(
    tmp_path: Path, name: str, value: str
) -> None:
    with pytest.raises(ConfigurationError) as caught:
        load_settings(tmp_path, {name: value})
    assert str(caught.value) == "CONFIG_INVALID (values withheld)"
    assert "synthetic-secret" not in repr(caught.value)


@pytest.mark.parametrize(
    "text",
    [
        "not an assignment",
        'SEO_API_PORT="18000',
        "export SEO_API_PORT=18000",
        "SEO_API_PORT=18000\nSEO_API_PORT=18100",
        "SEO_API_PORT=$(ignored)",
        "SEO_API_PORT=`ignored`",
        "SEO_API_PORT=18000 # inline comment",
        "SEO_LOCAL_ROOT=/tmp",
        "#" + "x" * 16384,
    ],
)
def test_malformed_env_file_is_not_partially_accepted(
    tmp_path: Path, text: str
) -> None:
    (tmp_path / ".env").write_text(text)
    with pytest.raises(ConfigurationError):
        load_settings(tmp_path, {})


def test_env_file_is_data_with_matching_quotes() -> None:
    assert parse_env("# comment\nSEO_API_PORT='18100'\r\n") == {"SEO_API_PORT": "18100"}


def test_symlinked_env_is_rejected(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.write_text("SEO_API_PORT=18100\n")
    (tmp_path / ".env").symlink_to(source)
    with pytest.raises(ConfigurationError):
        load_settings(tmp_path, {})


def test_secret_permissions_content_and_symlinks_fail_closed(tmp_path: Path) -> None:
    services = LocalServices(tmp_path)
    directory = tmp_path / ".data/runtime"
    directory.mkdir(parents=True, mode=0o700)
    path = directory / "postgres_password"
    path.write_text("a" * 64)  # explicitly synthetic, never a provider credential
    path.chmod(0o600)
    assert services.postgres_password() == "a" * 64
    assert "a" * 64 not in repr(services)
    path.chmod(0o644)
    with pytest.raises(ConfigurationError):
        services.postgres_password()
    path.chmod(0o600)
    path.write_text("invalid-synthetic-value")
    with pytest.raises(ConfigurationError):
        services.postgres_password()
    path.unlink()
    path.symlink_to(tmp_path / "outside")
    with pytest.raises(ConfigurationError):
        services.postgres_password()


def test_symlinked_pid_directory_is_rejected(tmp_path: Path) -> None:
    (tmp_path / ".data").mkdir()
    (tmp_path / ".data/runtime").symlink_to(tmp_path / "outside")
    with pytest.raises(ConfigurationError):
        _ = LocalServices(tmp_path).worker_pidfile


@pytest.mark.parametrize("module", ["seo_optimus_api", "seo_optimus_worker"])
def test_invalid_configuration_prevents_startup(tmp_path: Path, module: str) -> None:
    environment = {
        **os.environ,
        "SEO_LOCAL_ROOT": str(tmp_path),
        "SEO_CMS_WRITES_ENABLED": "true",
        "SEO_POSTGRES_PASSWORD": "synthetic-secret",
    }
    result = subprocess.run(
        [sys.executable, "-m", module],
        env=environment,
        capture_output=True,
        text=True,
        timeout=5,
    )
    assert result.returncode == 1
    assert "CONFIG_INVALID" in result.stderr
    assert "synthetic-secret" not in result.stdout + result.stderr
