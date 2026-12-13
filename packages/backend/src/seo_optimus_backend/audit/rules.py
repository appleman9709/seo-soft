"""Versioned local observations, never a search-engine indexing verdict.

Canonical/robots/hreflang URLs are compared as data; this module performs no IO.
Schema syntax is distinct from vocabulary/factual/rich-result validation (T20).
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import urlsplit

from seo_optimus_backend.audit.schemas import (
    Change,
    Priority,
    Result,
    RuleOut,
    Severity,
)
from seo_optimus_backend.crawl.urls import digest, normalize
from seo_optimus_backend.enrichment.selection import render_reason
from seo_optimus_backend.safe_fetch import FetchError

VERSION = "t08-v1"


@dataclass(frozen=True)
class Rule:
    id: str
    severity: Severity
    fields: tuple[str, ...]
    expected: str
    recommendation: str
    impact: float = 0.5
    ease: float = 0.7
    required: bool = True
    version: str = VERSION

    def output(self) -> RuleOut:
        return RuleOut(
            id=self.id,
            version=self.version,
            severity=self.severity,
            fields=list(self.fields),
            expected=self.expected,
            recommendation=self.recommendation,
            required=self.required,
        )


def rule(
    name: str,
    severity: Severity,
    fields: str,
    expected: str,
    fix: str,
    impact: float = 0.5,
    *,
    required: bool = True,
) -> Rule:
    return Rule(
        name, severity, tuple(fields.split()), expected, fix, impact, required=required
    )


RULES = {
    r.id: r
    for r in (
        rule(
            "http.status",
            Severity.HIGH,
            "status",
            "Observed HTTP status below 400",
            "Review the recorded status; repair unintended errors and retest.",
            0.9,
        ),
        rule(
            "http.redirect",
            Severity.MEDIUM,
            "location target",
            "Resolvable redirect without a known loop or broken target",
            "Review the redirect destination and chain; use the intended final URL.",
        ),
        rule(
            "robots.access",
            Severity.HIGH,
            "state reason",
            "Crawler access allowed by the observed robots policy",
            "Review whether the robots restriction is intentional; do not bypass it.",
            0.85,
        ),
        rule(
            "discovery.robots",
            Severity.HIGH,
            "state status reason",
            "Usable robots response or confirmed absence",
            "Restore a readable robots policy before assessing crawl access.",
            0.85,
        ),
        rule(
            "discovery.sitemap",
            Severity.MEDIUM,
            "state status reason optional",
            "Parsed declared sitemap, or absent optional default",
            "Repair the declared sitemap response and XML, then crawl again.",
        ),
        rule(
            "html.canonical",
            Severity.HIGH,
            "canonicals target",
            "At most one valid canonical; observed internal target is accessible",
            "Review conflicting or inaccessible canonical targets; "
            "confirm intended consolidation.",
            0.8,
        ),
        rule(
            "html.robots",
            Severity.HIGH,
            "robots_google",
            "No observed noindex/none meta directive",
            "Confirm intended index exclusion before changing robots meta.",
            0.85,
        ),
        rule(
            "http.robots",
            Severity.HIGH,
            "x_robots_tag",
            "No observed applicable noindex/none HTTP directive",
            "Confirm the intended HTTP indexing directive before changing it.",
            0.85,
        ),
        rule(
            "html.hreflang",
            Severity.MEDIUM,
            "hreflang target",
            "Valid language tags/targets and observed reciprocal links",
            "Review language codes, target status "
            "and reciprocal alternate annotations.",
        ),
        rule(
            "html.title",
            Severity.MEDIUM,
            "title",
            "Nonempty observed title",
            "Write an accurate, distinct title describing this page.",
        ),
        rule(
            "html.description",
            Severity.LOW,
            "description",
            "Nonempty observed description",
            "Review the page description for a useful, accurate summary.",
            0.3,
        ),
        rule(
            "html.h1",
            Severity.LOW,
            "headings",
            "One nonempty H1 (editorial heuristic)",
            "Review the primary heading hierarchy; "
            "multiple H1s alone are not an indexing blocker.",
            0.3,
        ),
        rule(
            "content.duplicate",
            Severity.MEDIUM,
            "text_hash duplicates",
            "No exact normalized text duplicate in observed eligible HTML",
            "Review exact duplicate candidates and intent; "
            "do not auto-delete or canonicalize.",
        ),
        rule(
            "links.internal",
            Severity.MEDIUM,
            "targets",
            "Observed internal links have no known HTTP errors",
            "Repair known broken internal destinations; "
            "fetch unknown targets before judging them.",
        ),
        rule(
            "links.orphan",
            Severity.LOW,
            "incoming discovery",
            "Sitemap-discovered URL has an observed incoming link",
            "Review this orphan candidate against "
            "the full site and optional GSC inventory.",
            0.3,
        ),
        rule(
            "page.indexability",
            Severity.HIGH,
            "status robots_google x_robots_tag canonicals",
            "No observed HTTP, noindex or non-self canonical exclusion",
            "Review technical exclusion signals; "
            "actual search indexing requires separate evidence.",
            0.9,
        ),
        rule(
            "schema.syntax",
            Severity.MEDIUM,
            "jsonld",
            "Present JSON-LD parses as objects/arrays; absence is not a syntax error",
            "Repair JSON-LD syntax. Vocabulary, visible facts "
            "and rich-result eligibility need T20 validation.",
        ),
        rule(
            "js.consistency",
            Severity.MEDIUM,
            "render_state diff",
            "Required sample rendered completely; metadata unchanged",
            "Review raw/rendered metadata differences and blocked or failed rendering.",
        ),
        rule(
            "psi.lab",
            Severity.INFO,
            "psi_state lab",
            "Requested lab sample has all measured values; no site-wide CWV verdict",
            "Repeat incomplete lab samples; "
            "interpret lab and URL/origin field data separately.",
            0.2,
            required=False,
        ),
        rule(
            "gsc.indexing",
            Severity.INFO,
            "gsc",
            "Actual indexing evidence from a connected inspection source",
            "Connect an authorized GSC source for actual indexing evidence.",
            0.2,
            required=False,
        ),
        rule(
            "site.noindex",
            Severity.CRITICAL,
            "eligible noindex source_complete",
            "No confirmed full discovered-scope noindex blocker",
            "Urgently review the site-wide noindex template "
            "with its owner before any change.",
            1.0,
        ),
    )
}
PAGE_RULES = tuple(
    k
    for k in RULES
    if k not in {"discovery.robots", "discovery.sitemap", "site.noindex"}
)
HTML_RULES = frozenset(
    k
    for k in PAGE_RULES
    if k.startswith(("html.", "content.", "links.", "schema.", "js.", "psi."))
)


@dataclass(frozen=True)
class Target:
    status: int | None
    observations: dict[str, object] = field(default_factory=dict)


@dataclass
class Context:
    url: str
    kind: str = "page"
    state: str = "done"
    reason: str | None = None
    status: int | None = 200
    optional: bool = False
    observations: dict[str, object] = field(default_factory=dict)
    extraction: str | None = None
    target: Callable[[str], Target | None] = lambda _: None
    duplicates: int | None = None
    links: list[str] = field(default_factory=list)
    links_complete: bool = True
    incoming: int = 0
    sitemap_discovered: bool | None = None
    source_complete: bool = False
    root: bool = False
    js_state: str | None = None
    js_result: dict[str, object] | None = None
    psi_state: str | None = None
    psi_result: dict[str, object] | None = None
    enrichment_requested: bool = False


@dataclass(frozen=True)
class Verdict:
    result: Result
    reason: str
    observed: dict[str, object]
    confidence: float | None


def verdict(result: Result, code: str, **observed: object) -> Verdict:
    return Verdict(result, code, observed, None if result == Result.UNKNOWN else 1.0)


def value(test: bool, code: str, **observed: object) -> Verdict:
    return verdict(Result.PASS if test else Result.FAIL, code, **observed)


def url(value: object, base: str) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return normalize(value, base)
    except (ValueError, FetchError):
        return None


def noindex(values: object, *, header: bool = False) -> bool | None:
    if header:
        if values is None:
            return False  # key exists: observed header absence
        if not isinstance(values, str):
            return None
        # A named HTTP directive applies to that bot until another bot prefix.
        applicable = True
        chunks = []
        for part in values.lower().split(","):
            part = part.strip()
            if ":" in part:
                bot, directive = part.split(":", 1)
                if bot not in {
                    "unavailable_after",
                    "max-snippet",
                    "max-image-preview",
                    "max-video-preview",
                }:
                    applicable = bot.strip() in {"googlebot", "robots"}
                    part = directive
            if applicable:
                chunks.append(part)
        values = chunks
    if not isinstance(values, list) or not all(isinstance(x, str) for x in values):
        return None
    return any(
        re.search(r"(?:^|[\s,])(noindex|none)(?:$|[\s,])", s.lower()) for s in values
    )


def evaluate(name: str, c: Context) -> Verdict:
    o = c.observations
    document_base = url(o.get("base"), c.url) or c.url
    if name.startswith("discovery."):
        if c.optional and c.status == 404:
            return verdict(Result.NA, "OPTIONAL_ABSENT", status=c.status)
        if c.status is None or c.state in {"queued", "deferred"}:
            return verdict(
                Result.UNKNOWN, "DISCOVERY_UNOBSERVED", state=c.state, reason=c.reason
            )
        return value(
            c.state == "done",
            "DISCOVERY_RESPONSE",
            status=c.status,
            state=c.state,
            reason=c.reason,
        )
    if name == "robots.access":
        if c.reason == "CRAWL_ROBOTS_BLOCKED":
            return verdict(Result.FAIL, "ROBOTS_DISALLOW", reason=c.reason)
        if c.status is None:
            return verdict(Result.UNKNOWN, "ACCESS_UNOBSERVED", reason=c.reason)
        return verdict(Result.PASS, "FETCH_ALLOWED", status=c.status)
    if name == "http.status":
        if c.status is None:
            return verdict(
                Result.UNKNOWN, "HTTP_UNOBSERVED", state=c.state, reason=c.reason
            )
        return value(200 <= c.status < 400, "HTTP_STATUS", status=c.status)
    if name == "http.redirect":
        if c.status is None:
            return verdict(Result.UNKNOWN, "HTTP_UNOBSERVED", status=None)
        if not 300 <= c.status < 400:
            return verdict(Result.NA, "NOT_REDIRECT", status=c.status)
        target = url(o.get("location"), c.url)
        if (
            not target
            or target == c.url
            or (c.reason or "").startswith("CRAWL_REDIRECT")
        ):
            return verdict(
                Result.FAIL,
                "REDIRECT_INVALID",
                location=o.get("location"),
                reason=c.reason,
            )
        seen = {c.url}
        for _ in range(6):
            if target in seen:
                return verdict(Result.FAIL, "REDIRECT_LOOP", target=target)
            seen.add(target)
            found = c.target(target)
            if found is None or found.status is None:
                return verdict(
                    Result.UNKNOWN, "REDIRECT_TARGET_UNOBSERVED", target=target
                )
            if found.status >= 400:
                return verdict(
                    Result.FAIL,
                    "REDIRECT_TARGET_ERROR",
                    target=target,
                    status=found.status,
                )
            if not 300 <= found.status < 400:
                return verdict(
                    Result.PASS, "REDIRECT_RESOLVED", target=target, hops=len(seen) - 1
                )
            target = url(found.observations.get("location"), target)
            if target is None:
                return verdict(Result.FAIL, "REDIRECT_INVALID", target=None)
        return verdict(Result.UNKNOWN, "REDIRECT_CHAIN_LIMIT", target=target)
    if name == "http.robots":
        if "x_robots_tag" not in o:
            return verdict(Result.UNKNOWN, "HEADER_UNOBSERVED", x_robots_tag=None)
        blocked = noindex(o["x_robots_tag"], header=True)
        if blocked is None:
            return verdict(
                Result.UNKNOWN, "HEADER_UNPARSED", x_robots_tag=o["x_robots_tag"]
            )
        return value(
            not blocked,
            "NOINDEX" if blocked else "NO_HEADER_NOINDEX",
            x_robots_tag=o["x_robots_tag"],
        )
    if name == "gsc.indexing":
        return verdict(Result.UNKNOWN, "GSC_NOT_CONNECTED", gsc=None)
    if name == "page.indexability":
        if c.reason == "CRAWL_ROBOTS_BLOCKED":
            return verdict(
                Result.UNKNOWN, "ROBOTS_PREVENTS_INSPECTION", reason=c.reason
            )
        if c.status is None:
            return verdict(Result.UNKNOWN, "HTTP_UNOBSERVED", status=None)
        if c.status >= 300:
            return verdict(Result.FAIL, "HTTP_EXCLUSION", status=c.status)
        meta = noindex(o.get("robots_google")) if c.extraction == "html" else False
        header = (
            noindex(o.get("x_robots_tag"), header=True) if "x_robots_tag" in o else None
        )
        if meta or header:
            return verdict(
                Result.FAIL,
                "NOINDEX",
                robots_google=o.get("robots_google"),
                x_robots_tag=o.get("x_robots_tag"),
            )
        if meta is None or header is None:
            return verdict(
                Result.UNKNOWN,
                "DIRECTIVES_UNOBSERVED",
                robots_google=o.get("robots_google"),
                x_robots_tag=o.get("x_robots_tag"),
            )
        canonicals = o.get("canonicals", [])
        if not isinstance(canonicals, list) or len(canonicals) > 1:
            return verdict(Result.UNKNOWN, "CANONICAL_CONFLICT", canonicals=canonicals)
        if canonicals:
            canonical = url(canonicals[0], document_base)
            if canonical is None:
                return verdict(
                    Result.UNKNOWN, "CANONICAL_INVALID", canonicals=canonicals
                )
            if canonical != c.url:
                return verdict(Result.FAIL, "CANONICAL_OTHER", canonicals=canonicals)
        if c.extraction == "html" and o.get("extraction_limited") is not False:
            return verdict(
                Result.UNKNOWN,
                "EXTRACTION_INCOMPLETE",
                extraction_limited=o.get("extraction_limited"),
            )
        return verdict(
            Result.PASS, "TECHNICALLY_ELIGIBLE_NOT_INDEXING_PROOF", status=c.status
        )
    if name in HTML_RULES:
        if c.status is not None and (
            c.status >= 300 or c.extraction == "not_applicable"
        ):
            return verdict(Result.NA, "NOT_SUCCESSFUL_HTML", status=c.status)
        if c.reason == "CRAWL_ROBOTS_BLOCKED":
            return verdict(Result.NA, "ROBOTS_FORBIDS_HTML", reason=c.reason)
        if c.extraction != "html" or o.get("extraction_limited") is not False:
            return verdict(
                Result.UNKNOWN,
                "HTML_UNOBSERVED_OR_LIMITED",
                extraction=c.extraction,
                extraction_limited=o.get("extraction_limited"),
            )
    if name in {"html.title", "html.description"}:
        key = name.split(".")[1]
        if key not in o:
            return verdict(Result.UNKNOWN, "FIELD_UNOBSERVED", **{key: None})
        return value(
            isinstance(o[key], str) and bool(str(o[key]).strip()),
            "FIELD_PRESENT_OR_ABSENT",
            **{key: o[key]},
        )
    if name == "html.h1":
        headings = o.get("headings")
        if not isinstance(headings, list):
            return verdict(Result.UNKNOWN, "HEADINGS_UNOBSERVED", headings=headings)
        h1 = [
            h.get("text")
            for h in headings
            if isinstance(h, dict) and h.get("level") == 1
        ]
        return value(len(h1) == 1 and bool(h1[0]), "H1_HEURISTIC", h1=h1)
    if name == "html.robots":
        blocked = noindex(o.get("robots_google"))
        if blocked is None:
            return verdict(
                Result.UNKNOWN,
                "DIRECTIVES_UNOBSERVED",
                robots_google=o.get("robots_google"),
            )
        return value(
            not blocked,
            "NOINDEX" if blocked else "NO_META_NOINDEX",
            robots_google=o["robots_google"],
        )
    if name == "html.canonical":
        values = o.get("canonicals")
        if not isinstance(values, list):
            return verdict(Result.UNKNOWN, "CANONICAL_UNOBSERVED", canonicals=values)
        if not values:
            return verdict(Result.NA, "CANONICAL_ABSENT_OPTIONAL", canonicals=values)
        target = url(values[0], document_base)
        if len(values) != 1 or target is None:
            return verdict(
                Result.FAIL, "CANONICAL_CONFLICT_OR_INVALID", canonicals=values
            )
        if target == c.url:
            return verdict(Result.PASS, "CANONICAL_SELF", canonicals=values)
        if urlsplit(target).netloc != urlsplit(c.url).netloc:
            return verdict(
                Result.UNKNOWN, "EXTERNAL_CANONICAL_UNVERIFIED", canonicals=values
            )
        found = c.target(target)
        if found is None or found.status is None:
            return verdict(
                Result.UNKNOWN, "CANONICAL_TARGET_UNOBSERVED", canonicals=values
            )
        return value(
            200 <= found.status < 300,
            "CANONICAL_TARGET_STATUS",
            canonicals=values,
            status=found.status,
        )
    if name == "html.hreflang":
        alternates = o.get("hreflang")
        if not isinstance(alternates, list):
            return verdict(Result.UNKNOWN, "HREFLANG_UNOBSERVED", hreflang=alternates)
        if not alternates:
            return verdict(Result.NA, "NO_ALTERNATES", hreflang=[])
        missing = False
        locales: dict[str, str] = {}
        for a in alternates:
            locale = a.get("locale") if isinstance(a, dict) else None
            target = url(a.get("url"), document_base) if isinstance(a, dict) else None
            if (
                not isinstance(locale, str)
                or not re.fullmatch(
                    r"(?:[a-zA-Z]{2,3}(?:-[a-zA-Z]{2}|-[0-9]{3})?|x-default)", locale
                )
                or target is None
            ):
                return verdict(Result.FAIL, "HREFLANG_INVALID", hreflang=alternates)
            if locale.lower() in locales and locales[locale.lower()] != target:
                return verdict(Result.FAIL, "HREFLANG_CONFLICT", hreflang=alternates)
            locales[locale.lower()] = target
            if target == c.url:
                continue
            found = c.target(target)
            if found is None or found.status is None:
                missing = True
                continue
            if found.status >= 300:
                return verdict(
                    Result.FAIL,
                    "HREFLANG_TARGET_ERROR",
                    target=target,
                    status=found.status,
                )
            back = found.observations.get("hreflang")
            if (
                not isinstance(back, list)
                or found.observations.get("extraction_limited") is not False
            ):
                missing = True
            elif not any(
                isinstance(b, dict)
                and url(
                    b.get("url"), url(found.observations.get("base"), target) or target
                )
                == c.url
                for b in back
            ):
                return verdict(Result.FAIL, "HREFLANG_RETURN_MISSING", target=target)
        return verdict(
            Result.UNKNOWN if missing else Result.PASS,
            "HREFLANG_TARGET_UNOBSERVED" if missing else "HREFLANG_RECIPROCAL",
            hreflang=alternates,
        )
    if name == "content.duplicate":
        if o.get("word_count") == 0:
            return verdict(Result.NA, "EMPTY_TEXT_HASH", word_count=0)
        if not o.get("text_hash") or c.duplicates is None:
            return verdict(
                Result.UNKNOWN, "HASH_UNOBSERVED", text_hash=o.get("text_hash")
            )
        return value(
            c.duplicates <= 1,
            "EXACT_TEXT_CANDIDATE",
            text_hash=o["text_hash"],
            duplicates=c.duplicates,
        )
    if name == "links.internal":
        unknown = not c.links_complete
        for target in c.links:
            found = c.target(target)
            if found is None or found.status is None:
                unknown = True
            elif found.status >= 400:
                return verdict(
                    Result.FAIL,
                    "INTERNAL_TARGET_ERROR",
                    target=target,
                    status=found.status,
                )
        return verdict(
            Result.UNKNOWN if unknown else Result.PASS,
            "LINK_TARGET_UNOBSERVED" if unknown else "NO_KNOWN_BROKEN_LINK",
            targets=len(c.links),
        )
    if name == "links.orphan":
        if not c.root and not c.incoming and c.sitemap_discovered is None:
            return verdict(
                Result.UNKNOWN, "DISCOVERY_PROVENANCE_MISSING", discovery=None
            )
        if c.root or not c.sitemap_discovered:
            return verdict(
                Result.NA, "NOT_SITEMAP_ORPHAN_CANDIDATE", discovery="seed_or_link"
            )
        if c.incoming:
            return verdict(Result.PASS, "OBSERVED_INCOMING", incoming=c.incoming)
        if not c.source_complete:
            return verdict(Result.UNKNOWN, "GRAPH_INCOMPLETE", incoming=0)
        return Verdict(
            Result.FAIL,
            "SITEMAP_ORPHAN_CANDIDATE",
            {"incoming": 0, "discovery": "sitemap"},
            0.8,
        )
    if name == "schema.syntax":
        data = o.get("jsonld")
        if not isinstance(data, list):
            return verdict(Result.UNKNOWN, "JSONLD_UNOBSERVED", jsonld=data)
        if not data:
            return verdict(Result.NA, "JSONLD_ABSENT", jsonld=[])
        valid = all(
            isinstance(v, dict)
            and v.get("error") is None
            and isinstance(v.get("value"), (dict, list))
            for v in data
        )
        return value(valid, "JSONLD_SYNTAX_ONLY", jsonld=data)
    if name == "js.consistency":
        if render_reason(o) is None:
            return verdict(
                Result.NA, "JS_NOT_REQUIRED", script_count=o.get("script_count")
            )
        if c.js_state != "succeeded" or not isinstance(c.js_result, dict):
            return verdict(Result.UNKNOWN, "JS_INCOMPLETE", render_state=c.js_state)
        changes = c.js_result.get("diff")
        if not isinstance(changes, dict):
            return verdict(Result.UNKNOWN, "JS_DIFF_UNOBSERVED", diff=None)
        metadata = {
            k: v
            for k, v in changes.items()
            if k
            in {
                "title",
                "description",
                "canonicals",
                "robots",
                "robots_google",
                "hreflang",
                "headings",
                "jsonld",
            }
        }
        return value(
            not metadata,
            "RAW_RENDERED_METADATA",
            diff=metadata,
            render_state=c.js_state,
        )
    if name == "psi.lab":
        if not c.enrichment_requested or c.psi_state is None:
            return verdict(Result.NA, "PSI_NOT_SAMPLED", psi_state=c.psi_state)
        if c.psi_state != "succeeded" or not c.psi_result:
            return verdict(
                Result.UNKNOWN, "PSI_SAMPLE_INCOMPLETE", psi_state=c.psi_state
            )
        lab = c.psi_result.get("lab")
        if not isinstance(lab, dict) or any(
            lab.get(k) is None
            for k in ("lcp_ms", "fcp_ms", "tbt_ms", "cls", "performance_score")
        ):
            return verdict(Result.UNKNOWN, "PSI_LAB_MISSING", lab=lab)
        return verdict(
            Result.PASS,
            "LAB_MEASUREMENT_ONLY",
            lab=lab,
            field_status=c.psi_result.get("field_status"),
            site_wide_cwv=None,
        )
    raise ValueError("AUDIT_RULE_UNKNOWN")


def priority(
    impact: float,
    reach: float,
    confidence: float,
    ease: float,
    *,
    systemic: bool = False,
) -> tuple[int, Priority, dict[str, object]]:
    values = (impact, reach, confidence, ease)
    if any(not 0 <= v <= 1 for v in values):
        raise ValueError("PRIORITY_INPUT_INVALID")
    score = int(
        (
            100
            * sum(
                (
                    Decimal(str(v)) * Decimal(w)
                    for v, w in zip(
                        values, ("0.45", "0.25", "0.20", "0.10"), strict=True
                    )
                ),
                start=Decimal(0),
            )
        ).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    )
    band = (
        Priority.P0
        if systemic
        else Priority.P1
        if score >= 75
        else Priority.P2
        if score >= 50
        else Priority.P3
    )
    return (
        score,
        band,
        {
            "version": "prd-v1-half-up",
            "impact": impact,
            "reach": reach,
            "confidence": confidence,
            "ease": ease,
            "systemic": systemic,
            "reasons": [
                "impact/ease: versioned rule heuristic",
                "reach: equal-weight observed URL fraction; "
                "business importance unavailable",
                "confidence: minimum finding evidence confidence",
                "not a traffic forecast",
            ],
        },
    )


def change(before: Result | None, after: Result | None, comparable: bool) -> Change:
    if (
        not comparable
        or before not in {Result.PASS, Result.FAIL}
        or after not in {Result.PASS, Result.FAIL}
    ):
        return Change.INCONCLUSIVE
    if before == Result.FAIL:
        return Change.PERSISTING if after == Result.FAIL else Change.RESOLVED
    return Change.INTRODUCED if after == Result.FAIL else Change.UNCHANGED


def fingerprint(name: str, value: str) -> str:
    return digest(name + "\n" + RULES[name].version + "\n" + value)


def bounded(value: object, depth: int = 0) -> object:
    """Bounded data excerpts; the exact scoped observation remains linked."""
    if depth >= 6:
        return "[depth limited]"
    if isinstance(value, str):
        return value[:2000]
    if isinstance(value, list):
        return [bounded(v, depth + 1) for v in value[:20]]
    if isinstance(value, dict):
        return {str(k)[:64]: bounded(v, depth + 1) for k, v in list(value.items())[:20]}
    return value
