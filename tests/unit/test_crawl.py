"""Synthetic untrusted documents only; no network, execution or SEO claims."""

import pytest
from pydantic import ValidationError

from seo_optimus_backend.crawl import extract, fixture, robots
from seo_optimus_backend.crawl.schemas import CrawlInput, Limits
from seo_optimus_backend.crawl.service import retry_delay
from seo_optimus_backend.crawl.urls import normalize
from seo_optimus_backend.safe_fetch import FetchError


@pytest.mark.parametrize(
    "value,expected",
    [
        ("HTTPS://EXAMPLE.COM:443/a/../%7eb#x", "https://example.com/~b"),
        ("https://example.com/a//b/./", "https://example.com/a//b/"),
        ("https://example.com/%2e%2e/x", "https://example.com/x"),
        ("https://example.com/a%2fb?b=2&a=1", "https://example.com/a%2Fb?b=2&a=1"),
        (
            "https://пример.рф/тест?q=да",
            "https://xn--e1afmkfd.xn--p1ai/%D1%82%D0%B5%D1%81%D1%82?q=%D0%B4%D0%B0",
        ),
    ],
)
def test_normalization_keeps_semantics(value: str, expected: str) -> None:
    assert normalize(value) == expected
    assert normalize(expected) == expected


@pytest.mark.parametrize(
    "value",
    [
        "http://127.0.0.1/",
        "https://2130706433/",
        "file:///etc/passwd",
        "http://user:pass@example.com/",
        "http://example.com:8080/",
        "https://example.com/%zz",
        "https://example.com/\r\nX: secret",
        "https://[::1]/",
        "https://example.com\\@metadata.google.internal/",
    ],
)
def test_unsafe_urls_rejected(value: str) -> None:
    with pytest.raises((FetchError, ValueError)):
        normalize(value)


def test_relative_urls_and_fragments() -> None:
    assert (
        normalize("../a#fragment", "https://example.com/dir/page")
        == "https://example.com/a"
    )


@pytest.mark.parametrize(
    "path,allowed",
    [
        ("/private", False),
        ("/private/open", True),
        ("/private/open/a", False),
        ("/a.gif", False),
        ("/a.gif?x=1", True),
        ("/robots.txt", True),
        ("/%70rivate", False),
        ("/a%2fb", True),
    ],
)
def test_robots_merged_groups_longest_wildcards(path: str, allowed: bool) -> None:
    policy = robots.parse(
        "User-agent: *\nDisallow: /\nUser-agent: SEO-OPTIMUS\n"
        "Disallow: /private\nAllow: /private/open$\n"
        "User-agent: seo-optimus\nDisallow: /*.gif$\n"
    )
    assert policy.allowed("https://example.com" + path) is allowed


def test_robots_equal_allow_encoding_sitemap_and_delay() -> None:
    policy = robots.parse(
        "Disallow: /outside-group\nUser-agent: *\nDisallow: /same\nAllow: /same\n"
        "Sitemap: https://example.com/index.xml\nDisallow: /foo/%E3%83%84\n"
        "Disallow: /star%2A\nCrawl-delay: 2\n"
    )
    assert policy.allowed("https://example.com/same")
    assert not policy.allowed("https://example.com/foo/ツ")
    assert not policy.allowed("https://example.com/star*")
    assert policy.allowed("https://example.com/outside-group")
    assert policy.delay == 2
    assert policy.sitemaps == ("https://example.com/index.xml",)
    assert robots.parse("User-agent: *\nDisallow:\n").allowed("https://example.com/")
    with pytest.raises(FetchError):
        robots.parse("User-agent: *\nCrawl-delay: 999999\n")


def test_html_observations_are_data_with_duplicate_links_and_hash() -> None:
    response = fixture.response(fixture.START, 1)
    values, links = extract.html(response.body, response.content_type)
    assert values["title"] == "Synthetic home"
    assert values["language"] == "ru"
    assert values["canonicals"] == ["/"]
    assert values["hreflang"] == [{"locale": "en", "url": "/a"}]
    assert values["headings"] == [{"level": 1, "text": "Synthetic fixture"}]
    assert len(links) == 5
    assert links[-1]["placement"] == "footer"
    assert isinstance(values["text_hash"], str) and len(values["text_hash"]) == 64
    assert (
        extract.html(response.body, response.content_type)[0]["text_hash"]
        == values["text_hash"]
    )
    bad, _ = extract.html(
        b'<script type="application/ld+json">{broken}</script>', "text/html"
    )
    assert bad["jsonld"] == [{"value": None, "error": "INVALID_JSON_LD"}]
    with pytest.raises(FetchError):
        extract.html(b"\xff", "text/html")


def test_sitemap_index_and_invalid_or_entity_documents() -> None:
    index, urls = extract.sitemap(fixture.response(fixture.START + "index.xml", 1).body)
    assert index and len(urls) == 2
    index, urls = extract.sitemap(
        fixture.response(fixture.START + "nested.xml", 1).body
    )
    assert not index and urls == [fixture.START + "orphan"]
    for body in (
        b'<!DOCTYPE x [<!ENTITY boom SYSTEM "file:///etc/passwd">]><urlset/>',
        b"<not-sitemap/>",
        b"\xff",
        b"<urlset>",
    ):
        with pytest.raises(FetchError):
            extract.sitemap(body)


def test_oversized_href_is_omitted_instead_of_fetching_a_truncated_url() -> None:
    body = ('<main><a href="/' + "a" * 8192 + '">too long</a></main>').encode()
    observations, links = extract.html(body, "text/html")
    assert links == [] and observations["extraction_limited"] is True


def test_crawl_limits_deadline_and_no_scope_or_executable_arguments() -> None:
    assert CrawlInput().deadline_at is None
    assert CrawlInput(mode="quick").url_limit == 500
    for data in (
        {"project_id": "foreign"},
        {"start_url": "http://127.0.0.1/"},
        {"shell": "forbidden"},
        {"deadline_at": "2026-12-09T00:00:00"},
    ):
        with pytest.raises(ValidationError):
            CrawlInput.model_validate(data)
    for invalid_limits in (
        {"max_urls": True},
        {"max_urls": 50001},
        {"max_depth": -1},
        {"max_bytes": 0},
        {"max_documents": 1001},
    ):
        with pytest.raises(ValidationError):
            Limits.model_validate(invalid_limits)
    assert retry_delay("120", 1) == 120
    assert retry_delay("999999999", 1) == 3600
    assert retry_delay("invalid", 2) == 4
