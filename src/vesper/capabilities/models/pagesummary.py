"""``model.summarize_page``: the page open in the owner's browser, summarised by the model on this
machine only (2026-10-18, the owner's decision 6(b); a step of ``browser.summarize``).

**Local only, whatever the page holds** (the owner's choice): the handler is ``local_only``, so
the executor offers it the local rung alone (``core/executor.py``), and without the local model
nothing is summarised. The page's text never goes to a hosted model from here.

**One call, the page cut to what the model reads at once** (``part_of``): the local model's
context is 4,096 tokens (``local_llm.LIMITS.ctx``), the answer's room and these instructions
included. The page is cut by ``tokens_at_most``, an estimate of the local model's own tokens that
was never below the real count on any of 69 kinds of text measured with its tokenizer (prose,
tables, code, logs, keys, rare names and 30 scripts; documents/jarvis-features.md 7.6), and a
tenth of the room is kept free for text unlike any of them. A longer page is summarised from its
start, and the summary says how much of it was read.

**A plain answer, read by rule** (``read_summary``): "SUMMARY:" with two or three sentences, then
"POINTS:" with up to five facts; an answer without the headings is read as best it can be.

**Grounded or dropped**: every number in a kept sentence or point is one the page holds (a number
written as a word in the page counts), and every capitalised word inside a sentence is in the page
or its title. What is not is left out and counted (``dropped``): a name or a figure a small model
made up must never be read out as the page's. With nothing left, the answer is unusable and asked
for again once. A script without capitals has its numbers checked only.
"""

import bisect
import re
import string
from collections.abc import Mapping
from typing import Any

from vesper.capabilities.errors import PreconditionError
from vesper.core.local_llm import LIMITS

PROMPT_VERSION = "page-summary-1"
MAX_TOKENS = 400  # the answer's room: two or three sentences and five points take about 250
MAX_SENTENCES = 3
MAX_POINTS = 5
MAX_POINT_CHARS = 220
HEAD_CHARS = 160  # the title and the address, each cut to this
# The chat template's own tokens (its role markers and the empty thinking block), measured with
# the local model's tokenizer: 17 (documents/jarvis-features.md 7.6), with room to spare.
TEMPLATE_TOKENS = 32
RESERVE = 0.10  # of the room left for the page, kept free for text unlike any measured

_SYSTEM = (
    "You summarize a web page for the person reading it, in the language the page is written "
    "in.\n"
    "Answer in exactly this form:\n"
    "SUMMARY: two or three sentences on what the page is about and its main point.\n"
    "POINTS:\n"
    "- one fact the page states\n"
    "- up to five of these\n"
    "Use only what the page says. Never add a name, number, date or claim the page does not "
    "hold. Leave out menus, buttons, adverts, links and comments. If the page has little real "
    "content, say so in one sentence and write no points."
)

# The estimate of the local model's tokens (``tokens_at_most``), fitted against its tokenizer:
# ASCII text by runs (a word-like run of letters costs one token and 0.4 more for each letter past
# five; any other run of letters a token a letter; a digit a token; a space before a word or a mark
# nothing, any other space or line a token; a run of marks one token and 0.3 a mark more), and
# every other character by its script's measured weight, or by its UTF-8 bytes, the most a
# character can ever cost, when its script was not measured.
_RUN = re.compile(
    r"(?P<letters>[A-Za-z]+)|(?P<space>[ \t]+)|(?P<marks>[!-/:-@\[-`{-~]+)|(?P<wide>[^\x00-\x7f])"
    r"|(?P<one>[\s\S])"
)
_WORD_LIKE = re.compile(r"[a-z]+|[A-Z][a-z]+|[A-Z]{1,3}")
_CLUSTER = re.compile(r"[^aeiouy]{4}", re.IGNORECASE)
_ASCII_MARKS = frozenset(string.punctuation)
_WIDE = (  # (first, last, tokens a character): each script's measured need, with about a tenth more
    (0x0080, 0x036F, 0.8),  # Latin-1, Latin Extended, IPA, combining accents
    (0x0370, 0x03FF, 0.75),  # Greek
    (0x0400, 0x04FF, 0.75),  # Cyrillic
    (0x0530, 0x058F, 1.1),  # Armenian
    (0x0590, 0x05FF, 0.75),  # Hebrew
    (0x0600, 0x06FF, 0.75),  # Arabic, Urdu, Persian
    (0x0900, 0x09FF, 0.75),  # Devanagari, Bengali
    (0x0A00, 0x0B7F, 1.1),  # Gurmukhi, Gujarati, Odia
    (0x0B80, 0x0D7F, 0.75),  # Tamil, Telugu, Kannada, Malayalam
    (0x0D80, 0x0DFF, 1.1),  # Sinhala
    (0x0E00, 0x0E7F, 0.75),  # Thai
    (0x10A0, 0x10FF, 0.75),  # Georgian
    (0x1780, 0x17FF, 1.1),  # Khmer
    (0x1E00, 0x1EFF, 0.8),  # Latin Extended Additional (Vietnamese)
    (0x2000, 0x206F, 1.0),  # general punctuation: dashes, quotes, joiners
    (0x2500, 0x257F, 0.75),  # box drawing
    (0x3000, 0x30FF, 0.75),  # CJK punctuation, hiragana, katakana
    (0x4E00, 0x9FFF, 0.75),  # CJK ideographs
    (0xAC00, 0xD7AF, 0.75),  # Hangul
    (0xFF00, 0xFFEF, 0.75),  # full-width forms
)
_WIDE_STARTS = [first for first, _, _ in _WIDE]

_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
# A share must be one the page states as a share: found reading the slice by hand, "takings fell by
# a third" came back as "a 30% drop", and 30 was on the page ("every 30 minutes").
_PERCENT = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(?:%|per\s?cent\b)", re.IGNORECASE)
_WORD = re.compile(r"[A-Za-z][A-Za-z'-]*")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'(])")
_BULLET = re.compile(r"^\s*(?:[-*•]|\d{1,2}[.)])\s+")
_HEADING = re.compile(r"(?im)^[\s*#_]*(summary|points|key\s+points|main\s+points)[\s*_]*:[\s*_]*")
_NUMBER_WORDS = {
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
    "eight": "8", "nine": "9", "ten": "10", "eleven": "11", "twelve": "12", "twenty": "20",
    "thirty": "30", "forty": "40", "fifty": "50", "hundred": "100", "thousand": "1000",
    "half": "0.5", "third": "3", "quarter": "4",
}  # fmt: skip
# Capitalised words that open a sentence or a clause and name nothing: never a name to check.
# Every other capitalised word, the first of a sentence too, must be in the page or its title.
_NOT_NAMES = frozenset({
    "a", "an", "the", "this", "that", "these", "those", "there", "here", "it", "its", "he",
    "she", "they", "their", "his", "her", "we", "our", "you", "your", "and", "but", "or", "so",
    "if", "when", "while", "after", "before", "also", "then", "thus", "yet", "still", "once",
    "what", "how", "why", "who", "which", "where", "one", "some", "most", "many", "all", "each",
    "both", "any", "few", "several", "other", "others", "more", "less", "not", "no", "only",
    "for", "with", "from", "into", "about", "over", "under", "between", "through", "during",
    "page", "pages", "article", "post", "site", "website", "summary", "points", "point",
    "overall", "however", "according", "readers", "reader", "users", "people", "author",
    "essentially", "basically", "instead", "meanwhile", "finally", "first", "second", "third",
    "next", "last", "later", "today", "yes",
})  # fmt: skip


def _letters(run: str) -> float:
    if len(run) > 14 or not _WORD_LIKE.fullmatch(run):
        return float(len(run))
    if len(run) > 2:
        vowels = sum(run.lower().count(v) for v in "aeiouy")
        if vowels < 0.2 * len(run) or _CLUSTER.search(run):
            return float(len(run))
    return 1 + max(0, len(run) - 5) * 0.4


def _wide(char: str) -> float:
    at = bisect.bisect_right(_WIDE_STARTS, ord(char)) - 1
    if at >= 0 and ord(char) <= _WIDE[at][1]:
        return _WIDE[at][2]
    return float(len(char.encode("utf-8")))


def _measure(text: str, budget: float | None = None) -> tuple[float, int]:
    """The estimate for ``text`` and where it ends; with ``budget``, where the text must be cut
    for the estimate to stay within it."""
    total = 0.0
    for run in _RUN.finditer(text):
        kind, piece = run.lastgroup, run.group()
        if kind == "letters":
            cost = _letters(piece)
        elif kind == "space":
            after = text[run.end() : run.end() + 1]
            cost = 0.0 if piece == " " and (after.isalpha() or after in _ASCII_MARKS) else 1.0
        elif kind == "marks":
            cost = 1 + (len(piece) - 1) * 0.3
        elif kind == "wide":
            cost = _wide(piece)
        else:  # a digit, a line break, a control character
            cost = 1.0
        if budget is not None and total + cost > budget:
            return total, run.start()
        total += cost
    return total, len(text)


def tokens_at_most(text: str) -> int:
    """The local model's tokens for ``text``, estimated never to be fewer than the real count
    (see ``_RUN`` and ``_WIDE``)."""
    total, _ = _measure(str(text or ""))
    return int(total) + (total % 1 > 0)


def head(params: Mapping[str, Any]) -> str:
    """The lines before the page in the prompt: its title and its address without the query."""
    title = " ".join(str(params.get("title") or "").split())[:HEAD_CHARS]
    address = re.split(r"[?#]", str(params.get("address") or "").strip(), maxsplit=1)[0]
    lines = [f"Title: {title}" if title else "", f"Address: {address[:HEAD_CHARS]}" if address
             else ""]  # fmt: skip
    return "\n".join(line for line in lines if line)


def page_budget(head_text: str) -> int:
    """The estimated tokens the page may take: the context less the answer's room, the
    instructions, the head and the template's own tokens, and a tenth of what is left."""
    frame = tokens_at_most(f"{_SYSTEM}{head_text}\n\nPage text:\n") + TEMPLATE_TOKENS
    return max(0, int((LIMITS.ctx - MAX_TOKENS - frame) * (1 - RESERVE)))


def page_part(text: str, budget: int) -> str:
    """The start of ``text`` whose estimate is within ``budget``, cut between words when it can
    be (a script without spaces is cut between characters)."""
    text = str(text or "").strip()
    _, end = _measure(text, budget)
    if end >= len(text):
        return text
    cut = text[:end]
    space = max(cut.rfind(" "), cut.rfind("\n"))
    return (cut[:space] if space > end - 200 else cut).rstrip()


def part_of(params: Mapping[str, Any]) -> str:
    """What the model is given of the page in ``params``."""
    return page_part(str(params.get("text") or ""), page_budget(head(params)))


def _numbers(text: str) -> set[str]:
    found = {n.replace(",", "").rstrip(".") for n in _NUMBER.findall(text)}
    for word in _WORD.findall(text.lower()):
        for part in word.split("-"):
            if part in _NUMBER_WORDS:
                found.add(_NUMBER_WORDS[part])
    return found


def percents(text: str) -> set[str]:
    """The shares ``text`` states: "30%", "30 percent", "30 per cent" are all "30"."""
    return {n.replace(",", "") for n in _PERCENT.findall(text)}


def grounded(sentence: str, source: str) -> bool:
    """Every number in ``sentence`` is one ``source`` holds (a share one it states as a share),
    and every capitalised word in it is in ``source`` (case set aside, a possessive allowed), but
    for ordinary openers."""
    have = _numbers(source)
    if any(n.replace(",", "").rstrip(".") not in have for n in _NUMBER.findall(sentence)):
        return False
    if not percents(sentence) <= percents(source):
        return False
    lowered = source.lower()
    for word in _WORD.findall(sentence):
        name = word.strip("'-")
        if not name[:1].isupper() or len(name) < 3 or name.lower() in _NOT_NAMES:
            continue
        stem = re.sub(r"'s$", "", name.lower())
        if stem not in lowered:
            return False
    return True


def read_summary(answer: str, source: str) -> dict[str, Any]:
    """The summary's sentences and points, each kept only when grounded in ``source``; raises
    ValueError when nothing grounded is left."""
    answer = re.sub(r"```\w*", "", str(answer or "")).strip()
    if not answer:
        raise ValueError("the answer is empty")
    sections: dict[str, str] = {}
    marks = list(_HEADING.finditer(answer))
    if marks:
        before = answer[: marks[0].start()].strip()
        if before:
            sections["summary"] = before
        for mark, after in zip(marks, [*marks[1:], None], strict=False):
            end = after.start() if after is not None else len(answer)
            key = "summary" if mark.group(1).lower() == "summary" else "points"
            sections[key] = (sections.get(key, "") + "\n" + answer[mark.end() : end]).strip()
    else:
        sections["summary"] = answer
    prose, bullets = [], []
    for part, key in ((sections.get("summary", ""), "summary"), (sections.get("points", ""),
                                                                  "points")):  # fmt: skip
        for line in part.splitlines():
            line = line.strip()
            if not line:
                continue
            if _BULLET.match(line) or key == "points":
                bullets.append(_BULLET.sub("", line).strip(" *_"))
            else:
                prose.append(line.strip(" *_"))
    sentences = [s.strip() for s in _SENTENCE_END.split(" ".join(prose)) if s.strip()]
    points = [p[:MAX_POINT_CHARS].rstrip() for p in bullets if p]
    good_sentences = [s for s in sentences if grounded(s, source)]
    good_points = [p for p in points if grounded(p, source)]
    dropped = len(sentences) - len(good_sentences) + len(points) - len(good_points)
    kept_sentences, kept_points = good_sentences[:MAX_SENTENCES], good_points[:MAX_POINTS]
    if not kept_sentences and not kept_points:
        raise ValueError("nothing in the answer is in the page: every sentence held a name or a "
                         "number the page does not")  # fmt: skip
    return {"sentences": kept_sentences, "points": kept_points, "dropped": dropped}


class SummarizePage:
    """One call to the local model over the start of the page ``browser.read_page`` read."""

    local_only = True  # the executor asks the rung on this machine alone
    max_tokens = MAX_TOKENS

    def messages(self, params: Mapping[str, Any]) -> list[dict[str, str]]:
        part = part_of(params)
        if not part:
            raise PreconditionError("the page has no text to summarize")
        lines = head(params)
        return [{"role": "system", "content": _SYSTEM},
                {"role": "user", "content": f"{lines}\n\nPage text:\n{part}".strip()}]  # fmt: skip

    def parse(self, text: str, params: Mapping[str, Any]) -> dict[str, Any]:
        full = str(params.get("text") or "").strip()
        part = part_of(params)
        found = read_summary(text, f"{params.get('title') or ''}\n{part}")
        said = " ".join(found["sentences"]) or "The page's main points:"
        cut_before = bool(params.get("cut"))  # the reader stopped at its own 20,000 characters
        if len(part) < len(full) or cut_before:
            share = "the start of" if cut_before else f"the first {_percent(part, full)}% of"
            said += (f" (This covers {share} the page: the model on this machine reads only so "
                     "much at once.)")  # fmt: skip
        return {"said": said, "points": found["points"], "dropped": found["dropped"],
                "chars_read": len(part), "chars_total": len(full)}  # fmt: skip


def _percent(part: str, full: str) -> int:
    return max(1, min(99, round(100 * len(part) / max(1, len(full)))))


summarize_page = SummarizePage()
