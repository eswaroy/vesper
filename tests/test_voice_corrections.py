"""W12: a correction binds to one request, through the real conversation and task runner."""

import contextlib
import threading
import time
from types import SimpleNamespace

import pytest

from vesper.core import conversation as talk
from vesper.core import speech, voiceturns


class _Voice:
    def __init__(self):
        self.lines = []

    def say(self, line):
        self.lines.append(line)


@pytest.fixture
def room():
    """A real Conversation, TaskRunner, QuestionBox and SpeechQueue; steps a scripted stand-in."""
    voice = _Voice()
    speaking = talk.SpeechQueue(voice, background=False)
    box = talk.QuestionBox(speaking.say_and_wait)
    ran, gates = [], []
    behaviours = {}

    def run_step(session, step, task):
        for match, behaviour in behaviours.items():
            if match in step:
                return behaviour(step, task)
        gates.append(step)
        if box.ask_yes_no(f"{step}. Go ahead?"):
            ran.append(step)
            return SimpleNamespace(status="executed", execution=None, reply=None, gate=None)
        return SimpleNamespace(status="declined", execution=None, reply=None, reason="no",
                               gate=SimpleNamespace(always=False))  # fmt: skip

    runner = talk.TaskRunner(
        lambda: contextlib.nullcontext(None), run_step, say=speaking.say,
        split=lambda session, words: [words], ask_yes_no=box.ask_yes_no, workers=2,
    ).start()  # fmt: skip
    chat = talk.Conversation([], wake=SimpleNamespace(threshold=0.5), transcriber=None,
                             speech=speaking, runner=runner, box=box)  # fmt: skip
    yield SimpleNamespace(chat=chat, runner=runner, box=box, ran=ran, gates=gates, voice=voice,
                          behaviours=behaviours, speaking=speaking)  # fmt: skip
    runner.stop(timeout=1.0)


def _until(condition, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.005)
    return False


def _said(room, words):
    return any(words in line for line in room.voice.lines)


def test_a_correction_at_the_question_runs_the_new_words_through_the_gate_again(room):
    room.chat.handle("remind me tomorrow at 8am to call the bank")
    assert _until(lambda: room.box.waiting)
    room.chat.handle("make that 9am")
    assert _until(lambda: len(room.gates) == 2 and room.box.waiting)
    assert room.gates[1] == "remind me tomorrow at 9am to call the bank"
    assert room.ran == []  # the correction confirmed nothing
    room.chat.handle("yes")
    assert _until(lambda: room.ran == ["remind me tomorrow at 9am to call the bank"])
    assert _said(room, "Changing that to")


def test_a_correction_that_does_not_fit_ends_as_a_no_and_says_why(room):
    room.chat.handle("open excel")
    assert _until(lambda: room.box.waiting)
    room.chat.handle("make that tomorrow at 9am")
    assert _until(lambda: not room.runner.active())
    assert room.ran == [] and len(room.gates) == 1
    assert _said(room, "no time to change")


def test_a_read_back_takes_a_correction_too(room):
    room.chat.handle("remind me tomorrow at 8am to pay", 0.2)
    assert _until(lambda: room.box.waiting)
    assert _said(room, "I heard:")
    room.chat.handle("no, sunday")
    assert _until(lambda: room.gates == ["remind me on sunday at 8am to pay"] or
                  room.gates == ["remind me sunday at 8am to pay"])  # fmt: skip


def test_it_never_changes_another_running_task(room):
    """Two tasks: one running, one asking. The correction belongs to the one asking, by thread."""
    release = threading.Event()
    other_saw = []

    def long_running(step, task):
        other_saw.append(step)
        release.wait(5)
        other_saw.append(task.current())
        return SimpleNamespace(status="executed", execution=None, reply=None, gate=None)

    room.behaviours["summarise the long report"] = long_running
    room.chat.handle("summarise the long report by tomorrow at 8am")
    assert _until(lambda: other_saw)
    room.chat.handle("remind me tomorrow at 8am to call")
    assert _until(lambda: room.box.waiting)
    room.chat.handle("make that 9am")
    assert _until(lambda: room.box.waiting and len(room.gates) == 2)
    assert room.gates[1] == "remind me tomorrow at 9am to call"
    release.set()
    room.chat.handle("no")
    assert _until(lambda: not room.runner.active())
    assert other_saw == ["summarise the long report by tomorrow at 8am"] * 2


def test_with_only_a_running_task_it_says_so_and_changes_nothing(room):
    release = threading.Event()

    def long_running(step, task):
        release.wait(5)
        return SimpleNamespace(status="executed", execution=None, reply=None, gate=None)

    room.behaviours["download"] = long_running
    room.chat.handle("download the file tomorrow at 8am")
    assert _until(lambda: room.runner.active() and room.runner.active()[0].state == "running")
    room.chat.handle("make that 9am")
    assert _said(room, "already running")
    assert room.runner.active()[0].words == "download the file tomorrow at 8am"
    release.set()


def test_with_several_tasks_it_says_so_and_changes_nothing(room):
    release = threading.Event()

    def long_running(step, task):
        release.wait(5)
        return SimpleNamespace(status="executed", execution=None, reply=None, gate=None)

    room.behaviours["download"] = long_running
    room.chat.handle("download a tomorrow at 8am")
    room.chat.handle("download b tomorrow at 8am")
    assert _until(lambda: [t.state for t in room.runner.active()] == ["running", "running"])
    room.chat.handle("make that 9am")
    assert _said(room, "can't tell which")
    assert [t.words for t in room.runner.active()] == [
        "download a tomorrow at 8am", "download b tomorrow at 8am"]  # fmt: skip
    release.set()


def test_a_task_held_before_its_step_takes_the_correction():
    voice = _Voice()
    speaking = talk.SpeechQueue(voice, background=False)
    box = talk.QuestionBox(speaking.say_and_wait)
    entered = threading.Event()
    seen = []

    def run_step(session, step, task):
        seen.append(step)
        return SimpleNamespace(status="executed", execution=None, reply=None, gate=None)

    runner = talk.TaskRunner(lambda: contextlib.nullcontext(None), run_step, say=speaking.say,
                             split=lambda session, words: [words], workers=1).start()  # fmt: skip
    chat = talk.Conversation([], wake=SimpleNamespace(threshold=0.5), transcriber=None,
                             speech=speaking, runner=runner, box=box)  # fmt: skip
    try:
        task = runner.submit("remind me tomorrow at 8am to pay")
        task.go.clear()  # held, as "wait" does
        entered.set()
        assert _until(lambda: task.state == "paused")
        chat.handle("make that 9am")
        assert _said(SimpleNamespace(voice=voice), "Changed it to")
        task.go.set()
        assert _until(lambda: seen)
        assert seen == ["remind me tomorrow at 9am to pay"]
    finally:
        runner.stop(timeout=1.0)


def test_after_a_declined_request_the_correction_asks_again(room):
    room.chat.handle("remind me tomorrow at 8am to pay")
    assert _until(lambda: room.box.waiting)
    room.chat.handle("no")
    assert _until(lambda: not room.runner.active())
    room.chat.handle("make that 9am")
    assert _until(lambda: room.box.waiting and len(room.gates) == 2)
    assert room.gates[1] == "remind me tomorrow at 9am to pay"
    assert room.ran == []
    room.chat.handle("no")


def test_after_it_ran_a_reminder_moves_through_a_request_of_its_own(room):
    def made(step, task):
        room.ran.append(step)
        return SimpleNamespace(
            status="executed",
            reply=None,
            gate=None,
            execution=SimpleNamespace(
                capability_id="reminders.create", result={"reminder_id": 12, "said": "kept"}
            ),
        )

    room.behaviours["remind me"] = made
    room.chat.handle("remind me tomorrow at 8am to pay")
    assert _until(lambda: room.runner.last_finished(30) is not None)
    room.chat.handle("make that 9am")
    assert _until(lambda: room.gates == ["snooze reminder 12 until tomorrow at 9am"])
    room.chat.handle("no")


def test_after_something_that_cannot_be_changed_it_says_undo(room):
    def opened(step, task):
        return SimpleNamespace(status="executed", reply=None, gate=None, execution=SimpleNamespace(
            capability_id="app.open", result={}))  # fmt: skip

    room.behaviours["open excel"] = opened
    room.chat.handle("open excel")
    assert _until(lambda: room.runner.last_finished(30) is not None)
    room.chat.handle("make that 9am")
    assert _said(room, "vesper undo")
    assert room.gates == []


def test_long_after_the_task_the_words_are_an_ordinary_request(room):
    room.behaviours["open excel"] = lambda step, task: SimpleNamespace(
        status="executed", reply=None, gate=None, execution=None)  # fmt: skip
    room.chat.handle("open excel")
    assert _until(lambda: room.runner.last_finished(30) is not None)
    room.runner.tasks[-1].finished_at -= talk.CORRECT_WITHIN_S + 1
    room.chat.handle("no, tomorrow at 9am")
    assert _until(lambda: room.gates == ["no, tomorrow at 9am"])  # no binding: it goes on
    room.chat.handle("no")


def test_a_follow_up_to_an_answer_is_never_a_correction(room):
    room.behaviours["what is"] = lambda step, task: SimpleNamespace(
        status="answered", reply=None, gate=None, execution=None, answer=None)  # fmt: skip
    room.chat.handle("what is on my mind")
    assert _until(lambda: room.runner.last_finished(30) is not None)
    room.chat.handle("no, tomorrow at 9am")
    assert _until(lambda: room.gates == ["no, tomorrow at 9am"])
    room.chat.handle("no")


def test_a_choice_from_a_list_is_never_a_correction(room):
    picked = []
    worker = threading.Thread(target=lambda: picked.append(room.box.ask("which?", choice=True)))
    worker.start()
    assert _until(lambda: room.box.waiting)
    room.chat.handle("make that 2")
    worker.join(2)
    assert picked == ["make that 2"]


# ------------------------------------------------------------------ Telugu
def _heard(text, read):
    return speech.Heard(text, 0.9, 1.0, 1500.0, "te", "మాటలు", read)


def test_a_request_read_from_telugu_is_read_back_in_the_english_it_will_run_as(room):
    room.chat.handle("open excel", 0.9, spoken=_heard("open excel", "request"))
    assert _until(lambda: room.box.waiting)
    assert any("open excel" in line and "సరేనా" in line for line in room.voice.lines)
    assert room.gates == []  # the read-back comes before the gate
    room.chat.handle("no", spoken=_heard("no", "no"))
    assert _until(lambda: not room.runner.active())
    assert room.ran == [] and room.gates == []


def test_a_yes_in_telugu_still_reaches_the_gate_as_a_yes_and_nothing_more(room):
    room.chat.handle("open excel", 0.9, spoken=_heard("open excel", "request"))
    assert _until(lambda: room.box.waiting)
    room.chat.handle("yes", spoken=_heard("yes", "yes"))
    assert _until(lambda: room.gates == ["open excel"] and room.box.waiting)
    assert room.ran == []
    room.chat.handle("yes", spoken=_heard("yes", "yes"))
    assert _until(lambda: room.ran == ["open excel"])


def test_telugu_the_rules_could_not_read_is_never_a_yes(room):
    room.chat.handle("open excel")
    assert _until(lambda: room.box.waiting)
    for _ in range(2):  # asked again, then a no
        room.chat.handle("భారతదేశ రాజధాని", spoken=_heard("భారతదేశ రాజధాని", ""))
        time.sleep(0.05)
    assert _until(lambda: not room.runner.active())
    assert room.ran == []


def test_unread_telugu_goes_on_as_words_with_no_read_back(room):
    room.behaviours["భారతదేశ"] = lambda step, task: SimpleNamespace(
        status="answered", reply=None, gate=None, execution=None, answer=None)  # fmt: skip
    room.chat.handle("భారతదేశ రాజధాని ఏది", 0.9, spoken=_heard("భారతదేశ రాజధాని ఏది", ""))
    assert _until(lambda: room.runner.last_finished(30) is not None)
    assert not _said(room, "సరేనా")
    assert room.runner.tasks[-1].heard["language"] == "te"
    assert room.runner.tasks[-1].heard["read"] == ""


def test_spoken_forms_are_written_before_a_request_runs(room):
    room.behaviours["remind me"] = lambda step, task: SimpleNamespace(
        status="executed", reply=None, gate=None, execution=None)  # fmt: skip
    room.chat.handle("remind me at nine am to check git hub")
    assert _until(lambda: room.runner.last_finished(30) is not None)
    assert room.runner.tasks[-1].words == "remind me at 9 am to check GitHub"


# ------------------------------------------------------------------ a stopped request
def test_what_needs_a_typed_yes_says_so():
    outcome = SimpleNamespace(status="declined", reply=None, execution=None, gate=SimpleNamespace(
        always=True), reason="this always asks, and a spoken yes never confirms it: type the "
        "request at the vesper prompt")  # fmt: skip
    said = talk.step_reply("send draft 3", outcome)
    assert "did not do" in said and "type" in said


def test_a_plain_no_stays_short():
    outcome = SimpleNamespace(status="declined", reply=None, execution=None, gate=SimpleNamespace(
        always=False), reason="the person said no")  # fmt: skip
    assert talk.step_reply("open excel", outcome) == "Skipped: open excel."


# ------------------------------------------------------------------ the times
def test_a_turn_is_written_in_numbers_only(room):
    room.behaviours["open excel"] = lambda step, task: SimpleNamespace(
        status="executed", reply=None, gate=None, execution=None)  # fmt: skip
    room.chat.handle("open excel", 0.9, spoken=speech.Heard("open excel", 0.9, 1.0, 500.0))
    assert _until(lambda: room.runner.last_finished(30) is not None)
    assert _until(lambda: voiceturns.log_path().exists())
    text = voiceturns.log_path().read_text(encoding="utf-8")
    assert "excel" not in text
    found = voiceturns.summary()["languages"]["en"]
    assert found["turns"] == 1
    assert found["marks"]["stt_ms"]["p50"] == 500
    assert found["marks"]["endpoint_ms"]["p50"] == talk.END_SILENCE_MS
    assert found["marks"]["total_ms"]["p50"] >= 1500
    assert found["marks"]["first_audio_ms"]["n"] == 1


def test_the_events_are_counted_and_rendered():
    for name in ("wake", "wake", "wake_miss", "voice_refused", "interrupted"):
        voiceturns.event(name)
    found = voiceturns.summary()
    assert found["events"] == {"wake": 2, "wake_miss": 1, "voice_refused": 1, "interrupted": 1}
    assert "wakes 2" in voiceturns.render(found)


def test_nothing_recorded_says_so():
    assert voiceturns.render(voiceturns.summary()) == "No spoken turns recorded yet."


def test_a_wake_with_nothing_said_is_counted_when_it_goes_back_to_sleep(room, monkeypatch):
    chat = room.chat
    monkeypatch.setattr(talk, "utterance", lambda *a, **k: None)
    chat.clock = lambda: 1000.0
    chat.wake_up()
    chat.last_heard = 0.0
    calls = iter([False, True])
    chat.run(should_stop=lambda: next(calls))
    assert voiceturns.summary()["events"].get("empty_wake") == 1
    assert not chat.awake
