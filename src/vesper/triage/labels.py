"""The triage label schema: what each head predicts, and the values a label may take.

Plan section 30 item 4 names seven heads. Two are already rules on this machine and stay rules
(Phase 2 decisions): **sensitivity** (``safety/sensitivity.py``) and the side-effect level
(``safety/side_effects.py``), and ``needs_capability`` is the resolver and router's own
decision. The five below need labels, and are what the owner's labelling session fills.

**Proposed vocabulary** (2026-09-26): small on purpose, so the rarest class of each head can
reach the working minimum of ~50 labelled examples without labelling more than the heads need
(Phase 2 handover, section 12). The owner may change any value before labelling starts; after
the first label is written the schema is frozen by ``SCHEMA_VERSION`` and any change is a new
version, never an edit.
"""

from collections.abc import Mapping
from typing import Any

SCHEMA_VERSION = "triage-labels-1"

HEADS: Mapping[str, tuple[str, ...]] = {
    # What the person wants done.
    "task_type": (
        "explain",  # teach or clarify a concept
        "write",  # prose, a message, a document
        "code",  # write or change code
        "debug",  # diagnose an error or a failure
        "convert",  # change a file or data from one form into another
        "analyze",  # compare, evaluate, summarise material given
        "plan",  # a plan, steps, an approach
        "lookup",  # a fact, a definition, a quick answer
        "other",
    ),
    # What it is about.
    "domain": (
        "programming",
        "data_ml",
        "writing",
        "office_docs",
        "system_os",
        "academic",
        "general",
    ),
    # How hard a good answer is: one line, a considered answer, or real reasoning.
    "complexity": ("simple", "moderate", "hard"),
    # Would a good answer need the person's own files or history (Phase 5 retrieval)?
    "needs_retrieval": ("no", "yes"),
    # The shape of a good answer.
    "expected_format": ("short_answer", "prose", "list", "code", "table", "file"),
}

# complexity is ordinal: the trace column is a number in [0, 1], the expected value.
COMPLEXITY_SCALE: Mapping[str, float] = {"simple": 0.0, "moderate": 0.5, "hard": 1.0}


def validate_label(row: Mapping[str, Any]) -> list[str]:
    """Problems with one label row: ``{"text_hash": ..., "labels": {head: value}}``."""
    problems: list[str] = []
    if not isinstance(row.get("text_hash"), str) or len(row["text_hash"]) != 64:
        problems.append("text_hash must be the 64-hex hash of the request")
    labels = row.get("labels")
    if not isinstance(labels, Mapping) or not labels:
        return [*problems, "labels must be a mapping of head to value"]
    for head, value in labels.items():
        if head not in HEADS:
            problems.append(f"unknown head {head!r}")
        elif value not in HEADS[head]:
            problems.append(f"{head}: {value!r} is not one of {', '.join(HEADS[head])}")
    return problems
