"""Offline Google RISC verification for quarantined refresh grants only."""

import base64
import hashlib
import hmac
import json
import os
import stat
from collections.abc import Callable
from pathlib import Path
from uuid import UUID

import jwt
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey

from seo_optimus_backend.config import ConfigurationError

TOKEN_REVOKED = "https://schemas.openid.net/secevent/oauth/event-type/token-revoked"
MAX_EVENT = 16384
# The digest is only needed for a verified event, avoiding unnecessary KMS calls.
Digest = Callable[[], bytes]
ReceiptSource = Callable[[UUID, UUID, Digest], bool]


class InvalidReceipt(Exception):
    """Do not surface provider claims, token identifiers or paths."""


def token_digest(token: str) -> bytes:
    return hashlib.sha512(hashlib.sha512(token.encode()).digest()).digest()


class RiscReceipts:
    def __init__(self, inbox: Path, issuer: str, audience: str, jwks: str):
        if (
            issuer
            not in {
                "https://accounts.google.com",
                "https://accounts.google.com/",
                "accounts.google.com",
            }
            or not audience
        ):
            raise ConfigurationError()
        self.inbox = inbox
        self.issuer = issuer
        self.audience = audience
        self.keys: dict[str, RSAPublicKey] = {}
        try:
            keys = json.loads(jwks)["keys"]
            if not isinstance(keys, list) or not 1 <= len(keys) <= 16:
                raise ValueError
            for entry in keys:
                kid = entry["kid"]
                if (
                    not isinstance(kid, str)
                    or not kid
                    or kid in self.keys
                    or entry["kty"] != "RSA"
                    or entry.get("alg", "RS256") != "RS256"
                    or entry.get("use", "sig") != "sig"
                    or "d" in entry
                ):
                    raise ValueError
                key = jwt.PyJWK.from_dict(entry, algorithm="RS256").key
                if not isinstance(key, RSAPublicKey) or key.key_size < 2048:
                    raise ValueError
                self.keys[kid] = key
        except (KeyError, TypeError, ValueError, jwt.PyJWTError):
            raise ConfigurationError() from None

    def _event(self, project: UUID, grant: UUID) -> bytes | None:
        # Filenames are constructed from scoped SQL identities, never event data.
        directory = os.open(self.inbox, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            info = os.fstat(directory)
            if info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise PermissionError
            try:
                fd = os.open(
                    f"{project}.{grant}.jwt",
                    os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                    dir_fd=directory,
                )
            except FileNotFoundError:
                return None
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(fd)
                if (
                    not stat.S_ISREG(info.st_mode)
                    or info.st_uid != os.getuid()
                    or info.st_mode & 0o077
                    or info.st_nlink != 1
                    or info.st_size > MAX_EVENT
                ):
                    raise InvalidReceipt()
                data = stream.read(MAX_EVENT + 1)
                if not data or len(data) > MAX_EVENT:
                    raise InvalidReceipt()
                return data.strip()
        finally:
            os.close(directory)

    def __call__(self, project: UUID, grant: UUID, digest: Digest) -> bool:
        event = self._event(project, grant)
        if event is None:
            return False
        try:
            header = jwt.get_unverified_header(event)
            if header.get("alg") != "RS256" or any(
                k in header for k in ("crit", "jwk", "jku", "x5u", "x5c")
            ):
                raise InvalidReceipt()
            claims = jwt.decode(
                event,
                self.keys[header["kid"]],
                algorithms=["RS256"],
                audience=self.audience,
                issuer=self.issuer,
                options={"require": ["iss", "aud", "iat", "jti", "events"]},
            )
            if (
                not claims["jti"]
                or type(claims["iat"]) is not int
                or not isinstance(claims["events"], dict)
            ):
                raise InvalidReceipt()
            if TOKEN_REVOKED not in claims["events"]:
                return False
            subject = claims["events"][TOKEN_REVOKED]["subject"]
            if not isinstance(subject, dict):
                raise InvalidReceipt()
            if (
                subject.get("token_type") != "refresh_token"
                or subject.get("token_identifier_alg") != "hash_base64_sha512_sha512"
                or subject.get("subject_type", "token") != "token"
            ):
                return False
            encoded = subject["token"]
            if not isinstance(encoded, str) or len(encoded) not in (86, 88):
                raise InvalidReceipt()
            padded = encoded + "=" * (-len(encoded) % 4)
            alphabet = b"-_" if "-" in encoded or "_" in encoded else None
            if alphabet and ("+" in encoded or "/" in encoded):
                raise InvalidReceipt()
            actual = base64.b64decode(padded, altchars=alphabet, validate=True)
            if (
                len(actual) != 64
                or base64.b64encode(actual, altchars=alphabet).decode() != padded
            ):
                raise InvalidReceipt()
        except (
            jwt.PyJWTError,
            KeyError,
            TypeError,
            ValueError,
            OverflowError,
            RecursionError,
        ):
            raise InvalidReceipt() from None
        return hmac.compare_digest(actual, digest())
