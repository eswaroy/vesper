"""A routine asked for by name (2026-10-24, stage 4 of the task runner; documents/task-runner.md):
"run my usb hub search routine", "do the morning news routine".

Rules only: a verb that runs, "my" or "the", the name, and the word "routine" as the whole
request. "set up a morning routine" or "my routine is boring" ask for nothing to run.
"""

import re

_RUN = re.compile(
    r"^(?:run|do|start|replay|play|go\s+through)\s+(?:my|the)\s+"
    r"(?P<name>[a-z0-9][a-z0-9 '&-]{0,50}?)\s+routine$",
    re.IGNORECASE,
)


def routine_named(text: str) -> str | None:
    """The routine's name as said, or None."""
    from vesper.core.parameters import courteous

    words = " ".join(courteous(str(text or "")).split()).strip(" .!?")
    found = _RUN.match(words)
    return " ".join(found["name"].lower().split()) if found else None


__all__ = ["routine_named"]
