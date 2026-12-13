"""Reminders and tasks (2026-10-09, the owner's request; documents/capability-expansion.md).

Words and due times are read by rules, never a model, and a time the rules cannot read is never
guessed. Scratch stores only; the clock is fixed (Thursday 8 October 2026, 14:00)."""

from datetime import datetime
from types import SimpleNamespace

import pytest

from fakes import Recorder, vault_with_keys
from test_request_path import RealisticEmbedder
from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.registry import Registry
from vesper.capabilities.tools import reminders as handler
from vesper.core.executor import Executor
from vesper.core.model_registry import ladder
from vesper.core.orchestrator import ModelAnswerer, run_request
from vesper.core.parameters import named_in_request
from vesper.memory import reminders as rules
from vesper.memory.reminders import ReminderStore, asked, matches, read_due, reference, without
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.sensitivity import EgressGate
from vesper.verify.checks import reminders as checks

NOW = datetime(2026, 10, 8, 14, 0)  # a Thursday
CARD = "4111 1111 1111 1111"


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch):
    monkeypatch.setattr(rules, "_clock", lambda: NOW)


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def world(tmp_path, monkeypatch):
    path = tmp_path / "reminders.sqlite"
    monkeypatch.setattr(handler, "_store", lambda: ReminderStore(path))
    monkeypatch.setattr(handler, "_store_if_any",
                        lambda: ReminderStore(path) if path.is_file() else None)  # fmt: skip
    monkeypatch.setattr(checks, "open_reminders", lambda: ReminderStore(path))
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        yield SimpleNamespace(writer=writer, store=store, tmp=tmp_path, path=path)


# ------------------------------------------------------------------ the time rules
@pytest.mark.parametrize(("words", "due", "kept"), [
    ("pick up the dry cleaning tomorrow", "2026-10-09", "pick up the dry cleaning"),
    ("finish the report by Friday", "2026-10-09", "finish the report"),
    ("call mom at 5pm", "2026-10-08T17:00", "call mom"),
    ("call at 1pm", "2026-10-09T13:00", "call"),  # a time alone that has passed: tomorrow
    ("check the oven in 20 minutes", "2026-10-08T14:20", "check the oven"),
    ("pay rent on 1 november", "2026-11-01", "pay rent"),
    ("go to the dentist tomorrow at 10am", "2026-10-09T10:00", "go to the dentist"),
    ("standup at 09:30", "2026-10-09T09:30", "standup"),
    ("meet at 17:45", "2026-10-08T17:45", "meet"),
    ("lunch at noon", "2026-10-09T12:00", "lunch"),
    ("buy a gift by october 20th", "2026-10-20", "buy a gift"),
    ("pay fees 2026-11-05", "2026-11-05", "pay fees"),
    ("water plants in a week", "2026-10-15", "water plants"),
    ("call mom tomorrow evening", "2026-10-09", "call mom tomorrow evening"),  # evening kept
    ("on thursday file the claim", "2026-10-08", "file the claim"),  # today is Thursday
    # The dot speech-to-text writes between hour and minutes (found live 2026-10-10):
    ("call someone at 8.50pm", "2026-10-08T20:50", "call someone"),
    ("call the bank at 8.50 a.m. tomorrow", "2026-10-09T08:50", "call the bank"),
])  # fmt: skip
def test_a_stated_time_is_read_and_taken_out_of_the_words(words, due, kept):
    reading = read_due(words, NOW)
    assert reading.due is not None and reading.due.iso() == due
    assert without(words, reading.spans) == kept


@pytest.mark.parametrize(("words", "said"), [
    ("call mom at 5", "am or pm"),
    ("water plants at 9:30", "am or pm"),
    ("submit form by next friday", "this coming Friday or the one after"),
    ("pay the bill on 10/12", "write the month"),
    ("renew the license on 31 february", "is not a date"),
    ("call at midnight", "midnight"),
    ("dinner tomorrow and on saturday", "two different days"),
    ("call at 3.5 pm", "write the month"),  # never "5 pm": only hour.two-digit minutes is a time
    # A day that was not read takes its time with it (found 2026-10-24: "next monday at 9am"
    # was set for tomorrow at 9:00, the day refused and the time kept on the wrong day):
    ("submit form next friday at 9am", "this coming Friday or the one after"),
    ("pay the bill on 10/12 at 5pm", "write the month"),
    ("renew the license on 31 february at 9am", "is not a date"),
    ("submit it next monday at 17:30", "this coming Monday or the one after"),
])  # fmt: skip
def test_an_unclear_time_is_never_guessed_and_says_why(words, said):
    reading = read_due(words, NOW)
    assert reading.due is None
    assert any(said in note for note in reading.notes), reading.notes


@pytest.mark.parametrize(("words", "due"), [
    # Said aloud, the part of the day settles am or pm (2026-10-24: "say am or pm" before).
    ("call the plumber tomorrow morning at 8", "2026-10-09T08:00"),
    ("take the bins out tonight at 9", "2026-10-08T21:00"),
    ("call dad this evening at 7:30", "2026-10-08T19:30"),
    ("pick up the kids tomorrow afternoon at 3", "2026-10-09T15:00"),
    ("stretch at 6 in the morning", "2026-10-09T06:00"),
    ("lock the door at 10 at night", "2026-10-08T22:00"),
    ("check the oven in half an hour", "2026-10-08T14:30"),
    ("leave in an hour and a half", "2026-10-08T15:30"),
])  # fmt: skip
def test_the_part_of_the_day_settles_am_or_pm(words, due):
    reading = read_due(words, NOW)
    assert reading.due is not None and reading.due.iso() == due, reading.notes


@pytest.mark.parametrize(("words", "due"), [
    ("call the plumber tomorrow morning at 9pm", "2026-10-09T21:00"),  # a written pm stands
    ("feed the cat in the morning at 15:00", "2026-10-08T15:00"),  # 24-hour is never re-read
    ("meet tomorrow morning at 4", "2026-10-09"),  # 4 is not "morning": the day only
    ("call tonight at 3", "2026-10-08"),  # nor 3 "tonight"
    ("call mom this morning at 7 and tonight at 9", "2026-10-08"),  # morning and night: the day
])  # fmt: skip
def test_a_part_of_the_day_that_does_not_fit_the_hour_settles_nothing(words, due):
    reading = read_due(words, NOW)
    assert (reading.due.iso() if reading.due else None) == due, reading.notes
    if due is not None and "T" not in due:
        assert any("am or pm" in note for note in reading.notes)


def test_a_time_settled_by_the_part_of_the_day_leaves_the_words_clean():
    reading = read_due("call the plumber tomorrow morning at 8", NOW)
    assert without("call the plumber tomorrow morning at 8", reading.spans) == "call the plumber"


def test_words_with_no_time_have_no_due_and_no_note():
    reading = read_due("renew my passport next month", NOW)
    assert reading.due is None and reading.notes == []


# ------------------------------------------------------------------ what a request asks for
@pytest.mark.parametrize(("request_words", "text", "due"), [
    ("remind me to pick up the dry cleaning tomorrow", "pick up the dry cleaning", "2026-10-09"),
    ("add a task: finish the report by Friday", "finish the report", "2026-10-09"),
    ("remind me tomorrow to call mom", "call mom", "2026-10-09"),
    ("remind me in 2 hours to check the oven", "check the oven", "2026-10-08T16:00"),
    ("vesper, remind me about the dentist on 12 october", "the dentist", "2026-10-12"),
    ("add buy milk to my to-do list", "buy milk", None),
    ("put call the plumber on my task list for friday", "call the plumber", "2026-10-09"),
    ("todo: water the plants", "water the plants", None),
    ("set a reminder for my passport renewal", "my passport renewal", None),
    ("can you remind me to stretch at 4pm?", "stretch", "2026-10-08T16:00"),
    # A time between the noun and "to/that", or before the noun (found live 2026-10-10, spoken):
    ("Set a reminder at 7am today that I have a call with Plumber", "I have a call with Plumber",
     "2026-10-08T07:00"),
    ("set a reminder at 7 a.m. tomorrow to call the plumber", "call the plumber",
     "2026-10-09T07:00"),
    ("set a 7pm reminder to call the plumber", "call the plumber", "2026-10-08T19:00"),
    ("set me a reminder at 5pm to call mom", "call mom", "2026-10-08T17:00"),
    ("add a reminder tomorrow at 9am to water the plants", "water the plants", "2026-10-09T09:00"),
    # "the/my reminder" and "8.50am" (found live 2026-10-10, spoken, after the fix above):
    ("can you set the reminder at 8.50pm today that I want to call someone?",
     "I want to call someone", "2026-10-08T20:50"),
    ("set my reminder for 9.15pm to take my medicine", "take my medicine", "2026-10-08T21:15"),
])  # fmt: skip
def test_a_reminder_is_read_by_rules(request_words, text, due):
    found = asked(request_words, NOW)
    assert found is not None and found.text == text
    assert (found.due.iso() if found.due else None) == due


@pytest.mark.parametrize("request_words", [
    "remind me what to buy",
    "remind me what the capital of peru is",
    "remind me of what you said yesterday",
    "add a reminder to my calendar for the dentist",
    "remember that I like tea",
    "make a to-do list for my wedding planning",
    "how do I set a reminder on my phone",
    # What stands between "a reminder" and "to/for" must all be a time:
    "make a task list for me",
    "create a task manager app for my team",
    "set the reminder sound to chime",
    "set the reminder to 9pm",  # a time and nothing to remind of
    "set the dentist reminder to 5pm",  # moving one is not built: never a new one
    "set a reminder every day at 7am to take my pills",  # repeating: never one reminder
])  # fmt: skip
def test_questions_facts_and_calendar_events_are_never_reminders(request_words):
    assert asked(request_words, NOW) is None


def test_intent_needs_offers_reminders_only_when_the_words_ask(registry):
    create = registry.get("reminders.create")
    assert named_in_request(create, "text", "remind me to water the plants")
    assert not named_in_request(create, "text", "remind me what the plants need")
    complete = registry.get("reminders.complete")
    assert named_in_request(complete, "which", "mark the plants reminder done")
    assert not named_in_request(complete, "which", "mark this email as read")


@pytest.mark.parametrize(("words", "ref"), [
    ("mark the dry cleaning reminder done", "dry cleaning"),
    ("complete reminder 3", "#3"),
    ("delete task #4", "#4"),
    ("remove task number 5 from my list", "#5"),
    ("I finished the report task", "report"),
    ("cancel my dentist appointment", None),  # no reminder word: never a reminder
])  # fmt: skip
def test_which_reminder_is_read_from_the_words(words, ref):
    assert reference(words) == ref


def test_a_reference_matches_every_word_plurals_forgiven():
    assert matches("dry cleaning", "pick up the dry cleaning")
    assert matches("book", "return the library books")
    assert not matches("dry cleaning", "pick up the shirts")


@pytest.mark.parametrize("request_words", [
    "cancel the reminder",
    "mark my task done",
    "can you delete a todo",
    "remind me",
    "set a reminder",
    "set a reminder 10 minutes from now to stretch",  # a time the rules do not read
    "set a daily reminder to drink water",
])  # fmt: skip
def test_a_reminder_the_rules_cannot_place_is_answered_with_what_is_missing(request_words):
    """Never "I cannot manage reminders yet" from a model (found in the manual check), nor
    "I cannot set reminders yet" (found live 2026-10-10)."""
    from vesper.core import interpreter

    reply = interpreter.reminder_reply(request_words)
    assert reply is not None and "cannot" not in reply


def test_a_repeating_reminder_the_rules_cannot_place_says_how_to_say_it():
    """W07: repeats are kept (a repeating commitment with its reminders), so a model's "I
    cannot set repeating reminders" would be wrong; the rule says how to put it."""
    from vesper.core import interpreter

    reply = interpreter.reminder_reply("set a reminder every day at 7 to take my pills")
    assert reply is not None and "remind me every day at 7am" in reply and "cannot" not in reply


@pytest.mark.parametrize("request_words", [
    "cancel my dentist appointment",
    "delete the meeting from my calendar",
    "remind me what the capital of peru is",
    "remove the old files from my downloads",
    "mark this email as read",
    "remind me how to tie a tie",
    "remind me of what you said yesterday",
    "what is a good reminder app",
])  # fmt: skip
def test_the_reminder_reply_never_answers_anything_else(request_words):
    from vesper.core import interpreter

    assert interpreter.reminder_reply(request_words) is None


# ------------------------------------------------------------------ the handlers
def test_create_keeps_the_words_and_the_due_time_and_reads_them_back(world):
    result = handler.create("pick up the dry cleaning", "2026-10-09")
    assert result["reminder_id"] == 1 and result["open"] == 1
    item = result["reminders"][0]
    assert item["text"] == "pick up the dry cleaning" and item["due"] == "Fri 09 Oct"
    params = {"text": "pick up the dry cleaning", "due": "2026-10-09"}
    assert checks.reminder_is_kept(result, params, None).passed


def test_create_says_why_a_time_was_not_set(world):
    result = handler.create("call mom at 5")
    assert result["reminders"][0]["due"] == ""
    assert "am or pm" in result["note"]


def test_a_reminder_already_open_is_not_kept_twice(world):
    first = handler.create("buy milk")
    second = handler.create("Buy milk")
    assert second["already"] == first["reminder_id"] and "reminder_id" not in second


def test_a_card_number_is_never_kept(world):
    with pytest.raises(PreconditionError, match="never keeps"):
        handler.create(f"pay the card {CARD}")
    assert not world.path.exists() or ReminderStore(world.path).all() == []


def test_the_list_puts_overdue_and_due_first_and_filters(world):
    handler.create("someday thing")
    handler.create("late thing", "2026-10-07")
    handler.create("today thing", "2026-10-08T18:00")
    done = handler.create("finished thing")
    handler.complete(f"#{done['reminder_id']}")
    listed = handler.list_reminders()
    assert [r["text"] for r in listed["reminders"]] == ["late thing", "today thing",
                                                        "someday thing"]  # fmt: skip
    assert listed["overdue"] == 1 and listed["reminders"][0]["overdue"]
    assert [r["text"] for r in handler.list_reminders("today")["reminders"]] == [
        "late thing", "today thing"]  # fmt: skip
    assert [r["text"] for r in handler.list_reminders("done")["reminders"]] == ["finished thing"]
    assert checks.reminders_listing_holds(listed, {"which": "open"}, None).passed


def test_listing_with_nothing_kept_creates_no_store(world):
    assert handler.list_reminders()["reminders"] == [] and not world.path.exists()


def test_complete_and_cancel_by_number_or_words_and_never_a_guess(world):
    handler.create("pick up the dry cleaning")
    handler.create("pick up the kids")
    handler.create("cancel the gym membership")
    with pytest.raises(PreconditionError, match="more than one"):
        handler.complete("pick up")
    with pytest.raises(PreconditionError, match="no open reminder matches"):
        handler.complete("dentist")
    done = handler.complete("dry cleaning")
    assert done["status"] == "done" and done["reminder"] == 1 and "reminder_id" not in done
    assert checks.reminder_closed_as_asked(done, {"which": "dry cleaning"}, None).passed
    gone = handler.cancel("#3")
    assert gone["status"] == "cancelled"
    with pytest.raises(PreconditionError, match="cancelled already"):
        handler.complete("#3")


def test_a_check_fails_when_the_store_disagrees(world):
    result = handler.create("water the plants")
    with ReminderStore(world.path) as store:
        store.set_status(result["reminder_id"], "done")
    verdict = checks.reminder_is_kept(result, {"text": "water the plants", "due": ""}, None)
    assert not verdict.passed and "not open" in verdict.reason


# ------------------------------------------------------------------ the request path
def ask(world, registry, text, answer=True):
    from vesper.safety.undo import UndoJournal

    vault = vault_with_keys()
    asked: list = []
    with UndoJournal(world.tmp / "undo") as journal:
        outcome = run_request(
            text, registry=registry, embedder=RealisticEmbedder(),
            executor=Executor(runs_root=world.tmp / "runs"), writer=world.writer,
            store=world.store, gate=EgressGate(vault.redactor()), cwd=world.tmp,
            journal=journal, confirm=lambda gate: asked.append(gate) or answer,
            answerer=ModelAnswerer(ladder(), vault, Recorder({}).client(), lambda piece: None),
        )  # fmt: skip
    world.writer.flush()
    world.asked = asked
    return outcome, world.store.get(outcome.trace_id)


def test_remind_me_runs_end_to_end_with_no_model(world, registry):
    outcome, row = ask(world, registry, "remind me to pick up the dry cleaning tomorrow")
    assert outcome.status == "executed" and row["executed"].startswith("reminders.create@")
    assert row["params_json"]["text"] == "pick up the dry cleaning"
    assert row["params_json"]["due"] == "2026-10-09"
    assert row["verifier_score"] == 1.0
    listed, _ = ask(world, registry, "what are my reminders")
    assert listed.status == "executed" and not world.asked  # reading asks nothing
    done, _ = ask(world, registry, "mark the dry cleaning reminder done")
    assert done.status == "executed"
    with ReminderStore(world.path) as store:
        assert store.get(1).status == "done"


def test_the_spoken_request_found_live_keeps_a_reminder_with_no_model(world, registry):
    """2026-10-10, said into the page: it had reached a model, which answered "I cannot set
    reminders yet" (reminders.create was held back: its reader found no reminder)."""
    outcome, row = ask(world, registry,
                       "Set a reminder at 7am today that I have a call with Plumber")  # fmt: skip
    assert outcome.status == "executed" and row["executed"].startswith("reminders.create@")
    assert row["params_json"]["text"] == "I have a call with Plumber"
    assert row["params_json"]["due"] == "2026-10-08T07:00"
    # The same morning, after that fix: "the reminder" and "8.50am" (the dot Whisper writes).
    outcome, row = ask(world, registry, "can you set the reminder at 8.50pm today that I want "
                                        "to call someone?")  # fmt: skip
    assert outcome.status == "executed" and row["executed"].startswith("reminders.create@")
    assert row["params_json"]["text"] == "I want to call someone"
    assert row["params_json"]["due"] == "2026-10-08T20:50"


def test_the_word_remind_asks_first_and_says_no_alert_is_set(world, registry):
    """The side-effect rules (v4) read "remind" as changing system state, an OS alarm; vesper
    keeps the reminder and sets no alarm, so the gate asks and says so. A task asks nothing."""
    outcome, _ = ask(world, registry, "remind me to call the bank at 4pm", answer=False)
    assert outcome.status == "declined"
    [gate] = world.asked
    assert gate.reasons == ("your request mentions changing system state; reminders.create "
                            "itself only keeps it in vesper's own store and will not do "
                            "that",)  # fmt: skip
    assert gate.undo.startswith("cancel it by its number")  # never "it changes nothing"
    assert not world.path.exists() or ReminderStore(world.path).all() == []
    task, _ = ask(world, registry, "add a task: call the bank", answer=False)
    assert task.status == "executed" and not world.asked


def test_forgetting_the_request_that_made_a_reminder_removes_it(world, registry):
    from vesper.safety.retention import forget

    made, _ = ask(world, registry, "remind me to water the plants tomorrow")
    closed, _ = ask(world, registry, "cancel the plants reminder")
    report = forget(world.store.db_path, closed.trace_id[:8], world.tmp / "backups",
                    world.tmp / "runs", [], trash=lambda path: None,
                    reminders_path=world.path)  # fmt: skip
    assert report.reminders == 0  # cancelling named it; only the request that made it takes it
    report = forget(world.store.db_path, made.trace_id[:8], world.tmp / "backups",
                    world.tmp / "runs", [], trash=lambda path: None,
                    reminders_path=world.path)  # fmt: skip
    assert report.reminders == 1
    with ReminderStore(world.path) as store:
        assert store.all() == []


# ------------------------------------------------------------------ the briefing and the command
def test_the_briefing_counts_what_is_due_and_never_prints_the_words(world, monkeypatch):
    from vesper.cli import briefing

    handler.create("late thing", "2026-10-07")
    handler.create("someday thing")
    (world.tmp / "reminders").mkdir()
    world.path.rename(world.tmp / "reminders" / "reminders.sqlite")
    count = briefing._reminders_due(world.tmp / "traces.sqlite")  # noqa: SLF001
    assert count == 1
    text = briefing.render(briefing.Briefing(since=0.0, reminders_due=count))
    assert "1 reminder(s) due today or overdue" in text and "late thing" not in text


def test_vesper_reminders_lists_closes_and_reopens(world, monkeypatch, capsys):
    from vesper.cli import reminders as reminders_cli
    from vesper.cli.main import main

    handler.create("pick up the dry cleaning", "2026-10-07")
    monkeypatch.setattr(reminders_cli, "open_reminders", lambda: ReminderStore(world.path))
    assert main(["reminders"]) == 0
    assert "1. pick up the dry cleaning  (due Wed 07 Oct" in capsys.readouterr().out
    assert main(["reminders", "done", "1"]) == 0
    assert main(["reminders", "reopen", "1"]) == 0
    with ReminderStore(world.path) as store:
        assert store.get(1).status == "open"
    assert main(["reminders", "delete", "1", "--yes"]) == 0
    with ReminderStore(world.path) as store:
        assert store.all() == []


def test_the_cli_opens_reminders_with_the_key_their_writers_use(monkeypatch):
    """`cli/reminders.open_reminders` once worked the key out again from the trace store, so on
    a machine whose trace store is encrypted a test's plaintext reminders were opened with the
    owner's key (two Telegram tests failed only there). Readers and writers share one key."""
    from vesper.capabilities.tools import reminders as tools
    from vesper.cli import reminders as reminders_cli
    from vesper.cli import store as store_cli

    monkeypatch.setattr(store_cli, "store_key", lambda path: "the trace store's key")
    number = tools.create("call the bank", "2031-05-09T09:00")["reminder_id"]
    with reminders_cli.open_reminders() as store:
        assert store.get(number).text == "call the bank"
