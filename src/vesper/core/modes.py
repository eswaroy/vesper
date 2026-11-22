"""Modes: work and personal (2026-11-22, the sixth of the OpenClaw-inspired features;
documents/openclaw-features.md).

OpenClaw keeps separate agent profiles, each with its own tools and memory. vesper keeps one
assistant and gives it modes. A mode decides two things for the requests made in it:

- **what is offered**: the capabilities it holds back (``without``, patterns like ``gh.*``) are
  taken out of ``Registry.available`` for the request, so the rules, the model's reading and the
  planner never see them, and a request that would have reached one is told it is held back in
  that mode (``resolver._why_unavailable``), never answered by a model's guess instead;
- **which memory**: ``memory`` is ``active`` (the active project's facts and the global ones, as
  without a mode), ``global`` (no project's facts: a personal mode keeps work's out) or
  ``project:NAME`` (that project's, whichever is active).

Which mode a request is in: the mode its front door is bound to (``vesper mode bind signal
personal``), else the current one (``vesper mode use work``, or "switch to work mode"), else none,
which is vesper as it was. Only a person's front doors (``feedback.PERSON``) take a mode: a
trigger, a standing order or another agent never do.

**A mode is focus, not a lock.** What it lets through still meets the gate exactly as before;
switching modes in words changes only the current mode, never a front door's binding.
"""

import contextlib
import contextvars
import fnmatch
import json
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.core.paths import data_dir

DEFAULTS: dict[str, dict[str, Any]] = {
    "work": {
        "about": "work: no public posting, no browsing memory, no study plans",
        "without": ["social.*", "browser.recall", "learn.*"],
        "memory": "active",
    },
    "personal": {
        "about": "personal: no coding, CI, Kaggle, project or evaluation tools; no project's "
                 "memory",
        "without": ["code.*", "gh.*", "kaggle.*", "project.*", "evals.*", "factory.*",
                    "repo.*"],
        "memory": "global",
    },
}  # fmt: skip
_NAME = re.compile(r"^[a-z][a-z0-9-]{0,19}$")
_PATTERN = re.compile(r"^[a-z][a-z0-9_]*(?:\.(?:\*|[a-z][a-z0-9_]*))?$")
_ACTIVE: contextvars.ContextVar["Mode | None"] = contextvars.ContextVar("vesper_mode", default=None)
_lock = threading.Lock()


@dataclass(frozen=True, slots=True)
class Mode:
    name: str
    without: tuple[str, ...]
    memory: str  # "active" | "global" | "project:NAME"
    about: str = ""

    def holds(self, capability_id: str) -> bool:
        if capability_id.startswith("mode."):
            return False  # switching out of a mode is never held back by one
        return any(fnmatch.fnmatchcase(capability_id, pattern) for pattern in self.without)


class ModeError(ValueError):
    pass


# ------------------------------------------------------------------ the settings
def path() -> Path:
    return data_dir() / "modes" / "modes.json"


def _read() -> dict[str, Any]:
    try:
        data = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(data: dict[str, Any]) -> None:
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")
    temporary.replace(target)


def checked_name(name: str) -> str:
    name = str(name or "").strip().lower()
    if not _NAME.match(name):
        raise ModeError("a mode's name is one plain word: work, personal, study")
    return name


def checked_pattern(pattern: str) -> str:
    pattern = str(pattern or "").strip().lower()
    if not _PATTERN.match(pattern):
        raise ModeError("a capability or a family: gh.ci_status, gh.*")
    return pattern


def _memory(value: Any) -> str:
    value = str(value or "active")
    if value in ("active", "global") or re.match(r"^project:[\w .'-]{1,60}$", value):
        return value
    raise ModeError("memory is active, global or project:NAME")


def modes(data: dict[str, Any] | None = None) -> dict[str, Mode]:
    """Every mode: the defaults, as the owner changed them, and any the owner added."""
    kept = (_read() if data is None else data).get("modes")
    kept = kept if isinstance(kept, dict) else {}
    found: dict[str, Mode] = {}
    for name in sorted({*DEFAULTS, *kept}):
        merged = DEFAULTS.get(name, {}) | (kept.get(name) if isinstance(kept.get(name), dict)
                                           else {})  # fmt: skip
        with contextlib.suppress(ModeError, TypeError):
            patterns = tuple(dict.fromkeys(checked_pattern(p) for p in merged.get("without", [])))
            found[checked_name(name)] = Mode(name, patterns, _memory(merged.get("memory")),
                                             str(merged.get("about") or ""))  # fmt: skip
    return found


def current(data: dict[str, Any] | None = None) -> str | None:
    data = _read() if data is None else data
    name = data.get("current")
    return name if isinstance(name, str) and name in modes(data) else None


def bindings(data: dict[str, Any] | None = None) -> dict[str, str]:
    from vesper.core.feedback import PERSON

    data = _read() if data is None else data
    found = data.get("by_entry")
    found = found if isinstance(found, dict) else {}
    known = modes(data)
    return {e: m for e, m in found.items() if e in PERSON and m in known}


def use(name: str | None) -> str | None:
    """Make ``name`` the current mode (None: no mode); the one it replaces."""
    with _lock:
        data = _read()
        before = data.get("current")
        if name is not None:
            name = checked_name(name)
            if name not in modes():
                raise ModeError(f"there is no {name} mode (vesper mode lists them)")
        data["current"] = name
        data["since"] = time.time()
        _write(data)
    return before if isinstance(before, str) else None


def bind(entry_point: str, name: str | None) -> None:
    from vesper.core.feedback import PERSON

    if entry_point not in PERSON:
        raise ModeError(f"a mode is bound to a front door: {', '.join(PERSON)}")
    with _lock:
        data = _read()
        by_entry = data.get("by_entry") if isinstance(data.get("by_entry"), dict) else {}
        if name is None:
            by_entry.pop(entry_point, None)
        else:
            name = checked_name(name)
            if name not in modes():
                raise ModeError(f"there is no {name} mode")
            by_entry[entry_point] = name
        data["by_entry"] = by_entry
        _write(data)


def change(name: str, *, hold: tuple[str, ...] = (), allow: tuple[str, ...] = (),
           memory: str | None = None) -> Mode:  # fmt: skip
    """Add a mode, or change what one holds back and which memory it uses."""
    name = checked_name(name)
    with _lock:
        data = _read()
        kept = data.setdefault("modes", {})
        mode = modes().get(name) or Mode(name, (), "active")
        without = [p for p in mode.without if p not in {checked_pattern(a) for a in allow}]
        without += [checked_pattern(p) for p in hold if checked_pattern(p) not in without]
        kept[name] = {"without": without, "memory": _memory(memory or mode.memory),
                      "about": mode.about}  # fmt: skip
        _write(data)
    return modes()[name]


# ------------------------------------------------------------------ the request's mode
def for_entry(entry_point: str) -> Mode | None:
    from vesper.core.feedback import PERSON

    if entry_point not in PERSON:
        return None
    data = _read()  # one read a request (~0.1 ms); no file, no mode
    if not data:
        return None
    name = bindings(data).get(entry_point) or current(data)
    return modes(data).get(name) if name else None


def active() -> Mode | None:
    """The mode of the request being decided on this thread, if it has one."""
    return _ACTIVE.get()


def holds(capability_id: str) -> bool:
    """Is ``capability_id`` held back for the request being decided (``Registry.available``)?"""
    mode = _ACTIVE.get()
    return mode is not None and mode.holds(capability_id)


def held_reason(capability_id: str) -> str:
    mode = _ACTIVE.get()
    if mode is None or not mode.holds(capability_id):
        return ""
    return (f"it is held back in {mode.name} mode (vesper mode says what each mode offers; "
            f'"switch off {mode.name} mode", or vesper mode use off)')  # fmt: skip


@contextlib.contextmanager
def applying(mode: Mode | None) -> Any:
    token = _ACTIVE.set(mode)
    try:
        yield mode
    finally:
        _ACTIVE.reset(token)


def applied(run: Callable[..., Any]) -> Callable[..., Any]:
    """``run_request``'s wrapper: the request is decided in its front door's mode."""
    import functools

    @functools.wraps(run)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            mode = for_entry(str(kwargs.get("entry_point") or "cli"))
        except Exception:  # noqa: BLE001 - an unreadable settings file is no mode, said nowhere
            mode = None
        with applying(mode):
            return run(*args, **kwargs)

    return wrapper


def memory_scope() -> str | None:
    """The memory rule of the request's mode: None (no mode: as before), "active", "global" or
    "project:NAME"."""
    mode = _ACTIVE.get()
    return mode.memory if mode is not None else None


def as_trace_detail() -> dict[str, Any] | None:
    mode = _ACTIVE.get()
    if mode is None:
        return None
    return {"name": mode.name, "holds": len(mode.without), "memory": mode.memory.split(":")[0]}


# ------------------------------------------------------------------ in words
_SWITCH = re.compile(
    r"^\s*(?:please\s+)?(?:(?:can|could)\s+you\s+)?(?:switch|change|go|move|put\s+me)\s+"
    r"(?:(?:back\s+)?(?:to|into|in)\s+)?(?:the\s+|my\s+)?(?P<name>[a-z][a-z0-9-]{0,19})\s+mode"
    r"\s*[.!]*\s*$"
    r"|^\s*(?:please\s+)?(?:turn|switch)\s+(?:on\s+)?(?P<on>[a-z][a-z0-9-]{0,19})\s+mode"
    r"(?:\s+on)?\s*[.!]*\s*$"
    r"|^\s*(?P<bare>[a-z][a-z0-9-]{0,19})\s+mode\s*(?:please|now)?\s*[.!]*\s*$",
    re.IGNORECASE,
)
_OFF = re.compile(
    r"^\s*(?:please\s+)?(?:(?:turn|switch)\s+off|leave|exit|stop|end|no\s+more)\s+"
    r"(?:the\s+|my\s+)?(?P<name>[a-z][a-z0-9-]{0,19})\s+mode\s*[.!]*\s*$"
    r"|^\s*(?:please\s+)?(?:switch|turn)\s+(?:the\s+)?(?P<name2>[a-z][a-z0-9-]{0,19})\s+mode"
    r"\s+off\s*[.!]*\s*$",
    re.IGNORECASE,
)
_WHICH = re.compile(
    r"^\s*(?:what|which)\s+mode\s+(?:am\s+i|are\s+(?:you|we))\s+in\b[?.!]*\s*$"
    r"|^\s*(?:what\s+is|what's)\s+(?:the\s+|my\s+)?(?:current\s+)?mode\b[?.!]*\s*$",
    re.IGNORECASE,
)


def switch_asked(text: str) -> str | None:
    """ "work" for "switch to work mode", "off" for "switch off work mode"; None otherwise. Only a
    mode that exists counts, so "airplane mode" or "dark mode" is never one of vesper's."""
    words = " ".join(str(text or "").split())
    off = _OFF.match(words)
    if off is not None:
        name = (off.group("name") or off.group("name2") or "").lower()
        return "off" if name in modes() else None
    found = _SWITCH.match(words)
    if found is None:
        return None
    name = (found.group("name") or found.group("on") or found.group("bare") or "").lower()
    return name if name in modes() else None


def which_asked(text: str) -> bool:
    return bool(_WHICH.match(" ".join(str(text or "").split())))
