"""What vesper itself holds, in words (2026-10-10, the owner's request; ``documents/capability-
expansion.md``, its last section): its triggers, and from 3.3b the wish list, the jobs, the
briefing and the models.

Each is a thin TOOL over the very function the page's view or the colon command already calls,
so "what triggers do I have" and the Triggers view cannot disagree. In process (they read
vesper's own stores), read-only, nothing leaves the machine.
"""

from typing import Any

from vesper.capabilities.errors import PreconditionError


def list_triggers(request: str = "") -> dict[str, Any]:
    """``triggers.list``: every trigger, what starts it, and its state on this machine."""
    from vesper.triggers.listing import rows
    from vesper.triggers.spec import load_triggers
    from vesper.triggers.store import TriggerStore

    specs, problems = load_triggers()
    if problems:
        raise PreconditionError("the trigger specs cannot be used: " + "; ".join(problems))
    store = TriggerStore()
    listed = rows(specs, store)
    paused = store.paused()
    counts = {state: sum(1 for r in listed if r["state"] == state)
              for state in ("enabled", "disabled", "planned")}  # fmt: skip
    statements = []
    for row in listed:
        state = row["state"] if row["state"] != "planned" else (
            f"planned, not built ({row['planned_reason']})")  # fmt: skip
        where = f", watching {row['folder']}" if row["folder"] else ""
        last = (f"; last run {row['last']['when']}, {row['last']['outcome']}" if row["last"]
                else "; it has never run")  # fmt: skip
        source = row["source"].lower().replace("_", " ")
        statements.append(f"{row['id']}: {row['description']} ({source}); {state}, "
                          f"{row['autonomy']}{where}{last}")  # fmt: skip
    said = (f"{len(listed)} triggers: {counts['enabled']} enabled, {counts['disabled']} "
            f"disabled, {counts['planned']} planned.")  # fmt: skip
    if paused:
        said += " Every trigger is paused (the kill switch is on): none fires until resumed."
    return {"said": said, "triggers": statements, "count": len(listed),
            "enabled": counts["enabled"], "paused": paused}  # fmt: skip
