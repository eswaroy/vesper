"""What the browser asks vesper (2026-11-21; documents/browser-extension.md).

``vesper ui`` runs one ``Inbox``. For every browser whose host is running (``browserbridge.hosts``)
it holds one key-locked pipe to that host and asks it, again and again, for the next *event* the
extension sent: the popup's status, the side panel's address, a routine watched, a page kept for
browsing memory, a warning the shield showed. Each event is answered by its handler (``EVENTS``
names every one; anything else is refused by name) and the answer goes back to the extension.

On connecting, and whenever they change, vesper tells the browser its settings (``settings``):
the shield and browsing memory switches, the sites memory may keep, and the hashes of planted
canaries. Nothing here starts work on its own: an event only reads, keeps what the owner's
switches allow, or hands the page a one-time launch code.

The inbox is a help, never a failure: a host that goes away ends its thread, a handler that raises
is answered with its error, and without the bridge key nothing starts.
"""

import contextlib
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

# Every event the extension may send, and who sends it. A name not here is refused.
EVENTS = {
    "status": "the popup: is vesper ui running, and what is switched on",
    "panel": "the side panel: a one-time address of vesper's page for it",
    "routine": "the popup's Watch me: the steps it noted, kept as a routine waiting for approval",
    "read": "browsing memory: a page read on an allowed site (only while it is switched on)",
    "warned": "the shield: it warned on a page (kinds only, never a value)",
    "capture": "the menu's Send to my vesper inbox: a page's address, kept until you press Run",
}
WAIT_S = 20.0  # one ask for the next event; the host answers sooner when one comes
SCAN_S = 3.0  # how often new browsers' hosts are looked for


class Inbox:
    """One thread per running host; ``stop`` ends them all within ``WAIT_S``."""

    def __init__(self, handlers: dict[str, Callable[[dict[str, Any]], Any]], *,
                 key: bytes | None, settings: Callable[[], dict[str, Any]],
                 folder: Path | None = None, scan_s: float = SCAN_S,
                 wait_s: float = WAIT_S) -> None:  # fmt: skip
        self.handlers = {name: fn for name, fn in handlers.items() if name in EVENTS}
        self.key = key
        self.settings = settings
        self.folder = folder
        self.scan_s = scan_s
        self.wait_s = wait_s
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._serving: dict[int, threading.Thread] = {}

    def start(self) -> "Inbox":
        if self.key is None:
            return self  # not set up: nothing to serve (`vesper browser status` says so)
        threading.Thread(target=self._scan, name="vesper-browser-inbox", daemon=True).start()
        return self

    def stop(self, timeout: float = 1.0) -> None:
        self._stop.set()

    def connected(self) -> list[str]:
        """The browsers served now."""
        with self._lock:
            return [str(pid) for pid, thread in self._serving.items() if thread.is_alive()]

    # ------------------------------------------------------------- the threads
    def _scan(self) -> None:
        from vesper.core import browserbridge

        while not self._stop.is_set():
            for host in browserbridge.hosts(self.folder):
                with self._lock:
                    running = self._serving.get(host.pid)
                    if running is not None and running.is_alive():
                        continue
                    thread = threading.Thread(target=self._serve, args=(host,), daemon=True,
                                              name=f"vesper-browser-{host.browser}")  # fmt: skip
                    self._serving[host.pid] = thread
                thread.start()
            self._stop.wait(self.scan_s)

    def _serve(self, host: Any) -> None:
        from multiprocessing.connection import Client

        from vesper.api import browserhost
        from vesper.core import browserbridge

        try:
            bridge = browserbridge.Bridge(Client(host.pipe, family="AF_PIPE", authkey=self.key),
                                          host)  # fmt: skip
        except Exception:  # noqa: BLE001 - a host that went away, or another key: the next scan
            return
        told: dict[str, Any] | None = None
        with bridge:
            while not self._stop.is_set():
                try:
                    told = self._tell(bridge, told)
                    event = bridge.ask(browserhost.EVENTS_COMMAND, timeout=self.wait_s)
                    if isinstance(event, dict):
                        ok, result, error = self.answer(event)
                        bridge.ask(browserhost.REPLY_COMMAND, eid=event.get("eid"), ok=ok,
                                   result=result, error=error)  # fmt: skip
                except browserbridge.BridgeError:
                    return  # the browser closed: its host has gone

    def _tell(self, bridge: Any, told: dict[str, Any] | None) -> dict[str, Any] | None:
        """The settings, told to the browser when they differ from what it was told last."""
        try:
            now = self.settings()
        except Exception:  # noqa: BLE001 - settings that cannot be read are not told
            return told
        if now != told:
            from vesper.core import browserbridge

            with contextlib.suppress(browserbridge.BridgeError):
                bridge.ask("settings", timeout=5.0, **now)
                return now
        return told

    def answer(self, event: dict[str, Any]) -> tuple[bool, Any, str | None]:
        """(ok, result, error) for one event, by its handler."""
        name = str(event.get("event") or "")
        handler = self.handlers.get(name)
        if handler is None:
            return False, None, f"vesper does not know '{name}'"
        try:
            result = handler(dict(event.get("args") or {}))
        except Exception as error:  # noqa: BLE001 - said to the browser, the inbox goes on
            return False, None, f"{type(error).__name__}: {error}"
        return True, result, None
