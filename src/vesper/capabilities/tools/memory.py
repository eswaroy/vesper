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
    from vesper.safety.sensitivity import EgressGate

    return EgressGate(vault_factory().redactor())


def vault_factory() -> Any:
    from vesper.safety.secrets import SecretsVault

    return SecretsVault()


def remember(fact: str, *, _request_id: str | None = None) -> dict[str, Any]:
    from vesper.core.enums import Sensitivity
    from vesper.core.memorywords import parse
    from vesper.memory.facts import MAX_CHARS, MAX_FACTS, FactError

    try:
        statement = parse(str(fact))
    except FactError as error:
        raise PreconditionError(str(error)) from None
    text = statement.text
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
        existing = store.find(text, project_id=statement.project_id, fact_key=statement.fact_key)
        if existing is not None and statement.replaces is None:
            # No fact_id: forgetting this request must leave the first one's fact alone.
            return {"remembered": text, "already": existing.id, "count": store.count(),
                    "sensitivity": existing.sensitivity}  # fmt: skip
        if store.count() >= MAX_FACTS:
            raise PreconditionError(
                f"{MAX_FACTS} facts are kept already: forget some first (vesper memory)"
            )
        try:
            options = {
                "sensitivity": str(found.level),
                "model": embedder.model_name,
                "vector": embedder.embed([text])[0],
                "source_trace_id": _request_id,
            }
            if statement.replaces is not None:
                fact_id = store.correct(statement.replaces, text, **options)
            else:
                fact_id = store.add(
                    text, project_id=statement.project_id, fact_key=statement.fact_key, **options
                )
        except FactError as error:
            raise PreconditionError(str(error)) from None
        count = store.count()
        kept = store.get(fact_id)
    return {
        "remembered": text,
        "fact_id": fact_id,
        "fact_root": kept.root_id,
        "fact_scope": kept.project_id or 0,
        "scope": "global" if kept.project_id is None else f"project #{kept.project_id}",
        "count": count,
        "sensitivity": kept.sensitivity,
    }


remember.accepts_request_id = True  # runtime metadata, never an input-schema parameter
