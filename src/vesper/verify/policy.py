"""What to do when verification fails: repair, escalate, or surface.

```
verify fails
   -> REPAIR   (feed the specific failure reason back, retry the same tier)
   -> ESCALATE (exactly one tier up)
   -> SURFACE  (to the person, with the diagnosis — never a bare error)
```

Rules, not a model. A gradient-boosted tree over failure-type features decides
this later (Phase 9); a table keyed on what the checks said is correct and
sufficient until there are enough failures to train on, and it is honest about
why it chose — which the tree will need as its label.

Three rules do most of the work:

- **A broken check surfaces.** Our code failed, not the output; a stronger model
  cannot fix our bug, and escalating would spend money to learn nothing.
- **A precondition never escalates.** A higher tier will not make a missing file
  exist.
- **Escalate exactly one tier.** Jumping to frontier on any failure destroys the
  cost model and hides which tier was actually insufficient.
"""

from dataclasses import dataclass
from enum import StrEnum

from vesper.verify.contract import CheckOutcome
from vesper.verify.dispatch import Verification

MAX_REPAIRS = 2  # a third attempt is a signal, not a fix


class Action(StrEnum):
    ACCEPT = "accept"
    REPAIR = "repair"
    ESCALATE = "escalate"
    SURFACE = "surface"


@dataclass(frozen=True, slots=True)
class Decision:
    action: Action
    reason: str  # why this action; written to ``escalation_reason`` when escalating

    @property
    def escalates(self) -> bool:
        return self.action is Action.ESCALATE


def next_action(
    verification: Verification, *, repairs_so_far: int = 0, can_escalate: bool = True
) -> Decision:
    """Decide what happens after a verification.

    ``can_escalate`` is False when no higher tier exists — a TOOL has nothing above
    it, and a privacy-CRITICAL request must never be escalated off-machine.
    """
    if verification.passed:
        return Decision(Action.ACCEPT, "all checks passed")

    if verification.outcome is CheckOutcome.BROKEN:
        return Decision(Action.SURFACE, verification.diagnosis())

    if verification.repairable:
        if repairs_so_far < MAX_REPAIRS:
            return Decision(
                Action.REPAIR,
                f"repairable failure, attempt {repairs_so_far + 1} of {MAX_REPAIRS}: "
                + "; ".join(verification.reasons()),
            )
        if not can_escalate:
            return Decision(
                Action.SURFACE,
                f"still failing after {MAX_REPAIRS} repairs and there is no higher tier: "
                + verification.diagnosis(),
            )
        return Decision(
            Action.ESCALATE,
            f"{MAX_REPAIRS} repairs did not fix: " + "; ".join(verification.reasons()),
        )

    if can_escalate:
        return Decision(
            Action.ESCALATE,
            "failure is not repairable by retry: " + "; ".join(verification.reasons()),
        )
    return Decision(Action.SURFACE, verification.diagnosis())


def repair_brief(verification: Verification) -> str:
    """The text handed back on a repair attempt: the reasons, verbatim, nothing else.

    Paraphrasing a check's reason is how a repair loop starts fixing the wrong thing.
    """
    return "\n".join(f"- {reason}" for reason in verification.reasons())
