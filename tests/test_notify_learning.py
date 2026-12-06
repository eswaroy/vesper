"""F1: one learned decision in the notify policy, hold for the digest or say now (top-tier F1).

It can only make vesper quieter: it is asked only after the rules said now, a held notice is said
when the digest window ends, urgent kinds are never held, and exploration only ever says what the
rules allowed. Every decision is logged with its propensity. Shadow until its gate passes.
"""

import json
import random
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pytest

from vesper.core import notifylearn as nl
from vesper.core.attention import Attention, Notice
from vesper.memory.attention import AttentionStore

NOON = datetime(2026, 11, 4, 12, tzinfo=ZoneInfo("UTC")).timestamp()


class Writer:
    def __init__(self):
        self.rows = []

    def submit(self, record):
        self.rows.append(record)
        return True

    def durable(self, trace_id):
        return True


def hub(tmp_path, now, model=None):
    shown = []
    if model is not None:
        nl.save(model, tmp_path / "learned.json")
    factory = lambda: AttentionStore(tmp_path / "attention.sqlite")  # noqa: E731
    attention = Attention(factory, Writer(), toast=lambda t, b: shown.append(t),
                          clock=lambda: now[0], paused=lambda: False,
                          learned=lambda: nl.load(tmp_path / "learned.json"),
                          rng=random.Random(1))  # fmt: skip
    return attention, factory, shown


def never_acted_on() -> nl.Model:
    """A model that rates every notice unlikely to be acted on."""
    return nl.Model(weights=[0.0] * len(nl.NAMES), bias=-6.0, trained_at=NOON, gate={})


# ------------------------------------------------------------------ features and the model
def test_features_are_numbers_in_a_fixed_order_and_name_no_content():
    x = nl.features("ci.finished", NOON, zone="UTC", delivered_last_hour=2, minutes_since_kind=30)
    assert len(x) == len(nl.NAMES) and all(isinstance(v, float) for v in x)
    assert x[nl.NAMES.index("kind=ci.finished")] == 1.0
    assert sum(x[i] for i, n in enumerate(nl.NAMES) if n.startswith("kind=")) == 1.0


def test_the_model_is_json_never_a_pickle(tmp_path):
    model = nl.Model(weights=[0.5] * len(nl.NAMES), bias=0.1, trained_at=NOON, gate={"x": 1})
    nl.save(model, tmp_path / "m.json")
    assert json.loads((tmp_path / "m.json").read_text(encoding="utf-8"))["bias"] == 0.1
    assert nl.load(tmp_path / "m.json") == model
    assert nl.load(tmp_path / "missing.json") is None


def test_a_model_for_other_features_is_never_used(tmp_path):
    (tmp_path / "m.json").write_text(json.dumps({"names": ["old"], "weights": [1.0], "bias": 0,
                                                 "trained_at": 0, "gate": {}}),
                                     encoding="utf-8")  # fmt: skip
    assert nl.load(tmp_path / "m.json") is None


def test_fit_learns_which_kinds_are_acted_on():
    rng = np.random.default_rng(0)
    rows, labels = [], []
    for _ in range(300):
        kind = "ci.finished" if rng.random() < 0.5 else "trigger.notice"
        rows.append(nl.features(kind, NOON, zone="UTC", delivered_last_hour=0,
                                minutes_since_kind=60))  # fmt: skip
        labels.append(int(kind == "ci.finished" and rng.random() < 0.9))
    model = nl.fit(rows, labels, [1.0] * len(rows))
    ci = model.p(nl.features("ci.finished", NOON, zone="UTC", delivered_last_hour=0,
                             minutes_since_kind=60))  # fmt: skip
    trig = model.p(nl.features("trigger.notice", NOON, zone="UTC", delivered_last_hour=0,
                               minutes_since_kind=60))  # fmt: skip
    assert ci > 0.7 and trig < 0.15


# ------------------------------------------------------------------ the decision
def test_without_a_model_nothing_changes():
    d = nl.decide(None, [0.0] * len(nl.NAMES), mode="on", rng=random.Random(0))
    assert not d.hold and not d.would_hold and d.propensity == 1.0 and d.p is None


def test_in_shadow_it_only_records_what_it_would_hold():
    d = nl.decide(never_acted_on(), [0.0] * len(nl.NAMES), mode="shadow", rng=random.Random(0))
    assert d.would_hold and not d.hold and d.propensity == 1.0


def test_switched_on_it_holds_and_explores_only_by_saying_what_the_rules_allowed():
    rng = random.Random(3)
    decisions = [nl.decide(never_acted_on(), [0.0] * len(nl.NAMES), mode="on", rng=rng)
                 for _ in range(2000)]  # fmt: skip
    held = [d for d in decisions if d.hold]
    said = [d for d in decisions if not d.hold]
    assert all(d.propensity == pytest.approx(1 - nl.EPSILON) for d in held)
    assert all(d.explored and d.propensity == pytest.approx(nl.EPSILON) for d in said)
    assert 0.02 < len(said) / len(decisions) < 0.08


# ------------------------------------------------------------------ inside the policy
def test_a_held_notice_waits_for_the_digest_window_then_is_said(tmp_path):
    now = [NOON]
    attention, factory, shown = hub(tmp_path, now, never_acted_on())
    with factory() as store:
        store.configure(learned="on", digest_minutes=30)
    attention.rng = random.Random(99)  # a seed whose first draw does not explore
    n = attention.offer(Notice("ci", "ci.finished", now[0], now[0] + 12 * 3600))
    assert attention.flush() == [] and shown == []
    with factory() as store:
        row = store.get(n)
        assert row["reason"] == "learned_digest"
        logged = json.loads(row["learned_json"])
        assert logged["hold"] and logged["propensity"] == pytest.approx(1 - nl.EPSILON)
    now[0] += 31 * 60
    assert attention.flush() == [n] and len(shown) == 1


def test_the_decision_is_made_once_per_notice(tmp_path):
    now = [NOON]
    attention, factory, _ = hub(tmp_path, now, never_acted_on())
    with factory() as store:
        store.configure(learned="on")
    n = attention.offer(Notice("ci", "ci.finished", now[0], now[0] + 12 * 3600))
    attention.flush()
    with factory() as store:
        first = store.get(n)["learned_json"]
    for _ in range(5):
        now[0] += 20
        attention.flush()
    with factory() as store:
        assert store.get(n)["learned_json"] == first


def test_urgent_kinds_are_never_held(tmp_path):
    now = [NOON]
    attention, factory, shown = hub(tmp_path, now, never_acted_on())
    with factory() as store:
        store.configure(learned="on", urgent=["reminder.due"])
    n = attention.offer(Notice("r", "reminder.due", now[0], now[0] + 3600))
    assert attention.flush() == [n] and shown
    with factory() as store:
        assert store.get(n)["learned_json"] is None


def test_in_shadow_every_notice_is_said_as_the_rules_say_and_the_decision_is_logged(tmp_path):
    now = [NOON]
    attention, factory, shown = hub(tmp_path, now, never_acted_on())
    n = attention.offer(Notice("ci", "ci.finished", now[0], now[0] + 12 * 3600))
    assert attention.flush() == [n] and shown  # shadow is the default
    with factory() as store:
        logged = json.loads(store.get(n)["learned_json"])
    assert logged["would_hold"] and not logged["hold"] and logged["mode"] == "shadow"
    assert len(logged["x"]) == len(nl.NAMES)


def test_it_is_never_asked_when_the_rules_already_hold_a_notice(tmp_path):
    now = [datetime(2026, 11, 4, 23, tzinfo=ZoneInfo("UTC")).timestamp()]
    attention, factory, shown = hub(tmp_path, now, never_acted_on())
    with factory() as store:
        store.configure(quiet_start="22:00", quiet_end="08:00", zone="UTC")
    n = attention.offer(Notice("ci", "ci.finished", now[0], now[0] + 12 * 3600))
    assert attention.flush() == []
    with factory() as store:
        assert store.get(n)["learned_json"] is None and store.get(n)["reason"] == "quiet_hours"


def test_switching_it_on_refuses_until_its_gate_passed(tmp_path):
    with pytest.raises(ValueError, match="gate"):
        nl.switch_on(None)
    with pytest.raises(ValueError, match="gate"):
        nl.switch_on(nl.Model([0.0] * len(nl.NAMES), 0.0, NOON, {"passed": False}))
    nl.switch_on(nl.Model([0.0] * len(nl.NAMES), 0.0, NOON, {"passed": True}))


# ------------------------------------------------------------------ labels and the gate
def row(kind="ci.finished", attempted=NOON, feedback=None, state="delivered", x=None, prop=1.0):
    return {
        "kind": kind,
        "attempted": attempted,
        "feedback": feedback,
        "state": state,
        "learned_json": json.dumps({"x": x or [0.0] * len(nl.NAMES), "propensity": prop}),
    }


def test_feedback_labels_first_then_the_follow_up_by_rule():
    never = lambda kind, start, end: False  # noqa: E731
    always = lambda kind, start, end: True  # noqa: E731
    later = NOON + 3600
    assert nl.label(row(feedback="useful"), never, now=later) == 1
    assert nl.label(row(feedback="too_frequent"), always, now=later) == 0
    assert nl.label(row(), always, now=later) == 1
    assert nl.label(row(), never, now=later) == 0
    assert nl.label(row(), never, now=NOON + 60) is None  # its window is not over yet
    assert nl.label(row(state="pending"), always, now=later) is None
    assert nl.label(row(kind="morning.ready"), never, now=later) is None  # no follow-up rule
    assert nl.label(row(kind="morning.ready", feedback="useful"), never, now=later) == 1


def test_every_kind_with_a_follow_up_names_capabilities_that_exist():
    from vesper.capabilities.registry import Registry

    ids = set(Registry.load().by_id)
    for kind, prefixes in nl.FOLLOW_UPS.items():
        assert any(i.startswith(p) for p in prefixes for i in ids), kind


def test_the_gate_waits_for_enough_labels():
    verdict = nl.gate([([0.0] * len(nl.NAMES), 1, 1.0)] * 50)
    assert not verdict["passed"] and verdict["labels"] == 50 and "200" in verdict["why"]


def test_training_saves_nothing_before_enough_labels_then_fits_on_all():
    followed = lambda kind, start, end: kind == "ci.finished"  # noqa: E731
    few = [row(kind=k, attempted=NOON + i) for i, k in enumerate(["ci.finished"] * 20)]
    model, verdict = nl.train(few, followed, now=NOON + 86400)
    assert model is None and not verdict["passed"] and verdict["labels"] == 20
    many = []
    for i in range(400):
        kind = "ci.finished" if i % 2 else "trigger.notice"
        x = nl.features(kind, NOON, zone="UTC", delivered_last_hour=0, minutes_since_kind=60)
        many.append(row(kind=kind, attempted=NOON + i, x=x))
    model, verdict = nl.train(many, followed, now=NOON + 86400)
    assert model is not None and model.gate == verdict and verdict["labels"] == 400
    assert verdict["passed"] and verdict["precision"] >= 0.9


def test_follow_ups_are_read_from_the_trace_columns_of_the_owners_requests():
    import sqlite3

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE traces (parent_id, executed, ts, entry_point)")
    conn.executemany("INSERT INTO traces VALUES (?,?,?,?)", [
        (None, "gh.ci_status", NOON + 60, "cli"),
        ("p", "kaggle.status", NOON + 60, "cli"),  # a child row: not a request
        (None, "kaggle.status", NOON + 60, "schedule"),  # not the owner's
    ])  # fmt: skip
    followed = nl.followed_in(conn, frozenset({"cli", "ui"}))
    assert followed("ci.finished", NOON, NOON + 600)
    assert not followed("training.finished", NOON, NOON + 600)
    assert not followed("ci.finished", NOON + 120, NOON + 600)
