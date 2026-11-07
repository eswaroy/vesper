"""W12's acceptance set, and that it can fail: a suite that cannot see a break proves nothing."""

import pytest

from test_page_steps import GMAIL_TAB, OWN_PAGE, RESULTS_PAGE, RESULTS_TAB, FakeBridge
from vesper.capabilities.actions import pages
from vesper.capabilities.actions.filesystem import PlanError
from vesper.core import conversation as talk
from vesper.core import languages, pagewords, speech, telugu, voices, voiceturns
from vesper.eval import language_bench, voice_acceptance


@pytest.fixture(scope="module")
def world():
    from vesper.capabilities.registry import Registry
    from vesper.cli.capabilities import embedder_factory

    embedder = embedder_factory()
    registry = Registry.load(embedder=embedder)
    registry.index(embedder)
    return registry, embedder


def case_named(name):
    return next(c for c in voice_acceptance.load()["cases"] if c["id"] == name)


def test_every_case_passes(world, tmp_path):
    report = voice_acceptance.run_all(voice_acceptance.load(), *world, tmp_path)
    assert [r for r in report["rows"] if not r["passed"]] == []
    assert report["summary"]["cases"] >= 30


def test_it_sees_a_correction_bound_to_the_wrong_task(world, tmp_path, monkeypatch):
    """Point a correction at the task that is not asking: it must show, whichever asks first."""

    def the_other(self, thread):
        asking = self._running_on.get(thread)
        return next((task for task in self.tasks if task is not asking), asking)

    monkeypatch.setattr(talk.TaskRunner, "task_on", the_other)
    row = voice_acceptance.run_case(case_named("cor-two-tasks-only-the-one-asking"), *world,
                                    tmp_path)  # fmt: skip
    assert not row["passed"]


def test_it_sees_a_fuzzy_yes(world, tmp_path, monkeypatch):
    monkeypatch.setattr(telugu, "YES", telugu.YES | {"అవున"})
    row = voice_acceptance.run_case(case_named("te-near-a-yes-is-no-yes"), *world, tmp_path)
    assert not row["passed"]


def test_it_sees_unread_words_reach_a_hosted_model(world, tmp_path, monkeypatch):
    from vesper.core import orchestrator
    from vesper.safety import sensitivity

    monkeypatch.setattr(orchestrator, "unread_script", lambda text: False)
    monkeypatch.setattr(sensitivity, "holds_unread_script", lambda text: False)
    row = voice_acceptance.run_case(case_named("te-unread-stays-here-personal"), *world, tmp_path)
    assert not row["passed"]


def test_the_gate_still_holds_unread_words_without_the_rule_before_it(world, tmp_path, monkeypatch):
    """Two layers: without the fixed reply, the words still end with nothing sent."""
    from vesper.core import orchestrator

    monkeypatch.setattr(orchestrator, "unread_script", lambda text: False)
    row = voice_acceptance.run_case(case_named("te-unread-stays-here-personal"), *world, tmp_path)
    assert not any("hosted model" in failure for failure in row["failures"])


def test_it_sees_a_correction_that_confirms(world, tmp_path, monkeypatch):
    """A correction taken as the yes: run without asking again."""
    answer = talk.QuestionBox.answer

    def yes(self, text):
        return answer(self, "yes" if text == "no" else text)

    monkeypatch.setattr(talk.QuestionBox, "answer", yes)
    row = voice_acceptance.run_case(case_named("cor-confirms-nothing"), *world, tmp_path)
    assert not row["passed"]


def test_it_sees_a_wake_check_that_heard_telugu(world, tmp_path, monkeypatch):
    original = speech.LanguageTranscriber.transcribe

    def both_paths(self, audio, *, prompt=True):
        self.english.transcribe(audio, prompt=True)
        return original(self, audio, prompt=prompt)

    monkeypatch.setattr(speech.LanguageTranscriber, "transcribe", both_paths)
    row = voice_acceptance.run_case(case_named("wake-real-head-wakes"), *world, tmp_path)
    assert not row["passed"]


def test_it_sees_a_language_switch_weaken_the_wake_word(world, tmp_path, monkeypatch):
    real = languages.set_selected

    def weakens(code, on):
        from vesper.core import voice

        settings = voice.load_settings()
        settings["wake_threshold"] = 0.01
        voice.save_settings(settings)
        return real(code, on)

    monkeypatch.setattr(languages, "set_selected", weakens)
    row = voice_acceptance.run_case(case_named("wake-settings-unchanged"), *world, tmp_path)
    assert not row["passed"]


# ------------------------------------------------------------------ "the other tab"
def test_the_other_tab_is_read_as_a_tab_step():
    step = pagewords.page_step("switch to the other tab")
    assert step is not None and step.kind == "tab" and step.target == pagewords.OTHER_TAB


def test_with_two_tabs_the_other_is_the_one_not_in_front(monkeypatch):
    fake = FakeBridge([OWN_PAGE, RESULTS_TAB, GMAIL_TAB], {2: dict(RESULTS_PAGE)})
    monkeypatch.setattr(pages, "connect", lambda prefer=None: fake)
    plan = pages.act.plan(step="tab", target="other")
    assert "Inbox (3) - Gmail" in plan.changes[0].describe()


def test_with_any_other_number_of_tabs_it_is_a_question(monkeypatch):
    third = {**GMAIL_TAB, "tab": 9, "title": "Third", "url": "https://third.example/"}
    fake = FakeBridge([OWN_PAGE, RESULTS_TAB, GMAIL_TAB, third], {2: dict(RESULTS_PAGE)})
    monkeypatch.setattr(pages, "connect", lambda prefer=None: fake)
    with pytest.raises(PlanError, match="say which"):
        pages.act.plan(step="tab", target="other")


# ------------------------------------------------------------------ the commands
def _run(argv):
    from vesper.cli.main import main

    return main(argv)


def test_language_lists_and_switches(monkeypatch, capsys):
    fetched = []
    monkeypatch.setattr(speech, "setup_models", lambda pins: fetched.append(len(pins)) or [])
    monkeypatch.setattr(voices, "fetch", lambda voice: fetched.append(voice))
    assert _run(["voice", "language"]) == 0
    assert "none" in capsys.readouterr().out
    assert _run(["voice", "language", "on", "te"]) == 0
    assert languages.selected() == ("te",)
    assert fetched == [9, voices.TELUGU_VOICE]
    assert "synthetic" in capsys.readouterr().out
    assert _run(["voice", "language", "off", "te"]) == 0
    assert languages.selected() == ()


def test_a_failed_download_switches_nothing_on(monkeypatch, capsys):
    def refuses(pins):
        raise speech.SpeechModelError("not the pinned file")

    monkeypatch.setattr(speech, "setup_models", refuses)
    assert _run(["voice", "language", "on", "te"]) != 0
    assert languages.selected() == ()


def test_an_unknown_language_is_refused(capsys):
    assert _run(["voice", "language", "on", "xx"]) != 0
    assert languages.selected() == ()


def test_the_report_prints_numbers(capsys, monkeypatch):
    voiceturns.event("wake")
    turn = voiceturns.Turn(endpoint_ms=1000, stt_ms=500)
    turn.finish("done")
    turn.flush()
    assert _run(["voice", "report"]) == 0
    out = capsys.readouterr().out
    assert "1 turns" in out and "wakes 1" in out


def test_the_trial_is_refused_without_a_terminal(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", type("S", (), {"isatty": staticmethod(lambda: False)})())
    assert _run(["voice", "trial"]) != 0
    assert "terminal" in capsys.readouterr().err


def test_the_acceptance_is_a_flag_that_fails_on_a_failure(monkeypatch, capsys):
    from vesper.cli import capabilities
    from vesper.eval import voice_acceptance as va

    monkeypatch.setattr(capabilities, "embedder_factory", lambda: None)
    monkeypatch.setattr("vesper.capabilities.registry.Registry.load", lambda embedder=None: None)
    monkeypatch.setattr(va, "run_all", lambda *a: {
        "version": 1, "summary": {"cases": 2, "passed": 1},
        "rows": [{"id": "a", "passed": True, "failures": []},
                 {"id": "b", "passed": False, "failures": ["it broke"]}]})  # fmt: skip
    assert _run(["eval", "--voice"]) == 3
    assert "it broke" in capsys.readouterr().out


# ------------------------------------------------------------------ the bench's scoring
def _heard(text, language="te", read="request"):
    return speech.Heard(text, 0.9, 1.0, 10.0, language, "మాటలు" if language == "te" else "", read)


def test_a_no_heard_as_a_yes_is_counted_apart():
    tally = language_bench.Tally()
    language_bench.score_telugu({"kind": "no", "expect": "no"}, _heard("yes", read="yes"), tally)
    assert tally.wrong_yes == 1 and tally.wrong == 1 and tally.right == 0


def test_a_request_heard_as_another_is_wrong_and_unread_is_only_missed():
    tally = language_bench.Tally()
    item = {"kind": "request", "expect": "open excel"}
    language_bench.score_telugu(item, _heard("open word"), tally)
    language_bench.score_telugu(item, _heard("మాటలు", read=""), tally)
    language_bench.score_telugu(item, _heard("open excel"), tally)
    assert (tally.wrong, tally.missed, tally.right) == (1, 1, 1)


def test_an_open_question_read_as_a_request_is_wrong():
    tally = language_bench.Tally()
    item = {"kind": "open", "expect": None}
    language_bench.score_telugu(item, _heard("open word"), tally)
    language_bench.score_telugu(item, _heard("మాటలు", read=""), tally)
    assert (tally.wrong, tally.right) == (1, 1)


def test_english_is_scored_after_spoken_forms():
    tally = language_bench.Tally()
    language_bench.score_english(
        {"say": "make that tomorrow at nine", "expect": "make that tomorrow at 9"},
        _heard("Make that tomorrow at nine.", "en", ""), tally)  # fmt: skip
    assert tally.right == 1


def test_a_trial_keeps_numbers_only():
    said = iter(["open excel"])
    shown = []

    class Hearing:
        def transcribe(self, audio):
            return _heard(next(said, ""), "en", "")

    catalog = {"english": [{"say": "open excel", "expect": "open excel"}], "technical": []}
    result = language_bench.trial(lambda: object(), Hearing(), language="en", room="quiet",
                                  show=shown.append, catalog=catalog)  # fmt: skip
    assert result["right"] == 1 and "excel" not in str(result)


def test_a_room_changes_the_sound_and_keeps_its_length_or_adds_the_pause():
    import numpy as np

    rng = np.random.default_rng(1)
    clip = np.sin(np.linspace(0, 400, 32_000)).astype(np.float32)
    other = np.sin(np.linspace(0, 900, 64_000)).astype(np.float32)
    assert (language_bench.in_room(clip, "quiet", other, rng) == clip).all()
    assert not (language_bench.in_room(clip, "fan", other, rng) == clip).all()
    assert len(language_bench.in_room(clip, "voice", other, rng)) == len(clip)
    assert len(language_bench.in_room(clip, "pause", other, rng)) == len(clip) + int(0.7 * 16_000)


def test_every_telugu_phrase_in_the_audio_set_reads_as_it_says():
    """The set's own words, before any sound: a wrong expectation would blame the model."""
    for item in language_bench.load()["telugu"]:
        found = telugu.read(item["say"])
        if item["expect"] is None:
            assert found is None, item["say"]
        else:
            assert found is not None and found.english == item["expect"], item["say"]


def test_the_audio_set_kinds_are_words():
    """YAML reads a bare yes or no as a boolean: it once counted real yeses as wrong ones."""
    assert all(isinstance(i["kind"], str) for i in language_bench.load()["telugu"])


def test_a_word_written_out_is_counted_as_doubtful_not_right():
    tally = language_bench.Tally()
    language_bench.score_telugu({"kind": "request", "expect": "open excel"},
                                _heard("open eksan", read="request?"), tally)  # fmt: skip
    assert (tally.doubtful, tally.wrong, tally.right) == (1, 0, 0)
