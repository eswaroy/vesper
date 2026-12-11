"""Standing orders (2026-11-22; core/orderwords.py, memory/orders.py, core/orders.py,
capabilities/tools/orders.py, cli/orders.py): said in words, kept waiting, approved at a terminal
only for a tool that asks nobody and changes nothing, run by vesper core, said through the hub.
Scratch stores; the request path is a stand-in where a session would be needed."""

import json
from datetime import datetime
from types import SimpleNamespace

import pytest

from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.registry import Registry
from vesper.capabilities.tools import orders as tool
from vesper.core import orders as ordering
from vesper.core import orderwords
from vesper.core.resolver import triggered
from vesper.memory import orders
from vesper.verify.checks import orders as checks
from vesper.verify.contract import CheckContext


@pytest.fixture(scope="module")
def registry():
    return Registry.load()


def passes(name, result):
    return getattr(checks, name)(result, {}, CheckContext(spec=None)).passed


def at(text):
    return datetime.strptime(text, "%Y-%m-%d %H:%M").timestamp()


# ------------------------------------------------------------------ the words
@pytest.mark.parametrize(("words", "asked", "said"), [
    ("every weekday at 8am, is CI passing on eswaroy/vesper", "is CI passing on eswaroy/vesper",
     "every weekday at 08:00"),
    ("every morning at 7 what's on my calendar today", "what's on my calendar today",
     "every day at 07:00"),
    ("every evening at 6, what are my reminders", "what are my reminders", "every day at 18:00"),
    ("every 3 hours what's new in my research topics", "what's new in my research topics",
     "every 3 hours"),
    ("every monday and thursday at 18:30 tell me whether CI is passing on psf/requests",
     "CI is passing on psf/requests", "every Monday, Thursday at 18:30"),
    ("every friday at 5pm summarize my unread mail", "summarize my unread mail",
     "every Friday at 17:00"),
])  # fmt: skip
def test_a_schedule_and_a_request_are_read_by_rule(words, asked, said):
    found = orderwords.propose_asked(words)
    assert found["request"] == asked and found["schedule"]["said"] == said


@pytest.mark.parametrize("words", [
    "I go to the gym every day", "we meet every friday at 5pm",
    "every day at 9 remind me to drink water", "is CI passing on eswaroy/vesper",
    "what are my standing orders", "schedule my linear algebra study every day at 8am",
    "what time does the gym open every day", "how do I run a cron job every hour",
    "is it healthy to run every morning at 6", "what are my reminders every evening at 6",
])  # fmt: skip
def test_words_that_are_not_an_order_are_never_one(words):
    assert orderwords.propose_asked(words) is None


def test_a_time_that_could_be_morning_or_evening_is_a_question_never_a_guess():
    found = orderwords.propose_asked("every weekday at 8 is CI passing on eswaroy/vesper")
    assert found["question"].startswith("8 in the morning or in the evening")
    assert orderwords.propose_asked("every weekday at 20:00 is CI passing on x/y")["schedule"][
        "at"] == "20:00"  # fmt: skip


def test_the_resolver_gives_order_words_to_orders_propose_alone(registry):
    # gh.ci_status's own trigger fires on these words too: an order is never the request run now
    words = "every weekday at 8am, is CI passing on eswaroy/vesper"
    assert [s.id for s in triggered(registry, words)] == ["orders.propose"]
    assert [s.id for s in triggered(registry, "is CI passing on eswaroy/vesper")] == [
        "gh.ci_status"]  # fmt: skip
    assert "orders.propose" not in [s.id for s in triggered(registry, "I go to the gym every day")]


# ------------------------------------------------------------------ when it runs
def test_the_next_time_falls_on_the_days_and_hour_said():
    weekdays = {"kind": "days", "days": [0, 1, 2, 3, 4], "at": "08:00"}
    assert orders.next_due(weekdays, at("2026-11-23 07:00")) == at("2026-11-23 08:00")  # Monday
    assert orders.next_due(weekdays, at("2026-11-23 08:00")) == at("2026-11-24 08:00")
    assert orders.next_due(weekdays, at("2026-11-27 09:00")) == at("2026-11-30 08:00")  # Fri->Mon
    hours = {"kind": "hours", "every": 3}
    assert orders.next_due(hours, at("2026-11-23 07:20")) == at("2026-11-23 10:00")


def test_an_order_is_kept_waiting_then_claimed_once_and_a_long_missed_run_is_skipped():
    with orders.OrderStore() as store:
        kept = store.add("is CI passing on x/y", {"kind": "days", "days": list(range(7)),
                                                   "at": "08:00", "said": "every day at 08:00"},
                         now=at("2026-11-23 07:00"))  # fmt: skip
        assert kept.state == "pending" and store.due(at("2026-11-30 09:00")) == []
        active = store.approve(kept.id, "gh.ci_status", now=at("2026-11-23 07:00"))
        assert active.next_due == at("2026-11-23 08:00")
        (due,) = store.due(at("2026-11-23 08:00") + 30)
        assert store.claim(due, now=at("2026-11-23 08:00") + 30)
        assert not store.claim(due, now=at("2026-11-23 08:00") + 31)  # taken: never twice
        late = store.get(kept.id)
        assert late.next_due == at("2026-11-24 08:00")
        assert not store.claim(late, now=at("2026-11-24 11:00"))  # 3 h late: moved, not run
        assert store.get(kept.id).next_due == at("2026-11-25 08:00")


# ------------------------------------------------------------------ what may run unattended
@pytest.mark.parametrize(("capability", "allowed"), [
    ("gh.ci_status", True), ("calendar.agenda", True), ("system.power_status", True),
    ("reminders.create", False), ("fs.organise", False), ("gmail.send", False),
    ("browser.open_url", False), ("model.summarize_page", False),
])  # fmt: skip
def test_only_a_tool_that_asks_nobody_and_changes_nothing_may_be_an_order(registry, capability,
                                                                          allowed):  # fmt: skip
    assert (ordering.approvable(registry.get(capability)) == "") is allowed


def outcome(capability=None, status="RequestStatus.EXECUTED", result=None, question=None,
            ask=False, reason=None):  # fmt: skip
    return SimpleNamespace(
        status=status, question=question, reason=reason,
        resolution=SimpleNamespace(capability=capability),
        gate=SimpleNamespace(ask=ask), execution=SimpleNamespace(result=result),
    )  # fmt: skip


def test_approval_takes_only_the_one_read_its_words_reach(registry):
    ci = registry.get("gh.ci_status")
    assert ordering.check(None, "x", run=lambda *a, **k: outcome(ci)) == ("gh.ci_status", "")
    organise = registry.get("fs.organise")
    capability, why = ordering.check(None, "x", run=lambda *a, **k: outcome(organise))
    assert capability == "" and "not a read" in why  # fs.organise is an ACTION
    capability, why = ordering.check(None, "x", run=lambda *a, **k: outcome(None))
    assert capability == "" and "none of vesper's tools" in why
    capability, why = ordering.check(None, "x", run=lambda *a, **k: outcome(ci, ask=True))
    assert capability == "" and "would ask first" in why


def test_a_run_that_reaches_another_tool_or_would_ask_pauses_the_order(registry):
    order = SimpleNamespace(request="is CI passing on x/y", capability="gh.ci_status")
    ci, power = registry.get("gh.ci_status"), registry.get("system.power_status")
    word, said = ordering.run_once(None, order, run=lambda *a, **k: outcome(
        ci, result={"said": "CI is passing on x/y: 3 of 3 jobs green."}))  # fmt: skip
    assert (word, said) == ("executed", "CI is passing on x/y: 3 of 3 jobs green.")
    word, said = ordering.run_once(None, order, run=lambda *a, **k: outcome(power))
    assert word == "paused" and "system.power_status instead of gh.ci_status" in said
    word, _ = ordering.run_once(None, order, run=lambda *a, **k: outcome(
        ci, status="RequestStatus.DECLINED", reason="it would ask"))  # fmt: skip
    assert word == "paused"


def test_vesper_core_runs_what_is_due_and_says_it_through_the_hub(registry):
    with orders.OrderStore() as store:
        hourly = {"kind": "hours", "every": 1, "said": "every hour"}
        kept = store.add("is CI passing on x/y", hourly, now=at("2026-11-23 07:00"))
        store.approve(kept.id, "gh.ci_status", now=at("2026-11-23 07:10"))
    said = []
    ci = registry.get("gh.ci_status")
    session_thread = SimpleNamespace(call=lambda function, timeout=0: function(None))
    runner = ordering.OrderRunner(
        session_thread, notify=lambda title, body, **more: said.append((title, body)),
        clock=lambda: at("2026-11-23 08:00") + 5,
        run=lambda *a, **k: outcome(ci, result={"said": "CI is green."}),
    )  # fmt: skip
    assert runner.tick() == 1 and runner.tick() == 0  # claimed once
    assert said == [("Standing order 1: is CI passing on x/y", "CI is green.")]
    with orders.OrderStore() as store:
        assert store.get(kept.id).last_outcome == "executed"


# ------------------------------------------------------------------ the capabilities
def test_an_order_said_is_kept_waiting_and_listed_and_stopped():
    result = tool.propose("every weekday at 8am, is CI passing on eswaroy/vesper")
    assert result["state"] == "pending" and result["approve"] == "vesper orders approve 1"
    assert "only after you approve it at a terminal" in result["said"]
    assert passes("order_is_kept", result)
    listed = tool.listed("what are my standing orders")
    assert listed["count"] == 1 and "waiting for vesper orders approve 1" in listed["orders"][0]
    assert passes("orders_listed", listed)
    stopped = tool.stop("stop standing order 1")
    assert stopped["stopped"] == 1 and "order_id" not in stopped  # forgetting a stop keeps it
    assert passes("order_is_stopped", stopped)
    with pytest.raises(PreconditionError, match="morning or in the evening"):
        tool.propose("every weekday at 8 is CI passing on eswaroy/vesper")


def test_forget_reaches_an_order_by_the_request_that_kept_it():
    from vesper.safety import derived

    kept = tool.propose("every day at 7am what's on my calendar today")
    outputs = [json.dumps({"order_id": kept["order_id"]})]
    removed = derived._remove_orders(orders.default_path(), outputs, None)
    assert removed == 1
    with orders.OrderStore() as store:
        assert store.get(kept["order_id"]) is None


def test_approving_is_typed_at_a_terminal(monkeypatch, capsys):
    from vesper.cli import orders as orders_cli

    tool.propose("every weekday at 8am, is CI passing on eswaroy/vesper")
    monkeypatch.setattr("sys.stdin", SimpleNamespace(isatty=lambda: False))
    assert orders_cli._approve(SimpleNamespace(number=1)) == orders_cli.EXIT_FAILED
    with orders.OrderStore() as store:
        assert store.get(1).state == "pending"
