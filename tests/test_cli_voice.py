"""``vesper voice`` wired end to end with every device faked (2026-10-03).

The microphone is a list of frames, the wake word and transcriber are scripted, the speaker
records, and the request path is a stand-in: this proves the command connects them (wake once,
two tasks, one split into steps, each step a voice request), not that a real voice is heard.
"""

import argparse
import contextlib
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from test_voice import WAKE, FakeTranscriber, FakeWake, frame, said, speech_
from vesper.cli import voice as voice_cli
from vesper.core import speech, voice


class Speaker:
    def __init__(self):
        self.said = []
        self.closed = False

    def say(self, text):
        self.said.append(text)

    def close(self):
        self.closed = True


@pytest.fixture
def wired(monkeypatch):
    """The command with fakes everywhere; returns what was run and what was said."""
    monkeypatch.setattr(sys, "stdout", sys.stdout)  # restored after: the command reroutes both
    monkeypatch.setattr(sys, "stderr", sys.stderr)
    ran: list[tuple[str, str]] = []
    speaker = Speaker()
    done = threading.Event()

    class Microphone:
        def __init__(self, echo=None):
            assert echo is None  # interrupting is off unless switched on
            self.closed = False

        def __iter__(self):
            # Paced like a microphone (a block every 20 ms here, 80 ms live), with a pause after
            # each thing vesper says, as a person waits for "Yes?" and "On it." to finish:
            # what is heard while vesper speaks is dropped.
            pause = [frame() for _ in range(30)]
            for block in [frame(marker=WAKE), *pause, *said(*speech_(5)), *pause,
                          *said(*speech_(5))]:  # fmt: skip
                time.sleep(0.02)
                yield block
            done.wait(10)  # the room stays quiet until the work is done, then the test ends

        def drain(self):
            pass

        def close(self):
            self.closed = True

    def run_in_session(session, step, *, confirm, disambiguator, entry_point, heard,
                       answerer=None):  # fmt: skip
        assert heard["speech_ms"] > 0 and heard["held"] == 0  # how it was heard, for the trace
        ran.append((step, entry_point))
        if len(ran) == 3:
            done.set()
        if step == "what time is it" and answerer is not None:  # a model's answer, streamed
            for piece in ("It is", " noon. Have a", " good lunch."):
                answerer.on_text(piece)
            return SimpleNamespace(status="answered", trace_id="t", execution=None, reply=None,
                                   answer=None)  # fmt: skip
        return SimpleNamespace(status="executed", trace_id=f"t{len(ran)}", execution=None)

    session = SimpleNamespace(gate=SimpleNamespace(classify=lambda text: SimpleNamespace(
        level="NORMAL")), writer=SimpleNamespace(submit=lambda row: None), vault=None)  # fmt: skip
    pool = SimpleNamespace(stop=lambda timeout=None: None)
    monkeypatch.setattr(voice_cli, "_models_ready", lambda: True)
    monkeypatch.setattr(voice_cli, "Microphone", Microphone)
    monkeypatch.setattr(voice_cli, "_show", lambda outcome: print("report"))
    monkeypatch.setattr(voice_cli, "_model_runtime", lambda session: None)
    monkeypatch.setattr(voice, "WakeWord", lambda threshold=None: FakeWake())
    monkeypatch.setattr(speech, "Transcriber", lambda: FakeTranscriber(
        ("Vesper.", 0.9), ("open notepad and type hello", 0.9),
        ("what time is it", 0.9)))  # fmt: skip
    monkeypatch.setattr(speech, "Speaker", lambda: speaker)
    import vesper.cli.jobs as jobs_cli
    import vesper.cli.request as request_cli
    import vesper.cli.session as session_cli

    monkeypatch.setattr(request_cli, "run_in_session", run_in_session)
    monkeypatch.setattr(session_cli, "open_session",
                        lambda entry_point: contextlib.nullcontext(session))  # fmt: skip
    monkeypatch.setattr(jobs_cli, "start_pool", lambda session, **kw: pool)
    # No reminder alarm: a real one opens the trace store found by the default path (the
    # owner's, outside a scratch VESPER_HOME) to read its key, and claims due reminders.
    from vesper.core import alarms

    monkeypatch.setattr(alarms, "start_reminder_alarm", lambda writer, **kw: None)
    return ran, speaker


def test_wake_once_then_two_tasks_one_split_all_as_voice_requests(wired):
    ran, speaker = wired
    args = argparse.Namespace(no_indicator=True, workers=2, threshold=None)
    started = time.monotonic()
    assert voice_cli._converse(args) == 0
    assert time.monotonic() - started < 10
    assert sorted(ran) == [("open notepad", "voice"), ("type hello", "voice"),
                           ("what time is it", "voice")]  # fmt: skip
    assert ran.index(("open notepad", "voice")) < ran.index(("type hello", "voice"))
    assert speaker.said[0] == "Yes?" and speaker.closed
    assert "2 steps: open notepad, then type hello." in speaker.said


def test_a_models_answer_is_said_sentence_by_sentence_as_it_streams_and_once(
        wired, monkeypatch):  # fmt: skip
    """Feature 2 (2026-10-16): the answer's sentences reach the voice as they are written; the
    whole answer is not said again when the step ends."""
    import vesper.cli.session as session_cli

    monkeypatch.setattr(session_cli, "model_answerer",
                        lambda session, on_text: SimpleNamespace(on_text=on_text))  # fmt: skip
    ran, speaker = wired
    args = argparse.Namespace(no_indicator=True, workers=2, threshold=None)
    assert voice_cli._converse(args) == 0
    assert speaker.said.count("It is noon.") == 1 and speaker.said.count("Have a good lunch.") == 1
    assert speaker.said.index("It is noon.") < speaker.said.index("Have a good lunch.")
    assert not any("noon. Have" in line for line in speaker.said)  # never the whole answer again


def test_a_reminder_alarm_that_cannot_start_never_stops_voice(wired, monkeypatch, capsys):
    """Found 2026-10-16: a locked trace store key made the alarm raise inside the worker's
    `on_ready`, and `vesper voice` failed as a whole; `vesper ui` and `vesper tray` already ran
    without it."""
    from vesper.core import alarms
    from vesper.memory.sqlite import StoreLockedError

    def locked(writer, **kw):
        raise StoreLockedError("the trace store is encrypted and its key is missing")

    monkeypatch.setattr(alarms, "start_reminder_alarm", locked)
    ran, speaker = wired
    args = argparse.Namespace(no_indicator=True, workers=2, threshold=None)
    assert voice_cli._converse(args) == 0
    assert len(ran) == 3
    assert "reminders will not be said when due: StoreLockedError" in capsys.readouterr().err


def test_a_session_that_will_not_open_is_an_error_not_a_hang(wired, monkeypatch, capsys):
    import vesper.cli.session as session_cli

    def broken(entry_point):
        raise RuntimeError("the trace store is locked")

    monkeypatch.setattr(session_cli, "open_session", broken)
    args = argparse.Namespace(no_indicator=True, workers=1, threshold=None)
    assert voice_cli._converse(args) == voice_cli.EXIT_FAILED


def test_no_microphone_is_an_error_and_the_workers_stop(wired, monkeypatch):
    class NoMicrophone:
        def __init__(self):
            raise OSError("no input device")

    monkeypatch.setattr(voice_cli, "Microphone", NoMicrophone)
    args = argparse.Namespace(no_indicator=True, workers=2, threshold=None)
    before = threading.active_count()
    assert voice_cli._converse(args) == voice_cli.EXIT_FAILED
    ran, speaker = wired
    assert ran == [] and speaker.closed
    assert threading.active_count() <= before + 1  # the speech thread has ended, workers too


# ------------------------------------------------------------------ the indicator (2026-10-03)
def test_a_confirming_step_shows_its_plan_on_the_pill_then_clears_it():
    """Full end-to-end coverage needs a real Tk window or a hand-built GateDecision for every
    attribute `print_gate` and `spoken_plan` read; the wiring itself is the thing to pin."""
    import inspect

    source = inspect.getsource(voice_cli._converse)
    assert 'indicator.set_state("confirming", talk.spoken_plan(gate))' in source
    assert "indicator.set_tasks(runner.active())" in source  # clears it once the step is done


def test_the_morning_briefing_starts_beside_the_reminders_in_the_conversations_voice(
        wired, monkeypatch, capsys):  # fmt: skip
    """Feature 5 (2026-10-16): the alarm gives nothing until switched on, and one that cannot
    start never stops voice, as the reminder alarm's."""
    from vesper.core import alarms
    from vesper.memory.sqlite import StoreLockedError

    started = []

    def start(writer, *, say=None, attention=None, **kw):
        # W08: the voice goes to the process's one notification hub, never to the alarm itself
        started.append(say is None and attention is not None and callable(attention.say))
        return SimpleNamespace(stop=lambda timeout=None: started.append("stopped"))

    monkeypatch.setattr(alarms, "start_morning_alarm", start)
    ran, speaker = wired
    args = argparse.Namespace(no_indicator=True, workers=2, threshold=None)
    assert voice_cli._converse(args) == 0
    assert started[0] is True and started[-1] == "stopped"

    def locked(writer, **kw):
        raise StoreLockedError("the trace store is encrypted and its key is missing")

    monkeypatch.setattr(alarms, "start_morning_alarm", locked)
    ran.clear()
    assert voice_cli._converse(args) == 0
    assert "the morning briefing will not be given: StoreLockedError" in capsys.readouterr().err
