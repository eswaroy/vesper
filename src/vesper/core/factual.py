"""Answering a factual question from the trusted sources, with citations (2026-10-24; the owner's
request that vesper take accurate information from the best websites of each field;
documents/trusted-sources.md).

When the router has chosen a model answer and the owner's files did not answer it
(``core/grounded.py`` first), **the necessity gate** (``needed``, rules over the words) decides
whether this is a self-contained question of fact that a reference can settle: who, what, when,
where, which, how many... and not about the person, not advice, not a how-to, not code, not
arithmetic, not something that changes by the day, not a follow-up leaning on the answer before.
Then the sources the words' fields name (``core/sources.fields_asked``; Wikipedia always) are
asked at once (``tools/reference.gather``), and whatever arrives within ``WITHIN_S`` is given to
one **verified** model call as numbered excerpts. The answer must cite only excerpts it was
given (``[n]``); when they do not hold the answer it says so and answers from what the model
knows, citing nothing. It is shown with the sources it cited.

**What leaves.** The topic words go to the sources (only a request the egress gate rates NORMAL,
and never offline); the excerpts, public text, go to the model the ladder picks, after the gate
has rated each one (an excerpt above NORMAL is left out, as notes.compose leaves out an author's
email). Nothing personal is ever looked up: such a question is HIGH and never reaches here.

**Not on the always-run path** (invariant 5): only on the model route, after routing; the gate is
rules (well under a millisecond); the sources run in parallel threads under one deadline.
"""

import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

# ref-2 (2026-10-24, after the first live measurement): ref-1 told the model to use the excerpts
# "wherever they bear on the question"; on the slice it then answered 25 of 31 facts against 30
# of 32 without the sources: it said only "the sources do not cover this" four times, and once
# took an excerpt that did not state the answer as if it did ("topaz is one of the hardest").
PROMPT_VERSION = "ref-2"
WITHIN_S = 3.0  # the sources get this long, together; what has arrived is used
MAX_TOKENS = 700
MAX_WORDS = 30
FOOTER = "From trusted sources:"  # core/conversation.SpokenStream stops reading here

_POLITE = (
    r"^\s*(?:(?:hey\s+)?vesper[,\s]+)?(?:please\s+)?"
    r"(?:(?:can|could|would)\s+you\s+(?:tell\s+me\s+)?)?"
)
# "In what year ...", "On which day ...": a question word after a preposition asks as well.
_LEAD = r"(?:(?:in|on|at|by|from|for|to|during|since|until|of)\s+)?"
_ASKS = re.compile(
    _POLITE
    + _LEAD
    + r"(?:who|whom|whose|what|what's|whats|when|where|which|why|is|are|was|were|did|does|do"
    r"|how\s+(?:many|much|old|tall|far|long|big|large|high|deep|fast|heavy|hot|cold|does|do|did"
    r"|is|are|was|were)|tell\s+me\s+about|explain|describe|define)\b",
    re.IGNORECASE,
)
# Not a question a reference settles: the person (or vesper) is its subject, it asks for advice,
# a way to do something, code, arithmetic, today's news, or it leans on what was said before.
_PERSON = re.compile(
    r"\b(?:i|i'm|im|i've|i'd|i'll|me|my|mine|myself|we|us|our|ours|you|your|yours|yourself"
    r"|vesper)\b",
    re.IGNORECASE,
)
_ADVICE = re.compile(
    r"\b(?:should|recommend\w*|suggest\w*|best|better|worse|worst|favou?rite|opinion|think|feel"
    r"|prefer|worth|ideas?|tips?)\b",
    re.IGNORECASE,
)
_HOW_TO = re.compile(r"\bhow\s+(?:to|do\s+i|can\s+i|should|would|could)\b", re.IGNORECASE)
_CODE = re.compile(
    r"`|\b(?:code|function|script|regex|sql|python|javascript|typescript|error|exception"
    r"|traceback|bug|compile|install|pip|npm|git|command|terminal|api\s+key)\b"
    r"|\b\w+\.(?:py|js|ts|json|yaml|yml|md|txt|csv|html|css|java|cpp|rs|go)\b",
    re.IGNORECASE,
)
# A question asks for work, not a fact (an imperative "write ..." already fails the question
# test; "how many planets make up ..." is a fact).
_WRITING = re.compile(
    r"\b(?:translat\w+|summar\w+|rewrite|paraphrase|calculate|compute|solve|convert|brainstorm"
    r"|draft)\b",
    re.IGNORECASE,
)
_ARITHMETIC = re.compile(
    r"\d\s*(?:[-+*/x×÷^]|plus|minus|times|divided\s+by)\s*\d|\d\s*(?:%|percent)\s+of\s+\d"
    r"|\bsquare\s+root\s+of\s+\d",
    re.IGNORECASE,
)
_TODAY = re.compile(
    r"\b(?:today|tonight|tomorrow|yesterday|now|right\s+now|currently|latest|recent|recently"
    r"|news|this\s+(?:week|month|year)|weather|forecast|prices?|stocks?|scores?|live|trending"
    r"|time\s+is\s+it|date\s+is\s+it)\b",
    re.IGNORECASE,
)
_POINTER = re.compile(r"\b(?:he|she|him|her|his|hers|it|its|they|them|their|theirs)\b", re.I)
_BARE_POINTER = re.compile(
    _POLITE
    + r"\w+(?:'s)?\s+(?:is|was|are|were|does|did|do)?\s*(?:this|that|these|those)\s*[?.!]*$",
    re.IGNORECASE,
)
_FRAME = re.compile(
    _POLITE
    + r"(?:tell\s+me\s+about|explain|describe|define|"
    + _LEAD
    + r"(?:who|what|when|where|which|why)(?:\s+(?:year|day|date|century|decade|country|city))?"
    r"(?:'s)?(?:\s+(?:is|was|are|were|did|does|do|has|have|had))?|how\s+(?:many|much|old|tall"
    r"|far|long|big|large|high|deep|fast|heavy|hot|cold|does|do|did|is|are|was|were)|is|are|was"
    r"|were|did|does|do)\s+",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class References:
    """What the front door hands the request path while the owner's switch is on: the wired
    sources not switched off, and how long they get. ``clients`` replaces the network in tests."""

    on: tuple[str, ...]
    within_s: float = WITHIN_S
    clients: dict | None = None
    # W10 (core/freshness.py): the current-evidence sources, by name; None is the real ones
    fresh_sources: dict | None = None


def for_session() -> "References | None":
    """The sources for this request, from the owner's settings; None when grounding is off."""
    from vesper.core import sources

    settings = sources.read_settings()
    if not settings["grounding"]:
        return None
    on = sources.switched_on()
    return References(on) if on else None


@dataclass(frozen=True, slots=True)
class Need:
    """A question the trusted sources can settle: the words to look up, and where."""

    topic: str
    sources: tuple[str, ...]
    reason: str

    def as_trace_detail(self) -> dict[str, Any]:
        return {"use": True, "reason": self.reason, "sources": list(self.sources)}


def topic_of(text: str) -> str:
    """The question's words without the asking frame: what the sources are searched for."""
    words = _FRAME.sub("", " ".join(text.split()), count=1)
    return words.strip(" ?.!,;:\"'“”").strip() or text.strip()


def needed(text: str, *, on: Sequence[str] = ()) -> tuple[Need | None, str]:
    """The necessity gate (rules): a self-contained question of fact, and the sources to ask.
    ``on`` is the wired sources the owner has not switched off. Returns (need, "") or (None,
    why not)."""
    words = " ".join(str(text or "").split())
    count = len(words.split())
    if not words or "\n" in str(text).strip():
        return None, "pasted material, not a question"
    if not 2 <= count <= MAX_WORDS:
        return None, f"{count} words: not a short question"
    if not _ASKS.search(words):
        return None, "not asked as a question of fact"
    # The asking frame may hold "me" or "you" ("can you tell me about X"): the person and the
    # pointers are looked for in what is asked about, the rest in the whole question.
    topic = topic_of(words)
    for pattern, why, where in (
        (_PERSON, "about the person or vesper", topic), (_ADVICE, "asks for advice", words),
        (_HOW_TO, "a how-to", words), (_CODE, "about code or a system", words),
        (_WRITING, "asks for work, not a fact", words), (_ARITHMETIC, "arithmetic", words),
        (_TODAY, "changes by the day", words), (_POINTER, "leans on what was said before", topic),
        (_BARE_POINTER, "leans on what was said before", words),
    ):  # fmt: skip
        if pattern.search(where):
            return None, why
    from vesper.core import sources

    chosen = tuple(name for name in ("wikipedia", *sources.fields_asked(words)) if name in on)
    if not chosen:
        return None, "every trusted source is switched off"
    asked = ", ".join(chosen)
    return Need(topic, chosen, f"a question of fact: {asked}"), ""


# ------------------------------------------------------------------ the sources
def gather(need: Need, *, within_s: float = WITHIN_S, clients: dict | None = None,
           **seams: Any) -> tuple[list[dict], dict[str, dict], float]:  # fmt: skip
    """The excerpts the chosen sources give within ``within_s``, how each went, and the ms."""
    from vesper.capabilities.tools.reference import gather as ask_sources

    started = time.perf_counter()
    excerpts, report = ask_sources(need.topic, need.sources, within_s=within_s, clients=clients,
                                   **seams)  # fmt: skip
    return excerpts, report, (time.perf_counter() - started) * 1000


def admissible(excerpts: Sequence[dict], gate: Any) -> tuple[list[dict], int]:
    """The excerpts the egress gate rates NORMAL (public text can still carry an address)."""
    from vesper.safety.sensitivity import Sensitivity

    kept: list[dict] = []
    for excerpt in excerpts:
        rated = gate.classify(f"{excerpt.get('title', '')}\n{excerpt.get('text', '')}")
        if rated.level is Sensitivity.NORMAL:
            kept.append(excerpt)
    return kept, len(excerpts) - len(kept)


# ------------------------------------------------------------------ the answer
INSTRUCTIONS = (
    "Answer the question of fact correctly, directly and briefly. Numbered excerpts from "
    "trusted reference sources follow; they were found by a search and may be off the point. "
    "When an excerpt itself states the answer, give the answer as it states it (names, dates, "
    "numbers and units exactly) and put that excerpt's number in square brackets after the "
    "sentence, like [1]. Never cite an excerpt that does not state what the sentence says, and "
    "never a number that was not given. When no excerpt states the answer, still answer the "
    "question from what you know, without any citation. Do not describe the excerpts."
)
# A reply that only says the excerpts do not hold the answer, instead of answering (ref-1 did,
# four times in 31): sent back once to be answered.
_NO_ANSWER = re.compile(
    r"\b(?:sources?|excerpts?)\b[^.]{0,40}\b(?:do(?:es)?\s+not|don'?t|doesn'?t|did\s+not|didn'?t)"
    r"\s+(?:cover|contain|mention|say|include|state|address|provide)",
    re.IGNORECASE,
)


def messages(text: str, excerpts: Sequence[dict], *, preamble: str | None = None,
             spoken: str | None = None) -> list[dict[str, str]]:  # fmt: skip
    """Stable instructions first, the question last (the governor's caching order)."""
    system = "\n\n".join(part for part in (preamble, INSTRUCTIONS, spoken) if part)
    numbered = "\n\n".join(
        f'[{n}] {e["name"]}, "{e["title"]}" ({e["url"]}):\n{e["text"]}'
        for n, e in enumerate(excerpts, start=1)
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": f"Excerpts:\n\n{numbered}\n\nQuestion: {text}"},
    ]


def citation_problems(answer: str, given: int) -> list[str]:
    """Why an answer's citations are wrong; empty when every [n] names an excerpt given. An
    answer citing nothing is allowed (the sources did not cover it, and it says so)."""
    cited = [int(n) for n in re.findall(r"\[(\d{1,3})\]", answer)]
    return list(dict.fromkeys(
        f"[{n}] is not one of the {given} excerpt(s) given" for n in cited if not 1 <= n <= given
    ))  # fmt: skip


@dataclass(slots=True)
class FactualAnswer:
    status: str  # answered (cites a source) | uncited | failed | blocked | nothing
    text: str = ""
    given: tuple[dict, ...] = ()
    cited: tuple[int, ...] = ()
    call: Any = None  # core.model_runtime.ModelCall
    duration_ms: float = 0.0
    notes: tuple[str, ...] = field(default_factory=tuple)

    def as_trace_detail(self) -> dict[str, Any]:
        return {"status": self.status, "given": len(self.given), "cited": list(self.cited),
                "sources_cited": sorted({self.given[n - 1]["source"] for n in self.cited
                                         if 0 < n <= len(self.given)})}  # fmt: skip


def answer(text: str, excerpts: Sequence[dict], *, providers: Sequence[Any],
           runtime_for: Callable[[Sequence[Any]], Any], preamble: str | None = None,
           spoken: str | None = None) -> FactualAnswer:  # fmt: skip
    """One verified answer from the excerpts (one repair, then one rung up: the cascade's
    rules). ``runtime_for(ladder)`` builds the model runtime (governor, breaker, egress gate)."""
    started = time.perf_counter()
    given = tuple(excerpts)
    if not given:
        return FactualAnswer("nothing", notes=("no source held anything on it",))

    def check(output: str) -> Any:
        from vesper.core.cascade import Check

        cleaned = output.strip()
        problems = citation_problems(cleaned, len(given))
        if not cleaned:
            problems.append("the answer is empty")
        elif _NO_ANSWER.search(cleaned) and len(cleaned.split()) <= 25:
            problems.append("the question is not answered: answer it from what you know, "
                            "without a citation, when no excerpt states the answer")  # fmt: skip
        if problems:
            return Check(False, "; ".join(problems), repairable=True)
        return Check(True, "every citation names an excerpt given", value=cleaned)

    built = messages(text, given, preamble=preamble, spoken=spoken)
    call = runtime_for(list(providers)).complete(built, check, max_tokens=MAX_TOKENS)
    elapsed = (time.perf_counter() - started) * 1000
    result = call.result
    if result is None:
        return FactualAnswer("failed", given=given, call=call, duration_ms=elapsed,
                             notes=(call.refused or "no model was allowed",))  # fmt: skip
    if not result.succeeded:
        status = "blocked" if result.blocked is not None else "failed"
        return FactualAnswer(status, given=given, call=call, duration_ms=elapsed,
                             notes=(result.error or "",))  # fmt: skip
    value = str(result.value)
    cited = tuple(sorted({int(n) for n in re.findall(r"\[(\d{1,3})\]", value)}))
    return FactualAnswer("answered" if cited else "uncited", value, given, cited, call, elapsed)


def render(found: FactualAnswer) -> str:
    """The answer, then the sources it cited, as the person reads it."""
    if not found.cited:
        return found.text
    lines = [found.text, "", FOOTER]
    for number in found.cited:
        excerpt = found.given[number - 1]
        lines.append(f"  [{number}] {excerpt['name']}: {excerpt['title']} - {excerpt['url']}")
    return "\n".join(lines)


__all__ = ["FOOTER", "PROMPT_VERSION", "FactualAnswer", "Need", "admissible", "answer", "gather",
           "messages", "needed", "render", "topic_of"]  # fmt: skip
