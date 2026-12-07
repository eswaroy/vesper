"""The undo journal: every change to the person's files is written down BEFORE it happens.

Invariant 6 — every mutation is reversible or confirmed. This module makes the first
half mechanical. Handlers never touch a person's files directly: they call the
primitives here (``create_file``, ``make_dir``, ``move``, ``trash``, ``overwrite``),
and each one

1. writes its journal row and commits it (``status = pending``),
2. takes a real backup copy first when the change destroys content (trash, overwrite),
3. performs the change,
4. marks the row ``done`` with what it left behind (a content hash where it matters).

If the process dies between 1 and 4 the row stays ``pending``: a spurious undo record,
which is harmless — undo checks the disk before acting. The reverse order would lose
the ability to undo, which is not harmless.

Undo is per operation, and an operation is one request (one ``trace_id``): organising a
folder is one operation of many moves, and ``vesper undo`` reverses all of them, newest
first. A batch journals one row per file, so undo can also succeed partially and says
exactly which files it could not put back and why. It never overwrites anything to
undo: a file changed since vesper wrote it, or a path taken since vesper vacated it, is
reported and left alone.

Deletion is always recoverable: ``send2trash`` (the Recycle Bin) plus a backup copy
under ``data/undo/backups/``, never an unlink. Backups are kept 30 days
(``prune``), after which the row is marked expired and can no longer be undone.

The journal lives in ``data/undo/`` — its own database and backup folder, never
``data/backups/``, which holds trace-store snapshots that pruning must never touch.

**Changes on another service** (2026-10-09, the owner's choice; documents/google-integration-
decision.md): a second table, ``remote_changes``, beside ``undo_journal``, which is not altered.
``remote`` keeps the same rule: the row, with the state needed to reverse the change, is written
and committed **before** the call; then the call; then the row is marked done with what vesper
left (the resource's id and version). Undoing one is a compensating call made by that service's
*reverser* (``REVERSERS``), which first reads the resource as it is now and refuses if anyone
changed it since: undo never overwrites, here either. ``plan``, ``undo``, ``operations``,
``undoable``, ``forget`` and ``prune`` cover both tables, so ``vesper undo`` needs nothing new.
"""

import hashlib
import json
import shutil
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, BinaryIO, Protocol

from send2trash import send2trash

from vesper.core.paths import data_dir
from vesper.safety import operations

BACKUP_DAYS = 30
_CHUNK = 1 << 20

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS undo_journal ("
    " id INTEGER PRIMARY KEY,"
    " trace_id TEXT NOT NULL,"
    " ts REAL NOT NULL,"
    " operation TEXT NOT NULL CHECK (operation IN"
    "   ('create', 'mkdir', 'move', 'trash', 'overwrite', 'app_state')),"
    " target_path TEXT NOT NULL,"  # the path as the operation leaves it
    " source_path TEXT,"  # move: where it came from
    " backup_path TEXT,"  # trash, overwrite: the copy taken BEFORE the change
    " prior_state TEXT,"  # JSON, for state that is not a file
    " after_sha256 TEXT,"  # create, overwrite: what vesper wrote, to detect later edits
    " reversible INTEGER NOT NULL CHECK (reversible IN (0, 1)),"
    " status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN"
    "   ('pending', 'done', 'failed', 'reversed', 'expired')),"
    " detail TEXT,"  # why a row failed, or could not be reversed
    " reversed_at REAL)",
    "CREATE INDEX IF NOT EXISTS idx_undo_trace ON undo_journal(trace_id, id)",
    # Additive (2026-10-09): changes on another service, beside the file journal, never in it.
    "CREATE TABLE IF NOT EXISTS remote_changes ("
    " id INTEGER PRIMARY KEY,"
    " trace_id TEXT NOT NULL,"
    " ts REAL NOT NULL,"
    " service TEXT NOT NULL,"  # whose reverser takes it back: 'gcal'
    " operation TEXT NOT NULL CHECK (operation IN ('create', 'move', 'update', 'cancel')),"
    " resource TEXT NOT NULL,"  # what it acted on (a create's id once it exists)
    " summary TEXT NOT NULL,"  # how a person reads it: "event 'Dentist' on Fri 10 Oct"
    " prior_state TEXT,"  # JSON: the resource as it was, saved BEFORE the call
    " after_state TEXT,"  # JSON: what vesper left, with its version (etag)
    " reversible INTEGER NOT NULL CHECK (reversible IN (0, 1)),"
    " status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN"
    "   ('pending', 'done', 'failed', 'reversed', 'expired')),"
    " detail TEXT,"
    " reversed_at REAL)",
    "CREATE INDEX IF NOT EXISTS idx_remote_trace ON remote_changes(trace_id, id)",
)
# kaggle (W03): a run started is written down before the call and never reversed by vesper
# browser (2026-11-21): tabs closed, grouped or opened by browser.tabs_tidy / browser.tabs_open
# git (2026-11-27): a commit, switch, stash, pull or revert in a local repository (gitops.py);
# github (2026-11-27): a change on GitHub itself (ghwrite.py)
SERVICE_NAMES = {"gcal": "Google Calendar", "gtasks": "Google Tasks", "kaggle": "Kaggle account",
                 "browser": "your browser", "git": "your git repository",
                 "github": "GitHub"}  # fmt: skip
# Who takes a remote change back: service -> "module:factory". Each service's deliverable adds
# its own (gcal, deliverable 4; gtasks, 2026-10-17); a service with none here is reported, never
# guessed at.
REVERSERS: dict[str, str] = {
    "gcal": "vesper.capabilities.actions.gcal:reverser",
    "gtasks": "vesper.capabilities.actions.gtasks:reverser",
    "browser": "vesper.capabilities.actions.tabs:reverser",
    "git": "vesper.capabilities.actions.gitops:reverser",
    "github": "vesper.capabilities.actions.ghwrite:reverser",
}


class RemoteEffectUnclear(RuntimeError):
    """A remote mutation call ended without proof of whether the service applied it."""


class Operation(StrEnum):
    CREATE = "create"
    MKDIR = "mkdir"
    MOVE = "move"
    TRASH = "trash"
    OVERWRITE = "overwrite"
    APP_STATE = "app_state"


class UndoError(Exception):
    """A change was refused before anything happened. Nothing was changed."""


@dataclass(frozen=True, slots=True)
class Entry:
    id: int
    trace_id: str
    ts: float
    operation: Operation
    target_path: Path
    source_path: Path | None
    backup_path: Path | None
    after_sha256: str | None
    reversible: bool
    status: str
    detail: str | None

    @classmethod
    def from_row(cls, row: Any) -> "Entry":
        return cls(
            id=row["id"],
            trace_id=row["trace_id"],
            ts=row["ts"],
            operation=Operation(row["operation"]),
            target_path=Path(row["target_path"]),
            source_path=Path(row["source_path"]) if row["source_path"] else None,
            backup_path=Path(row["backup_path"]) if row["backup_path"] else None,
            after_sha256=row["after_sha256"],
            reversible=bool(row["reversible"]),
            status=row["status"],
            detail=row["detail"],
        )

    remote = False

    @property
    def where(self) -> str:
        """What the change touched, as ``vesper undo`` shows it."""
        if self.source_path is not None:
            return f"{self.target_path}  ->  {self.source_path}"
        return str(self.target_path)

    @property
    def label(self) -> str:
        return self.target_path.name


@dataclass(frozen=True, slots=True)
class RemoteEntry:
    """One change on another service (``remote_changes``)."""

    id: int
    trace_id: str
    ts: float
    service: str
    operation: str
    resource: str
    summary: str
    prior_state: dict[str, Any] | None
    after_state: dict[str, Any] | None
    reversible: bool
    status: str
    detail: str | None

    remote = True

    @classmethod
    def from_row(cls, row: Any) -> "RemoteEntry":
        return cls(
            id=row["id"],
            trace_id=row["trace_id"],
            ts=row["ts"],
            service=row["service"],
            operation=row["operation"],
            resource=row["resource"],
            summary=row["summary"],
            prior_state=json.loads(row["prior_state"]) if row["prior_state"] else None,
            after_state=json.loads(row["after_state"]) if row["after_state"] else None,
            reversible=bool(row["reversible"]),
            status=row["status"],
            detail=row["detail"],
        )

    @property
    def where(self) -> str:
        return f"{self.summary} ({SERVICE_NAMES.get(self.service, self.service)})"

    @property
    def label(self) -> str:
        return self.summary


class Reverser(Protocol):
    """How one service's changes are taken back. Each method may call the service."""

    def describe(self, entry: RemoteEntry) -> str:
        """What undoing it does, in a few words: "delete the event", "move it back"."""

    def check(self, entry: RemoteEntry) -> str:
        """Empty when it can be taken back now; otherwise why not (read from the service as
        it is now: a resource changed since vesper left it is never overwritten)."""

    def reverse(self, entry: RemoteEntry) -> dict[str, Any] | None:
        """The compensating call. Raises when it did not happen. Returns what it left (its
        ``etag``), or None when nothing is left (a deleted event)."""


@dataclass(frozen=True, slots=True)
class OperationSummary:
    """One request's changes, as ``vesper undo --list`` shows them."""

    trace_id: str
    started: float
    changes: int
    reversible: int
    status: str  # done | partly reversed | reversed | expired | failed


@dataclass(frozen=True, slots=True)
class UndoStep:
    """What undoing one journal row would do, and whether it can."""

    entry: Entry | RemoteEntry
    action: str  # "move back", "move to the Recycle Bin", "restore from backup", ...
    possible: bool
    reason: str  # why not, when it is not possible; empty otherwise


@dataclass(frozen=True, slots=True)
class UndoResult:
    step: UndoStep
    reversed: bool
    reason: str


def default_journal_dir() -> Path:
    return data_dir() / "undo"


JOURNAL_FILE = "journal.sqlite"


def store_key() -> Any:
    """The key a new default journal is made with: the trace store's, whenever the trace store is
    encrypted (as every store holding the owner's words is); None otherwise. An existing journal
    keeps how it is stored until ``vesper store encrypt`` changes it, asked first."""
    from vesper.memory import sqlite as db
    from vesper.memory.traces import default_db_path

    return db.stored_key() if db.is_encrypted(default_db_path()) else None


def open_read_only(path: Path | str) -> Any:
    """The journal at ``path`` for reading, however it is stored: SQLCipher's, opened with the
    trace store's key from Credential Manager, or plaintext. Every reader outside ``UndoJournal``
    opens it here (a reader on ``sqlite3`` cannot open an encrypted journal; tested)."""
    from vesper.memory import sqlite as db

    return db.connect(path, read_only=True)


class UndoJournal:
    """The journal and its backups. One per process; safe to open on every request.

    ``key``: the journal is SQLCipher's when it is made with one (the trace store's key); an
    encrypted journal opened without one takes the stored key. A new default journal follows
    the trace store (``store_key``)."""

    def __init__(
        self,
        directory: Path | str | None = None,
        *,
        key: Any = None,
        clock: Callable[[], float] = time.time,
        trash: Callable[[Path], None] | None = None,
        reversers: dict[str, Reverser] | None = None,
    ):
        default = directory is None
        self.directory = Path(directory) if directory is not None else default_journal_dir()
        self.backups = self.directory / "backups"
        self._clock = clock
        # A service's reverser, made on first need from REVERSERS; tests pass their own.
        self._reversers: dict[str, Reverser] = dict(reversers or {})
        # The Recycle Bin by default; tests pass a folder so they never fill the real one.
        self._trash = trash or _recycle
        self.directory.mkdir(parents=True, exist_ok=True)
        from vesper.memory import sqlite as db
        from vesper.safety import ledger

        path = self.directory / JOURNAL_FILE
        if key is None and default and not path.exists():
            key = store_key()  # a new journal follows the trace store
        # S1: every write to the journal is committed to its tamper-evident ledger, in the same
        # transaction (ledger.LedgeredConnection). SQLCipher's driver, plaintext without a key.
        self._db = db.connect(path, key, factory=ledger.LedgeredConnection)
        # A journal row must be on disk before the change it describes: full sync.
        self._db.execute("PRAGMA synchronous=FULL")
        for statement in (*_SCHEMA, *operations.SCHEMA):
            self._db.execute(statement)
        ledger.ensure(self._db, ledger.JOURNAL)

    @property
    def ledger(self) -> operations.Ledger:
        """W03: the operation ledger in this journal's database (``safety/operations.py``)."""
        return operations.Ledger(self._db, str(self.directory / "journal.sqlite"), self._clock)

    @staticmethod
    def staged_path(target: Path, entry_id: int) -> Path:
        """Where a created or rewritten file is written before it is renamed into place: beside
        the target, hidden by its leading dot, ignored by the folder watcher (``*.tmp``)."""
        return target.with_name(f".{target.name}.vesper-{entry_id}.tmp")

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> "UndoJournal":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ------------------------------------------------------------- the primitives
    def create_file(self, trace_id: str, path: Path, write: Callable[[BinaryIO], None]) -> Entry:
        """Create a NEW file at ``path`` (never overwriting) and fill it with ``write``.

        W03: the content is written to a staged file beside the target, its hash recorded in the
        row, and only then renamed into place. A file under the target's name is therefore always
        whole, and after a stop recovery tells it is vesper's by that hash. The rename never
        replaces a file that appeared meanwhile.
        """
        path = _absolute(path)
        _parent_must_exist(path)
        if path.exists():
            raise UndoError(f"{path} already exists; creating never overwrites")
        entry_id = self._record(trace_id, Operation.CREATE, path, reversible=True)
        staged = self.staged_path(path, entry_id)
        with self._performing(entry_id):
            try:
                with staged.open("xb") as handle:
                    write(handle)
                digest = _sha256(staged)
                self._db.execute(
                    "UPDATE undo_journal SET after_sha256 = ? WHERE id = ?", (digest, entry_id)
                )  # recorded before the file appears under its name
                if path.exists():
                    raise UndoError(f"{path} appeared before it could be created")
                try:
                    staged.rename(path)  # on Windows a rename never replaces an existing file
                except FileExistsError as error:
                    raise UndoError(f"{path} appeared before it could be created") from error
            except BaseException:
                if staged.exists():
                    self._trash(staged)  # vesper's own half-written file, never the person's
                raise
        return self._done(entry_id, after_sha256=digest)

    def make_dir(self, trace_id: str, path: Path) -> Entry:
        """Create one new folder. Its parent must exist: a missing parent is a question."""
        path = _absolute(path)
        _parent_must_exist(path)
        if path.exists():
            raise UndoError(f"{path} already exists")
        entry_id = self._record(trace_id, Operation.MKDIR, path, reversible=True)
        with self._performing(entry_id):
            path.mkdir()
        return self._done(entry_id)

    def move(self, trace_id: str, source: Path, destination: Path) -> Entry:
        """Move or rename a file or folder. Never onto something that exists."""
        source, destination = _absolute(source), _absolute(destination)
        if not source.exists():
            raise UndoError(f"nothing to move: {source} does not exist")
        _parent_must_exist(destination)
        if destination.exists():
            raise UndoError(f"{destination} already exists; a move never overwrites")
        entry_id = self._record(
            trace_id, Operation.MOVE, destination, source_path=source, reversible=True
        )
        with self._performing(entry_id):
            _move(source, destination, self._trash)
        return self._done(entry_id)

    def trash(self, trace_id: str, path: Path) -> Entry:
        """Send a file or folder to the Recycle Bin, keeping a backup copy first."""
        path = _absolute(path)
        if not path.exists():
            raise UndoError(f"nothing to delete: {path} does not exist")
        entry_id = self._record(trace_id, Operation.TRASH, path, reversible=True)
        with self._performing(entry_id):
            backup = self._backup(entry_id, path)
            self._trash(path)
        return self._done(entry_id, backup_path=backup)

    def overwrite(self, trace_id: str, path: Path, write: Callable[[BinaryIO], None]) -> Entry:
        """Replace an existing file's content, keeping a backup copy of the old one."""
        path = _absolute(path)
        if not path.is_file():
            raise UndoError(f"nothing to overwrite: {path} is not a file")
        entry_id = self._record(trace_id, Operation.OVERWRITE, path, reversible=True)
        with self._performing(entry_id):
            backup = self._backup(entry_id, path)
            temporary = self.staged_path(path, entry_id)
            with temporary.open("xb") as handle:
                write(handle)
            self._db.execute(
                "UPDATE undo_journal SET after_sha256 = ? WHERE id = ?",
                (_sha256(temporary), entry_id),
            )  # W03: recorded before the replace, so recovery can tell whether it happened
            temporary.replace(path)
        return self._done(entry_id, backup_path=backup, after_sha256=_sha256(path))

    def external(self, trace_id: str, path: Path, *, before: Path | None) -> Entry | None:
        """S5: a change another program made to ``path`` (an MCP server through `vesper guard`),
        recorded from ``before``, a copy of the file taken just before the call (None when there
        was no file). Undo then reverses it like a change of vesper's own: a file that existed is
        put back from the copy, which becomes its backup (OVERWRITE); a new file goes to the
        Recycle Bin (CREATE). Nothing is recorded when the file is as it was, and the copy is
        then the caller's to discard."""
        path = _absolute(path)
        after = _sha256(path) if path.is_file() else None
        if before is None:
            if after is None:
                return None
            entry_id = self._record(trace_id, Operation.CREATE, path, reversible=True)
            return self._done(entry_id, after_sha256=after)
        if after is not None and after == _sha256(before):
            return None
        entry_id = self._record(trace_id, Operation.OVERWRITE, path, reversible=True)
        folder = self.backups / str(entry_id)
        folder.mkdir(parents=True)
        backup = folder / path.name
        shutil.move(before, backup)
        return self._done(entry_id, backup_path=backup, after_sha256=after)

    def remote(
        self,
        trace_id: str,
        *,
        service: str,
        operation: str,
        resource: str,
        summary: str,
        prior_state: dict[str, Any] | None,
        call: Callable[[], dict[str, Any]],
        reversible: bool = True,
    ) -> RemoteEntry:
        """Make one change on another service, written down first.

        The row, with ``prior_state`` (what reversing needs: an event's whole previous body),
        is committed before ``call`` runs. ``call`` makes the change and returns what vesper
        left, JSON-serialisable, with ``resource`` (a create's new id) and ``etag`` (its
        version, so a later edit by anyone is noticed). An exception is ambiguous by default:
        the service may have accepted the request before the connection failed, so the row stays
        pending and ``RemoteEffectUnclear`` stops the request. A service-specific exception may
        set ``remote_not_applied = True`` only when its response proves no effect occurred.
        """
        cursor = self._db.execute(
            "INSERT INTO remote_changes (trace_id, ts, service, operation, resource, summary,"
            " prior_state, reversible) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                trace_id,
                self._clock(),
                service,
                operation,
                resource,
                summary,
                json.dumps(prior_state) if prior_state is not None else None,
                int(reversible),
            ),
        )  # autocommit: durable before the call
        entry_id = int(cursor.lastrowid)
        try:
            after = call()
        except Exception as error:
            if getattr(error, "remote_not_applied", False):
                self._db.execute(
                    "UPDATE remote_changes SET status = 'failed', detail = ? WHERE id = ?",
                    (f"{type(error).__name__}: confirmed not applied", entry_id),
                )
                raise
            # Never keep a response body or request value in recovery metadata. The type is
            # enough to diagnose transport loss; the pending row is the safety fact.
            self._note_remote(entry_id, f"remote effect unclear after {type(error).__name__}")
            where = SERVICE_NAMES.get(service, service)
            raise RemoteEffectUnclear(
                f"the call to {where} ended without a result; vesper cannot tell whether "
                "the change was made"
            ) from error
        self._db.execute(
            "UPDATE remote_changes SET status = 'done', after_state = ?, resource = ? WHERE id = ?",
            (json.dumps(after), str(after.get("resource") or resource), entry_id),
        )
        found = self.remote_entry(entry_id)
        if found is None:  # written just above, in this connection: never expected
            raise UndoError(f"remote change {entry_id} was not found after it was recorded")
        return found

    # ------------------------------------------------------------- reading
    def remote_entry(self, entry_id: int) -> RemoteEntry | None:
        row = self._db.execute("SELECT * FROM remote_changes WHERE id = ?", (entry_id,)).fetchone()
        return RemoteEntry.from_row(row) if row is not None else None

    def remote_entries(self, trace_id: str) -> list[RemoteEntry]:
        rows = self._db.execute(
            "SELECT * FROM remote_changes WHERE trace_id = ? ORDER BY id", (trace_id,)
        )
        return [RemoteEntry.from_row(row) for row in rows]

    def entry(self, entry_id: int) -> Entry | None:
        row = self._db.execute("SELECT * FROM undo_journal WHERE id = ?", (entry_id,)).fetchone()
        return Entry.from_row(row) if row is not None else None

    def entries(self, trace_id: str) -> list[Entry]:
        rows = self._db.execute(
            "SELECT * FROM undo_journal WHERE trace_id = ? ORDER BY id", (trace_id,)
        )
        return [Entry.from_row(row) for row in rows]

    # ------------------------------------------------------------- W03: after a stop
    def read_back(self, entry: "Entry | RemoteEntry") -> str:
        """Whether a change happened: ``happened``, ``not`` or ``unclear``. A row the journal
        settled says so itself; a ``pending`` one (the process stopped mid-change) is read back
        from the disk against what was recorded before the change, never assumed."""
        if entry.status in ("done", "reversed", "expired"):
            return "happened"
        if entry.status == "failed" and isinstance(entry, RemoteEntry):
            return "not"
        if isinstance(entry, RemoteEntry):
            return "unclear"  # the call may have reached the service: only the service knows
        return _read_back(entry)

    def settle_pending(self, trace_id: str) -> dict[str, int]:
        """Read back one request's ``pending`` rows and record what was found: a change that
        happened is ``done`` (so ``vesper undo`` can take it back), one that did not is
        ``failed``, an unclear one stays ``pending`` and says why. A staged file a stop left
        behind goes to the Recycle Bin. Returns how many of the request's changes, all of them,
        happened, did not, or are unclear."""
        counts = {"happened": 0, "not": 0, "unclear": 0}
        for entry in self.entries(trace_id):
            found = self.read_back(entry)
            counts[found] += 1
            if entry.status != "pending":
                continue
            if found == "happened":
                self._db.execute(
                    "UPDATE undo_journal SET status = 'done', detail = ? WHERE id = ?",
                    ("recovered after a stop: confirmed on the disk", entry.id),
                )
            elif found == "not":  # not on the disk now: never made, or removed since
                self._db.execute(
                    "UPDATE undo_journal SET status = 'failed', detail = ? WHERE id = ?",
                    ("stopped mid-change: not in effect on the disk, so recorded as not made",
                     entry.id),
                )  # fmt: skip
            else:
                self._note(entry.id, "stopped mid-change: unclear whether it was made")
            if found != "happened" and entry.operation in (Operation.CREATE, Operation.OVERWRITE):
                staged = self.staged_path(entry.target_path, entry.id)
                if staged.exists():
                    self._trash(staged)  # vesper's own staged copy, never the person's file
        for entry in self.remote_entries(trace_id):
            found = self.read_back(entry)
            counts[found] += 1
            if entry.status == "pending":
                self._note_remote(entry.id, "stopped while the call was out: it may have been made")
        return counts

    def in_place(self, trace_id: str) -> bool:
        """Whether every change the request's rows say was made is still there on the disk now
        (a later edit, a move or ``vesper undo`` may have changed it since). A change on another
        service cannot be read from here, and counts as in place unless it was reversed."""
        for entry in [*self.entries(trace_id), *self.remote_entries(trace_id)]:
            if entry.status == "reversed":
                return False
            if entry.status == "done" and not entry.remote and _read_back(entry) != "happened":
                return False
        return True

    def operations(self, limit: int = 20) -> list[OperationSummary]:
        """Recent operations, newest first. Failed-only operations are included."""
        rows = self._db.execute(
            "SELECT trace_id, min(ts) AS started, count(*) AS changes,"
            " sum(status = 'done' AND reversible = 1) AS open,"
            " sum(status = 'reversed') AS undone, sum(status = 'expired') AS expired,"
            " sum(status IN ('done', 'reversed', 'expired')) AS happened"
            " FROM (SELECT trace_id, ts, id, status, reversible FROM undo_journal"
            " UNION ALL SELECT trace_id, ts, id, status, reversible FROM remote_changes)"
            " GROUP BY trace_id ORDER BY max(ts) DESC, max(id) DESC LIMIT ?",
            (limit,),
        )
        summaries = []
        for row in rows:
            if row["happened"] == 0:
                status = "failed"
            elif row["open"] == 0 and row["undone"]:
                status = "reversed"
            elif row["open"] == 0 and row["expired"]:
                status = "expired"
            elif row["undone"]:
                status = "partly reversed"
            else:
                status = "done"
            summaries.append(
                OperationSummary(
                    row["trace_id"], row["started"], row["changes"], row["open"], status
                )
            )
        return summaries

    def later_touching(self, trace_id: str) -> dict[str, list[Path]]:
        """Operations done *after* ``trace_id`` that changed a path it changed, or one inside
        or above it: {later trace id: [those paths]}. Read-only.

        Undoing an early operation while later ones built on it is allowed, and is safe:
        every step refuses to overwrite what was changed since. But the person choosing
        "the first of my ten tasks" should know that task 7 also touched those files, and
        that some steps may therefore be refused until the later ones are undone first.
        """
        mine = self.entries(trace_id)
        if not mine:
            return {}
        newest = max(entry.id for entry in mine)
        keys = {_path_key(p) for e in mine for p in (e.target_path, e.source_path) if p}
        rows = self._db.execute(
            "SELECT * FROM undo_journal WHERE id > ? AND trace_id != ? AND status = 'done' "
            "ORDER BY id",
            (newest, trace_id),
        )
        found: dict[str, list[Path]] = {}
        for row in rows:
            entry = Entry.from_row(row)
            for path in (entry.target_path, entry.source_path):
                if path is not None and any(_path_related(_path_key(path), k) for k in keys):
                    found.setdefault(entry.trace_id, []).append(path)
                    break
        return found

    def undoable(self, limit: int = 1) -> list[str]:
        """The newest ``limit`` operations with anything left to undo, newest first."""
        rows = self._db.execute(
            "SELECT trace_id"
            " FROM (SELECT trace_id, ts, id, status, reversible FROM undo_journal"
            " UNION ALL SELECT trace_id, ts, id, status, reversible FROM remote_changes)"
            " WHERE status = 'done' AND reversible = 1"
            " GROUP BY trace_id ORDER BY max(ts) DESC, max(id) DESC LIMIT ?",
            (limit,),
        )
        return [row["trace_id"] for row in rows]

    # ------------------------------------------------------------- undo
    def plan(self, trace_id: str) -> list[UndoStep]:
        """What undoing an operation would do, newest change first. Changes nothing.

        The preview accounts for the steps before each one: a folder vesper made is
        empty by the time it is removed once the files moved into it have gone back,
        and a name is free once the file holding it has moved away. Judging each step
        against the disk as it is now showed "cannot" for steps that then succeeded.
        """
        steps = []
        leaving: set[Path] = set()  # paths earlier steps will empty
        arriving: set[Path] = set()  # paths earlier steps will fill
        for entry in reversed(self.entries(trace_id)):
            if entry.status != "done" or not entry.reversible:
                continue
            step = _plan_step(entry, leaving=leaving, arriving=arriving)
            steps.append(step)
            if step.possible:
                _simulate(entry, leaving, arriving)
        remote = [
            self._plan_remote(entry)
            for entry in reversed(self.remote_entries(trace_id))
            if entry.status == "done" and entry.reversible
        ]
        if remote:  # newest first across both kinds; a stable sort keeps the file order
            steps = sorted(steps + remote, key=lambda step: -step.entry.ts)
        return steps

    def undo(self, trace_id: str) -> list[UndoResult]:
        """Reverse an operation, newest change first. Partial success is reported."""
        results = []
        for step in self.plan(trace_id):
            if isinstance(step.entry, RemoteEntry):
                results.append(self._undo_remote(step.entry))
                continue
            fresh = _plan_step(step.entry)  # the disk may have changed since planning
            if not fresh.possible:
                self._note(step.entry.id, fresh.reason)
                results.append(UndoResult(fresh, reversed=False, reason=fresh.reason))
                continue
            try:
                _reverse(fresh.entry, self._trash)
            except OSError as error:
                reason = f"could not {fresh.action}: {error.strerror or error}"
                self._note(step.entry.id, reason)
                results.append(UndoResult(fresh, reversed=False, reason=reason))
                continue
            self._db.execute(
                "UPDATE undo_journal SET status = 'reversed', reversed_at = ? WHERE id = ?",
                (self._clock(), step.entry.id),
            )
            results.append(UndoResult(fresh, reversed=True, reason=""))
        return results

    def forget(self, trace_id: str) -> int:
        """Remove one request's entries and send their file backups to the Recycle Bin.

        Part of ``vesper forget``: the entries name the request's files and the backups
        hold their contents. After this the request can no longer be undone. Returns the
        entries removed.
        """
        rows = self._db.execute(
            "SELECT id, backup_path FROM undo_journal WHERE trace_id = ?", (trace_id,)
        ).fetchall()
        for row in rows:
            if row["backup_path"]:
                folder = Path(row["backup_path"]).parent
                if folder.exists() and folder.parent == self.backups:
                    self._trash(folder)
        self._db.execute("DELETE FROM undo_journal WHERE trace_id = ?", (trace_id,))
        # A remote change's row holds what it changed (an event's title, its previous body).
        remote = self._db.execute("DELETE FROM remote_changes WHERE trace_id = ?", (trace_id,))
        # W03: the request's operation rows go with it (they name its capability and when).
        self._db.execute("DELETE FROM operations WHERE trace_id = ?", (trace_id,))
        return len(rows) + remote.rowcount

    def prune(self, days: int = BACKUP_DAYS) -> int:
        """Move backups older than ``days`` to the Recycle Bin; their rows expire."""
        cutoff = self._clock() - days * 86_400
        rows = self._db.execute(
            "SELECT id, backup_path FROM undo_journal WHERE backup_path IS NOT NULL"
            " AND status IN ('done', 'reversed') AND ts < ?",
            (cutoff,),
        ).fetchall()
        for row in rows:
            folder = Path(row["backup_path"]).parent
            if folder.exists() and folder.parent == self.backups:
                self._trash(folder)
            self._db.execute(
                "UPDATE undo_journal SET status = CASE status WHEN 'done' THEN 'expired'"
                " ELSE status END, reversible = 0, detail = 'backup pruned' WHERE id = ?",
                (row["id"],),
            )
        # A remote change's saved state is its backup: dropped at the same age, the row expires.
        remote = self._db.execute(
            "UPDATE remote_changes SET status = CASE status WHEN 'done' THEN 'expired'"
            " ELSE status END, reversible = 0, prior_state = NULL,"
            " detail = 'saved state pruned' WHERE status IN ('done', 'reversed')"
            " AND prior_state IS NOT NULL AND ts < ?",
            (cutoff,),
        )
        return len(rows) + remote.rowcount

    # ------------------------------------------------------------- remote internals
    def _reverser(self, service: str) -> Reverser | None:
        if service not in self._reversers and service in REVERSERS:
            import importlib

            module_name, factory = REVERSERS[service].split(":", 1)
            self._reversers[service] = getattr(importlib.import_module(module_name), factory)()
        return self._reversers.get(service)

    def _plan_remote(self, entry: RemoteEntry) -> UndoStep:
        name = SERVICE_NAMES.get(entry.service, entry.service)
        reverser = self._reverser(entry.service)
        if reverser is None:
            return UndoStep(entry, f"take it back in {name}", False,
                            f"nothing here can take back a change in {name} yet")  # fmt: skip
        try:
            action, why_not = reverser.describe(entry), reverser.check(entry)
        except Exception as error:  # noqa: BLE001 - offline, signed out: reported, never raised
            return UndoStep(entry, f"take it back in {name}", False, _reason(error, name))
        return UndoStep(entry, action, not why_not, why_not)

    def _undo_remote(self, entry: RemoteEntry) -> UndoResult:
        fresh = self._plan_remote(entry)  # the service may have changed since planning
        if not fresh.possible:
            self._note_remote(entry.id, fresh.reason)
            return UndoResult(fresh, reversed=False, reason=fresh.reason)
        reverser = self._reverser(entry.service)
        try:
            left = reverser.reverse(entry)  # planned as possible: the reverser exists
        except Exception as error:  # noqa: BLE001 - reported per step, like a file that failed
            reason = f"could not {fresh.action}: " + _reason(
                error, SERVICE_NAMES.get(entry.service, entry.service)
            )
            self._note_remote(entry.id, reason)
            return UndoResult(fresh, reversed=False, reason=reason)
        self._db.execute(
            "UPDATE remote_changes SET status = 'reversed', reversed_at = ? WHERE id = ?",
            (self._clock(), entry.id),
        )
        self._hand_back(entry, left)
        return UndoResult(fresh, reversed=True, reason="")

    def _hand_back(self, entry: RemoteEntry, left: dict[str, Any] | None) -> None:
        """Taking back a change puts the resource where the change before it on that resource
        left it, under a new version: that change's row learns the version, so its own undo is
        not refused as "changed since" by vesper's own reversal (found live, 2026-10-09: an
        event created, moved, moved back, cancelled and restored could not then be deleted)."""
        etag = (left or {}).get("etag")
        if not etag:
            return
        row = self._db.execute(
            "SELECT id, after_state FROM remote_changes WHERE service = ? AND resource = ?"
            " AND id < ? AND status = 'done' ORDER BY id DESC LIMIT 1",
            (entry.service, entry.resource, entry.id),
        ).fetchone()
        if row is None:
            return
        after = json.loads(row["after_state"]) if row["after_state"] else {}
        after["etag"] = etag
        self._db.execute(
            "UPDATE remote_changes SET after_state = ? WHERE id = ?", (json.dumps(after), row["id"])
        )

    def _note_remote(self, entry_id: int, reason: str) -> None:
        self._db.execute("UPDATE remote_changes SET detail = ? WHERE id = ?", (reason, entry_id))

    # ------------------------------------------------------------- internals
    def _record(
        self,
        trace_id: str,
        operation: Operation,
        target: Path,
        *,
        source_path: Path | None = None,
        reversible: bool,
        prior_state: dict[str, Any] | None = None,
    ) -> int:
        cursor = self._db.execute(
            "INSERT INTO undo_journal (trace_id, ts, operation, target_path, source_path,"
            " prior_state, reversible) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                trace_id,
                self._clock(),
                str(operation),
                str(target),
                str(source_path) if source_path else None,
                json.dumps(prior_state) if prior_state is not None else None,
                int(reversible),
            ),
        )  # autocommit: durable before the caller touches anything
        return int(cursor.lastrowid)

    @contextmanager
    def _performing(self, entry_id: int) -> Iterator[None]:
        try:
            yield
        except Exception as error:  # the change raised. A stop (Ctrl+C, a kill) is not an
            # error: it leaves the row pending, as a power loss does, and recovery reads it back
            self._db.execute(
                "UPDATE undo_journal SET status = 'failed', detail = ? WHERE id = ?",
                (f"{type(error).__name__}: {error}", entry_id),
            )
            raise

    def _done(
        self, entry_id: int, *, backup_path: Path | None = None, after_sha256: str | None = None
    ) -> Entry:
        self._db.execute(
            "UPDATE undo_journal SET status = 'done', backup_path = ?, after_sha256 = ?"
            " WHERE id = ?",
            (str(backup_path) if backup_path else None, after_sha256, entry_id),
        )
        row = self._db.execute("SELECT * FROM undo_journal WHERE id = ?", (entry_id,)).fetchone()
        return Entry.from_row(row)

    def _note(self, entry_id: int, reason: str) -> None:
        self._db.execute("UPDATE undo_journal SET detail = ? WHERE id = ?", (reason, entry_id))

    def _backup(self, entry_id: int, path: Path) -> Path:
        folder = self.backups / str(entry_id)
        folder.mkdir(parents=True)
        backup = folder / path.name
        if path.is_dir():
            shutil.copytree(path, backup, symlinks=True)
        else:
            shutil.copy2(path, backup)
        self._db.execute(
            "UPDATE undo_journal SET backup_path = ? WHERE id = ?", (str(backup), entry_id)
        )  # recorded before the destructive step, so a crash still leaves the copy findable
        return backup


# ---------------------------------------------------------------- W03: reading back a change
def _read_back(entry: Entry) -> str:
    """A ``pending`` file row against the disk. Each primitive records what proves its change
    before making it (a created or rewritten file's hash before it appears, a backup before a
    deletion), so a missing proof means the change was not reached."""
    target = entry.target_path
    match entry.operation:
        case Operation.CREATE:
            if entry.after_sha256 is None or not target.exists():
                return "not"  # the hash is recorded before the rename: no hash, no rename
            if target.is_file() and _sha256(target) == entry.after_sha256:
                return "happened"
            return "unclear"  # vesper's file, changed since, or another one in its place
        case Operation.OVERWRITE:
            if entry.backup_path is None:
                return "not"  # the backup is taken before anything is touched
            if not target.is_file():
                return "unclear"
            now = _sha256(target)
            if entry.after_sha256 is not None and now == entry.after_sha256:
                return "happened"
            if entry.backup_path.is_file() and now == _sha256(entry.backup_path):
                return "not"
            return "unclear"
        case Operation.MOVE:
            there = target.exists()
            left = entry.source_path is not None and entry.source_path.exists()
            if there and not left:
                return "happened"
            if left and not there:
                return "not"
            return "unclear"  # both (a copy across drives not finished) or neither
        case Operation.TRASH:
            if target.exists():
                return "not"
            if entry.backup_path is not None and entry.backup_path.exists():
                return "happened"
            return "unclear"
        case Operation.MKDIR:
            if target.is_dir():
                return "happened"
            return "not" if not target.exists() else "unclear"
    return "unclear"  # application state: nothing on the disk says


# ---------------------------------------------------------------- undo steps
def _reason(error: BaseException, name: str) -> str:
    """Why a remote step could not be judged or made: the service's own sentence, or its kind."""
    said = str(error).strip() or type(error).__name__
    return f"needs {name}: {said}"[:300]


def _simulate(entry: Entry, leaving: set[Path], arriving: set[Path]) -> None:
    """Record what reversing ``entry`` will do to the disk, for the steps after it."""
    target = entry.target_path
    if entry.operation in {Operation.CREATE, Operation.MKDIR}:
        leaving.add(target)
        arriving.discard(target)
    elif entry.operation is Operation.MOVE and entry.source_path is not None:
        leaving.add(target)
        arriving.discard(target)
        arriving.add(entry.source_path)
        leaving.discard(entry.source_path)
    elif entry.operation is Operation.TRASH:
        arriving.add(target)
        leaving.discard(target)


def _plan_step(
    entry: Entry,
    *,
    leaving: frozenset[Path] | set[Path] = frozenset(),
    arriving: frozenset[Path] | set[Path] = frozenset(),
) -> UndoStep:
    """Whether ``entry`` can be reversed, given what earlier steps will empty and fill."""
    target = entry.target_path

    def taken(path: Path) -> bool:
        return path in arriving or (path.exists() and path not in leaving)

    match entry.operation:
        case Operation.CREATE:
            if not target.exists():
                return UndoStep(entry, "move to the Recycle Bin", True, "")  # already gone
            if _sha256(target) != entry.after_sha256:
                return UndoStep(
                    entry,
                    "move to the Recycle Bin",
                    False,
                    f"{target} was changed after vesper created it",
                )
            return UndoStep(entry, "move to the Recycle Bin", True, "")
        case Operation.MKDIR:
            if target.exists() and any(child not in leaving for child in target.iterdir()):
                return UndoStep(
                    entry, "remove the empty folder", False, f"{target} is no longer empty"
                )
            return UndoStep(entry, "remove the empty folder", True, "")
        case Operation.MOVE:
            if entry.source_path is None:
                raise UndoError(f"journal row {entry.id} has no source path")
            if not target.exists():
                return UndoStep(entry, "move back", False, f"{target} is no longer there")
            if taken(entry.source_path):
                return UndoStep(entry, "move back", False, f"{entry.source_path} is taken again")
            if not entry.source_path.parent.is_dir():
                return UndoStep(
                    entry, "move back", False, f"{entry.source_path.parent} no longer exists"
                )
            return UndoStep(entry, "move back", True, "")
        case Operation.TRASH:
            if entry.backup_path is None or not entry.backup_path.exists():
                return UndoStep(entry, "restore from backup", False, "the backup is gone")
            if taken(target):
                return UndoStep(entry, "restore from backup", False, f"{target} is taken again")
            return UndoStep(entry, "restore from backup", True, "")
        case Operation.OVERWRITE:
            if entry.backup_path is None or not entry.backup_path.exists():
                return UndoStep(entry, "restore the previous version", False, "the backup is gone")
            if target.exists() and _sha256(target) != entry.after_sha256:
                return UndoStep(
                    entry,
                    "restore the previous version",
                    False,
                    f"{target} was changed after vesper wrote it",
                )
            return UndoStep(entry, "restore the previous version", True, "")
        case _:
            return UndoStep(entry, "restore application state", False, "not supported yet")


def _reverse(entry: Entry, trash: Callable[[Path], None]) -> None:
    target = entry.target_path
    match entry.operation:
        case Operation.CREATE:
            if target.exists():
                trash(target)
        case Operation.MKDIR:
            if target.exists():
                target.rmdir()  # only ever an empty folder: checked in _plan_step
        case Operation.MOVE:
            if entry.source_path is None:
                raise UndoError(f"journal row {entry.id} has no source path")
            _move(target, entry.source_path, trash)
        case Operation.TRASH:
            if entry.backup_path is None:
                raise UndoError(f"journal row {entry.id} has no backup path")
            _copy(entry.backup_path, target)
        case Operation.OVERWRITE:
            if entry.backup_path is None:
                raise UndoError(f"journal row {entry.id} has no backup path")
            if target.exists():
                trash(target)  # vesper's version stays recoverable too
            _copy(entry.backup_path, target)


# ---------------------------------------------------------------- helpers
def _path_key(path: Path) -> str:
    """A path as a comparable string: Windows paths ignore case and slash direction."""
    import os

    return os.path.normcase(str(path)).rstrip("\\/")


def _path_related(a: str, b: str) -> bool:
    """The same path, or one inside the other (a folder and something in it)."""
    import os

    return a == b or a.startswith(b + os.sep) or b.startswith(a + os.sep)


def _absolute(path: Path) -> Path:
    path = Path(path)
    if not path.is_absolute():
        raise UndoError(f"{path} is not a full path; vesper never guesses where a file is")
    return path


def _parent_must_exist(path: Path) -> None:
    if not path.parent.is_dir():
        raise UndoError(f"folder {path.parent} does not exist; vesper does not create it silently")


def _move(source: Path, destination: Path, trash: Callable[[Path], None]) -> None:
    try:
        source.rename(destination)  # same volume: atomic
    except OSError:
        # Another volume: copy, then send the original to the Recycle Bin, never unlink.
        _copy(source, destination)
        trash(source)


def _recycle(path: Path) -> None:
    send2trash(str(path))


def _copy(source: Path, destination: Path) -> None:
    if source.is_dir():
        shutil.copytree(source, destination, symlinks=True)
    else:
        shutil.copy2(source, destination)


def _sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()
