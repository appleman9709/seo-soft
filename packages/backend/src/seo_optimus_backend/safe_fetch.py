"""Public, scoped GET only. No ambient proxies, cookies, credentials or retries.

Not a crawler: robots/rate/frontier policy belongs to T06. No browser transport is
registered; JS must remain disabled until isolated egress enforcement exists.
"""

import http.client
import ipaddress
import re
import socket
import ssl
from collections.abc import Callable
from dataclasses import dataclass
from threading import Timer
from time import monotonic
from urllib.parse import urljoin, urlsplit

import dns.exception
import dns.resolver


class FetchError(Exception):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def public_ip(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value)
        # Reject transition/mapped forms as well as all non-global ranges.
        return (
            address.is_global
            and not address.is_multicast
            and not address.is_reserved
            and not (
                isinstance(address, ipaddress.IPv6Address)
                and (
                    address.is_site_local
                    or address.ipv4_mapped is not None
                    or address.sixtofour is not None
                    or address.teredo is not None
                    or address in ipaddress.ip_network("64:ff9b::/96")
                    or address in ipaddress.ip_network("64:ff9b:1::/48")
                )
            )
        )
    except ValueError:
        return False


def canonical_host(value: str) -> str:
    try:
        host = value.encode("idna").decode("ascii").lower()
        labels = host.split(".")
        if (
            len(host) > 253
            or len(labels) < 2
            or not re.fullmatch(r"[a-z]{2,63}|xn--[a-z0-9-]{2,59}", labels[-1])
            or any(
                not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", x)
                for x in labels
            )
            or host.endswith((".localhost", ".local", ".internal", ".test", ".invalid"))
        ):
            raise ValueError
        return host
    except (UnicodeError, ValueError):
        raise FetchError("FETCH_TARGET_INVALID") from None


def resolve_public(host: str) -> tuple[str, ...]:
    resolver = dns.resolver.Resolver()
    addresses: list[str] = []
    try:
        for kind in ("A", "AAAA"):
            try:
                answer = resolver.resolve(host, kind, lifetime=2.0, search=False)
            except dns.resolver.NoAnswer:
                continue
            addresses.extend(str(row) for row in answer)
        if not 1 <= len(addresses) <= 16 or not all(public_ip(x) for x in addresses):
            raise FetchError("FETCH_ADDRESS_BLOCKED")
        return tuple(addresses)
    except dns.exception.DNSException:
        raise FetchError("FETCH_DNS_FAILED") from None


@dataclass(frozen=True)
class Policy:
    hosts: frozenset[str]
    max_bytes: int = 2 * 1024 * 1024
    redirects: int = 5
    timeout: float = 5.0

    def __post_init__(self) -> None:
        if (
            not self.hosts
            or any(canonical_host(x) != x for x in self.hosts)
            or not 1 <= self.max_bytes <= 10 * 1024 * 1024
            or not 0 <= self.redirects <= 5
            or not 0 < self.timeout <= 10
        ):
            raise FetchError("FETCH_POLICY_INVALID")

    def target(self, url: str) -> tuple[str, int, bool, str]:
        try:
            if (
                len(url) > 8192
                or "\\" in url
                or any(ord(c) <= 32 or ord(c) == 127 for c in url)
            ):
                raise ValueError
            parsed = urlsplit(url)
            if (
                parsed.scheme not in ("http", "https")
                or parsed.username is not None
                or parsed.password is not None
                or parsed.fragment
                or not parsed.hostname
            ):
                raise ValueError
            host = canonical_host(parsed.hostname)
            if host not in self.hosts:
                raise FetchError("FETCH_SCOPE_BLOCKED")
            secure = parsed.scheme == "https"
            port = parsed.port or (443 if secure else 80)
            if port != (443 if secure else 80):
                raise ValueError
            path = parsed.path or "/"
            if parsed.query:
                path += "?" + parsed.query
            path.encode("ascii")  # Caller must percent-encode non-ASCII paths.
            return host, port, secure, path
        except (ValueError, UnicodeError):
            raise FetchError("FETCH_TARGET_INVALID") from None


class PinnedConnection(http.client.HTTPConnection):
    def __init__(
        self, host: str, port: int, address: str, secure: bool, timeout: float
    ) -> None:
        super().__init__(host, port, timeout=timeout)
        self.address, self.secure = address, secure

    def connect(self) -> None:
        if not public_ip(self.address):
            raise FetchError("FETCH_ADDRESS_BLOCKED")
        family = socket.AF_INET6 if ":" in self.address else socket.AF_INET
        raw = socket.socket(family, socket.SOCK_STREAM)
        try:
            raw.settimeout(self.timeout)
            # Numeric address passed directly to socket.connect: no second DNS lookup.
            raw.connect((self.address, self.port))
            if ipaddress.ip_address(raw.getpeername()[0]) != ipaddress.ip_address(
                self.address
            ):
                raise FetchError("FETCH_PEER_MISMATCH")
            self.sock = (
                ssl.create_default_context().wrap_socket(raw, server_hostname=self.host)
                if self.secure
                else raw
            )
        except BaseException:
            raw.close()
            raise


@dataclass(frozen=True)
class Fetched:
    url: str
    status: int
    content_type: str
    body: bytes
    headers: tuple[tuple[str, str], ...] = ()


Resolver = Callable[[str], tuple[str, ...]]
Connector = Callable[[str, int, str, bool, float], http.client.HTTPConnection]


def fetch(
    url: str,
    policy: Policy,
    *,
    resolver: Resolver = resolve_public,
    connector: Connector = PinnedConnection,
    follow_redirects: bool = True,
) -> Fetched:
    """Internal adapter; policy comes from authorized registry, never LLM args."""
    for hop in range(policy.redirects + 1):
        host, port, secure, path = policy.target(url)
        addresses = resolver(host)
        if not 1 <= len(addresses) <= 16 or not all(public_ip(x) for x in addresses):
            raise FetchError("FETCH_ADDRESS_BLOCKED")
        connection = connector(host, port, addresses[0], secure, policy.timeout)
        deadline = monotonic() + policy.timeout

        def expire(current: http.client.HTTPConnection) -> None:
            active_socket = current.sock
            if active_socket is not None:
                try:
                    active_socket.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            current.close()

        timer = Timer(policy.timeout, expire, args=(connection,))
        timer.daemon = True
        timer.start()
        try:
            connection.request(
                "GET",
                path,
                headers={
                    "Host": host,
                    "User-Agent": "SEO-Optimus/1.0",
                    "Accept-Encoding": "identity",
                    "Connection": "close",
                },
            )
            response = connection.getresponse()
            if follow_redirects and response.status in (301, 302, 303, 307, 308):
                location = response.getheader("Location")
                if not location or hop == policy.redirects:
                    raise FetchError("FETCH_REDIRECT_LIMIT")
                target = urljoin(url, location)
                # No HTTPS downgrade. Revalidate scope/address before the next GET.
                if secure and urlsplit(target).scheme != "https":
                    raise FetchError("FETCH_REDIRECT_BLOCKED")
                policy.target(target)
                url = target
                continue
            encoding = response.getheader("Content-Encoding", "identity")
            if encoding != "identity":
                raise FetchError("FETCH_ENCODING_BLOCKED")
            length = response.getheader("Content-Length")
            if length is not None and (
                not re.fullmatch(r"[0-9]{1,10}", length)
                or int(length) > policy.max_bytes
            ):
                raise FetchError("FETCH_BYTE_LIMIT")
            body = response.read(policy.max_bytes + 1)
            if monotonic() >= deadline:
                raise FetchError("FETCH_TIMEOUT")
            if len(body) > policy.max_bytes:
                raise FetchError("FETCH_BYTE_LIMIT")
            if len(response.getheader("Location", "")) > 8192:
                raise FetchError("FETCH_REDIRECT_BLOCKED")
            return Fetched(
                url,
                response.status,
                response.getheader("Content-Type", "application/octet-stream")[:128],
                body,
                tuple(
                    (name, value[:8192])
                    for name in ("location", "x-robots-tag", "retry-after")
                    if (value := response.getheader(name)) is not None
                ),
            )
        except (OSError, http.client.HTTPException):
            raise FetchError("FETCH_UNAVAILABLE") from None
        finally:
            timer.cancel()
            connection.close()
    raise FetchError("FETCH_REDIRECT_LIMIT")
