"""The talk plan's instruments (step 1 of documents/understanding-permission-memory-plan.md,
packages U0, P0 and M0, 2026-12-18): what the reader made of a request, measured without a word
of it, and the "understanding" section of ``vesper metrics`` that counts it.

Section 1 of the plan counted these once with a scratch script that read the words in memory.
From now on the request path records the request's form and length beside the reading (a
label and a number), so the metrics need no words to count them again.
"""

from datetime import date, datetime
from types import SimpleNamespace

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok
from vesper.core import interpreter
from vesper.eval import metrics
from vesper.memory import sqlite as db
from vesper.memory.traces import TraceRecord, TraceWriter
from vesper.safety.redaction import Redactor

TODAY = date(2026, 12, 18)
NOON = datetime(2026, 12, 18, 12, 0).timestamp()


# ------------------------------------------------------------------ the request's form
@pytest.mark.parametrize(
    ("text", "form"),
    [
        ("open excel and start a blank workbook", "instruction"),
        ("make a grocery list spreadsheet with milk and eggs", "instruction"),
        ("what is a heap", "question"),
        ("okay", "acknowledgement"),
        ("thank you vesper", "acknowledgement"),
        ("hello", "greeting"),
        ("good morning vesper", "greeting"),
    ],
)
def test_the_form_of_a_request_is_read_by_rule(text, form):
    found, words = interpreter.request_form(text)
    assert found == form and words == len(text.split())


def test_the_reading_records_the_form_and_the_length_never_the_words(tmp_path, monkeypatch):
    import test_interpreter as path
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry
    from vesper.core.resolver import Resolver
    from vesper.memory.traces import TraceStore

    monkeypatch.setattr(Resolver, "resolve", lambda self, text, vector, **kw: path.nothing())
    registry = Registry.load(embedder=RealisticEmbedder())
    recorder = Recorder({GEMINI_HOST: ok('{"kind": "chat", "reply": "Sure."}'),
                         GROQ_HOST: ok("{}")})  # fmt: skip
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        world = SimpleNamespace(writer=writer, store=store, tmp=tmp_path)
        outcome = path.request(world, registry, "start the zebrafinch workbook please", recorder)
        reading = store.get(outcome.trace_id)["decision_detail"]["interpreter"]
    assert reading["form"] == "instruction" and reading["words"] == 5
    assert "zebrafinch" not in str(reading)


# ------------------------------------------------------------------ the metrics, from rows
def row(rid, **fields):
    base = {"id": rid, "ts": NOON, "entry_point": "ui", "outcome": "answered", "route": "model",
            "executed": "gemini/flash", "tier": "hosted", "model_calls": True}  # fmt: skip
    return base | fields


def reading(rid, kind, form="instruction", words=6, **fields):
    return row(rid, reading=kind, reading_form=form, reading_words=words, **fields)


def test_instructions_answered_with_a_sentence_are_counted_apart_from_greetings():
    rows = [
        reading("a", "chat"),
        reading("b", "wish", outcome="no_capability", route="wish"),
        reading("c", "chat", form="greeting", words=1),
        reading("d", "chat", form="instruction", words=2),  # too short to count
        reading(
            "e",
            "capability",
            outcome="executed",
            route="tool",
            executed="app.open@1.3.0",
            resolution_path="model",
        ),
        reading("f", "answer", form="question"),
        reading("g", "chat", form=None, words=None),  # read before the form was recorded
        reading("h", "chat", reading_template=1),  # core/missing.py's "say it like this"
        reading("i", "chat", reading_rule=1, form="instruction"),  # a rule's reply
    ]
    found = metrics.build(rows, today=TODAY).understanding
    assert found["readings"] == 9
    assert found["reading_kinds"] == {"answer": 1, "capability": 1, "chat": 6, "wish": 1}
    assert found["instructions"] == {"read": 5, "answered_with_a_sentence": 4,
                                     "by_the_model": 2, "said_how_to_phrase_it": 1,
                                     "a_rules_reply": 1, "form_unrecorded": 1}  # fmt: skip
    assert found["said_how_to_phrase_it"] == 1


def test_the_screen_its_refusals_and_refused_calls_are_counted_by_kind():
    rows = [
        row(
            "a",
            screen=1,
            screen_steps=1,
            outcome="executed",
            route="action",
            executed="ui.act@1.0.1",
        ),
        row(
            "b",
            screen=1,
            screen_steps=0,
            screen_refused="not_sent",
            screen_refused_kinds='{"email": 1}',
            outcome="no_capability",
        ),
        row(
            "c",
            screen=1,
            screen_steps=0,
            screen_refused="local_only",
            screen_refused_kinds='{"email": 2, "phone": 1}',
        ),
        row("d"),
    ]
    refused_calls = {"b": [{"to": "gemini/x", "level": "HIGH", "ceiling": "NORMAL",
                            "kinds": {"email": 1}}],
                     "e": [{"to": "groq/y", "level": "HIGH", "ceiling": "NORMAL",
                            "kinds": {"personal:health": 1}}]}  # fmt: skip
    found = metrics.build(rows, today=TODAY, refused_calls=refused_calls).understanding
    assert found["screen"] == {"read": 3, "planned": 1, "refused": {"local_only": 1, "not_sent": 1},
                               "kinds": {"email": 2, "phone": 1}}  # fmt: skip
    # "e" is not one of these requests: only the person's own requests are counted
    assert found["refused_calls"] == {"requests": 1, "kinds": {"email": 1},
                                      "to": {"gemini/x": 1}}  # fmt: skip


def test_model_chosen_runs_plans_and_memory_are_counted():
    rows = [
        row(
            "a",
            resolution_path="model",
            outcome="executed",
            route="tool",
            executed="app.open@1.3.0",
        ),
        row(
            "b", resolution_path="model", outcome="failed", route="tool", executed="app.open@1.3.0"
        ),
        row("c", plan_outcome="none"),
        row("d", plan_outcome="planned"),
        row("e", conv_shown=2, conv_withheld=3),
        row("f", conv_shown=4, conv_withheld=0),
    ]
    found = metrics.build(rows, today=TODAY).understanding
    assert found["chosen_by_a_model"] == {"executed": 1, "failed": 1}
    assert found["plans"] == {"none": 1, "planned": 1}
    assert found["memory"] == {"answers": 2, "with_turns_withheld": 1, "turns_shown": 6,
                               "turns_withheld": 3}  # fmt: skip


def test_a_quick_retry_follows_an_instruction_that_ran_nothing_at_the_same_front_door():
    rows = [
        row("a", ts=NOON, instructed=1, outcome="no_capability", route="wish"),
        row(
            "b",
            ts=NOON + 30,
            instructed=1,
            outcome="executed",
            route="tool",
            executed="app.open@1.3.0",
        ),  # 30 s later, the page again: a retry
        row("c", ts=NOON + 400, instructed=1, outcome="answered"),
        row("d", ts=NOON + 430, entry_point="cli", instructed=1),  # another front door
        row("e", ts=NOON + 900, instructed=0, outcome="answered"),  # a question, not counted
        row(
            "f",
            ts=NOON + 920,
            instructed=1,
            outcome="executed",
            route="tool",
            executed="doc.convert@1",
        ),
    ]
    found = metrics.build(rows, today=TODAY).understanding
    assert found["quick_retries"] == {"instructions_that_ran_nothing": 3, "retried": 1,
                                      "within_s": 90}  # fmt: skip


def test_the_report_says_the_understanding_lines():
    rows = [reading("a", "chat"), row("b", screen=1, screen_steps=0, screen_refused="not_sent",
                                      screen_refused_kinds='{"email": 1}')]  # fmt: skip
    text = metrics.format_report(metrics.build(rows, today=TODAY))
    assert "understanding" in text
    assert "instructions answered with a sentence  1 of 1" in text
    assert "refused 1 (not sent 1): email 1" in text


# ------------------------------------------------------------------ from a store, no words
def test_the_loader_reads_the_measures_and_never_a_word(tmp_path):
    from vesper.core.cascade import VerifiedResult
    from vesper.core.orchestrator import model_call_records
    from vesper.safety.sensitivity import EgressBlockedError, EgressGate, Sensitivity

    gate = EgressGate(Redactor())
    asked = TraceRecord(
        entry_point="ui", raw_text="open the zebrafinch sheet", outcome="no_capability",
        route="wish", sensitivity="NORMAL",
        side_effect_detail={"moods": ["instruction"]},
        decision_detail={
            "interpreter": {"kind": "wish", "form": "instruction", "words": 4,
                            "notes": ["ProviderError: zebrafinch upstream said no"]},
            "screen": {"app": "excel", "controls": 3, "steps": 0, "replied": False,
                       "refused": {"why": "not_sent", "to": ["gemini/x"], "level": "HIGH",
                                   "kinds": {"email": 1}}},
            "conversation": {"shown": 1, "withheld": 2},
        },
    )  # fmt: skip
    refusal = EgressBlockedError(gate.classify("zebrafinch@example.com"), "gemini/x",
                                 Sensitivity.NORMAL)  # fmt: skip
    result = VerifiedResult(None, None, None, (), False, None, False, refusal, "refused",
                            refusals=(refusal,))  # fmt: skip
    call = SimpleNamespace(
        result=result,
        refused=None,
        messages=(),
        cost=SimpleNamespace(estimates_usd={}, as_trace_detail=lambda: {}),
    )
    helper = model_call_records(asked, executed="screen@screen-1", call=call, duration_ms=1.0,
                                params={})  # fmt: skip
    path = tmp_path / "traces.sqlite"
    with TraceWriter(path, redactor=Redactor()) as writer:
        for record in (asked, *helper):
            writer.submit(record)
        writer.flush()
    conn = db.connect(path, read_only=True)
    try:
        rows = metrics.load(conn)
        refused = metrics.refused_calls(conn)
    finally:
        conn.close()
    (loaded,) = rows
    assert loaded["reading"] == "wish" and loaded["reading_form"] == "instruction"
    assert loaded["screen_refused"] == "not_sent" and loaded["instructed"] == 1
    assert loaded["conv_withheld"] == 2
    assert refused == {asked.id: [refusal.as_trace_detail()]}
    assert "zebrafinch" not in str(rows) and "zebrafinch" not in str(refused)
