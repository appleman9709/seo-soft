import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import cast
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session
from test_tenant_isolation import auth, client_for, job_project
from test_tenant_isolation import identity_engine as identity_engine
from test_tenant_isolation import jobs_control as jobs_control

from seo_optimus_backend.config import ConfigurationError
from seo_optimus_backend.gsc import registry
from seo_optimus_backend.gsc.importer import ProviderError
from seo_optimus_backend.gsc.models import Daily, GoogleGrant, GrantDaily
from seo_optimus_backend.gsc.oauth import REVOKE, SCOPE, TOKEN, GoogleOAuth
from seo_optimus_backend.gsc.quota import ImportQuota
from seo_optimus_backend.gsc.receipts import Digest
from seo_optimus_backend.identity.repository import AccessError, worker_repository
from seo_optimus_backend.identity.schemas import Permission
from seo_optimus_backend.jobs.runtime import execute


@pytest.mark.skipif(
    os.getenv("RUN_LOCAL_MIGRATION_TESTS") != "1", reason="Local DB required"
)
@pytest.mark.parametrize("crash", [False, True])
def test_callback(
    identity_engine: Engine,
    tmp_path: Path,
    crash: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = []

    async def post(url: str, form: dict[str, str]) -> tuple[int, dict[str, object]]:
        calls.append(url)
        return 200, {"scope": SCOPE, "refresh_token": "synthetic-refresh"}

    with client_for(identity_engine) as client:
        _, pid, actor = job_project(client)
        headers = auth("owner")
        root = "https://testserver/api/v1"
        start = f"{root}/projects/{pid}/integrations/gsc/connect"
        callback = root + "/oauth/gsc/callback"
        assert client.post(start, headers=headers).status_code == 404
        tmp_path.chmod(0o700)
        cast(FastAPI, client.app).state.google_oauth = GoogleOAuth(
            tmp_path, os.urandom(32), "fixture", SecretStr("fake"), callback, post
        )
        result = client.post(start, headers=headers)
        assert "HttpOnly" in result.headers["set-cookie"]
        state = parse_qs(urlsplit(result.json()["authorization_url"]).query)["state"][0]
        params = {"state": state, "code": "synthetic-code"}
        saved = client.cookies.get("__Host-gsc-session")
        client.cookies.clear()
        assert client.get(callback, params=params, headers=headers).status_code == 403
        client.cookies.set(
            "__Host-gsc-session", f"{pid}." + "x" * 43, domain="testserver.local"
        )
        assert client.get(callback, params=params, headers=headers).status_code == 403
        client.cookies.clear()
        client.cookies.set("__Host-gsc-session", saved or "", domain="testserver.local")
        assert (
            client.get(
                callback, params={**params, "error": "denied"}, headers=headers
            ).status_code
            == 400
        )
        assert not calls
        recovery = start.removesuffix("connect") + "recover"
        with monkeypatch.context() as patch:
            if crash:

                def fail(*args: object) -> str:
                    raise RuntimeError("synthetic SQL rollback")

                patch.setattr(registry, "recover", fail)
            response = client.get(
                callback, params=params, headers=headers, follow_redirects=False
            )
        if crash:
            assert response.status_code == 500
        else:
            assert response.status_code == 303
            assert response.headers["location"] == f"/projects/{pid}/settings"
            assert response.headers["cache-control"] == "no-store"
            assert not response.content
        with Session(identity_engine) as session:
            assert session.scalar(select(GoogleGrant)) is None
        with worker_repository(
            identity_engine,
            actor_id=actor,
            project_id=UUID(pid),
            permission=Permission.ADMIN,
            request_id=uuid4(),
        ) as repo:
            assert repo.session.scalar(select(GoogleGrant.status)) == (
                "pending" if crash else "active"
            )
        assert client.post(recovery, headers=auth("colleague")).status_code in {
            403,
            404,
        }
        assert client.post(recovery, headers=headers).json() == {
            "checked": 1,
            "changed": int(crash),
            "next_cursor": None,
        }
        assert client.post(recovery, headers=headers).json()["changed"] == 0
        with worker_repository(
            identity_engine,
            actor_id=actor,
            project_id=UUID(pid),
            permission=Permission.ADMIN,
            request_id=uuid4(),
        ) as repo:
            assert repo.session.scalar(select(GoogleGrant.status)) == "active"
        client.cookies.clear()
        client.cookies.set("__Host-gsc-session", saved or "", domain="testserver.local")
        assert client.get(callback, params=params, headers=headers).status_code == 403
        assert calls == [TOKEN]

        # A lost secret must not remain active; pending intents without secrets
        # are not evidence of a completed exchange.
        next(tmp_path.iterdir()).unlink()
        assert client.post(recovery, headers=headers).json()["changed"] == 1
        with worker_repository(
            identity_engine,
            actor_id=actor,
            project_id=UUID(pid),
            permission=Permission.ADMIN,
            request_id=uuid4(),
        ) as repo:
            assert repo.session.scalar(select(GoogleGrant.status)) == "quarantined"
            for _ in range(25):
                repo.session.add(
                    GoogleGrant(
                        workspace_id=repo.workspace_id,
                        project_id=UUID(pid),
                        actor_id=actor,
                        status="pending",
                    )
                )
        page = client.post(recovery, headers=headers).json()
        assert page["checked"] == 25 and page["changed"] == 0
        assert page["next_cursor"]
        last = client.post(
            recovery, headers=headers, params={"after": page["next_cursor"]}
        )
        assert last.json() == {"checked": 1, "changed": 0, "next_cursor": None}
        assert calls == [TOKEN]


@pytest.mark.skipif(
    os.getenv("RUN_LOCAL_MIGRATION_TESTS") != "1", reason="Local DB required"
)
@pytest.mark.parametrize("outcome", ["confirmed", "timeout", "rejected"])
def test_registry_revocation(
    identity_engine: Engine,
    tmp_path: Path,
    outcome: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = []
    evidence = []

    async def post(url: str, form: dict[str, str]) -> tuple[int, dict[str, object]]:
        calls.append(url)
        if url == TOKEN:
            return 200, {"scope": SCOPE, "refresh_token": "synthetic-refresh"}
        assert form == {"token": "synthetic-refresh"}
        if outcome == "timeout":
            raise TimeoutError("synthetic-private")
        return (400 if outcome == "rejected" else 200), {}

    with client_for(identity_engine) as client:
        _, pid, _ = job_project(client)
        headers = auth("owner")
        base = f"https://testserver/api/v1/projects/{pid}/integrations/gsc"
        callback = "https://testserver/api/v1/oauth/gsc/callback"
        tmp_path.chmod(0o700)
        adapter = GoogleOAuth(
            tmp_path, os.urandom(32), "fixture", SecretStr("fake"), callback, post
        )
        cast(FastAPI, client.app).state.google_oauth = adapter
        start = client.post(base + "/connect", headers=headers)
        state = parse_qs(urlsplit(start.json()["authorization_url"]).query)["state"][0]
        assert (
            client.get(
                callback,
                params={"state": state, "code": "synthetic"},
                headers=headers,
                follow_redirects=False,
            ).status_code
            == 303
        )
        listing = base + "/grants"
        entry = client.get(listing, headers=headers).json()["items"][0]
        ref = entry["id"]
        assert entry == {"id": ref, "status": "active", "property_id": None}
        endpoint = listing + "/" + ref
        assert client.delete(endpoint, headers=auth("colleague")).status_code in {
            403,
            404,
        }
        assert (
            client.delete(listing + "/" + str(uuid4()), headers=headers).status_code
            == 404
        )
        if outcome == "confirmed":
            # Receipt persisted, but final SQL update fails.
            with monkeypatch.context() as patch:

                def fail_clock(*args: object) -> None:
                    raise RuntimeError("synthetic rollback")

                patch.setattr(registry, "clock", fail_clock)
                assert client.delete(endpoint, headers=headers).status_code == 500
            assert calls == [TOKEN, REVOKE]
            assert client.get(listing, headers=headers).json()["items"] == [entry]
        expected = "revoked" if outcome == "confirmed" else "quarantined"
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(
                pool.map(lambda _: client.delete(endpoint, headers=headers), range(2))
            )
        assert all(
            r.json() == {"id": ref, "status": expected, "property_id": None}
            for r in results
        )
        assert (
            client.get(listing, headers=headers).json()["items"][0]["status"]
            == expected
        )
        assert client.post(base + "/recover", headers=headers).json()["changed"] == 0

        def receipt(project: UUID, grant: UUID, digest: Digest) -> bool:
            assert len(digest()) == 64
            evidence.append((project, grant))
            return True

        adapter.confirmed_receipt = receipt
        assert client.post(base + "/recover", headers=headers).json()["changed"] == int(
            outcome != "confirmed"
        )
        assert evidence == ([] if outcome == "confirmed" else [(UUID(pid), UUID(ref))])
        assert client.delete(endpoint, headers=headers).json()["status"] == "revoked"
        assert client.post(base + "/recover", headers=headers).json()["checked"] == 0
        assert calls == [TOKEN, REVOKE]


@pytest.mark.skipif(
    os.getenv("RUN_LOCAL_MIGRATION_TESTS") != "1", reason="Local DB required"
)
def test_property_selection(
    identity_engine: Engine, tmp_path: Path, jobs_control: Engine
) -> None:
    allowed = "sc-domain:example.com"
    rows = [
        {"siteUrl": allowed, "permissionLevel": "siteOwner"},
        {"siteUrl": "https://example.com/", "permissionLevel": "siteRestrictedUser"},
        {"siteUrl": "https://example.com/", "permissionLevel": "siteFullUser"},
        {"siteUrl": "sc-domain:notexample.com", "permissionLevel": "siteOwner"},
        {"siteUrl": "sc-domain:ample.com", "permissionLevel": "siteOwner"},
        {"siteUrl": "https://example.com/private/", "permissionLevel": "siteFullUser"},
        {"siteUrl": "https://example.com", "permissionLevel": "siteUnverifiedUser"},
    ]
    calls = []

    def sites(token: SecretStr) -> object:
        assert token.get_secret_value() == "synthetic-access"
        calls.append("sites")
        return {"siteEntry": rows}

    async def post(url: str, form: dict[str, str]) -> tuple[int, dict[str, object]]:
        if url == REVOKE:
            return 200, {}
        return 200, {
            "scope": SCOPE,
            "refresh_token": "synthetic-refresh",
            "access_token": "synthetic-access",
        }

    with client_for(identity_engine) as client:
        _, pid, actor = job_project(client)
        headers = auth("owner")
        base = f"https://testserver/api/v1/projects/{pid}/integrations/gsc"
        callback = "https://testserver/api/v1/oauth/gsc/callback"
        tmp_path.chmod(0o700)
        adapter = GoogleOAuth(
            tmp_path,
            os.urandom(32),
            "fixture",
            SecretStr("fake"),
            callback,
            post,
            sites=sites,
        )
        cast(FastAPI, client.app).state.google_oauth = adapter
        start = client.post(base + "/connect", headers=headers)
        state = parse_qs(urlsplit(start.json()["authorization_url"]).query)["state"][0]
        assert (
            client.get(
                callback,
                params={"state": state, "code": "synthetic"},
                headers=headers,
                follow_redirects=False,
            ).status_code
            == 303
        )
        listing = base + "/grants"
        ref = client.get(listing, headers=headers).json()["items"][0]["id"]
        endpoint = listing + "/" + ref
        assert client.get(
            endpoint + "/properties", headers=auth("colleague")
        ).status_code in {403, 404}
        assert not calls
        assert client.get(endpoint + "/properties", headers=headers).json() == {
            "items": ["https://example.com/", allowed],
            "next_offset": None,
        }

        def choose(site: str) -> int:
            return client.patch(
                endpoint + "/property", headers=headers, json={"property_id": site}
            ).status_code

        rows[0]["permissionLevel"] = "siteUnverifiedUser"
        assert choose(allowed) == 422
        rows[0]["permissionLevel"] = "siteOwner"
        assert choose(allowed) == choose(allowed) == 200
        assert choose("https://example.com/") == 409
        assert (
            client.get(listing, headers=headers).json()["items"][0]["property_id"]
            == allowed
        )
        assert len(calls) == 3
        root = f"https://testserver/api/v1/projects/{pid}"
        payload = {
            "integration_id": ref,
            "start_date": "2026-12-01",
            "end_date": "2026-12-01",
            "grains": ["total"],
        }
        sync = root + "/gsc/sync"
        key = {**headers, "Idempotency-Key": str(uuid4())}
        assert client.post(sync, json=payload, headers=key).status_code == 503
        queries = []
        clicks = 1

        def query(token: SecretStr, site: str, body: dict[str, object]) -> object:
            queries.append(site)
            assert token.get_secret_value() == "synthetic-access" and site == allowed
            if body["dimensions"] == ["date", "query"]:
                return {
                    "responseAggregationType": "byProperty",
                    "rows": [
                        {
                            "keys": [body["startDate"], str(i)],
                            "clicks": 1,
                            "impressions": 4,
                        }
                        for i in range(200)
                    ],
                }
            if clicks < 0:
                raise ProviderError(429)
            return {
                "responseAggregationType": "byProperty",
                "rows": [
                    {
                        "keys": [body["startDate"]],
                        "clicks": clicks,
                        "impressions": 4,
                        "position": 2.5,
                    }
                ],
            }

        adapter.analytics = query
        no_quota = client.post(sync, json=payload, headers=key)
        assert (
            no_quota.status_code == 503 and "GSC_QUOTA_NOT_CONFIGURED" in no_quota.text
        )
        quota = Mock(spec=ImportQuota)
        adapter.quota = quota
        runtime = Mock()
        runtime.check.side_effect = ConfigurationError()
        app = cast(FastAPI, client.app)
        app.state.google_runtime = runtime
        unavailable = client.post(sync, json=payload, headers=key)
        assert unavailable.status_code == 503
        assert "GSC_WORKER_NOT_READY" in unavailable.text
        assert not queries
        app.state.google_runtime = None
        assert (
            client.post(
                root + "/jobs", json={**payload, "type": "gsc.sync"}, headers=key
            ).status_code
            == 409
        )

        def start_sync() -> UUID:
            h = {**headers, "Idempotency-Key": str(uuid4())}
            response = client.post(sync, json=payload, headers=h)
            assert response.status_code == 202 and response.json()["synthetic"] is False
            assert (
                client.post(sync, json=payload, headers=h).json()["id"]
                == response.json()["id"]
            )
            return UUID(response.json()["id"])

        def run(job: UUID) -> str:
            execute(job, identity_engine, jobs_control, google_oauth=adapter)
            execute(job, identity_engine, jobs_control, google_oauth=adapter)
            return str(
                client.get(root + f"/jobs/{job}", headers=headers).json()["status"]
            )

        def facts() -> list[int]:
            with worker_repository(
                identity_engine,
                actor_id=actor,
                project_id=UUID(pid),
                permission=Permission.ADMIN,
                request_id=uuid4(),
            ) as repo:
                assert repo.session.scalar(select(Daily)) is None
                return list(repo.session.scalars(select(GrantDaily.clicks)))

        assert run(start_sync()) == "succeeded" and facts() == [1]
        clicks = 2
        assert run(start_sync()) == "succeeded" and facts() == [2]
        clicks = -1
        assert run(start_sync()) == "partial" and facts() == [2]
        rows[0]["permissionLevel"] = "siteUnverifiedUser"
        assert run(start_sync()) == "failed" and facts() == [2]
        assert quota.reserve.call_count == 11
        quota.reserve.assert_called_with(UUID(pid), actor, allowed)
        rows[0]["permissionLevel"] = "siteOwner"
        quota.reserve.side_effect = [None, None, AccessError("GSC_IMPORT_LIMITED", 429)]
        limited = start_sync()
        assert run(limited) == "failed" and facts() == [2]
        assert (
            client.get(root + f"/jobs/{limited}", headers=headers).json()["error_code"]
            == "GSC_IMPORT_LIMITED"
        )
        # A full first page is not a complete replacement snapshot.
        payload["grains"] = ["query"]
        quota.reserve.side_effect = [
            None,
            None,
            None,
            AccessError("GSC_IMPORT_LIMITED", 429),
        ]
        assert run(start_sync()) == "failed" and facts() == [2]
        quota.reserve.side_effect = AccessError("GSC_QUOTA_UNAVAILABLE", 503)
        before = len(calls)
        stopped = start_sync()
        assert run(stopped) == "failed" and len(calls) == before
        assert (
            client.get(root + f"/jobs/{stopped}", headers=headers).json()["error_code"]
            == "GSC_QUOTA_UNAVAILABLE"
        )
        quota.reserve.side_effect = None
        queued = start_sync()
        assert client.delete(endpoint, headers=headers).status_code == 200
        assert run(queued) == "failed" and facts() == [2]
        assert queries == [allowed] * 4
        assert client.get(endpoint + "/properties", headers=headers).status_code == 409


@pytest.mark.skipif(
    os.getenv("RUN_LOCAL_MIGRATION_TESTS") != "1", reason="Local DB required"
)
@pytest.mark.parametrize("disabled", [False, True])
def test_rotate_grant(
    identity_engine: Engine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    disabled: bool,
) -> None:
    import asyncio

    from seo_optimus_backend.gsc.grants import VersionedWrapper

    calls = []

    async def post(url: str, form: dict[str, str]) -> tuple[int, dict[str, object]]:
        calls.append(url)
        if url == REVOKE:
            raise TimeoutError
        if "refresh_token" in form:
            assert form["refresh_token"] == "synthetic-private"
            return 200, {"access_token": "synthetic-access"}
        return 200, {"scope": SCOPE, "refresh_token": "synthetic-private"}

    tmp_path.chmod(0o700)
    base_key, first, second = (os.urandom(32) for _ in range(3))
    with client_for(identity_engine) as client:
        _, pid, actor = job_project(client)
        app = cast(FastAPI, client.app)
        headers = auth("owner")
        base = f"https://testserver/api/v1/projects/{pid}/integrations/gsc"
        callback = "https://testserver/api/v1/oauth/gsc/callback"

        def configure(keys: dict[int, bytes]) -> GoogleOAuth:
            flow = GoogleOAuth(
                tmp_path,
                base_key,
                "fixture",
                SecretStr("fake"),
                callback,
                post,
                wrapper=VersionedWrapper(keys) if keys else None,
            )
            app.state.google_oauth = flow
            return flow

        configure({})
        start = client.post(base + "/connect", headers=headers)
        state = parse_qs(urlsplit(start.json()["authorization_url"]).query)["state"][0]
        assert (
            client.get(
                callback,
                params={"state": state, "code": "synthetic"},
                headers=headers,
                follow_redirects=False,
            ).status_code
            == 303
        )
        ref = client.get(base + "/grants", headers=headers).json()["items"][0]["id"]
        endpoint = base + "/grants/" + ref
        rotate = endpoint + "/rotate-key"
        assert client.post(rotate, headers=headers).status_code == 409
        if disabled:
            assert (
                client.delete(endpoint, headers=headers).json()["status"]
                == "quarantined"
            )
        path = next(tmp_path.iterdir())
        original = path.read_bytes()
        configure({1: first, 0: base_key})
        assert client.post(rotate, headers=auth("colleague")).status_code in {403, 404}
        assert (
            client.post(
                base + "/grants/" + str(uuid4()) + "/rotate-key", headers=headers
            ).status_code
            == 404
        )
        with monkeypatch.context() as patch:
            patch.setattr(os, "replace", Mock(side_effect=OSError("synthetic-private")))
            response = client.post(rotate, headers=headers)
            assert (
                response.status_code == 503 and "synthetic-private" not in response.text
            )
        assert list(tmp_path.iterdir()) == [path] and path.read_bytes() == original
        with ThreadPoolExecutor(2) as pool:
            responses = list(
                pool.map(lambda _: client.post(rotate, headers=headers), range(2))
            )
        assert sorted(r.json()["rotated"] for r in responses) == [False, True]
        migrated = path.read_bytes()
        assert migrated != original and b"synthetic-private" not in migrated
        configure({2: second})
        assert client.post(rotate, headers=headers).status_code == 503
        assert path.read_bytes() == migrated
        flow = configure({2: second, 1: first})
        with monkeypatch.context() as patch:
            patch.setattr(flow, "_sync_directory", Mock(side_effect=OSError()))
            assert client.post(rotate, headers=headers).status_code == 503
        assert path.read_bytes() != migrated
        restarted = configure({2: second})
        assert client.post(rotate, headers=headers).json() == {"rotated": False}
        assert calls == ([TOKEN, REVOKE] if disabled else [TOKEN])
        with worker_repository(
            identity_engine,
            actor_id=actor,
            project_id=UUID(pid),
            permission=Permission.ADMIN,
            request_id=uuid4(),
        ) as repo:
            if disabled:
                assert path.name.endswith(".disabled")
                with pytest.raises(AccessError):
                    asyncio.run(restarted.refresh(repo, UUID(pid), UUID(ref)))
                assert calls == [TOKEN, REVOKE]
            else:
                assert (
                    asyncio.run(
                        restarted.refresh(repo, UUID(pid), UUID(ref))
                    ).get_secret_value()
                    == "synthetic-access"
                )


@pytest.mark.skipif(
    os.getenv("RUN_LOCAL_MIGRATION_TESTS") != "1", reason="Local DB required"
)
def test_kms_failure_and_recovery(identity_engine: Engine, tmp_path: Path) -> None:
    from seo_optimus_backend.gsc.kms import AwsKmsWrapper

    arn = "arn:aws:kms:us-east-1:123456789012:key/11111111-1111-4111-8111-111111111111"
    replacement = arn[:-1] + "2"
    kms = Mock()
    keys: dict[bytes, tuple[bytes, object, str]] = {}
    calls = []

    def encrypt(
        *,
        Plaintext: bytes,
        KeyId: str,
        EncryptionAlgorithm: str,
        EncryptionContext: object,
    ) -> dict[str, object]:
        blob = os.urandom(48)
        keys[blob] = (Plaintext, EncryptionContext, KeyId)
        return {
            "KeyId": KeyId,
            "EncryptionAlgorithm": EncryptionAlgorithm,
            "CiphertextBlob": blob,
        }

    def decrypt(
        *,
        CiphertextBlob: bytes,
        KeyId: str,
        EncryptionAlgorithm: str,
        EncryptionContext: object,
    ) -> dict[str, object]:
        key, context, arn_used = keys[CiphertextBlob]
        assert KeyId == arn_used and EncryptionContext == context
        return {
            "KeyId": KeyId,
            "EncryptionAlgorithm": EncryptionAlgorithm,
            "Plaintext": key,
        }

    async def post(url: str, form: dict[str, str]) -> tuple[int, dict[str, object]]:
        calls.append(url)
        return 200, {"scope": SCOPE, "refresh_token": "synthetic-refresh"}

    tmp_path.chmod(0o700)
    local_key = os.urandom(32)
    with client_for(identity_engine) as client:
        _, pid, _ = job_project(client)
        headers = auth("owner")
        base = f"https://testserver/api/v1/projects/{pid}/integrations/gsc"
        callback = "https://testserver/api/v1/oauth/gsc/callback"

        def configure(arns: list[str]) -> None:
            cast(FastAPI, client.app).state.google_oauth = GoogleOAuth(
                tmp_path,
                local_key,
                "fixture",
                SecretStr("fake"),
                callback,
                post,
                wrapper=AwsKmsWrapper(arns, "local", lambda _: kms),
            )

        def connect() -> None:
            start = client.post(base + "/connect", headers=headers)
            state = parse_qs(urlsplit(start.json()["authorization_url"]).query)[
                "state"
            ][0]
            response = client.get(
                callback,
                params={"state": state, "code": "synthetic"},
                headers=headers,
                follow_redirects=False,
            )
            assert response.status_code == 503
            assert response.json()["code"] == "GSC_VAULT_UNAVAILABLE"
            assert "synthetic-private" not in response.text

        configure([arn])
        kms.encrypt.side_effect = TimeoutError("synthetic-private")
        connect()
        assert not calls and not list(tmp_path.iterdir())
        assert client.get(base + "/grants", headers=headers).json()["items"] == []
        kms.encrypt.side_effect = encrypt
        kms.decrypt.side_effect = TimeoutError("synthetic-private")
        connect()
        assert calls == [TOKEN]
        path = next(tmp_path.iterdir())
        before = path.read_bytes()
        assert b"synthetic-refresh" not in before
        entry = client.get(base + "/grants", headers=headers).json()["items"][0]
        assert entry["status"] == "pending"
        assert client.post(base + "/recover", headers=headers).status_code == 503
        assert path.read_bytes() == before
        kms.decrypt.side_effect = decrypt
        assert client.post(base + "/recover", headers=headers).json()["changed"] == 1
        endpoint = base + "/grants/" + entry["id"]
        configure([replacement, arn])
        kms.encrypt.side_effect = TimeoutError()
        assert client.post(endpoint + "/rotate-key", headers=headers).status_code == 503
        assert path.read_bytes() == before
        kms.encrypt.side_effect = encrypt
        assert client.post(endpoint + "/rotate-key", headers=headers).json() == {
            "rotated": True
        }
        configure([replacement])
        assert client.post(endpoint + "/rotate-key", headers=headers).json() == {
            "rotated": False
        }
        assert client.post(base + "/recover", headers=headers).json()["changed"] == 0
        assert (
            client.get(base + "/grants", headers=headers).json()["items"][0]["status"]
            == "active"
        )
        assert calls == [TOKEN]


@pytest.mark.skipif(
    os.getenv("RUN_LOCAL_MIGRATION_TESTS") != "1", reason="Local DB required"
)
def test_signed_revocation_after_inbox_outage(
    identity_engine: Engine, tmp_path: Path
) -> None:
    import base64
    import hashlib
    import json
    from time import time

    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa

    from seo_optimus_backend.gsc.receipts import TOKEN_REVOKED
    from seo_optimus_backend.gsc.runtime import google_runtime
    from seo_optimus_backend.local import LocalServices

    calls = []

    async def post(url: str, form: dict[str, str]) -> tuple[int, dict[str, object]]:
        calls.append(url)
        if url == REVOKE:
            raise TimeoutError("synthetic-private")
        return 200, {"scope": SCOPE, "refresh_token": "synthetic-refresh"}

    issuer = "https://accounts.google.com"
    signing = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(signing.public_key()))
    settings = LocalServices(tmp_path)
    private = settings.worker_pidfile.parent
    vault = private / "gsc"
    vault.mkdir(mode=0o700, parents=True)
    for name, content in {
        "gsc_client_id": "synthetic-client",
        "gsc_client_secret": "synthetic-private",
        "gsc_key": os.urandom(32).hex(),
        "gsc_risc_jwks": json.dumps({"keys": [{**public, "kid": "test"}]}),
    }.items():
        path = private / name
        path.write_text(content)
        path.chmod(0o600)
    env = {
        "GSC_ENABLED": "1",
        "GSC_WEB_ORIGIN": "https://testserver",
        "GSC_RISC_ISSUER": issuer,
    }

    with client_for(identity_engine) as client:
        _, pid, _ = job_project(client)
        headers = auth("owner")
        base = f"https://testserver/api/v1/projects/{pid}/integrations/gsc"

        def restart() -> None:
            runtime = google_runtime(settings, env)
            assert runtime
            runtime.adapter.post = post
            cast(FastAPI, client.app).state.google_oauth = runtime.adapter

        restart()
        start = client.post(base + "/connect", headers=headers)
        state = parse_qs(urlsplit(start.json()["authorization_url"]).query)["state"][0]
        assert (
            client.get(
                "https://testserver/api/v1/oauth/gsc/callback",
                params={"state": state, "code": "synthetic"},
                headers=headers,
                follow_redirects=False,
            ).status_code
            == 303
        )
        listing = base + "/grants"
        ref = client.get(listing, headers=headers).json()["items"][0]["id"]
        assert (
            client.delete(listing + "/" + ref, headers=headers).json()["status"]
            == "quarantined"
        )
        disabled = next(vault.glob("*.disabled"))
        before = disabled.read_bytes()
        recover = base + "/recover"
        outage = client.post(recover, headers=headers)
        assert (
            outage.status_code == 503
            and outage.json()["code"] == "GSC_RECEIPT_UNAVAILABLE"
        )
        assert "synthetic" not in outage.text and str(tmp_path) not in outage.text
        inbox = private / "gsc_receipts"
        inbox.mkdir(mode=0o700)
        assert client.post(recover, headers=headers).json()["changed"] == 0
        receipt = inbox / f"{pid}.{ref}.jwt"
        receipt.write_text("synthetic-private")
        receipt.chmod(0o600)
        bad = client.post(recover, headers=headers)
        assert bad.status_code == 409 and bad.json()["code"] == "GSC_RECEIPT_INVALID"
        assert "synthetic" not in bad.text

        def publish(token: bytes) -> None:
            digest = hashlib.sha512(hashlib.sha512(token).digest()).digest()
            subject = {
                "subject_type": "token",
                "token_type": "refresh_token",
                "token_identifier_alg": "hash_base64_sha512_sha512",
                "token": base64.b64encode(digest).decode(),
            }
            receipt.write_text(
                jwt.encode(
                    {
                        "iss": issuer,
                        "aud": "synthetic-client",
                        "iat": int(time()),
                        "jti": str(uuid4()),
                        "events": {TOKEN_REVOKED: {"subject": subject}},
                    },
                    signing,
                    algorithm="RS256",
                    headers={"kid": "test"},
                )
            )

        publish(b"other-refresh")
        mismatch = client.post(recover, headers=headers)
        assert mismatch.status_code == 200, mismatch.text
        assert mismatch.json()["changed"] == 0
        assert disabled.read_bytes() == before
        assert (
            client.get(listing, headers=headers).json()["items"][0]["status"]
            == "quarantined"
        )
        publish(b"synthetic-refresh")
        assert client.post(recover, headers=auth("colleague")).status_code in {403, 404}
        assert disabled.read_bytes() == before
        assert client.post(recover, headers=headers).json()["changed"] == 1
        assert not disabled.exists()
        assert len(list(vault.glob("*.revoked"))) == 1
        restart()
        assert client.post(recover, headers=headers).json()["checked"] == 0
        assert (
            client.get(listing, headers=headers).json()["items"][0]["status"]
            == "revoked"
        )
        assert calls == [TOKEN, REVOKE]
