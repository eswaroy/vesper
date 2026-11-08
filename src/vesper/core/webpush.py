"""A phone notification that says nothing (W13, the owner's answer of 2026-11-07).

Android's notifications arrive through Google, and the owner accepted that on one condition: no
content. So **the push has no body at all**. Web Push needs encryption only for a payload; with
none, what Google carries is that this phone should wake, and when. The service worker then shows
one fixed line, and the words are read from vesper itself, over the tailnet, once the page opens.
Vesper's name for the laptop is not sent either: the signed claim names the project, not the host.

The signing key is vesper's own (VAPID, RFC 8292), made here and kept in the vault. Subscriptions
are what the phone's browser gave: an address at Google with an opaque id, only ever one of
``PUSH_HOSTS``. Off until the owner presses "Notify this phone", per phone.
"""

import base64
import contextlib
import json
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

SECRET = "push_vapid_key"  # noqa: S105 - the vault's name for it, not a secret
PUSH_HOSTS = frozenset({"fcm.googleapis.com", "android.googleapis.com"})
TTL_S = 3600  # a phone off for longer gets nothing later: its page says it all when opened
CLAIM_S = 12 * 3600
SUBJECT = "https://github.com/eswaroy/vesper"
MAX_SUBSCRIPTIONS = 8
vault_factory: Any = None  # tests replace it; default: the owner's vault
client_factory: Any = None


class PushError(ValueError):
    """A subscription or key vesper will not use, in words to show."""


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _path() -> Path:
    from vesper.api.remote import default_dir

    return default_dir() / "push.json"


def _vault() -> Any:
    if vault_factory is not None:
        return vault_factory()
    from vesper.safety.secrets import SecretsVault

    return SecretsVault()


def _read() -> list[dict[str, str]]:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    held = data.get("subscriptions") if isinstance(data, dict) else None
    return [s for s in held or [] if isinstance(s, dict) and isinstance(s.get("endpoint"), str)]


def _write(subscriptions: list[dict[str, str]]) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"subscriptions": subscriptions}, indent=1) + "\n",
                         encoding="utf-8", newline="\n")  # fmt: skip
    temporary.replace(path)


def _private_key() -> Any:
    """The signing key, made once and kept in the vault."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    vault = _vault()
    held = None
    with contextlib.suppress(Exception):
        held = vault.require([SECRET])[SECRET].reveal()
    if held:
        return serialization.load_pem_private_key(held.encode("ascii"), password=None)
    key = ec.generate_private_key(ec.SECP256R1())
    vault.set(SECRET, key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("ascii"))  # fmt: skip
    return key


def public_key() -> str:
    """What the phone's browser is given to subscribe: the public point, base64url."""
    from cryptography.hazmat.primitives import serialization

    raw = _private_key().public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )  # fmt: skip
    return _b64(raw)


def checked_endpoint(endpoint: Any) -> str:
    """An https address at a push service vesper knows; anything else is refused, because a push
    goes wherever this says, signed, and a phone's page must not be able to point it elsewhere."""
    if not isinstance(endpoint, str) or len(endpoint) > 1024:
        raise PushError("that is not a push subscription")
    parts = urlsplit(endpoint)
    if parts.scheme != "https" or parts.hostname not in PUSH_HOSTS or parts.port or parts.username:
        raise PushError("notifications go only through Google's push service here")
    return endpoint


def subscribe(endpoint: Any, device_id: str) -> None:
    address = checked_endpoint(endpoint)
    held = [s for s in _read() if s["endpoint"] != address and s.get("device") != device_id]
    _write([*held, {"endpoint": address, "device": device_id}][-MAX_SUBSCRIPTIONS:])


def unsubscribe(device_id: str) -> int:
    held = _read()
    kept = [s for s in held if s.get("device") != device_id]
    if len(kept) != len(held):
        _write(kept)
    return len(held) - len(kept)


def subscribed() -> int:
    return len(_read())


def _signed(endpoint: str, key: Any, now: float) -> str:
    """The VAPID claim for one push service: who signs, for whom, until when. ES256 in JOSE form."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

    parts = urlsplit(endpoint)
    header = _b64(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
    claim = _b64(json.dumps({"aud": f"{parts.scheme}://{parts.hostname}",
                             "exp": int(now + CLAIM_S), "sub": SUBJECT},
                            separators=(",", ":")).encode())  # fmt: skip
    message = f"{header}.{claim}"
    r, s = decode_dss_signature(key.sign(message.encode("ascii"), ec.ECDSA(hashes.SHA256())))
    return f"{message}.{_b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"


def wake_phones(*_shown: Any, resolve: Any = None, now: float | None = None) -> bool | None:
    """The attention hub's phone channel: every subscribed phone told to wake. Whatever a notice
    says is not passed on. A subscription the service says has gone is dropped. False when none
    was reached, so the hub records a failed channel; None when no phone asked to be told."""
    from vesper.capabilities.tools import web

    subscriptions = _read()
    if not subscriptions:
        return None
    moment = time.time() if now is None else now
    key = _private_key()
    public = public_key()
    client = client_factory() if client_factory is not None else web.open_client("*/*")
    reached = 0
    gone: set[str] = set()
    try:
        for held in subscriptions:
            endpoint = held["endpoint"]
            with contextlib.suppress(Exception):  # one phone's failure is not the others'
                status = web.post_nothing(
                    client, checked_endpoint(endpoint), resolve=resolve,
                    headers={"Authorization":
                             f"vapid t={_signed(endpoint, key, moment)},k={public}",
                             "TTL": str(TTL_S), "Urgency": "high"},
                )  # fmt: skip
                if status in (404, 410):
                    gone.add(endpoint)
                elif 200 <= status < 300:
                    reached += 1
    finally:
        if client_factory is None:
            client.close()
    if gone:
        _write([s for s in subscriptions if s["endpoint"] not in gone])
    return reached > 0
