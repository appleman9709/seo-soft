"""Offline, pinned-key JWT validation; never follow token-supplied URLs."""

from dataclasses import dataclass
from time import time
from typing import Protocol
from uuid import NAMESPACE_URL, UUID, uuid5

import jwt

DEV_ISSUER = "urn:seo-optimus:local-mock"
AUDIENCE = "seo-optimus-api"
DEV_ACCOUNTS = ("owner", "colleague")


class IdentityError(Exception):
    pass


@dataclass(frozen=True)
class Principal:
    issuer: str
    subject: str

    @property
    def user_id(self) -> UUID:
        return uuid5(NAMESPACE_URL, self.issuer + "\n" + self.subject)


class TokenVerifier(Protocol):
    def verify(self, token: str) -> Principal: ...


@dataclass(frozen=True)
class OIDCVerifier:
    issuer: str
    audience: str
    keys: dict[str, jwt.PyJWK]

    def verify(self, token: str) -> Principal:
        claims = self.verified_claims(token)
        return Principal(self.issuer, str(claims["sub"]))

    def verified_claims(self, token: str) -> dict[str, object]:
        try:
            if len(token) > 8192:
                raise IdentityError()
            header = jwt.get_unverified_header(token)
            if header.get("alg") != "RS256" or any(
                k in header for k in ("crit", "jwk", "jku", "x5u", "x5c")
            ):
                raise IdentityError()
            key = self.keys[header["kid"]]
            if key.algorithm_name != "RS256":
                raise IdentityError()
            claims = jwt.decode(
                token,
                key.key,
                algorithms=["RS256"],
                issuer=self.issuer,
                audience=self.audience,
                options={"require": ["iss", "aud", "exp", "iat", "sub"]},
            )
            subject = claims["sub"]
            if not isinstance(subject, str) or not 1 <= len(subject) <= 256:
                raise IdentityError()
            return claims
        except (
            jwt.PyJWTError,
            KeyError,
            TypeError,
            ValueError,
            OverflowError,
            RecursionError,
        ):
            raise IdentityError() from None


@dataclass(frozen=True)
class DevVerifier:
    """Explicit local-only mock. Never used as an OIDC key fallback."""

    key: str

    def issue(self, account: str) -> str:
        if account not in DEV_ACCOUNTS:
            raise IdentityError()
        now = int(time())
        return jwt.encode(
            {
                "iss": DEV_ISSUER,
                "aud": AUDIENCE,
                "sub": account,
                "iat": now,
                "exp": now + 1800,
            },
            self.key,
            algorithm="HS256",
        )

    def verify(self, token: str) -> Principal:
        try:
            if len(token) > 4096:
                raise IdentityError()
            claims = jwt.decode(
                token,
                self.key,
                algorithms=["HS256"],
                issuer=DEV_ISSUER,
                audience=AUDIENCE,
                options={"require": ["iss", "aud", "exp", "iat", "sub"]},
            )
            if claims["sub"] not in DEV_ACCOUNTS:
                raise IdentityError()
            return Principal(DEV_ISSUER, claims["sub"])
        except (
            jwt.PyJWTError,
            KeyError,
            TypeError,
            ValueError,
            OverflowError,
            RecursionError,
        ):
            raise IdentityError() from None
