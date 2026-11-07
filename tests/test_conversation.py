"""Conversation mode (2026-10-03): wake once, keep listening, run tasks in parallel, talk.

Every device is a fake (frames are lists, the wake word and the transcriber are scripted, the
speaker records), and so is the request path: no microphone, speaker, model or real app.
"""

import contextlib
import queue
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from test_voice import (
    LOUD,
    WAKE,
    FakeSpeaker,
    FakeTranscriber,
    FakeWake,
    frame,
    said,
    silence,
    speech_,
)
from vesper.cli.indicator import COLOURS, label
from vesper.core import conversation as talk
from vesper.core import multitask, voice
from vesper.core.conversation import (
    Conversation,
    ConversationConfirm,
    QuestionBox,
    SpeechQueue,
    Task,
    TaskRunner,
    control_of,
    spoken_plan,
)

WAIT = 5.0  # seconds any test waits for a worker thread before failing


def until(condition, timeout=WAIT):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.005)
    return False


class Steps:
    """The request path's stand-in: records each step and returns its scripted outcome."""

    def __init__(self, outcomes=None, gate=None):
        self.ran: list[tuple[int, str]] = []
        self.outcomes = outcomes or {}
        self.gate = gate or {}  # step -> threading.Event it waits on before finishing
        self.threads: set[str] = set()

    def __call__(self, session, step, task):
        self.threads.add(threading.current_thread().name)
        if step in self.gate:
            assert self.gate[step].wait(WAIT)
        self.ran.append((task.id, step))
        return SimpleNamespace(status=self.outcomes.get(step, "executed"))


def make(steps=None, *heard, frames=(), workers=2, clock=time.monotonic, **kw):
    speaker = FakeSpeaker()
    speech = SpeechQueue(speaker, background=False, echo_tail_s=0.0)
    box = QuestionBox(speech.say_and_wait)
    steps = steps or Steps()
    sessions: list = []

    def open_session():
        sessions.append(threading.current_thread().name)
        return contextlib.nullcontext(object())

    runner = TaskRunner(
        open_session, steps, say=speech.say, split=lambda s, w: list(multitask.split(w).steps),
        ask_yes_no=box.ask_yes_no, workers=workers,
    ).start()  # fmt: skip
    assert runner.ready.wait(WAIT)
    chat = Conversation(frames, wake=FakeWake(), transcriber=FakeTranscriber(*heard),
                        speech=speech, runner=runner, box=box, clock=clock, **kw)  # fmt: skip
    return chat, runner, steps, speaker, sessions


def wake():
    return [frame(marker=WAKE)]


# ------------------------------------------------------------------ control phrases
@pytest.mark.parametrize(
    ("text", "control"),
    [("Wait.", "pause"), ("hold on", "pause"), ("wait, all of it", None),
     ("pause everything", "pause"),
     ("continue", "resume"), ("Carry on please", "resume"), ("cancel that", "cancel"),
     ("never mind", "cancel"), ("stop", "cancel"), ("what are you doing?", "status"),
     ("go to sleep", "sleep"), ("Okay, that's all.", "sleep"),
     ("thanks vesper, stop listening", "sleep"),
     ("wait for the download and open excel", None), ("stop the music in spotify", None),
     ("open excel", None), ("give me a briefing", "briefing"), ("what's the briefing", "briefing"),
     ("any updates", "briefing"), ("catch me up", "briefing"), ("what did i miss", "briefing"),
     ("brief me", "briefing")],
)  # fmt: skip
def test_control_phrases_are_whole_utterances(text, control):
    assert control_of(text) == control


# ------------------------------------------------------------------ wake once, keep listening
def test_one_wake_word_then_request_after_request():
    frames = [*wake(), *said(*speech_(5)), *said(*speech_(5))]
    chat, runner, steps, speaker, _ = make(
        None, ("Hey Vesper.", 0.9), ("open excel and select a blank workbook", 0.9),
        ("open notepad", 0.9), frames=frames,
    )  # fmt: skip
    chat.run()
    assert runner.wait_idle(WAIT)
    by_task: dict[int, list[str]] = {}
    for task_id, step in steps.ran:
        by_task.setdefault(task_id, []).append(step)
    assert by_task == {1: ["open excel", "select a blank workbook"], 2: ["open notepad"]}
    assert speaker.said[0] == "Yes?"
    assert "2 steps: open excel, then select a blank workbook." in speaker.said
    assert "Done: select a blank workbook." in speaker.said


def test_no_wake_word_nothing_is_heard():
    chat, runner, steps, _, _ = make(None, ("open excel", 0.9), frames=said(*speech_(5)))
    chat.run()
    assert chat.handled == 0 and steps.ran == []


def test_the_wake_word_at_the_start_of_an_utterance_is_dropped():
    chat, runner, steps, _, _ = make(None, ("Hey Vesper.", 0.9), ("Hey Vesper, open notepad", 0.9),
                                     frames=[*wake(), *said(*speech_(5))])  # fmt: skip
    chat.run()
    assert runner.wait_idle(WAIT) and steps.ran == [(1, "open notepad")]


def test_each_worker_has_its_own_session_and_tasks_run_in_parallel():
    first_started = threading.Event()
    release = threading.Event()

    class Slow(Steps):
        def __call__(self, session, step, task):
            if step == "open excel":
                first_started.set()
                assert release.wait(WAIT)
            return super().__call__(session, step, task)

    steps = Slow()
    chat, runner, _, _, sessions = make(steps)
    assert len(sessions) == 2 and len(set(sessions)) == 2
    runner.submit("open excel")
    assert first_started.wait(WAIT)
    runner.submit("open notepad")  # the second runs while the first is still working
    assert until(lambda: (2, "open notepad") in steps.ran)
    assert (1, "open excel") not in steps.ran
    release.set()
    assert runner.wait_idle(WAIT) and len(steps.threads) == 2


def test_a_worker_that_cannot_open_its_session_is_reported():
    def broken():
        raise RuntimeError("store locked")

    runner = TaskRunner(broken, Steps(), say=lambda s: None, split=lambda s, w: [w],
                        workers=1).start()  # fmt: skip
    assert runner.ready.wait(WAIT)
    assert runner.errors == ["worker 0: RuntimeError: store locked"]


# ------------------------------------------------------------------ hold, continue, cancel
def held_at_step_one():
    release = threading.Event()
    steps = Steps(gate={"open excel": release})
    chat, runner, _, speaker, _ = make(steps)
    chat.awake = True
    task = runner.submit("open excel and then select a blank workbook")
    assert until(lambda: task.state == "running" and task.steps)
    return chat, runner, steps, speaker, task, release


def test_wait_holds_after_the_current_step_and_continue_releases_it():
    chat, runner, steps, speaker, task, release = held_at_step_one()
    chat.handle("wait")
    assert "Holding 'open excel and then select a blank workbook'" in speaker.said[-1]
    release.set()
    assert until(lambda: task.state == "paused")
    assert steps.ran == [(1, "open excel")]  # the step in flight finished; the next waits
    chat.handle("what are you doing")
    assert "(on hold)" in speaker.said[-1]
    chat.handle("continue")
    assert runner.wait_idle(WAIT)
    assert steps.ran == [(1, "open excel"), (1, "select a blank workbook")]
    assert task.state == "done"


def test_briefing_says_the_front_doors_briefing():
    """The dispatch itself; tests/test_morning.py covers what the day's briefing says."""
    chat, _, _, speaker, _ = make(briefing=lambda: "Good morning. Your calendar is clear today.")
    chat.handle("give me a briefing")
    assert speaker.said == ["Good morning. Your calendar is clear today."]


def test_a_rating_is_kept_by_the_front_door_never_run_as_a_task():
    """2026-10-18 (core/feedback.py): "good answer", "that was wrong" said whole are ratings."""
    rated = []

    def rate(verdict):
        rated.append(verdict)
        return f"Noted: {'good' if verdict > 0 else 'bad'}."

    chat, runner, steps, speaker, _ = make(rate=rate)
    chat.handle("good answer")
    chat.handle("that was wrong")
    assert rated == [1, -1] and steps.ran == [] and not runner.active()
    assert speaker.said == ["Noted: good.", "Noted: bad."]


def test_an_acknowledgement_or_a_correction_is_never_a_rating():
    rated = []
    chat, runner, steps, speaker, _ = make(rate=lambda verdict: rated.append(verdict) or "")
    chat.handle("great")  # an acknowledgement: nothing at all
    chat.handle("that was wrong, the meeting is at five")  # a correction: a task, as before
    assert runner.wait_idle(WAIT)
    # W12: the spoken "five" is written as the time readers take it
    assert rated == [] and steps.ran == [(1, "that was wrong, the meeting is at 5")]


def test_a_rating_waits_until_nothing_is_running():
    """Said mid-task, the newest row is the request before: never pinned on the wrong answer."""
    release = threading.Event()
    rated = []
    steps = Steps(gate={"open excel": release})
    chat, runner, _, speaker, _ = make(steps, rate=lambda verdict: rated.append(verdict) or "")
    task = runner.submit("open excel")
    assert until(lambda: task.state == "running")
    chat.handle("thumbs up")
    assert rated == [] and speaker.said[-1] == "I'm still working: rate it again when it's done."
    release.set()
    assert runner.wait_idle(WAIT)
    chat.handle("thumbs up")
    assert rated == [1]


def test_without_a_front_door_a_rating_is_said_not_kept():
    chat, _, steps, speaker, _ = make()
    chat.handle("bad answer")
    assert steps.ran == [] and speaker.said[-1].startswith("Ratings aren't kept here")


def test_briefing_without_a_front_door_gives_the_day_and_marks_it_given():
    """With no front door's own (no trace writer), the day is read the same way (2026-10-16:
    the day ahead, no longer only the counts of `vesper briefing`)."""
    from vesper.cli import briefing as briefing_cli

    assert briefing_cli.last_briefing() is None
    chat, _, _, speaker, _ = make()
    chat.handle("brief me")
    (said,) = speaker.said
    assert said.startswith("Good ") and "couldn't check your calendar or mail" in said
    assert briefing_cli.last_briefing() is not None


def test_cancel_drops_the_rest_of_the_task():
    chat, runner, steps, speaker, task, release = held_at_step_one()
    chat.handle("cancel that")
    release.set()
    assert runner.wait_idle(WAIT)
    assert steps.ran == [(1, "open excel")] and task.state == "cancelled"
    assert any(line.startswith("Cancelled; 1 step(s) not done") for line in speaker.said)


def test_nothing_to_hold_is_said():
    chat, runner, _, speaker, _ = make()
    chat.handle("wait")
    chat.handle("continue")
    chat.handle("cancel")
    chat.handle("what are you doing")
    assert speaker.said == ["Nothing is running to hold.", "Nothing is on hold.",
                            "Nothing is running to cancel.",
                            "Nothing is running. What would you like?"]  # fmt: skip


def test_a_step_that_does_not_succeed_stops_its_task():
    steps = Steps(outcomes={"open excel": "failed"})
    chat, runner, _, speaker, _ = make(steps)
    runner.submit("open excel and select a blank workbook")
    assert runner.wait_idle(WAIT)
    assert steps.ran == [(1, "open excel")]
    assert "I stopped there; 1 later step(s) were not done." in speaker.said


def test_go_to_sleep_stops_listening_but_not_the_work():
    chat, runner, steps, speaker, _ = make()
    chat.awake = True
    chat.handle("go to sleep")
    assert chat.awake is False and speaker.said[-1].startswith("Okay.")


# ------------------------------------------------------------------ questions
def test_the_next_thing_said_answers_a_tasks_question_not_a_new_task():
    answers: list[bool] = []

    class Asks(Steps):
        def __call__(self, session, step, task):
            answers.append(box.ask_yes_no("Go ahead?"))
            return super().__call__(session, step, task)

    steps = Asks()
    chat, runner, _, speaker, _ = make(steps)
    box = chat.box
    runner.submit("click save")
    assert until(lambda: box.waiting)
    chat.handle("yes")
    assert runner.wait_idle(WAIT)
    assert answers == [True] and len(runner.tasks) == 1


def test_a_shaky_transcription_is_read_back_and_a_no_does_nothing():
    steps = Steps()
    chat, runner, _, speaker, _ = make(steps)
    chat.awake = True
    chat.handle("open the cell", confidence=0.3)
    assert until(lambda: chat.box.waiting)
    assert speaker.said[-1] == "I heard: open the cell. Is that right?"
    chat.handle("no")
    assert runner.wait_idle(WAIT) and steps.ran == []
    assert "Okay, I won't do that." in speaker.said


def test_a_question_asked_while_asleep_is_listened_for_without_the_wake_word():
    chat, runner, _, speaker, _ = make(None, ("yes", 0.9), frames=said(*speech_(5)))
    heard: list = []
    asker = threading.Thread(target=lambda: heard.append(chat.box.ask_yes_no("Go ahead?")))
    asker.start()
    assert until(lambda: chat.box.waiting)
    chat.run()
    asker.join(WAIT)
    assert heard == [True] and chat.awake


def test_the_confirmer_never_answers_what_always_asks():
    box = QuestionBox(lambda line: None)
    gate = SimpleNamespace(always=True, reasons=(), capability="fs.delete", acts=(), opens=())
    assert ConversationConfirm(box, "delete it")(gate) is None


def test_the_spoken_question_names_what_will_be_pressed_and_that_it_cannot_be_undone():
    gate = SimpleNamespace(always=False, capability="ui.click", reversible=False, opens=(),
                           acts=("click 'Save' (button) in Excel (Book1 - Excel)",),
                           reasons=("ui.click is set to ask first",))  # fmt: skip
    assert spoken_plan(gate) == ("click 'Save' (button) in Excel (Book1 - Excel). "
                                 "It cannot be undone.")  # fmt: skip
    plain = SimpleNamespace(always=False, capability="web.fetch_clean", reversible=True, opens=(),
                            acts=(), reasons=("it reaches the internet",))  # fmt: skip
    assert (
        spoken_plan(plain) == "that runs web fetch clean; it asks first: it reaches the internet."
    )


# ------------------------------------------------------------------ sleep, mute
def test_two_quiet_minutes_put_it_back_to_sleep():
    now = [0.0]

    def clock():
        now[0] += 30.0  # every look at the clock is half a minute later
        return now[0]

    frames = [*wake(), *silence(200), *said(*speech_(5))]
    chat, runner, _, speaker, _ = make(None, ("Hey Vesper.", 0.9), ("open excel", 0.9),
                                       clock=clock, frames=frames)  # fmt: skip
    chat.run()
    assert "I'll go quiet. Say hey vesper when you need me." in speaker.said
    assert chat.handled == 0  # asleep again: the request without the wake word was not heard


def test_what_the_microphone_hears_while_vesper_speaks_is_dropped():
    muted = [True, True, False, False]
    frames = talk._Frames([frame(1), frame(2), frame(3), frame(4)], lambda: muted.pop(0))
    assert [int(f[0]) for f in frames] == [3, 4]
    assert frames.ended


def test_the_speech_queue_speaks_in_order_on_one_thread():
    speaker = FakeSpeaker()
    speech = SpeechQueue(speaker, echo_tail_s=0.0)
    done = [speech.say(f"line {n}") for n in range(3)]
    assert all(event.wait(WAIT) for event in done)
    speech.close()
    assert speaker.said == ["line 0", "line 1", "line 2"]


# ------------------------------------------------------------------ interrupt (2026-10-03)
def test_interrupt_drops_what_is_queued_but_not_the_line_already_speaking():
    said: list[str] = []
    started = threading.Event()
    release = threading.Event()

    def blocking_say(text):
        if text == "first":
            started.set()
            assert release.wait(WAIT)
        said.append(text)

    speech = SpeechQueue(SimpleNamespace(say=blocking_say), echo_tail_s=0.0)
    events = [speech.say("first"), speech.say("second"), speech.say("third")]
    assert started.wait(WAIT)  # "first" is now in progress, on the background thread
    dropped = speech.interrupt()
    release.set()
    assert events[0].wait(WAIT)  # the one in progress still finishes
    assert dropped == 2
    assert events[1].is_set() and events[2].is_set()  # never left waiting on a dropped line
    speech.close()
    assert said == ["first"]  # "second" and "third" were never spoken


def test_interrupt_with_nothing_queued_drops_nothing():
    speech = SpeechQueue(FakeSpeaker(), echo_tail_s=0.0)
    assert speech.interrupt() == 0
    speech.close()


def test_interrupt_after_close_does_not_lose_the_close_sentinel():
    speech = SpeechQueue(FakeSpeaker(), echo_tail_s=0.0)
    speech.close()
    assert speech.interrupt() == 0  # the sentinel is put back, not swallowed
    assert not speech._thread.is_alive()


def test_going_to_sleep_clears_whatever_is_still_queued():
    calls: list[bool] = []
    chat, _, _, speaker, _ = make()
    chat.speech.interrupt = lambda: calls.append(True)
    chat.handle("go to sleep")
    assert calls == [True]


def test_cancelling_clears_whatever_is_still_queued():
    calls: list[bool] = []
    chat, runner, steps, speaker, task, release = held_at_step_one()
    chat.speech.interrupt = lambda: calls.append(True)
    chat.handle("cancel")
    assert calls == [True]


def test_task_describes_its_current_step():
    task = Task(1, "open excel and select a blank workbook", steps=["open excel", "select"],
                index=1, state="running")  # fmt: skip
    assert task.describe() == "select (step 2 of 2)"


# ------------------------------------------------------------------ easier wake word
def test_gain_raises_a_quiet_voice_but_never_silence():
    gain = voice.Gain()
    quiet = frame(500)
    for _ in range(60):
        louder = gain.apply(quiet)
    assert voice.rms(louder) == pytest.approx(500 * voice.MAX_GAIN, rel=0.02)
    assert gain.apply(frame(0)).max() == 0
    loud = frame(4000)
    assert voice.rms(voice.Gain().apply(loud)) == pytest.approx(4000, rel=0.01)


def test_gain_never_clips_past_int16():
    gain = voice.Gain()
    for _ in range(60):
        gain.apply(frame(300))
    out = gain.apply(frame(30000))
    assert out.dtype == np.int16 and int(np.abs(out.astype(np.int32)).max()) <= 32767


@pytest.mark.parametrize(
    ("score", "previous", "fires"),
    [(0.4, 0.0, True), (0.39, 0.0, False), (0.31, 0.31, True), (0.31, 0.2, False)],
)
def test_a_soft_wake_word_near_the_threshold_twice_counts(score, previous, fires):
    assert voice.triggered(score, previous, 0.4) is fires


def test_wake_peaks_one_per_burst():
    scores = [0.0, 0.3, 0.6, 0.2, 0.5, 0.0, 0.0, 0.0, 0.0, 0.0, 0.7, 0.0]
    assert voice.wake_peaks(scores, floor=0.25) == [0.6, 0.7]


@pytest.mark.parametrize(
    ("noise", "peaks", "value"),
    [(0.05, [0.55, 0.8], 0.25), (0.0, [0.2], 0.15), (0.3, [0.9, 0.95], 0.54),
     (0.5, [0.45], 0.405), (0.1, [], voice.WAKE_THRESHOLD)],
)  # fmt: skip
def test_the_threshold_sits_between_the_room_and_the_softest_wake_word(noise, peaks, value):
    assert voice.recommend_threshold(noise, peaks)[0] == pytest.approx(value)


def test_speech_starts_where_a_quiet_microphone_actually_reaches():
    assert voice.recommend_silence(40.0, 900.0)[0] == 80.0
    assert voice.recommend_silence(400.0, 2000.0)[0] == voice.SILENCE_RMS  # never above default
    assert voice.recommend_silence(200.0, 300.0)[0] == 150.0  # never above half the speech
    assert voice.recommend_silence(5.0, 0.0)[0] == 60.0


def test_tune_saves_what_it_measured_and_the_listener_uses_it():
    settings, lines = voice.tune_settings(
        quiet_scores=[0.01, 0.04, 0.02], quiet_rms=[50.0] * 10,
        spoken_scores=[0.0, 0.5, 0.6, 0.0, 0.0, 0.0, 0.0, 0.7, 0.0],
        spoken_rms=[50.0, 600.0, 700.0, 50.0, 800.0],
    )  # fmt: skip
    assert settings["wake_peaks"] == [0.6, 0.7]
    assert settings["wake_threshold"] == pytest.approx(0.04 + 0.4 * (0.6 - 0.04), abs=1e-3)
    assert settings["silence_rms"] == 100
    voice.save_settings(settings)
    assert voice.tuned_threshold() == settings["wake_threshold"]
    assert voice.tuned_silence() == 100.0
    assert any("heard 2 wake word(s)" in line for line in lines)


def test_tune_without_a_wake_word_keeps_the_threshold():
    settings, lines = voice.tune_settings([0.02], [50.0], [0.0, 0.01], [50.0, 60.0])
    assert "wake_threshold" not in settings and "unchanged" in lines[-1]
    assert voice.tuned_threshold() == voice.WAKE_THRESHOLD  # nothing saved by the test


def test_settings_out_of_range_are_ignored():
    voice.save_settings({"wake_threshold": 3, "silence_rms": "loud"})
    assert voice.tuned_threshold() == voice.WAKE_THRESHOLD
    assert voice.tuned_silence() == voice.SILENCE_RMS


def test_a_quiet_voice_is_heard_once_the_speech_level_is_tuned():
    quiet = [frame(200) for _ in range(5)] + silence(12)
    assert voice.utterance(iter(quiet)) is None  # under the fixed level: never heard
    assert voice.utterance(iter(quiet), silence_rms=100) is not None


# ------------------------------------------------------------------ the indicator
def test_the_indicator_says_what_vesper_is_doing():
    running = Task(1, "open excel and select a blank workbook", steps=["open excel", "select"],
                   state="running")  # fmt: skip
    held = Task(2, "open notepad", state="paused")
    assert label("sleeping") == (COLOURS["sleeping"], "vesper  ·  Say 'hey vesper'")
    assert label("listening", app="Excel (Book1)") == (
        COLOURS["listening"], "vesper  ·  Listening  ·  Excel (Book1)")  # fmt: skip
    colour, text = label("listening", [running, held])
    assert colour == COLOURS["working"]
    assert text == "vesper  ·  Working: open excel (step 1 of 2)  (+1 more)"
    assert label("listening", [held])[0] == COLOURS["paused"]
    assert label("sleeping", [running])[0] == COLOURS["working"]  # asleep, still working


# ------------------------------------------------------------------ confirming (2026-10-03)
def test_the_plan_is_shown_and_then_truncated_if_long():
    colour, text = label("confirming", detail="click the Blank workbook tile")
    assert colour == COLOURS["confirming"]
    assert text == "vesper  ·  Confirm: click the Blank workbook tile"
    long_plan = "x" * 150
    _, long_text = label("confirming", detail=long_plan)
    assert long_text == "vesper  ·  Confirm: " + "x" * 89 + "…"


def test_confirming_with_no_detail_falls_through_to_the_task_view():
    running = Task(1, "open excel", steps=["open excel"], state="running")
    assert label("confirming", [running], detail="")[0] == COLOURS["working"]


def test_a_task_update_clears_a_pending_confirmation():
    from vesper.cli.indicator import Indicator

    indicator = Indicator.__new__(Indicator)  # built without Tk: _set alone is under test
    indicator.state, indicator.tasks, indicator.app, indicator.detail = "sleeping", [], "", ""
    indicator._redraw = lambda: None
    indicator._set(state="confirming", detail="click something")
    assert indicator.state == "confirming" and indicator.detail == "click something"
    indicator._set(tasks=[])
    assert indicator.detail == ""  # the next task update clears the stale plan text


def test_the_pill_shows_the_plan_it_was_given():
    """``_redraw`` once dropped the plan (2026-10-08, found while building vesper ui's pill): the
    pill never turned red nor said "Confirm: ..." before "Go ahead?". The window, not ``label``."""
    from types import SimpleNamespace

    from vesper.cli.indicator import Indicator

    shown = {}
    indicator = Indicator.__new__(Indicator)  # without Tk: the label widget and root are fakes
    indicator.tasks, indicator.app = [], ""
    indicator.text = SimpleNamespace(configure=lambda **kw: shown.update(kw))
    indicator.root = SimpleNamespace(update_idletasks=lambda: None)
    indicator._place = lambda: None
    indicator.state, indicator.detail = "confirming", "click the Blank workbook tile"
    indicator._redraw()
    assert shown["bg"] == COLOURS["confirming"]
    assert shown["text"] == "vesper  ·  Confirm: click the Blank workbook tile"


# ------------------------------------------------------------------ waking on a short phrase
@pytest.mark.parametrize(
    ("heard", "rest"),
    [("Vesper.", ""), ("Hey Vesper, what time is it?", "what time is it"),
     ("vespa open excel", "open excel"), ("Okay Vesper", ""),
     ("Vespers. Select a blank workbook.", "Select a blank workbook"),
     ("whisper to me", None), ("The best for one time is it.", None),
     ("open excel vesper", None), ("", None)],
)  # fmt: skip
def test_the_wake_word_opens_a_phrase_or_it_was_not_for_vesper(heard, rest):
    assert voice.after_wake_word(heard) == rest


def test_vesper_and_a_request_in_one_breath_runs_it_without_waiting_for_yes():
    # Checked without vesper's vocabulary first, then heard with it for the request's words.
    chat, runner, steps, speaker, _ = make(None, ("Vesper, open notepad", 0.9),
                                           ("Vesper, open Notepad", 0.9),
                                           frames=said(*speech_(8)))  # fmt: skip
    chat.run()
    assert runner.wait_idle(WAIT) and steps.ran == [(1, "open Notepad")]
    assert "Yes?" not in speaker.said and chat.awake
    assert chat.transcriber.prompts == [False, True]


def test_the_word_vesper_alone_wakes_it():
    chat, runner, steps, speaker, _ = make(None, ("Vesper.", 0.9), frames=said(*speech_(5)))
    chat.run()
    assert speaker.said == ["Yes?"] and chat.awake and steps.ran == []
    assert chat.transcriber.prompts == [False]  # the check heard it all: nothing more to hear


def test_talk_not_for_vesper_is_dropped():
    chat, runner, steps, speaker, _ = make(None, ("the weather is nice today", 0.9),
                                           frames=said(*speech_(8)))  # fmt: skip
    chat.run()
    assert chat.handled == 0 and speaker.said == [] and not chat.awake


@pytest.mark.parametrize("heard", ["Whisper.", "Best for.", "Jasper.", "vessel"])
def test_a_near_miss_heard_without_the_vocabulary_wakes_nothing(heard):
    """2026-10-16: with vesper's vocabulary as Whisper's prompt, these were heard as "Vesper"
    (15 of 36 synthetic near-misses); the check hears them without it, as they were said."""
    chat, runner, steps, speaker, _ = make(None, (heard, 0.8), frames=said(*speech_(5)))
    chat.run()
    assert not chat.awake and speaker.said == [] and chat.transcriber.prompts == [False]


def test_long_talk_is_checked_only_at_its_start_and_dropped_unless_it_opens_with_vesper():
    transcriber = FakeTranscriber(("the weather is nice today and the", 0.9))
    chat, runner, steps, speaker, _ = make(None, frames=said(*speech_(60)))
    chat.transcriber = transcriber
    chat.run()
    assert transcriber.prompts == [False] and not chat.awake  # 4.8 s: only its start was heard
    assert transcriber.audio[0][1] == talk.HEAD_MS * 16  # 2 s at 16 kHz, never the whole phrase


def test_vesper_and_a_long_request_in_one_breath_is_heard():
    """It used to be dropped unseen: only phrases up to 3.5 s were checked for "vesper"."""
    request = "Vesper, find me a research paper about vision transformers and summarise it"
    chat, runner, steps, speaker, _ = make(None, ("Vesper, find me a research", 0.9),
                                           (request, 0.9), frames=said(*speech_(60)))  # fmt: skip
    chat.run()
    assert runner.wait_idle(WAIT) and chat.awake
    assert steps.ran and steps.ran[0][1].startswith("find me a research paper")
    assert chat.transcriber.prompts == [False, True]


class HalfSure(FakeWake):
    """The "hey vesper" model's median score for "hey there" at a quiet level (0.52, measured):
    over the owner's threshold."""

    threshold = 0.4

    def score(self, block):
        return 0.5 if block[0] == WAKE else 0.0


def test_the_model_firing_unsure_wakes_only_when_the_words_open_with_vesper():
    frames = said(frame(LOUD, marker=WAKE), *speech_(5))
    chat, runner, steps, speaker, _ = make(None, ("Hey there.", 0.9), frames=frames)
    chat.wake, chat.threshold = HalfSure(), HalfSure.threshold
    chat.run()
    assert not chat.awake and speaker.said == []  # "hey there" no longer wakes it
    frames = said(frame(LOUD, marker=WAKE), *speech_(5))
    chat, runner, steps, speaker, _ = make(None, ("Hey Vesper.", 0.9), frames=frames)
    chat.wake, chat.threshold = HalfSure(), HalfSure.threshold
    chat.run()
    assert chat.awake and speaker.said == ["Yes?"]


def test_words_said_right_after_the_wake_word_are_not_lost_to_yes():
    """2026-10-16: "vesper ... open notepad" with a breath between. The request was recorded
    while the wake word was being checked; vesper's "Yes?" then muted the microphone, and blocks
    are dropped by when they are read, so the request was lost. They are kept now."""

    class AfterYes(SpeechQueue):
        def busy(self):
            return bool(self.said)  # from "Yes?" on, vesper's own voice is in the room

    class Recorded:
        """A microphone whose blocks were all recorded before any was read."""

        def __init__(self, blocks):
            self.blocks = list(blocks)

        def __iter__(self):
            while self.blocks:
                yield self.blocks.pop(0)

        def backlog(self):
            taken, self.blocks = self.blocks, []
            return taken

    speaker = FakeSpeaker()
    speech = AfterYes(speaker, background=False, echo_tail_s=0.0)
    box = QuestionBox(speech.say_and_wait)
    steps = Steps()
    runner = TaskRunner(lambda: contextlib.nullcontext(object()), steps, say=speech.say,
                        split=lambda s, w: list(multitask.split(w).steps),
                        ask_yes_no=box.ask_yes_no, workers=1).start()  # fmt: skip
    assert runner.ready.wait(WAIT)
    mic = Recorded([*said(*speech_(5)), *said(*speech_(8))])
    heard = FakeTranscriber(("Vesper.", 0.9), ("open notepad", 0.9))
    chat = Conversation(mic, wake=FakeWake(), speech=speech, runner=runner, box=box,
                        transcriber=heard)  # fmt: skip
    chat.run()
    assert speaker.said[0] == "Yes?"
    assert runner.wait_idle(WAIT) and steps.ran == [(1, "open notepad")]


def test_even_a_confident_wake_word_model_is_checked():
    """'hey there' scored up to 0.985 on the "hey vesper" model (synthetic, measured), above
    the lowest real "hey vesper" (0.819): the model's score alone never wakes vesper."""
    frames = said(frame(LOUD, marker=WAKE), *speech_(5))
    chat, runner, steps, speaker, _ = make(None, ("Hey there.", 0.9), frames=frames)
    chat.run()  # FakeWake scores 0.9
    assert not chat.awake and speaker.said == [] and chat.transcriber.prompts == [False]


def test_spotting_off_wakes_only_on_the_wake_word_model():
    chat, runner, steps, speaker, _ = make(None, ("Vesper.", 0.9), frames=said(*speech_(5)),
                                           spotting=False)  # fmt: skip
    chat.run()
    assert not chat.awake and speaker.said == []


def test_the_wake_word_model_and_a_request_after_it_in_one_phrase():
    frames = said(frame(LOUD, marker=WAKE), *speech_(8))
    heard = ("Hey Vesper, open notepad", 0.9)  # the check, then the request's words
    chat, runner, steps, speaker, _ = make(None, heard, heard, frames=frames)
    chat.run()
    assert runner.wait_idle(WAIT) and steps.ran == [(1, "open notepad")]


@pytest.mark.parametrize("text", ["okay", "Okay.", "thanks", "thank you vesper", "got it", "cool"])
def test_an_acknowledgement_starts_nothing_and_says_nothing(text):
    chat, runner, steps, speaker, _ = make()
    chat.awake = True
    chat.handle(text)
    assert runner.tasks == [] and speaker.said == []


def test_an_acknowledgement_still_answers_a_waiting_question():
    chat, runner, steps, speaker, _ = make()
    answers: list = []
    asker = threading.Thread(target=lambda: answers.append(chat.box.ask_yes_no("Go ahead?")))
    asker.start()
    assert until(lambda: chat.box.waiting)
    chat.handle("okay")
    asker.join(WAIT)
    assert answers == [True] and runner.tasks == []


def test_whispers_stock_phrases_for_silence_are_dropped_when_unsure():
    from vesper.core.speech import without_hallucination

    assert without_hallucination("Thank you.", 0.3) == ""
    assert without_hallucination("Thank you.", 0.9) == "Thank you."  # said clearly: kept
    assert without_hallucination("open excel", 0.2) == "open excel"


# ------------------------------------------------------------------ the orb (2026-10-19)
# Decision 15, with the owner's yes for vesper voice's pill: the words become the orb's capsule.
def test_the_orb_says_what_the_pill_says():
    from vesper.cli.indicator import orb_state

    running = Task(1, "open excel", steps=["open excel"], state="running")
    held = Task(2, "make a deck", steps=["make a deck"], state="paused")
    assert orb_state("sleeping") == "standby"  # waiting for "hey vesper"
    assert orb_state("listening") == "listening"
    assert orb_state("listening", [running]) == "working"
    assert orb_state("listening", [held]) == "failed"  # on hold: amber and still
    assert orb_state("confirming", [running], detail="click the Blank workbook tile") == "question"


def test_the_orb_draws_ten_frames_a_second_and_breathes_slower_while_waiting():
    """Decision 15's corner budget (2% of a core while it moves): 15 frames a second measured
    about 2.8% on battery, 10 about 2; waiting for "vesper" may last hours: 5."""
    from vesper.cli.indicator import ORB_FRAME_MS, frame_ms

    assert ORB_FRAME_MS == 100 and frame_ms("working") == frame_ms("question") == 100
    assert frame_ms("standby") == 200


def test_the_capsule_shows_while_a_question_waits_and_the_orb_takes_the_state():
    from types import SimpleNamespace

    from vesper.cli.indicator import Indicator

    shown, placed = {}, []
    indicator = Indicator.__new__(Indicator)  # without Tk: the window parts are fakes
    indicator.tasks, indicator.app = [], ""
    indicator.text = SimpleNamespace(configure=lambda **kw: shown.update(kw))
    indicator.root = SimpleNamespace(update_idletasks=lambda: None, after=lambda *a: None)
    indicator._place = lambda: placed.append(indicator._capsule_shown)
    indicator.orb = SimpleNamespace(state="standby")
    indicator.orb.set = lambda state: setattr(indicator.orb, "state", state)
    indicator._hovering, indicator._shown_until = False, 0.0
    indicator._capsule_shown, indicator._animating = False, True  # no timer in a test
    indicator.state, indicator.detail = "confirming", "click the Blank workbook tile"
    indicator._redraw()
    assert indicator.orb.state == "question" and indicator._capsule_shown and placed
    assert shown["text"] == "vesper  ·  Confirm: click the Blank workbook tile"  # the words too
    indicator.state, indicator.detail = "sleeping", ""
    indicator._shown_until = 0.0
    indicator._redraw()
    assert indicator.orb.state == "standby"


def test_vesper_voices_microphone_hands_the_orb_its_level():
    import numpy as np

    from vesper.api.voice import level_of
    from vesper.cli import voice as voice_cli

    microphone = voice_cli.Microphone.__new__(voice_cli.Microphone)  # no sound device
    microphone.echo, microphone._blocks = None, queue.Queue()
    microphone.on_level = microphone.level_of = None
    microphone._arrived(np.zeros((1280, 1), np.int16), 1280, None, None)  # no orb: nothing to do
    levels = []
    microphone.on_level, microphone.level_of = levels.append, level_of
    loud = (np.sin(np.arange(1280) * 0.086) * 16_000).astype(np.int16)[:, None]
    microphone._arrived(loud, 1280, None, None)
    microphone._arrived(np.zeros((1280, 1), np.int16), 1280, None, None)
    assert levels == [1.0, 0.0] and microphone._blocks.qsize() == 3  # every block still heard
