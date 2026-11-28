"""The first metrics report (eval/metrics.py): tool coverage counted honestly, and the feedback
analysis, from stored columns only. Every store here is a scratch one."""

from datetime import date, datetime

import pytest

from vesper.eval import metrics
from vesper.memory import sqlite as db
from vesper.memory.traces import TraceRecord, TraceWriter
from vesper.safety.redaction import Redactor

TODAY = date(2026, 10, 4)
TS = datetime(2026, 10, 3, 12).timestamp()


def row(id, **fields):
    base = {"id": id, "ts": TS, "entry_point": "cli", "route": None, "outcome": "executed",
            "executed": None, "model_calls": False}  # fmt: skip
    return base | fields


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"executed": "doc.convert@1.0.0", "route": "tool"}, "tool"),
        ({"executed": "fs.organise@1.0.0", "route": "action", "outcome": "nothing_to_do"}, "tool"),
        ({"outcome": "answered", "route": "model"}, "rule"),  # answered with no model call
        ({"outcome": "answered", "route": "model", "model_calls": True}, "model"),
        ({"outcome": "answered", "executed": "gemini/flash", "model_calls": True}, "model"),
        ({"executed": "doc.convert@1.0.0", "route": "tool", "model_calls": True}, "assisted"),
        ({"executed": "deck.compose@1.0.0", "route": "composite", "model_calls": True}, "assisted"),
        ({"executed": "image.ask@1.0.0", "route": "model", "model_calls": True}, "model"),
        ({"outcome": "answered", "route": "cache"}, "cache"),  # never coverage
        ({"outcome": "needs_input"}, "asked"),
        ({"outcome": "ambiguous", "route": "clarify"}, "asked"),
        ({"outcome": "no_capability", "route": "wish"}, "unmet"),
        ({"outcome": "declined"}, "stopped"),
        ({"outcome": "blocked"}, "stopped"),
        ({"outcome": "failed"}, "failed"),
        # W03: a stop (Ctrl+C or a crash), and a retry that found the change made, by rule
        ({"outcome": "interrupted", "executed": "fs.write_text@1.2.0"}, "stopped"),
        ({"outcome": "recovered", "route": "action"}, "rule"),
        ({"executed": "recover.settle"}, "own_command"),
        ({"outcome": "dry_run"}, "dry_run"),
        ({"outcome": None}, "unrecorded"),
        ({"outcome": "undone", "executed": "vesper.undo"}, "own_command"),
        ({"executed": "maintenance.health"}, "own_command"),
        ({"outcome": "answered", "compare": 1}, "compare"),
    ],
)
def test_every_request_is_one_kind(fields, expected):
    assert metrics.kind(row("x", **fields)) == expected


def test_coverage_is_zero_model_handling_over_every_request_the_person_made():
    rows = [
        row("t1", executed="doc.convert@1", route="tool"),
        row("t2", executed="fs.organise@1", route="action", entry_point="voice"),
        row("r1", outcome="answered", route="model"),
        row("m1", outcome="answered", route="model", model_calls=True),
        row("m2", outcome="answered", route="model", model_calls=True),
        row("c1", outcome="answered", route="cache"),
        row("w1", outcome="no_capability", route="wish"),
        row("f1", outcome="failed"),
        row("d1", outcome="dry_run"),  # not counted
        row("u1", outcome="undone", executed="vesper.undo"),  # vesper's own command
        row("a1", executed="pdf.index_and_rename@1", entry_point="trigger:downloads.new_pdf"),
    ]
    report = metrics.build(rows, today=TODAY, undo_by_capability={"fs.organise": (2, 1)})
    c = report.overall
    assert c.denominator == 8 and c.covered == 3  # t1, t2, r1
    assert c.rate == 3 / 8
    assert c.handled == 6 and c.rate_of_handled == 3 / 6  # the cache hit is handled, not covered
    assert report.ambient == {"trigger: tool": 1}
    assert report.excluded == {"own_command": 1}
    assert report.days_used == 1 and len(report.weeks) == 1
    assert metrics.fork(c.rate) == metrics.FORK[1][1]  # 37.5%: balanced
    assert report.feedback["undo"] == {"fs.organise": {"executed": 2, "undone": 1, "rate": 0.5}}
    text = metrics.format_report(report)
    assert "37.5% of 8 request(s)" in text and "fork: 15-40%" in text


def test_the_fork_reads_the_plans_bands():
    assert metrics.fork(0.41).startswith("above 40%")
    assert metrics.fork(0.40).startswith("15-40%")
    assert metrics.fork(0.15).startswith("below 15%")
    assert metrics.fork(None) == "no requests to measure"


def test_feedback_counts_re_asks_ratings_the_gate_and_false_hits():
    rows = [
        row("m1", outcome="answered", route="model", model_calls=True, re_asked=1),
        row("m2", outcome="answered", route="model", model_calls=True, explicit_feedback=1),
        row("c1", outcome="answered", route="cache", explicit_feedback=-1),
        row(
            "g1", executed="fs.organise@1", route="action", gate_required=1, gate_answer="approved"
        ),
        row("g2", outcome="declined", route="action", gate_required=1, gate_answer="rejected"),
    ]
    fb = metrics.build(rows, today=TODAY).feedback
    assert fb["re_asked"] == {"model_answers": 3, "re_asked": 1, "rate": 0.3333}
    assert fb["explicit"] == {"rated": 2, "good": 1, "bad": 1, "of_requests": 5,
                              "via": {"unrecorded": 2}}  # fmt: skip
    assert fb["cache"] == {"hits": 1, "false_hits": 1}
    assert fb["gate"] == {
        "asked": 2,
        "answers": {"approved": 1, "rejected": 1},
        "decline_rate": 0.5,
    }


def test_latency_leaves_out_the_persons_time_at_the_gate():
    rows = [
        row(
            "t1",
            executed="fs.organise@1",
            route="action",
            latency_ms_total=20_300,
            confirm_ms=20_000,
        ),
        row("t2", executed="doc.convert@1", route="tool", latency_ms_total=500),
    ]
    assert metrics.build(rows, today=TODAY).latency["tool"] == {"n": 2, "p50": 400, "p95": 500}


# ------------------------------------------------------------------ from a store
@pytest.fixture
def store(tmp_path):
    path = tmp_path / "traces.sqlite"
    top = {
        "tool": TraceRecord(entry_point="cli", raw_text="convert zebrafinch.pdf",
                            outcome="executed",
                            route="tool", executed="doc.convert@1.0.0", tier="tool"),
        "assisted": TraceRecord(entry_point="voice", raw_text="find a paper", outcome="executed",
                                route="tool", executed="arxiv.search@1.1.0", tier="tool"),
        "shadowed": TraceRecord(entry_point="cli", raw_text="convert b.pdf", outcome="executed",
                                route="tool", executed="doc.convert@1.0.0", tier="tool"),
        "undone": TraceRecord(entry_point="cli", raw_text="organise", outcome="executed",
                              route="action", executed="fs.organise@1.0.0", tier="action",
                              undone=True),
        "imported": TraceRecord(entry_point="import:claude", raw_text="old", is_bootstrap=True,
                                outcome="answered", route="model", tier="hosted"),
    }  # fmt: skip
    interpreter = TraceRecord(entry_point="voice", parent_id=top["assisted"].id,
                              executed="interpreter@interpret-3", tier=None)  # fmt: skip
    provider = TraceRecord(entry_point="voice", parent_id=interpreter.id,
                           executed="gemini/flash-lite", tier="hosted")  # fmt: skip
    shadow = TraceRecord(entry_point="cli", parent_id=top["shadowed"].id, is_shadow=True,
                         executed="groq/oss", tier="hosted")  # fmt: skip
    with TraceWriter(path, redactor=Redactor()) as writer:
        for record in [*top.values(), interpreter, provider, shadow]:
            writer.submit(record)
        writer.flush()
    conn = db.connect(path, read_only=True)
    yield conn, {name: record.id for name, record in top.items()}
    conn.close()


def test_a_model_call_anywhere_in_the_tree_counts_and_a_shadow_never_does(store):
    conn, ids = store
    rows = {r["id"]: r for r in metrics.load(conn)}
    assert ids["imported"] not in rows  # live only
    assert rows[ids["assisted"]]["model_calls"]  # a grandchild provider call
    assert not rows[ids["shadowed"]]["model_calls"]  # the shadow is not part of handling
    assert metrics.kind(rows[ids["assisted"]]) == "assisted"
    assert metrics.kind(rows[ids["tool"]]) == "tool"
    assert metrics.undo_counts(conn) == {"fs.organise": (1, 1)}


def test_ratings_say_their_channel_and_shadows_are_counted_against_their_draws(tmp_path):
    """Feature 11 (2026-10-18): how each rating was given, and shadow runs written against the
    answers sampled for one (a sample whose shadow never wrote its row still counts)."""
    from vesper.core import feedback

    path = tmp_path / "traces.sqlite"

    def answer(sampled):
        return TraceRecord(entry_point="ui", raw_text="what is a heap", outcome="answered",
                           route="model", tier="hosted", executed="gemini/flash",
                           decision_detail={"shadow": {"rate": 0.05, "rung_above": "groq/oss",
                                                       "sampled": sampled}})  # fmt: skip

    shadowed, lost, unsampled = answer(True), answer(True), answer(False)
    # C1 (2026-11-27): an answer never drawn says why, and is counted by that reason
    reply = TraceRecord(entry_point="ui", raw_text="hi", outcome="answered", route="model",
                        tier="hosted", executed="gemini/flash",
                        decision_detail={"shadow": {"eligible": False,
                                                    "why": "interpreter_reply"}})  # fmt: skip
    tool = TraceRecord(entry_point="ui", raw_text="convert a.pdf", outcome="executed",
                       route="tool", executed="doc.convert@1", tier="tool")  # fmt: skip
    shadow = TraceRecord(entry_point="ui", parent_id=shadowed.id, is_shadow=True,
                         executed="groq/oss", tier="hosted")  # fmt: skip
    with TraceWriter(path, redactor=Redactor()) as writer:
        for record in (shadowed, lost, unsampled, reply, tool, shadow):
            writer.submit(record)
        writer.flush()
        feedback.rate(writer, tool.id, 1, "key")
        feedback.rate(writer, shadowed.id, -1, "voice")
        writer.flush()
    conn = db.connect(path, read_only=True)
    try:
        report = metrics.build(metrics.load(conn), today=TODAY)
    finally:
        conn.close()
    assert report.feedback["explicit"]["via"] == {"key": 1, "voice": 1}
    assert report.feedback["shadows"] == {"written": 1, "drawn": 3, "sampled": 2,
                                          "not_drawn": {"interpreter_reply": 1}}  # fmt: skip
    text = metrics.format_report(report)
    assert "(1 good, 1 bad): by key 1, voice 1" in text
    assert "1 written; 2 of 3 answers sampled since the draw is recorded" in text
    assert "never drawn: 1 (interpreter_reply 1)" in text


def test_the_loader_reads_no_words(store):
    conn, _ = store
    for found in metrics.load(conn):
        assert "raw_text" not in found and "output_text" not in found and "error" not in found
        # a word only the request holds (a capability id like doc.convert is not its words)
        assert "zebrafinch" not in " ".join(str(v) for v in found.values())


def test_the_command_reports_and_records_counts_only(tmp_path, monkeypatch, capsys):
    import json

    from vesper.cli.main import main
    from vesper.eval import results
    from vesper.memory.traces import default_db_path

    monkeypatch.setenv("VESPER_HOME", str(tmp_path / "home"))
    with TraceWriter(default_db_path(), redactor=Redactor()) as writer:
        writer.submit(TraceRecord(entry_point="cli", raw_text="convert zebrafinch.pdf",
                                  outcome="executed", route="tool", executed="doc.convert@1",
                                  tier="tool"))  # fmt: skip
        writer.submit(TraceRecord(entry_point="voice", raw_text="what is a zebrafinch",
                                  outcome="answered", route="model", tier="hosted"))  # fmt: skip
        writer.flush()
    assert main(["metrics", "--json", "--record", "--note", "test"]) == 0
    out = capsys.readouterr().out
    data = json.loads(out)
    # the conversion was handled with no model; the spoken question was answered by one
    assert data["coverage"]["requests"] == 2 and data["coverage"]["tool_coverage"] == 0.5
    assert "zebrafinch" not in out
    recorded = results.read(results.RESULTS.with_name("metrics.jsonl"))
    assert recorded[-1]["note"] == "test" and recorded[-1]["coverage"]["covered"] == 1
