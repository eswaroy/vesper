"""Interrupting vesper while it speaks (2026-10-16, feature 4): the wake word found anywhere in
what was heard, the barge-in listener's two triggers and two checks, the microphone stream and
the conversation on an interruption, the echo reference and canceller, the player's tap, a voice
taught to the voiceprint, and the switch. Every device and model is a fake."""

import itertools
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from test_conversation import make
from test_voice import WAKE, FakeTranscriber, frame
from vesper.core import echo, speaker_id, voices
from vesper.core.conversation import BargeIn, SpeechQueue, _Frames
from vesper.core.voice import wake_word_anywhere


@pytest.mark.parametrize(("heard", "rest"), [
    ("what I found. Hey, Vesper, stop.", "stop"),
    ("Vesper.", ""),
    ("the paper introduces Vespa, what about tomorrow", "what about tomorrow"),
    ("here is what I found", None),
    ("whisper it to me", None),
    ("Jasper and Bester", None),
])  # fmt: skip
def test_the_wake_word_is_found_anywhere_in_what_was_heard(heard, rest):
    assert wake_word_anywhere(heard) == rest


# ------------------------------------------------------------------ the listener
class Wake:
    threshold = 0.5

    def __init__(self):
        self.resets = 0

    def score(self, block):
        return 0.9 if block[0] == WAKE else 0.0

    def reset(self):
        self.resets += 1


class Owner:
    def __init__(self, accept=True, lean=-0.2):
        self.accept = accept
        self.leaning = lean
        self.checked = []

    def interruption(self, samples, *, margin=0.0):
        self.checked.append(len(samples))
        return speaker_id.Verdict(self.accept, 0.6, margin, 0.2)

    def lean(self, samples):
        if callable(self.leaning):
            return self.leaning(samples)
        return self.leaning


def blocks(n, marker_at=None, level=300):
    return [frame(level, WAKE if i == marker_at else None) for i in range(n)]


def test_the_wake_word_in_the_owners_voice_stops_vesper():
    owner = Owner()
    barge = BargeIn(Wake(), FakeTranscriber(("what I found. Vesper, stop.", 0.9)), owner,
                    threshold=0.5)  # fmt: skip
    results = [barge.feed(b) for b in blocks(30, marker_at=20)]
    assert results[:25] == [None] * 25 and "stop" in results
    assert barge.counts["fired"] == 1 and barge.counts["accepted"] == 1
    window = (BargeIn.PRE_MS + BargeIn.POST_MS) // 80 * 1280
    assert owner.checked == [window]  # 1.5 s before and 0.4 s after, one check
    # heard with vesper's vocabulary: the cancelled sound is too distorted without it, and the
    # two-way voice check guards the near-misses the vocabulary lets through
    assert barge.transcriber.prompts == [True]


def test_without_the_wake_word_nothing_is_stopped():
    barge = BargeIn(Wake(), FakeTranscriber(("here is what I found", 0.9)), Owner(),
                    threshold=0.5)  # fmt: skip
    assert not any(barge.feed(b) for b in blocks(30, marker_at=20))
    assert barge.counts["not_the_word"] == 1 and barge.counts["accepted"] == 0


def test_vesper_never_stops_for_its_own_voice():
    owner = Owner(accept=False)
    barge = BargeIn(Wake(), FakeTranscriber(("Vesper.", 0.9)), owner, threshold=0.5)
    assert all(barge.feed(b) is None for b in blocks(30, marker_at=20))
    assert barge.counts["not_the_owner"] == 1


def test_the_owner_talking_over_vesper_for_a_second_stops_it_without_the_wake_word():
    barge = BargeIn(Wake(), FakeTranscriber(), Owner(lean=0.2), threshold=0.5)
    results = [barge.feed(b) for b in blocks(40, level=1000)]  # -30 dB: loud enough
    # checked every 6 blocks once 1.6 s are heard: blocks 24 and 30 pass, twice running
    assert results.index("") == 29 and barge.counts["talking"] == 1
    assert barge.counts["voice"] == 2 and barge.counts["fired"] == 0
    assert barge.transcriber.audio == []  # no Whisper needed


def test_a_cough_a_quiet_window_or_vespers_own_lean_does_not_stop_it():
    leans = itertools.cycle([0.2, -0.1])
    barge = BargeIn(Wake(), FakeTranscriber(), Owner(lean=lambda s: next(leans)),
                    threshold=0.5)  # fmt: skip
    assert all(barge.feed(b) is None for b in blocks(60, level=1000))  # never twice running
    quiet = BargeIn(Wake(), FakeTranscriber(), Owner(lean=0.5), threshold=0.5)
    assert all(quiet.feed(b) is None for b in blocks(60, level=300))  # -41 dB: too quiet
    leaning_to_vesper = BargeIn(Wake(), FakeTranscriber(), Owner(lean=0.05), threshold=0.5)
    assert all(leaning_to_vesper.feed(b) is None for b in blocks(60, level=1000))

    def short(samples):
        raise ValueError("too little speech")

    unsure = BargeIn(Wake(), FakeTranscriber(), Owner(lean=short), threshold=0.5)
    assert all(unsure.feed(b) is None for b in blocks(60, level=1000))
    assert unsure.counts["voice"] == 0


# ------------------------------------------------------------------ the stream and the conversation
class Source:
    def __init__(self, items):
        self.items = list(items)
        self.drained = 0

    def __iter__(self):
        return iter(self.items)

    def drain(self):
        self.drained += 1


def test_an_interruption_stops_vesper_drains_what_it_said_and_hears_what_follows():
    stopped = []
    source = Source(blocks(30, marker_at=20) + [frame(0, 99)])
    speaking = {"on": True}

    class Barge:
        def __init__(self):
            self.seen = 0

        def feed(self, block):
            self.seen += 1
            return "" if self.seen == 25 else None

    def on_barge(rest):
        stopped.append(rest)
        speaking["on"] = False

    frames = _Frames(source, lambda: speaking["on"], barge=Barge(), on_barge=on_barge)
    following = next(iter(frames))
    assert stopped == [""] and source.drained == 1
    assert following is source.items[25]  # the block after the interruption is heard


def test_the_conversation_stops_speaking_and_listens_when_interrupted():
    chat, runner, steps, speaker, _ = make(None)
    calls = []
    chat.speech.stop_now = lambda: calls.append("stop") or 0
    chat._barged("")
    assert calls == ["stop"] and chat.awake and chat.interruptions == 1


def test_stop_now_drops_the_queue_and_cuts_the_line_being_said():
    said_started = threading.Event()
    release = threading.Event()

    class Slow:
        def __init__(self):
            self.stops = 0
            self.said = []

        def say(self, text):
            self.said.append(text)
            said_started.set()
            release.wait(2)

        def stop(self):
            self.stops += 1
            release.set()

    speaker = Slow()
    queue = SpeechQueue(speaker, echo_tail_s=0.0)
    queue.say("first line")
    queue.say("second line")
    assert said_started.wait(2)
    assert queue.stop_now() == 1 and speaker.stops == 1
    queue.close()
    assert speaker.said == ["first line"]


# ------------------------------------------------------------------ the echo canceller
def test_the_reference_is_cut_into_10_ms_pieces_and_kept_in_order():
    now = [0.0]
    reference = echo.EchoReference(clock=lambda: now[0])
    assert not reference.active
    reference.push(np.full(250, 0.5, dtype=np.float32))  # 160 + 90 carried
    assert reference.active
    piece = reference.pop()
    assert len(piece) == 320 and reference.pop() is None
    reference.push(np.full(70, 0.25, dtype=np.float32))  # 90 + 70 = one more piece
    assert np.frombuffer(reference.pop(), dtype=np.int16)[0] == int(0.5 * 32767)
    now[0] = 5.0
    assert not reference.active
    reference.clear()
    assert reference.pop() is None


class FakeFrame:
    def __init__(self, data, rate, channels, samples):
        self.data = bytearray(data)
        assert (rate, channels, samples) == (16000, 1, 160)


class FakeApm:
    def __init__(self):
        self.reverse = []

    def process_reverse_stream(self, frame):
        self.reverse.append(bytes(frame.data))

    def process_stream(self, frame):
        samples = np.frombuffer(bytes(frame.data), dtype=np.int16) // 2  # "cancelled": halved
        frame.data[:] = samples.astype(np.int16).tobytes()


def test_the_canceller_runs_only_while_vesper_speaks_and_pairs_what_it_played():
    now = [0.0]
    reference = echo.EchoReference(clock=lambda: now[0])
    apm = FakeApm()
    canceller = echo.EchoCanceller(reference, apm=apm, frame=FakeFrame)
    block = np.full(1280, 1000, dtype=np.int16)
    assert canceller.process(block) is block and apm.reverse == []  # vesper silent: untouched
    reference.push(np.full(160 * 3, 0.1, dtype=np.float32))
    out = canceller.process(block)
    assert (out == 500).all() and canceller.processed == 8
    assert len(apm.reverse) == 8 and apm.reverse[3] == bytes(320)  # three played, then quiet


def test_echo_cancellation_says_when_it_cannot_run(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def without_livekit(name, *args, **kwargs):
        if name.startswith("livekit"):
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", without_livekit)
    assert "pip install -e .[interrupt]" in echo.available()


# ------------------------------------------------------------------ the player's tap
class Stop(Exception):
    pass


class Stream:
    def __init__(self, rate, callback, finished):
        self.callback = callback

    def start(self):
        pass

    def close(self):
        pass

    def abort(self):
        pass


def test_the_player_hands_a_16_khz_copy_of_what_it_plays_as_it_plays_it():
    tapped = []
    player = voices.Player(48000, stream=lambda r, c, f: (Stream(r, c, f), Stop),
                           tap=tapped.append)  # fmt: skip
    player.feed(np.ones(4800, dtype=np.float32) * 0.5)  # 0.1 s at 48 kHz
    out = np.zeros((2400, 1), dtype=np.float32)
    player._fill(out, 2400, None, None)  # the first 50 ms
    assert len(tapped) == 1 and len(tapped[0]) == 800  # 50 ms at 16 kHz
    assert abs(float(tapped[0][400]) - 0.5) < 0.05
    player._fill(out, 2400, None, None)
    player._fill(out, 2400, None, None)  # starved: the copy is quiet too
    assert len(tapped[2]) == 800 and float(np.abs(tapped[2]).max()) < 0.05


def test_with_a_tap_todays_voice_plays_through_vespers_own_player(monkeypatch):
    class Engine:
        voice, rate, pause_s = "default", 16000, 0.0

        def synthesize(self, text):
            return np.zeros(10, dtype=np.float32)

    monkeypatch.setattr(voices, "load_engine", lambda voice, verify=True: Engine())
    speaker = voices.open_speaker(today=lambda: pytest.fail("not the direct SAPI voice"),
                                  tap=lambda samples: None)  # fmt: skip
    assert isinstance(speaker, voices.VoiceSpeaker) and speaker.voice == "default"


# ---------------------------------------------------------- a voice taught to the voiceprint
def test_a_new_voice_is_learnt_once_and_kept(tmp_path):
    where = tmp_path / "voiceprint.json"
    assert speaker_id.learn_voice("supertonic:M1", where=where) is False  # no voiceprint
    voiceprint = speaker_id.Voiceprint([1.0] + [0.0] * 255, [0.9, 0.8], 0.1, 0.4, 8, "now")
    speaker_id.save(voiceprint, where=where)

    class Model:
        def embed(self, samples):
            vector = np.zeros(256)
            vector[1] = 1.0
            return vector

    engine = SimpleNamespace(rate=16000, synthesize=lambda text: np.zeros(1600, np.float32))
    assert speaker_id.learn_voice("supertonic:M1", model=Model(), engine=engine, where=where)
    assert speaker_id.load(where=where).voices["supertonic:M1"][1] == 1.0
    assert not speaker_id.learn_voice("supertonic:M1", model=Model(), engine=engine,
                                      where=where)  # fmt: skip


# ------------------------------------------------------------------ the switch
def test_interrupting_is_off_until_switched_on_and_needs_a_voiceprint(monkeypatch, capsys):
    from vesper.cli import voice as voice_cli
    from vesper.core.voice import load_settings

    monkeypatch.setattr(echo, "available", lambda: None)
    assert voice_cli._interrupt_switch(None) == 0 and "off" in capsys.readouterr().out
    assert voice_cli._interrupt_switch("on") == voice_cli.EXIT_FAILED
    assert "vesper voice enroll" in capsys.readouterr().err
    speaker_id.save(speaker_id.Voiceprint([1.0] + [0.0] * 255, [0.9], 0.1, 0.4, 8, "now"))
    assert voice_cli._interrupt_switch("on") == 0 and load_settings()["interrupt"] is True
    assert voice_cli._interrupt_switch("off") == 0 and load_settings()["interrupt"] is False


def test_vesper_voice_listens_for_interruptions_only_when_everything_is_in_place(
        monkeypatch, capsys):  # fmt: skip
    from vesper.cli import voice as voice_cli
    from vesper.core.voice import save_settings

    wake, transcriber = Wake(), FakeTranscriber()
    assert voice_cli._interruption(None, wake, transcriber) == (None, None)  # switched off
    save_settings({"interrupt": True})
    monkeypatch.setattr(echo, "available", lambda: None)
    assert voice_cli._interruption(None, wake, transcriber) == (None, None)
    assert "voiceprint" in capsys.readouterr().err
    voiceprint = speaker_id.Voiceprint([1.0] + [0.0] * 255, [0.9], 0.1, 0.4, 8, "now",
                                       {"default": [0.0, 1.0] + [0.0] * 254})  # fmt: skip
    owner = speaker_id.OwnerCheck(SimpleNamespace(), voiceprint)
    monkeypatch.setattr(echo, "EchoCanceller", lambda reference: "canceller")
    barge, canceller = voice_cli._interruption(owner, wake, transcriber)
    assert isinstance(barge, BargeIn) and canceller == "canceller" and owner.voice == "default"


def test_a_stopped_line_never_resumes_when_the_next_one_starts():
    class Engine:
        voice, rate, pause_s = "supertonic:M1", 10, 0.0

        def __init__(self):
            self.said = []

        def synthesize(self, text):
            time.sleep(0.1)
            self.said.append(text)
            return np.zeros(5, dtype=np.float32)

    class Instant:
        def __init__(self, rate):
            self.done = threading.Event()

        def feed(self, audio):
            pass

        def end(self):
            self.done.set()

        def stop(self):
            self.done.set()

        def wait(self, timeout=None):
            return self.done.wait(timeout)

        def close(self):
            pass

    engine = Engine()
    speaker = voices.VoiceSpeaker("supertonic:M1", load=lambda v: engine, player=Instant)
    first = threading.Thread(target=speaker.say, args=(" ".join(f"Old {n}." for n in range(9)),))
    first.start()
    time.sleep(0.15)
    speaker.stop()
    first.join(2)
    speaker.say("New one. New two.")
    time.sleep(0.4)
    old_after_new = [s for s in engine.said[engine.said.index("New one.") :] if s.startswith("Old")]
    assert old_after_new == [] and "New two." in engine.said
