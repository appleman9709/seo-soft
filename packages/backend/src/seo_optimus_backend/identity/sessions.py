"""Exchange a managed OIDC gateway assertion for a revocable browser session."""

import hashlib
import json
import os
import re
from time import time
from urllib.parse import urlsplit

import jwt
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry

from seo_optimus_backend.config import ConfigurationError
from seo_optimus_backend.identity.auth import IdentityError, OIDCVerifier, Principal
from seo_optimus_backend.identity.repository import AccessError
from seo_optimus_backend.local import LocalServices

AUDIENCE = "seo-optimus-session"
MAX_SECONDS = 1800
# A gateway assertion cannot create two sessions, including after logout.
_CREATE = """
if not redis.call('SET', KEYS[1], 'used', 'NX', 'EX', ARGV[1]) then return 0 end
redis.call('SET', KEYS[2], ARGV[2], 'EX', ARGV[3])
return 1
"""


class BrowserSessions:
    def __init__(self, settings: LocalServices, issuer: str):
        try:
            url = urlsplit(issuer)
            if (
                settings.config.dev_auth_enabled
                or url.scheme != "https"
                or not url.hostname
                or url.username is not None
                or url.query
                or url.fragment
                or not issuer.isascii()
                or any(c.isspace() for c in issuer)
            ):
                raise ConfigurationError()
            keys: dict[str, jwt.PyJWK] = {}
            entries = json.loads(settings.oidc_jwks())["keys"]
            if not isinstance(entries, list) or not 1 <= len(entries) <= 16:
                raise ConfigurationError()
            for entry in entries:
                kid = entry["kid"]
                if (
                    not isinstance(kid, str)
                    or not kid
                    or kid in keys
                    or entry["kty"] != "RSA"
                    or entry.get("alg", "RS256") != "RS256"
                    or entry.get("use", "sig") != "sig"
                    or "d" in entry
                ):
                    raise ConfigurationError()
                key = jwt.PyJWK.from_dict(entry, algorithm="RS256")
                if not isinstance(key.key, RSAPublicKey) or key.key.key_size < 2048:
                    raise ConfigurationError()
                keys[kid] = key
        except (jwt.PyJWTError, ValueError, KeyError, TypeError, RecursionError):
            raise ConfigurationError() from None
        self.oidc = OIDCVerifier(issuer, AUDIENCE, keys)
        self.store = Redis(
            host="127.0.0.1",
            port=settings.config.redis_port,
            db=4,
            password=settings.redis_password(),
            socket_timeout=1,
            socket_connect_timeout=1,
            retry=Retry(NoBackoff(), 0),
        )

    @staticmethod
    def _key(handle: str) -> str:
        if not re.fullmatch("[0-9a-f]{64}", handle):
            raise IdentityError()
        return "oidc:session:" + hashlib.sha256(bytes.fromhex(handle)).hexdigest()

    def _validate(self, assertion: str, *, fresh: bool) -> tuple[Principal, str, int]:
        claims = self.oidc.verified_claims(assertion)
        exp, iat, jti, amr = (
            claims["exp"],
            claims["iat"],
            claims.get("jti"),
            claims.get("amr"),
        )
        now = int(time())
        if (
            type(exp) is not int
            or type(iat) is not int
            or not 0 < exp - iat <= 86400
            or exp <= now
            or not 0 <= now - iat <= (60 if fresh else MAX_SECONDS + 60)
            or not isinstance(jti, str)
            or not 1 <= len(jti) <= 256
            or not isinstance(amr, list)
            or not all(isinstance(method, str) for method in amr)
            or "mfa" not in amr
            or claims["aud"] != AUDIENCE
        ):
            raise IdentityError()
        return Principal(self.oidc.issuer, str(claims["sub"])), jti, exp - now

    def issue(self, assertion: str) -> tuple[str, int]:
        _, jti, remaining = self._validate(assertion, fresh=True)
        ttl = min(remaining, MAX_SECONDS)
        handle = os.urandom(32).hex()
        key = self._key(handle)
        replay = (
            "oidc:used:"
            + hashlib.sha256(json.dumps([self.oidc.issuer, jti]).encode()).hexdigest()
        )
        nonce = os.urandom(12)
        sealed = nonce + AESGCM(bytes.fromhex(handle)).encrypt(
            nonce, assertion.encode(), key.encode()
        )
        try:
            if self.store.eval(_CREATE, 2, replay, key, remaining, sealed, ttl) != 1:
                raise IdentityError()
        except RedisError:
            raise AccessError("SESSION_UNAVAILABLE", 503) from None
        return handle, ttl

    def verify(self, handle: str) -> Principal:
        key = self._key(handle)
        try:
            blob = self.store.get(key)
            if not isinstance(blob, bytes) or not 28 <= len(blob) <= 8220:
                raise IdentityError()
            assertion = AESGCM(bytes.fromhex(handle)).decrypt(
                blob[:12], blob[12:], key.encode()
            )
            return self._validate(assertion.decode(), fresh=False)[0]
        except RedisError:
            raise AccessError("SESSION_UNAVAILABLE", 503) from None
        except (ValueError, InvalidTag):
            raise IdentityError() from None

    def revoke(self, handle: str) -> None:
        try:
            self.store.delete(self._key(handle))
        except RedisError:
            raise AccessError("SESSION_UNAVAILABLE", 503) from None
