"""`vesper eval --personal-memory`: does vesper remember the right thing? (P0, then P6.)

``golden/personal_memory.yaml`` holds one invented owner's six months of conversations and 250
questions. The turns are written to a scratch trace store and indexed with the real embedder into
a scratch conversations index (nothing of the owner's is read). Per question this measures
retrieval only, never a model:

- **extraction, temporal**: the turn holding the answer is in the top 5;
- **multi_session**: every turn of the thread is in the top 5 (and, reported beside it, any one);
- **update**: the newest statement is in the top 5, and ranks above every stale one;
- **abstention, intrusion**: nothing should be surfaced. "Found" is the existing rule's bar
  (``core/past.FOUND_DISTANCE``); "surfaced" is ``conversation_memory.RELATED``'s, the bar for
  context that needs no cue. Lower is better for both.

Date-aware reading is scored by ``recall_at``; the baseline's retriever has none, so a temporal
question is answered by meaning alone, which is the gap P6 closes.
"""

import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

SLICE = Path(__file__).parent / "golden" / "personal_memory.yaml"
SPENT_V2 = Path(__file__).parent / "golden" / "personal_memory_v2.yaml"  # used to fix code in P6
FRESH = Path(__file__).parent / "golden" / "personal_memory_v3.yaml"
K = 5
CATEGORIES = ("extraction", "multi_session", "temporal", "update", "abstention", "intrusion")


def load_slice(path: Path = SLICE) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _fill_store(data: dict[str, Any], traces: Path) -> tuple[dict[str, str], dict[str, float]]:
    """Writes every turn as a past request; returns tag -> trace id, and trace id -> its time."""
    from vesper.memory.traces import TraceRecord, TraceWriter

    ids: dict[str, str] = {}
    times: dict[str, float] = {}
    with TraceWriter(traces) as writer:
        for session in data["sessions"]:
            for turn in session["turns"]:
                record = TraceRecord(
                    entry_point=session["front"], raw_text=turn["q"], output_text=turn["a"],
                    outcome="answered", is_bootstrap=False,
                    ts=datetime.fromisoformat(turn["at"]).timestamp(),
                )  # fmt: skip
                if "tag" in turn:
                    ids[turn["tag"]] = record.id
                times[record.id] = record.ts
                writer.submit(record)
    return ids, times


def score_one(
    question: dict[str, Any], paths: list[str], paths_of: dict[str, str]
) -> dict[str, Any]:
    """One question's result, from the ranked paths the retriever gave."""
    gold = [paths_of[tag] for tag in question["gold"]]
    stale = [paths_of[tag] for tag in question.get("stale", ())]
    in_top = [p for p in gold if p in paths]
    category = question["category"]
    if category == "multi_session":
        hit = len(in_top) == len(gold)
    elif category == "update":
        hit = bool(in_top) and all(
            s not in paths or paths.index(in_top[0]) < paths.index(s) for s in stale
        )
    else:
        hit = bool(in_top)
    return {"category": category, "hit": hit, "any": bool(in_top)}


def score(
    embedder: Any, gate: Any, *, path: Path = SLICE, with_recall: bool = False
) -> dict[str, Any]:
    """The hybrid retriever (the same one ``core/past.py`` uses); with ``memory/recall.py`` (P6)
    when asked, each question answered as of its own ``asked_at``."""
    from vesper.core.past import FOUND_DISTANCE
    from vesper.memory import conversation_memory as context
    from vesper.memory import recall
    from vesper.memory import sqlite as db
    from vesper.memory.corpus import conversations
    from vesper.memory.corpus.retrieve import Retriever
    from vesper.memory.corpus.store import CorpusStore

    data = load_slice(path)
    surfaced_at = 1 - context.RELATED
    rows: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="vesper-personal-memory-") as folder:
        traces = Path(folder) / "traces.sqlite"
        ids, times = _fill_store(data, traces)
        conn = db.connect(traces, read_only=True)
        try:
            with CorpusStore(Path(folder) / "conversations.sqlite") as store:
                report = conversations.sync(store, conn, embedder, gate)
                retriever = Retriever(store, embedder)
                paths_of = {tag: conversations.path_of(trace) for tag, trace in ids.items()}

                def ts_of(source_path: str) -> float | None:
                    return times.get(conversations.trace_of(source_path) or "")

                for question in data["questions"]:
                    if with_recall:
                        now = datetime.fromisoformat(question["asked_at"])
                        found = recall.search(retriever, question["words"], now, ts_of, k=K)
                    else:
                        found = retriever.search(question["words"], k=K)
                    paths = [hit.source_path for hit in found.hits]
                    row = score_one(question, paths, paths_of)
                    best = min(
                        (h.dense_distance for h in found.hits if h.dense_distance is not None),
                        default=None,
                    )
                    row["found"] = best is not None and best <= FOUND_DISTANCE
                    row["surfaced"] = best is not None and best <= surfaced_at
                    rows.append(row)
        finally:
            conn.close()
    return {"slice_version": data["version"], "turns": report.turns, "chunks": report.chunks_added,
            **summarize(rows)}  # fmt: skip


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    categories: dict[str, dict[str, int]] = {}
    for name in CATEGORIES:
        mine = [r for r in rows if r["category"] == name]
        categories[name] = {
            "total": len(mine),
            "hit": sum(r["hit"] for r in mine),
            "any": sum(r["any"] for r in mine),
            "found": sum(r["found"] for r in mine),
            "surfaced": sum(r["surfaced"] for r in mine),
        }
    return {"categories": categories}


def format_results(found: dict[str, Any]) -> str:
    lines = [f"personal memory slice v{found['slice_version']} (synthetic; retrieval only): "
             f"{found['turns']} turns, {found['chunks']} chunks"]  # fmt: skip
    for name in CATEGORIES:
        c = found["categories"][name]
        if name in ("abstention", "intrusion"):
            lines.append(f"  {name:14} wrongly found {c['found']}/{c['total']}, "
                         f"surfaced with no cue {c['surfaced']}/{c['total']}")  # fmt: skip
        elif name == "multi_session":
            lines.append(f"  {name:14} every turn in the top {K}: {c['hit']}/{c['total']}, "
                         f"at least one: {c['any']}/{c['total']}")  # fmt: skip
        else:
            lines.append(f"  {name:14} recall@{K}: {c['hit']}/{c['total']}")
    return "\n".join(lines)
