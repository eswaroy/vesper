"""The page's history (2026-11-15, documents/ui-next-level-plan.md section 9, slice UI3).

Read-only, a page at a time: the owner's own live requests (typed or spoken at any front door,
``core/feedback.PERSON``), newest first, with when, where it was asked, how it ended and what
ran, read from the trace store's own columns. Nothing here runs, re-approves or restores
anything: viewing an old request is reading a row. A forgotten or purged request is simply not
there, and asking for one after it went says so.

Searched by the words alone (a bounded, escaped LIKE over this machine's store: no index of
its own, no model, no suggestion). On the paired phone a request rated above NORMAL is "a
private request" and a search never matches it, so a match cannot tell its words either; the
laptop shows the owner's words as they were stored (masked and redacted already).
"""

from __future__ import annotations

import re
from typing import Any

from vesper.core.feedback import PERSON

PAGE = 30  # rows a page
MAX_WORDS = 100  # characters a search may be
WHERE = {  # where a request was asked, in the page's words
    "ui": "typed here",
    "ui_voice": "said here",
    "ui_remote": "typed on your phone",
    "ui_remote_voice": "said on your phone",
    "signal": "sent in Signal",
    "telegram": "sent in Telegram",
    "telegram_voice": "said in Telegram",
    "vscode": "typed in VS Code",
    "cli": "at the terminal",
    "shell": "at the terminal",
    "voice": "said to vesper voice",
    "hotkey": "in the hotkey window",
}
_COLUMNS = (
    "id, ts, raw_text, outcome, sensitivity, entry_point, executed, matched_capability, route"
)
_CURSOR = re.compile(r"(\d+(?:\.\d+)?)/([0-9a-f]{32})")


def page(conn: Any, *, before: str = "", words: str = "", phone: bool = False) -> dict[str, Any]:
    """One page of history, newest first, from ``conn`` (a read-only trace store connection).

    ``before`` is the cursor a previous page returned (its last row's time and id), so a page
    never repeats or skips a row when new requests arrive meanwhile."""
    words = " ".join(words.split())
    if len(words) > MAX_WORDS:
        raise ValueError(f"search words are at most {MAX_WORDS} characters")
    where = [
        "parent_id IS NULL",
        f"entry_point IN ({','.join('?' * len(PERSON))})",
        "(executed IS NULL OR executed NOT LIKE 'maintenance.%')",
    ]
    args: list[Any] = list(PERSON)
    if before:
        found = _CURSOR.fullmatch(before)
        if not found:
            raise ValueError("before is the cursor a page returned")
        where.append("(ts < ? OR (ts = ? AND id < ?))")
        args += [float(found.group(1)), float(found.group(1)), found.group(2)]
    if words:
        where.append("raw_text LIKE ? ESCAPE '\\'")
        args.append(f"%{_escaped(words)}%")
        if phone:  # a match must not tell a private request's words
            where.append("sensitivity = 'NORMAL'")
    clauses = " AND ".join(where)  # fixed clauses only: every value is a '?'
    sql = f"SELECT {_COLUMNS} FROM traces_live WHERE {clauses} ORDER BY ts DESC, id DESC LIMIT ?"  # noqa: S608
    rows = conn.execute(sql, (*args, PAGE + 1)).fetchall()
    more = len(rows) > PAGE
    rows = rows[:PAGE]
    items = [_item(row, phone=phone) for row in rows]
    last = rows[-1] if rows and more else None
    return {
        "items": items,
        "next": f"{last[1]!r}/{last[0]}" if last is not None else "",
        "searched": words,
    }


def _item(row: Any, *, phone: bool) -> dict[str, Any]:
    trace, ts, text, outcome, sensitivity, entry, executed, matched, route = row
    private = phone and sensitivity != "NORMAL"
    return {
        "trace": trace,
        "short": trace[:8],
        "at": ts,
        "words": "a private request" if private else (text or ""),
        "private": private,
        "where": WHERE.get(entry, entry),
        "entry": entry,
        "outcome": outcome or "",
        "ran": executed or "",
        "matched": matched or "",
        "route": route or "",
        "sensitivity": sensitivity or "",
    }


def _escaped(words: str) -> str:
    return words.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


__all__ = ["MAX_WORDS", "PAGE", "WHERE", "page"]


# ------------------------------------------------------------------ conversations (2026-11-15)
CONVERSATIONS_SHOWN = 8
ROWS_READ = 600  # the newest owner rows grouped into conversations: bounds the cost
TITLE_CHARS = 80
TURN_CHARS = 2_000  # an answer read back is cut here; the receipt has the rest


def conversations(conn: Any, *, phone: bool = False, limit: int = CONVERSATIONS_SHOWN
                  ) -> list[dict[str, Any]]:  # fmt: skip
    """The newest conversations, newest first: the owner's own live requests grouped as the
    conversation memory groups them (a front-door family, no 30 quiet minutes, a "start a new
    conversation" begins one), each titled by its first request's words (a private one on the
    phone is "a private conversation"), with its last turn's id to read it back by."""
    from vesper.memory.conversation_memory import FAMILIES, GAP_S, OWN_COMMANDS, RESET, RESUME

    marks = ",".join("?" * len(PERSON))
    own = ",".join("?" * len(OWN_COMMANDS))
    # The conversation memory's own filters (conversation_memory.read): vesper's own commands,
    # its maintenance and `vesper compare` are not turns, so a conversation never ends on one.
    rows = conn.execute(
        f"SELECT id, ts, raw_text, sensitivity, entry_point, executed FROM traces_live "  # noqa: S608
        f"WHERE parent_id IS NULL AND entry_point IN ({marks}) "
        f"AND coalesce(executed, '') NOT IN ({own}) "
        "AND coalesce(executed, '') NOT LIKE 'maintenance.%' "
        "AND json_extract(implicit_signals, '$.compare') IS NULL ORDER BY ts DESC LIMIT ?",
        (*PERSON, *OWN_COMMANDS, ROWS_READ),
    ).fetchall()
    open_groups: dict[tuple[str, ...], dict[str, Any]] = {}
    done: list[dict[str, Any]] = []
    for trace, ts, text, sensitivity, entry, executed in rows:
        family = FAMILIES.get(entry, (entry,))
        group = open_groups.get(family)
        if group is not None and (group["oldest"] - ts > GAP_S):
            done.append(open_groups.pop(family))
            group = None
        if executed in (RESET, RESUME):  # begins the newer conversation: an older one is next
            if group is not None:
                done.append(open_groups.pop(family))
            continue
        if group is None:
            group = {"last": trace, "at": ts, "oldest": ts, "turns": 0,
                     "first": (text, sensitivity), "entry": entry}  # fmt: skip
            open_groups[family] = group
        group["oldest"] = ts
        group["turns"] += 1
        group["first"] = (text, sensitivity)
    done.extend(open_groups.values())
    done.sort(key=lambda g: g["at"], reverse=True)
    shown = []
    for group in done[:limit]:
        text, sensitivity = group["first"]
        private = phone and sensitivity != "NORMAL"
        words = " ".join((text or "").split())
        title = (
            "a private conversation"
            if private
            else (words if len(words) <= TITLE_CHARS else words[: TITLE_CHARS - 1].rstrip() + "…")
        )
        shown.append({"last": group["last"], "at": group["at"], "began": group["oldest"],
                      "turns": group["turns"], "title": title or "(no words)",
                      "where": WHERE.get(group["entry"], group["entry"])})  # fmt: skip
    return shown


def conversation(conn: Any, trace: str, *, phone: bool = False) -> dict[str, Any]:
    """One conversation read back, oldest first, up to and including ``trace``: each turn's
    words and, when a model answered, its answer (cut at ``TURN_CHARS``). Read only: nothing in
    it can be run or approved again from here."""
    from vesper.memory.conversation_memory import conversation_until

    if not re.fullmatch(r"[0-9a-f]{32}", trace or ""):
        raise ValueError("give a request's full id")
    turns = conversation_until(conn, trace)
    if not turns:
        raise LookupError("that conversation is no longer in the store: forgotten or purged")
    shown = []
    for turn in turns:
        private = phone and turn.sensitivity != "NORMAL"
        answer = turn.answer if turn.answered else ""
        if len(answer) > TURN_CHARS:
            answer = answer[: TURN_CHARS - 1].rstrip() + "…"
        shown.append({
            "trace": turn.trace_id, "at": turn.ts, "where": WHERE.get(turn.entry_point,
                                                                       turn.entry_point),
            "words": "a private request" if private else turn.question,
            "answer": "" if private else answer, "private": private,
            "outcome": turn.outcome or "",
            "ran": (turn.executed or "") if not turn.answered else "",
        })  # fmt: skip
    return {"turns": shown, "last": trace}
