"""What the owner handed in from their phone, to run later or never (W13).

The roadmap's rule, and the point of this store: **queued intent is not a queued approval**. A
capture is words kept. It runs only when the owner presses Run, then as a new request through the
normal gate, against the world as it is by then. Nothing here starts anything.

``data/inbox/inbox.sqlite``, encrypted with the trace store's key when that is. A phone retries when
its connection is bad, so ``client_id`` (made on the phone, kept with its copy) is unique: the same
capture sent twice is one row. ``claim`` moves a row from ``new`` to ``running`` in one statement,
so a capture runs once however many presses reach it. Forget and purge reach it (``trace_id``).

- ``words``: what the owner said or typed. ``shared``: what another app shared in, kept apart
  because it is someone else's words: when a capture runs they are marked as pasted (W02), so an
  instruction hidden in a shared page cannot pass for the owner's.
- ``wait_for``: ``plugged_in``, ``at_desk`` or nothing. When it comes true the owner is told; still
  nothing runs.
"""

import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.memory import sqlite as db

KINDS = frozenset({"note", "idea", "request", "link", "text", "file", "voice"})
WAITS = frozenset({"", "plugged_in", "at_desk"})
STATES = ("new", "running", "done", "dismissed", "expired")
EXPIRES_S = 30 * 86400.0  # a capture this old is said to be expired, and never offered to run
MAX_WORDS = 20_000
MAX_SHARED = 100_000
MAX_KEPT = 1000


def default_dir() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "inbox"


def default_path() -> Path:
    return default_dir() / "inbox.sqlite"


def store_key() -> Any:
    from vesper.memory import reminders

    return reminders.store_key()


@dataclass(frozen=True, slots=True)
class Capture:
    id: int
    client_id: str
    kind: str
    words: str
    shared: str
    project: str
    wait_for: str
    state: str
    captured_at: float
    received_at: float
    expires_at: float
    device: str
    sensitivity: str
    file_name: str
    file_size: int
    language: str
    told: float
    run_trace: str
    trace_id: str

    def as_item(self, now: float | None = None) -> dict[str, Any]:
        moment = time.time() if now is None else now
        return {
            "id": self.id, "kind": self.kind, "words": self.words, "shared": self.shared[:600],
            "shared_more": len(self.shared) > 600, "project": self.project,
            "wait_for": self.wait_for, "state": self.state,
            "age_s": max(0, round(moment - self.captured_at)),
            "file": self.file_name, "file_size": self.file_size, "language": self.language,
            "expired": self.state == "new" and moment >= self.expires_at,
            "run_trace": self.run_trace[:8],
            "voice_note": self.kind == "note" and self.device == "voice",  # S12
        }  # fmt: skip


_COLUMNS = (
    "id, client_id, kind, words, shared, project, wait_for, state, captured_at, received_at, "
    "expires_at, device, sensitivity, file_name, file_size, language, told, run_trace, trace_id"
)


class InboxFull(RuntimeError):
    """More kept than the store holds: said, so the phone keeps its copy and nothing is lost."""


class InboxStore:
    def __init__(self, path: Path | str | None = None, *, key: Any = None) -> None:
        self.path = Path(path) if path is not None else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = db.connect(self.path, key)
        with db.transaction(self.conn):
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS captures (id INTEGER PRIMARY KEY, "
                "client_id TEXT NOT NULL UNIQUE, kind TEXT NOT NULL, words TEXT NOT NULL, "
                "shared TEXT NOT NULL DEFAULT '', project TEXT NOT NULL DEFAULT '', "
                "wait_for TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT 'new', "
                "captured_at REAL NOT NULL, received_at REAL NOT NULL, expires_at REAL NOT NULL, "
                "device TEXT NOT NULL DEFAULT '', sensitivity TEXT NOT NULL DEFAULT 'NORMAL', "
                "file_name TEXT NOT NULL DEFAULT '', file_size INTEGER NOT NULL DEFAULT 0, "
                "language TEXT NOT NULL DEFAULT 'en', told REAL NOT NULL DEFAULT 0, "
                "run_trace TEXT NOT NULL DEFAULT '', trace_id TEXT NOT NULL DEFAULT '')"
            )

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "InboxStore":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def _row(self, row: Any) -> Capture:
        return Capture(*tuple(row))

    def add(self, client_id: str, kind: str, words: str, *, shared: str = "", project: str = "",
            wait_for: str = "", captured_at: float | None = None, device: str = "",
            sensitivity: str = "NORMAL", file_name: str = "", file_size: int = 0,
            language: str = "en", trace_id: str = "",
            now: float | None = None) -> tuple[Capture, bool]:  # fmt: skip
        """(the capture, whether this call made it). The same ``client_id`` again is the first."""
        if kind not in KINDS or wait_for not in WAITS or not client_id or len(client_id) > 80:
            raise ValueError("not a capture vesper knows how to keep")
        moment = time.time() if now is None else now
        # The phone's clock says when it was captured, but never later than now.
        taken = min(float(captured_at), moment) if captured_at else moment
        with db.transaction(self.conn):
            found = self.by_client(client_id)
            if found is not None:
                return found, False
            count = self.conn.execute("SELECT count(*) FROM captures").fetchone()[0]
            if count >= MAX_KEPT:
                raise InboxFull(f"the inbox holds {MAX_KEPT}: dismiss some first")
            self.conn.execute(
                f"INSERT INTO captures ({_COLUMNS.split(', ', 1)[1]}) "  # noqa: S608 - fixed names
                "VALUES (?,?,?,?,?,?,'new',?,?,?,?,?,?,?,?,0,'',?)",
                (client_id, kind, words[:MAX_WORDS], shared[:MAX_SHARED], project, wait_for,
                 taken, moment, taken + EXPIRES_S, device, sensitivity, file_name, file_size,
                 language, trace_id),
            )  # fmt: skip
            return self.by_client(client_id), True  # type: ignore[return-value]

    def by_client(self, client_id: str) -> Capture | None:
        row = self.conn.execute(
            f"SELECT {_COLUMNS} FROM captures WHERE client_id=?",  # noqa: S608 - fixed names
            (client_id,),
        ).fetchone()
        return self._row(row) if row else None

    def get(self, capture_id: int) -> Capture | None:
        row = self.conn.execute(
            f"SELECT {_COLUMNS} FROM captures WHERE id=?",  # noqa: S608 - fixed names
            (capture_id,),
        ).fetchone()
        return self._row(row) if row else None

    def all(self, states: Iterable[str] | None = None) -> list[Capture]:
        rows = self.conn.execute(
            f"SELECT {_COLUMNS} FROM captures ORDER BY id DESC"  # noqa: S608 - fixed names
        ).fetchall()
        kept = [self._row(row) for row in rows]
        return kept if states is None else [c for c in kept if c.state in set(states)]

    def counts(self, now: float | None = None) -> dict[str, int]:
        moment = time.time() if now is None else now
        waiting = self.conn.execute(
            "SELECT count(*) FROM captures WHERE state='new' AND expires_at>?", (moment,)
        ).fetchone()[0]
        expired = self.conn.execute(
            "SELECT count(*) FROM captures WHERE state='new' AND expires_at<=?", (moment,)
        ).fetchone()[0]
        running = self.conn.execute(
            "SELECT count(*) FROM captures WHERE state='running'"
        ).fetchone()[0]
        return {"new": waiting, "expired": expired, "running": running}

    def claim(self, capture_id: int, *, now: float | None = None) -> Capture | None:
        """``new`` to ``running``, once: the second press, or an expired capture, gets None."""
        moment = time.time() if now is None else now
        with db.transaction(self.conn):
            moved = self.conn.execute(
                "UPDATE captures SET state='running' WHERE id=? AND state='new' AND expires_at>?",
                (capture_id, moment),
            ).rowcount
        return self.get(capture_id) if moved else None

    def finish(self, capture_id: int, *, state: str = "done", run_trace: str = "") -> None:
        """``done``; or back to ``new`` when it asked and nobody answered, so it can run again."""
        if state not in ("done", "new"):
            raise ValueError(state)
        with db.transaction(self.conn):
            self.conn.execute("UPDATE captures SET state=?, run_trace=? WHERE id=?",
                              (state, run_trace, capture_id))  # fmt: skip

    def dismiss(self, capture_id: int) -> bool:
        with db.transaction(self.conn):
            return bool(self.conn.execute(
                "UPDATE captures SET state='dismissed' WHERE id=? AND state='new'", (capture_id,)
            ).rowcount)  # fmt: skip

    def reopen(self, capture_id: int) -> bool:
        with db.transaction(self.conn):
            return bool(self.conn.execute(
                "UPDATE captures SET state='new' WHERE id=? AND state='dismissed'", (capture_id,)
            ).rowcount)  # fmt: skip

    def waiting_on(self, wait_for: str, *, now: float | None = None) -> list[Capture]:
        """New captures waiting for this, not yet told about."""
        moment = time.time() if now is None else now
        rows = self.conn.execute(
            f"SELECT {_COLUMNS} FROM captures WHERE state='new' AND wait_for=? "  # noqa: S608
            "AND told=0 AND expires_at>?",
            (wait_for, moment),
        ).fetchall()
        return [self._row(row) for row in rows]

    def told(self, capture_ids: Iterable[int], *, now: float | None = None) -> None:
        moment = time.time() if now is None else now
        with db.transaction(self.conn):
            for capture_id in capture_ids:
                self.conn.execute("UPDATE captures SET told=? WHERE id=?", (moment, capture_id))

    def forget_traces(self, trace_ids: Iterable[str]) -> int:
        removed = 0
        with db.transaction(self.conn):
            for trace_id in trace_ids:
                removed += self.conn.execute(
                    "DELETE FROM captures WHERE trace_id=? OR run_trace=?", (trace_id, trace_id)
                ).rowcount
        return removed

    def forget_ids(self, capture_ids: Iterable[int]) -> int:
        removed = 0
        with db.transaction(self.conn):
            for capture_id in capture_ids:
                removed += self.conn.execute(
                    "DELETE FROM captures WHERE id=?", (capture_id,)
                ).rowcount
        return removed
