"""Keyset-paged GSC dimension reports from a single scoped snapshot."""

import hashlib
import json
from datetime import date
from decimal import Decimal
from typing import Literal, Self
from uuid import UUID

from pydantic import Field, model_validator
from sqlalchemy import and_, distinct, func, or_, select
from sqlalchemy.sql.elements import ColumnElement

from seo_optimus_backend.gsc.anomalies import AnomalyCheck, detect
from seo_optimus_backend.gsc.importer import Grain
from seo_optimus_backend.gsc.metrics import (
    Aggregate,
    MetricsQuery,
    Values,
    difference,
    fact_scope,
)
from seo_optimus_backend.identity.repository import AccessError, Repository
from seo_optimus_backend.identity.schemas import Wire


class ReportQuery(MetricsQuery):
    group_by: Literal["query", "page"]
    limit: int = Field(default=50, ge=1, le=200)
    cursor: str | None = Field(
        None, pattern=r"^(-1|[0-9]{1,30})\.[0-9a-f]{64}\.[0-9a-f]{64}$"
    )

    @model_validator(mode="after")
    def check_dimension(self) -> Self:
        if self.group_by not in self.grain.dimensions:
            raise ValueError("Dimension not available for this grain")
        return self

    def marker(self, project: UUID, fixture: bool, score: int, tie: str) -> str:
        scope = self.model_dump(mode="json", exclude={"cursor", "limit"})
        raw = json.dumps(
            [str(project), fixture, scope, score, tie], sort_keys=True
        ).encode()
        return f"{score}.{tie}.{hashlib.sha256(raw).hexdigest()}"


class ReportPeriod(Wire):
    observed: Values
    observed_days: int
    provisional_days: int
    status: Literal["missing", "incomplete", "final"]


class ReportItem(Wire):
    label: str
    current: ReportPeriod
    previous: ReportPeriod
    delta: Values
    anomalies: AnomalyCheck


class ReportPage(Wire):
    integration_id: UUID
    source: Literal["fixture", "google_search_console"]
    grain: Grain
    search_type: Literal["web"]
    group_by: Literal["query", "page"]
    filters: dict[str, str]
    start: date
    end: date
    compare_start: date
    compare_end: date
    limitations: list[str]
    items: list[ReportItem]
    next_cursor: str | None


def summarize(
    expected: int,
    days: int,
    partial: int,
    clicks: Decimal | None,
    impressions: Decimal | None,
    weight: Decimal | None,
    unknown: bool | None,
) -> ReportPeriod:
    if not days:
        return ReportPeriod(
            observed=Values(), observed_days=0, provisional_days=0, status="missing"
        )
    assert clicks is not None and impressions is not None
    complete = days == expected and not partial
    values = Aggregate(
        int(clicks), int(impressions), None if unknown else weight, complete
    ).values()
    return ReportPeriod(
        observed=values,
        observed_days=days,
        provisional_days=partial,
        status="final" if complete else "incomplete",
    )


def report(
    repo: Repository, project: UUID, params: ReportQuery, *, fixture: bool
) -> ReportPage:
    model, scope = fact_scope(repo, project, params, fixture=fixture)
    assert params.compare_start and params.compare_end
    label = model.dimensions[params.group_by].astext
    now = model.day.between(params.start, params.end)
    before = model.day.between(params.compare_start, params.compare_end)

    def columns(
        window: ColumnElement[bool],
    ) -> list[ColumnElement[int] | ColumnElement[Decimal | None] | ColumnElement[bool]]:
        return [
            func.count(distinct(model.day)).filter(window),
            func.count(distinct(model.day)).filter(window, model.is_final.is_(False)),
            func.sum(model.clicks).filter(window),
            func.sum(model.impressions).filter(window),
            func.sum(model.position_weighted_sum).filter(window),
            func.bool_or(
                and_(model.impressions > 0, model.position_weighted_sum.is_(None))
            ).filter(window),
        ]

    # -1 sorts previous-only rows after observed zeroes, never a metric.
    score = func.coalesce(func.sum(model.clicks).filter(now), -1)
    tie = func.min(model.dimension_key)
    stmt = (
        select(label, score, tie, *columns(now), *columns(before))
        .where(scope, label.is_not(None))
        .group_by(label)
    )
    if params.cursor:
        raw, key, _ = params.cursor.split(".")
        last = int(raw)
        if params.cursor != params.marker(project, fixture, last, key):
            raise AccessError("GSC_CURSOR_INVALID", 422)
        stmt = stmt.having(or_(score < last, and_(score == last, tie > key)))
    rows = repo.session.execute(
        stmt.order_by(score.desc(), tie).limit(params.limit + 1)
    ).all()
    expected = (params.end - params.start).days + 1
    items = []
    for row in rows[: params.limit]:
        current = summarize(expected, *row[3:9])
        previous = summarize(expected, *row[9:15])
        complete = current.status == previous.status == "final"
        delta = (
            difference(current.observed, previous.observed) if complete else Values()
        )
        items.append(
            ReportItem(
                label=row[0],
                current=current,
                previous=previous,
                delta=delta,
                anomalies=detect(
                    current.observed,
                    previous.observed,
                    complete=complete,
                    start=params.start,
                    compare_end=params.compare_end,
                ),
            )
        )
    cursor = None
    if len(rows) > params.limit:
        last_row = rows[params.limit - 1]
        cursor = params.marker(project, fixture, int(last_row[1]), last_row[2])
    return ReportPage(
        integration_id=params.integration_id,
        source="fixture" if fixture else "google_search_console",
        grain=params.grain,
        search_type=params.search_type,
        filters=params.filters,
        group_by=params.group_by,
        start=params.start,
        end=params.end,
        compare_start=params.compare_start,
        compare_end=params.compare_end,
        limitations=["saved_snapshot", "top_rows_only"],
        items=items,
        next_cursor=cursor,
    )
