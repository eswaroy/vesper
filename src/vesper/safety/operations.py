"""W03: the operation ledger. What each ACTION was doing when the process stopped.

The undo journal records each change before it is made; this records the operation around them:
one row per ACTION applied, in the journal's own database (written with full sync, so a row is
on disk before the handler starts), beside ``undo_journal`` and ``remote_changes``, which it does
not alter. ``vesper forget`` removes a request's rows with its journal rows.

A row holds **no words, paths or values**: the request's trace id, the capability and version,
an operation key (a hash of the capability and its parameters, the request's own words left
out, so the same request asked again has the same key), how many changes its plan names and
whether every one of them goes through the journal, its state, the process holding it, and
whether the request's trace row has been written. What was changed stays in the journal's rows.

States: ``running`` (written before the handler starts), ``applied`` (the handler returned),
``verified`` or ``failed`` (after its checks); recovery (``core/recovery.py``) adds
``recovered``, ``settled`` and ``interrupted``.

A row is **abandoned** when its trace row was never written and nothing is running it: the
process holding it has gone, or it is this process's own and no request here is running it (a
Ctrl+C, or a trial's stop, unwound it while the row was open). A process is named by its id and
its creation time, so an id Windows has given to another program since is not taken for it.
"""

import functools
import hashlib
import json
import os
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from typing import Any

SCHEMA = (
    "CREATE TABLE IF NOT EXISTS operations ("
    " id INTEGER PRIMARY KEY,"
    " trace_id TEXT NOT NULL,"
    " ts REAL NOT NULL,"
    " updated REAL NOT NULL,"
    " capability TEXT NOT NULL,"
    " version TEXT NOT NULL,"
    " op_key TEXT NOT NULL,"  # sha256 of the capability and its parameters, words left out
    " entry_point TEXT,"
    " planned INTEGER NOT NULL,"  # the changes its plan names
    " journaled INTEGER NOT NULL CHECK (journaled IN (0, 1)),"  # every one through the journal
    " state TEXT NOT NULL CHECK (state IN ('running', 'applied', 'verified', 'failed',"
    "   'recovered', 'settled', 'interrupted')),"
    " holder TEXT NOT NULL,"  # '<process id>:<its creation time>'
    " traced INTEGER NOT NULL DEFAULT 0 CHECK (traced IN (0, 1)),"
    " verdict TEXT)",  # JSON, ids and counts only: what recovery found
    "CREATE INDEX IF NOT EXISTS idx_operations_open ON operations(traced, op_key)",
    "CREATE INDEX IF NOT EXISTS idx_operations_trace ON operations(trace_id)",
)
STATES = ("running", "applied", "verified", "failed", "recovered", "settled", "interrupted")
WORDS = frozenset({"asked"})  # the request's own words, handed to some handlers: not the operation
# A planned change the journal records: a file operation on an absolute path (a clone is placed
# by one journalled move), or a change on a service the journal's remote table keeps.
FILE_OPERATIONS = frozenset({"mkdir", "create", "edit", "move", "trash", "clone"})


def journal_backed(change: Any) -> bool:
    """Whether the journal will hold a row for this planned change (so that no row means the
    change was never reached). A change that acts elsewhere (an application, a page, a send)
    leaves none, and after a stop its effect cannot be read back."""
    from pathlib import Path

    from vesper.safety.undo import SERVICE_NAMES

    service = getattr(change, "service", None)
    if isinstance(service, str) and (service in SERVICE_NAMES or service in SERVICE_NAMES.values()):
        return True
    target = getattr(change, "target", None)
    return (getattr(change, "operation", None) in FILE_OPERATIONS
            and isinstance(target, Path) and target.is_absolute())  # fmt: skip


def key(capability: str, params: Mapping[str, Any]) -> str:
    """The same operation asked again has the same key: its words are left out, its order too."""
    kept = {name: value for name, value in params.items() if name not in WORDS}
    canonical = json.dumps([capability, kept], sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ which process holds a row
def _started_at(pid: int) -> int | None:
    """When a running process began (Windows' own creation time), or None when there is none."""
    if os.name != "nt":
        return 0 if pid == os.getpid() else None
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    process = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not process:
        return None
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(process, ctypes.byref(code)) or code.value != 259:
            return None  # STILL_ACTIVE is 259: anything else has ended
        times = [wintypes.FILETIME() for _ in range(4)]
        if not kernel32.GetProcessTimes(process, *(ctypes.byref(t) for t in times)):
            return None
        created = times[0]
        return (created.dwHighDateTime << 32) | created.dwLowDateTime
    finally:
        kernel32.CloseHandle(process)


HOLDER = f"{os.getpid()}:{_started_at(os.getpid())}"


def running(holder: str) -> bool:
    """Whether the process named ``holder`` is still running."""
    if holder == HOLDER:
        return True
    pid, _, started = holder.partition(":")
    try:
        return _started_at(int(pid)) == int(started)
    except ValueError:
        return False


# Rows this process is running now: (the journal's database, row id) -> the thread running the
# request. A stop that unwinds the request (a Ctrl+C) takes its rows out, whether it came inside
# the handler or after it returned and before the trace row was written (``releasing``); a
# process that dies takes them all.
_IN_FLIGHT: dict[tuple[str, int], int] = {}


def release_thread() -> None:
    """This thread's request unwound: nothing here runs its rows any more."""
    mine = threading.get_ident()
    for place in [place for place, thread in list(_IN_FLIGHT.items()) if thread == mine]:
        _IN_FLIGHT.pop(place, None)


def releasing(function: Callable[..., Any]) -> Callable[..., Any]:
    """For a request path (``run_request``, ``run_job``): when it unwinds by anything raised,
    the rows its thread began and did not trace are let go, so a retry finds them abandoned. A
    thread runs one request at a time, so those rows are this request's."""

    @functools.wraps(function)
    def unwinding(*args: Any, **kwargs: Any) -> Any:
        try:
            return function(*args, **kwargs)
        except BaseException:
            release_thread()
            raise

    return unwinding


@dataclass(frozen=True, slots=True)
class Op:
    """One ledger row."""

    id: int
    trace_id: str
    ts: float
    updated: float
    capability: str
    version: str
    op_key: str
    entry_point: str | None
    planned: int
    journaled: bool
    state: str
    holder: str
    traced: bool
    verdict: dict[str, Any] | None

    @classmethod
    def from_row(cls, row: Any) -> "Op":
        return cls(
            row["id"], row["trace_id"], row["ts"], row["updated"], row["capability"],
            row["version"], row["op_key"], row["entry_point"], row["planned"],
            bool(row["journaled"]), row["state"], row["holder"], bool(row["traced"]),
            json.loads(row["verdict"]) if row["verdict"] else None,
        )  # fmt: skip

    def as_row(self) -> dict[str, Any]:
        return asdict(self)


class Ledger:
    """The ``operations`` table of one journal's database."""

    def __init__(self, db: Any, place: str, clock: Callable[[], float] = time.time) -> None:
        self._db = db
        self._place = place
        self._clock = clock

    def begin(self, trace_id: str, *, capability: str, version: str, params: Mapping[str, Any],
              planned: int, journaled: bool, entry_point: str | None = None) -> int:  # fmt: skip
        """A row in state ``running``, committed before the handler starts, held by this
        process until ``release`` or ``traced``."""
        now = self._clock()
        cursor = self._db.execute(
            "INSERT INTO operations (trace_id, ts, updated, capability, version, op_key,"
            " entry_point, planned, journaled, state, holder) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?,"
            " 'running', ?)",
            (trace_id, now, now, capability, version, key(capability, params), entry_point,
             int(planned), int(journaled), HOLDER),
        )  # fmt: skip
        op_id = int(cursor.lastrowid)
        _IN_FLIGHT[(self._place, op_id)] = threading.get_ident()
        return op_id

    def mark(self, op_id: int, state: str) -> None:
        if state not in STATES:
            raise ValueError(f"an operation is one of {STATES}")
        self._db.execute(
            "UPDATE operations SET state = ?, updated = ? WHERE id = ?",
            (state, self._clock(), op_id),
        )

    def release(self, op_id: int) -> None:
        """This process is no longer running the row (a stop unwound it)."""
        _IN_FLIGHT.pop((self._place, op_id), None)

    def release_trace(self, trace_id: str) -> None:
        """This request returned without a durable trace: leave its rows recoverable."""
        for found in self._db.execute(
            "SELECT id FROM operations WHERE trace_id = ? AND traced = 0", (trace_id,)
        ).fetchall():
            _IN_FLIGHT.pop((self._place, found["id"]), None)

    def has_untraced(self, trace_id: str) -> bool:
        """Whether this request has an operation whose trace is not durable yet."""
        return (
            self._db.execute(
                "SELECT 1 FROM operations WHERE trace_id = ? AND traced = 0 LIMIT 1",
                (trace_id,),
            ).fetchone()
            is not None
        )

    def traced(self, trace_id: str) -> None:
        """The request's trace row is written: nothing about it is left to recover."""
        rows = self._db.execute("SELECT id FROM operations WHERE trace_id = ?", (trace_id,))
        for found in rows.fetchall():
            _IN_FLIGHT.pop((self._place, found["id"]), None)
        self._db.execute(
            "UPDATE operations SET traced = 1, updated = ? WHERE trace_id = ?",
            (self._clock(), trace_id),
        )

    def settle(
        self,
        op_id: int,
        state: str,
        verdict: Mapping[str, Any],
        *,
        traced: bool = True,
    ) -> None:
        """What recovery found (ids and counts only), and whether its trace is durable."""
        if state not in ("recovered", "settled", "interrupted"):
            raise ValueError("recovery leaves an operation recovered, settled or interrupted")
        self._db.execute(
            "UPDATE operations SET state = ?, verdict = ?, traced = ?, updated = ? WHERE id = ?",
            (state, json.dumps(dict(verdict)), int(traced), self._clock(), op_id),
        )
        _IN_FLIGHT.pop((self._place, op_id), None)

    def get(self, op_id: int) -> Op | None:
        found = self._db.execute("SELECT * FROM operations WHERE id = ?", (op_id,)).fetchone()
        return Op.from_row(found) if found is not None else None

    def abandoned(self, op_key: str | None = None) -> list[Op]:
        """Rows whose trace row was never written and that nothing is running, oldest first."""
        sql = "SELECT * FROM operations WHERE traced = 0"
        args: tuple[Any, ...] = ()
        if op_key is not None:
            sql, args = sql + " AND op_key = ?", (op_key,)
        found = [Op.from_row(row) for row in self._db.execute(sql + " ORDER BY id", args)]
        return [op for op in found if not self._held(op)]

    def waiting(self, op_key: str | None = None) -> list[Op]:
        """Rows recovery could not settle (partly made, or unclear): the owner's to look at."""
        sql = "SELECT * FROM operations WHERE state = 'interrupted'"
        args: tuple[Any, ...] = ()
        if op_key is not None:
            sql, args = sql + " AND op_key = ?", (op_key,)
        return [Op.from_row(row) for row in self._db.execute(sql + " ORDER BY id", args)]

    def _held(self, op: Op) -> bool:
        if op.holder == HOLDER:
            return (self._place, op.id) in _IN_FLIGHT
        return running(op.holder)
