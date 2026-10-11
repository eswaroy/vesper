"""Mail drafts kept on this machine (2026-10-09; the owner's answer: no gmail.compose scope).

``gmail.draft`` keeps a draft here; ``gmail.send`` sends one (``send draft 3``) after the gate,
which always asks. A draft never reaches Gmail's Drafts folder: making one changes nothing on
Google's servers. The store is encrypted with the trace store's key whenever the trace store is
(the reminders' and the facts' rule), and ``vesper forget`` of the request that made a draft
removes it (``draft_id`` in that request's result).
"""

import json
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.core.paths import data_dir
from vesper.memory import sqlite as db

DRAFTS_FILENAME = "drafts.sqlite"
MAX_BODY = 20_000
MAX_SUBJECT = 200
MAX_KEPT = 200
STATUSES = ("kept", "sent")


def default_path() -> Path:
    return data_dir() / "mail" / DRAFTS_FILENAME


@dataclass(frozen=True, slots=True)
class Draft:
    id: int
    to: tuple[str, ...]  # empty for a draft vesper wrote before anyone was named (mail.compose)
    subject: str
    body: str
    created_at: float
    status: str
    sent_at: float | None
    message_id: str | None
    updated_at: float = 0.0  # the last change (mail.revise); the creation time until then

    def as_item(self) -> dict[str, Any]:
        return {"id": self.id, "to": list(self.to), "subject": self.subject,
                "characters": len(self.body), "status": self.status}  # fmt: skip

    @property
    def touched_at(self) -> float:
        return self.updated_at or self.created_at


@dataclass(frozen=True, slots=True)
class Version:
    """A draft as it was before a change (mail.revise): ``vesper drafts revert N`` restores it."""

    id: int
    draft_id: int
    to: tuple[str, ...]
    subject: str
    body: str
    saved_at: float


class DraftStore:
    def __init__(self, path: Path | str | None = None, *, key: Any = None) -> None:
        self.path = Path(path) if path is not None else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = db.connect(self.path, key)
        with db.transaction(self.conn):
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS drafts ("
                " id INTEGER PRIMARY KEY, to_json TEXT NOT NULL, subject TEXT NOT NULL,"
                " body TEXT NOT NULL, created_at REAL NOT NULL,"
                " status TEXT NOT NULL DEFAULT 'kept' CHECK (status IN ('kept','sent')),"
                " sent_at REAL, message_id TEXT)"
            )
            # 2026-10-10 (mail.revise): when a draft last changed, and what it was before each
            # change, so a revision is reversible. Additive: a store from before gains them.
            columns = {row["name"] for row in self.conn.execute("PRAGMA table_info(drafts)")}
            if "updated_at" not in columns:
                self.conn.execute("ALTER TABLE drafts ADD COLUMN updated_at REAL")
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS draft_versions ("
                " id INTEGER PRIMARY KEY, draft_id INTEGER NOT NULL, to_json TEXT NOT NULL,"
                " subject TEXT NOT NULL, body TEXT NOT NULL, saved_at REAL NOT NULL)"
            )

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "DraftStore":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def add(self, to: Iterable[str], subject: str, body: str) -> int:
        with db.transaction(self.conn):
            cursor = self.conn.execute(
                "INSERT INTO drafts(to_json, subject, body, created_at) VALUES (?, ?, ?, ?)",
                (json.dumps(list(to)), subject, body, time.time()),
            )
        return int(cursor.lastrowid)

    def get(self, draft_id: int) -> Draft | None:
        row = self.conn.execute("SELECT * FROM drafts WHERE id = ?", (draft_id,)).fetchone()
        return _draft(row) if row is not None else None

    def all(self, status: str | None = None) -> list[Draft]:
        if status is None:
            rows = self.conn.execute("SELECT * FROM drafts ORDER BY id").fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM drafts WHERE status = ? ORDER BY id", (status,)
            ).fetchall()
        return [_draft(row) for row in rows]

    def mark_sent(self, draft_id: int, message_id: str) -> None:
        with db.transaction(self.conn):
            self.conn.execute(
                "UPDATE drafts SET status = 'sent', sent_at = ?, message_id = ? WHERE id = ?",
                (time.time(), message_id, draft_id),
            )

    def latest(self) -> Draft | None:
        """The kept draft written or changed most recently (what "the draft" means)."""
        row = self.conn.execute(
            "SELECT * FROM drafts WHERE status = 'kept'"
            " ORDER BY COALESCE(updated_at, created_at) DESC, id DESC LIMIT 1"
        ).fetchone()
        return _draft(row) if row is not None else None

    def revise(
        self, draft_id: int, *, subject: str | None = None, body: str | None = None,
        to: Iterable[str] | None = None,
    ) -> Draft:  # fmt: skip
        """Change a kept draft, keeping what it was first (``revert`` puts that back)."""
        with db.transaction(self.conn):
            row = self.conn.execute("SELECT * FROM drafts WHERE id = ?", (draft_id,)).fetchone()
            if row is None or row["status"] != "kept":
                raise ValueError(f"draft {draft_id} is not kept here")
            self.conn.execute(
                "INSERT INTO draft_versions(draft_id, to_json, subject, body, saved_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (draft_id, row["to_json"], row["subject"], row["body"], time.time()),
            )
            self.conn.execute(
                "UPDATE drafts SET to_json = ?, subject = ?, body = ?, updated_at = ? WHERE id = ?",
                (
                    json.dumps(list(to)) if to is not None else row["to_json"],
                    row["subject"] if subject is None else subject,
                    row["body"] if body is None else body,
                    time.time(),
                    draft_id,
                ),
            )
        changed = self.get(draft_id)
        if changed is None:  # changed just above, in this connection: never expected
            raise ValueError(f"draft {draft_id} went missing while it was changed")
        return changed

    def versions(self, draft_id: int) -> list[Version]:
        rows = self.conn.execute(
            "SELECT * FROM draft_versions WHERE draft_id = ? ORDER BY id", (draft_id,)
        ).fetchall()
        return [_version(row) for row in rows]

    def revert(self, draft_id: int) -> Draft | None:
        """Put back what a kept draft was before its last change; None: nothing to put back."""
        with db.transaction(self.conn):
            row = self.conn.execute(
                "SELECT * FROM draft_versions WHERE draft_id = ? ORDER BY id DESC LIMIT 1",
                (draft_id,),
            ).fetchone()
            if row is None:
                return None
            self.conn.execute(
                "UPDATE drafts SET to_json = ?, subject = ?, body = ?, updated_at = ?"
                " WHERE id = ? AND status = 'kept'",
                (row["to_json"], row["subject"], row["body"], time.time(), draft_id),
            )
            self.conn.execute("DELETE FROM draft_versions WHERE id = ?", (row["id"],))
        return self.get(draft_id)

    def remove(self, ids: Iterable[int]) -> int:
        removed = 0
        with db.transaction(self.conn):
            for draft_id in ids:
                removed += self.conn.execute(
                    "DELETE FROM drafts WHERE id = ?", (draft_id,)
                ).rowcount
                self.conn.execute("DELETE FROM draft_versions WHERE draft_id = ?", (draft_id,))
        return removed


def _draft(row: Any) -> Draft:
    return Draft(row["id"], tuple(json.loads(row["to_json"])), row["subject"], row["body"],
                 row["created_at"], row["status"], row["sent_at"], row["message_id"],
                 row["updated_at"] or 0.0)  # fmt: skip


def _version(row: Any) -> Version:
    return Version(row["id"], row["draft_id"], tuple(json.loads(row["to_json"])),
                   row["subject"], row["body"], row["saved_at"])  # fmt: skip


def store_key() -> Any:
    from vesper.memory.traces import default_db_path

    return db.stored_key() if db.is_encrypted(default_db_path()) else None


def open_if_any(*, key: Any = None) -> DraftStore | None:
    path = default_path()
    if not path.is_file():
        return None
    return DraftStore(path, key=key)


def draft_ids_in(outputs: Iterable[str | None]) -> list[int]:
    """The ids ``gmail.draft`` results hold (``draft_id``), for forget and purge. Sending a draft
    names it as ``draft``, so forgetting the send leaves the draft's own record alone."""
    found: list[int] = []
    for output in outputs:
        if not output or '"draft_id"' not in output:
            continue
        try:
            value = json.loads(output).get("draft_id")
        except (ValueError, AttributeError):
            continue
        if isinstance(value, int):
            found.append(value)
    return found
