"""Windows settings pages, an app's own search, and the system's switches (2026-10-24, stage 1 of
the task runner: core/systemwords.py, capabilities/actions/system.py). A stand-in backend: no
test touches a radio, a speaker, the screen or the registry."""

import pytest

from vesper.capabilities.actions import system
from vesper.capabilities.actions.filesystem import PlanError
from vesper.core import systemwords
from vesper.safety import confirm
from vesper.verify.checks.actions import app_link_opened_as_asked, setting_took_effect
from vesper.verify.contract import CheckContext

CONTEXT = CheckContext(spec=None)


class FakeSystem:
    def __init__(self):
        self.radios = {"bluetooth": "off", "wifi": "on"}
        self.level, self.muted, self.bright, self.mode = 44, False, 41, "dark"
        self.opened: list[str] = []
        self.keys: list[str] = []
        self.schemes = {"ms-settings", "spotify", "ms-windows-store"}

    def radio(self, kind, state=""):
        if state:
            self.radios[kind] = state
        return self.radios.get(kind, "none")

    def volume(self, level=None, mute=None):
        if level is not None:
            self.level = level
        if mute is not None:
            self.muted = mute
        return self.level, self.muted

    def brightness(self, level=None):
        if level is not None:
            self.bright = level
        return self.bright

    def theme(self, mode=""):
        if mode:
            self.mode = mode
        return self.mode

    def media(self, key):
        self.keys.append(key)

    def open_link(self, link):
        self.opened.append(link)

    def registered(self, scheme):
        return scheme in self.schemes


@pytest.fixture
def fake(monkeypatch):
    stand_in = FakeSystem()
    monkeypatch.setattr(system, "backend", stand_in)
    return stand_in


def run(handler, **params):
    plan = handler.plan(**params)
    return plan, handler.apply(plan, journal=None, trace_id="t")


# ------------------------------------------------------------------ the words
@pytest.mark.parametrize(("words", "uri"), [
    ("open bluetooth settings", "ms-settings:bluetooth"),
    ("show me the display settings", "ms-settings:display"),
    ("take me to windows update", "ms-settings:windowsupdate"),
    ("open settings", "ms-settings:"),
    ("open settings for sound", "ms-settings:sound"),
    ("show me the night light settings", "ms-settings:nightlight"),
])  # fmt: skip
def test_a_settings_page_is_read_by_name(words, uri):
    assert systemwords.settings_page(words).uri == uri


@pytest.mark.parametrize("words", ["open weird settings", "how do I change the display settings",
                                   "change the settings in this document"])  # fmt: skip
def test_what_is_not_a_settings_page_never_opens_one(words):
    assert systemwords.settings_page(words) is None


@pytest.mark.parametrize(("words", "kind", "value", "level"), [
    ("turn on bluetooth", "bluetooth", "on", None),
    ("can you turn off the wifi", "wifi", "off", None),
    ("turn bluetooth off", "bluetooth", "off", None),
    ("set the volume to 30%", "volume", "set", 30),
    ("volume to 75", "volume", "set", 75),
    ("max volume", "volume", "set", 100),
    ("turn up the volume", "volume", "up", None),
    ("mute", "volume", "mute", None),
    ("unmute the sound", "volume", "unmute", None),
    ("set brightness to 50%", "brightness", "set", 50),
    ("dim the screen", "brightness", "down", None),
    ("pause the music", "media", "play_pause", None),
    ("stop the music", "media", "stop", None),
    ("next song", "media", "next", None),
    ("previous track", "media", "previous", None),
    ("switch to dark mode", "theme", "dark", None),
    ("turn off dark mode", "theme", "light", None),
])  # fmt: skip
def test_a_switch_is_read_with_what_to_do(words, kind, value, level):
    assert systemwords.control(words) == systemwords.Control(kind, value, level)


NO_SWITCH = ["turn it up", "set volume to 300", "turn on the lights", "how do I turn on bluetooth",
             "why is my wifi slow"]  # fmt: skip


@pytest.mark.parametrize("words", NO_SWITCH)
def test_what_names_no_switch_and_what_to_do_sets_nothing(words):
    assert systemwords.control(words) is None


def test_an_apps_search_is_read_and_its_link_built():
    found = systemwords.app_search("play lofi beats on spotify")
    assert (found.app, found.query, found.play) == ("spotify", "lofi beats", True)
    assert found.link() == "spotify:search:lofi%20beats"
    store = systemwords.app_search("search the microsoft store for vlc")
    assert store.link() == "ms-windows-store://search/?query=vlc"
    assert systemwords.app_search("search for vlc") is None


# ------------------------------------------------------------------ the actions
def test_a_settings_page_opens_by_its_link_and_the_check_holds(fake):
    plan, result = run(system.open_settings, uri="ms-settings:bluetooth")
    assert plan.changes[0].text == "Bluetooth settings in Windows Settings (ms-settings:bluetooth)"
    assert fake.opened == ["ms-settings:bluetooth"]
    assert app_link_opened_as_asked(result, {"uri": "ms-settings:bluetooth"}, CONTEXT).passed
    with pytest.raises(PlanError, match="not a settings page"):
        system.plan_settings("ms-settings:../../evil")


def test_an_apps_search_opens_only_when_the_app_is_installed_and_the_words_may_leave(fake):
    plan, result = run(system.search_app, app="spotify", query="lofi beats", play=True)
    assert "pressing play is the next step" in plan.changes[0].text
    assert fake.opened == ["spotify:search:lofi%20beats"]
    params = {"app": "spotify", "query": "lofi beats", "play": True}
    assert app_link_opened_as_asked(result, params, CONTEXT).passed
    fake.schemes.discard("spotify")
    with pytest.raises(PlanError, match="not installed"):
        system.plan_app_search("spotify", "lofi")
    fake.schemes.add("spotify")
    with pytest.raises(PlanError, match="look personal"):
        system.plan_app_search("spotify", "someone@example.com playlist")


@pytest.mark.parametrize(("params", "reads", "said"), [
    ({"setting": "bluetooth", "action": "on"}, ("radios", "bluetooth", "on"),
     "turn Bluetooth on (off now)"),
    ({"setting": "volume", "action": "set", "level": 30}, ("level", None, 30),
     "set the volume to 30% (44% now)"),
    ({"setting": "volume", "action": "up"}, ("level", None, 54), "turn the volume up (44% now)"),
    ({"setting": "volume", "action": "mute"}, ("muted", None, True), "mute the sound (44% now)"),
    ({"setting": "brightness", "action": "down"}, ("bright", None, 31),
     "turn the screen's brightness down (41% now)"),
    ({"setting": "theme", "action": "light"}, ("mode", None, "light"),
     "switch Windows to light mode (dark now)"),
])  # fmt: skip
def test_a_switch_is_set_shown_with_its_state_and_read_back(fake, params, reads, said):
    plan, result = run(system.control, **params)
    assert plan.changes[0].operation == "set" and plan.changes[0].text == said
    attribute, key, value = reads
    current = getattr(fake, attribute)
    assert (current[key] if key else current) == value
    assert setting_took_effect(result, params, CONTEXT).passed, result


def test_a_media_key_is_pressed_and_said_as_unreadable(fake):
    _, result = run(system.control, setting="media", action="next")
    assert fake.keys == ["next"] and setting_took_effect(result, {}, CONTEXT).passed


def test_a_change_already_made_is_said_not_made(fake):
    with pytest.raises(PlanError, match="already on"):
        system.plan_control("wifi", "on")
    with pytest.raises(PlanError, match="already dark"):
        system.plan_control("theme", "dark")


def test_a_radio_the_machine_lacks_is_refused(fake):
    fake.radios.pop("bluetooth")
    with pytest.raises(PlanError, match="no Bluetooth radio"):
        system.plan_control("bluetooth", "on")


def test_a_failure_is_reported_and_its_check_fails(fake, monkeypatch):
    def broken(kind, state=""):
        if state:
            raise PlanError("Windows refused to change it (DeniedByUser)")
        return "off"

    monkeypatch.setattr(fake, "radio", broken)
    _, result = run(system.control, setting="bluetooth", action="on")
    assert result["changed"] == [] and "DeniedByUser" in result["said"]
    assert not setting_took_effect(result, {}, CONTEXT).passed


def test_the_gate_lists_a_switch_as_acting_and_promises_no_vesper_undo():
    assert "set" in confirm.IN_APP_OPERATIONS
