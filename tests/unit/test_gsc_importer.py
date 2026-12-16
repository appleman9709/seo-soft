import asyncio
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest

from seo_optimus_backend.gsc.importer import Day, Grain, ProviderError, fetch_day


def scope(grain: Grain = Grain.QUERY) -> Day:
    return Day(
        project_id=uuid4(), integration_id=uuid4(), day=date(2026, 12, 10), grain=grain
    )


def test_pagination_and_lag() -> None:
    offsets = []

    async def query(body: dict[str, object]) -> object:
        assert body["dimensions"] == ["date", "query", "page"]
        offsets.append(body["startRow"])
        return {
            "responseAggregationType": "byPage",
            "metadata": {"first_incomplete_date": "2026-12-10"},
            "rows": [
                {
                    "keys": ["2026-12-10", "synthetic", "https://example.com/"],
                    "clicks": 1,
                    "impressions": 3,
                    "position": 2.5,
                }
            ]
            if body["startRow"] == 0
            else [],
        }

    result = asyncio.run(fetch_day(scope(Grain.QUERY_PAGE), query, page_size=1))
    assert offsets == [0, 1] and result.status == "provisional"
    assert result.rows[0].weighted_position == Decimal("7.5")


@pytest.mark.parametrize(
    ("error", "status"),
    [(401, "reconnect"), (429, "limited"), (503, "partial"), (None, "partial")],
)
def test_failed_or_repeated_page_is_not_published(
    error: int | None, status: str
) -> None:
    async def query(body: dict[str, object]) -> object:
        if body["startRow"] and error:
            raise ProviderError(error)
        return {
            "responseAggregationType": "byProperty",
            "rows": [
                {"keys": ["2026-12-10", "fixture"], "clicks": 0, "impressions": 1}
            ],
        }

    result = asyncio.run(fetch_day(scope(), query, page_size=1))
    assert result.status == status and not result.rows


def test_total_missing_is_not_zero() -> None:
    async def query(body: dict[str, object]) -> object:
        assert body["dimensions"] == ["date"]
        return {"responseAggregationType": "byProperty", "rows": rows}

    rows: list[dict[str, object]] = []
    day = scope(Grain.TOTAL)
    assert asyncio.run(fetch_day(day, query)).status == "missing"
    rows.append({"keys": ["2026-12-10"], "clicks": 0})
    assert asyncio.run(fetch_day(day, query)).status == "invalid"
    rows[0]["impressions"] = 0
    result = asyncio.run(fetch_day(day, query))
    assert result.status == "final" and result.rows[0].weighted_position is None
    assert result.rows[0].keys == ()
    rows[0]["keys"] = ["2026-12-11"]
    assert asyncio.run(fetch_day(day, query)).status == "invalid"


def test_google_query_is_fixed_origin_and_encoded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unittest.mock import Mock

    from pydantic import SecretStr

    from seo_optimus_backend.gsc import analytics
    from seo_optimus_backend.gsc.importer import Row

    factory = Mock()
    monkeypatch.setattr(analytics, "HTTPSConnection", factory)
    response = factory.return_value.getresponse.return_value
    response.status = 302
    with pytest.raises(ProviderError):
        analytics.google_query(SecretStr("synthetic"), "https://example.com/", {})
    factory.assert_called_once_with("www.googleapis.com", timeout=10)
    assert factory.return_value.request.call_args.args == (
        "POST",
        "/webmasters/v3/sites/https%3A%2F%2Fexample.com%2F/searchAnalytics/query",
    )
    response.read.assert_not_called()
    assert Row.model_validate({"clicks": 1.0, "impressions": 3.0}).clicks == 1
    with pytest.raises(ValueError):
        Row.model_validate({"clicks": 1.5, "impressions": 3.0})
