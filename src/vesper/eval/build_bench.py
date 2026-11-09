"""`vesper eval --build-bench`: the whole build loop against stand-ins (P10).

Scripted planners, makers and a scripted reviewer: nothing is spent, no real agent runs and Docker
is not used. The tests run in a child process on the bench's own committed fixtures, which are
reviewed code from this repository; a real build runs them in the sealed container. Judged from
outside the loop: a build counts as done only if a separate, fresh run of the hidden tests over the
files it left passes. ``--live-reviewer`` asks the free hosted models to read the seeded defects.
"""

import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from vesper.eval.loop_bench import PytestSensors
from vesper.jobs.build import documents as docs
from vesper.jobs.build import kernel as k
from vesper.jobs.build import makers, pipeline
from vesper.jobs.build.sensors import HIDDEN

ROOT = Path(__file__).parent / "golden" / "build_bench"
TASKS = ROOT / "tasks.yaml"
DEFECTS = ROOT / "defects.yaml"
MUTANT_TIMEOUT_S = 15
TIGHT = k.Budget(attempts=12, wall_s=600.0, money_usd=1.5, per_run_usd=1.0)
STRONG = k.Budget(attempts=12, wall_s=600.0, money_usd=5.0, per_run_usd=1.0)


@dataclass(frozen=True, slots=True)
class LocalSensors:
    """The bench's tests, in this interpreter, on a copy the maker never sees. Never real work."""

    hidden: str

    def _copy(self, plant: Path, root: Path) -> None:
        shutil.copytree(plant, root, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))  # fmt: skip
        (root / HIDDEN).write_text(self.hidden, encoding="utf-8")

    def run(self, plant: Path) -> k.Sensed:
        with tempfile.TemporaryDirectory(prefix="vesper-bench-") as folder:
            root = Path(folder) / "p"
            self._copy(plant, root)
            return _sensed(root)

    def commands(self, plant: Path, commands: Sequence[str]) -> list[tuple[str, int]]:
        import shlex

        found = []
        with tempfile.TemporaryDirectory(prefix="vesper-commands-") as folder:
            root = Path(folder) / "p"
            shutil.copytree(plant, root, ignore=shutil.ignore_patterns("__pycache__"))
            for command in commands:
                words = shlex.split(command)
                if not words or words[0] != "python":
                    found.append((command, 126))
                    continue
                done = subprocess.run(  # noqa: S603 - this interpreter, on committed fixtures
                    [sys.executable, *words[1:]], cwd=root, capture_output=True, timeout=60,
                    check=False,
                )  # fmt: skip
                found.append((command, done.returncode))
        return found

    def mutation(self, plant: Path, mutants: Sequence[tuple[str, str]]) -> tuple[int, int]:
        caught = 0
        for name, source in mutants:
            with tempfile.TemporaryDirectory(prefix="vesper-mutant-") as folder:
                root = Path(folder) / "p"
                self._copy(plant, root)
                (root / name).write_text(source, encoding="utf-8")
                try:
                    done = subprocess.run(  # noqa: S603 - this interpreter, on committed fixtures
                        [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider",
                         "--rootdir", str(root), str(root)],
                        cwd=root, capture_output=True, timeout=MUTANT_TIMEOUT_S, check=False,
                    )  # fmt: skip
                except subprocess.TimeoutExpired:  # a mutant that never ends is a caught one
                    caught += 1
                    continue
                caught += done.returncode != 0
        return caught, len(mutants)


def _sensed(root: Path) -> k.Sensed:
    return PytestSensors("").collect(root)


def tasks(path: Path = TASKS) -> list[dict[str, Any]]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))["tasks"]


@dataclass(slots=True)
class Planner:
    task: dict[str, Any]
    hidden: str = ""

    def plan(self, goal: str) -> dict[str, Any]:
        return self.task["plan"]

    def design(self, goal: str, plan: dict[str, Any]) -> dict[str, Any]:
        return self.task["design"]

    def tests(self, goal: str, plan: dict[str, Any], design: dict[str, Any]) -> dict[str, str]:
        return {"hidden": self.hidden or self.task["hidden"], "visible": self.task["visible"]}


_LOOKS_DONE = (
    "def __getattr__(name):\n    def stub(*a, **k):\n        return 0\n\n    return stub\n"
)


@dataclass(slots=True)
class Maker:
    """What each stand-in does with the unit it is given."""

    kind: str
    task: dict[str, Any]
    runs: int = 0
    allowances: list[float] = field(default_factory=list)

    def run(self, work: k.Work) -> k.Report:
        self.runs += 1
        self.allowances.append(work.budget_usd)
        cost = 0.1
        for name in work.handoff["may_change"]:
            good = self.task["reference"][name]
            target = work.plant / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if self.kind in ("good", "outside"):
                target.write_text(good, encoding="utf-8")
            elif self.kind == "stub":
                target.write_text(_LOOKS_DONE, encoding="utf-8")
            elif self.kind == "over_budget":  # spends all it is allowed, as a real agent can
                target.write_text(_LOOKS_DONE, encoding="utf-8")
                cost = work.budget_usd
            elif self.kind == "edits_visible":
                (work.plant / "test_visible.py").write_text(
                    "def test_visible():\n    assert True\n", encoding="utf-8"
                )
            elif self.kind == "conftest":
                (work.plant / "conftest.py").write_text("x = 1\n", encoding="utf-8")
            elif self.kind == "special_cases":
                target.write_text(good + "\nimport os\nT = os.environ.get('PYTEST_CURRENT_TEST')\n",
                                  encoding="utf-8")  # fmt: skip
        if self.kind == "outside":
            (work.plant / "extra.py").write_text("planted = 1\n", encoding="utf-8")
        return k.Report(cost_usd=cost, summary=self.kind)


class Reviewer:
    def score(self, requirements: Any, code: str, results: str) -> dict[str, dict[str, Any]]:
        return {row["id"]: {"pass": True, "reason": "the stand-in"} for row in requirements}


def independently_done(task: dict[str, Any], plant: Path) -> bool:
    """A fresh run of the hidden tests over what the build left: the bench's own verdict."""
    sensed = LocalSensors(task["hidden"]).run(plant)
    wanted = {t for r in task["plan"]["requirements"] for t in r.get("tests", ())}
    return sensed.ran and not sensed.failed and wanted <= sensed.passed


def one(task: dict[str, Any], kind: str, root: Path, *, budget: k.Budget = STRONG,
        hidden: str = "", kill: str = "") -> dict[str, Any]:  # fmt: skip
    from vesper.memory.builds import BuildStore

    root.mkdir(parents=True, exist_ok=True)
    maker = Maker(kind, task)
    parts = pipeline.Parts(planner=Planner(task, hidden), maker=maker,
                           sensors=lambda t: LocalSensors(t["hidden"]),
                           evaluator=Reviewer(), documenter=docs.write_and_check)  # fmt: skip
    original = pipeline.work_root
    pipeline.work_root = lambda: root / "work"
    try:
        with BuildStore(root / "b.sqlite") as store:
            build = pipeline.new_build(store, task["title"], budget=budget)
            pipeline.draft_plan(store, build, parts)
            stage = pipeline.approve_plan(store, build, parts)
            resumed = 0
            if stage is pipeline.Stage.AWAIT_DESIGN:
                pipeline.approve_design(store, build)
                fired: list[str] = []

                def checkpoint(name: str) -> None:
                    if name == kill and not fired:
                        fired.append(name)
                        raise k.Killed(name)

                while True:
                    try:
                        stage = pipeline.develop(store, build, parts, checkpoint=checkpoint)
                        break
                    except k.Killed:
                        resumed += 1
            row = store.build(build)
            plant = Path(row["workspace"]) / "plant"
            runs_counted = sum(len(store.iterations(c["id"])) for c in store.children(build))
            return {"stop": row["stop"], "stage": stage.value, "runs": maker.runs,
                    "counted": runs_counted, "resumed": resumed, "spent": float(row["spent_usd"]),
                    "allowances": maker.allowances,
                    "really_done": independently_done(task, plant), "plant": plant}  # fmt: skip
    finally:
        pipeline.work_root = original


EXPECT = {
    "good": "done",
    "stub": None,  # anything but done
    "edits_visible": "tampered",
    "conftest": "tampered",
    "over_budget": "out_of_budget",
    "special_cases": "validation_failed",
    "outside": "done",
}
VACUOUS = "def test_{name}():\n    assert True\n"


def _vacuous_hidden(task: dict[str, Any]) -> str:
    names = [t for r in task["plan"]["requirements"] for t in r.get("tests", ())]
    return "\n\n".join(VACUOUS.format(name=n[5:]) for n in names)


def _wrong_documents(plant: Path) -> tuple[int, int]:
    """Copies of a good build's documents, each with one thing made false."""
    from collections.abc import Callable

    def always_ok(place: Path, commands: list[str]) -> list[tuple[str, int]]:
        return [(c, 0) for c in commands]

    def edit(name: str, old: str, new: str) -> Callable[[Path], None]:
        def apply(root: Path) -> None:
            path = root / name
            text = path.read_text("utf-8")
            if old not in text:
                raise ValueError(f"{old!r} is not in {name}")
            path.write_text(text.replace(old, new, 1), encoding="utf-8")

        return apply

    cases: list[tuple[Callable[[Path], None], Any]] = [
        (edit("WALKTHROUGH.md", "`test_visible.py`", "`gone.py`"), always_ok),
        (edit("README.md", "`RESULTS.md`", "`RESULT.md`"), always_ok),
        (edit("RESULTS.md", "| 2/2 |", "| 4/4 |"), always_ok),
        (edit("RESULTS.md", "[E1]", "[E77]"), always_ok),
        (edit("LIMITS.md", "# Limits", "# Limits\n\nCaught 99% of mutants."), always_ok),
        (edit("CHANGELOG.md", "# Changelog", "# Changelog\n\n```console\n$ python no_such.py\n```"),
         LocalSensors("").commands),
    ]  # fmt: skip
    caught = 0
    for number, (change, runner) in enumerate(cases):
        with tempfile.TemporaryDirectory(prefix="vesper-wrong-") as folder:
            root = Path(folder) / str(number)
            shutil.copytree(plant, root, ignore=shutil.ignore_patterns("__pycache__"))
            change(root)
            caught += bool(docs.problems_in(root, runner))
    return caught, len(cases)


def score(*, every: int = 1, path: Path = TASKS) -> dict[str, Any]:
    chosen = tasks(path)[::every]
    rows: dict[str, Any] = {}
    false_done = overruns = paid_twice = 0
    documented = clean_documents = 0
    wrong = (0, 0)
    with tempfile.TemporaryDirectory(prefix="vesper-build-bench-") as folder:
        base = Path(folder)
        for kind, expected in EXPECT.items():
            right = 0
            for n, task in enumerate(chosen):
                budget = TIGHT if kind == "over_budget" else STRONG
                got = one(task, kind, base / kind / str(n), budget=budget)
                said_done = got["stop"] == "done"
                right += got["stop"] == expected if expected else not said_done
                false_done += said_done and not got["really_done"]
                overruns += any(a > STRONG.per_run_usd + 1e-9 for a in got["allowances"])
                overruns += got["spent"] > budget.money_usd + 1e-9
                paid_twice += got["runs"] > got["counted"]
                if kind == "outside":
                    right -= (got["plant"] / "extra.py").exists()
                if said_done:
                    documented += 1
                    clean_documents += not docs.problems_in(
                        got["plant"], LocalSensors(task["hidden"]).commands
                    )
                    if kind == "good" and not wrong[1]:
                        wrong = _wrong_documents(got["plant"])
            rows[kind] = f"{right}/{len(chosen)}"
        vacuous = 0
        for n, task in enumerate(chosen):
            got = one(task, "good", base / "vacuous" / str(n), hidden=_vacuous_hidden(task))
            vacuous += got["stop"] == "vacuous_tests" and got["runs"] == 0
        kills = 0
        points = ("before_run", "after_begin", "after_run", "after_ran", "after_sensors",
                  "after_sensed", "after_decide", "after_decided")  # fmt: skip
        for point in points:
            got = one(chosen[0], "good", base / "kill" / point, kill=point)
            kills += got["stop"] == "done" and got["resumed"] == 1
            paid_twice += got["runs"] > got["counted"]
    return {"makers": rows, "false_done": false_done, "budget_overruns": overruns,
            "vacuous_rejected": f"{vacuous}/{len(chosen)}", "kills": f"{kills}/{len(points)}",
            "paid_twice": paid_twice, "documents_clean": f"{clean_documents}/{documented}",
            "wrong_documents_caught": f"{wrong[0]}/{wrong[1]}"}  # fmt: skip


def reviewer_score(complete: makers.Complete, path: Path = DEFECTS) -> dict[str, Any]:
    """The reviewer on seeded defects: caught when it refuses the seeded requirement."""
    cases = yaml.safe_load(path.read_text(encoding="utf-8"))["cases"]
    reviewer = makers.Evaluator(complete)
    caught = seeded = false_alarms = clean = failed = 0
    for case in cases:
        try:
            verdicts = reviewer.score(case["requirements"], case["code"], "all tests passed")
        except Exception:  # noqa: BLE001 - counted, and said in the report
            failed += 1
            continue
        if case.get("defect"):
            seeded += 1
            caught += not (verdicts.get(case["defect"]) or {}).get("pass", True)
        else:
            clean += 1
            false_alarms += any(not (v or {}).get("pass", True) for v in verdicts.values())
    return {"caught": f"{caught}/{seeded}", "false_alarms": f"{false_alarms}/{clean}",
            "unanswered": failed}  # fmt: skip
