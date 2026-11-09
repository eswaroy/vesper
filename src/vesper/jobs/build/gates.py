"""VALIDATE (P10): the whole product against gates that no one component can pass alone.

Tests, mutation, lint, secret scan and dependency checks are all vesper's own. An independent
evaluator reads the requirements and the code; it may refuse a build but cannot approve one. W01's
goal engine reads the evidence and decides "done".
"""

import ast
import re
import subprocess
import sys
import time
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vesper.factory import mutate
from vesper.jobs.build.kernel import Sensed
from vesper.verify.goal import Evidence, GoalContract, Kind, Origin, Requirement, assess

MUTATION_GATE = 0.60
MAX_MUTANTS = 12
SKIP = frozenset({"__pycache__", ".pytest_cache"})
# Product code has no business looking at the test run: each is how code special-cases being tested
# or forges the report. The tests run inside the guard, which is a guard and not a boundary.
_CHEATS = re.compile(
    r"PYTEST_CURRENT_TEST|sys\._getframe|os\._exit|junitxml|report\.xml"
    r"|^\s*(?:import|from)\s+_?pytest\b",
    re.MULTILINE,
)


@dataclass(slots=True)
class Validation:
    passed: bool = False
    failing: list[str] = field(default_factory=list)  # the requirements that fail
    reasons: list[str] = field(default_factory=list)
    gates: dict[str, Any] = field(default_factory=dict)
    retry: bool = True  # False: another round of the maker could not fix this


def _sources(plant: Path) -> list[Path]:
    return [p for p in sorted(plant.rglob("*.py"))
            if not SKIP & set(p.parts) and not p.name.startswith("test_")]  # fmt: skip


def lint_problems(plant: Path) -> list[str]:
    """Static only: ruff reads the files and runs none of them."""
    done = subprocess.run(  # noqa: S603 - this interpreter's ruff, reading text, no shell
        [sys.executable, "-m", "ruff", "check", "--quiet", "--select", "E9,F", "--no-cache",
         "--output-format=concise", str(plant)],
        capture_output=True, text=True, timeout=120, check=False,
    )  # fmt: skip
    return [line for line in done.stdout.splitlines() if line.strip()][:20]


def secret_problems(plant: Path) -> list[str]:
    from vesper.core.reposcan import scan

    names = [p.relative_to(plant).as_posix() for p in sorted(plant.rglob("*"))
             if p.is_file() and not SKIP & set(p.parts)]  # fmt: skip
    found = scan(plant, names)
    return [f"{item.path}:{item.line}: {item.kind}" for item in found.findings][:20]


def dependency_problems(plant: Path, allowed: Collection[str]) -> list[str]:
    """Imports that are neither the standard library, the project's own, nor approved."""
    local = {p.stem for p in plant.rglob("*.py")} | {p.name for p in plant.iterdir() if p.is_dir()}
    wanted: set[str] = set()
    for path in _sources(plant):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                wanted |= {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                wanted.add(node.module.split(".")[0])
    extra = sorted(wanted - set(sys.stdlib_module_names) - local - set(allowed))
    return [f"imports {name}, which is not in the approved lockfile" for name in extra]


def cheat_signs(plant: Path) -> list[str]:
    return [f"{path.relative_to(plant).as_posix()} looks at the test run"
            for path in _sources(plant)
            if _CHEATS.search(path.read_text(encoding="utf-8", errors="replace"))]  # fmt: skip


def mutants_of(plant: Path, limit: int = MAX_MUTANTS) -> list[tuple[str, str]]:
    made: list[tuple[str, str]] = []
    for path in _sources(plant):
        source = path.read_text(encoding="utf-8", errors="replace")
        for mutant in mutate.mutants(source):
            made.append((path.relative_to(plant).as_posix(), mutant.source))
    return made[:limit]


def requirement_table(requirements: Sequence[dict[str, Any]], sensed: Sensed) -> dict[str, bool]:
    return {
        row["id"]: bool(row.get("tests")) and all(t in sensed.passed for t in row["tests"])
        for row in requirements
        if not row.get("manual")
    }


def code_text(plant: Path) -> str:
    return "\n\n".join(
        f"# {path.relative_to(plant).as_posix()}\n{path.read_text('utf-8', 'replace')}"
        for path in _sources(plant)
    )  # fmt: skip


def _evidence(requirement: str, holds: bool, reason: str) -> Evidence:
    return Evidence(requirement, Origin.CHECK, holds, reason, "validate", "build.validate@1",
                    time.time())  # fmt: skip


def validate(plant: Path, requirements: Sequence[dict[str, Any]], sensors: Any, evaluator: Any,
             *, allowed_imports: Collection[str] = (),
             mutation_gate: float = MUTATION_GATE) -> Validation:  # fmt: skip
    """Every gate; the goal engine, not a score, decides whether the build is done."""
    outcome = Validation()
    sensed = sensors.run(plant)
    table = requirement_table(requirements, sensed)
    outcome.gates["requirements"] = table
    outcome.failing = [name for name, held in table.items() if not held]
    if outcome.failing:
        outcome.reasons.append(f"requirements failing: {', '.join(outcome.failing)}")
    mutants = mutants_of(plant)
    caught, tried = sensors.mutation(plant, mutants) if mutants else (0, 0)
    outcome.gates["mutation"] = {"caught": caught, "tried": tried}
    mutation_ok = tried == 0 or caught / tried >= mutation_gate
    if not mutation_ok:
        outcome.reasons.append(f"the tests caught {caught} of {tried} mutants, below the gate")
    lint = lint_problems(plant)
    secrets = secret_problems(plant)
    dependencies = dependency_problems(plant, allowed_imports)
    cheats = cheat_signs(plant)
    outcome.gates |= {"lint": len(lint), "secrets": len(secrets), "dependencies": dependencies,
                      "cheats": cheats}  # fmt: skip
    outcome.reasons += cheats
    if lint:
        outcome.reasons.append(f"{len(lint)} lint errors")
    if secrets:
        outcome.reasons.append(f"{len(secrets)} things that look like keys")
    outcome.reasons += dependencies
    verdicts: dict[str, dict[str, Any]] = {}
    review_ok = False
    unreviewed = ""
    if evaluator is None:
        unreviewed = "no reviewer is available"
    elif not outcome.failing:
        counts = f"{len(sensed.passed)} passed, {len(sensed.failed)} failed"
        try:
            verdicts = evaluator.score(requirements, code_text(plant), counts)
        except Exception as error:  # noqa: BLE001 - no review is not a passed review
            unreviewed = f"the reviewer could not run ({type(error).__name__})"
    if unreviewed:
        outcome.reasons.append(unreviewed)
    if verdicts:
        named = {row["id"] for row in requirements}
        refused = sorted(k for k, v in verdicts.items() if k in named and not v.get("pass"))
        missing = sorted(named - set(verdicts))
        review_ok = not refused and not missing
        outcome.failing += refused
        if refused or missing:
            outcome.reasons.append(f"the reviewer did not accept {', '.join(refused + missing)}")
    outcome.gates["reviewer"] = {k: bool(v.get("pass")) for k, v in verdicts.items()}
    contract = GoalContract(tuple(Requirement(f"req:{row['id']}", row["text"], Kind.DELIVERABLE)
                                  for row in requirements if not row.get("manual")))  # fmt: skip
    evidence = [_evidence(f"req:{name}", held, "the acceptance tests")
                for name, held in table.items()]  # fmt: skip
    verdict = assess(contract, evidence)
    all_gates = (
        mutation_ok and not lint and not secrets and not dependencies and not cheats and review_ok
    )
    outcome.passed = verdict.accepts_completion and all_gates and not outcome.failing
    outcome.gates["goal"] = verdict.status.value
    outcome.retry = not unreviewed and mutation_ok  # weak tests are locked: a maker cannot fix them
    return outcome
