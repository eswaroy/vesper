"""Reading a request for a research brief, by rules (W10, documents/research-briefs.md).

``asked(text)`` is a ``Brief`` or None. A brief is asked for in one of two ways:

- **by name**: a writing or finding verb and "brief", "literature review", "research review" or
  "state of the art" on a topic ("write a source-backed brief on speculative decoding",
  "give me a literature review of retrieval augmented generation");
- **by what it does**: research words ("work", "research", "papers", "literature", "studies",
  "findings") on a topic, *and* a comparison with the owner's own approach or project, or an
  experiment or next step to identify ("find strong recent work on KV-cache compression,
  compare it with my approach, and identify one experiment worth trying").

Never a brief: "find papers on X" alone (``arxiv.search``), "what's new in my field"
(``research.digest``), a paper named by its id (``notes.compose``), a how-to, or a brief about
something that is not research ("a brief for the meeting"). The topic is the words after
"on/about/into/of/regarding" up to the next clause; the recency words set the window a source
must be inside to count as recent (``window_days``: 0 is no window). The project is named in the
words ("for the atlas project") or, when the words compare with "my approach/project/work", the
active one at run time.
"""

import re
from dataclasses import dataclass
from typing import Any

_VERB = (
    r"(?:write|make|prepare|draft|create|produce|put\s+together|give\s+me|get\s+me|i\s+need|"
    r"i\s+want|do|find|research|survey|review|look\s+(?:into|for)|search\s+for|dig\s+into|"
    r"summari[sz]e|what\s+does|what\s+do|tell\s+me\s+what)"
)
_NAMED = re.compile(
    r"\b(?:(?:source[- ]backed|evidence[- ]based|evidence[- ]backed|cited|research|"
    r"literature|technical|short|quick)\s+)*(?:brief|briefing|literature\s+review|"
    r"research\s+review|review\s+of\s+(?:the\s+)?(?:literature|research)|"
    r"state[- ]of[- ]the[- ]art\s+(?:review|survey)|survey\s+of\s+(?:the\s+)?"
    r"(?:literature|research|recent\s+work))\b",
    re.IGNORECASE,
)
# "brief" or "briefing" with no word that makes it research: a brief only when the request also
# says research words ("papers", "work", "findings", ...).
_BARE = re.compile(r"(?:short\s+|quick\s+)*(?:brief|briefing)", re.IGNORECASE)
_RESEARCH = re.compile(
    r"\b(?:work|research|papers?|literature|studies|study|findings|evidence|publications?|"
    r"approaches|methods|results)\b",
    re.IGNORECASE,
)
_MINE = re.compile(
    r"\b(?:compare\w*|comparison|relate\w*|how\s+(?:does|do|would)\s+(?:it|they|this|that|these)"
    r"\s+(?:compare|fit|apply)|against|versus|vs\.?|fit\w*|apply\w*\s+to)\b[^.?!]{0,60}?"
    r"\b(?:my|our|the\s+[\w-]+\s+project'?s?|this\s+project'?s?)\s*(?:own\s+)?"
    r"(?:approach|project|setup|set-up|system|design|plan|method|work|pipeline|service|model|"
    r"implementation|constraints|decisions|stack)?\b",
    re.IGNORECASE,
)
_NEXT = re.compile(
    r"\b(?:identify|suggest|propose|recommend|pick|choose|design|find|give\s+me|what(?:'s|\s+is))"
    r"\s+(?:me\s+)?(?:one|an?|the|a\s+single|the\s+next|some|two|three)?\s*(?:good\s+|concrete\s+|"
    r"measurable\s+|practical\s+|small\s+|cheap\s+)*(?:next\s+)?(?:experiments?|tests?|"
    r"next\s+steps?|decisions?|ablations?)\b|\b(?:next\s+experiment|experiment\s+worth\s+trying|"
    r"worth\s+trying|what\s+(?:should|could)\s+(?:i|we)\s+try|what\s+(?:experiments?|tests?|"
    r"next\s+steps?)\s+(?:should|could|would|to|might)|try\s+next)\b",
    re.IGNORECASE,
)
_NOT_RESEARCH = re.compile(
    r"\b(?:meeting|standup|stand-up|interview|call|trip|travel|party|client|customer|team|"
    r"weekly|daily|brief\s+me|briefing\s+me|morning)\b",
    re.IGNORECASE,
)
_HOW_TO = re.compile(r"^\s*(?:how\s+(?:do|can|should)\s+i|how\s+to|what\s+is\s+an?\s+"
                     r"(?:brief|literature\s+review))\b", re.I)  # fmt: skip
_PAPER_ID = re.compile(r"\b\d{4}\.\d{4,5}(?:v\d+)?\b|arxiv\.org/(?:abs|pdf)/", re.I)
_TOPIC = re.compile(
    r"\b(?:on|about|into|of|regarding|concerning|around|for)\s+(?P<topic>.+)", re.IGNORECASE
)
_TOPIC_END = re.compile(
    r"\s*(?:[,;:.?!]|\s+(?:and|then|to)\s+(?:compare|contrast|relate|identify|suggest|propose|"
    r"recommend|tell|write|see|check|find|pick|design|give|list|explain|say|how|what|which|"
    r"whether)\b|\s+(?:compared|in\s+comparison|versus|vs\.?|against)\b|\s+(?:for|in|with|to)\s+"
    r"(?:my|our|this|the\s+[\w-]+\s+project)\b|\s+with\s+(?:dates|sources|citations|links|"
    r"limitations)\b|\s+(?:from|since|in)\s+the\s+(?:last|past)\b|\s+(?:this|last|past)\s+"
    r"(?:year|month|years)\b|\s+published\b)",
    re.IGNORECASE,
)
_LEADING = re.compile(
    r"^(?:(?:the|a|an|some|strong|good|recent|latest|new|newest|current|state[- ]of[- ]the[- ]art"
    r"|relevant|important|key|best|high[- ]quality|work|research|papers?|literature|studies|"
    r"findings|evidence|on|about|into|of)\s+)+",
    re.IGNORECASE,
)
_WINDOW = (
    (re.compile(r"\b(?:last|past)\s+(\d{1,2})\s+years?\b", re.I), lambda m: 365 * int(m.group(1))),
    (re.compile(r"\b(?:last|past)\s+(\d{1,2})\s+months?\b", re.I), lambda m: 31 * int(m.group(1))),
    (re.compile(r"\b(?:this|past|last)\s+year\b|\blatest\b|\bnewest\b|\bmost\s+recent\b", re.I),
     lambda m: 365),
    (re.compile(r"\b(?:recent|recently|new|current|currently|state[- ]of[- ]the[- ]art|sota)\b",
                re.I), lambda m: 730),
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class Brief:
    topic: str  # the words searched for: nothing else of the request ever leaves for a search
    window_days: int  # a source older than this is stale; 0 is no window
    project: str  # a project named in the words; "" is the active one, when compared
    compare: bool  # the words compare with the owner's own approach or project
    experiment: bool  # the words ask for an experiment or a next step

    def params(self) -> dict[str, Any]:
        return {"topic": self.topic, "window_days": self.window_days, "project": self.project,
                "compare": self.compare}  # fmt: skip


_WHETHER = re.compile(
    r"\bwhether\s+(?P<topic>.+?)\s+(?:fits?|suits?|works?|helps?|applies|would\s+help|"
    r"could\s+help|is\s+worth|improves?|beats?|scales?)\b",
    re.IGNORECASE,
)
# "brief" as an adjective ("a brief summary"), or a topic that is the person's own day, mail or
# project: never a research brief.
_ADJECTIVE = re.compile(r"\bbrief\s+(?:summary|description|note|overview|reply|answer|message|"
                        r"explanation|intro\w*|look|chat|word|pause|moment)\b", re.I)  # fmt: skip
_OWN_TOPIC = re.compile(r"^(?:my|our|your|this|that|these|those|today|tonight|tomorrow|it)\b|"
                        r"\bproject\b", re.I)  # fmt: skip


def _topic(text: str) -> str:
    whether = _WHETHER.search(text)
    if whether is not None:
        return _LEADING.sub("", " ".join(whether.group("topic").split())).strip(" \"'“”")
    named = _NAMED.search(text)
    research = _RESEARCH.search(text)
    anchor = named.end() if named else research.start() if research else 0
    found = _TOPIC.search(text, anchor)
    if found is None:
        return ""
    topic = _TOPIC_END.split(found.group("topic"), maxsplit=1)[0]
    topic = _LEADING.sub("", " ".join(topic.split())).strip(" \"'“”")
    words = topic.split()
    if not 1 <= len(words) <= 12 or _NOT_RESEARCH.search(topic) or _OWN_TOPIC.search(topic):
        return ""
    return topic


def asked(text: str) -> Brief | None:
    from vesper.core.projectwords import project_ref

    words = " ".join(str(text or "").split())
    if not words or len(words) > 400 or "\n" in str(text).strip():
        return None
    if _HOW_TO.search(words) or _PAPER_ID.search(words) or _ADJECTIVE.search(words):
        return None
    if re.search(r"\bbrief(?:ing)?\s+(?:me|us)\b", words, re.I):  # the morning briefing's words
        return None
    named = _NAMED.search(words)
    compare = bool(_MINE.search(words) or _WHETHER.search(words))
    experiment = bool(_NEXT.search(words))
    research = bool(_RESEARCH.search(words))
    if named is not None and _BARE.fullmatch(named.group(0)) and not research:
        named = None  # "a briefing on the french revolution": a text, not a research brief
    if named is None and not (research and (compare or experiment)):
        return None
    if named is not None and _NOT_RESEARCH.search(words[: named.start()] + words[named.end():]) \
            and not research:  # fmt: skip
        return None
    if not re.search(rf"^\s*(?:please\s+)?(?:can\s+you\s+|could\s+you\s+)?{_VERB}\b", words, re.I) \
            and named is None:  # fmt: skip
        return None
    topic = _topic(words)
    if not topic:
        return None
    window = next((rule(m) for pattern, rule in _WINDOW if (m := pattern.search(words))), 0)
    project = project_ref(words) or ""
    if project and project.casefold() in topic.casefold():
        project = ""  # "a brief on the atlas project": the project is the topic, not a comparison
    return Brief(topic, window, project, compare or bool(project), experiment)


def brief_asked(text: str) -> str | None:
    """For ``intent.needs``: the topic when a brief is asked for, else None."""
    found = asked(text)
    return found.topic if found else None
