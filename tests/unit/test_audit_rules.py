"""Golden synthetic evidence, independent expected diagnoses and missing-data cases."""

import math
from dataclasses import replace

import pytest
from pydantic import ValidationError

from seo_optimus_backend.audit.rules import (
    PAGE_RULES,
    RULES,
    Context,
    Target,
    bounded,
    change,
    evaluate,
    noindex,
    priority,
)
from seo_optimus_backend.audit.schemas import AuditInput, Change, Priority, Result
from seo_optimus_backend.crawl.extract import html

URL = "https://example.com/"
GOOD = b"""<html><head><title>Evidence fixture</title>
<meta name="description" content="Explicitly synthetic evidence.">
<link rel="canonical" href="https://example.com/"></head>
<body><h1>One heading</h1><p>This fixture contains sufficient plain text words
to keep JavaScript rendering optional without making any claims about the
actual search index ranking traffic clicks or real people visiting the site.
All values are synthetic observations for deterministic technical checks.
</p></body></html>"""


def context(body: bytes = GOOD, **extra: object) -> Context:
    observations, _ = html(body, "text/html")
    observations["x_robots_tag"] = None
    c = Context(
        URL,
        observations=observations,
        extraction="html",
        duplicates=1,
        root=True,
        source_complete=True,
    )
    for key, value in extra.items():
        setattr(c, key, value)
    return c


@pytest.mark.parametrize(
    ("name", "body", "result", "reason"),
    [
        (
            "html.canonical",
            b'<link rel="canonical" href="/a"><link rel="canonical" href="/b">',
            Result.FAIL,
            "CANONICAL_CONFLICT_OR_INVALID",
        ),
        (
            "html.robots",
            b'<meta name="robots" content="NOINDEX,follow">',
            Result.FAIL,
            "NOINDEX",
        ),
        (
            "page.indexability",
            b'<meta name="googlebot" content="none">',
            Result.FAIL,
            "NOINDEX",
        ),
        (
            "html.robots",
            b'<meta name="seo-optimus" content="noindex">',
            Result.PASS,
            "NO_META_NOINDEX",
        ),
        ("html.title", b"<h1>No title</h1>", Result.FAIL, "FIELD_PRESENT_OR_ABSENT"),
        (
            "html.description",
            b"<title>No description</title>",
            Result.FAIL,
            "FIELD_PRESENT_OR_ABSENT",
        ),
        ("html.h1", b"<h1>A</h1><h1>B</h1>", Result.FAIL, "H1_HEURISTIC"),
        (
            "schema.syntax",
            b'<script type="application/ld+json">{"broken":</script>',
            Result.FAIL,
            "JSONLD_SYNTAX_ONLY",
        ),
        (
            "schema.syntax",
            b'<script type="application/ld+json">{"@type":"UnknownType"}</script>',
            Result.PASS,
            "JSONLD_SYNTAX_ONLY",
        ),
        (
            "schema.syntax",
            b'<script type="application/ld+json">null</script>',
            Result.FAIL,
            "JSONLD_SYNTAX_ONLY",
        ),
        (
            "html.hreflang",
            b'<link rel="alternate" hreflang="not-a-locale" href="/a">',
            Result.FAIL,
            "HREFLANG_INVALID",
        ),
        (
            "html.canonical",
            b'<link rel="canonical" href="https://other.example/a">',
            Result.UNKNOWN,
            "EXTERNAL_CANONICAL_UNVERIFIED",
        ),
    ],
)
def test_golden_html(name: str, body: bytes, result: Result, reason: str) -> None:
    observed = evaluate(name, context(body))
    assert (observed.result, observed.reason) == (result, reason)
    assert observed.observed


def test_good_fixture_has_no_core_unknown_or_fail_and_no_indexing_claim() -> None:
    c = context()
    results = {name: evaluate(name, c) for name in PAGE_RULES}
    assert {
        name for name, v in results.items() if v.result in {Result.FAIL, Result.UNKNOWN}
    } == {"gsc.indexing"}
    assert (
        results["page.indexability"].reason == "TECHNICALLY_ELIGIBLE_NOT_INDEXING_PROOF"
    )
    assert not RULES["gsc.indexing"].required


@pytest.mark.parametrize(
    "name",
    [
        "html.title",
        "html.robots",
        "schema.syntax",
        "html.canonical",
        "page.indexability",
    ],
)
def test_missing_and_limited_html_never_pass(name: str) -> None:
    assert evaluate(name, Context(URL, status=None)).result == Result.UNKNOWN
    c = context()
    c.observations["extraction_limited"] = True
    assert evaluate(name, c).result == Result.UNKNOWN


def test_status_robots_redirects_and_targets_golden() -> None:
    c = context(status=404)
    assert evaluate("http.status", c).result == Result.FAIL
    assert evaluate("html.title", c).result == Result.NA
    blocked = context(status=None, state="blocked", reason="CRAWL_ROBOTS_BLOCKED")
    assert evaluate("robots.access", blocked).result == Result.FAIL
    assert evaluate("page.indexability", blocked).result == Result.UNKNOWN
    c = context(status=301)
    c.observations["location"] = "/a"
    assert evaluate("http.redirect", c).result == Result.UNKNOWN
    c.target = lambda _: Target(404)
    assert evaluate("http.redirect", c).reason == "REDIRECT_TARGET_ERROR"
    c.target = lambda _: Target(301, {"location": URL})
    assert evaluate("http.redirect", c).reason == "REDIRECT_LOOP"
    c.target = lambda _: Target(200)
    assert evaluate("http.redirect", c).result == Result.PASS


@pytest.mark.parametrize(
    ("header", "blocked"),
    [
        (None, False),
        ("noindex", True),
        ("googlebot: none", True),
        ("bingbot: noindex", False),
        ("robots: noindex", False),
        ("bingbot: noindex, nofollow", False),
        ("bingbot: nofollow, googlebot: noindex", True),
        ("max-snippet: 0", False),
        ("noimageindex", False),
    ],
)
def test_header_bot_scoping(header: str | None, blocked: bool) -> None:
    assert noindex(header, header=True) is blocked


def test_partial_graph_canonical_hreflang_and_duplicate() -> None:
    c = context()
    c.observations["canonicals"] = ["/missing"]
    c.target = lambda _: Target(404)
    assert evaluate("html.canonical", c).result == Result.FAIL
    c.observations["hreflang"] = [{"locale": "en", "url": "/en"}]
    c.target = lambda _: Target(200, {"hreflang": [], "extraction_limited": False})
    assert evaluate("html.hreflang", c).reason == "HREFLANG_RETURN_MISSING"
    c.links = ["https://example.com/missing"]
    assert evaluate("links.internal", c).result == Result.PASS
    c.target = lambda _: None
    assert evaluate("links.internal", c).result == Result.UNKNOWN
    c.duplicates = 2
    assert evaluate("content.duplicate", c).result == Result.FAIL
    orphan = replace(c, root=False, sitemap_discovered=True, source_complete=False)
    assert evaluate("links.orphan", orphan).result == Result.UNKNOWN
    orphan.source_complete = True
    assert evaluate("links.orphan", orphan).reason == "SITEMAP_ORPHAN_CANDIDATE"


def test_required_js_and_optional_psi_never_invent_missing_values() -> None:
    c = context(GOOD + b'<script src="/x.js"></script>')
    assert evaluate("js.consistency", c).result == Result.UNKNOWN
    c.js_state = "partial"
    c.js_result = {"diff": {}}
    assert evaluate("js.consistency", c).result == Result.UNKNOWN
    c.js_state = "succeeded"
    assert evaluate("js.consistency", c).result == Result.PASS
    c.js_result = {"diff": {"robots": {"raw": [], "rendered": ["noindex"]}}}
    assert evaluate("js.consistency", c).result == Result.FAIL
    c.enrichment_requested, c.psi_state, c.psi_result = (
        True,
        "succeeded",
        {"lab": {"lcp_ms": None}},
    )
    assert evaluate("psi.lab", c).result == Result.UNKNOWN


def test_priority_formula_boundaries_and_systemic_override() -> None:
    assert priority(1, 1, 1, 1)[:2] == (100, Priority.P1)
    assert priority(0, 0, 0, 0)[:2] == (0, Priority.P3)
    assert priority(0.5, 0.5, 0.5, 0.5)[:2] == (50, Priority.P2)
    assert priority(0.75, 0.75, 0.75, 0.75)[:2] == (75, Priority.P1)
    assert priority(0.745, 0.745, 0.745, 0.745)[0] == 75
    assert priority(0, 0, 0, 0, systemic=True)[1] == Priority.P0
    for invalid in (-0.1, 1.1, math.nan, math.inf):
        with pytest.raises(ValueError, match="PRIORITY_INPUT_INVALID"):
            priority(invalid, 0, 0, 0)


def test_compare_missing_and_unknown_never_resolve() -> None:
    assert change(Result.FAIL, Result.PASS, True) == Change.RESOLVED
    assert change(Result.PASS, Result.FAIL, True) == Change.INTRODUCED
    assert change(Result.FAIL, Result.FAIL, True) == Change.PERSISTING
    for after in (None, Result.UNKNOWN, Result.NA):
        assert change(Result.FAIL, after, True) == Change.INCONCLUSIVE
    assert change(Result.FAIL, Result.PASS, False) == Change.INCONCLUSIVE


def test_relative_metadata_respects_html_base_without_fetching() -> None:
    c = context(
        b'<base href="https://example.com/dir/">'
        b'<link rel="canonical" href="page">'
        b'<link rel="alternate" hreflang="en" href="page">'
    )

    def target(value: str) -> Target:
        assert value == "https://example.com/dir/page"
        return Target(
            200,
            {
                "hreflang": [{"locale": "en", "url": "../"}],
                "base": "https://example.com/dir/",
                "extraction_limited": False,
            },
        )

    c.target = target
    assert evaluate("html.canonical", c).result == Result.PASS
    assert evaluate("html.hreflang", c).result == Result.PASS
    assert evaluate("page.indexability", c).reason == "CANONICAL_OTHER"


def test_input_and_evidence_bounds() -> None:
    from uuid import uuid4

    assert AuditInput(crawl_run_id=uuid4()).deadline_at is None
    with pytest.raises(ValidationError):
        AuditInput.model_validate(
            {"crawl_run_id": str(uuid4()), "project_id": str(uuid4())}
        )
    assert len(str(bounded("x" * 3000))) == 2000
    assert len(bounded(list(range(100)))) == 20  # type: ignore[arg-type]
