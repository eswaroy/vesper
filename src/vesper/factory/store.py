"""What the capability factory keeps: wish-list groups and the tools proposed for them (2026-10-18,
feature 10 of the engineer features; documents/engineer-features.md section 10).

``data/factory/factory.sqlite``, encrypted with the trace store's key whenever the trace store is
(a group's keywords are the owner's own words):

- **groups**: the wish-list requests that mean one thing, by trace id; how many separate
  conversations asked; their keywords; what kind of thing would do it (TOOL, ACTION, MODEL);
  the closest capability and whether that is a near miss. A group keeps its number while most
  of its requests stay together, so ``vesper factory propose 3`` means the same group tomorrow.
- **proposals**: a tool written for a group, where its files are (``data/factory/proposals/<id>/``,
  the quarantine), what validation found, and what the owner decided.

``vesper forget`` of a wish-list request removes every group holding it, and every proposal of
those groups not yet approved, with its folder: they were made from the request's words. An
approved tool is the owner's own reviewed code in vesper's tree and stays.
"""

import json
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vesper.memory import sqlite as db

FILENAME = "factory.sqlite"
SAME_GROUP = 0.5  # a found group keeps an old group's number when this share of ids is shared

OPEN, PROPOSED, CLOSED, DISMISSED = "OPEN", "PROPOSED", "CLOSED", "DISMISSED"
# A proposal: written by the model, then validated or failed; the owner approves or rejects it;
# an approved one can be rolled back. REFUSED: the model said it cannot be a tool, or its answer
# broke the contract twice.
WRITTEN, VALIDATED, FAILED, REFUSED = "WRITTEN", "VALIDATED", "FAILED", "REFUSED"
APPROVED, REJECTED, ROLLED_BACK = "APPROVED", "REJECTED", "ROLLED_BACK"


def default_dir() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "factory"


def default_path() -> Path:
    return default_dir() / FILENAME


def proposals_dir() -> Path:
    return default_dir() / "proposals"


def store_key() -> Any:
    from vesper.memory import reminders

    return reminders.store_key()


@dataclass(frozen=True, slots=True)
class FoundGroup:
    """One group as the detector found it now (``factory/gaps.py``)."""

    trace_ids: tuple[str, ...]
    conversations: int
    keywords: tuple[str, ...]
    suggested: str  # TOOL | ACTION | MODEL
    closest: str | None
    closest_score: float | None
    near_miss: bool


@dataclass(frozen=True, slots=True)
class Group:
    id: int
    created_at: float
    updated_at: float
    trace_ids: tuple[str, ...]
    conversations: int
    keywords: tuple[str, ...]
    suggested: str
    closest: str | None
    closest_score: float | None
    near_miss: bool
    status: str
    closed_by: str | None
    closed_at: float | None

    @property
    def requests(self) -> int:
        return len(self.trace_ids)


@dataclass(frozen=True, slots=True)
class Proposal:
    id: int
    group_id: int
    created_at: float
    trace_id: str | None
    capability_id: str | None
    status: str
    reason: str | None
    folder: str
    report: dict[str, Any] = field(default_factory=dict)
    hashes: dict[str, str] = field(default_factory=dict)
    model: str | None = None
    attempts: int = 0


class FactoryStore:
    def __init__(self, path: Path | str | None = None, *, key: Any = None) -> None:
        self.path = Path(path) if path is not None else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = db.connect(self.path, key)
        with db.transaction(self.conn):
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS groups (id INTEGER PRIMARY KEY,"
                " created_at REAL NOT NULL, updated_at REAL NOT NULL, trace_ids TEXT NOT NULL,"
                " conversations INTEGER NOT NULL, keywords TEXT NOT NULL, suggested TEXT NOT NULL,"
                " closest TEXT, closest_score REAL, near_miss INTEGER NOT NULL,"
                " status TEXT NOT NULL, closed_by TEXT, closed_at REAL)"
            )
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS proposals (id INTEGER PRIMARY KEY,"
                " group_id INTEGER NOT NULL, created_at REAL NOT NULL, trace_id TEXT,"
                " capability_id TEXT, status TEXT NOT NULL, reason TEXT, folder TEXT NOT NULL,"
                " report TEXT NOT NULL DEFAULT '{}', hashes TEXT NOT NULL DEFAULT '{}',"
                " model TEXT, attempts INTEGER NOT NULL DEFAULT 0)"
            )

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "FactoryStore":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # ------------------------------------------------------------ groups
    def groups(self) -> list[Group]:
        return [_group(row) for row in self.conn.execute("SELECT * FROM groups ORDER BY id")]

    def group(self, group_id: int) -> Group | None:
        row = self.conn.execute("SELECT * FROM groups WHERE id = ?", (group_id,)).fetchone()
        return _group(row) if row is not None else None

    def refresh(self, found: Sequence[FoundGroup], *, now: float | None = None) -> list[Group]:
        """Keep the store in step with what the detector found now.

        A found group takes the number of the open group it shares most ids with (at least
        ``SAME_GROUP`` of either); otherwise it is new. An open group found no more is removed
        unless a proposal was written for it (that stays, as the proposal's provenance). A closed
        or dismissed group is never reopened by a new look: its requests stay its own.
        """
        now = time.time() if now is None else now
        existing = self.groups()
        settled = {tid for g in existing if g.status in {CLOSED, DISMISSED} for tid in g.trace_ids}
        claimed: set[int] = set()
        with db.transaction(self.conn):
            for item in found:
                ids = tuple(t for t in item.trace_ids if t not in settled)
                if not ids:
                    continue
                match = _best_match(ids, [g for g in existing if g.status in {OPEN, PROPOSED}
                                          and g.id not in claimed])  # fmt: skip
                values = (
                    json.dumps(list(ids)), item.conversations, json.dumps(list(item.keywords)),
                    item.suggested, item.closest, item.closest_score, int(item.near_miss),
                )  # fmt: skip
                if match is None:
                    self.conn.execute(
                        "INSERT INTO groups(created_at, updated_at, trace_ids, conversations,"
                        " keywords, suggested, closest, closest_score, near_miss, status)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (now, now, *values, OPEN),
                    )
                else:
                    claimed.add(match.id)
                    self.conn.execute(
                        "UPDATE groups SET updated_at = ?, trace_ids = ?, conversations = ?,"
                        " keywords = ?, suggested = ?, closest = ?, closest_score = ?,"
                        " near_miss = ? WHERE id = ?",
                        (now, *values, match.id),
                    )
            for group in existing:
                gone = group.status == OPEN and group.id not in claimed
                if gone and not self.proposals(group.id):
                    self.conn.execute("DELETE FROM groups WHERE id = ?", (group.id,))
        return self.groups()

    def set_status(self, group_id: int, status: str, *, closed_by: str | None = None) -> None:
        with db.transaction(self.conn):
            self.conn.execute(
                "UPDATE groups SET status = ?, closed_by = ?, closed_at = ? WHERE id = ?",
                (status, closed_by, time.time() if status == CLOSED else None, group_id),
            )

    # ------------------------------------------------------------ proposals
    def add_proposal(self, group_id: int, folder: Path, *, trace_id: str | None) -> Proposal:
        with db.transaction(self.conn):
            cursor = self.conn.execute(
                "INSERT INTO proposals(group_id, created_at, trace_id, status, folder)"
                " VALUES (?, ?, ?, ?, ?)",
                (group_id, time.time(), trace_id, WRITTEN, str(folder)),
            )
        return self.proposal(int(cursor.lastrowid))  # type: ignore[return-value]

    def proposal(self, proposal_id: int) -> Proposal | None:
        row = self.conn.execute("SELECT * FROM proposals WHERE id = ?", (proposal_id,)).fetchone()
        return _proposal(row) if row is not None else None

    def proposals(self, group_id: int | None = None) -> list[Proposal]:
        if group_id is None:
            rows = self.conn.execute("SELECT * FROM proposals ORDER BY id")
        else:
            rows = self.conn.execute(
                "SELECT * FROM proposals WHERE group_id = ? ORDER BY id", (group_id,)
            )
        return [_proposal(row) for row in rows]

    def update_proposal(self, proposal_id: int, **fields: Any) -> Proposal:
        allowed = {"capability_id", "status", "reason", "report", "hashes", "model", "attempts",
                   "folder"}  # fmt: skip
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"not a proposal field: {sorted(unknown)}")
        encoded = {
            name: json.dumps(value) if name in {"report", "hashes"} else value
            for name, value in fields.items()
        }
        assignments = ", ".join(f"{name} = ?" for name in encoded)
        with db.transaction(self.conn):
            self.conn.execute(
                f"UPDATE proposals SET {assignments} WHERE id = ?",  # noqa: S608 - names checked
                [*encoded.values(), proposal_id],
            )
        return self.proposal(proposal_id)  # type: ignore[return-value]

    # ------------------------------------------------------------ forgetting
    def forget_traces(self, trace_ids: Iterable[str]) -> tuple[int, list[str]]:
        """Remove every group holding one of ``trace_ids`` and its unapproved proposals.
        (groups removed, the proposals' folders for the caller to send to the Recycle Bin)."""
        wanted = set(trace_ids)
        folders: list[str] = []
        removed = 0
        with db.transaction(self.conn):
            for group in self.groups():
                if not wanted & set(group.trace_ids):
                    continue
                for proposal in self.proposals(group.id):
                    if proposal.status != APPROVED:
                        folders.append(proposal.folder)
                        self.conn.execute("DELETE FROM proposals WHERE id = ?", (proposal.id,))
                self.conn.execute("DELETE FROM groups WHERE id = ?", (group.id,))
                removed += 1
        return removed, folders

    def forget_proposals(self, proposal_ids: Iterable[int]) -> list[str]:
        """Remove proposals made by forgotten requests (not approved ones). Their folders."""
        folders: list[str] = []
        with db.transaction(self.conn):
            for proposal_id in proposal_ids:
                proposal = self.proposal(int(proposal_id))
                if proposal is None or proposal.status == APPROVED:
                    continue
                folders.append(proposal.folder)
                self.conn.execute("DELETE FROM proposals WHERE id = ?", (proposal.id,))
                if not self.proposals(proposal.group_id):
                    self.conn.execute(
                        "UPDATE groups SET status = ? WHERE id = ? AND status = ?",
                        (OPEN, proposal.group_id, PROPOSED),
                    )
        return folders


def open_if_any(*, key: Any = None) -> FactoryStore | None:
    path = default_path()
    if not path.is_file():
        return None
    return FactoryStore(path, key=key)


def proposal_ids_in(outputs: Iterable[str | None]) -> list[int]:
    """The proposals named in requests' results (``vesper factory propose`` writes its own)."""
    found: list[int] = []
    for output in outputs:
        if not output:
            continue
        try:
            data = json.loads(output)
        except ValueError:
            continue
        if isinstance(data, dict) and isinstance(data.get("proposal_id"), int):
            found.append(data["proposal_id"])
    return found


def _best_match(ids: tuple[str, ...], candidates: Sequence[Group]) -> Group | None:
    best, best_share = None, 0.0
    for group in candidates:
        shared = len(set(ids) & set(group.trace_ids))
        share = max(shared / len(ids), shared / max(len(group.trace_ids), 1))
        if share >= SAME_GROUP and share > best_share:
            best, best_share = group, share
    return best


def _group(row: Any) -> Group:
    return Group(
        id=row["id"], created_at=row["created_at"], updated_at=row["updated_at"],
        trace_ids=tuple(json.loads(row["trace_ids"])), conversations=row["conversations"],
        keywords=tuple(json.loads(row["keywords"])), suggested=row["suggested"],
        closest=row["closest"], closest_score=row["closest_score"],
        near_miss=bool(row["near_miss"]), status=row["status"], closed_by=row["closed_by"],
        closed_at=row["closed_at"],
    )  # fmt: skip


def _proposal(row: Any) -> Proposal:
    return Proposal(
        id=row["id"], group_id=row["group_id"], created_at=row["created_at"],
        trace_id=row["trace_id"], capability_id=row["capability_id"], status=row["status"],
        reason=row["reason"], folder=row["folder"], report=json.loads(row["report"] or "{}"),
        hashes=json.loads(row["hashes"] or "{}"), model=row["model"],
        attempts=row["attempts"],
    )  # fmt: skip
