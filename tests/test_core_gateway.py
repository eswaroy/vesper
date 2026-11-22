"""vesper core (2026-11-22; core/gateway.py, cli/core.py, documents/vesper-core.md): one always-on
process owns the alarms; a front door opened while it runs attaches to it, and starts its own
alarms again when it stops. Real sockets on 127.0.0.1; no session, no sound."""

import contextlib
import threading
import time
from types import SimpleNamespace

import pytest

from vesper.cli import core as core_cli
from vesper.core import alarms, gateway, voices


def wait_for(condition, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.02)
    return False


# ------------------------------------------------------------------ who may call it
def headers(port, sent="t", **extra):
    found = {"host": f"127.0.0.1:{port}", gateway.HEADER.lower(): sent}
    found.update(extra)
    return found


def test_only_this_machines_vesper_with_the_token_reaches_the_core():
    assert gateway.refusal("/status", headers(5), "t", 5) is None
    assert gateway.refusal("/status", headers(5, host="evil.example"), "t", 5) == 403
    assert gateway.refusal("/status", headers(5, origin="http://127.0.0.1:5"), "t", 5) == 403
    assert gateway.refusal("/status", headers(5, **{"sec-fetch-site": "same-origin"}), "t",
                           5) == 403  # fmt: skip
    assert gateway.refusal("/status", headers(5, sent="wrong"), "t", 5) == 401
    assert gateway.refusal("/anything", headers(5), "t", 5) == 404


def test_one_core_at_a_time(tmp_path):
    first = gateway.take(tmp_path)
    assert first is not None and gateway.take(tmp_path) is None
    first.release()
    again = gateway.take(tmp_path)
    assert again is not None
    again.release()


# ------------------------------------------------------------------ what it hands out
@pytest.fixture
def served(tmp_path):
    said = []
    relay = gateway.Relay(fallback_say=said.append)
    stopped = threading.Event()
    server = gateway.Server(relay, status=lambda: {"alarms": ["ReminderAlarm"]},
                            on_stop=stopped.set).start()  # fmt: skip
    info = gateway.Info(gateway.os.getpid(), server.port, server.token, time.time())
    gateway.write_info(info)
    try:
        yield SimpleNamespace(relay=relay, server=server, info=info, said=said, stopped=stopped)
    finally:
        server.stop()


def link(served, *, say=None, page=None, local=None, name="ui"):
    return gateway.Subscription(name=name, say=say, page=page,
                                local=local or (lambda: ([], [])),
                                find=lambda: served.info).start()  # fmt: skip


def test_the_core_is_found_only_while_it_answers(served):
    assert gateway.running() == served.info
    assert gateway.ask(served.info, "/status")["alarms"] == ["ReminderAlarm"]
    served.server.stop()
    assert gateway.running() is None  # its file is still there; nothing answers on its port


def test_a_notice_is_said_by_the_newest_front_door_that_can_speak_and_shown_on_every_page(
    served, monkeypatch,
):  # fmt: skip
    monkeypatch.setattr(gateway, "PING_S", 0.1)  # a closed front door is noticed quickly
    tray_said, ui_said, ui_shown, voice_shown = [], [], [], []
    tray = link(served, say=tray_said.append, name="tray")
    assert wait_for(tray.attached.is_set)
    time.sleep(0.05)
    ui = link(served, say=ui_said.append, page=ui_shown.append, name="ui")
    assert wait_for(ui.attached.is_set)
    assert wait_for(lambda: served.relay.counts()["clients"] == 2)
    served.relay.say("Your reminder is due: call the bank.")
    served.relay.page({"type": "reminder", "title": "Reminder"})
    assert wait_for(lambda: ui_said and ui_shown)
    assert ui_said == ["Your reminder is due: call the bank."] and tray_said == []
    assert ui_shown == [{"type": "reminder", "title": "Reminder"}] and voice_shown == []
    assert served.said == []  # a front door said it: the core stayed quiet
    ui.stop()
    tray.stop()
    assert wait_for(lambda: served.relay.counts()["clients"] == 0)
    served.relay.say("Nobody is attached.")
    assert served.said == ["Nobody is attached."]  # then the core says it itself


def test_a_front_door_starts_its_own_alarms_when_the_core_goes_and_stops_them_when_it_returns(
    served, monkeypatch,
):  # fmt: skip
    monkeypatch.setattr(gateway, "RETRY_S", 0.05)
    started, stopped = [], []

    class Alarm:
        def stop(self):
            stopped.append(1)

    def local():
        started.append(1)
        return [Alarm()], []

    present = {"info": served.info}
    sub = gateway.Subscription(name="tray", say=None, page=None, local=local,
                               find=lambda: present["info"]).start()  # fmt: skip
    assert wait_for(sub.attached.is_set) and not sub.local_running
    present["info"] = None
    served.server.stop()
    assert wait_for(lambda: sub.local_running) and started == [1]
    relay = gateway.Relay()
    again = gateway.Server(relay, status=dict, on_stop=lambda: None).start()
    present["info"] = gateway.Info(served.info.pid, again.port, again.token, time.time())
    try:
        assert wait_for(lambda: not sub.local_running) and stopped == [1]
        assert wait_for(sub.attached.is_set)
    finally:
        sub.stop()
        again.stop()


def test_a_spoken_notice_sent_to_a_front_door_that_just_closed_is_said_elsewhere(served):
    client = served.relay.attach("gone", can_say=True, can_page=False)
    served.relay.say("Stand-up in ten minutes.")
    assert client.queue.get_nowait() == {"type": "say", "text": "Stand-up in ten minutes."}
    served.relay.detach(client)
    served.relay.say("Stand-up in ten minutes.")  # what the server does when its write fails
    assert served.said == ["Stand-up in ten minutes."]


def test_stop_asked_of_the_core_reaches_it(served):
    assert gateway.ask(served.info, "/stop", method="POST") == {"stopping": True}
    assert served.stopped.wait(2)


# ------------------------------------------------------------------ the front doors
def test_with_the_core_running_a_front_door_attaches_instead_of_starting_alarms(monkeypatch):
    info = gateway.Info(1, 2, "t", 0.0)
    monkeypatch.setattr(gateway, "running", lambda *a, **k: info)
    monkeypatch.setattr(alarms, "_start_local",
                        lambda *a, **k: pytest.fail("the core owns the alarms"))  # fmt: skip
    monkeypatch.setattr(gateway.Subscription, "start", lambda self: self)
    running, problems = alarms.start_alarms(object(), say=print, name="tray")
    assert problems == [] and len(running) == 1
    assert isinstance(running[0], gateway.Subscription) and running[0].name == "tray"


def test_without_a_core_or_inside_it_the_alarms_start_here(monkeypatch):
    calls = []
    monkeypatch.setattr(alarms, "_start_local", lambda *a, **k: calls.append(k) or ([], []))
    monkeypatch.setattr(gateway, "running", lambda *a, **k: None)
    alarms.start_alarms(object(), say=print)
    monkeypatch.setattr(gateway, "running",
                        lambda *a, **k: pytest.fail("the core never asks for itself"))  # fmt: skip
    monkeypatch.setattr(gateway, "IN_CORE", True)
    alarms.start_alarms(object(), say=print)
    assert len(calls) == 2


# ------------------------------------------------------------------ the core itself
class Writer:
    def __init__(self):
        self.rows = []

    def submit(self, record):
        self.rows.append(record)

    def flush(self):
        pass


def test_the_core_starts_its_alarms_triggers_and_services_once_and_stops_them_all(monkeypatch):
    writer = Writer()
    session = SimpleNamespace(writer=writer)

    @contextlib.contextmanager
    def opened():
        yield session

    events = []

    class Part:
        def __init__(self, name):
            self.name = name

        def stop(self):
            events.append(f"stop {self.name}")

    def start_local(writer_, *, say=None, page=None, name="x"):
        assert gateway.IN_CORE and say is not None and page is not None
        return [Part("alarms")], ["calendar alerts: SignedOut"]

    monkeypatch.setattr(alarms, "start_alarms", start_local)
    import vesper.cli.triggers as triggers_cli

    monkeypatch.setattr(triggers_cli, "start_triggers", lambda s: Part("triggers"))
    monkeypatch.setattr(core_cli, "SERVICES", [("orders", lambda s, relay: Part("orders"))])
    stop = threading.Event()
    core = core_cli.Core(stop, open_session=opened)
    assert core.start() is None
    try:
        assert gateway.running() is None  # inside the core it never looks for itself
        info = gateway.read_info()
        assert info is not None and info.port == core.server.port
        state = gateway.ask(info, "/status")
        assert state["alarms"] == ["Part"] and state["services"] == ["orders"]
        assert state["problems"] == ["calendar alerts: SignedOut"]
        assert core_cli.Core(threading.Event(), open_session=opened).start() == (
            "vesper core is already running (vesper core status)")  # fmt: skip
    finally:
        core.stop()
    assert events == ["stop orders", "stop triggers", "stop alarms"]
    assert gateway.read_info() is None and not gateway.IN_CORE
    executed = [row.executed for row in writer.rows]
    assert executed == ["maintenance.core_start", "maintenance.core_stop"]
    assert all(row.raw_text in ("core start", "core stop") for row in writer.rows)


def test_starting_at_sign_in_is_typed_and_off_until_then(monkeypatch, capsys):
    from vesper.capabilities.actions import signin

    args = SimpleNamespace(state="on")
    monkeypatch.setattr("sys.stdin", SimpleNamespace(isatty=lambda: False))
    assert core_cli._startup(args) == core_cli.EXIT_FAILED
    assert signin.core_registered() is None
    monkeypatch.setattr("sys.stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr("builtins.input", lambda prompt: "y")
    assert core_cli._startup(args) == 0
    assert "core run" in signin.core_registered() and signin.registered() is None
    assert core_cli._startup(SimpleNamespace(state="off")) == 0
    assert signin.core_registered() is None


# ------------------------------------------------------------------ a voice that follows
def test_a_long_running_speaker_follows_the_choice_from_its_next_line():
    made, said = [], []

    class Speaker:
        def __init__(self, n):
            self.n = n
            self.closed = False

        def say(self, text):
            said.append((self.n, text))

        def close(self):
            self.closed = True

    choice = {"voice": "kokoro:bf_emma"}

    def make():
        made.append(Speaker(len(made)))
        return made[-1]

    speaker = voices.Following(make, mark=lambda: choice["voice"])
    speaker.say("one")
    choice["voice"] = "windows:ravi"
    speaker.say("two")
    speaker.say("three")
    assert said == [(0, "one"), (1, "two"), (1, "three")]
    assert made[0].closed and not made[1].closed and len(made) == 2
