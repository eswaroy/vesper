"""Taught papers and the owner's own writing, kept for the corpus (Phase 5, deliverable 9).

What the owner asked vesper to make is worth finding again: a paper it fetched and sectioned
(``paper.fetch``), the study notes it wrote to teach one (``notes.compose``), a document or a
deck it drafted (``doc.compose``, ``deck.compose``). Each lives in a run folder, which is pruned
after 90 days and which the corpus walker never reads (vesper's private folders). So the library
**copies** each such file into ``data/corpus/library/<trace id>/``, and the library folder is an
ordinary corpus source.

**Keyed by the trace that made it**, so it is never more than its trace:

- ``vesper forget`` of the request removes its library folder and the folder's chunks
  (``safety/retention.forget``), and every ``sync`` removes any folder whose trace has gone
  (forgotten or purged), so retention reaches the library without a second rule;
- only rows of the owner's own live use count (not imported history, not a shadow), that ran
  and verified (``outcome = executed``), at NORMAL sensitivity (the only level these
  capabilities accept), and only the result's own declared file (``artifact``);
- a copy is made once and never overwritten; the source is never changed.

This is the owner's **documents**, not their conversations: no request's words and no model
answer to a question enter the library (the deferred conversation-recall request, Phase 4
handover 4.17, is not answered by this).
"""

import json
import shutil
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.core import paths

# The capabilities whose result file is the owner's material, and why.
KEPT = {
    "paper.fetch": "a paper vesper fetched for you, in sections",
    "notes.compose": "study notes vesper wrote to teach a paper",
    "doc.compose": "a document vesper drafted for you",
    "deck.compose": "a presentation vesper drafted for you",
}
FIELDS = ("artifact",)  # the declared output file of each, by its spec's output_schema


def library_dir() -> Path:
    return paths.data_dir() / "corpus" / "library"


@dataclass(frozen=True, slots=True)
class Kept:
    trace_id: str
    capability: str
    source: Path  # the file in the run folder


@dataclass(slots=True)
class SyncReport:
    added: int = 0
    removed: int = 0  # folders whose trace has gone
    missing: int = 0  # rows whose file is no longer in its run folder
    outside: int = 0  # rows naming a file outside vesper's run folders: never copied


def candidates(conn: Any) -> list[Kept]:
    """The kept files the trace store names, oldest first (read-only on ``conn``)."""
    like = " OR ".join("executed LIKE ?" for _ in KEPT)
    rows = conn.execute(
        "SELECT id, executed, output_text FROM traces WHERE parent_id IS NULL "  # noqa: S608
        "AND is_bootstrap = 0 AND is_shadow = 0 AND outcome = 'executed' "
        f"AND coalesce(sensitivity, 'NORMAL') = 'NORMAL' AND ({like}) ORDER BY ts",
        [f"{capability}@%" for capability in KEPT],
    ).fetchall()
    found: list[Kept] = []
    for trace_id, executed, output in rows:
        try:
            result = json.loads(output or "{}")
        except ValueError:
            continue
        if not isinstance(result, dict):
            continue
        for name in FIELDS:
            value = result.get(name)
            if isinstance(value, str) and value:
                found.append(Kept(trace_id, executed.split("@", 1)[0], Path(value)))
    return found


def sync(
    conn: Any,
    *,
    root: Path | None = None,
    trash: Callable[[str], None] | None = None,
    runs_root: Path | None = None,
) -> SyncReport:
    """Copy new kept files in; send folders whose trace has gone to the Recycle Bin."""
    root = root or library_dir()
    root.mkdir(parents=True, exist_ok=True)
    report = SyncReport()
    wanted = candidates(conn)
    live = {kept.trace_id for kept in wanted}
    runs = runs_root.resolve() if runs_root is not None else paths.data_dir().resolve() / "runs"
    for kept in wanted:
        folder = root / kept.trace_id
        target = folder / kept.source.name
        if target.exists():
            continue
        # Only a file vesper itself wrote into a run folder (Phase 5 review): a result naming
        # any other path is never copied, whatever a row says.
        try:
            inside = kept.source.resolve().is_relative_to(runs)
        except OSError:
            inside = False
        if not inside:
            report.outside += 1
            continue
        if not kept.source.is_file():
            report.missing += 1
            continue
        folder.mkdir(exist_ok=True)
        shutil.copy2(kept.source, target)  # never over an existing file: checked above
        report.added += 1
    gone = [f for f in root.iterdir() if f.is_dir() and f.name not in live]
    if gone:
        if trash is None:
            from send2trash import send2trash as trash  # every deletion recoverable
        for folder in gone:
            trash(str(folder))
            report.removed += 1
    return report


def forget(
    trace_ids: Iterable[str], *, root: Path | None = None, trash: Callable[[str], None]
) -> list[Path]:
    """The library folders of these requests, to the Recycle Bin (``vesper forget``)."""
    root = root or library_dir()
    removed = []
    for trace_id in trace_ids:
        folder = root / trace_id
        if folder.is_dir():
            trash(str(folder))
            removed.append(folder)
    return removed
