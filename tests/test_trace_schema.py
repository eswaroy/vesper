"""Schema: every planned column exists, and the database enforces the invariants."""

from dataclasses import fields

import pytest
from sqlite_vec import serialize_float32

from vesper.memory import schema
from vesper.memory import sqlite as db
from vesper.memory.sqlite import connect
from vesper.memory.traces import TraceRecord

# Section 14 of the plan plus the revision 2 columns. Removing any is a regression.
PLANNED_COLUMNS = {
    "id", "parent_id", "session_id", "ts", "entry_point", "raw_text", "text_hash",
    "is_bootstrap", "is_shadow", "task_type", "domain", "complexity", "sensitivity",
    "side_effect_level", "matched_capability", "match_score", "match_runner_up", "match_gap",
    "propensity", "resolution_path", "plan_json", "executed", "tier", "params_json",
    "tokens_in", "tokens_out", "cost_usd", "latency_ms_total", "latency_by_stage",
    "verifier_score", "verifier_detail", "escalated", "escalation_reason", "repaired", "error",
    "undone", "explicit_feedback", "implicit_signals", "output_hash", "output_preview",
    "retention_class", "output_text", "side_effect_detail", "outcome", "outcome_reason",
    "sensitivity_detail", "route", "cost_detail", "triage_detail", "decision_detail",
}  # fmt: skip


@pytest.fixture
def conn(tmp_path):
    connection = connect(tmp_path / "t.sqlite")
    schema.migrate(connection)
    yield connection
    connection.close()


def insert(conn, **values):
    row = {"id": "t1", "ts": 1.0, "entry_point": "cli"} | values
    cols = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    conn.execute(f"INSERT INTO traces ({cols}) VALUES ({marks})", tuple(row.values()))  # noqa: S608


def test_all_planned_columns_exist(conn):
    actual = {row["name"] for row in conn.execute("PRAGMA table_info(traces)")}
    assert actual == PLANNED_COLUMNS


def test_trace_record_fields_match_schema_exactly():
    from vesper.memory.traces import NOT_COLUMNS

    # C1 (2026-11-27): the prompt a model saw travels with its record to the writer, which keeps
    # it in trace_prompts (forgettable), never in a column of the append-only row
    assert {"prompt", "prompt_cites"} == NOT_COLUMNS
    assert {f.name for f in fields(TraceRecord)} - NOT_COLUMNS == set(schema.TRACE_COLUMN_NAMES)


def test_prompts_are_removed_with_their_row_and_with_any_row_they_quote(conn):
    """C1: forget, purge and retention all delete trace rows; the trigger follows them."""
    for trace_id in ("t1", "t2"):
        insert(conn, id=trace_id)
    conn.execute("INSERT INTO trace_prompts VALUES ('t2', '[]', '[\"t1\"]', 0)")
    conn.execute("INSERT INTO trace_prompt_cites VALUES ('t2', 't1')")
    conn.execute("DELETE FROM traces WHERE id = 't1'")
    assert conn.execute("SELECT count(*) FROM trace_prompts").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM trace_prompt_cites").fetchone()[0] == 0


def test_migrate_is_idempotent_and_versioned(conn):
    assert schema.migrate(conn) == schema.SCHEMA_VERSION
    assert conn.execute("PRAGMA user_version").fetchone()[0] == schema.SCHEMA_VERSION


def test_newer_database_is_refused(conn):
    conn.execute(f"PRAGMA user_version = {schema.SCHEMA_VERSION + 1}")
    with pytest.raises(schema.SchemaTooNewError):
        schema.migrate(conn)


@pytest.mark.parametrize("column", sorted(schema.MUTABLE_COLUMNS))
def test_feedback_columns_may_be_updated(conn, column):
    insert(conn)
    value = "{}" if column == "implicit_signals" else 1
    conn.execute(f"UPDATE traces SET {column} = ? WHERE id = 't1'", (value,))  # noqa: S608


@pytest.mark.parametrize("column", sorted(set(schema.TRACE_COLUMN_NAMES) - schema.MUTABLE_COLUMNS))
def test_every_other_column_is_append_only(conn, column):
    insert(conn)
    # The new value must differ from the inserted one, or the trigger rightly does nothing.
    new_value = 1 if column in {"is_bootstrap", "is_shadow"} else 0
    with pytest.raises(db.IntegrityError, match="append-only"):
        conn.execute(f"UPDATE traces SET {column} = ? WHERE id = 't1'", (new_value,))  # noqa: S608


@pytest.mark.parametrize(
    ("column", "bad_value"),
    [
        ("propensity", 1.5),
        ("verifier_score", -0.1),
        ("explicit_feedback", 2),
        ("is_shadow", 3),
        ("cost_usd", -1.0),
        ("tokens_in", -5),
    ],
)
def test_invariants_are_enforced_by_the_database(conn, column, bad_value):
    with pytest.raises(db.IntegrityError):
        insert(conn, **{column: bad_value})


def test_views_exclude_bootstrap_and_shadow_rows(conn):
    insert(conn, id="live")
    insert(conn, id="boot", is_bootstrap=1)
    insert(conn, id="shadow", is_shadow=1)
    live = {row["id"] for row in conn.execute("SELECT id FROM traces_live")}
    costed = {row["id"] for row in conn.execute("SELECT id FROM traces_costed")}
    assert live == {"live"}
    assert costed == {"live", "shadow"}


def test_deleting_a_trace_removes_its_vector_and_metadata(conn):
    insert(conn)
    conn.execute(
        "INSERT INTO trace_vec(trace_id, embedding) VALUES ('t1', ?)",
        (serialize_float32([0.1] * schema.EMBEDDING_DIM),),
    )
    conn.execute("INSERT INTO trace_embeddings VALUES ('t1', 'fake', 1.0)")
    conn.execute("DELETE FROM traces WHERE id = 't1'")
    assert conn.execute("SELECT count(*) FROM trace_vec").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM trace_embeddings").fetchone()[0] == 0


def test_wrong_embedding_dimension_is_rejected(conn):
    with pytest.raises(db.OperationalError, match="[Dd]imension"):
        conn.execute(
            "INSERT INTO trace_vec(trace_id, embedding) VALUES ('t1', ?)",
            (serialize_float32([0.1] * (schema.EMBEDDING_DIM - 1)),),
        )


def test_version_1_database_upgrades_to_the_same_schema_as_a_new_one(tmp_path):
    old = connect(tmp_path / "old.sqlite")
    old.execute("BEGIN")
    for statement in schema.MIGRATIONS[0]:
        old.execute(statement)
    old.execute("PRAGMA user_version = 1")
    old.execute("COMMIT")
    old.execute(
        "INSERT INTO traces (id, ts, entry_point, raw_text) VALUES ('kept', 1.0, 'cli', 'hi')"
    )
    schema.migrate(old)

    new = connect(tmp_path / "new.sqlite")
    schema.migrate(new)

    def shape(conn):
        columns = [tuple(row) for row in conn.execute("PRAGMA table_info(traces)")]
        objects = sorted(
            tuple(row)
            for row in conn.execute(
                "SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE 'trace_vec_%'"
            )
        )
        return columns, objects

    assert shape(old) == shape(new)
    assert old.execute("SELECT raw_text FROM traces WHERE id = 'kept'").fetchone()[0] == "hi"
    with pytest.raises(db.IntegrityError, match="append-only"):
        old.execute("UPDATE traces SET output_text = 'changed' WHERE id = 'kept'")
    old.close()
    new.close()


def test_version_2_database_gains_side_effect_detail_and_keeps_it_append_only(tmp_path):
    old = connect(tmp_path / "old.sqlite")
    old.execute("BEGIN")
    for statements in schema.MIGRATIONS[:2]:
        for statement in statements:
            old.execute(statement)
    old.execute("PRAGMA user_version = 2")
    old.execute("COMMIT")
    old.execute("INSERT INTO traces (id, ts, entry_point) VALUES ('kept', 1.0, 'cli')")
    schema.migrate(old)

    new = connect(tmp_path / "new.sqlite")
    schema.migrate(new)
    columns = [tuple(row) for row in old.execute("PRAGMA table_info(traces)")]
    assert columns == [tuple(row) for row in new.execute("PRAGMA table_info(traces)")]
    assert old.execute("SELECT side_effect_detail FROM traces").fetchone()[0] is None
    with pytest.raises(db.IntegrityError, match="append-only"):
        old.execute("UPDATE traces SET side_effect_detail = '{}' WHERE id = 'kept'")
    old.close()
    new.close()


def test_version_5_database_gains_route_and_cost_detail_append_only(tmp_path):
    old = connect(tmp_path / "old.sqlite")
    old.execute("BEGIN")
    for statements in schema.MIGRATIONS[:5]:
        for statement in statements:
            old.execute(statement)
    old.execute("PRAGMA user_version = 5")
    old.execute("COMMIT")
    old.execute("INSERT INTO traces (id, ts, entry_point) VALUES ('kept', 1.0, 'cli')")
    schema.migrate(old)

    new = connect(tmp_path / "new.sqlite")
    schema.migrate(new)
    columns = [tuple(row) for row in old.execute("PRAGMA table_info(traces)")]
    assert columns == [tuple(row) for row in new.execute("PRAGMA table_info(traces)")]
    assert tuple(old.execute("SELECT route, cost_detail FROM traces").fetchone()) == (None, None)
    for column in ("route", "cost_detail"):
        with pytest.raises(db.IntegrityError, match="append-only"):
            old.execute(f"UPDATE traces SET {column} = 'x' WHERE id = 'kept'")  # noqa: S608
    old.close()
    new.close()


def test_latest_request_lookup_uses_the_partial_index(conn):
    plan = conn.execute(
        "EXPLAIN QUERY PLAN SELECT * FROM traces WHERE entry_point = 'cli' "
        "AND parent_id IS NULL AND is_bootstrap = 0 ORDER BY ts DESC LIMIT 1"
    ).fetchall()
    details = " ".join(row["detail"] for row in plan)
    assert "idx_traces_requests" in details
    assert "TEMP B-TREE" not in details


def test_a_sessions_newest_requests_are_read_without_sorting_the_whole_session(conn):
    """G2 (2026-11-28): with an index on session_id alone, SQLite read every row of the session
    and sorted them all to find the newest ten, so stage 5 grew with the session (p50 1.8 ms in
    a session's first quarter, 4.7 ms in its last). Fails if the plan sorts again."""
    plan = " ".join(str(tuple(row)) for row in conn.execute(
        "EXPLAIN QUERY PLAN SELECT id FROM traces WHERE session_id = ? AND parent_id IS NULL "
        "AND outcome IN ('executed', 'dry_run') ORDER BY ts DESC LIMIT 10", ("s",)))  # fmt: skip
    assert "idx_traces_session_ts" in plan and "TEMP B-TREE" not in plan
