"""The browser bridge (2026-10-24, stage 2 of the task runner; documents/task-runner.md): Chrome's
framing, the host's relay, its named pipe locked by the bridge key, the client, setting it up
and taking it away, and the extension it serves."""

import base64
import hashlib
import io
import json
import os
import struct
import threading
import time

import pytest

from fakes import InMemoryBackend
from vesper.api import browserhost
from vesper.cli import browser as browser_cli
from vesper.cli.main import main as cli_main
from vesper.core import browserbridge
from vesper.safety.secrets import SecretsVault

ORIGIN = f"chrome-extension://{browserhost.EXTENSION_ID}/"


def vault() -> SecretsVault:
    return SecretsVault(InMemoryBackend())


# ------------------------------------------------------------------ Chrome's framing
def test_a_message_crosses_in_chromes_framing():
    stream = io.BytesIO()
    browserhost.write_message(stream, {"id": "1", "command": "tabs", "args": {}})
    raw = stream.getvalue()
    assert struct.unpack("<I", raw[:4])[0] == len(raw) - 4  # little-endian length, then JSON
    stream.seek(0)
    assert browserhost.read_message(stream) == {"id": "1", "command": "tabs", "args": {}}
    assert browserhost.read_message(stream) is None  # the browser closed the connection


def test_a_cut_message_ends_the_connection_and_an_enormous_one_is_refused():
    assert browserhost.read_message(io.BytesIO(b"\x05\x00")) is None
    assert browserhost.read_message(io.BytesIO(struct.pack("<I", 10) + b"{}")) is None
    with pytest.raises(ValueError):
        browserhost.read_message(io.BytesIO(struct.pack("<I", browserhost.MAX_FROM_BROWSER + 1)))
    with pytest.raises(ValueError):
        browserhost.write_message(io.BytesIO(), {"text": "x" * browserhost.MAX_TO_BROWSER})


# ------------------------------------------------------------------ the relay
class Answering(io.RawIOBase):
    """The browser's side of stdout: answers each command the moment the host writes it."""

    def __init__(self, reply):
        self.relay = None
        self.reply = reply
        self.seen = []

    def writable(self):
        return True

    def write(self, data):
        message = json.loads(bytes(data)[4:])
        self.seen.append(message)
        answer = self.reply(message)
        if answer is not None:
            self.relay.received({"id": message["id"], **answer})
        return len(data)


def relay_answering(reply):
    out = Answering(reply)
    relay = browserhost.Relay(out)
    out.relay = relay
    return relay, out


def test_each_request_gets_the_browsers_reply_to_that_request():
    relay, out = relay_answering(lambda m: {"ok": True, "result": [{"tab": 7}]})
    assert relay.ask("tabs", {}, 1.0) == {"ok": True, "result": [{"tab": 7}]}
    assert out.seen[0]["command"] == "tabs" and out.seen[0]["args"] == {}
    assert len(out.seen[0]["id"]) == 32


def test_the_browser_says_which_it_is_and_a_stray_reply_is_ignored():
    relay, _ = relay_answering(lambda m: None)
    relay.received({"hello": {"browser": "edge", "version": "1.0.0"}})
    assert relay.browser == "edge"
    relay.received({"id": "nobody-asked", "ok": True, "result": 1})  # nothing waits: nothing
    assert relay.ask("tabs", {}, 0.05) == {
        "ok": False,
        "error": "the browser did not answer in 0.05 s",
    }


def test_when_the_browser_goes_every_waiting_request_is_told_and_new_ones_refused():
    relay, _ = relay_answering(lambda m: None)
    answers = []
    asking = threading.Thread(target=lambda: answers.append(relay.ask("tabs", {}, 10.0)))
    asking.start()
    time.sleep(0.05)
    relay.read_browser(io.BytesIO())  # end of stdin: the browser closed the connection
    asking.join(2)
    assert answers == [{"ok": False, "error": "the browser closed the bridge"}]
    assert relay.closed.is_set()
    assert relay.ask("tabs", {}, 1.0)["ok"] is False


# ------------------------------------------------------------------ the host, end to end
class FakeBrowser:
    """background.js on the other end of the host's stdin and stdout (two OS pipes)."""

    def __init__(self, reply, name="edge"):
        host_in, self._to_host = os.pipe()
        self._from_host, host_out = os.pipe()
        self.stdin = os.fdopen(host_in, "rb")
        self.stdout = os.fdopen(host_out, "wb")
        self._writer = os.fdopen(self._to_host, "wb")
        self._reader = os.fdopen(self._from_host, "rb")
        self.reply, self.name, self.seen = reply, name, []
        threading.Thread(target=self._answer, daemon=True).start()
        browserhost.write_message(self._writer, {"hello": {"browser": name, "version": "1.0.0"}})

    def _answer(self):
        while True:
            message = browserhost.read_message(self._reader)
            if message is None:
                return
            self.seen.append(message)
            answer = self.reply(message)
            browserhost.write_message(self._writer, {"id": message["id"], **answer})

    def close(self):
        self._writer.close()  # the browser goes away: the host's stdin ends


def run_host(monkeypatch, browser, key):
    monkeypatch.setattr(browserhost, "bridge_key", lambda vault=None: key)
    result = []
    thread = threading.Thread(
        target=lambda: result.append(browserhost.main([ORIGIN, "--parent-window=0"],
                                                      stdin=browser.stdin, stdout=browser.stdout)),
        daemon=True,
    )  # fmt: skip
    thread.start()
    deadline = time.monotonic() + 5
    while not browserbridge.hosts() and time.monotonic() < deadline:
        time.sleep(0.02)
    return thread, result


def test_a_vesper_process_holding_the_key_asks_the_browser_through_the_host(monkeypatch):
    key = os.urandom(32)

    def reply(message):
        if message["command"] == "tabs":
            return {"ok": True, "result": [{"tab": 3, "title": "Inbox", "url": "https://x.test/"}]}
        return {"ok": False, "error": "the browser does not let extensions read this kind of page"}

    browser = FakeBrowser(reply)
    thread, result = run_host(monkeypatch, browser, key)
    [host] = browserbridge.hosts()
    assert host.browser == "edge" and host.pid == os.getpid()
    assert host.pipe.startswith(browserbridge.PIPE_PREFIX)
    with browserbridge.connect(key=key) as bridge:
        assert bridge.ask("tabs", timeout=5) == [{"tab": 3, "title": "Inbox",
                                                  "url": "https://x.test/"}]  # fmt: skip
        with pytest.raises(browserbridge.BridgeError, match="does not let extensions read"):
            bridge.ask("snapshot", timeout=5, tab=3)
    assert browser.seen[1] == {"id": browser.seen[1]["id"], "command": "snapshot",
                               "args": {"tab": 3}}  # fmt: skip
    browser.close()
    thread.join(5)
    assert result == [0]
    assert browserbridge.hosts() == []  # the host took its record away with it


def test_a_process_without_the_key_is_refused_by_the_pipe(monkeypatch):
    browser = FakeBrowser(lambda m: {"ok": True, "result": "should never be asked"})
    thread, _ = run_host(monkeypatch, browser, os.urandom(32))
    with pytest.raises(browserbridge.BridgeError, match="AuthenticationError"):
        browserbridge.connect(key=os.urandom(32))
    assert browser.seen == []
    browser.close()
    thread.join(5)


def test_the_host_serves_only_vespers_extension_started_by_the_browser():
    other = "chrome-extension://abcdefghijklmnopabcdefghijklmnop/"
    assert browserhost.main([other], stdin=io.BytesIO(), stdout=io.BytesIO()) == 2
    assert browserhost.main([], stdin=io.BytesIO(), stdout=io.BytesIO()) == 2


def test_without_a_key_the_host_serves_nobody_and_ends_with_the_browser():
    assert browserhost.main([ORIGIN], stdin=io.BytesIO(), stdout=io.BytesIO()) == 1
    assert browserbridge.hosts() == []


# ------------------------------------------------------------------ the client
def write_host(folder, pid, browser="chrome", started=1.0, pipe=None):
    folder.mkdir(parents=True, exist_ok=True)
    pipe = pipe or f"{browserbridge.PIPE_PREFIX}{pid}-ab12cd34"
    (folder / f"{pid}.json").write_text(
        json.dumps({"pid": pid, "pipe": pipe, "browser": browser, "started": started}),
        encoding="utf-8",
    )


def test_only_running_hosts_are_listed_newest_first(tmp_path):
    folder = tmp_path / "hosts"
    write_host(folder, 11, "chrome", started=1.0)
    write_host(folder, 12, "edge", started=2.0)
    write_host(folder, 13, "brave", started=3.0)  # its process has gone
    write_host(folder, 14, pipe=r"\\.\pipe\someone-else")  # not a bridge pipe
    (folder / "15.json").write_text("{not json", encoding="utf-8")
    found = browserbridge.hosts(folder, alive=lambda pid: pid != 13)
    assert [(h.pid, h.browser) for h in found] == [(12, "edge"), (11, "chrome")]


def test_a_command_with_its_own_command_argument_reaches_the_browser():
    """act's own argument is called command: Bridge.ask's name for the command must not take
    it (found 2026-10-24 by browser.act's tests: every click raised TypeError)."""
    sent = []

    class Pipe:
        def send(self, message):
            sent.append(message)

        def poll(self, timeout):
            return True

        def recv(self):
            return {"ok": True, "result": {"done": 1}}

        def close(self):
            pass

    bridge = browserbridge.Bridge(Pipe(), browserbridge.Host(1, "pipe", "chrome", 0.0))
    assert bridge.ask("act", tab=2, command={"kind": "click", "id": 3}) == {"done": 1}
    assert sent == [{"command": "act", "args": {"tab": 2, "command": {"kind": "click", "id": 3}},
                     "timeout": 15.0}]  # fmt: skip


def test_connecting_says_what_is_missing():
    with pytest.raises(browserbridge.BridgeError, match="vesper browser setup"):
        browserbridge.connect()  # no key in the vault
    with pytest.raises(browserbridge.BridgeError, match="is it loaded in your browser"):
        browserbridge.connect(key=b"k" * 32, found=[])


def test_the_browser_in_front_is_asked_first(monkeypatch):
    tried = []

    def client(pipe, family, authkey):
        tried.append(pipe)
        raise ConnectionRefusedError

    import multiprocessing.connection

    monkeypatch.setattr(multiprocessing.connection, "Client", client)
    chrome = browserbridge.Host(1, browserbridge.PIPE_PREFIX + "1", "chrome", 2.0)
    edge = browserbridge.Host(2, browserbridge.PIPE_PREFIX + "2", "edge", 1.0)
    with pytest.raises(browserbridge.BridgeError, match="ConnectionRefusedError"):
        browserbridge.connect("edge", key=b"k" * 32, found=[chrome, edge])
    assert tried == [edge.pipe, chrome.pipe]


# ------------------------------------------------------------------ setting it up
def test_setup_writes_the_key_the_host_files_and_every_browsers_registry_value(tmp_path):
    secrets = vault()
    folder = tmp_path / "browser"
    status = browserbridge.setup(secrets, folder=folder, python=tmp_path / "py" / "python.exe")
    launcher, manifest = browserbridge.files(folder)
    assert status["key"] and status["files"]
    assert status["registered"] == ["Chrome", "Edge", "Comet", "Brave", "Chromium"]
    assert status["connected"] == []
    key = secrets.require([browserhost.KEY_NAME])[browserhost.KEY_NAME].reveal()
    assert len(bytes.fromhex(key)) == 32
    text = launcher.read_text(encoding="utf-8")
    assert f'"{tmp_path / "py" / "python.exe"}" -I -m vesper.api.browserhost %*' in text
    written = json.loads(manifest.read_text(encoding="utf-8"))
    assert written["name"] == "com.vesper.bridge" and written["type"] == "stdio"
    assert written["path"] == str(launcher)
    assert written["allowed_origins"] == [ORIGIN]  # vesper's extension, and only it
    browserbridge.setup(secrets, folder=folder)
    again = secrets.require([browserhost.KEY_NAME])[browserhost.KEY_NAME].reveal()
    assert again == key  # a second setup keeps the key a connected browser already uses


def test_remove_takes_every_part_away(tmp_path):
    secrets = vault()
    folder = tmp_path / "browser"
    browserbridge.setup(secrets, folder=folder)
    browserbridge.remove(secrets, folder=folder)
    status = browserbridge.status(secrets, folder=folder)
    assert status["key"] is False and status["files"] is False and status["registered"] == []
    browserbridge.remove(secrets, folder=folder)  # twice: nothing left to take, no error


def test_a_key_that_is_not_hex_is_replaced_by_setup(tmp_path):
    secrets = vault()
    secrets.set(browserhost.KEY_NAME, "not-a-hex-key")
    assert browserhost.bridge_key(secrets) is None
    browserbridge.setup(secrets, folder=tmp_path / "browser")
    assert browserhost.bridge_key(secrets) is not None


# ------------------------------------------------------------------ the command
def test_the_command_sets_up_shows_and_removes(monkeypatch, capsys):
    secrets = vault()
    monkeypatch.setattr(browser_cli, "vault_factory", lambda: secrets)
    assert cli_main(["browser", "setup"]) == 0
    out = capsys.readouterr().out
    assert "Load unpacked" in out and str(browserbridge.EXTENSION_DIR) in out
    assert browserhost.EXTENSION_ID in out
    assert cli_main(["browser", "status", "--json"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["key"] is True and shown["connected"] == []
    assert "Chrome" in shown["registered"]
    assert key_value(secrets) not in json.dumps(shown)  # never the key itself
    assert cli_main(["browser", "status"]) == 0
    assert "no browser is connected" in capsys.readouterr().out
    assert cli_main(["browser", "remove"]) == 0
    assert browserbridge.status(secrets)["key"] is False


def key_value(secrets):
    return secrets.require([browserhost.KEY_NAME])[browserhost.KEY_NAME].reveal()


# ------------------------------------------------------------------ the extension
def manifest():
    return json.loads((browserbridge.EXTENSION_DIR / "manifest.json").read_text(encoding="utf-8"))


def test_the_extensions_key_gives_the_id_the_host_allows():
    digest = hashlib.sha256(base64.b64decode(manifest()["key"])).hexdigest()[:32]
    assert "".join("abcdefghijklmnop"[int(c, 16)] for c in digest) == browserhost.EXTENSION_ID


def test_the_extension_asks_for_these_permissions_and_runs_only_when_vesper_asks():
    found = manifest()
    assert found["manifest_version"] == 3
    assert found["permissions"] == [
        "nativeMessaging",
        "tabs",
        "scripting",
        "storage",
        "contextMenus",
        "sidePanel",
        "tabGroups",
        "alarms",
    ]
    assert found["optional_permissions"] == ["downloads"]
    # injected into a tab only for vesper's request, or registered while the owner's switch is on
    assert "content_scripts" not in found
    assert "externally_connectable" not in found  # no web page can message it
    background = (browserbridge.EXTENSION_DIR / "background.js").read_text(encoding="utf-8")
    assert "connectNative(HOST)" in background and 'HOST = "com.vesper.bridge"' in background
    assert "fetch(" not in background and "XMLHttpRequest" not in background  # sends nothing
