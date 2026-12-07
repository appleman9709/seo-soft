"""Validated local-only configuration. Never interpret .env as shell code."""

import os
import re
from collections.abc import Mapping
from decimal import Decimal
from pathlib import Path
from typing import Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)


class ConfigurationError(ValueError):
    def __init__(self) -> None:
        super().__init__("CONFIG_INVALID (values withheld)")


class Settings(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        frozen=True,
        validate_default=True,
        hide_input_in_errors=True,
    )

    environment: Literal["local"] = Field("local", alias="SEO_ENVIRONMENT")
    dev_auth_enabled: bool = Field(False, alias="SEO_DEV_AUTH_ENABLED")
    mock_provider_enabled: bool = Field(False, alias="SEO_MOCK_PROVIDER_ENABLED")
    api_port: int = Field(18000, ge=1024, le=65535, alias="SEO_API_PORT")
    web_port: int = Field(13000, ge=1024, le=65535, alias="SEO_WEB_PORT")
    postgres_port: int = Field(15432, ge=1024, le=65535, alias="SEO_POSTGRES_PORT")
    redis_port: int = Field(16379, ge=1024, le=65535, alias="SEO_REDIS_PORT")
    storage_port: int = Field(13900, ge=1024, le=65535, alias="SEO_STORAGE_PORT")
    paid_integrations_enabled: Literal[False] = Field(
        False, alias="SEO_PAID_INTEGRATIONS_ENABLED"
    )
    cms_writes_enabled: Literal[False] = Field(False, alias="SEO_CMS_WRITES_ENABLED")
    paid_budget_usd: Decimal = Field(Decimal("0"), alias="SEO_PAID_BUDGET_USD")
    live_provider_tests: Literal[False] = Field(False, alias="LIVE_PROVIDER_TESTS")

    @field_validator(
        "api_port",
        "web_port",
        "postgres_port",
        "redis_port",
        "storage_port",
        mode="before",
    )
    @classmethod
    def port(cls, value: object) -> int:
        if type(value) is int:
            return value
        if isinstance(value, str) and re.fullmatch(r"[0-9]{1,5}", value):
            return int(value)
        raise ValueError("Invalid port")

    @field_validator("dev_auth_enabled", "mock_provider_enabled", mode="before")
    @classmethod
    def dev_auth(cls, value: object) -> bool:
        if value is True or value == "true":
            return True
        if value is False or value == "false":
            return False
        raise ValueError("Invalid local auth flag")

    @field_validator("paid_integrations_enabled", "cms_writes_enabled", mode="before")
    @classmethod
    def disabled(cls, value: object) -> Literal[False]:
        if value is False or value == "false":
            return False
        raise ValueError("Feature unavailable in bootstrap")

    @field_validator("live_provider_tests", mode="before")
    @classmethod
    def no_live(cls, value: object) -> Literal[False]:
        if value is False or value == "0":
            return False
        raise ValueError("Live providers unavailable in bootstrap")

    @field_validator("paid_budget_usd", mode="before")
    @classmethod
    def zero_budget(cls, value: object) -> Decimal:
        if isinstance(value, Decimal) and value == Decimal("0"):
            return value
        if isinstance(value, str) and re.fullmatch(r"0(?:\.0+)?", value):
            return Decimal(value)
        raise ValueError("Paid budget unavailable in bootstrap")

    @model_validator(mode="after")
    def distinct_ports(self) -> Self:
        if (
            len(
                {
                    self.api_port,
                    self.web_port,
                    self.postgres_port,
                    self.redis_port,
                    self.storage_port,
                }
            )
            != 5
        ):
            raise ValueError("Ports must be distinct")
        return self


def local_root() -> Path:
    value = os.environ.get("SEO_LOCAL_ROOT")
    if value is None:
        for candidate in (Path.cwd(), *Path.cwd().parents):
            if (candidate / "pyproject.toml").is_file() and (
                candidate / "pnpm-workspace.yaml"
            ).is_file():
                return candidate
        raise ConfigurationError()
    if not value or not Path(value).is_absolute():
        raise ConfigurationError()
    return Path(value).resolve()


def parse_env(text: str) -> dict[str, str]:
    """Deliberately small data format shared with web, no expansion or execution."""
    if len(text.encode("utf-8")) > 16384:
        raise ConfigurationError()
    values: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.fullmatch(
            r"([A-Z][A-Z0-9_]*)=(?:\"([^\"\r\n]*)\"|'([^'\r\n]*)'|([^'\"\s#]+))", line
        )
        if match is None or match[1] in values or "$" in line or "`" in line:
            raise ConfigurationError()
        values[match[1]] = next(
            value for value in match.groups()[1:] if value is not None
        )
    return values


def load_settings(
    root: Path | None = None, environ: Mapping[str, str] | None = None
) -> Settings:
    root = root if root is not None else local_root()
    environment = os.environ if environ is None else environ
    aliases = {field.alias for field in Settings.model_fields.values()}
    try:
        path = root / ".env"
        if path.is_symlink() or (path.exists() and path.stat().st_size > 16384):
            raise ConfigurationError()
        values = parse_env(path.read_text()) if path.exists() else {}
        # Root selection must precede reading .env; it is process-only.
        if "SEO_LOCAL_ROOT" in values:
            raise ConfigurationError()
        for name, value in environment.items():
            if name == "SEO_LOCAL_ROOT":
                if not value or not Path(value).is_absolute():
                    raise ConfigurationError()
                continue
            if name in aliases or name.upper().startswith(("SEO_", "NEXT_PUBLIC_")):
                values[name] = value
        return Settings.model_validate(values)
    except (ValueError, OSError, UnicodeError, ValidationError):
        raise ConfigurationError() from None
