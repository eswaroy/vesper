"""Authenticated local envelopes for sensitive W03 task state.

The trace-store key is already the owner's backed-up, vaulted 256-bit key.  This module uses
it only at the file boundary, derives a domain-separated AES-256 key, and writes a fresh
96-bit nonce for every envelope.  The envelope contains no plaintext metadata or secret.

This is deliberately small: it protects checkpoint JSON and spills, not arbitrary application
files.  A missing or wrong key fails closed and never returns partial plaintext.
"""

import hashlib
import secrets
from typing import Any

MAGIC = b"VESPER-PROTECTED\x00\x01"
NONCE_BYTES = 12
_DOMAIN = b"vesper:w03:task-state:v1\x00"


class ProtectionError(ValueError):
    """Sensitive state could not be sealed or opened."""


def sealed(value: bytes) -> bool:
    return value.startswith(MAGIC)


def seal(value: bytes, key: Any, *, aad: bytes) -> bytes:
    """Seal ``value`` with a fresh nonce; ``aad`` binds its role, never its content."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce = secrets.token_bytes(NONCE_BYTES)
    return MAGIC + nonce + AESGCM(_derived(key)).encrypt(nonce, value, aad)


def open_sealed(value: bytes, key: Any, *, aad: bytes) -> bytes:
    """Open one envelope, reporting no key or ciphertext detail on failure."""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if not sealed(value) or len(value) <= len(MAGIC) + NONCE_BYTES:
        raise ProtectionError("this is not protected vesper task state")
    nonce = value[len(MAGIC) : len(MAGIC) + NONCE_BYTES]
    ciphertext = value[len(MAGIC) + NONCE_BYTES :]
    try:
        return AESGCM(_derived(key)).decrypt(nonce, ciphertext, aad)
    except InvalidTag:
        raise ProtectionError("protected task state could not be opened") from None


def _derived(key: Any) -> bytes:
    raw = key.reveal() if hasattr(key, "reveal") else str(key)
    if len(raw) != 64 or any(char not in "0123456789abcdefABCDEF" for char in raw):
        raise ProtectionError("a protected checkpoint key is 64 hexadecimal characters")
    return hashlib.sha256(_DOMAIN + bytes.fromhex(raw)).digest()
