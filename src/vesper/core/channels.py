"""Every way into vesper, and who each one lets in (2026-11-22, the seventh of the OpenClaw-inspired
features; documents/openclaw-features.md).

OpenClaw answers an unknown sender on a messaging channel with a pairing code, which the owner then
approves. vesper never does that: **a channel answers only its owner, as that channel already knows
them, and pairing is done on the laptop, never over the channel** (a code sent to a stranger is an
invitation to try it). So:

- the page on this laptop: a one-time launch code in the address it was opened with;
- the paired phone (``api/remote.py``): the owner's own tailnet login, over HTTPS, with a token
  from a code shown on the laptop (``:phone``);
- Signal (``core/signalchannel.py``): only the owner's own "Note to Self", from the number linked
  on the laptop (``vesper signal link``); every other message, group or contact is never read;
- Telegram (``core/telegramchannel.py``): only the owner's own numeric user id, in their private
  chat with their own bot, bound by a code shown on the laptop (``vesper telegram bind``);
- another agent through ``vesper mcp serve``: whatever the owner registered it with, which may
  call only a reviewed list of read-only tools;
- the browser extension: vesper's own extension id, through a host that opens only with the
  vault's key;
- the voice: the owner's voiceprint, when they switched the owner check on.

Anyone else is **ignored, never answered**, and counted: ``refused`` keeps, per day, how many were
turned away and why, in a fixed vocabulary (``REASONS``), never a sender, a number or a word. The
counts are shown by ``vesper channels`` and the page's Settings, so a stranger knocking is seen.
"""

import contextlib
import json
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.core.paths import data_dir

KEEP_DAYS = 30
WRITE_EVERY_S = 10.0  # a lost phone polling a page refused is many calls: one write per 10 s
# Why someone was turned away, in words for the owner. Nothing else is ever kept.
REASONS = {
    "stranger": "a message from someone who is not you",
    "group": "a group message",
    "not_note_to_self": "a message you sent to someone else (never read)",
    "attachment": "an attachment (never read)",
    "forwarded": "a forwarded message (never a request)",
    "stale": "a message too old to run",
    "too_long": "a message too long to read",
    "rate": "too many messages at once",
    "echo": "vesper's own reply",
    "unpaired": "a device not paired, or its pairing lapsed",
    "locked": "a phone that must be unlocked first",
    "refused": "not your own login, or not over HTTPS",
}


@dataclass(frozen=True, slots=True)
class Channel:
    name: str
    label: str
    entry_points: tuple[str, ...]
    admits: str  # who, in words
    state: Callable[[], str]  # "on", "off", "not set up", ...
    switch: str  # how it is changed, in words (the commands, with their choices)


def _phone() -> str:
    from vesper.api import remote

    return "on" if remote.described().get("on") else "off"


def _signal() -> str:
    from vesper.core import signalchannel

    return signalchannel.state()


def _telegram() -> str:
    from vesper.core import telegramchannel

    return telegramchannel.state()


def _voice() -> str:
    from vesper.core.voice import load_settings

    return "owner check on" if load_settings().get("owner_check") is True else (
        "anyone who says the wake word")  # fmt: skip


def _browser() -> str:
    from vesper.core import browserbridge

    found = browserbridge.registered()
    return f"set up for {', '.join(found)}" if found else "not set up"


def _always(state: str) -> Callable[[], str]:
    return lambda: state


CHANNELS: tuple[Channel, ...] = (
    Channel("page", "the page on this laptop", ("ui", "ui_voice"),
            "this laptop only (127.0.0.1), opened with a one-time launch code",
            _always("while vesper ui runs"), "vesper ui"),
    Channel("phone", "the paired phone", ("ui_remote", "ui_remote_voice"),
            "your own tailnet login over HTTPS, with a code shown on the laptop (:phone); "
            "never Tailscale Funnel", _phone, "vesper remote on|off"),
    Channel("signal", "Signal, Note to Self", ("signal",),
            "only your own Note to Self, from the number linked on the laptop; no other chat, "
            "group or contact is ever read", _signal, "vesper signal on|off"),
    Channel("telegram", "Telegram, your own bot", ("telegram", "telegram_voice"),
            "only your own Telegram user id, in your private chat with your bot, bound by a code "
            "shown on the laptop; no group, no other person", _telegram,
            "vesper telegram on|off"),
    Channel("mcp", "another agent (MCP)", ("mcp",),
            "the agent you registered `vesper mcp serve` with; reviewed read-only tools only",
            _always("when an agent starts it"), "claude mcp add|remove vesper"),
    Channel("browser", "the browser extension", (),
            "vesper's own extension, through a host that opens only with the vault's key",
            _browser, "vesper browser setup|remove"),
    Channel("voice", "the voice", ("voice", "ui_voice", "ui_remote_voice"),
            "the wake word; with the owner check, only your voice", _voice,
            "vesper voice owner on|off"),
)  # fmt: skip
BY_NAME = {channel.name: channel for channel in CHANNELS}


def next_command(name: str, state: str) -> str | None:
    """The one command that changes a channel from ``state``, exactly as it is typed (the page
    shows it to copy); None when it is not one command (the page itself; an agent's own MCP
    registration, which names that agent's program)."""
    if name == "phone":
        return "vesper remote off" if state == "on" else "vesper remote on"
    if name == "signal":
        if state.startswith("not set up"):
            return "vesper signal setup"
        if state.startswith("not linked"):
            return "vesper signal link"
        return "vesper signal off" if state == "on" else "vesper signal on"
    if name == "telegram":
        if not state.startswith("not bound"):
            return "vesper telegram off" if state == "on" else "vesper telegram on"
        return "vesper telegram bind"
    if name == "browser":
        return "vesper browser setup" if state == "not set up" else "vesper browser status"
    if name == "voice":
        return "vesper voice owner off" if state == "owner check on" else "vesper voice owner on"
    return None


# ------------------------------------------------------------------ refused, counted
def path() -> Path:
    return data_dir() / "channels" / "refused.json"


_lock = threading.Lock()
_pending: dict[str, dict[str, dict[str, int]]] = {}
_written = {"at": 0.0}


def refused(channel: str, reason: str, *, now: float | None = None,
            where: Path | None = None) -> None:  # fmt: skip
    """Count one turned away (content-free). Never raises: a count never stops a channel."""
    if channel not in BY_NAME or reason not in REASONS:
        return
    now = time.time() if now is None else now
    day = time.strftime("%Y-%m-%d", time.localtime(now))
    with _lock:
        counts = _pending.setdefault(day, {}).setdefault(channel, {})
        counts[reason] = counts.get(reason, 0) + 1
        if now - _written["at"] < WRITE_EVERY_S:
            return
        _written["at"] = now
        pending = {d: {c: dict(r) for c, r in v.items()} for d, v in _pending.items()}
        _pending.clear()
    with contextlib.suppress(OSError, ValueError):
        _merge(pending, where or path(), now)


def flush(*, where: Path | None = None, now: float | None = None) -> None:
    """Write what is counted and not yet kept (a channel stopping calls this)."""
    with _lock:
        pending = {d: {c: dict(r) for c, r in v.items()} for d, v in _pending.items()}
        _pending.clear()
        _written["at"] = time.time() if now is None else now
    if pending:
        with contextlib.suppress(OSError, ValueError):
            _merge(pending, where or path(), time.time() if now is None else now)


def _merge(pending: dict[str, Any], where: Path, now: float) -> None:
    kept = _read(where)
    for day, channels in pending.items():
        for channel, reasons in channels.items():
            slot = kept.setdefault(day, {}).setdefault(channel, {})
            for reason, n in reasons.items():
                slot[reason] = int(slot.get(reason, 0)) + int(n)
    oldest = time.strftime("%Y-%m-%d", time.localtime(max(0.0, now - KEEP_DAYS * 86400)))
    kept = {day: v for day, v in kept.items() if day >= oldest}
    where.parent.mkdir(parents=True, exist_ok=True)
    temporary = where.with_suffix(".tmp")
    temporary.write_text(json.dumps(kept, sort_keys=True), encoding="utf-8")
    temporary.replace(where)


def _read(where: Path) -> dict[str, Any]:
    try:
        data = json.loads(where.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def counts(days: int = 7, *, now: float | None = None,
           where: Path | None = None) -> dict[str, dict[str, int]]:  # fmt: skip
    """{channel: {reason: n}} over the last ``days`` days, the ones not yet written included."""
    now = time.time() if now is None else now
    oldest = time.strftime("%Y-%m-%d", time.localtime(max(0.0, now - (days - 1) * 86400)))
    found: dict[str, dict[str, int]] = {}
    with _lock:
        pending = {d: {c: dict(r) for c, r in v.items()} for d, v in _pending.items()}
    for source in (_read(where or path()), pending):
        for day, channels in source.items():
            if day < oldest or not isinstance(channels, dict):
                continue
            for channel, reasons in channels.items():
                if not isinstance(reasons, dict):
                    continue
                slot = found.setdefault(channel, {})
                for reason, n in reasons.items():
                    if reason in REASONS and isinstance(n, int):
                        slot[reason] = slot.get(reason, 0) + n
    return found


# ------------------------------------------------------------------ the list
def described(days: int = 7) -> list[dict[str, Any]]:
    """Every channel, who it admits, its state and the command, and who was turned away."""
    turned = counts(days)
    found = []
    for channel in CHANNELS:
        try:
            state = channel.state()
        except Exception:  # noqa: BLE001 - one unreadable state never hides the others
            state = "could not be read"
        refused_here = turned.get(channel.name, {})
        found.append({
            "name": channel.name, "label": channel.label, "admits": channel.admits,
            "state": state, "switch": channel.switch,
            "command": next_command(channel.name, state),
            "refused": sum(refused_here.values()),
            "why": [f"{n} {REASONS[r]}" for r, n in sorted(refused_here.items())],
        })  # fmt: skip
    return found
