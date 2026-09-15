"""Trace store schema and migrations.

Rules for changing this file (trace-instrumentation skill):

- Never drop, rename or repurpose a column. Old traces are irreplaceable.
- Add columns only through a NEW migration appended to ``MIGRATIONS``.
- A migration that adds an immutable column must also recreate the append-only
  trigger (``append_only_trigger_sql``) so the new column is protected.
"""

import sqlite3

from vesper.memory.sqlite import transaction

EMBEDDING_DIM = 384  # bge-small-en-v1.5 (plan section 18)

# (name, SQL type and constraints). Order is the table's column order.
# Constraints encode only invariants that can never change; categorical values
# (tier, entry_point, ...) are validated in Python so vocabularies can grow.
TRACE_COLUMNS: tuple[tuple[str, str], ...] = (
    ("id", "TEXT PRIMARY KEY"),
    ("parent_id", "TEXT"),  # plan steps and shadow runs point at their parent
    ("session_id", "TEXT"),
    ("ts", "REAL NOT NULL"),
    ("entry_point", "TEXT NOT NULL"),  # cli | hotkey | api | schedule | trigger:<id> | import:<src>
    ("raw_text", "TEXT"),
    ("text_hash", "TEXT"),
    ("is_bootstrap", "INTEGER NOT NULL DEFAULT 0 CHECK (is_bootstrap IN (0, 1))"),
    ("is_shadow", "INTEGER NOT NULL DEFAULT 0 CHECK (is_shadow IN (0, 1))"),
    # triage
    ("task_type", "TEXT"),
    ("domain", "TEXT"),
    ("complexity", "REAL"),
    ("sensitivity", "TEXT"),
    ("side_effect_level", "TEXT"),
    # resolution
    ("matched_capability", "TEXT"),
    ("match_score", "REAL"),
    ("match_runner_up", "TEXT"),
    ("match_gap", "REAL"),
    ("propensity", "REAL CHECK (propensity IS NULL OR propensity BETWEEN 0 AND 1)"),
    ("resolution_path", "TEXT"),
    # execution
    ("plan_json", "TEXT"),
    ("executed", "TEXT"),
    ("tier", "TEXT"),
    ("params_json", "TEXT"),
    ("tokens_in", "INTEGER CHECK (tokens_in IS NULL OR tokens_in >= 0)"),
    ("tokens_out", "INTEGER CHECK (tokens_out IS NULL OR tokens_out >= 0)"),
    ("cost_usd", "REAL CHECK (cost_usd IS NULL OR cost_usd >= 0)"),
    ("latency_ms_total", "INTEGER CHECK (latency_ms_total IS NULL OR latency_ms_total >= 0)"),
    ("latency_by_stage", "TEXT"),
    # outcome
    ("verifier_score", "REAL CHECK (verifier_score IS NULL OR verifier_score BETWEEN 0 AND 1)"),
    ("verifier_detail", "TEXT"),
    ("escalated", "INTEGER CHECK (escalated IS NULL OR escalated IN (0, 1))"),
    ("escalation_reason", "TEXT"),
    ("repaired", "INTEGER CHECK (repaired IS NULL OR repaired IN (0, 1))"),
    ("error", "TEXT"),
    ("undone", "INTEGER NOT NULL DEFAULT 0 CHECK (undone IN (0, 1))"),
    # feedback
    (
        "explicit_feedback",
        "INTEGER CHECK (explicit_feedback IS NULL OR explicit_feedback IN (-1, 0, 1))",
    ),
    ("implicit_signals", "TEXT"),
    ("output_hash", "TEXT"),
    ("output_preview", "TEXT"),
    ("retention_class", "TEXT"),
)

TRACE_COLUMN_NAMES: tuple[str, ...] = tuple(name for name, _ in TRACE_COLUMNS)

# The only columns that may change after insert: they arrive after the fact by design.
MUTABLE_COLUMNS = frozenset({"undone", "explicit_feedback", "implicit_signals"})

JSON_COLUMNS = frozenset(
    {"plan_json", "params_json", "latency_by_stage", "verifier_detail", "implicit_signals"}
)


def append_only_trigger_sql() -> str:
    immutable = [name for name in TRACE_COLUMN_NAMES if name not in MUTABLE_COLUMNS]
    changed = " OR ".join(f"NEW.{name} IS NOT OLD.{name}" for name in immutable)
    return (
        "CREATE TRIGGER traces_append_only BEFORE UPDATE ON traces "
        f"WHEN {changed} "
        "BEGIN SELECT RAISE(ABORT, 'traces are append-only: only undone, explicit_feedback "
        "and implicit_signals may change'); END"
    )


def _create_traces_sql() -> str:
    columns = ",\n  ".join(f"{name} {spec}" for name, spec in TRACE_COLUMNS)
    return f"CREATE TABLE traces (\n  {columns}\n)"


_MIGRATION_1: tuple[str, ...] = (
    _create_traces_sql(),
    "CREATE INDEX idx_traces_ts ON traces(ts)",
    "CREATE INDEX idx_traces_cap ON traces(matched_capability)",
    "CREATE INDEX idx_traces_parent ON traces(parent_id)",
    "CREATE INDEX idx_traces_session ON traces(session_id)",
    append_only_trigger_sql(),
    # Vectors. Cosine distance: bge embeddings are compared by angle.
    "CREATE VIRTUAL TABLE trace_vec USING vec0("
    f"trace_id TEXT PRIMARY KEY, embedding FLOAT[{EMBEDDING_DIM}] distance_metric=cosine)",
    # Which model produced each vector. Also the reliable way to find traces still
    # missing a vector: JOINs against the vec0 table silently return wrong results.
    "CREATE TABLE trace_embeddings ("
    "trace_id TEXT PRIMARY KEY, model TEXT NOT NULL, embedded_at REAL NOT NULL)",
    # Deleting a trace (forget, purge) removes everything derived from it.
    "CREATE TRIGGER traces_delete_derived AFTER DELETE ON traces BEGIN "
    "DELETE FROM trace_vec WHERE trace_id = OLD.id; "
    "DELETE FROM trace_embeddings WHERE trace_id = OLD.id; END",
    # Aggregate queries go through these, so imported and shadow rows cannot leak in.
    # Success, latency and escalation metrics:
    "CREATE VIEW traces_live AS SELECT * FROM traces WHERE is_bootstrap = 0 AND is_shadow = 0",
    # Cost metrics: shadow spend is real spend.
    "CREATE VIEW traces_costed AS SELECT * FROM traces WHERE is_bootstrap = 0",
)

MIGRATIONS: tuple[tuple[str, ...], ...] = (_MIGRATION_1,)
SCHEMA_VERSION = len(MIGRATIONS)


class SchemaTooNewError(RuntimeError):
    """The database was written by a newer version of vesper."""


def migrate(conn: sqlite3.Connection) -> int:
    """Apply pending migrations atomically. Safe to call on every startup."""
    with transaction(conn):
        current = conn.execute("PRAGMA user_version").fetchone()[0]
        if current > SCHEMA_VERSION:
            raise SchemaTooNewError(
                f"trace store is at schema {current}; this code knows up to {SCHEMA_VERSION}"
            )
        for statements in MIGRATIONS[current:]:
            for statement in statements:
                conn.execute(statement)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    return SCHEMA_VERSION
