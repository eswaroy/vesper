"""Running a spec's check bundle, and reporting honestly what happened.

One engine covers all three execution classes because every class declares its
checks the same way (invariant 4). Deterministic checks run first, in the order
the spec lists them, and the bundle short-circuits on the first hard failure —
a later check on an output that is already wrong tells you nothing and costs
time the always-run path does not have.

**An inconclusive verification is not a pass.** A false PASS poisons the
distillation set, mislabels the success predictor and ships a broken result;
a false FAIL costs one escalation. The asymmetry decides every default here.
"""

import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from vesper.verify.contract import (
    CheckContext,
    CheckOutcome,
    CheckResult,
    UnknownCheckError,
    get_check,
    registered_checks,
)

if TYPE_CHECKING:  # typing only: verify must not import capabilities at run time
    from vesper.capabilities.spec import CapabilitySpec

# The whole bundle, not one check. Deterministic checks that need longer than this
# belong in a job, not on the request path (guardrails section 4).
BUNDLE_BUDGET_MS = 500.0


@dataclass(frozen=True, slots=True)
class CheckRun:
    """One check's result plus how it was reached."""

    name: str
    outcome: CheckOutcome
    reason: str
    score: float
    repairable: bool
    duration_ms: float

    def as_dict(self) -> dict[str, Any]:
        return {
            "check": self.name,
            "outcome": str(self.outcome),
            "reason": self.reason,
            "score": round(self.score, 4),
            "repairable": self.repairable,
            "duration_ms": round(self.duration_ms, 3),
        }


@dataclass(frozen=True, slots=True)
class Verification:
    """The aggregate written to ``verifier_score`` and ``verifier_detail``."""

    capability_id: str
    outcome: CheckOutcome
    score: float
    runs: tuple[CheckRun, ...]
    duration_ms: float

    @property
    def passed(self) -> bool:
        """True only when every check ran and passed. BROKEN is never a pass."""
        return self.outcome is CheckOutcome.PASSED

    @property
    def failures(self) -> tuple[CheckRun, ...]:
        return tuple(run for run in self.runs if run.outcome is CheckOutcome.FAILED)

    @property
    def broken(self) -> tuple[CheckRun, ...]:
        return tuple(run for run in self.runs if run.outcome is CheckOutcome.BROKEN)

    @property
    def repairable(self) -> bool:
        """Repair only makes sense when every genuine failure says it might help."""
        failures = self.failures
        return bool(failures) and all(run.repairable for run in failures)

    def reasons(self) -> tuple[str, ...]:
        """The failure reasons, verbatim — for repair prompts and for the explorer."""
        return tuple(
            f"{run.name}: {run.reason}" for run in self.runs if run.outcome is CheckOutcome.FAILED
        )

    def diagnosis(self) -> str:
        """One line a person can act on. Never surface a bare error."""
        if self.passed:
            return f"{self.capability_id} verified: {len(self.runs)} checks passed"
        if self.failures:
            return f"{self.capability_id} failed verification — " + "; ".join(self.reasons())
        if self.broken:
            broken = "; ".join(f"{run.name}: {run.reason}" for run in self.broken)
            return (
                f"{self.capability_id} could not be verified — a check itself failed "
                f"({broken}). The output was produced but is unchecked"
            )
        return f"{self.capability_id} ran no checks, so nothing is verified"

    def as_trace_fields(self) -> dict[str, Any]:
        """``verifier_score`` and ``verifier_detail``, written on every run.

        Successes are written too: without the pass distribution nothing downstream
        can be calibrated, and a capability that passes 100% forever is how you
        discover a vacuous check bundle.

        ``verifier_detail`` is returned as a structure, not a JSON string: the trace
        store encodes JSON columns itself, and a pre-encoded string would be stored
        double-encoded.
        """
        return {
            "verifier_score": round(self.score, 4),
            "verifier_detail": {
                "outcome": str(self.outcome),
                "duration_ms": round(self.duration_ms, 3),
                "checks": [run.as_dict() for run in self.runs],
            },
        }


def verify(
    spec: "CapabilitySpec",
    result: Mapping[str, Any],
    params: Mapping[str, Any],
    *,
    workspace: Any = None,
) -> Verification:
    """Run ``spec.verifier`` against ``result``. Never raises for a failing output."""
    context = CheckContext(spec=spec, workspace=workspace)
    runs: list[CheckRun] = []
    started = time.perf_counter()
    short_circuited = False

    for name in spec.verifier:
        if short_circuited:
            runs.append(CheckRun(name, CheckOutcome.SKIPPED, "not reached", 0.0, False, 0.0))
            continue
        run = _run_one(name, result, params, context)
        runs.append(run)
        if run.outcome is CheckOutcome.FAILED:
            short_circuited = True

    duration_ms = (time.perf_counter() - started) * 1000
    return Verification(
        capability_id=spec.id,
        outcome=_aggregate_outcome(runs),
        score=_aggregate_score(runs),
        runs=tuple(runs),
        duration_ms=duration_ms,
    )


def _run_one(
    name: str, result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckRun:
    started = time.perf_counter()
    try:
        function = get_check(name)
        outcome_result = function(result, params, context)
        if not isinstance(outcome_result, CheckResult):
            raise TypeError(  # noqa: TRY301  reported as BROKEN below, like any check bug
                f"returned {type(outcome_result).__name__}, expected CheckResult"
            )
    except UnknownCheckError as error:
        # Reachable only if a spec was loaded without the registry's startup check.
        return _broken(name, str(error), started)
    except Exception as error:  # noqa: BLE001  a check bug must not fail the request
        return _broken(name, f"{type(error).__name__}: {error}", started)

    return CheckRun(
        name=name,
        outcome=CheckOutcome.PASSED if outcome_result.passed else CheckOutcome.FAILED,
        reason=outcome_result.reason,
        score=outcome_result.score,
        repairable=outcome_result.repairable,
        duration_ms=(time.perf_counter() - started) * 1000,
    )


def _broken(name: str, reason: str, started: float) -> CheckRun:
    return CheckRun(
        name=name,
        outcome=CheckOutcome.BROKEN,
        reason=reason,
        score=0.0,
        repairable=False,
        duration_ms=(time.perf_counter() - started) * 1000,
    )


def _aggregate_outcome(runs: Sequence[CheckRun]) -> CheckOutcome:
    """A genuine failure outranks a broken check: it says what to do next."""
    if not runs:
        return CheckOutcome.BROKEN
    if any(run.outcome is CheckOutcome.FAILED for run in runs):
        return CheckOutcome.FAILED
    if any(run.outcome is CheckOutcome.BROKEN for run in runs):
        return CheckOutcome.BROKEN
    return CheckOutcome.PASSED


def _aggregate_score(runs: Sequence[CheckRun]) -> float:
    """Mean over the checks that actually ran. The gate is ``passed``, not this."""
    scored = [
        run.score for run in runs if run.outcome in {CheckOutcome.PASSED, CheckOutcome.FAILED}
    ]
    return sum(scored) / len(scored) if scored else 0.0


def unknown_checks(spec: "CapabilitySpec") -> list[str]:
    """Check names the spec references that no module registers.

    Called at registry startup so a typo fails then, not mid-request when the
    output is already written to disk.
    """
    known = set(registered_checks())
    return [name for name in spec.verifier if name not in known]
