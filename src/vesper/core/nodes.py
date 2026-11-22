"""The paired phone as a node: arriving at and leaving the places the owner named (2026-11-22, the
third of the OpenClaw-inspired features; documents/openclaw-features.md).

OpenClaw's phone "nodes" report location, camera and more to the assistant. vesper takes only what
it needs, and only by the owner's word:

- **places are names the owner gives** (``vesper places add home``). vesper never holds a
  coordinate: the phone's own automation app (Android's, Tasker, MacroDroid, Home Assistant's
  app) knows where home is and sends only "arrive home" or "leave work". A body that holds a
  latitude, a longitude or anything else is refused;
- **each ability is allowed one by one, per phone** (``vesper nodes allow PHONE location``), typed
  at the laptop. Allowing prints a node key once (its hash is kept), which the automation app
  sends as ``X-Vesper-Node``. A phone revoked (``vesper remote revoke``) loses its abilities;
- the event comes through the paired phone's own way in (``api/remote.refusal``: the owner's own
  tailnet login, over HTTPS, never Funnel) to ``POST /api/node/event``, at most ``RATE`` an hour.

What an event does: it is kept for ``KEEP_S`` (place, arrive or leave, the time; never where), and
the reminder alarm says the reminders waiting for it ("remind me to call mom when I get home",
``memory/reminders``), each once. Notifications and sharing from the phone exist already (W13's
push and the inbox), so "location" is the one new ability.
"""

import contextlib
import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any

from vesper.core.paths import data_dir

ABILITIES = {"location": "says when it arrives at or leaves a place you named"}
EVENTS = ("arrive", "leave")
HEADER = "x-vesper-node"
RATE = 30  # events an hour, per phone
KEEP_S = 30 * 60.0  # an event is acted on within half an hour of its arrival, then dropped
MAX_PLACES = 20
_PLACE = re.compile(r"^[a-z][a-z0-9'-]*(?: [a-z0-9'-]+){0,2}$")  # one to three plain words
_lock = threading.Lock()


def folder() -> Path:
    return data_dir() / "nodes"


def _read(name: str) -> dict[str, Any]:
    try:
        data = json.loads((folder() / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(name: str, data: dict[str, Any]) -> None:
    folder().mkdir(parents=True, exist_ok=True)
    temporary = folder() / f"{name}.tmp"
    temporary.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
    temporary.replace(folder() / name)


# ------------------------------------------------------------------ places
def place_name(name: str) -> str:
    """The name as kept ("Home " is "home"); ValueError for anything but one to three words."""
    cleaned = " ".join(str(name or "").lower().split())
    cleaned = re.sub(r"^(?:the|my)\s+", "", cleaned)
    if not _PLACE.match(cleaned) or len(cleaned) > 30:
        raise ValueError("a place is one to three plain words: home, work, the gym")
    return cleaned


def places() -> list[str]:
    found = _read("places.json").get("places")
    if not isinstance(found, list):
        return []
    kept = []
    for name in found:
        with contextlib.suppress(ValueError, TypeError):
            kept.append(place_name(name))
    return sorted(set(kept))


def add_place(name: str) -> str:
    name = place_name(name)
    with _lock:
        found = places()
        if name not in found:
            if len(found) >= MAX_PLACES:
                raise ValueError(f"{MAX_PLACES} places are kept already: remove one first")
            _write("places.json", {"places": sorted({*found, name})})
    return name


def remove_place(name: str) -> bool:
    name = place_name(name)
    with _lock:
        found = places()
        if name not in found:
            return False
        _write("places.json", {"places": [p for p in found if p != name]})
    return True


# ------------------------------------------------------------------ abilities, per phone
def _hash(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def abilities() -> dict[str, dict[str, Any]]:
    """{phone id: {ability: {"since": time}}}: never a key or its hash."""
    found = _read("nodes.json").get("devices")
    if not isinstance(found, dict):
        return {}
    return {device: {a: {"since": v.get("since")} for a, v in held.items() if a in ABILITIES
                     and isinstance(v, dict)}
            for device, held in found.items() if isinstance(held, dict)}  # fmt: skip


def allow(device: str, ability: str, *, now: float | None = None) -> str:
    """Allow one ability for one paired phone; the node key, shown once (its hash is kept)."""
    if ability not in ABILITIES:
        raise ValueError(f"the abilities are: {', '.join(ABILITIES)}")
    key = secrets.token_urlsafe(32)
    with _lock:
        data = _read("nodes.json")
        devices = data.setdefault("devices", {})
        devices.setdefault(device, {})[ability] = {
            "hash": _hash(key),
            "since": time.time() if now is None else now,
        }
        _write("nodes.json", data)
    return key


def deny(device: str, ability: str | None = None) -> bool:
    """One ability, or (None) every ability, of one phone: refused from its next event."""
    with _lock:
        data = _read("nodes.json")
        held = data.get("devices", {}).get(device)
        if not held:
            return False
        if ability is None:
            data["devices"].pop(device)
        elif held.pop(ability, None) is None:
            return False
        _write("nodes.json", data)
    return True


def _device_for(key: str, ability: str) -> str | None:
    if not key:
        return None
    wanted = _hash(key)
    for device, held in (_read("nodes.json").get("devices") or {}).items():
        stored = (held or {}).get(ability, {}).get("hash", "")
        if isinstance(stored, str) and hmac.compare_digest(stored, wanted):
            return device
    return None


# ------------------------------------------------------------------ the event
def event(body: Any, key: str, *, paired: Any = None, now: float | None = None,
          ) -> tuple[int, dict[str, Any]]:  # fmt: skip
    """``POST /api/node/event``: (status, reply). ``paired()`` lists the paired phones' ids."""
    from vesper.core import channels

    now = time.time() if now is None else now
    device = _device_for(key, "location")
    if device is None:
        channels.refused("phone", "unpaired")
        return 401, {"error": "this phone may not say where it is: vesper nodes allow PHONE "
                              "location, at the laptop"}  # fmt: skip
    if paired is not None and device not in paired():
        return 401, {"error": "this phone is no longer paired: pair it again, then allow it"}
    if not isinstance(body, dict) or set(body) - {"place", "event"}:
        return 400, {"error": "only {place, event}: vesper takes the name of a place, never "
                              "where it is"}  # fmt: skip
    try:
        place = place_name(body.get("place", ""))
    except ValueError as error:
        return 400, {"error": str(error)}
    kind = str(body.get("event", "")).lower()
    if kind not in EVENTS:
        return 400, {"error": "event is arrive or leave"}
    if place not in places():
        return 404, {"error": f"{place!r} is not a place you named: vesper places add {place}"}
    with _lock:
        data = _read("events.json")
        kept = [e for e in data.get("events", []) if isinstance(e, dict)
                and now - float(e.get("at", 0)) < 3600]  # fmt: skip
        if sum(e.get("device") == device for e in kept) >= RATE:
            channels.refused("phone", "rate")
            return 429, {"error": f"at most {RATE} events an hour"}
        kept.append({"place": place, "event": kind, "at": now, "device": device,
                     "id": secrets.token_hex(8)})  # fmt: skip
        _write("events.json", {"events": kept})
    return 200, {"ok": True, "place": place, "event": kind}


def recent(since: float, *, now: float | None = None) -> list[dict[str, Any]]:
    """Events after ``since`` and within ``KEEP_S``, oldest first: place, event, at, id."""
    now = time.time() if now is None else now
    found = []
    for item in _read("events.json").get("events", []):
        if not isinstance(item, dict):
            continue
        at = float(item.get("at", 0) or 0)
        if at > since and now - at <= KEEP_S:
            found.append({k: item.get(k) for k in ("place", "event", "at", "id")})
    return sorted(found, key=lambda e: e["at"])


def kept(*, now: float | None = None) -> list[dict[str, Any]]:
    """The events of the last hour (what the rate counts), newest first: place, event, at and the
    phone's id. For the page's Places view; never where anything is."""
    now = time.time() if now is None else now
    found = [
        {"place": e.get("place"), "event": e.get("event"), "at": float(e.get("at", 0) or 0),
         "device": e.get("device")}
        for e in _read("events.json").get("events", [])
        if isinstance(e, dict) and now - float(e.get("at", 0) or 0) < 3600
    ]  # fmt: skip
    return sorted(found, key=lambda e: -e["at"])


def forget_device(device: str) -> None:
    """A phone revoked: its abilities and its events go with it."""
    deny(device)
    with _lock:
        data = _read("events.json")
        events = [e for e in data.get("events", []) if e.get("device") != device]
        if len(events) != len(data.get("events", [])):
            _write("events.json", {"events": events})
