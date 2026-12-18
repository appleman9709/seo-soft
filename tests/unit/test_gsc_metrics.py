from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from seo_optimus_backend.gsc.metrics import Aggregate, MetricsQuery, compare

PARAMS = {
    "integration_id": str(uuid4()),
    "grain": "total",
    "start": "2026-03-01",
    "end": "2026-03-02",
}


def test_weighted_totals_and_equal_periods() -> None:
    params = MetricsQuery.model_validate(PARAMS)
    report = compare(
        params,
        {
            date(2026, 2, 27): Aggregate(1, 10, Decimal(40), True),
            date(2026, 2, 28): Aggregate(0, 0, None, True),
            date(2026, 3, 1): Aggregate(5, 10, Decimal(20), True),
            date(2026, 3, 2): Aggregate(9, 90, Decimal(900), True),
        },
        fixture=True,
    )
    assert report.previous.start == date(2026, 2, 27)
    assert report.previous.end == date(2026, 2, 28)
    assert report.totals.ctr == 0.14 and report.totals.position == 9.2
    assert report.previous.totals.position == 4
    assert report.delta.clicks == 13 and report.delta.impressions == 90
    assert report.delta.ctr == pytest.approx(0.04)
    assert report.delta.position == pytest.approx(5.2)
    zero = report.previous.series[1]
    assert zero.impressions == zero.clicks == 0 and zero.position is zero.ctr is None


def test_coverage_and_unknown_position_are_not_zero() -> None:
    params = MetricsQuery.model_validate(
        {**PARAMS, "compare_start": "2025-03-01", "compare_end": "2025-03-02"}
    )
    report = compare(
        params,
        {
            date(2025, 3, 1): Aggregate(1, 5, Decimal(15), True),
            date(2025, 3, 2): Aggregate(0, 2, None, True),
            date(2026, 3, 2): Aggregate(1, 4, Decimal(4), False),
        },
        fixture=False,
    )
    assert [p.status for p in report.series] == ["missing", "provisional"]
    assert report.series[0].clicks is None and report.series[1].ctr == 0.25
    assert report.coverage.missing_dates == [params.start]
    assert report.coverage.partial_dates == [params.end]
    assert report.coverage.latest_final_date is None
    assert report.previous.totals.impressions == 7
    assert report.previous.totals.position is None
    assert report.previous.totals.ctr == pytest.approx(1 / 7)
    assert all(value is None for value in report.totals.model_dump().values())
    assert all(value is None for value in report.delta.model_dump().values())


@pytest.mark.parametrize(
    "invalid",
    [
        {"start": "2026-03-03"},
        {"end": "2026-06-02"},
        {"compare_start": "2026-02-01"},
        {"compare_start": "2026-02-01", "compare_end": "2026-02-03"},
        {"country": "kaz"},
        {"grain": "query", "page": "https://example.com/"},
        {"search_type": "news"},
        {"start": "0001-01-01", "end": "0001-01-01"},
    ],
)
def test_invalid_metrics_scope(invalid: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        MetricsQuery.model_validate({**PARAMS, **invalid})
