"""Narrow explicit memory wording. No inference, semantic replacement or generated scope."""

import re
from contextlib import nullcontext
from dataclasses import dataclass

from vesper.memory.facts import FactError

_REPLACE = re.compile(
    r"^(?:replace\s+fact\s+#?(\d+)\s+with|correct\s+fact\s+#?(\d+)\s*:)\s*(.+)$", re.I
)
_THIS = re.compile(r"^for\s+this\s+project\b\s*[:,]?\s*(.+)$", re.I)
_NAMED = re.compile(r"^for\s+(?:the\s+)?project\s+([^:]+):\s*(.+)$", re.I)


@dataclass(frozen=True)
class Statement:
    text: str
    project_id: int | None = None
    fact_key: str = ""
    replaces: int | None = None


def active_project_id() -> int | None:
    """The project whose facts the request may use. In a mode (core/modes.py): ``global`` uses
    no project's, ``project:NAME`` that one's, whichever is active."""
    from vesper.core.modes import memory_scope
    from vesper.memory.projects import open_if_any, store_key

    scope = memory_scope()
    if scope == "global":
        return None
    store = open_if_any(key=store_key())
    if store is None:
        if scope and scope.startswith("project:"):
            raise FactError(f"the mode's project {scope[8:]} is not kept (vesper projects)")
        return None
    with store:
        if scope and scope.startswith("project:"):
            named = store.find(scope[8:])
            if named is None:
                raise FactError(f"the mode's project {scope[8:]} is not kept (vesper projects)")
            return named.id
        project = store.active()
        if (
            project is None
            and store.conn.execute("SELECT 1 FROM state WHERE key = 'active'").fetchone()
        ):
            raise FactError("the active project is missing or invalid; select the scope again")
    return project.id if project else None


def parse(text: str) -> Statement:
    text = " ".join(text.split())
    correction = _REPLACE.fullmatch(text)
    if correction:
        number = int(correction[1] or correction[2])
        if number < 1:
            raise FactError("give a positive fact ID to correct")
        return Statement(correction[3], replaces=number)
    if re.search(
        r"\b(?:replace[sd]?|correct|earlier|previous)\b.*\b(?:preference|fact|one)\b"
        r"|\b(?:preference|fact)\b.*\breplaces\b",
        text,
        re.I,
    ):
        raise FactError("which fact ID should this replace? Inspect `vesper memory` first")
    project_id = None
    if found := _THIS.fullmatch(text):
        project_id = active_project_id()
        if project_id is None:
            raise FactError(
                "which project? Select or name a project before keeping this preference"
            )
        text = found[1]
    elif found := _NAMED.fullmatch(text):
        from vesper.memory.projects import open_if_any, store_key

        store = open_if_any(key=store_key())
        with store if store is not None else nullcontext(None) as opened:
            project = opened.find(found[1]) if opened is not None else None
        if project is None:
            raise FactError("which project? The named project is not registered")
        project_id, text = project.id, found[2]
    elif re.match(r"^for\s+(?:the\s+|this\s+)?project\b", text, re.I):
        raise FactError("name the scope explicitly: for project NAME: STATEMENT")
    key = (
        "reports.format"
        if re.search(r"\breports?\b", text, re.I)
        and re.match(r"(?:i\s+prefer|use|prefer)\b", text, re.I)
        else ""
    )
    return Statement(text, project_id, key)
