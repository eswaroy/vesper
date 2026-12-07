"""The confirmation gate: when vesper asks, what it shows, and what can never be skipped."""

import pytest

from capability_fixtures import tool
from vesper.capabilities.spec import CapabilitySpec
from vesper.core.enums import SideEffectLevel as L
from vesper.safety.confirm import (
    APPROVED,
    NO_TERMINAL,
    NOT_ASKED,
    PRE_APPROVED,
    REJECTED,
    SPOKEN_REASON,
    decide,
    settle,
)
from vesper.safety.side_effects import assess


def spec(**overrides):
    return CapabilitySpec.from_mapping(tool(**overrides), source="test.yaml")


def action(**overrides):
    data = tool(**{"class": "ACTION"}, **overrides)
    data["handler"] = dict(data["handler"], sandbox=False)
    return CapabilitySpec.from_mapping(data, source="test.yaml")


def gate_for(capability, text="convert report.pdf to word", params=None, **kw):
    return decide(capability, assess(text, capability.side_effects), params or {}, **kw)


# ------------------------------------------------------------------ when it asks
def test_a_tool_writing_only_into_its_run_folder_does_not_ask():
    decision = gate_for(spec())  # FILESYSTEM_WRITE, AUTO
    assert not decision.required
    assert decision.level is L.FILESYSTEM_WRITE  # the level stays accurate
    assert "nothing of yours changes" in decision.writes[0]


def test_copying_the_result_into_a_chosen_folder_asks(tmp_path):
    decision = gate_for(spec(), deliver_to=tmp_path)
    assert decision.required and not decision.always
    assert any("copies the result into" in reason for reason in decision.reasons)
    assert decision.undo == "vesper undo puts it back"


def test_an_action_on_your_files_asks():
    decision = gate_for(action(confirmation="CONFIRM"), text="move these files")
    assert decision.required
    assert "it changes your files" in decision.reasons


def test_app_state_asks():
    decision = gate_for(action(side_effects="APP_STATE", confirmation="CONFIRM"), "launch it")
    assert "it changes a running application" in decision.reasons


def test_app_state_from_the_words_alone_is_said_once_and_never_as_the_capabilitys():
    """A tool that keeps something in vesper's own store changes no application (2026-10-09)."""
    decision = gate_for(spec(side_effects="FILESYSTEM_READ", undo_note="vesper x reopen N"),
                        text="remind me to call the bank")  # fmt: skip
    assert decision.required and not decision.always
    assert decision.reasons == ("your request mentions changing system state; pdf.to_docx "
                                "itself only keeps it in vesper's own store and will not do "
                                "that",)  # fmt: skip
    assert decision.undo == "vesper x reopen N"  # its own note, not "it changes nothing"


def test_an_undo_note_is_only_for_a_tool_that_changes_no_file():
    from vesper.capabilities.spec import SpecError

    for overrides in ({}, {"side_effects": "FILESYSTEM_READ", "class": "ACTION"}):
        with pytest.raises(SpecError, match="undo_note is only for a TOOL"):
            spec(undo_note="take it back", **overrides)
    assert gate_for(spec(side_effects="NONE")).undo == "nothing to undo: it changes nothing"


def test_words_that_ask_for_more_than_the_capability_does_are_named():
    decision = gate_for(spec(), text="convert report.pdf to word and delete the pdf")
    assert decision.required and decision.always  # the words made it IRREVERSIBLE
    [reason] = decision.reasons  # one reason, not also "cannot be fully undone"
    assert reason == (
        "your request mentions deleting, which always asks first; pdf.to_docx itself only "
        "does writing new files and will not do that"
    )
    assert decision.reversible  # what the capability does is reversible
    assert "nothing of yours changes" in decision.undo


def test_every_spoken_dispatch_asks_but_can_still_be_approved():
    """Voice (Phase 4): a mis-heard request can route elsewhere, so a spoken one always asks."""
    decision = gate_for(spec(), spoken=True)  # a TOOL that would not ask when typed
    assert decision.required and not decision.always
    assert decision.reasons == (SPOKEN_REASON,)
    assert not gate_for(spec()).required


def test_irreversible_capabilities_always_ask():
    decision = gate_for(
        action(side_effects="IRREVERSIBLE", reversible=False, confirmation="ALWAYS_CONFIRM"),
        text="empty the recycle bin",
    )
    assert decision.required and decision.always and not decision.reversible


def test_reads_are_listed_exactly(tmp_path):
    source = tmp_path / "report.pdf"
    decision = gate_for(spec(), params={"source_path": str(source)})
    assert decision.reads == (str(source),)


def test_the_cost_comes_from_the_measured_cost_model():
    assert gate_for(spec()).cost == "about 2200 ms (p95 6000 ms), on this machine, $0.00"


# ------------------------------------------------------------------ battery (2026-10-03)
def test_a_slow_capability_on_battery_says_so():
    from vesper.core.power import PowerStatus

    cost = gate_for(spec(), battery=PowerStatus(on_battery=True, percent=80)).cost
    assert cost.startswith("about 2200 ms (p95 6000 ms), on this machine, $0.00")
    assert cost.endswith("you're on battery, this will take a while")


def test_a_slow_capability_on_low_battery_names_the_percentage():
    from vesper.core.power import PowerStatus

    cost = gate_for(spec(), battery=PowerStatus(on_battery=True, percent=12)).cost
    assert "on battery, 12%" in cost


def test_plugged_in_nothing_is_added():
    from vesper.core.power import PowerStatus

    assert gate_for(spec(), battery=PowerStatus(on_battery=False, percent=90)).cost == (
        "about 2200 ms (p95 6000 ms), on this machine, $0.00"
    )


def test_an_unmeasured_power_state_changes_nothing():
    assert (
        gate_for(spec(), battery=None).cost == "about 2200 ms (p95 6000 ms), on this machine, $0.00"
    )


def test_a_fast_capability_on_battery_is_not_worth_mentioning():
    from vesper.core.power import PowerStatus

    fast = tool()  # the fixture's own cost_model; override below to one under SLOW_MS
    fast["cost_model"] = dict(fast["cost_model"], latency_ms_p50=50, latency_ms_p95=120)
    quick = CapabilitySpec.from_mapping(fast, source="test.yaml")
    cost = gate_for(quick, battery=PowerStatus(on_battery=True, percent=20)).cost
    assert "battery" not in cost


# ------------------------------------------------------------------ at the terminal
class Terminal:
    def __init__(self, answer, tty=True):
        import io

        self.answer, self.tty, self.shown = answer, tty, io.StringIO()

    def isatty(self):
        return self.tty

    def readline(self):
        return self.answer


@pytest.mark.parametrize(("typed", "expected"), [("y\n", True), ("yes\n", True), ("\n", False)])
def test_the_prompt_shows_the_plan_and_reads_the_answer(tmp_path, typed, expected):
    from vesper.cli.request import AskToConfirm

    terminal = Terminal(typed)
    decision = gate_for(
        spec(), params={"source_path": str(tmp_path / "a.pdf")}, deliver_to=tmp_path
    )
    assert AskToConfirm(terminal, terminal.shown)(decision) is expected
    shown = terminal.shown.getvalue()
    assert "asks first, because:" in shown and "reads" in shown and "undo" in shown
    assert "Go ahead? [y/N]" in shown


def test_with_no_terminal_the_prompt_answers_nothing(tmp_path):
    from vesper.cli.request import AskToConfirm

    terminal = Terminal("y\n", tty=False)
    assert AskToConfirm(terminal, terminal.shown)(gate_for(spec(), deliver_to=tmp_path)) is None
    assert terminal.shown.getvalue() == ""  # nothing asked, nothing assumed


# ------------------------------------------------------------------ settling
def test_nothing_is_asked_when_nothing_is_required():
    assert settle(gate_for(spec()), pre_approved=False, ask=None) == (True, NOT_ASKED)


@pytest.mark.parametrize(
    ("answer", "expected"),
    [(True, (True, APPROVED)), (False, (False, REJECTED)), (None, (False, NO_TERMINAL))],
)
def test_the_answer_decides_and_is_recorded(tmp_path, answer, expected):
    decision = gate_for(spec(), deliver_to=tmp_path)
    assert settle(decision, pre_approved=False, ask=lambda d: answer) == expected


def test_yes_pre_approves_what_it_may(tmp_path):
    decision = gate_for(spec(), deliver_to=tmp_path)
    assert settle(decision, pre_approved=True, ask=None) == (True, PRE_APPROVED)


def test_yes_never_covers_irreversible_work():
    """Enforced in the gate itself: no flag, trigger or remembered choice skips it."""
    decision = gate_for(spec(), text="convert report.pdf to word and delete the pdf")
    assert settle(decision, pre_approved=True, ask=None) == (False, NO_TERMINAL)
    assert settle(decision, pre_approved=True, ask=lambda d: True) == (True, APPROVED)


def test_trace_detail_carries_the_answer():
    decision = gate_for(spec(), text="convert report.pdf to word and delete the pdf")
    detail = decision.as_trace_detail(REJECTED)
    assert detail == {
        "required": True, "always": True, "reasons": list(decision.reasons), "answer": "rejected",
        "chosen_by": "rules",  # W02: who chose the capability (the rules, or a model's reading)
        # W02's receipt: the way back the gate showed, as a code and as the sentence itself. The
        # words ask to delete, but the capability only writes into vesper's run folder.
        "reversal": "run_folder",
        "undo": "nothing of yours changes; its output stays in vesper's run folder",
    }  # fmt: skip


# ------------------------------------------------------------------ a file to the phone (T5)
def sends_file():
    from vesper.capabilities.registry import Registry

    return Registry.load().get("telegram.send_file")


def test_a_file_to_the_phone_asks_and_says_it_cannot_be_taken_back():
    from vesper.safety.side_effects import classify, combine

    capability = sends_file()
    words = combine(classify("send me report.pdf"), capability.side_effects, capability.own_signals)
    gate = decide(capability, words, {}, sends=[("the file report.pdf", "Telegram")])
    assert gate.required and not gate.always  # so the phone may say yes
    assert gate.undo == "vesper cannot take back what it sends"


def test_any_other_word_still_raises_a_file_to_the_phone():
    from vesper.safety.side_effects import classify, combine

    capability = sends_file()
    text = "send me report.pdf and delete the old files"
    raised = combine(classify(text), capability.side_effects, capability.own_signals)
    assert raised.level is L.IRREVERSIBLE
    assert decide(capability, raised, {}).always


def test_sending_is_still_irreversible_for_every_other_capability():
    assert assess("send me report.pdf", L.NETWORK).level is L.IRREVERSIBLE


@pytest.mark.parametrize("bad", [{"own_signals": ["delete"], "confirmation": "CONFIRM"},
                                 {"own_signals": ["send"], "confirmation": "AUTO"}])  # fmt: skip
def test_own_signals_is_only_sending_and_only_when_it_asks(bad):
    from vesper.capabilities.spec import SpecError

    with pytest.raises(SpecError, match="own_signals"):
        spec(**bad)


def test_only_the_file_to_the_phone_has_own_signals():
    from vesper.capabilities.registry import Registry

    assert [s.id for s in Registry.load().by_id.values() if s.own_signals] == ["telegram.send_file"]
