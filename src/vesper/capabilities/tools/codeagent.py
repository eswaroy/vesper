"""``code.agent_result``: what the coding agent did (2026-10-16, feature 3 of the engineer
features: "what did claude code change?").

The latest hand-over (or the one numbered), from vesper's own registry (``memory/agentruns.py``):
its task, its state, the files it changed with the lines added and removed, the agent's own
summary, and where its patch is. Nothing is read from Anthropic or the network.
"""

from typing import Any

from vesper.capabilities.errors import PreconditionError

STATES = {
    "working": "is still working", "done": "finished", "failed": "failed",
    "stopped": "was stopped", "applied": "finished, and its changes were applied",
}  # fmt: skip


def result(asked: str = "", run: int = 0) -> dict[str, Any]:
    from vesper.memory import agentruns

    store = agentruns.open_if_any(key=agentruns.store_key())
    if store is None:
        raise PreconditionError(
            'no coding work has been handed to an agent yet: say "have claude code <the task> '
            "in <the repository's folder>\""
        )
    with store:
        chosen = store.get(run) if run else store.latest()
    if chosen is None:
        raise PreconditionError("no coding work has been handed to an agent yet")
    added = sum(int(f.get("added", 0)) for f in chosen.files)
    removed = sum(int(f.get("removed", 0)) for f in chosen.files)
    listed = [f"{f.get('path')} ({f.get('status')}, +{f.get('added', 0)} -{f.get('removed', 0)})"
              for f in chosen.files]  # fmt: skip
    said = f'Claude Code {STATES.get(chosen.state, chosen.state)} on "{chosen.task}"'
    if chosen.files:
        said += f": {len(chosen.files)} file(s) changed, +{added} -{removed} lines."
    else:
        said += "."
    patch = agentruns.patch_path(chosen.trace_id) if chosen.trace_id else None
    acceptance = chosen.validation.get("state", "pending")
    said += f" Acceptance: {acceptance}; agent completion alone does not mean tested."
    return {"run": chosen.id, "task": chosen.task, "state": chosen.state, "repo": chosen.repo,
            "summary": chosen.summary or "(no summary)", "files": listed,
            "patch": str(patch) if patch is not None and patch.is_file() else "",
            "cost_usd": chosen.cost_usd,
            "acceptance": acceptance,
            "validation": chosen.validation,
            "agent_sources": [v for v in (chosen.trace_id,
                               chosen.validation.get("source_trace_id")) if v],
            "_sensitivity": "HIGH",
            "said": said}  # fmt: skip
