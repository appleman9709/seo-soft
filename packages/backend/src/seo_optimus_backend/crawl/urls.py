"""Conservative RFC3986 normalization; preserve query order and encoded slashes."""

import hashlib
import re
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

from seo_optimus_backend.safe_fetch import FetchError, Policy, canonical_host

UNRESERVED = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
)


def encoded(value: str, *, safe: str) -> str:
    if re.search(r"%(?![0-9a-fA-F]{2})", value):
        raise FetchError("FETCH_TARGET_INVALID")
    value = quote(value, safe=safe + "%")
    return re.sub(
        r"%([0-9a-fA-F]{2})",
        lambda m: (
            chr(int(m[1], 16))
            if chr(int(m[1], 16)) in UNRESERVED
            else "%" + m[1].upper()
        ),
        value,
    )


def normalize(value: str, base: str | None = None) -> str:
    if (
        len(value) > 8192
        or "\\" in value
        or any(ord(c) < 32 or ord(c) == 127 for c in value)
    ):
        raise FetchError("FETCH_TARGET_INVALID")
    value = value.strip()
    parsed = urlsplit(urljoin(base, value) if base else value)
    if (
        not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise FetchError("FETCH_TARGET_INVALID")
    host = canonical_host(parsed.hostname)
    path = encoded(parsed.path or "/", safe="/:@!$&'()*+,;=-._~")
    # RFC3986 remove_dot_segments, retaining empty segments and trailing slash.
    output: list[str] = []
    parts = path.split("/")
    for i, part in enumerate(parts):
        if part == "..":
            if len(output) > 1:
                output.pop()
            if i == len(parts) - 1:
                output.append("")
        elif part == ".":
            if i == len(parts) - 1:
                output.append("")
        else:
            output.append(part)
    path = "/".join(output) or "/"
    try:
        port = parsed.port
    except ValueError:
        raise FetchError("FETCH_TARGET_INVALID") from None
    if port is not None and port != (443 if parsed.scheme == "https" else 80):
        raise FetchError("FETCH_TARGET_INVALID")
    result = urlunsplit(
        (
            parsed.scheme,
            host,
            path,
            encoded(parsed.query, safe="/:?@!$&'()*+,;=-._~"),
            "",
        )
    )
    Policy(frozenset({host})).target(result)
    return result


def origin(url: str) -> str:
    parsed = urlsplit(url)
    return f"{parsed.scheme}://{parsed.netloc}"


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()
