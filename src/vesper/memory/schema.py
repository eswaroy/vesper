"""Trace store schema and migrations.

Rules for changing this file (trace-instrumentation skill):

- Never drop, rename or repurpose a column. Old traces are irreplaceable.
- Add columns only through a NEW migration appended to ``MIGRATIONS``.
- A migration that adds an immutable column must also recreate the append-only
  trigger (``append_only_trigger_sql``) so the new column is protected.
"""

from vesper.memory.sqlite import Connection, transaction
from vesper.safety.ledger import TRACES as _LEDGER_CHAIN
from vesper.safety.ledger import schema as _ledger_schema

EMBEDDING_DIM = 384  # bge-small-en-v1.5 (plan section 18)

# (name, SQL type and constraints). Order is the table's column order.
# Constraints encode only invariants that can never change; categorical values
# (tier, entry_point, ...) are validated in Python so vocabularies can grow.
#
# _V1_COLUMNS is frozen: it is exactly what migration 1 created. New columns go in
# a new tuple with its own migration.
_V1_COLUMNS: tuple[tuple[str, str], ...] = (
    ("id", "TEXT PRIMARY KEY"),
    ("parent_id", "TEXT"),  # plan steps and shadow runs point at their parent
    ("session_id", "TEXT"),
    ("ts", "REAL NOT NULL"),
    ("entry_point", "TEXT NOT NULL"),  # core/enums.FIXED_ENTRY_POINTS | trigger:<id> | import:<src>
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

# Migration 2: the full answer. A 500-character preview cannot become a golden-set
# reference or a distillation example later (plan sections 4 and 32), and answers
# cannot be collected retroactively.
_V2_COLUMNS: tuple[tuple[str, str], ...] = (("output_text", "TEXT"),)

# Migration 3: how the side-effect level was reached (Phase 2 step 1). The level alone
# cannot say whether the capability's spec or the request's own words set it, which
# rules counted, or under which rules version; the live-trace measure of the
# classifier needs all of that. Rule kinds and moods only, never matched text.
_V3_COLUMNS: tuple[tuple[str, str], ...] = (("side_effect_detail", "TEXT"),)

# Migration 4: how the request ended, apart from whether it failed (Phase 2 step 3).
# `error` used to be written for "nothing matched", "missing parameter" and dry runs,
# so any failure metric counted designed outcomes as failures. `error` now holds real
# failures only; `outcome` says how every request ended and `outcome_reason` why.
# Rows written before migration 4 have outcome NULL and the old meaning of `error`.
_V4_COLUMNS: tuple[tuple[str, str], ...] = (("outcome", "TEXT"), ("outcome_reason", "TEXT"))

# Migration 5: how the sensitivity level was reached, and what left the machine
# (Phase 2 step 6). The level alone cannot say which kinds were found (a card number,
# a health matter), under which personal-matters rules version, or where an address
# was sent; the live measure of the gate needs all of that. Kinds, versions and
# destination hosts only, never matched text.
_V5_COLUMNS: tuple[tuple[str, str], ...] = (("sensitivity_detail", "TEXT"),)

# Migration 6: the Phase 3 routing decision and the cost governor's verdict. From Phase 3
# the router chooses between a tool, an action, a model answer, a question back to the
# person and the wish list (`route`); `propensity` is the probability of *that* choice, so
# it must be recorded beside it, at decision time, or off-policy evaluation has nothing to
# weight. `cost_detail` is what the governor saw and decided before any model call (the
# estimate, month-to-date spend, the caps, cached input tokens): numbers only, never text.
_V6_COLUMNS: tuple[tuple[str, str], ...] = (("route", "TEXT"), ("cost_detail", "TEXT"))

# Migration 9: what the triage heads said (Phase 3). `task_type`, `domain` and `complexity`
# exist since migration 1; the heads' calibrated probabilities, the other two heads and the
# bundle that produced them (label schema, labels hash) need a column, or a prediction could
# never be traced to the model that made it. Labels and numbers only, never text.
_V9_COLUMNS: tuple[tuple[str, str], ...] = (("triage_detail", "TEXT"),)

# Migration 10: why the request was decided the way it was (Phase 4, the trace explorer). The
# columns kept the resolver's top two candidates and the route, but not its verdict, the rest
# of the ranking, the thresholds in force that day, the capabilities held back by mood or by an
# unnamed need, the triggers that fired, or which router rule applied; `vesper trace --explain`
# could only have recomputed them, and a recomputation explains today's code, not the decision.
# Capability ids, numbers and fixed rule wording only, never the request's text.
_V10_COLUMNS: tuple[tuple[str, str], ...] = (("decision_detail", "TEXT"),)

TRACE_COLUMNS: tuple[tuple[str, str], ...] = (
    _V1_COLUMNS
    + _V2_COLUMNS
    + _V3_COLUMNS
    + _V4_COLUMNS
    + _V5_COLUMNS
    + _V6_COLUMNS
    + _V9_COLUMNS
    + _V10_COLUMNS
)
TRACE_COLUMN_NAMES: tuple[str, ...] = tuple(name for name, _ in TRACE_COLUMNS)

# The only columns that may change after insert: they arrive after the fact by design.
MUTABLE_COLUMNS = frozenset({"undone", "explicit_feedback", "implicit_signals"})

JSON_COLUMNS = frozenset(
    {
        "plan_json",
        "params_json",
        "latency_by_stage",
        "verifier_detail",
        "implicit_signals",
        "side_effect_detail",
        "sensitivity_detail",
        "cost_detail",
        "triage_detail",
        "decision_detail",
    }
)


def _names(columns: tuple[tuple[str, str], ...]) -> tuple[str, ...]:
    return tuple(name for name, _ in columns)


def append_only_trigger_sql(column_names: tuple[str, ...] = TRACE_COLUMN_NAMES) -> str:
    immutable = [name for name in column_names if name not in MUTABLE_COLUMNS]
    changed = " OR ".join(f"NEW.{name} IS NOT OLD.{name}" for name in immutable)
    return (
        "CREATE TRIGGER traces_append_only BEFORE UPDATE ON traces "
        f"WHEN {changed} "
        "BEGIN SELECT RAISE(ABORT, 'traces are append-only: only undone, explicit_feedback "
        "and implicit_signals may change'); END"
    )


def _create_traces_sql(columns: tuple[tuple[str, str], ...]) -> str:
    body = ",\n  ".join(f"{name} {spec}" for name, spec in columns)
    return f"CREATE TABLE traces (\n  {body}\n)"


_MIGRATION_1: tuple[str, ...] = (
    _create_traces_sql(_V1_COLUMNS),
    "CREATE INDEX idx_traces_ts ON traces(ts)",
    "CREATE INDEX idx_traces_cap ON traces(matched_capability)",
    "CREATE INDEX idx_traces_parent ON traces(parent_id)",
    "CREATE INDEX idx_traces_session ON traces(session_id)",
    append_only_trigger_sql(_names(_V1_COLUMNS)),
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

_MIGRATION_2: tuple[str, ...] = (
    "ALTER TABLE traces ADD COLUMN output_text TEXT",
    # "Latest request" lookup (stage 5): one index entry instead of sorting every
    # request, which matters once thousands of bootstrap traces exist.
    "CREATE INDEX idx_traces_requests ON traces(entry_point, ts) "
    "WHERE parent_id IS NULL AND is_bootstrap = 0",
    # The new column must be protected too: rebuild the trigger over all columns.
    "DROP TRIGGER traces_append_only",
    append_only_trigger_sql(_names(_V1_COLUMNS + _V2_COLUMNS)),
)

_MIGRATION_3: tuple[str, ...] = (
    "ALTER TABLE traces ADD COLUMN side_effect_detail TEXT",
    "DROP TRIGGER traces_append_only",
    append_only_trigger_sql(_names(_V1_COLUMNS + _V2_COLUMNS + _V3_COLUMNS)),
)

_MIGRATION_4: tuple[str, ...] = (
    "ALTER TABLE traces ADD COLUMN outcome TEXT",
    "ALTER TABLE traces ADD COLUMN outcome_reason TEXT",
    "DROP TRIGGER traces_append_only",
    append_only_trigger_sql(_names(_V1_COLUMNS + _V2_COLUMNS + _V3_COLUMNS + _V4_COLUMNS)),
)

_MIGRATION_5: tuple[str, ...] = (
    "ALTER TABLE traces ADD COLUMN sensitivity_detail TEXT",
    "DROP TRIGGER traces_append_only",
    append_only_trigger_sql(
        _names(_V1_COLUMNS + _V2_COLUMNS + _V3_COLUMNS + _V4_COLUMNS + _V5_COLUMNS)
    ),
)

_MIGRATION_6: tuple[str, ...] = (
    "ALTER TABLE traces ADD COLUMN route TEXT",
    "ALTER TABLE traces ADD COLUMN cost_detail TEXT",
    "DROP TRIGGER traces_append_only",
    append_only_trigger_sql(
        _names(_V1_COLUMNS + _V2_COLUMNS + _V3_COLUMNS + _V4_COLUMNS + _V5_COLUMNS + _V6_COLUMNS)
    ),
)

# Migration 7: an index only. The circuit breaker reads a provider's latest attempt rows
# before every model call (`TraceStore.recent_provider_attempts`); without an index that is
# a scan of the whole table inside the request, growing with every trace.
_MIGRATION_7: tuple[str, ...] = (
    "CREATE INDEX idx_traces_executed ON traces(executed, ts) WHERE parent_id IS NOT NULL",
)

# Migration 8: indexes only, for the answer cache (memory/cache.py), which is a query over the
# answers already here rather than a table of its own. The exact tier looks up an answered
# model request by its words' hash; eligibility excludes answers whose cache hits were rated
# bad or re-asked, which needs the (few) cache-hit rows without a scan of every trace.
_MIGRATION_8: tuple[str, ...] = (
    "CREATE INDEX idx_traces_answers ON traces(text_hash, ts) WHERE route = 'model' "
    "AND outcome = 'answered' AND parent_id IS NULL AND is_bootstrap = 0 AND is_shadow = 0",
    "CREATE INDEX idx_traces_cache_hits ON traces(ts) WHERE route = 'cache'",
)

_MIGRATION_9: tuple[str, ...] = (
    "ALTER TABLE traces ADD COLUMN triage_detail TEXT",
    "DROP TRIGGER traces_append_only",
    append_only_trigger_sql(
        _names(
            _V1_COLUMNS + _V2_COLUMNS + _V3_COLUMNS + _V4_COLUMNS + _V5_COLUMNS + _V6_COLUMNS
            + _V9_COLUMNS
        )
    ),
)  # fmt: skip

_MIGRATION_10: tuple[str, ...] = (
    "ALTER TABLE traces ADD COLUMN decision_detail TEXT",
    "DROP TRIGGER traces_append_only",
    append_only_trigger_sql(_names(TRACE_COLUMNS)),
)

# S1 (2026-11-16): the tamper-evident ledger (safety/ledger.py): its tables, the append-only
# guard on it, and the triggers that queue each written trace row for vesper's own writer.
_MIGRATION_11: tuple[str, ...] = tuple(_ledger_schema(_LEDGER_CHAIN))
LEDGER_VERSION = 11

# Migration 12 (top-tier C1, 2026-11-27, the owner's Q1 yes): the exact messages a model saw.
# Not a column of the append-only row: a prompt quotes other stored things (earlier turns of the
# conversation, remembered facts), and forgetting one must reach every prompt that quoted it. So
# the text lives here, in the same (encrypted) store, and one trigger removes a prompt with its
# own row and with any row it quotes (``trace_prompt_cites``): forget, purge and retention all
# delete trace rows, so they reach it with no list to keep in step. The ledgered row keeps only
# the prompt's digest (``decision_detail.prompt``). Outside the ledger's chain by design.
_MIGRATION_12: tuple[str, ...] = (
    "CREATE TABLE trace_prompts (trace_id TEXT PRIMARY KEY, messages TEXT NOT NULL, "
    "cites TEXT, kept_at REAL NOT NULL)",
    "CREATE TABLE trace_prompt_cites (trace_id TEXT NOT NULL, cited TEXT NOT NULL, "
    "PRIMARY KEY (trace_id, cited))",
    "CREATE INDEX idx_trace_prompt_cites_cited ON trace_prompt_cites(cited)",
    "CREATE TRIGGER traces_delete_prompts AFTER DELETE ON traces BEGIN "
    "DELETE FROM trace_prompts WHERE trace_id = OLD.id OR trace_id IN "
    "(SELECT trace_id FROM trace_prompt_cites WHERE cited = OLD.id); END",
    "CREATE TRIGGER trace_prompts_delete_cites AFTER DELETE ON trace_prompts BEGIN "
    "DELETE FROM trace_prompt_cites WHERE trace_id = OLD.trace_id; END",
)

# Migration 13 (G2, 2026-11-28): an index only. The session's newest requests (core/session.py,
# stage 5) were found by reading every row of the session and sorting them, so stage 5 grew with
# the session's length; on (session_id, ts) SQLite walks newest first and stops at the limit.
_MIGRATION_13: tuple[str, ...] = ("CREATE INDEX idx_traces_session_ts ON traces(session_id, ts)",)

MIGRATIONS: tuple[tuple[str, ...], ...] = (
    _MIGRATION_1,
    _MIGRATION_2,
    _MIGRATION_3,
    _MIGRATION_4,
    _MIGRATION_5,
    _MIGRATION_6,
    _MIGRATION_7,
    _MIGRATION_8,
    _MIGRATION_9,
    _MIGRATION_10,
    _MIGRATION_11,
    _MIGRATION_12,
    _MIGRATION_13,
)
SCHEMA_VERSION = len(MIGRATIONS)


class SchemaTooNewError(RuntimeError):
    """The database was written by a newer version of vesper."""


def migrate(conn: Connection) -> int:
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
        if current < LEDGER_VERSION <= SCHEMA_VERSION:
            # Once, as the ledger is made: rows from before it are committed as sealed. Never
            # again: a later unrecorded row is a finding, not something to bless.
            from vesper.safety import ledger

            ledger.seal(conn, ledger.TRACES)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    return SCHEMA_VERSION
