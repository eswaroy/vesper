"""W12: corrections read and applied by rules; which task one binds to is tested with the runner."""

from datetime import datetime
from types import SimpleNamespace

import pytest

from vesper.core import corrections, spokenwords
from vesper.core.corrections import Correction
from vesper.memory.reminders import read_due

NOW = datetime(2026, 11, 6, 10, 0)  # a Friday


@pytest.mark.parametrize(
    ("said", "kind", "new", "old"),
    [
        ("make that tomorrow at nine", "time", "tomorrow at 9", ""),
        ("no, friday", "time", "friday", ""),
        ("no, tomorrow", "time", "tomorrow", ""),
        ("actually make it 5pm", "time", "5pm", ""),
        ("change that to tomorrow at 9am please", "time", "tomorrow at 9am", ""),
        ("I meant the day after tomorrow", "time", "the day after tomorrow", ""),
        ("no, at nine", "time", "at 9", ""),
        ("make that nine", None, "", ""),  # a bare word is not a time here
        ("make that 9", "time", "9", ""),
        ("not tomorrow, friday", "time", "friday", ""),
        ("no, not report.docx, notes.docx", "value", "notes.docx", "report.docx"),
        ("not bob, alice", "value", "alice", "bob"),
        ("no, notes.docx", "value", "notes.docx", ""),
        ("make that ravi@example.com", "value", "ravi@example.com", ""),
        ("no, the other tab", "other", "tab", ""),
        ("the other one", "other", "one", ""),
        ("no", None, "", ""),
        ("no thanks", None, "", ""),
        ("yes", None, "", ""),
        ("make it shorter", None, "", ""),
        ("make that a bit more formal", None, "", ""),
        ("no, open word instead", None, "", ""),
        ("what is on tomorrow at nine", None, "", ""),
        ("remind me tomorrow at 9am", None, "", ""),
        ("open excel", None, "", ""),
        ("wait", None, "", ""),
        ("actually what time is it", None, "", ""),
    ],
)
def test_what_reads_as_a_correction(said, kind, new, old):
    found = corrections.read(said, NOW)
    if kind is None:
        assert found is None
    else:
        assert found == Correction(kind, new, old)


@pytest.mark.parametrize(
    ("words", "said", "at"),
    [
        ("remind me tomorrow at 8am to call the bank", "make that 9am", "2026-11-07T09:00"),
        ("remind me tomorrow at 8am to call the bank", "make that at nine", "2026-11-07T09:00"),
        ("remind me tomorrow at 2pm to call the bank", "make that at three", "2026-11-07T15:00"),
        ("remind me tomorrow morning at 8 to call", "make that at 9", "2026-11-07T09:00"),
        ("remind me tomorrow at 8am to call", "no, sunday", "2026-11-08T08:00"),
        ("remind me tomorrow at 8am to call", "make that the day after tomorrow at 7pm",
         "2026-11-08T19:00"),
        ("remind me to call the bank", "make that tomorrow at 9am", "2026-11-07T09:00"),
        ("add a meeting with ravi on sunday at 4pm", "make that 5pm", "2026-11-08T17:00"),
    ],
)  # fmt: skip
def test_a_time_changes_only_what_was_said(words, said, at):
    applied = corrections.apply(words, corrections.read(said, NOW), NOW)
    assert applied.words is not None, applied.why
    due = read_due(applied.words, NOW).due
    assert due.iso() == at
    assert all(kept in applied.words for kept in ("call",) if "call" in words)


def test_the_request_around_the_time_is_kept():
    applied = corrections.apply("remind me tomorrow at 8am to call the bank",
                                corrections.read("make that 9am", NOW), NOW)  # fmt: skip
    assert applied.words == "remind me tomorrow at 9am to call the bank"


@pytest.mark.parametrize(
    ("words", "said", "why"),
    [
        ("remind me tomorrow to call", "make that at 9", "morning or evening"),
        ("open excel", "make that tomorrow at 9am", "no time to change"),
        ("remind me tomorrow at 8am to call", "no, next monday", "can mean"),
    ],
)
def test_a_time_that_does_not_fit_is_said_never_guessed(words, said, why):
    applied = corrections.apply(words, corrections.read(said, NOW), NOW)
    assert applied.words is None and why in applied.why


def test_a_value_replaces_exactly_one_thing():
    fix = corrections.read("not report.docx, notes.docx", NOW)
    assert corrections.apply("convert report.docx to pdf", fix, NOW).words == (
        "convert notes.docx to pdf")  # fmt: skip
    assert corrections.apply("merge report.docx and report.docx", fix, NOW).words is None
    assert corrections.apply("open excel", fix, NOW).words is None


def test_a_file_named_alone_replaces_the_one_file_of_its_kind():
    fix = corrections.read("no, notes.docx", NOW)
    assert corrections.apply("convert report.docx and data.csv", fix, NOW).words == (
        "convert notes.docx and data.csv")  # fmt: skip
    assert corrections.apply("merge a.docx and b.docx", fix, NOW).words is None


def test_the_other_tab_is_a_tab_step_or_a_question():
    fix = corrections.read("no, the other tab", NOW)
    assert corrections.apply("switch to the gmail tab", fix, NOW).words == "switch to the other tab"
    assert corrections.apply("open excel", fix, NOW).words is None
    assert (
        corrections.apply("open excel", corrections.read("the other one", NOW), NOW).words is None
    )


def _done(capability, **result):
    return SimpleNamespace(execution=SimpleNamespace(capability_id=capability, result=result))


@pytest.mark.parametrize(
    ("capability", "result", "step", "expected"),
    [
        ("reminders.create", {"reminder_id": 7}, "remind me tomorrow at 8am to call",
         "snooze reminder 7 until tomorrow at 9am"),
        ("commitments.create", {"commitment_id": 3}, "the report is due tomorrow at 8am",
         "move commitment 3 to tomorrow at 9am"),
    ],
)  # fmt: skip
def test_what_already_ran_changes_through_a_request_of_its_own(capability, result, step, expected):
    applied = corrections.after_done(step, _done(capability, **result),
                                     corrections.read("make that 9am", NOW), NOW)  # fmt: skip
    assert applied.words == expected


def test_those_requests_are_ones_the_readers_take():
    from vesper.core import commitmentwords

    found = commitmentwords.parse("snooze reminder 7 until tomorrow at 9am", NOW)
    assert found[0] == "reminders.snooze" and found[1]["until"] == "2026-11-07T09:00"
    assert commitmentwords.parse("move commitment 3 to tomorrow at 9am", NOW)[0] == (
        "commitments.update")  # fmt: skip


def test_a_calendar_event_moves_by_its_title():
    step = "add standup to my calendar tomorrow at 8am"
    applied = corrections.after_done(step, _done("gcal.create_event"),
                                     corrections.read("make that 9am", NOW), NOW)  # fmt: skip
    from vesper.core.eventwords import move_asked

    assert applied.words is not None, applied.why
    assert move_asked(applied.words, NOW) is not None


def test_anything_else_that_ran_is_said_to_be_done():
    applied = corrections.after_done("open excel", _done("app.open"),
                                     corrections.read("make that 9am", NOW), NOW)  # fmt: skip
    assert applied.words is None and "already done" in applied.why


# ------------------------------------------------------------------ spoken forms
@pytest.mark.parametrize(
    ("heard", "written"),
    [
        ("remind me at nine", "remind me at 9"),
        ("remind me at nine thirty am", "remind me at 9:30 am"),
        ("call at four p.m.", "call at 4 pm"),
        ("nine a.m. tomorrow", "9 am tomorrow"),
        ("at ten oh five", "at 10:05"),
        ("will five gigabytes fit", "will 5 GB fit"),
        ("two point five gigabytes", "2.5 GB"),
        ("sixteen gb of memory", "16 GB of memory"),
        ("five percent of it", "5% of it"),
        ("convert report dot docx to pdf", "convert report.docx to pdf"),
        ("go to github dot com", "go to github.com"),
        ("fetch archive one seven zero six dot zero three seven six two",
         "fetch arXiv 1706.03762"),
        ("clone it from git hub", "clone it from GitHub"),
        ("get hub actions", "GitHub actions"),
        ("the pie torch docs", "the PyTorch docs"),
        ("tensor flow", "TensorFlow"),
        ("search archive for speculative decoding", "search arXiv for speculative decoding"),
        ("how much g p u memory", "how much GPU memory"),
        ("run it on kegel", "run it on Kaggle"),
    ],
)  # fmt: skip
def test_spoken_forms_are_written_as_the_readers_expect(heard, written):
    assert spokenwords.normalise(heard) == written


@pytest.mark.parametrize(
    ("heard", "written"),
    [
        ("Start experiment 37.", "Start experiment 37"),
        ("Open Notepad...", "Open Notepad"),
        ("Convert report dot docx to pdf.", "Convert report.docx to pdf"),
        ("Go to github dot com.", "Go to github.com"),
        ("Remind me to call mom. And buy milk.", "Remind me to call mom. And buy milk"),
        ("Call at four p.m.", "Call at 4 pm"),
    ],
)  # fmt: skip
def test_whispers_closing_full_stop_is_not_part_of_the_request(heard, written):
    """Whisper ends every sentence with a full stop the person never said. Left on, it stopped
    anchored triggers: "." alone changed 35 of 1,200 golden decisions, 15 of them lost
    dispatches ("Start experiment 37." reached nothing). E4, 2026-12-06."""
    assert spokenwords.normalise(heard) == written


@pytest.mark.parametrize(
    "heard", ["What time is it?", "open report.pdf", "Is the build passing?", "Open notes.txt"]
)
def test_a_question_mark_and_a_files_own_dot_stay(heard):
    assert spokenwords.normalise(heard) == heard


@pytest.mark.parametrize(
    "words",
    [
        "one of those days",
        "nine lives",
        "open the archive folder",
        "archive this email",
        "two people at the door",
        "look at one thing",  # "at one" alone before a noun stays
        "do it at once",
        "get hubby a gift",
        "pie charts",
        "ఎక్సెల్ తెరువు",
    ],
)
def test_everything_else_stays_exactly_as_heard(words):
    assert spokenwords.normalise(words) == words
