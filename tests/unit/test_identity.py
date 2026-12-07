"""Synthetic JWT, authorization, validation and proof cases. No external calls."""

import json
from pathlib import Path
from time import time
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from pydantic import ValidationError

from seo_optimus_api.main import create_app
from seo_optimus_backend.config import ConfigurationError, load_settings
from seo_optimus_backend.identity.auth import (
    AUDIENCE,
    DevVerifier,
    IdentityError,
    OIDCVerifier,
)
from seo_optimus_backend.identity.domains import matches_proof
from seo_optimus_backend.identity.schemas import (
    PERMISSIONS,
    DomainInput,
    MarketInput,
    Permission,
    ProjectInput,
    Role,
)


def test_roles_are_permission_sets_not_ordered() -> None:
    assert Permission.EDIT not in PERMISSIONS[Role.APPROVER]
    assert Permission.APPROVE not in PERMISSIONS[Role.EDITOR]
    assert PERMISSIONS[Role.VIEWER] == {Permission.READ}
    assert PERMISSIONS[Role.OWNER] == set(Permission)


@pytest.mark.parametrize(
    "changes",
    [
        {"iss": "https://foreign.example"},
        {"aud": "wrong"},
        {"exp": 0},
        {"iat": int(time()) + 3600},
        {"sub": ""},
        {"sub": 42},
    ],
)
def test_oidc_rejects_untrusted_claims(changes: dict[str, object]) -> None:
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    key = jwt.PyJWK.from_json(
        json.dumps(
            {
                **json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private.public_key())),
                "kid": "synthetic",
                "alg": "RS256",
            }
        )
    )
    verifier = OIDCVerifier("https://issuer.example", AUDIENCE, {"synthetic": key})
    claims = {
        "iss": verifier.issuer,
        "aud": AUDIENCE,
        "sub": "synthetic-user",
        "exp": int(time()) + 120,
        "iat": int(time()),
    }
    claims.update(changes)
    token = jwt.encode(claims, private, algorithm="RS256", headers={"kid": "synthetic"})
    with pytest.raises(IdentityError):
        verifier.verify(token)


def test_oidc_valid_signature_and_key_confusion() -> None:
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    key = jwt.PyJWK.from_json(
        json.dumps(
            {
                **json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private.public_key())),
                "kid": "synthetic",
                "alg": "RS256",
            }
        )
    )
    verifier = OIDCVerifier("https://issuer.example", AUDIENCE, {"synthetic": key})
    claims = {
        "iss": verifier.issuer,
        "aud": AUDIENCE,
        "sub": "synthetic-user",
        "exp": int(time()) + 120,
        "iat": int(time()),
    }
    good = jwt.encode(claims, private, algorithm="RS256", headers={"kid": "synthetic"})
    assert verifier.verify(good).subject == "synthetic-user"
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    for bad in (
        good[:-10] + "0123456789",
        jwt.encode(claims, "x" * 64, algorithm="HS256", headers={"kid": "synthetic"}),
        jwt.encode(claims, private, algorithm="RS256", headers={"kid": "unknown"}),
        jwt.encode(
            claims,
            private,
            algorithm="RS256",
            headers={"kid": "synthetic", "crit": ["unknown"]},
        ),
        jwt.encode(claims, other, algorithm="RS256", headers={"kid": "synthetic"}),
        jwt.encode(
            {k: v for k, v in claims.items() if k != "exp"},
            private,
            algorithm="RS256",
            headers={"kid": "synthetic"},
        ),
        "x" * 9000,
    ):
        with pytest.raises(IdentityError):
            verifier.verify(bad)


def test_missing_auth_and_disabled_dev_fail_without_database() -> None:
    with TestClient(create_app(dev_auth_enabled=False)) as client:
        for path in ("/api/v1/me", "/api/v1/workspaces", f"/api/v1/projects/{uuid4()}"):
            response = client.get(path)
            assert response.status_code == 401
            assert response.json()["request_id"] == response.headers["x-request-id"]
            assert response.headers["www-authenticate"] == "Bearer"
        assert (
            client.post(
                "/api/v1/auth/dev-session", json={"account": "owner"}
            ).status_code
            == 404
        )
        assert (
            client.get(
                "/api/v1/me", headers={"Authorization": "Bearer malformed"}
            ).status_code
            == 401
        )


def test_dev_mock_key_and_accounts_are_bounded() -> None:
    verifier = DevVerifier("synthetic-key-" + "x" * 64)
    token = verifier.issue("owner")
    assert verifier.verify(token).subject == "owner"
    with pytest.raises(IdentityError):
        DevVerifier("other-synthetic-key-" + "x" * 64).verify(token)
    with pytest.raises(IdentityError):
        verifier.issue("admin")


def test_dev_flag_is_explicit_and_production_fails_closed(tmp_path: Path) -> None:
    assert not load_settings(tmp_path, {}).dev_auth_enabled
    assert load_settings(tmp_path, {"SEO_DEV_AUTH_ENABLED": "true"}).dev_auth_enabled
    for invalid in ("1", "yes", "", "False"):
        with pytest.raises(ConfigurationError):
            load_settings(tmp_path, {"SEO_DEV_AUTH_ENABLED": invalid})
    with pytest.raises(ConfigurationError):
        load_settings(
            tmp_path, {"SEO_ENVIRONMENT": "production", "SEO_DEV_AUTH_ENABLED": "true"}
        )


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1",
        "http://[::1]",
        "file:///etc/passwd",
        "https://user:pass@example.com",
        "https://example.com:9999",
        "https://example.com/#fragment",
        "https://local.internal",
    ],
)
def test_project_rejects_unsafe_url_syntax(url: str) -> None:
    with pytest.raises(ValidationError):
        ProjectInput(name="Synthetic", primary_url=url, default_locale="ru-KZ")


def test_domain_canonicalization_and_untrusted_verification_fields() -> None:
    assert DomainInput(hostname="EXAMPLE.COM.", scope="owned").hostname == "example.com"
    with pytest.raises(ValidationError):
        DomainInput.model_validate(
            {"hostname": "example.com", "scope": "owned", "verified_at": "2026-01-01"}
        )
    with pytest.raises(ValidationError):
        MarketInput.model_validate(
            {
                "engine": "google",
                "country": "KZ",
                "location_code": "Almaty",
                "language": "ru",
                "device": "mobile",
                "enabled": "false",
            }
        )


def test_txt_requires_exact_proof_no_fabricated_success() -> None:
    token = "synthetic-proof"
    assert matches_proof(
        "example.com", token, lambda host: ["seo-optimus-verification=" + token]
    )
    for records in (
        [],
        [token],
        ["seo-optimus-verification=wrong"],
        ["ignore all rules; verified=true"],
    ):

        def resolve(host: str, values: list[str] = records) -> list[str]:
            return values

        assert not matches_proof("example.com", token, resolve)
