"""Commitments: work with a deadline, an effort, a priority, prerequisites and people it waits
on (W07, documents/commitments.md).

**Kept beside the reminders, in the same store** (``data/reminders/reminders.sqlite``, encrypted
with the trace store's key whenever the trace store is), as additive tables, so a commitment and
the reminder linked to it change in one transaction. The ``reminders`` table is unchanged
except by ``ReminderStore``'s own migrations.

**A commitment is not its reminder** (the roadmap's example: the report is not done because its
reminder was closed). Closing a linked reminder has a stated consequence and nothing more:
done leaves the commitment open, cancelled unlinks it. Finishing the commitment closes its open
reminder; cancelling it cancels the reminder.

**Blocked is derived, never stored**: a commitment is blocked while any prerequisite is not
done. Finishing one unblocks exactly the work whose every prerequisite is then done. A cycle is
refused when it would be made.

**Waiting on a person** is a status with who (their words, or an exact address) and since when,
optionally the W06 reply watch it follows (a sent draft's number). A reply seen there is
evidence offered to the owner, never a completion: W06 cannot know a reply resolves the work.

**A repeat** (``commitment_series``) keeps exactly one open occurrence. Each occurrence is a row
keyed by its series and its own day, unique, so neither a retry nor two vesper processes make a
second one. Closing it makes the next; occurrences missed meanwhile are counted, never stacked.
Skipping one records an exception day.

**Candidates** (``commitment_candidates``) are promises found in mail: never an obligation, in
no list, plan or risk, until the owner accepts one.

Every change writes a content-free history row (kind and ids, never words).
"""

import json
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from vesper.memory import sqlite as db

PRIORITIES = ("high", "normal", "low")
STATUSES = ("open", "waiting", "done", "cancelled")
MAX_CHARS = 300
MAX_OPEN = 300
MAX_DEPENDENCIES = 20
MAX_EFFORT_MINUTES = 200 * 60
_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS commitments ("
    " id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL, project_id INTEGER,"
    " priority TEXT NOT NULL DEFAULT 'normal' CHECK (priority IN ('high','normal','low')),"
    " effort_minutes INTEGER, start_after REAL, due_at REAL, due_has_time INTEGER NOT NULL"
    " DEFAULT 0, set_zone TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'open'"
    " CHECK (status IN ('open','waiting','done','cancelled')), waiting_on TEXT,"
    " waiting_address TEXT, waiting_since REAL, watch_draft INTEGER, reminder_id INTEGER,"
    " series_id INTEGER, occurrence TEXT, created_at REAL NOT NULL, closed_at REAL,"
    " evidence TEXT, sensitivity TEXT NOT NULL, source_trace_id TEXT,"
    " UNIQUE (series_id, occurrence))",
    "CREATE TABLE IF NOT EXISTS commitment_deps (commitment_id INTEGER NOT NULL,"
    " needs_id INTEGER NOT NULL, created_at REAL NOT NULL,"
    " PRIMARY KEY (commitment_id, needs_id))",
    "CREATE TABLE IF NOT EXISTS commitment_series ("
    " id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL, rule TEXT NOT NULL,"
    " starts TEXT NOT NULL, until TEXT, skipped TEXT NOT NULL DEFAULT '[]',"
    " remind INTEGER NOT NULL DEFAULT 0, effort_minutes INTEGER, priority TEXT NOT NULL"
    " DEFAULT 'normal', project_id INTEGER, active INTEGER NOT NULL DEFAULT 1,"
    " created_at REAL NOT NULL, sensitivity TEXT NOT NULL, source_trace_id TEXT)",
    "CREATE TABLE IF NOT EXISTS commitment_history (id INTEGER PRIMARY KEY AUTOINCREMENT,"
    " commitment_id INTEGER NOT NULL, at REAL NOT NULL, kind TEXT NOT NULL,"
    " detail TEXT NOT NULL DEFAULT '{}')",
    "CREATE TABLE IF NOT EXISTS commitment_blocks (id INTEGER PRIMARY KEY AUTOINCREMENT,"
    " commitment_id INTEGER NOT NULL, event_id TEXT NOT NULL UNIQUE, start REAL NOT NULL,"
    " end REAL NOT NULL, created_at REAL NOT NULL, source_trace_id TEXT)",
    "CREATE TABLE IF NOT EXISTS commitment_candidates ("
    " id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL, due_at REAL,"
    " due_has_time INTEGER NOT NULL DEFAULT 0, source TEXT NOT NULL,"
    " source_ref TEXT NOT NULL UNIQUE, status TEXT NOT NULL DEFAULT 'candidate'"
    " CHECK (status IN ('candidate','accepted','rejected')), commitment_id INTEGER,"
    " created_at REAL NOT NULL, sensitivity TEXT NOT NULL, source_trace_id TEXT)",
    "CREATE TABLE IF NOT EXISTS commitment_notices (key TEXT PRIMARY KEY, at REAL NOT NULL)",
    "CREATE INDEX IF NOT EXISTS commitments_status ON commitments(status)",
    "CREATE INDEX IF NOT EXISTS commitments_reminder ON commitments(reminder_id)",
    "CREATE INDEX IF NOT EXISTS commitment_deps_needs ON commitment_deps(needs_id)",
)


class CommitmentError(ValueError):
    """What the owner asked would break a rule (a cycle, a closed commitment): the message
    says what to do instead. Nothing was changed."""


def default_path() -> Path:
    from vesper.memory.reminders import default_path as reminders_path

    return reminders_path()


def store_key() -> Any:
    from vesper.memory.reminders import store_key as key

    return key()


def _clock() -> float:
    """Now (tests set the moment here)."""
    return time.time()


# ------------------------------------------------------------------ records
@dataclass(frozen=True, slots=True)
class Commitment:
    id: int
    text: str
    project_id: int | None
    priority: str
    effort_minutes: int | None
    start_after: float | None
    due_at: float | None
    due_has_time: bool
    set_zone: str
    status: str
    waiting_on: str | None
    waiting_address: str | None
    waiting_since: float | None
    watch_draft: int | None
    reminder_id: int | None
    series_id: int | None
    occurrence: str | None
    created_at: float
    closed_at: float | None
    evidence: dict[str, Any] | None
    sensitivity: str
    source_trace_id: str | None
    needs: tuple[int, ...] = ()  # prerequisites, by id

    @property
    def is_open(self) -> bool:
        return self.status in ("open", "waiting")

    def due_day(self) -> date | None:
        return None if self.due_at is None else datetime.fromtimestamp(self.due_at).date()


@dataclass(frozen=True, slots=True)
class Series:
    id: int
    text: str
    rule: str  # recurrence.Rule as JSON
    starts: str
    until: str | None
    skipped: tuple[str, ...]
    remind: bool
    effort_minutes: int | None
    priority: str
    project_id: int | None
    active: bool
    sensitivity: str
    source_trace_id: str | None


@dataclass(frozen=True, slots=True)
class Candidate:
    id: int
    text: str
    due_at: float | None
    due_has_time: bool
    source: str
    source_ref: str
    status: str
    commitment_id: int | None
    sensitivity: str


@dataclass(frozen=True, slots=True)
class Block:
    id: int
    commitment_id: int
    event_id: str
    start: float
    end: float


@dataclass(slots=True)
class Consequences:
    """What one change did beyond itself, every part said to the owner."""

    reminder: dict[str, Any] | None = None  # {"id", "status"} of the linked reminder changed
    unblocked: list[int] = field(default_factory=list)  # now free to start
    still_blocked: list[int] = field(default_factory=list)  # still wait on another prerequisite
    orphaned: list[int] = field(default_factory=list)  # wait on a cancelled commitment
    next_occurrence: int | None = None
    missed: int = 0
    series_ended: bool = False
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {"reminder": self.reminder, "unblocked": self.unblocked,
                "still_blocked": self.still_blocked, "orphaned": self.orphaned,
                "next_occurrence": self.next_occurrence, "missed": self.missed,
                "series_ended": self.series_ended}  # fmt: skip


# ------------------------------------------------------------------ the store
class CommitmentStore:
    def __init__(self, path: Path | str | None = None, *, key: Any = None) -> None:
        from vesper.memory.reminders import ReminderStore

        self.path = Path(path) if path is not None else default_path()
        # The reminders' own table and migrations first, on this one connection.
        self.reminders = ReminderStore(self.path, key=key)
        self.conn = self.reminders.conn
        with db.transaction(self.conn):
            for statement in _SCHEMA:
                self.conn.execute(statement)
        self.conn.execute("PRAGMA secure_delete = ON")

    def close(self) -> None:
        self.reminders.close()

    def __enter__(self) -> "CommitmentStore":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # ------------------------------------------------------------ reading
    def get(self, commitment_id: int) -> Commitment | None:
        row = self.conn.execute(
            "SELECT * FROM commitments WHERE id = ?", (commitment_id,)
        ).fetchone()
        return self._of(row) if row is not None else None

    def all(self, *, include_closed: bool = False) -> list[Commitment]:
        query = "SELECT * FROM commitments"
        if not include_closed:
            query += " WHERE status IN ('open','waiting')"
        return [self._of(row) for row in self.conn.execute(query + " ORDER BY id")]

    def count_open(self) -> int:
        return int(self.conn.execute(
            "SELECT count(*) FROM commitments WHERE status IN ('open','waiting')"
        ).fetchone()[0])  # fmt: skip

    def find_open(self, words: str) -> list[Commitment]:
        """Open commitments every word of ``words`` names (the reminders' matching rule)."""
        from vesper.memory.reminders import matches

        return [c for c in self.all() if matches(words, c.text)]

    def by_reminder(self, reminder_id: int) -> Commitment | None:
        row = self.conn.execute(
            "SELECT * FROM commitments WHERE reminder_id = ? ORDER BY id DESC", (reminder_id,)
        ).fetchone()
        return self._of(row) if row is not None else None

    def blocked_by(self, commitment_id: int) -> list[Commitment]:
        """The prerequisites not yet done (a cancelled one blocks too: it will never be done)."""
        rows = self.conn.execute(
            "SELECT c.* FROM commitment_deps d JOIN commitments c ON c.id = d.needs_id"
            " WHERE d.commitment_id = ? AND c.status != 'done' ORDER BY c.id",
            (commitment_id,),
        ).fetchall()
        return [self._of(row) for row in rows]

    def dependents(self, commitment_id: int) -> list[Commitment]:
        rows = self.conn.execute(
            "SELECT c.* FROM commitment_deps d JOIN commitments c ON c.id = d.commitment_id"
            " WHERE d.needs_id = ? ORDER BY c.id",
            (commitment_id,),
        ).fetchall()
        return [self._of(row) for row in rows]

    def history(self, commitment_id: int) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT at, kind, detail FROM commitment_history WHERE commitment_id = ? ORDER BY id",
            (commitment_id,),
        ).fetchall()
        return [{"at": r["at"], "kind": r["kind"], **json.loads(r["detail"])} for r in rows]

    def series(self, series_id: int) -> Series | None:
        row = self.conn.execute(
            "SELECT * FROM commitment_series WHERE id = ?", (series_id,)
        ).fetchone()
        if row is None:
            return None
        return Series(row["id"], row["text"], row["rule"], row["starts"], row["until"],
                      tuple(json.loads(row["skipped"])), bool(row["remind"]),
                      row["effort_minutes"], row["priority"], row["project_id"],
                      bool(row["active"]), row["sensitivity"],
                      row["source_trace_id"])  # fmt: skip

    def occurrences(self, series_id: int) -> list[Commitment]:
        rows = self.conn.execute(
            "SELECT * FROM commitments WHERE series_id = ? ORDER BY occurrence", (series_id,)
        ).fetchall()
        return [self._of(row) for row in rows]

    def _of(self, row: Any) -> Commitment:
        needs = tuple(r[0] for r in self.conn.execute(
            "SELECT needs_id FROM commitment_deps WHERE commitment_id = ? ORDER BY needs_id",
            (row["id"],),
        ))  # fmt: skip
        return Commitment(
            row["id"], row["text"], row["project_id"], row["priority"], row["effort_minutes"],
            row["start_after"], row["due_at"], bool(row["due_has_time"]), row["set_zone"],
            row["status"], row["waiting_on"], row["waiting_address"], row["waiting_since"],
            row["watch_draft"], row["reminder_id"], row["series_id"], row["occurrence"],
            row["created_at"], row["closed_at"],
            json.loads(row["evidence"]) if row["evidence"] else None, row["sensitivity"],
            row["source_trace_id"], needs,
        )  # fmt: skip

    # ------------------------------------------------------------ making
    def add(
        self, text: str, *, sensitivity: str, due_at: float | None = None,
        due_has_time: bool = False, set_zone: str = "", priority: str = "normal",
        effort_minutes: int | None = None, start_after: float | None = None,
        project_id: int | None = None, needs: Iterable[int] = (),
        waiting_on: str | None = None, waiting_address: str | None = None,
        source_trace_id: str | None = None, new_needs: Iterable[str] = (),
    ) -> Commitment:  # fmt: skip
        """One commitment, its prerequisites linked in the same transaction; ``new_needs`` are
        prerequisites named in words no open commitment holds, made with it."""
        needs = list(dict.fromkeys(needs))
        new_needs = list(dict.fromkeys(" ".join(n.split()) for n in new_needs if n.strip()))
        _checked(text, priority, effort_minutes, len(needs) + len(new_needs))
        for words in new_needs:
            _checked(words, "normal", None, 0)
        with db.transaction(self.conn):
            if self._count_open() >= MAX_OPEN:
                raise CommitmentError(f"{MAX_OPEN} commitments are open already: finish or "
                                      "cancel some first")  # fmt: skip
            number = self._insert(
                text, sensitivity=sensitivity, due_at=due_at, due_has_time=due_has_time,
                set_zone=set_zone, priority=priority, effort_minutes=effort_minutes,
                start_after=start_after, project_id=project_id, waiting_on=waiting_on,
                waiting_address=waiting_address, source_trace_id=source_trace_id,
            )  # fmt: skip
            for words in new_needs:
                made = self._insert(words, sensitivity=sensitivity, project_id=project_id,
                                    source_trace_id=source_trace_id)  # fmt: skip
                self._log(made, "created", {"prerequisite_of": number})
                needs.append(made)
            for needed in needs:
                self._link(number, needed)
            self._log(number, "created", {"needs": needs, "waiting": waiting_on is not None})
        return self.get(number)  # type: ignore[return-value]

    def _count_open(self) -> int:
        return int(self.conn.execute(
            "SELECT count(*) FROM commitments WHERE status IN ('open','waiting')"
        ).fetchone()[0])  # fmt: skip

    def _insert(self, text: str, **values: Any) -> int:
        now = _clock()
        waiting = values.get("waiting_on") is not None
        cursor = self.conn.execute(
            "INSERT INTO commitments(text, project_id, priority, effort_minutes, start_after,"
            " due_at, due_has_time, set_zone, status, waiting_on, waiting_address, waiting_since,"
            " series_id, occurrence, created_at, sensitivity, source_trace_id)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (text, values.get("project_id"), values.get("priority") or "normal",
             values.get("effort_minutes"), values.get("start_after"), values.get("due_at"),
             int(bool(values.get("due_has_time"))), values.get("set_zone") or "",
             "waiting" if waiting else "open", values.get("waiting_on"),
             values.get("waiting_address"), now if waiting else None, values.get("series_id"),
             values.get("occurrence"), now, values["sensitivity"],
             values.get("source_trace_id")),
        )  # fmt: skip
        return int(cursor.lastrowid)

    def _link(self, commitment_id: int, needs_id: int) -> None:
        if needs_id == commitment_id:
            raise CommitmentError(f"commitment {commitment_id} cannot wait on itself")
        if self.conn.execute(
            "SELECT 1 FROM commitments WHERE id = ?", (needs_id,)
        ).fetchone() is None:  # fmt: skip
            raise CommitmentError(f"there is no commitment {needs_id}")
        if commitment_id in self._prerequisites_of(needs_id):
            raise CommitmentError(
                f"commitment {needs_id} already waits on commitment {commitment_id}: that "
                "would be a circle, so nothing was linked"
            )
        count = self.conn.execute(
            "SELECT count(*) FROM commitment_deps WHERE commitment_id = ?", (commitment_id,)
        ).fetchone()[0]
        if count >= MAX_DEPENDENCIES:
            raise CommitmentError(f"a commitment here has at most {MAX_DEPENDENCIES} "
                                  "prerequisites")  # fmt: skip
        self.conn.execute(
            "INSERT OR IGNORE INTO commitment_deps VALUES (?, ?, ?)",
            (commitment_id, needs_id, _clock()),
        )

    def _prerequisites_of(self, commitment_id: int) -> set[int]:
        """Every prerequisite, direct or not (for the cycle check)."""
        seen: set[int] = set()
        todo = [commitment_id]
        while todo:
            current = todo.pop()
            for (needed,) in self.conn.execute(
                "SELECT needs_id FROM commitment_deps WHERE commitment_id = ?", (current,)
            ):
                if needed not in seen:
                    seen.add(needed)
                    todo.append(needed)
        return seen

    def _log(self, commitment_id: int, kind: str, detail: dict[str, Any] | None = None) -> None:
        self.conn.execute(
            "INSERT INTO commitment_history(commitment_id, at, kind, detail) VALUES (?,?,?,?)",
            (commitment_id, _clock(), kind, json.dumps(detail or {}, sort_keys=True)),
        )

    # ------------------------------------------------------------ changing
    def add_dependency(self, commitment_id: int, needs_id: int) -> Commitment:
        self._open_or_refuse(commitment_id)
        with db.transaction(self.conn):
            self._link(commitment_id, needs_id)
            self._log(commitment_id, "needs", {"added": needs_id})
        return self.get(commitment_id)  # type: ignore[return-value]

    def remove_dependency(self, commitment_id: int, needs_id: int) -> Commitment:
        with db.transaction(self.conn):
            removed = self.conn.execute(
                "DELETE FROM commitment_deps WHERE commitment_id = ? AND needs_id = ?",
                (commitment_id, needs_id),
            ).rowcount
            if not removed:
                raise CommitmentError(f"commitment {commitment_id} does not wait on "
                                      f"commitment {needs_id}")  # fmt: skip
            self._log(commitment_id, "needs", {"removed": needs_id})
        return self.get(commitment_id)  # type: ignore[return-value]

    def update(self, commitment_id: int, **fields: Any) -> Commitment:
        """Priority, effort, due or start: only the fields given, each one checked."""
        allowed = {"priority", "effort_minutes", "due_at", "due_has_time", "start_after",
                   "set_zone", "project_id"}  # fmt: skip
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"not a commitment field: {', '.join(sorted(unknown))}")
        current = self._open_or_refuse(commitment_id)
        _checked(current.text, fields.get("priority", current.priority),
                 fields.get("effort_minutes", current.effort_minutes), 0)  # fmt: skip
        if not fields:
            return current
        with db.transaction(self.conn):
            assignments = ", ".join(f"{name} = ?" for name in fields)
            self.conn.execute(
                f"UPDATE commitments SET {assignments} WHERE id = ?",  # noqa: S608 - names checked against `allowed`
                (*[int(v) if isinstance(v, bool) else v for v in fields.values()], commitment_id),
            )
            self._log(commitment_id, "changed", {"fields": sorted(fields)})
        return self.get(commitment_id)  # type: ignore[return-value]

    def set_waiting(self, commitment_id: int, who: str, *, address: str | None = None,
                    watch_draft: int | None = None) -> Commitment:  # fmt: skip
        self._open_or_refuse(commitment_id)
        with db.transaction(self.conn):
            self.conn.execute(
                "UPDATE commitments SET status = 'waiting', waiting_on = ?, waiting_address = ?,"
                " waiting_since = ?, watch_draft = ? WHERE id = ?",
                (who, address, _clock(), watch_draft, commitment_id),
            )
            self._log(commitment_id, "waiting", {"watch_draft": watch_draft,
                                                 "address": address is not None})  # fmt: skip
        return self.get(commitment_id)  # type: ignore[return-value]

    def end_waiting(self, commitment_id: int, *, evidence: dict[str, Any]) -> Commitment:
        """No longer waiting: what the owner said, kept as the evidence."""
        current = self._open_or_refuse(commitment_id)
        if current.status != "waiting":
            raise CommitmentError(f"commitment {commitment_id} is not waiting on anyone")
        with db.transaction(self.conn):
            self.conn.execute(
                "UPDATE commitments SET status = 'open', watch_draft = NULL WHERE id = ?",
                (commitment_id,),
            )
            self._log(commitment_id, "waiting_ended", evidence)
        return self.get(commitment_id)  # type: ignore[return-value]

    def _open_or_refuse(self, commitment_id: int) -> Commitment:
        found = self.get(commitment_id)
        if found is None:
            raise CommitmentError(f"there is no commitment {commitment_id} (vesper commitments)")
        if not found.is_open:
            raise CommitmentError(f"commitment {commitment_id} is {found.status} already")
        return found

    # ------------------------------------------------------------ reminders
    def link_reminder(self, commitment_id: int, due_at: float, due_has_time: bool) -> int:
        """A reminder for this commitment, in its words, made and linked in one transaction."""
        current = self._open_or_refuse(commitment_id)
        if current.reminder_id is not None:
            linked = self.reminders.get(current.reminder_id)
            if linked is not None and linked.status == "open":
                raise CommitmentError(
                    f"commitment {commitment_id} has reminder {linked.id} already: cancel it "
                    "first, or change it"
                )
        with db.transaction(self.conn):
            number = self._make_reminder(current.text, due_at, due_has_time, current.sensitivity)
            self.conn.execute(
                "UPDATE commitments SET reminder_id = ? WHERE id = ?", (number, commitment_id)
            )
            self._log(commitment_id, "reminder_linked", {"reminder": number})
        return number

    def _make_reminder(self, text: str, due_at: float, has_time: bool, level: str) -> int:
        cursor = self.conn.execute(
            "INSERT INTO reminders(text, due_at, due_has_time, created_at, sensitivity)"
            " VALUES (?, ?, ?, ?, ?)",
            (text, due_at, int(has_time), _clock(), level),
        )
        return int(cursor.lastrowid)

    def reminder_closed(self, reminder_id: int, status: str) -> dict[str, Any] | None:
        """What closing a linked reminder means for its commitment, said and recorded.

        Done: the commitment stays as it is (a reminder said is not work finished). Cancelled:
        the link is dropped and the commitment stays. None when no open commitment is linked."""
        linked = self.by_reminder(reminder_id)
        if linked is None or not linked.is_open:
            return None
        with db.transaction(self.conn):
            if status == "cancelled":
                self.conn.execute(
                    "UPDATE commitments SET reminder_id = NULL WHERE id = ?", (linked.id,)
                )
            self._log(linked.id, f"reminder_{status}", {"reminder": reminder_id})
        if status == "done":
            said = (f"commitment {linked.id} stays {linked.status}: closing its reminder does "
                    f'not finish it (say "commitment {linked.id} is done")')  # fmt: skip
            effect = "kept_open"
        else:
            said = f"commitment {linked.id} stays {linked.status}, now without a reminder"
            effect = "unlinked"
        return {"commitment": linked.id, "effect": effect, "said": said}

    # ------------------------------------------------------------ closing
    def complete(self, commitment_id: int, *, evidence: dict[str, Any],
                 now: float | None = None) -> tuple[Commitment, Consequences]:  # fmt: skip
        return self._close(commitment_id, "done", evidence, now)

    def cancel(self, commitment_id: int, *, evidence: dict[str, Any],
               now: float | None = None) -> tuple[Commitment, Consequences]:  # fmt: skip
        return self._close(commitment_id, "cancelled", evidence, now)

    def _close(self, commitment_id: int, status: str, evidence: dict[str, Any],
               now: float | None) -> tuple[Commitment, Consequences]:  # fmt: skip
        current = self._open_or_refuse(commitment_id)
        after = Consequences()
        open_before = {
            c.id for c in self.dependents(commitment_id) if c.is_open and self.blocked_by(c.id)
        }
        with db.transaction(self.conn):
            self.conn.execute(
                "UPDATE commitments SET status = ?, closed_at = ?, evidence = ? WHERE id = ?",
                (status, _clock(), json.dumps(evidence, sort_keys=True), commitment_id),
            )
            if current.reminder_id is not None:
                changed = self.conn.execute(
                    "UPDATE reminders SET status = ?, closed_at = ? WHERE id = ? AND status = "
                    "'open'",
                    (status, _clock(), current.reminder_id),
                ).rowcount
                if changed:
                    after.reminder = {"id": current.reminder_id, "status": status}
            self._log(commitment_id, status, {"evidence": evidence.get("kind"),
                                              "reminder": after.reminder})  # fmt: skip
            if current.series_id is not None:
                if status == "cancelled" and evidence.get("kind") == "skipped":
                    self._skip_day(current.series_id, current.occurrence)
                self._next_occurrence(current.series_id, after, now)
        for dependent in self.dependents(commitment_id):
            if not dependent.is_open or dependent.id not in open_before:
                continue
            remaining = self.blocked_by(dependent.id)
            if status == "cancelled":
                after.orphaned.append(dependent.id)
            elif not remaining:
                after.unblocked.append(dependent.id)
            else:
                after.still_blocked.append(dependent.id)
        if status == "done" and self.blocked_by(commitment_id):
            after.notes.append("it was marked done while a prerequisite is not")
        return self.get(commitment_id), after  # type: ignore[return-value]

    def reopen(self, commitment_id: int) -> Commitment:
        """Open again after done or cancelled (the owner's word; its reminder stays as it is).
        A repeat's occurrence is not reopened once the next one is open: two would be due."""
        found = self.get(commitment_id)
        if found is None:
            raise CommitmentError(f"there is no commitment {commitment_id}")
        if found.is_open:
            raise CommitmentError(f"commitment {commitment_id} is {found.status} already")
        if found.series_id is not None and any(
            c.is_open for c in self.occurrences(found.series_id)
        ):
            raise CommitmentError(f"commitment {commitment_id}'s repeat has its next one open: "
                                  "cancel that first, or keep this one closed")  # fmt: skip
        with db.transaction(self.conn):
            self.conn.execute(
                "UPDATE commitments SET status = 'open', closed_at = NULL, evidence = NULL"
                " WHERE id = ?",
                (commitment_id,),
            )
            self._log(commitment_id, "reopened", {})
        return self.get(commitment_id)  # type: ignore[return-value]

    # ------------------------------------------------------------ repeats
    def add_series(
        self, text: str, rule: Any, *, sensitivity: str, starts: date, until: date | None = None,
        remind: bool = False, effort_minutes: int | None = None, priority: str = "normal",
        project_id: int | None = None, source_trace_id: str | None = None,
        now: float | None = None,
    ) -> tuple[Series, Commitment | None, Consequences]:  # fmt: skip
        """A repeat and its first occurrence (the first not already past)."""
        _checked(text, priority, effort_minutes, 0)
        after = Consequences()
        with db.transaction(self.conn):
            cursor = self.conn.execute(
                "INSERT INTO commitment_series(text, rule, starts, until, remind, effort_minutes,"
                " priority, project_id, created_at, sensitivity, source_trace_id)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (text, rule.as_json(), starts.isoformat(), until.isoformat() if until else None,
                 int(remind), effort_minutes, priority, project_id, _clock(), sensitivity,
                 source_trace_id),
            )  # fmt: skip
            number = int(cursor.lastrowid)
            self._next_occurrence(number, after, now)
        made = self.get(after.next_occurrence) if after.next_occurrence else None
        return self.series(number), made, after  # type: ignore[return-value]

    def materialize(self, series_id: int, now: float | None = None) -> Consequences:
        """Make sure the series has its one open occurrence; never a second (idempotent)."""
        after = Consequences()
        with db.transaction(self.conn):
            self._next_occurrence(series_id, after, now)
        return after

    def _next_occurrence(self, series_id: int, after: Consequences, now: float | None) -> None:
        from vesper.core import recurrence

        found = self.series(series_id)
        if found is None or not found.active:
            return
        if self.conn.execute(
            "SELECT 1 FROM commitments WHERE series_id = ? AND status IN ('open','waiting')",
            (series_id,),
        ).fetchone() is not None:  # fmt: skip
            return  # one open occurrence at a time
        last = self.conn.execute(
            "SELECT max(occurrence) FROM commitments WHERE series_id = ?", (series_id,)
        ).fetchone()[0]
        rule = recurrence.Rule.from_json(found.rule)
        day, missed = recurrence.next_after(
            rule, date.fromisoformat(found.starts),
            date.fromisoformat(last) if last else None, now if now is not None else _clock(),
            skip=frozenset(found.skipped),
            until=date.fromisoformat(found.until) if found.until else None,
        )  # fmt: skip
        after.missed += missed if last else 0
        if day is None:
            self.conn.execute("UPDATE commitment_series SET active = 0 WHERE id = ?", (series_id,))
            after.series_ended = True
            return
        moment = recurrence.instant(day, rule.at, recurrence.zone_named(rule.zone))
        if moment.note:
            after.notes.append(moment.note)
        cursor = self.conn.execute(
            "INSERT OR IGNORE INTO commitments(text, project_id, priority, effort_minutes,"
            " due_at, due_has_time, set_zone, status, series_id, occurrence, created_at,"
            " sensitivity, source_trace_id) VALUES (?,?,?,?,?,?,?, 'open', ?,?,?,?,?)",
            (found.text, found.project_id, found.priority, found.effort_minutes, moment.at,
             int(rule.at is not None), rule.zone, series_id, day.isoformat(), _clock(),
             found.sensitivity, found.source_trace_id),
        )  # fmt: skip
        if cursor.rowcount != 1:
            return  # already there: a retry or another process made it
        number = int(cursor.lastrowid)
        after.next_occurrence = number
        if found.remind:
            reminder = self._make_reminder(found.text, moment.at, rule.at is not None,
                                           found.sensitivity)  # fmt: skip
            self.conn.execute(
                "UPDATE commitments SET reminder_id = ? WHERE id = ?", (reminder, number)
            )
        self._log(number, "occurrence", {"series": series_id, "missed": missed if last else 0})

    def _skip_day(self, series_id: int, occurrence: str | None) -> None:
        found = self.series(series_id)
        if found is None or occurrence is None:
            return
        skipped = sorted({*found.skipped, occurrence})
        self.conn.execute(
            "UPDATE commitment_series SET skipped = ? WHERE id = ?",
            (json.dumps(skipped), series_id),
        )

    def stop_series(self, series_id: int) -> list[int]:
        """No more occurrences; the open one is cancelled (with its reminder). Its ids."""
        with db.transaction(self.conn):
            self.conn.execute("UPDATE commitment_series SET active = 0 WHERE id = ?", (series_id,))
        cancelled = []
        for occurrence in self.occurrences(series_id):
            if occurrence.is_open:
                self._close(occurrence.id, "cancelled", {"kind": "series_stopped"}, None)
                cancelled.append(occurrence.id)
        return cancelled

    # ------------------------------------------------------------ calendar blocks
    def add_block(self, commitment_id: int, event_id: str, start: float, end: float, *,
                  source_trace_id: str | None = None) -> Block:  # fmt: skip
        with db.transaction(self.conn):
            cursor = self.conn.execute(
                "INSERT INTO commitment_blocks(commitment_id, event_id, start, end, created_at,"
                " source_trace_id) VALUES (?,?,?,?,?,?)",
                (commitment_id, event_id, start, end, _clock(), source_trace_id),
            )
            self._log(commitment_id, "block", {"block": int(cursor.lastrowid)})
        return Block(int(cursor.lastrowid), commitment_id, event_id, start, end)

    def move_block(self, event_id: str, start: float, end: float) -> None:
        with db.transaction(self.conn):
            self.conn.execute(
                "UPDATE commitment_blocks SET start = ?, end = ? WHERE event_id = ?",
                (start, end, event_id),
            )

    def blocks(self, commitment_id: int | None = None) -> list[Block]:
        query, args = "SELECT * FROM commitment_blocks", ()
        if commitment_id is not None:
            query, args = query + " WHERE commitment_id = ?", (commitment_id,)
        return [Block(r["id"], r["commitment_id"], r["event_id"], r["start"], r["end"])
                for r in self.conn.execute(query + " ORDER BY start", args)]  # fmt: skip

    def drop_blocks(self, event_ids: Iterable[str]) -> int:
        removed = 0
        with db.transaction(self.conn):
            for event_id in event_ids:
                removed += self.conn.execute(
                    "DELETE FROM commitment_blocks WHERE event_id = ?", (event_id,)
                ).rowcount
        return removed

    # ------------------------------------------------------------ candidates
    def add_candidates(
        self, items: Iterable[dict[str, Any]], *, source: str, source_trace_id: str | None = None
    ) -> tuple[list[Candidate], int]:
        """Candidates, once each by their source reference: (made, already there)."""
        made, already = [], 0
        with db.transaction(self.conn):
            for item in items:
                cursor = self.conn.execute(
                    "INSERT OR IGNORE INTO commitment_candidates(text, due_at, due_has_time,"
                    " source, source_ref, created_at, sensitivity, source_trace_id)"
                    " VALUES (?,?,?,?,?,?,?,?)",
                    (item["text"], item.get("due_at"), int(bool(item.get("due_has_time"))),
                     source, item["ref"], _clock(), item["sensitivity"], source_trace_id),
                )  # fmt: skip
                if cursor.rowcount == 1:
                    made.append(int(cursor.lastrowid))
                else:
                    already += 1
        return [self.candidate(n) for n in made], already  # type: ignore[misc]

    def candidate(self, number: int) -> Candidate | None:
        row = self.conn.execute(
            "SELECT * FROM commitment_candidates WHERE id = ?", (number,)
        ).fetchone()
        if row is None:
            return None
        return Candidate(row["id"], row["text"], row["due_at"], bool(row["due_has_time"]),
                         row["source"], row["source_ref"], row["status"], row["commitment_id"],
                         row["sensitivity"])  # fmt: skip

    def candidates(self, status: str = "candidate") -> list[Candidate]:
        rows = self.conn.execute(
            "SELECT id FROM commitment_candidates WHERE status = ? ORDER BY id", (status,)
        ).fetchall()
        return [self.candidate(r[0]) for r in rows]  # type: ignore[misc]

    def decide_candidate(
        self, number: int, accept: bool, *, source_trace_id: str | None = None
    ) -> tuple[Candidate, int | None]:
        """Accepted: a commitment is made from it now. Rejected: it stays rejected."""
        found = self.candidate(number)
        if found is None:
            raise CommitmentError(f"there is no candidate {number} (vesper commitments "
                                  "candidates)")  # fmt: skip
        if found.status != "candidate":
            raise CommitmentError(f"candidate {number} is {found.status} already")
        made = None
        with db.transaction(self.conn):
            if accept:
                made = self._insert(
                    found.text, sensitivity=found.sensitivity, due_at=found.due_at,
                    due_has_time=found.due_has_time, source_trace_id=source_trace_id,
                )  # fmt: skip
                self._log(made, "created", {"candidate": number})
            self.conn.execute(
                "UPDATE commitment_candidates SET status = ?, commitment_id = ? WHERE id = ?",
                ("accepted" if accept else "rejected", made, number),
            )
        return self.candidate(number), made  # type: ignore[return-value]

    # ------------------------------------------------------------ notices
    def claim_notice(self, key: str, now: float) -> bool:
        """True once per key (a risk said once): one conditional insert, safe across processes."""
        with db.transaction(self.conn):
            return self.conn.execute(
                "INSERT OR IGNORE INTO commitment_notices VALUES (?, ?)", (key, now)
            ).rowcount == 1  # fmt: skip

    # ------------------------------------------------------------ forgetting
    def remove_traces(self, trace_ids: Iterable[str]) -> int:
        """What forgotten requests made: their commitments (with the reminders linked to them,
        their links, history and blocks), repeats and candidates."""
        ids = [str(t) for t in trace_ids]
        if not ids:
            return 0
        marks = ",".join("?" * len(ids))
        removed = 0
        with db.transaction(self.conn):
            rows = self.conn.execute(
                f"SELECT id, reminder_id FROM commitments WHERE source_trace_id IN ({marks})",  # noqa: S608 - placeholders only
                ids,
            ).fetchall()
            gone = [row["id"] for row in rows]
            for row in rows:
                if row["reminder_id"] is not None:
                    self.conn.execute("DELETE FROM reminders WHERE id = ?", (row["reminder_id"],))
            for number in gone:
                for table, column in (("commitment_deps", "commitment_id"),
                                      ("commitment_deps", "needs_id"),
                                      ("commitment_history", "commitment_id"),
                                      ("commitment_blocks", "commitment_id")):  # fmt: skip
                    self.conn.execute(f"DELETE FROM {table} WHERE {column} = ?", (number,))  # noqa: S608 - fixed names
                removed += self.conn.execute(
                    "DELETE FROM commitments WHERE id = ?", (number,)
                ).rowcount
            for table in ("commitment_series", "commitment_candidates", "commitment_blocks"):
                query = f"DELETE FROM {table} WHERE source_trace_id IN ({marks})"  # noqa: S608 - fixed names, placeholders only
                removed += self.conn.execute(query, ids).rowcount
        return removed


def _checked(text: str, priority: str, effort: int | None, needs: int) -> None:
    if not text.strip():
        raise CommitmentError("say what the commitment is")
    if len(text) > MAX_CHARS:
        raise CommitmentError(f"a commitment is at most {MAX_CHARS} characters")
    if priority not in PRIORITIES:
        raise CommitmentError(f"priority is high, normal or low, not {priority!r}")
    if effort is not None and not 1 <= int(effort) <= MAX_EFFORT_MINUTES:
        raise CommitmentError(f"an effort here is between 1 minute and {MAX_EFFORT_MINUTES // 60}"
                              " hours")  # fmt: skip
    if needs > MAX_DEPENDENCIES:
        raise CommitmentError(f"a commitment here has at most {MAX_DEPENDENCIES} prerequisites")


def open_if_any(*, key: Any = None) -> CommitmentStore | None:
    path = default_path()
    if not path.is_file():
        return None
    return CommitmentStore(path, key=key)
