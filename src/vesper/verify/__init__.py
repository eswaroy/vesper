"""Verification: one engine of deterministic checks over all execution classes.

> System quality is bounded by the verifier, not the router (invariant 2).

Importing this package registers the check library, so ``unknown_checks`` can be
trusted at registry startup.
"""

from vesper.verify import checks as _checks  # noqa: F401  registers the check library
from vesper.verify.contract import (
    CheckContext,
    CheckOutcome,
    CheckResult,
    UnknownCheckError,
    check,
    get_check,
    registered_checks,
)
from vesper.verify.dispatch import CheckRun, Verification, unknown_checks, verify
from vesper.verify.policy import Action, Decision, next_action, repair_brief

__all__ = [
    "Action",
    "CheckContext",
    "CheckResult",
    "CheckRun",
    "Decision",
    "CheckOutcome",
    "UnknownCheckError",
    "Verification",
    "check",
    "get_check",
    "next_action",
    "registered_checks",
    "repair_brief",
    "unknown_checks",
    "verify",
]
