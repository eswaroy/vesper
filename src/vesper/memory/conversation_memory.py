"""What vesper remembers of a conversation when a model answers (2026-10-16, the owner's request:
"remember the current session's chats as context, and the chat context of the last n sessions").

**No second store.** Two of the plan's four named memory stores (orchestration skill, section 3),
each a stated query over the trace store, which already holds every turn (the words, the answer,
how it ended, its sensitivity and its vector):

1. **The conversation buffer**: "what were we just talking about?" The last turns of this
   conversation, oldest first, given to the model as the earlier messages of a chat, so "explain
   it more simply", "why?" and "and in Python?" mean what they meant a moment ago.
2. **The trace index**: "have we talked about this before?" From the last ``sessions``
   conversations (and this one's turns older than the buffer), the exchanges whose question is
   close in meaning to this one (cosine on the vectors stored with each turn, ``RELATED``), given
   as a labelled note, at most ``EARLIER_TOP``.

**A conversation** is the turns of one kind of front door (``FAMILIES``: the page, typed and
spoken; the terminal, one-shot commands and the prompt; ``vesper voice``; the hotkey window) with
no gap of ``GAP_S`` (30 minutes, the trace session's own rule) between them, back to the last
"start a new conversation" (``executed = conversation.new``, a rule in ``core/past.py``).

**What may go into a prompt for a hosted model** (privacy-egress): only turns whose words already
went to a hosted model: a NORMAL request a hosted model answered, its question and its answer
(``Turn.left_already``). Every other turn (a tool ran, a file was read, a personal request, the
local model answered) is a content-free note of what vesper did ("vesper ran doc.convert: done"):
its words stay on this machine. When only the local model can answer (offline, a local pick, or a
request above NORMAL, which the egress gate keeps from every hosted model), every turn's words are
used: nothing leaves. **What a capability returned** goes to the local model too (talk plan M1,
step 4, 2026-12-19; ``result_words``): after the note, the row's result as words, cut to
``RESULT_CHARS``, a list's items numbered as the reader's ``$last.results[N]``. A hosted model
still gets the note alone until the owner's Q5. Earlier conversations follow the owner's setting
(``Settings.earlier``: ``hosted``, ``local`` for the local model only, or ``off``). The assembled
prompt still passes the egress gate in ``core/providers.stream_chat``, as every model call does.

**Forgetting needs nothing here**: ``vesper forget`` and ``vesper purge`` delete a turn's row and
its vector, and it is never read again. An answer given with this context is never served from or
into the answer cache (``plan_json.conversation``): it depends on what was said before it.

Rules only, no model: a few indexed reads and one small matrix product on the model route (never
on the always-run path). Traced as ``decision_detail.conversation``: ids, counts and similarities,
never a word.
"""

import json
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from itertools import islice
from pathlib import Path
from typing import Any

from vesper.core.enums import Sensitivity
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate

PROMPT_VERSION = "context-2"  # 2 (talk M1, 2026-12-19): a result's words to the local model
SETTINGS_FILENAME = "conversation.json"
GAP_S = 30 * 60  # a conversation ends after 30 quiet minutes (orchestrator.SESSION_GAP_S)
LOOKBACK_S = 30 * 24 * 3600  # earlier conversations are looked for in the last 30 days only
MAX_ROWS = 2000  # rows read at most per answer (the newest): bounds the cost on a large store
DEFAULT_TURNS = 8
MAX_TURNS = 20
DEFAULT_SESSIONS = 5
MAX_SESSIONS = 50
EARLIER_CHOICES = ("hosted", "local", "off")
# Sizes, in characters. A turn's words are cut at their end, and the oldest turns go first, whole,
# when the conversation is over its budget.
QUESTION_CHARS = 1_200
ANSWER_CHARS = 1_600
CURRENT_CHARS = 9_000
# What a capability returned, given to the local model as words (talk plan M1, step 4): at most
# RESULT_CHARS in all, RESULT_ITEMS items of a list (each numbered as the reader's
# $last.results[N] and given an equal share), each field at most FIELD_CHARS.
RESULT_CHARS = 2_000
RESULT_ITEMS = 10
FIELD_CHARS = 160
# The local model's whole window is 4,096 tokens, 1,024 of them its answer's: its share of this
# conversation is held to LOCAL_TOKENS (pagesummary.tokens_at_most, an upper bound fitted to its
# tokenizer), the most it ever took before results were given (1,609 on the owner's requests of
# 60 days, 2026-12-19): results as words never make a local prompt larger than the worst before.
LOCAL_TOKENS = 1_600
EARLIER_QUESTION_CHARS = 500
EARLIER_ANSWER_CHARS = 900
EARLIER_TOP = 3
# Cosine (bge-small: the vectors stored with each turn) between this question and an earlier one
# for that exchange to be brought back. Measured on eval/golden/memory.yaml (v1: 20 related
# pairs, 20 near or unrelated, written before any similarity was computed; `vesper eval
# --memory`): 0.78 brings back 16 of 20 related and 0 of 20 misleading; 0.75 the same 16 and 1
# misleading; 0.80 only 14. An unrelated exchange misleads more than a missing one helps, so the
# lowest bar with none misleading. Fitted on that synthetic slice, with no held-out set:
# re-measure on live rows (decision_detail.conversation.similarity).
RELATED = 0.78
# An earlier exchange this close asks the same thing (the answer cache's own bar,
# memory/cache.SIMILARITY; a test ties the two): it is the cache's to serve, never context, so
# the model is not shown its own old answer to echo (2026-10-16).
SAME = 0.95
HOSTED_TIERS = frozenset({"hosted", "specialist", "frontier"})
RESET = "conversation.new"  # what the row of "start a new conversation" executed (core/past.py)
# What the row of the page's "Continue this conversation" executed (2026-11-15): its
# decision_detail names the old conversation's last turn, whose conversation is this one's
# context until it lapses (GAP_S quiet) or a new conversation starts. Only words: never an
# approval, a path or a workspace.
RESUME = "conversation.resume"
RESUME_WORDS = "continue an earlier conversation"
# vesper's own commands are not turns of a conversation (eval/metrics.OWN_COMMANDS; a test ties
# the two lists), and neither are `vesper compare`'s answers (one question, several models).
OWN_COMMANDS = (
    "vesper.undo", "corpus.index", "conversations.index", "google.auth", "evals.run",
    "reader.teach",
    "factory.propose", "factory.approve", "factory.rollback", "remote.on", "remote.off",
    "remote.pair", "remote.voice_on", "remote.voice_off", "recover.settle",
    "remote.stay", "remote.startup", "remote.revoke", "remote.push", "remote.passkey",
    "remote.app_setup", "remote.app_build", "preferences.train",
    "inbox.capture", "humanize.review", "profile.learn", "profile.review",
)  # fmt: skip

# One conversation per kind of front door. The page's typed and spoken requests are one
# conversation, and so is the page on the owner's paired phone (`ui_remote`, 2026-10-18: every
# page shows the same transcript), spoken into with push-to-talk too (`ui_remote_voice`,
# 2026-10-19); so are a one-shot `vesper "..."` and the prompt. Any other entry point (a
# trigger, the schedule, the webhook) has no conversation.
_PAGE = ("ui", "ui_voice", "ui_remote", "ui_remote_voice")
FAMILIES: dict[str, tuple[str, ...]] = {
    "ui": _PAGE,
    "ui_voice": _PAGE,
    "ui_remote": _PAGE,
    "ui_remote_voice": _PAGE,
    "cli": ("cli", "shell"),
    "shell": ("cli", "shell"),
    "voice": ("voice",),
    "hotkey": ("hotkey",),
    "signal": ("signal",),  # Signal's Note to Self (2026-11-22): its own conversation
    # the owner's Telegram bot (2026-12-07), typed and voice notes: one conversation of its own
    "telegram": ("telegram", "telegram_voice"),
    "telegram_voice": ("telegram", "telegram_voice"),
    "vscode": ("vscode",),  # the VS Code extension (2026-11-27): its own conversation
}

EARLIER_INTRO = (
    "From earlier conversations with this person (not this one): exchanges that may be related "
    "to the question. Use them only where they help, and say so when you rely on one; they may "
    "be out of date."
)
NOT_SHOWN = "(an earlier request, handled by vesper's own tools; its words stay on this machine)"
NOT_SHOWN_MANY = (
    "(earlier requests, handled by vesper's own tools; their words stay on this machine)"
)

_OUTCOME_WORDS = {
    "executed": "done",
    "failed": "it did not work",
    "needs_input": "vesper asked for more information",
    "ambiguous": "vesper asked which one was meant",
    "no_capability": "vesper could not do it yet and noted it on its wish list",
    "unavailable": "it could not run at that moment",
    "dry_run": "vesper showed what would happen, without doing it",
    "declined": "the person said no when asked",
    "blocked": "it was not sent: it looked too sensitive",
    "cancelled": "it was cancelled",
    "nothing_to_do": "there was nothing to change",
    "answered": "vesper answered it on this machine",
    "undone": "it was undone",
    "partly_undone": "it was partly undone",
    "interrupted": "vesper was interrupted while doing it",
    "recovered": "it had been done before an interruption, so nothing was done again",
}


# ------------------------------------------------------------------ settings
@dataclass(frozen=True, slots=True)
class Settings:
    enabled: bool = True
    turns: int = DEFAULT_TURNS  # the conversation buffer: at most this many earlier turns
    sessions: int = DEFAULT_SESSIONS  # earlier conversations searched for related exchanges
    earlier: str = "hosted"  # hosted | local (only for the local model) | off

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def settings_path() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "memory" / SETTINGS_FILENAME


def read_settings(path: Path | None = None) -> Settings:
    """The owner's settings (``vesper memory context``); the defaults when never set, and a
    value out of range is the default's."""
    try:
        stored = json.loads((path or settings_path()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Settings()
    if not isinstance(stored, dict):
        return Settings()
    base = Settings()

    def number(name: str, most: int) -> int:
        value = stored.get(name)
        ok = isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= most
        return value if ok else getattr(base, name)

    enabled = stored.get("enabled")
    earlier = stored.get("earlier")
    return Settings(
        enabled=enabled if isinstance(enabled, bool) else base.enabled,
        turns=number("turns", MAX_TURNS),
        sessions=number("sessions", MAX_SESSIONS),
        earlier=earlier if earlier in EARLIER_CHOICES else base.earlier,
    )


def write_settings(settings: Settings, path: Path | None = None) -> None:
    target = path or settings_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = target.with_suffix(".tmp")
    staged.write_text(json.dumps(settings.as_dict(), indent=2), encoding="utf-8")
    staged.replace(target)  # whole or not at all


# ------------------------------------------------------------------ turns
@dataclass(frozen=True, slots=True)
class Turn:
    """One earlier request of a conversation, as its trace row holds it."""

    trace_id: str
    ts: float
    entry_point: str
    question: str  # raw_text: CRITICAL values already masked, secrets redacted
    answer: str  # what a model said back ("" when none did)
    sensitivity: str
    route: str | None
    outcome: str | None
    executed: str | None  # a capability id@version, a provider/model, or a rule's name
    tier: str | None = None

    @property
    def answered(self) -> bool:
        return self.outcome == "answered" and bool(self.answer)

    @property
    def ran(self) -> bool:
        """A capability ran to its end and its row holds what it returned (``output_text``)."""
        return (
            self.route in ("tool", "action", "composite")
            and self.outcome == "executed"
            and bool(self.answer)
        )

    @property
    def left_already(self) -> bool:
        """Its words already went to a hosted model: a NORMAL request a hosted model answered,
        question and answer. Only such a turn's words may go to a hosted model again."""
        return (
            self.answered
            and self.route == "model"
            and (self.tier or "") in HOSTED_TIERS
            and self.sensitivity == "NORMAL"
        )

    def normal_today(self, gate: Any) -> bool:
        """The gate rates its question and its answer NORMAL now. The stored level is the
        request's alone, read by the rules of that day (2026-12-08): an answer holding an email
        address, sent back as context, had the gate refuse the whole next question."""
        return all(
            gate.classify(cut(text, limit)).level is Sensitivity.NORMAL
            for text, limit in ((self.question, QUESTION_CHARS), (self.answer, ANSWER_CHARS))
        )

    def what_vesper_did(self) -> str:
        """A content-free line about this turn: what ran and how it ended, never words."""
        outcome = self.outcome or ""
        said = _OUTCOME_WORDS.get(outcome, outcome.replace("_", " ") or "it ended")
        executed = (self.executed or "").split("@", 1)[0]
        if self.route in ("tool", "action", "composite") and executed:
            return f"(vesper ran {executed}: {said})"
        if self.route == "cache":
            return "(vesper answered it again from an earlier answer)"
        if self.left_already:
            return "(a model answered it)"  # held back since: never "on this machine"
        if outcome == "answered" and executed and "/" not in executed:
            return f"(vesper answered it by one of its own rules: {executed})"
        return f"({said})"


_COLUMNS = "id, ts, entry_point, raw_text, output_text, sensitivity, route, outcome, executed, tier"


def _turn(row: Any) -> Turn:
    return Turn(
        trace_id=row["id"],
        ts=float(row["ts"] or 0.0),
        entry_point=row["entry_point"],
        question=(row["raw_text"] or "").strip(),
        answer=(row["output_text"] or "").strip(),
        sensitivity=row["sensitivity"] or "NORMAL",
        route=row["route"],
        outcome=row["outcome"],
        executed=row["executed"],
        tier=row["tier"],
    )


@dataclass(frozen=True, slots=True)
class Conversations:
    """This conversation's turns (oldest first), and the earlier conversations' (the most
    recent conversation first, each oldest first), as read for one answer."""

    current: tuple[Turn, ...]
    earlier: tuple[tuple[Turn, ...], ...]
    reset_at: str | None = None  # the "start a new conversation" row that began this one
    resumed: str | None = None  # the old turn a "continue" row picked this conversation up from


def read(
    conn: Any,
    entry_point: str,
    now: float,
    *,
    sessions: int = DEFAULT_SESSIONS,
    exclude: str | None = None,
    lookback_s: float = LOOKBACK_S,
    valid_fact_ids: frozenset[int] | None = None,
) -> Conversations | None:
    """The conversation ``entry_point`` is in at ``now`` and up to ``sessions`` before it; None
    for an entry point that has no conversation. Live, top-level rows only (never imported
    history, a shadow run or vesper's own work), read newest first through the
    ``idx_traces_requests`` index."""
    family = FAMILIES.get(entry_point)
    if family is None:
        return None
    marks = ", ".join("?" for _ in family)
    own = ", ".join("?" for _ in OWN_COMMANDS)
    rows = conn.execute(
        f"SELECT {_COLUMNS} FROM traces WHERE entry_point IN ({marks}) "  # noqa: S608 - constant columns, placeholders
        "AND parent_id IS NULL AND is_bootstrap = 0 AND is_shadow = 0 AND ts >= ? AND ts <= ? "
        f"AND coalesce(executed, '') NOT IN ({own}) "
        "AND coalesce(executed, '') NOT LIKE 'maintenance.%' "
        "AND json_extract(implicit_signals, '$.compare') IS NULL "
        "ORDER BY ts DESC LIMIT ?",
        [*family, now - lookback_s, now, *OWN_COMMANDS, MAX_ROWS],
    ).fetchall()
    invalid = set()
    if valid_fact_ids is not None:
        from vesper.memory.lineage import invalid_context

        invalid = invalid_context(conn, {r["id"] for r in rows}, valid_fact_ids)
    groups: list[list[Turn]] = [[]]  # [this conversation, the one before, ...], newest first
    reset_at: str | None = None
    resumed: str | None = None
    picked_up: tuple[Turn, ...] = ()  # the old conversation a "continue" row picked up
    newer = now  # the time of the turn read just before this one (it is newer)
    for row in rows:
        if row["id"] == exclude or row["id"] in invalid:
            continue
        turn = _turn(row)
        if newer - turn.ts > GAP_S:  # 30 quiet minutes: an earlier conversation begins
            if len(groups) > sessions:
                break
            groups.append([])
        newer = turn.ts
        if turn.executed == RESUME:
            # "Continue this conversation" (the page, 2026-11-15): within this conversation it
            # puts the old one in front of what was said since; anywhere else it is a marker.
            if len(groups) == 1 and resumed is None:
                resumed = _resumes(conn, turn.trace_id)
                picked_up = conversation_until(conn, resumed) if resumed else ()
                if invalid:
                    picked_up = tuple(t for t in picked_up if t.trace_id not in invalid)
            if len(groups) > sessions:
                break
            groups.append([])
            continue
        if turn.executed == RESET:
            # "Start a new conversation" opened the conversation being read; whatever came
            # before it is an earlier one.
            if len(groups) == 1:
                reset_at = turn.trace_id
            if len(groups) > sessions:
                break
            groups.append([])
            continue
        groups[-1].append(turn)
    taken = {t.trace_id for t in picked_up}
    current = picked_up + tuple(reversed(groups[0]))
    earlier = tuple(
        kept
        for group in groups[1 : sessions + 1]
        if (kept := tuple(t for t in reversed(group) if t.trace_id not in taken))
    )
    return Conversations(current, earlier, reset_at, resumed)


def _resumes(conn: Any, row_id: str) -> str | None:
    """The old turn a "continue" row names, when that turn is still in the store."""
    found = conn.execute(
        "SELECT json_extract(decision_detail, '$.resumes') FROM traces WHERE id = ?", (row_id,)
    ).fetchone()
    trace = found[0] if found else None
    if not isinstance(trace, str):
        return None
    there = conn.execute(
        "SELECT 1 FROM traces WHERE id = ? AND parent_id IS NULL", (trace,)
    ).fetchone()
    return trace if there else None  # forgotten or purged since: nothing is picked up


def conversation_until(conn: Any, trace_id: str) -> tuple[Turn, ...]:
    """The conversation ``trace_id`` belongs to, from its start up to and including that turn,
    oldest first: the turn's own front-door family, back to a 30-minute gap, a "start a new
    conversation" or an earlier "continue" row. Live, top-level rows only; () when the turn is
    not in the store."""
    row = conn.execute(
        "SELECT ts, entry_point FROM traces WHERE id = ? AND parent_id IS NULL "
        "AND is_bootstrap = 0 AND is_shadow = 0",
        (trace_id,),
    ).fetchone()
    if row is None:
        return ()
    family = FAMILIES.get(row["entry_point"], (row["entry_point"],))
    marks = ", ".join("?" for _ in family)
    own = ", ".join("?" for _ in OWN_COMMANDS)
    rows = conn.execute(
        f"SELECT {_COLUMNS} FROM traces WHERE entry_point IN ({marks}) "  # noqa: S608 - constant columns, placeholders
        "AND parent_id IS NULL AND is_bootstrap = 0 AND is_shadow = 0 AND ts >= ? AND ts <= ? "
        f"AND coalesce(executed, '') NOT IN ({own}) "
        "AND coalesce(executed, '') NOT LIKE 'maintenance.%' "
        "AND json_extract(implicit_signals, '$.compare') IS NULL "
        "ORDER BY ts DESC LIMIT ?",
        [*family, float(row["ts"]) - LOOKBACK_S, float(row["ts"]), *OWN_COMMANDS, MAX_ROWS],
    ).fetchall()
    turns: list[Turn] = []
    newer: float | None = None
    for found in rows:
        turn = _turn(found)
        if not turns and turn.trace_id != trace_id:
            continue  # rows of the same moment newer than the turn itself
        if newer is not None and newer - turn.ts > GAP_S:
            break
        if turn.executed in (RESET, RESUME):
            break
        turns.append(turn)
        newer = turn.ts
    return tuple(reversed(turns))


def resume_record(trace_id: str, *, entry_point: str, ts: float | None = None) -> Any:
    """The content-free row of "Continue this conversation": the words are fixed, the old turn
    is named by its id in decision_detail (forget reaches the old turn, never this row's words)."""
    from vesper.memory.traces import TraceRecord

    extra = {} if ts is None else {"ts": ts}
    return TraceRecord(entry_point=entry_point, raw_text=RESUME_WORDS, executed=RESUME,
                       outcome="executed", sensitivity="NORMAL",
                       decision_detail={"resumes": trace_id,
                                        "route_reason": "continue an earlier conversation"},
                       **extra)  # fmt: skip


# ------------------------------------------------------------------ the context
@dataclass(slots=True)
class Context:
    """What one model answer is given of the conversation, and the trace detail of it."""

    system: str | None  # the note of related earlier exchanges, or None
    pairs: tuple[dict[str, str], ...]  # this conversation's turns, as user/assistant messages
    current: tuple[str, ...] = ()  # trace ids of this conversation's turns given (words or note)
    shown: tuple[str, ...] = ()  # of those, the ones whose words were given
    results: tuple[str, ...] = ()  # of those, runs whose result was given as words (local only)
    earlier: tuple[str, ...] = ()  # trace ids of the earlier exchanges given
    similarity: tuple[float, ...] = ()  # each earlier exchange's cosine to this question
    withheld: int = 0  # turns given only as a note: their words stay on this machine
    dropped: int = 0  # turns of this conversation left out for their number or size
    local: bool = False  # every turn's words could be used (only the local model answers)
    earlier_mode: str = "hosted"
    reset_at: str | None = None
    chars: int = 0
    duration_ms: float = 0.0

    @property
    def used(self) -> bool:
        return bool(self.pairs or self.system)

    def as_trace_detail(self) -> dict[str, Any]:
        """Ids, counts and similarities: never a word of a turn."""
        return {
            "version": PROMPT_VERSION,
            "turns": list(self.current),
            "shown": len(self.shown),
            "results": len(self.results),
            "withheld": self.withheld,
            "dropped": self.dropped,
            "earlier": list(self.earlier),
            "similarity": [round(score, 3) for score in self.similarity],
            "related_at": RELATED,
            "local": self.local,
            "earlier_mode": self.earlier_mode,
            "reset_at": self.reset_at,
            "chars": self.chars,
        }


def cut(text: str, limit: int) -> str:
    """``text`` at most ``limit`` characters, cut at a word and marked as cut."""
    text = text.strip()
    if len(text) <= limit:
        return text
    piece = text[:limit]
    space = piece.rfind(" ")
    if space > limit * 0.6:
        piece = piece[:space]
    return piece.rstrip(" ,.;:") + " ..."


# An item's fields in the order a reader needs them: what it is called, how it is named, when,
# its state; everything else in its own order; an address last.
_FIRST = ("title", "name", "subject", "arxiv_id", "id", "repo", "number", "when", "start", "due",
          "date", "published", "status", "state", "from", "to")  # fmt: skip
_LAST = ("url", "link", "html_url")


def _said(value: Any, limit: int = FIELD_CHARS) -> str:
    """One value in words: a list of plain values joined, a mapping as "key: value" pairs."""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, dict):
        return cut("; ".join(f"{k}: {_said(v)}" for k, v in value.items() if _kept(v)), limit)
    if isinstance(value, list):
        return cut(", ".join(_said(v) for v in value if _kept(v)), limit)
    return cut(" ".join(str(value).split()), limit)


def _kept(value: Any) -> bool:
    return value is not None and value != "" and value != [] and value != {}


def _item(item: Any, limit: int) -> str:
    """One item of a list: its name first and bare, then its other fields, at most ``limit``."""
    if not isinstance(item, dict):
        return cut(_said(item), limit)
    keys = [k for k in _FIRST if _kept(item.get(k))]
    keys += [k for k in item if k not in _FIRST and k not in _LAST and _kept(item[k])]
    keys += [k for k in _LAST if _kept(item.get(k))]
    name = min(FIELD_CHARS, max(48, limit - 64))  # a long title leaves room for its id and date
    parts = [_said(item[k], name) if i == 0 and k in _FIRST[:3] else f"{k}: {_said(item[k])}"
             for i, k in enumerate(keys)]  # fmt: skip
    return cut("; ".join(parts), limit)


def result_words(text: str, limit: int = RESULT_CHARS) -> str:
    """What a capability returned (its row's ``output_text``, the result as JSON), as words for
    a model: a plain value as "key: value", a list of items numbered from 1 as the reader's
    ``$last.results[N]`` (at most ``RESULT_ITEMS``, each an equal share, its name first), the
    rest said by count. Text that is not JSON is given as written. Rules only, no model."""
    try:
        value = json.loads(text)
    except ValueError:
        return cut(text, limit)
    if not isinstance(value, dict):
        value = {"result": value}
    lines: list[str] = []
    lists = [(k, v) for k, v in value.items() if isinstance(v, list) and v
             and any(isinstance(i, dict) for i in v)]  # fmt: skip
    for key, item in value.items():
        if _kept(item) and all(key != k for k, _ in lists):
            lines.append(f"{key}: {_said(item)}")
    for key, items in lists:
        shown = items[:RESULT_ITEMS]
        share = max(80, (limit - sum(len(line) + 1 for line in lines)) // (len(shown) + 1))
        lines.append(f"{key} ({len(items)}):")
        lines += [f"{n}. {_item(item, share)}" for n, item in enumerate(shown, start=1)]
        if len(items) > len(shown):
            lines.append(f"... and {len(items) - len(shown)} more")
    return cut("\n".join(lines), limit)


def _may_go(local: bool, gate: Any) -> Callable[[Turn], bool]:
    """Whether a turn's words may be given: all of them to the local model; to a hosted one only
    words that left already and that the gate still rates NORMAL (each turn read once)."""
    read_already: dict[str, bool] = {}

    def may_go(turn: Turn) -> bool:
        if local:
            return True
        if not turn.left_already:
            return False
        if turn.trace_id not in read_already:
            read_already[turn.trace_id] = turn.normal_today(gate)
        return read_already[turn.trace_id]

    return may_go


def _messages(
    turns: Sequence[Turn], may_go: Callable[[Turn], bool]
) -> tuple[list[dict[str, str]], list[str]]:
    """The turns as strictly alternating user and assistant messages, and the ids whose words
    were given. A run of turns given only as notes becomes one short pair."""
    messages: list[dict[str, str]] = []
    shown: list[str] = []
    noted: list[str] = []  # the notes of a run of turns whose words are not given

    def flush_notes() -> None:
        if noted:
            question = NOT_SHOWN if len(noted) == 1 else NOT_SHOWN_MANY
            messages.extend(({"role": "user", "content": question},
                             {"role": "assistant", "content": " ".join(noted)}))  # fmt: skip
            noted.clear()

    for turn in turns:
        if not may_go(turn):
            noted.append(turn.what_vesper_did())
            continue
        flush_notes()
        shown.append(turn.trace_id)
        if turn.answered:
            answer = cut(turn.answer, ANSWER_CHARS)
        elif turn.ran:  # only the local model is ever given a run's words (``_may_go``)
            answer = f"{turn.what_vesper_did()} It returned:\n{result_words(turn.answer)}"
        else:
            answer = turn.what_vesper_did()
        messages.extend(({"role": "user", "content": cut(turn.question, QUESTION_CHARS)},
                         {"role": "assistant", "content": answer}))  # fmt: skip
    flush_notes()
    return messages, shown


def _fits(messages: Sequence[dict[str, str]], local: bool) -> bool:
    """Within the conversation's budget: CURRENT_CHARS, and for the local model LOCAL_TOKENS."""
    if sum(len(message["content"]) for message in messages) > CURRENT_CHARS:
        return False
    if not local:
        return True
    from vesper.capabilities.models.pagesummary import tokens_at_most  # pure: the local model's

    return tokens_at_most("\n".join(message["content"] for message in messages)) <= LOCAL_TOKENS


def given(
    turns: Sequence[Turn], *, local: bool, gate: Any
) -> tuple[list[dict[str, str]], list[str]]:
    """The turns as a model is given them, by the same rule as an answer's conversation: all the
    words to the local model; to a hosted one only words that left already and that the gate
    still rates NORMAL, the rest as notes of what vesper did (the reader's frame, talk plan U1)."""
    return _messages(turns, _may_go(local, gate))


def _vectors(conn: Any, ids: Sequence[str], model: str) -> dict[str, Any]:
    """The stored vectors of ``ids`` that ``model`` made (the session's embedder), unit length."""
    import numpy as np

    found: dict[str, Any] = {}
    for start in range(0, len(ids), 400):
        chunk = list(ids[start : start + 400])
        marks = ",".join("?" for _ in chunk)
        same = [
            row[0]
            for row in conn.execute(
                f"SELECT trace_id FROM trace_embeddings WHERE model = ? AND trace_id IN ({marks})",  # noqa: S608 - placeholders only
                [model, *chunk],
            )
        ]
        if not same:
            continue
        marks = ",".join("?" for _ in same)
        for row in conn.execute(
            f"SELECT trace_id, embedding FROM trace_vec WHERE trace_id IN ({marks})",  # noqa: S608 - placeholders only
            same,
        ):
            vector = np.frombuffer(row[1], dtype=np.float32)
            norm = float(np.linalg.norm(vector))
            if norm > 0:
                found[row[0]] = vector / norm
    return found


def related(
    conn: Any,
    candidates: Sequence[Turn],
    vector: Sequence[float] | None,
    model: str | None,
    *,
    threshold: float = RELATED,
    top: int = EARLIER_TOP,
    same: float = SAME,
    may_go: Callable[[Turn], bool] | None = None,
) -> list[tuple[Turn, float]]:
    """Of ``candidates``, the exchanges whose question is closest in meaning to this one, at
    ``threshold`` or above and under ``same`` (the same question again is the answer cache's),
    best first, at most ``top`` (one matrix product). ``may_go`` is asked of the closest only,
    until ``top`` of them may be given."""
    if vector is None or not model or not candidates:
        return []
    import numpy as np

    stored = _vectors(conn, [turn.trace_id for turn in candidates], model)
    kept = [turn for turn in candidates if turn.trace_id in stored]
    query = np.asarray(vector, dtype=np.float32)
    norm = float(np.linalg.norm(query))
    if not kept or norm == 0:
        return []
    scores = np.stack([stored[turn.trace_id] for turn in kept]) @ (query / norm)
    order = [i for i in np.argsort(-scores, kind="stable") if threshold <= scores[i] < same]
    found = ((kept[i], float(scores[i])) for i in order if may_go is None or may_go(kept[i]))
    return list(islice(found, top))


def earlier_note(found: Sequence[tuple[Turn, float]]) -> str:
    lines = [EARLIER_INTRO]
    for turn, _ in found:
        day = datetime.fromtimestamp(turn.ts).strftime("%Y-%m-%d")
        question = cut(turn.question, EARLIER_QUESTION_CHARS)
        answer = cut(turn.answer, EARLIER_ANSWER_CHARS)
        lines.append(f'- {day}: the person asked "{question}"; you answered: "{answer}"')
    return "\n".join(lines)


def assemble(
    conn: Any,
    *,
    entry_point: str,
    now: float,
    vector: Sequence[float] | None = None,
    vector_model: str | None = None,
    local: bool = False,
    settings: Settings | None = None,
    exclude: str | None = None,
    valid_fact_ids: frozenset[int] | None = None,
    gate: Any = None,
) -> Context | None:
    """The context for one model answer, or None when there is none to give (memory off, a
    front door with no conversation, or nothing said before). ``local``: only a model on this
    machine can answer, so every turn's words may be used. ``gate``: the request's egress gate
    (one of its own when none is given), which reads a turn's words again before they go."""
    started = time.perf_counter()
    settings = settings or read_settings()
    if not settings.enabled:
        return None
    sessions = settings.sessions if settings.earlier != "off" else 0
    found = read(
        conn, entry_point, now, sessions=sessions, exclude=exclude, valid_fact_ids=valid_fact_ids
    )
    if found is None:
        return None
    context = Context(None, (), local=local, earlier_mode=settings.earlier,
                      reset_at=found.reset_at)  # fmt: skip

    may_go = _may_go(local, gate or EgressGate(Redactor()))
    # 1. The conversation buffer: this conversation's last turns, oldest first. Past the
    # budget, the oldest go first, whole; what is left out may still come back by meaning.
    keep = max(0, settings.turns)
    turns = list(found.current[-keep:]) if keep else []
    older = list(found.current[: len(found.current) - len(turns)])
    while True:
        messages, shown = _messages(turns, may_go)
        if not turns or _fits(messages, local):
            break
        older.append(turns.pop(0))
    context.dropped = len(older)
    context.pairs = tuple(messages)
    context.current = tuple(turn.trace_id for turn in turns)
    context.shown = tuple(shown)
    given_words = set(shown)
    context.results = tuple(t.trace_id for t in turns if t.ran and t.trace_id in given_words)
    context.withheld = len(turns) - len(shown)

    # 2. The trace index: related exchanges from earlier conversations, and from this one's
    # turns older than the buffer, by meaning.
    may_use_earlier = settings.earlier == "hosted" or (settings.earlier == "local" and local)
    if may_use_earlier and vector is not None:
        candidates = [
            turn
            for group in (tuple(older), *found.earlier)
            for turn in group
            if turn.answered and (local or turn.left_already)
        ]
        hits = related(conn, candidates, vector, vector_model, may_go=may_go)
        if hits:
            context.system = earlier_note(hits)
            context.earlier = tuple(turn.trace_id for turn, _ in hits)
            context.similarity = tuple(score for _, score in hits)
    context.chars = sum(len(m["content"]) for m in context.pairs) + len(context.system or "")
    context.duration_ms = (time.perf_counter() - started) * 1000
    return context if context.used else None


# ------------------------------------------------------------------ a follow-up to an answer
# "Make it shorter", "say that again", "put that in a table", "now in Python", "another example":
# said right after a model's answer, they are about that answer. Measured 2026-10-16 (31 everyday
# follow-ups, today's rules, no context): 15 went to the wish list, 2 asked the person to pick a
# capability and one ("list the steps") dispatched reminders.list; only 13 reached a model. The
# router sends such words to a model, with the conversation, **only when the newest turn of this
# conversation is a model's answer** (``newest_answer``) and no capability dispatched: a pointer
# at the answer, a comparative ("shorter", "more formal"), more of the same, or the same in another
# language. Verbs that act on files, apps or people (open, send, delete, save, book, ...) are never
# read as one.
_POINTER = (
    r"(?:it|that|this|those|these|them|your\s+(?:answer|reply|response|explanation|list|code|"
    r"last\s+(?:answer|message|reply))|the\s+(?:answer|reply|response|explanation|above|"
    r"last\s+(?:one|answer|part|point|step|paragraph|line|message)|"
    r"(?:first|second|third|fourth|fifth|last|previous|next|other)\s+(?:one|point|part|step|"
    r"paragraph|line|option|example|idea|item|bit|section)|steps|points|list|code|examples?|"
    r"summary|grammar|spelling|wording|tone|formatting|structure|intro(?:duction)?|conclusion|"
    r"ending|title|story|poem|essay|letter|text)|points?\s+\d+|steps?\s+\d+|options?\s+\d+|"
    r"number\s+\d+|#\d+)"
)
_TRANSFORM = (
    r"(?:make|re-?write|rephrase|reword|paraphrase|translate|summari[sz]e|shorten|lengthen|"
    r"simplify|expand|elaborate(?:\s+on)?|explain|clarify|repeat|say|put|format|re-?format|list|"
    r"number|fix|correct|improve|polish|condense|trim|tighten|continue|finish|redo|refine|adjust|"
    r"tweak|edit|change|modify|break\s+down|split|organi[sz]e|structure|sort|rank|compare|describe|"
    r"write|give|show|turn|convert|go\s+(?:over|through)|walk\s+me\s+through|tell\s+me\s+about)"
)
_KINDS = (
    r"(?:examples?|analog(?:y|ies)|tips?|reasons?|options?|alternatives?|ideas?|variations?|"
    r"versions?|use[-\s]cases?|sources?|references?|questions?|practice\s+problems?|exercises?|"
    r"details?|steps?)"
)
_LANGUAGES = (
    r"(?:hindi|english|telugu|tamil|kannada|malayalam|marathi|bengali|gujarati|punjabi|urdu|"
    r"spanish|french|german|italian|portuguese|japanese|chinese|korean|arabic|russian|python|"
    r"java|javascript|typescript|c\+\+|c#|c|go|golang|rust|kotlin|swift|sql|bash|powershell|r|"
    r"matlab|ruby|php|scala|haskell|dart|julia)"
)
# Each alternative is a whole follow-up; <P> is a pointer at the answer, <K> a kind of thing to
# have more of, <L> a language, <T> a verb that changes text.
_FOLLOW_UP_FORMS = (
    # a reply to what was just said
    r"(?:yes|yeah|yep|yup|sure|ok(?:ay)?|please(?:\s+do)?|go\s+ahead|no|nope|nah|not\s+(?:really"
    r"|now)|no\s+thanks|thanks|thank\s+you(?:\s+(?:so|very)\s+much)?|great|cool|nice|perfect"
    r"|awesome|got\s+it|understood|i\s+see|makes\s+sense|interesting|wow|right|correct|exactly"
    r"|really|are\s+you\s+sure|is\s+that\s+(?:right|true|so)|how\s+so|why(?:\s+not)?"
    r"|what\s+do\s+you\s+mean)",
    # more of the same, or the same again
    r"continue|go\s+on|keep\s+going|carry\s+on|more|tell\s+me\s+more|say\s+more|and\s+then"
    r"|then\s+what|what\s+else|anything\s+else|what\s+next|what'?s\s+next|next|once\s+more"
    r"|one\s+more(?:\s+time)?|again|(?:do|say|answer|try|explain)\s+(?:it|that|this)\s+again"
    r"|repeat(?:\s+(?:that|it|please))?|come\s+again|elaborate|expand"
    r"|explain(?:\s+(?:more|further|again|better))?|clarify|simplify|summari[sz]e|briefly"
    r"|in\s+short|eli5|tl;?dr",
    # a comparative: "shorter", "make it more formal"
    r"(?:make\s+(?:it|that|this|them)\s+)?(?:a\s+bit\s+|a\s+little\s+|much\s+|even\s+|way\s+)?"
    r"(?:shorter|longer|simpler|easier|clearer|briefer|friendlier|funnier|nicer"
    r"|(?:more|less)\s+(?:concise|detailed|formal|casual|polite|professional|friendly|technical"
    r"|simple|clear|specific|fun|funny|creative|wordy|serious|positive))",
    # more detail, another example
    r"(?:give\s+me\s+|tell\s+me\s+|show\s+me\s+|share\s+|add\s+|write\s+|list\s+|provide\s+"
    r"|i\s+want\s+|i'?d\s+like\s+)?(?:some\s+|a\s+bit\s+|a\s+little\s+|much\s+)?more"
    r"(?:\s+(?:detail|details|info|information|examples?|context|depth|about\s+<P>|on\s+<P>))?",
    r"(?:give\s+me\s+|show\s+me\s+|share\s+|write\s+|list\s+|provide\s+|tell\s+me\s+|add\s+)?"
    r"(?:an|another|one\s+more|a\s+few|some|more|two|three|four|five|a\s+couple(?:\s+of)?)\s+"
    r"(?:more\s+)?<K>(?:\s+(?:of|for|about)\s+<P>)?",
    # the same in another language or way
    r"(?:in|into)\s+(?:simple|simpler|plain|easy|layman'?s?|other|fewer|more)\s+"
    r"(?:words|terms|english|language)",
    r"(?:in|into|using)\s+<L>",
    r"(?:what|how)\s+about\s+(?:in\s+)?<L>",
    r"(?:what|how)\s+about\s+<P>",
    r"(?:(?:do|make|write|show|explain)\s+)?(?:the\s+)?same(?:\s+thing)?\s+"
    r"(?:for|with|in|using|but)\s+[^.?!]{1,40}",
    r"explain\s+(?:it\s+|that\s+|this\s+)?like\s+i'?m\s+(?:five|5|a\s+(?:child|kid|beginner))",
    # a change to what was said, pointed at: "put that in a table", "expand on point 3"
    r"<T>\b[^.?!]{0,60}?\b<P>\b[^.?!]{0,60}",
)
FOLLOW_UP = re.compile(
    r"^(?:(?:and|so|now|also|then|but|ok(?:ay)?)\s+)*(?:"
    + "|".join(_FOLLOW_UP_FORMS)
    .replace("<P>", _POINTER)
    .replace("<K>", _KINDS)
    .replace("<L>", _LANGUAGES)
    .replace("<T>", _TRANSFORM)
    + r")(?:\s+(?:please|thanks|thank\s+you|vesper|now|again|too|as\s+well))*$",
    re.IGNORECASE,
)
# Verbs that act on files, applications, mail or people: never a follow-up to an answer, even
# with "it" ("send it to Ravi", "open it", "delete that", "turn it off").
_ACTS = re.compile(
    r"\b(?:open|close|send|e-?mail|mail|delete|remove|erase|run|play|install|download|upload|save|"
    r"print|move|rename|copy|book|buy|order|post|publish|tweet|share\s+(?:it|that|this)\s+(?:on|"
    r"with|to)|call|schedule|remind|start|stop|launch|kill|turn\s+(?:it|that|this|them)\s+"
    r"(?:on|off|up|down))\b",
    re.IGNORECASE,
)


def follows_up(text: str) -> bool:
    """The words read as a follow-up to an answer just given (only the form: whether an answer
    was just given is ``newest_answer``'s question)."""
    from vesper.core.parameters import courteous

    said = " ".join(courteous(text).split()).strip(" .!?,;:")
    if not said or len(said) > 160 or _ACTS.search(said):
        return False
    return FOLLOW_UP.match(said) is not None


def newest_answer(
    conn: Any, entry_point: str, now: float, *, exclude: str | None = None
) -> Turn | None:
    """This conversation's newest turn when it is a model's answer (what a follow-up is about),
    else None: a tool's run, a question asked back, "start a new conversation", nothing within
    ``GAP_S``, or a front door with no conversation. One indexed read."""
    family = FAMILIES.get(entry_point)
    if family is None:
        return None
    marks = ", ".join("?" for _ in family)
    own = ", ".join("?" for _ in OWN_COMMANDS)
    rows = conn.execute(
        f"SELECT {_COLUMNS} FROM traces WHERE entry_point IN ({marks}) "  # noqa: S608 - constant columns, placeholders
        "AND parent_id IS NULL AND is_bootstrap = 0 AND is_shadow = 0 AND ts >= ? AND ts <= ? "
        f"AND coalesce(executed, '') NOT IN ({own}) "
        "AND coalesce(executed, '') NOT LIKE 'maintenance.%' "
        "AND json_extract(implicit_signals, '$.compare') IS NULL "
        "ORDER BY ts DESC LIMIT 2",
        [*family, now - GAP_S, now, *OWN_COMMANDS],
    ).fetchall()
    newest = next((_turn(row) for row in rows if row["id"] != exclude), None)
    if newest is None or newest.executed == RESET:
        return None
    if newest.executed == RESUME:  # just continued: the old conversation's last turn
        resumed = _resumes(conn, newest.trace_id)
        picked = conversation_until(conn, resumed) if resumed else ()
        newest = picked[-1] if picked else None
        if newest is None:
            return None
    return newest if newest.route == "model" and newest.answered else None


# ------------------------------------------------------------------ "start a new conversation"
NEW_CONVERSATION = re.compile(
    r"^\s*(?:(?:ok|okay|so|alright|vesper|hey\s+vesper|please|now),?\s+)*"
    r"(?:(?:let'?s|let\s+us|can\s+we|could\s+we|can\s+you|could\s+you|please|i\s+want\s+to|"
    r"i'?d\s+like\s+to)\s+)?"
    r"(?:(?:start|begin|open|have)\s+(?:a\s+)?(?:new|fresh|clean)\s+(?:conversation|chat|"
    r"session|topic)"
    r"|start\s+(?:over|afresh|fresh|again\s+from\s+scratch)"
    r"|(?:clear|reset|wipe)\s+(?:the\s+|our\s+|this\s+|your\s+)?(?:context|conversation|chat)"
    r"(?:\s+(?:context|history))?"
    r"|(?:new|fresh)\s+(?:conversation|chat|session|topic))"
    r"(?:\s+(?:please|now|vesper))*\s*[.!?]*\s*$",
    re.IGNORECASE,
)
NEW_CONVERSATION_REPLY = (
    "Okay, a fresh conversation. What we said before this won't be used as context from here "
    "on; it stays in your history (`vesper forget` deletes a request)."
)


def starts_new_conversation(text: str) -> bool:
    return NEW_CONVERSATION.match(text) is not None


__all__ = [
    "FAMILIES", "FOLLOW_UP", "GAP_S", "NEW_CONVERSATION_REPLY", "PROMPT_VERSION", "RELATED",
    "RESET", "RESUME", "Context", "Conversations", "Settings", "Turn", "assemble",
    "conversation_until", "cut", "earlier_note", "follows_up", "newest_answer", "read",
    "read_settings", "related", "resume_record", "starts_new_conversation", "write_settings",
]  # fmt: skip
