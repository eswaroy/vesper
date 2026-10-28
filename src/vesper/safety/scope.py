"""W02: a task touches only what its confirmed plan names.

The undo journal is the one way a change reaches the owner's files or another service ("nothing
touches a person's files except through its primitives"), so the limit sits there. When an
ACTION applies its plan, the executor hands it the journal held to that plan's scope
(``ScopedJournal``): the paths the plan's changes name (targets and sources), the services they
change, and the request's own id. Anything else is refused (``OutOfScope``) before a journal row
is written or a byte changes. The plan is the one the gate showed: a foreground ACTION's, a
composite step's (asked mid-chain), a queued job's (rebuilt from the confirmed plan), so an
earlier yes never covers a target it did not show.

One staging place is in scope without being named: the request's own run folder
(``data/runs/<trace id>/``), which vesper alone writes, as a move's source (``gh.clone`` makes
the clone there, then moves it once into the confirmed folder).

What it bounds is what goes through the journal. A handler that wrote around the journal would
already break the action-safety rules the lint enforces (no ``os.remove``, no ``shutil.rmtree``);
this is the limit for everything that keeps them.
"""

import hashlib
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.safety.undo import SERVICE_NAMES, UndoError

# A change names its service as the gate says it ("Google Calendar"); the journal keys it
# ("gcal"). The journal's own table maps one to the other.
_JOURNAL_KEYS = {name: key for key, name in SERVICE_NAMES.items()}


class OutOfScope(UndoError):
    """A change the confirmed plan did not name: refused before anything is recorded or made."""


def _absolute(path: Any) -> Path | None:
    if isinstance(path, Path) and path.is_absolute():
        return Path(path).resolve(strict=False)
    return None


@dataclass(frozen=True, slots=True)
class TaskScope:
    """What one task may touch: the plan's paths and services, under the request's id."""

    trace_id: str
    paths: frozenset[Path]
    services: frozenset[str]
    staging: Path | None = None  # the request's own run folder: a move may start there

    @classmethod
    def of(cls, plan: Any, trace_id: str, *, runs_root: Path | None = None) -> "TaskScope":
        """The scope a plan names: every absolute ``target`` and ``source`` of its changes, and
        every ``service`` they change. A plan with no changes names nothing."""
        paths: set[Path] = set()
        services: set[str] = set()
        for change in getattr(plan, "changes", None) or ():
            for name in ("target", "source"):
                found = _absolute(getattr(change, name, None))
                if found is not None:
                    paths.add(found)
            service = getattr(change, "service", None)
            if isinstance(service, str) and service:
                services.add(_JOURNAL_KEYS.get(service, service))
        if runs_root is None:
            from vesper.core.paths import data_dir

            runs_root = data_dir() / "runs"
        staging = Path(runs_root).resolve(strict=False) / trace_id
        return cls(trace_id, frozenset(paths), frozenset(services), staging)

    def as_trace_detail(self) -> dict[str, Any]:
        """For the request's row: how much the scope names, never a path."""
        joined = "\n".join(sorted(str(path) for path in self.paths))
        return {
            "paths": len(self.paths),
            "services": sorted(self.services),
            "digest": hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16],
        }

    # ------------------------------------------------------------- the checks
    def check_id(self, trace_id: str) -> None:
        if trace_id != self.trace_id:
            raise OutOfScope(f"a change recorded under {trace_id} belongs to another request than "
                             f"{self.trace_id}; nothing was changed")  # fmt: skip

    def check_path(self, path: Path, *, as_source: bool = False) -> None:
        found = Path(path).resolve(strict=False)
        if found in self.paths:
            return
        if as_source and self.staging is not None and found.is_relative_to(self.staging):
            return
        raise OutOfScope(f"{found} is outside what was confirmed for this task; nothing was "
                         "changed")  # fmt: skip

    def check_service(self, service: str) -> None:
        if service not in self.services:
            raise OutOfScope(f"a change to {service} is outside what was confirmed for this task; "
                             "nothing was changed")  # fmt: skip


class ScopedJournal:
    """The undo journal, held to one task's scope. Reading passes straight through."""

    def __init__(self, journal: Any, scope: TaskScope) -> None:
        self._journal = journal
        self.scope = scope

    def __getattr__(self, name: str) -> Any:
        return getattr(self._journal, name)

    def _held(self, trace_id: str, paths: Iterable[Path], sources: Iterable[Path] = ()) -> None:
        self.scope.check_id(trace_id)
        for path in paths:
            self.scope.check_path(path)
        for path in sources:
            self.scope.check_path(path, as_source=True)

    def create_file(self, trace_id: str, path: Path, write: Any) -> Any:
        self._held(trace_id, [path])
        return self._journal.create_file(trace_id, path, write)

    def make_dir(self, trace_id: str, path: Path) -> Any:
        self._held(trace_id, [path])
        return self._journal.make_dir(trace_id, path)

    def move(self, trace_id: str, source: Path, destination: Path) -> Any:
        self._held(trace_id, [destination], [source])
        return self._journal.move(trace_id, source, destination)

    def trash(self, trace_id: str, path: Path) -> Any:
        self._held(trace_id, [path])
        return self._journal.trash(trace_id, path)

    def overwrite(self, trace_id: str, path: Path, write: Any) -> Any:
        self._held(trace_id, [path])
        return self._journal.overwrite(trace_id, path, write)

    def remote(self, trace_id: str, *, service: str, **change: Any) -> Any:
        self.scope.check_id(trace_id)
        self.scope.check_service(service)
        return self._journal.remote(trace_id, service=service, **change)
