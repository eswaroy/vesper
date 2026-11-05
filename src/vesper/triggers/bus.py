"""The trigger bus: every event passes the same checks, in this order, before anything fires.

1. **Kill switch** (property 3): paused means nothing fires, checked per event from a file.
2. **Enabled**: a trigger this machine has not enabled records the event and stops.
3. **Conditions**: rules only (size, name, extension, age, place, free disk); never a model.
4. **Loop guard** (property 1): a file vesper itself wrote (found in the undo journal, where
   every write to a person's files is recorded first) is ignored when ``ignore_self_writes``;
   otherwise the event inherits the depth of the firing that wrote it, plus one, and stops past
   ``max_depth``. vesper's own folders are never watched at all (``watchers``).
5. **Rate limit** (property 2): counted from the run records, before firing. The first
   refusal in an hour is notified; the rest are only recorded.
6. **Autonomy** (property 4): NOTIFY_ONLY decides what it would do as a dry run and says so;
   CONFIRM records a proposal the person approves (``vesper triggers approve``); AUTO runs it,
   pre-approved for what ``--yes`` may cover and never more (property 5 is checked at load).

Every firing goes through ``fire``, which the front door provides: the request path with the
trigger's own words, ``entry_point = trigger:<id>`` (property 6). Every event that reaches the
bus is a ``trigger_runs`` row, whatever became of it.
"""

import fnmatch
import re
import shutil
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vesper.triggers.spec import Autonomy, OnFailure, TriggerSpec, check_against
from vesper.triggers.store import TriggerStore

SELF_WRITE_WINDOW_S = 600.0  # a journalled write this recent is vesper's own doing


@dataclass(frozen=True, slots=True)
class Event:
    trigger_id: str
    kind: str  # created | schedule | hotkey | webhook | manual
    data: Mapping[str, Any] = field(default_factory=dict)  # path, name, folder, time, ...
    ts: float = field(default_factory=time.time)


@dataclass(frozen=True, slots=True)
class Fired:
    """What ``fire`` reports back: the request row it wrote and how it ended."""

    trace_id: str | None
    status: str  # the request's outcome: executed, dry_run, failed, declined, queued, ...
    summary: str  # one line for the notification, no file contents
    notify: bool = True  # a source may already have queued its specific notices


Fire = Callable[[TriggerSpec, Event, Autonomy, int], Fired]


class TriggerBus:
    def __init__(
        self,
        specs: list[TriggerSpec],
        store: TriggerStore,
        fire: Fire,
        *,
        notify: Callable[[str, str], Any] | None = None,
        self_write: Callable[[str], str | None] | None = None,
        registry: Any = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.specs = {spec.id: spec for spec in specs if not spec.planned}
        self.store = store
        self._fire = fire
        self._notify = notify or (lambda title, message: None)
        self._self_write = self_write or (lambda path: None)
        self._registry = registry
        self._clock = clock

    # ------------------------------------------------------------ state
    def enabled(self, spec: TriggerSpec) -> bool:
        state = self.store.state(spec.id)
        return spec.enabled if state.enabled is None else state.enabled

    def autonomy(self, spec: TriggerSpec) -> Autonomy:
        state = self.store.state(spec.id)
        level = Autonomy(state.autonomy) if state.autonomy else spec.autonomy
        # A stored promotion is checked again, every time: property 5 does not trust state.
        if self._registry is not None and check_against(spec, self._registry, level):
            return Autonomy.NOTIFY_ONLY
        return level

    # ------------------------------------------------------------ one event
    def handle(self, event: Event, depth: int = 0) -> str:
        """Run every check, fire if all pass, and record the outcome (returned)."""
        spec = self.specs.get(event.trigger_id)
        data = dict(event.data)
        if spec is None:
            return self._record(event, "unknown_trigger", depth)
        if self.store.paused():
            return self._record(event, "paused", depth)
        if not self.enabled(spec):
            return self._record(event, "disabled", depth)
        failed = _failed_condition(spec, data)
        if failed:
            return self._record(event, "filtered", depth, detail={"condition": failed})

        path = data.get("path")
        if path:
            writer_trace = self._self_write(str(path))
            if writer_trace is not None:
                if spec.loop_guard.ignore_self_writes:
                    return self._record(event, "self_write", depth,
                                        detail={"written_by": writer_trace})  # fmt: skip
                depth = max(depth, (self.store.depth_of(writer_trace) or 0) + 1)
        if depth > spec.loop_guard.max_depth:
            return self._record(event, "loop_guard", depth,
                                detail={"max_depth": spec.loop_guard.max_depth})  # fmt: skip

        now = self._clock()
        hourly = self.store.fired_since(spec.id, now - 3600)
        daily = self.store.fired_since(spec.id, now - 86400)
        if hourly >= spec.rate_limit.max_per_hour or daily >= spec.rate_limit.max_per_day:
            if not self.store.outcome_since(spec.id, "rate_limited", now - 3600):
                self._notify(
                    f"vesper: {spec.id} paused by its rate limit",
                    f"{hourly} this hour, {daily} today; it resumes by itself",
                )
            return self._record(event, "rate_limited", depth,
                                detail={"hour": hourly, "day": daily})  # fmt: skip

        level = self.autonomy(spec)
        try:
            fired = self._fire(spec, event, level, depth)
        except Exception as error:  # a trigger must never take the bus down
            fired = Fired(None, "failed", f"{type(error).__name__}: {error}")
        return self._settle(spec, event, level, depth, fired)

    def _settle(
        self, spec: TriggerSpec, event: Event, level: Autonomy, depth: int, fired: Fired
    ) -> str:
        failed = fired.status in ("failed", "blocked")
        if failed:
            outcome = "failed"
        elif not fired.notify:
            outcome = "observed"  # source checked; the attention queue decides actual delivery
        elif spec.action.ui:
            outcome = "opened"  # a window for the person at the keyboard: nothing to announce
        elif level is Autonomy.NOTIFY_ONLY:
            outcome = "notified"
        elif level is Autonomy.CONFIRM:
            outcome = "proposed"
        else:
            outcome = "ran"
        run_id = self.store.record(
            spec.id, outcome, event=_event_json(event), trace_id=fired.trace_id, depth=depth,
            autonomy=str(level), detail={"status": fired.status},
        )  # fmt: skip
        if failed and spec.on_failure is OnFailure.DISABLE_TRIGGER:
            self.store.set_state(spec.id, enabled=False)
        if not fired.notify:
            pass
        elif failed:
            if spec.on_failure is not OnFailure.SILENT:
                self._notify(f"vesper: {spec.id} failed", fired.summary)
        elif outcome == "opened":
            pass
        elif outcome == "notified":
            self._notify(f"vesper noticed: {spec.description}", fired.summary)
        elif outcome == "proposed":
            self._notify(
                f"vesper asks: {spec.description}",
                f"{fired.summary} To do it: vesper triggers approve {run_id[:8]}",
            )
        else:
            self._notify(f"vesper did: {spec.description}", fired.summary)
        if spec.source.value == "SCHEDULE":
            self.store.set_state(spec.id, last_fired=event.ts)
        return outcome

    def _record(self, event: Event, outcome: str, depth: int, detail: dict | None = None) -> str:
        self.store.record(event.trigger_id, outcome, event=_event_json(event), depth=depth,
                          detail=detail)  # fmt: skip
        return outcome


def _event_json(event: Event) -> dict[str, Any]:
    return {"kind": event.kind, "ts": event.ts, **dict(event.data)}


# ------------------------------------------------------------------ conditions (rules)
def _failed_condition(spec: TriggerSpec, data: Mapping[str, Any]) -> str | None:
    """The first condition the event does not meet, or None. Rules only, never a model."""
    path = Path(str(data["path"])) if data.get("path") else None
    for condition in spec.conditions:
        ((name, argument),) = condition.items()
        if not _meets(name, argument, path):
            return name
    return None


def _meets(name: str, argument: Any, path: Path | None) -> bool:
    if name == "disk_free_mb":
        target = path.parent if path is not None else Path.home()
        return _compare(shutil.disk_usage(target).free / 1_048_576, argument)
    if path is None:
        return False  # a file condition on an event with no file: not met
    if name == "file_size_mb":
        try:
            return _compare(path.stat().st_size / 1_048_576, argument)
        except OSError:
            return False
    if name == "age_s":
        try:
            return _compare(time.time() - path.stat().st_mtime, argument)
        except OSError:
            return False
    if name == "filename_matches":
        return re.search(str(argument), path.name) is not None
    if name == "filename_not_matches":
        return re.search(str(argument), path.name) is None
    if name == "extension_in":
        return path.suffix.lower() in {str(ext).lower() for ext in argument}
    if name == "path_prefix":
        return str(path).lower().startswith(str(argument).lower())
    return False


def _compare(value: float, argument: Any) -> bool:
    if not isinstance(argument, Mapping):
        return False
    checks = {"lt": value < argument.get("lt", float("inf")),
              "gt": value > argument.get("gt", float("-inf"))}  # fmt: skip
    return all(checks[key] for key in argument if key in checks)


def matches_patterns(name: str, patterns: list[str]) -> bool:
    """A file name matches a watch's patterns and none of the always-ignored ones."""
    from vesper.triggers.spec import ALWAYS_IGNORED

    lowered = name.lower()
    if any(fnmatch.fnmatch(lowered, pattern.lower()) for pattern in ALWAYS_IGNORED):
        return False
    return any(fnmatch.fnmatch(lowered, pattern.lower()) for pattern in patterns)
