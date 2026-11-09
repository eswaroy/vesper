"""What a conversation came to, and what is still open (P6). Rules over its turns; no model.

**No store of its own**, like the conversation memory: a digest is computed from the trace rows when
it is asked for, so ``vesper forget`` and ``vesper purge`` need nothing here, and a forgotten turn
is simply gone from the next digest. Every line carries the trace id it came from. A digest is a
summary shown beside the real messages, never instead of them.

A private turn (rated above NORMAL) is counted and never quoted, because these lines may be read
aloud. "Where were we?" and the briefing are the only places open loops surface: never a
notification.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from vesper.core import evidence
from vesper.memory.conversation_memory import GAP_S, Conversations, Turn, cut

LINE_CHARS = 160
_NEEDS_REPLY = frozenset({"needs_input", "ambiguous", "failed", "interrupted"})
_ASKED = re.compile(
    r"^\s*(?:(?:and|so|ok(?:ay)?|but|hey|vesper),?\s+)*(?:what|which|when|where|who|why|how|did|do|"
    r"does|should|shall|could|can|would|will|is|are|am|was|were|have|has)\b",
    re.IGNORECASE,
)
_DECIDED = re.compile(
    r"\b(?:we|i)(?:'ve|\s+have)?\s+(?:decided|chose|agreed|settled|picked|opted|went\s+with)\b"
    r"|\b(?:let'?s|i'?ll|we'?ll)\s+go\s+with\b|^\s*(?:decided|decision)\b",
    re.IGNORECASE,
)
_UNFINISHED = re.compile(
    r"\bstill\s+(?:need|have|want)\s+to\b|\bstill\s+pending\b|\bcome\s+back\s+to\b"
    r"|\b(?:finish|continue|revisit)\b.*\b(?:later|tomorrow|next\s+week)\b"
    r"|\bhaven'?t\s+decided\b|\bnot\s+(?:sure|decided)\s+yet\b|\bundecided\b"
    r"|^\s*to\s*-?\s*do\b",
    re.IGNORECASE,
)
_DONE = re.compile(
    r"\b(?:done|finished|sorted|fixed|solved|resolved|completed|decided|sent|submitted|booked|paid)"
    r"\b",
    re.IGNORECASE,
)
_SCAFFOLD = frozenset({
    "still", "need", "have", "want", "decid", "decided", "sure", "yet", "later", "tomorrow", "next",
    "week", "come", "back", "finish", "continu", "revisit", "todo", "pend", "pending", "whether",
    "let", "undecid", "undecided",
})  # fmt: skip
_FILE = re.compile(
    r"\b[\w-]+\.(?:pdf|docx?|xlsx?|pptx?|csv|tsv|txt|md|py|ipynb|json|ya?ml|dwg|png|jpe?g|tex)\b",
    re.IGNORECASE,
)
_WHERE = re.compile(
    r"^\s*(?:(?:and|so|ok(?:ay)?|hey|vesper),?\s+)*(?:"
    r"where\s+(?:were\s+we|did\s+we\s+(?:leave\s+off|stop))"
    r"|what\s+was\s+i\s+working\s+on"
    r"|what(?:'s|\s+is)\s+still\s+(?:open|pending|unfinished)"
    r"|what\s+(?:did\s+we|have\s+we)\s+(?:leave|left)\s+(?:open|unfinished|undone)"
    r")(?:\s+(?:last\s+time|again))?\s*[?.!]*\s*$",
    re.IGNORECASE,
)


def asks_where_we_were(text: str) -> bool:
    return _WHERE.match(text) is not None


@dataclass(frozen=True, slots=True)
class Line:
    text: str
    trace_id: str
    ts: float


@dataclass(slots=True)
class Digest:
    started: float
    ended: float
    count: int
    opening: str
    private: int = 0
    topics: list[str] = field(default_factory=list)
    decisions: list[Line] = field(default_factory=list)
    files: list[Line] = field(default_factory=list)


def _statement(text: str) -> bool:
    return not text.rstrip().endswith("?") and _ASKED.match(text) is None


def _open(turn: Turn) -> bool:
    return turn.sensitivity == "NORMAL"


def digest(turns: Sequence[Turn]) -> Digest:
    """One conversation's digest; ``turns`` oldest first and not empty."""
    shown = [turn for turn in turns if _open(turn)]
    found = Digest(turns[0].ts, turns[-1].ts, len(turns),
                   shown[0].question if shown else "a private matter",
                   private=len(turns) - len(shown))  # fmt: skip
    if shown and turns[0] is not shown[0]:
        found.opening = "a private matter"
    seen: dict[str, int] = {}
    named: set[str] = set()
    for turn in shown:
        for term in evidence.content(turn.question):
            seen[term] = seen.get(term, 0) + 1
        if _statement(turn.question) and _DECIDED.search(turn.question):
            found.decisions.append(Line(cut(turn.question, LINE_CHARS), turn.trace_id, turn.ts))
        for name in _FILE.findall(turn.question):
            if name.lower() not in named:
                named.add(name.lower())
                found.files.append(Line(name, turn.trace_id, turn.ts))
    found.topics = [t for t, n in sorted(seen.items(), key=lambda p: -p[1]) if n >= 2][:4]
    return found


def _key_terms(text: str) -> set[str]:
    return evidence.content(text) - _SCAFFOLD


def _closes(later: Turn, loop: set[str]) -> bool:
    """A later turn that says this is done, or does the thing that had failed."""
    if not loop or not _open(later):
        return False
    shared = len(loop & evidence.content(later.question)) / len(loop)
    if later.outcome == "executed" and shared >= 0.6:
        return True
    return shared >= 0.5 and _DONE.search(later.question) is not None


def open_loops(groups: Sequence[Sequence[Turn]]) -> list[Line]:
    """What is still open across ``groups`` (conversations, newest first; each oldest first)."""
    ordered = [turn for group in reversed(groups) for turn in group]
    loops: list[Line] = []
    for position, turn in enumerate(ordered):
        if not _open(turn):
            continue
        group = next(g for g in groups if turn in g)
        asked_back = turn.outcome in _NEEDS_REPLY and turn is group[-1]
        said = _statement(turn.question) and _UNFINISHED.search(turn.question) is not None
        if not (asked_back or said):
            continue
        terms = _key_terms(turn.question)
        if any(_closes(later, terms) for later in ordered[position + 1 :]):
            continue
        loops.append(Line(cut(turn.question, LINE_CHARS), turn.trace_id, turn.ts))
    return list(reversed(loops))


def _day(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%d %b")


def where_were_we(found: Conversations) -> str:
    """Said by a rule: the last conversation, what it decided, and everything still open."""
    groups = [group for group in (found.current, *found.earlier) if group]
    if not groups:
        return "This is our first conversation here, so there is nothing to pick up."
    last = digest(groups[0])
    plural = "" if last.count == 1 else "s"
    when = datetime.fromtimestamp(last.ended).strftime("%d %b, %H:%M")
    lines = [
        f'Last time ({when}, {last.count} exchange{plural}) you started with "{last.opening}".'
    ]
    lines += [f"Decided: {line.text}" for line in last.decisions]
    if last.files:
        lines.append("Files: " + ", ".join(line.text for line in last.files))
    loops = open_loops(groups)
    if loops:
        lines.append("Still open:")
        lines += [f"  - {line.text} ({_day(line.ts)})" for line in loops[:8]]
    else:
        lines.append("Nothing is left open from those conversations.")
    return "\n".join(lines)


def around(conn: Any, trace_id: str) -> tuple[Turn, ...]:
    """The conversation a past turn belonged to (its front door, no 30-minute gap), oldest first."""
    from vesper.memory.conversation_memory import _COLUMNS, _turn

    row = conn.execute("SELECT ts, entry_point FROM traces WHERE id = ?", (trace_id,)).fetchone()
    if row is None:
        return ()
    span = 12 * 3600
    rows = conn.execute(
        f"SELECT {_COLUMNS} FROM traces WHERE entry_point = ? AND parent_id IS NULL "  # noqa: S608 - constant columns
        "AND is_shadow = 0 AND ts >= ? AND ts <= ? ORDER BY ts",
        (row["entry_point"], row["ts"] - span, row["ts"] + span),
    ).fetchall()
    turns = [_turn(r) for r in rows if (r["raw_text"] or "").strip()]
    group: list[Turn] = []
    found = False
    for turn in turns:
        if group and turn.ts - group[-1].ts > GAP_S:
            if found:
                break
            group = []
        group.append(turn)
        found = found or turn.trace_id == trace_id
    return tuple(group) if found else ()


def second_layer(turns: Sequence[Turn]) -> str:
    """One line on the conversation a recalled message came from; empty when it says nothing."""
    if len(turns) < 2:
        return ""
    found = digest(turns)
    parts = [f'that conversation started with "{cut(found.opening, 80)}"']
    if found.decisions:
        parts.append(f"decided: {cut(found.decisions[0].text, 80)}")
    return f"Around then, {'; '.join(parts)}."
