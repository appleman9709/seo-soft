"""Local synthetic process wiring; never contact Google or a broker."""

import os
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from seo_optimus_api.main import create_app
from seo_optimus_backend.config import ConfigurationError
from seo_optimus_backend.gsc.runtime import google_runtime
from seo_optimus_backend.health import ReadinessMonitor
from seo_optimus_backend.local import LocalServices
from seo_optimus_worker.app import create_celery

ENV = {"GSC_ENABLED": "1", "GSC_WEB_ORIGIN": "https://app.example.com"}


def setup_local(root: Path) -> LocalServices:
    settings = LocalServices(root)
    private = settings.worker_pidfile.parent
    private.mkdir(parents=True, mode=0o700)
    (private / "gsc").mkdir(mode=0o700)
    for key, value in {
        "gsc_client_id": "synthetic-client",
        "gsc_client_secret": "synthetic-private",
        "gsc_key": os.urandom(32).hex(),
        "redis_password": os.urandom(32).hex(),
    }.items():
        file = private / key
        if key == "redis_password":
            file = private.parent / "compose" / key
            file.parent.mkdir(mode=0o700)
        file.write_text(value)
        file.chmod(0o600)
    return settings


def test_disabled_and_invalid(tmp_path: Path) -> None:
    settings = LocalServices(tmp_path)
    assert google_runtime(settings, {}) is None
    with pytest.raises(ConfigurationError):
        google_runtime(settings, ENV)
    settings = setup_local(tmp_path)
    for origin in (
        "http://app.example.com",
        "https://user@example.com",
        "https://example.com/bad",
    ):
        with pytest.raises(ConfigurationError):
            google_runtime(settings, {**ENV, "GSC_WEB_ORIGIN": origin})
    (settings.worker_pidfile.parent / "gsc_client_secret").chmod(0o644)
    with pytest.raises(ConfigurationError) as failure:
        google_runtime(settings, ENV)
    assert "synthetic" not in str(failure.value)


def test_shared_configuration_and_worker_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = setup_local(tmp_path)
    api = google_runtime(settings, ENV)
    worker = google_runtime(settings, ENV)
    assert api and worker
    assert api.adapter.analytics and api.adapter.sites
    assert api.adapter.redirect == ENV["GSC_WEB_ORIGIN"] + "/oauth/gsc/callback"

    async def up() -> None:
        pass

    with TestClient(
        create_app(ReadinessMonitor({"postgres": up}), runtime=api)
    ) as client:
        assert client.get("/health/ready").status_code == 503
        settings.worker_pidfile.write_text(str(os.getpid()))
        worker.publish_worker()
        assert client.get("/health/ready").json()["checks"]["gsc"] == "up"
        mismatch = google_runtime(
            settings, {**ENV, "GSC_WEB_ORIGIN": "https://different.example.com"}
        )
        assert mismatch
        mismatch.publish_worker()
        response = client.get("/health/ready")
        assert (
            response.status_code == 503 and response.json()["checks"]["gsc"] == "down"
        )
        assert "synthetic" not in response.text
        worker.publish_worker()
        assert client.get("/health/ready").status_code == 200
        settings.worker_pidfile.unlink()
        assert client.get("/health/ready").status_code == 503

    execute = Mock()
    monkeypatch.setattr(
        "seo_optimus_backend.identity.repository.local_engine", lambda: None
    )
    monkeypatch.setattr("seo_optimus_backend.jobs.runtime.control_engine", lambda: None)
    monkeypatch.setattr("seo_optimus_backend.jobs.runtime.execute", execute)
    with create_celery(settings, google_oauth=worker.adapter) as app:
        job = uuid4()
        app.tasks["jobs.execute"].run(str(job))
        execute.assert_called_once_with(job, None, None, google_oauth=worker.adapter)


def test_worker_must_share_key_and_private_directory(tmp_path: Path) -> None:
    settings = setup_local(tmp_path)
    api = google_runtime(settings, ENV)
    assert api
    settings.worker_pidfile.write_text(str(os.getpid()))
    api.publish_worker()
    api.check()
    key = settings.worker_pidfile.parent / "gsc_key"
    key.write_text(os.urandom(32).hex())
    other = google_runtime(settings, ENV)
    assert other
    with pytest.raises(ConfigurationError):
        other.check()
    proof = api.adapter.root / "worker.proof"
    proof.unlink()
    proof.symlink_to(key)
    with pytest.raises(ConfigurationError):
        api.check()


def test_quota_configuration_and_unavailable_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    from seo_optimus_backend.gsc.quota import ImportLimits
    from seo_optimus_backend.identity.repository import AccessError

    settings = setup_local(tmp_path)
    limits = {name: 20 for name in ImportLimits.model_fields}
    for bad in (
        {},
        {**limits, "second": 0},
        {**limits, "day": True},
        {**limits, "other": 3},
    ):
        with pytest.raises(ConfigurationError):
            google_runtime(settings, {**ENV, "GSC_IMPORT_LIMITS": json.dumps(bad)})
    runtime = google_runtime(settings, {**ENV, "GSC_IMPORT_LIMITS": json.dumps(limits)})
    assert runtime and runtime.adapter.quota
    settings.worker_pidfile.write_text(str(os.getpid()))
    runtime.publish_worker()
    runtime.check()
    different = google_runtime(
        settings, {**ENV, "GSC_IMPORT_LIMITS": json.dumps({**limits, "day": 21})}
    )
    assert different
    with pytest.raises(ConfigurationError):
        different.check()
    quota = runtime.adapter.quota
    failed = Mock(side_effect=TimeoutError("synthetic-private"))
    monkeypatch.setattr(quota.redis, "eval", failed)
    with pytest.raises(AccessError, match="GSC_QUOTA_UNAVAILABLE") as unavailable:
        quota.reserve(uuid4(), uuid4(), "sc-domain:example.com")
    assert "synthetic-private" not in str(unavailable.value)
    failed.assert_called_once()


def test_versioned_keys_are_shared_and_validated(tmp_path: Path) -> None:
    settings = setup_local(tmp_path)
    root = settings.worker_pidfile.parent
    settings.worker_pidfile.write_text(str(os.getpid()))
    for v in [1, 2]:
        path = root / f"gsc_grant_key_{v}"
        path.write_text(os.urandom(32).hex())
        path.chmod(0o600)

    def config(versions: str) -> dict[str, str]:
        return {**ENV, "GSC_GRANT_KEY_VERSIONS": versions}

    for invalid in ("[]", "[0]", "[1,2]", "[1,1]", "[true]", "[3]", "[1,-1]", "null"):
        with pytest.raises(ConfigurationError):
            google_runtime(settings, config(invalid))
    worker = google_runtime(settings, config("[2,1,0]"))
    api = google_runtime(settings, config("[2,1,0]"))
    old = google_runtime(settings, config("[1,0]"))
    assert worker and api and old
    worker.publish_worker()
    api.check()
    with pytest.raises(ConfigurationError):
        old.check()
    path.write_text(os.urandom(32).hex())
    mismatch = google_runtime(settings, config("[2,1,0]"))
    assert mismatch
    with pytest.raises(ConfigurationError):
        mismatch.check()


def test_managed_login_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    from seo_optimus_api.main import local_application

    settings = setup_local(tmp_path)
    monkeypatch.setenv("SEO_LOCAL_ROOT", str(tmp_path))
    monkeypatch.setenv("SEO_DEV_AUTH_ENABLED", "false")
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("GSC_OIDC_ISSUER", raising=False)
    with pytest.raises(ConfigurationError):
        local_application()
    monkeypatch.setenv("GSC_OIDC_ISSUER", "https://issuer.example.com")
    with pytest.raises(ConfigurationError):
        local_application()
    keys = settings.worker_pidfile.parent / "oidc_jwks"
    keys.write_text(json.dumps({"keys": []}))
    keys.chmod(0o600)
    with pytest.raises(ConfigurationError):
        local_application()
    monkeypatch.setenv("SEO_DEV_AUTH_ENABLED", "true")
    with pytest.raises(ConfigurationError):
        local_application()


def test_inspection_limits_are_opt_in_and_shared(tmp_path: Path) -> None:
    import json

    settings = setup_local(tmp_path)
    default = google_runtime(settings, ENV)
    assert default and default.adapter.inspection is None
    limits = {
        "cloud_project": "synthetic",
        "project_day": 4,
        "project_minute": 2,
        "site_day": 2,
        "site_minute": 1,
    }
    configured = google_runtime(
        settings, {**ENV, "GSC_INSPECTION_LIMITS": json.dumps(limits)}
    )
    assert configured and configured.adapter.inspection
    settings.worker_pidfile.write_text(str(os.getpid()))
    configured.publish_worker()
    configured.check()
    with pytest.raises(ConfigurationError):
        default.check()
    with pytest.raises(ConfigurationError):
        google_runtime(
            settings,
            {**ENV, "GSC_INSPECTION_LIMITS": json.dumps({**limits, "site_day": 0})},
        )
