from pathlib import Path

import pytest
from scripts import init_local_infra
from scripts.audit_dependencies import python_queries
from scripts.configure_local import ROOT, configure_environment
from scripts.scan_secrets import findings, local_credentials

from seo_optimus_backend.config import ConfigurationError


def test_scan_redacts_findings_and_detects_known_credentials() -> None:
    canary = b"synthetic-only-secret"
    assert findings(b"arbitrary source " + canary, (canary,)) == ["LOCAL_CREDENTIAL"]
    assert findings(b"AK" + b"IA" + b"A" * 16) == ["AWS_ACCESS_KEY"]
    assert findings(b"-----BEGIN " + b"PRIVATE KEY-----") == ["PRIVATE_KEY"]
    assert findings(b"gh" + b"p_" + b"a" * 40) == ["GITHUB_TOKEN"]
    assert findings(b"s" + b"k-" + b"x" * 24) == ["PROVIDER_KEY"]
    assert not findings(b"password=synthetic-only-fixture; default budget=0")


def test_dependency_queries_contain_only_locked_public_package_metadata() -> None:
    queries = python_queries()
    assert queries
    for row in queries:
        assert set(row) == {"package", "version"}
        assert isinstance(row["version"], str)
        assert isinstance(row["package"], dict)
        assert row["package"]["ecosystem"] == "PyPI"


def test_fresh_setup_scan_before_runtime_credentials_exist(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".env.example").write_bytes((ROOT / ".env.example").read_bytes())
    configure_environment(tmp_path)
    monkeypatch.setattr(init_local_infra, "DIRECTORY", tmp_path / ".data/compose")
    init_local_infra.main()
    values = local_credentials(tmp_path)
    assert len(values) == 5  # Compose DB, Redis, RPC and two S3 credentials.
    assert not (tmp_path / ".data/runtime").exists()
    assert findings(b"source=" + values[0], values) == ["LOCAL_CREDENTIAL"]
    runtime = tmp_path / ".data/runtime"
    runtime.mkdir(mode=0o700)
    credential = runtime / "auth_key"
    credential.write_text("a" * 64)
    credential.chmod(0o600)
    assert len(local_credentials(tmp_path)) == 6
    credential.write_text("invalid-synthetic-value")
    with pytest.raises(ConfigurationError):
        local_credentials(tmp_path)
    credential.unlink()
    credential.symlink_to(tmp_path / "missing-synthetic-target")
    with pytest.raises(ConfigurationError):
        local_credentials(tmp_path)


def test_gsc_credentials_are_scanned_without_opening_grant_files(
    tmp_path: Path,
) -> None:
    import json
    import secrets

    runtime = tmp_path / ".data/runtime"
    runtime.mkdir(parents=True, mode=0o700)
    aws = {
        k: secrets.token_hex(16)
        for k in ("AccessKeyId", "SecretAccessKey", "SessionToken")
    }
    keys = {
        k: secrets.token_hex(32)
        for k in ("gsc_key", "gsc_grant_key_2", "gsc_client_secret")
    }
    for name, value in {**keys, "gsc_aws_session": json.dumps(aws)}.items():
        path = runtime / name
        path.write_text(value)
        path.chmod(0o600)
    known = local_credentials(tmp_path)
    for value in [*keys.values(), *aws.values()]:
        assert findings(value.encode(), known) == ["LOCAL_CREDENTIAL"]
    (runtime / "gsc_client_secret").chmod(0o644)
    with pytest.raises(ConfigurationError):
        local_credentials(tmp_path)
