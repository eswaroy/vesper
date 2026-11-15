"""The goal of a dispatched request, judged once it has run (roadmap W01).

``verify/goal.py`` is the engine; this module states what one request's goal is and gathers the
evidence for it from what actually ran, so the verdict never rests on the run's own word:

- **the run's checks**: a verified output holds, a failed check contradicts, a check that broke
  cannot say; a run that never reached its checks has no evidence at all (not done);
- **every file it made, and every copy put in the person's folder**, re-read at the end: a file
  gone by then contradicts the goal, a changed one is stale.

A COMPOSITE is judged by its steps: done only when every step was verified (or reused intact);
when it stopped, the step that stopped it decides, so earlier passing steps never make an
unfinished chain look met.

The words for each verdict live here too, so the terminal and the page say the same thing.
"""

import time
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from vesper.capabilities.spec import CapabilityClass
from vesper.core.goalwords import unmet
from vesper.verify.contract import CheckOutcome
from vesper.verify.goal import (
    Evidence,
    Finding,
    GoalContext,
    GoalContract,
    GoalStatus,
    GoalVerdict,
    Kind,
    Origin,
    Requirement,
    assess,
    get_goal_check,
)

HEADS = {
    GoalStatus.COMPLETED: "Done",
    GoalStatus.PARTIAL: "Partly done",
    GoalStatus.CONTRADICTED: "Ran, but not as asked",
    GoalStatus.UNVERIFIABLE: "Ran, but not confirmed",
    GoalStatus.HANDED_OVER: "Over to you",
    GoalStatus.NOT_DONE: "Not done",
}
NOTES = {
    GoalStatus.COMPLETED: "",
    GoalStatus.PARTIAL: " | partly done",
    GoalStatus.CONTRADICTED: " | not as asked",
    GoalStatus.UNVERIFIABLE: " | not confirmed",
    GoalStatus.HANDED_OVER: " | over to you",
    GoalStatus.NOT_DONE: " | not done",
}


def headline(status: GoalStatus, purpose: str) -> str:
    """The first line the person reads: "Done: ...", or what stands in its place."""
    return f"{HEADS[status]}: {_after_colon(purpose)}"


def _after_colon(purpose: str) -> str:
    """The description's first letter lowered, and nothing else: lowering it all wrote "a document
    file i name", "word", "google calendar" and "arxiv" (seen on the page, 2026-11-15). An
    opening acronym ("PDF", "CSV") keeps its capitals."""
    if len(purpose) > 1 and purpose[1].isupper():
        return purpose
    return purpose[:1].lower() + purpose[1:]


def footer_note(status: GoalStatus) -> str:
    """Added after "verified" in the footer, which speaks only of the run's own checks."""
    return NOTES[status]


def requirement_of(spec: Any) -> Requirement:
    """What dispatching ``spec`` delivers when it runs and passes its checks."""
    return Requirement(f"capability:{spec.id}", spec.id)


def evidence_of(
    spec: Any,
    run: Any,
    *,
    trace_id: str,
    now: float | None = None,
    deliveries: Sequence[Any] = (),
) -> tuple[Evidence, ...]:
    """What shows ``spec``'s run did its part: its checks, and the files it left behind."""
    now = time.time() if now is None else now
    requirement = requirement_of(spec).id
    capability = f"{run.capability_id}@{run.capability_version}"
    evidence: list[Evidence] = []
    checked = _checked(run)
    if checked is not None:
        holds, reason = checked
        evidence.append(
            Evidence(requirement, Origin.CHECK, holds, reason, trace_id, capability, now)
        )
    if run.succeeded:
        made = [*_file_outputs(spec, run.result or {}),
                *(Path(d.destination) for d in deliveries)]  # fmt: skip
        evidence.extend(
            Evidence.of_artifact(
                requirement, path, step=trace_id, capability=capability, observed_at=now
            )
            for path in dict.fromkeys(made)
        )
    return tuple(evidence)


def judge(
    spec: Any,
    evidence: Iterable[Evidence],
    *,
    now: float | None = None,
    asks: Sequence[Any] = (),
    constraints: Sequence[Requirement] = (),
    handed_over: str | None = None,
) -> GoalVerdict:
    """The request's verdict: ``spec``'s deliverable, the constraints its goal checks found,
    and what else the words ask (each a requirement nothing that ran can meet:
    ``core/goalwords.py``), judged on ``evidence`` as it is now. ``handed_over``: what is the
    person's to do, when a goal check found the rest is theirs."""
    asked = tuple(Requirement(f"ask:{ask.kind}", ask.label) for ask in asks)
    contract = GoalContract((requirement_of(spec), *constraints, *asked))
    return assess(contract, evidence, now=now, handed_over=handed_over)


def of_request(
    spec: Any,
    run: Any,
    *,
    trace_id: str,
    now: float | None = None,
    deliveries: Sequence[Any] = (),
    text: str = "",
    registry: Any = None,
    earlier: Mapping[str, Any] | None = None,
) -> GoalVerdict:
    """``earlier``: the parameters of the request this one repeats ("do the same for X")."""
    now = time.time() if now is None else now
    evidence = list(evidence_of(spec, run, trace_id=trace_id, now=now, deliveries=deliveries))
    asks = unmet(text, spec, writes=writes(spec, registry)) if text and registry else ()
    if text and registry is not None:  # W04: a request in parts, a part the run did not do
        from vesper.core.goalwords import parts_not_done

        asks = (*asks, *parts_not_done(text, spec, registry))
    constraints: dict[str, Requirement] = {}
    over: str | None = None
    if run.succeeded and getattr(spec, "goal_checks", ()):
        context = GoalContext(spec=spec, words=text, earlier=earlier)
        capability = f"{run.capability_id}@{run.capability_version}"
        for finding in findings(spec, run, context):
            requirement = constraints.setdefault(
                finding.id, Requirement(f"constraint:{finding.id}", finding.label, Kind.CONSTRAINT)
            )
            evidence.append(Evidence(requirement.id, Origin.CHECK, finding.holds, finding.reason,
                                     trace_id, capability, now))  # fmt: skip
            if finding.over_to_you and over is None:
                over = finding.reason
    return judge(spec, evidence, now=now, asks=asks, constraints=tuple(constraints.values()),
                 handed_over=over)  # fmt: skip


def findings(spec: Any, run: Any, context: GoalContext) -> list[Finding]:
    """What ``spec``'s goal checks find about a run that passed its own checks. A check that
    raises is a bug in the check: it says it could not tell, which is never a pass."""
    result = run.result or {}
    params = getattr(run, "params", None) or getattr(run, "inputs", None) or {}
    found: list[Finding] = []
    for name in spec.goal_checks:
        try:
            found.extend(get_goal_check(name)(result, params, context))
        except Exception as error:  # noqa: BLE001  a goal check's bug must not fail the request
            found.append(Finding(name, f"what {name} checks", None,
                                 f"{name} broke ({type(error).__name__}: {error})"))  # fmt: skip
    return found


def writes(spec: Any, registry: Any) -> bool:
    """Whether ``spec`` writes text of its own: a MODEL, or a COMPOSITE with a MODEL step. Only
    such a capability can give a summary, an assessment or a suggestion."""
    if spec.capability_class is CapabilityClass.MODEL:
        return True
    if spec.capability_class is not CapabilityClass.COMPOSITE:
        return False
    return any(
        (step_spec := registry.by_id.get(step.capability)) is not None
        and step_spec.capability_class is CapabilityClass.MODEL
        for step in spec.steps
    )


def _checked(run: Any) -> tuple[bool | None, str] | None:
    """The run's own checks: holds, contradicted, cannot say; None when none were reached.

    A composite (it has ``steps``) is done when every step was; when it stopped, the step that
    stopped it is the one that speaks (a step that never reached its checks says nothing).
    """
    steps = getattr(run, "steps", None)
    if steps is None:
        return _execution_checked(run)
    if run.succeeded:
        return True, f"all {len(steps)} step(s) verified"
    stopped = next((one for one in steps if not one.succeeded), None)
    if stopped is None or stopped.execution is None:
        return None  # declined, refused or invalid before a step ran: nothing was checked
    return _execution_checked(stopped.execution)


def _execution_checked(execution: Any) -> tuple[bool | None, str] | None:
    verification = getattr(execution, "verification", None)
    if verification is None:
        return None
    if verification.outcome is CheckOutcome.PASSED:
        return True, verification.diagnosis()
    if verification.outcome is CheckOutcome.FAILED:
        return False, verification.diagnosis()
    return None, verification.diagnosis()  # a check broke: the output is unchecked


def _file_outputs(spec: Any, result: Any) -> list[Path]:
    properties = spec.output_schema.get("properties", {})
    return [
        Path(result[name])
        for name, prop in properties.items()
        if prop.get("type") == "file" and isinstance(result.get(name), str | Path)
    ]
