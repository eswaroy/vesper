"""``factory.proposals`` — what the capability factory holds, in words (2026-10-18, feature 10 of
the engineer features; documents/engineer-features.md section 10).

"what tools could you write for me" reads vesper's own factory store and says, in counts and ids:
the wish-list groups (each one's kind, how many requests in how many conversations, and whether a
tool may be written for it, else why not) and the proposals (the tool's id and where it stands).
**Never a request's words or a group's keywords**: this answer is kept in its request's row,
and the words are the owner's to see at their terminal (``vesper factory gaps --show``).

It groups nothing itself (that is ``vesper factory gaps``) and writes, approves or runs nothing:
those are typed at the terminal, and it says which command does what.
"""

from datetime import datetime
from typing import Any


def proposals(request: str = "", asked: str = "") -> dict[str, Any]:
    from vesper.factory import gaps, propose, store

    factory = store.open_if_any(key=store.store_key())
    if factory is None:
        return {
            "said": "I haven't grouped your wish list yet. At the terminal, vesper factory gaps "
                    "groups what you asked for that I couldn't do, on this machine, and says "
                    "which groups are ready for a tool.",
            "groups": [], "proposals": [], "ready": 0, "waiting": 0,
        }  # fmt: skip
    with factory:
        groups, kept = factory.groups(), factory.proposals()
    counts = propose.counts(groups)
    group_lines = []
    for group in groups:
        why = gaps.why_not(group)
        if group.status == store.CLOSED:
            state = f"closed by {group.closed_by}"
        elif group.status == store.DISMISSED:
            state = "dismissed"
        elif group.status == store.PROPOSED:
            state = "a proposal waits for your review"
        else:
            state = f"ready: vesper factory propose {group.id}" if why is None else why
        group_lines.append(
            f"group {group.id}: {group.suggested.lower()}, {group.requests} request(s) in "
            f"{group.conversations} conversation(s): {state}"
        )
    proposal_lines = [_proposal_line(p) for p in kept]
    when = max((g.updated_at for g in groups), default=None)
    looked = (f" (grouped on {datetime.fromtimestamp(when).strftime('%Y-%m-%d')}; vesper factory "
              "gaps groups it again)" if when else "")  # fmt: skip
    parts = [f"Your wish list holds {len(groups)} group{'s' if len(groups) != 1 else ''}{looked}"]
    if counts["ready"]:
        parts.append(f"{counts['ready']} ready for a tool (vesper factory propose N writes one, "
                     "after showing what it sends)")  # fmt: skip
    waiting = sum(1 for p in kept if p.status == store.VALIDATED)
    if waiting:
        parts.append(f"{waiting} proposal{'s' if waiting != 1 else ''} waiting for your review "
                     "(vesper factory show P, then approve or reject)")  # fmt: skip
    if counts["closed"]:
        parts.append(f"{counts['closed']} closed by a tool you approved")
    said = "; ".join(parts) + "."
    if not groups:
        said = ("Nothing on your wish list is grouped yet: each group needs requests from three "
                "separate conversations before I write a tool for it.")  # fmt: skip
    return {"said": said, "groups": group_lines, "proposals": proposal_lines,
            "ready": counts["ready"], "waiting": waiting}  # fmt: skip


def _proposal_line(proposal: Any) -> str:
    from vesper.factory import store

    states = {
        store.VALIDATED: "passed validation, waiting for your review",
        store.FAILED: "did not pass validation",
        store.REFUSED: "the model said it cannot be a tool",
        store.APPROVED: "approved and in use",
        store.REJECTED: "rejected",
        store.ROLLED_BACK: "rolled back",
        store.WRITTEN: "written, not yet validated",
    }
    state = states.get(proposal.status, proposal.status.lower())
    return (f"proposal {proposal.id}: {proposal.capability_id or 'no tool'} for group "
            f"{proposal.group_id}, {state}")  # fmt: skip
