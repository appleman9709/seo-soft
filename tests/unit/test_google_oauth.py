import asyncio
import base64
import hashlib
import os
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from pydantic import SecretStr

from seo_optimus_backend.gsc.grants import MAGIC
from seo_optimus_backend.gsc.oauth import REVOKE, SCOPE, TOKEN, GoogleOAuth
from seo_optimus_backend.identity.repository import AccessError
from seo_optimus_backend.identity.schemas import Permission


@pytest.mark.parametrize("unknown", [True, False])
def test_local_oauth(
    tmp_path: Path, unknown: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = Mock(actor=uuid4())
    repo.project.return_value.workspace_id = uuid4()
    project = uuid4()
    calls = []

    async def post(url: str, form: dict[str, str]) -> tuple[int, dict[str, object]]:
        calls.append(url)
        if url == REVOKE:
            assert form == {"token": "synthetic-refresh"}
            if unknown:
                raise TimeoutError("synthetic-refresh")
            return 200, {}
        assert url == TOKEN
        if "code_verifier" in form:
            digest = hashlib.sha256(form["code_verifier"].encode()).digest()
            assert (
                base64.urlsafe_b64encode(digest).decode().rstrip("=")
                == query["code_challenge"][0]
            )
            return 200, {"scope": SCOPE, "refresh_token": "synthetic-refresh"}
        return 200, {"access_token": "synthetic-access"}

    tmp_path.chmod(0o700)
    key = os.urandom(32)
    flow = GoogleOAuth(
        tmp_path,
        key,
        "fixture",
        SecretStr("fake"),
        "https://example.com/callback",
        post,
    )
    code = SecretStr("fixture")
    query = parse_qs(urlsplit(flow.start(repo, project)).query)
    state = query["state"][0]
    repo.project.assert_called_with(project, Permission.ADMIN)
    assert query["scope"] == ["https://www.googleapis.com/auth/webmasters.readonly"]
    assert query["code_challenge_method"] == ["S256"]
    assert query["response_type"] == ["code"]
    assert query["access_type"] == ["offline"]
    with pytest.raises(AccessError):
        asyncio.run(flow.callback(repo, uuid4(), state, code))
    actor = repo.actor
    repo.actor = uuid4()
    with pytest.raises(AccessError):
        asyncio.run(flow.callback(repo, project, state, code))
    repo.actor = actor
    ref = asyncio.run(flow.callback(repo, project, state, code))
    with pytest.raises(AccessError):
        asyncio.run(flow.callback(repo, project, state, code))
    assert all(b"synthetic-refresh" not in f.read_bytes() for f in tmp_path.iterdir())
    assert (
        asyncio.run(flow.refresh(repo, project, ref)).get_secret_value()
        == "synthetic-access"
    )
    assert next(tmp_path.iterdir()).read_bytes().startswith(MAGIC)
    if unknown:
        with pytest.raises(AccessError, match="GSC_OAUTH_OUTCOME_UNKNOWN"):
            asyncio.run(flow.revoke(repo, project, ref))
    else:
        asyncio.run(flow.revoke(repo, project, ref))
        assert len(list(tmp_path.glob("*.revoked"))) == 1
    lookup = Mock(return_value=False)
    restarted = GoogleOAuth(
        tmp_path,
        key,
        flow.client,
        flow.secret,
        flow.redirect,
        post,
        confirmed_receipt=lookup,
    )
    with pytest.raises(AccessError):
        restarted.reconcile(repo, uuid4(), ref)
    lookup.assert_not_called()
    assert restarted.reconcile(repo, project, ref) is not unknown
    if unknown:
        assert len(list(tmp_path.glob("*.disabled"))) == 1
        lookup.assert_called_once()
        assert lookup.call_args.args[:2] == (project, ref)
        lookup.side_effect = TimeoutError("private")
        with pytest.raises(AccessError, match="GSC_RECEIPT_UNAVAILABLE"):
            restarted.reconcile(repo, project, ref)
        lookup.side_effect = None
        lookup.return_value = True
        assert restarted.reconcile(repo, project, ref)
        repo.audit.assert_called_once_with("gsc.oauth.reconciled", ref)
    lookup.reset_mock()
    assert restarted.reconcile(repo, project, ref)
    lookup.assert_not_called()
    assert not list(tmp_path.glob("*.disabled"))
    with pytest.raises(AccessError):
        asyncio.run(flow.refresh(repo, project, ref))
    with pytest.raises(AccessError):
        asyncio.run(flow.revoke(repo, project, ref))
    expired = parse_qs(urlsplit(flow.start(repo, project)).query)["state"][0]
    monkeypatch.setattr("time.time", lambda: 10**11)
    with pytest.raises(AccessError):
        asyncio.run(flow.callback(repo, project, expired, code))
    assert calls == [TOKEN, TOKEN, REVOKE]


def test_google_transport_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    from seo_optimus_backend.gsc import google_transport

    factory = Mock()
    monkeypatch.setattr(google_transport, "HTTPSConnection", factory)
    send = google_transport.google_post
    with pytest.raises(KeyError):
        asyncio.run(send("https://example.com/token", {}))
    factory.assert_not_called()
    connection = factory.return_value
    response = connection.getresponse.return_value
    response.status = 302
    assert asyncio.run(send(TOKEN, {})) == (302, {})
    factory.assert_called_once_with("oauth2.googleapis.com", timeout=10)
    connection.request.assert_called_once()
    response.read.assert_not_called()
    response.status = 200
    response.headers.get_content_type.return_value = "application/json"
    response.read.return_value = b"x" * 65537
    with pytest.raises(ValueError):
        asyncio.run(send(TOKEN, {}))
    response.read.assert_called_once_with(65537)
    response.read.return_value = b'{"expires_in": 3600}'
    assert asyncio.run(send(TOKEN, {})) == (200, {"expires_in": 3600})
    assert connection.close.call_count == 3


def test_grant_envelope_context_and_tamper() -> None:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    from seo_optimus_backend.gsc.grants import LocalWrapper, seal, unseal

    wrapper = LocalWrapper(AESGCM(os.urandom(32)))
    first = seal(wrapper, "project-a", b"synthetic")
    second = seal(wrapper, "project-a", b"synthetic")
    assert first != second
    assert unseal(wrapper, "project-a", first) == b"synthetic"
    with pytest.raises(InvalidTag):
        unseal(wrapper, "project-b", first)
    with pytest.raises(InvalidTag):
        unseal(wrapper, "project-a", first[:-1] + bytes([first[-1] ^ 1]))
    with pytest.raises(ValueError):
        unseal(wrapper, "project-a", first[:20])


def test_vault_failure_never_falls_back_to_local_key(tmp_path: Path) -> None:
    repo = Mock(actor=uuid4())
    repo.project.return_value.workspace_id = uuid4()
    project = uuid4()
    tmp_path.chmod(0o700)
    vault = Mock()
    vault.wrap.side_effect = RuntimeError("synthetic-private")

    async def post(url: str, form: dict[str, str]) -> tuple[int, dict[str, object]]:
        return 200, {"scope": SCOPE, "refresh_token": "synthetic-private"}

    flow = GoogleOAuth(
        tmp_path,
        os.urandom(32),
        "fixture",
        SecretStr("fake"),
        "https://example.com/callback",
        post,
        wrapper=vault,
    )
    state = parse_qs(urlsplit(flow.start(repo, project)).query)["state"][0]
    with pytest.raises(AccessError, match="GSC_VAULT_UNAVAILABLE") as error:
        asyncio.run(flow.callback(repo, project, state, SecretStr("fixture")))
    assert "synthetic-private" not in str(error.value)
    assert not list(tmp_path.iterdir())
    vault.wrap.assert_called_once()


def test_sites_transport_and_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    from seo_optimus_backend.gsc import properties

    factory = Mock()
    monkeypatch.setattr(properties, "HTTPSConnection", factory)
    connection = factory.return_value
    response = connection.getresponse.return_value
    token = SecretStr("synthetic")
    for status, error in [
        (401, "GSC_RECONNECT_REQUIRED"),
        (429, "GSC_RATE_LIMITED"),
        (302, "GSC_SITES_UNAVAILABLE"),
    ]:
        response.status = status
        with pytest.raises(AccessError, match=error):
            properties.google_sites(token)
    response.read.assert_not_called()
    response.status = 200
    response.headers.get_content_type.return_value = "application/json"
    response.read.return_value = b'{"siteEntry":[]}'
    assert properties.google_sites(token) == {"siteEntry": []}
    factory.assert_called_with("www.googleapis.com", timeout=10)
    connection.request.assert_called_with(
        "GET", "/webmasters/v3/sites", headers={"Authorization": "Bearer synthetic"}
    )
    assert connection.close.call_count == 4
    assert properties.covers("sc-domain:example.com", "https://sub.example.com/")
    assert not properties.covers(
        "https://example.com@other.test/", "https://other.test/"
    )
    assert not properties.covers("https://example.com/", "http://example.com/")
    assert not properties.covers("sc-domain:example.com", "https://notexample.com/")


def test_grant_version_is_authenticated() -> None:
    from cryptography.exceptions import InvalidTag

    from seo_optimus_backend.gsc.grants import VersionedWrapper, seal, unseal

    first, second = os.urandom(32), os.urandom(32)
    ring = VersionedWrapper({2: second, 1: first})
    blob = seal(ring, "project-a", b"synthetic")
    assert unseal(VersionedWrapper({2: second}), "project-a", blob) == b"synthetic"
    with pytest.raises(ValueError):
        unseal(VersionedWrapper({1: first}), "project-a", blob)
    index = len(MAGIC) + 2
    tampered = blob[:index] + (1).to_bytes(4) + blob[index + 4 :]
    with pytest.raises(InvalidTag):
        unseal(VersionedWrapper({1: second}), "project-a", tampered)
    with pytest.raises(ValueError):
        VersionedWrapper({2: first, 1: first})
