"""T7: notices on Telegram through the one notification policy (core/attention.py), the buttons
under them, and ratings. Real scratch stores, a stand-in bot, a clock of the test's own."""

import time
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from test_telegram_channel import NOW, OWNER, RUNNER, Api, message, pressed, wait_for
from vesper.core import chatchannel, telegramchannel
from vesper.core.attention import Attention, Notice
from vesper.core.telegramchannel import TelegramChannel, admit
from vesper.memory.attention import AttentionStore


class Writer:
    def __init__(self):
        self.rows, self.rated = [], []

    def submit(self, record):
        self.rows.append(record)
        return True

    def durable(self, trace_id):
        return True

    def record_feedback(self, trace_id, **kept):
        self.rated.append((trace_id, kept["explicit_feedback"],
                           kept["implicit_signals"]["rated_via"]))  # fmt: skip
        return True


@pytest.fixture
def made():
    """A channel that is on, the hub it is a channel of, and the bot it writes to."""
    api, writer = Api(), Writer()
    session = SimpleNamespace(writer=writer)
    runner = SimpleNamespace(call=lambda f, timeout=0: f(session),
                             submit_call=lambda f, sink=None: f(session))  # fmt: skip
    telegramchannel.save(owner_id=OWNER, on=True, since=0)
    offers = (chatchannel.Choice("👍 Good", "rate:good:abc"),
              chatchannel.Choice("👎 Bad", "rate:bad:abc"))  # fmt: skip
    channel = TelegramChannel(
        runner, api=lambda wait_s: api, tick_s=0.02,
        handle=lambda s, i, c: chatchannel.Reply("an answer", "abc", offers=offers),
    )  # fmt: skip
    hub = Attention(AttentionStore, writer, toast=None, paused=lambda: False)
    hub.add_channels(telegram=channel.notice)
    with AttentionStore() as store:
        store.configure(channels=["telegram"])
    yield SimpleNamespace(api=api, writer=writer, channel=channel, hub=hub, runner=runner)
    channel.stop()


def tell(made, kind="reminder.due", facts=None, **display):
    now = time.time()
    number = made.hub.offer(Notice(f"{kind}:{now}", kind, now, now + 3600, facts=facts or {},
                                   display=display or None))  # fmt: skip
    made.hub.flush()
    return number


def labels(api, n=-1):
    return [label for label, _ in api.buttons[n]] if api.buttons else []


def kept(number):
    with AttentionStore() as store:
        return store.get(number)


def press(api, label):
    return pressed(next(data for said, data in api.buttons[-1] if said == label))


def a_reminder(text="call the bank"):
    from vesper.capabilities.tools import reminders

    due = (datetime.now() + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M")
    number = reminders.create(text, due)["reminder_id"]
    with reminders._store() as store:  # said as due, as the alarm does it
        store.conn.execute("UPDATE reminders SET alerted_at = 1 WHERE id = ?", (number,))
    return number


def reminder(number):
    from vesper.cli.reminders import open_reminders

    with open_reminders() as store:
        return store.get(number)


# ------------------------------------------------------------------ what is said, and when
def test_telegram_is_off_until_the_owner_chooses_it():
    with AttentionStore() as store:
        assert "telegram" not in store.policy()["channels"]


def test_a_notice_is_said_in_its_sources_words_without_a_terminal_command(made):
    tell(made, "ci.finished", title="CI", body="The tests passed on demo.")
    assert made.api.sent == ["CI\nThe tests passed on demo."]


def test_quiet_hours_hold_it(made):
    with AttentionStore() as store:
        store.configure(quiet_start="00:00", quiet_end="23:59")
    assert kept(tell(made, title="Reminder", body="call"))["reason"] == "quiet_hours"
    assert made.api.sent == []


def test_a_private_channel_and_a_private_notice_say_only_that_something_waits(made):
    tell(made, "reminder.due", title="Reminder", body="my doctor says I have diabetes")
    with AttentionStore() as store:
        store.configure(private=["telegram"])
    tell(made, "ci.finished", title="CI", body="The tests passed on demo.")
    assert made.api.sent == ["A reminder is due.", "A watched CI run changed."]


def test_a_family_kept_off_telegram_is_only_counted(made):
    telegramchannel.save(share_off=["reminders", "calendar"])
    tell(made, "reminder.due", title="Reminder", body="call the bank")
    tell(made, "meeting.prepare", title="Meeting", body="Standup starts in 10 minutes.")
    tell(made, "morning.ready", title="Good morning", body="2 events", page="Standup at 10.")
    assert made.api.sent == ["A reminder is due.", "A meeting is approaching.",
                             "Your briefing is ready."]  # fmt: skip


def test_what_must_stay_on_the_laptop_is_only_counted(made):
    tell(made, "order.result", {"laptop_only": 1}, title="Standing order 1", body="from a mail")
    assert made.api.sent == ["A standing order ran."]


def test_a_canary_in_a_notice_is_stopped_and_the_notice_still_arrives(made, monkeypatch):
    from vesper.safety import canaries
    from vesper.safety.sensitivity import EgressBlockedError

    seen = []

    def watch(text, **where):
        if "bait" in text:
            seen.append(where["destination"])
            raise EgressBlockedError.__new__(EgressBlockedError)

    monkeypatch.setattr(canaries, "watch", watch)
    tell(made, "ci.finished", title="CI", body="bait")
    assert made.api.sent == ["A watched CI run changed."] and seen == ["api.telegram.org"]


def test_the_briefing_is_sent_whole(made):
    tell(made, "morning.ready", title="Good morning", body="2 events today",
         page="Good morning. Standup at 10:00.\nOne reminder is due.")  # fmt: skip
    assert made.api.sent == ["Good morning. Standup at 10:00.\nOne reminder is due."]
    assert "Your day" not in labels(made.api)


def test_several_are_one_message(made):
    now = time.time()
    for n in (a_reminder("one"), a_reminder("two")):
        made.hub.offer(Notice(f"r{n}", "reminder.due", now, now + 3600, facts={"reminder_id": n},
                              display={"title": "Reminder", "body": f"thing {n}"}))  # fmt: skip
    made.hub.flush()
    assert made.api.sent == ["2 updates:\n• thing 1\n• thing 2"]
    assert labels(made.api) == ["Done: reminder 1", "Done: reminder 2"]


def test_switched_off_a_notice_waits_for_another_channel(made):
    telegramchannel.save(on=False)
    assert kept(tell(made, title="Reminder", body="call"))["state"] == "pending"
    assert made.api.sent == []


def test_a_notice_telegram_did_not_take_is_recorded_as_failed(made):
    def refuse(words):
        raise OSError("unreachable")

    made.api.refuse = refuse
    assert kept(tell(made, title="Reminder", body="call"))["state"] == "failed"


# ------------------------------------------------------------------ the buttons under one
def test_done_marks_the_reminder_done_at_once_and_open_it_again_takes_it_back(made):
    number = a_reminder()
    notice = tell(made, facts={"reminder_id": number}, title="Reminder", body="call the bank")
    assert labels(made.api) == ["Done", "In an hour"]
    made.channel.start()
    made.api.give(press(made.api, "Done"))
    assert wait_for(lambda: reminder(number).status == "done")
    assert wait_for(lambda: f"Reminder {number} is done." in str(made.api.calls))
    assert kept(notice)["feedback"] == "useful"  # acting on it says it was wanted
    row = next(r for r in made.writer.rows if r.executed == "maintenance.notice_button")
    assert "bank" not in repr(row)
    again = next(t for t, b in made.channel._buttons.items() if b.act.value.startswith("open:"))
    made.api.give(pressed(again, n=301))
    assert wait_for(lambda: reminder(number).status == "open")


def test_in_an_hour_says_it_again_then(made):
    number = a_reminder()
    tell(made, facts={"reminder_id": number}, title="Reminder", body="call the bank")
    made.channel.start()
    made.api.give(press(made.api, "In an hour"))
    assert wait_for(lambda: reminder(number).due.at > datetime.now() + timedelta(minutes=50))


def test_a_reminder_already_done_is_said(made):
    from vesper.capabilities.tools import reminders

    number = a_reminder()
    tell(made, facts={"reminder_id": number}, title="Reminder", body="call the bank")
    reminders.complete(f"#{number}")
    made.channel.start()
    made.api.give(press(made.api, "Done"))
    assert wait_for(lambda: "is done already" in str(made.api.calls))


def test_useful_and_too_often_are_kept_with_the_notice(made):
    notice = tell(made, "ci.finished", title="CI", body="passed")
    assert labels(made.api) == ["Useful", "Too often"]
    made.channel.start()
    made.api.give(press(made.api, "Too often"))
    assert wait_for(lambda: kept(notice)["feedback"] == "too_frequent")


def test_a_press_under_a_notice_never_answers_an_open_question(made):
    answers = []

    def handle(session, inbound, channel):
        yes = (chatchannel.Choice("Go ahead", "yes"),)
        answers.append(channel.ask(chatchannel.Question("Make it?", "Make it?", yes, ())))
        return chatchannel.Reply("made")

    made.channel.handle = handle
    notice = tell(made, "ci.finished", title="CI", body="passed")
    useful = press(made.api, "Useful")
    made.channel.start()
    made.api.give(message("make it", date=time.time()))
    assert wait_for(lambda: "Make it?" in made.api.sent)
    made.api.give(useful)
    assert wait_for(lambda: kept(notice)["feedback"] == "useful") and answers == []
    made.api.give(pressed(next(d for s, d in made.api.buttons[-1] if s == "Go ahead"), n=302))
    assert wait_for(lambda: answers == ["yes"])


# ------------------------------------------------------------------ ratings
def test_good_and_bad_rate_the_answer_they_are_under(made):
    made.channel.start()
    made.api.give(message(date=time.time()))
    assert wait_for(lambda: made.api.buttons)
    good, bad = press(made.api, "👍 Good"), press(made.api, "👎 Bad")
    bad["update_id"] = 301
    made.api.give(good, bad)
    assert wait_for(lambda: made.writer.rated == [("abc", 1, "button"), ("abc", -1, "button")])
    assert made.api.sent == ["an answer"]  # noted under the button, no message of its own


def reaction(emoji, about, who=OWNER, n=400):
    chat = {"id": who, "type": "private"}
    return {"update_id": n, "message_reaction": {
        "chat": chat, "user": {"id": who, "is_bot": False}, "message_id": about, "date": int(NOW),
        "old_reaction": [], "new_reaction": [{"type": "emoji", "emoji": emoji}],
    }}  # fmt: skip


def test_a_thumb_on_an_answer_rates_it_and_nothing_else_does(made):
    made.channel.start()
    made.api.give(message(date=time.time()))
    assert wait_for(lambda: made.api.buttons)
    about = made.api.ids
    made.api.give(reaction("🔥", about, n=400), reaction("👎", about + 5, n=401),
                  reaction("👎", about, who=2222, n=402), reaction("👍", about, n=403))  # fmt: skip
    assert wait_for(lambda: made.writer.rated)
    assert made.writer.rated == [("abc", 1, "reaction")]


def test_a_strangers_reaction_is_a_strangers():
    assert admit(reaction("👍", 5, who=2222), OWNER).why == "stranger"


def test_a_result_offers_good_and_bad(monkeypatch):
    outcome = SimpleNamespace(status="answered", trace_id="abc")
    said = [choice.label for choice in chatchannel.offered(None, outcome)]
    assert said == ["Why", "👍 Good", "👎 Bad"]


def test_short_buttons_under_a_result_share_a_line_and_a_questions_never_do():
    from vesper.capabilities.tools.telegram import keyboard

    pairs = tuple(
        (label, "t") for label in ("Undo", "Why", "Receipt", "👍 Good", "A long label it is")
    )
    rows = [[b["text"] for b in row] for row in keyboard(pairs, together=True)["inline_keyboard"]]
    assert rows == [["Undo", "Why", "Receipt"], ["👍 Good"], ["A long label it is"]]
    assert len(keyboard(pairs)["inline_keyboard"]) == 5


def test_core_adds_telegram_to_the_hub():
    hub = Attention(AttentionStore, Writer())
    channel = telegramchannel.start_service(SimpleNamespace(runner=RUNNER, hub=hub))
    try:
        assert hub.telegram == channel.notice
    finally:
        channel.stop()
