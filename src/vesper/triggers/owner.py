"""Which vesper runs the triggers (2026-11-14).

The page, the tray and the prompt may all be open at once, and each used to start (or, the page,
never start) the schedules and folder watchers by itself: two of them open fired every trigger
twice, and the page alone fired none. Now the first to start holds the triggers until it stops,
and every other one starts none of them.

The hold is an exclusive lock on an empty SQLite file beside the trigger store, as the corpus
index's (``memory/corpus/indexer.index_lock``): the operating system releases it when the process
ends, however it ends, so a crashed vesper never leaves the triggers held. It guards the sources
that would fire twice (schedules, folder watchers, webhooks). A hotkey is not one of them:
Windows itself gives a key combination to one process only.
"""

import sqlite3  # an empty lock file, never a store or its key
from pathlib import Path

FILENAME = "bus.lock"
HELD_ELSEWHERE = "another vesper window already runs the triggers"


class Hold:
    """The triggers, held by this process until ``release``."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn: sqlite3.Connection | None = conn

    def release(self) -> None:
        if self._conn is not None:
            self._conn.close()  # ends the transaction: the lock is released
            self._conn = None


def take(directory: Path | str) -> Hold | None:
    """Hold the triggers for this process, or None when another vesper already does."""
    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(folder / FILENAME, timeout=0, isolation_level=None)
    try:
        conn.execute("BEGIN EXCLUSIVE")
    except sqlite3.OperationalError:
        conn.close()
        return None
    return Hold(conn)
