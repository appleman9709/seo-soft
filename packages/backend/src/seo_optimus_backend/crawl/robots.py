"""RFC9309 groups/merge/longest-match and bounded non-backtracking wildcards."""

from dataclasses import dataclass
from urllib.parse import unquote_to_bytes, urlsplit

from seo_optimus_backend.crawl.urls import encoded
from seo_optimus_backend.safe_fetch import FetchError

TOKEN = "seo-optimus"


@dataclass(frozen=True)
class Robots:
    rules: tuple[tuple[bool, str], ...]
    sitemaps: tuple[str, ...]
    delay: float = 1.0

    def allowed(self, url: str) -> bool:
        parsed = urlsplit(url)
        path = parsed.path or "/"
        if path == "/robots.txt":
            return True
        if parsed.query:
            path += "?" + parsed.query
        path = encoded(path, safe="/:?@!&'()+,;=-._~")
        best = (-1, True)
        for allow, pattern in self.rules:
            if matches(pattern, path):
                specificity = len(
                    unquote_to_bytes(pattern.rstrip("$").replace("*", ""))
                )
                best = max(best, (specificity, allow))
        return best[1]


def matches(pattern: str, path: str) -> bool:
    end = pattern.endswith("$")
    parts = pattern.removesuffix("$").split("*")
    if not path.startswith(parts[0]):
        return False
    cursor = len(parts[0])
    for i, part in enumerate(parts[1:], 1):
        if end and i == len(parts) - 1:
            return path.endswith(part) and len(path) - len(part) >= cursor
        index = path.find(part, cursor)
        if index < 0:
            return False
        cursor = index + len(part)
    return not end or cursor == len(path)


def parse(text: str) -> Robots:
    if len(text.encode()) > 2 * 1024 * 1024:
        raise FetchError("CRAWL_ROBOTS_LIMIT")
    groups: list[tuple[list[str], list[tuple[bool, str]], list[float]]] = []
    agents: list[str] = []
    rules: list[tuple[bool, str]] = []
    delays: list[float] = []
    in_rules = False
    sitemaps: list[str] = []
    for line in text.lstrip("\ufeff").splitlines():
        key, sep, value = line.split("#", 1)[0].partition(":")
        if not sep:
            continue
        key, value = key.strip().lower(), value.strip()
        if key == "user-agent":
            if in_rules:
                groups.append((agents, rules, delays))
                agents, rules, delays, in_rules = [], [], [], False
            agents.append(value.lower())
        elif key in {"allow", "disallow"} and agents:
            in_rules = True
            if value.startswith("/"):
                try:
                    rules.append(
                        (key == "allow", encoded(value, safe="/:?@!$&'()*+,;=-._~"))
                    )
                except FetchError:
                    continue
        elif key == "sitemap" and len(sitemaps) < 100:
            sitemaps.append(value)
        elif key == "crawl-delay" and agents:
            # Conservative common extension; never speed up below 1 request/s.
            try:
                delay = float(value)
                if delay > 3600:
                    raise FetchError("CRAWL_ROBOTS_DELAY_LIMIT")
                if 1 <= delay <= 3600:
                    delays.append(delay)
            except ValueError:
                pass
    groups.append((agents, rules, delays))
    selected = [g for g in groups if TOKEN in g[0]]
    if not selected:
        selected = [g for g in groups if "*" in g[0]]
    return Robots(
        tuple(rule for g in selected for rule in g[1]),
        tuple(sitemaps),
        max([1.0, *(d for g in selected for d in g[2])]),
    )
