"""Synthetic KMS contract, local SDK stubs only. Never use ambient credentials."""

import hashlib
import json
import os
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest
from botocore.client import BaseClient
from botocore.stub import Stubber
from test_google_runtime import ENV, setup_local

from seo_optimus_backend.config import ConfigurationError
from seo_optimus_backend.gsc import kms
from seo_optimus_backend.gsc.grants import MAGIC, VaultUnavailable, seal, unseal
from seo_optimus_backend.gsc.runtime import google_runtime

ARN = "arn:aws:kms:us-east-1:123456789012:key/11111111-1111-4111-8111-111111111111"
OTHER = ARN[:-1] + "2"


def test_kms_runtime_contract(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = setup_local(tmp_path)
    env = {**ENV, "GSC_GRANT_KMS_ARNS": json.dumps([ARN])}
    with pytest.raises(ConfigurationError):
        google_runtime(settings, env)
    creds = settings.worker_pidfile.parent / "gsc_aws_session"
    creds.write_text(
        json.dumps(
            dict(
                AccessKeyId="synthetic-id",
                SecretAccessKey="synthetic-private",
                SessionToken="synthetic-token",
            )
        )
    )
    creds.chmod(0o600)
    for bad in [
        [],
        [ARN, ARN],
        ["alias/sample"],
        [ARN, OTHER.replace("us-east-1", "us-west-2")],
        [ARN.replace("us-east-1", "not-a-region")],
    ]:
        with pytest.raises(ConfigurationError):
            google_runtime(settings, {**env, "GSC_GRANT_KMS_ARNS": json.dumps(bad)})
    with pytest.raises(ConfigurationError):
        google_runtime(settings, {**env, "GSC_GRANT_KEY_VERSIONS": "[1]"})
    runtime = google_runtime(settings, env)
    assert runtime and isinstance(runtime.adapter.wrapper, kms.AwsKmsWrapper)
    wrapper = runtime.adapter.wrapper
    settings.worker_pidfile.write_text(str(os.getpid()))
    runtime.publish_worker()
    runtime.check()
    other = google_runtime(
        settings, {**env, "GSC_GRANT_KMS_ARNS": json.dumps([OTHER, ARN])}
    )
    assert other
    with pytest.raises(ConfigurationError):
        other.check()
    monkeypatch.setenv("AWS_ENDPOINT_URL_KMS", "https://untrusted.invalid")
    client = kms._client(settings, "us-east-1")
    assert isinstance(client, BaseClient)
    meta = client.meta
    assert meta.endpoint_url == "https://kms.us-east-1.amazonaws.com"
    assert vars(meta.config)["retries"]["total_max_attempts"] == 1
    monkeypatch.setattr(kms, "_client", lambda settings, region: client)
    key = b"x" * 32
    context = b"synthetic-opaque-binding"
    tag = b"KMS1" + hashlib.sha256(ARN.encode()).digest()
    params = {"KeyId": ARN, "EncryptionAlgorithm": "SYMMETRIC_DEFAULT"}
    expected = {
        **params,
        "EncryptionContext": {
            "purpose": "seo-optimus-gsc-grant-v1",
            "environment": "local",
            "binding": hashlib.sha256(context + tag).hexdigest(),
        },
    }
    with Stubber(client) as stub:
        stub.add_response(
            "encrypt",
            {**params, "CiphertextBlob": b"wrapped"},
            {**expected, "Plaintext": key},
        )
        blob = wrapper.wrap(key, context)
        for error in ["DependencyTimeoutException", "InvalidCiphertextException"]:
            stub.add_client_error(
                "decrypt",
                error,
                service_message="synthetic-private",
                expected_params={**expected, "CiphertextBlob": b"wrapped"},
            )
        with pytest.raises(VaultUnavailable) as failure:
            wrapper.unwrap(blob, context)
        assert "synthetic" not in str(failure.value)
        with pytest.raises(ValueError, match="GSC_CREDENTIAL_INVALID"):
            wrapper.unwrap(blob, context)
        stub.add_response(
            "decrypt",
            {**params, "Plaintext": key},
            {**expected, "CiphertextBlob": b"wrapped"},
        )
        assert wrapper.unwrap(blob, context) == key
        stub.assert_no_pending_responses()


def test_no_implicit_key_or_context_fallback() -> None:
    client = Mock()
    client.encrypt.return_value = {
        "KeyId": ARN,
        "EncryptionAlgorithm": "SYMMETRIC_DEFAULT",
        "CiphertextBlob": b"wrapped",
    }
    factory = Mock(return_value=client)
    wrapper = kms.AwsKmsWrapper([ARN], "local", factory)
    value = b"synthetic-refresh"
    blob = seal(wrapper, "project-a", value)
    assert blob.startswith(MAGIC) and value not in blob
    args = client.encrypt.call_args.kwargs
    assert len(args["Plaintext"]) == 32 and args["Plaintext"] != value
    assert "project-a" not in str(args["EncryptionContext"])
    with pytest.raises(ValueError):
        unseal(kms.AwsKmsWrapper([OTHER], "local", factory), "project-a", blob)
    client.decrypt.assert_not_called()
    client.decrypt.return_value = {
        "KeyId": OTHER,
        "EncryptionAlgorithm": "SYMMETRIC_DEFAULT",
        "Plaintext": args["Plaintext"],
    }
    with pytest.raises(VaultUnavailable):
        unseal(wrapper, "project-a", blob)
    client.decrypt.return_value["KeyId"] = ARN
    for project in ["project-a", str(uuid4())]:
        if project == "project-a":
            assert unseal(wrapper, project, blob) == value
        else:
            from cryptography.exceptions import InvalidTag

            with pytest.raises(InvalidTag):
                unseal(wrapper, project, blob)
            assert (
                client.decrypt.call_args.kwargs["EncryptionContext"]
                != args["EncryptionContext"]
            )
