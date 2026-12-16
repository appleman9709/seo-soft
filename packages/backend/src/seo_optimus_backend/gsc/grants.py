"""Envelope encryption for project-bound Google grants. No provider SDK required."""

import os
from collections.abc import Callable
from typing import Protocol

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"GSC-GRANT-1:"


class VaultUnavailable(Exception):
    """Transient or configuration failure, never include a provider error."""


class KeyWrapper(Protocol):
    """Trusted server adapter. Wrapped keys must identify their key version."""

    def wrap(self, key: bytes, context: bytes) -> bytes: ...
    def unwrap(self, wrapped: bytes, context: bytes) -> bytes: ...


class LocalWrapper:
    def __init__(self, cipher: AESGCM):
        self.cipher = cipher

    def wrap(self, key: bytes, context: bytes) -> bytes:
        nonce = os.urandom(12)
        return nonce + self.cipher.encrypt(nonce, key, context)

    def unwrap(self, wrapped: bytes, context: bytes) -> bytes:
        return self.cipher.decrypt(wrapped[:12], wrapped[12:], context)


def prepare_seal(wrapper: KeyWrapper, name: str) -> Callable[[bytes], bytes]:
    """Secure the data key before exchanging a single-use OAuth code."""
    context = MAGIC + name.encode()
    key = AESGCM.generate_key(bit_length=256)
    wrapped = wrapper.wrap(key, context)
    if not 0 < len(wrapped) <= 3072:
        raise ValueError
    header = MAGIC + len(wrapped).to_bytes(2) + wrapped
    cipher = AESGCM(key)

    def encrypt(value: bytes) -> bytes:
        nonce = os.urandom(12)
        return header + nonce + cipher.encrypt(nonce, value, context + header)

    return encrypt


def seal(wrapper: KeyWrapper, name: str, value: bytes) -> bytes:
    return prepare_seal(wrapper, name)(value)


def unseal(wrapper: KeyWrapper, name: str, blob: bytes) -> bytes:
    start = len(MAGIC) + 2
    size = int.from_bytes(blob[len(MAGIC) : start])
    end = start + size
    if not blob.startswith(MAGIC) or not 0 < size <= 3072 or len(blob) < end + 28:
        raise ValueError
    context = MAGIC + name.encode()
    key = wrapper.unwrap(blob[start:end], context)
    if len(key) != 32:
        raise ValueError
    return AESGCM(key).decrypt(
        blob[end : end + 12], blob[end + 12 :], context + blob[:end]
    )


class VersionedWrapper:
    """Version zero is the original untagged LocalWrapper (read only)."""

    def __init__(self, keys: dict[int, bytes]):
        if (
            not keys
            or max(keys) <= 0
            or any(
                type(version) is not int or not 0 <= version < 2**32 or len(key) != 32
                for version, key in keys.items()
            )
            or len(set(keys.values())) != len(keys)
        ):
            raise ValueError("GSC_KEYRING_INVALID")
        self.current = max(keys)
        self.keys = {
            version: LocalWrapper(AESGCM(key)) for version, key in keys.items()
        }

    def wrap(self, key: bytes, context: bytes) -> bytes:
        tag = self.current.to_bytes(4)
        return tag + self.keys[self.current].wrap(key, context + tag)

    def unwrap(self, wrapped: bytes, context: bytes) -> bytes:
        if len(wrapped) == 60 and 0 in self.keys:
            return self.keys[0].unwrap(wrapped, context)
        version = int.from_bytes(wrapped[:4])
        if len(wrapped) != 64 or version == 0 or version not in self.keys:
            raise ValueError("GSC_KEY_VERSION_INVALID")
        return self.keys[version].unwrap(wrapped[4:], context + wrapped[:4])

    def is_current(self, blob: bytes) -> bool:
        # Only called after successful authentication of the complete envelope.
        return blob.startswith(MAGIC + (64).to_bytes(2) + self.current.to_bytes(4))
