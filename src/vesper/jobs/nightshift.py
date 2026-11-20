"""The night shift (signature capability S10): safe work while the laptop is plugged in and idle.

**What may run.** Only the tasks listed here (``TASKS``), each declaring that it reads, or writes
only vesper's own stores (``effect``), sends nothing (``network``) and never needs a question
(``asks``). ``check`` refuses anything else when a task is about to start, not by convention: a
list changed after import is still checked. A capability may be one only through
``capability_task``, which reads its spec: a TOOL at NONE or FILESYSTEM_READ (it writes only
vesper's own files), AUTO, with no network.

**When.** Only while the owner has switched it on (``vesper nightshift on``; off by default), on
AC power (a power state that cannot be read counts as battery), after ``idle_minutes`` without
keyboard or mouse input (Windows' ``GetLastInputInfo``), within ``budget_minutes`` a night, and
in one vesper process at a time (an OS-released lock, as the triggers').

**Giving way.** Each task runs in a child process at below-normal priority, inside a Windows job
object. The supervisor reads the power state and the idle time every 0.25 s; on input or
unplugging, it closes the job, which ends the child and anything it started at once: measured
under 2 s from the input (the gate's test).

**Record.** Each run is one content-free trace row (``maintenance.night``: the task, its
outcome, seconds, and the task's own counts) and a line in ``runs.jsonl`` naming that row, its
receipt. The morning briefing says what ran (``overnight_sentence``).
"""

import contextlib
import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

POLL_S = 0.25  # how often a running task's conditions are read again
CHECK_S = 30.0  # how often an idle supervisor looks for due work
STOP_WAIT_S = 1.0  # a stopped child's end is waited for at most this long
EFFECTS = ("reads", "own_store")
DEFAULTS = {"enabled": False, "budget_minutes": 60, "idle_minutes": 10}
HELD_ELSEWHERE = "another vesper window runs the night shift"
_BELOW_NORMAL = 0x00004000
_NO_WINDOW = 0x08000000


class UnsafeTask(ValueError):
    """A task that could change more than vesper's own stores, send, or ask."""


@dataclass(frozen=True, slots=True)
class NightTask:
    name: str
    says: str  # what it does, as the owner reads it
    effect: str  # "reads" or "own_store"
    every_s: int  # due again this long after it last finished
    target: str  # "vesper.module:function", run in the child
    network: bool = False
    asks: bool = False


def check(task: NightTask) -> None:
    """Refuse a task that could do more than read or write vesper's own stores."""
    if task.effect not in EFFECTS:
        raise UnsafeTask(f"{task.name}: a night task only reads or writes vesper's own stores")
    if task.network:
        raise UnsafeTask(f"{task.name}: a night task sends nothing")
    if task.asks:
        raise UnsafeTask(f"{task.name}: a night task never needs a question")
    module, _, function = task.target.partition(":")
    if not module.startswith("vesper.") or not function.isidentifier():
        raise UnsafeTask(f"{task.name}: its code must be vesper's own")


def capability_task(spec: Any, every_s: int = 86_400) -> NightTask:
    """A capability as a night task, only when its spec says it is safe to run unattended: a
    TOOL that writes at most vesper's own files, runs without asking, sends nothing, and needs
    no parameter (a night task takes no words from anyone: ``reminders.create`` passes every
    other rule and would still add reminders nobody asked for)."""
    from vesper.capabilities.spec import CapabilityClass, Confirmation
    from vesper.core.enums import SideEffectLevel

    safe = (
        spec.capability_class is CapabilityClass.TOOL
        and spec.side_effects in (SideEffectLevel.NONE, SideEffectLevel.FILESYSTEM_READ)
        and spec.confirmation is Confirmation.AUTO
        and not spec.requires_network
        and not spec.input_schema.get("required")
    )
    if not safe:
        raise UnsafeTask(f"{spec.id} is not a TOOL that runs on its own with nothing asked of "
                         "anyone, offline, writing only vesper's own files")  # fmt: skip
    return NightTask(spec.id, f"ran {spec.id}", "own_store", every_s, f"capability:{spec.id}")


DAY = 86_400
TASKS: tuple[NightTask, ...] = (
    NightTask("ledger.verify", "checked that every trace and journal row is as vesper wrote it",
              "reads", DAY, "vesper.jobs.nighttasks:ledger_verify"),
    NightTask("canaries.selftest", "proved every planted canary is stopped on its way out",
              "reads", DAY, "vesper.jobs.nighttasks:canary_selftest"),
    NightTask("corpus.reindex", "brought the index of your added folders up to date (no Drive)",
              "own_store", DAY, "vesper.jobs.nighttasks:corpus_reindex"),
    NightTask("truth.check", "checked earlier answers against the passages they cited",
              "reads", DAY, "vesper.jobs.nighttasks:truth_check"),
    NightTask("knowledge.selftest", "tested how well your library answers, chapter by chapter",
              "own_store", DAY, "vesper.jobs.nighttasks:library_selftest"),
    NightTask("anticipate.train", "learned again which reads you ask for, and when",
              "own_store", DAY, "vesper.jobs.nighttasks:anticipate_train"),
    NightTask("adversary.night", "tried new variants of known attacks against the gate, offline",
              "own_store", DAY, "vesper.jobs.nighttasks:night_adversary"),
    NightTask("eval.golden", "scored the golden set (routing only; nothing recorded)",
              "own_store", 7 * DAY, "vesper.jobs.nighttasks:golden"),
)  # fmt: skip


# ------------------------------------------------------------------ the owner's switch, the log
def default_dir() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "nightshift"


def read_settings() -> dict[str, Any]:
    settings = dict(DEFAULTS)
    try:
        stored = json.loads((default_dir() / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return settings
    if isinstance(stored, dict):
        for key, default in DEFAULTS.items():
            if isinstance(stored.get(key), type(default)):
                settings[key] = stored[key]
    return settings


def write_settings(**changes: Any) -> dict[str, Any]:
    settings = read_settings()
    for key, value in changes.items():
        if key not in DEFAULTS or not isinstance(value, type(DEFAULTS[key])):
            raise ValueError(f"{key} cannot be {value!r}")
        if key != "enabled" and not 1 <= value <= 24 * 60:
            raise ValueError(f"{key} is between 1 and {24 * 60}")
        settings[key] = value
    folder = default_dir()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "settings.json").write_text(json.dumps(settings, indent=1), encoding="utf-8")
    return settings


def night_of(moment: float | None = None) -> str:
    """The night a moment belongs to, named by the evening it started (noon to noon)."""
    then = datetime.fromtimestamp(moment if moment is not None else time.time())
    return (then - timedelta(hours=12)).date().isoformat()


def spent_tonight(now: float | None = None) -> float:
    try:
        stored = json.loads((default_dir() / "spent.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0.0
    if stored.get("night") != night_of(now):
        return 0.0
    return float(stored.get("seconds", 0.0))


def spend(seconds: float, now: float | None = None) -> None:
    folder = default_dir()
    folder.mkdir(parents=True, exist_ok=True)
    total = spent_tonight(now) + seconds
    (folder / "spent.json").write_text(json.dumps({"night": night_of(now), "seconds": total}),
                                       encoding="utf-8")  # fmt: skip


def log_run(task: str, outcome: str, seconds: float, result: Any, trace: str | None,
            at: float | None = None) -> None:  # fmt: skip
    folder = default_dir()
    folder.mkdir(parents=True, exist_ok=True)
    line = {"at": at if at is not None else time.time(), "task": task, "outcome": outcome,
            "seconds": round(seconds, 1), "result": result, "trace": trace}  # fmt: skip
    with (folder / "runs.jsonl").open("a", encoding="utf-8") as log:
        log.write(json.dumps(line) + "\n")


def runs(since: float = 0.0) -> list[dict[str, Any]]:
    try:
        lines = (default_dir() / "runs.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    found = []
    for line in lines:
        with contextlib.suppress(ValueError):
            entry = json.loads(line)
            if isinstance(entry, dict) and float(entry.get("at", 0)) >= since:
                found.append(entry)
    return found


def last_done(name: str) -> float | None:
    done = [r["at"] for r in runs() if r.get("task") == name and r.get("outcome") == "done"]
    return max(done) if done else None


def due(task: NightTask, now: float | None = None) -> bool:
    last = last_done(task.name)
    return last is None or (now if now is not None else time.time()) - last >= task.every_s


# ------------------------------------------------------------------ the conditions
@dataclass(frozen=True, slots=True)
class Moment:
    on_ac: bool | None  # None: the power state could not be read (treated as battery)
    idle_s: float | None  # None: the idle time could not be read (treated as in use)


def idle_seconds() -> float | None:
    """Seconds since the last keyboard or mouse input in this session (Windows' own count)."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class LastInputInfo(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]  # noqa: RUF012

    info = LastInputInfo()
    info.cbSize = ctypes.sizeof(info)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return None
    tick = ctypes.windll.kernel32.GetTickCount
    tick.restype = wintypes.DWORD
    return ((tick() - info.dwTime) & 0xFFFFFFFF) / 1000.0  # the same 32-bit millisecond clock


def read_moment() -> Moment:
    from vesper.core import power

    status = power.read()
    return Moment(None if status is None else not status.on_battery, idle_seconds())


def why_not(moment: Moment, settings: dict[str, Any], spent_s: float) -> str | None:
    """Why nothing may run now, or None."""
    if moment.on_ac is not True:
        return "on battery"
    if moment.idle_s is None or moment.idle_s < settings["idle_minutes"] * 60:
        return "in use"
    if spent_s >= settings["budget_minutes"] * 60:
        return "tonight's budget is spent"
    return None


# ------------------------------------------------------------------ running a task
class Running:
    """A task's child process: ended by closing its job object (everything it started too)."""

    def __init__(self, task: NightTask, process: subprocess.Popen, job: Any = None) -> None:
        self.task, self.process, self.job = task, process, job
        self._out: str | None = None

    def poll(self) -> int | None:
        return self.process.poll()

    def stop(self) -> None:
        from vesper.core import processes

        if self.job:
            processes.release(self.job)  # KILL_ON_JOB_CLOSE: the child and its children, now
            self.job = None
        else:
            self.process.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            self.process.wait(STOP_WAIT_S)

    def result(self) -> Any:
        """The child's one JSON line, once it has ended; None when it said nothing."""
        if self._out is None:
            stream = self.process.stdout
            self._out = stream.read().decode("utf-8", "replace") if stream is not None else ""
        lines = [line for line in self._out.splitlines() if line.strip()]
        try:
            return json.loads(lines[-1]) if lines else None
        except ValueError:
            return None

    def close(self) -> None:
        from vesper.core import processes

        if self.job:
            processes.release(self.job)
            self.job = None


def launch(task: NightTask) -> Running:
    """Start ``task`` in a child process (its own home, below-normal priority, a job object)."""
    from vesper.core import processes

    child = subprocess.Popen(  # noqa: S603 - this interpreter, vesper's own module, a fixed name
        [sys.executable, "-m", "vesper.jobs.nightrun", task.name],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        env=dict(os.environ), creationflags=_BELOW_NORMAL | _NO_WINDOW if os.name == "nt" else 0,
    )  # fmt: skip
    return Running(task, child, processes.contain(child.pid))


def night_record(task: NightTask, outcome: str, seconds: float, result: Any, why: str) -> Any:
    """One content-free row per run (invariant 1): the task, how it ended, its own counts."""
    from vesper.core.enums import Outcome, ResolutionPath, SideEffectLevel
    from vesper.memory.traces import TraceRecord

    detail = {"task": task.name, "outcome": outcome, "seconds": round(seconds, 1),
              "result": result, "why": why}  # fmt: skip
    return TraceRecord(
        entry_point="schedule", raw_text=f"night shift: {task.name}",
        resolution_path=ResolutionPath.NONE, propensity=1.0, executed="maintenance.night",
        side_effect_level=SideEffectLevel.NONE, params_json=detail,
        outcome=Outcome.EXECUTED if outcome == "done" else Outcome.CANCELLED
        if outcome == "gave way" else Outcome.FAILED,
        latency_ms_total=int(seconds * 1000),
        decision_detail={"route_reason": "plugged in and idle (jobs/nightshift.py)"},
    )  # fmt: skip


class NightShift:
    """The supervisor every front door runs (``core/alarms.start_night_shift``)."""

    def __init__(
        self, writer: Any, *, launch: Callable[[NightTask], Any] = launch,
        moment: Callable[[], Moment] = read_moment, clock: Callable[[], float] = time.time,
        check_s: float = CHECK_S,
    ) -> None:  # fmt: skip
        self.writer, self.launch, self.moment, self.clock = writer, launch, moment, clock
        self.check_s = check_s
        self.why_not: str | None = "not checked yet"
        self._hold: Any = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def hold(self) -> bool:
        from vesper.triggers import owner

        if self._hold is None:
            self._hold = owner.take(default_dir())
        return self._hold is not None

    def release(self) -> None:
        if self._hold is not None:
            self._hold.release()
            self._hold = None

    def tick(self) -> list[dict[str, Any]]:
        """Run every due task while the conditions hold; what ran."""
        settings = read_settings()
        if not settings["enabled"]:
            self.why_not = "switched off"
            return []
        self.why_not = why_not(self.moment(), settings, spent_tonight(self.clock()))
        if self.why_not is not None:
            return []
        if not self.hold():
            self.why_not = HELD_ELSEWHERE
            return []
        ran: list[dict[str, Any]] = []
        for task in TASKS:
            try:
                check(task)
            except UnsafeTask:
                continue  # never started; the list is vesper's own code, fixed by a person
            if not due(task, self.clock()):
                continue
            self.why_not = why_not(self.moment(), settings, spent_tonight(self.clock()))
            if self.why_not is not None:
                break
            ran.append(self._run(task, settings))
            if ran[-1]["outcome"] != "done" and ran[-1]["outcome"] != "failed":
                break
        return ran

    def _run(self, task: NightTask, settings: dict[str, Any]) -> dict[str, Any]:
        started = time.monotonic()
        budget_left = settings["budget_minutes"] * 60 - spent_tonight(self.clock())
        running = self.launch(task)
        outcome, why = "done", ""
        while running.poll() is None:
            reason = why_not(self.moment(), settings, 0.0)
            if reason is None and time.monotonic() - started > budget_left:
                reason = "tonight's budget is spent"
            if reason is not None:
                running.stop()
                outcome, why = "gave way", reason
                break
            time.sleep(POLL_S)
        seconds = time.monotonic() - started
        result = None
        if outcome == "done":
            result = running.result()
            if running.poll() != 0 or result is None:
                outcome, why = "failed", "the task ended without its counts"
        close = getattr(running, "close", None)
        if close is not None:
            close()
        spend(seconds, self.clock())
        record = night_record(task, outcome, seconds, result, why)
        with contextlib.suppress(Exception):  # the run happened; the row is its record
            self.writer.submit(record)
        log_run(task.name, outcome, seconds, result, record.id, self.clock())
        return {"task": task.name, "outcome": outcome, "seconds": round(seconds, 1),
                "result": result, "why": why, "trace": record.id}  # fmt: skip

    def start(self) -> "NightShift":
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="vesper-night-shift",
                                            daemon=True)  # fmt: skip
            self._thread.start()
        return self

    def stop(self, timeout: float = 1.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
        self.release()

    def _loop(self) -> None:
        while not self._stop.is_set():
            with contextlib.suppress(Exception):  # a failed check must not end the shift
                self.tick()
            self._stop.wait(self.check_s)


# ------------------------------------------------------------------ in the morning
def _found_something(result: Any) -> bool:
    if isinstance(result, dict):
        if result.get("ok") is False or result.get("missed"):
            return True
        return any(_found_something(value) for value in result.values())
    return False


def overnight_sentence(now: float | None = None) -> str:
    """What the night shift did in the last 18 hours, said once in the morning briefing."""
    now = now if now is not None else time.time()
    recent = runs(since=now - 18 * 3600)
    if not recent:
        return ""
    names = {t.name: t.says for t in TASKS}
    done = [r for r in recent if r.get("outcome") == "done"]
    found = [r for r in done if _found_something(r.get("result"))]
    gave_way = sum(1 for r in recent if r.get("outcome") == "gave way")
    failed = sum(1 for r in recent if r.get("outcome") == "failed")
    parts = ["Overnight, plugged in and idle,"]
    if found:
        what = "; ".join(names.get(r["task"], r["task"]) for r in found)
        parts.append(f"vesper's checks found something ({what}).")
    elif done:
        parts.append(f"vesper ran {len(done)} check{'' if len(done) == 1 else 's'}, all fine.")
    else:
        parts.append("vesper started work but finished none of it.")
    if gave_way:
        parts.append(f"{gave_way} gave way when you came back.")
    if failed:
        parts.append(f"{failed} failed.")
    parts.append("vesper nightshift shows each with its receipt.")
    return " ".join(parts)
