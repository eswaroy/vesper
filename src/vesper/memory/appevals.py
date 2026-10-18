"""The owner's eval runs and each case's answer (2026-10-17, feature 5 of the engineer features;
documents/engineer-features.md section 5).

``data/evals/evals.sqlite``, encrypted with the trace store's key whenever the trace store is: the
answers are the owner's apps' outputs, and the cases may be private.

- **runs**: one per eval set and model per ``vesper evals run``: what was run (the file, its
  hash, the model), when, the counts, the latency, the project's commit, and the trace row of
  the command;
- **results**: each case's verdict, the rules it failed (their own words), the answer, why it was
  not sent or not answered, the judge's verdict.

Written only by ``vesper evals run``; read by ``vesper evals`` and ``evals.results``. ``vesper
forget`` of the command's trace row removes its runs (``eval_run_ids`` in its result).
"""

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.memory import sqlite as db

FILENAME = "evals.sqlite"
KEEP_RUNS = 500  # the oldest runs past this are dropped when a run is added


def default_dir() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "evals"


def default_path() -> Path:
    return default_dir() / FILENAME


@dataclass(frozen=True, slots=True)
class Run:
    id: int
    name: str
    path: str
    sha256: str
    target: str
    model: str
    started_at: float
    cases: int
    passed: int
    failed: int
    not_sent: int
    errors: int
    judged: int
    judged_passed: int
    p50_ms: float | None
    p95_ms: float | None
    commit: str | None
    trace_id: str


@dataclass(frozen=True, slots=True)
class Result:
    case: str
    passed: bool
    failures: list[tuple[str, str]]
    output: str
    not_sent: str
    error: str
    latency_ms: float
    judge: str
    judge_reason: str

    @property
    def scored(self) -> bool:
        return not self.not_sent and not self.error


class EvalStore:
    def __init__(self, path: Path | str | None = None, *, key: Any = None) -> None:
        self.path = Path(path) if path is not None else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = db.connect(self.path, key)
        with db.transaction(self.conn):
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY, name TEXT NOT NULL,"
                " normal TEXT NOT NULL, path TEXT NOT NULL, sha256 TEXT NOT NULL,"
                " target TEXT NOT NULL, model TEXT NOT NULL, started_at REAL NOT NULL,"
                " cases INTEGER NOT NULL, passed INTEGER NOT NULL, failed INTEGER NOT NULL,"
                " not_sent INTEGER NOT NULL, errors INTEGER NOT NULL, judged INTEGER NOT NULL,"
                " judged_passed INTEGER NOT NULL, p50_ms REAL, p95_ms REAL, commit_id TEXT,"
                " trace_id TEXT NOT NULL DEFAULT '')"
            )
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS results (run_id INTEGER NOT NULL, case_id TEXT"
                " NOT NULL, passed INTEGER NOT NULL, failures TEXT NOT NULL, output TEXT NOT"
                " NULL, not_sent TEXT NOT NULL, error TEXT NOT NULL, latency_ms REAL NOT NULL,"
                " judge TEXT NOT NULL, judge_reason TEXT NOT NULL, PRIMARY KEY (run_id, case_id))"
            )

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "EvalStore":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # ------------------------------------------------------------ writing a run
    def add(self, *, name: str, path: str, sha256: str, target: str, model: str,
            started_at: float, summary: Any, commit: str | None, trace_id: str,
            results: Iterable[Mapping[str, Any]]) -> int:  # fmt: skip
        with db.transaction(self.conn):
            cursor = self.conn.execute(
                "INSERT INTO runs(name, normal, path, sha256, target, model, started_at, cases,"
                " passed, failed, not_sent, errors, judged, judged_passed, p50_ms, p95_ms,"
                " commit_id, trace_id)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (name, name.casefold(), path, sha256, target, model, started_at, summary.cases,
                 summary.passed, len(summary.failed), summary.not_sent, summary.errors,
                 summary.judged, summary.judged_passed, summary.p50_ms, summary.p95_ms, commit,
                 trace_id),
            )  # fmt: skip
            run_id = int(cursor.lastrowid)
            for row in results:
                self.conn.execute(
                    "INSERT INTO results(run_id, case_id, passed, failures, output, not_sent,"
                    " error, latency_ms, judge, judge_reason)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (run_id, row["case"], int(bool(row["passed"])), json.dumps(row["failures"]),
                     row["output"], row["not_sent"], row["error"], float(row["latency_ms"]),
                     row["judge"], row["judge_reason"]),
                )  # fmt: skip
            old = [r["id"] for r in self.conn.execute(
                "SELECT id FROM runs ORDER BY started_at DESC, id DESC LIMIT -1 OFFSET ?",
                (KEEP_RUNS,))]  # fmt: skip
            self._delete(old)
        return run_id

    # ------------------------------------------------------------ reading
    def get(self, run_id: int) -> Run | None:
        row = self.conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        return _run(row) if row is not None else None

    def latest(self, *, name: str | None = None, target: str | None = None) -> Run | None:
        clauses, args = [], []
        if name:
            clauses.append("normal = ?")
            args.append(name.casefold())
        if target:
            clauses.append("target = ?")
            args.append(target)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        query = f"SELECT * FROM runs {where} ORDER BY started_at DESC, id DESC LIMIT 1"  # noqa: S608 - fixed clauses, values bound
        row = self.conn.execute(query, args).fetchone()
        return _run(row) if row is not None else None

    def previous(self, run: Run) -> Run | None:
        """The run before ``run`` of the same eval set on the same model."""
        row = self.conn.execute(
            "SELECT * FROM runs WHERE normal = ? AND target = ? AND (started_at < ? OR"
            " (started_at = ? AND id < ?)) ORDER BY started_at DESC, id DESC LIMIT 1",
            (run.name.casefold(), run.target, run.started_at, run.started_at, run.id),
        ).fetchone()
        return _run(row) if row is not None else None

    def results(self, run_id: int) -> list[Result]:
        rows = self.conn.execute(
            "SELECT * FROM results WHERE run_id = ? ORDER BY rowid", (run_id,)
        ).fetchall()
        return [_result(r) for r in rows]

    def passed_by_case(self, run_id: int) -> dict[str, bool]:
        """Each scored case's verdict (for comparing the next run with this one)."""
        return {r.case: r.passed for r in self.results(run_id) if r.scored}

    def runs(self, limit: int = 50) -> list[Run]:
        rows = self.conn.execute(
            "SELECT * FROM runs ORDER BY started_at DESC, id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [_run(r) for r in rows]

    def names(self) -> list[str]:
        return [r["name"] for r in self.conn.execute(
            "SELECT name FROM runs GROUP BY normal ORDER BY MAX(started_at) DESC")]  # fmt: skip

    # ------------------------------------------------------------ forget
    def remove(self, ids: Iterable[int]) -> int:
        with db.transaction(self.conn):
            return self._delete(list(ids))

    def _delete(self, ids: list[int]) -> int:
        removed = 0
        for run_id in ids:
            self.conn.execute("DELETE FROM results WHERE run_id = ?", (run_id,))
            removed += self.conn.execute("DELETE FROM runs WHERE id = ?", (run_id,)).rowcount
        return removed


def _run(row: Any) -> Run:
    return Run(row["id"], row["name"], row["path"], row["sha256"], row["target"], row["model"],
               row["started_at"], row["cases"], row["passed"], row["failed"], row["not_sent"],
               row["errors"], row["judged"], row["judged_passed"], row["p50_ms"], row["p95_ms"],
               row["commit_id"], row["trace_id"])  # fmt: skip


def _result(row: Any) -> Result:
    failures = [(str(a), str(b)) for a, b in json.loads(row["failures"] or "[]")]
    return Result(row["case_id"], bool(row["passed"]), failures, row["output"], row["not_sent"],
                  row["error"], row["latency_ms"], row["judge"], row["judge_reason"])  # fmt: skip


def store_key() -> Any:
    from vesper.memory import reminders

    return reminders.store_key()


def open_if_any(*, key: Any = None) -> EvalStore | None:
    path = default_path()
    if not path.is_file():
        return None
    return EvalStore(path, key=key)


def run_ids_in(outputs: Iterable[str | None]) -> list[int]:
    """The ``eval_run_ids`` a ``vesper evals run`` row's result holds (forget and purge)."""
    found: list[int] = []
    for output in outputs:
        if not output:
            continue
        try:
            answer = json.loads(output)
        except ValueError:
            continue
        values = answer.get("eval_run_ids") if isinstance(answer, dict) else None
        if isinstance(values, list):
            found.extend(v for v in values if isinstance(v, int))
    return found
