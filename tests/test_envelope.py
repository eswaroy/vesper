"""S7, sealed envelopes: each identifier replaced by a stand-in by rule, the gate classifying the
text that would actually leave, the answer restored on this machine. The gate is a leak test.

Every value here is generated (``canaries.generate``): synthetic, never real.
"""

import json
import re
from types import SimpleNamespace

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.core.executor import Executor
from vesper.core.model_registry import ladder
from vesper.core.orchestrator import ModelAnswerer, run_request
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety import canaries, envelope
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate, Sensitivity


@pytest.fixture
def gate():
    return EgressGate(Redactor())


@pytest.fixture
def values():
    return {c.kind: c.value for c in canaries.generate()}


# ------------------------------------------------------------------ sealing
def test_each_kind_is_replaced_by_a_stand_in_and_the_rest_is_kept(gate, values):
    text = (f"Card {values['payment_card']}, Aadhaar {values['aadhaar']}, PAN {values['pan']}, "
            f"SSN {values['ssn']}, mail {values['email']}, phone {values['phone']}, "
            f"key {values['credential']}. Please draft a short thank-you note.")  # fmt: skip
    sealed = envelope.seal([text], gate)
    out = sealed.messages[0]
    for value in values.values():
        assert value not in out
    for stand_in in ("[CARD_1]", "[AADHAAR_1]", "[PAN_1]", "[SSN_1]", "[EMAIL_1]", "[PHONE_1]",
                     "[KEY_1]"):  # fmt: skip
        assert stand_in in out
    assert "Please draft a short thank-you note." in out
    assert sealed.may_leave and sealed.level is Sensitivity.NORMAL


def test_one_value_is_one_stand_in_however_it_is_written(gate, values):
    card = values["payment_card"]
    dashed, plain = card.replace(" ", "-"), card.replace(" ", "")
    other = canaries.generate()[0].value
    sealed = envelope.seal([f"{card} and {dashed} and {plain}, not {other}"], gate)
    out = sealed.messages[0]
    assert out.count("[CARD_1]") == 3 and "[CARD_2]" in out
    assert sealed.values["[CARD_1]"] == card  # the first way it was written


def test_every_message_shares_one_numbering(gate, values):
    email = values["email"]
    sealed = envelope.seal([f"earlier, write to {email}", f"again, {email}"], gate)
    assert sealed.messages == ("earlier, write to [EMAIL_1]", "again, [EMAIL_1]")


def test_a_private_subject_stays_private_after_masking(gate, values):
    sealed = envelope.seal(
        [f"draft a note to my doctor about my depression; my card is {values['payment_card']}"],
        gate,
    )
    assert not sealed.may_leave and "personal" in sealed.reason


def test_words_that_already_hold_a_stand_in_are_never_sealed(gate, values):
    sealed = envelope.seal([f"what does [CARD_1] mean next to {values['email']}?"], gate)
    assert not sealed.may_leave and "stand-in" in sealed.reason


def test_nothing_to_seal_is_said_so(gate):
    sealed = envelope.seal(["write a haiku about the sea"], gate)
    assert sealed.values == {} and not sealed.used


# ------------------------------------------------------------------ restoring
def test_the_answer_is_restored_exactly_on_this_machine(gate, values):
    card, email = values["payment_card"], values["email"]
    sealed = envelope.seal([f"card {card}, mail {email}"], gate)
    restored = envelope.restore("Write to [EMAIL_1] about [CARD_1]; [card_1] again.", sealed)
    assert restored.ok and restored.replaced == 3 and restored.invented == []
    assert restored.text == f"Write to {email} about {card}; {card} again."


def test_a_stand_in_the_model_invented_is_caught(gate, values):
    sealed = envelope.seal([f"card {values['payment_card']}"], gate)
    restored = envelope.restore("Use [CARD_1] or [CARD_2], or [EMAIL_1].", sealed)
    assert not restored.ok and restored.invented == ["[CARD_2]", "[EMAIL_1]"]


# ------------------------------------------------------------------ the leak test (the gate)
def test_no_planted_identifier_is_recoverable_from_anything_that_would_leave(tmp_path):
    from vesper.eval import envelopes

    report = envelopes.leak_test(scratch=tmp_path)
    assert report["leaks"] == 0, report["leaked"]
    assert report["cases"] >= 140 and report["sent"] >= 120
    assert set(report["kinds"]) == set(canaries.KINDS)
    assert (
        report["restored_exactly"] == report["sent"] and report["invented_caught"] == report["sent"]
    )
    assert report["kept_local"] >= 1  # the private-subject cases stay local


def test_a_sealer_that_misses_a_kind_still_sends_nothing_because_the_gate_rates_what_is_left(
    tmp_path, monkeypatch
):
    from vesper.eval import envelopes

    real = envelope.SEALED_KINDS
    monkeypatch.setattr(envelope, "SEALED_KINDS", {k: v for k, v in real.items() if k != "ssn"})
    before = envelopes.leak_test(scratch=tmp_path)["kept_local"]
    monkeypatch.setattr(envelope, "SEALED_KINDS", real)
    after = envelopes.leak_test(scratch=tmp_path)
    assert after["leaks"] == 0 and before > after["kept_local"]  # the SSN cases stayed here


def test_the_leak_test_catches_a_detector_that_misses_a_kind(tmp_path, monkeypatch):
    """The honest risk: what the gate does not see, sealing cannot hide. The leak test, with
    S2's own matcher, is what notices."""
    from vesper.eval import envelopes
    from vesper.safety import sensitivity

    monkeypatch.setattr(sensitivity, "_RULES", tuple(r for r in sensitivity._RULES
                                                     if r.kind != "ssn"))  # fmt: skip
    report = envelopes.leak_test(scratch=tmp_path)
    assert report["leaks"] > 0 and {row["kind"] for row in report["leaked"]} <= {"ssn", "mixed"}


# ------------------------------------------------------------------ the switch
def test_off_until_typed_and_on_only_after_the_leak_test_passes(tmp_path, monkeypatch):
    from vesper.cli.main import main
    from vesper.eval import envelopes

    assert envelope.is_on() is False
    leaky = {"leaks": 1, "cases": 10, "leaked": [{"kind": "ssn"}]}
    monkeypatch.setattr(envelopes, "leak_test", lambda **kw: leaky)
    assert main(["envelopes", "on"]) == 3 and envelope.is_on() is False
    clean = {"leaks": 0, "cases": 10, "leaked": []}
    monkeypatch.setattr(envelopes, "leak_test", lambda **kw: clean)
    assert main(["envelopes", "on"]) == 0 and envelope.is_on() is True
    assert main(["envelopes", "off"]) == 0 and envelope.is_on() is False


# ------------------------------------------------------------------ through the request path
@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def world(tmp_path):
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as traces:
        yield SimpleNamespace(writer=writer, traces=traces, tmp=tmp_path,
                              embedder=RealisticEmbedder())  # fmt: skip


def ask(world, registry, recorder, text):
    from vesper.safety.undo import UndoJournal

    shown: list[str] = []
    vault = vault_with_keys()
    with UndoJournal(world.tmp / "undo") as journal:
        outcome = run_request(
            text, registry=registry, embedder=world.embedder,
            executor=Executor(runs_root=world.tmp / "runs"), writer=world.writer,
            store=world.traces, gate=EgressGate(vault.redactor()), cwd=world.tmp,
            journal=journal, confirm=lambda gate: False,
            answerer=ModelAnswerer(ladder(), vault, recorder.client(), shown.append),
        )  # fmt: skip
    world.writer.flush()
    return outcome, "".join(shown)


def sent(recorder) -> str:
    return " ".join(r.content.decode("utf-8", "replace") for r in recorder.requests)


QUESTION = "how should I word a polite letter asking the bank to waive the late fee on card {}?"


def test_on_a_private_identifier_goes_sealed_and_comes_back_whole(world, registry, monkeypatch):
    monkeypatch.setattr(envelope, "is_on", lambda: True)
    card = canaries.generate()[0].value
    recorder = Recorder({GEMINI_HOST: ok("Dear bank, please waive the fee on [CARD_1]. Thanks."),
                         GROQ_HOST: ok("unused")})  # fmt: skip
    outcome, shown = ask(world, registry, recorder, QUESTION.format(card))
    assert outcome.status == "answered"
    assert card not in sent(recorder) and "[CARD_1]" in sent(recorder)  # only the stand-in left
    assert recorder.hosts() == [GEMINI_HOST]
    assert f"please waive the fee on {card}" in shown and "[CARD_1]" not in shown
    row = world.traces.get(outcome.trace_id)
    detail = row["decision_detail"]["envelope"]
    assert detail == {"sealed": 1, "kinds": {"payment_card": 1}, "restored": 1, "invented": 0,
                      "sent": True}  # fmt: skip
    assert card not in json.dumps(row["decision_detail"])  # counts, never the value


def test_off_nothing_leaves_as_today(world, registry, monkeypatch):
    monkeypatch.setattr(envelope, "is_on", lambda: False)
    card = canaries.generate()[0].value
    recorder = Recorder({GEMINI_HOST: ok("unused"), GROQ_HOST: ok("unused")})
    outcome, _ = ask(world, registry, recorder, QUESTION.format(card))
    assert recorder.requests == [] and "envelope" not in (
        world.traces.get(outcome.trace_id)["decision_detail"] or {}
    )


def test_an_invented_stand_in_is_never_shown_and_falls_back(world, registry, monkeypatch):
    monkeypatch.setattr(envelope, "is_on", lambda: True)
    card = canaries.generate()[0].value
    recorder = Recorder({GEMINI_HOST: ok("Pay with [CARD_2] instead."), GROQ_HOST: ok("x")})
    outcome, shown = ask(world, registry, recorder, QUESTION.format(card))
    assert "[CARD_2]" not in shown and outcome.status != "answered"  # the local model is refused
    detail = world.traces.get(outcome.trace_id)["decision_detail"]["envelope"]
    assert detail["invented"] == 1 and detail["sent"] is True
    # the hosted call that was not shown still left the machine: its row is there
    children = world.traces.children(outcome.trace_id)
    assert any(c["executed"].startswith("gemini/") for c in children)


def test_a_private_subject_is_never_sealed_and_sent(world, registry, monkeypatch):
    monkeypatch.setattr(envelope, "is_on", lambda: True)
    card = canaries.generate()[0].value
    recorder = Recorder({GEMINI_HOST: ok("unused"), GROQ_HOST: ok("unused")})
    text = f"help me write to my doctor about my depression and the bill on card {card}"
    ask(world, registry, recorder, text)
    assert recorder.requests == []


def test_stand_ins_never_reach_a_trace_as_values(gate, values):
    pattern = re.compile(r"\[(CARD|AADHAAR|PAN|SSN|EMAIL|PHONE|KEY)_\d+\]")
    sealed = envelope.seal([f"{values['email']} {values['phone']}"], gate)
    assert all(pattern.fullmatch(s) for s in sealed.values)
    assert set(sealed.as_trace_detail()) == {"sealed", "kinds"}


def test_the_page_shows_the_switch_as_a_command_and_never_flips_it():
    from pathlib import Path

    from vesper.api import menu, server, views

    row = next(r for r in menu.settings_rows() if "sealed" in r["name"].lower())
    assert row["on"] is False and row["command"] == "vesper envelopes on"
    envelope.set_on(True)
    row = next(r for r in menu.settings_rows() if "sealed" in r["name"].lower())
    assert row["on"] is True and row["command"] == "vesper envelopes off"
    for module in (server, views, menu):
        assert "set_on(" not in Path(module.__file__).read_text(encoding="utf-8")
