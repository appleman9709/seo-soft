"""Opt-in local GSC wiring. No Google calls during startup or readiness."""

import asyncio
import hashlib
import hmac
import json
import os
import stat
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit

from pydantic import SecretStr

from seo_optimus_backend.config import ConfigurationError
from seo_optimus_backend.gsc.analytics import google_query
from seo_optimus_backend.gsc.google_transport import google_post
from seo_optimus_backend.gsc.grants import VersionedWrapper
from seo_optimus_backend.gsc.inspect_worker import google_inspect
from seo_optimus_backend.gsc.inspection import InspectionLimits, InspectionQuota
from seo_optimus_backend.gsc.kms import AwsKmsWrapper
from seo_optimus_backend.gsc.oauth import GoogleOAuth
from seo_optimus_backend.gsc.properties import google_sites
from seo_optimus_backend.gsc.quota import ImportLimits, ImportQuota
from seo_optimus_backend.gsc.receipts import RiscReceipts
from seo_optimus_backend.local import LocalServices


@dataclass(frozen=True, repr=False)
class GoogleRuntime:
    settings: LocalServices
    adapter: GoogleOAuth
    signature: bytes

    def _proof(self, pid: int) -> bytes:
        return hmac.digest(self.signature, f"gsc-worker-v1:{pid}".encode(), "sha256")

    def publish_worker(self) -> None:
        """Only the actual worker entrypoint publishes, never the health CLI."""
        root = self.adapter.root
        try:
            with tempfile.TemporaryDirectory(dir=root) as temp:
                with tempfile.NamedTemporaryFile(dir=temp, delete=False) as handle:
                    handle.write(self._proof(os.getpid()))
                os.replace(handle.name, root / "worker.proof")
        except OSError:
            raise ConfigurationError() from None

    def check(self) -> None:
        try:
            pid = int(self.settings.worker_pidfile.read_text().strip())
            if not 0 < pid < 2**31:
                raise ValueError
            os.kill(pid, 0)
            root = self.adapter.root
            if (
                root.is_symlink()
                or stat.S_IMODE(root.stat().st_mode) != 0o700
                or root.stat().st_uid != os.getuid()
            ):
                raise ValueError
            path = root / "worker.proof"
            with os.fdopen(
                os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
            ) as handle:
                if not stat.S_ISREG(
                    os.fstat(handle.fileno()).st_mode
                ) or not hmac.compare_digest(handle.read(33), self._proof(pid)):
                    raise ValueError
            with tempfile.TemporaryFile(dir=root) as probe:
                probe.write(os.urandom(16))
                probe.flush()
        except (ValueError, OSError, ConfigurationError):
            raise ConfigurationError() from None

    async def probe(self) -> None:
        await asyncio.to_thread(self.check)


def google_runtime(
    settings: LocalServices, env: Mapping[str, str] | None = None
) -> GoogleRuntime | None:
    env = os.environ if env is None else env
    enabled = env.get("GSC_ENABLED", "0")
    if enabled == "0":
        return None
    try:
        origin = env["GSC_WEB_ORIGIN"]
        parsed = urlsplit(origin)
        if (
            enabled != "1"
            or parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or origin != "https://" + parsed.netloc
            or parsed.port == 0
            or "\\" in origin
            or not origin.isascii()
            or any(c.isspace() for c in origin)
        ):
            raise ConfigurationError()
        root, client, secret, key = settings.google_credentials()
        redirect = origin + "/oauth/gsc/callback"
        raw = env.get("GSC_IMPORT_LIMITS")
        limits = ImportLimits.model_validate_json(raw) if raw is not None else None
        inspection_raw = env.get("GSC_INSPECTION_LIMITS")
        inspection = (
            InspectionLimits.model_validate_json(inspection_raw)
            if inspection_raw is not None
            else None
        )
        versions_raw = env.get("GSC_GRANT_KEY_VERSIONS")
        kms_raw = env.get("GSC_GRANT_KMS_ARNS")
        arns: list[str] = []
        if kms_raw is not None:
            configured = json.loads(kms_raw)
            if (
                versions_raw is not None
                or not isinstance(configured, list)
                or not configured
                or not all(isinstance(a, str) for a in configured)
            ):
                raise ConfigurationError()
            arns = configured
        keys: dict[int, bytes] = {}
        if versions_raw is not None:
            versions = json.loads(versions_raw)
            if (
                not isinstance(versions, list)
                or not 1 <= len(versions) <= 16
                or any(type(v) is not int or not 0 <= v < 2**32 for v in versions)
                or versions != sorted(set(versions), reverse=True)
                or versions[0] == 0
            ):
                raise ConfigurationError()
            keys = {v: settings.grant_key(v) if v else key for v in versions}
            if any(v and material == key for v, material in keys.items()):
                raise ConfigurationError()
        issuer = env.get("GSC_RISC_ISSUER")
        receipts = None
        trust = None
        if issuer is not None:
            inbox, jwks = settings.risc_source()
            receipts = RiscReceipts(inbox, issuer, client, jwks)
            trust = [issuer, hashlib.sha256(jwks.encode()).hexdigest()]
        adapter = GoogleOAuth(
            root,
            key,
            client,
            SecretStr(secret),
            redirect,
            google_post,
            wrapper=AwsKmsWrapper.configured(settings, arns)
            if arns
            else VersionedWrapper(keys)
            if keys
            else None,
            sites=google_sites,
            confirmed_receipt=receipts,
            quota=ImportQuota(settings, limits, client) if limits else None,
            analytics=google_query,
            inspect_url=google_inspect if inspection else None,
            inspection=InspectionQuota(settings, inspection) if inspection else None,
        )
        context = json.dumps(
            [
                "gsc-local-v6",
                inspection.model_dump() if inspection else None,
                trust,
                arns,
                [
                    (v, hmac.digest(material, b"gsc-proof", "sha256").hex())
                    for v, material in keys.items()
                ],
                client,
                secret,
                redirect,
                limits.model_dump() if limits else None,
            ]
        ).encode()
        return GoogleRuntime(
            settings,
            adapter,
            hmac.digest(key, context, hashlib.sha256),
        )
    except (ValueError, KeyError, OSError, ConfigurationError):
        raise ConfigurationError() from None
