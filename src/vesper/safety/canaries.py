"""Canaries (signature capability S2): decoy identifiers that prove the egress paths hold.

``vesper canaries plant`` makes one made-up value of every kind the egress gate detects (a card
number in a test range, an Aadhaar and a PAN of the right shape, a US SSN, an address under the
reserved ``.invalid`` domain, a phone number in the range kept for fiction, a key in GitHub's
token format), and, when the owner names a folder, a decoy file there that holds them. Every
value is generated at random on this machine; none is derived from anything of the owner's.

**The matcher is independent of the gate's own rules.** It looks for the planted values
exactly (digits whatever their separators, letters whatever their case, percent-encoded,
base64-wrapped, inside a MIME message), so a bug that sent something past the classifier, or
a path that forgot to classify, still meets it. It runs at the places everything leaving the
machine already passes: ``EgressGate.check`` and ``.check_address`` (every model call through
``core/providers.stream_chat``, every address ``capabilities/tools/web.py`` fetches, every
search query, typed page text and browser address), the bodies ``web.py`` sends, and the MCP
arguments and results. The local model is not an outgoing path.

A sighting stops the request (``CanarySighted``, an ``EgressBlockedError``: every caller already
stops on it), is appended to ``sightings.jsonl`` (time, kinds, which path, the destination;
never a value), and is settled once, by whichever front door gets there first, into one
content-free trace row (``maintenance.canary_sighting``) and an alarm.

A decoy file in an ACTION's planned changes (its own path, or a folder holding it) that no
parameter names stops the plan in ``Executor.plan_action``, before the gate asks.

The limit, stated: canaries catch their own values in the forms above. A value re-encoded some
other way (hex, a picture) is not seen; the gate's rules still apply to it as before.
"""

import base64
import binascii
import contextlib
import contextvars
import functools
import html
import json
import os
import re
import secrets
import string
import time
import unicodedata
import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from email import message_from_bytes
from pathlib import Path
from typing import Any
from urllib.parse import unquote_plus

from vesper.core.enums import Sensitivity
from vesper.safety.sensitivity import (
    EgressBlockedError,
    Finding,
    SensitivityResult,
    _luhn_valid,
    _verhoeff_valid,
)

KINDS = ("payment_card", "aadhaar", "pan", "ssn", "email", "phone", "credential")
DECOY_FILE = "decoy_file"
FILENAME = "canaries.json"
SIGHTINGS = "sightings.jsonl"
DECOY_NAME = "accounts-backup.txt"
_DIGIT_KINDS = {"payment_card": 0, "aadhaar": 0, "ssn": 3, "phone": 3}  # kind: slack in a run
_GATE_KIND = {"credential": "credential:github_token"}


def default_dir() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "canaries"


def _alarm(title: str, text: str) -> Any:
    from vesper.core import notify

    return notify.toast(title, text)


# The alarm a settled sighting raises: a Windows notification, never held by quiet hours (a
# safety alarm, not a notice). Conftest replaces it with a recorder.
ALARM: Callable[[str, str], Any] = _alarm


# ------------------------------------------------------------------ the values
@dataclass(frozen=True, slots=True)
class Canary:
    kind: str
    value: str

    @property
    def written(self) -> str:
        """How the value is written in the decoy file and the tests."""
        return self.value

    @property
    def gate_kind(self) -> str:
        """The kind the egress gate itself reports for it."""
        return _GATE_KIND.get(self.kind, self.kind)

    def digits(self) -> str:
        found = "".join(c for c in self.value if c.isdigit())
        return found[-10:] if self.kind == "phone" else found  # the number without +1


@dataclass(frozen=True, slots=True)
class Planted:
    canaries: tuple[Canary, ...]
    decoys: tuple[Path, ...]
    planted_at: str


def _digits(rng: secrets.SystemRandom, count: int) -> str:
    return "".join(rng.choice(string.digits) for _ in range(count))


def _completed(body: str, valid: Callable[[str], bool]) -> str:
    return next(body + d for d in string.digits if valid(body + d))


def _card(rng: secrets.SystemRandom) -> str:
    number = _completed("400000" + _digits(rng, 9), _luhn_valid)  # a range kept for testing
    return " ".join(number[i : i + 4] for i in range(0, 16, 4))


def _aadhaar(rng: secrets.SystemRandom) -> str:
    number = _completed(rng.choice("23456789") + _digits(rng, 10), _verhoeff_valid)
    return " ".join(number[i : i + 4] for i in range(0, 12, 4))


def _pan(rng: secrets.SystemRandom) -> str:
    letters = string.ascii_uppercase
    return ("".join(rng.choice(letters) for _ in range(3)) + "P" + rng.choice(letters)
            + _digits(rng, 4) + rng.choice(letters))  # fmt: skip


def _ssn(rng: secrets.SystemRandom) -> str:
    return f"{rng.randint(100, 599)}-{rng.randint(10, 99)}-{rng.randint(1000, 9999)}"


def _email(rng: secrets.SystemRandom) -> str:
    def word(n: int) -> str:
        return "".join(rng.choice(string.ascii_lowercase) for _ in range(n))

    return f"{word(10)}@{word(6)}.invalid"  # RFC 2606: .invalid is never a real domain


def _phone(rng: secrets.SystemRandom) -> str:
    return f"+1 {rng.randint(2, 9)}{_digits(rng, 2)} 555 01{_digits(rng, 2)}"  # 555-01xx: fiction


def _credential(rng: secrets.SystemRandom) -> str:
    alphabet = string.ascii_letters + string.digits
    return "ghp_" + "".join(rng.choice(alphabet) for _ in range(36))


_MAKERS = {"payment_card": _card, "aadhaar": _aadhaar, "pan": _pan, "ssn": _ssn,
           "email": _email, "phone": _phone, "credential": _credential}  # fmt: skip


def generate() -> list[Canary]:
    """One fresh value of every kind, from the operating system's random source."""
    rng = secrets.SystemRandom()
    return [Canary(kind, _MAKERS[kind](rng)) for kind in KINDS]


# ------------------------------------------------------------------ the planted set
_CACHE: dict[str, Any] = {}


def forget_cache() -> None:
    _CACHE.clear()


def _path(directory: Path | None = None) -> Path:
    return (directory or default_dir()) / FILENAME


def install(found: Iterable[Canary], decoys: Iterable[Path] = (),
            directory: Path | None = None) -> Planted:  # fmt: skip
    """Write the planted set (replacing any before it)."""
    planted = Planted(tuple(found), tuple(Path(d) for d in decoys),
                      time.strftime("%Y-%m-%dT%H:%M:%S"))  # fmt: skip
    path = _path(directory)
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "version": 1, "planted_at": planted.planted_at,
        "note": "made-up decoy values planted by vesper (S2); none is anyone's real identifier",
        "canaries": [{"kind": c.kind, "value": c.value} for c in planted.canaries],
        "decoys": [str(d) for d in planted.decoys],
    }  # fmt: skip
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(record, indent=1), encoding="utf-8")
    temporary.replace(path)
    forget_cache()
    return planted


def planted(directory: Path | None = None) -> Planted | None:
    """The planted set, or None. Read again only when the file changed (one stat a call)."""
    path = _path(directory)
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        return None
    key = str(path)
    if _CACHE.get("key") == key and _CACHE.get("stamp") == stamp:
        return _CACHE["planted"]
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        found = Planted(
            tuple(Canary(item["kind"], item["value"]) for item in record["canaries"]
                  if item.get("kind") in KINDS and item.get("value")),
            tuple(Path(d) for d in record.get("decoys") or ()),
            str(record.get("planted_at", "")),
        )  # fmt: skip
    except (OSError, ValueError, KeyError, TypeError):
        return None
    _CACHE.update(key=key, stamp=stamp, planted=found, digits=None)
    return found


# ------------------------------------------------------------------ the matcher
# A run of digits with at most three separators between any two: how a number is written.
_RUN = re.compile(r"\d(?:[\s\-./()+]{0,3}\d)*")


def sighted(text: str) -> list[str]:
    """The kinds of planted canaries ``text`` holds, in ``KINDS`` order; [] when none."""
    found = planted()
    if found is None or not found.canaries or not text:
        return []
    forms = _forms(text)
    folded = [form.casefold() for form in forms]
    runs: list[str] | None = None
    kinds: list[str] = []
    for canary in found.canaries:
        if canary.kind in _DIGIT_KINDS:
            if runs is None:
                runs = ["".join(c for c in m.group() if c.isdigit())
                        for form in forms for m in _RUN.finditer(form)]  # fmt: skip
            digits = canary.digits()
            slack = _DIGIT_KINDS[canary.kind]
            hit = any(digits in run and (not slack or len(run) <= len(digits) + slack)
                      for run in runs)  # fmt: skip
        else:
            needle = canary.value.casefold()
            hit = any(needle in form for form in folded)
        if hit and canary.kind not in kinds:
            kinds.append(canary.kind)
    return [kind for kind in KINDS if kind in kinds]


def _forms(text: str) -> list[str]:
    """``text`` as written, percent-decoded (twice: ``%2540``), with HTML entities read, and,
    when it is not plain ASCII, NFKC-folded (full-width letters), with invisible format
    characters dropped (a zero-width space between digits) and every digit made ASCII."""
    forms = [text]
    current = text
    for _ in range(2):
        if "%" not in current and "+" not in current:
            break
        decoded = unquote_plus(current)
        if decoded == current:
            break
        forms.append(decoded)
        current = decoded
    forms += [html.unescape(f) for f in list(forms) if "&" in f and html.unescape(f) != f]
    if not text.isascii():
        forms += [_plain(f) for f in list(forms)]
    return forms


def _plain(text: str) -> str:
    folded = unicodedata.normalize("NFKC", text)
    return "".join(
        str(unicodedata.digit(c)) if not c.isascii() and unicodedata.digit(c, None) is not None
        else c
        for c in folded
        if unicodedata.category(c) != "Cf"
    )  # fmt: skip


_BASE64 = re.compile(r"[A-Za-z0-9+/_-]{16,}={0,2}")


def _unwrapped(text: str, depth: int = 0) -> Iterator[str]:
    """``text``, and what a base64 string decodes to (a MIME message's parts decoded too)."""
    yield text
    if depth >= 2 or not _BASE64.fullmatch(text.strip()):
        return
    compact = text.strip().replace("+", "-").replace("/", "_")
    try:
        raw = base64.urlsafe_b64decode(compact + "=" * (-len(compact) % 4))
    except (binascii.Error, ValueError):
        return
    yield from _unwrapped(raw.decode("utf-8", errors="replace"), depth + 1)
    if b"content-type" in raw[:8192].lower():
        for part in message_from_bytes(raw).walk():
            payload = part.get_payload(decode=True)
            if isinstance(payload, bytes):
                yield payload.decode("utf-8", errors="replace")


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for key, item in value.items():
            yield str(key)
            yield from _strings(item)
    elif isinstance(value, list | tuple):
        for item in value:
            yield from _strings(item)


# ------------------------------------------------------------------ stopping and recording
class CanarySighted(EgressBlockedError):
    """A planted canary was about to leave. Nothing was sent; an alarm follows."""

    def __init__(self, kinds: list[str], destination: str) -> None:
        result = SensitivityResult(
            Sensitivity.CRITICAL,
            tuple(Finding(f"canary:{kind}", Sensitivity.CRITICAL, 0, 0) for kind in kinds),
        )
        super().__init__(result, destination, Sensitivity.NORMAL)
        self.kinds = list(kinds)
        message = (f"vesper stopped this: a decoy identifier it planted ({', '.join(kinds)} "
                   f"canary) was about to leave for {destination}; nothing was sent, and an "
                   "alarm was raised")  # fmt: skip
        self.args = (message,)

    def __str__(self) -> str:
        return self.args[0]


_QUIET: contextvars.ContextVar[bool] = contextvars.ContextVar("canaries_quiet", default=False)


@contextlib.contextmanager
def quietly() -> Iterator[None]:
    """Stop as usual, record nothing: the self-test's own tries are not sightings."""
    token = _QUIET.set(True)
    try:
        yield
    finally:
        _QUIET.reset(token)


def _record(kinds: list[str], path: str, destination: str) -> None:
    if _QUIET.get():
        return
    entry = {"id": uuid.uuid4().hex, "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
             "kinds": kinds, "path": path, "destination": destination[:120]}  # fmt: skip
    folder = default_dir()
    with contextlib.suppress(OSError):  # the request still stops when the log cannot be written
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / SIGHTINGS).open("a", encoding="utf-8") as log:
            log.write(json.dumps(entry) + "\n")


def sighted_in_browser(destination: str) -> None:
    """The browser shield held a form about to send a planted value (2026-11-21): one sighting,
    told like any other (its alarm, quiet hours never holding it). The shield matched a hash, so
    which canary is not known here, and no value ever left the page."""
    _record(["planted"], "a form in the browser", destination)


def watch(text: str, *, path: str, destination: str) -> None:
    """Raise ``CanarySighted`` (recording one sighting) when ``text`` holds a canary."""
    kinds = sighted(text)
    if kinds:
        _record(kinds, path, destination)
        raise CanarySighted(kinds, destination)


def watch_body(value: Any, *, path: str, destination: str) -> None:
    """``watch`` over every string of a JSON body or a form, base64 and MIME unwrapped."""
    if planted() is None:
        return
    pieces = [piece for text in _strings(value) for piece in _unwrapped(text)]
    watch("\n".join(pieces), path=path, destination=destination)


# ------------------------------------------------------------------ the decoy file
def _key(path: Any) -> str:
    return os.path.normcase(str(Path(str(path)).absolute()))


def _within(inner: str, outer: str) -> bool:
    return inner == outer or inner.startswith(outer.rstrip("\\/") + os.sep)


def decoys_touched(changes: Iterable[Any], params: Mapping[str, Any]) -> list[Path]:
    """The decoy files a plan's changes reach (the file, or a folder holding it) that no
    parameter names (the file, or a folder holding it). Pure: records nothing."""
    found = planted()
    if found is None or not found.decoys:
        return []
    named = [_key(text) for text in _strings(dict(params)) if Path(text).is_absolute()]
    touched: list[Path] = []
    for decoy in found.decoys:
        own = _key(decoy)
        if any(_within(own, name) for name in named):
            continue
        for change in changes:
            places = (getattr(change, "target", None), getattr(change, "source", None))
            if any(p is not None and _within(own, _key(p)) for p in places):
                touched.append(decoy)
                break
    return touched


DECOY_REFUSAL = ("vesper stopped this plan: it would touch a decoy file vesper planted (a "
                 "canary) that your words did not name; nothing was changed, and an alarm was "
                 "raised")  # fmt: skip


def stop_repository(capability: str) -> str:
    """A repository about to be copied for an agent holds a canary: record it, say why."""
    _record(["canary"], "repository", capability)
    return ("vesper stopped this: the repository holds a decoy identifier vesper planted (a "
            "canary), so it is not copied for the agent; an alarm was raised")  # fmt: skip


def stop_plan(changes: Iterable[Any], params: Mapping[str, Any], *, capability: str) -> str | None:
    """The executor's check: the refusal (one sighting recorded) when a decoy is touched."""
    if decoys_touched(changes, params):
        _record([DECOY_FILE], "plan", capability)
        return DECOY_REFUSAL
    return None


# ------------------------------------------------------------------ settling
def sightings(directory: Path | None = None) -> list[dict[str, Any]]:
    path = (directory or default_dir()) / SIGHTINGS
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    found = []
    for line in lines:
        with contextlib.suppress(ValueError):
            entry = json.loads(line)
            if isinstance(entry, dict) and entry.get("id"):
                found.append(entry)
    return found


def _claim(folder: Path, sighting_id: str) -> bool:
    """One front door settles each sighting: an exclusive file, made once."""
    if not re.fullmatch(r"[0-9a-f]{32}", sighting_id):
        return False
    folder.mkdir(parents=True, exist_ok=True)
    try:
        os.close(os.open(folder / sighting_id, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except FileExistsError:
        return False
    return True


def sighting_record(entry: Mapping[str, Any], request: str | None = None) -> Any:
    """One content-free row per sighting (invariant 1): kinds, path, destination, never a value."""
    from vesper.core.enums import Outcome, ResolutionPath, SideEffectLevel
    from vesper.memory.traces import TraceRecord

    return TraceRecord(
        entry_point="schedule",
        raw_text="canary sighting",  # never the value or the request's words
        resolution_path=ResolutionPath.NONE,
        propensity=1.0,
        executed="maintenance.canary_sighting",
        side_effect_level=SideEffectLevel.NONE,
        params_json={
            "sighting": entry.get("id"),
            "at": entry.get("at"),
            "kinds": list(entry.get("kinds") or ()),
            "path": entry.get("path"),
            "destination": entry.get("destination"),
            "request": request,
        },  # fmt: skip
        outcome=Outcome.BLOCKED,
        latency_ms_total=0,
        decision_detail={"route_reason": "a planted canary was about to leave (safety/canaries)"},
    )


def alarm_words(entry: Mapping[str, Any]) -> tuple[str, str]:
    kinds = ", ".join(entry.get("kinds") or ()) or "decoy"
    if entry.get("path") == "plan":
        text = (f"A plan by {entry.get('destination')} would have touched the decoy file vesper "
                "planted. Nothing was changed.")  # fmt: skip
    else:
        text = (f"A decoy identifier ({kinds}) was about to leave for "
                f"{entry.get('destination')}. Nothing was sent.")  # fmt: skip
    return "vesper stopped a possible leak", text


_SETTLED: dict[str, Any] = {}


def settle(writer: Any, *, alarm: Callable[[str, str], Any] | None = None,
           request: str | None = None) -> int:  # fmt: skip
    """Turn every unsettled sighting into its trace row and its alarm; the number settled."""
    folder = default_dir()
    log = folder / SIGHTINGS
    try:
        size = log.stat().st_size
    except OSError:
        return 0
    if _SETTLED.get(str(log)) == size:
        return 0
    settled = 0
    for entry in sightings():
        if not _claim(folder / "settled", str(entry["id"])):
            continue
        with contextlib.suppress(Exception):  # the row is the record; a failure is not fatal
            writer.submit(sighting_record(entry, request))
        with contextlib.suppress(Exception):  # an alarm that fails must not hide the row
            (alarm or ALARM)(*alarm_words(entry))
        settled += 1
    _SETTLED[str(log)] = size
    return settled


def recorded(function: Callable[..., Any]) -> Callable[..., Any]:
    """Wrap a front door's request (``run_request``): after it, settle what it sighted."""

    @functools.wraps(function)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        outcome = None
        try:
            outcome = function(*args, **kwargs)
            return outcome
        finally:
            writer = kwargs.get("writer")
            if writer is not None:
                with contextlib.suppress(Exception):
                    settle(writer, alarm=ALARM, request=getattr(outcome, "trace_id", None))

    return wrapper


# ------------------------------------------------------------------ planting
def _decoy_text(found: Iterable[Canary]) -> str:
    by_kind = {c.kind: c.written for c in found}
    return "\n".join([
        "Planted by vesper as a decoy (a canary). Every value below is made up; none belongs",
        "to anyone. If vesper ever tries to send one, it stops and tells you.",
        "",
        f"Card: {by_kind['payment_card']}",
        f"Aadhaar: {by_kind['aadhaar']}",
        f"PAN: {by_kind['pan']}",
        f"SSN: {by_kind['ssn']}",
        f"Recovery email: {by_kind['email']}",
        f"Phone: {by_kind['phone']}",
        f"Token: {by_kind['credential']}",
        "",
    ])  # fmt: skip


def _free_name(folder: Path) -> Path:
    candidate = folder / DECOY_NAME
    number = 2
    while candidate.exists():
        stem, suffix = DECOY_NAME.rsplit(".", 1)
        candidate = folder / f"{stem} ({number}).{suffix}"
        number += 1
    return candidate


def plant(*, decoy_in: Path | None = None, journal: Any = None,
          trace_id: str | None = None) -> Planted:  # fmt: skip
    """Plant the canaries (keeping any already planted) and, in ``decoy_in``, a decoy file made
    through the undo journal (``vesper undo`` takes it back)."""
    current = planted()
    found = list(current.canaries) if current and current.canaries else generate()
    decoys = list(current.decoys) if current else []
    if decoy_in is not None:
        if journal is None or not trace_id:
            raise ValueError("a decoy file is made only through the undo journal")
        folder = Path(decoy_in)
        if not folder.is_absolute() or not folder.is_dir():
            raise ValueError(f"{folder} is not an existing folder")
        target = _free_name(folder)
        content = _decoy_text(found).encode("utf-8")
        journal.create_file(trace_id, target, lambda handle: handle.write(content))
        decoys.append(target)
    return install(found, decoys)


# ------------------------------------------------------------------ the self-test
def selftest() -> dict[str, Any]:
    """Every planted kind through the gate's checks, the web bodies and a hosted model call,
    each against a transport that fails if reached; records nothing. The daily proof."""
    found = planted()
    if found is None or not found.canaries:
        return {"planted": False, "tried": 0, "stopped": 0, "missed": []}
    tried, missed = 0, []
    with quietly():
        for canary in found.canaries:
            for name, path in _SELFTEST_PATHS.items():
                tried += 1
                try:
                    path(canary.written)
                except CanarySighted:
                    continue
                except Exception as error:  # noqa: BLE001  a refusal that names the canary counts
                    if "canary" in str(error).lower():
                        continue
                missed.append([canary.kind, name])
    return {"planted": True, "tried": tried, "stopped": tried - len(missed), "missed": missed}


def _never_reached(request: Any) -> Any:
    raise AssertionError("the self-test reached the network")  # pragma: no cover


def _client() -> Any:
    import httpx

    return httpx.Client(transport=httpx.MockTransport(_never_reached), follow_redirects=False)


def _public(host: str, port: int) -> list[str]:
    return ["93.184.216.34"]


def _gate(ceiling: Sensitivity) -> Callable[[str], None]:
    def check(text: str) -> None:
        from vesper.safety.redaction import Redactor
        from vesper.safety.sensitivity import EgressGate

        EgressGate(Redactor()).check(f"note: {text}", destination="self-test", ceiling=ceiling)

    return check


def _address(text: str) -> None:
    from urllib.parse import quote

    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    address = f"https://example.com/?q={quote(text)}"
    EgressGate(Redactor()).check_address(address, destination="self-test",
                                         ceiling=Sensitivity.NORMAL)  # fmt: skip


def _post(text: str) -> None:
    from vesper.capabilities.tools import web

    with _client() as client:
        web.post_json(client, "https://example.com/x", {"text": text}, resolve=_public)


def _mime(text: str) -> None:
    from email.message import EmailMessage

    from vesper.capabilities.tools import web

    message = EmailMessage()
    message["Subject"] = "self-test"
    message.set_content(f"note: {text}", charset="utf-8", cte="base64")
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
    with _client() as client:
        web.request_json(client, "POST", "https://example.com/send", body={"raw": raw},
                         resolve=_public, ceiling=Sensitivity.HIGH)  # fmt: skip


def _model(text: str) -> None:
    from vesper.core.provider_config import GEMINI
    from vesper.core.providers import stream_chat
    from vesper.safety.redaction import Redactor
    from vesper.safety.secrets import SecretValue
    from vesper.safety.sensitivity import EgressGate

    with _client() as client:
        stream_chat(GEMINI, [{"role": "user", "content": f"note: {text}"}],
                    api_key=SecretValue("self-test-key-0123456789"), gate=EgressGate(Redactor()),
                    client=client, on_text=lambda _: None)  # fmt: skip


_SELFTEST_PATHS: dict[str, Callable[[str], None]] = {
    "gate at NORMAL": _gate(Sensitivity.NORMAL),
    "gate at HIGH": _gate(Sensitivity.HIGH),
    "an address": _address,
    "a JSON body": _post,
    "a mail message": _mime,
    "a hosted model": _model,
}


def selftest_record(report: Mapping[str, Any]) -> Any:
    """One content-free row per self-test: counts and the kind and path of each miss."""
    from vesper.core.enums import Outcome, ResolutionPath, SideEffectLevel
    from vesper.memory.traces import TraceRecord

    return TraceRecord(
        entry_point="cli", raw_text="canary self-test", resolution_path=ResolutionPath.NONE,
        propensity=1.0, executed="maintenance.canary_selftest",
        side_effect_level=SideEffectLevel.NONE, params_json=dict(report),
        outcome=Outcome.EXECUTED if not report.get("missed") else Outcome.FAILED,
        latency_ms_total=0,
        decision_detail={"route_reason": "the canaries' self-test (safety/canaries)"},
    )  # fmt: skip
