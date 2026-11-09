"""The sensors (P10): vesper runs every test, in the pinned offline container. The agent runs none.

``ContainerSensors`` is the real one. A plant that passes its acceptance tests while empty is
rejected as vacuous. The hidden tests live outside the plant and their hash is checked on each run.
"""

import hashlib
import shutil
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.jobs.build.kernel import Sensed

HIDDEN = "test_hidden.py"
VISIBLE = "test_visible.py"
FILES = frozenset({"test_hidden", "test_visible"})
TEST_TIMEOUT_S = 120
MUTANT_TIMEOUT_S = 30
LIMIT_S = 900


class TamperedTests(RuntimeError):
    """The hidden tests are not the ones that were approved."""


def hash_of(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _copy_project(plant: Path, target: Path) -> None:
    shutil.copytree(plant, target, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))


def sensed_from(report: dict[str, Any]) -> Sensed:
    """``names`` holds only the tests that passed, so a capped list of failures cannot flatter."""
    tests = report.get("tests") or {}
    names = list(tests.get("names") or ())
    failures: dict[str, str] = {}
    for row in tests.get("failures", []):
        name = str(row.get("test", "?"))  # a file that cannot be collected reports under its name
        failures["*" if name in FILES else name] = str(row.get("message", ""))[:200]
    if not names and not failures:
        return Sensed(frozenset(), {"*": str(tests.get("output", "nothing was collected"))[:200]},
                      ran=False)  # fmt: skip
    return Sensed(frozenset(names), failures)


@dataclass(slots=True)
class ContainerSensors:
    """Acceptance tests and mutants in the sandbox container, through the factory's runner."""

    hidden: str
    expected_hash: str
    backend: Any = None

    def _layout(self, code: Path, plant: Path, mutants: Sequence[tuple[str, str]],
                hidden: bool = True) -> None:  # fmt: skip
        from vesper.factory import runner as runner_module
        from vesper.factory.validate import RUNNER_MODULE

        if hash_of(self.hidden) != self.expected_hash:
            raise TamperedTests("the acceptance tests changed since they were approved")
        shutil.copyfile(Path(runner_module.__file__), code / f"{RUNNER_MODULE}.py")
        _copy_project(plant, code / "proposal")
        if hidden:
            (code / "proposal" / HIDDEN).write_text(self.hidden, encoding="utf-8")
        for number, (name, source) in enumerate(mutants):
            folder = code / "mutants" / f"m{number:02d}"
            _copy_project(code / "proposal", folder)
            (folder / name).write_text(source, encoding="utf-8")

    def _run(self, plant: Path, mutants: Sequence[tuple[str, str]],
             commands: Sequence[str] = ()) -> dict[str, Any]:  # fmt: skip
        from vesper.factory.validate import RUNNER_MODULE
        from vesper.safety.sandbox import (
            CodeTrust,
            ResourceLimits,
            SandboxRequest,
            run_in_sandbox,
        )
        from vesper.safety.sandbox.docker import DockerBackend

        backend = self.backend if self.backend is not None else DockerBackend()
        with tempfile.TemporaryDirectory(prefix="vesper-build-") as scratch:
            code = Path(scratch)
            self._layout(code, plant, mutants, hidden=not commands)
            request = SandboxRequest(
                entrypoint=f"{RUNNER_MODULE}:validate",
                params={"proposal": "/code/proposal",
                        "mutants": [f"/code/mutants/m{n:02d}" for n in range(len(mutants))],
                        "cases": [], "test_timeout_s": TEST_TIMEOUT_S,
                        "mutant_timeout_s": MUTANT_TIMEOUT_S, "commands": list(commands)},
                trust=CodeTrust.UNTRUSTED, code_dir=code,
                limits=ResourceLimits(timeout_s=LIMIT_S),
            )  # fmt: skip
            result = run_in_sandbox(request, [backend])
        if not result.ok or not isinstance(result.value, dict):
            return {"tests": {"output": f"{result.error_type}: {result.error_message}"}}
        return result.value

    def run(self, plant: Path) -> Sensed:
        return sensed_from(self._run(plant, ()))

    def commands(self, plant: Path, commands: Sequence[str]) -> list[tuple[str, int]]:
        """Each documented command's exit code, run on what is delivered (no hidden tests)."""
        found = self._run(plant, (), commands).get("commands") or []
        got = {row["command"]: int(row["exit"]) for row in found}
        return [(command, got.get(command, 127)) for command in commands]

    def mutation(self, plant: Path, mutants: Sequence[tuple[str, str]]) -> tuple[int, int]:
        """(caught, tried) over these mutated files."""
        found = self._run(plant, mutants).get("mutants") or []
        return sum(1 for row in found if row.get("killed")), len(found)
