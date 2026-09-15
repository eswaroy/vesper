"""Importing history: correct traces, masked and redacted, idempotent, never in live metrics."""

import pytest

from bootstrap_fixtures import SECRET, export
from fakes import FakeEmbedder
from vesper.memory.bootstrap import claude, stable_id
from vesper.memory.bootstrap.importer import embed_imported, import_requests
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate

GATE = EgressGate(Redactor({"custom_token": SECRET}))


def run_import(db_path, dry_run=False):
    with TraceStore(db_path) as store:
        if dry_run:
            return import_requests(
                claude.parse_conversations(export()), source="claude", writer=None,
                store=store, gate=GATE, dry_run=True,
            )  # fmt: skip
        with TraceWriter(db_path, redactor=GATE.redactor) as writer:
            return import_requests(
                claude.parse_conversations(export()), source="claude", writer=writer,
                store=store, gate=GATE,
            )  # fmt: skip


@pytest.fixture
def imported(db_path):
    report = run_import(db_path)
    with TraceStore(db_path) as store:
        yield report, store


def row(store, message_id):
    return store.get(stable_id("import", "claude", "message", message_id))


def test_report_counts(imported):
    report, _ = imported
    assert (report.requests_found, report.imported, report.already_present) == (7, 7, 0)
    assert report.tool_calls == 2
    assert report.failed == 0
    assert report.signals == {"regenerated": 1, "edited": 1, "unanswered": 2, "re_asked": 1}
    assert report.sensitivity == {"NORMAL": 6, "CRITICAL": 1}


def test_parent_trace_fields(imported):
    _, store = imported
    parent = row(store, "h1")
    assert parent["entry_point"] == "import:claude"
    assert parent["is_bootstrap"] == 1
    assert parent["parent_id"] is None
    assert parent["raw_text"] == "convert report.pdf to word"
    assert parent["output_text"] == "Here is your file."
    assert parent["session_id"] == stable_id("import", "claude", "conversation", "conv-1")
    assert parent["text_hash"] and parent["output_hash"]
    assert parent["implicit_signals"] == {"next_request_after_s": 180.0}
    assert parent["executed"] is None and parent["cost_usd"] is None  # no execution data


def test_tool_calls_are_child_rows(imported):
    _, store = imported
    parent = row(store, "h1")
    children = store.children(parent["id"])
    assert [c["executed"] for c in children] == ["claude/tool/bash_tool", "claude/tool/web_search"]
    assert [c["error"] for c in children] == [None, "tool reported an error"]
    assert all(c["is_bootstrap"] == 1 and c["raw_text"] is None for c in children)


def test_critical_values_masked_in_question_and_answer(imported, db_path):
    _, store = imported
    parent = row(store, "c2h1")
    assert parent["sensitivity"] == "CRITICAL"
    assert "4111" not in parent["raw_text"] and "[PII:payment_card]" in parent["raw_text"]
    assert "4111" not in parent["output_text"]
    assert SECRET not in parent["raw_text"]
    assert b"4111 1111 1111 1111" not in db_path.read_bytes()
    assert SECRET.encode() not in db_path.read_bytes()


def test_re_import_is_idempotent(db_path):
    first = run_import(db_path)
    second = run_import(db_path)
    assert first.imported == 7
    assert (second.imported, second.already_present) == (0, 7)
    with TraceStore(db_path) as store:
        count = store._conn().execute("SELECT count(*) FROM traces").fetchone()[0]
    assert count == 9  # 7 requests + 2 tool rows, once


def test_imports_never_enter_live_metrics_or_sessions(imported):
    _, store = imported
    conn = store._conn()
    assert conn.execute("SELECT count(*) FROM traces_live").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM traces_costed").fetchone()[0] == 0
    assert store.latest_request("cli") is None


def test_dry_run_writes_nothing(db_path):
    report = run_import(db_path, dry_run=True)
    assert report.imported == 7
    with TraceStore(db_path) as store:
        assert store._conn().execute("SELECT count(*) FROM traces").fetchone()[0] == 0


def test_dry_run_without_a_store(tmp_path):
    report = import_requests(
        claude.parse_conversations(export()), source="claude", writer=None, store=None,
        gate=GATE, dry_run=True,
    )  # fmt: skip
    assert report.imported == 7
    assert not any(tmp_path.iterdir())


def test_embedding_imported_requests(imported):
    _, store = imported
    progress = []
    embedded = embed_imported(
        store, FakeEmbedder(), on_progress=lambda d, t: progress.append((d, t))
    )
    assert embedded == 7  # tool rows have no text and are skipped
    assert progress[-1] == (7, 7)
    models = store._conn().execute("SELECT DISTINCT model FROM trace_embeddings").fetchall()
    assert [m[0] for m in models] == [FakeEmbedder.model_name]
    assert embed_imported(store, FakeEmbedder()) == 0  # nothing pending
