"""The page's views for modes, places, Signal and channels (2026-11-22; api/views.py,
static/views.js, api/menu.py): each reads its state on the server, behind the page's token; Places
is the laptop's only, like pairing; every change stays a command to copy, never a button. Scratch
settings, a real page server on 127.0.0.1, no Tailscale, no Signal, no phone."""

import json
import re
from pathlib import Path
from types import SimpleNamespace

import test_remote
from test_ui_server import _call, served  # noqa: F401 - the fixture
from vesper.api import menu, remote
from vesper.core import channels, gateway, modes, nodes, signalchannel, telegramchannel

STATIC = Path(__file__).parents[1] / "src" / "vesper" / "api" / "static"
VIEWS = ("modes", "places", "signal", "telegram", "channels")


def got(server, path, token):
    reply, body = _call(server, "GET", path, token=token)
    return reply.status, json.loads(body)


def test_each_view_answers_only_with_the_pages_token(served):  # noqa: F811
    app, server = served
    for name in VIEWS:
        assert _call(server, "GET", f"/api/{name}")[0].status == 401
        status, body = got(server, f"/api/{name}", app.keys.token)
        assert status == 200 and "commands" in body


def test_the_modes_view_says_the_current_mode_what_each_holds_and_the_bindings(served):  # noqa: F811
    app, server = served
    modes.use("personal")
    modes.bind("signal", "work")
    _, body = got(server, "/api/modes", app.keys.token)
    assert body["current"] == "personal" and body["bound"] == {"signal": "work"}
    shown = {m["name"]: m for m in body["modes"]}
    assert "gh.*" in shown["personal"]["without"] and shown["personal"]["memory"] == "global"
    # only what works as copied, from here: the other modes, off, and unbinding signal
    assert body["commands"] == ["vesper mode use work", "vesper mode use off",
                                "vesper mode bind signal off"]  # fmt: skip
    assert all("<" in line for line in body["how"])  # your own choices: never a copy button


def test_the_places_view_names_places_phones_events_and_waiting_reminders(served, monkeypatch):  # noqa: F811
    from vesper.memory.reminders import ReminderStore

    app, server = served
    nodes.add_place("home")
    monkeypatch.setattr(remote.Pairing, "listing",
                        lambda self: [{"id": "phone-1", "paired": 1.0, "used": 2.0}])  # fmt: skip
    monkeypatch.setattr(remote.Pairing, "ids", lambda self: {"phone-1"})
    key = nodes.allow("phone-1", "location", now=3.0)
    nodes.event({"place": "home", "event": "arrive"}, key, paired=lambda: {"phone-1"})
    with ReminderStore() as store:
        store.add("call mom", None, sensitivity="NORMAL", place="home", place_on="arrive")
        store.add("take the tablets", None, sensitivity="HIGH", place="home", place_on="leave")
    _, body = got(server, "/api/places", app.keys.token)
    assert body["places"] == ["home"]
    assert body["phones"] == [{"id": "phone-1", "paired": 1.0, "used": 2.0, "location": True,
                               "since": 3.0, "command": "vesper nodes deny phone-1"}]  # fmt: skip
    assert "PHONE" not in json.dumps(body["commands"])  # only commands that work as copied
    assert [(e["place"], e["event"]) for e in body["events"]] == [("home", "arrive")]
    assert {"id": 1, "when": "when you get home", "text": "call mom"} in body["waiting"]
    assert {"id": 2, "when": "when you leave home", "text": None} in body["waiting"]  # private
    assert key not in json.dumps(body) and "hash" not in json.dumps(body)


def test_the_places_view_is_never_shown_to_the_phone(monkeypatch):
    """Phones' ids and abilities are pairing's business: the laptop's only (api/remote)."""
    settings = remote.Settings(test_remote.HOST, test_remote.LOGIN, 500.0)
    pairing = remote.Pairing()
    refused = remote.refusal("/api/places", test_remote.tailnet(), pairing, settings)
    assert refused is not None and refused[0] == 403 and "on the laptop" in refused[1]
    views = (STATIC / "views.js").read_text(encoding="utf-8")
    assert 'places: { title: "Places", open: showPlaces, laptopOnly: true }' in views


def test_the_signal_view_says_its_state_and_what_vesper_core_read(served, monkeypatch):  # noqa: F811
    app, server = served
    _, body = got(server, "/api/signal", app.keys.token)
    assert body["state"].startswith("not set up") and body["live"] is None and not body["core"]
    signalchannel.save(number="+15550000001", on=True)
    monkeypatch.setattr(signalchannel, "installed", lambda: "")
    monkeypatch.setattr(gateway, "running", lambda: gateway.Info(1, 2, "t", 0.0))
    live = {"running": True, "read": 3, "answered": 2, "withheld": 1, "restarts": 0,
            "problem": ""}  # fmt: skip
    monkeypatch.setattr(gateway, "ask", lambda info, path, **k: {"service_state": {"signal": live}})
    channels.refused("signal", "stranger")
    _, body = got(server, "/api/signal", app.keys.token)
    assert body["state"] == "on" and body["number"] == "+15•••••0001" and body["live"] == live
    assert body["turned_away"] == {"stranger": 1} and "stranger" in body["reasons"]
    assert "+15550000001" not in json.dumps(body)  # the number is never shown whole


def test_the_telegram_view_says_its_state_and_never_an_id(served, monkeypatch):  # noqa: F811
    app, server = served
    _, body = got(server, "/api/telegram", app.keys.token)
    assert body["state"].startswith("not bound") and body["live"] is None
    telegramchannel.save(owner_id=987654321, on=True, bot="my_vesper_bot", share_off=["calendar"])
    live = {"running": True, "read": 3, "answered": 2, "withheld": 1, "problem": ""}
    monkeypatch.setattr(gateway, "running", lambda: gateway.Info(1, 2, "t", 0.0))
    monkeypatch.setattr(gateway, "ask",
                        lambda info, path, **k: {"service_state": {"telegram": live}})  # fmt: skip
    _, body = got(server, "/api/telegram", app.keys.token)
    assert (body["state"], body["bot"], body["live"]) == ("on", "my_vesper_bot", live)
    assert body["share"] == {"calendar": False, "reminders": True, "projects": True}
    assert "987654321" not in json.dumps(body)
    assert "vesper telegram share calendar on" in body["commands"]


def test_the_channels_view_lists_every_way_in(served, monkeypatch):  # noqa: F811
    monkeypatch.setattr("vesper.core.browserbridge.registered", lambda *a, **k: [])
    app, server = served
    _, body = got(server, "/api/channels", app.keys.token)
    assert [c["name"] for c in body["channels"]] == ["page", "phone", "signal", "telegram",
                                                     "mcp", "browser", "voice"]  # fmt: skip


def test_vesper_core_reports_each_services_own_counts():
    from vesper.cli.core import Core

    core = Core(SimpleNamespace())
    core.services = [("signal", SimpleNamespace(status=lambda: {"read": 4})),
                     ("standing orders", SimpleNamespace())]  # fmt: skip
    assert core.status()["service_state"] == {"signal": {"read": 4}}


def test_the_menu_says_each_views_state_and_places_only_on_the_laptop(monkeypatch):
    monkeypatch.setattr("vesper.core.browserbridge.registered", lambda *a, **k: [])
    app = SimpleNamespace(views=None)
    laptop = menu.lines(app)
    assert laptop["modes"]["text"] == "no mode: everything offered"
    assert laptop["places"]["text"] == "no places named"
    assert laptop["signal"]["text"].startswith("not set up")
    assert laptop["channels"]["text"] == "nobody turned away this week"
    assert "places" not in menu.lines(app, phone=True)
    modes.use("work")
    nodes.add_place("home")
    assert menu.lines(app)["modes"]["text"] == "work mode"
    assert menu.lines(app)["places"] == {"text": "1 place · 0 phones may say them", "tone": "warn"}


# ------------------------------------------------------------------ the page's script
def _function(script, name):
    start = script.index(f"async function {name}()")
    return script[start : script.index("\n}\n", start)]


def test_each_view_is_in_the_menu_the_palette_help_and_the_colon_commands():
    views = (STATIC / "views.js").read_text(encoding="utf-8")
    menu_js = (STATIC / "menu.js").read_text(encoding="utf-8")
    for name in VIEWS:
        assert re.search(rf"\n  {name}: {{ title: ", views)
        assert f'case "{name}": return VIEWS.{name}.open();' in views
        assert f'[":{name}", ' in views and f'{{ line: ":{name}", ' in menu_js
        assert f'"{name}"' in menu_js.split("const MENU_GROUPS", 1)[1].split("];", 1)[0]


def test_the_views_only_read_and_change_nothing():
    """Every change is a command to copy: these views call the server only to read."""
    views = (STATIC / "views.js").read_text(encoding="utf-8")
    for name in ("showModes", "showPlaces", "showSignal", "showTelegram", "showChannels"):
        body = _function(views, name)
        assert 'get("/api/' in body and "call(" not in body and "POST" not in body
        assert "commandLines(body, commands)" in body or "copyButton(c.switch)" in body
        assert "innerHTML" not in body


def test_every_command_a_view_shows_works_as_copied(served, monkeypatch):  # noqa: F811
    """2026-11-22: "vesper orders approve N" was typed as it stood. A view shows a command with
    its own number or id, never a placeholder in capitals."""
    from vesper.memory import orders

    monkeypatch.setattr("vesper.core.browserbridge.registered", lambda *a, **k: [])
    app, server = served
    with orders.OrderStore(key=orders.store_key()) as store:
        kept = store.add(
            "is CI passing on x/y", {"kind": "hours", "every": 1, "said": "every hour"}
        )
    _, body = got(server, "/api/orders", app.keys.token)
    assert body["orders"][0]["command"] == f"vesper orders approve {kept.id}"
    for name in ("orders", *VIEWS):
        _, shown = got(server, f"/api/{name}", app.keys.token)
        for command in shown["commands"]:
            assert not re.search(r"\b[A-Z]{1,6}\b", command.replace("vesper", "")), command


def test_each_channel_offers_its_one_next_command_as_typed(monkeypatch):
    from vesper.core.channels import next_command

    assert next_command("phone", "off") == "vesper remote on"
    assert next_command("phone", "on") == "vesper remote off"
    assert next_command("signal", "not set up (vesper signal setup)") == "vesper signal setup"
    assert next_command("signal", "not linked (vesper signal link)") == "vesper signal link"
    assert next_command("signal", "off") == "vesper signal on"
    assert next_command("browser", "not set up") == "vesper browser setup"
    assert next_command("voice", "owner check on") == "vesper voice owner off"
    assert next_command("page", "while vesper ui runs") is None
    assert next_command("mcp", "when an agent starts it") is None
    monkeypatch.setattr("vesper.core.browserbridge.registered", lambda *a, **k: [])
    for channel in channels.described():
        assert channel["command"] is None or "|" not in channel["command"]


def test_the_menu_says_how_many_standing_orders_run_and_wait():
    from vesper.memory import orders

    app = SimpleNamespace(views=None)
    assert menu.lines(app)["orders"]["text"] == "none yet"
    hourly = {"kind": "hours", "every": 1, "said": "every hour"}
    with orders.OrderStore(key=orders.store_key()) as store:
        kept = store.add("is CI passing on x/y", hourly)
        store.add("what is my battery", hourly)
        store.approve(kept.id, "gh.ci_status")
    assert menu.lines(app)["orders"] == {"text": "1 running · 1 waiting for approval",
                                         "tone": "warn"}  # fmt: skip
