"""Schedule sources: ``daily 07:00``, ``weekly sun 02:00``, ``every 30m`` (plan section 7).

In-process: a thread in the long-lived vesper (the prompt, ``vesper triggers run``, the tray
daemon) wakes every ``TICK_S`` and fires what is due. **A run missed while vesper was not up is
caught up once** on the next start (a laptop asleep at 07:00), never skipped silently and never
repeated for every missed day: scheduled work is idempotent and one catch-up does it.

Windows Task Scheduler is the way to run when vesper is not up at all. Registering a task is an
OS hook the owner decides on, so ``schtasks_command`` only **builds** the command for
``vesper triggers schedule-command``; nothing here registers one.
"""

import logging
import re
import threading
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

logger = logging.getLogger(__name__)

TICK_S = 30.0
_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_PARSE = re.compile(
    r"(?:daily (?P<daily>\d{2}):(?P<dmin>\d{2})"
    r"|weekly (?P<dow>mon|tue|wed|thu|fri|sat|sun) (?P<weekly>\d{2}):(?P<wmin>\d{2})"
    r"|every (?P<every>\d+)(?P<unit>[mh]))"
)


def next_after(at: str, after: float) -> float:
    """The first time ``at`` is due strictly after ``after`` (local time)."""
    found = _PARSE.fullmatch(at)
    if found is None:
        raise ValueError(f"not a schedule: {at!r}")
    moment = datetime.fromtimestamp(after)
    if found["every"]:
        step = int(found["every"]) * (60 if found["unit"] == "m" else 3600)
        return after + step
    if found["daily"]:
        candidate = moment.replace(hour=int(found["daily"]), minute=int(found["dmin"]),
                                   second=0, microsecond=0)  # fmt: skip
        if candidate.timestamp() <= after:
            candidate += timedelta(days=1)
        return candidate.timestamp()
    day = _DAYS.index(found["dow"])
    candidate = moment.replace(hour=int(found["weekly"]), minute=int(found["wmin"]),
                               second=0, microsecond=0)  # fmt: skip
    candidate += timedelta(days=(day - candidate.weekday()) % 7)
    if candidate.timestamp() <= after:
        candidate += timedelta(days=7)
    return candidate.timestamp()


def due(at: str, last_fired: float | None, now: float) -> bool:
    """Whether a run is due: the first scheduled time after the last firing has passed.

    A trigger that never fired is not due at once (it starts counting now); one that missed
    several runs is due exactly once, and ``last_fired`` then moves to now.
    """
    if last_fired is None:
        return False
    return next_after(at, last_fired) <= now


class Scheduler:
    """Fires due SCHEDULE triggers through ``fire(trigger_id)``; state lives in the store."""

    def __init__(
        self,
        schedules: dict[str, str],
        store: Any,
        fire: Callable[[str], Any],
        *,
        clock: Callable[[], float] = time.time,
        tick_s: float = TICK_S,
    ) -> None:
        self.schedules = schedules
        self.store = store
        self._fire = fire
        self._clock = clock
        self._tick_s = tick_s
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def tick(self) -> list[str]:
        """One pass: fire what is due (a missed run once), start counting new schedules."""
        now = self._clock()
        fired = []
        for trigger_id, at in self.schedules.items():
            last = self.store.state(trigger_id).last_fired
            if last is None:
                self.store.set_state(trigger_id, last_fired=now)
                continue
            if due(at, last, now):
                self.store.set_state(trigger_id, last_fired=now)  # before firing: never twice
                try:
                    self._fire(trigger_id)
                except Exception:
                    logger.exception("scheduled trigger %s failed", trigger_id)
                fired.append(trigger_id)
        return fired

    def start(self) -> "Scheduler":
        self._thread = threading.Thread(target=self._loop, name="vesper-scheduler", daemon=True)
        self._thread.start()
        return self

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:
                logger.exception("scheduler tick failed")
            self._stop.wait(self._tick_s)


def schtasks_command(trigger_id: str, at: str, vesper_exe: str) -> list[str]:
    """The Task Scheduler command that would run one trigger when vesper is not up.

    Shown to the owner; never run by vesper (registering an OS task is the owner's decision).
    """
    found = _PARSE.fullmatch(at)
    if found is None:
        raise ValueError(f"not a schedule: {at!r}")
    task = ["/TN", f"vesper\\{trigger_id}", "/TR", f'"{vesper_exe}" triggers fire {trigger_id}']
    if found["daily"]:
        when = ["/SC", "DAILY", "/ST", f"{found['daily']}:{found['dmin']}"]
    elif found["dow"]:
        when = ["/SC", "WEEKLY", "/D", found["dow"].upper(), "/ST",
                f"{found['weekly']}:{found['wmin']}"]  # fmt: skip
    elif found["unit"] == "m":
        when = ["/SC", "MINUTE", "/MO", found["every"]]
    else:
        when = ["/SC", "HOURLY", "/MO", found["every"]]
    return ["schtasks", "/Create", *task, *when, "/F"]
