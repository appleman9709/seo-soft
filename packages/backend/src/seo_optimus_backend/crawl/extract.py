"""Untrusted HTML/XML is parsed as data, never rendered or executed."""

import hashlib
import json
import re
from html.parser import HTMLParser
from xml.etree import ElementTree

from seo_optimus_backend.safe_fetch import FetchError


def clean(value: str, limit: int) -> str:
    return " ".join(value.split())[:limit]


def invalid_constant(value: str) -> None:
    raise ValueError("INVALID_JSON_CONSTANT")


class HTML(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.text: list[str] = []
        self.title: list[str] = []
        self.description: str | None = None
        self.language: str | None = None
        self.base: str | None = None
        self.canonicals: list[str] = []
        self.robots: list[str] = []
        self.robots_google: list[str] = []
        self.hreflang: list[dict[str, str]] = []
        self.headings: list[dict[str, str | int]] = []
        self.links: list[dict[str, object]] = []
        self.jsonld: list[dict[str, object]] = []
        self.script: list[str] | None = None
        self.heading: tuple[int, list[str]] | None = None
        self.anchor: dict[str, object] | None = None
        self.anchor_text: list[str] = []
        self.limited = False
        self.nodes = 0
        self.script_count = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.nodes += 1
        if self.nodes > 50000 or len(self.stack) >= 256:
            raise FetchError("CRAWL_HTML_LIMIT")
        values = dict(attrs)
        if tag == "script":
            self.script_count += 1
        href = values.get("href")
        if href is not None and len(href) > 8192:
            # Never turn a truncated URL into a different fetch target.
            values["href"] = None
            self.limited = True
        if tag not in {
            "area",
            "base",
            "br",
            "col",
            "embed",
            "hr",
            "img",
            "input",
            "link",
            "meta",
            "param",
            "source",
            "track",
            "wbr",
        }:
            self.stack.append(tag)
        if tag == "html":
            self.language = (values.get("lang") or "")[:64] or None
        if tag == "base" and self.base is None:
            self.base = values.get("href")
        if tag == "meta":
            name, content = (values.get("name") or "").lower(), values.get("content")
            if (
                name == "description"
                and content is not None
                and self.description is None
            ):
                self.description = clean(content, 4000)
            if name in {"robots", "seo-optimus", "googlebot"} and content is not None:
                self.robots.append(content[:2000])
                if name in {"robots", "googlebot"}:
                    self.robots_google.append(content[:2000])
        if tag == "link" and values.get("href"):
            rel = (values.get("rel") or "").lower().split()
            if "canonical" in rel:
                self.canonicals.append((values["href"] or "")[:8192])
            if "alternate" in rel and values.get("hreflang"):
                self.hreflang.append(
                    {
                        "locale": (values["hreflang"] or "")[:64],
                        "url": (values["href"] or "")[:8192],
                    }
                )
        if tag in {"a", "area"} and values.get("href"):
            self.flush_anchor()
            self.anchor = {
                "href": (values["href"] or "")[:8192],
                "rel": (values.get("rel") or "").lower().split()[:20],
                "placement": next(
                    (
                        x
                        for x in reversed(self.stack)
                        if x in {"nav", "header", "footer", "main"}
                    ),
                    "body",
                ),
            }
            if tag == "area":
                self.flush_anchor()
        if re.fullmatch(r"h[1-6]", tag):
            self.flush_heading()
            self.heading = (int(tag[1]), [])
        if (
            tag == "script"
            and (values.get("type") or "").lower() == "application/ld+json"
        ):
            self.script = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "a":
            self.flush_anchor()
        if re.fullmatch(r"h[1-6]", tag):
            self.flush_heading()
        if tag == "script" and self.script is not None:
            raw = "".join(self.script)
            if len(raw) > 65536 or len(self.jsonld) >= 32:
                self.limited = True
            else:
                try:
                    parsed = json.loads(raw, parse_constant=invalid_constant)
                    self.jsonld.append({"value": parsed, "error": None})
                except (ValueError, RecursionError):
                    self.jsonld.append({"value": None, "error": "INVALID_JSON_LD"})
            self.script = None
        if tag in self.stack:
            index = len(self.stack) - 1 - self.stack[::-1].index(tag)
            del self.stack[index:]

    def handle_data(self, data: str) -> None:
        if self.script is not None:
            if sum(map(len, self.script)) <= 65536:
                self.script.append(data)
            return
        if any(x in self.stack for x in ("script", "style", "template")):
            return
        if "title" in self.stack:
            self.title.append(data)
        if self.heading:
            self.heading[1].append(data)
        if self.anchor is not None:
            self.anchor_text.append(data)
        if "head" not in self.stack:
            self.text.append(data)

    def flush_heading(self) -> None:
        if self.heading:
            if len(self.headings) < 500:
                self.headings.append(
                    {
                        "level": self.heading[0],
                        "text": clean(" ".join(self.heading[1]), 2000),
                    }
                )
            else:
                self.limited = True
        self.heading = None

    def flush_anchor(self) -> None:
        if self.anchor:
            if len(self.links) < 2000:
                self.links.append(
                    {**self.anchor, "anchor": clean(" ".join(self.anchor_text), 500)}
                )
            else:
                self.limited = True
        self.anchor, self.anchor_text = None, []


def html(
    body: bytes, content_type: str
) -> tuple[dict[str, object], list[dict[str, object]]]:
    charset = re.search(r"charset=[\"']?([a-zA-Z0-9._-]+)", content_type, re.I)
    encoding = charset[1] if charset else "utf-8"
    try:
        text = body.decode(encoding, errors="strict")
    except (LookupError, UnicodeError):
        raise FetchError("CRAWL_HTML_ENCODING") from None
    parser = HTML()
    parser.feed(text)
    parser.close()
    parser.flush_anchor()
    parser.flush_heading()
    visible = clean(" ".join(parser.text), 2 * 1024 * 1024)
    return {
        "schema_version": 1,
        "title": clean(" ".join(parser.title), 4000) or None,
        "description": parser.description,
        "language": parser.language,
        "script_count": parser.script_count,
        "base": parser.base,
        "canonicals": parser.canonicals[:100],
        "robots": parser.robots[:100],
        "robots_google": parser.robots_google[:100],
        "hreflang": parser.hreflang[:500],
        "headings": parser.headings,
        "jsonld": parser.jsonld,
        "text_hash": hashlib.sha256(visible.encode()).hexdigest(),
        "word_count": len(visible.split()),
        "extraction_limited": parser.limited
        or len(parser.canonicals) > 100
        or len(parser.robots) > 100
        or len(parser.hreflang) > 500,
    }, parser.links


def sitemap(body: bytes) -> tuple[bool, list[str]]:
    try:
        text = body.decode("utf-8-sig")
        if re.search(r"<!\s*(?:DOCTYPE|ENTITY)", text, re.I):
            raise ValueError
        root = ElementTree.fromstring(text)
        ns = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
        if root.tag not in {ns + "urlset", ns + "sitemapindex"}:
            raise ValueError
        index = root.tag == ns + "sitemapindex"
        expected = ns + ("sitemap" if index else "url")
        values: list[str] = []
        for child in root:
            if child.tag != expected:
                continue
            loc = child.find(ns + "loc")
            if loc is None or not loc.text or len(loc.text) > 2048:
                raise ValueError
            values.append(loc.text.strip())
        if len(values) > 50000:
            raise ValueError
        return index, values
    except (UnicodeError, ElementTree.ParseError, ValueError, RecursionError):
        raise FetchError("CRAWL_SITEMAP_INVALID") from None
