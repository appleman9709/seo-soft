"""Opt-in AWS KMS wrapping for grant data keys. Never send a token to KMS."""

import hashlib
import re
from collections.abc import Callable, Sequence
from typing import Protocol, cast

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from seo_optimus_backend.gsc.grants import MAGIC, VaultUnavailable
from seo_optimus_backend.local import LocalServices

_ARN = re.compile(
    r"arn:aws:kms:([a-z0-9-]+):([0-9]{12}):key/"
    r"(?:[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}|mrk-[a-f0-9]{32})"
)
_PREFIX = b"KMS1"
_TAG_SIZE = len(_PREFIX) + 32
_ALGORITHM = "SYMMETRIC_DEFAULT"


class KmsClient(Protocol):
    def encrypt(self, **kwargs: object) -> dict[str, object]: ...
    def decrypt(self, **kwargs: object) -> dict[str, object]: ...
    def close(self) -> None: ...


def _client(settings: LocalServices, region: str) -> KmsClient:
    # Read short-lived credentials per operation so a replacement mount works
    # without restarting either process. No ambient profiles or metadata lookup.
    access, secret, token = settings.kms_credentials()
    return cast(
        KmsClient,
        boto3.session.Session().client(
            "kms",
            region_name=region,
            endpoint_url=f"https://kms.{region}.amazonaws.com",
            verify=True,
            aws_access_key_id=access,
            aws_secret_access_key=secret,
            aws_session_token=token,
            config=Config(
                connect_timeout=2,
                read_timeout=4,
                proxies={},
                retries={"total_max_attempts": 1},
            ),
        ),
    )


class AwsKmsWrapper:
    """The first configured key is current. Ciphertext never selects a new ARN."""

    def __init__(
        self, arns: Sequence[str], environment: str, factory: Callable[[str], KmsClient]
    ):
        if not 1 <= len(arns) <= 16 or not environment:
            raise ValueError("GSC_KMS_CONFIG_INVALID")
        self._keys: dict[bytes, str] = {}
        scope = None
        for arn in arns:
            match = _ARN.fullmatch(arn)
            if not match or (scope and scope != match.groups()):
                raise ValueError("GSC_KMS_CONFIG_INVALID")
            scope = match.groups()
            tag = _PREFIX + hashlib.sha256(arn.encode()).digest()
            if tag in self._keys:
                raise ValueError("GSC_KMS_CONFIG_INVALID")
            self._keys[tag] = arn
        assert scope
        self._region = scope[0]
        try:
            regions = boto3.session.Session().get_available_regions("kms")
        except BotoCoreError:
            raise ValueError("GSC_KMS_REGION_INVALID") from None
        if self._region not in regions:
            raise ValueError("GSC_KMS_REGION_INVALID")
        self._current = next(iter(self._keys))
        self._environment = environment
        self._factory = factory

    @classmethod
    def configured(cls, settings: LocalServices, arns: list[str]) -> "AwsKmsWrapper":
        settings.kms_credentials()
        return cls(
            arns, settings.config.environment, lambda region: _client(settings, region)
        )

    def _request(
        self, tag: bytes, context: bytes, value: bytes, *, encrypt: bool
    ) -> bytes:
        arn = self._keys.get(tag)
        if not arn:
            raise ValueError("GSC_KMS_UNKNOWN_KEY")
        params = {
            "KeyId": arn,
            "EncryptionAlgorithm": _ALGORITHM,
            "EncryptionContext": {
                "purpose": "seo-optimus-gsc-grant-v1",
                "environment": self._environment,
                "binding": hashlib.sha256(context + tag).hexdigest(),
            },
        }
        try:
            client = self._factory(self._region)
            try:
                response = (
                    client.encrypt(**params, Plaintext=value)
                    if encrypt
                    else client.decrypt(**params, CiphertextBlob=value)
                )
            finally:
                client.close()
            output = response.get("CiphertextBlob" if encrypt else "Plaintext")
            if (
                response.get("KeyId") != arn
                or response.get("EncryptionAlgorithm") != _ALGORITHM
                or not isinstance(output, bytes)
                or not (
                    0 < len(output) <= 3072 - _TAG_SIZE
                    if encrypt
                    else len(output) == 32
                )
            ):
                raise VaultUnavailable()
            return output
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in {
                "InvalidCiphertextException",
                "IncorrectKeyException",
            }:
                raise ValueError("GSC_CREDENTIAL_INVALID") from None
            raise VaultUnavailable() from None
        except Exception:
            raise VaultUnavailable() from None

    def wrap(self, key: bytes, context: bytes) -> bytes:
        if len(key) != 32:
            raise ValueError("GSC_DATA_KEY_INVALID")
        return self._current + self._request(self._current, context, key, encrypt=True)

    def unwrap(self, wrapped: bytes, context: bytes) -> bytes:
        if not _TAG_SIZE < len(wrapped) <= 3072:
            raise ValueError("GSC_KMS_BLOB_INVALID")
        return self._request(
            wrapped[:_TAG_SIZE], context, wrapped[_TAG_SIZE:], encrypt=False
        )

    def is_current(self, blob: bytes) -> bool:
        # unseal authenticates the entire header before this check.
        return blob.startswith(self._current, len(MAGIC) + 2)
