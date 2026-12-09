"""Synthetic transport/attack fixtures. No external sites or live network calls."""

import http.client
import socket
import ssl
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import Mock

import pytest

from seo_optimus_backend.safe_fetch import (
    FetchError,
    PinnedConnection,
    Policy,
    canonical_host,
    fetch,
    public_ip,
)


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "0.0.0.0",
        "10.0.0.1",
        "169.254.169.254",
        "172.16.0.1",
        "192.168.1.1",
        "100.64.0.1",
        "192.0.2.1",
        "224.0.0.1",
        "255.255.255.255",
        "::1",
        "::",
        "fc00::1",
        "fec0::1",
        "fe80::1",
        "ff02::1",
        "2001:db8::1",
        "::ffff:8.8.8.8",
        "64:ff9b::808:808",
        "2002:0808:0808::1",
        "2130706433",
        "0x7f000001",
        "0177.0.0.1",
    ],
)
def test_non_public_and_transition_addresses_fail(address: str) -> None:
    assert not public_ip(address)


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://example.com/",
        "http://127.0.0.1",
        "http://[::1]",
        "http://2130706433",
        "http://0x7f.1",
        "http://example.com:8080",
        "https://example.com:80",
        "https://user:secret@example.com/",
        "https://@example.com/",
        "https://example.com\\@evil.com/",
        "https://example.com\r\nX-Key:secret",
        "https://example.com/#fragment",
        "https://example.com./",
        "https://example%2ecom/",
        "https://evil.com/",
        "https://sub.example.com/",
    ],
)
def test_unsafe_urls_rejected_before_any_dns(url: str) -> None:
    resolver = Mock(side_effect=AssertionError("No DNS for blocked URL"))
    with pytest.raises(FetchError):
        fetch(url, Policy(frozenset({"example.com"})), resolver=resolver)
    resolver.assert_not_called()


def test_pin_and_tls_use_numeric_peer_and_original_hostname(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raw = Mock()
    raw.getpeername.return_value = ("8.8.8.8", 443)
    factory = Mock(return_value=raw)
    context = Mock()
    monkeypatch.setattr(socket, "socket", factory)
    monkeypatch.setattr(ssl, "create_default_context", Mock(return_value=context))
    connection = PinnedConnection("example.com", 443, "8.8.8.8", True, 1)
    connection.connect()
    factory.assert_called_once_with(socket.AF_INET, socket.SOCK_STREAM)
    raw.connect.assert_called_once_with(("8.8.8.8", 443))
    context.wrap_socket.assert_called_once_with(raw, server_hostname="example.com")
    raw.getpeername.return_value = ("127.0.0.1", 443)
    with pytest.raises(FetchError, match="FETCH_PEER_MISMATCH"):
        connection.connect()
    raw.close.assert_called()


def test_mixed_dns_is_blocked_before_connect_and_unicode_host_is_exact() -> None:
    connector = Mock(side_effect=AssertionError("No connection"))
    with pytest.raises(FetchError, match="FETCH_ADDRESS_BLOCKED"):
        fetch(
            "https://example.com",
            Policy(frozenset({"example.com"})),
            resolver=lambda _: ("8.8.8.8", "::1"),
            connector=connector,
        )
    connector.assert_not_called()
    assert canonical_host("ПРИМЕР.РФ") == "xn--e1afmkfd.xn--p1ai"
    assert public_ip("2606:4700:4700::1111")


@pytest.fixture
def local_fixture() -> Iterator[ThreadingHTTPServer]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

        def do_GET(self) -> None:
            if self.path in {"/redirect", "/outside", "/private", "/downgrade"}:
                self.send_response(302)
                target = {
                    "/redirect": "/ok",
                    "/outside": "http://evil.com/",
                    "/private": "http://127.0.0.1/",
                    "/downgrade": "http://example.com/",
                }[self.path]
                self.send_header("Location", target)
                self.end_headers()
                return
            self.send_response(200)
            if self.path == "/compressed":
                self.send_header("Content-Encoding", "gzip")
            self.end_headers()
            try:
                if self.path == "/slow":
                    for _ in range(20):
                        self.wfile.write(b"x")
                        self.wfile.flush()
                        threading.Event().wait(0.02)
                else:
                    self.wfile.write(b"synthetic-public-body")
            except (BrokenPipeError, ConnectionResetError):
                pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_bounded_real_http_and_rebinding(local_fixture: ThreadingHTTPServer) -> None:
    # Explicit synthetic connector maps a validated public host to our test server.
    def connector(
        host: str, port: int, address: str, secure: bool, timeout: float
    ) -> http.client.HTTPConnection:
        assert host == "example.com" and address == "8.8.8.8"
        return http.client.HTTPConnection(
            "127.0.0.1", local_fixture.server_port, timeout=timeout
        )

    policy = Policy(frozenset({"example.com"}))
    resolver = Mock(return_value=("8.8.8.8",))
    result = fetch(
        "http://example.com/redirect", policy, resolver=resolver, connector=connector
    )
    assert result.body == b"synthetic-public-body" and result.url.endswith("/ok")
    assert resolver.call_count == 2
    resolver.reset_mock()
    single = fetch(
        "http://example.com/redirect",
        policy,
        resolver=resolver,
        connector=connector,
        follow_redirects=False,
    )
    assert single.status == 302 and single.url.endswith("/redirect")
    assert dict(single.headers)["location"] == "/ok"
    assert resolver.call_count == 1
    resolver.side_effect = [("8.8.8.8",), ("127.0.0.1",)]
    with pytest.raises(FetchError, match="FETCH_ADDRESS_BLOCKED"):
        fetch(
            "http://example.com/redirect",
            policy,
            resolver=resolver,
            connector=connector,
        )
    for path in ("outside", "private", "compressed"):
        with pytest.raises(FetchError):
            fetch(
                f"http://example.com/{path}",
                policy,
                resolver=lambda _: ("8.8.8.8",),
                connector=connector,
            )
    with pytest.raises(FetchError, match="FETCH_BYTE_LIMIT"):
        fetch(
            "http://example.com/ok",
            Policy(policy.hosts, max_bytes=2),
            resolver=lambda _: ("8.8.8.8",),
            connector=connector,
        )
    with pytest.raises(FetchError):
        fetch(
            "http://example.com/slow",
            Policy(policy.hosts, timeout=0.05),
            resolver=lambda _: ("8.8.8.8",),
            connector=connector,
        )
