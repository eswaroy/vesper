"""The research radar's words, by rule (2026-10-17, feature 2 of documents/engineer-features.md).

**Following** is said in so many words, always with a word that says papers or research, or, for a
repository written as owner/name, releases: "follow papers on speculative decoding", "track new
research about KV cache compression", "keep me posted on papers about RAG", "follow diffusion
research", "add mixture of experts to my research topics", "watch releases of vllm-project/vllm",
"follow huggingface/transformers releases", "tell me when ggml-org/llama.cpp has a new release".
"follow the instructions", "follow up on my email", "stop following me" and "watch this video"
are none of these. **Stopping** mirrors it ("stop following papers on ...", "unfollow ...
research", "remove ... from my research topics", "stop watching releases of owner/name").

**The digest** is asked for the owner's own topics or repositories ("what's new in my research
areas", "any new papers on my topics", "research digest", "anything new from the repos I watch"),
and **the list** for what is followed ("what research topics do I follow", "what's on my research
radar"). A topic named in the request ("the latest papers on X") is arxiv.search's, newest first
when the words ask for recent work (``newest``).
"""

import re

MAX_TOPIC_CHARS = 80
MAX_TOPIC_WORDS = 10

_REPO = r"(?P<repo>[A-Za-z0-9][\w.-]{0,38}/[A-Za-z0-9][\w.-]{0,99})"
_PAPERS = r"(?:papers?|preprints?|research|publications?|articles?)"
_ON = r"(?:on|about|in|regarding|related\s+to|around|into)"
_FOLLOW = (r"(?:follow|track|watch|monitor|keep\s+(?:me\s+)?(?:posted|updated)\s+(?:on|about)"
           r"|keep\s+(?:an\s+)?eye\s+on|subscribe\s+(?:me\s+)?to)")  # fmt: skip
_STOP = r"(?:(?:stop|quit)\s+(?:following|tracking|watching|monitoring)|unfollow|untrack|unwatch)"
_NEWISH = r"(?:(?:the\s+)?(?:new|latest|recent|newest)\s+)?"
_END = r"\s*[.!?]*\s*$"
_LIST = (r"(?:research\s+(?:topics|interests|radar|list)|radar|followed\s+topics"
         r"|watched\s+(?:repos|repositories))")  # fmt: skip

_FOLLOW_TOPIC = (
    re.compile(
        rf"^\s*{_FOLLOW}\s+{_NEWISH}(?:research\s+)?{_PAPERS}\s+{_ON}\s+(?P<topic>.+?){_END}",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        rf"^\s*{_FOLLOW}\s+{_NEWISH}(?P<topic>.+?)\s+(?:research|papers|preprints){_END}",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        rf"^\s*(?:add|put)\s+(?P<topic>.+?)\s+(?:to|on|in|into)\s+(?:my\s+)?{_LIST}{_END}",
        re.IGNORECASE,
    ),  # fmt: skip
)
_FOLLOW_REPO = (
    re.compile(
        rf"^\s*{_FOLLOW}\s+(?:the\s+)?(?:new\s+)?releases?\s+(?:of|from|for|in)\s+{_REPO}"
        rf"{_END}",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(rf"^\s*{_FOLLOW}\s+{_REPO}(?:'s)?\s+(?:new\s+)?releases?{_END}", re.IGNORECASE),
    re.compile(
        rf"^\s*(?:tell|let)\s+me\s+(?:know\s+)?when\s+{_REPO}\s+(?:has\s+a\s+new\s+release"
        r"|(?:makes|publishes|ships|cuts)\s+a\s+(?:new\s+)?release"
        rf"|releases\s+(?:a\s+)?new\s+version|releases){_END}",
        re.IGNORECASE,
    ),  # fmt: skip
)
_UNFOLLOW_TOPIC = (
    re.compile(
        rf"^\s*{_STOP}\s+{_NEWISH}(?:research\s+)?{_PAPERS}\s+{_ON}\s+(?P<topic>.+?){_END}",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        rf"^\s*{_STOP}\s+{_NEWISH}(?P<topic>.+?)\s+(?:research|papers|preprints){_END}",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        rf"^\s*(?:remove|drop|delete|take)\s+(?P<topic>.+?)\s+(?:off|from)\s+(?:of\s+)?"
        rf"(?:my\s+)?{_LIST}{_END}",
        re.IGNORECASE,
    ),  # fmt: skip
)
_UNFOLLOW_REPO = (
    re.compile(
        rf"^\s*{_STOP}\s+(?:the\s+)?(?:new\s+)?releases?\s+(?:of|from|for|in)\s+{_REPO}"
        rf"{_END}",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(rf"^\s*{_STOP}\s+{_REPO}(?:'s)?\s+(?:new\s+)?releases?{_END}", re.IGNORECASE),
    re.compile(
        rf"^\s*(?:remove|drop|delete)\s+{_REPO}\s+from\s+(?:my\s+)?{_LIST}{_END}", re.IGNORECASE
    ),  # fmt: skip
)

_OWN = (r"my\s+(?:research(?:\s+(?:topics|areas|interests|field|radar))?|topics|field|radar"
        r"|(?:watched\s+)?(?:repos|repositories|libraries))"
        r"|the\s+(?:topics|repos|repositories|libraries|projects)\s+i\s+"
        r"(?:follow|watch|track)")  # fmt: skip
_DIGEST = (
    # Never "briefing": briefing.give's word (the morning briefing gives the radar's count)
    re.compile(
        r"\b(?:research|papers?|arxiv|preprints?)\s+(?:digest|round-?up|update|updates"
        r"|news)\b",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(r"^\s*(?:my\s+)?research\s+radar\s*[.!?]*\s*$", re.IGNORECASE),
    re.compile(
        rf"\bwhat(?:'s|\s+is|s)\s+new\s+(?:in|on|with|for|from|across)\s+(?:{_OWN})\b",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        rf"\b(?:any(?:thing)?|what|new|latest|recent)\s+(?:new\s+|recent\s+|latest\s+)?"
        rf"(?:papers?|preprints?|research|releases?)\s+(?:on|in|about|for|from|across|of)"
        rf"\s+(?:{_OWN})\b",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        rf"\b(?:any(?:thing)?|what(?:'s|\s+is)?)\s+new\s+(?:on|in|from|with|for|across)\s+"
        rf"(?:{_OWN})\b",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        r"\banything\s+new\s+(?:on|in|from|with)\s+(?:my\s+)?(?:research|radar)\b", re.IGNORECASE
    ),  # fmt: skip
    re.compile(r"\bcatch\s+me\s+up\s+on\s+(?:my\s+)?research\b", re.IGNORECASE),
)
_TOPICS = (
    re.compile(
        r"\b(?:what|which)\s+(?:research\s+)?(?:topics|papers|subjects|repos|repositories"
        r"|libraries|releases)\s+(?:am\s+i|do\s+i)\s+(?:following|follow|watching|watch"
        r"|tracking|track)\b",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        rf"\b(?:show|list|tell\s+me|what\s+are|what's\s+on|what\s+is\s+on)\s+(?:me\s+)?"
        rf"(?:all\s+)?my\s+{_LIST}\b",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        r"\bwhat\s+(?:am\s+i|do\s+i)\s+(?:following|follow|tracking|track)\s+(?:on|for)\s+"
        r"(?:arxiv|research|the\s+radar|my\s+radar)\b",
        re.IGNORECASE,
    ),  # fmt: skip
)
_NEWEST = re.compile(
    r"\b(?:latest|newest|most\s+recent|recent(?:ly)?|this\s+(?:week|month)|today|lately"
    r"|just\s+(?:out|published|released)|new\s+(?:papers?|preprints?|research|work|articles?))\b",
    re.IGNORECASE,
)
_TRAILING = re.compile(r"\s+(?:please|for\s+me|thanks?|thank\s+you|on\s+arxiv|from\s+arxiv"
                       r"|for\s+now)\s*$", re.IGNORECASE)  # fmt: skip
_LEADING = re.compile(r"^(?:the|a|an|some|any|all)\s+", re.IGNORECASE)
_NOT_A_TOPIC = frozenset({
    "me", "it", "this", "that", "them", "him", "her", "you", "us", "everything", "all", "anything",
    "something", "stuff", "things", "everyone", "anyone",
})  # fmt: skip


def _topic(raw: str) -> str | None:
    topic = " ".join(raw.split()).strip(" .,;:!?\"'")
    for _ in range(2):
        topic = _TRAILING.sub("", topic).strip(" .,;:!?\"'")
    topic = _LEADING.sub("", topic)
    if not topic or topic.casefold() in _NOT_A_TOPIC or re.fullmatch(_REPO, topic):
        return None
    if len(topic) > MAX_TOPIC_CHARS or len(topic.split()) > MAX_TOPIC_WORDS:
        return None
    return topic


def _first(patterns, text: str) -> str | None:
    for pattern in patterns:
        found = pattern.match(text)
        if found is not None:
            if "repo" in found.groupdict() and found.group("repo"):
                return found.group("repo")
            topic = _topic(found.group("topic"))
            if topic is not None:
                return topic
    return None


def follow(text: str) -> str | None:
    """What to follow: a topic's words, or a repository as owner/name; None when the words do
    not ask to follow papers, research or releases."""
    return _first(_FOLLOW_REPO, text) or _first(_FOLLOW_TOPIC, text)


def unfollow(text: str) -> str | None:
    """What to stop following, as ``follow`` reads it."""
    return _first(_UNFOLLOW_REPO, text) or _first(_UNFOLLOW_TOPIC, text)


def _span(patterns, text: str) -> str | None:
    for pattern in patterns:
        found = pattern.search(text)
        if found is not None:
            return found.group(0).strip()
    return None


def digest_asked(text: str) -> str | None:
    """The words that ask for the digest of what is followed, or None."""
    if follow(text) or unfollow(text):
        return None
    return _span(_DIGEST, text)


def topics_asked(text: str) -> str | None:
    """The words that ask what is followed, or None."""
    return _span(_TOPICS, text)


def newest(text: str) -> str | None:
    """ "newest" when a search asks for recent work ("the latest papers on X"), else None."""
    return "newest" if _NEWEST.search(text) else None
