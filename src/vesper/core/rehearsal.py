"""D4: a model's plan rehearsed before the gate asks about it.

A plan the planner proposed (``core/planner.py``) is checked by rule for its shape before it
is offered. That says the plan is well formed, not that it can run here: a step may need a
program this machine lacks, a secret not stored, the network while offline, or an ACTION whose
own read-only plan refuses (a workbook open in Excel). Until now the person was asked first and
the plan failed after the yes.

The rehearsal goes through the steps in order, as the runner will, and for each one:

- **inputs already known** (the files the words named, the request's own values): the step's
  parameters are checked against its schema and every precondition read, as the executor reads
  them; an ACTION's read-only plan is made (``Executor.plan_action``), so the question can show
  what would really change;
- **an input an earlier step makes**: only what does not depend on it is checked (its secrets,
  the network, the programs it needs); an ACTION's changes exist only once that input does, and
  it is asked about mid-chain as before.

Nothing runs and nothing is started: a service a step needs (the LibreOffice listener) is
checked when the step runs, never started by a rehearsal. The first refusal ends it, and the
request then ends ``failed`` with the reason, as an ACTION whose plan refuses does, before
anyone is asked. The trace keeps each step's state and a code, never a path or a sentence.
"""

import string
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

# What a refusal is about, as a code the trace may keep (the sentence is said, never stored).
_CODES = {
    "secret_available": "secret",
    "network_available": "offline",
    "binary_available": "program",
    "disk_free_mb": "disk",
    "file_exists": "parameters",
    "dir_exists": "parameters",
}
NOTHING = "nothing to change, as things are now"


@dataclass(frozen=True, slots=True)
class StepCheck:
    step: str
    capability: str
    state: str  # ready | planned | nothing | after | refused
    code: str = ""  # why it was refused: parameters, program, secret, offline, disk, plan, ...
    why: str = ""  # the sentence said to the person; never traced
    changes: tuple[Any, ...] = ()
    waits_on: tuple[str, ...] = ()  # the earlier steps whose output it takes

    def as_trace_detail(self) -> dict[str, Any]:
        detail: dict[str, Any] = {"id": self.step, "capability": self.capability,
                                  "state": self.state}  # fmt: skip
        if self.code:
            detail["code"] = self.code
        if self.state in ("planned", "nothing"):
            detail["changes"] = len(self.changes)
        if self.waits_on:
            detail["waits_on"] = list(self.waits_on)
        return detail


@dataclass(frozen=True, slots=True)
class Rehearsal:
    steps: tuple[StepCheck, ...]
    duration_ms: float = 0.0

    @property
    def refused(self) -> StepCheck | None:
        return next((s for s in self.steps if s.state == "refused"), None)

    def said(self) -> str:
        """Why the plan cannot run, in a sentence the person is shown; empty when it can."""
        found = self.refused
        if found is None:
            return ""
        place = f"step {found.step[1:] if found.step[1:].isdigit() else found.step}"
        return f"the plan cannot run: {place} ({found.capability}) {found.why}"

    def shown(self) -> tuple[tuple[str, tuple[str, ...]], ...]:
        """What each ACTION step planned with known inputs would do, for the gate's question."""
        found = []
        for check in self.steps:
            if check.state == "planned":
                found.append((check.capability, tuple(c.describe() for c in check.changes)))
            elif check.state == "nothing":
                found.append((check.capability, (NOTHING,)))
        return tuple(found)

    def as_trace_detail(self) -> dict[str, Any]:
        found = self.refused
        return {
            "steps": [check.as_trace_detail() for check in self.steps],
            "refused": found.step if found is not None else None,
            "ms": round(self.duration_ms, 3),
        }


def rehearse(spec: Any, params: Mapping[str, Any], registry: Any, executor: Any) -> Rehearsal:
    """Check every step of a planned composite as far as can be known before it runs."""
    started = time.perf_counter()
    produced: dict[str, str] = {}  # an artifact name -> the step that makes it
    checks: list[StepCheck] = []
    for step in spec.steps:
        step_spec = registry.by_id.get(step.capability)
        if step_spec is None:  # the planner's own check makes this impossible; never assumed
            checks.append(StepCheck(step.id, step.capability, "refused", "unknown",
                                    "is not a capability vesper has"))  # fmt: skip
            break
        known, waits = _bound(step.params, params, produced)
        check = _check(step.id, step_spec, known, waits, executor)
        checks.append(check)
        if check.state == "refused":
            break
        for name in step.produces:
            produced[name.partition("=")[0].strip()] = step.id
    return Rehearsal(tuple(checks), (time.perf_counter() - started) * 1000)


def _bound(
    values: Mapping[str, Any], params: Mapping[str, Any], produced: Mapping[str, str]
) -> tuple[dict[str, Any], tuple[str, ...]]:
    """(the parameters known now, the earlier steps the rest wait on)."""
    from vesper.core.workspace import references_in

    known: dict[str, Any] = {}
    waits: list[str] = []
    for name, value in values.items():
        refs = references_in(value)
        if not refs:
            known[name] = value
        elif isinstance(value, str) and value == f"${refs[0]}" and refs[0] in params:
            known[name] = params[refs[0]]
        else:
            waits.extend(produced.get(ref, "") for ref in refs if ref not in params)
    return known, tuple(dict.fromkeys(w for w in waits if w))


def _check(step_id: str, spec: Any, known: dict[str, Any], waits: tuple[str, ...],
           executor: Any) -> StepCheck:  # fmt: skip
    from vesper.capabilities.spec import CapabilityClass
    from vesper.core.executor import ParameterError, _refusal, validate_params

    def refused(code: str, why: str) -> StepCheck:
        return StepCheck(step_id, spec.id, "refused", code, why)

    unavailable = _refusal(spec)
    if unavailable is not None:
        return refused("unavailable", unavailable.removeprefix(f"{spec.id} "))
    if not waits:
        try:
            known = validate_params(spec, known)
        except ParameterError as error:
            return refused("parameters", f"cannot use its input: {'; '.join(error.problems)}")
    unmet = _unmet(spec, known, executor)
    if unmet:
        kind, sentence = unmet[0]
        return refused(_CODES.get(kind, "environment"), f"cannot run: {sentence}")
    if waits:
        return StepCheck(step_id, spec.id, "after", waits_on=waits)
    if spec.capability_class is not CapabilityClass.ACTION:
        return StepCheck(step_id, spec.id, "ready")
    from vesper.core.executor import plans_with_models

    if plans_with_models(spec):  # its plan needs a model: made when it runs, never here
        return StepCheck(step_id, spec.id, "after")
    planned = executor.plan_action(spec, known)
    if not planned.planned:
        return refused("plan", f"would not plan: {planned.reason}")
    changes = tuple(planned.changes)
    return StepCheck(step_id, spec.id, "planned" if changes else "nothing", changes=changes)


def _unmet(spec: Any, known: Mapping[str, Any], executor: Any) -> list[tuple[str, str]]:
    """The executor's own precondition reading, for the conditions whose arguments are known
    now, never starting a service (checked when the step runs)."""
    from vesper.core.executor import unmet_conditions
    from vesper.core.paths import data_dir

    secrets = getattr(executor, "secrets_present", None)

    def answerable(condition: Mapping[str, Any]) -> bool:
        ((kind, argument),) = condition.items()
        if kind == "service_available":
            return False
        if kind == "secret_available" and secrets is None:
            return False  # unknown, as the registry offers it: never taken as missing
        if not isinstance(argument, str):
            return True
        names = {field for _, field, _, _ in string.Formatter().parse(argument) if field}
        return names <= set(known)

    conditions: Sequence[Any] = [c for c in spec.preconditions if answerable(c)]
    needed = spec.requires_secrets if secrets is not None else ()
    found = unmet_conditions(
        replace(spec, preconditions=conditions, requires_secrets=needed), known,
        offline=bool(getattr(executor, "offline", False)),
        secrets_present=secrets,
        disk_root=getattr(executor, "runs_root", None) or data_dir() / "runs",
    )  # fmt: skip
    return [(kind, sentence) for kind, _, sentence in found]
