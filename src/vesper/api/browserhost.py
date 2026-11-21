"""vesper's native messaging host: the bridge between the browser extension and vesper (2026-10-24,
stage 2 of the task runner; documents/task-runner.md).

Chrome (Edge, Comet, Brave) starts this program for vesper's extension, and only for it: the
host's manifest names that one extension id, and the program checks the caller Chrome passes it
as well. It speaks Chrome's native messaging on stdin and stdout (each message a 4-byte
little-endian length and UTF-8 JSON), and serves vesper's own processes on a named pipe that only
a client holding the bridge key may open (``multiprocessing.connection``'s HMAC challenge; the
key is in the vault, written by ``vesper browser setup``). Each pipe request is forwarded to the
extension with an id and answered with the extension's reply, or a timeout.

**The other way** (2026-11-21, documents/browser-extension.md): the extension may ask vesper too
(its popup, side panel, menu and shield). Such a message is an *event* (``{"event", "eid",
"args"}``); the host hands it to the vesper process waiting for one on the pipe (``vesper ui``'s
inbox, ``core/browserinbox.py``, asks ``__events__``) and writes that process's answer back to the
browser by the event's id (``__reply__``). With no vesper waiting, the browser is told at once that
vesper ui is not running: an event is never kept for later.

Nothing is logged and nothing is kept: a page's structure passes through to the vesper process
that asked. The host registers itself in ``data/browser/hosts/<pid>.json`` (the pipe's name and
which browser) while it runs, and removes that file when the browser closes the connection.
"""

import contextlib
import json
import os
import queue
import secrets
import struct
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, BinaryIO

EXTENSION_ID = "jeeoaehppbaifdfcmcnodibmaganhohg"  # from the public key in the manifest
HOST_NAME = "com.vesper.bridge"
KEY_NAME = "browser_bridge_key"
MAX_TO_BROWSER = 1024 * 1024  # Chrome's own limit for a message from the host
MAX_FROM_BROWSER = 64 * 1024 * 1024
EVENTS_COMMAND = "__events__"  # vesper's inbox: the next event from the browser, or none
REPLY_COMMAND = "__reply__"  # vesper's inbox: its answer to one event
NOT_RUNNING = "vesper ui is not running: start it with `vesper ui`"
MAX_EVENTS = 50  # waiting for vesper at once; more is refused, never queued without end
CONSUMER_FRESH_S = 6.0  # vesper asked this recently, so it is coming back: hold the event


# ------------------------------------------------------------------ Chrome's framing
def read_message(stream: BinaryIO) -> dict[str, Any] | None:
    """One message from the browser; None when it closed the connection."""
    header = stream.read(4)
    if len(header) < 4:
        return None
    (length,) = struct.unpack("<I", header)
    if length > MAX_FROM_BROWSER:
        raise ValueError(f"a message of {length} bytes is more than the bridge reads")
    body = stream.read(length)
    if len(body) < length:
        return None
    return json.loads(body.decode("utf-8"))


def write_message(stream: BinaryIO, message: dict[str, Any]) -> None:
    body = json.dumps(message, separators=(",", ":")).encode("utf-8")
    if len(body) > MAX_TO_BROWSER:
        raise ValueError("a command larger than Chrome accepts")
    stream.write(struct.pack("<I", len(body)) + body)
    stream.flush()


# ------------------------------------------------------------------ where hosts are listed
def hosts_dir() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "browser" / "hosts"


def bridge_key(vault: Any = None) -> bytes | None:
    """The bridge key from the vault, or None before ``vesper browser setup``."""
    try:
        if vault is None:
            from vesper.safety.secrets import SecretsVault

            vault = SecretsVault()
        value = vault.require([KEY_NAME])[KEY_NAME]
        return bytes.fromhex(value.reveal())
    except Exception:  # noqa: BLE001 - no key, no vault, a locked store: no bridge, said by status
        return None


class Relay:
    """Forwards pipe requests to the browser and routes the browser's replies back by id."""

    def __init__(self, to_browser: BinaryIO) -> None:
        self._out = to_browser
        self._lock = threading.Lock()
        self._waiting: dict[str, tuple[threading.Event, list[dict[str, Any]]]] = {}
        self.browser = "chrome"
        self.closed = threading.Event()
        self._events: queue.Queue[dict[str, Any]] = queue.Queue()
        self._waiters = 0
        self._last_wait = 0.0  # monotonic: when vesper last asked for an event

    def ask(self, command: str, args: dict[str, Any], timeout: float) -> dict[str, Any]:
        if self.closed.is_set():
            return {"ok": False, "error": "the browser closed the bridge"}
        ident = uuid.uuid4().hex
        event, box = threading.Event(), []
        self._waiting[ident] = (event, box)
        try:
            with self._lock:
                write_message(self._out, {"id": ident, "command": command, "args": args})
            if not event.wait(timeout):
                return {"ok": False, "error": f"the browser did not answer in {timeout:g} s"}
            return box[0]
        except (OSError, ValueError) as error:
            return {"ok": False, "error": type(error).__name__}
        finally:
            self._waiting.pop(ident, None)

    def received(self, message: dict[str, Any]) -> None:
        if "hello" in message:
            self.browser = str((message["hello"] or {}).get("browser") or "chrome")
            return
        if "event" in message:
            self._event(message)
            return
        waiting = self._waiting.get(str(message.get("id") or ""))
        if waiting is not None:
            waiting[1].append({key: message[key] for key in ("ok", "result", "error")
                               if key in message})  # fmt: skip
            waiting[0].set()

    # ------------------------------------------------------------- the browser asks vesper
    def _vesper_waiting(self) -> bool:
        return self._waiters > 0 or time.monotonic() - self._last_wait < CONSUMER_FRESH_S

    def _event(self, message: dict[str, Any]) -> None:
        eid, name = str(message.get("eid") or ""), str(message.get("event") or "")
        if not eid or not name or len(eid) > 64:
            return  # not an event: nothing to answer
        if not self._vesper_waiting():
            self.reply(eid, ok=False, error=NOT_RUNNING)
            return
        if self._events.qsize() >= MAX_EVENTS:
            self.reply(eid, ok=False, error="vesper is busy: try again in a moment")
            return
        args = message.get("args")
        self._events.put(
            {"eid": eid, "event": name, "args": args if isinstance(args, dict) else {}}
        )

    def next_event(self, timeout: float) -> dict[str, Any] | None:
        """The next event from the browser, or None after ``timeout`` (vesper asks again)."""
        self._waiters += 1
        self._last_wait = time.monotonic()
        try:
            return self._events.get(timeout=max(0.0, timeout))
        except queue.Empty:
            return None
        finally:
            self._waiters -= 1
            self._last_wait = time.monotonic()

    def reply(self, eid: str, *, ok: bool, result: Any = None, error: str | None = None) -> None:
        """vesper's answer to one event, written to the browser by its id."""
        message: dict[str, Any] = {"reply_to": eid, "ok": bool(ok)}
        if ok:
            message["result"] = result
        else:
            message["error"] = str(error or "vesper could not answer")
        try:
            with self._lock:
                write_message(self._out, message)
        except ValueError:
            with self._lock:
                write_message(
                    self._out,
                    {
                        "reply_to": eid,
                        "ok": False,
                        "error": "the answer was too large for the browser",
                    },
                )
        except OSError:
            pass  # the browser has gone: nobody to tell

    def read_browser(self, stream: BinaryIO) -> None:
        """Until the browser closes the connection: every message it sends."""
        try:
            while True:
                message = read_message(stream)
                if message is None:
                    break
                self.received(message)
        except (OSError, ValueError):
            pass
        finally:
            self.closed.set()
            for event, box in list(self._waiting.values()):
                box.append({"ok": False, "error": "the browser closed the bridge"})
                event.set()


def serve(relay: Relay, listener: Any) -> None:
    """Each vesper client: requests in, the browser's answers out, until it hangs up."""

    def client(connection: Any) -> None:
        try:
            while not relay.closed.is_set():
                if not connection.poll(1.0):
                    continue
                request = connection.recv()
                if not isinstance(request, dict) or not isinstance(request.get("command"), str):
                    connection.send({"ok": False, "error": "not a bridge request"})
                    continue
                timeout = min(float(request.get("timeout") or 15.0), 120.0)
                args = dict(request.get("args") or {})
                if request["command"] == EVENTS_COMMAND:
                    connection.send({"ok": True, "result": relay.next_event(min(timeout, 30.0))})
                    continue
                if request["command"] == REPLY_COMMAND:
                    relay.reply(str(args.get("eid") or ""), ok=bool(args.get("ok")),
                                result=args.get("result"), error=args.get("error"))  # fmt: skip
                    connection.send({"ok": True, "result": None})
                    continue
                connection.send(relay.ask(request["command"], args, timeout))
        except (EOFError, OSError):
            pass
        finally:
            connection.close()

    while not relay.closed.is_set():
        try:
            connection = listener.accept()
        except Exception:  # noqa: BLE001 - a client that failed the key's challenge, or a closed pipe
            if relay.closed.is_set():
                break
            continue
        threading.Thread(target=client, args=(connection,), daemon=True).start()


def main(argv: list[str] | None = None, *, stdin: BinaryIO | None = None,
         stdout: BinaryIO | None = None) -> int:  # fmt: skip
    """Chrome passes the calling extension's origin first (and, on Windows, its window)."""
    from multiprocessing.connection import Listener

    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] != f"chrome-extension://{EXTENSION_ID}/":
        return 2  # not started by the browser for vesper's extension: never serve
    key = bridge_key()
    stdin = stdin or sys.stdin.buffer
    stdout = stdout or sys.stdout.buffer
    relay = Relay(stdout)
    reader = threading.Thread(target=relay.read_browser, args=(stdin,), daemon=True)
    reader.start()
    if key is None:  # not set up: read until the browser goes, serve nobody
        reader.join()
        return 1
    pipe = rf"\\.\pipe\vesper-browser-{os.getpid()}-{secrets.token_hex(4)}"
    listener = Listener(pipe, family="AF_PIPE", authkey=key)
    folder = hosts_dir()
    folder.mkdir(parents=True, exist_ok=True)
    record = folder / f"{os.getpid()}.json"
    time.sleep(0.2)  # the hello arrives first: which browser this is
    record.write_text(json.dumps({"pid": os.getpid(), "pipe": pipe, "browser": relay.browser,
                                  "started": time.time()}), encoding="utf-8")  # fmt: skip
    threading.Thread(target=serve, args=(relay, listener), daemon=True).start()
    try:
        relay.closed.wait()
    finally:
        with contextlib.suppress(OSError):
            record.unlink()  # vesper's own note that this host is running, never a person's file
        listener.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
