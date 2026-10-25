"""The requested outcome, verified apart from the operation that ran (roadmap W01).

Three things are recorded separately: the operation ran (``outcome``), its output passed its
checks (``verifier_*``), and the person's whole request was achieved (``decision_detail.goal``,
from here). The third is the one a person means by "done", and it is the one W00's trials found
claimed falsely: a search reported done when a summary was asked for, a draft that says
"attached" carrying no attachment, a total that left a row out.

A goal is a **contract**: the requirements the request states (deliverables, constraints and,
where no deterministic check exists, quality). Each requirement is met only by **evidence**: a
check that ran, an artifact re-read at the final check, or state read back from where it lives.
Rules, no model:

- **A step's own report is never evidence.** "Done" from a planner, or a handler saying it did
  it, is the claim being checked, not proof of it.
- **An artifact is re-read now**, not trusted from when it was made: gone is contradicted,
  changed is stale.
- **Evidence has a shelf life** where the state it read can change (``valid_for_s``).
- **A quality assessment meets only a quality requirement** and never overrides a failed hard
  check (the verifier skill's last guardrail).
- **Inconclusive is never a pass**, as in the check engine: a goal nothing can establish is
  unverifiable, and a contract with nothing to check is not completed.

The verdict says what was done and what was not, so valid partial work is reported as partial,
and an honest stop (not done, handed over) reads differently from a completed task.
"""

import hashlib
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

# Raised when a rule here changes meaning, so a stored verdict can be read against its rules.
RULES_VERSION = "goal-1"


class Kind(StrEnum):
    DELIVERABLE = "deliverable"  # something made, changed or answered
    CONSTRAINT = "constraint"  # a condition on a deliverable: a range covers its data
    QUALITY = "quality"  # judged, not checked: met only by a quality assessment


class Origin(StrEnum):
    CHECK = "check"  # a deterministic check ran on the output
    ARTIFACT = "artifact"  # a file made by a step, re-read at the final check
    READBACK = "readback"  # state read back from where it lives (a calendar, a mailbox)
    QUALITY = "quality"  # a calibrated quality assessment: quality requirements only
    REPORT = "report"  # a step's own account of itself: recorded, never evidence


class State(StrEnum):
    MET = "met"
    CONTRADICTED = "contradicted"  # the evidence shows it is not so
    STALE = "stale"  # it was so; nothing shows it still is
    INCONCLUSIVE = "inconclusive"  # a check ran and could not say
    MISSING = "missing"  # nothing admissible speaks to it: not done


class GoalStatus(StrEnum):
    COMPLETED = "completed"  # every requirement met, on fresh evidence
    PARTIAL = "partial"  # some met, the rest not done: says which
    UNVERIFIABLE = "unverifiable"  # it may be done; nothing establishes it now
    CONTRADICTED = "contradicted"  # the evidence shows a requirement unmet
    HANDED_OVER = "handed_over"  # stopped for the person to take a step
    NOT_DONE = "not_done"  # nothing asked for is evidenced


@dataclass(frozen=True, slots=True)
class Requirement:
    """One thing the request asks for. ``id`` is a content-free tag; ``label`` is shown."""

    id: str  # "capability:arxiv.search", "ask:summary", "constraint:formula_covers_data"
    label: str  # what the person reads: "papers found", "the summary you asked for"
    kind: Kind = Kind.DELIVERABLE

    def __post_init__(self) -> None:
        if not self.id.strip() or not self.label.strip():
            raise ValueError("a requirement needs an id and a label")


@dataclass(frozen=True, slots=True)
class GoalContract:
    requirements: tuple[Requirement, ...]

    def __post_init__(self) -> None:
        ids = [requirement.id for requirement in self.requirements]
        twice = sorted({one for one in ids if ids.count(one) > 1})
        if twice:
            raise ValueError(f"a requirement is stated twice: {', '.join(twice)}")


@dataclass(frozen=True, slots=True)
class Evidence:
    """What speaks to one requirement, where it came from and how long it holds."""

    requirement: str  # the requirement's id
    origin: Origin
    holds: bool | None  # None: the check ran and could not say
    reason: str  # verbatim to the person and the explorer, never into the trace detail
    step: str  # the producing step: a trace id, or a composite's step id
    capability: str  # id@version of what produced it
    observed_at: float
    valid_for_s: float | None = None  # None: the state it read does not change by itself
    sensitivity: str = "NORMAL"
    artifact: Path | None = None  # an ARTIFACT's file, re-read at the final check
    sha256: str | None = None
    size: int | None = None

    def __post_init__(self) -> None:
        if not self.reason.strip():
            raise ValueError("evidence needs a reason; it is shown verbatim")
        if self.origin is Origin.ARTIFACT and (self.artifact is None or self.sha256 is None):
            raise ValueError("artifact evidence names its file and the hash it had")

    @classmethod
    def of_artifact(
        cls, requirement: str, path: Path, *, step: str, capability: str, observed_at: float,
        sensitivity: str = "NORMAL",
    ) -> "Evidence":  # fmt: skip
        """A file a step made, as it is now: re-read at the final check (``assess``)."""
        path = Path(path)
        digest, size = _fingerprint(path)
        if digest is None:
            return cls(
                requirement, Origin.CHECK, False, f"{path.name} was not written", step,
                capability, observed_at, sensitivity=sensitivity,
            )  # fmt: skip
        return cls(
            requirement, Origin.ARTIFACT, True, f"{path.name} written ({size:,} bytes)", step,
            capability, observed_at, sensitivity=sensitivity, artifact=path, sha256=digest,
            size=size,
        )  # fmt: skip


# ------------------------------------------------------------------ goal checks
# A spec's ``verifier`` says whether the operation's output is right; its ``goal_checks`` say
# whether the request it served is met: a total that covers its column, a draft that says
# "attached" with nothing attached. A goal check reads the result and the parameters (and, for
# "do the same for X", the request it repeats) and returns findings, or nothing when it does not
# apply. Each finding is a constraint on the verdict; a check that raises can say nothing.


@dataclass(frozen=True, slots=True)
class Finding:
    """What a goal check found about one constraint on the request."""

    id: str  # a content-free tag: the requirement is "constraint:<id>"
    label: str  # what the person reads: "the total covers the column's numbers"
    holds: bool | None  # None: it cannot say (an empty cell in the range)
    reason: str  # verbatim to the person, never into the trace detail
    # The rest is the person's (a task stopped at a human check, a question, a limit): the
    # verdict is handed over, with this finding's reason as what is theirs to do.
    over_to_you: bool = False

    def __post_init__(self) -> None:
        if not self.label.strip():
            raise ValueError("a finding needs a label: it is what the person reads")
        if not self.reason.strip():
            raise ValueError("a finding needs a reason; it is shown verbatim")


@dataclass(frozen=True, slots=True)
class GoalContext:
    """What a goal check may look at besides the result and the parameters."""

    spec: Any
    words: str = ""  # the request as said: for asks the result cannot show
    earlier: Mapping[str, Any] | None = None  # the parameters of the request this one repeats


GoalCheck = Callable[[Mapping[str, Any], Mapping[str, Any], GoalContext], Iterable[Finding]]

_GOAL_CHECKS: dict[str, GoalCheck] = {}


def goal_check(name: str) -> Callable[[GoalCheck], GoalCheck]:
    """Register a goal check under the name specs use in their ``goal_checks`` list."""

    def register(function: GoalCheck) -> GoalCheck:
        existing = _GOAL_CHECKS.get(name)
        if existing is not None and existing is not function:
            raise ValueError(
                f"goal check {name!r} is already registered by "
                f"{existing.__module__}:{existing.__qualname__}"
            )
        _GOAL_CHECKS[name] = function
        return function

    return register


def get_goal_check(name: str) -> GoalCheck:
    try:
        return _GOAL_CHECKS[name]
    except KeyError:
        raise KeyError(f"no goal check named {name!r}") from None


def registered_goal_checks() -> tuple[str, ...]:
    return tuple(sorted(_GOAL_CHECKS))


def unknown_goal_checks(spec: Any) -> list[str]:
    """Goal checks ``spec`` names that nothing registers: refused at registry startup."""
    known = set(registered_goal_checks())
    return [name for name in getattr(spec, "goal_checks", ()) if name not in known]


@dataclass(frozen=True, slots=True)
class RequirementVerdict:
    requirement: Requirement
    state: State
    reason: str
    origins: tuple[Origin, ...] = ()


@dataclass(frozen=True, slots=True)
class GoalVerdict:
    status: GoalStatus
    requirements: tuple[RequirementVerdict, ...]
    handed_over: str | None = None
    rules: str = field(default=RULES_VERSION)

    @property
    def accepts_completion(self) -> bool:
        """The only verdict under which "done" may be said."""
        return self.status is GoalStatus.COMPLETED

    @property
    def done(self) -> tuple[str, ...]:
        return self._labels(State.MET)

    @property
    def not_done(self) -> tuple[str, ...]:
        return self._labels(State.MISSING)

    @property
    def contradicted(self) -> tuple[tuple[str, str], ...]:
        return tuple(
            (one.requirement.label, one.reason)
            for one in self.requirements
            if one.state is State.CONTRADICTED
        )

    @property
    def unconfirmed(self) -> tuple[tuple[str, str], ...]:
        """What may be so and is not established; a hand-over is said once, as the person's."""
        return tuple(
            (one.requirement.label, one.reason)
            for one in self.requirements
            if one.state in {State.STALE, State.INCONCLUSIVE} and one.reason != self.handed_over
        )

    def summary(self) -> str:
        """One line for the person: what was done, what was not, and why not."""
        parts = []
        if self.done:
            parts.append("Done: " + "; ".join(self.done) + ".")
        if self.contradicted:
            parts.append("Not as asked: " + "; ".join(f"{a} ({b})" for a, b in self.contradicted)
                         + ".")  # fmt: skip
        if self.unconfirmed:
            parts.append("Not confirmed: " + "; ".join(f"{a} ({b})" for a, b in self.unconfirmed)
                         + ".")  # fmt: skip
        if self.not_done:
            parts.append("Not done: " + "; ".join(self.not_done) + ".")
        if self.handed_over:
            parts.append(f"Over to you: {self.handed_over}.")
        if not self.requirements:
            parts.append("Nothing was stated to check, so nothing is verified.")
        return " ".join(parts)

    def as_trace_detail(self) -> dict[str, Any]:
        """For ``decision_detail.goal``: ids, kinds and states; never a label or a reason."""
        return {
            "status": str(self.status),
            "rules": self.rules,
            "requirements": [
                {
                    "id": one.requirement.id,
                    "kind": str(one.requirement.kind),
                    "state": str(one.state),
                    "origins": [str(origin) for origin in one.origins],
                }
                for one in self.requirements
            ],
        }

    def _labels(self, state: State) -> tuple[str, ...]:
        return tuple(one.requirement.label for one in self.requirements if one.state is state)


def assess(
    contract: GoalContract,
    evidence: Iterable[Evidence],
    *,
    now: float | None = None,
    handed_over: str | None = None,
) -> GoalVerdict:
    """Judge the whole request from its evidence, re-reading every artifact now."""
    now = time.time() if now is None else now
    gathered = list(evidence)
    verdicts = tuple(
        _judge(requirement, [one for one in gathered if one.requirement == requirement.id], now)
        for requirement in contract.requirements
    )
    return GoalVerdict(_status(verdicts, handed_over), verdicts, handed_over)


def _judge(
    requirement: Requirement, evidence: Sequence[Evidence], now: float
) -> RequirementVerdict:
    admissible = [one for one in evidence if _admissible(one, requirement)]
    origins = tuple(dict.fromkeys(one.origin for one in admissible))
    if not admissible:
        reason = (
            "only its own report, which is not evidence"
            if any(one.origin is Origin.REPORT for one in evidence)
            else "a quality assessment, which cannot meet it"
            if evidence
            else "nothing shows it was done"
        )
        return RequirementVerdict(requirement, State.MISSING, reason)
    readings = [_reread(one, now) for one in admissible]
    for wanted in (State.CONTRADICTED, State.STALE, State.INCONCLUSIVE):
        for state, reason in readings:
            if state is wanted:
                return RequirementVerdict(requirement, state, reason, origins)
    return RequirementVerdict(requirement, State.MET, readings[0][1], origins)


def _admissible(evidence: Evidence, requirement: Requirement) -> bool:
    if evidence.origin is Origin.REPORT:
        return False
    return (evidence.origin is Origin.QUALITY) is (requirement.kind is Kind.QUALITY)


def _reread(evidence: Evidence, now: float) -> tuple[State, str]:
    if evidence.holds is False:
        return State.CONTRADICTED, evidence.reason
    if evidence.origin is Origin.ARTIFACT and evidence.artifact is not None:  # always: post_init
        digest, _ = _fingerprint(evidence.artifact)
        if digest is None:
            return State.CONTRADICTED, f"{evidence.artifact.name} is no longer there"
        if digest != evidence.sha256:
            return State.STALE, f"{evidence.artifact.name} changed since it was checked"
    if evidence.valid_for_s is not None and now - evidence.observed_at > evidence.valid_for_s:
        minutes = round((now - evidence.observed_at) / 60)
        return State.STALE, f"last read {minutes} min ago, too long to still hold"
    if evidence.holds is None:
        return State.INCONCLUSIVE, evidence.reason
    return State.MET, evidence.reason


def _status(verdicts: Sequence[RequirementVerdict], handed_over: str | None) -> GoalStatus:
    states = {one.state for one in verdicts}
    if not verdicts:
        return GoalStatus.UNVERIFIABLE
    if State.CONTRADICTED in states:
        return GoalStatus.CONTRADICTED
    if states == {State.MET}:
        return GoalStatus.COMPLETED
    if handed_over:
        return GoalStatus.HANDED_OVER
    if State.MET in states and State.MISSING in states:
        return GoalStatus.PARTIAL
    if states & {State.STALE, State.INCONCLUSIVE}:
        return GoalStatus.UNVERIFIABLE
    if State.MET in states:
        return GoalStatus.PARTIAL
    return GoalStatus.NOT_DONE


def _fingerprint(path: Path) -> tuple[str | None, int | None]:
    """The file's SHA-256 and size, or (None, None) when it is not a readable file."""
    try:
        if not path.is_file():
            return None, None
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                digest.update(block)
        return digest.hexdigest(), path.stat().st_size
    except OSError:
        return None, None
