"""T00 services: validated configuration and private local credential files."""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from seo_optimus_backend.config import (
    ConfigurationError,
    Settings,
    load_settings,
    local_root,
    parse_env,
)

PROBE_ROLE = "seo_optimus_probe"
APP_ROLE = "seo_optimus_runtime"
CONTROL_ROLE = "seo_optimus_control"
WORKER_NAME = "seo-optimus-bootstrap@localhost"
BOOTSTRAP_QUEUE = "bootstrap"


@dataclass(frozen=True)
class LocalServices:
    root: Path = field(default_factory=local_root)
    config: Settings = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "root", self.root.resolve())
        object.__setattr__(self, "config", load_settings(self.root))

    @property
    def worker_pidfile(self) -> Path:
        return self._private_path("runtime/worker.pid")

    def postgres_password(self) -> str:
        return self._password("runtime/postgres_password")

    def app_password(self) -> str:
        return self._password("runtime/app_password")

    def control_password(self) -> str:
        return self._password("runtime/control_password")

    def auth_key(self) -> str:
        return self._password("runtime/auth_key")

    def redis_password(self) -> str:
        return self._password("compose/redis_password")

    def operator_password_for_setup(self) -> str:
        """Operator scripts only; health adapters never call this method."""
        return self._password("compose/postgres_password")

    def storage_credentials(self) -> tuple[str, str]:
        try:
            values = parse_env(self._read_private("compose/garage.env"))
            access = values["GARAGE_DEFAULT_ACCESS_KEY"]
            secret = values["GARAGE_DEFAULT_SECRET_KEY"]
            if (
                re.fullmatch(r"GK[0-9a-f]{32}", access) is None
                or re.fullmatch(r"[0-9a-f]{64}", secret) is None
                or values.get("GARAGE_DEFAULT_BUCKET") != "seo-optimus-local"
                or len(values) != 3
            ):
                raise ConfigurationError()
            return access, secret
        except (ValueError, OSError, KeyError):
            raise ConfigurationError() from None

    def oidc_jwks(self) -> str:
        return self._read_private("runtime/oidc_jwks")

    def risc_source(self) -> tuple[Path, str]:
        return self._private_path("runtime/gsc_receipts"), self._read_private(
            "runtime/gsc_risc_jwks"
        )

    def kms_credentials(self) -> tuple[str, str, str]:
        try:
            data = json.loads(self._read_private("runtime/gsc_aws_session"))
            if (
                not isinstance(data, dict)
                or set(data) != {"AccessKeyId", "SecretAccessKey", "SessionToken"}
                or not all(
                    isinstance(v, str)
                    and v
                    and v.isascii()
                    and v.isprintable()
                    and " " not in v
                    for v in data.values()
                )
            ):
                raise ConfigurationError()
            return data["AccessKeyId"], data["SecretAccessKey"], data["SessionToken"]
        except ValueError:
            raise ConfigurationError() from None

    def grant_key(self, version: int) -> bytes:
        if not 0 < version < 2**32:
            raise ConfigurationError()
        return bytes.fromhex(self._password(f"runtime/gsc_grant_key_{version}"))

    def google_credentials(self) -> tuple[Path, str, str, bytes]:
        root = self._private_path("runtime/gsc")
        client = self._read_private("runtime/gsc_client_id").strip()
        secret = self._read_private("runtime/gsc_client_secret").strip()
        key = bytes.fromhex(self._password("runtime/gsc_key"))
        if not all(
            value.isascii() and value.isprintable() and value and " " not in value
            for value in (client, secret)
        ):
            raise ConfigurationError()
        return root, client, secret, key

    def _password(self, relative: str) -> str:
        value = self._read_private(relative).strip()
        if re.fullmatch(r"[0-9a-f]{64}", value) is None:
            raise ConfigurationError()
        return value

    def _read_private(self, relative: str) -> str:
        try:
            path = self._private_path(relative)
            if (
                not path.is_file()
                or path.stat().st_mode & 0o077
                or path.stat().st_size > 4096
            ):
                raise ConfigurationError()
            return path.read_text()
        except (ValueError, OSError, UnicodeError):
            raise ConfigurationError() from None

    def _private_path(self, relative: str) -> Path:
        path = self.root / ".data"
        for part in ("", *Path(relative).parts):
            path = path / part
            if path.is_symlink():
                raise ConfigurationError()
        return path
