"""One local model per machine (top-tier B3): which vesper process holds which family's server.

Every vesper process (the page, the tray, ``vesper voice``, ``vesper core``) had its own
``core/local_llm.LocalModel``, so two front doors that both needed the local model started two
``llama-server`` copies at once. Measured (``vesper eval --model-sharing``, AC, three runs): one
request refused, both copies loaded on the card past the watchdog's stop line (4.2 GB held), or
both stopped by their own watchdogs and neither answered. Nothing else uses the card today: the
embedder, reranker, speech and entailment checker all run on the CPU.

So the first process that needs a family starts it and **publishes** where it is; any other
process **borrows** that server instead of starting a copy. The server stays the owner's: its job
object, watchdog and safety limits are unchanged, and it ends when the owner exits. A borrower's
requests are counted here as use, so the owner never unloads a model another process is using.
Only one process starts a family at a time (``starting``): another waits for it, then borrows.

One SQLite file under vesper's own data folder: pids, ports, model ids, devices, times. Never a
request, a prompt or an answer. A row whose process has gone is dropped by the next reader.
"""

import contextlib
import os
import sqlite3
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

FILE = "lease.sqlite"
_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS lease (family TEXT PRIMARY KEY, pid INTEGER NOT NULL, "
    "port INTEGER NOT NULL, model_id TEXT NOT NULL, device TEXT NOT NULL, step INTEGER NOT NULL, "
    "started REAL NOT NULL)",
    "CREATE TABLE IF NOT EXISTS use (family TEXT NOT NULL, pid INTEGER NOT NULL, "
    "in_use INTEGER NOT NULL DEFAULT 0, last_used REAL NOT NULL DEFAULT 0, "
    "PRIMARY KEY (family, pid))",
)


class Busy(RuntimeError):
    """Another process is starting this family and did not finish in time."""


@dataclass(frozen=True, slots=True)
class Held:
    """A server another vesper process started and published."""

    family: str
    pid: int
    port: int
    model_id: str
    device: str
    step: int


def folder() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "llm"


def _alive(pid: int) -> bool:
    from vesper.core.gateway import _alive as running

    return running(pid)


class Lease:
    def __init__(self, where: Path | None = None, *, pid: int | None = None,
                 alive: Callable[[int], bool] = _alive,
                 clock: Callable[[], float] = time.time) -> None:  # fmt: skip
        self.where = where or folder()
        self.pid = os.getpid() if pid is None else pid
        self.alive = alive
        self.clock = clock

    @contextlib.contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        self.where.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.where / FILE, timeout=5.0, isolation_level=None)
        try:
            for statement in _SCHEMA:
                conn.execute(statement)
            yield conn
        finally:
            conn.close()

    # -- the server
    def publish(self, family: str, *, port: int, model_id: str, device: str, step: int) -> None:
        """This process now serves ``family`` on ``port``; others may borrow it."""
        with self._db() as conn:
            conn.execute("INSERT OR REPLACE INTO lease VALUES (?, ?, ?, ?, ?, ?, ?)",
                         (family, self.pid, port, model_id, device, step,
                          self.clock()))  # fmt: skip

    def withdraw(self, family: str) -> None:
        """This process no longer serves ``family`` (another's lease is never touched)."""
        with self._db() as conn:
            conn.execute("DELETE FROM lease WHERE family = ? AND pid = ?", (family, self.pid))

    def held(self, family: str) -> Held | None:
        """``family``'s server, when another living vesper process holds it."""
        with self._db() as conn:
            row = conn.execute("SELECT pid, port, model_id, device, step FROM lease "
                               "WHERE family = ?", (family,)).fetchone()  # fmt: skip
            if row is None:
                return None
            pid, port, model_id, device, step = row
            if not self.alive(pid):
                conn.execute("DELETE FROM lease WHERE family = ? AND pid = ?", (family, pid))
                conn.execute("DELETE FROM use WHERE pid = ?", (pid,))
                return None
            if pid == self.pid:
                return None
            return Held(family, pid, port, model_id, device, step)

    # -- use, so the owner never unloads a model another process is using
    @contextlib.contextmanager
    def using(self, family: str) -> Iterator[None]:
        self._use(family, +1)
        try:
            yield
        finally:
            self._use(family, -1)

    def _use(self, family: str, step: int) -> None:
        with self._db() as conn:
            conn.execute("INSERT OR IGNORE INTO use (family, pid) VALUES (?, ?)",
                         (family, self.pid))  # fmt: skip
            conn.execute("UPDATE use SET in_use = MAX(0, in_use + ?), last_used = ? "
                         "WHERE family = ? AND pid = ?",
                         (step, self.clock(), family, self.pid))  # fmt: skip

    def _others(self, family: str) -> list[tuple[int, int, float]]:
        with self._db() as conn:
            rows = conn.execute("SELECT pid, in_use, last_used FROM use WHERE family = ? "
                                "AND pid != ?", (family, self.pid)).fetchall()  # fmt: skip
        return [row for row in rows if self.alive(row[0])]

    def others_in_use(self, family: str) -> int:
        """Requests other living processes are sending to ``family``'s server now."""
        return sum(in_use for _, in_use, _ in self._others(family))

    def others_last_used(self, family: str) -> float:
        """When another living process last used ``family``'s server (0: never)."""
        return max((last for _, _, last in self._others(family)), default=0.0)

    # -- one start at a time
    @contextlib.contextmanager
    def starting(self, family: str, *, timeout_s: float) -> Iterator[None]:
        """Hold ``family``'s start lock (an empty SQLite file held in an exclusive transaction:
        the operating system releases it if the process dies), waiting up to ``timeout_s``."""
        self.where.mkdir(parents=True, exist_ok=True)
        lock = self.where / f"start-{_safe(family)}.lock"
        conn = sqlite3.connect(lock, timeout=0, isolation_level=None)
        deadline = time.monotonic() + timeout_s
        try:
            while True:
                try:
                    conn.execute("BEGIN EXCLUSIVE")
                    break
                except sqlite3.OperationalError:
                    if time.monotonic() >= deadline:
                        raise Busy(f"another vesper window is starting the local model "
                                   f"({family}) and has not finished") from None  # fmt: skip
                    time.sleep(0.1)
            yield
        finally:
            conn.close()


def _safe(family: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "-." else "_" for ch in family)
