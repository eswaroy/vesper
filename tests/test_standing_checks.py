"""D5: standing checks, "tell me only when it changes" (master plan B5; top-tier D5).

A standing order that ends "... and tell me only when it changes" runs as every order does (the
owner's words through the request path, approved once at a terminal, only a read that asks
nobody), but says nothing when what it found is what it last said. Only a hash of that is kept,
never the words. Limits from B5: every 15 minutes at the most often, at most 20 such checks, and
an order that fails ten times in a row is paused. Scratch stores; the request path a stand-in.
"""

import json
from datetime import datetime
from types import SimpleNamespace

import pytest

from vesper.capabilities.registry import Registry
from vesper.core import orders as ordering
from vesper.core import orderwords
from vesper.memory import orders


@pytest.fixture(scope="module")
def registry():
    return Registry.load()


def at(text):
    return datetime.strptime(text, "%Y-%m-%d %H:%M").timestamp()


# ------------------------------------------------------------------ the words
@pytest.mark.parametrize(("words", "asked"), [
    ("every hour, is CI passing on eswaroy/vesper, and tell me only when it changes",
     "is CI passing on eswaroy/vesper"),
    ("every 3 hours what's new in my research topics; only tell me if something changed",
     "what's new in my research topics"),
    ("every morning at 7 check the release notes of psf/requests and let me know only if "
     "there's something new", "check the release notes of psf/requests"),
    ("every 30 minutes is CI passing on x/y, tell me only if it's different",
     "is CI passing on x/y"),
])  # fmt: skip
def test_tell_me_only_when_it_changes_makes_a_check_that_keeps_quiet(words, asked):
    found = orderwords.propose_asked(words)
    assert found["request"] == asked
    assert found["schedule"]["tell"] == "changes"
    assert "only when it changes" in found["schedule"]["said"]


def test_an_order_without_those_words_says_every_result_as_before():
    found = orderwords.propose_asked("every hour, is CI passing on eswaroy/vesper")
    assert "tell" not in found["schedule"] and found["schedule"]["said"] == "every hour"


@pytest.mark.parametrize(("words", "every", "said"), [
    ("every 15 minutes is CI passing on x/y", 15, "every 15 minutes"),
    ("every half hour is CI passing on x/y", 30, "every 30 minutes"),
    ("every 45 minutes is CI passing on x/y", 45, "every 45 minutes"),
])  # fmt: skip
def test_minutes_are_read_with_a_fifteen_minute_floor(words, every, said):
    schedule = orderwords.propose_asked(words)["schedule"]
    assert schedule == {"kind": "minutes", "every": every, "said": said}


def test_more_often_than_every_fifteen_minutes_is_a_question_never_a_guess():
    found = orderwords.propose_asked("every 5 minutes is CI passing on x/y")
    assert "every 15 minutes at the most often" in found["question"]


def test_a_minutes_schedule_falls_on_the_clock():
    every = {"kind": "minutes", "every": 15}
    assert orders.next_due(every, at("2026-12-05 09:07")) == at("2026-12-05 09:15")
    assert orders.next_due(every, at("2026-12-05 09:15")) == at("2026-12-05 09:30")
    assert orders.next_due({"kind": "minutes", "every": 45}, at("2026-12-05 09:50")) == at(
        "2026-12-05 10:30")  # fmt: skip


# ------------------------------------------------------------------ running quietly
def outcome(capability, said, status="RequestStatus.EXECUTED"):
    return SimpleNamespace(
        status=status, question=None, reason="it broke",
        resolution=SimpleNamespace(capability=capability),
        gate=SimpleNamespace(ask=False), execution=SimpleNamespace(result={"said": said}),
    )  # fmt: skip


def _runner(registry, results, said, clock):
    ci = registry.get("gh.ci_status")
    answers = iter(results)

    def run(*args, **kwargs):
        found = next(answers)
        return outcome(ci, found) if isinstance(found, str) else found(ci)

    session_thread = SimpleNamespace(call=lambda function, timeout=0: function(None))
    return ordering.OrderRunner(session_thread, notify=lambda t, b, **k: said.append(b),
                                clock=lambda: clock[0], run=run)  # fmt: skip


def _check(schedule=None):
    schedule = schedule or {"kind": "hours", "every": 1, "said": "every hour, only when it changes",
                            "tell": "changes"}  # fmt: skip
    with orders.OrderStore() as store:
        kept = store.add("is CI passing on x/y", schedule, now=at("2026-12-05 07:00"))
        store.approve(kept.id, "gh.ci_status", now=at("2026-12-05 07:10"))
    return kept.id


def test_a_check_says_its_first_finding_then_only_a_change(registry):
    order_id = _check()
    said, clock = [], [at("2026-12-05 08:00") + 5]
    runner = _runner(registry, ["CI is green.", "CI is green.", "CI failed: 1 of 3 jobs.",
                                "CI failed: 1 of 3 jobs."], said, clock)  # fmt: skip
    for hour in range(8, 12):
        clock[0] = at(f"2026-12-05 {hour:02d}:00") + 5
        assert runner.tick() == 1
    assert said == ["CI is green.", "CI failed: 1 of 3 jobs."]
    with orders.OrderStore() as store:
        assert store.get(order_id).last_outcome == "unchanged"
        kept = store.conn.execute("SELECT * FROM order_watch").fetchall()
    assert "green" not in json.dumps([list(r) for r in kept])  # a hash, never the words


def test_an_ordinary_order_still_says_every_result(registry):
    _check({"kind": "hours", "every": 1, "said": "every hour"})
    said, clock = [], [0.0]
    runner = _runner(registry, ["CI is green.", "CI is green."], said, clock)
    for hour in (8, 9):
        clock[0] = at(f"2026-12-05 {hour:02d}:00") + 5
        runner.tick()
    assert said == ["CI is green.", "CI is green."]


def test_ten_failures_in_a_row_pause_an_order_and_say_why(registry):
    order_id = _check()
    said, clock = [], [0.0]

    def broken(ci):
        return outcome(ci, "", status="RequestStatus.FAILED")

    runner = _runner(registry, [broken] * 9 + ["CI is green."] + [broken] * 10, said, clock)
    start = at("2026-12-05 08:00")
    for n in range(20):
        clock[0] = start + n * 3600 + 5
        runner.tick()
    with orders.OrderStore() as store:
        order = store.get(order_id)
    assert order.state == "paused" and "ten times in a row" in order.why
    assert said[-1].startswith("it failed ten times in a row")


def test_at_most_twenty_checks_are_kept():
    tell = {"kind": "hours", "every": 1, "said": "every hour, only when it changes",
            "tell": "changes"}  # fmt: skip
    with orders.OrderStore() as store:
        for n in range(orders.MAX_CHECKS):
            store.add(f"is CI passing on x/y{n}", tell)
        with pytest.raises(ValueError, match="at most 20 standing checks"):
            store.add("is CI passing on x/z", tell)
        store.add("is CI passing on x/z", {"kind": "hours", "every": 1, "said": "every hour"})


def test_forgetting_an_order_forgets_what_it_last_said():
    order_id = _check()
    with orders.OrderStore() as store:
        store.see(order_id, "ab" * 32)
        assert store.forget_ids([order_id]) == 1
        assert store.conn.execute("SELECT count(*) FROM order_watch").fetchone()[0] == 0


def test_a_check_can_still_only_be_a_read_that_asks_nobody(registry):
    assert ordering.approvable(registry.get("fs.organise")) != ""
    assert ordering.approvable(registry.get("gmail.send")) != ""
    assert ordering.approvable(registry.get("gh.ci_status")) == ""
