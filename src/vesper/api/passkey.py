"""The phone's fingerprint, by WebAuthn (W13, documents/phone-continuity.md section 4).

A phone stays known across restarts now, so holding its token must not be enough to approve
anything: a stolen, unlocked phone could. The phone proves its owner with a passkey held in its own
hardware, for one question or to unlock the page. The fingerprint never leaves the phone; this side
keeps a public key and checks a signature. Nothing here talks to any service.

No library: the checks are the short list the WebAuthn specification gives for a relying party that
asks for no attestation, on ``cryptography``, already a dependency. ``none`` attestation is what is
asked for, so the enrollment trusts the pairing code that let the phone get here, not a vendor.
"""

import base64
import hashlib
import json
import secrets
import struct
import threading
import time
from dataclasses import dataclass
from typing import Any

CHALLENGE_S = 120.0
_USER_PRESENT, _USER_VERIFIED, _ATTESTED = 0x01, 0x04, 0x40
ES256 = -7


class PasskeyError(ValueError):
    """The phone's answer did not prove what it had to: refused, and why, in a few words."""


def encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode(text: str) -> bytes:
    try:
        return base64.urlsafe_b64decode(str(text) + "=" * (-len(str(text)) % 4))
    except ValueError as error:
        raise PasskeyError("not base64url") from error


# ------------------------------------------------------------------ CBOR, as WebAuthn uses it
def _cbor(data: bytes, at: int = 0, depth: int = 0) -> tuple[Any, int]:
    if depth > 8:
        raise PasskeyError("nested too deep")
    try:
        first = data[at]
    except IndexError as error:
        raise PasskeyError("truncated") from error
    major, minor = first >> 5, first & 0x1F
    at += 1
    if minor < 24:
        value = minor
    elif minor in (24, 25, 26, 27):
        size = 1 << (minor - 24)
        if at + size > len(data):
            raise PasskeyError("truncated")
        value = int.from_bytes(data[at : at + size], "big")
        at += size
    else:
        raise PasskeyError("indefinite lengths are not used here")
    if major == 0:
        return value, at
    if major == 1:
        return -1 - value, at
    if major in (2, 3):
        if at + value > len(data):
            raise PasskeyError("truncated")
        piece = data[at : at + value]
        return (piece if major == 2 else piece.decode("utf-8", "replace")), at + value
    if major == 4:
        items = []
        for _ in range(min(value, 64)):
            item, at = _cbor(data, at, depth + 1)
            items.append(item)
        return items, at
    if major == 5:
        mapping = {}
        for _ in range(min(value, 64)):
            key, at = _cbor(data, at, depth + 1)
            item, at = _cbor(data, at, depth + 1)
            mapping[key] = item
        return mapping, at
    raise PasskeyError("an unexpected CBOR type")


# ------------------------------------------------------------------ the checks
@dataclass(frozen=True, slots=True)
class AuthData:
    flags: int
    count: int
    credential_id: bytes = b""
    key: dict[int, Any] | None = None


def _auth_data(raw: bytes, host: str) -> AuthData:
    if len(raw) < 37:
        raise PasskeyError("too short")
    if not secrets.compare_digest(raw[:32], hashlib.sha256(host.encode()).digest()):
        raise PasskeyError("made for another site")
    flags = raw[32]
    count = struct.unpack(">I", raw[33:37])[0]
    if not flags & _USER_PRESENT or not flags & _USER_VERIFIED:
        raise PasskeyError("the phone did not check it was you")
    if not flags & _ATTESTED:
        return AuthData(flags, count)
    if len(raw) < 55:
        raise PasskeyError("too short")
    length = struct.unpack(">H", raw[53:55])[0]
    credential = raw[55 : 55 + length]
    if len(credential) != length or not credential:
        raise PasskeyError("no credential")
    key, _ = _cbor(raw, 55 + length)
    return AuthData(flags, count, credential, key if isinstance(key, dict) else None)


def _client_data(raw: bytes, kind: str, challenge: str, origin: str) -> None:
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise PasskeyError("unreadable") from error
    if not isinstance(data, dict) or data.get("type") != kind:
        raise PasskeyError("the wrong kind of answer")
    if not secrets.compare_digest(str(data.get("challenge", "")).encode(), challenge.encode()):
        raise PasskeyError("not an answer to this question")
    if data.get("origin") != origin:
        raise PasskeyError("from another site")
    if data.get("crossOrigin") is True:
        raise PasskeyError("from another site")


def enroll_options(host: str, device_id: str, challenge: str) -> dict[str, Any]:
    return {
        "challenge": challenge,
        "rp": {"id": host, "name": "vesper"},
        "user": {"id": encode(device_id.encode()), "name": "owner", "displayName": "vesper owner"},
        "pubKeyCredParams": [{"type": "public-key", "alg": ES256}],
        "authenticatorSelection": {"authenticatorAttachment": "platform",
                                   "userVerification": "required",
                                   "residentKey": "discouraged"},
        "attestation": "none",
        "timeout": int(CHALLENGE_S * 1000),
    }  # fmt: skip


def assert_options(host: str, credential_id: str, challenge: str) -> dict[str, Any]:
    return {
        "challenge": challenge,
        "rpId": host,
        "allowCredentials": [{"type": "public-key", "id": credential_id,
                              "transports": ["internal"]}],
        "userVerification": "required",
        "timeout": int(CHALLENGE_S * 1000),
    }  # fmt: skip


def verify_enrollment(answer: dict[str, Any], challenge: str, origin: str, host: str) -> dict:
    """The stored credential: an id, the public point, the counter."""
    _client_data(decode(answer.get("clientDataJSON", "")), "webauthn.create", challenge, origin)
    attested, _ = _cbor(decode(answer.get("attestationObject", "")))
    if not isinstance(attested, dict) or not isinstance(attested.get("authData"), bytes):
        raise PasskeyError("no authenticator data")
    found = _auth_data(attested["authData"], host)
    key = found.key
    if not key or key.get(1) != 2 or key.get(3) != ES256 or key.get(-1) != 1:
        raise PasskeyError("not a P-256 key")
    x, y = key.get(-2), key.get(-3)
    if not isinstance(x, bytes) or not isinstance(y, bytes) or len(x) != 32 or len(y) != 32:
        raise PasskeyError("not a P-256 key")
    return {"id": encode(found.credential_id), "x": encode(x), "y": encode(y),
            "count": found.count}  # fmt: skip


def verify_assertion(answer: dict[str, Any], challenge: str, origin: str, host: str,
                     credential: dict[str, Any]) -> int:  # fmt: skip
    """The authenticator's new counter, or ``PasskeyError``: a signature by the enrolled key over
    this challenge, for this site, with the owner verified, and never a replayed counter."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec

    if answer.get("credentialId") != credential["id"]:
        raise PasskeyError("not the key enrolled on this phone")
    client = decode(answer.get("clientDataJSON", ""))
    authenticator = decode(answer.get("authenticatorData", ""))
    _client_data(client, "webauthn.get", challenge, origin)
    found = _auth_data(authenticator, host)
    if found.count and found.count <= int(credential.get("count") or 0):
        raise PasskeyError("an old answer, replayed")
    numbers = ec.EllipticCurvePublicNumbers(
        int.from_bytes(decode(credential["x"]), "big"),
        int.from_bytes(decode(credential["y"]), "big"), ec.SECP256R1(),
    )  # fmt: skip
    try:
        numbers.public_key().verify(decode(answer.get("signature", "")),
                                    authenticator + hashlib.sha256(client).digest(),
                                    ec.ECDSA(hashes.SHA256()))  # fmt: skip
    except (InvalidSignature, ValueError) as error:
        raise PasskeyError("the signature does not hold") from error
    return found.count


class Challenges:
    """One live challenge per phone and purpose, briefly, in memory, used once."""

    def __init__(self, *, clock: Any = time.time) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._held: dict[tuple[str, str], tuple[str, float]] = {}

    def new(self, device_id: str, purpose: str) -> str:
        value = encode(secrets.token_bytes(32))
        with self._lock:
            now = self._clock()
            self._held = {k: v for k, v in self._held.items() if v[1] > now}
            self._held[(device_id, purpose)] = (value, now + CHALLENGE_S)
        return value

    def take(self, device_id: str, purpose: str) -> str | None:
        with self._lock:
            found = self._held.pop((device_id, purpose), None)
            return found[0] if found and found[1] > self._clock() else None
