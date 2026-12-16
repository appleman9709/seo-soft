"""Synthetic Google security events. No discovery, network or real tokens."""

import base64
import hashlib
import json
import os
from pathlib import Path
from time import time
from unittest.mock import Mock
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from test_google_runtime import ENV, setup_local

from seo_optimus_backend.config import ConfigurationError
from seo_optimus_backend.gsc.receipts import (
    MAX_EVENT,
    TOKEN_REVOKED,
    InvalidReceipt,
    RiscReceipts,
    token_digest,
)
from seo_optimus_backend.gsc.runtime import google_runtime

ISSUER = "https://accounts.google.com"
CLIENT = "synthetic-client"


def jwks(key: rsa.RSAPrivateKey) -> str:
    public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    return json.dumps(
        {"keys": [{**public, "kid": "test", "alg": "RS256", "use": "sig"}]}
    )


def test_runtime_trust_is_opt_in_and_shared(tmp_path: Path) -> None:
    settings = setup_local(tmp_path)
    settings.worker_pidfile.write_text(str(os.getpid()))
    env = {**ENV, "GSC_RISC_ISSUER": ISSUER}
    disabled = google_runtime(settings, ENV)
    assert disabled and disabled.adapter.confirmed_receipt is None
    with pytest.raises(ConfigurationError):
        google_runtime(settings, env)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    path = settings.worker_pidfile.parent / "gsc_risc_jwks"
    path.write_text(jwks(key))
    path.chmod(0o600)
    worker = google_runtime(settings, env)
    assert worker and worker.adapter.confirmed_receipt
    worker.publish_worker()
    worker.check()
    with pytest.raises(ConfigurationError):
        disabled.check()
    with pytest.raises(ConfigurationError):
        google_runtime(settings, {**env, "GSC_RISC_ISSUER": "https://example.com"})
    path.write_text(
        jwks(rsa.generate_private_key(public_exponent=65537, key_size=2048))
    )
    different = google_runtime(settings, env)
    assert different
    with pytest.raises(ConfigurationError):
        different.check()
    path.write_text('{"keys":[]}')
    with pytest.raises(ConfigurationError):
        google_runtime(settings, env)


def test_receipt_requires_exact_signed_token_event(tmp_path: Path) -> None:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    tmp_path.chmod(0o700)
    source = RiscReceipts(tmp_path, ISSUER, CLIENT, jwks(key))
    project, grant = uuid4(), uuid4()
    path = tmp_path / f"{project}.{grant}.jwt"
    lookup = Mock(return_value=token_digest("synthetic-refresh"))
    assert not source(project, grant, lookup)
    digest = hashlib.sha512(hashlib.sha512(b"synthetic-refresh").digest()).digest()
    subject = {
        "subject_type": "token",
        "token_type": "refresh_token",
        "token_identifier_alg": "hash_base64_sha512_sha512",
        "token": base64.b64encode(digest).decode(),
    }
    claims = {
        "iss": ISSUER,
        "aud": CLIENT,
        "iat": int(time()),
        "jti": str(uuid4()),
        "events": {TOKEN_REVOKED: {"subject": subject}},
    }

    def write(
        payload: dict[str, object], signer: rsa.RSAPrivateKey = key, kid: str = "test"
    ) -> None:
        path.write_text(
            jwt.encode(payload, signer, algorithm="RS256", headers={"kid": kid})
        )
        path.chmod(0o600)

    for change in (
        {"iss": "https://example.com"},
        {"aud": "another-client"},
        {"iat": int(time()) + 3600},
        {"jti": ""},
    ):
        write({**claims, **change})
        with pytest.raises(InvalidReceipt):
            source(project, grant, lookup)
    write(claims, kid="untrusted")
    with pytest.raises(InvalidReceipt):
        source(project, grant, lookup)
    write(claims, rsa.generate_private_key(public_exponent=65537, key_size=2048))
    with pytest.raises(InvalidReceipt):
        source(project, grant, lookup)
    write(
        {
            **claims,
            "events": {
                TOKEN_REVOKED.replace("token-revoked", "tokens-revoked"): {
                    "subject": subject
                }
            },
        }
    )
    assert not source(project, grant, lookup)
    for change in ({"token_type": "access_token"}, {"token_identifier_alg": "prefix"}):
        write({**claims, "events": {TOKEN_REVOKED: {"subject": {**subject, **change}}}})
        assert not source(project, grant, lookup)
    write(claims)
    assert not source(uuid4(), grant, lookup)
    assert not source(project, uuid4(), lookup)
    lookup.assert_not_called()
    assert not source(project, grant, lambda: token_digest("other-grant"))
    assert source(project, grant, lookup)
    lookup.assert_called_once()
    # Both Base64 alphabets can occur in token identifiers. Never mix them.
    other = token_digest("other-refresh")
    for encoded in (
        base64.b64encode(other).decode(),
        base64.urlsafe_b64encode(other).decode().rstrip("="),
    ):
        write(
            {
                **claims,
                "events": {TOKEN_REVOKED: {"subject": {**subject, "token": encoded}}},
            }
        )
        assert source(project, grant, lambda: other)
    write(
        {
            **claims,
            "events": {
                TOKEN_REVOKED: {"subject": {**subject, "token": "-+" + "a" * 84}}
            },
        }
    )
    with pytest.raises(InvalidReceipt):
        source(project, grant, lookup)
    path.write_bytes(b"x" * (MAX_EVENT + 1))
    with pytest.raises(InvalidReceipt):
        source(project, grant, lookup)
    path.unlink()
    path.symlink_to(tmp_path / "other")
    with pytest.raises(OSError):
        source(project, grant, lookup)
