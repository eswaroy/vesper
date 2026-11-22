"""The paired phone as a node (2026-11-22; core/nodes.py, cli/nodes.py, memory/reminders' places,
core/alarms): places are names the owner gives, never coordinates; a phone may say it arrived or
left only once allowed at the laptop, with a node key; a reminder said "when I get home" is said
once when it does. Scratch stores; the page server on a real socket, no Tailscale."""

import time
from datetime import datetime
from types import SimpleNamespace

import pytest

from test_remote import HOST, LOGIN, _call, _phone, served  # noqa: F401 - the fixture
from vesper.api import remote
from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.tools import reminders as tool
from vesper.core import channels, nodes, parameters
from vesper.core.alarms import ReminderAlarm
from vesper.memory import reminders
from vesper.memory.reminders import ReminderStore, asked, read_place

PAIRED = {"phone-1"}


def paired():
    return PAIRED


# ------------------------------------------------------------------ places
@pytest.mark.parametrize(("said", "kept"), [
    ("home", "home"), ("  The Gym ", "gym"), ("my office", "office"),
    ("Train Station", "train station"), ("mom's place", "mom's place"),
])  # fmt: skip
def test_a_place_is_a_name_the_owner_gives(said, kept):
    assert nodes.place_name(said) == kept


@pytest.mark.parametrize("said", [
    "", "12 Baker Street, London", "17.3850,78.4867", "a b c d", "home!", "x" * 31,
])  # fmt: skip
def test_an_address_or_coordinates_are_never_a_place(said):
    with pytest.raises(ValueError):
        nodes.place_name(said)


def test_places_are_added_once_listed_and_removed():
    assert nodes.add_place("Home") == "home"
    nodes.add_place("home")
    nodes.add_place("the gym")
    assert nodes.places() == ["gym", "home"]
    assert nodes.remove_place("gym") and not nodes.remove_place("gym")
    assert nodes.places() == ["home"]


# ------------------------------------------------------------------ abilities, per phone
def test_an_ability_is_allowed_per_phone_with_a_key_shown_once_and_kept_only_as_its_hash():
    key = nodes.allow("phone-1", "location", now=5.0)
    assert len(key) >= 40
    assert nodes.abilities() == {"phone-1": {"location": {"since": 5.0}}}
    stored = (nodes.folder() / "nodes.json").read_text(encoding="utf-8")
    assert key not in stored  # only its hash
    with pytest.raises(ValueError):
        nodes.allow("phone-1", "camera")
    assert nodes.deny("phone-1", "location") and nodes.abilities() == {"phone-1": {}}
    assert not nodes.deny("phone-2")


# ------------------------------------------------------------------ the event
@pytest.fixture
def allowed():
    nodes.add_place("home")
    nodes.add_place("work")
    return nodes.allow("phone-1", "location")


def test_an_allowed_phone_says_it_arrived_and_it_is_kept_without_where(allowed):
    status, reply = nodes.event({"place": "Home", "event": "arrive"}, allowed, paired=paired,
                                now=100.0)  # fmt: skip
    assert status == 200 and reply == {"ok": True, "place": "home", "event": "arrive"}
    (kept,) = nodes.recent(0.0, now=101.0)
    assert kept["place"] == "home" and kept["event"] == "arrive" and kept["at"] == 100.0
    assert "lat" not in (nodes.folder() / "events.json").read_text(encoding="utf-8")


@pytest.mark.parametrize(("body", "status", "words"), [
    ({"place": "home", "event": "arrive", "lat": 17.38, "lon": 78.48}, 400, "never where"),
    ({"place": "home", "event": "arrive", "accuracy": 5}, 400, "never where"),
    ({"place": "gym", "event": "arrive"}, 404, "vesper places add gym"),
    ({"place": "home", "event": "teleport"}, 400, "arrive or leave"),
    ({"place": "12 Baker Street", "event": "arrive"}, 400, "plain words"),
    ("arrive home", 400, "never where"),
])  # fmt: skip
def test_anything_but_a_named_place_and_arrive_or_leave_is_refused(allowed, body, status, words):
    got, reply = nodes.event(body, allowed, paired=paired, now=100.0)
    assert got == status and words in reply["error"]
    assert nodes.recent(0.0, now=101.0) == []


def test_a_phone_not_allowed_or_no_longer_paired_is_refused_and_counted(allowed):
    status, reply = nodes.event({"place": "home", "event": "arrive"}, "not-the-key",
                                paired=paired)  # fmt: skip
    assert status == 401 and "vesper nodes allow" in reply["error"]
    assert channels.counts()["phone"] == {"unpaired": 1}
    status, _ = nodes.event({"place": "home", "event": "arrive"}, allowed, paired=lambda: set())
    assert status == 401


def test_at_most_thirty_events_an_hour(allowed):
    for n in range(nodes.RATE):
        assert nodes.event({"place": "home", "event": "leave"}, allowed, paired=paired,
                           now=1000.0 + n)[0] == 200  # fmt: skip
    assert nodes.event({"place": "home", "event": "leave"}, allowed, paired=paired,
                       now=1100.0)[0] == 429  # fmt: skip
    assert nodes.event({"place": "home", "event": "leave"}, allowed, paired=paired,
                       now=1000.0 + 3601)[0] == 200  # an hour later  # fmt: skip


def test_an_event_is_acted_on_within_half_an_hour_then_dropped(allowed):
    nodes.event({"place": "home", "event": "arrive"}, allowed, paired=paired, now=1000.0)
    assert len(nodes.recent(0.0, now=1000.0 + nodes.KEEP_S)) == 1
    assert nodes.recent(0.0, now=1000.0 + nodes.KEEP_S + 1) == []


def test_a_revoked_phone_loses_its_abilities_and_its_events(allowed):
    nodes.event({"place": "home", "event": "arrive"}, allowed, paired=paired, now=time.time())
    nodes.forget_device("phone-1")
    assert nodes.abilities() == {} and nodes.recent(0.0) == []
    assert nodes.event({"place": "home", "event": "arrive"}, allowed, paired=paired)[0] == 401


# ------------------------------------------------------------------ reminders that wait for a place
@pytest.mark.parametrize(("words", "text", "place", "on"), [
    ("remind me when I get home to call mom", "call mom", "home", "arrive"),
    ("remind me to call mom when I get home", "call mom", "home", "arrive"),
    ("remind me to buy milk when I leave work", "buy milk", "work", "leave"),
    ("remind me once I arrive at the office to print the slides", "print the slides", "office",
     "arrive"),
    ("remind me to stretch when I'm at the gym", "stretch", "gym", "arrive"),
    ("remind me when I get to the train station to buy a ticket", "buy a ticket",
     "train station", "arrive"),
    ("add a task to pay rent when I get home", "pay rent", "home", "arrive"),
    ("remind me when I leave work that the car needs fuel", "the car needs fuel", "work", "leave"),
])  # fmt: skip
def test_a_place_is_read_from_the_words_by_rule(words, text, place, on):
    found = asked(words)
    assert (found.text, found.due, found.place, found.place_on) == (text, None, place, on)


@pytest.mark.parametrize("words", [
    "remind me to call mom", "remind me tomorrow to call mom", "remind me what to do at home",
    "remind me to tell the office about the leak",
])  # fmt: skip
def test_words_without_a_place_have_none(words):
    found = asked(words)
    assert found is None or found.place == ""


def test_a_time_and_a_place_together_keep_the_time_and_say_so():
    found = asked("remind me to call mom tomorrow when I get home")
    assert found.due is not None and found.place == ""
    assert "a time and a place together are not kept" in found.notes[-1]


def test_read_place_finds_a_leave_and_an_arrive():
    assert read_place("as soon as I reach home").place == "home"
    assert read_place("when I leave the gym, text sam").on == "leave"
    assert read_place("I left home early") is None


def test_the_parameter_reader_hands_the_place_to_the_handler():
    assert parameters._place("place", "remind me to call mom when I get home")[0] == "arrive:home"
    assert parameters._place("place", "remind me to call mom")[0] is None


def test_a_reminder_for_a_place_not_named_says_how_to_name_it():
    with pytest.raises(PreconditionError, match="vesper places add gym"):
        tool.create("stretch", place="arrive:gym")


def test_a_reminder_for_a_named_place_is_kept_and_says_when_it_is_said():
    nodes.add_place("home")
    made = tool.create("call mom", place="arrive:home")
    assert made["reminders"][0]["due"] == "when you get home"
    assert "no phone may say where it is yet" in made["note"]
    nodes.allow("phone-1", "location")
    again = tool.create("water the plants", place="leave:home")
    assert again["reminders"][0]["due"] == "when you leave home"
    assert again["note"] == "it is said when you leave home, when your phone says so"


def test_a_place_reminder_is_said_once_and_only_for_an_event_after_it_was_made(allowed):
    with ReminderStore() as store:
        early = store.add("call mom", None, sensitivity="NORMAL", place="home", place_on="arrive")
        store.add("buy milk", None, sensitivity="NORMAL", place="work", place_on="leave")
        private = store.add("take the tablets", None, sensitivity="HIGH", place="home",
                            place_on="arrive")  # fmt: skip
    said = []
    alarm = ReminderAlarm(lambda: ReminderStore(), [said.append])
    assert alarm.check() == []  # no event yet
    nodes.event({"place": "home", "event": "arrive"}, allowed, paired=paired)
    alerts = alarm.check()
    assert {a.reminder_id for a in alerts} == {early, private}
    by_id = {a.reminder_id: a for a in alerts}
    assert by_id[early].sentence() == "Reminder: call mom."
    assert by_id[private].words is None  # a personal reminder is never said in words
    assert alarm.check() == []  # once
    with ReminderStore() as store:
        later = store.add("lock the door", None, sensitivity="NORMAL", place="home",
                          place_on="arrive")  # fmt: skip
    assert alarm.check() == []  # the arrival came before it was made
    with ReminderStore() as store:
        assert store.get(later).alerted_at is None


def test_a_reminder_store_from_before_gains_its_place_columns(tmp_path):
    import sqlite3

    path = tmp_path / "old.sqlite"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE reminders (id INTEGER PRIMARY KEY, text TEXT NOT NULL, due_at REAL,"
                 " due_has_time INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL,"
                 " status TEXT NOT NULL DEFAULT 'open', closed_at REAL,"
                 " sensitivity TEXT NOT NULL)")  # fmt: skip
    conn.execute("INSERT INTO reminders(text, created_at, sensitivity) VALUES ('x', 1, 'NORMAL')")
    conn.commit()
    conn.close()
    with ReminderStore(path) as store:
        (old,) = store.all()
        assert old.place == "" and old.as_item(datetime.now())["due"] == ""


def test_a_place_and_a_time_are_never_both_kept():
    from vesper.memory.reminders import Due

    with ReminderStore() as store, pytest.raises(ValueError):
        store.add("x", Due(datetime.now(), True), sensitivity="NORMAL", place="home",
                  place_on="arrive")  # fmt: skip


# ------------------------------------------------------------------ through the phone's way in
def _pair(app, server):
    shown = _call(server, "POST", "/api/remote/code", {}, token=app.keys.token)[1]
    return _call(server, "POST", remote.PAIR_PATH, {"code": shown["code"]},
                 headers=_phone())[1]["token"]  # fmt: skip


def test_the_phones_automation_app_says_it_arrived_through_the_tailnet(served):  # noqa: F811
    app, server, _ = served
    remote.turn_on(HOST, LOGIN)
    _pair(app, server)
    (device,) = app.pairing.ids()
    nodes.add_place("home")
    key = nodes.allow(device, "location")
    # no Origin, no Sec-Fetch: an automation app, not a page; no phone token, the node key
    headers = _phone(origin=None, sec_fetch_site=None) | {"X-Vesper-Node": key}
    status, reply = _call(server, "POST", remote.NODE_PATH, {"place": "home", "event": "arrive"},
                          headers=headers)  # fmt: skip
    assert status == 200 and reply["place"] == "home"
    wrong = _phone(origin=None, sec_fetch_site=None) | {"X-Vesper-Node": "guess"}
    assert _call(server, "POST", remote.NODE_PATH, {"place": "home", "event": "arrive"},
                 headers=wrong)[0] == 401  # fmt: skip
    funnel = headers | {"Tailscale-Funnel-Request": "?1"}
    assert _call(server, "POST", remote.NODE_PATH, {"place": "home", "event": "arrive"},
                 headers=funnel)[0] == 403  # never the public internet  # fmt: skip
    other = _phone(origin=None, sec_fetch_site=None, tailscale_user_login="x@example.com")
    assert _call(server, "POST", remote.NODE_PATH, {"place": "home", "event": "arrive"},
                 headers=other | {"X-Vesper-Node": key})[0] == 403  # fmt: skip
    assert len(nodes.recent(0.0)) == 1


def test_the_laptop_never_says_a_place(served):  # noqa: F811
    app, server, _ = served
    assert _call(server, "POST", remote.NODE_PATH, {"place": "home", "event": "arrive"},
                 token=app.keys.token)[0] == 403  # fmt: skip


def test_allowing_is_typed_at_a_terminal(monkeypatch):
    from vesper.cli import nodes as cli

    monkeypatch.setattr("sys.stdin", SimpleNamespace(isatty=lambda: False))
    assert cli._allow(SimpleNamespace(phone="phone-1", ability="location")) == cli.EXIT_FAILED
    assert nodes.abilities() == {}


def test_the_reminders_reader_module_keeps_its_default_store_scratch():
    assert "reminders" in str(reminders.default_path())
