"""Golden, synthetic GSC comparisons; no network or provider assumptions."""

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest

from seo_optimus_backend.gsc.metrics import Aggregate, Comparison, MetricsQuery, compare

OLD = date(2026, 2, 1)
NEW = date(2026, 2, 2)


def row(
    clicks: int, impressions: int, position: str | None = "4", *, final: bool = True
) -> Aggregate:
    weight = None if position is None else Decimal(position) * impressions
    return Aggregate(clicks, impressions, weight, final)


def comparison(previous: Aggregate, current: Aggregate) -> Comparison:
    params = MetricsQuery.model_validate(
        dict(integration_id=uuid4(), grain="total", start=NEW, end=NEW)
    )
    return compare(params, {OLD: previous, NEW: current}, fixture=True)


def test_boundary_changes_and_inverse_position() -> None:
    result = comparison(row(100, 1000, "5.1"), row(70, 1000, "2.1"))
    check = result.anomalies
    assert check.status == "evaluated" and check.rule_version == "gsc-change-v1"
    assert not check.skipped
    assert [
        (s.metric, s.previous, s.current, s.change, s.threshold, s.impact)
        for s in check.signals
    ] == [
        ("clicks", 100, 70, -30, 30, "declined"),
        ("ctr", 0.1, 0.07, -0.03, 0.02, "declined"),
        ("position", 5.1, 2.1, -3, 3, "improved"),
    ]
    # A 2 percentage point change is inclusive, even at a float boundary.
    exact = comparison(row(7, 100), row(9, 100, "7")).anomalies
    assert [(s.metric, s.impact) for s in exact.signals] == [
        ("ctr", "improved"),
        ("position", "declined"),
    ]


def test_small_changes_and_integer_thresholds() -> None:
    check = comparison(row(21, 200), row(22, 201)).anomalies
    assert check.status == "evaluated" and not check.signals and not check.skipped
    assert [
        s.metric for s in comparison(row(31, 200), row(40, 200)).anomalies.signals
    ] == ["ctr"]
    assert (
        comparison(row(31, 200), row(41, 200)).anomalies.signals[0].metric == "clicks"
    )
    assert not comparison(row(101, 10000), row(131, 10000)).anomalies.signals
    assert (
        comparison(row(101, 10000), row(132, 10000)).anomalies.signals[0].threshold
        == 31
    )
    assert not comparison(row(1, 100), row(1, 199)).anomalies.signals
    assert (
        comparison(row(1, 100), row(1, 200)).anomalies.signals[0].metric
        == "impressions"
    )


def test_zero_current_is_not_missing_and_zero_baseline_is_not_infinity() -> None:
    check = comparison(row(20, 200), row(0, 0, None)).anomalies
    assert [s.metric for s in check.signals] == ["clicks", "impressions"]
    assert check.skipped == ["ctr", "position"]
    check = comparison(row(0, 200), row(25, 200, None)).anomalies
    assert check.skipped == ["clicks", "position"]
    assert [s.metric for s in check.signals] == ["ctr"]
    assert comparison(row(1, 99), row(100, 10000)).anomalies.status == "low_volume"


@pytest.mark.parametrize("bad", [OLD, NEW])
@pytest.mark.parametrize("provisional", [False, True])
def test_nonfinal_periods_cannot_trigger(bad: date, provisional: bool) -> None:
    params = MetricsQuery.model_validate(
        dict(integration_id=uuid4(), grain="total", start=NEW, end=NEW)
    )
    days = {OLD: row(500, 1000), NEW: row(1, 100)}
    if provisional:
        days[bad] = row(100, 1000, final=False)
    else:
        del days[bad]
    check = compare(params, days, fixture=False).anomalies
    assert check.status == "incomplete" and not check.signals


def test_overlap_does_not_infer_a_trend() -> None:
    params = MetricsQuery.model_validate(
        dict(
            integration_id=uuid4(),
            grain="query",
            start=NEW,
            end=NEW,
            compare_start=NEW,
            compare_end=NEW,
        )
    )
    check = compare(params, {NEW: row(1, 1000)}, fixture=False).anomalies
    assert check.status == "invalid_order" and not check.signals
