"""W08's bounded, content-free notification receipts and owner delivery policy."""

import json
import math
import re
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from vesper.memory import sqlite as db

KINDS = frozenset(
    {
        "reminder.due",
        "calendar.starting",
        "calendar.upcoming",
        "ci.finished",
        "training.finished",
        "training.nan",
        "commitment.risk",
        "morning.ready",
        "trigger.notice",
        "meeting.prepare",
        "reply.arrived",
        "dataset.changed",
        "task.question",
        "task.finished",
        "inbox.ready",
        "answer.stale",
        "order.result",
        "page.changed",
    }
)
URGENT = frozenset({"training.nan", "calendar.starting", "reminder.due"})
DEFAULTS = {
    "quiet_start": "",
    "quiet_end": "",
    "zone": "local",
    "focus_until": 0.0,
    "busy_until": 0.0,
    "context_until": 0.0,
    "paused": False,
    # Voice is on so a source whose own switch says so is heard, as before W08 (a reminder's
    # "--voice"); a source that never speaks never is. The owner can drop any channel.
    "channels": ["toast", "page", "voice"],
    # Channels that show only the generic notice (a lock screen, a shared room): the owner's
    # choice. Empty by default, which keeps what each source already showed before W08.
    "private": [],
    "urgent": [],
    "mode": "immediate",
    "max_hour": 4,
    "max_day": 24,
    "digest_minutes": 30,
    # F1: the learned hold-for-digest decision. "shadow" computes and logs it, never applies it;
    # "on" only once its gate passed (`vesper attention learn on`, core/notifylearn.py).
    "learned": "shadow",
}


def default_path() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "attention" / "attention.sqlite"


def store_key() -> Any:
    from vesper.memory.traces import default_db_path

    return db.stored_key() if db.is_encrypted(default_db_path()) else None


def validate(policy: dict) -> None:
    if set(policy) != set(DEFAULTS):
        raise ValueError("unknown attention policy field")
    for name in ("quiet_start", "quiet_end"):
        if policy[name] and not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", policy[name]):
            raise ValueError("quiet hours need HH:MM")
    if bool(policy["quiet_start"]) != bool(policy["quiet_end"]):
        raise ValueError("provide both quiet-hour boundaries, or clear both")
    if policy["zone"] != "local":
        try:
            ZoneInfo(policy["zone"])
        except (ZoneInfoNotFoundError, ValueError, TypeError):
            raise ValueError("use a known IANA timezone or local") from None
    for name, maximum in (("max_hour", 60), ("max_day", 200), ("digest_minutes", 1440)):
        if type(policy[name]) is not int or not 1 <= policy[name] <= maximum:
            raise ValueError(f"{name} must be between 1 and {maximum}")
    for name in ("focus_until", "busy_until", "context_until"):
        if (
            not isinstance(policy[name], (int, float))
            or not math.isfinite(policy[name])
            or policy[name] < 0
        ):
            raise ValueError("attention times must be finite nonnegative instants")
    if policy["learned"] not in {"shadow", "on"}:
        raise ValueError("the learned decision is shadow or on")
    if type(policy["paused"]) is not bool or policy["mode"] not in {"immediate", "digest"}:
        raise ValueError("invalid attention pause or digest setting")
    for name, allowed in (
        ("channels", {"toast", "page", "voice", "phone", "telegram"}),
        ("private", {"toast", "page", "voice", "phone", "telegram"}),
        ("urgent", URGENT),
    ):
        values = policy[name]
        if not isinstance(values, list) or any(v not in allowed for v in values):
            raise ValueError(f"invalid attention {name}")


class AttentionStore:
    def __init__(self, path: Path | None = None, *, key: Any = None):
        self.path = path or default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = db.connect(self.path, key)
        self.conn.execute("PRAGMA secure_delete=ON")
        with db.transaction(self.conn):
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS attention_batches "
                "(id TEXT PRIMARY KEY, attempted REAL NOT NULL)"
            )
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS attention_policy (id INTEGER PRIMARY "
                "KEY, body TEXT NOT NULL)"
            )
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS attention_notices ("
                "id TEXT PRIMARY KEY, key_hash TEXT NOT NULL, kind TEXT NOT NULL,"
                "created REAL NOT NULL, observed REAL NOT NULL, expires REAL NOT NULL,"
                "not_before REAL NOT NULL, state TEXT NOT NULL, batch TEXT, attempted REAL,"
                "feedback TEXT, feedback_at REAL, source_trace_id TEXT, reason TEXT)"
            )
            self.conn.execute(
                "CREATE INDEX IF NOT EXISTS attention_keys ON attention_notices(key_hash,created)"
            )
            self.conn.execute(
                "CREATE INDEX IF NOT EXISTS attention_pending ON "
                "attention_notices(state,not_before)"
            )
            columns = {r["name"] for r in self.conn.execute("PRAGMA table_info(attention_notices)")}
            if "facts_json" not in columns:
                self.conn.execute(
                    "ALTER TABLE attention_notices ADD COLUMN facts_json TEXT DEFAULT '{}'"
                )
            # The words a source's own rules already let a public surface show, kept only while
            # the notice is pending and wiped once it is settled (core/attention.py).
            if "display_json" not in columns:
                self.conn.execute("ALTER TABLE attention_notices ADD COLUMN display_json TEXT")
            # F1: the learned decision as logged when it was made (numbers only).
            if "learned_json" not in columns:
                self.conn.execute("ALTER TABLE attention_notices ADD COLUMN learned_json TEXT")
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS attention_polls "
                "(source TEXT PRIMARY KEY, attempted REAL NOT NULL)"
            )
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS attention_watches ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, path TEXT NOT NULL,"
                "experiment_id INTEGER NOT NULL, baseline TEXT NOT NULL,"
                "signature TEXT, stable_since REAL, source_trace_id TEXT)"
            )
            watch_columns = {
                r["name"] for r in self.conn.execute("PRAGMA table_info(attention_watches)")
            }
            if "experiment_trace_id" not in watch_columns:
                self.conn.execute(
                    "ALTER TABLE attention_watches ADD COLUMN experiment_trace_id TEXT"
                )

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.conn.close()

    def policy(self) -> dict:
        row = self.conn.execute("SELECT body FROM attention_policy WHERE id=1").fetchone()
        saved = json.loads(row[0]) if row else {}
        # A field added later starts at its default; an unknown or malformed one still refuses.
        policy = json.loads(json.dumps(DEFAULTS)) | saved
        validate(policy)  # malformed saved policy refuses delivery; no permissive fallback
        return policy

    def configure(self, **changes) -> None:
        with db.transaction(self.conn):
            policy = self.policy() | changes
            validate(policy)
            self.conn.execute(
                "INSERT INTO attention_policy VALUES(1,?) ON CONFLICT(id) DO "
                "UPDATE SET body=excluded.body",
                (json.dumps(policy),),
            )

    def get(self, number: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM attention_notices WHERE id=?", (number,)).fetchone()
        return dict(row) if row else None

    def listing(self, *, limit: int = 100) -> list[dict]:
        return [
            dict(r)
            for r in self.conn.execute(
                "SELECT * FROM attention_notices ORDER BY created DESC LIMIT ?", (min(100, limit),)
            )
        ]

    def snooze(self, number: str, *, until: float, now: float) -> None:
        if not now < until <= now + 86400:
            raise ValueError("snooze between now and 24 hours from now")
        with db.transaction(self.conn):
            row = self.get(number)
            if (
                not row
                or row["state"] in {"delivering", "expired", "failed"}
                or until >= row["expires"]
            ):
                raise ValueError(
                    "notice is missing, uncertain, expired or would be stale after snooze"
                )
            self.conn.execute(
                "UPDATE attention_notices SET "
                "not_before=?,state='pending',reason='snoozed' WHERE id=?",
                (until, number),
            )

    def feedback(self, number: str, value: str, now: float) -> None:
        if value not in {"useful", "too_frequent"}:
            raise ValueError("feedback is useful or too_frequent")
        with db.transaction(self.conn):
            if self.get(number) is None:
                raise ValueError("notice not found")
            self.conn.execute(
                "UPDATE attention_notices SET feedback=?,feedback_at=? WHERE id=?",
                (value, now, number),
            )

    def forget(self, ids: list[str]) -> int:
        removed = 0
        with db.transaction(self.conn):
            for trace_id in ids:
                watches = [
                    r[0]
                    for r in self.conn.execute(
                        "SELECT id FROM attention_watches "
                        "WHERE source_trace_id=? OR experiment_trace_id=?",
                        (trace_id, trace_id),
                    )
                ]
                for watch_id in watches:
                    removed += self.conn.execute(
                        "DELETE FROM attention_notices "
                        "WHERE json_extract(facts_json,'$.watch_id')=?",
                        (watch_id,),
                    ).rowcount
                removed += self.conn.execute(
                    "DELETE FROM attention_watches "
                    "WHERE source_trace_id=? OR experiment_trace_id=?",
                    (trace_id, trace_id),
                ).rowcount
                removed += self.conn.execute(
                    "DELETE FROM attention_notices WHERE source_trace_id=?", (trace_id,)
                ).rowcount
        self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        return removed

    def watches(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute("SELECT * FROM attention_watches ORDER BY id")]
