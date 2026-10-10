"""Every trigger and its state on this machine, as one list (2026-10-10).

Read by the page's Triggers view (``api/views.py``) and by the ``triggers.list`` capability
("what triggers do I have", "are my triggers paused"), so the two cannot disagree: the spec's
own description, what starts it, whether it is planned, enabled or disabled here, the autonomy
level this machine holds for it (a promotion is per machine), the folder it watches, and its
last run. Read-only: the trigger store's own rows, nothing fired, nothing changed.
"""

import time
from typing import Any


def rows(specs: list[Any], store: Any) -> list[dict[str, Any]]:
    out = []
    for spec in specs:
        state = store.state(spec.id)
        enabled = spec.enabled if state.enabled is None else state.enabled
        runs = store.runs(spec.id, limit=1)
        out.append({
            "id": spec.id,
            "description": spec.description,
            "source": str(spec.source),
            "state": "planned" if spec.planned else "enabled" if enabled else "disabled",
            "autonomy": str(state.autonomy or spec.autonomy),
            "folder": state.path,
            "last": ({"when": time.strftime("%Y-%m-%d %H:%M", time.localtime(runs[0]["ts"])),
                      "outcome": runs[0]["outcome"]} if runs else None),  # fmt: skip
            "planned_reason": spec.planned_reason if spec.planned else None,
        })  # fmt: skip
    return out
