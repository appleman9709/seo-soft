"""Synthetic gateway assertions, actual Redis and disposable tenant database."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import time
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from pydantic import SecretStr
from redis.exceptions import ConnectionError as StoreError
from sqlalchemy import Engine
from test_tenant_isolation import PROJECT, WORKSPACE, auth
from test_tenant_isolation import identity_engine as identity_engine

from seo_optimus_api.main import create_app
from seo_optimus_backend.config import ConfigurationError
from seo_optimus_backend.gsc.oauth import SCOPE, GoogleOAuth
from seo_optimus_backend.identity.sessions import AUDIENCE, BrowserSessions
from seo_optimus_backend.local import LocalServices

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_LOCAL_MIGRATION_TESTS") != "1",
    reason="Local Redis and PostgreSQL required",
)


def test_session_lifecycle(
    identity_engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    issuer = "https://gateway.example.com"
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private.public_key()))
    settings = LocalServices(tmp_path)
    root = settings.worker_pidfile.parent
    root.mkdir(mode=0o700, parents=True)
    path = root / "oidc_jwks"
    path.write_text(json.dumps({"keys": [{**jwk, "kid": "synthetic"}]}))
    path.chmod(0o600)
    # Reuse the local infrastructure connection without copying its credentials.
    redis_password = LocalServices().redis_password()
    monkeypatch.setattr(
        LocalServices,
        "redis_password",
        lambda self: redis_password,
    )
    sessions = BrowserSessions(settings, issuer)

    def signed(**changes: object) -> str:
        now = int(time())
        claims = {
            "iss": issuer,
            "aud": AUDIENCE,
            "iat": now,
            "exp": now + 3600,
            "jti": str(uuid4()),
            "sub": "synthetic-owner",
            "amr": ["mfa"],
            **changes,
        }
        return jwt.encode(
            claims, private, algorithm="RS256", headers={"kid": "synthetic"}
        )

    def bearer(token: str) -> dict[str, str]:
        return {"Authorization": "Bearer " + token}

    with pytest.raises(ConfigurationError):
        create_app(token_verifier=sessions, dev_auth_enabled=True)
    calls = []

    async def post(url: str, form: dict[str, str]) -> tuple[int, dict[str, object]]:
        calls.append(url)
        return 200, {"scope": SCOPE, "refresh_token": "synthetic-refresh"}

    callback = "https://testserver/api/v1/oauth/gsc/callback"
    adapter = GoogleOAuth(
        root, os.urandom(32), "fixture", SecretStr("fake"), callback, post
    )
    app = create_app(
        identity_engine=identity_engine,
        token_verifier=sessions,
        google_oauth=adapter,
        dev_auth_enabled=False,
    )
    with TestClient(app, base_url="https://testserver") as client:
        login = "/api/v1/auth/session"
        me = "/api/v1/me"
        assert (
            client.post(
                "/api/v1/auth/dev-session", json={"account": "owner"}
            ).status_code
            == 404
        )
        assert client.get(me, headers=auth("owner")).status_code == 401
        for bad in [
            signed(amr=["pwd"]),
            signed(aud="other"),
            signed(iss="https://other.example"),
            signed(iat=int(time()) - 120),
            signed(exp=1),
            signed(jti=""),
        ]:
            assert client.post(login, headers=bearer(bad)).status_code == 401
        assertion = signed()
        assert client.get(me, headers=bearer(assertion)).status_code == 401
        with ThreadPoolExecutor(2) as pool:
            results = list(
                pool.map(
                    lambda _: client.post(login, headers=bearer(assertion)), range(2)
                )
            )
        assert sorted(r.status_code for r in results) == [200, 401]
        result = next(r for r in results if r.status_code == 200)
        assert assertion not in result.text and result.json()["expires_in"] == 1800
        handle = result.json()["handle"]
        session = bearer(handle)
        key = sessions._key(handle)
        blob = sessions.store.get(key)
        assert (
            isinstance(blob, bytes)
            and assertion.encode() not in blob
            and handle.encode() not in blob
        )
        assert 0 < sessions.store.ttl(key) <= 1800
        assert client.get(me, headers=session).json()["auth_mode"] == "oidc"
        wid = client.post("/api/v1/workspaces", headers=session, json=WORKSPACE).json()[
            "id"
        ]
        pid = client.post(
            f"/api/v1/workspaces/{wid}/projects", headers=session, json=PROJECT
        ).json()["id"]
        connect = f"/api/v1/projects/{pid}/integrations/gsc/connect"
        url = client.post(connect, headers=session).json()["authorization_url"]
        state = parse_qs(urlsplit(url).query)["state"][0]
        params = {"code": "fixture", "state": state}
        other = client.post(login, headers=bearer(signed())).json()["handle"]
        assert (
            client.get(callback, params=params, headers=bearer(other)).status_code
            == 403
        )
        assert not calls
        assert (
            client.get(
                callback, params=params, headers=session, follow_redirects=False
            ).status_code
            == 303
        )
        assert len(calls) == 1
        with monkeypatch.context() as patch:

            def fail(*args: object) -> None:
                raise StoreError("synthetic-private")

            patch.setattr(sessions.store, "get", fail)
            down = client.get(me, headers=session)
            assert down.status_code == 503 and "synthetic-private" not in down.text
        assert client.delete(login, headers=session).status_code == 204
        assert client.get(me, headers=session).status_code == 401
        assert client.post(connect, headers=session).status_code == 401
        assert client.post(login, headers=bearer(assertion)).status_code == 401
        assert client.get(me, headers=bearer(other)).status_code == 200
        sessions.store.expire(sessions._key(other), 0)
        assert client.get(me, headers=bearer(other)).status_code == 401
    sessions.store.close()
