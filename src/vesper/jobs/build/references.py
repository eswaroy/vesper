"""A build's design, cited to the owner's library (P12). On this machine, and only when asked.

The owner's books never go to a hosted model or a coding agent, so nothing here reaches a prompt or
the agent's copy: the passages are found locally after the design is drafted, and written beside
the copy, in the workspace, for the owner to read before approving.
"""

import re
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

FILENAME = "REFERENCES.md"
MAX_ROWS = 8
_WORD = re.compile(r"[a-z][a-z-]{3,}")
_COMMON = frozenset(
    {
        "about",
        "also",
        "could",
        "does",
        "each",
        "from",
        "have",
        "into",
        "made",
        "make",
        "makes",
        "more",
        "most",
        "must",
        "only",
        "over",
        "should",
        "some",
        "than",
        "that",
        "them",
        "then",
        "they",
        "this",
        "used",
        "uses",
        "using",
        "what",
        "when",
        "which",
        "will",
        "with",
        "would",
        "your",
    }
)
MIN_SHARED = 2


def _words(text: str) -> set[str]:
    return set(_WORD.findall(text.lower())) - _COMMON


def gather(plan: dict[str, Any], design: dict[str, Any],
           find: Callable[[str], Sequence[Any]]) -> list[dict[str, Any]]:  # fmt: skip
    """The passage nearest each objective and decision, when it shares enough of their words."""
    asked = [o["text"] for o in plan.get("objectives", [])] + list(design.get("decisions", ()))
    rows: list[dict[str, Any]] = []
    seen: set[int] = set()
    for text in asked:
        for passage in find(text):
            if passage.chunk_no in seen or len(_words(text) & _words(passage.text)) < MIN_SHARED:
                continue
            seen.add(passage.chunk_no)
            rows.append({"for": text, "title": passage.title, "page": passage.page,
                         "passage": " ".join(passage.text.split())[:400]})  # fmt: skip
            break
        if len(rows) >= MAX_ROWS:
            break
    return rows


def render(rows: Sequence[dict[str, Any]]) -> str:
    note = "Found on this machine. None of it went to a model or to the coding agent."
    lines = ["# From your library", "", note, ""]
    for row in rows:
        where = f"{row['title']}, p. {row['page']}" if row["page"] else row["title"]
        lines += [f"## {row['for']}", "", f"> {row['passage']}", "", f"{where}", ""]
    return "\n".join(lines)


def write(workspace: Path, rows: Sequence[dict[str, Any]]) -> Path:
    path = workspace / FILENAME
    path.write_text(render(rows), encoding="utf-8")
    return path


def finder() -> Callable[[str], Sequence[Any]] | None:
    """Word search over the library, this machine only; None when there is no library yet."""
    from pathlib import Path as _Path

    from vesper.memory.knowledge import store as library
    from vesper.memory.knowledge.retrieve import Retriever

    if not _Path(library.default_path()).is_file():
        return None

    def find(text: str) -> Sequence[Any]:
        with library.KnowledgeStore(key=library.store_key()) as store:
            found = Retriever(store).search(text, k=1, ways=("bm25",), rerank=False)
        return found.passages

    return find
