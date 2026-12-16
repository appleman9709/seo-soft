"""One Search Analytics day. No credentials or network transport in this layer."""

from collections.abc import Awaitable, Callable
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from seo_optimus_backend.identity.schemas import Wire


class Grain(StrEnum):
    TOTAL = "total"
    PAGE = "page"
    QUERY = "query"
    QUERY_PAGE = "query_page"
    QUERY_PAGE_COUNTRY_DEVICE = "query_page_country_device"

    @property
    def dimensions(self) -> list[str]:
        return [] if self == Grain.TOTAL else self.value.split("_")


class Day(Wire, frozen=True):
    project_id: UUID
    integration_id: UUID
    day: date
    grain: Grain
    search_type: Literal["web"] = "web"


class Row(BaseModel, frozen=True, hide_input_in_errors=True):
    keys: tuple[str, ...] = ()
    clicks: int = Field(ge=0, le=2**63 - 1, strict=True)
    impressions: int = Field(ge=0, le=2**63 - 1, strict=True)
    position: Decimal | None = Field(default=None, ge=0, allow_inf_nan=False)

    @field_validator("clicks", "impressions", mode="before")
    @classmethod
    def integral_count(cls, value: object) -> object:
        # Google represents counts as doubles. Never round fractional metrics.
        if isinstance(value, float) and value.is_integer() and abs(value) < 2**53:
            return int(value)
        return value

    @property
    def weighted_position(self) -> Decimal | None:
        if not self.impressions or self.position is None:
            return None
        return self.position * self.impressions


class Metadata(BaseModel):
    first_incomplete_date: date | None = None


class Page(BaseModel, hide_input_in_errors=True):
    rows: list[Row] = Field(default_factory=list)
    metadata: Metadata | None = None
    responseAggregationType: Literal["byPage", "byProperty"]


class Outcome(Wire):
    scope: Day
    rows: list[Row]
    status: Literal[
        "final", "provisional", "missing", "partial", "reconnect", "limited", "invalid"
    ]
    top_rows_only: bool = True


class ProviderError(Exception):
    def __init__(self, status: int):
        self.status = status
        super().__init__("GSC_REQUEST_FAILED")


async def fetch_day(
    scope: Day,
    query: Callable[[dict[str, object]], Awaitable[object]],
    *,
    page_size: int = 200,
    max_pages: int = 100,
) -> Outcome:
    """Read a bounded snapshot. Never publish a prefix as a replacement day."""
    if not 1 <= page_size <= 200 or not 1 <= max_pages <= 100:
        raise ValueError("GSC_LIMIT_INVALID")
    grain = scope.grain
    aggregation = "byPage" if "page" in grain.dimensions else "byProperty"
    rows: dict[tuple[str, ...], Row] = {}
    provisional = False
    for index in range(max_pages):
        request: dict[str, object] = {
            "startDate": scope.day.isoformat(),
            "endDate": scope.day.isoformat(),
            "type": scope.search_type,
            "dimensions": ["date", *grain.dimensions],
            "aggregationType": aggregation,
            "dataState": "all",
            "rowLimit": page_size,
            "startRow": index * page_size,
        }
        try:
            page = Page.model_validate(await query(request))
        except ProviderError as exc:
            if exc.status == 401:
                return Outcome(scope=scope, rows=[], status="reconnect")
            if exc.status == 429:
                return Outcome(scope=scope, rows=[], status="limited")
            return Outcome(scope=scope, rows=[], status="partial")
        except ValidationError:
            return Outcome(scope=scope, rows=[], status="invalid")
        if page.responseAggregationType != aggregation or len(page.rows) > page_size:
            return Outcome(scope=scope, rows=[], status="invalid")
        if page.metadata and page.metadata.first_incomplete_date:
            provisional |= scope.day >= page.metadata.first_incomplete_date
        for row in page.rows:
            if (
                len(row.keys) != 1 + len(grain.dimensions)
                or not all(row.keys)
                or row.keys[0] != scope.day.isoformat()
            ):
                return Outcome(scope=scope, rows=[], status="invalid")
            row = row.model_copy(update={"keys": row.keys[1:]})
            if row.keys in rows:
                return Outcome(scope=scope, rows=[], status="partial")
            rows[row.keys] = row
        if len(page.rows) < page_size:
            if not rows:
                return Outcome(scope=scope, rows=[], status="missing")
            return Outcome(
                scope=scope,
                rows=list(rows.values()),
                status="provisional" if provisional else "final",
            )
    return Outcome(scope=scope, rows=[], status="partial")


class SyncRange(Wire):
    schema_version: Literal[1] = 1
    integration_id: UUID
    start_date: date
    end_date: date
    grains: list[Grain] = Field(min_length=1, max_length=5)
    deadline_at: None = None

    @model_validator(mode="after")
    def bounds(self) -> Self:
        if not 0 <= (self.end_date - self.start_date).days < 31:
            raise ValueError("Expected 1–31 days")
        if len(set(self.grains)) != len(self.grains):
            raise ValueError("Duplicate grain")
        return self

    @property
    def units(self) -> int:
        return ((self.end_date - self.start_date).days + 1) * len(self.grains)


class SyncInput(SyncRange):
    type: Literal["gsc.fixture.sync"] = "gsc.fixture.sync"
    synthetic: Literal[True] = True


class GrantSyncInput(SyncRange):
    type: Literal["gsc.sync"] = "gsc.sync"
    synthetic: Literal[False] = False
