"""The page's Memory and Library (2026-11-15, documents/ui-next-level-plan.md section 10, UI4).

Each reads its own store through that store's own code; nothing is recomputed and no store is
made by looking (a store that does not exist yet is said to be empty).

**Memory**: the facts kept (``memory/facts.py``: current ones, with scope, expiry, where they came
from, and whether they ever leave this machine) and the lines about the owner waiting for review
(``memory/profile.py``, P7). A waiting line is accepted, accepted in the owner's own wording, or
rejected from the laptop's page through ``profile.accept`` / ``ProfileStore.reject``, exactly as
``vesper memory review`` does (D6: an inferred line is reviewed before any use), each decision a
content-free trace row (``profile.review``). Forgetting a fact cannot be undone, so it stays the
typed ``vesper memory forget N``; the page shows the command.

**Library**: the sources the owner enrolled (``memory/knowledge/store.py``), each with its state
and why one is held back, the counts, and what the library could not answer. Adding is the
owner's request through the gate ("include <file> in my library"); an upload alone never adds
anything. Removing is typed (``vesper knowledge remove N``).

On the paired phone a fact or a line above NORMAL, and every unanswered question, is withheld,
and the review is the laptop's.
"""

from __future__ import annotations

import time
from typing import Any

WAITING_SHOWN = 20  # a review batch, as `vesper memory review` takes it
GAPS_SHOWN = 8


# ------------------------------------------------------------------ Memory
def memory(*, phone: bool = False) -> dict[str, Any]:
    from vesper.memory import facts as kept
    from vesper.memory import profile

    now = time.time()
    shown: list[dict[str, Any]] = []
    if kept.default_path().is_file():
        with kept.FactStore(key=kept.store_key()) as store:
            for fact in store.current(now=now):
                private = fact.sensitivity != "NORMAL"
                shown.append({
                    "number": fact.id,
                    "text": "a personal fact" if (phone and private) else fact.text,
                    "withheld": phone and private,
                    "personal": private,
                    "local_only": fact.local_only,
                    "scope": "global" if fact.project_id is None else f"project #{fact.project_id}",
                    "key": fact.fact_key,
                    "kept_at": fact.created_at,
                    "expires_at": fact.expires_at,
                    "origin": fact.origin,
                    "replaces": fact.replaces,
                })  # fmt: skip
    waiting: list[dict[str, Any]] = []
    count = 0
    if profile.default_path().is_file():
        with profile.ProfileStore(key=kept.store_key()) as store:
            count = store.waiting_count()
            if not phone:  # the review is the laptop's
                waiting = [
                    {"number": line.id, "statement": line.statement, "category": line.category,
                     "evidence": line.evidence, "local_only": line.local_only}
                    for line in store.pending(WAITING_SHOWN)
                ]  # fmt: skip
    return {"facts": shown, "waiting": waiting, "waiting_count": count, "review_here": not phone}


def review(body: dict[str, Any], *, record: Any) -> tuple[int, dict[str, Any]]:
    """One decision on one waiting line: accept, edit (accept in the owner's wording) or reject.

    ``record(decision, line, fact)`` writes the content-free trace row once the store has it."""
    from vesper.memory import facts as kept
    from vesper.memory import profile

    number, decision = body.get("number"), body.get("decision")
    if not isinstance(number, int) or isinstance(number, bool) or number < 1:
        return 400, {"error": "a line is given by its number"}
    if decision not in ("accept", "edit", "reject"):
        return 400, {"error": "a decision is accept, edit or reject"}
    words = str(body.get("text") or "").strip()
    if decision == "edit" and not words:
        return 400, {"error": "an edit keeps your own wording: write it first"}
    if not profile.default_path().is_file():
        return 404, {"error": "nothing is waiting for review"}
    with profile.ProfileStore(key=kept.store_key()) as store:
        row = store.conn.execute("SELECT status FROM candidates WHERE id = ?", (number,)).fetchone()
        if row is None or row["status"] != "waiting":
            return 409, {"error": f"line {number} is no longer waiting: it was decided already"}
        fact = None
        try:
            if decision == "reject":
                store.reject(number)
            else:
                fact = profile.accept(store, number, text=words if decision == "edit" else None)
        except kept.FactError as error:
            return 400, {"error": f"Not kept: {error}"}
        left = store.waiting_count()
    record(decision, number, fact)
    said = ("Rejected; it will not be proposed again." if decision == "reject"
            else f"Kept as fact {fact}.")  # fmt: skip
    return 200, {"said": said, "fact": fact, "waiting_count": left}


# ------------------------------------------------------------------ Library
def library(*, phone: bool = False) -> dict[str, Any]:
    from vesper.memory.knowledge import store as knowledge

    if not knowledge.default_path().is_file():
        return {"sources": [], "counts": {}, "gaps": [], "gap_count": 0, "empty": True}
    with knowledge.KnowledgeStore(key=knowledge.store_key()) as store:
        counts = store.counts()
        sources = [
            {"number": s.id, "title": s.title, "kind": s.kind, "authors": s.authors,
             "year": s.year, "status": s.status, "reason": s.reason, "origin": s.origin,
             "licence": s.licence_class, "added_at": s.added_at,
             "edition_of": s.edition_of}
            for s in store.sources()
        ]  # fmt: skip
        gaps = store.gaps(200)
    asked = [
        {"asked_at": g["asked_at"], "question": g["reason"]}
        for g in gaps[:GAPS_SHOWN]
        if g["reason"] != "a private question"
    ]
    return {
        "sources": sources,
        "counts": counts,
        "gaps": [] if phone else asked,  # the owner's words, read on the laptop only
        "gap_count": len(gaps),
        "empty": not sources,
    }


__all__ = ["GAPS_SHOWN", "WAITING_SHOWN", "library", "memory", "review"]
