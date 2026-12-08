"""Explicit T01 wire contracts. No remote URLs are fetched."""

import ipaddress
import re
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Wire(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class Role(StrEnum):
    OWNER = "owner"
    EDITOR = "editor"
    APPROVER = "approver"
    VIEWER = "viewer"


class Permission(StrEnum):
    READ = "read"
    EDIT = "edit"
    APPROVE = "approve"
    ADMIN = "admin"


PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.OWNER: frozenset(Permission),
    Role.EDITOR: frozenset((Permission.READ, Permission.EDIT)),
    Role.APPROVER: frozenset((Permission.READ, Permission.APPROVE)),
    Role.VIEWER: frozenset((Permission.READ,)),
}


class ProjectAccess(Wire):
    role: Role
    permissions: list[Permission]


def hostname(value: str) -> str:
    try:
        value = value.rstrip(".").encode("idna").decode("ascii").lower()
        if len(value) > 253 or "." not in value:
            raise ValueError("Public hostname required")
        for label in value.split("."):
            if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label):
                raise ValueError("Invalid hostname")
        try:
            ipaddress.ip_address(value)
        except ValueError:
            pass
        else:
            raise ValueError("IP addresses are not project domains")
        if value.endswith((".local", ".localhost", ".internal", ".test")):
            raise ValueError("Public hostname required")
        return value
    except UnicodeError:
        raise ValueError("Invalid hostname") from None


Name = Annotated[str, Field(strict=True, min_length=1, max_length=120, pattern=r"\S")]
Budget = Annotated[
    Decimal, Field(ge=0, max_digits=18, decimal_places=6, allow_inf_nan=False)
]


class WorkspaceInput(Wire):
    name: Name
    timezone: str = "UTC"
    monthly_budget_usd: Budget = Decimal("0")

    @field_validator("timezone")
    @classmethod
    def timezone_valid(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Unknown timezone") from None
        return value


class ProjectInput(WorkspaceInput):
    primary_url: Annotated[str, Field(strict=True, max_length=2048)]
    default_locale: Annotated[
        str, Field(strict=True, pattern=r"^[a-z]{2,3}(?:-[A-Z]{2})?$")
    ]

    @field_validator("primary_url")
    @classmethod
    def url_valid(cls, value: str) -> str:
        parsed = urlsplit(value)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.fragment
        ):
            raise ValueError("Public HTTP(S) URL required")
        if (
            parsed.port not in (None, 80, 443)
            or "\\" in value
            or any(ord(c) <= 32 for c in value)
        ):
            raise ValueError("Invalid URL")
        hostname(parsed.hostname)
        return value


class WorkspaceOut(WorkspaceInput):
    operations_stopped: bool
    id: UUID
    owner_id: UUID
    status: Literal["active", "disabled"]
    version: int
    created_at: datetime
    updated_at: datetime


class ProjectOut(ProjectInput):
    operations_stopped: bool
    id: UUID
    workspace_id: UUID
    status: Literal["active", "disabled"]
    version: int
    deleted_at: datetime | None
    created_at: datetime
    updated_at: datetime


class MemberInput(Wire):
    user_id: UUID
    role: Role
    status: Literal["active", "disabled"] = "active"


class MemberOut(MemberInput):
    workspace_id: UUID
    created_at: datetime
    updated_at: datetime


class DomainInput(Wire):
    hostname: str
    scope: Literal["owned", "competitor"]

    @field_validator("hostname")
    @classmethod
    def valid_host(cls, value: str) -> str:
        return hostname(value)


class DomainOut(DomainInput):
    id: UUID
    workspace_id: UUID
    project_id: UUID
    verified_at: datetime | None
    verification_token: str
    verification_attempted_at: datetime | None
    created_at: datetime
    updated_at: datetime


class MarketInput(Wire):
    engine: Literal["google", "yandex"]
    country: Annotated[str, Field(pattern=r"^[A-Z]{2}$")]
    location_code: Annotated[str, Field(min_length=1, max_length=120)]
    language: Annotated[str, Field(pattern=r"^[a-z]{2,3}(?:-[A-Z]{2})?$")]
    device: Literal["desktop", "mobile"]
    enabled: bool = Field(True, strict=True)


class MarketOut(MarketInput):
    id: UUID
    workspace_id: UUID
    project_id: UUID
    created_at: datetime
    updated_at: datetime


class Page[T](Wire):
    items: list[T]
    next_cursor: UUID | None


class Problem(Wire):
    type: str = "about:blank"
    title: str
    status: int
    code: str
    detail: str
    request_id: UUID
    retryable: bool = False


class Me(Wire):
    id: UUID
    auth_mode: Literal["local_mock", "oidc"]


class DevLogin(Wire):
    account: Literal["owner", "colleague"]


class Token(Wire):
    access_token: str
    token_type: Literal["bearer"] = "bearer"


class ProjectAssignment(Wire):
    user_id: UUID
