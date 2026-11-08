"""The owner's learning: goals, materials, practice, answers and corrections (W16).

``data/learning/learning.sqlite``, encrypted with the trace store's key whenever the trace store
is. Learning history (what was asked, what the owner answered, how it was marked) is personal: it
is read on this machine only, by rules (``core/progress.py``), and **never put in a prompt for a
hosted model**. Tables:

- ``goals``: a topic, its track (``core/practice.TRACKS``), the level, the minutes a week, how
  often to check in, a linked repeating commitment (W07) once scheduled.
- ``materials`` and ``excerpts``: what the owner chose to learn from (their files, a paper),
  each excerpt with its sensitivity and whether it may leave this machine.
- ``items``: every question asked, with how its answer is checked and where it came from.
- ``attempts``: every answer, its verdict, the feedback given, and the owner's correction (kept
  beside the original, never over it).
- ``proposals``: pace and level changes the rules suggested, open until the owner decides.

Every row names the request that made it (``source_trace``): ``vesper forget`` and ``vesper
purge`` of that request remove what it made (``safety/derived.py``), and a removed goal takes its
whole history. ``vesper learn delete N`` removes a goal and everything under it.
"""

import json
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.memory import sqlite as db

VERDICTS = frozenset({"correct", "partial", "incorrect", "unchecked"})
CORRECTIONS = frozenset({"correct", "partial", "incorrect"})
MAX_GOALS = 50
MAX_ANSWER = 20_000


class LearningError(ValueError):
    """Something the store will not do, in words to show."""


def default_dir() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "learning"


def default_path() -> Path:
    return default_dir() / "learning.sqlite"


def store_key() -> Any:
    from vesper.memory import reminders

    return reminders.store_key()


def _normal(topic: str) -> str:
    return " ".join(re.sub(r"[^\w+#]+", " ", topic.lower()).split())


@dataclass(frozen=True, slots=True)
class Goal:
    id: int
    topic: str
    track: str
    level: str
    minutes_week: int
    checkpoint_weeks: int
    state: str
    created_at: float
    series_id: int | None
    sensitivity: str
    source_trace: str


@dataclass(frozen=True, slots=True)
class Material:
    id: int
    goal_id: int
    kind: str
    ref: str
    title: str
    excerpts: int


@dataclass(frozen=True, slots=True)
class StoredItem:
    id: int
    goal_id: int
    track: str
    level: str
    skill: str
    prompt: str
    answer: dict[str, Any]
    solution: str
    origin: str
    key: str
    citations: list[dict[str, Any]]
    seed: int
    created_at: float

    def as_practice(self) -> Any:
        from vesper.core.practice import Item

        return Item(self.track, self.level, self.skill, self.prompt, self.answer, self.solution,
                    self.origin, self.key, list(self.citations))  # fmt: skip


@dataclass(frozen=True, slots=True)
class Attempt:
    id: int
    item_id: int
    goal_id: int
    answer: str
    verdict: str
    feedback: str
    checker: str
    at: float
    corrected: str
    corrected_why: str
    corrected_at: float
    skill: str

    @property
    def effective(self) -> str:
        return self.corrected or self.verdict


@dataclass(frozen=True, slots=True)
class StoredProposal:
    id: int
    goal_id: int
    kind: str
    reason: str
    evidence: list[int]
    level: str
    minutes_week: int
    state: str
    created_at: float


_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS goals (id INTEGER PRIMARY KEY AUTOINCREMENT, topic TEXT NOT NULL,"
    " normal TEXT NOT NULL, track TEXT NOT NULL, level TEXT NOT NULL, minutes_week INTEGER NOT"
    " NULL, checkpoint_weeks INTEGER NOT NULL DEFAULT 2, state TEXT NOT NULL DEFAULT 'active',"
    " created_at REAL NOT NULL, series_id INTEGER, sensitivity TEXT NOT NULL DEFAULT 'NORMAL',"
    " source_trace TEXT NOT NULL DEFAULT '')",
    "CREATE TABLE IF NOT EXISTS materials (id INTEGER PRIMARY KEY AUTOINCREMENT, goal_id INTEGER"
    " NOT NULL, kind TEXT NOT NULL, ref TEXT NOT NULL, title TEXT NOT NULL, created_at REAL NOT"
    " NULL, source_trace TEXT NOT NULL DEFAULT '')",
    "CREATE TABLE IF NOT EXISTS excerpts (id INTEGER PRIMARY KEY AUTOINCREMENT, material_id"
    " INTEGER NOT NULL, goal_id INTEGER NOT NULL, section TEXT NOT NULL, text TEXT NOT NULL,"
    " sensitivity TEXT NOT NULL, local_only INTEGER NOT NULL DEFAULT 1)",
    "CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY AUTOINCREMENT, goal_id INTEGER NOT"
    " NULL, track TEXT NOT NULL, level TEXT NOT NULL, skill TEXT NOT NULL, prompt TEXT NOT NULL,"
    " answer_json TEXT NOT NULL, solution TEXT NOT NULL, origin TEXT NOT NULL, key TEXT NOT"
    " NULL, citations_json TEXT NOT NULL DEFAULT '[]', seed INTEGER NOT NULL DEFAULT 0,"
    " created_at REAL NOT NULL, source_trace TEXT NOT NULL DEFAULT '')",
    "CREATE TABLE IF NOT EXISTS attempts (id INTEGER PRIMARY KEY AUTOINCREMENT, item_id INTEGER"
    " NOT NULL, goal_id INTEGER NOT NULL, answer TEXT NOT NULL, verdict TEXT NOT NULL, feedback"
    " TEXT NOT NULL, checker TEXT NOT NULL, detail_json TEXT NOT NULL DEFAULT '{}', at REAL NOT"
    " NULL, corrected TEXT NOT NULL DEFAULT '', corrected_why TEXT NOT NULL DEFAULT '',"
    " corrected_at REAL NOT NULL DEFAULT 0, source_trace TEXT NOT NULL DEFAULT '')",
    "CREATE TABLE IF NOT EXISTS proposals (id INTEGER PRIMARY KEY AUTOINCREMENT, goal_id INTEGER"
    " NOT NULL, kind TEXT NOT NULL, reason TEXT NOT NULL, evidence_json TEXT NOT NULL, level TEXT"
    " NOT NULL DEFAULT '', minutes_week INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL DEFAULT"
    " 'proposed', created_at REAL NOT NULL, decided_at REAL NOT NULL DEFAULT 0)",
)

_ITEM = ("id, goal_id, track, level, skill, prompt, answer_json, solution, origin, key, "
         "citations_json, seed, created_at")  # fmt: skip
_ATTEMPT = ("a.id, a.item_id, a.goal_id, a.answer, a.verdict, a.feedback, a.checker, a.at, "
            "a.corrected, a.corrected_why, a.corrected_at, i.skill")  # fmt: skip


class LearningStore:
    def __init__(self, path: Path | str | None = None, *, key: Any = None) -> None:
        self.path = Path(path) if path is not None else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = db.connect(self.path, key)
        with db.transaction(self.conn):
            for statement in _SCHEMA:
                self.conn.execute(statement)

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "LearningStore":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # -------------------------------------------------------- goals
    def _goal(self, row: Any) -> Goal:
        (number, topic, track, level, minutes, weeks, state, created, series, level_s,
         trace) = tuple(row)  # fmt: skip
        return Goal(number, topic, track, level, minutes, weeks, state, created, series, level_s,
                    trace)  # fmt: skip

    _GOAL = ("id, topic, track, level, minutes_week, checkpoint_weeks, state, created_at, "
             "series_id, sensitivity, source_trace")  # fmt: skip

    def add_goal(
        self, topic: str, track: str, level: str, minutes_week: int, *,
        checkpoint_weeks: int = 2, sensitivity: str = "NORMAL", source_trace: str = "",
        now: float | None = None,
    ) -> tuple[Goal, bool]:  # fmt: skip
        normal = _normal(topic)
        if not normal:
            raise LearningError("say what to learn")
        with db.transaction(self.conn):
            row = self.conn.execute(
                f"SELECT {self._GOAL} FROM goals WHERE normal=? AND state='active'",  # noqa: S608 - fixed table and column names
                (normal,),
            ).fetchone()
            if row:
                return self._goal(row), False
            if self.conn.execute("SELECT count(*) FROM goals WHERE state='active'").fetchone()[0] \
                    >= MAX_GOALS:  # fmt: skip
                raise LearningError(f"{MAX_GOALS} learning goals are kept at once")
            cursor = self.conn.execute(
                "INSERT INTO goals (topic, normal, track, level, minutes_week, checkpoint_weeks,"
                " created_at, sensitivity, source_trace) VALUES (?,?,?,?,?,?,?,?,?)",
                (topic.strip(), normal, track, level, int(minutes_week), int(checkpoint_weeks),
                 time.time() if now is None else now, sensitivity, source_trace),
            )  # fmt: skip
        return self.goal(int(cursor.lastrowid)), True  # type: ignore[return-value]

    def goal(self, goal_id: int) -> Goal | None:
        row = self.conn.execute(
            f"SELECT {self._GOAL} FROM goals WHERE id=?",  # noqa: S608 - fixed table and column names
            (goal_id,),
        ).fetchone()
        return self._goal(row) if row else None

    def goals(self, *, active_only: bool = True) -> list[Goal]:
        where = " WHERE state='active'" if active_only else ""
        rows = self.conn.execute(f"SELECT {self._GOAL} FROM goals{where} ORDER BY id").fetchall()  # noqa: S608 - fixed table and column names
        return [self._goal(r) for r in rows]

    def find_goals(self, words: str) -> list[Goal]:
        """Goals whose topic the words name: every word of the topic present, in order."""
        said = f" {_normal(words)} "
        return [g for g in self.goals() if f" {_normal(g.topic)} " in said]

    def set_goal(self, goal_id: int, **fields: Any) -> Goal:
        allowed = {"level", "minutes_week", "series_id", "state", "checkpoint_weeks"}
        if not fields or set(fields) - allowed:
            raise LearningError("not a goal field")
        sets = ", ".join(f"{name}=?" for name in fields)
        with db.transaction(self.conn):
            self.conn.execute(f"UPDATE goals SET {sets} WHERE id=?",  # noqa: S608 - fixed table and column names
                              (*fields.values(), goal_id))  # fmt: skip
        found = self.goal(goal_id)
        if found is None:
            raise LearningError(f"there is no learning goal {goal_id}")
        return found

    # -------------------------------------------------------- materials
    def add_material(self, goal_id: int, kind: str, ref: str, title: str,
                     excerpts: Iterable[tuple[str, str, str, bool]], *,
                     source_trace: str = "") -> Material:  # fmt: skip
        rows = list(excerpts)
        with db.transaction(self.conn):
            cursor = self.conn.execute(
                "INSERT INTO materials (goal_id, kind, ref, title, created_at, source_trace)"
                " VALUES (?,?,?,?,?,?)", (goal_id, kind, ref, title, time.time(), source_trace),
            )  # fmt: skip
            number = int(cursor.lastrowid)
            self.conn.executemany(
                "INSERT INTO excerpts (material_id, goal_id, section, text, sensitivity,"
                " local_only) VALUES (?,?,?,?,?,?)",
                [(number, goal_id, section, text, level, int(bool(local)))
                 for section, text, level, local in rows],
            )  # fmt: skip
        return Material(number, goal_id, kind, ref, title, len(rows))

    def materials(self, goal_id: int) -> list[Material]:
        rows = self.conn.execute(
            "SELECT m.id, m.goal_id, m.kind, m.ref, m.title, count(e.id) FROM materials m"
            " LEFT JOIN excerpts e ON e.material_id = m.id WHERE m.goal_id=? GROUP BY m.id"
            " ORDER BY m.id", (goal_id,),
        ).fetchall()  # fmt: skip
        return [Material(*tuple(r)) for r in rows]

    def excerpts(self, goal_id: int) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT e.id, e.material_id, m.title, e.section, e.text, e.sensitivity, e.local_only"
            " FROM excerpts e JOIN materials m ON m.id = e.material_id WHERE e.goal_id=?"
            " ORDER BY e.id", (goal_id,),
        ).fetchall()  # fmt: skip
        out = []
        for number, material, title, section, text, level, local in rows:
            out.append({"id": number, "material_id": material,
                        "title": f"{title} > {section}" if section else title, "text": text,
                        "sensitivity": level,
                        "may_leave": level == "NORMAL" and not local})  # fmt: skip
        return out

    # -------------------------------------------------------- items and attempts
    def add_item(self, goal_id: int, item: Any, *, seed: int, source_trace: str = "") -> int:
        with db.transaction(self.conn):
            cursor = self.conn.execute(
                "INSERT INTO items (goal_id, track, level, skill, prompt, answer_json, solution,"
                " origin, key, citations_json, seed, created_at, source_trace)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (goal_id, item.track, item.level, item.skill, item.prompt,
                 json.dumps(item.answer, ensure_ascii=False), item.solution, item.origin,
                 item.key, json.dumps(item.citations, ensure_ascii=False), seed, time.time(),
                 source_trace),
            )  # fmt: skip
        return int(cursor.lastrowid)

    def _item(self, row: Any) -> StoredItem:
        values = list(row)
        values[6] = json.loads(values[6])
        values[10] = json.loads(values[10])
        return StoredItem(*values)

    def item(self, item_id: int) -> StoredItem | None:
        row = self.conn.execute(
            f"SELECT {_ITEM} FROM items WHERE id=?",  # noqa: S608 - fixed table and column names
            (item_id,),
        ).fetchone()
        return self._item(row) if row else None

    def items(self, goal_id: int) -> list[StoredItem]:
        rows = self.conn.execute(
            f"SELECT {_ITEM} FROM items WHERE goal_id=? ORDER BY id",  # noqa: S608 - fixed table and column names
            (goal_id,),
        ).fetchall()
        return [self._item(r) for r in rows]

    def open_item(self, goal_id: int | None = None) -> StoredItem | None:
        """The newest question not yet answered (of one goal, or of any)."""
        where = "AND goal_id=?" if goal_id is not None else ""
        args = (goal_id,) if goal_id is not None else ()
        row = self.conn.execute(
            f"SELECT {_ITEM} FROM items WHERE id NOT IN (SELECT item_id FROM attempts) {where}"  # noqa: S608 - fixed table and column names
            " ORDER BY id DESC LIMIT 1", args,
        ).fetchone()  # fmt: skip
        return self._item(row) if row else None

    def add_attempt(self, item_id: int, answer: str, verdict: Any, *,
                    source_trace: str = "", now: float | None = None) -> int:  # fmt: skip
        found = self.item(item_id)
        if found is None:
            raise LearningError(f"there is no question {item_id}")
        if verdict.verdict not in VERDICTS:
            raise LearningError(f"{verdict.verdict!r} is not a verdict")
        with db.transaction(self.conn):
            cursor = self.conn.execute(
                "INSERT INTO attempts (item_id, goal_id, answer, verdict, feedback, checker,"
                " detail_json, at, source_trace) VALUES (?,?,?,?,?,?,?,?,?)",
                (item_id, found.goal_id, answer[:MAX_ANSWER], verdict.verdict, verdict.feedback,
                 verdict.checker, json.dumps(verdict.detail), time.time() if now is None else now,
                 source_trace),
            )  # fmt: skip
        return int(cursor.lastrowid)

    def attempt(self, attempt_id: int) -> Attempt | None:
        row = self.conn.execute(
            f"SELECT {_ATTEMPT} FROM attempts a JOIN items i ON i.id = a.item_id WHERE a.id=?",  # noqa: S608 - fixed table and column names
            (attempt_id,),
        ).fetchone()
        return Attempt(*tuple(row)) if row else None

    def attempts(self, goal_id: int | None = None) -> list[Attempt]:
        where = "WHERE a.goal_id=?" if goal_id is not None else ""
        args = (goal_id,) if goal_id is not None else ()
        rows = self.conn.execute(
            f"SELECT {_ATTEMPT} FROM attempts a JOIN items i ON i.id = a.item_id {where}"  # noqa: S608 - fixed table and column names
            " ORDER BY a.at, a.id", args,
        ).fetchall()  # fmt: skip
        return [Attempt(*tuple(r)) for r in rows]

    def evidence(self, goal_id: int) -> list[Any]:
        from vesper.core.progress import Evidence

        return [Evidence(a.id, a.item_id, a.skill, a.verdict, a.corrected, a.at)
                for a in self.attempts(goal_id)]  # fmt: skip

    def last_practice(self, goal_id: int) -> float | None:
        value = self.conn.execute("SELECT max(at) FROM attempts WHERE goal_id=?",
                                  (goal_id,)).fetchone()[0]  # fmt: skip
        return float(value) if value is not None else None

    def correct(self, attempt_id: int, verdict: str, why: str) -> Attempt:
        """The owner's verdict beside the checker's, kept with their reason."""
        if verdict not in CORRECTIONS:
            raise LearningError("a correction says right, partly right or wrong")
        if self.attempt(attempt_id) is None:
            raise LearningError(f"there is no attempt {attempt_id}")
        with db.transaction(self.conn):
            self.conn.execute(
                "UPDATE attempts SET corrected=?, corrected_why=?, corrected_at=? WHERE id=?",
                (verdict, why.strip()[:500], time.time(), attempt_id),
            )
        return self.attempt(attempt_id)  # type: ignore[return-value]

    def recheck(self, attempt_id: int, verdict: Any) -> Attempt:
        """An unchecked answer, checked now (the sandbox is back): the checker's own verdict."""
        found = self.attempt(attempt_id)
        if found is None:
            raise LearningError(f"there is no attempt {attempt_id}")
        if found.verdict != "unchecked":
            raise LearningError(f"attempt {attempt_id} was already checked: {found.verdict}")
        with db.transaction(self.conn):
            self.conn.execute(
                "UPDATE attempts SET verdict=?, feedback=?, checker=?, detail_json=? WHERE id=?",
                (verdict.verdict, verdict.feedback, verdict.checker, json.dumps(verdict.detail),
                 attempt_id),
            )  # fmt: skip
        return self.attempt(attempt_id)  # type: ignore[return-value]

    # -------------------------------------------------------- proposals
    _PROPOSAL = ("id, goal_id, kind, reason, evidence_json, level, minutes_week, state, "
                 "created_at")  # fmt: skip

    def _proposal(self, row: Any) -> StoredProposal:
        values = list(row)
        values[4] = json.loads(values[4])
        return StoredProposal(*values)

    def add_proposal(self, goal_id: int, proposal: Any) -> int:
        """One open proposal per goal and kind: the same suggestion again is the one kept."""
        with db.transaction(self.conn):
            row = self.conn.execute(
                "SELECT id FROM proposals WHERE goal_id=? AND kind=? AND state='proposed'",
                (goal_id, proposal.kind),
            ).fetchone()
            if row:
                return int(row[0])
            cursor = self.conn.execute(
                "INSERT INTO proposals (goal_id, kind, reason, evidence_json, level, minutes_week,"
                " created_at) VALUES (?,?,?,?,?,?,?)",
                (goal_id, proposal.kind, proposal.reason, json.dumps(proposal.evidence),
                 proposal.level, proposal.minutes_week, time.time()),
            )  # fmt: skip
        return int(cursor.lastrowid)

    def proposal(self, proposal_id: int) -> StoredProposal | None:
        row = self.conn.execute(
            f"SELECT {self._PROPOSAL} FROM proposals WHERE id=?",  # noqa: S608 - fixed table and column names
            (proposal_id,),
        ).fetchone()
        return self._proposal(row) if row else None

    def proposals(self, goal_id: int | None = None, *, state: str = "proposed") -> list[
            StoredProposal]:  # fmt: skip
        where, args = "WHERE state=?", [state]
        if goal_id is not None:
            where += " AND goal_id=?"
            args.append(goal_id)
        rows = self.conn.execute(
            f"SELECT {self._PROPOSAL} FROM proposals {where} ORDER BY id",  # noqa: S608 - fixed table and column names
            args,
        ).fetchall()
        return [self._proposal(r) for r in rows]

    def decide(self, proposal_id: int, *, accept: bool) -> StoredProposal:
        found = self.proposal(proposal_id)
        if found is None:
            raise LearningError(f"there is no learning change {proposal_id}")
        if found.state != "proposed":
            raise LearningError(f"learning change {proposal_id} was already {found.state}")
        with db.transaction(self.conn):
            self.conn.execute(
                "UPDATE proposals SET state=?, decided_at=? WHERE id=?",
                ("accepted" if accept else "declined", time.time(), proposal_id),
            )
        return self.proposal(proposal_id)  # type: ignore[return-value]

    # -------------------------------------------------------- deleting
    def _delete_goals(self, goal_ids: list[int]) -> dict[str, int]:
        counts = {"goals": 0, "items": 0, "attempts": 0, "materials": 0, "proposals": 0}
        if not goal_ids:
            return counts
        marks = ",".join("?" for _ in goal_ids)
        for table in ("attempts", "items", "proposals"):
            counts[table] = self.conn.execute(
                f"DELETE FROM {table} WHERE goal_id IN ({marks})",  # noqa: S608 - fixed table and column names
                goal_ids,
            ).rowcount
        self.conn.execute(f"DELETE FROM excerpts WHERE goal_id IN ({marks})", goal_ids)  # noqa: S608 - fixed table and column names
        counts["materials"] = self.conn.execute(
            f"DELETE FROM materials WHERE goal_id IN ({marks})",  # noqa: S608 - fixed table and column names
            goal_ids,
        ).rowcount
        counts["goals"] = self.conn.execute(
            f"DELETE FROM goals WHERE id IN ({marks})",  # noqa: S608 - fixed table and column names
            goal_ids,
        ).rowcount
        return counts

    def delete_goal(self, goal_id: int) -> dict[str, int]:
        if self.goal(goal_id) is None:
            raise LearningError(f"there is no learning goal {goal_id}")
        with db.transaction(self.conn):
            return self._delete_goals([goal_id])

    def forget_traces(self, trace_ids: Iterable[str]) -> int:
        """Remove what these requests made: a goal with all of its history, else the items,
        attempts and materials they made. Returns how many rows went."""
        ids = sorted({t for t in trace_ids if t})
        if not ids:
            return 0
        marks = ",".join("?" for _ in ids)
        removed = 0
        with db.transaction(self.conn):
            query = f"SELECT id FROM goals WHERE source_trace IN ({marks})"  # noqa: S608 - fixed table and column names
            goal_ids = [r[0] for r in self.conn.execute(query, ids).fetchall()]
            removed += sum(self._delete_goals(goal_ids).values())
            removed += self.conn.execute(
                f"DELETE FROM attempts WHERE source_trace IN ({marks})",  # noqa: S608 - fixed table and column names
                ids,
            ).rowcount
            query = f"SELECT id FROM items WHERE source_trace IN ({marks})"  # noqa: S608 - fixed table and column names
            items = [r[0] for r in self.conn.execute(query, ids).fetchall()]
            if items:
                item_marks = ",".join("?" for _ in items)
                removed += self.conn.execute(
                    f"DELETE FROM attempts WHERE item_id IN ({item_marks})",  # noqa: S608 - fixed table and column names
                    items,
                ).rowcount
                removed += self.conn.execute(
                    f"DELETE FROM items WHERE id IN ({item_marks})",  # noqa: S608 - fixed table and column names
                    items,
                ).rowcount
            query = f"SELECT id FROM materials WHERE source_trace IN ({marks})"  # noqa: S608 - fixed table and column names
            materials = [r[0] for r in self.conn.execute(query, ids).fetchall()]
            if materials:
                material_marks = ",".join("?" for _ in materials)
                self.conn.execute(f"DELETE FROM excerpts WHERE material_id IN ({material_marks})",  # noqa: S608 - fixed table and column names
                                  materials)  # fmt: skip
                removed += self.conn.execute(
                    f"DELETE FROM materials WHERE id IN ({material_marks})",  # noqa: S608 - fixed table and column names
                    materials,
                ).rowcount
        return removed

    def trace_ids(self) -> set[str]:
        found: set[str] = set()
        for table in ("goals", "materials", "items", "attempts"):
            found.update(
                r[0]
                for r in self.conn.execute(
                    f"SELECT source_trace FROM {table} WHERE source_trace != ''"  # noqa: S608 - fixed table and column names
                ).fetchall()
            )
        return found
