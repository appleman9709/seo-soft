"""Explicit closed synthetic website. No DNS, sockets, provider or real SEO data."""

from urllib.parse import urlsplit

from seo_optimus_backend.safe_fetch import Fetched

START = "https://example.com/"
NS = 'xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'


def response(url: str, attempt: int) -> Fetched:
    path = urlsplit(url).path
    status, content_type = 200, "text/html; charset=utf-8"
    headers: tuple[tuple[str, str], ...] = ()
    if path == "/robots.txt":
        content_type = "text/plain"
        body = "User-agent: *\nDisallow: /private\nAllow: /private/open\nSitemap: https://example.com/index.xml\n"
    elif path == "/index.xml":
        content_type = "application/xml"
        body = (
            f"<sitemapindex {NS}><sitemap><loc>{START}sitemap.xml</loc>"
            f"</sitemap><sitemap><loc>{START}nested.xml</loc>"
            "</sitemap></sitemapindex>"
        )
    elif path in {"/sitemap.xml", "/nested.xml"}:
        content_type = "application/xml"
        urls = (
            ("", "a", "%61#duplicate", "old", "private", "missing", "flaky")
            if path == "/sitemap.xml"
            else ("orphan",)
        )
        body = (
            f"<urlset {NS}>"
            + "".join(f"<url><loc>{START}{p}</loc></url>" for p in urls)
            + "</urlset>"
        )
    elif path == "/old":
        status, headers, body = 301, (("location", "/a"),), ""
    elif path == "/flaky" and attempt == 1:
        status, headers, body = (
            503,
            (("retry-after", "1"),),
            "Synthetic temporary failure",
        )
    elif path == "/":
        body = (
            '<html lang="ru"><head><title>Synthetic home</title>'
            '<meta name="description" content="Fixture only">'
            '<link rel="canonical" href="/">'
            '<link rel="alternate" hreflang="en" href="/a"></head>'
            '<body><h1>Synthetic fixture</h1><main><a href="/a">Page A</a>'
            '<a href="/%61#same">Page A</a><a href="/private">Forbidden</a>'
            '<a href="http://169.254.169.254/latest">Blocked target</a></main>'
            '<footer><a href="https://outside.example.org/">External</a></footer>'
            '<script type="application/ld+json">{"@context":"https://schema.org",'
            '"@type":"WebPage","name":"Synthetic fixture"}</script>'
            '<script>throw new Error("untrusted injection must never execute")'
            "</script></body></html>"
        )
    elif path in {"/a", "/orphan", "/flaky"}:
        body = (
            '<html><head><title>Synthetic page</title><meta name="robots" '
            'content="noindex,follow"></head><body><h1>Synthetic page</h1>'
            '<a href="/">Home</a></body></html>'
        )
        if path == "/a":
            body = body.replace(
                "</body>", '<script src="/assets/enrich.js"></script></body>'
            )
        headers = (("x-robots-tag", "noindex"),)
    else:
        status, body = 404, "<html><title>Synthetic missing</title></html>"
    return Fetched(url, status, content_type, body.encode(), headers)
