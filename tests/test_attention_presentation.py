"""W08 presentation and staleness (documents/proactive-attention.md): a notice shows what its
source's own rules already let a public surface show, unless the owner made that channel
private; nothing above NORMAL is ever kept for display; the words are wiped once the notice is
settled and never traced; a notice whose source no longer holds (a reminder done or snoozed, a
commitment closed) is cancelled, never delivered late."""

from datetime import UTC, datetime

import pytest

from test_attention import Writer
from vesper.core import attention as module
from vesper.core.attention import Attention
from vesper.memory.attention import AttentionStore


@pytest.fixture
def world(tmp_path):
    now = [datetime(2026, 11, 4, 12, tzinfo=UTC).timestamp()]
    shown, pages, spoken = [], [], []

    def factory():
        return AttentionStore(tmp_path / "attention.sqlite")

    hub = Attention(
        factory,
        Writer(),
        toast=lambda t, b: shown.append((t, b)),
        page=pages.append,
        say=spoken.append,
        clock=lambda: now[0],
        paused=lambda: False,
    )
    with factory() as store:
        store.configure(channels=["toast", "page", "voice"])
    return hub, factory, now, shown, pages, spoken


def test_an_ordinary_reminder_is_said_in_its_own_words_with_why_next_and_freshness(world):
    hub, factory, now, shown, pages, spoken = world
    hub.legacy("reminder", "Reminder", "Reminder: call the plumber.", voice=True)
    hub.flush()
    [(title, body)] = shown
    assert title == "Reminder" and body.startswith("Reminder: call the plumber.")
    assert "Why now:" in body and "Next: vesper reminders" in body and "min ago" in body
    assert spoken == ["Reminder: call the plumber."]
    assert pages[0]["type"] == "reminder" and "call the plumber" in pages[0]["body"]
    with factory() as store:
        [row] = store.listing()
        assert row["state"] == "delivered" and row["display_json"] is None  # wiped once settled
    assert "plumber" not in str([r.decision_detail for r in hub.writer.rows])


def test_a_private_channel_shows_only_the_generic_notice(world):
    hub, factory, now, shown, pages, spoken = world
    with factory() as store:
        store.configure(private=["toast", "voice"])  # the lock screen and a shared room
    hub.legacy("reminder", "Reminder", "Reminder: call the plumber.")
    hub.flush()
    assert "plumber" not in str(shown) + str(spoken)
    assert shown[0][0] == "A reminder is due"
    assert "plumber" in pages[0]["body"]  # vesper's own page, opened by the owner


def test_words_the_gate_rates_above_normal_are_never_kept_for_display(world):
    hub, factory, now, shown, pages, spoken = world
    hub.legacy("reminder", "Reminder", "Reminder: refill my insulin prescription.")
    with factory() as store:
        assert store.listing()[0]["display_json"] is None
    hub.flush()
    assert "insulin" not in str(shown) + str(pages) + str(spoken)


def test_several_notices_are_one_update_with_each_line(world):
    hub, factory, now, shown, *_ = world
    hub.legacy("reminder", "Reminder", "Reminder: call the plumber.")
    hub.legacy("ci", "CI", "The build on main passed.")
    hub.flush()
    [(title, body)] = shown
    assert title == "Vesper: 2 updates"
    assert "call the plumber" in body and "build on main passed" in body
    assert "Next: vesper attention digest" in body


def test_a_reminder_done_or_snoozed_before_delivery_is_cancelled_not_said_late(
    world, tmp_path, monkeypatch
):
    from vesper.memory import reminders
    from vesper.memory.reminders import Due, ReminderStore

    hub, factory, now, shown, *_ = world
    path = tmp_path / "reminders.sqlite"
    monkeypatch.setattr(reminders, "default_path", lambda: path)
    with ReminderStore(path) as store:
        done = store.add(
            "call the plumber", Due(datetime(2026, 11, 4, 11), True), sensitivity="NORMAL"
        )
        snoozed = store.add("stretch", Due(datetime(2026, 11, 4, 11), True), sensitivity="NORMAL")
        store.conn.execute("UPDATE reminders SET created_at = 0, alerted_at = 1")
    with factory() as store:
        store.configure(focus_until=now[0] + 600)  # both deferred
    hub.legacy("reminder", "Reminder", "Reminder: call the plumber.", facts={"reminder_id": done})
    hub.legacy("reminder", "Reminder", "Reminder: stretch.", facts={"reminder_id": snoozed})
    with ReminderStore(path) as store:
        store.set_status(done, "done")
        store.snooze(snoozed, now[0] + 3600)
    now[0] += 601
    assert hub.flush() == [] and shown == []
    with factory() as store:
        assert {r["state"] for r in store.listing()} == {"cancelled"}


def test_a_commitment_closed_before_delivery_is_cancelled(world, tmp_path, monkeypatch):
    from vesper.memory import commitments
    from vesper.memory.commitments import CommitmentStore

    hub, factory, now, shown, *_ = world
    path = tmp_path / "c.sqlite"
    monkeypatch.setattr(commitments, "default_path", lambda: path)
    with CommitmentStore(path) as store:
        made = store.add("grant report", sensitivity="NORMAL")
    with factory() as store:
        store.configure(focus_until=now[0] + 600)
    hub.legacy(
        "commitment",
        "Commitment at risk",
        "Commitment 1 is at risk.",
        facts={"commitment_id": made.id},
    )
    with CommitmentStore(path) as store:
        store.complete(made.id, evidence={"kind": "owner_said"})
    now[0] += 601
    assert hub.flush() == [] and shown == []


def test_the_morning_briefing_is_spoken_and_shown_whole_through_the_policy(world, monkeypatch):
    from vesper.core import alarms, morning

    hub, factory, now, shown, pages, spoken = world
    monkeypatch.setattr(alarms, "morning_text", lambda: ("Good morning. Two meetings today.", 7))
    monkeypatch.setattr(morning, "summary", lambda day: "2 meetings, 1 reminder")
    started = {}

    class Alarm:
        def __init__(self, give):
            started["give"] = give

        def start(self):
            return self

    monkeypatch.setattr(alarms, "MorningAlarm", Alarm)
    alarms.start_morning_alarm(Writer(), attention=hub)
    started["give"]()
    hub.flush()
    assert spoken == ["Good morning. Two meetings today."]
    assert pages[0] == {"type": "briefing", "text": "Good morning. Two meetings today."}
    assert shown[0][1].startswith("2 meetings, 1 reminder")


def test_one_hub_per_process_fills_channels_and_stops_with_its_last_user(monkeypatch, tmp_path):
    first = module.shared(Writer(), say=lambda text: None)
    try:
        second = module.shared(Writer(), page=lambda event: None)
        assert second is first and first.say is not None and first.page is not None
        second.stop()
        assert first._thread is not None and not first._stop.is_set()
    finally:
        first.stop()
    assert first._stop.is_set()
    assert module.shared(Writer()) is not first  # a new one after the last user stopped
    module.shared(Writer()).stop()


def test_a_full_queue_is_traced_and_old_uncertain_rows_age_out(world):
    hub, factory, now, *_ = world
    with factory() as store:
        store.conn.execute(
            "INSERT INTO attention_notices(id,key_hash,kind,created,observed,expires,not_before,"
            "state) VALUES('old','h','reminder.due',?,?,?,?,'delivering')",
            (now[0] - 31 * 86400, now[0] - 31 * 86400, now[0] - 31 * 86400 + 60, 0),
        )
    hub.legacy("reminder", "Reminder", "Reminder: one.")
    with factory() as store:
        assert store.get("old") is None
        for n in range(2000):
            store.conn.execute(
                "INSERT INTO attention_notices(id,key_hash,kind,created,observed,expires,"
                "not_before,state) VALUES(?,?,'ci.finished',?,?,?,?,'delivered')",
                (f"x{n}", f"k{n}", now[0], now[0], now[0] + 60, now[0]),
            )
    assert hub.legacy("reminder", "Reminder", "Reminder: two.") is None
    operations = [r.decision_detail["attention"]["operation"] for r in hub.writer.rows]
    assert "queue_full" in operations


def test_start_alarms_refuses_visibly_when_the_policy_cannot_be_read(monkeypatch):
    from vesper.core import alarms
    from vesper.memory import attention

    class Locked:
        def __init__(self, *a, **kw):
            raise attention.db.StoreLockedError("attention.sqlite is encrypted")

    monkeypatch.setattr(attention, "AttentionStore", Locked)
    running, problems = alarms.start_alarms(Writer())
    assert running == [] and problems == ["notification policy could not start: StoreLockedError"]


def test_a_snoozed_reminder_that_falls_due_again_is_said_again(world, tmp_path, monkeypatch):
    """Found in review: dedup also matched the cancelled first notice, so a reminder snoozed
    for two minutes fell due again inside the dedup window and was never said."""
    from vesper.memory import reminders
    from vesper.memory.reminders import Due, ReminderStore

    hub, factory, now, shown, *_ = world
    path = tmp_path / "reminders.sqlite"
    monkeypatch.setattr(reminders, "default_path", lambda: path)
    with ReminderStore(path) as store:
        number = store.add("stretch", Due(datetime(2026, 11, 4, 11), True), sensitivity="NORMAL")
        store.conn.execute("UPDATE reminders SET created_at = 0, alerted_at = 1")
    with factory() as store:
        store.configure(focus_until=now[0] + 60)
    hub.legacy("reminder", "Reminder", "Reminder: stretch.", facts={"reminder_id": number})
    with ReminderStore(path) as store:
        store.snooze(number, now[0] + 120)  # the first notice is no longer true
    hub.flush()
    now[0] += 121
    with ReminderStore(path) as store:
        store.conn.execute("UPDATE reminders SET alerted_at = ?", (now[0],))  # claimed again
    hub.legacy("reminder", "Reminder", "Reminder: stretch.", facts={"reminder_id": number})
    hub.flush()
    assert len(shown) == 1 and shown[0][1].startswith("Reminder: stretch.")


def test_a_notice_authorizes_nothing_it_is_words_and_a_command_to_type(world):
    """The roadmap's acceptance: no notification authorizes sending, purchasing, changing
    settings or promoting autonomy. The hub reaches no request path, gate, executor, journal or
    trigger promotion, and what a page receives is words and ids only."""
    import ast
    import inspect

    from vesper.core import attention_sources

    hub, factory, now, shown, pages, spoken = world
    hub.legacy("ci", "CI", "The build on main passed.", voice=True)
    hub.flush()
    assert set(pages[0]) <= {"type", "title", "body", "notice_ids", "text"}
    forbidden = {
        "orchestrator",
        "executor",
        "confirm",
        "undo",
        "promotion",
        "gmail_send",
        "run_request",
        "approve",
    }
    for source in (module, attention_sources):
        tree = ast.parse(inspect.getsource(source))
        names = {
            alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom | ast.Import)
            for alias in node.names
        } | {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
        assert not any(word in name for name in names for word in forbidden), names
