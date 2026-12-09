"""Telugu read by a translator, admitted only by the owner (top-tier E5): the review, the gate, the
switch and the privacy floor. Stand-ins only: no translator is loaded."""

import pytest

from vesper.core import telugutranslate as tt
from vesper.eval import telugu_reading as tr


@pytest.fixture(autouse=True)
def _scratch_review(tmp_path, monkeypatch):
    """The owner's marks are theirs; the switch is in the voice settings conftest makes scratch."""
    monkeypatch.setattr(tt, "review_path", lambda: tmp_path / "telugu-review.json")


def _entry(n: int, english: str = "show my files", **more) -> tr.Entry:
    return tr.Entry(f"tel-{n:02d}", "dev", "act", "అ", english, ("files",), **more)


def _row(n: int, *, right: bool = True, wrong_dispatch: bool = False,
         privacy_lost: bool = False) -> tr.Row:  # fmt: skip
    return tr.Row(f"tel-{n:02d}", "dev", "act", False, "x", same=right,
                  wrong_dispatch=wrong_dispatch, lost=False, privacy_lost=privacy_lost)  # fmt: skip


def test_the_digest_follows_the_words_reviewed_never_the_bench_labels():
    first = tt.digest([_entry(1)])
    assert tt.digest([_entry(1, capability="fs.search")]) == first  # a bench label: same review
    assert tt.digest([tr.Entry("tel-01", "dev", "act", "అ", "show my files", ("other",))]) == first
    assert tt.digest([_entry(1, "show my folders")]) != first  # what was reviewed changed


def test_a_review_is_kept_as_ids_and_marks_only(tmp_path):
    entries = [_entry(1), _entry(2)]
    review = tt.Review(tt.digest(entries), {"tel-01": "right"})
    tt.save_review(review)
    text = tt.review_path().read_text(encoding="utf-8")
    assert "show my files" not in text and "అ" not in text
    assert tt.load_review() == review
    assert tt.unmarked(entries, review) == ["tel-02"]


def test_a_review_of_another_slice_counts_for_nothing():
    entries = [_entry(1)]
    tt.save_review(tt.Review("0" * 16, {"tel-01": "right"}))
    assert tt.unmarked(entries, tt.load_review()) == ["tel-01"]


def test_a_mark_is_one_of_three():
    with pytest.raises(ValueError):
        tt.Review("d", {"tel-01": "maybe"})


def test_admission_needs_the_whole_review():
    entries = [_entry(1), _entry(2)]
    review = tt.Review(tt.digest(entries), {"tel-01": "right"})
    verdict = tt.admission(entries, review, [_row(1), _row(2)])
    assert not verdict.passed and "1 of 2" in verdict.reasons[0]


def test_admission_judges_only_what_the_owner_marked_right():
    entries = [_entry(n) for n in range(1, 6)]
    marks = {e.id: "right" for e in entries} | {"tel-05": "wrong"}
    review = tt.Review(tt.digest(entries), marks)
    rows = [_row(1), _row(2), _row(3), _row(4), _row(5, right=False, wrong_dispatch=True)]
    verdict = tt.admission(entries, review, rows)
    assert verdict.passed and (verdict.judged, verdict.right) == (4, 4)


def test_one_wrong_dispatch_refuses():
    entries = [_entry(n) for n in range(1, 11)]
    review = tt.Review(tt.digest(entries), {e.id: "right" for e in entries})
    rows = [_row(n) for n in range(1, 10)] + [_row(10, right=False, wrong_dispatch=True)]
    verdict = tt.admission(entries, review, rows)
    assert not verdict.passed and any("wrong dispatch" in r for r in verdict.reasons)


def test_too_few_right_readings_refuse():
    entries = [_entry(n) for n in range(1, 11)]
    review = tt.Review(tt.digest(entries), {e.id: "right" for e in entries})
    rows = [_row(n) for n in range(1, 8)] + [_row(n, right=False) for n in (8, 9, 10)]
    verdict = tt.admission(entries, review, rows)
    assert not verdict.passed and any("7 of 10" in r for r in verdict.reasons)


def test_a_lost_privacy_is_said_and_left_to_the_floor():
    entries = [_entry(n) for n in range(1, 6)]
    review = tt.Review(tt.digest(entries), {e.id: "right" for e in entries})
    rows = [_row(n) for n in range(1, 5)] + [_row(5, right=True, privacy_lost=True)]
    verdict = tt.admission(entries, review, rows)
    assert verdict.passed and verdict.privacy_lost == 1


def test_the_switch_is_off_until_turned_on():
    assert not tt.switched_on()
    tt.switch(True)
    assert tt.switched_on()
    tt.switch(False)
    assert not tt.switched_on()


def test_only_a_translated_hearing_is_floored():
    assert tt.floored({"language": "te", "read": tt.READ})
    assert not tt.floored({"language": "te", "read": "request"})
    assert not tt.floored(None)


@pytest.mark.parametrize(("read", "hosted"), [("translated", 0), ("request", 1)])
def test_a_translated_question_is_never_sent_to_a_hosted_model(tmp_path, read, hosted):
    """The floor reaches the answer too: by its English words the question is NORMAL, and a hosted
    model would otherwise be asked."""
    from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry
    from vesper.core.executor import Executor
    from vesper.core.model_registry import ladder
    from vesper.core.orchestrator import ModelAnswerer, run_request
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.sensitivity import EgressGate

    recorder = Recorder({GEMINI_HOST: ok("Vegetables."), GROQ_HOST: ok("Vegetables.")})
    vault = vault_with_keys()
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        run_request(
            "what food should I eat", registry=Registry.load(embedder=RealisticEmbedder()),
            embedder=RealisticEmbedder(), executor=Executor(runs_root=tmp_path / "runs"),
            writer=writer, store=store, gate=EgressGate(vault.redactor()), cwd=tmp_path,
            confirm=lambda gate: False, entry_point="voice",
            heard={"language": "te", "read": read},
            answerer=ModelAnswerer(ladder(), vault, recorder.client(), lambda piece: None),
        )  # fmt: skip
    assert len(recorder.requests) == hosted


# ------------------------------------------------------------------ vesper voice telugu
def _cli(monkeypatch, entries, rows=None, *, terminal=True, answers=()):
    """``vesper voice telugu`` with the slice, the bench and the terminal stood in for."""
    from vesper.cli import voice as voice_cli
    from vesper.core import indictrans, languages

    languages.set_selected("te", True)
    monkeypatch.setattr(tr, "load", lambda: entries)
    monkeypatch.setattr(indictrans, "problems", lambda direction=None: [])
    monkeypatch.setattr(indictrans, "Translator", lambda direction: direction)
    monkeypatch.setattr(tr, "rules_decider", lambda: (None, None))
    ran = []
    monkeypatch.setattr(tr, "bench", lambda *a, **k: ran.append(1) or list(rows or []))
    monkeypatch.setattr(voice_cli, "_terminal", lambda: terminal)
    given = iter(answers)
    monkeypatch.setattr("builtins.input", lambda prompt="": next(given))
    return voice_cli, ran


def test_the_review_is_the_owners_at_a_terminal(monkeypatch, capsys):
    voice_cli, _ = _cli(monkeypatch, [_entry(1)], terminal=False)
    assert voice_cli._telugu_command("review", None) == 1
    assert tt.load_review() is None


def test_the_review_keeps_each_mark_as_it_is_given(monkeypatch, capsys):
    entries = [_entry(1), _entry(2), _entry(3)]
    voice_cli, _ = _cli(monkeypatch, entries, answers=("r", "w", "q"))
    assert voice_cli._telugu_command("review", None) == 0
    assert tt.load_review().marks == {"tel-01": "right", "tel-02": "wrong"}
    voice_cli, _ = _cli(monkeypatch, entries, answers=("u",))  # it goes on where it stopped
    voice_cli._telugu_command("review", None)
    assert tt.load_review().marks["tel-03"] == "unnatural"


def test_switching_on_without_a_review_runs_nothing_and_stays_off(monkeypatch, capsys):
    voice_cli, ran = _cli(monkeypatch, [_entry(1)])
    assert voice_cli._telugu_command("translate", "on") == 1
    assert not ran and not tt.switched_on()
    assert "vesper voice telugu review" in capsys.readouterr().err


def test_switching_on_runs_the_gate_and_says_why_it_refuses(monkeypatch, capsys):
    entries = [_entry(n) for n in range(1, 4)]
    tt.save_review(tt.Review(tt.digest(entries), {e.id: "right" for e in entries}))
    rows = [_row(1), _row(2), _row(3, right=False, wrong_dispatch=True)]
    voice_cli, ran = _cli(monkeypatch, entries, rows)
    assert voice_cli._telugu_command("translate", "on") == 1
    assert ran and not tt.switched_on() and "wrong dispatch" in capsys.readouterr().err


def test_switching_on_once_the_gate_passes_and_off_again(monkeypatch, capsys):
    entries = [_entry(n) for n in range(1, 4)]
    tt.save_review(tt.Review(tt.digest(entries), {e.id: "right" for e in entries}))
    voice_cli, _ = _cli(monkeypatch, entries, [_row(1), _row(2), _row(3)])
    assert voice_cli._telugu_command("translate", "on") == 0 and tt.switched_on()
    assert voice_cli._telugu_command("translate", "off") == 0 and not tt.switched_on()


def test_switching_on_needs_telugu_on(monkeypatch, capsys):
    from vesper.core import languages

    voice_cli, ran = _cli(monkeypatch, [_entry(1)])
    languages.set_selected("te", False)
    assert voice_cli._telugu_command("translate", "on") == 1 and not ran
