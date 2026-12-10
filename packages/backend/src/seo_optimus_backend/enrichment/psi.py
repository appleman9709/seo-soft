"""Typed PSI read adapter and strict lab/field parser. No live adapter is registered."""

import json
import math
from collections.abc import Mapping
from typing import Protocol

from seo_optimus_backend.crawl.extract import invalid_constant
from seo_optimus_backend.crawl.urls import normalize
from seo_optimus_backend.safe_fetch import FetchError


class EnrichError(Exception):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class PSIAdapter(Protocol):
    async def measure(self, url: str, strategy: str) -> bytes: ...


def obj(value: object) -> Mapping[str, object]:
    return value if isinstance(value, dict) else {}


def number(value: object, maximum: float | None = None) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        result = float(value)
    except OverflowError:
        return None
    return (
        result
        if math.isfinite(result)
        and result >= 0
        and (maximum is None or result <= maximum)
        else None
    )


def parse(body: bytes, url: str, strategy: str) -> tuple[dict[str, object], str | None]:
    if len(body) > 2 * 1024 * 1024:
        raise EnrichError("PSI_BYTE_LIMIT")
    try:
        value = json.loads(body, parse_constant=invalid_constant)
        payload = obj(value)
        lighthouse = obj(payload.get("lighthouseResult"))
        if normalize(str(payload.get("id"))) != normalize(url):
            raise ValueError
        if lighthouse and normalize(str(lighthouse.get("finalUrl"))) != normalize(url):
            raise ValueError
    except (ValueError, TypeError, UnicodeError, RecursionError, FetchError):
        raise EnrichError("PSI_INVALID_RESPONSE") from None
    settings = obj(lighthouse.get("configSettings"))
    form = settings.get("formFactor", settings.get("emulatedFormFactor"))
    if lighthouse and form != strategy:
        raise EnrichError("PSI_STRATEGY_MISMATCH")
    audits = obj(lighthouse.get("audits"))
    lab: dict[str, object] = {}
    for name, key, unit in (
        ("lcp_ms", "largest-contentful-paint", "millisecond"),
        ("fcp_ms", "first-contentful-paint", "millisecond"),
        ("tbt_ms", "total-blocking-time", "millisecond"),
        ("cls", "cumulative-layout-shift", "unitless"),
    ):
        audit = obj(audits.get(key))
        lab[name] = (
            number(audit.get("numericValue"))
            if audit.get("numericUnit") == unit
            and audit.get("scoreDisplayMode")
            not in {"error", "notApplicable", "not_applicable"}
            else None
        )
    score = obj(obj(lighthouse.get("categories")).get("performance")).get("score")
    lab["performance_score"] = number(score, 1)
    error = None
    runtime_error = obj(lighthouse.get("runtimeError")).get("code")
    if runtime_error and runtime_error != "NO_ERROR":
        error = "PSI_RUNTIME_ERROR"
    elif not lighthouse or any(v is None for v in lab.values()):
        error = "PSI_MISSING_LAB"
    return {
        "source": "synthetic",
        "sampled": True,
        "strategy": strategy,
        "lighthouse_version": lighthouse.get("lighthouseVersion"),
        "fetch_time": lighthouse.get("fetchTime"),
        "lab": lab,
        "url_field": payload.get("loadingExperience") or None,
        "origin_field": payload.get("originLoadingExperience") or None,
        "field_status": "available"
        if obj(payload.get("loadingExperience")).get("metrics")
        else "missing",
        "site_wide_cwv": None,
    }, error


class SyntheticPSI:
    """Closed synthetic data, not a real Google observation, quota or rate card."""

    async def measure(self, url: str, strategy: str) -> bytes:
        return json.dumps(
            {
                "id": url,
                "lighthouseResult": {
                    "finalUrl": url,
                    "lighthouseVersion": "synthetic-t07-v1",
                    "fetchTime": "2026-12-10T00:00:00Z",
                    "configSettings": {"formFactor": strategy},
                    "categories": {"performance": {"score": 0.8}},
                    "audits": {
                        key: {"numericValue": value, "numericUnit": unit}
                        for key, value, unit in (
                            ("largest-contentful-paint", 2400, "millisecond"),
                            ("first-contentful-paint", 1200, "millisecond"),
                            ("total-blocking-time", 100, "millisecond"),
                            ("cumulative-layout-shift", 0.08, "unitless"),
                        )
                    },
                },
            }
        ).encode()
