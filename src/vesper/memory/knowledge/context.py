"""What the local model is given (P4): a linked proof if there is room, whole sentences to a budget.

Compression is extractive and citation-safe: sentences are chosen, never reworded; an equation or a
code block is one unit and is kept whole or not at all; a sentence named in ``protect`` stays. The
token count is an estimate that leans high (formulas tokenise badly), so a budget is not overrun.
"""

import re
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

ELISION = " [...] "
_JOIN_TOKENS = 3  # the elision mark and the space a kept sentence costs beside its neighbour
_ATOM = re.compile(
    r"\$\$.+?\$\$|\\\[.+?\\\]|\\begin\{(?P<env>[a-zA-Z*]+)\}.+?\\end\{(?P=env)\}|```.+?```", re.S
)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z\[(\"'$\\])")
_WORD = re.compile(r"[a-z][a-z-]+|[a-z]\b|\d+")
_STOP = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "do", "does", "for", "from", "how", "in", "is",
    "it", "of", "on", "or", "that", "the", "this", "to", "was", "what", "when", "where", "which",
    "who", "why", "will", "with", "you", "your",
})  # fmt: skip


def tokens(text: str) -> int:
    """An estimate: the larger of words x 1.3 and characters / 3.5."""
    return max(int(len(text.split()) * 1.3), int(len(text) / 3.5))


def _terms(text: str) -> set[str]:
    return {word for word in _WORD.findall(text.lower()) if word not in _STOP}


def content_terms(text: str) -> set[str]:
    """The words of ``text`` that say something."""
    return _terms(text)


def units(text: str) -> list[str]:
    """Sentences, with an equation or code block held inside the sentence around it."""
    atoms: list[str] = []

    def hold(found: re.Match[str]) -> str:
        atoms.append(found.group(0))
        return f"\x00{len(atoms) - 1}\x00"

    held = _ATOM.sub(hold, text)
    parts = [part.strip() for part in _SENTENCE_END.split(held) if part.strip()]

    def put_back(part: str) -> str:
        return re.sub(r"\x00(\d+)\x00", lambda m: atoms[int(m.group(1))], part)

    return [put_back(part) for part in parts]


def compress(
    query: str, passages: Sequence[Any], *, budget_tokens: int, protect: Sequence[str] = ()
) -> list[Any]:
    """The passages cut to the budget: best sentences first, kept in their own order."""
    wanted = _terms(query)
    candidates: list[tuple[float, int, int, str]] = []
    kept: dict[int, set[int]] = {}
    split = [units(passage.text) for passage in passages]
    spent = 0
    for rank, parts in enumerate(split):
        for position, part in enumerate(parts):
            if any(mark in part for mark in protect):
                kept.setdefault(rank, set()).add(position)
                spent += tokens(part)
                continue
            overlap = len(wanted & _terms(part))
            lead = 0.25 if position == 0 and overlap else 0.0  # a tie-break, never a reason
            value = (overlap + lead) / (1 + rank * 0.5)
            candidates.append((value, rank, position, part))
    for value, rank, position, part in sorted(candidates, key=lambda c: (-c[0], c[1], c[2])):
        cost = tokens(part) + _JOIN_TOKENS
        if value <= 0 or spent + cost > budget_tokens:
            continue
        kept.setdefault(rank, set()).add(position)
        spent += cost
    result = []
    for rank, passage in enumerate(passages):
        chosen = sorted(kept.get(rank, ()))
        if not chosen:
            continue
        pieces = [split[rank][chosen[0]]]
        for before, after in zip(chosen, chosen[1:], strict=False):
            pieces.append(" " if after == before + 1 else ELISION)
            pieces.append(split[rank][after])
        result.append(replace(passage, text="".join(pieces)))
    return result


def small_to_big(store: Any, passages: Sequence[Any], *, budget_tokens: int) -> list[Any]:
    """Each passage, then what is linked to it (a proof, a solution) while the budget allows."""
    grown = list(passages)
    spent = sum(tokens(passage.text) for passage in passages)
    have = {passage.chunk_no for passage in passages}
    for passage in passages:
        row = store.conn.execute(
            "SELECT chunk_no, text, header, type, page_from, source_id, sensitivity, may_leave "
            "FROM kb_chunks WHERE pair_of = ? "
            "UNION SELECT c.chunk_no, c.text, c.header, c.type, c.page_from, c.source_id, "
            "c.sensitivity, c.may_leave FROM kb_chunks c "
            "JOIN kb_chunks o ON o.pair_of = c.chunk_no WHERE o.chunk_no = ? LIMIT 1",
            (passage.chunk_no, passage.chunk_no),
        ).fetchone()
        if row is None or row["chunk_no"] in have or spent + tokens(row["text"]) > budget_tokens:
            continue
        spent += tokens(row["text"])
        have.add(row["chunk_no"])
        grown.append(replace(passage, chunk_no=row["chunk_no"], header=row["header"],
                             text=row["text"], type=row["type"], page=row["page_from"],
                             sensitivity=row["sensitivity"], may_leave=bool(row["may_leave"]),
                             ways=("linked",)))  # fmt: skip
    return grown
