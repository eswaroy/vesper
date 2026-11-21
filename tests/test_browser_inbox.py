"""The browser asks vesper (2026-11-21, the extension at its fullest; browser-extension.md):
the host's event channel, and the inbox `vesper ui` runs to answer it.

The host stays a relay: an event from the extension is handed to the vesper process waiting for
one on the key-locked pipe, and its reply goes back to the extension by the event's id. With no
vesper waiting, the extension is told at once that vesper ui is not running.
"""

import io
import json
import os
import threading
import time

import pytest

from test_browser_bridge import ORIGIN
from vesper.api import browserhost
from vesper.core import browserbridge, browserinbox


class Collecting(io.RawIOBase):
    """The browser's side of the host's stdout: every message the host wrote."""

    def __init__(self):
        self.seen = []

    def writable(self):
        return True

    def write(self, data):
        self.seen.append(json.loads(bytes(data)[4:]))
        return len(data)


def replies(out):
    return [m for m in out.seen if "reply_to" in m]


# ------------------------------------------------------------------ the host's side
def test_with_no_vesper_waiting_an_event_is_answered_at_once():
    out = Collecting()
    relay = browserhost.Relay(out)
    relay.received({"event": "status", "eid": "e1", "args": {}})
    assert replies(out) == [{"reply_to": "e1", "ok": False, "error": browserhost.NOT_RUNNING}]


def test_an_event_reaches_the_vesper_waiting_and_its_reply_goes_back_by_id():
    out = Collecting()
    relay = browserhost.Relay(out)
    got = []
    waiter = threading.Thread(target=lambda: got.append(relay.next_event(2.0)))
    waiter.start()
    time.sleep(0.05)
    relay.received({"event": "status", "eid": "e2", "args": {"tab": 4}})
    waiter.join(3)
    assert got == [{"eid": "e2", "event": "status", "args": {"tab": 4}}]
    relay.reply("e2", ok=True, result={"ui": True})
    assert replies(out) == [{"reply_to": "e2", "ok": True, "result": {"ui": True}}]


def test_between_two_waits_an_event_is_held_not_refused():
    out = Collecting()
    relay = browserhost.Relay(out)
    assert relay.next_event(0.01) is None  # vesper waited a moment ago and is coming back
    relay.received({"event": "status", "eid": "e3", "args": {}})
    assert replies(out) == []
    assert relay.next_event(0.5)["eid"] == "e3"


def test_an_event_without_a_name_or_id_is_dropped_and_too_many_are_refused():
    out = Collecting()
    relay = browserhost.Relay(out)
    relay.next_event(0.01)
    relay.received({"event": "", "eid": "x"})
    relay.received({"event": "status"})
    assert replies(out) == [] and relay.next_event(0.01) is None
    for number in range(browserhost.MAX_EVENTS + 1):
        relay.received({"event": "status", "eid": f"n{number}", "args": {}})
    assert replies(out)[-1] == {"reply_to": f"n{browserhost.MAX_EVENTS}", "ok": False,
                                "error": "vesper is busy: try again in a moment"}  # fmt: skip


def test_a_reply_too_large_for_chrome_is_said_not_sent():
    out = Collecting()
    relay = browserhost.Relay(out)
    relay.reply("big", ok=True, result={"text": "x" * browserhost.MAX_TO_BROWSER})
    assert replies(out) == [{"reply_to": "big", "ok": False,
                             "error": "the answer was too large for the browser"}]  # fmt: skip


class Browser:
    """background.js: answers vesper's commands, sends events, keeps the replies."""

    def __init__(self, answer=None):
        host_in, to_host = os.pipe()
        from_host, host_out = os.pipe()
        self.stdin, self.stdout = os.fdopen(host_in, "rb"), os.fdopen(host_out, "wb")
        self._writer, self._reader = os.fdopen(to_host, "wb"), os.fdopen(from_host, "rb")
        self.answer = answer or (lambda m: {"ok": True, "result": None})
        self.commands, self.replies = [], {}
        self._lock = threading.Lock()
        threading.Thread(target=self._read, daemon=True).start()
        self._send({"hello": {"browser": "chrome", "version": "2.0.0"}})

    def _send(self, message):
        with self._lock:
            browserhost.write_message(self._writer, message)

    def _read(self):
        while True:
            message = browserhost.read_message(self._reader)
            if message is None:
                return
            if "reply_to" in message:
                self.replies[message["reply_to"]] = message
                continue
            self.commands.append(message)
            self._send({"id": message["id"], **self.answer(message)})

    def event(self, name, eid, **args):
        self._send({"event": name, "eid": eid, "args": args})

    def reply_to(self, eid, timeout=5.0):
        deadline = time.monotonic() + timeout
        while eid not in self.replies and time.monotonic() < deadline:
            time.sleep(0.01)
        return self.replies.get(eid)

    def close(self):
        self._writer.close()


def run_host(monkeypatch, browser, key, tmp_path):
    monkeypatch.setattr(browserhost, "bridge_key", lambda vault=None: key)
    monkeypatch.setattr(browserhost, "hosts_dir", lambda: tmp_path / "hosts")
    thread = threading.Thread(
        target=lambda: browserhost.main([ORIGIN], stdin=browser.stdin, stdout=browser.stdout),
        daemon=True,
    )
    thread.start()
    deadline = time.monotonic() + 5
    while not browserbridge.hosts(tmp_path / "hosts") and time.monotonic() < deadline:
        time.sleep(0.02)
    return thread


# ------------------------------------------------------------------ vesper's side
def test_the_inbox_answers_the_browser_through_the_host(monkeypatch, tmp_path):
    key = os.urandom(32)
    browser = Browser()
    thread = run_host(monkeypatch, browser, key, tmp_path)
    asked = []

    def status(args):
        asked.append(args)
        return {"ui": True, "port": 47613}

    inbox = browserinbox.Inbox({"status": status}, key=key, folder=tmp_path / "hosts",
                               settings=lambda: {"shield": False}, scan_s=0.05)  # fmt: skip
    inbox.start()
    try:
        deadline = time.monotonic() + 5
        while not inbox.connected() and time.monotonic() < deadline:
            time.sleep(0.02)
        time.sleep(0.1)
        browser.event("status", "s1", tab=9)
        reply = browser.reply_to("s1")
        assert reply == {"reply_to": "s1", "ok": True, "result": {"ui": True, "port": 47613}}
        assert asked == [{"tab": 9}]
        # on connecting, vesper told the browser its settings
        assert {"command": "settings", "args": {"shield": False}} in [
            {k: m[k] for k in ("command", "args")} for m in browser.commands
        ]
        browser.event("nonsense", "s2")
        assert browser.reply_to("s2")["error"] == "vesper does not know 'nonsense'"
    finally:
        inbox.stop()
        browser.close()
        thread.join(5)


def test_a_handler_that_fails_is_said_and_the_inbox_goes_on(monkeypatch, tmp_path):
    key = os.urandom(32)
    browser = Browser()
    thread = run_host(monkeypatch, browser, key, tmp_path)

    def broken(args):
        raise ValueError("the store is locked")

    inbox = browserinbox.Inbox(
        {"status": broken, "panel": lambda args: "pong"},
        key=key,
        folder=tmp_path / "hosts",
        settings=lambda: {},
        scan_s=0.05,
    )
    inbox.start()
    try:
        deadline = time.monotonic() + 5
        while not inbox.connected() and time.monotonic() < deadline:
            time.sleep(0.02)
        time.sleep(0.1)
        browser.event("status", "b1")
        assert browser.reply_to("b1") == {"reply_to": "b1", "ok": False,
                                          "error": "ValueError: the store is locked"}  # fmt: skip
        browser.event("panel", "b2")
        assert browser.reply_to("b2")["result"] == "pong"
    finally:
        inbox.stop()
        browser.close()
        thread.join(5)


def test_changed_settings_are_told_to_the_browser_again(monkeypatch, tmp_path):
    key = os.urandom(32)
    browser = Browser()
    thread = run_host(monkeypatch, browser, key, tmp_path)
    current = {"shield": False}
    inbox = browserinbox.Inbox({}, key=key, folder=tmp_path / "hosts",
                               settings=lambda: dict(current), scan_s=0.05,
                               wait_s=0.2)  # fmt: skip
    inbox.start()
    try:
        deadline = time.monotonic() + 5
        while not inbox.connected() and time.monotonic() < deadline:
            time.sleep(0.02)
        current["shield"] = True
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not any(
            m.get("args") == {"shield": True} for m in browser.commands
        ):
            time.sleep(0.02)
        told = [m["args"] for m in browser.commands if m["command"] == "settings"]
        assert told[0] == {"shield": False} and told[-1] == {"shield": True}
    finally:
        inbox.stop()
        browser.close()
        thread.join(5)


def test_without_the_key_the_inbox_starts_nothing(tmp_path):
    inbox = browserinbox.Inbox({}, key=None, folder=tmp_path, settings=dict)
    assert inbox.start() is inbox and not inbox.connected()
    inbox.stop()


@pytest.mark.parametrize("name", ["__events__", "__reply__"])
def test_a_browser_cannot_name_the_hosts_own_commands(name):
    """The host's two commands come from vesper on the pipe; an event of that name is just an
    event vesper does not know."""
    assert name not in browserinbox.EVENTS
