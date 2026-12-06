"""E3: the owner's voice out of a room of voices (core/isolate.py; top-tier E3).

VoxLock (a target-speaker extractor, ONNX) runs before Whisper once a voice sample of the owner
exists. The sample is made only from phrases the owner check accepted, held in memory only and
forgotten on sleep and when listening ends (its first tensor is a spectrogram: the voice, never
kept on disk). Off until the owner types `vesper voice isolate on`, which needs the voiceprint and
the owner check. Stand-in networks only: no test loads the real model.
"""

import numpy as np
import pytest

from vesper.core import isolate, speech

RATE = 16_000


# ------------------------------------------------------------------ the pinned files
def test_the_files_are_pinned_at_one_commit_with_their_hashes():
    names = {pin.relative.rsplit("/", 1)[-1] for pin in isolate.FILES}
    assert names == {"enroll.onnx", "chunk_int8.onnx", "LICENSE"}
    for pin in isolate.FILES:
        assert isolate.COMMIT in pin.relative and isolate.COMMIT in pin.url
        assert pin.url.startswith(f"https://huggingface.co/{isolate.REPO}/resolve/")
    assert all(len(pin.digest) in (40, 64) for pin in isolate.FILES)


def test_a_missing_file_is_said_with_the_command_that_fetches_it(monkeypatch, tmp_path):
    monkeypatch.setattr(speech, "models_dir", lambda: tmp_path)
    problems = isolate.problems()
    assert problems and all("vesper voice setup" in p for p in problems)
    with pytest.raises(speech.SpeechModelError):
        isolate.Isolator()


def test_voice_setup_fetches_the_isolation_files_too(monkeypatch, capsys):
    from vesper.cli import voice as voice_cli

    asked = []
    monkeypatch.setattr(speech, "setup_models", lambda *a, pins=None: asked.append(pins) or [])
    assert voice_cli._setup() == 0
    assert asked[-1] == isolate.FILES
    assert "VoxLock" in capsys.readouterr().out


# ------------------------------------------------------------------ the port, exactly
class Enroll:
    def __init__(self):
        self.calls = 0

    def run(self, _outputs, feed):
        self.calls += 1
        assert feed["enroll"].shape == (1, isolate.SAMPLE)
        return [np.zeros((257, 376), np.float32), np.zeros((1,), np.float32),
                np.zeros((1,), np.float32)]  # fmt: skip


class Identity:
    """Each frame back as the analysis and synthesis windows leave it, at the network's -2x:
    overlap-add must then give the input back exactly."""

    def __init__(self):
        self.lengths = []

    def run(self, _outputs, feed):
        wav = feed["wav"][0]
        self.lengths.append(len(wav))
        count = 1 + (len(wav) - isolate.NFFT) // isolate.HOP
        frames = np.stack([wav[j * isolate.HOP : j * isolate.HOP + isolate.NFFT] * isolate.WIN2
                           for j in range(count)])  # fmt: skip
        return [(frames * -2.0)[None].astype(np.float32), feed["h"], feed["c"]]


def isolator(chunk=None, enroll=None):
    return isolate.Isolator(sessions=(enroll or Enroll(), chunk or Identity()))


def test_overlap_add_gives_the_input_back_when_the_network_keeps_everything():
    rng = np.random.default_rng(3)
    audio = rng.standard_normal(RATE * 4 + 77).astype(np.float32) * 0.1  # past one run of frames
    tool = isolator()
    out = tool.apply(audio, tool.voice(np.ones(isolate.SAMPLE, np.float32)))
    assert out.shape == audio.shape
    assert np.allclose(out, audio, atol=1e-5)


def test_the_input_is_padded_by_reflection_as_the_network_was_trained():
    chunk = Identity()
    tool = isolator(chunk=chunk)
    audio = np.zeros(4000, np.float32)
    tool.apply(audio, tool.voice(np.ones(isolate.SAMPLE, np.float32)))
    padded = 4000 + 2 * isolate.PAD
    frames = 1 + (padded - isolate.NFFT) // isolate.HOP
    assert sum(chunk.lengths) >= (frames - 1) * isolate.HOP + isolate.NFFT


# ------------------------------------------------------------------ the voice sample
def test_the_sample_waits_for_three_seconds_of_accepted_phrases():
    enroll = Enroll()
    sample = isolate.OwnerSample(isolator(enroll=enroll))
    sample.add(np.ones(RATE, np.float32))
    sample.add(np.ones(RATE, np.float32))
    assert not sample.ready and sample.voice() is None and enroll.calls == 0
    sample.add(np.ones(RATE + 10, np.float32))
    assert sample.ready
    assert sample.voice() is not None and sample.voice() is not None
    assert enroll.calls == 1  # the tensors are made once


def test_clearing_forgets_the_phrases_and_the_voice():
    sample = isolate.OwnerSample(isolator())
    for _ in range(4):
        sample.add(np.ones(RATE, np.float32))
    assert sample.voice() is not None
    sample.clear()
    assert not sample.ready and sample.voice() is None and sample.seconds == 0.0


def test_the_sample_keeps_at_most_thirty_seconds():
    sample = isolate.OwnerSample(isolator())
    for _ in range(40):
        sample.add(np.ones(RATE, np.float32))
    assert sample.seconds <= isolate.KEEP_S


def test_nothing_of_the_voice_is_written_anywhere(monkeypatch):
    """Memory only: the phrases and the tensors never reach a file (they are the owner's voice)."""
    import builtins
    import pathlib

    def refused(*args, **kwargs):
        raise AssertionError("the voice sample is never written")

    monkeypatch.setattr(np, "save", refused)
    monkeypatch.setattr(np, "savez", refused)
    monkeypatch.setattr(pathlib.Path, "write_bytes", refused)
    real_open = builtins.open
    monkeypatch.setattr(builtins, "open", lambda f, m="r", *a, **k: refused()
                        if "w" in m or "a" in m else real_open(f, m, *a, **k))  # fmt: skip
    sample = isolate.OwnerSample(isolator())
    for _ in range(4):
        sample.add(np.ones(RATE, np.float32))
    transcriber = isolate.IsolatingTranscriber(Heard(), sample)
    transcriber.transcribe(np.ones(RATE, np.float32))


# ------------------------------------------------------------------ hearing through it
class Heard:
    def __init__(self):
        self.audio = []

    def transcribe(self, audio, *, prompt=True):
        self.audio.append(np.asarray(audio))
        return speech.Heard("open word", 0.9, len(audio) / RATE, 1.0)


class Halve:
    """A stand-in network that keeps half of everything (at the network's -2x)."""

    def run(self, _outputs, feed):
        frames = Identity().run(_outputs, feed)[0]
        return [frames * 0.5, feed["h"], feed["c"]]


def test_until_the_sample_is_ready_the_words_are_heard_as_they_came():
    inner = Heard()
    hearing = isolate.IsolatingTranscriber(inner, isolate.OwnerSample(isolator(chunk=Halve())))
    audio = np.full(RATE, 0.2, np.float32)
    hearing.transcribe(audio)
    assert np.array_equal(inner.audio[-1], audio) and hearing.isolated == 0


def test_once_ready_whisper_hears_the_isolated_voice():
    inner = Heard()
    sample = isolate.OwnerSample(isolator(chunk=Halve()))
    for _ in range(3):
        sample.add(np.ones(RATE, np.float32))
    hearing = isolate.IsolatingTranscriber(inner, sample)
    audio = np.full(RATE, 0.2, np.float32)
    heard = hearing.transcribe(audio, prompt=False)
    assert heard.text == "open word" and hearing.isolated == 1
    assert np.allclose(inner.audio[-1], audio * 0.5, atol=1e-5)


def test_a_sound_too_short_to_hold_a_word_is_not_isolated():
    inner = Heard()
    sample = isolate.OwnerSample(isolator(chunk=Halve()))
    for _ in range(3):
        sample.add(np.ones(RATE, np.float32))
    hearing = isolate.IsolatingTranscriber(inner, sample)
    short = np.full(int(0.1 * RATE), 0.2, np.float32)
    hearing.transcribe(short)
    assert np.array_equal(inner.audio[-1], short) and hearing.isolated == 0


def test_the_wrapper_passes_on_what_the_transcriber_has():
    inner = Heard()
    inner.language = "en"
    hearing = isolate.IsolatingTranscriber(inner, isolate.OwnerSample(isolator()))
    assert hearing.language == "en"


# ------------------------------------------------------------------ the switch
def test_off_until_the_owner_turns_it_on():
    assert isolate.is_on() is False
    assert isolate.for_front_door(object(), Heard()) is None


def test_on_needs_the_voiceprint_and_the_owner_check(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(isolate, "_voiceprint", lambda: None)
    with pytest.raises(isolate.IsolationRefused, match="vesper voice enroll"):
        isolate.set_on(True)
    monkeypatch.setattr(isolate, "_voiceprint", lambda: SimpleNamespace(wake_check=False))
    with pytest.raises(isolate.IsolationRefused, match="vesper voice owner on"):
        isolate.set_on(True)
    monkeypatch.setattr(isolate, "_voiceprint", lambda: SimpleNamespace(wake_check=True))
    isolate.set_on(True)
    assert isolate.is_on() is True
    isolate.set_on(False)
    assert isolate.is_on() is False


def test_a_front_door_without_the_owner_check_is_never_given_it(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(isolate, "_voiceprint", lambda: SimpleNamespace(wake_check=True))
    isolate.set_on(True)
    assert isolate.for_front_door(None, Heard()) is None


def test_a_front_door_with_files_missing_hears_as_before(monkeypatch, tmp_path):
    from types import SimpleNamespace

    monkeypatch.setattr(isolate, "_voiceprint", lambda: SimpleNamespace(wake_check=True))
    monkeypatch.setattr(speech, "models_dir", lambda: tmp_path)
    isolate.set_on(True)
    assert isolate.for_front_door(object(), Heard()) is None


# ------------------------------------------------------------------ the bench
def test_another_persons_voice_is_mixed_at_the_level_asked():
    from vesper.eval import language_bench

    rng = np.random.default_rng(0)
    clip = np.full(RATE, 0.1, np.float32)
    other = np.full(RATE * 2, 0.5, np.float32)
    mixed = language_bench.in_room(clip, "voices", other, rng, under_db=6.0)
    added = mixed - clip
    assert np.sqrt(np.mean(added**2)) == pytest.approx(0.1 * 10 ** (-6 / 20), rel=1e-3)


def test_the_bench_puts_another_voice_behind_and_hears_it_through_the_isolator(monkeypatch):
    from vesper.eval import language_bench

    level = {"A": 0.1, "B": 0.2}

    def clips(texts, voice):
        # a phrase is steady; the chatter is steady for A and alternating for B, so the voice
        # behind a phrase is told by its shape (the bench sets its level from the speaker's)
        out = []
        for text in texts:
            if text == language_bench.CHATTER and voice == "B":
                out.append(np.tile(np.array([0.3, -0.3], np.float32), RATE))
            else:
                out.append(np.full(RATE, level[voice], np.float32))
        return out

    monkeypatch.setattr(language_bench, "english_clips", clips)
    applied, heard = [], []

    class Iso:
        def voice(self, sample):
            return {"who": float(sample[0])}

        def apply(self, audio, voice):
            applied.append(voice["who"])
            return audio

    class Hearing:
        def transcribe(self, audio, **kwargs):
            heard.append((round(float(audio[0]), 3), bool(np.ptp(audio) > 1e-6)))
            return speech.Heard("yes", 0.9, 1.0, 1.0)

    catalog = {"english": [{"say": "yes", "expect": "yes"}], "technical": []}
    report = language_bench.isolation_bench(Hearing(), Iso(), voices=("A", "B"),
                                            catalog=catalog, under_db=10.0,
                                            rooms=("quiet", "voices"))  # fmt: skip
    english = report["english"]
    assert english["voices"]["isolated"]["n"] == 2 and english["voices"]["as heard"]["n"] == 2
    assert english["quiet"]["isolated"]["right"] == 2
    assert "technical" not in report  # no phrases, no rows
    # each speaker isolated with a sample in their own voice, never the other's
    assert sorted(set(applied)) == pytest.approx([0.1, 0.2])
    # in "voices" A hears B's (alternating) chatter behind, and B hears A's (steady) one
    mixed_a = [moving for start, moving in heard if abs(start - 0.1) > 1e-3 and start < 0.2]
    assert mixed_a and all(mixed_a)
