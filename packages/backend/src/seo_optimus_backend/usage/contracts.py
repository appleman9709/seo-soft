"""Typed capabilities, quotes, receipts and money. No credential wire fields."""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, model_validator

from seo_optimus_backend.identity.schemas import Budget, Wire

Money = Annotated[
    Decimal, Field(ge=0, max_digits=18, decimal_places=6, allow_inf_nan=False)
]


class Mode(StrEnum):
    SYNTHETIC = "synthetic"


class Scenario(StrEnum):
    SUCCESS = "success"
    PARTIAL = "partial"
    RATE_LIMIT = "rate_limit_once"
    AUTH = "unauthorized_once"
    FORBIDDEN = "forbidden"
    UNKNOWN = "unknown"
    TIMEOUT = "timeout_after_accept"
    MALFORMED = "malformed"


class ReservationState(StrEnum):
    RESERVED = "reserved"
    UNKNOWN = "unknown"
    SETTLED = "settled"
    RELEASED = "released"


class CallState(StrEnum):
    PREPARED = "prepared"
    UNKNOWN = "unknown"
    REJECTED = "rejected"
    SETTLED = "settled"


class ReceiptState(StrEnum):
    SUCCESS = "success"
    PARTIAL = "partial"
    PENDING = "pending"
    REJECTED = "rejected"


class ProviderRequest(Wire):
    provider: Literal["fixture"] = "fixture"
    capability: Literal["check"] = "check"
    model: str = Field(
        strict=True, min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9._-]+$"
    )
    units: int = Field(ge=1, le=100, strict=True)
    scenario: Scenario = Scenario.SUCCESS


class RateCard(Wire):
    mode: Mode
    provider: Literal["fixture"]
    model: str
    version: str
    unit_price_usd: Money = Field(gt=0, le=1000)
    max_units: int = Field(ge=1, le=100)
    max_in_flight: int = Field(ge=1, le=20)
    min_interval_seconds: int = Field(ge=0, le=60)
    timeout_seconds: float = Field(gt=0, le=1)
    max_attempts: int = Field(ge=1, le=3)
    max_reconcile_attempts: int = Field(ge=1, le=10)
    quote_ttl_seconds: int = Field(ge=1, le=600)


class CapabilityOut(Wire):
    provider: str
    model: str
    mode: Mode
    enabled: bool
    capabilities: list[str]
    rate_version: str
    max_units: int
    requires_secret: bool = False


class QuoteOut(Wire):
    id: UUID
    request: ProviderRequest
    mode: Mode
    rate_version: str
    estimate_low_usd: Money
    estimate_high_usd: Money
    expires_at: datetime
    month_utc: date


class CostOut(Wire):
    mode: Mode
    reserved_usd: Money
    held_usd: Money
    actual_usd: Money | None
    state: ReservationState


class Receipt(Wire):
    state: ReceiptState
    receipt_key: str | None = Field(
        default=None, max_length=128, pattern=r"^[a-zA-Z0-9:_-]+$"
    )
    processed: int = Field(default=0, ge=0, strict=True)
    actual_usd: Money | None = None
    error_code: (
        Literal[
            "PROVIDER_RATE_LIMIT",
            "CREDENTIAL_EXPIRED",
            "PROVIDER_FORBIDDEN",
            "PROVIDER_UNAVAILABLE",
        ]
        | None
    ) = None
    retry_after_seconds: int = Field(default=0, ge=0, le=60, strict=True)

    @model_validator(mode="after")
    def coherent(self) -> "Receipt":
        if self.state == ReceiptState.PENDING and (
            self.actual_usd is not None or self.processed != 0
        ):
            raise ValueError("Pending receipt cannot assert cost or results")
        if self.state != ReceiptState.REJECTED and self.error_code is not None:
            raise ValueError("Unexpected rejection code")
        if self.state == ReceiptState.REJECTED and (
            self.actual_usd != Decimal("0") or self.processed != 0
        ):
            raise ValueError("Rejection must confirm no acceptance/charge")
        if (
            self.state in {ReceiptState.SUCCESS, ReceiptState.PARTIAL}
            and self.receipt_key is None
        ):
            raise ValueError("Missing receipt")
        return self


class BudgetInput(Wire):
    monthly_budget_usd: Budget
    operations_stopped: bool = Field(strict=True)


class UsageOut(Wire):
    mode: Mode = Mode.SYNTHETIC
    month_utc: date
    budget_usd: Money
    held_usd: Money
    unknown_held_usd: Money
    known_actual_usd: Money
    actual_usd: Money | None
    complete: bool
    operations_stopped: bool


class LedgerOut(Wire):
    id: UUID
    job_id: UUID
    provider: str
    model: str
    mode: Mode
    month_utc: date
    receipt_key: str | None
    rate_version: str
    state: ReservationState
    actual_usd: Money | None
    units: int


class NoticeOut(Wire):
    id: UUID
    scope_kind: Literal["workspace", "project"]
    threshold: int
    mode: Mode
    month_utc: date
    created_at: datetime
