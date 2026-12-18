"""Daily comparison of one stored Search Analytics grain. No provider traffic."""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal, Self
from uuid import UUID

from pydantic import Field, model_validator
from sqlalchemy import and_, func, or_, select
from sqlalchemy.sql.elements import ColumnElement

from seo_optimus_backend.gsc.anomalies import AnomalyCheck, detect
from seo_optimus_backend.gsc.importer import Grain
from seo_optimus_backend.gsc.models import Daily, GrantDaily
from seo_optimus_backend.identity.repository import AccessError, Repository
from seo_optimus_backend.identity.schemas import Permission, Wire

MAX_DAYS = 93


class MetricsQuery(Wire):
    integration_id: UUID
    grain: Grain
    search_type: Literal["web"] = "web"
    start: date
    end: date
    compare_start: date | None = None
    compare_end: date | None = None
    page: str | None = Field(None, min_length=1, max_length=8192)
    query: str | None = Field(None, min_length=1, max_length=2048)
    country: str | None = Field(None, pattern="^[a-z]{3}$")
    device: Literal["DESKTOP", "MOBILE", "TABLET"] | None = None

    @property
    def filters(self) -> dict[str, str]:
        return {
            key: value
            for key in ("page", "query", "country", "device")
            if (value := getattr(self, key)) is not None
        }

    @model_validator(mode="after")
    def validate_scope(self) -> Self:
        days = (self.end - self.start).days + 1
        if not 1 <= days <= MAX_DAYS or not self.filters.keys() <= set(
            self.grain.dimensions
        ):
            raise ValueError("Unsupported period or grain filter")
        if self.compare_start is None and self.compare_end is None:
            if self.start.toordinal() <= days:
                raise ValueError("Previous period outside date range")
            self.compare_start = self.start - timedelta(days=days)
            self.compare_end = self.start - timedelta(days=1)
        if (
            self.compare_start is None
            or self.compare_end is None
            or (self.compare_end - self.compare_start).days + 1 != days
        ):
            raise ValueError("Expected two equal periods")
        return self


class Values(Wire):
    clicks: int | None = None
    impressions: int | None = None
    ctr: float | None = None
    position: float | None = None


class Point(Values):
    date: date
    status: Literal["final", "provisional", "missing"]


class Coverage(Wire):
    latest_final_date: date | None
    partial_dates: list[date]
    missing_dates: list[date]
    limitations: list[str]


class Period(Wire):
    start: date
    end: date
    series: list[Point]
    totals: Values
    coverage: Coverage


class Comparison(Period):
    integration_id: UUID
    grain: Grain
    search_type: Literal["web"]
    filters: dict[str, str]
    source: Literal["google_search_console", "fixture"]
    previous: Period
    delta: Values
    anomalies: AnomalyCheck


@dataclass(frozen=True)
class Aggregate:
    clicks: int
    impressions: int
    weight: Decimal | None
    final: bool

    def values(self) -> Values:
        return Values(
            clicks=self.clicks,
            impressions=self.impressions,
            ctr=self.clicks / self.impressions if self.impressions else None,
            position=float(self.weight / self.impressions)
            if self.impressions and self.weight is not None
            else None,
        )


def period(start: date, end: date, days: dict[date, Aggregate], grain: Grain) -> Period:
    series = []
    missing = []
    partial = []
    latest = None
    clicks = impressions = 0
    weight = Decimal(0)
    unknown = False
    for offset in range((end - start).days + 1):
        day = start + timedelta(days=offset)
        row = days.get(day)
        if row is None:
            missing.append(day)
            series.append(Point(date=day, status="missing"))
            continue
        series.append(
            Point(
                date=day,
                status="final" if row.final else "provisional",
                **row.values().model_dump(),
            )
        )
        if not row.final:
            partial.append(day)
            continue
        latest = day
        clicks += row.clicks
        impressions += row.impressions
        if row.weight is not None:
            weight += row.weight
        elif row.impressions:
            unknown = True
    # Never compare an incomplete subtotal with a full period.
    totals = (
        Values()
        if missing or partial
        else Aggregate(clicks, impressions, None if unknown else weight, True).values()
    )
    limitations = ["saved_snapshot"]
    if grain != Grain.TOTAL:
        limitations.append("top_rows_only")
    if unknown:
        limitations.append("position_unavailable")
    return Period(
        start=start,
        end=end,
        series=series,
        totals=totals,
        coverage=Coverage(
            latest_final_date=latest,
            missing_dates=missing,
            partial_dates=partial,
            limitations=limitations,
        ),
    )


def difference(current: Values, previous: Values) -> Values:
    delta = Values()
    for field in Values.model_fields:
        new, old = getattr(current, field), getattr(previous, field)
        if new is not None and old is not None:
            setattr(delta, field, new - old)
    return delta


def compare(
    params: MetricsQuery, days: dict[date, Aggregate], *, fixture: bool
) -> Comparison:
    assert params.compare_start and params.compare_end
    current = period(params.start, params.end, days, params.grain)
    previous = period(params.compare_start, params.compare_end, days, params.grain)
    delta = difference(current.totals, previous.totals)
    return Comparison(
        **current.model_dump(),
        integration_id=params.integration_id,
        search_type=params.search_type,
        grain=params.grain,
        filters=params.filters,
        source="fixture" if fixture else "google_search_console",
        previous=previous,
        delta=delta,
        anomalies=detect(
            current.totals,
            previous.totals,
            complete=all(
                not p.coverage.partial_dates and not p.coverage.missing_dates
                for p in (current, previous)
            ),
            start=params.start,
            compare_end=params.compare_end,
        ),
    )


def fact_scope(
    repo: Repository, project: UUID, params: MetricsQuery, *, fixture: bool
) -> tuple[type[Daily] | type[GrantDaily], ColumnElement[bool]]:
    repo.project(project, Permission.ADMIN if fixture else Permission.READ)
    model = Daily if fixture else GrantDaily
    scope = (model.project_id == project, model.integration_id == params.integration_id)
    if repo.session.scalar(select(model.id).where(*scope).limit(1)) is None:
        raise AccessError()
    return model, and_(
        *scope,
        model.search_type == params.search_type,
        model.grain == params.grain,
        or_(
            model.day.between(params.start, params.end),
            model.day.between(params.compare_start, params.compare_end),
        ),
        *(
            model.dimensions[key].astext == value
            for key, value in params.filters.items()
        ),
    )


def metrics(
    repo: Repository, project: UUID, params: MetricsQuery, *, fixture: bool
) -> Comparison:
    model, condition = fact_scope(repo, project, params, fixture=fixture)
    stmt = (
        select(
            model.day,
            func.sum(model.clicks),
            func.sum(model.impressions),
            func.sum(model.position_weighted_sum),
            func.bool_and(model.is_final),
            func.bool_or(
                and_(model.impressions > 0, model.position_weighted_sum.is_(None))
            ),
        )
        .where(condition)
        .group_by(model.day)
    )
    days = {
        day: Aggregate(
            int(clicks), int(impressions), None if unknown else weight, final
        )
        for day, clicks, impressions, weight, final, unknown in repo.session.execute(
            stmt
        )
    }
    return compare(params, days, fixture=fixture)
