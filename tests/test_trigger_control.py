"""Trigger control in words (2026-10-10, the owner's request; documents/capability-expansion.md).

triggers.pause/.resume/.enable/.disable/.promote/.demote and triggers.list: which trigger the
words name (a rule, never a guess), the earned-promotion rule shared with the terminal, each
ACTION planned and applied on a scratch trigger store (conftest's never_the_owners_triggers),
the checks reading the store back, and the gate: CONFIRM for every one, ALWAYS_CONFIRM for a
promotion, which a spoken yes never confirms.
"""

import time
from types import SimpleNamespace

import pytest

from test_request_path import RealisticEmbedder, parent_row
from vesper.capabilities.actions import triggers as actions
from vesper.capabilities.actions.filesystem import PlanError
from vesper.capabilities.registry import Registry
from vesper.capabilities.tools.awareness import list_triggers
from vesper.core.executor import Executor
from vesper.core.orchestrator import run_request
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate
from vesper.safety.undo import UndoJournal
from vesper.triggers import promotion
from vesper.triggers.named import named, trigger_ids
from vesper.triggers.store import TriggerStore
from vesper.verify.checks.triggers import trigger_listing_holds, trigger_state_as_planned

IDS = ("corpus.nightly_reindex", "downloads.new_pdf", "health.weekly", "hotkey.clipboard_prompt",
       "nightly.retention_budget", "project.docs_stale", "screenshots.new_file")  # fmt: skip


@pytest.fixture(autouse=True)
def scratch_home(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("VESPER_HOME", str(home))


# ------------------------------------------------------------------ which trigger the words name
@pytest.mark.parametrize(
    ("text", "trigger"),
    [("enable the downloads trigger", "downloads.new_pdf"),
     ("turn off the weekly health check trigger", "health.weekly"),
     ("automate the reindex trigger", "corpus.nightly_reindex"),
     ("stop the project docs trigger", "project.docs_stale"),
     ("disable the hotkey trigger", "hotkey.clipboard_prompt"),
     ("demote downloads.new_pdf", "downloads.new_pdf"),  # the id itself, exactly
     ("turn off the nightly trigger", None),  # two triggers are nightly: a question, not a pick
     ("organise my downloads", None),  # names a folder, not a trigger: never offered one
     ("turn on the weekly health check", None),  # "trigger" not said
     ("what is the weather", None)],
)  # fmt: skip
def test_the_trigger_is_named_by_its_own_words_never_guessed(text, trigger):
    assert named(text, IDS) == trigger


def test_two_triggers_as_likely_are_both_offered_as_a_question():
    from vesper.core.parameters import _value_for
    from vesper.triggers.named import candidates

    both = ["corpus.nightly_reindex", "nightly.retention_budget"]
    assert candidates("turn off the nightly trigger", IDS) == both
    assert candidates("turn off the nightly reindex trigger", IDS) == ["corpus.nightly_reindex"]
    value, _, problem = _value_for("trigger", {}, "trigger_in_request",
                                   "turn off the nightly trigger", None, (), {})  # fmt: skip
    assert value is None and "corpus.nightly_reindex or nightly.retention_budget" in problem


def test_every_trigger_of_this_install_can_be_named():
    assert set(IDS) <= set(trigger_ids())


# ------------------------------------------------------------------ the earned-promotion rule
def runs(store, trigger, outcomes, level="NOTIFY_ONLY", trace=None):
    for n, outcome in enumerate(outcomes):
        store.record(trigger, outcome, autonomy=level, trace_id=trace and f"{trace}{n:02d}")


def test_a_promotion_is_earned_by_ten_clean_firings_at_the_level_and_says_what_is_missing():
    store = TriggerStore()
    runs(store, "health.weekly", ["notified"] * 7)
    refusal = promotion.record("health.weekly", store, "NOTIFY_ONLY").refusal()
    assert refusal == ("7 firing(s) at NOTIFY_ONLY in 30 days; 10 are needed to judge it "
                       "(3 more)")  # fmt: skip
    runs(store, "health.weekly", ["notified"] * 3)
    assert promotion.record("health.weekly", store, "NOTIFY_ONLY").refusal() is None
    runs(store, "health.weekly", ["failed"])
    assert "failed or were declined" in promotion.record("health.weekly", store,
                                                         "NOTIFY_ONLY").refusal()  # fmt: skip


def test_an_undone_run_and_another_level_do_not_count_as_earned():
    store = TriggerStore()
    runs(store, "health.weekly", ["notified"] * 10, trace="t")
    undone = promotion.record("health.weekly", store, "NOTIFY_ONLY", undone=lambda ids: 1)
    assert undone.refusal() == "1 of its runs were undone"
    assert promotion.record("health.weekly", store, "CONFIRM").firings == 0
    old = TriggerStore(clock=lambda: time.time() - 40 * 86_400)
    runs(old, "downloads.new_pdf", ["notified"] * 10)  # outside the 30 days
    assert promotion.record("downloads.new_pdf", TriggerStore(), "NOTIFY_ONLY").firings == 0


def test_the_terminal_and_the_capability_refuse_with_the_same_rule(capsys):
    from vesper.cli.main import main

    store = TriggerStore()
    runs(store, "health.weekly", ["notified"] * 4)
    assert main(["triggers", "promote", "health.weekly"]) == 2
    printed = capsys.readouterr().out
    with pytest.raises(PlanError) as refused:
        actions.promote_trigger.plan(trigger="health.weekly")
    reason = promotion.record("health.weekly", store, "NOTIFY_ONLY").refusal()
    assert reason in printed and reason in str(refused.value) and "(6 more)" in reason


# ------------------------------------------------------------------ the actions
def applied(handler, **params):
    plan = handler.plan(**params)
    result = handler.apply(plan, journal=None, trace_id="t" * 32)
    check = trigger_state_as_planned(result, params, None)
    return plan, result, check


def test_pause_and_resume_are_the_kill_switch_and_each_says_how_to_take_it_back():
    plan, result, check = applied(actions.pause_triggers)
    assert TriggerStore().paused() and check.passed and result["after"] == {"paused": True}
    assert plan.changes[0].undo.startswith('say "resume my triggers"')
    assert actions.pause_triggers.plan().changes == ()  # already paused: nothing to do
    plan, result, check = applied(actions.resume_triggers)
    assert not TriggerStore().paused() and check.passed and plan.changes


def test_enable_and_disable_one_trigger_and_never_guess_a_folder():
    _, result, check = applied(actions.enable_trigger, trigger="health.weekly")
    assert check.passed and TriggerStore().state("health.weekly").enabled is True
    assert actions.enable_trigger.plan(trigger="health.weekly").changes == ()
    _, result, check = applied(actions.disable_trigger, trigger="health.weekly")
    assert check.passed and TriggerStore().state("health.weekly").enabled is False
    with pytest.raises(PlanError, match="--path"):  # path: ask, nothing recorded: typed only
        actions.enable_trigger.plan(trigger="project.docs_stale")
    with pytest.raises(PlanError, match="planned, not built"):
        actions.enable_trigger.plan(trigger="screenshots.new_file")
    with pytest.raises(PlanError, match="no trigger"):
        actions.disable_trigger.plan(trigger="nothing.here")


def test_a_watched_folder_is_the_one_recorded(tmp_path):
    folder = tmp_path / "Inbox"
    folder.mkdir()
    TriggerStore().set_state("project.docs_stale", path=str(folder))
    _, result, check = applied(actions.enable_trigger, trigger="project.docs_stale")
    assert check.passed and result["after"]["folder"] == str(folder.resolve())


def test_promotion_refused_until_earned_then_one_step_and_demotion_back():
    with pytest.raises(PlanError, match="has not earned it yet: 0 firing"):
        actions.promote_trigger.plan(trigger="downloads.new_pdf")
    runs(TriggerStore(), "downloads.new_pdf", ["notified"] * 10)
    plan, result, check = applied(actions.promote_trigger, trigger="downloads.new_pdf")
    assert check.passed and result["after"] == {"autonomy": "CONFIRM"}
    assert "it will propose" in plan.changes[0].what
    with pytest.raises(PlanError, match="0 firing.s. at CONFIRM"):  # earned again, at CONFIRM
        actions.promote_trigger.plan(trigger="downloads.new_pdf")
    _, result, check = applied(actions.demote_trigger, trigger="downloads.new_pdf")
    assert check.passed and TriggerStore().state("downloads.new_pdf").autonomy == "NOTIFY_ONLY"
    assert actions.demote_trigger.plan(trigger="downloads.new_pdf").changes == ()


def test_auto_is_refused_for_a_capability_that_always_asks_even_when_earned(monkeypatch):
    store = TriggerStore()
    store.set_state("downloads.new_pdf", autonomy="CONFIRM")
    runs(store, "downloads.new_pdf", ["proposed"] * 10, level="CONFIRM")
    always = SimpleNamespace(id="pdf.index_and_rename", status="ACTIVE",
                             intent=SimpleNamespace(step_only=False), side_effects="ACTION",
                             confirmation="ALWAYS_CONFIRM",
                             input_schema={"properties": {"source_path": {}}})  # fmt: skip
    monkeypatch.setattr(actions, "_capabilities",
                        lambda: SimpleNamespace(by_id={always.id: always}))  # fmt: skip
    with pytest.raises(PlanError, match="always asks first, so it cannot run in AUTO"):
        actions.promote_trigger.plan(trigger="downloads.new_pdf")


def test_a_window_trigger_has_nothing_to_promote():
    with pytest.raises(PlanError, match="nothing to promote"):
        actions.promote_trigger.plan(trigger="hotkey.clipboard_prompt")


# ------------------------------------------------------------------ the checks
def test_the_state_check_reads_the_store_not_the_result():
    TriggerStore().pause()
    wrong = {"action": "resume", "trigger": "", "after": {"paused": False}, "said": ""}
    assert not trigger_state_as_planned(wrong, {}, None).passed
    lying = {"action": "enable", "trigger": "health.weekly", "after": {"enabled": True}}
    assert not trigger_state_as_planned(lying, {}, None).passed  # still disabled in the store


def test_the_listing_is_every_trigger_as_the_store_holds_it():
    TriggerStore().set_state("health.weekly", enabled=True)
    TriggerStore().pause()
    result = list_triggers()
    assert result["count"] == len(trigger_ids()) and result["enabled"] == 1 and result["paused"]
    assert "kill switch is on" in result["said"]
    assert any(s.startswith("health.weekly: ") and "enabled" in s for s in result["triggers"])
    assert trigger_listing_holds(result, {}, None).passed
    assert not trigger_listing_holds({**result, "enabled": 0}, {}, None).passed


# ------------------------------------------------------------------ through the request path
@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def traces(tmp_path):
    with (
        TraceWriter(tmp_path / "traces.sqlite", redactor=Redactor()) as writer,
        TraceStore(writer.db_path) as store,
    ):
        yield writer, store


def ask(text, registry, traces, tmp_path, *, confirm, entry_point="cli"):
    writer, store = traces
    with UndoJournal(tmp_path / "undo") as journal:
        return run_request(
            text, registry=registry, embedder=RealisticEmbedder(),
            executor=Executor(runs_root=tmp_path / "runs"), writer=writer, store=store,
            gate=EgressGate(Redactor()), cwd=tmp_path, journal=journal, confirm=confirm,
            entry_point=entry_point,
        )  # fmt: skip


def test_pause_in_words_asks_shows_how_to_undo_and_pauses(registry, traces, tmp_path):
    asked = []
    outcome = ask("pause my triggers", registry, traces, tmp_path,
                  confirm=lambda gate: asked.append(gate) or True)  # fmt: skip
    assert outcome.status == "executed" and TriggerStore().paused()
    (gate,) = asked
    assert gate.capability.startswith("triggers.pause") and not gate.always
    assert gate.undo.startswith('say "resume my triggers"')  # never "vesper undo puts it back"
    assert parent_row(traces, outcome)["plan_json"]["action"] == "pause"


def test_a_no_at_the_gate_changes_nothing(registry, traces, tmp_path):
    outcome = ask("enable the downloads trigger", registry, traces, tmp_path,
                  confirm=lambda gate: False)  # fmt: skip
    assert outcome.status == "declined"
    assert TriggerStore().state("downloads.new_pdf").enabled is None


def test_a_spoken_yes_never_promotes(registry, traces, tmp_path):
    runs(TriggerStore(), "downloads.new_pdf", ["notified"] * 10)  # earned: only the gate stops it
    asked = []
    outcome = ask("automate the downloads trigger", registry, traces, tmp_path,
                  confirm=lambda gate: asked.append(gate) or True, entry_point="voice")  # fmt: skip
    assert outcome.status == "declined" and asked == []
    assert parent_row(traces, outcome)["side_effect_detail"]["gate"]["answer"] == "not_by_voice"
    assert TriggerStore().state("downloads.new_pdf").autonomy is None
    typed = []
    outcome = ask("automate the downloads trigger", registry, traces, tmp_path,
                  confirm=lambda gate: typed.append(gate) or True)  # fmt: skip
    assert outcome.status == "executed" and typed[0].always
    assert TriggerStore().state("downloads.new_pdf").autonomy == "CONFIRM"


# 1.1.0 (2026-10-11): the kill switch is offered only when the words say trigger or automation.
# Found while undo was measured (3.3d): "pause everything" dispatched triggers.pause at 0.897.
@pytest.mark.parametrize("capability", ["triggers.pause", "triggers.resume"])
def test_the_kill_switch_needs_the_word_trigger(capability):
    from vesper.capabilities.loader import load_specs
    from vesper.core.parameters import named_in_request

    spec = next(s for s in load_specs() if s.id == capability)
    assert tuple(spec.intent.needs) == ("asked",)
    for example in spec.intent.examples:
        assert named_in_request(spec, "asked", example), example
    for words in ("pause everything", "stop everything", "pause", "turn everything back on",
                  "resume what you were doing", "undo my last change"):  # fmt: skip
        assert not named_in_request(spec, "asked", words), words
