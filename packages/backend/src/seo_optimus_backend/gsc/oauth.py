"""Server-only Google OAuth lifecycle. Local encrypted store; no default transport."""

import base64
import hashlib
import json
import os
import secrets
import stat
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlencode, urlsplit
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import SecretStr

from seo_optimus_backend.gsc.grants import (
    MAGIC,
    KeyWrapper,
    LocalWrapper,
    VaultUnavailable,
    VersionedWrapper,
    prepare_seal,
    seal,
    unseal,
)
from seo_optimus_backend.gsc.kms import AwsKmsWrapper
from seo_optimus_backend.gsc.quota import ImportQuota
from seo_optimus_backend.gsc.receipts import InvalidReceipt, ReceiptSource, token_digest
from seo_optimus_backend.identity.repository import AccessError, Repository
from seo_optimus_backend.identity.schemas import Permission

if TYPE_CHECKING:
    from seo_optimus_backend.gsc.inspection import InspectionQuota

SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"
TOKEN = "https://oauth2.googleapis.com/token"
REVOKE = "https://oauth2.googleapis.com/revoke"
Post = Callable[[str, dict[str, str]], Awaitable[tuple[int, dict[str, object]]]]


class GoogleOAuth:
    def __init__(
        self,
        root: Path,
        key: bytes,
        client: str,
        secret: SecretStr,
        redirect: str,
        post: Post,
        *,
        wrapper: KeyWrapper | None = None,
        quota: ImportQuota | None = None,
        inspection: "InspectionQuota | None" = None,
        inspect_url: Callable[[SecretStr, str, str], object] | None = None,
        analytics: Callable[[SecretStr, str, dict[str, object]], object] | None = None,
        sites: Callable[[SecretStr], object] | None = None,
        confirmed_receipt: ReceiptSource | None = None,
    ):
        parsed = urlsplit(redirect)
        if (
            len(key) != 32
            or not client
            or not secret.get_secret_value()
            or parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.fragment
            or parsed.query
            or root.is_symlink()
            or not root.is_dir()
            or root.stat().st_uid != os.getuid()
            or stat.S_IMODE(root.stat().st_mode) != 0o700
        ):
            raise ValueError("GSC_CONFIG_INVALID")
        self.root, self.cipher = root, AESGCM(key)
        self.wrapper = wrapper if wrapper is not None else LocalWrapper(self.cipher)
        self.allow_legacy = wrapper is None or (
            isinstance(wrapper, VersionedWrapper) and 0 in wrapper.keys
        )
        self.quota = quota
        self.inspection = inspection
        self.inspect_url = inspect_url
        self.analytics = analytics
        self.sites = sites
        self.confirmed_receipt = confirmed_receipt
        self.client, self.secret, self.redirect, self.post = (
            client,
            secret,
            redirect,
            post,
        )

    def _name(self, repo: Repository, project: UUID, kind: str, identifier: str) -> str:
        workspace = repo.project(project, Permission.ADMIN).workspace_id
        context = [
            self.client,
            self.redirect,
            str(workspace),
            str(project),
            kind,
            identifier,
        ]
        if kind == "state":
            context.append(str(repo.actor))
        return hashlib.sha256(json.dumps(context).encode()).hexdigest()

    def _sync_directory(self) -> None:
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _save(self, name: str, value: str) -> None:
        nonce = os.urandom(12)
        blob = nonce + self.cipher.encrypt(nonce, value.encode(), name.encode())
        self._write_blob(self.root / name, blob)

    def _write_blob(self, path: Path, blob: bytes, *, replace: bool = False) -> None:
        temp = self.root / secrets.token_hex(24)
        with os.fdopen(
            os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb"
        ) as f:
            try:
                f.write(blob)
                f.flush()
                os.fsync(f.fileno())
                if replace:
                    os.replace(temp, path)
                else:
                    os.link(temp, path)
            finally:
                temp.unlink(missing_ok=True)
        self._sync_directory()

    def _read(
        self,
        name: str,
        *,
        claim: bool = False,
        grant: bool = False,
        disabled: bool = False,
    ) -> str:
        path = self.root / (name + ".disabled" if disabled else name)
        try:
            if claim:
                target = self.root / secrets.token_hex(24)
                path.rename(target)
                path = target
            blob = self._read_blob(path)
            if grant and (blob.startswith(MAGIC) or not self.allow_legacy):
                try:
                    return unseal(self.wrapper, name, blob).decode()
                except VaultUnavailable:
                    raise AccessError("GSC_VAULT_UNAVAILABLE", 503) from None
                except Exception:
                    raise AccessError("GSC_CREDENTIAL_INVALID", 403) from None
            return self.cipher.decrypt(blob[:12], blob[12:], name.encode()).decode()
        except (OSError, InvalidTag, ValueError):
            raise AccessError("GSC_CREDENTIAL_INVALID", 403) from None
        finally:
            if claim and path.name != name:
                path.unlink(missing_ok=True)

    def start(self, repo: Repository, project: UUID, *, binding: str = "") -> str:
        state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .decode()
            .rstrip("=")
        )
        self._save(
            self._name(repo, project, "state", binding + ":" + state),
            f"{int(time.time()) + 600}:{verifier}",
        )
        return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(
            dict(
                client_id=self.client,
                redirect_uri=self.redirect,
                response_type="code",
                access_type="offline",
                scope=SCOPE,
                state=state,
                code_challenge=challenge,
                code_challenge_method="S256",
            )
        )

    async def _send(self, url: str, form: dict[str, str]) -> dict[str, object]:
        try:
            status, data = await self.post(url, form)
        except Exception:
            raise AccessError("GSC_OAUTH_OUTCOME_UNKNOWN", 502) from None
        if status != 200:
            raise AccessError("GSC_OAUTH_REJECTED", 502)
        return data

    async def callback(
        self,
        repo: Repository,
        project: UUID,
        state: str,
        code: SecretStr,
        *,
        binding: str = "",
        reserve: Callable[[UUID], None] | None = None,
    ) -> UUID:
        name = self._name(repo, project, "state", binding + ":" + state)
        expiry, verifier = self._read(name, claim=True).split(":", 1)
        if time.time() >= int(expiry) or not code.get_secret_value():
            raise AccessError("GSC_STATE_INVALID", 403)
        ref = UUID(bytes=os.urandom(16), version=4)
        grant_name = self._name(repo, project, "refresh", str(ref))
        try:
            encrypt = prepare_seal(self.wrapper, grant_name)
        except Exception:
            raise AccessError("GSC_VAULT_UNAVAILABLE", 503) from None
        if reserve:
            reserve(ref)
        data = await self._send(
            TOKEN,
            dict(
                client_id=self.client,
                client_secret=self.secret.get_secret_value(),
                redirect_uri=self.redirect,
                grant_type="authorization_code",
                code=code.get_secret_value(),
                code_verifier=verifier,
            ),
        )
        refresh = data.get("refresh_token")
        if (
            data.get("scope") != SCOPE
            or not isinstance(refresh, str)
            or not 0 < len(refresh.encode()) <= 4096
        ):
            raise AccessError("GSC_GRANT_INVALID", 403)
        self._write_blob(self.root / grant_name, encrypt(refresh.encode()))
        return ref

    async def refresh(self, repo: Repository, project: UUID, ref: UUID) -> SecretStr:
        name = self._name(repo, project, "refresh", str(ref))
        token = self._read(name, grant=True)
        data = await self._send(
            TOKEN,
            dict(
                client_id=self.client,
                client_secret=self.secret.get_secret_value(),
                grant_type="refresh_token",
                refresh_token=token,
            ),
        )
        access = data.get("access_token")
        if (
            data.get("scope", SCOPE) != SCOPE
            or not isinstance(access, str)
            or not access
        ):
            raise AccessError("GSC_GRANT_INVALID", 403)
        if not (self.root / name).is_file():
            raise AccessError("GSC_CREDENTIAL_INVALID", 403)
        return SecretStr(access)

    async def revoke(self, repo: Repository, project: UUID, ref: UUID) -> None:
        name = self._name(repo, project, "refresh", str(ref))
        token = self._read(name, grant=True)
        # One caller wins; uncertain outcomes remain quarantined.
        disabled = self.root / (name + ".disabled")
        try:
            (self.root / name).rename(disabled)
            self._sync_directory()
        except OSError:
            raise AccessError("GSC_CREDENTIAL_INVALID", 403) from None
        await self._send(REVOKE, {"token": token})
        self._confirmed(name)
        repo.audit("gsc.oauth.revoked", ref)

    def _confirmed(self, name: str) -> None:
        receipt = name + ".revoked"
        try:
            self._save(receipt, "confirmed")
        except FileExistsError:
            if self._read(receipt) != "confirmed":
                raise AccessError("GSC_RECEIPT_INVALID", 409) from None
        (self.root / (name + ".disabled")).unlink(missing_ok=True)
        self._sync_directory()

    def reconcile(
        self, repo: Repository, project: UUID, ref: UUID, *, audit: bool = True
    ) -> bool:
        """Read trusted evidence only. Never resend revoke or reactivate a token."""
        name = self._name(repo, project, "refresh", str(ref))
        receipt = name + ".revoked"
        disabled = self.root / (name + ".disabled")
        if (self.root / receipt).exists():
            if self._read(receipt) != "confirmed":
                raise AccessError("GSC_RECEIPT_INVALID", 409)
            disabled.unlink(missing_ok=True)
            self._sync_directory()
            return True
        if not disabled.is_file():
            raise AccessError()
        if self.confirmed_receipt is None:
            return False
        try:
            confirmed = self.confirmed_receipt(
                project,
                ref,
                lambda: token_digest(self._read(name, grant=True, disabled=True)),
            )
        except InvalidReceipt:
            raise AccessError("GSC_RECEIPT_INVALID", 409) from None
        except AccessError:
            raise
        except Exception:
            raise AccessError("GSC_RECEIPT_UNAVAILABLE", 503) from None
        if confirmed is not True:
            return False
        self._confirmed(name)
        if audit:
            repo.audit("gsc.oauth.reconciled", ref)
        return True

    def stored_status(
        self, repo: Repository, project: UUID, ref: UUID, *, check_receipt: bool = False
    ) -> str:
        name = self._name(repo, project, "refresh", str(ref))
        if (self.root / (name + ".revoked")).exists():
            self.reconcile(repo, project, ref)
            return "revoked"
        if (self.root / (name + ".disabled")).exists():
            if check_receipt and self.reconcile(repo, project, ref, audit=False):
                return "revoked"
            return "quarantined"
        if not (self.root / name).exists():
            return "missing"
        self._read(name, grant=True)
        return "active"

    def _read_blob(self, path: Path) -> bytes:
        with os.fdopen(
            os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
        ) as f:
            info = os.fstat(f.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_size > 8192
            ):
                raise ValueError
            blob = f.read(8192)
        return blob

    def rotate(self, repo: Repository, project: UUID, ref: UUID) -> bool:
        """Caller holds the grant row lock, shared with revoke and recovery."""
        ring = self.wrapper
        if not isinstance(ring, (VersionedWrapper, AwsKmsWrapper)):
            raise AccessError("GSC_ROTATION_DISABLED", 409)
        name = self._name(repo, project, "refresh", str(ref))
        path = self.root / name
        disabled = self.root / (name + ".disabled")
        if (self.root / (name + ".revoked")).exists() or (
            path.exists() and disabled.exists()
        ):
            raise AccessError("GSC_GRANT_CONFLICT", 409)
        if disabled.exists():
            path = disabled
        try:
            blob = self._read_blob(path)
            if blob.startswith(MAGIC):
                value = unseal(ring, name, blob)
                if ring.is_current(blob):
                    # A previous attempt may have stopped after rename, before fsync.
                    self._sync_directory()
                    return False
            elif self.allow_legacy:
                value = self.cipher.decrypt(blob[:12], blob[12:], name.encode())
            else:
                raise ValueError
            updated = seal(ring, name, value)
            if unseal(ring, name, updated) != value:
                raise ValueError
            self._write_blob(path, updated, replace=True)
        except VaultUnavailable:
            raise AccessError("GSC_VAULT_UNAVAILABLE", 503) from None
        except (InvalidTag, ValueError, OSError):
            raise AccessError("GSC_ROTATION_FAILED", 503) from None
        return True
