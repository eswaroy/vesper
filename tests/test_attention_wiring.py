from test_attention import Writer


def test_front_doors_share_a_policy_instead_of_raw_channel_callbacks(monkeypatch):
    from vesper.core import alarms, attention

    given = []
    hub = object()
    monkeypatch.setattr(attention, "shared", lambda *a, **kw: hub)

    def start(writer, **kwargs):
        assert kwargs["say"] is None and kwargs["page"] is None  # no raw channel of its own
        given.append(kwargs["attention"])

    for _, name in alarms.ALARMS:
        monkeypatch.setattr(alarms, name, start)
    running, problems = alarms.start_alarms(Writer(), say=lambda _: None, page=lambda _: None)
    assert problems == [] and running[0] is hub
    assert given == [hub] * len(alarms.ALARMS)


class Hub:
    def __init__(self):
        self.offers = []

    def legacy(self, source, title, body, **extra):
        self.offers.append((source, title, body, extra))
        return "accepted"


def test_the_real_alarms_offer_through_the_hub_with_their_own_voice_switch(tmp_path):
    from datetime import datetime

    from vesper.core import alarms

    hub = Hub()
    reminder = alarms.start_reminder_alarm(
        Writer(), attention=hub, toast=lambda *a: 1 / 0, settings={"enabled": True, "voice": False}
    )
    try:
        alert = alarms.Alert(3, "call the plumber", "Wed 04 Nov 12:00", 0.0)
        for channel in reminder.channels:
            channel(alert)
    finally:
        reminder.stop()
    assert hub.offers == [
        (
            "reminder",
            "Reminder",
            "Reminder: call the plumber.",
            {"voice": False, "facts": {"reminder_id": 3}},
        )
    ]
    calendar = alarms.CalendarAlarm(show=lambda *a: 1 / 0, attention=hub)
    event = alarms.EventAlert("k", datetime(2026, 11, 4, 12, 10), "Standup", 10)
    assert calendar._tell(event, voice=True) == []
    assert hub.offers[-1][0] == "calendar" and hub.offers[-1][3]["voice"] is True
    for alarm in (
        alarms.KaggleRunAlarm(show=lambda *a: 1 / 0, attention=hub),
        alarms.GitHubCiAlarm(show=lambda *a: 1 / 0, attention=hub),
    ):
        alarm.trace = None
        if isinstance(alarm, alarms.KaggleRunAlarm):
            alarm._tell("Kaggle run", "Run ended.", voice=True, kind="done", reading=None)
        else:
            alarm._tell("The build passed.", voice=False, kind="success", failed_jobs=0)
    assert [o[0] for o in hub.offers[-2:]] == ["training", "ci"]


def test_guarded_source_observation_is_counted_without_claiming_a_notice_was_sent(tmp_path):
    from vesper.triggers.bus import Event, Fired, TriggerBus
    from vesper.triggers.spec import load_triggers
    from vesper.triggers.store import TriggerStore

    specs, _ = load_triggers()
    spec = next(s for s in specs if s.id == "attention.datasets")
    from dataclasses import replace

    spec = replace(spec, enabled=True)
    shown = []
    store = TriggerStore(tmp_path / "triggers", clock=lambda: 1000)
    bus = TriggerBus(
        [spec],
        store,
        lambda *a: Fired("trace", "executed", "checked", False),
        notify=lambda *a: shown.append(a),
        clock=lambda: 1000,
    )
    assert bus.handle(Event(spec.id, "schedule")) == "observed"
    assert store.fired_since(spec.id, 0) == 1
    assert shown == []
