"""W00 organic baseline: the owner's own use of each workflow's building blocks, counts only."""

import json
import sqlite3
from datetime import datetime

import pytest


def row(cap, outcome="executed", *, day="2026-10-20", entry="cli", gate=None, undone=0, rating=None,
        executed=None):  # fmt: skip
    ts = datetime.fromisoformat(f"{day}T10:00:00").timestamp()
    return {"ts": ts, "entry_point": entry, "outcome": outcome, "matched_capability": cap,
            "executed": cap if executed is None and outcome == "executed" else executed,
            "resolution_path": "trigger", "undone": undone, "gate_answer": gate,
            "explicit_feedback": rating}  # fmt: skip


@pytest.fixture(scope="module")
def catalog():
    from vesper.eval import workflows

    return workflows.load_catalog()


def test_each_workflow_counts_its_building_blocks_by_outcome(catalog):
    from vesper.eval.workflow_usage import usage

    rows = [
        row("xlsx.set_cell"),
        row("xlsx.set_cell", "declined", gate="rejected"),
        row("xlsx.read", "failed", day="2026-10-21"),
        row("arxiv.search"),
        row("doc.convert"),  # in no workflow's contract
    ]
    report = usage(rows, catalog, days=30)
    f5 = report["workflows"]["F5"]
    assert f5["requests"] == 3
    assert f5["by_outcome"] == {"executed": 1, "declined": 1, "failed": 1}
    assert f5["capabilities"]["xlsx.set_cell"]["requests"] == 2
    assert f5["days_with_use"] == 2
    assert report["workflows"]["F2"]["requests"] == 1
    assert report["workflows"]["F3"]["requests"] == 0
    assert report["person_requests"] == 5 and report["touching_any_workflow"] == 4


def test_a_capability_that_was_only_the_nearest_was_not_reached(catalog):
    """Found on the first real run: a model's answer stores its nearest capability."""
    from vesper.eval.workflow_usage import usage

    rows = [row("xlsx.read", "answered", executed=""), row("xlsx.read", "no_capability"),
            row("xlsx.read", "ambiguous"), row("xlsx.read", "needs_input")]  # fmt: skip
    f5 = usage(rows, catalog, days=30)["workflows"]["F5"]
    assert f5["requests"] == 1 and f5["by_outcome"] == {"needs_input": 1}
    assert f5["near_not_dispatched"] == 3


def test_vespers_own_commands_are_not_the_owners_requests(catalog):
    from vesper.eval.workflow_usage import usage

    report = usage([row(None, executed="vesper.undo"), row("xlsx.set_cell")], catalog, days=30)
    assert report["person_requests"] == 1


def test_only_the_owners_own_requests_count(catalog):
    from vesper.eval.workflow_usage import usage

    rows = [row("xlsx.set_cell", entry="trigger:downloads"), row("xlsx.set_cell", entry="mcp")]
    report = usage(rows, catalog, days=30)
    assert report["person_requests"] == 0 and report["workflows"]["F5"]["requests"] == 0


def test_undone_and_rated_requests_are_counted_apart(catalog):
    from vesper.eval.workflow_usage import usage

    rows = [row("xlsx.set_cell", undone=1), row("xlsx.set_cell", rating=1),
            row("xlsx.set_cell", rating=-1)]  # fmt: skip
    f5 = usage(rows, catalog, days=30)["workflows"]["F5"]
    assert (f5["undone"], f5["rated_good"], f5["rated_bad"]) == (1, 1, 1)


def test_the_store_query_reads_no_words(tmp_path):
    """Against the real schema, empty: the query is valid and names no text column."""
    from vesper.eval import workflow_usage
    from vesper.memory.traces import TraceWriter
    from vesper.safety.redaction import Redactor

    with TraceWriter(tmp_path / "traces.sqlite", redactor=Redactor()) as writer:
        writer.flush()
    conn = sqlite3.connect(tmp_path / "traces.sqlite")
    conn.row_factory = sqlite3.Row
    assert workflow_usage.load(conn, since=0.0) == []
    for column in ("raw_text", "output_text", "params_json", "error", "outcome_reason"):
        assert column not in workflow_usage.ROWS_SQL


def test_the_command_prints_counts_only(monkeypatch, capsys):
    from vesper.cli.main import main
    from vesper.eval import workflow_usage

    monkeypatch.setattr(workflow_usage, "read_owner_rows",
                        lambda days: [row("xlsx.set_cell"), row("gmail.read")])  # fmt: skip
    assert main(["eval", "--workflow-usage", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["mode"] == "organic_usage"
    assert set(report["workflows"]) == {"F1", "F2", "F3", "F4", "F5"}
    assert report["workflows"]["F4"]["requests"] == 1


def test_the_command_refuses_other_modes(capsys):
    from vesper.cli.main import main

    assert main(["eval", "--workflow-usage", "--record"]) == 1
    assert "--workflow-usage" in capsys.readouterr().err
