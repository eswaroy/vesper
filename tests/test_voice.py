"""Voice (Phase 4, deliverable 7): pinned models, the loop, read-back, and the gate's voice rule.

Every device is a fake: no microphone, no speakers, no PowerShell, no network. The real models
are measured by `vesper voice bench`, never here.
"""

import hashlib
from types import SimpleNamespace

import httpx
import numpy as np
import pytest

from vesper.core import speech, voice
from vesper.core.speech import Heard
from vesper.eval import voice_bench
from vesper.safety.confirm import NOT_BY_VOICE, SPOKEN_REASON, settle

LOUD = 3000  # int16 amplitude: speech
WAKE = 7  # a frame whose first sample is this "says the wake word" to the fake scorer


def frame(level=0, marker=None):
    block = np.full(voice.FRAME_SAMPLES, level, dtype=np.int16)
    if level:
        block[1::2] = -level  # a square wave: RMS = level
    if marker is not None:
        block[0] = marker
    return block


def silence(n):
    return [frame() for _ in range(n)]


def speech_(n):
    return [frame(LOUD) for _ in range(n)]


def said(*blocks):
    """The frames of one spoken turn: speech, then enough silence to end it."""
    return [*blocks, *silence(voice.END_SILENCE_MS // 80 + 2)]


class FakeWake:
    def __init__(self):
        self.resets = 0

    def score(self, block):
        return 0.9 if block[0] == WAKE else 0.0

    def reset(self):
        self.resets += 1


class FakeTranscriber:
    """Hands back scripted transcriptions, one per utterance, and remembers what it got."""

    def __init__(self, *heard):
        self.heard = list(heard)
        self.audio = []
        self.prompts = []  # whether each was heard with vesper's vocabulary (2026-10-16)

    def transcribe(self, audio, *, prompt=True):
        self.audio.append((audio.dtype, len(audio)))
        self.prompts.append(prompt)
        text, confidence = self.heard.pop(0)
        return Heard(text, confidence, len(audio) / 16000, 5.0)


class FakeSpeaker:
    def __init__(self):
        self.said = []

    def say(self, text):
        self.said.append(text)


def make_loop(frames, *heard, handle=None, **kw):
    handled = []
    speaker = FakeSpeaker()
    loop = voice.VoiceLoop(
        frames, wake=FakeWake(), transcriber=FakeTranscriber(*heard), speaker=speaker,
        handle=handle or (lambda text: handled.append(text) or f"did {text}"), **kw,
    )  # fmt: skip
    return loop, handled, speaker


# ------------------------------------------------------------------ words
@pytest.mark.parametrize(
    ("text", "answer"),
    [("Yes.", True), ("yeah go ahead", True), ("OK", True), ("do it", True),
     ("No.", False), ("nope", False), ("cancel that", False), ("no, go ahead", False),
     ("yes, no, wait", None), ("maybe", None), ("", None), ("the weather", None)],
)  # fmt: skip
def test_yes_or_no(text, answer):
    assert voice.yes_or_no(text) is answer


def test_numbers_and_the_wake_word():
    assert voice.number("the second one", 3) == 2 and voice.number("three", 2) is None
    assert voice.number("go to the first", 3) == 1  # "to" is not "two"
    assert voice.strip_wake_word("Vesper, convert report.pdf to word.") == (
        "convert report.pdf to word."
    )
    assert voice.strip_wake_word("hey vesper open my notes") == "open my notes"
    assert voice.strip_wake_word("Vespers are evening prayers") == "Vespers are evening prayers"


# ------------------------------------------------------------------ one utterance
def test_an_utterance_ends_after_silence_and_is_float_audio():
    audio = voice.utterance(iter(speech_(10) + silence(20)))
    quiet = -(-voice.END_SILENCE_MS // 80)  # the quiet blocks that end it are kept with it
    assert audio.dtype == np.float32 and len(audio) == (10 + quiet) * voice.FRAME_SAMPLES
    assert np.abs(audio).max() <= 1.0


def test_a_turn_the_model_hears_finished_ends_at_its_first_check():
    seen = []
    checks = []

    def turn(audio):
        seen.append(len(audio))
        return 0.9

    audio = voice.utterance(iter(speech_(10) + silence(20)), turn=turn, turn_after_ms=320,
                            turn_checks=checks)  # fmt: skip
    assert len(audio) == (10 + 4) * voice.FRAME_SAMPLES  # 4 quiet blocks, not 13
    assert seen == [len(audio)] and checks == [0.9]  # what it heard is what was kept


def test_a_turn_the_model_hears_unfinished_waits_as_before():
    checks = []
    audio = voice.utterance(iter(speech_(10) + silence(40)), turn=lambda audio: 0.1,
                            turn_after_ms=320, turn_checks=checks)  # fmt: skip
    quiet = -(-voice.END_SILENCE_MS // 80)
    assert len(audio) == (10 + quiet) * voice.FRAME_SAMPLES
    assert checks == [0.1]  # asked once in a quiet run


def test_an_unfinished_turn_may_wait_longer_than_the_fixed_quiet():
    audio = voice.utterance(iter(speech_(10) + silence(60)), turn=lambda audio: 0.1,
                            turn_after_ms=320, turn_wait_ms=2000)  # fmt: skip
    assert len(audio) == (10 + 25) * voice.FRAME_SAMPLES


def test_speech_after_an_unfinished_check_asks_again_at_the_next_quiet():
    checks = []
    frames = speech_(5) + silence(6) + speech_(5) + silence(20)
    voice.utterance(iter(frames), turn=lambda audio: 0.2 if not checks else 0.95,
                    turn_after_ms=320, turn_checks=checks)  # fmt: skip
    assert checks == [0.2, 0.95]


def test_without_a_turn_model_the_fixed_rule_is_unchanged():
    plain = voice.utterance(iter(speech_(10) + silence(20)))
    assert len(plain) == len(voice.utterance(iter(speech_(10) + silence(20)), turn=None,
                                             turn_after_ms=320))  # fmt: skip


def test_nothing_said_after_the_wake_word_is_no_utterance():
    assert voice.utterance(iter(silence(100))) is None
    assert voice.utterance(iter([])) is None


def test_a_long_utterance_is_capped():
    audio = voice.utterance(iter(speech_(1000)))
    blocks = -(-voice.MAX_UTTERANCE_MS // 80)  # the first block at or past the cap ends it
    assert len(audio) == blocks * voice.FRAME_SAMPLES


# ------------------------------------------------------------------ the loop
def test_a_clear_request_is_handled_and_the_reply_spoken():
    frames = [*silence(5), frame(marker=WAKE), *said(*speech_(8))]
    loop, handled, speaker = make_loop(frames, ("convert report.pdf to word", 0.93))
    assert loop.run() == 1
    assert handled == ["convert report.pdf to word"]
    assert speaker.said == ["did convert report.pdf to word"]
    assert loop.wake.resets == 1  # the wake word's tail cannot wake it again


def test_no_wake_word_no_request():
    loop, handled, speaker = make_loop([*silence(5), *speech_(20), *silence(20)])
    assert loop.run() == 0 and handled == [] and speaker.said == []
    assert loop.transcriber.audio == []  # nothing was even transcribed


def test_a_shaky_transcription_is_read_back_and_a_yes_goes_ahead():
    frames = [frame(marker=WAKE), *said(*speech_(8)), *said(*speech_(4))]
    loop, handled, speaker = make_loop(frames, ("convert report to word", 0.41), ("yes", 0.9))
    loop.run()
    assert speaker.said[0] == "I heard: convert report to word. Is that right?"
    assert handled == ["convert report to word"]


def test_a_shaky_transcription_denied_does_nothing():
    frames = [frame(marker=WAKE), *said(*speech_(8)), *said(*speech_(4))]
    loop, handled, speaker = make_loop(frames, ("delete my notes", 0.30), ("no", 0.9))
    turns = []
    loop.on_turn = turns.append
    loop.run()
    assert handled == [] and speaker.said[-1] == "Okay, nothing done."
    assert turns[0].read_back and turns[0].confirmed is False and turns[0].reply is None


def test_an_unclear_answer_twice_is_a_no():
    frames = [frame(marker=WAKE), *said(*speech_(8)), *said(*speech_(4)), *said(*speech_(4))]
    loop, handled, speaker = make_loop(
        frames, ("move the files", 0.2), ("the weather", 0.9), ("hmm", 0.9)
    )
    loop.run()
    assert handled == [] and "Please say yes or no." in speaker.said


def test_the_microphone_is_drained_after_every_spoken_line():
    drained = []
    frames = [frame(marker=WAKE), *said(*speech_(8)), *said(*speech_(4))]
    loop, handled, speaker = make_loop(
        frames, ("convert it", 0.4), ("yes", 0.9), drain=lambda: drained.append(len(speaker.said))
    )
    loop.run()
    assert drained == [1, 2]  # after the read-back question, and after the reply


def test_the_wake_word_is_not_part_of_the_request():
    frames = [frame(marker=WAKE), *said(*speech_(8))]
    loop, handled, _ = make_loop(frames, ("Hey Vesper, open my notes", 0.9))
    loop.run()
    assert handled == ["open my notes"]


def test_only_the_wake_word_is_no_request():
    frames = [frame(marker=WAKE), *said(*speech_(8))]
    loop, handled, speaker = make_loop(frames, ("Vesper.", 0.9))
    assert loop.run() == 0 and handled == [] and speaker.said == []


def test_stop_ends_the_loop():
    loop, *_ = make_loop([frame(marker=WAKE)] * 10)
    assert loop.run(should_stop=lambda: True) == 0


# ------------------------------------------------------------------ the gate by voice
def gate(**kw):
    values = {"capability": "fs.organise", "required": True, "always": False,
              "reasons": ("it changes your files",), "writes": ("C:/x",),
              "reversible": True}  # fmt: skip
    return SimpleNamespace(**(values | kw))


def test_voice_confirms_an_ordinary_gate_and_shows_the_plan():
    shown = []
    frames = said(*speech_(4))
    loop, _, speaker = make_loop(frames, ("yes go ahead", 0.9))
    confirm = voice.VoiceConfirm(loop, show=shown.append)
    assert confirm(gate()) is True
    assert shown and speaker.said[0] == (
        "That runs fs organise, and it asks first: it changes your files. It can be undone. "
        "Go ahead?"
    )


def test_a_spoken_dispatch_reads_back_the_heard_words_at_the_gate():
    frames = [frame(marker=WAKE), *said(*speech_(8)), *said(*speech_(4))]
    asked = []

    def handle(text):
        asked.append(confirm(gate(reasons=(SPOKEN_REASON,), writes=())))
        return None

    loop, _, speaker = make_loop(frames, ("convert report.pdf to word", 0.95), ("yes", 0.9),
                                 handle=handle)  # fmt: skip
    confirm = voice.VoiceConfirm(loop)
    loop.run()
    assert asked == [True]
    assert speaker.said[0] == (
        "I heard: convert report.pdf to word. That runs fs organise. Go ahead?"
    )
    assert loop.pending is None  # cleared once the request is handled


def test_words_already_confirmed_are_not_read_back_twice():
    frames = [frame(marker=WAKE), *said(*speech_(8)), *said(*speech_(4)), *said(*speech_(4))]

    def handle(text):
        confirm(gate(reasons=(SPOKEN_REASON,), writes=()))

    loop, _, speaker = make_loop(frames, ("convert it", 0.2), ("yes", 0.9), ("yes", 0.9),
                                 handle=handle)  # fmt: skip
    confirm = voice.VoiceConfirm(loop)
    loop.run()
    assert speaker.said == [
        "I heard: convert it. Is that right?",
        "That runs fs organise. Go ahead?",
    ]


def test_voice_never_confirms_an_always_gate():
    loop, _, speaker = make_loop([])
    assert voice.VoiceConfirm(loop)(gate(always=True)) is None
    assert speaker.said == []


def test_the_gate_itself_declines_an_always_decision_from_voice():
    """Enforced in settle, not by the front end: ask is never even called."""
    asked = []
    decision = gate(always=True)
    result = settle(decision, pre_approved=True, ask=lambda d: asked.append(d) or True,
                    entry_point="voice")  # fmt: skip
    assert result == (False, NOT_BY_VOICE) and asked == []
    assert settle(decision, pre_approved=False, ask=lambda d: True, entry_point="shell")[0]
    assert settle(gate(), pre_approved=False, ask=lambda d: True, entry_point="voice")[0]


def test_the_chooser_takes_a_spoken_number():
    frames = said(*speech_(4))
    loop, _, speaker = make_loop(frames, ("the second one", 0.9))
    spec = lambda i: SimpleNamespace(spec=SimpleNamespace(id=i))  # noqa: E731 - a tiny fake
    picked = voice.VoiceChooser(loop).choose("x", [spec("doc.convert"), spec("pdf.extract_text")])
    assert picked.spec.id == "pdf.extract_text"
    assert "1, doc convert; 2, pdf extract text" in speaker.said[0]


def test_the_chooser_declines_on_no():
    loop, *_ = make_loop(said(*speech_(4)), ("no", 0.9))
    spec = SimpleNamespace(spec=SimpleNamespace(id="doc.convert"))
    assert voice.VoiceChooser(loop).choose("x", [spec, spec]) is None


# ------------------------------------------------------------------ what is said back
@pytest.mark.parametrize(
    ("status", "words"),
    [("executed", "Done: doc convert."), ("queued", "Started as a job"),
     ("no_capability", "wish list"), ("failed", "did not work"), ("blocked", "not sent")],
)  # fmt: skip
def test_spoken_replies(status, words):
    outcome = SimpleNamespace(status=status, execution=SimpleNamespace(
        capability_id="doc.convert"), question=None, reason=None, answer=None)  # fmt: skip
    assert words in voice.spoken_reply(outcome)


def _short_of(status):
    from vesper.verify.goal import Evidence, GoalContract, Origin, Requirement, assess

    papers = Requirement("capability:arxiv.search", "arxiv.search")
    summary = Requirement("ask:summary", "the summary you asked for")
    holds = status == "partial"
    found = Evidence(papers.id, Origin.CHECK, holds, "it ran", "t", "arxiv.search@1", 1.0)
    return assess(GoalContract((papers, summary) if holds else (papers,)), [found], now=1.0)


def test_a_partly_done_request_is_said_to_be_partly_done():
    """W01: the results are said, then what of the request was not done: never a plain done."""
    found = {"results": [{"title": "Tree Speculation"}], "count": 1}
    outcome = SimpleNamespace(status="executed", question=None, reason=None, answer=None,
                              execution=SimpleNamespace(capability_id="arxiv.search",
                                                        result=found),
                              goal=_short_of("partial"))  # fmt: skip
    said = voice.spoken_reply(outcome)
    assert said.startswith("I found 1. The first is Tree Speculation.")
    assert "Only part of it is done. Not done: the summary you asked for." in said


def test_a_run_whose_goal_was_contradicted_is_never_said_done():
    outcome = SimpleNamespace(status="executed", question=None, reason=None, answer=None,
                              execution=SimpleNamespace(capability_id="doc.convert", result={}),
                              goal=_short_of("contradicted"))  # fmt: skip
    said = voice.spoken_reply(outcome)
    assert "Done" not in said and "not as you asked" in said


def test_an_answer_is_spoken_without_its_code():
    completion = SimpleNamespace(text="Use a list.\n```python\nx = [1]\n```\nThat is all.")
    answer = SimpleNamespace(cascade=SimpleNamespace(completion=completion))
    outcome = SimpleNamespace(status="answered", execution=None, answer=answer)
    assert voice.spoken_reply(outcome) == "Use a list. (code shown on screen) That is all."


def test_speech_text_is_one_printable_bounded_line():
    assert speech.clean_for_speech("a\x07b\nc", limit=5) == "ab c"
    assert len(speech.clean_for_speech("word " * 500)) == 600


# ------------------------------------------------------------------ pinned models
@pytest.fixture
def pins(tmp_path, monkeypatch):
    """Small stand-in pins under a scratch home: never the real tools folder."""
    monkeypatch.setenv("VESPER_HOME", str(tmp_path / "home"))
    body, small = b"weights " * 10, b'{"a": 1}'
    blob = hashlib.sha1(b"blob " + str(len(small)).encode() + bytes(1) + small).hexdigest()  # noqa: S324
    pinned = (
        speech.Pinned("wakeword/owner.onnx", 5, hashlib.sha256(b"owner").hexdigest()),
        speech.Pinned("stt/x/model.bin", len(body), hashlib.sha256(body).hexdigest(),
                      "https://huggingface.co/o/n/resolve/c/model.bin"),
        speech.Pinned("stt/x/config.json", len(small), blob,
                      "https://huggingface.co/o/n/resolve/c/config.json", git_blob=True),
    )  # fmt: skip
    monkeypatch.setattr(speech, "PINNED", pinned)
    return {"model.bin": body, "config.json": small}


def serving(files):
    def handle(request):
        return httpx.Response(200, content=files[request.url.path.rsplit("/", 1)[-1]])

    return httpx.Client(transport=httpx.MockTransport(handle), follow_redirects=False)


def public(host, port):
    return ["93.184.216.34"]


def test_missing_files_are_named_and_the_owners_are_never_fetched(pins):
    problems = speech.verify_models()
    assert len(problems) == 3 and "placed by hand" in problems[0]
    with serving(pins) as client, pytest.raises(speech.SpeechModelError, match="owner.onnx"):
        speech.setup_models(client, resolve=public)  # fetched what it may, then refused
    assert (speech.models_dir() / "stt/x/model.bin").is_file()


def test_setup_fetches_and_checks_every_file(pins):
    (speech.models_dir() / "wakeword").mkdir(parents=True)
    (speech.models_dir() / "wakeword/owner.onnx").write_bytes(b"owner")
    with serving(pins) as client:
        assert len(speech.setup_models(client, resolve=public)) == 2
    assert speech.verify_models() == []


def test_a_file_that_does_not_match_its_pin_is_removed(pins):
    tampered = pins | {"model.bin": b"x" * len(pins["model.bin"])}
    with serving(tampered) as client, pytest.raises(speech.SpeechModelError, match="not match"):
        speech.setup_models(client, resolve=public)
    assert not (speech.models_dir() / "stt/x/model.bin").exists()


def test_a_changed_file_is_never_loaded(pins):
    (speech.models_dir() / "wakeword").mkdir(parents=True)
    (speech.models_dir() / "wakeword/owner.onnx").write_bytes(b"OWNER")  # same size, other bytes
    assert "not the pinned file" in speech.verify_models(("wakeword",))[0]
    with pytest.raises(speech.SpeechModelError):
        voice.WakeWord()
    with pytest.raises(speech.SpeechModelError):
        speech.Transcriber()


def test_the_real_pins_name_every_file_the_front_end_loads():
    names = {pin.relative for pin in speech.PINNED}
    assert set(speech.WAKE_WORDS.values()) | set(speech.FEATURE_MODELS) <= names
    stt = ("model.bin", "config.json", "tokenizer.json", "vocabulary.txt")
    assert {f"stt/faster-whisper-base.en/{speech.STT_COMMIT}/{n}" for n in stt} <= names
    assert all(pin.url is None for pin in speech.PINNED if pin.relative.startswith("wakeword"))


# ------------------------------------------------------------------ the bench's arithmetic
def test_word_errors():
    assert voice_bench.word_errors("convert report.pdf to word", "Convert report PDF to Word.") == (
        0, 5,
    )  # fmt: skip
    assert voice_bench.word_errors("open my notes", "open notes") == (1, 3)


def test_only_short_single_line_requests_are_spoken():
    entries = [SimpleNamespace(request="convert a.pdf to word"),
               SimpleNamespace(request="fix this\nTraceback ..."),
               SimpleNamespace(request="word " * 40)]  # fmt: skip
    assert len(voice_bench.spoken_entries(SimpleNamespace(entries=entries))) == 1


def test_the_bench_speaks_in_the_voice_it_names(monkeypatch, tmp_path):
    """Windows' David and Hazel voices are found through WINDIR: without it SelectVoice failed and,
    unchecked, every bench voice spoke as the default one (found 2026-12-05, top-tier E3). The
    synthesis gets WINDIR and stops on a voice it cannot select, never speaking as another."""
    seen = {}

    def run(args, **kwargs):
        seen["script"], seen["env"] = args[-1], kwargs["env"]
        raise RuntimeError("stop before any sound")

    monkeypatch.setattr(voice_bench.subprocess, "run", run)
    with pytest.raises(RuntimeError):
        voice_bench.synthesize(["hello"], "Microsoft Hazel Desktop")
    assert seen["env"]["WINDIR"] and seen["env"]["SYSTEMROOT"]
    assert seen["env"]["VESPER_VOICE"] == "Microsoft Hazel Desktop"
    assert seen["script"].startswith("$ErrorActionPreference = 'Stop';")
