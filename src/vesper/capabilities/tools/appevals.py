"""``evals.results``: how the last run of the owner's own evals went (2026-10-17, feature 5 of
the engineer features; documents/engineer-features.md section 5).

Read from vesper's own store (``memory/appevals.py``), never run: a run is typed (``vesper
evals run``). What it says is counts, case ids and the rules' own words for what failed; never
an answer the owner's app gave (those stay in the store, for ``vesper evals show --outputs``).
"""

from datetime import datetime
from typing import Any

FAILED_SHOWN = 20


def _store() -> Any:
    from vesper.memory.appevals import open_if_any, store_key

    return open_if_any(key=store_key())


def results(asked: str = "", name: str = "") -> dict[str, Any]:
    store = _store()
    if store is None:
        return {"eval": "", "target": "", "passed": 0, "cases": 0, "failed": [], "worse": [],
                "fixed": [], "when": "", "said": "No eval run yet. Run one at the terminal: "
                "vesper evals run <file> --model groq."}  # fmt: skip
    with store:
        run = store.latest(name=name or None)
        if run is None:
            known = ", ".join(store.names()[:8]) or "none yet"
            return {"eval": name, "target": "", "passed": 0, "cases": 0, "failed": [],
                    "worse": [], "fixed": [], "when": "",
                    "said": f"No run of {name} yet (eval sets run: {known})."}  # fmt: skip
        rows = store.results(run.id)
        before = store.previous(run)
        earlier = store.passed_by_case(before.id) if before is not None else {}
    failed = [f"{r.case}: {r.failures[0][1] if r.failures else 'failed'}"
              for r in rows if r.scored and not r.passed]  # fmt: skip
    worse = [r.case for r in rows if r.scored and not r.passed and earlier.get(r.case) is True]
    fixed = [r.case for r in rows if r.scored and r.passed and earlier.get(r.case) is False]
    scored = run.cases - run.not_sent - run.errors
    when = datetime.fromtimestamp(run.started_at)
    said = f"{run.name} on {run.target}, {when:%d %b at %H:%M}: {run.passed} of {scored} passed."
    if worse:
        said += (f" Worse than the run before: {', '.join(worse[:5])} now fail"
                 f"{'s' if len(worse) == 1 else ''}.")  # fmt: skip
    elif before is not None:
        said += " Nothing that passed before fails now."
    if run.not_sent:
        said += f" {run.not_sent} not sent (private: a local model only)."
    if run.errors:
        said += f" {run.errors} not answered."
    return {"eval": run.name, "target": run.target, "passed": run.passed, "cases": scored,
            "failed": failed[:FAILED_SHOWN], "worse": worse, "fixed": fixed,
            "when": when.isoformat(timespec="minutes"), "run": run.id, "said": said}  # fmt: skip
