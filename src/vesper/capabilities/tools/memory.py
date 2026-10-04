"""``memory.remember``: keep one fact or preference the owner said to remember (Phase 5, rev 5).

Only reached by an explicit "remember that ..." (``intent.needs: [fact]``: the words must say it;
the fact is everything after it, read by a rule, never by a model). In process, not sandboxed (a
written reason, as for ``corpus.reindex``): it writes vesper's own small store
(``memory/facts.py``) with the trace store's key, and no file of the owner's.

What it refuses: a fact the egress gate rates CRITICAL (a card, an ID number, a key: vesper
never keeps those, as the trace store never stores them); more than ``MAX_CHARS``; and past
``MAX_FACTS`` facts. A fact already kept is not kept twice (and the result then names no new
fact, so forgetting this request leaves the first one alone).
"""

from functools import cache
from typing import Any

from vesper.capabilities.errors import PreconditionError


def _store() -> Any:
    from vesper.memory.facts import FactStore, store_key

    return FactStore(key=store_key())


@cache
def _embedder() -> Any:
    """Loaded once per process (~0.3 s): the prompt and the tray remember many facts."""
    from vesper.triage.embed import BgeSmallEmbedder

    return BgeSmallEmbedder()


def _gate() -> Any:
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    return EgressGate(Redactor())


def remember(fact: str) -> dict[str, Any]:
    from vesper.core.enums import Sensitivity
    from vesper.memory.facts import MAX_CHARS, MAX_FACTS

    text = " ".join(str(fact).split())
    if not text:
        raise PreconditionError('say what to remember after "remember that"')
    if len(text) > MAX_CHARS:
        raise PreconditionError(f"a fact is at most {MAX_CHARS} characters; this is {len(text)}")
    found = _gate().classify(text)
    if found.level is Sensitivity.CRITICAL:
        raise PreconditionError(
            "vesper never keeps a card number, an ID number or a key "
            f"({', '.join(found.kinds)}); nothing was remembered"
        )
    embedder = _embedder()
    with _store() as store:
        existing = store.find(text)
        if existing is not None:
            # No fact_id: forgetting this request must leave the first one's fact alone.
            return {"remembered": text, "already": existing.id, "count": store.count(),
                    "sensitivity": existing.sensitivity}  # fmt: skip
        if store.count() >= MAX_FACTS:
            raise PreconditionError(
                f"{MAX_FACTS} facts are kept already: forget some first (vesper memory)"
            )
        fact_id = store.add(
            text, sensitivity=str(found.level), model=embedder.model_name,
            vector=embedder.embed([text])[0],
        )  # fmt: skip
        count = store.count()
    return {"remembered": text, "fact_id": fact_id, "count": count,
            "sensitivity": str(found.level)}  # fmt: skip
