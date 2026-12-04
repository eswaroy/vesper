"""Calibrating the resolver's score on live outcomes (top-tier C4)."""

import math

import pytest

from vesper.eval import calibration as cal
from vesper.memory import sqlite as db
from vesper.memory.traces import TraceRecord, TraceWriter, request_hash
from vesper.safety.redaction import Redactor


# ------------------------------------------------------------------ the statistics
def test_the_upper_bound_is_clopper_pearsons():
    assert cal.upper_bound(0, 30, confidence=0.9) == pytest.approx(1 - 0.1 ** (1 / 30), abs=1e-6)
    assert cal.upper_bound(0, 0) == 1.0  # nothing seen promises nothing
    assert cal.upper_bound(5, 5) == 1.0
    # one wrong in twenty: the exact one-sided bound, checked against its definition
    bound = cal.upper_bound(1, 20, confidence=0.9)
    tail = sum(math.comb(20, k) * bound**k * (1 - bound) ** (20 - k) for k in range(2))
    assert tail == pytest.approx(0.1, abs=1e-6)


def point(score, lead, right, *, verdict="dispatch", **extra):
    return cal.Point(score=score, lead=lead, verdict=verdict, top="a.b", right=right, **extra)


def test_a_rule_is_certified_only_while_every_rule_before_it_on_the_path_is():
    points = [point(0.90, 0.2, True)] * 40 + [point(0.79, 0.2, False)] * 3
    steps = cal.certify(points, [(0.85, 0.05), (0.80, 0.05), (0.78, 0.05), (0.76, 0.05)],
                        alpha=0.10, confidence=0.9)  # fmt: skip
    assert [s["certified"] for s in steps] == [True, True, False, False]
    assert steps[2]["dispatched"] == 43 and steps[2]["wrong"] == 3
    # the last rule's own bound is no business of the result: the sequence stopped before it
    assert steps[3]["bound"] is not None and not steps[3]["certified"]


def test_the_first_rule_failing_certifies_nothing():
    points = [point(0.9, 0.2, True)] * 5 + [point(0.9, 0.2, False)]
    steps = cal.certify(points, [(0.80, 0.05), (0.78, 0.05)], alpha=0.05, confidence=0.9)
    assert not any(s["certified"] for s in steps)


def test_a_lone_capability_counts_as_a_full_lead():
    steps = cal.certify([point(0.9, None, True)] * 30, [(0.8, 0.05)], alpha=0.1, confidence=0.9)
    assert steps[0]["dispatched"] == 30


def test_the_conformal_floor_keeps_the_stated_share_of_wanted_capabilities():
    scores = [0.60 + 0.01 * i for i in range(39)]  # 39 positives
    floor = cal.conformal_floor(scores, miss=0.1)
    k = math.floor(0.1 * 40) + 1
    assert floor == pytest.approx(sorted(scores)[k - 1])
    below = sum(1 for s in scores if s < floor)
    assert below / (len(scores) + 1) <= 0.1
    assert cal.conformal_floor(scores[:5], miss=0.1) is None  # too few to promise anything


def test_platt_scaling_reads_score_and_lead_and_lowers_the_calibration_error():
    import random

    rng = random.Random(0)
    points = []
    for _ in range(400):
        score, lead = rng.uniform(0.6, 0.95), rng.uniform(0.0, 0.2)
        chance = 1 / (1 + math.exp(-(30 * (score - 0.82) + 10 * lead)))
        points.append(point(score, lead, rng.random() < chance))
    model = cal.Platt.fit(points)
    assert 0.0 <= model.probability(0.9, 0.2) <= 1.0
    assert model.probability(0.9, 0.2) > model.probability(0.7, 0.0)
    held = cal.cross_fitted(points, folds=5, seed=0)
    assert len(held) == len(points)
    raw = cal.ece([p.score for p in points], [p.right for p in points])
    fitted = cal.ece(held, [p.right for p in points])
    assert fitted < raw
    assert set(model.as_dict()) == {"intercept", "score", "lead"}


# ------------------------------------------------------------------ the labels
def row(text, **fields):
    defaults = {"entry_point": "cli", "sensitivity": "NORMAL", "raw_text": text}
    return TraceRecord(**(defaults | fields))


@pytest.fixture
def store(tmp_path):
    detail = {"candidates": [["doc.convert", 0.81], ["pdf.extract_text", 0.7]]}
    rows = {
        "ran": row("convert a.pdf to word", outcome="executed", executed="doc.convert@1.1.0",
                   resolution_path="embedding", decision_detail=detail),
        "answered": row("what is a pdf", outcome="answered", route="model",
                        executed="gemini/flash", resolution_path="none", decision_detail=detail),
        "wish": row("email it", outcome="no_capability", route="wish", resolution_path="none",
                    decision_detail=detail),
        "declined": row("convert b.pdf", outcome="declined", executed="doc.convert@1.1.0",
                        resolution_path="embedding", decision_detail=detail),
        "undone": row("tidy downloads", outcome="undone", executed="fs.organise@1.0.0",
                      resolution_path="trigger"),
        "reasked": row("what is a docx", outcome="answered", executed="gemini/flash",
                       implicit_signals={"re_asked": True}, resolution_path="none"),
        "rated_bad": row("convert c.pdf", outcome="executed", executed="doc.convert@1.1.0",
                         explicit_feedback=-1, resolution_path="embedding"),
        "failed": row("convert d.pdf", outcome="failed", executed="doc.convert@1.1.0"),
        "dry": row("convert e.pdf", outcome="dry_run"),
        "vesper": row("undo", outcome="executed", executed="vesper.undo"),
        "shadow": row("what is a pdf", outcome="answered", is_shadow=True),
        "trigger": row("a file came", entry_point="trigger:downloads", outcome="executed",
                       executed="pdf.index_and_rename@1.0.0"),
        "imported": row("old question", entry_point="import:claude", is_bootstrap=True),
        "held": row("a held-out question", outcome="answered", executed="gemini/flash"),
    }  # fmt: skip
    path = tmp_path / "traces.sqlite"
    with TraceWriter(path, redactor=Redactor()) as writer:
        for record in rows.values():
            writer.submit(record)
        writer.flush()
    conn = db.connect(path, read_only=True)
    yield conn, {name: record.id for name, record in rows.items()}
    conn.close()


def test_labels_come_from_what_the_person_did_and_nothing_else(store):
    conn, ids = store
    held = request_hash("a held-out question", Redactor())
    found = {label.trace_id: label for label in cal.labels(conn, exclude_hashes={held})}
    by = {name: found.get(trace) for name, trace in ids.items()}
    assert by["ran"].wanted == "doc.convert" and by["ran"].source == "executed"
    assert by["ran"].offered == frozenset({"doc.convert", "pdf.extract_text"})
    assert by["answered"].wanted == "" and by["wish"].wanted == ""
    assert by["declined"].wanted is None and by["declined"].refused == "doc.convert"
    assert by["undone"].refused == "fs.organise"
    # a re-asked answer, a bad rating, a failure, a dry run, vesper's own command, a shadow,
    # a trigger, the imported history and the held-out slice say nothing about the score
    for name in ("reasked", "rated_bad", "failed", "dry", "vesper", "shadow", "trigger",
                 "imported", "held"):  # fmt: skip
        assert by[name] is None, name


def test_a_label_holds_ids_and_hashes_never_words(store):
    conn, _ = store
    for label in cal.labels(conn):
        assert "pdf" not in repr(label).replace("pdf.extract_text", "")


# ------------------------------------------------------------------ deciding again
class StubResolver:
    """Stands in for today's resolver: a fixed resolution per text."""

    def __init__(self, outcomes):
        self.outcomes = outcomes

    def resolve(self, text, vector, *, sensitivity=None):
        return self.outcomes[text]


def resolution(verdict, ranked, *, triggers=(), lead="auto"):
    from types import SimpleNamespace

    from vesper.core.resolver import Verdict

    matches = tuple(SimpleNamespace(spec=SimpleNamespace(id=i), score=s) for i, s in ranked)
    if lead == "auto":
        lead = ranked[0][1] - ranked[1][1] if len(ranked) > 1 else None
    return SimpleNamespace(verdict=Verdict(verdict), candidates=matches, triggers=triggers,
                           lead=lead)  # fmt: skip


def label(wanted, *, refused=None, offered=("a.one",)):
    return cal.Label(trace_id="t", text_hash="h", wanted=wanted, refused=refused,
                     source="executed", offered=frozenset(offered))  # fmt: skip


def test_deciding_again_marks_the_top_right_only_when_it_was_wanted():
    resolver = StubResolver({"x": resolution("clarify", [("a.one", 0.78), ("a.two", 0.7)])})
    right = cal.decide(label("a.one"), "x", [0.0], None, resolver, wanted_score=0.78)
    assert right.right and right.lead == pytest.approx(0.08) and right.wanted_score == 0.78
    other = cal.decide(label("a.two"), "x", [0.0], None, resolver, wanted_score=0.7)
    assert not other.right and other.wanted_score == 0.7
    assert not cal.decide(label(None, refused="a.one"), "x", [0.0], None, resolver).right


def test_nothing_wanted_counts_only_when_the_capability_was_offered_then():
    resolver = StubResolver({"x": resolution("dispatch", [("a.new", 0.9), ("a.two", 0.6)])})
    # a.new did not exist when the person accepted a plain answer: their answer says nothing
    assert cal.decide(label("", offered=("a.old",)), "x", [0.0], None, resolver) is None
    kept = cal.decide(label("", offered=("a.new",)), "x", [0.0], None, resolver)
    assert kept is not None and not kept.right and kept.nothing_wanted


def test_a_trigger_or_no_ranking_is_not_the_scores_decision():
    resolver = StubResolver({
        "t": resolution("dispatch", [("a.one", 0.6)], triggers=("a.one",)),
        "n": resolution("no_capability", []),
    })  # fmt: skip
    assert cal.decide(label("a.one"), "t", [0.0], None, resolver) is None
    assert cal.decide(label("a.one"), "n", [0.0], None, resolver) is None


# ------------------------------------------------------------------ the report
def test_the_measure_states_todays_bound_the_path_and_the_asking_band():
    points = (
        [point(0.9, 0.2, True, wanted_score=0.9)] * 20
        + [cal.Point(0.78, 0.1, "clarify", "a.b", False, nothing_wanted=True)] * 6
        + [cal.Point(0.78, 0.1, "clarify", "a.b", True, wanted_score=0.78)] * 2
        + [cal.Point(0.72, 0.1, "no_capability", "a.b", False, wanted_score=0.7)] * 3
    )
    report = cal.measure(points, alpha=0.1, confidence=0.9, miss=0.1)
    assert report["labelled"] == 31 and report["right"] == 22
    assert report["today"]["dispatched"] == 20 and report["today"]["wrong"] == 0
    bound = cal.upper_bound(0, 20, confidence=0.9)
    assert report["today"]["bound"] == pytest.approx(bound, abs=1e-4)
    asking = report["asking"]
    assert asking["asked"] == 8 and asking["nothing_wanted"] == 6 and asking["top_right"] == 2
    assert asking["positives"] == 25 and asking["caught_by_floor"] == 22
    assert set(report) >= {"ece_raw", "ece_platt", "platt", "paths", "certified"}
    import json

    json.dumps(report)  # numbers and ids only: it is recorded as is


def test_the_report_says_the_promise_and_the_questions_in_plain_numbers():
    points = [point(0.9, 0.2, True, wanted_score=0.9)] * 30 + [
        point(0.78, 0.1, False, verdict="clarify", nothing_wanted=True)
    ] * 5
    text = cal.format_report(cal.measure(points))
    assert "30 dispatched by score, 0 wrong" in text
    assert "at most 7.4%" in text  # 0 of 30 at 90%: 1 - 0.1 ** (1 / 30)
    assert "5 of 5 questions were needless" in text
    assert "no looser rule is certified" in text or "certified:" in text


# ------------------------------------------------------------------ vesper calibrate
def _args(**fields):
    import argparse

    defaults = {"json": False, "record": False, "note": "", "alpha": 0.05, "confidence": 0.9,
                "miss": 0.1}  # fmt: skip
    return argparse.Namespace(**(defaults | fields))


def test_the_command_without_a_store_says_so(tmp_path, monkeypatch, capsys):
    from vesper.cli import calibrate

    monkeypatch.setattr(calibrate, "_store_path", lambda: tmp_path / "none.sqlite")
    assert calibrate._run(_args()) == 0
    assert "no trace store" in capsys.readouterr().out.lower()


def test_the_command_reads_the_store_and_records_only_when_asked(
    store, tmp_path, monkeypatch, capsys
):
    from vesper.cli import calibrate
    from vesper.eval import results

    conn, _ = store
    seen = {}

    def points(connection, exclude):
        seen["exclude"] = exclude
        return [point(0.9, 0.2, True, wanted_score=0.9)] * 3

    monkeypatch.setattr(calibrate, "_store_path", lambda: tmp_path / "traces.sqlite")
    monkeypatch.setattr(calibrate, "_points", points)
    monkeypatch.setattr(calibrate, "_excluded", lambda: {"held"})
    target = tmp_path / "calibration.jsonl"
    monkeypatch.setattr(calibrate, "_results_path", lambda: target)
    assert calibrate._run(_args()) == 0
    assert seen["exclude"] == {"held"} and not target.exists()
    assert calibrate._run(_args(record=True, note="first")) == 0
    recorded = results.read(target)
    assert recorded[0]["labelled"] == 3 and recorded[0]["note"] == "first"
    assert "3 dispatched by score" in capsys.readouterr().out
