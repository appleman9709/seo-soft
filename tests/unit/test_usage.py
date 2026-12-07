"""Explicitly synthetic gateway boundaries, no service or paid network."""

import asyncio
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from seo_optimus_backend.config import ConfigurationError, load_settings
from seo_optimus_backend.identity.models import Project
from seo_optimus_backend.identity.repository import AccessError, Repository
from seo_optimus_backend.jobs.schemas import (
    CheckpointInput,
    ProviderJobInput,
    job_input,
)
from seo_optimus_backend.usage.contracts import ProviderRequest, Receipt
from seo_optimus_backend.usage.gateway import Registry
from seo_optimus_backend.usage.secrets import LocalSecretStore, SecretRef


def test_registry_disabled_and_explicit_synthetic_config(tmp_path: Path) -> None:
    registry = Registry()
    request = ProviderRequest(model="fixture-check-v1", units=3)
    assert registry.capabilities()[0].mode == "synthetic"
    assert not registry.capabilities()[0].enabled
    with pytest.raises(AccessError, match="PROVIDER_DISABLED"):
        registry.quote(request)
    rate, high = Registry(enabled=True).quote(request)
    assert high == Decimal("0.03") and rate.version == "synthetic-fixture-1"
    with pytest.raises(AccessError, match="PROVIDER_CAPABILITY_UNAVAILABLE"):
        Registry(enabled=True).quote(request.model_copy(update={"model": "unverified"}))
    assert load_settings(tmp_path, {}).mock_provider_enabled is False
    assert load_settings(
        tmp_path, {"SEO_MOCK_PROVIDER_ENABLED": "true"}
    ).mock_provider_enabled
    for value in ("1", "True", "", "synthetic-secret"):
        with pytest.raises(ConfigurationError):
            load_settings(tmp_path, {"SEO_MOCK_PROVIDER_ENABLED": value})


@pytest.mark.parametrize(
    "payload",
    [
        {"state": "rejected", "actual_usd": None},
        {"state": "rejected", "actual_usd": "0.01"},
        {"state": "success", "actual_usd": "0.01"},
        {"state": "pending", "actual_usd": "0"},
        {"state": "pending", "processed": 1},
        {"state": "pending", "error_code": "PROVIDER_FORBIDDEN"},
        {"state": "pending", "token": "synthetic-secret"},
        {"state": "success", "receipt_key": "bad\nreceipt"},
        {"state": "success", "receipt_key": "ok", "actual_usd": "NaN"},
        {"state": "success", "receipt_key": "ok", "actual_usd": "-1"},
    ],
)
def test_receipt_rejects_missing_or_contradictory_evidence(
    payload: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        Receipt.model_validate(payload)


def test_job_type_union_does_not_allow_checkpoint_to_bypass_quote() -> None:
    assert isinstance(job_input.validate_python({}), CheckpointInput)
    with pytest.raises(ValidationError):
        job_input.validate_python({"type": "provider.fixture", "units": 1})
    with pytest.raises(ValidationError):
        CheckpointInput.model_validate({"type": "provider.fixture"})
    data = {
        "type": "provider.fixture",
        "quote_id": str(uuid4()),
        "request": {"model": "fixture-check-v1", "units": 1},
    }
    assert isinstance(job_input.validate_python(data), ProviderJobInput)
    for addition in (
        {"project_id": str(uuid4())},
        {"secret": "synthetic-secret"},
        {"synthetic": False},
    ):
        with pytest.raises(ValidationError):
            job_input.validate_python({**data, **addition})


def test_local_secret_scope_permissions_symlinks_and_redaction(tmp_path: Path) -> None:
    workspace, project, secret = uuid4(), uuid4(), uuid4()
    reference = SecretRef(workspace, project, secret)
    directory = tmp_path / str(workspace) / str(project)
    directory.mkdir(parents=True)
    for path in (tmp_path, tmp_path / str(workspace), directory):
        path.chmod(0o700)
    path = directory / str(secret)
    path.write_text("synthetic-only-provider-key")
    path.chmod(0o600)
    repo = Mock(spec=Repository, workspace_id=workspace, project_id=project)
    repo.project.return_value = Project(workspace_id=workspace, id=project)
    store = LocalSecretStore(tmp_path)
    value = asyncio.run(store.resolve(repo, reference))
    assert value.get_secret_value() == "synthetic-only-provider-key"
    assert "synthetic-only" not in repr(value)
    path.chmod(0o644)
    with pytest.raises(AccessError, match="CREDENTIAL_UNAVAILABLE"):
        asyncio.run(store.resolve(repo, reference))
    path.chmod(0o600)
    path.rename(directory / "source")
    path.symlink_to(directory / "source")
    with pytest.raises(AccessError, match="CREDENTIAL_UNAVAILABLE"):
        asyncio.run(store.resolve(repo, reference))
    repo.project_id = uuid4()
    with pytest.raises(AccessError, match="RESOURCE_NOT_FOUND"):
        asyncio.run(store.resolve(repo, reference))
