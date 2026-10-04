"""`vesper eval --conversations`: finding past conversations (golden/conversations.yaml).

Synthetic turns are written to a scratch trace store as past conversations and indexed with
the real embedder into a scratch conversations index (nothing of the owner's is read); then:

- **the cue** (``core/past.asks_about_the_past``): read as about the past for every recall
  question, and for none of the golden set's general questions, the corpus slice's questions
  about the owner's files, or the facts slice's questions;
- **retrieval**: the turn a recall question is about, at rank 1 and in the top 5;
- **the found distance**: the closest turn's distance, for questions the past answers and for
  questions about something never discussed (which must be told "not found"), at thresholds.
"""

import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

SLICE = Path(__file__).parent / "golden" / "conversations.yaml"
THRESHOLDS = (0.20, 0.225, 0.25, 0.275, 0.30, 0.325, 0.35, 0.375, 0.40)
_ENTRY = {"ChatGPT": "import:chatgpt", "Claude": "import:claude", "vesper": "cli"}


def cue_counts() -> dict[str, tuple[int, int]]:
    """(read as about the past, total) for each set of questions."""
    from vesper.core.past import asks_about_the_past
    from vesper.eval import corpus as corpus_slice

    data = yaml.safe_load(SLICE.read_text(encoding="utf-8"))
    golden = yaml.safe_load(
        (Path(__file__).parent / "golden" / "phase-1.yaml").read_text(encoding="utf-8")
    )
    facts = yaml.safe_load((Path(__file__).parent / "golden" / "facts.yaml").read_text("utf-8"))
    entries, _ = corpus_slice.load_slice()
    sets = {
        "recall questions": [q["q"] for q in data["questions"]],
        "golden set requests": [g["request"] for g in golden["entries"]],
        "corpus slice questions": [e.question for e in entries],
        "facts slice questions": [q["q"] for q in facts["questions"]],
    }
    return {name: (sum(map(asks_about_the_past, qs)), len(qs)) for name, qs in sets.items()}


def score(embedder: Any, gate: Any) -> dict[str, Any]:
    from vesper.memory import sqlite as db
    from vesper.memory.corpus import conversations
    from vesper.memory.corpus.retrieve import Retriever
    from vesper.memory.corpus.store import CorpusStore
    from vesper.memory.traces import TraceRecord, TraceWriter

    data = yaml.safe_load(SLICE.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="vesper-conversations-") as folder:
        traces = Path(folder) / "traces.sqlite"
        ids: dict[str, str] = {}
        with TraceWriter(traces) as writer:
            for key, turn in data["turns"].items():
                record = TraceRecord(
                    entry_point=_ENTRY[turn["source"]], raw_text=turn["question"],
                    output_text=turn["answer"], outcome="answered",
                    is_bootstrap=turn["source"] != "vesper",
                    ts=datetime.strptime(turn["day"], "%Y-%m-%d").timestamp(),
                )  # fmt: skip
                ids[key] = record.id
                writer.submit(record)
        conn = db.connect(traces, read_only=True)
        try:
            with CorpusStore(Path(folder) / "conversations.sqlite") as store:
                report = conversations.sync(store, conn, embedder, gate)
                retriever = Retriever(store, embedder)
                rows = []
                for question in data["questions"]:
                    found = retriever.search(question["q"], k=5)
                    paths = [hit.source_path for hit in found.hits]
                    want = None if question["turn"] == "none" else ids[question["turn"]]
                    rank = (paths.index(conversations.path_of(want)) + 1
                            if want and conversations.path_of(want) in paths else None)  # fmt: skip
                    best = min((h.dense_distance for h in found.hits
                                if h.dense_distance is not None), default=None)  # fmt: skip
                    rows.append({"q": question["q"], "answerable": want is not None,
                                 "rank": rank, "best": best})  # fmt: skip
        finally:
            conn.close()
    answerable = [r for r in rows if r["answerable"]]
    never = [r for r in rows if not r["answerable"]]
    return {
        "turns": report.turns,
        "chunks": report.chunks_added,
        "recall@1": sum(r["rank"] == 1 for r in answerable),
        "recall@5": sum(r["rank"] is not None for r in answerable),
        "answerable": len(answerable),
        "never": len(never),
        "thresholds": {
            t: (
                sum(r["best"] is not None and r["best"] <= t for r in answerable),
                sum(r["best"] is not None and r["best"] <= t for r in never),
            )
            for t in THRESHOLDS
        },  # fmt: skip
        "best_answerable": sorted(round(r["best"], 3) for r in answerable),
        "best_never": sorted(round(r["best"], 3) for r in never),
    }


def format_results(found: dict[str, Any], cues: dict[str, tuple[int, int]], current: float) -> str:
    lines = ["conversations slice v1 (synthetic turns, a scratch index)"]
    for name, (hit, total) in cues.items():
        lines.append(f"  cue: {name:24} read as about the past {hit}/{total}")
    lines.append(f"  retrieval: {found['turns']} turns, {found['chunks']} chunks; the turn asked "
                 f"about at rank 1 {found['recall@1']}/{found['answerable']}, "
                 f"in the top 5 {found['recall@5']}/{found['answerable']}")  # fmt: skip
    lines.append("  found distance: answerable found / never-discussed wrongly found")
    for threshold, (yes, wrong) in found["thresholds"].items():
        mark = "  <- in use" if abs(threshold - current) < 1e-9 else ""
        lines.append(f"    <= {threshold:.3f}: {yes}/{found['answerable']}  "
                     f"{wrong}/{found['never']}{mark}")  # fmt: skip
    lines.append(f"  closest turn, answerable: {found['best_answerable']}")
    lines.append(f"  closest turn, never discussed: {found['best_never']}")
    return "\n".join(lines)
