"""Immutable experiment packets; submitted/observed evidence is distinct and append-only."""

import json
import time
from pathlib import Path

from vesper.memory import sqlite as db


def default_path():
    from vesper.core.paths import data_dir

    return data_dir() / "experiments" / "experiments.sqlite"


def store_key():
    from vesper.memory.traces import default_db_path

    return db.stored_key() if db.is_encrypted(default_db_path()) else None


class ExperimentStore:
    def __init__(self, path=None, *, key=None):
        self.path = Path(path) if path is not None else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = db.connect(self.path, key)
        self.conn.execute("PRAGMA secure_delete=ON")
        self.conn.execute("PRAGMA synchronous=FULL")
        with db.transaction(self.conn):
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS experiments ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, packet TEXT NOT NULL,"
                "state TEXT NOT NULL, created REAL NOT NULL, source_trace_id TEXT)"
            )
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS experiment_submissions ("
                "experiment_id INTEGER PRIMARY KEY, nonce TEXT UNIQUE NOT NULL,"
                "body_hash TEXT NOT NULL, trace_id TEXT UNIQUE NOT NULL,"
                "run_id INTEGER, provider_version INTEGER, submitted_at REAL NOT NULL)"
            )
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS experiment_reports ("
                "experiment_id INTEGER PRIMARY KEY, body TEXT NOT NULL,"
                "file_hash TEXT NOT NULL, source_trace_id TEXT, recorded REAL NOT NULL)"
            )

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.conn.close()

    def add(self, packet, *, source_trace_id=None):
        from vesper.core.experiments import canonical

        with db.transaction(self.conn):
            if self.conn.execute("SELECT count(*) FROM experiments").fetchone()[0] >= 500:
                raise ValueError(
                    "500 experiments are retained; explicitly forget old records first"
                )
            row = self.conn.execute(
                "INSERT INTO experiments(packet,state,created,source_trace_id) "
                "VALUES(?,'prepared',?,?)",
                (canonical(packet), time.time(), source_trace_id),
            )
        return int(row.lastrowid)

    def get(self, number):
        row = self.conn.execute("SELECT * FROM experiments WHERE id=?", (number,)).fetchone()
        if row is None:
            return None
        result = dict(row)
        result["packet"] = json.loads(result["packet"])
        submission = self.conn.execute(
            "SELECT * FROM experiment_submissions WHERE experiment_id=?", (number,)
        ).fetchone()
        report = self.conn.execute(
            "SELECT body,source_trace_id FROM experiment_reports WHERE experiment_id=?", (number,)
        ).fetchone()
        result["submitted"] = dict(submission) if submission else None
        result["observed"] = json.loads(report[0]) if report else None
        result["report_source_trace_id"] = report[1] if report else None
        return result

    def claim(self, number, *, nonce, body_hash, trace_id):
        with db.transaction(self.conn):
            row = self.get(number)
            if not row or row["state"] != "prepared" or row["submitted"] is not None:
                raise ValueError(
                    "this experiment already has a submission claim; "
                    "inspect recovery, never retry automatically"
                )
            self.conn.execute(
                "INSERT INTO experiment_submissions VALUES(?,?,?,?,NULL,NULL,?)",
                (number, nonce, body_hash, trace_id, time.time()),
            )
            self.conn.execute("UPDATE experiments SET state='submitting' WHERE id=?", (number,))

    def submitted(self, number, *, nonce, run_id, version):
        with db.transaction(self.conn):
            row = self.get(number)
            if not row or not row["submitted"] or row["submitted"]["nonce"] != nonce:
                raise ValueError("submission evidence does not match this experiment")
            if type(version) is not int or version < 1 or type(run_id) is not int or run_id < 1:
                raise ValueError("submission requires confirmed run and provider version ids")
            existing = row["submitted"]
            if existing["run_id"] is not None and (
                existing["run_id"],
                existing["provider_version"],
            ) != (run_id, version):
                raise ValueError("submission identity is immutable")
            self.conn.execute(
                "UPDATE experiment_submissions SET run_id=?,provider_version=? "
                "WHERE experiment_id=?",
                (run_id, version, number),
            )
            self.conn.execute(
                "UPDATE experiments SET state='submitted' WHERE id=? "
                "AND state IN ('submitting','uncertain')",
                (number,),
            )

    def observe(self, number, report, *, file_hash, source_trace_id=None):
        from vesper.core.experiments import canonical

        with db.transaction(self.conn):
            row = self.get(number)
            if not row or not row["submitted"] or row["observed"] is not None:
                raise ValueError("result needs a submitted experiment without a previous receipt")
            if (
                report.get("nonce") != row["submitted"]["nonce"]
                or report.get("identity") != row["packet"]["identity"]
            ):
                raise ValueError("receipt does not identify the approved submission")
            if report.get("state") not in {"completed", "failed", "interrupted", "timed_out"}:
                raise ValueError("unknown result state")
            self.conn.execute(
                "INSERT INTO experiment_reports VALUES(?,?,?,?,?)",
                (number, canonical(report), file_hash, source_trace_id, time.time()),
            )
            self.conn.execute(
                "UPDATE experiments SET state=? WHERE id=?", (report["state"], number)
            )

    def forget(self, ids):
        removed = 0
        with db.transaction(self.conn):
            numbers = set()
            for trace_id in ids:
                numbers.update(
                    r[0]
                    for r in self.conn.execute(
                        "SELECT id FROM experiments WHERE source_trace_id=? UNION "
                        "SELECT experiment_id FROM experiment_submissions WHERE trace_id=? UNION "
                        "SELECT experiment_id FROM experiment_reports WHERE source_trace_id=?",
                        (trace_id, trace_id, trace_id),
                    )
                )
            links = self.conn.execute(
                "SELECT id,json_extract(packet,'$.resume.parent'),"
                "json_extract(packet,'$.intended.comparison_target') FROM experiments"
            ).fetchall()
            while True:
                derived = {r[0] for r in links if r[1] in numbers or r[2] in numbers}
                if derived <= numbers:
                    break
                numbers.update(derived)
            for number in numbers:
                self.conn.execute("DELETE FROM experiment_reports WHERE experiment_id=?", (number,))
                # Content-free submission claims remain, so a delayed worker cannot resubmit.
                removed += self.conn.execute(
                    "DELETE FROM experiments WHERE id=?", (number,)
                ).rowcount
        self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        return removed
