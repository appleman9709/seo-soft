"""Versioned descriptive change flags, not statistical or causal estimates."""

from datetime import date
from decimal import Decimal
from fractions import Fraction
from typing import TYPE_CHECKING, Literal

from seo_optimus_backend.identity.schemas import Wire

if TYPE_CHECKING:
    from seo_optimus_backend.gsc.metrics import Values

Metric = Literal["clicks", "impressions", "ctr", "position"]
MIN_IMPRESSIONS = 100
COUNT_PERCENT = 30
CTR_POINTS = 2
POSITION_CHANGE = 3


class Anomaly(Wire):
    metric: Metric
    previous: int | float
    current: int | float
    change: int | float
    threshold: int | float
    impact: Literal["improved", "declined"]


class AnomalyCheck(Wire):
    rule_version: Literal["gsc-change-v1"] = "gsc-change-v1"
    status: Literal["incomplete", "invalid_order", "low_volume", "evaluated"]
    min_impressions: int = MIN_IMPRESSIONS
    skipped: list[Metric]
    signals: list[Anomaly]


def detect(
    current: "Values",
    previous: "Values",
    *,
    complete: bool,
    start: date,
    compare_end: date,
) -> AnomalyCheck:
    """Both callers use the same validated equal periods, grain and filters."""
    signals: list[Anomaly] = []
    skipped: list[Metric] = []
    all_metrics: list[Metric] = ["clicks", "impressions", "ctr", "position"]
    if not complete:
        return AnomalyCheck(status="incomplete", skipped=all_metrics, signals=[])
    if compare_end >= start:
        return AnomalyCheck(status="invalid_order", skipped=all_metrics, signals=[])
    old_impressions, new_impressions = previous.impressions, current.impressions
    if old_impressions is None or new_impressions is None:
        return AnomalyCheck(status="incomplete", skipped=all_metrics, signals=[])
    if old_impressions < MIN_IMPRESSIONS:
        return AnomalyCheck(status="low_volume", skipped=all_metrics, signals=[])

    def flag(
        metric: Metric,
        old: int | float,
        new: int | float,
        change: int | float,
        threshold: int | float,
    ) -> None:
        if abs(change) < threshold:
            return
        better = change < 0 if metric == "position" else change > 0
        signals.append(
            Anomaly(
                metric=metric,
                previous=old,
                current=new,
                change=change,
                threshold=threshold,
                impact="improved" if better else "declined",
            )
        )

    def count(metric: Metric, old: int | None, new: int | None, floor: int) -> None:
        if not old or new is None:
            skipped.append(metric)
            return
        # Round the relative threshold up to a whole click/impression.
        threshold = max(floor, (COUNT_PERCENT * old + 99) // 100)
        flag(metric, old, new, new - old, threshold)

    count("clicks", previous.clicks, current.clicks, 10)
    count("impressions", old_impressions, new_impressions, 100)
    # A drop to zero is meaningful for counts, but not for CTR or rank.
    if (
        new_impressions >= MIN_IMPRESSIONS
        and previous.clicks is not None
        and current.clicks is not None
        and previous.ctr is not None
        and current.ctr is not None
    ):
        change = Fraction(current.clicks, new_impressions) - Fraction(
            previous.clicks, old_impressions
        )
        flag("ctr", previous.ctr, current.ctr, float(change), CTR_POINTS / 100)
    else:
        skipped.append("ctr")
    if (
        new_impressions >= MIN_IMPRESSIONS
        and current.position is not None
        and previous.position is not None
    ):
        shift = Decimal(str(current.position)) - Decimal(str(previous.position))
        flag(
            "position",
            previous.position,
            current.position,
            float(shift),
            POSITION_CHANGE,
        )
    else:
        skipped.append("position")
    return AnomalyCheck(status="evaluated", skipped=skipped, signals=signals)
