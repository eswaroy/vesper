"""Capability health (plan section 25): which capabilities are set aside, why, and since when.

A spec's ``status`` is what its YAML declares; whether it still *works on this machine* is a
fact about the machine, so it lives apart, in ``data/health/status.json``: one **mark** per
capability, for the version it was found broken in, with where the finding came from (a smoke
test, or three environment failures in a row at runtime), the reason and the trace ids.

The registry applies the marks (``Registry(..., health=)``): a marked spec is handed out as a
copy whose status is DEGRADED (``dataclasses.replace``), so every reader of status (the
registry's views, the resolver, the interpreter, composites, the executor) sees it without code
of its own, and the YAML is never edited. A composite with a marked step is set aside too. A mark
applies only to the version it names: a new version is ACTIVE until it is checked. The registry
re-reads the file when it changes (one ``stat``, at the start of every request), so a mark the
weekly job writes reaches a prompt or tray already running.

**Environment, not input.** Only an unmet precondition about the machine counts toward three in
a row: a program (``binary_available``), a local service (``service_available``), or a path the
spec names outright (a precondition whose argument names no parameter). A file the person named
that is missing, a handler's "cannot run on this input", a missing key (configuration, already
filtered by the registry), being offline or a full disk (the machine, not the capability) never
do: three bad inputs in a row must not set a healthy capability aside.

Marks are vesper's own state, written whole then renamed (never half a file), and only ever
*restrict* what vesper does: a passing check clears one.
"""

import json
import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from vesper.core import paths

SMOKE = "smoke"
PRECONDITIONS = "preconditions"
CONSECUTIVE = 3  # plan section 25: three environment failures in a row set a capability aside
ENVIRONMENT_KINDS = frozenset({"binary_available", "service_available"})
_PATH_KINDS = frozenset({"file_exists", "dir_exists"})


def default_path() -> Path:
    return paths.data_dir() / "health" / "status.json"


def environment_condition(kind: str, argument: Any) -> bool:
    """Is this precondition about the machine rather than the request?"""
    if kind in ENVIRONMENT_KINDS:
        return True
    return kind in _PATH_KINDS and isinstance(argument, str) and "{" not in argument


def label(kind: str, target: Any) -> str:
    """How an unmet environment condition is recorded: ``binary_available:soffice``."""
    return f"{kind}:{target}"


@dataclass(frozen=True, slots=True)
class Mark:
    capability: str
    version: str
    since: str  # local ISO time it was set aside
    source: str  # SMOKE | PRECONDITIONS
    reason: str  # one sentence, from the check that failed
    traces: tuple[str, ...] = ()

    def describe(self) -> str:
        how = "its smoke test failed" if self.source == SMOKE else (
            f"it failed {CONSECUTIVE} times in a row for a reason about this machine"
        )  # fmt: skip
        return f"set aside since {self.since[:16].replace('T', ' ')}: {how} ({self.reason})"


@dataclass(slots=True)
class HealthState:
    """The marks, read from and written to one small JSON file."""

    path: Path
    marks: dict[str, Mark] = field(default_factory=dict)
    _seen: tuple[int, int] | None = None  # (mtime_ns, size) of the file when last read

    @classmethod
    def open(cls, path: Path | None = None) -> "HealthState":
        state = cls(path or default_path())
        state.reload()
        return state

    # ------------------------------------------------------------------ reading
    def stamp(self) -> tuple[int, int] | None:
        """The file's (mtime_ns, size) now, or None when there is none: one ``stat``."""
        return self._stamp()

    def _stamp(self) -> tuple[int, int] | None:
        try:
            found = self.path.stat()
        except OSError:
            return None
        return found.st_mtime_ns, found.st_size

    def changed(self) -> bool:
        """Has the file changed since it was read? One ``stat``: cheap enough for every request."""
        return self._stamp() != self._seen

    def reload(self) -> None:
        self._seen = self._stamp()
        if self._seen is None:
            self.marks = {}
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            # An unreadable file sets nothing aside: health only ever restricts, and a broken
            # file must not take capabilities away. `vesper health` rewrites it.
            self.marks = {}
            return
        self.marks = {
            capability: Mark(
                capability=capability,
                version=str(entry.get("version", "")),
                since=str(entry.get("since", "")),
                source=str(entry.get("source", SMOKE)),
                reason=str(entry.get("reason", "")),
                traces=tuple(entry.get("traces", ())),
            )
            for capability, entry in (raw.get("marks") or {}).items()
            if isinstance(entry, dict)
        }

    def degraded(self, specs: Iterable[Any]) -> dict[str, Mark]:
        """The marks that apply: a capability that exists, at the version the mark names."""
        return {
            spec.id: self.marks[spec.id]
            for spec in specs
            if spec.id in self.marks and self.marks[spec.id].version == spec.version
        }

    # ------------------------------------------------------------------ writing
    def set_aside(
        self, spec: Any, *, source: str, reason: str, traces: Sequence[str] = (), now=None
    ) -> Mark:
        when = time.strftime(
            "%Y-%m-%dT%H:%M:%S", time.localtime(time.time() if now is None else now)
        )
        mark = Mark(spec.id, spec.version, when, source, reason.strip()[:300], tuple(traces))
        self.marks[spec.id] = mark
        self._save()
        return mark

    def clear(self, capability_id: str) -> bool:
        if capability_id not in self.marks:
            return False
        del self.marks[capability_id]
        self._save()
        return True

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {"marks": {c: asdict(m) | {"traces": list(m.traces)} for c, m in self.marks.items()}}
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_bytes(json.dumps(data, indent=1, sort_keys=True).encode("utf-8"))
        temporary.replace(self.path)
        self._seen = self._stamp()


# ------------------------------------------------------------------ three in a row
def note_environment_failure(
    state: "HealthState",
    store: Any,
    spec: Any,
    *,
    trace_id: str,
    unmet: Sequence[str],
    reason: str,
) -> Mark | None:
    """After a request failed for the machine: set the capability aside on the third in a row.

    The two before it are read from the traces (``TraceStore.environment_failures``), so a
    restart forgets nothing. Off the always-run path: called only when a run failed with an
    unmet environment condition.
    """
    if not unmet or state is None or store is None:
        return None
    earlier = store.environment_failures(spec.id, before=trace_id, limit=CONSECUTIVE - 1)
    if len(earlier) < CONSECUTIVE - 1 or not all(earlier):
        return None
    return state.set_aside(spec, source=PRECONDITIONS, reason=reason, traces=(trace_id,))


def as_rows(marks: Mapping[str, Mark]) -> list[dict[str, Any]]:
    """Content-free rows for a report: ids, versions, sources, times."""
    return [
        {"capability": m.capability, "version": m.version, "since": m.since, "source": m.source}
        for m in sorted(marks.values(), key=lambda m: m.capability)
    ]
