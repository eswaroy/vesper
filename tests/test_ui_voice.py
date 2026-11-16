"""Voice through the page (``api/voice.py``, ``static/voice.js``; 2026-10-04).

The page's audio is heard on this machine by the conversation `vesper voice` uses, and nothing
of it is kept or sent: these tests feed synthetic 16 kHz blocks (no microphone, no speaker, no
browser), with a fake transcriber in place of faster-whisper, while every outgoing socket is
refused. A heard request is shown with what was heard and asked about on the page before it runs
(the HEARD surface), a shaky transcription is read back first, and "go to sleep" turns the
microphone off.
"""

import contextlib
import queue
import shutil
import socket
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from test_request_path import RealisticEmbedder
from vesper.api.access import Keys
from vesper.api.events import EventHub
from vesper.api.runner import SessionThread
from vesper.api.server import STATIC, App
from vesper.api.voice import MAX_CHUNK, PageMicrophone, PageVoice, ready
from vesper.capabilities.registry import Registry
from vesper.cli.session import Session
from vesper.core.executor import Executor
from vesper.core.speech import Heard
from vesper.core.voice import FRAME_SAMPLES
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate
from vesper.safety.undo import UndoJournal

FIXTURES = Path(__file__).parent / "fixtures"
SPEECH = (np.sin(np.arange(16_000) * 2 * np.pi * 220 / 16_000) * 6000).astype("<i2")  # 1 s, loud
QUIET = np.zeros(24_000, dtype="<i2")  # 1.5 s of silence: ends an utterance (1 s)


@pytest.fixture(autouse=True)
def scratch_home(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("VESPER_HOME", str(home))


@pytest.fixture
def no_network(monkeypatch):
    """Every outgoing connection is refused and recorded: audio must reach nothing at all."""
    tried = []

    def refuse(self, address, *args, **kwargs):
        tried.append(address)
        raise OSError("the network is off for this test")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection",
                        lambda address, *a, **k: refuse(None, address))  # fmt: skip
    return tried


class FakeTranscriber:
    """Hears the next scripted phrase for each utterance, and counts the audio it was given."""

    def __init__(self, *said):
        self.said = list(said)
        self.heard_samples = []

    def transcribe(self, audio, *, prompt=True):
        self.heard_samples.append(len(audio))
        text, confidence = self.said.pop(0) if self.said else ("", 0.0)
        return Heard(text, confidence, len(audio) / 16_000, 1.0)


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def page(registry, tmp_path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    shutil.copy(FIXTURES / "three_page.pdf", work / "report.pdf")
    monkeypatch.chdir(work)
    data = tmp_path / "home" / "data"

    @contextlib.contextmanager
    def open_page_session():
        with (
            TraceWriter(data / "traces.sqlite", redactor=Redactor()) as writer,
            TraceStore(writer.db_path) as store,
            UndoJournal(data / "undo") as journal,
        ):
            yield Session(
                registry, RealisticEmbedder(), Executor(runs_root=data / "runs"), writer, store,
                EgressGate(Redactor()), journal, None, "ui",
            )  # fmt: skip

    hub = EventHub()
    runner = SessionThread(open_page_session).start()
    assert runner.ready.wait(10) and runner.error is None
    app = App(hub=hub, keys=Keys(), runner=runner, cwd=work, static={})
    events = hub.subscribe()
    try:
        yield app, events, work
    finally:
        app.voice.stop()
        runner.stop()


def say(app, *phrases):
    """Post each phrase's audio as the page does: speech, then a second of quiet."""
    for _ in phrases:
        for clip in (SPEECH, QUIET):
            data = clip.tobytes()
            for start in range(0, len(data), 2 * FRAME_SAMPLES * 2):  # 160 ms posts
                status, _ = app.voice.feed(data[start : start + 2 * FRAME_SAMPLES * 2])
                assert status == 200


def until(events, kind, answers=None):
    """Events up to the first of ``kind``; questions answered from ``answers`` (by kind)."""
    seen = []
    while True:
        try:
            event = events.get(timeout=30)
        except queue.Empty:
            raise AssertionError(f"no {kind} event; the last ones: {seen[-6:]}") from None
        seen.append(event)
        if event["type"] == "question" and answers is not None:
            events_answer = answers.get(event["kind"])
            answers["hub"].answer(event["id"], events_answer)
        if event["type"] == kind:
            return event, seen


def start(app, events, transcriber):
    app.voice = PageVoice(
        app, transcriber_factory=lambda: transcriber,
        speaker_factory=lambda: pytest.fail("nothing is said aloud by default"),
    )  # fmt: skip
    assert app.voice.start()[0] == 202
    event, _ = until(events, "voice")
    assert event["state"] == "loading"
    event, _ = until(events, "voice")
    assert event["state"] == "listening"


# ------------------------------------------------------------------ the microphone's blocks
def test_the_pages_audio_becomes_80_ms_frames_in_memory_and_nothing_more():
    microphone = PageMicrophone(limit=5)
    assert microphone.feed(b"\x01\x00" * 1000) == 0  # less than a frame: carried
    assert microphone.feed(b"\x01\x00" * 300) == 1  # 1300 samples: one frame, 20 carried
    frames = iter(microphone)
    assert len(next(frames)) == FRAME_SAMPLES
    assert microphone.feed(np.zeros(FRAME_SAMPLES * 9, dtype="<i2").tobytes()) == 9
    assert microphone._frames.qsize() == 5  # noqa: SLF001 - bounded: the oldest are dropped
    microphone.close()
    assert microphone.feed(b"\x00\x00" * FRAME_SAMPLES) == 0 and microphone._frames.empty()  # noqa: SLF001


def test_audio_is_refused_unless_the_page_is_listening_and_capped(page):
    app, _, _ = page
    assert app.voice.feed(b"\x00\x00" * 10)[0] == 409  # not started: nothing is taken in
    app.voice.state = "listening"
    app.voice.microphone = PageMicrophone()
    assert app.voice.feed(b"\x00" * (MAX_CHUNK + 2))[0] == 413


# ------------------------------------------------------------------ a request, spoken
def test_a_spoken_request_is_heard_here_shown_asked_and_run_and_nothing_leaves(page, no_network):
    app, events, work = page
    transcriber = FakeTranscriber(("extract the text from report.pdf", 0.93), ("go to sleep", 0.95))
    start(app, events, transcriber)
    say(app, "extract the text from report.pdf")
    heard, _ = until(events, "heard")
    assert heard["text"] == "extract the text from report.pdf" and heard["confidence"] == 0.93
    question, _ = until(events, "question")
    assert question["kind"] == "confirm"  # spoken: asked even though typed it would not be
    assert question["heard"] == "extract the text from report.pdf"
    app.hub.answer(question["id"], True)
    result, _ = until(events, "result")
    assert result["kind"] == "done", result.get("headline")
    assert result["files"][0].endswith(".txt")
    row = app.runner.call(lambda s: (s.writer.flush(), s.store.get(result["trace"]))[1])
    assert (
        row["entry_point"] == "ui_voice" and row["raw_text"] == "extract the text from report.pdf"
    )
    assert row["side_effect_detail"]["gate"]["surface"] == "heard"
    say(app, "go to sleep")
    event, _ = until(events, "voice")
    assert event["state"] == "off" and app.voice.microphone.closed  # sleep turns the mic off
    assert no_network == []  # no socket was opened while the audio flowed
    assert transcriber.heard_samples and all(n >= 16_000 for n in transcriber.heard_samples)
    leftovers = [p for p in work.rglob("*") if p.suffix.lower() in {".wav", ".pcm", ".raw"}]
    assert leftovers == []


def test_a_shaky_transcription_is_read_back_and_a_no_runs_nothing(page):
    app, events, work = page
    start(app, events, FakeTranscriber(("convert report.pdf to word", 0.31)))
    say(app, "convert report.pdf to word")
    question, _ = until(events, "question")
    assert question["kind"] == "heard"
    assert question["text"] == "I heard: convert report.pdf to word. Is that right?"
    app.hub.answer(question["id"], False)
    said, _ = until(events, "said")
    while said["text"] != "Okay, I won't do that.":
        said, _ = until(events, "said")
    assert not list(work.rglob("*.docx"))


def test_what_always_asks_is_never_run_from_speech_and_is_offered_back_to_type(page):
    app, events, work = page
    # One step that is IRREVERSIBLE by its words (said with "and then", the conversation would
    # split it into two tasks, each gated on its own: core/multitask.py).
    words = "convert report.pdf to word, deleting report.pdf afterwards"
    start(app, events, FakeTranscriber((words, 0.95)))
    say(app, words)
    result, seen = until(events, "result")
    assert not [e for e in seen if e["type"] == "question" and e["kind"] == "confirm"]
    assert result["status"] == "declined" and result["retype"] == words
    assert (work / "report.pdf").exists()


# ------------------------------------------------------------------ setup and the page
def test_voice_says_what_is_missing_when_it_cannot_run_here():
    why = ready()  # VESPER_HOME is a scratch folder: no pinned speech files there
    assert why is not None and "vesper voice setup" in why


def test_the_page_captures_for_this_machine_only_and_never_the_browsers_speech():
    voice = (STATIC / "voice.js").read_text(encoding="utf-8")
    worklet = (STATIC / "voice-worklet.js").read_text(encoding="utf-8")
    assert '"/api/voice/audio"' in voice and "fetch(" not in worklet
    for off in ("echoCancellation: false", "noiseSuppression: false", "autoGainControl: false"):
        assert off in voice
    # The module that holds the page's audio imports nothing that reaches a file or a network,
    # and calls nothing that opens or writes one (its code, read by ast, not its prose).
    import ast

    module = Path(__file__).parents[1] / "src" / "vesper" / "api" / "voice.py"
    tree = ast.parse(module.read_text(encoding="utf-8"))
    imported = {alias.name.split(".")[0] for node in ast.walk(tree)
                if isinstance(node, ast.Import | ast.ImportFrom)
                for alias in (node.names if isinstance(node, ast.Import)
                              else [ast.alias(node.module or "")])}  # fmt: skip
    assert imported.isdisjoint({"socket", "httpx", "urllib", "requests", "wave", "soundfile",
                                "tempfile", "shutil", "pickle"}), imported  # fmt: skip
    called = {node.func.id if isinstance(node.func, ast.Name) else node.func.attr
              for node in ast.walk(tree) if isinstance(node, ast.Call)
              and isinstance(node.func, ast.Name | ast.Attribute)}  # fmt: skip
    assert called.isdisjoint({"open", "write", "write_bytes", "write_text", "tofile", "save"})


def test_the_microphone_button_reaches_the_conversations_controls(page):
    app, events, _ = page
    start(app, events, FakeTranscriber())
    assert app.voice.control({"action": "pause"})[0] == 200
    assert app.voice.control({"action": "explode"})[0] == 400
    assert app.voice.speak({"on": "yes"})[0] == 400
    assert app.voice.speak({"on": False}) == (200, {"aloud": False})
    app.voice.stop()
    event, _ = until(events, "voice")
    assert event["state"] == "off"
    assert threading.active_count() >= 1


def test_a_reminder_said_aloud_is_never_heard_back_as_a_request(page):
    """core/alarms.py speaks a reminder through PageVoice.announce: the room hears it through
    the page's microphone while it is said, and none of it reaches the transcriber."""
    app, events, _ = page
    transcriber = FakeTranscriber(("call the plumber", 0.95))
    start(app, events, transcriber)
    muted_while_said = []

    class RoomVoice:
        def say(self, text):
            muted_while_said.append(app.voice._announcing.is_set())  # noqa: SLF001
            say(app, "reminder")  # the microphone hears the reminder, and a second of quiet

        def close(self):
            pass

    app.voice.speaker._factory = RoomVoice  # noqa: SLF001 - the speaker the page would start
    app.voice.announce("Reminder: call the plumber.")
    time.sleep(1.5)  # long enough for an utterance to reach the transcriber, were it heard
    assert muted_while_said == [True] and transcriber.heard_samples == []
    assert not app.voice._announcing.is_set()  # noqa: SLF001 - listening again after
    say(app, "call the plumber")  # the control: the same audio, said by the person, is heard
    event, _ = until(events, "heard")
    assert event["text"] == "call the plumber" and len(transcriber.heard_samples) == 1


# ------------------------------------------------------------------ the wake word (decision 11)
class SaysWake:
    """The wake-word models' stand-in: a loud block scores high only while ``saying``."""

    threshold = 0.5

    def __init__(self):
        self.saying = False
        self.resets = 0

    def score(self, frame):
        loud = float(np.sqrt(np.mean(np.asarray(frame, dtype=np.float32) ** 2))) > 1000
        return 0.9 if self.saying and loud else 0.0

    def reset(self):
        self.resets += 1


def standby(app, events, transcriber, scorer):
    app.voice = PageVoice(
        app, transcriber_factory=lambda: transcriber, wake_factory=lambda: scorer,
        speaker_factory=lambda: pytest.fail("nothing is said aloud by default"),
    )  # fmt: skip
    assert app.voice.wake({"on": True})[0] == 202
    event, _ = until(events, "voice")
    assert event["state"] == "loading"
    event, _ = until(events, "voice")
    assert event["state"] == "standby" and event["wake"] is True


def test_the_switch_listens_for_the_wake_word_and_hey_vesper_wakes_it(page):
    app, events, _ = page
    scorer = SaysWake()
    standby(app, events, FakeTranscriber(("Hey Vesper.", 0.95)), scorer)
    assert app.voice.feed(QUIET.tobytes()[: 2 * FRAME_SAMPLES * 2])[0] == 200  # live, asleep
    scorer.saying = True
    say(app, "hey vesper")
    event, _ = until(events, "voice")
    scorer.saying = False  # only now: the conversation scores the posted frames on its own thread
    assert event["state"] == "listening"
    said, _ = until(events, "said")
    assert said["text"] == "Yes?" and scorer.resets >= 1


def test_vesper_on_its_own_wakes_the_page_too(page):
    """The owner: "it should work for both hey vesper and vesper" (2026-10-18). The bare word
    scores nothing on the models; the short phrase is heard by the check alone."""
    app, events, _ = page
    scorer = SaysWake()  # never saying: the models do not fire
    standby(app, events, FakeTranscriber(("Vesper.", 0.95)), scorer)
    say(app, "vesper")
    event, _ = until(events, "voice")
    assert event["state"] == "listening"
    said, _ = until(events, "said")
    assert said["text"] == "Yes?"


def test_a_wake_that_did_not_happen_is_shown_in_numbers_never_the_words(page):
    """2026-10-18: the owner saw nothing at all when a wake was refused."""
    app, events, _ = page
    scorer = SaysWake()
    standby(app, events, FakeTranscriber(("Hey there, how are you", 0.9)), scorer)
    scorer.saying = True
    say(app, "hey there")
    event, _ = until(events, "wake_miss")
    scorer.saying = False  # only now: cleared earlier, the frames could be scored after it
    assert event == {"type": "wake_miss", "why": "words", "score": 0.9}
    assert app.voice.state == "standby" and not app.voice.microphone.closed


def test_the_switch_names_both_wake_words_and_shows_a_miss_without_words():
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    voice = (STATIC / "voice.js").read_text(encoding="utf-8")
    assert "Listen for &ldquo;vesper&rdquo; or &ldquo;hey vesper&rdquo;" in page
    handler = voice[voice.index("HANDLERS.wake_miss") : voice.index("HANDLERS.said")]
    assert "event.text" not in handler and "event.words" not in handler


def test_talk_while_asleep_that_is_not_for_vesper_wakes_nothing(page):
    app, events, _ = page
    scorer = SaysWake()
    transcriber = FakeTranscriber(("the weather is nice today", 0.9))
    standby(app, events, transcriber, scorer)
    say(app, "the weather is nice today")  # a short phrase: spotted, and it is not for vesper
    assert until_quiet(app, lambda: transcriber.heard_samples)
    assert app.voice.state == "standby" and not app.voice.microphone.closed


def until_quiet(app, condition, timeout=10.0):
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            time.sleep(0.2)  # let the conversation act on what it heard
            return True
        time.sleep(0.02)
    return False


def test_going_to_sleep_goes_back_to_the_wake_word_and_the_microphone_stays_live(page):
    app, events, _ = page
    scorer = SaysWake()
    standby(app, events, FakeTranscriber(("Hey Vesper.", 0.95), ("go to sleep", 0.95)), scorer)
    scorer.saying = True
    say(app, "hey vesper")
    event, _ = until(events, "voice")
    scorer.saying = False  # only now, and before the next words are said
    assert event["state"] == "listening"
    say(app, "go to sleep")
    event, _ = until(events, "voice")
    assert event["state"] == "standby" and not app.voice.microphone.closed
    assert app.voice.feed(QUIET.tobytes()[: 2 * FRAME_SAMPLES * 2])[0] == 200


def test_the_button_wakes_it_at_once_and_the_switch_off_turns_the_microphone_off(page):
    app, events, _ = page
    standby(app, events, FakeTranscriber(), SaysWake())
    assert app.voice.start() == (200, {"state": "listening"})  # the click wakes it
    event, _ = until(events, "voice")
    assert event["state"] == "listening"
    microphone = app.voice.microphone
    assert app.voice.wake({"on": False}) == (200, {"state": "off"})
    event, _ = until(events, "voice")
    assert event["state"] == "off" and event["wake"] is False and microphone.closed
    assert app.voice.feed(b"\x00\x00" * FRAME_SAMPLES)[0] == 409


def test_turning_the_switch_on_mid_conversation_arms_the_wake_word(page):
    app, events, _ = page
    scorer = SaysWake()
    app.voice = PageVoice(app, transcriber_factory=lambda: FakeTranscriber(("go to sleep", 0.9)),
                          wake_factory=lambda: scorer)  # fmt: skip
    assert app.voice.start()[0] == 202
    until(events, "voice")
    event, _ = until(events, "voice")
    assert event["state"] == "listening"
    assert app.voice.wake({"on": True})[0] == 202
    assert until_quiet(app, lambda: app.voice.chat is not None and app.voice.chat.wake is scorer)
    say(app, "go to sleep")
    event, _ = until(events, "voice")
    assert event["state"] == "standby" and not app.voice.microphone.closed


def test_a_page_that_stops_sending_is_taken_as_gone():
    microphone = PageMicrophone(stale_s=0.3)
    assert list(iter(microphone)) == [] and microphone.closed  # no posts: closed, not waiting


def test_without_the_wake_word_models_the_switch_says_why_and_nothing_listens(page):
    app, _, _ = page
    app.voice = PageVoice(app, transcriber_factory=lambda: FakeTranscriber())
    status, body = app.voice.wake({"on": True})  # VESPER_HOME is a scratch folder: no models
    assert status == 409 and "wake word is not set up" in body["error"]
    assert app.voice.state == "off" and app.voice.microphone is None
    assert app.voice.wake({"on": "yes"})[0] == 400


def test_the_switch_is_never_remembered_and_starts_off():
    voice = (STATIC / "voice.js").read_text(encoding="utf-8")
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    assert '"/api/voice/wake"' in voice and "wake.checked = false" in voice
    assert "localStorage" not in voice and "sessionStorage" not in voice
    switch = page[page.index('id="opt-wake"') - 40 : page.index('id="opt-wake"') + 20]
    assert "checked" not in switch.replace('id="opt-wake"', "")


# ------------------------------------------------------------------ push-to-talk from the phone
# Decision 13 (2026-10-19, api/talk.py): a press on the paired phone is one utterance, heard here
# by the same transcriber and run as a `ui_remote_voice` request on the real session: asked on
# the phone with the words heard (PHONE_HEARD), what always asks never run from speech.
@pytest.fixture
def phone(page):
    from vesper.api import remote
    from vesper.api.talk import PhoneTalk

    app, events, work = page
    remote.turn_on("laptop.tail1234.ts.net", "owner@example.com")
    remote.turn_voice(True)
    app.info = {"voice": True}

    def press(transcriber, clip=SPEECH, *, clock=None):
        app.voice = PageVoice(app, transcriber_factory=lambda: transcriber)
        app.talk = PhoneTalk(app, watch=False, **({"clock": clock} if clock else {}))
        assert app.talk.start({})[0] == 202
        data = clip.tobytes()
        for start in range(0, len(data), 2 * FRAME_SAMPLES * 2):  # 160 ms posts
            assert app.talk.feed(data[start : start + 2 * FRAME_SAMPLES * 2])[0] == 200
        return app.talk

    try:
        yield app, events, work, press
    finally:
        app.talk.close()


def test_a_press_on_the_phone_is_heard_here_asked_on_the_phone_and_run(phone, no_network):
    app, events, work, press = phone
    transcriber = FakeTranscriber(("extract the text from report.pdf", 0.93))
    talk = press(transcriber)
    assert talk.stop({}) == (202, {"state": "hearing"})
    heard, _ = until(events, "heard")
    assert heard["from"] == "phone" and heard["text"] == "extract the text from report.pdf"
    question, _ = until(events, "question")
    assert question["kind"] == "confirm"  # heard: asked even though typed it would not be
    assert question["heard"] == "extract the text from report.pdf"
    app.hub.answer(question["id"], True)
    result, _ = until(events, "result")
    assert result["kind"] == "done", result.get("headline")
    row = app.runner.call(lambda s: (s.writer.flush(), s.store.get(result["trace"]))[1])
    assert row["entry_point"] == "ui_remote_voice"
    assert row["side_effect_detail"]["gate"]["surface"] == "phone_heard"
    cut = row["decision_detail"]["heard"]
    assert cut["push_to_talk"] is True and cut["speech_ms"] == 1000 and cut["confidence"] == 0.93
    assert no_network == []  # no socket was opened while the audio flowed
    assert transcriber.heard_samples == [16_000]  # the whole press, heard once
    leftovers = [p for p in work.rglob("*") if p.suffix.lower() in {".wav", ".pcm", ".raw"}]
    assert leftovers == [] and talk._press is None  # noqa: SLF001 - dropped once heard


def test_a_press_never_runs_what_always_asks_and_says_to_ask_on_the_laptop(phone):
    app, events, work, press = phone
    words = "convert report.pdf to word, deleting report.pdf afterwards"
    press(FakeTranscriber((words, 0.95))).stop({})
    result, seen = until(events, "result")
    assert not [e for e in seen if e["type"] == "question" and e["kind"] == "confirm"]
    assert result["status"] == "declined" and "ask it on the laptop" in result["detail"]
    row = app.runner.call(lambda s: (s.writer.flush(), s.store.get(result["trace"]))[1])
    assert row["side_effect_detail"]["gate"]["answer"] == "not_by_voice"
    assert (work / "report.pdf").exists()


def test_a_cancelled_or_too_short_press_is_never_heard(phone):
    app, events, _, press = phone
    transcriber = FakeTranscriber(("this is never heard", 0.9))
    assert press(transcriber).stop({"cancel": True}) == (200, {"state": "off"})
    assert press(transcriber, SPEECH[:2000]).stop({}) == (200, {"state": "off"})  # 125 ms
    assert transcriber.heard_samples == [] and app.talk.state == "off"


def test_a_press_ends_at_thirty_seconds_and_a_phone_gone_quiet_is_dropped_unheard(phone):
    from vesper.api import talk as talk_module

    app, events, _, press = phone
    transcriber = FakeTranscriber(("what is a heap", 0.9))
    long_press = np.tile(SPEECH, 31)  # 31 s: the press ends at 30 and is heard, as a release
    talk = press(transcriber, long_press[: talk_module.MAX_PRESS_BYTES // 2])
    assert talk.state == "hearing"
    until(events, "heard")
    assert transcriber.heard_samples == [talk_module.MAX_PRESS_BYTES // 2]

    clock = SimpleClock()
    talk = press(FakeTranscriber(("never heard", 0.9)), SPEECH, clock=clock)
    clock.now += talk_module.STALE_S - 1
    assert talk.check() is False and talk.state == "listening"
    clock.now += 2  # the phone stopped posting: its tab closed, or it lost the network
    assert talk.check() is True and talk.state == "off" and talk._press is None  # noqa: SLF001
    event, _ = until(events, "talk")
    while event["state"] != "off":
        event, _ = until(events, "talk")
    assert "nothing was heard" in event["detail"]
    assert talk.feed(bytes(320))[0] == 409


def test_the_phones_words_go_through_the_conversations_rules(phone):
    """ "okay" is no task; "cancel" reaches the phone's tasks; what vesper says back is marked
    as the phone's and never spoken aloud on the laptop."""
    app, events, _, press = phone
    press(FakeTranscriber(("okay", 0.95))).stop({})
    event, seen = until(events, "talk")
    while event["state"] != "off":
        event, more = until(events, "talk")
        seen += more
    assert not [e for e in seen if e["type"] in ("request", "said")]
    press(FakeTranscriber(("cancel", 0.95))).stop({})
    said, _ = until(events, "said")
    assert said == {"type": "said", "text": "Nothing is running to cancel.", "from": "phone"}


def test_the_phones_audio_module_opens_no_file_or_socket():
    import ast

    module = Path(__file__).parents[1] / "src" / "vesper" / "api" / "talk.py"
    tree = ast.parse(module.read_text(encoding="utf-8"))
    imported = {alias.name.split(".")[0] for node in ast.walk(tree)
                if isinstance(node, ast.Import | ast.ImportFrom)
                for alias in (node.names if isinstance(node, ast.Import)
                              else [ast.alias(node.module or "")])}  # fmt: skip
    assert imported.isdisjoint({"socket", "httpx", "urllib", "requests", "wave", "soundfile",
                                "tempfile", "shutil", "pickle"}), imported  # fmt: skip
    called = {node.func.id if isinstance(node.func, ast.Name) else node.func.attr
              for node in ast.walk(tree) if isinstance(node, ast.Call)
              and isinstance(node.func, ast.Name | ast.Attribute)}  # fmt: skip
    assert called.isdisjoint({"open", "write", "write_bytes", "write_text", "tofile", "save"})


def test_the_phones_page_talks_only_to_the_laptop_and_only_while_allowed():
    from vesper.api import talk as talk_module

    talk = (STATIC / "talk.js").read_text(encoding="utf-8")
    app_js = (STATIC / "app.js").read_text(encoding="utf-8")
    loader = (STATIC / "load.js").read_text(encoding="utf-8")  # the page's parts
    assert '"talk"' in loader[loader.index("const PAGE_PARTS = [") : loader.index("];")]
    assert "else wireTalk();" in app_js  # the phone's page only; the laptop keeps wireVoice
    for call in ('"/api/talk/start"', '"/api/talk/audio"', '"/api/talk/stop"'):
        assert call in talk
    assert "/api/voice/" not in talk.replace('"/static/voice-worklet.js"', "")
    for never in ("SpeechRecognition", "speechSynthesis", "localStorage", "sessionStorage",
                  "MediaRecorder"):  # fmt: skip
        assert never not in talk, never
    assert "Boolean(state.info.talk)" in talk  # shown only while the owner allows it
    assert f"TALK_MAX_MS = {int(talk_module.MAX_PRESS_S * 1000)}" in talk
    # The sound starts inside the tap, as a phone requires: before the first wait for the laptop.
    begin = talk[talk.index("async function talkBegin") :]
    assert begin.index("new AudioContext()") < begin.index("await ")


class SimpleClock:
    def __init__(self, now=1_000.0):
        self.now = now

    def __call__(self):
        return self.now


# ------------------------------------------------------------------ what the orb moves with
# Decision 15 (2026-10-19): one number from 0 to 1 at one decimal, at most ten a second, only
# while a microphone listens or vesper speaks; never the sound.
def test_a_level_is_one_number_from_nothing_to_close_speech():
    from vesper.api.voice import level_of

    tone = np.sin(np.arange(1600) * 2 * np.pi * 220 / 16_000)
    assert level_of(np.zeros(1600, dtype="<i2")) == 0.0
    assert level_of((tone * 16_000).astype("<i2")) == 1.0  # close speech: -9 dBFS
    assert level_of((tone * 300).astype("<i2")) == 0.3  # a voice across the room: -44 dBFS
    assert level_of((tone * 300 / 32768).astype(np.float32)) == 0.3  # vesper's player: floats
    assert level_of(np.zeros(0, dtype=np.float32)) == 0.0


def test_levels_are_content_free_and_at_most_ten_a_second():
    from vesper.api.voice import Levels

    clock, seen = SimpleClock(), []
    levels = Levels(seen.append, clock=clock, dir="in")
    loud = (np.sin(np.arange(1600) * 0.086) * 16_000).astype("<i2")
    for _ in range(10):  # a post every 40 ms for 0.4 s: four may be said
        levels.offer(loud)
        clock.now += 0.04
    assert seen == [{"type": "voice_level", "dir": "in", "level": 1.0}] * 4


def test_the_laptops_microphone_gives_levels_only_while_it_listens(page):
    app, events, _ = page
    app.voice.microphone = PageMicrophone()
    loud = (np.sin(np.arange(2560) * 0.086) * 16_000).astype("<i2").tobytes()
    app.voice.state = "standby"  # spotting the wake word: nothing to show
    assert app.voice.feed(loud)[0] == 200
    app.voice.state = "listening"
    assert app.voice.feed(loud)[0] == 200
    seen = []
    with contextlib.suppress(queue.Empty):
        while True:
            seen.append(events.get_nowait())
    assert [e for e in seen if e["type"] == "voice_level"] == [
        {"type": "voice_level", "dir": "in", "level": 1.0}
    ]


def test_vesper_speaking_is_shown_and_measured_only_in_a_voice_it_plays(monkeypatch):
    from vesper.api.voice import PageSpeaker
    from vesper.core import voices

    seen = []
    said = []
    voice = type("Voice", (), {"say": said.append})()
    speaker = PageSpeaker(seen.append, aloud=True, speaker_factory=lambda: voice)
    speaker.speak("Done.")
    assert said == ["Done."]
    assert [e for e in seen if e["type"] == "speaking"] == [
        {"type": "speaking", "on": True}, {"type": "speaking", "on": False}]  # fmt: skip
    opened = []
    monkeypatch.setattr(voices, "open_speaker", lambda **kw: opened.append(kw) or object())
    monkeypatch.setattr(voices, "chosen", lambda: voices.DEFAULT)
    PageSpeaker(seen.append)._open()  # Windows' own voice plays from its own process: no level
    monkeypatch.setattr(voices, "chosen", lambda: "kokoro:af_heart")
    measured = PageSpeaker(seen.append)
    measured._open()
    assert opened[0] == {"tap": None} and opened[1] == {"tap": measured.levels.offer}


def test_a_press_gives_levels_marked_as_the_phones(phone):
    app, events, _, press = phone
    press(FakeTranscriber(("never mind", 0.9))).stop({"cancel": True})
    seen = []
    with contextlib.suppress(queue.Empty):
        while True:
            seen.append(events.get_nowait())
    levels = [e for e in seen if e["type"] == "voice_level"]
    assert levels and all(set(e) == {"type", "dir", "from", "level"} for e in levels)
    # SPEECH is a tone at -18 dBFS: 0.9 on the scale
    assert {e["from"] for e in levels} == {"phone"} and max(e["level"] for e in levels) == 0.9
