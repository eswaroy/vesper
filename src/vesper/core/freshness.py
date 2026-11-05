"""Questions whose answer changes, answered only from current evidence (W10,
documents/research-briefs.md).

A stable fact ("when was the Eiffel Tower built") keeps its path: ``core/factual.py``, the
trusted sources. A question whose answer changes ("what's the latest version of numpy", "the
latest research on KV-cache compression", "what is the price of bitcoin", "news about the
Mars sample return") is not answered from what a model learned before its training ended. On
the model route, ``asked`` (rules) names its kind and the window a source must be inside:

| kind     | asked as                                               | window   |
|----------|--------------------------------------------------------|----------|
| news     | news, headlines, today/this week, "what happened"       | 7 days   |
| price    | price, cost now, exchange rate, stock, crypto           | 3 days   |
| result   | who won, the score, election or match results           | 14 days  |
| research | the latest/recent/newest papers, research, findings, SOTA| 365 days |
| release  | the latest/current version, release, model              | 365 days |
| role     | who is the current CEO/president/prime minister/head    | 180 days |

``gather`` asks the web search (Tavily; its news topic and day window for news, prices and
results) and, for research, arXiv newest first, under one deadline; only the topic words leave,
gate-checked at NORMAL. A source counts as current only with its own date inside the window
(``core/evidence.current``): an undated page is never current evidence. With current evidence,
one verified model call answers from the numbered excerpts only (prompt ``fresh-1``), each
sentence citing what supports it (``core/evidence.supports``, rules; a sentence its excerpt does
not support is sent back once, then the answer is refused). Without it, nothing is filled from
older knowledge: a rule says so, names what was tried and why each gave nothing, and lists any
older or undated results with their dates so the owner can look.

Never for the person's own things (they never leave), never offline (said so), never a
follow-up, never cached (time-sensitive words are never cached: ``memory/cache.volatile``).
"""

import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

PROMPT_VERSION = "fresh-1"
WITHIN_S = 6.0
MAX_TOKENS = 600
MAX_WORDS = 40
MAX_EXCERPTS = 6
FOOTER = "Current sources"

_PERSON = re.compile(
    r"\b(?:i|i'm|im|i've|me|my|mine|myself|we|us|our|ours|you|your|yours|vesper)\b", re.I
)
_HOW_TO = re.compile(r"\bhow\s+(?:to|do\s+i|can\s+i|should\s+i)\b", re.I)
_CODE = re.compile(r"`|\b\w+\.(?:py|js|ts|json|yaml|md|txt|csv)\b|\btraceback\b|\berror:", re.I)
_KINDS: tuple[tuple[str, int, re.Pattern[str]], ...] = (
    (
        "price",
        3,
        re.compile(
            r"\b(?:price|prices|cost\s+(?:now|today)|exchange\s+rate|stock\s+price|share\s+price|"
            r"market\s+cap|trading\s+at|worth\s+(?:now|today)|bitcoin|ethereum|crypto\w*)\b",
            re.I,
        ),
    ),
    (
        "result",
        14,
        re.compile(
            r"\b(?:who\s+won|winner\s+of|final\s+score|score\s+of|results?\s+of\s+the\s+(?:match|"
            r"game|election|race|final|vote)|election\s+results?|standings|leaderboard)\b",
            re.I,
        ),
    ),
    (
        "news",
        7,
        re.compile(
            r"\b(?:news|headlines?|breaking|today|tonight|yesterday|this\s+(?:week|morning)|"
            r"what\s+happened|latest\s+on|right\s+now|currently\s+happening)\b",
            re.I,
        ),
    ),
    (
        "research",
        365,
        re.compile(
            r"\b(?:latest|newest|recent|most\s+recent|current|new)\s+(?:\w+\s+){0,2}(?:research|"
            r"papers?|work|findings|results|studies|advances|developments|methods|techniques|"
            r"approaches|models?|benchmarks?)\b|\bstate[- ]of[- ]the[- ]art\b|\bsota\b",
            re.I,
        ),
    ),
    (
        "release",
        365,
        re.compile(
            r"\b(?:latest|newest|current|most\s+recent|new)\s+(?:stable\s+)?(?:version|release|"
            r"update|edition|iteration)\b|\b(?:released|came\s+out|launched)\s+(?:this|last)\s+"
            r"(?:week|month|year)\b|\bwhen\s+(?:is|was)\s+the\s+next\s+release\b",
            re.I,
        ),
    ),
    (
        "role",
        180,
        re.compile(
            r"\b(?:current|present|incumbent|new)\s+(?:ceo|cto|president|prime\s+minister|pm|"
            r"chancellor|governor|mayor|head|leader|chair\w*|director|minister|king|queen)\b|"
            r"\bwho\s+(?:is|runs|leads|heads)\s+\w+\s+(?:now|currently|today)\b",
            re.I,
        ),
    ),
)
_RESEARCHY = re.compile(
    r"\b(?:research|papers?|studies|findings|arxiv|benchmarks?|sota|"
    r"state[- ]of[- ]the[- ]art|methods|techniques|models?)\b",
    re.I,
)
_FRAME = re.compile(
    r"^\s*(?:(?:hey\s+)?vesper[,\s]+)?(?:please\s+)?(?:(?:can|could|would)\s+you\s+)?"
    r"(?:tell\s+me\s+|show\s+me\s+|give\s+me\s+|find\s+|search\s+for\s+|look\s+up\s+)?"
    r"(?:(?:what|who|which|when|where|how)(?:'s|\s+is|\s+are|\s+was|\s+were|\s+did|\s+does)?\s+)?"
    r"(?:the\s+)?",
    re.I,
)
_FILLER = re.compile(
    r"\b(?:latest|newest|most\s+recent|recent|current|currently|right\s+now|now|today|tonight|"
    r"this\s+(?:week|morning|month|year)|news|headlines?|on|about|regarding|for|the|of|in|is|"
    r"are|what|please|any|some|new)\b",
    re.I,
)


@dataclass(frozen=True, slots=True)
class Fresh:
    kind: str
    window_days: int
    topic: str  # the words searched for: nothing else of the request leaves
    research: bool  # arXiv is asked too

    def as_trace_detail(self) -> dict[str, Any]:
        return {"kind": self.kind, "window_days": self.window_days, "research": self.research}


def asked(text: str) -> Fresh | None:
    """A question whose answer changes, its kind and window; None for everything else."""
    words = " ".join(str(text or "").split())
    count = len(words.split())
    if not words or "\n" in str(text).strip() or not 2 <= count <= MAX_WORDS:
        return None
    if _PERSON.search(_FRAME.sub("", words)) or _HOW_TO.search(words) or _CODE.search(words):
        return None
    for kind, window, pattern in _KINDS:
        if pattern.search(words):
            topic = _topic(words)
            if not topic:
                return None
            research = kind == "research" or bool(_RESEARCHY.search(words))
            return Fresh(kind, window, topic, research)
    return None


def _topic(words: str) -> str:
    """The question without its asking frame: what the web is searched for. Empty when only
    recency words are left ("latest news")."""
    topic = re.sub(r"[?!.]+$", "", _FRAME.sub("", words, count=1)).strip()
    return topic if content_words(topic) else ""


def content_words(topic: str) -> str:
    """A topic as a paper search reads it: no recency or research words ("the latest research
    on KV cache compression" -> "KV cache compression")."""
    kept = topic
    kept = re.sub(
        r"\b(?:research|papers?|work|findings|results|studies|advances|developments|methods|"
        r"techniques|approaches|state[- ]of[- ]the[- ]art|sota|version|release|who|won)\b",
        " ",
        kept,
        flags=re.I,
    )
    return " ".join(_FILLER.sub(" ", kept).split())


# ------------------------------------------------------------------ evidence
@dataclass(slots=True)
class Gathered:
    current: list[dict] = field(default_factory=list)  # dated inside the window
    older: list[dict] = field(default_factory=list)  # dated before the window
    undated: list[dict] = field(default_factory=list)
    report: dict[str, str] = field(default_factory=dict)  # source -> ok / why not
    retrieved: str = ""
    duration_ms: float = 0.0

    def as_trace_detail(self) -> dict[str, Any]:
        return {
            "current": len(self.current),
            "older": len(self.older),
            "undated": len(self.undated),
            "report": dict(self.report),
        }


def _web(fresh: Fresh, client: Any = None) -> list[dict]:
    from vesper.capabilities.tools import websearch

    newsy = fresh.kind in ("news", "price", "result")
    found = websearch.web_search(
        fresh.topic,
        max_results=6,
        client=client,
        topic="news" if newsy else "general",
        days=fresh.window_days if newsy else None,
    )
    return [
        {
            "source": "web",
            "title": r["title"],
            "url": r["url"],
            "site": r.get("site", ""),
            "published": r.get("published", ""),
            "text": r.get("detail", ""),
        }
        for r in found["results"]
    ]


def _arxiv(fresh: Fresh, client: Any = None) -> list[dict]:
    from vesper.capabilities.tools import lookup

    found = lookup.arxiv_search(
        content_words(fresh.topic) or fresh.topic,
        max_results=6,
        client=client,
        order="newest",
        pause=lambda s: None,
    )
    return [
        {
            "source": "arxiv",
            "title": r["title"],
            "url": r["url"],
            "site": "arxiv.org",
            "published": r.get("published", ""),
            "text": r.get("summary", ""),
        }
        for r in found["results"]
    ]


SOURCES: dict[str, Callable[..., list[dict]]] = {"web": _web, "arxiv": _arxiv}


def gather(
    fresh: Fresh,
    *,
    today: date | None = None,
    within_s: float = WITHIN_S,
    sources: dict[str, Callable[[Fresh], list[dict]]] | None = None,
) -> Gathered:
    """Ask the sources at once, keep what arrives within ``within_s``, sort it by age."""
    from concurrent.futures import ThreadPoolExecutor, wait

    from vesper.core import evidence

    started = time.perf_counter()
    today = today or datetime.now(UTC).date()
    chosen = dict(sources if sources is not None else SOURCES)
    if not fresh.research:
        chosen.pop("arxiv", None)
    found = Gathered(retrieved=today.isoformat())
    pool = ThreadPoolExecutor(max_workers=max(1, len(chosen)))
    futures = {name: pool.submit(source, fresh) for name, source in chosen.items()}
    wait(futures.values(), timeout=within_s)
    seen: set[str] = set()
    for name, future in futures.items():
        if not future.done():
            found.report[name] = f"no answer within {within_s:g} s"
            continue
        error = future.exception()
        if error is not None:
            found.report[name] = _why(error)
            continue
        items = future.result()
        found.report[name] = "ok" if items else "nothing found"
        for item in items:
            if item["url"] in seen:
                continue
            seen.add(item["url"])
            if evidence.current(item.get("published", ""), fresh.window_days, today):
                found.current.append(item)
            elif evidence.parse_date(item.get("published", "")) is not None:
                found.older.append(item)
            else:
                found.undated.append(item)
    pool.shutdown(wait=False, cancel_futures=True)
    found.current.sort(key=lambda i: i.get("published", ""), reverse=True)
    found.current = found.current[:MAX_EXCERPTS]
    found.duration_ms = (time.perf_counter() - started) * 1000
    return found


def _why(error: BaseException) -> str:
    text = " ".join(str(error).split())
    return (text[:160] or type(error).__name__) if text else type(error).__name__


# ------------------------------------------------------------------ the answer
INSTRUCTIONS = (
    "Answer the question from the numbered excerpts only. They were found by a search today; "
    "each has its own date. The question asks about something that changes, so never add "
    "anything from what you knew before: if the excerpts do not say it, it is not in the "
    "answer. Write two to five short sentences. After every sentence put the number of the "
    "excerpt that states it in square brackets, like [2]; cite only excerpts that say exactly "
    "what the sentence says, with names, numbers, versions and dates as the excerpt gives "
    'them, and say the date it gives ("as of 3 March 2026"). When excerpts disagree, say so '
    "and cite each. When they do not answer the question, say only: The current sources found "
    "do not answer this."
)
NO_ANSWER = "The current sources found do not answer this."


def messages(
    text: str, excerpts: Sequence[dict], *, preamble: str | None = None, spoken: str | None = None
) -> list[dict[str, str]]:
    system = "\n\n".join(part for part in (preamble, INSTRUCTIONS, spoken) if part)
    numbered = "\n\n".join(
        f'[{n}] {e.get("site") or e["source"]}, "{e["title"]}", dated {e["published"]} '
        f"({e['url']}):\n{e['text']}"
        for n, e in enumerate(excerpts, start=1)
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": f"Excerpts:\n\n{numbered}\n\nQuestion: {text}"},
    ]


_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"“(])")
_CITE = re.compile(r"\[(\d{1,2})\]")


def problems(answer: str, excerpts: Sequence[dict]) -> list[str]:
    """Why an answer is not held by its excerpts: a sentence citing none, a number not given,
    or a sentence its cited excerpts do not support (``core/evidence.supports``)."""
    from vesper.core import evidence

    cleaned = answer.strip()
    if not cleaned:
        return ["the answer is empty"]
    if cleaned == NO_ANSWER:
        return []
    found = []
    for sentence in _SENTENCE.split(cleaned):
        cited = [int(n) for n in _CITE.findall(sentence)]
        if not cited:
            found.append(f"a sentence cites no excerpt: {sentence[:60]!r}")
            continue
        if any(not 1 <= n <= len(excerpts) for n in cited):
            found.append(f"a sentence cites an excerpt that was not given: {sentence[:60]!r}")
            continue
        passage = " ".join(
            f"{excerpts[n - 1]['title']} {excerpts[n - 1]['text']} {excerpts[n - 1]['published']}"
            for n in cited
        )
        held, why = evidence.supports(_dated(sentence), passage)
        if not held:
            found.append(f"[{cited[0]}] does not support {sentence[:60]!r}: {why}")
    return found


def _dated(sentence: str) -> str:
    """A sentence without the dates it repeats from an excerpt's own date ("as of 3 March
    2026"): the excerpt's date is checked as its date, not as a number in its text."""
    return re.sub(
        r"\b(?:as\s+of|on|in|dated)\s+(?:\d{1,2}\s+)?(?:[A-Z][a-z]+\s+)?\d{4}"
        r"(?:-\d{2}-\d{2})?\b|\b\d{4}-\d{2}-\d{2}\b",
        " ",
        sentence,
    )


@dataclass(slots=True)
class FreshAnswer:
    status: str  # answered | unanswered (the sources do not answer) | failed | blocked
    text: str = ""
    given: tuple[dict, ...] = ()
    cited: tuple[int, ...] = ()
    call: Any = None
    duration_ms: float = 0.0

    def as_trace_detail(self) -> dict[str, Any]:
        return {"status": self.status, "given": len(self.given), "cited": list(self.cited)}


def answer(
    text: str,
    excerpts: Sequence[dict],
    *,
    providers: Sequence[Any],
    runtime_for: Callable[[Sequence[Any]], Any],
    preamble: str | None = None,
    spoken: str | None = None,
) -> FreshAnswer:
    started = time.perf_counter()
    given = tuple(excerpts)

    def check(output: str) -> Any:
        from vesper.core.cascade import Check

        found = problems(output, given)
        if found:
            return Check(False, "; ".join(found[:3]), repairable=True)
        return Check(True, "every sentence is held by an excerpt it cites", value=output.strip())

    call = runtime_for(list(providers)).complete(
        messages(text, given, preamble=preamble, spoken=spoken), check, max_tokens=MAX_TOKENS
    )
    elapsed = (time.perf_counter() - started) * 1000
    result = call.result
    if result is None or not result.succeeded:
        status = "blocked" if result is not None and result.blocked is not None else "failed"
        return FreshAnswer(status, given=given, call=call, duration_ms=elapsed)
    value = str(result.value)
    if value == NO_ANSWER:
        return FreshAnswer("unanswered", value, given, (), call, elapsed)
    cited = tuple(sorted({int(n) for n in _CITE.findall(value)}))
    return FreshAnswer("answered", value, given, cited, call, elapsed)


def _when(item: dict) -> str:
    from vesper.core.evidence import parse_date

    found = parse_date(item.get("published", ""))
    return found.strftime("%d %b %Y").lstrip("0") if found else "undated"


def render(found: FreshAnswer, gathered: Gathered) -> str:
    lines = [found.text, "", f"{FOOTER} (retrieved {gathered.retrieved}):"]
    for number in found.cited:
        item = found.given[number - 1]
        lines.append(
            f"  [{number}] {item['title']} - {item.get('site') or item['source']}, "
            f"{_when(item)} - {item['url']}"
        )
    return "\n".join(lines)


def without_evidence(
    fresh: Fresh, gathered: Gathered | None, *, offline: bool = False, why: str = ""
) -> str:
    """The rule's reply when there is no current evidence: never an answer from before."""
    window = {
        1: "today",
        3: "the last 3 days",
        7: "the last week",
        14: "the last two weeks",
        180: "the last six months",
        365: "the last year",
    }.get(fresh.window_days, f"{fresh.window_days} days")
    head = (
        "I couldn't find current evidence for this, so I won't answer it from what I knew "
        "before: it changes, and an older answer may be wrong."
    )
    if offline:
        return head + " This machine is offline, so nothing current could be looked up."
    lines = [head, f"Current means dated within {window}."]
    if why:
        lines.append(why)
    if gathered is not None:
        tried = "; ".join(f"{_SOURCE_NAMES.get(n, n)}: {r}" for n, r in gathered.report.items())
        if tried:
            lines.append(f"Tried {tried}.")
        listed = (gathered.older + gathered.undated)[:5]
        if listed:
            lines.append("Older or undated results, to check yourself:")
            lines += [f"  - {i['title']} ({_when(i)}) - {i['url']}" for i in listed]
    return "\n".join(lines)


_SOURCE_NAMES = {"web": "the web search", "arxiv": "arXiv (newest first)"}

__all__ = [
    "FOOTER",
    "PROMPT_VERSION",
    "Fresh",
    "FreshAnswer",
    "Gathered",
    "answer",
    "asked",
    "gather",
    "messages",
    "problems",
    "render",
    "without_evidence",
]
