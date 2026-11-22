"""vesper core: one always-on process the front doors attach to (2026-11-22, the first of the
owner's seven OpenClaw-inspired features; documents/vesper-core.md).

Before it, the alarms (reminders, the morning briefing, calendar, Kaggle and CI alerts, the
attention sources) and the triggers ran only while the page, the tray or ``vesper voice`` was open,
each front door starting its own. ``vesper core`` runs them once, with nothing on screen, and the
standing orders and channels that need a process that is always there (later features) run in it
too.

**What a front door does when the core runs.** ``alarms.start_alarms`` finds it (``running``) and,
instead of starting a second set of alarms, subscribes (``Subscription``): the core hands it what
to say and what to show (``Relay``). A spoken notice goes to the newest front door that can speak
(it mutes its own microphone while it does, so a reminder is never heard back as a request), else
the core says it itself; a page notice goes to every page. When the core stops, a subscribed front
door starts its own alarms again, as before.

**What is exposed.** An HTTP server on 127.0.0.1 only, on a free port, answering only with this
run's token (``X-Vesper-Core``, random each start, kept in ``data/core/core.json`` beside the
owner's other stores) and only to a caller that is not a web page (an ``Origin`` header is
refused, and the ``Host`` must be the core's own address): no page in a browser can reach it.
It carries no request text: what to say and show, a status in counts, and stop.

**One core at a time**: an exclusive lock on an empty SQLite file (as the trigger bus's
``triggers/owner.py``), released by the operating system however the process ends.
"""

import contextlib
import json
import os
import queue
import secrets
import sqlite3  # an empty lock file, never a store
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

HOST = "127.0.0.1"
HEADER = "X-Vesper-Core"
STATE = "core.json"
LOCK = "core.lock"
PING_S = 5.0  # an idle event stream is pinged this often, so a gone client is noticed
RETRY_S = 5.0  # a subscribed front door looks for the core again this often
MISSES_BEFORE_LOCAL = 2  # consecutive failed looks before a front door starts its own alarms

# Set by the core process itself: its own ``start_alarms`` starts the alarms, never subscribes.
IN_CORE = False


def core_dir() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "core"


@dataclass(frozen=True, slots=True)
class Info:
    pid: int
    port: int
    token: str
    started: float


# ------------------------------------------------------------------ is it there?
def _alive(pid: int) -> bool:
    """Whether a process is running (Windows' own answer; never a signal sent)."""
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        return True
    import ctypes

    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    try:
        code = ctypes.c_ulong()
        kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        return code.value == 259  # STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def read_info(folder: Path | None = None) -> Info | None:
    try:
        data = json.loads(((folder or core_dir()) / STATE).read_text(encoding="utf-8"))
        return Info(int(data["pid"]), int(data["port"]), str(data["token"]),
                    float(data["started"]))  # fmt: skip
    except (OSError, ValueError, KeyError, TypeError):
        return None


def ask(info: Info, path: str, *, method: str = "GET", timeout: float = 2.0) -> dict[str, Any]:
    """One call to the core; raises OSError when it does not answer as the core."""
    import http.client

    conn = http.client.HTTPConnection(HOST, info.port, timeout=timeout)
    try:
        conn.request(method, path, headers={HEADER: info.token, "Host": f"{HOST}:{info.port}"})
        reply = conn.getresponse()
        body = reply.read()
        if reply.status != 200:
            raise OSError(f"the core answered {reply.status}")
        return json.loads(body or b"{}")
    except ValueError as error:
        raise OSError("the core's answer was not JSON") from error
    finally:
        conn.close()


def running(folder: Path | None = None, *, timeout: float = 0.6) -> Info | None:
    """The core of this machine when it runs and answers, else None (a crashed core's file is
    ignored: its process is gone, or what answers on its port does not know its token)."""
    if IN_CORE:
        return None
    info = read_info(folder)
    if info is None or not _alive(info.pid):
        return None
    try:
        ask(info, "/status", timeout=timeout)
    except OSError:
        return None
    return info


# ------------------------------------------------------------------ one core at a time
class Hold:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn: sqlite3.Connection | None = conn

    def release(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None


def take(folder: Path | None = None) -> Hold | None:
    """Hold the core's place, or None when another core already does."""
    where = folder or core_dir()
    where.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(where / LOCK, timeout=0, isolation_level=None)
    try:
        conn.execute("BEGIN EXCLUSIVE")
    except sqlite3.OperationalError:
        conn.close()
        return None
    return Hold(conn)


# ------------------------------------------------------------------ what the core hands out
class Client:
    def __init__(self, name: str, can_say: bool, can_page: bool) -> None:
        self.name, self.can_say, self.can_page = name, can_say, can_page
        self.since = time.monotonic()
        self.queue: queue.Queue[dict[str, Any] | None] = queue.Queue(maxsize=200)
        self.alive = True

    def put(self, item: dict[str, Any]) -> bool:
        if not self.alive:
            return False
        try:
            self.queue.put_nowait(item)
        except queue.Full:
            self.alive = False  # a client that stopped reading is dropped, never waited on
            return False
        return True


class Relay:
    """Where the core's notices go: spoken by the newest front door that can speak (else the core
    says it, ``fallback_say``), shown on every page."""

    def __init__(self, fallback_say: Callable[[str], Any] | None = None) -> None:
        self._clients: list[Client] = []
        self._lock = threading.Lock()
        self._fallback = fallback_say

    def attach(self, name: str, *, can_say: bool, can_page: bool) -> Client:
        client = Client(name, can_say, can_page)
        with self._lock:
            self._clients.append(client)
        return client

    def detach(self, client: Client) -> None:
        client.alive = False
        with self._lock:
            if client in self._clients:
                self._clients.remove(client)

    def clients(self) -> list[Client]:
        with self._lock:
            return [c for c in self._clients if c.alive]

    def say(self, text: str) -> None:
        for client in sorted(self.clients(), key=lambda c: c.since, reverse=True):
            if client.can_say and client.put({"type": "say", "text": text}):
                return
        if self._fallback is not None:
            self._fallback(text)

    def page(self, event: dict[str, Any]) -> None:
        for client in self.clients():
            if client.can_page:
                client.put({"type": "page", "event": event})

    def close(self) -> None:
        for client in self.clients():
            with contextlib.suppress(queue.Full):
                client.queue.put_nowait(None)
            client.alive = False

    def counts(self) -> dict[str, int]:
        found = self.clients()
        return {"clients": len(found), "speak": sum(c.can_say for c in found),
                "pages": sum(c.can_page for c in found)}  # fmt: skip


# ------------------------------------------------------------------ the core's own server
def refusal(path: str, headers: dict[str, str], token: str, port: int) -> int | None:
    """Why a call to the core is refused (a status), or None. Pure: tested without a socket."""
    if headers.get("host", "") != f"{HOST}:{port}":
        return 403
    if "origin" in headers or "sec-fetch-site" in headers:
        return 403  # a web page: never
    if not secrets.compare_digest(headers.get(HEADER.lower(), ""), token):
        return 401
    if path not in ("/status", "/events", "/stop"):
        return 404
    return None


class Server:
    """127.0.0.1, a free port, this run's token."""

    def __init__(self, relay: Relay, *, status: Callable[[], dict[str, Any]],
                 on_stop: Callable[[], Any], token: str | None = None) -> None:  # fmt: skip
        self.relay, self.status, self.on_stop = relay, status, on_stop
        self.token = token or secrets.token_urlsafe(32)
        self._server: ThreadingHTTPServer | None = None
        self.port = 0

    def start(self) -> "Server":
        core = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:  # nothing is logged
                return

            def _send(self, status: int, body: dict[str, Any]) -> None:
                data = json.dumps(body).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _checked(self) -> str | None:
                path = urlsplit(self.path).path
                headers = {k.lower(): v for k, v in self.headers.items()}
                refused = refusal(path, headers, core.token, core.port)
                if refused is not None:
                    self._send(refused, {"error": "refused"})
                    return None
                return path

            def do_GET(self) -> None:  # noqa: N802 - http.server's name
                path = self._checked()
                if path == "/status":
                    self._send(200, {**core.status(), "relay": core.relay.counts()})
                elif path == "/events":
                    self._events()
                elif path is not None:
                    self._send(405, {"error": "POST"})

            def do_POST(self) -> None:  # noqa: N802
                path = self._checked()
                if path == "/stop":
                    self._send(200, {"stopping": True})
                    threading.Thread(target=core.on_stop, daemon=True).start()
                elif path is not None:
                    self._send(405, {"error": "GET"})

            def _events(self) -> None:
                query = parse_qs(urlsplit(self.path).query)
                can = set(",".join(query.get("can", [""])).split(","))
                name = (query.get("name", ["front door"])[0] or "front door")[:40]
                client = core.relay.attach(name, can_say="say" in can, can_page="page" in can)
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.end_headers()
                item: dict[str, Any] | None = None
                try:
                    self._line({"type": "hello"})
                    while client.alive:
                        try:
                            item = client.queue.get(timeout=PING_S)
                        except queue.Empty:
                            item = {"type": "ping"}
                        if item is None:
                            break
                        self._line(item)
                        item = None
                except OSError:
                    pass  # the front door went away
                finally:
                    core.relay.detach(client)
                    # A spoken notice it never received is said by the next front door, or the
                    # core itself: closing a window never swallows a reminder.
                    if item is not None and item.get("type") == "say":
                        core.relay.say(str(item.get("text") or ""))

            def _line(self, item: dict[str, Any]) -> None:
                self.wfile.write(json.dumps(item).encode("utf-8") + b"\n")
                self.wfile.flush()

        self._server = ThreadingHTTPServer((HOST, 0), Handler)
        self._server.daemon_threads = True
        self.port = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, daemon=True,
                         name="vesper-core-server").start()  # fmt: skip
        return self

    def stop(self) -> None:
        self.relay.close()
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None


def write_info(info: Info, folder: Path | None = None) -> None:
    where = folder or core_dir()
    where.mkdir(parents=True, exist_ok=True)
    temporary = where / (STATE + ".tmp")
    temporary.write_text(json.dumps(asdict(info)), encoding="utf-8")
    temporary.replace(where / STATE)


def clear_info(folder: Path | None = None) -> None:
    with contextlib.suppress(OSError):
        ((folder or core_dir()) / STATE).unlink()


# ------------------------------------------------------------------ a front door, attached
class Subscription:
    """A front door attached to the core: what the core hands it is said (``say``) and shown
    (``page``) here. When the core cannot be reached ``MISSES_BEFORE_LOCAL`` times running, the
    front door's own alarms start (``local``: ``() -> (running, problems)``), as before the core;
    when the core comes back, they stop again."""

    def __init__(self, *, name: str, say: Callable[[str], Any] | None,
                 page: Callable[[dict[str, Any]], Any] | None,
                 local: Callable[[], tuple[list[Any], list[str]]],
                 find: Callable[[], Info | None] = running) -> None:  # fmt: skip
        self.name, self.say, self.page, self.local, self.find = name, say, page, local, find
        self._stop = threading.Event()
        self._local: list[Any] = []
        self._thread: threading.Thread | None = None
        self._conn: Any = None
        self.attached = threading.Event()
        self.problems: list[str] = []

    def start(self) -> "Subscription":
        self._thread = threading.Thread(target=self._run, daemon=True, name="vesper-core-link")
        self._thread.start()
        return self

    def stop(self, timeout: float = 1.0) -> None:
        self._stop.set()
        with contextlib.suppress(Exception):
            if self._conn is not None:
                self._conn.close()
        self._stop_local()
        if self._thread is not None:
            self._thread.join(timeout)

    @property
    def local_running(self) -> bool:
        return bool(self._local)

    def _start_local(self) -> None:
        if not self._local:
            running_items, self.problems = self.local()
            self._local = list(running_items)

    def _stop_local(self) -> None:
        for item in self._local:
            with contextlib.suppress(Exception):
                item.stop()
        self._local = []

    def _run(self) -> None:
        misses = 0
        while not self._stop.is_set():
            info = self.find()
            if info is None:
                misses += 1
                if misses >= MISSES_BEFORE_LOCAL:
                    self._start_local()
                self._stop.wait(RETRY_S)
                continue
            misses = 0
            self._stop_local()  # the core is back: it owns the alarms again
            with contextlib.suppress(OSError):  # the core went away: looked for again
                self._listen(info)
            self.attached.clear()
            self._stop.wait(0.5)

    def _listen(self, info: Info) -> None:
        import http.client

        can = ",".join(n for n, f in (("say", self.say), ("page", self.page)) if f is not None)
        conn = http.client.HTTPConnection(HOST, info.port, timeout=PING_S * 3)
        self._conn = conn
        try:
            conn.request("GET", f"/events?name={self.name}&can={can}",
                         headers={HEADER: info.token, "Host": f"{HOST}:{info.port}"})  # fmt: skip
            reply = conn.getresponse()
            if reply.status != 200:
                raise OSError(f"the core answered {reply.status}")
            self.attached.set()
            while not self._stop.is_set():
                line = reply.readline()
                if not line:
                    raise OSError("the core closed the stream")
                self._handle(json.loads(line))
        finally:
            conn.close()
            self._conn = None

    def _handle(self, item: dict[str, Any]) -> None:
        kind = item.get("type")
        with contextlib.suppress(Exception):  # one notice failing never drops the link
            if kind == "say" and self.say is not None:
                self.say(str(item.get("text") or ""))
            elif kind == "page" and self.page is not None and isinstance(item.get("event"), dict):
                self.page(item["event"])
