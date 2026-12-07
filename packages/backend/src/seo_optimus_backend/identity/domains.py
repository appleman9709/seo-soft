"""Bounded DNS TXT proof. Queries the configured recursive resolver, never a website."""

from secrets import compare_digest
from typing import Protocol

import dns.exception
import dns.resolver


class TXTResolver(Protocol):
    def __call__(self, hostname: str, /) -> list[str]: ...


def resolve_txt(hostname: str) -> list[str]:
    try:
        answer = dns.resolver.resolve(
            "_seo-optimus." + hostname, "TXT", lifetime=3, search=False
        )
        if len(answer) > 20:
            return []
        return [
            record.to_text().replace('"', "").replace(" ", "")
            for record in answer
            if len(record.to_text()) <= 512
        ]
    except (dns.exception.DNSException, OSError):
        return []


def matches_proof(hostname: str, token: str, resolver: TXTResolver) -> bool:
    expected = "seo-optimus-verification=" + token
    return any(compare_digest(value, expected) for value in resolver(hostname))
