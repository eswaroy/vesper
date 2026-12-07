"""File-watch sources: a polling watcher over one folder, and vesper's self-write check.

**Polling, not ``watchdog``** (decided in Phase 4): one non-recursive ``os.scandir`` of the
watched folder every ``poll_s`` seconds costs a few milliseconds, needs no new dependency, never
emits the duplicate events ``watchdog`` produces on Windows, and misses nothing across sleep or
a restart of the watcher (the listing is compared, not a stream of notifications).

A file is reported **once**, when it is finished (trigger-authoring section 4):

- files present when the watcher starts are the baseline, never events;
- names matching ``ALWAYS_IGNORED`` (``*.crdownload``, ``*.part``, ``~$*``...) are never events;
  a browser's final rename makes the finished file appear as a new name, which is;
- size and modification time must hold still for ``debounce_ms``;
- with ``ignore_if_locked``, the file must open for reading and writing (a writer that still
  holds it makes Windows refuse): locked means "still being written", checked again next poll.

**Never vesper's own folders**: a watch under the vesper home (``data/``, ``tools/``) is refused,
so nothing vesper writes for itself can start a trigger. Writes vesper makes to the person's
folders are journalled first (``safety/undo.py``); ``journal_writer`` finds them for the loop
guard.
"""

import logging
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from vesper.triggers.bus import SELF_WRITE_WINDOW_S, matches_patterns

logger = logging.getLogger(__name__)

POLL_S = 2.0


class WatchRefused(ValueError):
    """A folder that may not be watched: vesper's own, missing, or not a folder."""


def watchable(folder: Path) -> Path:
    """The folder, resolved, if it may be watched; otherwise WatchRefused saying why."""
    from vesper.core.paths import home

    resolved = folder.expanduser().resolve()
    if not resolved.is_dir():
        raise WatchRefused(f"{resolved} is not a folder that exists")
    own = home().resolve()
    if resolved == own or own in resolved.parents or resolved in own.parents:
        raise WatchRefused(f"{resolved} holds or is inside vesper's own folder: never watched")
    if resolved.parent == resolved:
        raise WatchRefused(f"{resolved} is a drive root: watch the narrowest folder")
    return resolved


def folder_for(spec: Any, store: Any) -> str | None:
    """The folder a watch trigger watches: the owner's choice (recorded when they enabled it),
    else a Windows known folder (``known:Downloads``), else the spec's own path; None for a spec
    that says ``ask`` and has no choice recorded. Read by ``vesper triggers`` and by the
    ``triggers.enable`` capability alike (2026-10-10), so neither can pick another folder."""
    state = store.state(spec.id)
    if state.path:
        return state.path
    configured = str(spec.config.get("path", ""))
    if configured == "ask":
        return None
    if configured.startswith("known:"):
        from vesper.capabilities.actions import known_folders

        located = known_folders.location(configured.removeprefix("known:"))
        return str(located) if located is not None else None
    return configured


class FolderWatcher:
    """Polls one folder and calls ``on_file(path)`` once per finished new file."""

    def __init__(
        self,
        folder: Path,
        patterns: list[str],
        on_file: Callable[[Path], Any],
        *,
        debounce_ms: int = 3000,
        ignore_if_locked: bool = True,
        poll_s: float = POLL_S,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.folder = folder
        self.patterns = patterns
        self._on_file = on_file
        self._debounce_s = debounce_ms / 1000
        self._ignore_if_locked = ignore_if_locked
        self._poll_s = poll_s
        self._clock = clock
        self._known: set[str] | None = None  # the baseline, then everything reported
        self._pending: dict[str, tuple[tuple[int, float], float]] = {}  # name -> (sig, since)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def poll(self) -> list[Path]:
        """One pass: the files that became finished new files now (and are reported)."""
        listing = self._listing()
        if self._known is None:
            self._known = set(listing)  # what was there before the watch: never an event
            return []
        now = self._clock()
        ready: list[Path] = []
        for name, signature in listing.items():
            if name in self._known or not matches_patterns(name, self.patterns):
                continue
            seen = self._pending.get(name)
            if seen is None or seen[0] != signature:
                self._pending[name] = (signature, now)  # new, or still changing
                continue
            if now - seen[1] < self._debounce_s:
                continue
            path = self.folder / name
            if self._ignore_if_locked and _locked(path):
                continue
            self._known.add(name)
            self._pending.pop(name, None)
            ready.append(path)
        for name in list(self._pending):
            if name not in listing:
                self._pending.pop(name)  # renamed or removed before it finished
        for path in ready:
            try:
                self._on_file(path)
            except Exception:
                logger.exception("handling %s failed", path)
        return ready

    def start(self) -> "FolderWatcher":
        self._thread = threading.Thread(
            target=self._loop, name=f"vesper-watch-{self.folder.name}", daemon=True
        )
        self._thread.start()
        return self

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.poll()
            except Exception:
                logger.exception("watching %s failed", self.folder)
            self._stop.wait(self._poll_s)

    def _listing(self) -> dict[str, tuple[int, float]]:
        found: dict[str, tuple[int, float]] = {}
        try:
            with os.scandir(self.folder) as entries:
                for entry in entries:
                    if entry.is_file(follow_symlinks=False):
                        info = entry.stat(follow_symlinks=False)
                        found[entry.name] = (info.st_size, info.st_mtime)
        except OSError:
            logger.warning("cannot list %s", self.folder)
        return found


def _locked(path: Path) -> bool:
    """True when another program still holds the file for writing (Windows refuses r+b)."""
    try:
        with path.open("r+b"):
            return False
    except PermissionError:
        return True
    except OSError:
        return True  # vanished or unreadable: not ready either


def journal_writer(
    journal_path: Path, clock: Callable[[], float] = time.time
) -> Callable[[str], str | None]:
    """``path -> trace id`` of the vesper request that wrote it in the last ten minutes, from
    the undo journal (read-only; every write to a person's files is journalled first)."""

    def lookup(path: str) -> str | None:
        if not journal_path.is_file():
            return None
        from vesper.memory import sqlite as db
        from vesper.safety.undo import open_read_only

        try:
            conn = open_read_only(journal_path)
        except (db.Error, db.StoreLockedError):
            return None
        try:
            row = conn.execute(
                "SELECT trace_id FROM undo_journal WHERE lower(target_path) = lower(?) "
                "AND ts >= ? AND status = 'done' ORDER BY id DESC LIMIT 1",
                (str(Path(path).resolve()), clock() - SELF_WRITE_WINDOW_S),
            ).fetchone()
        except db.Error:
            return None
        finally:
            conn.close()
        return row[0] if row else None

    return lookup
