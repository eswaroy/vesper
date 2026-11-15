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
