"""Deterministic, versioned heuristics; sampling never claims site-wide coverage."""

import re
from urllib.parse import urlsplit

from seo_optimus_backend.crawl.urls import digest


def template(url: str) -> str:
    parsed = urlsplit(url)
    path = "/".join(
        ":id" if re.fullmatch(r"\d+|[0-9a-fA-F-]{16,}", part) else part
        for part in parsed.path.split("/")
    )
    # Query values/order are deliberately not treated as separate templates.
    return "t07-v1:" + digest(parsed.scheme + "://" + parsed.netloc + path)


def render_reason(observations: dict[str, object]) -> str | None:
    scripts, words = observations.get("script_count"), observations.get("word_count")
    if isinstance(scripts, int) and scripts > 0:
        return "scripts_present"
    if isinstance(words, int) and words < 30:
        return "sparse_raw_content"
    if words is None:
        return "raw_content_unknown"
    return None


def difference(
    raw: dict[str, object], rendered: dict[str, object]
) -> dict[str, object]:
    fields = (
        "title",
        "description",
        "canonicals",
        "robots",
        "robots_google",
        "hreflang",
        "headings",
        "jsonld",
        "word_count",
        "text_hash",
    )
    return {
        field: {"raw": raw.get(field), "rendered": rendered.get(field)}
        for field in fields
        if raw.get(field) != rendered.get(field)
    }
