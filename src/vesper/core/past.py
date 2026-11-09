"""Answering about the owner's past conversations (the owner's decision of 2026-10-04).

**When.** Only when the words ask about the past (``asks_about_the_past``, rules): "what did I
ask you about ...", "you told me ...", "our last conversation", "did I ever mention ...". Any
other question is answered as before (the owner's files, a model), so no ordinary question pays
for this search or is answered from an old conversation.

**How.** The question's own vector (stage 6's) searches the conversations index
(``memory/corpus/conversations.py``; hybrid BM25 + dense). When the closest turn is near enough
(``FOUND_DISTANCE``, measured on ``eval/golden/conversations.yaml``), **the local model** reads
the matching turns and answers, citing them, verified (every ``[n]`` must name a turn given);
the turns it cites are listed with their dates. **Nothing leaves this machine**: every chunk is
``local_only`` by column, and only the local rung is ever offered them. When the local model
cannot run, the matching turns are listed without a model. When nothing is near enough, the
answer says so: **a question about the past is never answered by a model's guess about it.**
"""

import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vesper.core.enums import Tier

PROMPT_VERSION = "recall-1"
K = 5
# The closest past turn must be at most this far (cosine distance, bge-small) for the past to
# have an answer (Phase 5 handover 4.17). First fitted at 0.35 on the synthetic slice (16 turns:
# 13/14 found, 0/6 wrongly); on the owner's real index (4,498 turns, 12,666 chunks) that was far
# too loose: 27 of 30 questions about things never discussed came within 0.35 (closest 0.267).
# Measured there, content-free: at 0.25, 39 of 50 real past questions (asked as "what did I ask
# you about <their first six words>") are found and 0 of the 30 never-discussed ones; 0.27 finds
# 43/50 but one never-discussed. On the synthetic slice 0.25 finds 9/14, 0/6. Wrongly finding a
# past that did not happen is the worse error. Re-measure on live rows (decision_detail.past).
FOUND_DISTANCE = 0.25
NOT_FOUND = "I couldn't find that in our past conversations."
MESSAGE_CHARS = 420

# Words that ask about earlier conversations. Each alternative names the past AND talking:
# "did I ask", "you told me", "our last conversation", never a topic word alone.
PAST_CUE = re.compile(
    r"\b(?:did|have|had)\s+(?:i|we)\s+(?:ever\s+|already\s+|once\s+)?"
    r"(?:ask|asked|tell|told|say|said|mention|mentioned|talk|talked|discuss|discussed|chat|"
    r"chatted|bring\s+up|brought\s+up)\b"
    r"|\b(?:i|we)\s+(?:once\s+|already\s+|previously\s+|earlier\s+)?"
    r"(?:asked\s+you|told\s+you|talked\s+about|discussed|chatted\s+about|mentioned\s+to\s+you)\b"
    # "what did you say about ...", "did you recommend ...": refined once after the slice's
    # first run, where requiring "me" after the verb missed 3 of 20 recall questions.
    r"|\b(?:did|have|had)\s+you\s+(?:ever\s+)?(?:tell|told|say|said|suggest|suggested|recommend|"
    r"recommended|explain|explained|mention|mentioned|give|gave)\b"
    r"|\byou\s+(?:once\s+|previously\s+|earlier\s+)?(?:told|said\s+to|suggested\s+to|"
    r"recommended\s+to|explained\s+to|gave)\s+me\b"
    r"|\b(?:our|my|a|the)\s+(?:last|previous|earlier|past|old|other)\s+"
    r"(?:conversations?|chats?|discussions?|sessions?)\b"
    r"|\b(?:past|previous|earlier|old)\s+(?:conversations?|chats?)\b"
    r"|\bremind\s+me\s+what\s+(?:i|you|we)\s+(?:asked|said|told|discussed|decided)\b"
    # 2026-10-09 (deliverable 6): what the owner's own history shows. Of 11 live requests that
    # looked like recall, 9 fired no cue and fell to a generic model answer, 7 of which said it
    # had no memory; 5 of the 9 opened "do you remember". Each line below is one diagnosed shape.
    # "do you remember my name" is a remembered fact's question (memory/facts.py), not a past
    # conversation's: "my"/"me" right after is left to it, unless someone asked or said it.
    r"|\b(?:do|can|could|did)\s+you\s+(?:still\s+)?(?:remember|recall)\b(?!\s+(?:my|me)\b)"
    r"|\b(?:do|can|could|did)\s+you\s+(?:still\s+)?(?:remember|recall)\b.*\b(?:i|we|you)\s+"
    r"(?:asked|said|told|talked|discussed|mentioned|gave|recommended|suggested)\b"
    r"|\bremember\s+(?:when|how)\s+(?:i|we|you)\b"
    r"|\byou\s+(?:once\s+|previously\s+|earlier\s+|already\s+)?(?:mentioned|said|told\s+me|"
    r"suggested|recommended)\s+(?:a|an|the|that|some|something|earlier|before|last|yesterday)\b"
    r"|\b(?:our|that|the)\s+(?:earlier\s+|previous\s+|last\s+|other\s+)?(?:conversation|chat|"
    r"discussion)\s+(?:about|on|regarding)\b"
    r"|\b(?:i|we)\s+(?:once\s+|already\s+|previously\s+|earlier\s+)?(?:asked|spoke)\s+about\b",
    re.IGNORECASE,
)

INSTRUCTIONS = f"""You answer the person's question from excerpts of their own past
conversations: questions they asked before and the answers they were given then.

Rules:
- Use only what the excerpts say. Cite every claim with the excerpt's number in square
  brackets, like [1] or [2][3], right after the sentence it supports. Say when it was (the
  date is in each excerpt's heading).
- If the excerpts do not answer the question, reply with exactly: {NOT_FOUND}
- Never invent what was asked or said. Quote short phrases exactly when the wording matters.
- Be brief: a few sentences, plain text, no headings."""


def asks_about_the_past(text: str) -> bool:
    return PAST_CUE.search(text) is not None


# "What was my first question?", "what did I just ask?", "what have I asked so far?": about
# this conversation itself, answered from its own trace rows by a rule (a peer review of the
# owner's transcript found "what is my first question" answered with the current sentence).
SESSION_CUE = re.compile(
    r"^\s*(?:(?:and|so|okay|ok|vesper),?\s+)*(?:"
    r"what(?:'s|\s+is|\s+was)\s+(?:my|the)\s+(?P<which>first|last|previous|earlier|latest|"
    r"most\s+recent)\s+(?:question|request|message|thing\s+i\s+(?:asked|said)(?:\s+you)?)"
    r"|what\s+did\s+i\s+(?P<just>just|last)\s+(?:ask|say|type)(?:\s+you)?"
    r"|what\s+(?:did|have)\s+i\s+(?:asked?|said|say)(?:\s+you)?\s+(?P<when>before(?:\s+this)?|"
    r"earlier|so\s+far|until\s+now|till\s+now|a\s+(?:minute|moment)\s+ago|just\s+now)"
    r"|(?:repeat|remind\s+me\s+of)\s+my\s+(?P<which2>first|last|previous)\s+"
    r"(?:question|request|message)"
    # 2026-10-09: "do you remember my first question" (the brief's own example), "can you recall
    # what I just asked", "do you remember what I said earlier".
    r"|(?:do|can|could)\s+you\s+(?:still\s+)?(?:remember|recall|tell\s+me)\s+(?:what\s+)?my\s+"
    r"(?P<which3>first|last|previous)\s+(?:question|request|message)(?:\s+was)?"
    r"|(?:do|can|could)\s+you\s+(?:still\s+)?(?:remember|recall)\s+what\s+i\s+(?:"
    r"(?P<just2>just)\s+(?:asked|said|typed)(?:\s+you)?|(?:asked|said)(?:\s+you)?\s+"
    r"(?P<when2>before(?:\s+this)?|earlier|so\s+far|a\s+(?:minute|moment)\s+ago|just\s+now))"
    r")(?:\s+(?:in\s+)?(?:this|our)\s+(?:session|conversation|chat))?\s*[?.!]*\s*$",
    re.IGNORECASE,
)
# A request that asks for something about the past, as opposed to one that only mentions it
# ("forget everything we talked about" is an instruction nothing does, and stays one).
_ASKS = re.compile(
    r"^\s*(?:(?:and|so|okay|ok|vesper),?\s+)*(?:what|which|when|where|who|why|how|did|do|does|"
    r"have|has|had|is|was|were|can|could|remind\s+me|tell\s+me|show\s+me|list|repeat|"
    r"remember\s+(?:when|how)|you\s+(?:once\s+|previously\s+|earlier\s+|already\s+)?"
    r"(?:mentioned|said|told\s+me|suggested|recommended))\b",
    re.IGNORECASE,
)
# "Can you remember our conversations?", "do you have memory?": a question about vesper itself,
# answered truthfully by a rule (2026-10-09). On the generic model path a model had answered
# that it has no memory across sessions, which is not true of vesper: 3 of the owner's live
# requests asked this, and each was told no.
MEMORY_QUESTION = re.compile(
    r"^\s*(?:(?:and|so|okay|ok|vesper|hey),?\s+)*(?:do|can|could|will|does|are)\s+(?:you|vesper)\s+"
    r"(?:(?:have|keep|get)\s+(?:a\s+|any\s+|the\s+)?(?:memory|memories|ability\s+to\s+remember|"
    r"way\s+to\s+remember)(?:\s+of)?|(?:still\s+)?(?:remember|recall|keep|save|store)|"
    r"able\s+to\s+(?:remember|recall))"
    r"(?:\s+(?:our|my|the|any|all|past|previous|earlier|old|other)){0,3}"
    r"(?:\s+(?:conversations?|chats?|questions?|history|sessions?|me|things\s+i\s+(?:say|said|"
    r"ask(?:ed)?)))?(?:\s+(?:across|between)\s+(?:sessions|conversations|chats))?\s*[?.!]*\s*$",
    re.IGNORECASE,
)


def asks_about_memory(text: str) -> bool:
    return MEMORY_QUESTION.match(text) is not None


def memory_answer(indexed: bool, context: Any = None) -> str:
    """The truth about what vesper keeps, for the path this request is on (no model).

    ``context``: the conversation memory's settings (``memory/conversation_memory.Settings``),
    so the answer says what is actually on (2026-10-16)."""
    lines = []
    remembering = context is not None and context.enabled and context.turns > 0
    if remembering:
        earlier = (
            f" and bring back related exchanges from our last {context.sessions} conversations"
            if context.earlier != "off" and context.sessions
            else ""
        )
        lines.append(
            f"Yes. While we talk I keep the last {context.turns} turns of this conversation as "
            f'context{earlier}, so you can just say "why?" or "explain that more simply". '
            'Say "start a new conversation" to begin fresh.'
        )
    if indexed:
        lines.append(("I also keep" if remembering else "Yes. I keep") + " our past "
                     "conversations (and the history you imported) searchable on this machine; "
                     "they are never sent to any service. Ask \"what did I ask you about ...\" "
                     "or \"do you remember when we talked about ...\".")  # fmt: skip
    else:
        lines.append("I can search all our past conversations once they are indexed on this "
                     "machine (`vesper conversations index`); nothing is indexed yet.")  # fmt: skip
    return (
        " ".join(lines) + ' "What was my first question?" reads this conversation, and '
        '"remember that ..." keeps a fact I use in later answers.'
    )


def asks_about_this_session(text: str) -> bool:
    return SESSION_CUE.match(text) is not None


def recall_request(text: str) -> bool:
    """The words ask about our past conversations or this one: answered from them by the rules
    here, never routed to a capability's clarification, the wish list or a model's reading."""
    from vesper.memory.conversation_memory import starts_new_conversation
    from vesper.memory.digests import asks_where_we_were
    from vesper.memory.facts import RECALL as LIST_OF_FACTS

    if asks_about_this_session(text) or asks_about_memory(text) or asks_where_we_were(text):
        return True
    from vesper.core.interests import asks as asks_interests

    if asks_interests(text):
        return True
    if starts_new_conversation(text):  # "start a new conversation": a rule (2026-10-16)
        return True
    if LIST_OF_FACTS.match(text):  # "what do you remember": the facts' own list, as before
        return False
    return asks_about_the_past(text) and _ASKS.match(text) is not None


def session_answer(text: str, turns: Sequence[dict[str, Any]]) -> str:
    """This conversation's own earlier questions, oldest first in ``turns`` (the current one is
    not among them): the one asked about, by a rule, never a model."""
    from datetime import datetime

    match = SESSION_CUE.match(text)
    asked = [t for t in turns if (t.get("raw_text") or "").strip()]
    if not asked:
        return "This is the first thing you've asked me in this conversation."

    def said(turn: dict[str, Any]) -> str:
        words = " ".join(str(turn["raw_text"]).split())
        words = words if len(words) <= 200 else words[:197] + "..."
        return f'"{words}" (at {datetime.fromtimestamp(turn["ts"]):%H:%M})'

    which = ((match.group("which") or match.group("which2") or match.group("which3") or "")
             if match else "").lower()  # fmt: skip
    when = ((match.group("when") or match.group("when2") or "") if match else "").lower()
    if which == "first":
        return f"Your first question in this conversation was {said(asked[0])}."
    if when in {"so far", "until now", "till now"}:
        shown = asked[-10:]
        lines = [f"  {number}. {said(turn)}" for number, turn in enumerate(shown, start=1)]
        more = f" (the last {len(shown)} of {len(asked)})" if len(asked) > len(shown) else ""
        return "In this conversation you asked" + more + ":\n" + "\n".join(lines)
    return f"Your last question was {said(asked[-1])}."


class Conversations:
    """The conversations index as the request path sees it: one store connection, the session's
    embedder. ``open`` returns None when nothing is indexed or the embedder differs."""

    def __init__(self, store: Any, embedder: Any) -> None:
        from vesper.memory.corpus.retrieve import Retriever

        self.store = store
        self.retriever = Retriever(store, embedder)

    @classmethod
    def open(cls, embedder: Any, *, path: Path | None = None, key: Any = None) -> Any:
        from vesper.memory.corpus.conversations import default_path
        from vesper.memory.corpus.store import CorpusError, CorpusStore

        path = path or default_path()
        if not path.is_file():
            return None
        try:
            store = CorpusStore(path, key=key)
        except CorpusError:
            return None
        model, _ = store.embedding_model()
        if model is None or model != getattr(embedder, "model_name", None):
            store.close()
            return None
        return cls(store, embedder)

    def close(self) -> None:
        self.store.close()

    def catch_up(self, trace_conn: Any, gate: Any) -> int:
        """Today's new turns into the index before a past question is searched (a peer review
        found the live session's own turns invisible until the nightly sync). Only turns newer
        than the newest indexed; skipped while another index run holds the index."""
        from vesper.memory.corpus import conversations
        from vesper.memory.corpus.indexer import IndexBusy, index_lock

        try:
            with index_lock(self.store.path):
                report = conversations.sync(
                    self.store, trace_conn, self.retriever.embedder, gate, new_only=True
                )
        except IndexBusy:
            return 0
        return report.added

    def search(self, text: str, vector: Sequence[float] | None = None, k: int = K) -> Any:
        return self.retriever.search(text, k=k, vector=vector)


@dataclass(slots=True)
class PastAnswer:
    status: str  # answered | listed | not_found | not_indexed
    text: str
    retrieval: Any = None
    grounded: Any = None  # core.grounded.GroundedAnswer, when the local model answered
    best: float | None = None
    duration_ms: float = 0.0
    notes: tuple[str, ...] = field(default_factory=tuple)

    def as_trace_detail(self) -> dict[str, Any]:
        """Ids, distances and the outcome; never a word of a past conversation."""
        detail: dict[str, Any] = {
            "status": self.status,
            "best": self.best,
            "found_distance": FOUND_DISTANCE,
            "prompt": PROMPT_VERSION,
        }
        if self.retrieval is not None:
            detail |= self.retrieval.as_trace_detail()
        if self.grounded is not None:
            detail["answer"] = self.grounded.as_trace_detail()
        return detail


def listing(hits: Sequence[Any], limit: int = 3) -> str:
    """The real messages that matched, word for word and cut only at the end: no model involved."""
    from vesper.memory.conversation_memory import cut

    lines = ["From our past conversations:"]
    for number, hit in enumerate(hits[:limit], start=1):
        parts = hit.title.split(" > ")  # conversation > day (where) > how it began
        lines.append(f"  [{number}] {parts[1] if len(parts) > 1 else parts[0]}")
        lines.append(f"      {cut(' '.join(hit.text.split()), MESSAGE_CHARS)}")
    return "\n".join(lines)


@dataclass(frozen=True, slots=True)
class _Searcher:
    """``memory/recall.py``'s view of the conversations: their own search, wider when it asks."""

    conversations: Any

    def search(self, text: str, *, k: int, vector: Sequence[float] | None = None) -> Any:
        return self.conversations.search(text, vector, k=k)


def recall(
    text: str,
    vector: Sequence[float] | None,
    conversations: Any,
    *,
    providers: Sequence[Any],
    runtime_for: Callable[[Sequence[Any]], Any],
    preamble: str | None = None,
    spoken: str | None = None,
    ts_of: Callable[[str], float | None] | None = None,
    now: Any = None,
    digest_of: Callable[[Any], str] | None = None,
) -> PastAnswer:
    """The answer to a question about the past, from the past only. With ``ts_of`` (a turn's time,
    from the trace store) the question's date words become a window, and the newest of several
    near-identical statements comes first (``memory/recall.py``, P6)."""
    from vesper.core import grounded

    started = time.perf_counter()
    if conversations is None:
        return PastAnswer("not_indexed", "I can't search our past conversations yet: "
                          "`vesper conversations index` makes them searchable.")  # fmt: skip
    if ts_of is None:
        retrieval = conversations.search(text, vector)
    else:
        from datetime import datetime

        from vesper.memory import recall as dated

        found_dated = dated.search(_Searcher(conversations), text, now or datetime.now(), ts_of,
                                   vector=vector)  # fmt: skip
        retrieval = found_dated.retrieval
        retrieval.hits[:] = found_dated.hits
    distances = [h.dense_distance for h in retrieval.hits if h.dense_distance is not None]
    best = min(distances, default=None)
    if best is None or best > FOUND_DISTANCE:
        return PastAnswer("not_found", NOT_FOUND, retrieval, best=best,
                          duration_ms=(time.perf_counter() - started) * 1000)  # fmt: skip
    local = [p for p in providers if p.tier is Tier.LOCAL]  # never a hosted rung, by construction
    found = None
    if local:
        grounding = grounded.Grounding(retrieval, True, f"a past turn {best:.3f} away")
        found = grounded.answer(
            text, grounding, providers=local, runtime_for=runtime_for, preamble=preamble,
            spoken=spoken, instructions=INSTRUCTIONS, excerpts_label="Excerpts from our past "
            "conversations", not_found=NOT_FOUND,
        )  # fmt: skip
    elapsed = (time.perf_counter() - started) * 1000
    # The real messages first, then what is built from them (P6): a digest line, the model's note.
    layer = digest_of(retrieval.hits[0]) if digest_of is not None and retrieval.hits else ""
    if found is not None and found.status == "answered":
        if spoken:
            return PastAnswer("answered", found.text, retrieval, found, best, elapsed)
        cited = [hit for hit in found.assembled.used if hit in found.sources]
        shown = listing(cited or found.assembled.used)
        lines = [shown, *([layer] if layer else []), "", f"In short (local model): {found.text}"]
        return PastAnswer("answered", "\n".join(lines), retrieval, found, best, elapsed)
    if found is not None and found.status == "not_found":
        note = "the local model found no answer in them; these were the nearest"
    else:
        note = "answered without a model: these are the turns that matched"
    shown = listing(retrieval.hits) + (f"\n{layer}" if layer else "")
    return PastAnswer("listed", shown, retrieval, found, best, elapsed,
                      notes=(note,) if note else ())  # fmt: skip


__all__ = [
    "NOT_FOUND", "Conversations", "PastAnswer", "asks_about_the_past", "asks_about_this_session",
    "listing", "recall", "recall_request", "session_answer",
]  # fmt: skip
