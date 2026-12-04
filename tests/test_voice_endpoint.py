"""Where a spoken request ends (2026-10-10, the owner: "it stops listening mid-sentence").

A pause to think used to end the utterance after 800 ms, so one sentence became two half-
requests. Words that end where a sentence cannot now wait for the rest, the asleep phrase ends
as an awake one does once the wake word has fired, and every spoken request's trace says how
its words were cut from the sound. Frames are lists and transcriptions are scripted: no
microphone, no model. The real behaviour is measured by `vesper voice bench --pauses`.
"""

import numpy as np
import pytest

from test_conversation import WAIT, Steps, make
from test_voice import LOUD, WAKE, FakeTranscriber, frame, silence, speech_
from vesper.core import voice
from vesper.eval import endpoint_bench

QUIET_BLOCKS = voice.END_SILENCE_MS // 80  # quiet blocks that end an utterance


def ends(*blocks):
    """Speech, then quiet enough to end it and to outlast any hold."""
    return [*blocks, *silence((voice.END_SILENCE_MS + voice.HOLD_MS) // 80 + 2)]


@pytest.mark.parametrize(
    ("text", "cut"),
    [("Find a research paper about.", True), ("Open the Downloads folder and...", True),
     ("Remind me to call the...", True), ("search my notes for", True),
     ("Open the report,", True), ("um", True), ("open my", True),
     ("Find a research paper about attention.", False), ("call her", False),
     ("open it", False), ("what can you do", False), ("open excel please", False),
     ("do that", False), ("", False)],
)  # fmt: skip
def test_words_that_cannot_end_a_sentence(text, cut):
    assert voice.unfinished(text) is cut


def test_pauses_are_the_quiet_between_words_only():
    def audio(*blocks):
        return np.concatenate(blocks).astype(np.float32) / 32768.0

    blocks = [*silence(5), *speech_(3), *silence(4), *speech_(2), *silence(2), *speech_(2),
              *silence(9)]  # fmt: skip
    assert voice.pauses(audio(*blocks), voice.SILENCE_RMS) == [320]  # 160 ms is no pause


def test_unfinished_words_wait_for_the_rest_and_the_whole_is_heard_again():
    first = np.concatenate(speech_(5)).astype(np.float32) / 32768.0
    rest = iter([*silence(15), *speech_(4), *silence(QUIET_BLOCKS + 1)])  # 1.2 s, then more
    transcriber = FakeTranscriber(("Find a research paper about attention.", 0.9))
    heard = voice.Heard("Find a research paper about.", 0.8, 0.4, 5.0)
    audio, heard, held, joined = voice.hold_for_more(rest, transcriber, first, heard)
    assert (held, joined) == (1, 1) and heard.text == "Find a research paper about attention."
    assert transcriber.audio == [(np.float32, len(audio))]  # once more, on everything said
    assert len(audio) > len(first)


def test_nothing_more_said_hands_the_words_on_as_heard():
    first = np.concatenate(speech_(5)).astype(np.float32) / 32768.0
    rest = iter(silence(100))
    transcriber = FakeTranscriber()
    heard = voice.Heard("Find a research paper about.", 0.8, 0.4, 5.0)
    audio, kept, held, joined = voice.hold_for_more(rest, transcriber, first, heard)
    assert (held, joined) == (1, 0) and kept is heard and transcriber.audio == []
    assert len(list(rest)) == 100 - voice.HOLD_MS // 80  # it waited the hold, no longer


def test_no_hold_when_switched_off_or_the_words_are_finished():
    first = np.concatenate(speech_(5)).astype(np.float32) / 32768.0
    heard = voice.Heard("Find a research paper about.", 0.8, 0.4, 5.0)
    done = voice.Heard("Open excel.", 0.8, 0.4, 5.0)
    for words, hold in ((heard, 0), (done, voice.HOLD_MS)):
        rest = iter(silence(10))
        _, _, held, joined = voice.hold_for_more(rest, FakeTranscriber(), first, words,
                                                 hold_ms=hold)  # fmt: skip
        assert (held, joined) == (0, 0) and len(list(rest)) == 10


def test_the_turn_model_hears_the_whole_request_while_holding_for_the_rest():
    first = np.concatenate(speech_(5)).astype(np.float32) / 32768.0
    rest = iter([*silence(15), *speech_(4), *silence(QUIET_BLOCKS + 1)])
    seen, checks = [], []

    def turn(audio):
        seen.append(len(audio))
        return 0.9

    transcriber = FakeTranscriber(("Find a research paper about attention.", 0.9))
    heard = voice.Heard("Find a research paper about.", 0.8, 0.4, 5.0)
    audio, heard, held, joined = voice.hold_for_more(
        rest, transcriber, first, heard, turn=turn, turn_after_ms=320, turn_checks=checks
    )
    assert (held, joined) == (1, 1) and checks == [0.9]
    assert seen == [len(audio)]  # what came before the pause is in what it judged
    assert len(audio) == len(first) + (15 + 4 + 4) * voice.FRAME_SAMPLES  # ended at the check


class Recording(Steps):
    """Steps that also keep what each task carried about how it was heard."""

    def __init__(self):
        super().__init__()
        self.heard = []

    def __call__(self, session, step, task):
        self.heard.append(task.heard)
        return super().__call__(session, step, task)


def test_a_pause_mid_sentence_is_one_request_not_two():
    steps = Recording()
    frames = ends(*speech_(5), *silence(15), *speech_(4))  # 1.2 s pause after "about"
    chat, runner, _, _, _ = make(steps, ("Find a research paper about.", 0.9),
                                 ("Find a research paper about attention.", 0.9),
                                 frames=frames)  # fmt: skip
    chat.awake = True
    chat.run()
    assert runner.wait_idle(WAIT)
    assert steps.ran == [(1, "Find a research paper about attention")]  # one task, whole
    (heard,) = steps.heard
    assert heard["held"] == 1 and heard["joined"] == 1 and heard["pauses"] >= 1
    assert heard["longest_pause_ms"] >= 1200 and heard["confidence"] == 0.9


def test_the_same_pause_after_finished_words_starts_a_second_request():
    steps = Recording()
    frames = [*speech_(5), *silence(15), *ends(*speech_(4))]
    chat, runner, _, _, _ = make(steps, ("Open excel.", 0.9), ("Open notepad.", 0.9),
                                 frames=frames)  # fmt: skip
    chat.awake = True
    chat.run()
    assert runner.wait_idle(WAIT)
    assert sorted(step for _, step in steps.ran) == ["Open excel", "Open notepad"]
    assert [h["held"] for h in steps.heard] == [0, 0]


def test_a_turn_the_model_hears_unfinished_waits_through_a_pause_after_finished_words():
    steps = Recording()
    frames = ends(*speech_(5), *silence(15), *speech_(4))  # 1.2 s pause after "Open excel"
    answers = iter([0.1, 0.9])
    chat, runner, _, _, _ = make(steps, ("Open excel and notepad.", 0.9), frames=frames,
                                 turn=lambda audio: next(answers), turn_after_ms=320,
                                 turn_wait_ms=2000)  # fmt: skip
    chat.awake = True
    chat.run()
    assert runner.wait_idle(WAIT)
    assert steps.ran == [(1, "Open excel and notepad")]
    (heard,) = steps.heard
    assert heard["held"] == 0 and heard["turn"] == {"checks": 2, "waited": 1, "last": 0.9}


def test_without_a_turn_model_the_trace_says_nothing_of_one():
    steps = Recording()
    chat, runner, _, _, _ = make(steps, ("Open excel.", 0.9), frames=ends(*speech_(5)))
    chat.awake = True
    chat.run()
    assert runner.wait_idle(WAIT)
    assert "turn" not in steps.heard[0]


def test_a_control_phrase_is_never_held():
    """ "go on" ends on "on", but it is the resume phrase: said, and nothing waits."""
    frames = [*speech_(3), *silence(QUIET_BLOCKS + 3), *ends(*speech_(4))]
    chat, runner, steps, speaker, _ = make(None, ("go on", 0.9), ("open notepad", 0.9),
                                           frames=frames)  # fmt: skip
    chat.awake = True
    chat.run()
    assert runner.wait_idle(WAIT)
    assert "Nothing is on hold." in speaker.said and steps.ran == [(1, "open notepad")]


def test_after_the_wake_word_the_phrase_ends_as_an_awake_one_does():
    """Asleep, 560 ms of quiet ends a phrase; once the wake word fired it is a request, and
    a 640 ms pause no longer cuts it."""
    frames = [frame(LOUD, marker=WAKE), *speech_(3), *silence(8), *ends(*speech_(4))]
    # The wake word's check (its first 2 s, without the vocabulary), then the whole request.
    transcriber = FakeTranscriber(("Hey Vesper, open notepad", 0.9),
                                  ("Hey Vesper, open notepad please.", 0.9))  # fmt: skip
    chat, runner, steps, _, _ = make(None, frames=frames)
    chat.transcriber = transcriber
    chat.run()
    assert runner.wait_idle(WAIT) and steps.ran == [(1, "open notepad please")]
    assert transcriber.prompts == [False, True]
    assert transcriber.audio[1][1] >= 16 * voice.FRAME_SAMPLES  # the pause did not cut it


def test_vesper_and_an_unfinished_request_wait_for_the_rest():
    steps = Recording()
    frames = [frame(LOUD, marker=WAKE), *speech_(4), *silence(15), *ends(*speech_(4))]
    # The wake word's check, the phrase heard for its words, then the rest joined to it.
    chat, runner, _, _, _ = make(steps, ("Hey Vesper, find a paper about", 0.9),
                                 ("Hey Vesper, find a paper about", 0.9),
                                 ("Hey Vesper, find a paper about transformers.", 0.9),
                                 frames=frames)  # fmt: skip
    chat.run()
    assert runner.wait_idle(WAIT)
    assert steps.ran == [(1, "find a paper about transformers")]
    assert steps.heard[0]["joined"] == 1


def test_the_benchs_pauses_follow_the_published_distribution():
    rng = np.random.default_rng(1)
    drawn = [endpoint_bench.pause_ms(rng) for _ in range(20_000)]
    assert 560 <= float(np.median(drawn)) <= 660
    assert 0.26 <= sum(d > 1000 for d in drawn) / len(drawn) <= 0.32
    assert min(drawn) >= endpoint_bench.MIN_PAUSE_MS


def test_a_bench_setting_with_the_turn_model_hears_through_it():
    audio = np.concatenate([*speech_(10), *silence(60)])
    asked = []

    def turn(audio):
        asked.append(len(audio))
        return 0.9

    timed = endpoint_bench._Timed(FakeTranscriber(("Open excel.", 0.9), ("Open excel.", 0.9)))
    setting = endpoint_bench.Setting(1000, voice.HOLD_MS, turn_after_ms=320)
    tasks = endpoint_bench._hear(audio, timed, setting, turn)
    assert tasks.at == [10 + 4] and len(asked) == 1  # ended at the model's first check
    assert tasks.heard[0]["turn"]["checks"] == 1
    plain = endpoint_bench._hear(audio, timed, endpoint_bench.Setting(1000, 0), turn)
    assert plain.at == [10 - (-voice.END_SILENCE_MS // 80)] and len(asked) == 1  # never asked


def test_the_bench_renders_which_settings_used_the_turn_model():
    plain = endpoint_bench.Result(1000, voice.HOLD_MS)
    model = endpoint_bench.Result(1000, voice.HOLD_MS, turn_after_ms=320, turn_wait_ms=2000)
    text = endpoint_bench.render([plain, model])
    assert "turn 320/2000" in text and "no turn" in text


def test_a_sentence_said_whole_is_cut_between_two_of_its_words():
    audio = np.arange(16_000 * 3, dtype=np.int16)
    words = [("Find", 0.10, 0.40), (" a", 0.45, 0.55), (" paper", 0.60, 1.00),
             (" about", 1.10, 1.50), (" attention.", 1.70, 2.40)]  # fmt: skip
    rng = np.random.default_rng(0)
    first, second = endpoint_bench._cut_inside(audio, words, "hesitation", rng)
    # after "a" (gap 0.55-0.60) or after "about" (gap 1.50-1.70): cut in the gap's middle
    assert len(first) in (int(0.575 * 16_000), int(1.60 * 16_000))
    assert len(first) + len(second) == len(audio)
    assert endpoint_bench._cut_inside(audio, words[:1], "any word", rng) is None  # one word


def test_the_bench_splits_after_an_unfinished_word_when_asked():
    rng = np.random.default_rng(3)
    words = ["find", "a", "research", "paper", "about", "attention"]
    cuts = {endpoint_bench._split_at(words, "hesitation", rng) for _ in range(50)}
    assert cuts <= {2, 5} and cuts  # after "a" or after "about"


def test_the_quiet_waited_is_the_turn_models_when_it_ended_the_request():
    def cut(checks=0, waited=0, last=0.0, held=0):
        return voice.Endpoint(900, 0, 0, held, 0, 0.9, turn_checks=checks, turn_waited=waited,
                              turn_last=last)  # fmt: skip

    def wait(c):
        return voice.quiet_waited(c, 1000, 2400, 320, 3000, 0.5)

    assert wait(cut()) == 1000  # no model: the fixed quiet
    assert wait(cut(checks=1, last=0.9)) == 320  # ended at its first check
    assert wait(cut(checks=1, waited=1, last=0.2)) == 3000  # heard unfinished: waited longer
    assert wait(cut(checks=1, last=0.9, held=1)) == 320 + 2400  # and the word hold after it
