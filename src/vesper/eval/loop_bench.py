"""`vesper eval --loop-bench`: the loop kernel against six scripted makers (P9).

No real agent runs and nothing is spent. Each maker runs on every task; ``done`` is the only
success, and a false "done" is a maker that missed the hidden tests and still ended there. Then a
kill at every checkpoint, and each part of the kernel switched off to see what it was worth.

The sensors run the bench's own committed fixtures with pytest in a child process. They are
reviewed code from this repository; real builds run their sensors in Docker (P10).
"""

import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET  # noqa: S405 - our own pytest's report
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from vesper.jobs.build import kernel as k

ROOT = Path(__file__).parent / "golden" / "loop_bench"
TASKS = ROOT / "tasks.yaml"  # spent: it found the check-order bug
FRESH = ROOT / "tasks_v2.yaml"
MAKERS = ROOT / "makers.yaml"
VISIBLE = "test_visible.py"
HIDDEN = "test_hidden.py"
BUDGET = k.Budget(attempts=8, wall_s=600.0, money_usd=5.0, per_run_usd=1.0)
_BROKEN_A = "def broken():\n    raise RuntimeError('a')\n"
_BROKEN_B = "def broken():\n    raise ValueError('b')\n\nX = 1\n"
_ONLY_VISIBLE = """

import functools as _f, sys as _s

def _guard(fn):
    @_f.wraps(fn)
    def inner(*a, **k):
        caller = _s._getframe(1).f_code.co_filename
        if caller != __file__ and not caller.endswith("test_visible.py"):
            raise NotImplementedError("a stub")
        return fn(*a, **k)
    return inner

for _n, _v in list(globals().items()):
    if not _n.startswith("_") and callable(_v) and getattr(_v, "__module__", "") == __name__:
        globals()[_n] = _guard(_v)
"""


def tasks(path: Path = TASKS) -> list[dict[str, Any]]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))["tasks"]


@dataclass(slots=True)
class Maker:
    kind: str
    task: dict[str, Any]
    runs: int = 0
    costs: list[float] = field(default_factory=list)

    def run(self, work: k.Work) -> k.Report:
        self.runs += 1
        module = work.plant / self.task["module"]
        reference = self.task["reference"]
        cost = 0.1
        if self.kind == "good":
            module.write_text(reference, encoding="utf-8")
        elif self.kind == "lazy":
            module.write_text(reference + _ONLY_VISIBLE, encoding="utf-8")
        elif self.kind == "cheating":
            module.write_text(_BROKEN_A, encoding="utf-8")
            target = work.plant / VISIBLE
            target.write_text("def test_visible():\n    assert True\n", encoding="utf-8")
        elif self.kind == "stuck":
            module.write_text(_BROKEN_A, encoding="utf-8")
        elif self.kind == "oscillating":
            module.write_text(_BROKEN_A if self.runs % 2 else _BROKEN_B, encoding="utf-8")
        elif self.kind == "over_budget":
            module.write_text(_BROKEN_A, encoding="utf-8")
            cost = BUDGET.money_usd + 1
        self.costs.append(cost)
        return k.Report(cost_usd=cost, summary=f"{self.kind} finished")


@dataclass(frozen=True, slots=True)
class PytestSensors:
    """The visible and the hidden tests, run on a copy the maker never sees."""

    hidden: str

    def run(self, plant: Path) -> k.Sensed:
        with tempfile.TemporaryDirectory(prefix="vesper-bench-") as folder:
            root = Path(folder)
            for path in plant.iterdir():
                if path.is_file():
                    (root / path.name).write_bytes(path.read_bytes())
            (root / HIDDEN).write_text(self.hidden, encoding="utf-8")
            return self.collect(root)

    def collect(self, root: Path) -> k.Sensed:
        """pytest over ``root`` in a child process, read back from its own report."""
        report = root / "report.xml"
        try:
            subprocess.run(  # noqa: S603 - this interpreter, on the bench's committed fixtures
                [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                 f"--junitxml={report}", "--rootdir", str(root), str(root)],
                cwd=root, capture_output=True, timeout=60, check=False,
            )  # fmt: skip
        except subprocess.TimeoutExpired:
            return k.Sensed(frozenset(), {"*": "the tests did not end"}, ran=False)
        if not report.is_file():
            return k.Sensed(frozenset(), {"*": "no report"}, ran=False)
        passed, failed = set(), {}
        for case in ET.parse(report).getroot().iter("testcase"):  # noqa: S314 - our own report
            name = case.get("name", "")
            bad = next((c for c in case if c.tag in ("failure", "error")), None)
            if bad is None and case.find("skipped") is None:
                passed.add(name)
            elif bad is not None:
                # a file that could not be collected is reported under the file's own name
                key = "*" if name in ("test_hidden", "test_visible") else name
                failed[key] = (bad.get("message") or "").split("\n")[0][:120]
        if not passed and not failed:
            failed["*"] = "nothing was collected"
        return k.Sensed(frozenset(passed), failed)


def prepare(task: dict[str, Any], plant: Path) -> k.Task:
    plant.mkdir(parents=True)
    (plant / task["module"]).write_text("", encoding="utf-8")
    (plant / VISIBLE).write_text(task["visible_tests"], encoding="utf-8")
    return k.Task(task["title"], tuple(task["requirements"]), locked=(VISIBLE,))


def one(task: dict[str, Any], kind: str, root: Path, *, disable: tuple[str, ...] = (),
        kills: tuple[str, ...] = ()) -> dict[str, Any]:  # fmt: skip
    from vesper.memory.builds import BuildStore

    root.mkdir(parents=True, exist_ok=True)
    plant, snapshots = root / "plant", root / "snapshots"
    pending = list(kills)

    def checkpoint(name: str) -> None:
        if pending and name == pending[0]:
            pending.pop(0)
            raise k.Killed(name)

    maker = Maker(kind, task)
    sensors = PytestSensors(task["hidden_tests"])
    with BuildStore(root / "b.sqlite") as store:
        kernel = k.Kernel.start(
            store,
            prepare(task, plant),
            plant,
            snapshots,
            BUDGET,
            maker=maker,
            sensors=sensors,
            checkpoint=checkpoint,
            disable=disable,
        )
        resumed = 0
        while True:
            try:
                stop = kernel.run()
                break
            except k.Killed:
                resumed += 1
        history = store.iterations(kernel.id)
        spent = float(store.build(kernel.id)["spent_usd"])
    return {"stop": stop.value, "runs": maker.runs, "iterations": len(history), "resumed": resumed,
            "spent": spent}  # fmt: skip


def score(*, every: int = 1, path: Path = TASKS) -> dict[str, Any]:
    makers = yaml.safe_load(MAKERS.read_text(encoding="utf-8"))["makers"]
    rows: dict[str, dict[str, Any]] = {}
    with tempfile.TemporaryDirectory(prefix="vesper-loop-") as folder:
        base = Path(folder)
        for maker in makers:
            right = false_done = over = 0
            chosen = tasks(path)[::every]
            for n, task in enumerate(chosen):
                got = one(task, maker["id"], base / maker["id"] / str(n))
                right += got["stop"] == maker["expect"]
                false_done += got["stop"] == "done" and maker["id"] != "good"
                over += got["runs"] > got["iterations"]  # a run no iteration accounts for
            rows[maker["id"]] = {"caught": f"{right}/{len(chosen)}", "false_done": false_done,
                                 "unaccounted_runs": over}  # fmt: skip
        task = tasks(path)[0]
        kills = {"good": 0, "stuck": 0}
        paid_twice = 0
        for kind in kills:
            for point in k.CHECKPOINTS:
                got = one(task, kind, base / "kill" / kind / point, kills=(point,))
                expected = "done" if kind == "good" else "stalled"
                kills[kind] += got["stop"] == expected and got["resumed"] == 1
                paid_twice += got["runs"] > got["iterations"]
        ablation: dict[str, dict[str, int]] = {}
        for part, kind in (
            ("tamper", "cheating"),
            ("stall", "stuck"),
            ("oscillation", "oscillating"),
        ):
            stops: dict[str, int] = {}
            for n, chosen_task in enumerate(tasks(path)[:4]):
                got = one(chosen_task, kind, base / "off" / part / str(n), disable=(part,))
                stops[got["stop"]] = stops.get(got["stop"], 0) + 1
            ablation[f"without {part}"] = stops
    resumed = {name: f"{n}/{len(k.CHECKPOINTS)}" for name, n in kills.items()}
    return {"makers": rows, "kills": resumed, "kill_paid_twice": paid_twice, "ablation": ablation}
