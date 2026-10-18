"""Validating a generated tool before the owner ever reads it (the plan's sandbox validation;
2026-10-18, documents/engineer-features.md section 10).

Everything that runs the generated code runs in **one container** (``safety/sandbox/docker.py``,
``CodeTrust.UNTRUSTED``: no other backend may take it), through ``factory/runner.py``:

1. **its own tests** must pass: at least ``scan.MIN_TESTS``, none failing;
2. **the mutation gate**: the same tests against up to twelve small changes to the code
   (``factory/mutate.py``) must catch at least ``mutate.GATE`` of them;
3. **the logged requests**, the strongest evidence and free: each request of the group is
   routed by vesper's own resolver with the new tool beside every existing capability (no
   model), its parameters read from its words by the same rules a request uses, and, when they
   can be (a file it names is still there), run in the container on those very parameters.
   At least one request must reach the tool, and every one that runs must answer in the
   shape its spec promises. The answers are checked and dropped: none is kept.

Before any of it, the code is read again (``factory/scan.py``): validation never runs what the
scan refuses. The report keeps numbers and reasons only, never a request's words or an answer.
"""

import shutil
import statistics
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vesper.factory import mutate, scan

RUNNER_MODULE = "vesper_factory_runner"
TEST_TIMEOUT_S = 90.0
MUTANT_TIMEOUT_S = 20.0
CASE_TIMEOUT_S = 20.0
CONTAINER_LIMIT_S = 600.0


@dataclass(frozen=True, slots=True)
class LoggedCase:
    """One wish-list request of the group, as the trace store holds it."""

    trace_id: str
    text: str
    vector: Sequence[float] | None
    sensitivity: str = "NORMAL"


@dataclass(slots=True)
class Report:
    passed: bool = False
    reasons: list[str] = field(default_factory=list)  # why it did not pass, for the owner
    tests: dict[str, Any] = field(default_factory=dict)
    mutation: dict[str, Any] = field(default_factory=dict)
    cases: list[dict[str, Any]] = field(default_factory=list)  # ids, verdicts, numbers only
    container_s: float | None = None
    run_ms: dict[str, float] = field(default_factory=dict)  # the tool's own runs: p50, p95

    def as_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed, "reasons": self.reasons, "tests": self.tests,
            "mutation": self.mutation, "cases": self.cases, "container_s": self.container_s,
            "run_ms": self.run_ms,
        }  # fmt: skip

    def summary(self) -> str:
        """One line for the terminal: what was found, never a request's words."""
        tests = self.tests
        parts = [f"tests {tests.get('passed', 0)} of {tests.get('total', 0)} passed"]
        if self.mutation.get("total"):
            parts.append(f"mutants caught {self.mutation['killed']} of {self.mutation['total']}")
        reached = sum(1 for c in self.cases if c.get("reached"))
        ran = [c for c in self.cases if c.get("ran")]
        parts.append(f"{reached} of {len(self.cases)} logged requests reach it")
        if ran:
            parts.append(f"{sum(1 for c in ran if c.get('answered'))} of {len(ran)} ran and "
                         "answered as its spec says")  # fmt: skip
        return "; ".join(parts)


def code_folder(target: Path, module: str, tests: str) -> list[mutate.Mutant]:
    """Lay out the container's code folder: the runner, the proposal and its mutants."""
    runner = Path(__file__).with_name("runner.py")
    shutil.copyfile(runner, target / f"{RUNNER_MODULE}.py")
    proposal = target / "proposal"
    proposal.mkdir()
    (proposal / "tool.py").write_text(module, encoding="utf-8")
    (proposal / "test_tool.py").write_text(tests, encoding="utf-8")
    made = mutate.mutants(module)
    for mutant in made:
        folder = target / "mutants" / f"m{mutant.number:02d}"
        folder.mkdir(parents=True)
        (folder / "tool.py").write_text(mutant.source, encoding="utf-8")
        (folder / "test_tool.py").write_text(tests, encoding="utf-8")
    return made


def validate(
    module: str,
    tests: str,
    spec: Any,
    cases: Sequence[LoggedCase],
    *,
    route: Callable[[LoggedCase], dict[str, Any]],
    backend: Any = None,
    extract: Callable[[Any, str], Any] | None = None,
) -> Report:
    """Validate one generated tool. ``route`` decides a logged request with the tool beside
    every existing capability (``router_for`` builds it); ``backend`` is the Docker backend."""
    from vesper.safety.sandbox import (
        CodeTrust,
        ResourceLimits,
        SandboxRefusedError,
        SandboxRequest,
    )
    from vesper.safety.sandbox import run_in_sandbox as sandboxed
    from vesper.safety.sandbox.docker import DockerBackend

    report = Report()
    problems = scan.scan_module(module) + scan.scan_tests(tests)
    if problems:
        report.reasons = [f"the code failed the scan: {p}" for p in problems[:8]]
        return report
    extract = extract or _extract
    file_outputs = [name for name, prop in spec.output_schema.get("properties", {}).items()
                    if prop.get("type") == "file"]  # fmt: skip
    planned: list[tuple[int, dict[str, Any]]] = []
    inputs: set[Path] = set()
    for number, case in enumerate(cases):
        routed = route(case)
        entry: dict[str, Any] = {"trace_id": case.trace_id, **routed}
        filled = extract(spec, case.text)
        entry["filled"] = bool(filled.complete)
        if not filled.complete:
            entry["missing"] = list(filled.missing)
        else:
            planned.append((number, dict(filled.params)))
            inputs.update(_file_inputs(spec, filled.params))
        report.cases.append(entry)

    backend = backend if backend is not None else DockerBackend()
    with tempfile.TemporaryDirectory(prefix="vesper-factory-") as scratch:
        code = Path(scratch)
        made = code_folder(code, module, tests)
        budget = TEST_TIMEOUT_S + len(made) * MUTANT_TIMEOUT_S / 2 + len(planned) * CASE_TIMEOUT_S
        request = SandboxRequest(
            entrypoint=f"{RUNNER_MODULE}:validate",
            params={
                "proposal": "/code/proposal",
                "mutants": [f"/code/mutants/m{m.number:02d}" for m in made],
                "cases": [
                    {"id": number, "params": params, "files": file_outputs}
                    for number, params in planned
                ],
                "test_timeout_s": TEST_TIMEOUT_S,
                "mutant_timeout_s": MUTANT_TIMEOUT_S,
                "case_timeout_s": CASE_TIMEOUT_S,
            },
            trust=CodeTrust.UNTRUSTED,  # the runner is ours; what it runs is not
            inputs=tuple(sorted(inputs)),
            code_dir=code,
            limits=ResourceLimits(timeout_s=min(CONTAINER_LIMIT_S, budget + 60)),
        )
        started = time.perf_counter()
        try:
            result = sandboxed(request, [backend])
        except SandboxRefusedError as refused:  # Docker went away since the look before
            report.reasons.append(f"the sandbox would not run it: {refused}")
            return report
        report.container_s = round(time.perf_counter() - started, 2)
    if not result.ok or not isinstance(result.value, Mapping):
        report.reasons.append(f"the container run did not finish: {result.error_type}: "
                              f"{result.error_message}")  # fmt: skip
        return report
    return _judge(report, result.value, spec, made, planned)


def _judge(report: Report, found: Mapping[str, Any], spec: Any, made: list[mutate.Mutant],
           planned: list[tuple[int, dict[str, Any]]]) -> Report:  # fmt: skip
    from vesper.verify.checks.schema import output_matches_schema
    from vesper.verify.contract import CheckContext

    tests = dict(found.get("tests") or {})
    tests["failures"] = [{"test": f.get("test"), "message": str(f.get("message", ""))[:200]}
                         for f in tests.get("failures", [])][:5]  # fmt: skip
    report.tests = tests
    if tests.get("exit") != 0 or tests.get("failed") or tests.get("errors"):
        report.reasons.append(_tests_reason(tests))
    elif tests.get("passed", 0) < scan.MIN_TESTS:
        report.reasons.append(f"only {tests.get('passed', 0)} test(s) ran; at least "
                              f"{scan.MIN_TESTS}")  # fmt: skip

    runs = {int(m.get("name", "m0")[1:]): m for m in found.get("mutants") or []}
    killed = sum(1 for m in runs.values() if m.get("killed"))
    survivors = [{"line": m.line, "change": m.change} for m in made
                 if m.number in runs and not runs[m.number].get("killed")]  # fmt: skip
    total = len(runs)
    report.mutation = {"total": total, "killed": killed, "made": len(made),
                       "score": round(killed / total, 3) if total else None,
                       "gate": mutate.GATE, "survivors": survivors}  # fmt: skip
    if total and killed / total < mutate.GATE:
        report.reasons.append(
            f"its tests caught {killed} of {total} small changes to the code (at least "
            f"{mutate.GATE:.0%} needed): they do not test what it does"
        )

    answers = {int(c["id"]): c for c in found.get("cases") or [] if "id" in c}
    seconds: list[float] = []
    for number, params in planned:
        entry = report.cases[number]
        answer = answers.get(number, {})
        entry["ran"] = True
        entry["seconds"] = answer.get("seconds")
        if answer.get("seconds") is not None:
            seconds.append(float(answer["seconds"]) * 1000)
        if not answer.get("ok"):
            entry["answered"] = False
            kind = answer.get("error_type", "no answer")
            entry["error"] = f"{kind}: {str(answer.get('error_message', ''))[:160]}"
            continue
        check = output_matches_schema(answer.get("value"), params, CheckContext(spec))
        files = answer.get("files") or {}
        missing = [name for name, seen in files.items() if not seen.get("exists")]
        entry["answered"] = bool(check.passed) and not missing
        if not check.passed:
            entry["error"] = check.reason[:200]
        elif missing:
            entry["error"] = f"it named {', '.join(missing)} but no such file is in its folder"
    if report.cases and not any(c.get("reached") for c in report.cases):
        report.reasons.append("none of the requests it was written for would reach it: its "
                              "examples do not say what they asked")  # fmt: skip
    failed = [c for c in report.cases if c.get("ran") and not c.get("answered")]
    if failed:
        report.reasons.append(f"{len(failed)} logged request(s) ran and did not answer as its "
                              f"spec says ({failed[0].get('error', 'no answer')})")  # fmt: skip
    if seconds:
        ordered = sorted(seconds)
        report.run_ms = {"p50": round(statistics.median(ordered), 1),
                         "p95": round(ordered[min(len(ordered) - 1,
                                                  int(0.95 * len(ordered)))], 1)}  # fmt: skip
    report.passed = not report.reasons
    return report


def _tests_reason(tests: Mapping[str, Any]) -> str:
    if not tests.get("total"):
        return "its tests could not be collected (they or the tool do not import)"
    failures = tests.get("failures") or []
    first = f": {failures[0]['test']}: {failures[0]['message']}" if failures else ""
    return (f"{tests.get('failed', 0) + tests.get('errors', 0)} of {tests.get('total', 0)} of its "
            f"own tests failed{first}")  # fmt: skip


def _extract(spec: Any, text: str) -> Any:
    from vesper.core.parameters import extract

    return extract(spec, text)


def _file_inputs(spec: Any, params: Mapping[str, Any]) -> list[Path]:
    properties = spec.input_schema.get("properties", {})
    return [
        Path(params[name]) for name, prop in properties.items()
        if prop.get("format") in {"file-path", "dir-path"} and name in params
        and Path(params[name]).exists()
    ]  # fmt: skip


def router_for(registry: Any, candidate: Any, *, embedder: Any, cache: Any = None,
               secrets_present: Any = None) -> Callable[[LoggedCase], dict[str, Any]]:  # fmt: skip
    """``route`` for ``validate``: the resolver with ``candidate`` (made ACTIVE for the look)
    beside every capability ``registry`` declares. Ids, verdicts and scores only."""
    from dataclasses import replace

    from vesper.capabilities.registry import Registry
    from vesper.capabilities.spec import Status
    from vesper.core.enums import Sensitivity
    from vesper.core.resolver import Resolver, Verdict

    active = replace(candidate, status=Status.ACTIVE)
    together = Registry([*registry.declared, active], embedder=embedder, cache=cache)
    resolver = Resolver(together)

    def route(case: LoggedCase) -> dict[str, Any]:
        try:
            sensitivity = Sensitivity(case.sensitivity)
        except ValueError:
            sensitivity = Sensitivity.NORMAL
        resolution = resolver.resolve(case.text, case.vector, sensitivity=sensitivity,
                                      secrets_present=secrets_present)  # fmt: skip
        top = resolution.top
        chosen = resolution.capability.id if resolution.capability is not None else None
        offered = [m.spec.id for m in resolution.candidates[:3]]
        reached = (resolution.verdict is Verdict.DISPATCH and chosen == active.id) or (
            resolution.verdict is Verdict.CLARIFY and active.id in offered
        )
        return {"verdict": str(resolution.verdict), "chosen": chosen,
                "top": top.spec.id if top is not None else None,
                "score": round(top.score, 3) if top is not None else None,
                "reached": reached}  # fmt: skip

    return route
