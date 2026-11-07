"""vesper's chosen voice (core/voices.py, 2026-10-16): the catalogue and its pins, the owner's
choice, words made speakable, sentences, the player, the speaker, and the front doors' fallback.
No test plays sound or loads a model (conftest's never_a_real_voice): fakes stand in."""

import base64
import io
import json
import threading
import time
import wave

import numpy as np
import pytest

from vesper.core import speech, voices
from vesper.core.voice import load_settings, save_settings


# ------------------------------------------------------------------ the catalogue
def test_parse_reads_every_family_and_refuses_unknown_voices():
    assert voices.parse("supertonic:M1") == (voices.SUPERTONIC, "M1")
    assert voices.parse("Supertonic:m1") == (voices.SUPERTONIC, "M1")
    assert voices.parse("kokoro:bm_george") == (voices.KOKORO, "bm_george")
    assert voices.parse("piper:en_GB-alan-medium") == (voices.PIPER, "en_GB-alan-medium")
    assert voices.parse("windows:George") == (voices.WINDOWS, "george")
    for wrong in ("supertonic:M9", "kokoro:am_adam", "nobody:x", "supertonic", "", "windows:a;b"):
        with pytest.raises(ValueError):
            voices.parse(wrong)


def test_pins_name_every_file_a_voice_loads_at_one_commit():
    supertonic = voices.pins("supertonic:F3")
    names = [pin.relative.rsplit("/", 1)[-1] for pin in supertonic]
    assert names == [
        "duration_predictor.onnx",
        "text_encoder.onnx",
        "vector_estimator.onnx",
        "vocoder.onnx",
        "tts.json",
        "unicode_indexer.json",
        "LICENSE",
        "F3.json",
    ]
    for pin in supertonic:
        assert pin.relative.startswith(f"tts/supertonic-3/{voices.SUPERTONIC.commit}/")
        assert pin.url.startswith("https://huggingface.co/Supertone/supertonic-3/resolve/"
                                  + voices.SUPERTONIC.commit + "/")  # fmt: skip
        assert len(pin.digest) == (40 if pin.git_blob else 64)
    kokoro = voices.pins("kokoro:af_heart")
    assert [p.relative.rsplit("/", 1)[-1] for p in kokoro] == ["model.onnx", "af_heart.bin"]
    piper = voices.pins("piper:en_US-ryan-high")
    assert [p.relative.rsplit("/", 1)[-1] for p in piper] == [
        "en_US-ryan-high.onnx",
        "en_US-ryan-high.onnx.json",
    ]
    assert piper[1].git_blob and not piper[0].git_blob
    assert voices.pins("windows:george") == ()


def test_catalogue_lists_every_choosable_voice_once():
    every = list(voices.catalogue())
    assert every[0] == voices.DEFAULT
    assert len(every) == len(set(every)) == 1 + 10 + 15 + 9 + 8
    for voice in every[1:]:
        voices.parse(voice)


# ------------------------------------------------------------------ the owner's choice
def test_nothing_chosen_is_todays_voice_and_a_choice_keeps_other_settings():
    assert voices.chosen() == voices.DEFAULT
    save_settings({"wake_threshold": 0.3})
    voices.choose("supertonic:m2")
    assert voices.chosen() == "supertonic:M2"
    assert load_settings() == {"wake_threshold": 0.3, "speaker": "supertonic:M2"}
    voices.choose(voices.DEFAULT)
    assert voices.chosen() == voices.DEFAULT
    assert load_settings() == {"wake_threshold": 0.3}


def test_a_stored_voice_that_no_longer_exists_reads_as_default():
    save_settings({"speaker": "supertonic:M42"})
    assert voices.chosen() == voices.DEFAULT
    save_settings({"speaker": 7})
    assert voices.chosen() == voices.DEFAULT


# ------------------------------------------------------------------ words made speakable
@pytest.mark.parametrize(("text", "said"), [
    ("**Done.** Saved.", "Done. Saved."),
    ("See [the docs](https://example.com/x).", "See the docs."),
    ("Read https://www.example.com/a?b=1 now", "Read a link to example.com now"),
    (r"Saved to C:\Users\you\Documents\report.pdf.", "Saved to report.pdf."),
    ("Paper 1706.03762 is ready.",
     "Paper one seven zero six dot zero three seven six two is ready."),
    ("Paper 2401.01234v3.", "Paper two four zero one dot zero one two three four version 3."),
    ("Call 9876543210.", "Call nine eight seven six five four three two one zero."),
    ("It runs at 2.5 GHz with 16 GB.", "It runs at 2.5 gigahertz with 16 gigabytes."),
    ("It is 25°C, 90° off.", "It is 25 degrees Celsius, 90 degrees off."),
    ("Cats & dogs, 2 + 2 = 4.", "Cats and dogs, 2 plus 2 equals 4."),
    ("Run `vesper eval` now.", "Run vesper eval now."),
    ("Great 🙂 done", "Great done"),
])  # fmt: skip
def test_speakable_reads_marks_links_paths_ids_and_units_as_words(text, said):
    assert voices.speakable(text) == said


def test_speakable_makes_list_items_and_headings_sentences_and_hides_code():
    text = "# Plan\n- open the file\n- read it\n```python\nprint(1)\n```\nThen stop."
    assert voices.speakable(text) == (
        "Plan. open the file. read it. (code shown on screen). Then stop."
    )


def test_sentences_split_at_ends_but_not_after_abbreviations_or_initials():
    said = "Dr. Smith said e.g. this works. J. Doe agreed! Is it done? Yes."
    assert voices.sentences(said) == [
        "Dr. Smith said e.g. this works.", "J. Doe agreed!", "Is it done?", "Yes.",
    ]  # fmt: skip


def test_a_long_first_sentence_is_cut_at_a_comma_so_the_first_sound_comes_sooner():
    text = ("Good morning, you have two meetings today and the first one, the design review "
            "with the whole team, starts at half past ten. Next.")  # fmt: skip
    parts = voices.sentences(text)
    assert parts[0] == "Good morning, you have two meetings today and the first one,"
    assert parts[1] == "the design review with the whole team, starts at half past ten."
    assert parts[2] == "Next."
    assert voices.sentences("Short, and sweet. Next.") == ["Short, and sweet.", "Next."]


def test_no_part_is_longer_than_a_voice_takes_at_once():
    text = "word " * 200 + "end."
    parts = voices.sentences(text.strip())
    assert all(len(part) <= voices.MAX_PART for part in parts)
    assert " ".join(parts).split() == text.split()


# ------------------------------------------------------------------ the player
class Stop(Exception):
    pass


class FakeStream:
    def __init__(self, rate, callback, finished):
        self.rate, self.callback, self.finished = rate, callback, finished
        self.started = self.aborted = self.closed = False

    def start(self):
        self.started = True

    def abort(self):
        self.aborted = True

    def close(self):
        self.closed = True

    def pull(self, frames):
        """One PortAudio callback: the samples it wrote, and whether the stream finished."""
        out = np.full((frames, 1), 9.0, dtype=np.float32)
        try:
            self.callback(out, frames, None, None)
        except Stop:
            self.finished()
            return out[:, 0], True
        return out[:, 0], False


def make_player(rate=10):
    streams = []

    def stream(r, callback, finished):
        streams.append(FakeStream(r, callback, finished))
        return streams[-1], Stop

    return voices.Player(rate, stream=stream), streams


def test_the_player_plays_what_it_is_fed_in_order_then_finishes():
    player, streams = make_player()
    player.feed(np.array([1, 2, 3], dtype=np.float32))
    player.feed(np.array([4, 5], dtype=np.float32))
    assert streams[0].started
    out, done = streams[0].pull(4)
    assert out.tolist() == [1, 2, 3, 4] and not done
    player.end()
    out, done = streams[0].pull(4)
    assert out.tolist() == [5, 0, 0, 0] and done
    assert player.wait(0) and player.played_s == pytest.approx(0.5)


def test_the_player_plays_quiet_while_the_next_sentence_is_being_made():
    player, streams = make_player()
    player.feed(np.array([1, 1], dtype=np.float32))
    out, done = streams[0].pull(4)
    assert out.tolist() == [1, 1, 0, 0] and not done and not player.wait(0)
    player.feed(np.array([2], dtype=np.float32))
    player.end()
    out, done = streams[0].pull(2)
    assert out.tolist() == [2, 0] and done


def test_stop_silences_the_player_at_once_and_drops_the_rest():
    player, streams = make_player()
    player.feed(np.ones(100, dtype=np.float32))
    player.stop()
    assert streams[0].aborted and player.wait(0) and player.stopped
    out, done = streams[0].pull(4)
    assert out.tolist() == [0, 0, 0, 0] and done
    player.feed(np.ones(5, dtype=np.float32))  # ignored after stop
    assert not player._pending


def test_a_player_ended_before_anything_was_fed_never_opens_the_device():
    player, streams = make_player()
    player.end()
    assert player.wait(0) and not streams[0].started


# ------------------------------------------------------------------ the speaker
class FakeEngine:
    voice = "supertonic:M1"
    rate = 10
    pause_s = 0.2

    def __init__(self, delay=0.0, fail_on=None):
        self.said = []
        self.delay = delay
        self.fail_on = fail_on

    def synthesize(self, text):
        if text == self.fail_on:
            raise RuntimeError("broken voice")
        time.sleep(self.delay)
        self.said.append(text)
        return np.full(len(text), len(self.said), dtype=np.float32)


class FakePlayer:
    """Plays instantly: each fed chunk is 'heard' at once; end() finishes it."""

    made = []

    def __init__(self, rate):
        self.rate = rate
        self.heard = []
        self.ended = self.stopped = False
        self.done = threading.Event()
        FakePlayer.made.append(self)

    def feed(self, audio):
        if not self.stopped:
            self.heard.append(audio)

    def end(self):
        self.ended = True
        self.done.set()

    def stop(self):
        self.stopped = True
        self.done.set()

    def wait(self, timeout=None):
        return self.done.wait(timeout)

    def close(self):
        pass


def test_the_speaker_says_every_part_in_order_with_the_voices_pause_between():
    engine = FakeEngine()
    speaker = voices.VoiceSpeaker("supertonic:M1", load=lambda v: engine, player=FakePlayer)
    speaker.say("First one. Second one. Third.")
    assert engine.said == ["First one.", "Second one.", "Third."]
    player = FakePlayer.made[-1]
    assert player.ended and len(player.heard) == 3
    assert len(player.heard[0]) == len("First one.") + 2  # 0.2 s of quiet at 10 Hz
    assert len(player.heard[2]) == len("Third.")  # none after the last part
    assert set(speaker.last) == {"first_audio_ms", "synth_ms", "audio_s"}


def test_stop_from_another_thread_ends_a_long_line_early():
    engine = FakeEngine(delay=0.2)
    speaker = voices.VoiceSpeaker("supertonic:M1", load=lambda v: engine, player=FakePlayer)
    threading.Timer(0.3, speaker.stop).start()
    started = time.perf_counter()
    speaker.say(" ".join(f"Part {n}." for n in range(20)))
    assert time.perf_counter() - started < 2.0
    assert len(engine.said) < 20 and FakePlayer.made[-1].stopped


def test_a_voice_that_fails_mid_line_is_reported_after_what_it_said():
    engine = FakeEngine(fail_on="Two.")
    speaker = voices.VoiceSpeaker("supertonic:M1", load=lambda v: engine, player=FakePlayer)
    with pytest.raises(RuntimeError, match="broken voice"):
        speaker.say("One. Two. Three.")
    assert engine.said == ["One."]


def test_nothing_speakable_says_nothing_and_loads_nothing():
    loaded = []
    speaker = voices.VoiceSpeaker("supertonic:M1", load=lambda v: loaded.append(v),
                                  player=FakePlayer, preload=False)  # fmt: skip
    speaker.say("   ")
    speaker.say("🙂")
    assert loaded == []


# ------------------------------------------------------------------ the front doors
class TodaysVoice:
    def __init__(self):
        self.said = []
        self.closed = False

    def say(self, text):
        self.said.append(text)

    def close(self):
        self.closed = True


def test_with_nothing_chosen_the_front_doors_get_todays_voice():
    today = TodaysVoice()
    assert voices.open_speaker(today=lambda: today) is today


def test_a_chosen_voice_that_cannot_load_falls_back_to_todays_and_says_why():
    voices.choose("supertonic:M1")  # its files are not in the scratch tools folder
    today = TodaysVoice()
    speaker = voices.open_speaker(today=lambda: today)
    assert isinstance(speaker, voices.Fallback)
    assert "supertonic:M1 could not load" in speaker.why and "missing" in speaker.why
    speaker.say("Hello.")
    assert today.said == ["Hello."]


def test_a_chosen_voice_that_loads_is_the_voice_spoken(monkeypatch):
    voices.choose("windows:george")
    engine = FakeEngine()
    monkeypatch.setattr(voices, "load_engine", lambda voice, verify=True: engine)
    speaker = voices.open_speaker(today=TodaysVoice)
    assert isinstance(speaker, voices.VoiceSpeaker) and speaker.voice == "windows:george"
    assert voices.engine("windows:george") is engine  # loaded once per process


def test_say_once_speaks_one_line_in_the_chosen_voice_and_closes_it(monkeypatch):
    spoken = []

    class Speaker:
        def say(self, text):
            spoken.append(text)

        def close(self):
            spoken.append("closed")

    monkeypatch.setattr(voices, "open_speaker", lambda **kw: Speaker())
    voices.say_once("Reminder: stretch.")
    assert spoken == ["Reminder: stretch.", "closed"]


# ------------------------------------------------------------------ files and fetching
def _place(pin, content=None):
    path = voices.models_dir() / pin.relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content if content is not None else b"x" * pin.size)
    return path


def test_problems_name_a_missing_file_a_wrong_one_and_a_missing_package(monkeypatch):
    found = voices.problems("supertonic:M1")
    assert len(found) == 8 and all("missing" in p for p in found)
    pin = voices.pins("supertonic:M1")[-1]
    _place(pin, b"short")
    assert any("not the pinned file" in p for p in voices.problems("supertonic:M1"))
    monkeypatch.setattr(voices, "_importable", lambda module: module != "phonemizer")
    assert any("phonemizer package" in p for p in voices.problems("kokoro:af_heart"))


def test_download_size_counts_only_what_is_still_missing():
    pins = voices.pins("piper:en_GB-alan-medium")
    assert voices.download_size("piper:en_GB-alan-medium") == sum(p.size for p in pins)
    _place(pins[1])
    assert voices.download_size("piper:en_GB-alan-medium") == pins[0].size


def test_fetch_takes_missing_pinned_files_through_web_download_and_removes_a_wrong_one(
        monkeypatch):  # fmt: skip
    from vesper.capabilities.tools import web

    pins = voices.pins("piper:en_GB-alan-medium")
    calls = []

    class Got:
        def __init__(self, sha256, git_sha1):
            self.sha256, self.git_sha1 = sha256, git_sha1

    def download(client, url, path, **kwargs):
        calls.append((url, kwargs["signed_redirects"] is not None, kwargs["max_bytes"]))
        path.write_bytes(b"data")
        pin = next(p for p in pins if p.url == url)
        right = pin.digest if url.endswith(".json") else "0" * 64
        return Got(right, right)

    monkeypatch.setattr(web, "download", download)
    with pytest.raises(speech.SpeechModelError, match="does not match its pin; removed"):
        voices.fetch("piper:en_GB-alan-medium", client=object())
    assert [c[0] for c in calls] == [pins[0].url]
    assert calls[0][1] and calls[0][2] == pins[0].size  # the HF CDN allowance, capped at its size
    assert not (voices.models_dir() / pins[0].relative).exists()

    _place(pins[0])
    fetched = voices.fetch("piper:en_GB-alan-medium", client=object())
    assert fetched == [pins[1].relative]


# ------------------------------------------------------------------ engines, with fakes
class FakeSession:
    def __init__(self, name, log):
        self.name, self.log = name, log

    def run(self, outputs, feed):
        self.log.append((self.name, {k: tuple(np.shape(v)) for k, v in feed.items()}))
        if self.name == "duration_predictor.onnx":
            return [np.array([0.5], dtype=np.float32)]
        if self.name == "text_encoder.onnx":
            return [np.zeros((1, 4, feed["text_ids"].shape[1]), dtype=np.float32)]
        if self.name == "vector_estimator.onnx":
            return [feed["noisy_latent"] * 0]
        return [np.full((1, 160), 2.0, dtype=np.float32)]


def test_the_supertonic_port_runs_the_sdks_four_steps_in_order(tmp_path, monkeypatch):
    folder = tmp_path / "supertonic"
    (folder / "onnx").mkdir(parents=True)
    (folder / "voice_styles").mkdir()
    (folder / "onnx" / "tts.json").write_text(json.dumps({
        "ae": {"sample_rate": 100, "base_chunk_size": 2},
        "ttl": {"chunk_compress_factor": 3, "latent_dim": 4}}), encoding="utf-8")  # fmt: skip
    index = [-1] * 200
    for code, char in enumerate("<>/en hiHI.", start=1):
        index[ord(char)] = code
    (folder / "onnx" / "unicode_indexer.json").write_text(json.dumps(index), encoding="utf-8")
    (folder / "voice_styles" / "M1.json").write_text(json.dumps({
        "style_ttl": {"dims": [1, 2, 3], "data": [0.0] * 6},
        "style_dp": {"dims": [1, 1, 2], "data": [0.0] * 2}}), encoding="utf-8")  # fmt: skip
    log = []
    monkeypatch.setattr(voices, "_session", lambda path, threads: FakeSession(path.name, log))
    engine = voices.SupertonicEngine("M1", steps=3, folder=folder)
    ids, mask = engine.ids("hi Hi")
    assert ids.tolist()[0] == [index[ord(c)] for c in "<en>hi Hi.</en>"]
    assert mask.shape == (1, 1, ids.shape[1])
    audio = engine.synthesize("hi")
    assert [name for name, _ in log] == ["duration_predictor.onnx", "text_encoder.onnx"] + [
        "vector_estimator.onnx"] * 3 + ["vocoder.onnx"]  # fmt: skip
    latent = dict(log[2][1])["noisy_latent"]
    assert latent == (1, 12, 8)  # 0.5 s / 1.05 at 100 Hz, frames of 6 samples; 4 x 3 channels
    assert audio.dtype == np.float32 and audio.max() == 1.0  # clipped to [-1, 1]


def test_supertonic_takes_fewer_steps_on_battery(monkeypatch):
    from vesper.core import power

    engine = voices.SupertonicEngine.__new__(voices.SupertonicEngine)
    engine._steps = None
    monkeypatch.setattr(power, "read", lambda: power.PowerStatus(on_battery=True, percent=40))
    assert engine.steps == 5
    monkeypatch.setattr(power, "read", lambda: power.PowerStatus(on_battery=False, percent=90))
    assert engine.steps == 8
    monkeypatch.setattr(power, "read", lambda: None)
    assert engine.steps == 8
    engine._steps = 6
    assert engine.steps == 6


def test_kokoro_never_loads_an_espeak_from_outside_the_project(monkeypatch):
    pytest.importorskip("kokoro_onnx")
    monkeypatch.setenv("PHONEMIZER_ESPEAK_LIBRARY", "C:/elsewhere/espeak-ng.dll")
    with pytest.raises(speech.SpeechModelError, match="loads only its own espeak-ng"):
        voices.KokoroEngine("af_heart")


def _wav(samples, rate=16000, channels=1):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(np.asarray(samples, dtype="<i2").tobytes())
    return buffer.getvalue()


def test_decode_wav_gives_float_samples_and_the_rate():
    audio, rate = voices.decode_wav(_wav([0, 16384, -16384]))
    assert rate == 16000 and audio.tolist() == [0.0, 0.5, -0.5]
    audio, _ = voices.decode_wav(_wav([16384, 0, 0, 0], channels=2))
    assert audio.tolist() == [0.25, 0.0]


class FakePowerShell:
    """Windows PowerShell running the voice script, as far as the engine can tell."""

    def __init__(self, first="ready", answers=None):
        self.lines = [first]
        self.answers = answers or {}
        self.written = []
        self.env = None
        engine = self

        class In:
            def write(self, text):
                engine.written.append(text)
                said = text.strip()
                engine.lines.append(engine.answers.get(
                    said, base64.b64encode(_wav([100] * len(said))).decode()))  # fmt: skip

            def flush(self):
                pass

            def close(self):
                pass

        class Out:
            def readline(self):
                return (engine.lines.pop(0) + "\n") if engine.lines else ""

        self.stdin, self.stdout = In(), Out()

    def __call__(self, argv, **kwargs):
        self.argv, self.env = argv, kwargs["env"]
        return self

    def wait(self, timeout=None):
        return 0

    def kill(self):
        pass


def test_a_windows_voice_is_named_by_environment_and_given_words_on_stdin():
    shell = FakePowerShell(answers={"bad line": "error"})
    engine = voices.WindowsEngine("george", popen=shell)
    assert shell.env["VESPER_VOICE"] == "Microsoft George" and "WINDIR" in shell.env
    assert "George" not in " ".join(shell.argv)  # data, never part of the script
    assert engine.rate == 16000
    audio = engine.synthesize("Hello   there")
    assert shell.written[-1] == "Hello there\n" and len(audio) == len("Hello there")
    with pytest.raises(speech.SpeechModelError, match="could not say that line"):
        engine.synthesize("bad line")


def test_a_windows_voice_that_is_not_installed_is_refused_by_name():
    with pytest.raises(speech.SpeechModelError, match="no voice called Microsoft Nobody"):
        voices.WindowsEngine("nobody", popen=FakePowerShell(first="novoice"))


def test_windows_voices_lists_the_english_ones_by_first_name():
    class Done:
        stdout = ("Microsoft David - English (United States)|en-US\nMicrosoft George|en-GB\n"
                  "Microsoft Haruka|ja-JP\nMicrosoft Ravi|en-IN\n")  # fmt: skip

    assert voices.windows_voices(run=lambda *a, **k: Done()) == ["david", "george", "ravi"]


# ------------------------------------------------------------------ today's voice can stop
def test_todays_voice_stops_mid_line_and_starts_fresh_for_the_next(monkeypatch):
    started = []

    class Process:
        def __init__(self):
            self.killed = False
            self.stdin = self
            self.stdout = self
            started.append(self)

        def poll(self):
            return 1 if self.killed else None

        def kill(self):
            self.killed = True

        def write(self, text):
            pass

        def flush(self):
            pass

        def readline(self):
            return "done\n"

        def close(self):
            pass

        def wait(self, timeout=None):
            return 0

    monkeypatch.setattr(speech.Speaker, "_start", lambda self: Process())
    speaker = speech.Speaker()
    speaker.say("one")
    speaker.stop()
    assert started[0].killed
    speaker.say("two")
    assert len(started) == 2 and not started[1].killed
