"""The Voices view (2026-11-21, the owner's request; documents/voices-gallery.md): the voices on
this laptop, heard and chosen from the page. Engines are stand-ins: no sound is made, no model is
loaded, nothing is downloaded; the voice settings are scratch (conftest)."""

import io
import wave
from types import SimpleNamespace

import numpy as np
import pytest

from vesper.core import voices, voiceshelf
from vesper.core.voice import load_settings, save_settings


class Engine:
    """A voice that says a tone the length of its words."""

    def __init__(self, voice, rate=16000):
        self.voice, self.rate, self.pause_s, self.said = voice, rate, 0.1, []

    def synthesize(self, text):
        self.said.append(text)
        return np.full(len(text) * 40, 0.25, dtype=np.float32)


@pytest.fixture
def here(monkeypatch):
    """Every shelf voice is on this laptop; engines are stand-ins, counted as they load."""
    loaded = {}

    def engine(voice):
        loaded.setdefault(voice, Engine(voice))
        return loaded[voice]

    monkeypatch.setattr(
        voiceshelf,
        "installed_windows",
        lambda now=None: ["ravi", "heera", "david", "mark", "zira", "george", "hazel", "susan"],
    )
    monkeypatch.setattr(voices, "problems", lambda voice, deep=True: [])
    monkeypatch.setattr(voices, "engine", engine)
    voiceshelf._samples.clear()
    return loaded


def heard(wav):
    with wave.open(io.BytesIO(wav)) as found:
        return found.getframerate(), found.getnframes(), found.getsampwidth(), found.getnchannels()


# ------------------------------------------------------------------ the shelf
def test_the_shelf_is_the_owners_twelve_voices_each_one_vesper_can_load():
    ids = [v.id for v in voiceshelf.SHELF]
    assert len(ids) == len(set(ids)) == 12
    assert set(ids) <= set(voices.catalogue())  # every one is a voice core/voices speaks with
    assert "kokoro:bf_emma" in ids  # the voice the owner speaks with today
    telugu = [v for v in voiceshelf.SHELF if v.slot == voiceshelf.TELUGU]
    assert sorted(v.id for v in telugu) == sorted(f"piper:{n}" for n in voices.PIPER.voices
                                                  if n.startswith("te_IN-"))  # fmt: skip
    assert all(v.language == "English" for v in voiceshelf.SHELF if v.slot == voiceshelf.SPEAKER)
    assert {v.accent for v in voiceshelf.SHELF if v.slot == "speaker"} == {
        "American",
        "British",
        "Indian",
    }
    for voice in telugu:  # its own line, in its own language, with its own name
        assert voice.said_name in voice.line and voice.name not in voice.line


def test_the_listing_says_what_is_here_and_which_is_chosen(here, monkeypatch):
    monkeypatch.setattr(voiceshelf, "installed_windows", lambda now=None: ["ravi", "david"])
    voices.choose("kokoro:bf_emma")
    found = voiceshelf.listing()
    by = {v["id"]: v for v in found["voices"]}
    assert found["speaker"] == "kokoro:bf_emma" and found["telugu"] == voices.TELUGU_VOICE
    assert by["kokoro:bf_emma"]["chosen"] and by[voices.TELUGU_VOICE]["chosen"]
    assert sum(v["chosen"] for v in found["voices"]) == 2  # one per slot
    assert by["windows:ravi"]["here"] and not by["windows:zira"]["here"]
    assert "Microsoft Zira" in by["windows:zira"]["why"]
    assert found["telugu_on"] is False


def test_a_voice_whose_files_are_gone_is_shown_missing_and_never_fetched(monkeypatch):
    monkeypatch.setattr(voiceshelf, "installed_windows", lambda now=None: [])
    monkeypatch.setattr(voices, "fetch", lambda *a, **k: pytest.fail("the shelf never downloads"))
    by = {v["id"]: v for v in voiceshelf.listing()["voices"]}
    assert not by["kokoro:bf_emma"]["here"] and "missing" in by["kokoro:bf_emma"]["why"]
    with pytest.raises(voiceshelf.VoiceError, match="missing"):
        voiceshelf.sample("kokoro:bf_emma")
    with pytest.raises(voiceshelf.VoiceError, match="missing"):
        voiceshelf.use("kokoro:bf_emma")


# ------------------------------------------------------------------ hearing one
def test_a_sample_is_a_wav_of_the_voice_saying_its_own_line(here):
    wav, _ = voiceshelf.sample("windows:hazel")
    rate, frames, width, channels = heard(wav)
    assert (rate, width, channels) == (16000, 2, 1) and frames > 0
    assert here["windows:hazel"].said[0].startswith("Hi, I'm Hazel.")


def test_the_default_line_is_made_once_and_typed_words_every_time(here):
    voiceshelf.sample("windows:ravi")
    voiceshelf.sample("windows:ravi")
    assert len(here["windows:ravi"].said) == 2  # two sentences, once
    voiceshelf.sample("windows:ravi", "Good morning. Your first meeting is at 9.")
    voiceshelf.sample("windows:ravi", "Good morning. Your first meeting is at 9.")
    assert len(here["windows:ravi"].said) == 6  # typed words are never kept


def test_a_voice_is_given_only_words_in_its_own_script(here):
    with pytest.raises(voiceshelf.VoiceError, match="reads Telugu"):
        voiceshelf.sample("piper:te_IN-maya-medium", "hello there")
    with pytest.raises(voiceshelf.VoiceError, match="reads English"):
        voiceshelf.sample("windows:david", "నమస్కారం")
    wav, _ = voiceshelf.sample("piper:te_IN-venkatesh-medium", "నమస్కారం, ఎలా ఉన్నారు?")
    assert heard(wav)[1] > 0
    with pytest.raises(voiceshelf.VoiceError, match="at most"):
        voiceshelf.sample("windows:david", "a" * (voiceshelf.MAX_WORDS + 1))
    with pytest.raises(voiceshelf.VoiceError, match="not one of the voices"):
        voiceshelf.sample("supertonic:M1")  # in the catalogue, not on the owner's shelf


def test_the_wav_is_clipped_sixteen_bit_mono():
    wav = voiceshelf.wav_bytes(np.array([2.0, -2.0, 0.5], dtype=np.float32), 22050)
    with wave.open(io.BytesIO(wav)) as found:
        samples = np.frombuffer(found.readframes(3), dtype="<i2")
        assert found.getframerate() == 22050
    assert samples.tolist() == [32767, -32767, 16383]


# ------------------------------------------------------------------ choosing one
def test_choosing_loads_then_saves_and_the_choice_outlasts_a_restart(here):
    save_settings({"wake_threshold": 0.3})
    chosen = voiceshelf.use("windows:heera")
    assert chosen == {"slot": "speaker", "voice": "windows:heera", "name": "Heera",
                      "before": voices.DEFAULT}  # fmt: skip
    assert "windows:heera" in here  # loaded before it was saved
    # A restart reads the settings file again: nothing in memory carries the choice.
    assert load_settings() == {"wake_threshold": 0.3, "speaker": "windows:heera"}
    assert voices.chosen() == "windows:heera"


def test_a_voice_that_cannot_load_is_never_chosen(here, monkeypatch):
    def broken(voice):
        raise voices.SpeechModelError("Windows' voice did not start")

    monkeypatch.setattr(voices, "engine", broken)
    with pytest.raises(voices.SpeechModelError):
        voiceshelf.use("windows:mark")
    assert voices.chosen() == voices.DEFAULT


def test_a_telugu_voice_fills_the_telugu_slot_never_the_main_voice(here):
    voices.choose("kokoro:bf_emma")
    chosen = voiceshelf.use("piper:te_IN-venkatesh-medium")
    assert chosen["slot"] == "telugu" and chosen["before"] == voices.TELUGU_VOICE
    assert voices.chosen() == "kokoro:bf_emma"
    assert voices.telugu_voice() == "piper:te_IN-venkatesh-medium"
    with pytest.raises(ValueError, match="not a Telugu voice"):
        voices.choose_telugu("windows:ravi")


def test_the_telugu_speaker_says_telugu_words_in_the_chosen_telugu_voice(monkeypatch):
    voices.choose_telugu("piper:te_IN-padmavathi-medium")
    made = []

    class Fake:
        def __init__(self, voice, **kwargs):
            made.append(voice)

        def say(self, text):
            pass

    monkeypatch.setattr(voices, "VoiceSpeaker", Fake)
    main = SimpleNamespace(say=lambda text: None, why="")
    voices.ScriptSpeaker(main).say("నమస్కారం")
    assert made == ["piper:te_IN-padmavathi-medium"]


def test_a_stored_telugu_voice_that_is_not_one_reads_as_maya():
    save_settings({voices.TELUGU_SETTING: "windows:ravi"})
    assert voices.telugu_voice() == voices.TELUGU_VOICE


def test_the_neural_voices_load_ahead_once_the_chosen_ones_first(here):
    voiceshelf._warm.clear()
    voices.choose_telugu("piper:te_IN-venkatesh-medium")
    order = voiceshelf.warm_order()
    assert order[0] == "piper:te_IN-venkatesh-medium"  # today's voice is Windows': loaded on a tap
    assert all(voiceshelf.BY_ID[v].kind == "neural" for v in order)
    assert set(order) == {
        "kokoro:bf_emma",
        "piper:te_IN-maya-medium",
        "piper:te_IN-padmavathi-medium",
        "piper:te_IN-venkatesh-medium",
    }
    assert voiceshelf.warm(wait=True)
    assert set(here) == set(order)  # every one loaded, none of Windows' processes started
    assert voiceshelf.warm_order() == [] and not voiceshelf.warm(wait=True)
    voiceshelf._warm.clear()


def test_a_line_is_made_a_sentence_at_a_time_when_the_page_asks_for_parts(here):
    wav, parts = voiceshelf.sample("kokoro:bf_emma", part=0)
    assert parts == 2 and here["kokoro:bf_emma"].said == ["Hi, I'm Emma."]
    rate, frames, _, _ = heard(wav)
    assert frames == 13 * 40 + int(rate * 0.1)  # the sentence, then the pause before the next
    last, _ = voiceshelf.sample("kokoro:bf_emma", part=1)
    assert heard(last)[1] == len(here["kokoro:bf_emma"].said[1]) * 40  # no pause after the last
    with pytest.raises(voiceshelf.VoiceError, match="2 parts"):
        voiceshelf.sample("kokoro:bf_emma", part=2)
    assert voiceshelf.sample("piper:te_IN-maya-medium", part=0)[1] == 1  # Telugu: one part
