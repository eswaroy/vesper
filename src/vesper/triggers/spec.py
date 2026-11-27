"""TriggerSpec: one YAML file per trigger under ``triggers/specs/`` (plan section 7).

A spec that lacks any of the six mandatory safety properties does not load
(trigger-authoring skill, section 2):

1. **Loop guard**: ``loop_guard.max_depth`` and ``loop_guard.ignore_self_writes`` are required.
2. **Rate limits**: ``rate_limit.max_per_hour`` and ``max_per_day`` are required, enforced before
   anything fires (``triggers/bus.py``).
3. **Global kill switch**: not per spec; ``vesper triggers pause`` (``triggers/store.py``).
4. **NOTIFY_ONLY by default**: an absent ``autonomy`` is NOTIFY_ONLY.
5. **No IRREVERSIBLE in AUTO**: checked against the registry at load (``check_against``), for the
   spec's own level and for any promotion later; ALWAYS_CONFIRM is refused in AUTO too, since
   nobody is there to confirm.
6. **Traced like a typed request**: the action carries ``request``, the words as the person would
   type them, and runs through ``run_request`` with ``entry_point = trigger:<id>``.

Conditions are a small fixed vocabulary of rules, never a model (section 7 of the skill). A
trigger whose action does not exist yet is ``status: planned`` with the reason, listed and
never run.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

import yaml


class Source(StrEnum):
    FILE_WATCH = "FILE_WATCH"
    SCHEDULE = "SCHEDULE"
    HOTKEY = "HOTKEY"
    WEBHOOK = "WEBHOOK"
    MANUAL = "MANUAL"


class Autonomy(StrEnum):
    """What a firing does: tell, propose (the person approves), or act (plan section 22)."""

    NOTIFY_ONLY = "NOTIFY_ONLY"
    CONFIRM = "CONFIRM"
    AUTO = "AUTO"


LADDER = (Autonomy.NOTIFY_ONLY, Autonomy.CONFIRM, Autonomy.AUTO)


class OnFailure(StrEnum):
    NOTIFY = "NOTIFY"
    SILENT = "SILENT"
    DISABLE_TRIGGER = "DISABLE_TRIGGER"


class TriggerError(ValueError):
    """A trigger spec is not valid. The message lists every problem."""

    def __init__(self, source: str, problems: list[str]) -> None:
        self.problems = problems
        super().__init__(f"{source}: " + "; ".join(problems))


_ID = re.compile(r"[a-z][a-z0-9_-]*\.[a-z0-9_.-]+")
_KEYS = frozenset({
    "id", "description", "source", "status", "planned_reason", "enabled", "config",
    "conditions", "action", "autonomy", "rate_limit", "loop_guard", "on_failure",
})  # fmt: skip
# The only values a template may use: what the event itself carries.
_TEMPLATE = re.compile(r"\{([^{}]*)\}")
TEMPLATE_FIELDS = frozenset({"event.path", "event.name", "event.folder", "event.time"})
CONDITIONS = frozenset({
    "file_size_mb", "filename_matches", "filename_not_matches", "extension_in", "age_s",
    "path_prefix", "disk_free_mb",
})  # fmt: skip
# Things that are never a finished file: a download in progress, an Office lock, a temp file.
ALWAYS_IGNORED = ("*.crdownload", "*.part", "*.partial", "*.tmp", "*.download", "~$*", ".~lock*")
MAINTENANCE = frozenset(
    {
        "retention_preview",
        "budget",
        "health",
        "nightly",
        "attention_meetings",
        "attention_replies",
        "attention_datasets",
        "attention_truth",  # S8: answers whose cited passage changed
        "attention_pagewatch",  # the browser extension: watched pages changed or got cheaper
        "attention_github",  # reviews asked of the owner, their pull requests approved or failing
    }
)
# Windows the front door opens for a person who is there (Phase 4, deliverable 8). A ui action
# changes nothing by itself: whatever the person then asks for passes the gate with them.
UI_ACTIONS = frozenset({"prompt_overlay"})
_SCHEDULE = re.compile(
    r"(?:daily (?P<daily>\d{2}:\d{2})"
    r"|weekly (?P<dow>mon|tue|wed|thu|fri|sat|sun) (?P<weekly>\d{2}:\d{2})"
    r"|every (?P<every>\d+)(?P<unit>[mh]))"
)
_HOTKEY = re.compile(r"(?:(?:ctrl|alt|shift|win)\+)+(?:[a-z0-9]|f\d{1,2}|space)")


@dataclass(frozen=True, slots=True)
class RateLimit:
    max_per_hour: int
    max_per_day: int


@dataclass(frozen=True, slots=True)
class LoopGuard:
    max_depth: int
    ignore_self_writes: bool


@dataclass(frozen=True, slots=True)
class Action:
    capability: str | None  # a capability id, dispatched with ``params`` (never resolved)
    params: Mapping[str, Any]
    request: str  # the words as the person would type them: the trace's text
    maintenance: str | None = None  # or one of vesper's own read-only reports
    ui: str | None = None  # or a window for the person who pressed the key (UI_ACTIONS)


@dataclass(frozen=True, slots=True)
class TriggerSpec:
    id: str
    description: str
    source: Source
    enabled: bool
    config: Mapping[str, Any]
    conditions: tuple[Mapping[str, Any], ...]
    action: Action
    autonomy: Autonomy
    rate_limit: RateLimit
    loop_guard: LoopGuard
    on_failure: OnFailure
    status: str = "active"  # or "planned": listed, never run
    planned_reason: str | None = None
    origin: str = "<memory>"
    extra: Mapping[str, Any] = field(default_factory=dict)

    @property
    def planned(self) -> bool:
        return self.status == "planned"

    @classmethod
    def from_mapping(cls, data: Any, origin: str = "<memory>") -> "TriggerSpec":
        problems: list[str] = []
        if not isinstance(data, Mapping):
            raise TriggerError(origin, ["a trigger spec must be a mapping"])
        unknown = set(data) - _KEYS
        if unknown:
            problems.append(f"unknown field(s): {', '.join(sorted(unknown))}")
        trigger_id = data.get("id")
        if not isinstance(trigger_id, str) or not _ID.fullmatch(trigger_id):
            problems.append("id must look like '<area>.<name>', lowercase")
            trigger_id = str(trigger_id)
        description = data.get("description")
        if not isinstance(description, str) or not description.strip():
            problems.append("description is required")
        source = _enum(data.get("source"), Source, "source", problems)
        status = data.get("status", "active")
        if status not in ("active", "planned"):
            problems.append("status must be active or planned")
        planned_reason = data.get("planned_reason")
        if status == "planned" and not planned_reason:
            problems.append("a planned trigger says why (planned_reason)")
        enabled = data.get("enabled", False)
        if not isinstance(enabled, bool):
            problems.append("enabled must be true or false")
        # Property 4: silence means NOTIFY_ONLY.
        autonomy = _enum(data.get("autonomy", "NOTIFY_ONLY"), Autonomy, "autonomy", problems)
        on_failure = _enum(data.get("on_failure", "NOTIFY"), OnFailure, "on_failure", problems)
        config = data.get("config") or {}
        if not isinstance(config, Mapping):
            problems.append("config must be a mapping")
            config = {}
        _check_config(source, config, problems)
        conditions = _conditions(data.get("conditions") or [], problems)
        action = _action(data.get("action"), status, problems)
        rate_limit = _rate_limit(data.get("rate_limit"), problems)
        loop_guard = _loop_guard(data.get("loop_guard"), problems)
        if problems:
            raise TriggerError(origin, problems)
        return cls(
            id=trigger_id, description=str(description).strip(), source=source, enabled=enabled,
            config=dict(config), conditions=conditions, action=action, autonomy=autonomy,
            rate_limit=rate_limit, loop_guard=loop_guard, on_failure=on_failure, status=status,
            planned_reason=planned_reason, origin=origin,
        )  # fmt: skip


def check_against(spec: TriggerSpec, registry: Any, autonomy: Autonomy | None = None) -> list[str]:
    """Problems with ``spec`` against the capability registry, at ``autonomy`` (default its own).

    Property 5, enforced here rather than by convention: never IRREVERSIBLE in AUTO, and never
    ALWAYS_CONFIRM in AUTO (nobody is there to confirm, so it could only ever be declined).
    """
    if spec.planned or spec.action.capability is None:
        return []
    level = autonomy or spec.autonomy
    capability = registry.by_id.get(spec.action.capability)
    if capability is None:
        return [f"{spec.id}: action capability {spec.action.capability} does not exist"]
    problems = []
    if str(capability.status) != "ACTIVE" or capability.intent.step_only:
        problems.append(f"{spec.id}: {capability.id} is not a capability a request may run")
    if level is Autonomy.AUTO and str(capability.side_effects) == "IRREVERSIBLE":
        problems.append(f"{spec.id}: {capability.id} is IRREVERSIBLE and may never run in AUTO")
    if level is Autonomy.AUTO and str(capability.confirmation) == "ALWAYS_CONFIRM":
        problems.append(f"{spec.id}: {capability.id} always asks first, so it cannot run in AUTO")
    known = set(capability.input_schema.get("properties", {}))
    for name in spec.action.params:
        if name not in known:
            problems.append(f"{spec.id}: {capability.id} has no parameter {name!r}")
    return problems


def default_specs_dir() -> Path:
    return Path(__file__).resolve().parent / "specs"


def load_triggers(directory: Path | None = None) -> tuple[list[TriggerSpec], list[str]]:
    """Every spec under ``directory``, and every problem found (a bad set is refused whole)."""
    folder = directory or default_specs_dir()
    specs: list[TriggerSpec] = []
    problems: list[str] = []
    seen: set[str] = set()
    for path in sorted(folder.glob("*.yaml")):
        try:
            spec = TriggerSpec.from_mapping(
                yaml.safe_load(path.read_text(encoding="utf-8")), path.name
            )
        except (TriggerError, yaml.YAMLError) as error:
            problems.append(str(error))
            continue
        if spec.id in seen:
            problems.append(f"{path.name}: id {spec.id} is used twice")
        seen.add(spec.id)
        specs.append(spec)
    return specs, problems


def render(template: Any, event: Mapping[str, Any]) -> Any:
    """Fill ``{event.path}`` and friends from the event; nothing else is ever substituted."""
    if not isinstance(template, str):
        return template
    return _TEMPLATE.sub(lambda m: str(event.get(m.group(1).removeprefix("event."), "")), template)


# ------------------------------------------------------------------ field checks
def _enum(value: Any, enum: Any, name: str, problems: list[str]) -> Any:
    try:
        return enum(value)
    except ValueError:
        problems.append(f"{name} must be one of {', '.join(m.value for m in enum)}, got {value!r}")
        return next(iter(enum))


def _check_config(source: Source, config: Mapping[str, Any], problems: list[str]) -> None:
    if source is Source.FILE_WATCH:
        path = config.get("path")
        if not isinstance(path, str) or not (path.startswith("known:") or Path(path).is_absolute()
                                             or path == "ask"):  # fmt: skip
            problems.append(
                "config.path must be absolute, 'known:<folder>' (Windows says where), or 'ask' "
                "(the owner names it when enabling)"
            )
        patterns = config.get("patterns")
        if (
            not isinstance(patterns, list)
            or not patterns
            or not all(isinstance(p, str) for p in patterns)
        ):
            problems.append("config.patterns must list file patterns, e.g. ['*.pdf']")
        if config.get("events", ["created"]) != ["created"]:
            problems.append("config.events: only [created] is supported")
        debounce = config.get("debounce_ms", 3000)
        if not isinstance(debounce, int) or debounce < 500:
            problems.append("config.debounce_ms must be at least 500 (a write must finish)")
        if config.get("recursive"):
            problems.append("config.recursive is not supported: watch the narrowest folder")
    elif source is Source.SCHEDULE:
        at = config.get("at")
        if not isinstance(at, str) or not _SCHEDULE.fullmatch(at):
            problems.append("config.at must be 'daily HH:MM', 'weekly sun HH:MM' or 'every 30m'")
    elif source is Source.HOTKEY:
        keys = config.get("keys")
        if not isinstance(keys, str) or not _HOTKEY.fullmatch(keys.lower()):
            problems.append("config.keys must look like 'ctrl+alt+space'")
    elif source is Source.WEBHOOK:
        if "host" in config:
            problems.append("config.host is not allowed: a webhook binds 127.0.0.1, always")
        port = config.get("port", 8765)
        if not isinstance(port, int) or not 1024 <= port <= 65535:
            problems.append("config.port must be between 1024 and 65535")


def _conditions(value: Any, problems: list[str]) -> tuple[Mapping[str, Any], ...]:
    if not isinstance(value, list):
        problems.append("conditions must be a list")
        return ()
    parsed = []
    for item in value:
        if not isinstance(item, Mapping) or len(item) != 1:
            problems.append("each condition is one rule, e.g. {file_size_mb: {lt: 100}}")
            continue
        ((name, argument),) = item.items()
        if name not in CONDITIONS:
            problems.append(f"unknown condition {name!r} (known: {', '.join(sorted(CONDITIONS))})")
            continue
        if name in ("filename_matches", "filename_not_matches"):
            try:
                re.compile(str(argument))
            except re.error as error:
                problems.append(f"{name}: {error}")
        parsed.append(dict(item))
    return tuple(parsed)


def _action(value: Any, status: str, problems: list[str]) -> Action:
    if not isinstance(value, Mapping):
        problems.append("action is required")
        return Action(None, {}, "")
    capability, maintenance = value.get("capability"), value.get("maintenance")
    ui = value.get("ui")
    if sum(kind is not None for kind in (capability, maintenance, ui)) != 1:
        problems.append("action names exactly one of capability, maintenance or ui")
    if maintenance is not None and maintenance not in MAINTENANCE:
        problems.append(f"action.maintenance must be one of {', '.join(sorted(MAINTENANCE))}")
    if ui is not None and ui not in UI_ACTIONS:
        problems.append(f"action.ui must be one of {', '.join(sorted(UI_ACTIONS))}")
    params = value.get("params") or {}
    if not isinstance(params, Mapping):
        problems.append("action.params must be a mapping")
        params = {}
    request = value.get("request")
    if not isinstance(request, str) or not request.strip():
        problems.append("action.request is required: the words as you would type them")
        request = ""
    for text in [request, *[v for v in params.values() if isinstance(v, str)]]:
        for name in _TEMPLATE.findall(text):
            if name not in TEMPLATE_FIELDS:
                problems.append(
                    f"template field {{{name}}} is not one of {sorted(TEMPLATE_FIELDS)}"
                )
    return Action(capability, dict(params), request.strip(), maintenance, ui)


def _rate_limit(value: Any, problems: list[str]) -> RateLimit:
    if not isinstance(value, Mapping):
        problems.append("rate_limit is required (safety property 2)")
        return RateLimit(0, 0)
    hour, day = value.get("max_per_hour"), value.get("max_per_day")
    if not all(isinstance(n, int) and n > 0 for n in (hour, day)) or hour > day:
        problems.append("rate_limit needs max_per_hour <= max_per_day, both positive")
        return RateLimit(0, 0)
    return RateLimit(hour, day)


def _loop_guard(value: Any, problems: list[str]) -> LoopGuard:
    if (
        not isinstance(value, Mapping)
        or "max_depth" not in value
        or ("ignore_self_writes" not in value)
    ):
        problems.append("loop_guard needs max_depth and ignore_self_writes (safety property 1)")
        return LoopGuard(0, True)
    depth, ignore = value["max_depth"], value["ignore_self_writes"]
    if not isinstance(depth, int) or not 0 <= depth <= 3 or not isinstance(ignore, bool):
        problems.append("loop_guard.max_depth must be 0-3 and ignore_self_writes true or false")
    return LoopGuard(depth if isinstance(depth, int) else 0, bool(ignore))
