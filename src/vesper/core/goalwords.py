"""What a request asks for beyond the capability that ran it (roadmap W01): rules, no model.

W00's trials found requests reported done when the words asked for more than the capability
gives: "summarize the recent research ... and suggest one experiment" ran a search; "train ...
on Kaggle and tell me whether it beats the baseline" started the run. Neither a search nor a run
writes a summary, an assessment or a suggestion, so the goal of such a request is at most partly
met, and it is said so (``core/goals.py``).

An **ask** is a clause of its own: it opens the request, or follows a sentence's end, a
semicolon, a comma or "and"/"then". The same words inside a topic are not one ("papers that
propose ...", "papers comparing ...", "the summary sheet", "lo-fi beats"). Three kinds:

- **summary**: summarize, sum up, give a summary or overview or the gist, and "what does the
  research say";
- **assessment**: "tell me / let me know whether or if" with a judgement in it (beats, better or
  worse, improves on, worth it, makes sense, a good fit, fits our ...). Whether a build passed, a
  run finished or a model fits on a card is a question tools answer themselves, so it is not one;
- **suggestion**: suggest, recommend, propose; or "with / give / and" a next step, an experiment
  to try, a recommendation.

Only a capability that writes (a MODEL, or a COMPOSITE with a MODEL step) can give these; for
the others an ask is a requirement nothing meets. An ask holds its kind and a fixed label, never
the person's words.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from vesper.core.parameters import courteous

LABELS = {
    "summary": "the summary you asked for",
    "assessment": "the assessment you asked for",
    "suggestion": "the suggestion you asked for",
}

# Where a clause of its own begins: the request's start, a sentence's end, a semicolon, a comma,
# "and", "then" (with "please"/"also" allowed after).
_OPENS = (
    r"(?:^|[.;?!]\s+|,\s*(?:and\s+)?(?:then\s+)?|\s+and\s+(?:then\s+)?|\s+then\s+)"
    r"(?:please\s+)?(?:also\s+)?"
)
# Each pattern marks the ask's own words as ``ask``: what a capability's trigger may have taken.
_SUMMARY = re.compile(
    _OPENS + r"(?P<ask>summari[sz]e|sum\s+up|give\s+(?:me\s+|us\s+)?(?:a\s+(?:short\s+"
    r"|brief\s+|quick\s+)?(?:summary|overview|rundown)|an\s+overview|the\s+gist))\b",
    re.IGNORECASE,
)
_RESEARCH_SAYS = re.compile(
    r"\b(?P<ask>what\s+(?:does|do)\s+(?:the\s+)?(?:recent\s+|latest\s+|current\s+|new\s+)?"
    r"(?:research|literature|work|papers?|evidence|studies)\s+(?:\w+\s+){0,2}?say)\b",
    re.IGNORECASE,
)
_SUGGEST = re.compile(_OPENS + r"(?P<ask>suggest|recommend|propose)\b", re.IGNORECASE)
_NEXT_STEP = re.compile(
    r"\b(?P<ask>(?:give(?:\s+me|\s+us)?|with|and|plus|include)\s+(?:\w+\s+){0,3}?(?:a|one|an)"
    r"\s+(?:next\s+step|experiment\s+to\s+(?:try|run)|recommendation|suggestion)s?)\b",
    re.IGNORECASE,
)
_ASSESS = re.compile(
    _OPENS + r"(?P<ask>(?:tell\s+(?:me|us)|let\s+(?:me|us)\s+know)\s+(?:whether|if))\b"
    r"(?P<rest>[^.;?!]{0,120})",
    re.IGNORECASE,
)
# A judgement, not a fact a tool reads: "fits our service" is one; "fits on my card" and "fits
# my 4GB card" are the memory estimator's.
_JUDGED = re.compile(
    r"\b(?:beats?|outperforms?|(?:is|are|does|do|did|was|were)\s+(?:any\s+)?(?:better|worse)"
    r"|improves?\s+on|worth\s+(?:it|trying|using|moving|the|a)|makes?\s+sense"
    r"|a\s+good\s+(?:idea|fit|choice)"
    r"|fits?\s+(?:our|my|the|this)\s+(?!\d|gpu|card|laptop|machine|memory|ram|vram|disk|drive)"
    r"\w+)",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class Ask:
    kind: str  # "summary" | "assessment" | "suggestion"
    label: str  # what the person reads; fixed, never their words


def asks(text: str) -> tuple[Ask, ...]:
    """The asks in ``text``, each kind once, in the order said."""
    return _once(kind for _, _, kind in _found(courteous(text or "")))


def unmet(text: str, spec: Any, *, writes: bool) -> tuple[Ask, ...]:
    """The asks in ``text`` that ``spec`` does not give.

    A capability that writes gives them all. Otherwise it gives an ask only where its own spec
    says so: one of its examples makes that kind of ask (``browser.summarize``: "summarize the
    page"), or its own trigger took the ask's words (``factory.proposals``: "propose a tool").
    """
    if writes:
        return ()
    words = courteous(text or "")
    own = {ask.kind for example in spec.intent.examples for ask in asks(example)}
    taken = [
        match.span()
        for trigger in spec.intent.triggers
        for match in re.finditer(trigger.regex, words)
    ]
    return _once(
        kind
        for start, end, kind in _found(words)
        if kind not in own and not any(s < end and start < e for s, e in taken)
    )


def _found(words: str) -> list[tuple[int, int, str]]:
    """Every ask in ``words``: where its own words are, and its kind, in the order said."""
    found = [
        (*match.span("ask"), kind)
        for kind, pattern in (
            ("summary", _SUMMARY),
            ("summary", _RESEARCH_SAYS),
            ("suggestion", _SUGGEST),
            ("suggestion", _NEXT_STEP),
        )
        for match in pattern.finditer(words)
    ]
    found.extend(
        (*match.span("ask"), "assessment")
        for match in _ASSESS.finditer(words)
        if _JUDGED.search(match["rest"])
    )
    return sorted(found)


def _once(kinds: Iterable[str]) -> tuple[Ask, ...]:
    return tuple(Ask(kind, LABELS[kind]) for kind in dict.fromkeys(kinds))
