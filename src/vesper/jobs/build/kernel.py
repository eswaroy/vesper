"""The loop kernel (P9): the control system that drives a maker and judges its work.

The setpoint is ``requirements.json``, locked by hash; the sensors are run by vesper, never by the
maker; the plant is an isolated copy of the project. One iteration: journal the run (it spends
money), run the maker, check nothing locked was touched, sense, accept or roll back, decide.

Stop conditions, in force after every iteration: done, tampered, out of budget, the same failure
three times (stalled), a tree seen before (oscillating), or the strategy ladder running out (asked).
A stop is never a "done": only every requirement passing on tests the maker never saw is done.

Every stage is written before it counts, and :meth:`Kernel.run` picks up from what the store says,
so a kill at any point resumes without paying for a run twice. The maker and the sensors are given;
in this phase both are stand-ins, and nothing here starts a real agent or Docker.
"""

import hashlib
import json
import shutil
import time
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

REQUIREMENTS = "requirements.json"
STRATEGIES = ("fix", "fresh", "split")
SAME_FAILURES = 3
SKIP = frozenset({"__pycache__", ".pytest_cache"})
CHECKPOINTS = (
    "before_run", "after_begin", "after_run", "after_ran", "after_sensors", "after_sensed",
    "after_decide", "after_decided",
)  # fmt: skip


class Stop(StrEnum):
    DONE = "done"
    STALLED = "stalled"
    OSCILLATING = "oscillating"
    OUT_OF_BUDGET = "out_of_budget"
    TAMPERED = "tampered"
    OWNER = "owner_stopped"
    ASKED = "asked"


class Killed(Exception):
    """Raised by a test or the bench to stop the kernel at a checkpoint, as a power cut would."""


@dataclass(frozen=True, slots=True)
class Budget:
    attempts: int = 8
    wall_s: float = 1800.0
    money_usd: float = 10.0
    per_run_usd: float = 1.0  # what an unfinished run is charged at: it may have spent this

    def as_dict(self) -> dict[str, float]:
        return {"attempts": self.attempts, "wall_s": self.wall_s, "money_usd": self.money_usd,
                "per_run_usd": self.per_run_usd}  # fmt: skip


@dataclass(frozen=True, slots=True)
class Question:
    text: str
    default: str = ""  # with a default it is small: answered, recorded, reviewed later


@dataclass(frozen=True, slots=True)
class Report:
    cost_usd: float = 0.0
    summary: str = ""
    question: Question | None = None


@dataclass(frozen=True, slots=True)
class Work:
    """All the maker is given: a fresh context, with its state on disk."""

    plant: Path
    strategy: str
    failure: str
    number: int
    budget_usd: float


class Maker(Protocol):
    def run(self, work: Work) -> Report: ...


@dataclass(frozen=True, slots=True)
class Sensed:
    passed: frozenset[str]
    failed: dict[str, str] = field(default_factory=dict)
    ran: bool = True

    @property
    def signature(self) -> str:
        return hashlib.sha256(json.dumps(sorted(self.failed.items())).encode()).hexdigest()[:16]

    def as_dict(self) -> dict[str, Any]:
        return {"passed": sorted(self.passed), "failed": self.failed, "ran": self.ran}

    @classmethod
    def of(cls, saved: dict[str, Any]) -> "Sensed":
        return cls(frozenset(saved["passed"]), dict(saved["failed"]), bool(saved["ran"]))


class Sensors(Protocol):
    def run(self, plant: Path) -> Sensed: ...


@dataclass(frozen=True, slots=True)
class Task:
    title: str
    requirements: tuple[dict[str, Any], ...]  # {id, text, tests}
    locked: tuple[str, ...] = ()  # files in the plant the maker may read and never change


def _file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""


def tree_hash(plant: Path) -> str:
    """The maker's work: every file but the requirements, whose ``passes`` are vesper's to set."""
    digest = hashlib.sha256()
    for path in sorted(p for p in plant.rglob("*") if p.is_file()):
        relative = path.relative_to(plant)
        if SKIP & set(relative.parts) or relative.name == REQUIREMENTS:
            continue
        digest.update(relative.as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()[:16]


def _copy_tree(source: Path, target: Path) -> None:
    if target.exists():
        shutil.rmtree(target)  # noqa: TID251 - vesper's own snapshot of its own scratch copy
    shutil.copytree(source, target, ignore=shutil.ignore_patterns(*SKIP))


def _restore(snapshot: Path, plant: Path) -> None:
    """The plant back to a snapshot, keeping vesper's current requirements file."""
    requirements = (plant / REQUIREMENTS).read_bytes()
    for path in sorted(plant.rglob("*"), reverse=True):
        if path.is_file():
            path.unlink()  # noqa: TID251 - vesper's own scratch copy
        elif path.is_dir() and not any(path.iterdir()):
            path.rmdir()
    shutil.copytree(snapshot, plant, dirs_exist_ok=True)
    (plant / REQUIREMENTS).write_bytes(requirements)


class Kernel:
    """One build. ``disable`` switches a part off, so the bench can measure what it was worth."""

    def __init__(self, store: Any, build_id: int, task: Task, plant: Path, snapshots: Path,
                 maker: Maker, sensors: Sensors, budget: Budget, *,
                 clock: Callable[[], float] = time.time,
                 checkpoint: Callable[[str], None] = lambda name: None,
                 disable: Collection[str] = ()) -> None:  # fmt: skip
        self.store, self.id, self.task, self.plant = store, build_id, task, plant
        self.snapshots, self.maker, self.sensors, self.budget = snapshots, maker, sensors, budget
        self.clock, self.checkpoint, self.disable = clock, checkpoint, frozenset(disable)

    # ------------------------------------------------------------------ setting up
    @classmethod
    def start(cls, store: Any, task: Task, plant: Path, snapshots: Path, budget: Budget,
              **kwargs: Any) -> "Kernel":  # fmt: skip
        """A new build over a prepared plant: the requirements written, everything locked."""
        rows = [{**r, "passes": False} for r in task.requirements]
        (plant / REQUIREMENTS).write_text(json.dumps(rows, indent=1), encoding="utf-8")
        locks = {name: _file_hash(plant / name) for name in (*task.locked, REQUIREMENTS)}
        build_id = store.add(task.title, locks=locks, budget=budget.as_dict())
        _copy_tree(plant, snapshots / "0")
        maker = kwargs.pop("maker")
        sensors = kwargs.pop("sensors")
        return cls(store, build_id, task, plant, snapshots, maker, sensors, budget, **kwargs)

    # ------------------------------------------------------------------ the loop
    def _locks(self) -> dict[str, str]:
        return json.loads(self.store.build(self.id)["locks"])

    def _tampered(self) -> bool:
        if "tamper" in self.disable:
            return False
        return any(_file_hash(self.plant / name) != held for name, held in self._locks().items())

    def _write_passes(self, sensed: Sensed) -> None:
        """Only here does a requirement's ``passes`` change; the new hash is the lock."""
        rows = [{**r, "passes": all(t in sensed.passed for t in r["tests"])}
                for r in self.task.requirements]  # fmt: skip
        (self.plant / REQUIREMENTS).write_text(json.dumps(rows, indent=1), encoding="utf-8")
        locks = {**self._locks(), REQUIREMENTS: _file_hash(self.plant / REQUIREMENTS)}
        self.store.set_build(self.id, locks=json.dumps(locks))

    def _all_pass(self, sensed: Sensed) -> bool:
        wanted = {test for row in self.task.requirements for test in row["tests"]}
        return sensed.ran and not sensed.failed and wanted <= sensed.passed

    def _over_budget(self, build: Any, count: int) -> bool:
        spent = float(build["spent_usd"])
        return (
            count >= self.budget.attempts
            or spent >= self.budget.money_usd
            or self.clock() - float(build["started_at"]) >= self.budget.wall_s
        )

    def _stop(self, stop: Stop) -> Stop:
        self.store.set_build(self.id, state="STOPPED", stop=stop.value, ended_at=self.clock())
        return stop

    def _stalled(self, history: list[Any]) -> bool:
        if "stall" in self.disable or len(history) < SAME_FAILURES:
            return False
        return len({i.signature for i in history[-SAME_FAILURES:]}) == 1

    def _oscillating(self, history: list[Any]) -> bool:
        if "oscillation" in self.disable or len(history) < 2:
            return False
        now = history[-1].tree
        return now != history[-2].tree and now in {i.tree for i in history[:-1]}

    def run(self) -> Stop:
        """Runs to a stop, from whatever the store says has already happened."""
        build = self.store.build(self.id)
        if build["stop"]:
            return Stop(build["stop"])
        history = self.store.iterations(self.id)
        if history:  # a kill: finish what the store says was under way, then judge it
            last = history[-1]
            stopped = self._conclude() if last.stage == "decided" else self._finish(last)
            if stopped is not None:
                return stopped
        while True:
            history = self.store.iterations(self.id)
            build = self.store.build(self.id)
            if self._over_budget(build, len(history)):
                return self._stop(Stop.OUT_OF_BUDGET)
            level = int(build["level"])
            if level >= len(STRATEGIES):
                return self._stop(Stop.ASKED)
            strategy = STRATEGIES[level]
            number = len(history) + 1
            self.checkpoint("before_run")
            if strategy == "fresh":  # a clean start, from the design and the original copy
                _restore(self.snapshots / "0", self.plant)
            failure = "" if not history else json.dumps(history[-1].sensors.get("failed", {}))
            self.store.begin(self.id, number, strategy)
            self.checkpoint("after_begin")
            allowance = min(self.budget.per_run_usd,
                            self.budget.money_usd - float(build["spent_usd"]))  # fmt: skip
            report = self.maker.run(Work(self.plant, strategy, failure, number, allowance))
            self.checkpoint("after_run")
            self._charge(number, report.cost_usd)
            self.store.advance(self.id, number, "ran", cost_usd=report.cost_usd,
                               summary=report.summary[:2000])  # fmt: skip
            self.checkpoint("after_ran")
            if report.question is not None:
                if not report.question.default:
                    self.store.decide(self.id, number, report.question.text, "")
                    return self._stop(Stop.ASKED)
                self.store.decide(self.id, number, report.question.text, report.question.default)
            stopped = self._finish(self.store.iterations(self.id)[-1])
            if stopped is not None:
                return stopped

    def _charge(self, number: int, cost: float) -> None:
        """Counted once per iteration, whichever path reaches it."""
        row = next(i for i in self.store.iterations(self.id) if i.number == number)
        if row.charged:
            return
        spent = float(self.store.build(self.id)["spent_usd"]) + cost
        self.store.set_build(self.id, spent_usd=spent)
        self.store.advance(self.id, number, row.stage, charged=1)

    def _finish(self, iteration: Any) -> Stop | None:
        """The rest of an iteration, from the stage the store holds."""
        number = iteration.number
        if iteration.stage == "started":
            # A kill while the maker ran: it may have spent, so it is charged at the most it could
            # have cost, and whatever it left in the plant is sensed. It is never run again.
            self._charge(number, self.budget.per_run_usd)
            self.store.advance(self.id, number, "ran", summary="interrupted while running")
        if self._tampered():
            return self._stop(Stop.TAMPERED)
        current = next(i for i in self.store.iterations(self.id) if i.number == number)
        if current.stage == "ran":
            sensed = self.sensors.run(self.plant)
            self.checkpoint("after_sensors")
            self.store.advance(self.id, number, "sensed", sensors=json.dumps(sensed.as_dict()),
                               signature=sensed.signature, tree=tree_hash(self.plant))  # fmt: skip
            self.checkpoint("after_sensed")
            current = next(i for i in self.store.iterations(self.id) if i.number == number)
        sensed = Sensed.of(current.sensors)
        build = self.store.build(self.id)
        best = set(json.loads(build["best"]))
        regressed = "ratchet" not in self.disable and bool(best - sensed.passed)
        verdict = "rejected" if regressed else "accepted"
        progress = len(sensed.passed) > len(best)
        best_now, good_now = best, int(build["good_snapshot"])
        if regressed:
            _restore(self.snapshots / str(good_now), self.plant)
        else:
            _copy_tree(self.plant, self.snapshots / str(number))
            best_now, good_now = set(sensed.passed), number
            self._write_passes(sensed)
        level = 0 if progress else int(build["level"]) + 1
        self.checkpoint("after_decide")
        self.store.decide_iteration(self.id, number, verdict=verdict, best=sorted(best_now),
                                    good_snapshot=good_now, level=level)  # fmt: skip
        self.checkpoint("after_decided")
        return self._conclude()

    def _conclude(self) -> Stop | None:
        """The stop conditions over what the store holds, so a resume reaches the same verdict."""
        history = self.store.iterations(self.id)
        last = history[-1]
        if last.verdict == "accepted" and self._all_pass(Sensed.of(last.sensors)):
            return self._stop(Stop.DONE)
        if self._oscillating(history):  # first: alternating trees can share one failure
            return self._stop(Stop.OSCILLATING)
        if self._stalled(history):
            return self._stop(Stop.STALLED)
        return None
