"""Evaluation: the golden set and the runner that scores against it.

Invariant 8 — measure or do not ship. ``vesper eval`` is where that number comes
from, and from Phase 1 on no routing change lands without it.
"""

from vesper.eval.golden import (
    DEFAULT_GOLDEN,
    GoldenEntry,
    GoldenSet,
    GoldenSetError,
    check_against_registry,
    load_golden,
)
from vesper.eval.report import format_report
from vesper.eval.runner import EntryResult, EvalReport, run_eval

__all__ = [
    "DEFAULT_GOLDEN",
    "EntryResult",
    "EvalReport",
    "GoldenEntry",
    "GoldenSet",
    "GoldenSetError",
    "check_against_registry",
    "format_report",
    "load_golden",
    "run_eval",
]
