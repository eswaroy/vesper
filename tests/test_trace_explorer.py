"""`vesper trace` and `vesper replay`: every decision explained from its stored columns."""

import shutil
import sqlite3
import time
from pathlib import Path

import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.cli.main import main
from vesper.core.executor import Executor
from vesper.core.orchestrator import run_request
from vesper.eval import replay as harness
from vesper.memory import explorer
from vesper.memory import sqlite as db
from vesper.memory.traces import TraceRecord, TraceStore, TraceWriter, default_db_path
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A scratch VESPER_HOME: the commands read its store, never the real one."""
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    return tmp_path


def request(text, registry, tmp_path, writer, store):
    return run_request(
        text,
        registry=registry,
        embedder=RealisticEmbedder(),
        executor=Executor(runs_root=tmp_path / "runs"),
        writer=writer,
        store=store,
        gate=EgressGate(Redactor()),
        cwd=tmp_path,
    )


@pytest.fixture
def recorded(home, registry):
    """Three real requests through the request path: a tool, a wish and a clarification."""
    shutil.copy(FIXTURES / "three_page.pdf", home / "report.pdf")
    with (
        TraceWriter(default_db_path(), redactor=Redactor()) as writer,
        TraceStore(writer.db_path) as store,
    ):
        ids = {
            "tool": request(
                "ModuleNotFoundError: No module named 'pandas'", registry, home, writer, store
            ).trace_id,
            "wish": request("install pandas for me", registry, home, writer, store).trace_id,
        }
        writer.flush()
    return ids


def read_only():
    return db.connect(default_db_path(), read_only=True)


# ------------------------------------------------------------------ the new column
def test_the_decision_is_stored_at_decision_time(recorded):
    conn = read_only()
    try:
        row = explorer.find(conn, recorded["tool"])
    finally:
        conn.close()
    detail = row["decision_detail"]
    assert detail["verdict"] == "dispatch"
    # The trigger decided; the ranking is kept beside it whatever it said (here the fake
    # embedder ranks another capability first, which the explorer then shows as it was).
    assert 1 <= len(detail["candidates"]) <= 5
    assert all(isinstance(cid, str) and isinstance(score, float) for cid, score in
               detail["candidates"])  # fmt: skip
    assert detail["thresholds"] == {"floor": 0.76, "direct": 0.80, "gap": 0.05}
    assert detail["lead"] is None or isinstance(detail["lead"], float)
    assert detail["triggers"] == ["env.diagnose_error"]
    assert detail["route_reason"].startswith("dispatched to")
    # closest/fired (2026-10-10, core/missing.py): what was held back for a missing name, as
    # ids and scores only, never words.
    assert set(detail["held_back"]) == {"mood", "needs", "rule", "closest", "fired"}
    assert all(isinstance(cid, str) and isinstance(score, float)
               for cid, score in detail["held_back"]["closest"])  # fmt: skip


def test_the_decision_detail_never_holds_the_request_words(recorded):
    import json

    conn = read_only()
    try:
        for trace_id in recorded.values():
            row = explorer.find(conn, trace_id)
            assert "pandas" not in json.dumps(row["decision_detail"])
    finally:
        conn.close()


# ------------------------------------------------------------------ explain
def test_explain_prints_stored_values_only(recorded, monkeypatch):
    conn = read_only()
    try:
        node = explorer.tree(conn, explorer.find(conn, recorded["tool"]))
    finally:
        conn.close()
    # Nothing is re-resolved: explaining must not touch the resolver or the registry.
    import vesper.core.resolver as resolver_module

    monkeypatch.setattr(resolver_module, "Resolver", None)
    text = explorer.explain(node)
    assert "env.diagnose_error" in text
    assert "floor 0.76 - direct 0.80 - gap 0.05" in text
    assert "over the runner-up" in text  # C4: the lead over the whole ranking, as stored
    assert "exact trigger for env.diagnose_error" in text
    assert "VERIFY" in text and "attempt 1" in text
    assert text.isascii()


def test_no_text_hides_the_words_paths_and_quoted_content(recorded):
    conn = read_only()
    try:
        node = explorer.tree(conn, explorer.find(conn, recorded["tool"]))
    finally:
        conn.close()
    text = explorer.explain(node, show_text=False)
    assert "pandas" not in text and "ModuleNotFoundError" not in text
    assert "[hidden:" in text  # the request's length is still said
    assert "env.diagnose_error" in text  # the decision itself stays


def test_the_goal_verdict_is_explained_from_its_row_with_no_words(recorded):
    """W01: whether the request was achieved, apart from the run's checks, read back as stored:
    ids, states and where the evidence came from; the same with the words hidden."""
    conn = read_only()
    try:
        ran = explorer.tree(conn, explorer.find(conn, recorded["tool"]))
        wished = explorer.tree(conn, explorer.find(conn, recorded["wish"]))
    finally:
        conn.close()
    text = explorer.explain(ran, show_text=False)
    assert "GOAL" in text and "result         completed  (rules goal-1)" in text
    assert "capability:env.diagnose_error" in text and "met" in text and "check" in text
    assert "GOAL" not in explorer.explain(wished)  # nothing ran, so no goal was judged


def test_a_row_from_before_migration_10_is_explained_from_its_columns(home):
    with TraceWriter(default_db_path()) as writer:
        writer.submit(
            TraceRecord(
                id="ab" * 16, entry_point="cli", raw_text="old", matched_capability="doc.convert",
                match_score=0.81, match_runner_up="pdf.extract_text", match_gap=0.06,
                resolution_path="embedding",
            )
        )  # fmt: skip
        writer.flush()
    conn = read_only()
    try:
        text = explorer.explain(explorer.tree(conn, explorer.find(conn, "abab")))
    finally:
        conn.close()
    assert "doc.convert" in text and "pdf.extract_text" in text
    assert "written before migration 10" in text


def test_an_ambiguous_prefix_is_refused(home):
    with TraceWriter(default_db_path()) as writer:
        writer.submit(TraceRecord(id="abcd" + "0" * 28, entry_point="cli"))
        writer.submit(TraceRecord(id="abcd" + "1" * 28, entry_point="cli"))
        writer.flush()
    conn = read_only()
    try:
        with pytest.raises(ValueError, match="more than one"):
            explorer.find(conn, "abcd")
        with pytest.raises(ValueError, match="hexadecimal"):
            explorer.find(conn, "xyz!")
    finally:
        conn.close()


def test_undo_summary_reads_the_journal_without_creating_one(tmp_path):
    missing = tmp_path / "undo" / "journal.sqlite"
    assert explorer.undo_summary(missing, "t") is None
    assert not missing.parent.exists()
    from vesper.safety.undo import UndoJournal

    with UndoJournal(tmp_path / "undo", trash=lambda path: None) as journal:
        journal.make_dir("t", tmp_path / "made")
    counts = explorer.undo_summary(missing, "t")
    assert counts["done"] == 1 and counts["undoable"] == 1


# ------------------------------------------------------------------ many decisions
def test_failures_are_outcome_failed_only(home):
    now = time.time()
    with TraceWriter(default_db_path()) as writer:
        writer.submit(TraceRecord(entry_point="cli", ts=now, outcome="failed", error="boom",
                                  executed="doc.convert@1.0.0"))  # fmt: skip
        writer.submit(TraceRecord(entry_point="cli", ts=now, outcome="declined"))
        writer.submit(TraceRecord(entry_point="cli", ts=now, outcome="failed", is_shadow=True))
        writer.submit(TraceRecord(entry_point="cli", ts=now - 30 * 86400, outcome="failed"))
        writer.flush()
    conn = read_only()
    try:
        rows = explorer.failures(conn, now - explorer.parse_window("7d"))
    finally:
        conn.close()
    assert len(rows) == 1 and rows[0]["error"] == "boom"
    hidden = "\n".join(explorer.failure_lines(rows, show_text=False))
    assert "boom" not in hidden and "[hidden]" in hidden


def test_capability_stats_count_dispatches_not_near_misses(home):
    now = time.time()
    with TraceWriter(default_db_path()) as writer:
        for latency in (100, 200, 300, 400):
            writer.submit(TraceRecord(
                entry_point="cli", ts=now, matched_capability="doc.convert",
                resolution_path="trigger", outcome="executed", latency_ms_total=latency,
                verifier_detail={"outcome": "passed", "checks": []},
                side_effect_detail={"gate": {"required": True, "answer": "approved"}},
            ))  # fmt: skip
        # the closest candidate of a request nothing took is not a use of it
        writer.submit(TraceRecord(entry_point="cli", ts=now, matched_capability="doc.convert",
                                  resolution_path="none", outcome="no_capability"))  # fmt: skip
        writer.flush()
    conn = read_only()
    try:
        (entry,) = explorer.capability_stats(conn, 0.0, "doc.convert")
    finally:
        conn.close()
    assert entry.uses == 4 and entry.executed == 4
    assert entry.verified == 4 and entry.asked == 4 and entry.approved == 4
    assert entry.p(0.5) == 200 and entry.p(0.95) == 400  # nearest rank: stored values only


def test_capability_latency_leaves_out_the_persons_time_at_the_gate(home):
    with TraceWriter(default_db_path()) as writer:
        writer.submit(TraceRecord(
            entry_point="cli", matched_capability="fs.make_folder", resolution_path="trigger",
            outcome="executed", latency_ms_total=40_300,
            latency_by_stage={"12_confirmation": 40_000.0, "13_execution": 250.0},
        ))  # fmt: skip
        writer.flush()
    conn = read_only()
    try:
        (entry,) = explorer.capability_stats(conn, 0.0, "fs.make_folder")
    finally:
        conn.close()
    assert entry.latencies == [300]  # 40.3 s stored, of which 40 s was the person reading


def test_windows_parse_and_reject_nonsense():
    assert explorer.parse_window("7d") == 7 * 86400
    assert explorer.parse_window("24h") == 86400
    for bad in ("7", "0d", "week", "-1d"):
        with pytest.raises(ValueError):
            explorer.parse_window(bad)


# ------------------------------------------------------------------ the commands
def test_trace_command_lists_explains_and_writes_nothing(recorded, capsys):
    before = default_db_path().stat().st_mtime_ns
    assert main(["trace"]) == 0
    listing = capsys.readouterr().out
    assert recorded["tool"][:8] in listing and recorded["wish"][:8] in listing
    assert main(["trace", recorded["wish"][:8], "--explain"]) == 0
    explained = capsys.readouterr().out
    assert "ROUTE    wish" in explained and "wish list" in explained
    assert main(["trace", "--stats"]) == 0
    assert "env.diagnose_error" in capsys.readouterr().out
    assert default_db_path().stat().st_mtime_ns == before  # read-only: looking is not a use
    rows = sqlite3.connect(default_db_path()).execute("SELECT count(*) FROM traces").fetchone()
    assert rows[0] >= 2


def test_json_and_no_text_do_not_combine(recorded, capsys):
    assert main(["trace", recorded["tool"][:8], "--json", "--no-text"]) == 2
    assert "leave out --no-text" in capsys.readouterr().out


def test_trace_without_a_store_says_so(home, capsys):
    assert main(["trace"]) == 0
    assert "no trace store" in capsys.readouterr().out.lower()


# ------------------------------------------------------------------ replay
def test_replay_decides_again_without_running_or_writing(recorded, registry, monkeypatch):
    import vesper.core.executor as executor_module

    monkeypatch.setattr(executor_module.Executor, "execute", None)  # nothing may run
    conn = read_only()
    try:
        rows = harness.replayable(conn, 0.0)
        results = harness.replay(rows, conn, registry=registry, embedder=RealisticEmbedder())
    finally:
        conn.close()
    assert {r.trace_id for r in results} == set(recorded.values())
    assert all(r.vector_source == "stored" for r in results)  # the vector the decision saw
    assert not any(r.changed for r in results)  # same code, same decisions
    assert harness.summary(results)["changed"] == 0


def test_replay_reports_a_changed_decision(recorded, registry):
    conn = read_only()
    try:
        rows = harness.replayable(conn, 0.0)
    finally:
        conn.close()
    tampered = [dict(row, decision_detail=None, resolution_path="clarify") for row in rows[:1]]
    conn = read_only()
    try:
        (result,) = harness.replay(tampered, conn, registry=registry, embedder=RealisticEmbedder())
    finally:
        conn.close()
    assert result.stored.verdict == "clarify" and result.changed
    assert "clarify ->" in next(iter(harness.summary([result])["moves"]))


def test_replay_skips_rows_that_were_never_resolved(home):
    with TraceWriter(default_db_path()) as writer:
        writer.submit(TraceRecord(entry_point="cli", raw_text="what is x", route="model",
                                  resolution_path="none"))  # vesper ask: no resolution  # fmt: skip
        writer.submit(TraceRecord(entry_point="cli", raw_text="undo", executed="vesper.undo",
                                  resolution_path="none", match_score=None))  # fmt: skip
        # G2 (2026-11-28): a `vesper mcp serve` call is a preset (the other agent named the
        # tool); its words were never resolved, and replaying them counted 54 false changes
        writer.submit(TraceRecord(entry_point="mcp", raw_text="search hugging face for bert",
                                  resolution_path="trigger", matched_capability="hf.search",
                                  match_score=1.0, route="tool"))  # fmt: skip
        writer.flush()
    conn = read_only()
    try:
        assert harness.replayable(conn, 0.0) == []
    finally:
        conn.close()
