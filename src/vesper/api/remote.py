"""The owner's phone, over their own tailnet (2026-10-18, feature 12 of the engineer features;
documents/engineer-features.md section 12, decision 12 of documents/ui-frontend-decision.md).

**vesper still listens on 127.0.0.1 only**: nothing here opens a port or binds an address. The
owner's own Tailscale, installed by them on the laptop and the phone, runs ``tailscale serve``,
which takes HTTPS from devices signed in to their tailnet (with a certificate for the laptop's
tailnet name) and passes it on to 127.0.0.1, keeping the address asked for (``Host``) and adding
who asked (``Tailscale-User-Login``; it strips any such header a client sends). vesper takes what
arrives that way only while the owner has switched it on (``vesper remote on``, typed at a
terminal), and only when every one of these holds (``refusal``):

1. **the address** is exactly the tailnet name the owner gave, and the page's own (``Origin``
   ``https://<name>``, ``Sec-Fetch-Site`` same-origin), over HTTPS (``X-Forwarded-Proto``);
2. **who**: ``Tailscale-User-Login`` is the owner's own login. A Funnel request (the public
   internet: ``Tailscale-Funnel-Request``) carries no login and is refused by name; so is a tagged
   device, which carries none either;
3. **a token this pairing gave the phone**: a short code shown on the laptop's page (``:phone``),
   typed on the phone within ``CODE_S`` (two minutes), at most ``TRIES`` wrong tries. The token
   gives full access for ``IDLE_S`` (eight hours) unused and until ``vesper ui`` stops, then only
   lets the phone hand things in until it unlocks (``Pairing``, W13). It ends when the owner unpairs
   or revokes it, and when remote access is turned off (or on again: ``since``).

**What a phone may do** is what the laptop's page does, through the same calls and the same
gate, with these differences: what always asks (IRREVERSIBLE, ALWAYS_CONFIRM: a sent mail, a
public post, an MCP tool, a promoted trigger) is never confirmed from it (``safety/confirm.PHONE``:
its own requests are declined without asking, and a laptop request's question of that kind is
refused when answered from the phone); the laptop's microphone and wake word stay the laptop's;
turning triggers back on after the kill switch, launch codes and pairing are the laptop's. Its
requests are ``ui_remote`` in the trace. Nothing here is logged; a token is kept only as its hash
(``devices.json``), and the pairing code in this process's memory only.

**Push-to-talk from the phone** (2026-10-19, decision 13 of documents/ui-frontend-decision.md,
the owner's yes): off until the owner types ``vesper remote voice on`` (``turn_voice``), kept
in this file beside remote access and off again whenever remote access is switched off or on
again, so a phone never regains a microphone silently. The phone's own calls are
``api/talk.py``'s; ``/api/voice/`` stays the laptop's.
"""

import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CODE_S = 120.0  # a pairing code is typed within two minutes of being shown
TRIES = 5  # wrong codes before the code shown is void
IDLE_S = 8 * 3600.0  # a phone unused this long, or a restart: only hands things in until unlocked
CAPTURE_IDLE_S = 30 * 86400.0  # a phone unused this long pairs again
TOUCH_EVERY_S = 60.0  # how often a phone's use reaches the file
STEP_UP_S = 90.0  # a fingerprint for one question answers it within this
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTVWXYZ23456789"  # no 0/O, 1/I/L, U: read off a screen, typed
CODE_LENGTH = 8
_HOST = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+ts\.net$")
_LOGIN = re.compile(r"^[^\s@]{1,128}@[^\s@]{1,253}$")
# Calls a phone may never make: the laptop's microphone, its launch codes, pairing more phones.
# (The phone's own push-to-talk is ``/api/talk/``: api/talk.py.)
LAPTOP_ONLY = ("/api/launch", "/api/voice/", "/api/remote/code", "/api/remote/status",
               "/api/remote/revoke", "/api/remote/devices",
               "/api/remote/forget",
               "/api/places")  # phones' ids and abilities, like pairing (2026-11-22)  # fmt: skip
PAIR_PATH = "/api/remote/pair"
# The phone's automation app saying it arrived at or left a place the owner named (2026-11-22,
# core/nodes.py): it holds no phone token, only a node key the handler checks (X-Vesper-Node).
NODE_PATH = "/api/node/event"
# What a known phone may do with no unlocking: hand things in, and prove who it is.
CAPTURE_PATHS = ("/api/inbox/add", "/api/inbox/file", "/api/inbox/voice",
                 "/api/remote/passkey/begin",
                 "/api/remote/passkey/finish", "/api/remote/level")  # fmt: skip


def default_dir() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "remote"


@dataclass(frozen=True, slots=True)
class Settings:
    host: str  # the laptop's tailnet name, as the phone's browser asks for it
    login: str  # the owner's Tailscale login: the only one let in
    since: float  # when it was last switched on: tokens from before are void

    @property
    def origin(self) -> str:
        return f"https://{self.host}"


class SettingsError(ValueError):
    """A tailnet name or login that cannot be the owner's."""


def tailnet_name(host: str) -> str:
    """The laptop's tailnet name as kept, or SettingsError (also the Android wrapper's build,
    core/androidapp.py, which writes it into the app)."""
    host = host.strip().lower().rstrip(".")
    if not _HOST.fullmatch(host):
        raise SettingsError(
            "the laptop's tailnet name ends in .ts.net (Tailscale's admin console, Machines), "
            "such as laptop.tail1234.ts.net"
        )
    return host


def checked(host: str, login: str) -> tuple[str, str]:
    """The name and login as kept, or SettingsError saying what is wrong with them."""
    host, login = tailnet_name(host), login.strip()
    if not _LOGIN.fullmatch(login):
        raise SettingsError(
            "the login is the one Tailscale shows for you, such as you@gmail.com or you@github"
        )
    return host, login


def _path() -> Path:
    return default_dir() / "settings.json"


def turn_on(host: str, login: str, *, now: float | None = None) -> Settings:
    """Switch remote access on for this tailnet name and login (written atomically)."""
    host, login = checked(host, login)
    settings = Settings(host, login, time.time() if now is None else now)
    _write({"enabled": True, "host": host, "login": login, "since": settings.since})
    return settings


def turn_off(*, now: float | None = None) -> None:
    """Switch it off: every phone is refused from the next call (the settings are re-read), and
    its microphone with it (``voice``: switched on again only by typing it)."""
    current = _read()
    current.update({"enabled": False, "since": time.time() if now is None else now,
                    "voice": False})  # fmt: skip
    _write(current)


def turn_voice(on: bool) -> None:
    """Push-to-talk from the paired phone on or off (``vesper remote voice on|off``, decision
    13). Only while remote access is on: ``turn_on`` starts every run of it with voice off, so
    switching remote access off or on again turns the phone's microphone off too."""
    if on and current() is None:
        raise SettingsError("remote access is off: switch it on first (vesper remote on)")
    data = _read()
    data["voice"] = bool(on)
    _write(data)


def voice_on() -> bool:
    """May the paired phone use its microphone now? Remote access on, and the owner's typed yes
    since it was last switched on (a file this code did not write says no)."""
    return current() is not None and _read().get("voice") is True


def current() -> Settings | None:
    """The settings in force, or None while remote access is off (or was never set up)."""
    data = _read()
    if not data.get("enabled"):
        return None
    try:
        host, login = checked(str(data.get("host") or ""), str(data.get("login") or ""))
        return Settings(host, login, float(data.get("since") or 0.0))
    except (SettingsError, TypeError, ValueError):
        return None  # a file this code did not write is never trusted


def described() -> dict[str, Any]:
    """For `vesper remote status` and the laptop's `:phone` view: names, never a token."""
    data = _read()
    return {"on": bool(data.get("enabled")) and current() is not None,
            "host": data.get("host"), "login": data.get("login"),
            "since": data.get("since"), "voice": voice_on()}  # fmt: skip


_cache: dict[str, Any] = {"stamp": None, "data": {}}
_cache_lock = threading.Lock()


def _read() -> dict[str, Any]:
    """The settings file, re-read only when it changed (a stat a call: remote access turned off
    at a terminal is in force at the phone's next call)."""
    path = _path()
    try:
        stat = path.stat()
        stamp = (str(path), stat.st_mtime_ns, stat.st_size)
    except OSError:
        return {}
    with _cache_lock:
        if _cache["stamp"] == stamp:
            return dict(_cache["data"])
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    with _cache_lock:
        _cache["stamp"], _cache["data"] = stamp, data
    return dict(data)


def _write(data: dict[str, Any]) -> None:
    folder = default_dir()
    folder.mkdir(parents=True, exist_ok=True)
    temporary = folder / "settings.json.tmp"
    temporary.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8", newline="\n")
    temporary.replace(folder / "settings.json")


# ------------------------------------------------------------------ the address and who asks
def addressed(headers: dict[str, str], settings: Settings | None) -> bool:
    """Is this call for the tailnet name (so the phone's rules apply, not the laptop's)?"""
    return settings is not None and _host(headers) == settings.host


def _host(headers: dict[str, str]) -> str:
    host = headers.get("host", "").strip().lower()
    return host[:-4] if host.endswith(":443") else host


def refusal(
    path: str, headers: dict[str, str], pairing: "Pairing", settings: Settings,
    *, now: float | None = None,
) -> tuple[int, str] | None:  # fmt: skip
    """Why a call from the tailnet is refused, as (status, words); None when it may go ahead.
    ``headers`` are lower-cased names. Pure but for the pairing's clock, so tests drive it."""
    if _host(headers) != settings.host:
        return 403, "this name is not the one remote access was switched on for"
    if headers.get("tailscale-funnel-request"):
        return 403, "vesper is never served to the public internet (Tailscale Funnel)"
    if headers.get("x-forwarded-proto", "") != "https":
        return 403, "only through tailscale serve, over HTTPS"
    login = headers.get("tailscale-user-login", "").lower().encode()
    if not login or not hmac.compare_digest(login, settings.login.lower().encode()):
        return 403, "only the owner's own devices, signed in to their tailnet"
    origin = headers.get("origin")
    if origin is not None and origin != settings.origin:
        return 403, "a request from another site is refused"
    site = headers.get("sec-fetch-site")
    if (
        site is not None
        and site not in ("same-origin", "none")
        and not opened_from_a_link(path, headers)
    ):
        return 403, "a request from another site is refused"
    if any(path == p or (p.endswith("/") and path.startswith(p)) for p in LAPTOP_ONLY):
        return 403, "that is done on the laptop"
    if not path.startswith("/api/") or path in (PAIR_PATH, NODE_PATH):
        return None
    from vesper.api.access import TOKEN_HEADER

    sent = headers.get(TOKEN_HEADER, "")
    if path in CAPTURE_PATHS:
        if pairing.known(sent, settings.since, now=now):
            return None
        return 401, "pair this phone again: a code from the laptop's page (:phone)"
    if pairing.valid(sent, settings.since, now=now):
        return None
    if pairing.known(sent, settings.since, now=now):
        return 423, "unlock this phone first: what you send is kept, the rest waits for you"
    return 401, "pair this phone again: a code from the laptop's page (:phone)"


def opened_from_a_link(path: str, headers: dict[str, str]) -> bool:
    """The owner tapped a link to the page in another app or site (found live, 2026-10-19: the
    phone's browser marks that navigation cross-site, and the page was refused). Only the page
    itself, opened whole in the tab (never framed, never fetched), and with no Origin: a form
    another site posts carries one. What the page then asks for is same-origin and needs the
    phone's token, so a link opens a page that can do nothing until the phone is paired."""
    return (
        not path.startswith("/api/")
        and headers.get("origin") is None
        and headers.get("sec-fetch-mode") == "navigate"
        and headers.get("sec-fetch-dest") == "document"
    )


# ------------------------------------------------------------------ pairing
class Pairing:
    """The pairing code on show and the phones paired.

    Since W13 a phone stays known across a restart: the owner's idea is a task sent while the
    laptop is away, and a laptop that rebooted must not lock their phone out. So there are two
    levels, and the old rule survives as the higher one:

    - **known**: a token this laptop gave, unused for less than ``CAPTURE_IDLE_S``. Only its hash
      is kept on disk (``devices.json``). A known phone may hand things in (``CAPTURE_PATHS``) and
      nothing else: no reading, no running, no answering.
    - **full**: known, and paired or unlocked **in this run**, used within ``IDLE_S``. In memory
      only, so a restart or eight idle hours drop back to known. Unlocked by a fresh pairing code,
      or by the phone's fingerprint once it has enrolled one (``api/passkey.py``).

    Revoking (``vesper remote revoke N``, the laptop's page) takes effect from the phone's next
    call: the file is re-read when it changes, so a terminal reaches a running ``vesper ui``."""

    def __init__(self, *, clock: Any = time.time) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._code: str | None = None
        self._code_until = 0.0
        self._tries = 0
        self._devices: dict[str, dict[str, Any]] = {}  # id -> its record, the token only hashed
        self._full: dict[str, float] = {}  # id -> last used, this run only
        self._stepped: dict[str, tuple[str, float]] = {}  # id -> (purpose proved, until)
        self._stamp: tuple[int, int] | None = None
        # resolved once: finding vesper's folder costs ~1 ms (resolve and the sync check),
        # and the phone's every call reads the file's stamp
        self._path = default_dir() / "devices.json"
        self._load()

    # -------------------------------------------------------- the file
    def _file(self) -> Path:
        return self._path

    def _load(self) -> None:
        path = self._file()
        try:
            stat = path.stat()
        except OSError:
            self._devices, self._stamp = {}, None
            return
        stamp = (stat.st_mtime_ns, stat.st_size)
        if stamp == self._stamp:
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        held = data.get("devices") if isinstance(data, dict) else None
        self._devices = {d["id"]: d for d in held or [] if isinstance(d, dict) and "id" in d
                         and "hash" in d}  # fmt: skip
        self._full = {k: v for k, v in self._full.items() if k in self._devices}
        self._stamp = stamp

    def _save(self) -> None:
        folder = self._path.parent
        folder.mkdir(parents=True, exist_ok=True)
        temporary = folder / "devices.json.tmp"
        temporary.write_text(json.dumps({"devices": list(self._devices.values())}, indent=1) + "\n",
                             encoding="utf-8", newline="\n")  # fmt: skip
        temporary.replace(self._file())
        stat = self._file().stat()
        self._stamp = (stat.st_mtime_ns, stat.st_size)

    @staticmethod
    def _hashed(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def _find(self, sent: str, since: float, now: float) -> dict[str, Any] | None:
        """The device this token belongs to, still good; a lapsed one is removed for good."""
        self._load()
        changed = False
        for key, device in list(self._devices.items()):
            if device["paired"] < since or now - device["used"] > CAPTURE_IDLE_S:
                del self._devices[key]
                self._full.pop(key, None)
                changed = True
        if changed:
            self._save()
        if not sent:
            return None
        wanted = self._hashed(sent)
        for device in self._devices.values():
            if hmac.compare_digest(wanted, device["hash"]):
                return device
        return None

    def _touch(self, device: dict[str, Any], now: float) -> None:
        if now - device["used"] >= TOUCH_EVERY_S:  # not one disk write per call
            device["used"] = now
            self._save()

    # -------------------------------------------------------- pairing with a code
    def new_code(self) -> tuple[str, float]:
        """A code for one phone, and how many seconds it lasts. A new one voids the last."""
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
        with self._lock:
            self._code, self._code_until, self._tries = code, self._clock() + CODE_S, 0
        return f"{code[:4]}-{code[4:]}", CODE_S

    def pair(self, typed: str, since: float) -> str | None:
        """A token for the right code typed in time; None otherwise. The code works once, and
        ``TRIES`` wrong ones void it (a new one is shown on the laptop)."""
        typed = re.sub(r"[\s-]", "", str(typed or "")).upper()
        with self._lock:
            now = self._clock()
            if self._code is None or now > self._code_until:
                self._code = None
                return None
            if not hmac.compare_digest(typed.encode(), self._code.encode()):
                self._tries += 1
                if self._tries >= TRIES:
                    self._code = None
                return None
            self._code = None
            self._load()
            token = secrets.token_urlsafe(32)
            key = secrets.token_hex(4)
            self._devices[key] = {"id": key, "hash": self._hashed(token),
                                  "paired": max(now, since), "used": now}  # fmt: skip
            self._full[key] = now
            self._save()
            return token

    # -------------------------------------------------------- the two levels
    def known(self, sent: str, since: float, *, now: float | None = None) -> bool:
        """May this phone hand something in? Using it keeps it known."""
        with self._lock:
            moment = self._clock() if now is None else now
            device = self._find(sent, since, moment)
            if device is None:
                return False
            self._touch(device, moment)
            return True

    def valid(self, sent: str, since: float, *, now: float | None = None) -> bool:
        """A phone with full access: paired or unlocked this run, used within ``IDLE_S``. Using
        it keeps it so."""
        with self._lock:
            moment = self._clock() if now is None else now
            device = self._find(sent, since, moment)
            if device is None:
                return False
            used = self._full.get(device["id"])
            if used is None or moment - used > IDLE_S:
                self._full.pop(device["id"], None)
                return False
            self._full[device["id"]] = moment
            self._touch(device, moment)
            return True

    def alive(self, sent: str, since: float, *, now: float | None = None) -> bool:
        """``valid`` without counting as use: an open event stream asks at every event and
        ping, so switching off, unpairing or ``IDLE_S`` without a call ends it too."""
        with self._lock:
            moment = self._clock() if now is None else now
            device = self._find(sent, since, moment)
            if device is None:
                return False
            used = self._full.get(device["id"])
            return used is not None and moment - used <= IDLE_S

    def device_id(self, sent: str, since: float) -> str | None:
        with self._lock:
            device = self._find(sent, since, self._clock())
            return device["id"] if device is not None else None

    # -------------------------------------------------------- the fingerprint
    def passkey(self, device_id: str) -> dict[str, Any] | None:
        with self._lock:
            self._load()
            device = self._devices.get(device_id)
            return dict(device["passkey"]) if device and device.get("passkey") else None

    def enroll(self, device_id: str, credential: dict[str, Any]) -> None:
        with self._lock:
            self._load()
            self._devices[device_id]["passkey"] = credential
            self._save()

    def proved(self, device_id: str, purpose: str, count: int) -> None:
        """A verified fingerprint: its counter kept, and what it proved. ``unlock`` gives full
        access; ``answer:<question>`` lets this phone answer that one question, briefly."""
        with self._lock:
            self._load()
            device = self._devices.get(device_id)
            if device is None or not device.get("passkey"):
                return
            device["passkey"]["count"] = count
            self._save()
            now = self._clock()
            self._full[device_id] = now  # any fresh fingerprint is the owner, here, now
            self._stepped[device_id] = (purpose, now + STEP_UP_S)

    def may_approve(self, sent: str, question_id: str, since: float) -> bool:
        """May this phone say go ahead to this question? With a fingerprint enrolled, only just
        after proving it for exactly this question, and only once. Without one, as before W13."""
        with self._lock:
            device = self._find(sent, since, self._clock())
            if device is None:
                return False
            if not device.get("passkey"):
                return True
            purpose, until = self._stepped.pop(device["id"], ("", 0.0))
            return purpose == f"answer:{question_id}" and self._clock() <= until

    # -------------------------------------------------------- the list
    def forget(self) -> int:
        """Unpair every phone (the laptop's "Unpair phones"); how many were paired."""
        with self._lock:
            self._load()
            count = len(self._devices)
            self._devices.clear()
            self._full.clear()
            self._stepped.clear()
            self._code = None
            self._save()
        return count

    def revoke(self, device_id: str) -> bool:
        """One phone, at once: a lost phone is refused from its next call."""
        with self._lock:
            self._load()
            if self._devices.pop(device_id, None) is None:
                return False
            self._full.pop(device_id, None)
            self._stepped.pop(device_id, None)
            self._save()
            return True

    def ids(self) -> set[str]:
        """The paired phones' ids (core/nodes.py checks an event's phone is still one)."""
        with self._lock:
            self._load()
            return set(self._devices)

    def listing(self) -> list[dict[str, Any]]:
        """Each phone, for the owner: ids and times, never a hash."""
        with self._lock:
            self._load()
            return [{"id": d["id"], "paired": d["paired"], "used": d["used"],
                     "fingerprint": bool(d.get("passkey")),
                     "full": d["id"] in self._full}
                    for d in sorted(self._devices.values(), key=lambda d: d["paired"])]  # fmt: skip

    @property
    def phones(self) -> int:
        with self._lock:
            self._load()
            now = self._clock()
            return sum(1 for used in self._full.values() if now - used <= IDLE_S)
