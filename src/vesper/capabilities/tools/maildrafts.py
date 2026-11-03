"""The drafts kept on this machine, as capabilities (2026-10-10, the owner's request).

``mail.show_draft`` shows one draft in full; ``mail.read_draft`` and ``mail.update_draft`` are
the first and last steps of ``mail.revise`` (a model changes the draft between them). All three
touch only vesper's own drafts store (``memory/drafts.py``, encrypted with the trace key):
nothing reaches Google, and a change keeps the earlier text (``vesper drafts revert N``).

Which draft: ``"#N"`` is that one; ``""`` is the one written or changed most recently. "It" after
a draft is bound to that draft by the session (``core/session.draft_in_focus``), never guessed.
"""

from typing import Any

from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.tools.gmail import open_drafts, shown_draft


def _find(store: Any, which: str, *, kept_only: bool) -> Any:
    which = (which or "").strip()
    if which.startswith("#") and which[1:].isdigit():
        found = store.get(int(which[1:]))
        if found is None:
            raise PreconditionError(f"there is no draft {which[1:]}: `vesper drafts` lists them")
    else:
        found = store.latest()
        if found is None:
            raise PreconditionError("no draft is kept: say 'write an email to ...' to make one")
    if kept_only and found.status != "kept":
        raise PreconditionError(f"draft {found.id} was sent already; a change would reach no one")
    return found


def show_draft(which: str = "") -> dict[str, Any]:
    """One draft in full, as kept ("show the draft", "save it as a draft": it is kept)."""
    with open_drafts() as store:
        found = _find(store, which, kept_only=False)
    return {
        "done": shown_draft(found),
        "draft_number": found.id,
        "status": found.status,
        "communication_sources": [found.source_trace_id] if found.source_trace_id else [],
    }


def read_draft(which: str = "") -> dict[str, Any]:
    """mail.revise's first step: the kept draft to change, exactly as it is."""
    with open_drafts() as store:
        found = _find(store, which, kept_only=True)
    return {
        "draft_number": found.id,
        "subject": found.subject,
        "body": found.body,
        **({"communication_sources": [found.source_trace_id]} if found.source_trace_id else {}),
    }


def update_draft(draft_number: int, subject: str, body: str) -> dict[str, Any]:
    """mail.revise's last step: the changed words, kept; the earlier ones stay for revert."""
    from vesper.capabilities.tools.gmail import check_message

    _, subject, body = check_message([], subject, body, need_recipients=False)
    with open_drafts() as store:
        try:
            changed = store.revise(int(draft_number), subject=subject, body=body)
        except ValueError as refusal:
            raise PreconditionError(str(refusal)) from None
    return {
        "done": shown_draft(changed, changed=True)
        + f" The earlier version is kept: `vesper drafts revert {changed.id}` puts it back.",
        "draft_number": changed.id,
        "communication_sources": [changed.source_trace_id] if changed.source_trace_id else [],
    }
