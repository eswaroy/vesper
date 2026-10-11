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
QUIET = np.zeros(16_000, dtype="<i2")  # 1 s of silence: ends an utterance (0.8 s)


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

    def transcribe(self, audio):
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
