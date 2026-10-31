"""W00 organic baseline: how the owner's own requests used each workflow's building blocks.

The roadmap allows organic use to be read only through authorized, content-free metrics. This
reads the trace store the way ``vesper metrics`` does: opened read-only, ``traces_live`` (no shadow
rows), top-level requests from the owner's own front doors (``metrics.PERSON``), and only these
columns: when, the entry point, the outcome, what was matched and what ran, how it was resolved,
whether it was undone, the gate's answer and an explicit rating. Never the words, an output,
parameters, an error or a reason. Counts per workflow and per building block, over a window.

A building block in two workflows' contracts (``gmail.read`` in F1 and F4) counts in both. Using a
building block is not doing the workflow: this says how often the owner reached each piece, the
baseline the roadmap's practical-value measure starts from, never a completion rate.
"""

import time
from collections import Counter
from datetime import datetime
from typing import Any

from vesper.eval.metrics import OWN_COMMANDS, PERSON

WINDOW_DAYS = 30
# Outcomes that follow a capability being chosen: it ran, or it was stopped after it was picked.
# For any other outcome (answered by a model, the wish list, a pick left to the owner, nothing
# available) the stored capability is only the nearest one, and it never ran.
DISPATCHED = frozenset({"executed", "failed", "declined", "needs_input", "dry_run",
                        "nothing_to_do", "cancelled", "blocked", "queued", "undone",
                        "partly_undone", "interrupted", "recovered"})  # fmt: skip
# Content-free columns only: never raw_text, output_text, params_json, error or outcome_reason.
ROWS_SQL = (
    "SELECT ts, entry_point, outcome, executed, matched_capability, resolution_path, undone, "
    "explicit_feedback, json_extract(side_effect_detail, '$.gate.answer') AS gate_answer "
    "FROM traces_live WHERE parent_id IS NULL AND ts >= ? ORDER BY ts"
)


def load(conn: Any, since: float) -> list[dict[str, Any]]:
    return [dict(row) for row in conn.execute(ROWS_SQL, (since,)).fetchall()]


def _block(rows: list[dict[str, Any]]) -> dict[str, Any]:
    outcomes = Counter(str(row["outcome"]) for row in rows)
    return {
        "requests": len(rows),
        "by_outcome": dict(sorted(outcomes.items())),
        "undone": sum(bool(row.get("undone")) for row in rows),
        "rated_good": sum((row.get("explicit_feedback") or 0) > 0 for row in rows),
        "rated_bad": sum((row.get("explicit_feedback") or 0) < 0 for row in rows),
        "days_with_use": len({datetime.fromtimestamp(row["ts"]).date() for row in rows}),
    }


def usage(rows: list[dict[str, Any]], catalog: Any, *, days: int) -> dict[str, Any]:
    """Pure: the owner's requests in the window, per workflow and per building block."""
    person = [
        row for row in rows
        if row.get("entry_point") in PERSON
        and (row.get("executed") or "") not in OWN_COMMANDS
        and not (row.get("executed") or "").startswith("maintenance.")
    ]  # fmt: skip

    def reached(cid: str) -> list[dict[str, Any]]:
        def picked(row: dict[str, Any]) -> bool:
            return row.get("matched_capability") == cid and row.get("outcome") in DISPATCHED

        return [row for row in person if row.get("executed") == cid or picked(row)]

    def near(cid: str) -> int:
        return sum(1 for row in person
                   if row.get("matched_capability") == cid and not row.get("executed")
                   and row.get("outcome") not in DISPATCHED)  # fmt: skip

    workflows: dict[str, Any] = {}
    touching: set[int] = set()
    for case in catalog.cases:
        blocks = {cid: reached(cid) for cid in case.capabilities}
        mine = [row for row in person if any(row in found for found in blocks.values())]
        touching |= {id(row) for row in mine}
        workflows[case.id] = _block(mine) | {
            # demand near the workflow: its building block was the closest match, but nothing ran
            "near_not_dispatched": sum(near(cid) for cid in case.capabilities),
            "capabilities": {cid: _block(found) for cid, found in blocks.items()},
        }
    return {
        "format": 1,
        "mode": "organic_usage",
        "window_days": days,
        "workflow_catalog": {"version": catalog.version, "sha256": catalog.sha256},
        "person_requests": len(person),
        "touching_any_workflow": len(touching),
        "workflows": workflows,
        "note": "reaching a building block is not doing the workflow; counts only, no words",
    }


def read_owner_rows(days: int) -> list[dict[str, Any]]:
    """The owner's trace store, read-only, content-free columns, the last ``days`` days."""
    from vesper.cli.store import store_key
    from vesper.memory import sqlite as db
    from vesper.memory.traces import default_db_path

    store = default_db_path()
    if not store.is_file():
        return []
    conn = db.connect(store, store_key(store), read_only=True)
    try:
        return load(conn, time.time() - days * 86400)
    finally:
        conn.close()
