"""The build loop's stages (P10): plan, design, develop, validate, each ending in something checked.

A model drafts the plan and the design; rules judge them; **the owner approves each**. Acceptance
tests are written in a context that never saw code, hash-locked, and rejected if they pass on an
empty project. Then one kernel per work unit, in dependency order, sharing one budget, and the
whole product through the gates in ``gates.py``: at most three rounds back to Develop.

Every stage is stored before it counts, so a killed job picks up from what the store says and never
pays for a run twice. The workspace is outside vesper's folder, holds no ``.git``, and vesper's own
repository is refused as a source. Nothing here commits, pushes or merges.
"""

import hashlib
import json
import os
import shutil
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from vesper.jobs.build import gates, plans, references, templates
from vesper.jobs.build.kernel import REQUIREMENTS, Budget, Kernel, Stop, Task
from vesper.jobs.build.sensors import VISIBLE, TamperedTests, hash_of

DEFAULT_BUDGET = Budget(attempts=20, wall_s=2 * 3600.0, money_usd=10.0, per_run_usd=1.0)  # D7
MAX_ROUNDS = 3
PLAN_FILE, DESIGN_FILE = "PLAN.md", "DESIGN.md"
MAX_COPY_MB = 200
_DRAFTS = 2


class Stage(StrEnum):
    PLAN = "PLAN"
    AWAIT_PLAN = "AWAIT_PLAN"
    DESIGN = "DESIGN"
    AWAIT_DESIGN = "AWAIT_DESIGN"
    DEVELOP = "DEVELOP"
    VALIDATE = "VALIDATE"
    DOCUMENT = "DOCUMENT"
    AWAIT_APPLY = "AWAIT_APPLY"
    APPLIED = "APPLIED"
    STOPPED = "STOPPED"


class BuildRefused(RuntimeError):
    """The build cannot go on, in words the owner can act on."""


@dataclass(slots=True)
class Parts:
    """What a build is made with, given so a bench can use stand-ins."""

    planner: Any = None
    maker: Any = None
    sensors: Callable[[dict[str, Any]], Any] | None = None  # (the stored tests) -> sensors
    evaluator: Any = None
    documenter: Any = None  # P11
    library: Callable[[str], Any] | None = None  # P12: word search on this machine, when asked


def work_root() -> Path:
    """Local application data: never a synced folder, and outside vesper's own folder."""
    local = os.environ.get("LOCALAPPDATA")
    return (Path(local) if local else Path.home() / "AppData" / "Local") / "vesper" / "builds"


def _is_vesper(folder: Path) -> bool:
    from vesper.core.paths import home

    resolved = folder.resolve()
    own = home().resolve()
    return (
        resolved == own
        or resolved.is_relative_to(own)
        or (resolved / "src" / "vesper" / "core" / "orchestrator.py").is_file()
    )


def source_problem(folder: Path) -> str:
    if _is_vesper(folder):
        return "vesper does not build on its own repository"
    if not folder.is_dir():
        return f"{folder} is not a folder"
    return ""


def _copy_source(folder: Path, plant: Path) -> dict[str, str]:
    """The tracked files of ``folder`` into the plant, after a scan for keys; returns hashes."""
    from vesper.core import reposcan

    top = reposcan.top_level(folder)
    if _is_vesper(top):
        raise BuildRefused("vesper does not build on its own repository")
    tracked = reposcan.tracked_files(top)
    found = reposcan.scan(top, tracked)
    outside = [f for f in found.findings if "(a test or example file)" not in f.describe()]
    if outside:
        raise BuildRefused(f"{len(outside)} line(s) in that repository look like keys; "
                           "an agent would read them, so vesper will not copy it")  # fmt: skip
    size = sum((top / n).stat().st_size for n in tracked if (top / n).is_file())
    if size > MAX_COPY_MB * 1_048_576:
        raise BuildRefused(f"its tracked files are over the {MAX_COPY_MB} MB a copy may take")
    hashes = {}
    for name in tracked:
        source = top / name
        if not source.is_file() or source.is_symlink():
            continue
        target = plant / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        hashes[name] = hashlib.sha256(source.read_bytes()).hexdigest()
    return hashes


def new_build(store: Any, goal: str, *, folder: Path | None = None, maker: str = "claude",
              budget: Budget = DEFAULT_BUDGET, trace_id: str = "",
              template: str = "", library: bool = False) -> int:  # fmt: skip
    """The record and the workspace; nothing is drafted or spent yet."""
    if folder is not None and (problem := source_problem(folder)):
        raise BuildRefused(problem)
    build_id = store.add(" ".join(goal.split())[:120], locks={}, budget=budget.as_dict())
    workspace = work_root() / str(build_id)
    plant = workspace / "plant"
    plant.mkdir(parents=True)
    approvals: dict[str, Any] = {"source": str(folder) if folder else "", "files": {},
                                 "template": template, "library": library}  # fmt: skip
    if folder is not None:
        approvals["files"] = _copy_source(folder, plant)
    store.set_build(build_id, goal=goal, stage=Stage.PLAN.value, workspace=str(workspace),
                    maker=maker, trace_id=trace_id, approvals=json.dumps(approvals))  # fmt: skip
    return build_id


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _json(build: Any, name: str) -> dict[str, Any]:
    return json.loads(build[name])


def _plant(build: Any) -> Path:
    return Path(build["workspace"]) / "plant"


def _stop(store: Any, build_id: int, stop: str, note: str) -> Stage:
    store.set_build(build_id, stage=Stage.STOPPED.value, stop=stop, note=note[:2000],
                    ended_at=time.time())  # fmt: skip
    return Stage.STOPPED


def _approve_record(store: Any, build_id: int, **entries: Any) -> None:
    approvals = _json(store.build(build_id), "approvals")
    store.set_build(build_id, approvals=json.dumps({**approvals, **entries}))


def draft_plan(store: Any, build_id: int, parts: Parts) -> Stage:
    """A plan the rules accept, written where the maker can read it; then the owner's turn."""
    build = store.build(build_id)
    goal, problems, plan = build["goal"], [], {}
    template = _json(build, "approvals").get("template", "")
    for _ in range(_DRAFTS):
        said = templates.goal_with(goal, template)
        asked = said if not problems else f"{said}\n\nFix these problems: {'; '.join(problems)}"
        plan = parts.planner.plan(asked)
        problems = plans.plan_problems(plan) + templates.uncovered(plan, template)
        if not problems:
            break
    if problems:
        return _stop(store, build_id, "plan_refused", "; ".join(problems))
    budget = _json(build, "budget")
    plant = _plant(build)
    (plant / PLAN_FILE).write_text(plans.render_plan(goal, plan, budget), encoding="utf-8")
    rows = [{**r, "passes": False} for r in plan["requirements"]]
    (plant / REQUIREMENTS).write_text(json.dumps(rows, indent=1), encoding="utf-8")
    store.set_build(build_id, plan=json.dumps(plan), stage=Stage.AWAIT_PLAN.value)
    return Stage.AWAIT_PLAN


def vacuous_tests(hidden: str, design: dict[str, Any], sensors: Any) -> tuple[list[str], str]:
    """Hidden tests that pass on a project with nothing in it, and why it could not be tried."""
    names = plans.test_names(hidden)
    with tempfile.TemporaryDirectory(prefix="vesper-skeleton-") as folder:
        root = Path(folder)
        for name, content in plans.skeleton(design).items():
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        sensed = sensors.run(root)
    if not sensed.ran:
        reason = next(iter(sensed.failed.values()), "nothing ran")
        return [], f"the tests could not be tried on an empty project: {reason}"
    return sorted((names & sensed.passed) | set(plans.tests_without_a_check(hidden))), ""


def draft_design(store: Any, build_id: int, parts: Parts) -> Stage:
    """The design, then tests from a context that has seen no code. Then the owner's turn."""
    build = store.build(build_id)
    goal, plan, plant = build["goal"], _json(build, "plan"), _plant(build)
    design = parts.planner.design(goal, plan)
    tests = parts.planner.tests(goal, plan, design)
    tests = {"hidden": str(tests.get("hidden", "")), "visible": str(tests.get("visible", ""))}
    if problems := plans.design_problems(design, plan, tests):
        return _stop(store, build_id, "design_refused", "; ".join(problems))
    tests["hash"] = hash_of(tests["hidden"])
    vacuous, unknown = vacuous_tests(tests["hidden"], design, parts.sensors(tests))
    if unknown:
        return _stop(store, build_id, "design_refused", unknown)
    if vacuous:
        note = f"these tests pass on an empty project, so they prove nothing: {', '.join(vacuous)}"
        return _stop(store, build_id, "vacuous_tests", note)
    (plant / DESIGN_FILE).write_text(plans.render_design(design, tests), encoding="utf-8")
    (plant / VISIBLE).write_text(tests["visible"], encoding="utf-8")
    if parts.library is not None and _json(build, "approvals").get("library"):
        rows = references.gather(plan, design, parts.library)  # beside the copy, never in it
        references.write(Path(build["workspace"]), rows)
        _approve_record(store, build_id, references=len(rows))
    store.set_build(build_id, design=json.dumps(design), tests=json.dumps(tests),
                    stage=Stage.AWAIT_DESIGN.value)  # fmt: skip
    return Stage.AWAIT_DESIGN


def approve_plan(store: Any, build_id: int, parts: Parts) -> Stage:
    build = store.build(build_id)
    if build["stage"] != Stage.AWAIT_PLAN.value:
        raise BuildRefused(f"build {build_id} is at {build['stage']}, not waiting for its plan")
    _approve_record(store, build_id, plan=_digest(_json(build, "plan")), plan_at=time.time())
    store.set_build(build_id, stage=Stage.DESIGN.value)
    return draft_design(store, build_id, parts)


def approve_design(store: Any, build_id: int) -> None:
    """The owner's yes to spending, for this build alone."""
    build = store.build(build_id)
    if build["stage"] != Stage.AWAIT_DESIGN.value:
        raise BuildRefused(f"build {build_id} is at {build['stage']}, not waiting for its design")
    tests = _json(build, "tests")
    _approve_record(store, build_id, design=_digest(_json(build, "design")), tests=tests["hash"],
                    develop_at=time.time())  # fmt: skip
    store.set_build(build_id, stage=Stage.DEVELOP.value)


def resumable(build: Any) -> bool:
    """A build the owner may send on again: stopped to ask, with its question answered."""
    return build["stage"] == Stage.STOPPED.value and build["stop"] == "answered"


def stop_build(store: Any, build_id: int) -> None:
    """Read by the kernel before each run; a run under way is ended by the job's cancel."""
    store.set_build(build_id, stop_asked=1)


def answer_question(store: Any, build_id: int, text: str) -> str:
    """The owner's answer to the question a unit stopped on; a spend needs approving afterwards."""
    for child in reversed(store.children(build_id)):
        for row in reversed(store.decisions(child["id"])):
            if not row["answer"]:
                store.answer(row["id"], text)
                store.set_build(child["id"], stop="", ended_at=None)
                store.set_build(build_id, stop="answered", note="")
                return str(row["question"])
    raise BuildRefused(f"build {build_id} has no question waiting")


def resume(store: Any, build_id: int, *, now: float | None = None) -> None:
    """Going on after a question: the time spent waiting for the owner is not work time."""
    moment = time.time() if now is None else now
    build = store.build(build_id)
    waited = max(0.0, moment - float(build["ended_at"] or moment))
    approvals = _json(build, "approvals")
    approvals["develop_at"] = float(approvals.get("develop_at", moment)) + waited
    store.set_build(build_id, stop="", ended_at=None, approvals=json.dumps(approvals))
    for child in store.children(build_id):
        if not child["stop"]:
            store.set_build(child["id"], started_at=float(child["started_at"]) + waited)


def _remaining(store: Any, build_id: int, clock: Callable[[], float]) -> Budget | None:
    """What is left of the build's one budget, or None when something has run out."""
    build = store.build(build_id)
    budget, approvals = _json(build, "budget"), _json(build, "approvals")
    children = store.children(build_id)
    spent = sum(float(row["spent_usd"]) for row in children)
    runs = sum(len(store.iterations(row["id"])) for row in children)
    store.set_build(build_id, spent_usd=spent)
    wall = float(budget["wall_s"]) - (clock() - float(approvals.get("develop_at", clock())))
    money = float(budget["money_usd"]) - spent
    attempts = int(budget["attempts"]) - runs
    if attempts <= 0 or money <= 0 or wall <= 0:
        return None
    return Budget(attempts, wall, money, min(float(budget["per_run_usd"]), money))


def _unit_task(build: Any, unit: dict[str, Any], note: str, answers: list[str]) -> Task:
    plan, design = _json(build, "plan"), _json(build, "design")
    tests = _json(build, "tests")
    wanted = set(unit.get("requirements", ()))
    rows = tuple(r for r in plan["requirements"] if r["id"] in wanted and not r.get("manual"))
    handoff = {
        "unit": {"id": unit["id"], "title": unit.get("title", "")},
        "may_change": list(unit["paths"]),
        "requirements": [{"id": r["id"], "text": r["text"]} for r in rows],
        "interfaces": design.get("interfaces", []),
        "depends_on": list(unit.get("depends", ())),
        "visible_tests": VISIBLE,
        "note": note,
        "answers": answers,
        "paths": list(unit["paths"]),
    }
    locked = tuple(n for n in (PLAN_FILE, DESIGN_FILE, VISIBLE)
                   if (_plant(build) / n).is_file())  # fmt: skip
    return Task(f"{unit['id']}: {unit.get('title', '')}"[:120], rows, locked,
                visible=frozenset(plans.test_names(tests["visible"])),
                allowed=tuple(unit["paths"]), whole=False, handoff=handoff)  # fmt: skip


def _run_unit(store: Any, build_id: int, unit: dict[str, Any], round_: int, parts: Parts,
              sensors: Any, seed: list[str], note: str, should_stop: Callable[[], bool],
              clock: Callable[[], float], checkpoint: Callable[[str], None]) -> Stop:  # fmt: skip
    build = store.build(build_id)
    goal = f"{unit['id']}#{round_}"
    child = next((row for row in store.children(build_id) if row["goal"] == goal), None)
    answers = [str(row["answer"]) for c in store.children(build_id)
               for row in store.decisions(c["id"]) if row["answer"]]  # fmt: skip
    task = _unit_task(build, unit, note, answers)
    plant, snapshots = (
        _plant(build),
        Path(build["workspace"]) / "snapshots" / goal.replace("#", "-"),
    )
    budget = _remaining(store, build_id, clock)
    if budget is None and (child is None or not child["stop"]):
        return Stop.OUT_OF_BUDGET
    budget = budget or DEFAULT_BUDGET
    stopped = lambda: should_stop() or bool(store.build(build_id)["stop_asked"])  # noqa: E731
    shared = {"maker": parts.maker, "sensors": sensors, "clock": clock, "checkpoint": checkpoint,
              "should_stop": stopped}  # fmt: skip
    if child is None:
        kernel = Kernel.start(store, task, plant, snapshots, budget, seed=seed, parent_id=build_id,
                              goal=goal, **shared)  # fmt: skip
    else:
        kernel = Kernel(store, child["id"], task, plant, snapshots, shared.pop("maker"),
                        shared.pop("sensors"), budget, **shared)  # fmt: skip
    return kernel.run()


def _best(store: Any, build_id: int) -> list[str]:
    """What the build has passed so far: the newest finished unit's accepted tests."""
    for row in reversed(store.children(build_id)):
        if row["stop"] == Stop.DONE.value:
            return json.loads(row["best"])
    return []


def _write_requirements(plant: Path, plan: dict[str, Any], table: dict[str, bool]) -> None:
    rows = [{**row, "passes": table.get(row["id"], False)} for row in plan["requirements"]]
    (plant / REQUIREMENTS).write_text(json.dumps(rows, indent=1), encoding="utf-8")


def _allowed_imports(build: Any) -> list[str]:
    return list(_json(build, "approvals").get("imports", ()))


def _validate(store: Any, build_id: int, parts: Parts, sensors: Any) -> gates.Validation:
    build = store.build(build_id)
    store.set_build(build_id, stage=Stage.VALIDATE.value)
    plan, plant = _json(build, "plan"), _plant(build)
    requirements = [r for r in plan["requirements"] if not r.get("manual")]
    outcome = gates.validate(plant, requirements, sensors, parts.evaluator,
                             allowed_imports=_allowed_imports(build))  # fmt: skip
    _write_requirements(plant, plan, outcome.gates.get("requirements", {}))
    store.set_build(build_id, validation=json.dumps({
        "passed": outcome.passed, "failing": outcome.failing, "reasons": outcome.reasons,
        "gates": outcome.gates, "round": int(build["round"]), "at": time.time(),
    }))  # fmt: skip
    return outcome


def _untampered(store: Any, build_id: int) -> str:
    """Whether what is about to be built is exactly what the owner approved."""
    build = store.build(build_id)
    approvals, tests = _json(build, "approvals"), _json(build, "tests")
    if _digest(_json(build, "plan")) != approvals.get("plan"):
        return "the plan changed since it was approved"
    if _digest(_json(build, "design")) != approvals.get("design"):
        return "the design changed since it was approved"
    if hash_of(tests["hidden"]) != approvals.get("tests"):
        return "the acceptance tests changed since they were approved"
    return ""


def _stub_missing(plant: Path, design: dict[str, Any]) -> None:
    """Modules no unit has written yet answer None, so one test file can import them all and a
    unit is judged by its own tests. A stub left at the end fails the tests that needed it."""
    for name, content in plans.skeleton(design).items():
        target = plant / name
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")


def develop(store: Any, build_id: int, parts: Parts, *,
            should_stop: Callable[[], bool] = lambda: False, clock: Callable[[], float] = time.time,
            checkpoint: Callable[[str], None] = lambda name: None) -> Stage:  # fmt: skip
    """Every unit, the gates, and at most three rounds. Runs from whatever the store holds."""
    if problem := _untampered(store, build_id):
        return _stop(store, build_id, Stop.TAMPERED.value, problem)
    build = store.build(build_id)
    design, tests = _json(build, "design"), _json(build, "tests")
    ordered = plans.order(design["units"])
    _stub_missing(_plant(build), design)
    sensors = parts.sensors(tests)
    note = ""
    units = ordered
    while True:
        round_ = int(store.build(build_id)["round"])
        store.set_build(build_id, stage=Stage.DEVELOP.value, stop="")
        for unit in units:
            try:
                stop = _run_unit(
                    store,
                    build_id,
                    unit,
                    round_,
                    parts,
                    sensors,
                    _best(store, build_id),
                    note,
                    should_stop,
                    clock,
                    checkpoint,
                )
            except TamperedTests as error:
                return _stop(store, build_id, Stop.TAMPERED.value, str(error))
            _remaining(store, build_id, clock)
            if stop is not Stop.DONE:
                return _stop(store, build_id, stop.value, f"unit {unit['id']}: {stop.value}")
        try:
            outcome = _validate(store, build_id, parts, sensors)
        except TamperedTests as error:
            return _stop(store, build_id, Stop.TAMPERED.value, str(error))
        _remaining(store, build_id, clock)
        if outcome.passed:
            return _after_validate(store, build_id, parts, sensors)
        if not outcome.retry or round_ + 1 >= MAX_ROUNDS:
            return _stop(store, build_id, "validation_failed", "; ".join(outcome.reasons))
        store.set_build(build_id, round=round_ + 1)
        note = "validation found: " + "; ".join(outcome.reasons)
        failing = set(outcome.failing)
        units = [u for u in ordered if failing & set(u.get("requirements", ()))] or ordered


def _after_validate(store: Any, build_id: int, parts: Parts, sensors: Any) -> Stage:
    if parts.documenter is not None:
        store.set_build(build_id, stage=Stage.DOCUMENT.value)
        problems = parts.documenter(store, build_id, sensors)
        if problems:
            return _stop(store, build_id, "documents_refused", "; ".join(problems))
    store.set_build(build_id, stage=Stage.AWAIT_APPLY.value, stop=Stop.DONE.value,
                    ended_at=time.time())  # fmt: skip
    return Stage.AWAIT_APPLY


def describe(store: Any, build_id: int) -> str:
    """A build in one short paragraph, from what the store holds."""
    build = store.build(build_id)
    if build is None:
        return f"There is no build {build_id}."
    stage, stop, note = build["stage"], build["stop"], build["note"]
    budget = _json(build, "budget")
    spent = f"${float(build['spent_usd']):.2f} of about ${float(budget.get('money_usd', 0)):g}"
    runs = sum(len(store.iterations(r["id"])) for r in store.children(build_id))
    head = f"Build {build_id} ({build['title']}): "
    if stage == Stage.AWAIT_PLAN.value:
        return (
            head
            + f'its plan is ready at {_plant(build) / PLAN_FILE}. Say "approve build {build_id}".'
        )
    if stage == Stage.AWAIT_DESIGN.value:
        return head + (f"its design and tests are ready at {_plant(build) / DESIGN_FILE}. "
                       f'Say "approve build {build_id}" to spend up to its budget.')  # fmt: skip
    if stage == Stage.AWAIT_APPLY.value:
        return head + (f"it passed validation after {runs} agent runs, {spent}. "
                       f"Its work is in {_plant(build)}. "
                       f'"apply build {build_id} to <folder>" takes it.')  # fmt: skip
    if stage == Stage.APPLIED.value:
        return head + f"its work was applied, after {runs} agent runs, {spent}."
    if stage == Stage.STOPPED.value:
        return head + f"stopped ({stop}) after {runs} agent runs, {spent}. {note}".rstrip()
    return head + f"{stage.lower()}, {runs} agent runs so far, {spent}."
