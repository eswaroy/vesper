"""The corpus retrieval slice: `vesper eval --corpus` (Phase 5, deliverables 3-7).

The slice (``golden/corpus.yaml``) asks questions of a corpus built from this repository's
**committed** ``documents/`` and three code packages at ``HEAD`` (``git archive``, through the
project-local git: never ``PATH``). The corpus is indexed into a scratch store under
``data/eval/corpus/``, cached by the content's git tree and the embedder, so a second run costs
seconds; a new embedder or a new commit builds its own.

What is reported, per retrieval mode (BM25 alone, dense alone, both fused, fused and reranked):

- **recall@1 and recall@k** (k = 5): an answering chunk at rank 1, or anywhere in the top k;
- **MRR@10**: the mean of 1/rank of the first answering chunk in the top 10 (0 when none);
- **unanswerable entries**: an entry no chunk in the whole corpus answers is a mistake in the
  slice, reported apart and never counted as a retrieval miss;
- latency per stage, p50 and p95 (reported with the machine's power state, which throttles).

Negatives (``expect: none``) are not scored here; deliverable 7 reads them.
"""

import hashlib
import io
import re
import statistics
import subprocess
import tarfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

SLICE = Path(__file__).parent / "golden" / "corpus.yaml"
SCOPE = ("documents", "src/vesper/core", "src/vesper/safety", "src/vesper/memory")
MODES = ("bm25", "dense", "hybrid")


@dataclass(frozen=True, slots=True)
class SliceEntry:
    id: str
    question: str
    contains: tuple[str, ...] = ()
    file: str | None = None
    negative: bool = False

    def answered_by(self, path: str, title: str, text: str) -> bool:
        if self.negative:
            return False
        if self.file and self.file.lower() not in path.replace(chr(92), "/").lower():
            return False
        haystack = f"{title}\n{text}".lower()
        return all(phrase.lower() in haystack for phrase in self.contains)


@dataclass(slots=True)
class ModeResult:
    mode: str
    ranks: dict[str, int | None] = field(default_factory=dict)  # entry -> first answering rank
    timings: dict[str, list[float]] = field(default_factory=dict)

    def recall(self, k: int) -> float:
        scored = list(self.ranks.values())
        return sum(1 for r in scored if r is not None and r <= k) / max(1, len(scored))

    def mrr(self, depth: int = 10) -> float:
        scored = list(self.ranks.values())
        return sum(1 / r for r in scored if r is not None and r <= depth) / max(1, len(scored))

    def latency(self) -> dict[str, tuple[float, float]]:
        return {
            stage: (statistics.median(values), _p95(values))
            for stage, values in self.timings.items()
            if values
        }


def load_slice(path: Path = SLICE) -> tuple[list[SliceEntry], int]:
    """The entries and k. The commit the corpus is built from is ``slice_commit``."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    entries = []
    for item in data["entries"]:
        entries.append(
            SliceEntry(
                id=item["id"],
                question=item["question"],
                contains=tuple(item.get("contains", ())),
                file=item.get("file"),
                negative=item.get("expect") == "none",
            )
        )
    ids = [e.id for e in entries]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate entry ids in the corpus slice")
    return entries, int(data.get("k", 5))


def slice_commit(path: Path = SLICE) -> str:
    """The commit whose tree is the slice's corpus (pinned: HEAD moves, the slice must not)."""
    return str(yaml.safe_load(path.read_text(encoding="utf-8")).get("commit") or "HEAD")


def tree_id(repo: Path, commit: str = "HEAD") -> str:
    """The git tree of the slice's scope at ``commit``: its content, in one hash."""
    git = _git()
    listing = subprocess.run(
        [str(git), "-C", str(repo), "ls-tree", "-r", commit, "--", *SCOPE],
        capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    return hashlib.sha256(listing.encode()).hexdigest()[:16]


def materialise(repo: Path, target: Path, commit: str = "HEAD") -> int:
    """Write the scope's files at ``commit`` under ``target``. Returns how many."""
    git = _git()
    archive = subprocess.run(
        [str(git), "-C", str(repo), "archive", "--format=tar", commit, "--", *SCOPE],
        capture_output=True, check=True,
    ).stdout  # fmt: skip
    count = 0
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        for member in tar.getmembers():
            if not member.isfile():
                continue
            relative = Path(member.name)
            if relative.is_absolute() or ".." in relative.parts:
                continue  # never outside the target, whatever the archive says
            destination = target / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            source = tar.extractfile(member)
            if source is not None:
                destination.write_bytes(source.read())
                count += 1
    return count


def build(
    repo: Path, cache_dir: Path, embedder: Any, gate: Any, *, log: Callable[[str], None] = print
) -> Path:
    """The slice corpus (at the slice's pinned commit) for this embedder, indexed once, cached."""
    from vesper.memory.corpus.chunkers import CHUNKER_VERSION
    from vesper.memory.corpus.indexer import Indexer
    from vesper.memory.corpus.store import CorpusStore

    commit = slice_commit()
    tree = tree_id(repo, commit)
    safe_model = re.sub(r"[^A-Za-z0-9_.-]+", "_", embedder.model_name)[:60]
    # The readers' version is part of the key (Phase 5 review): a chunker change would
    # otherwise be measured on the chunks the old readers made.
    store_path = cache_dir / f"{safe_model}-{tree}-c{CHUNKER_VERSION}.sqlite"
    source = cache_dir / f"src-{tree}"
    if not source.is_dir():
        log(f"writing the slice's files at {commit} ({tree}) ...")
        files = materialise(repo, source, commit)
        log(f"  {files} committed files")
    if store_path.is_file():
        return store_path
    log(f"indexing the slice corpus with {embedder.model_name} (once per commit and embedder) ...")
    started = time.perf_counter()
    with CorpusStore(store_path) as store:
        for folder in SCOPE:
            store.add_source((source / folder).resolve())
        report = Indexer(store, embedder, gate).run()
    log(f"  {report.chunks_added} chunks in {time.perf_counter() - started:.0f} s")
    return store_path


def answerable(store: Any, entries: Sequence[SliceEntry]) -> dict[str, bool]:
    """Whether any chunk in the whole corpus answers each entry (a slice check, not a score)."""
    rows = store.conn.execute("SELECT source_path, title, text FROM corpus_chunks").fetchall()
    return {
        entry.id: any(entry.answered_by(r[0], r[1], r[2]) for r in rows)
        for entry in entries
        if not entry.negative
    }


def score(
    retriever: Any, entries: Sequence[SliceEntry], *, modes: Sequence[str] = MODES,
    reachable: dict[str, bool] | None = None, depth: int = 10, candidates: int | None = None,
) -> list[ModeResult]:  # fmt: skip
    """Each mode's first answering rank per entry, and its stage timings. ``candidates``: how many
    fused hits a reranker reads (default 20, the plan's); fewer also cuts what is ranked."""
    if candidates is not None:
        depth = min(depth, candidates)
    results = []
    for mode in modes:
        outcome = ModeResult(mode)
        for entry in entries:
            if entry.negative or (reachable is not None and not reachable.get(entry.id)):
                continue
            found = retriever.search(
                entry.question, k=depth, candidates=candidates or max(depth, 20),
                use_bm25=mode != "dense", use_dense=mode != "bm25",
            )  # fmt: skip
            outcome.ranks[entry.id] = next(
                (rank for rank, hit in enumerate(found.hits, start=1)
                 if entry.answered_by(hit.source_path, hit.title, hit.text)),
                None,
            )  # fmt: skip
            for stage, ms in found.timings.items():
                outcome.timings.setdefault(stage, []).append(ms)
        results.append(outcome)
    return results


def format_results(
    results: Sequence[ModeResult], k: int, *, unanswerable: Sequence[str], header: str
) -> str:
    lines = [header, f"  {'mode':14} recall@1  recall@{k}  MRR@10   entries"]
    for result in results:
        lines.append(
            f"  {result.mode:14} {result.recall(1) * 100:6.1f}%  {result.recall(k) * 100:6.1f}%"
            f"   {result.mrr():.3f}   {len(result.ranks)}"
        )
    for result in results:
        stages = ", ".join(
            f"{stage} p50 {p50:.1f} / p95 {p95:.1f} ms"
            for stage, (p50, p95) in result.latency().items()
        )
        lines.append(f"  {result.mode} latency: {stages}")
    best = results[-1] if results else None
    if best is not None:
        missed = [e for e, r in best.ranks.items() if r is None or r > k]
        if missed:
            lines.append(f"  not in the top {k} ({best.mode}): {', '.join(missed)}")
    if unanswerable:
        lines.append(
            "  slice errors (no chunk anywhere answers them; not counted): "
            + ", ".join(unanswerable)
        )
    return "\n".join(lines)


def _git() -> Path:
    from vesper.core.binaries import resolve_binary

    return resolve_binary("git")


def _p95(values: Sequence[float]) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, round(0.95 * len(ordered)) - 1))]


# ------------------------------------------------------------------ the exit, live
def live_answers(
    store: Any, embedder: Any, runtime: Any, entries: Sequence[SliceEntry], *,
    pace_s: float = 4.5, sleep: Callable[[float], None] = time.sleep,
) -> list[dict[str, Any]]:  # fmt: skip
    """Each question through the real gate and a real grounded answer (core/grounded.py).

    Per entry: whether the gate let it through, how the answer ended, whether it **cites an
    excerpt that answers the entry** (the grounding measure: the phrases are in what it cited)
    and whether **its own text holds the facts** (stricter: a correct paraphrase can miss it).
    ``pace_s`` keeps under the free tier's per-minute limits, as --live-understanding does.
    """
    from dataclasses import replace

    from vesper.core import grounded

    corpus = grounded.Corpus(store, embedder)
    rows: list[dict[str, Any]] = []
    for entry in entries:
        started = time.perf_counter()
        grounding = corpus.ground(entry.question)
        row: dict[str, Any] = {"id": entry.id, "negative": entry.negative, "gate": grounding.use}
        if grounding.use:
            found = grounded.answer(
                entry.question, grounding, providers=runtime.ladder,
                runtime_for=lambda rungs: replace(runtime, ladder=list(rungs)),
            )  # fmt: skip
            row["status"] = found.status
            row["cites_answer"] = any(
                entry.answered_by(hit.source_path, hit.title, hit.text) for hit in found.sources
            )
            text = found.text.lower()
            row["text_right"] = bool(entry.contains) and all(
                p.lower() in text for p in entry.contains
            )
        else:
            row["status"] = "gate_closed"
        row["ms"] = round((time.perf_counter() - started) * 1000)  # before the pause
        rows.append(row)
        if grounding.use:
            sleep(pace_s)
    return rows


def format_live(rows: Sequence[dict[str, Any]]) -> str:
    asked = [r for r in rows if not r["negative"]]
    general = [r for r in rows if r["negative"]]
    answered = [r for r in asked if r["status"] == "answered"]
    lines = [
        "the exit, live (each question through the gate and a verified grounded answer)",
        f"  questions the files answer   {len(asked)}",
        f"    gate let through           {sum(r['gate'] for r in asked)}",
        f"    answered from the files    {len(answered)}",
        f"    cites an answering excerpt {sum(r.get('cites_answer', False) for r in answered)}",
        f"    its text holds the facts   {sum(r.get('text_right', False) for r in answered)}",
        f"    said not in your files     {sum(r['status'] == 'not_found' for r in asked)}",
        "    failed                     "
        + str(sum(r["status"] in ("failed", "blocked") for r in asked)),
        f"  questions nothing answers    {len(general)}",
        f"    gate let through           {sum(r['gate'] for r in general)}",
        f"    answered from the files    {sum(r['status'] == 'answered' for r in general)}"
        "   (each a wrong use of the files)",
    ]
    times = sorted(r["ms"] for r in rows if r["gate"])
    if times:
        lines.append(
            f"  time when the files were asked: p50 {statistics.median(times):.0f} ms, "
            f"p95 {_p95(times):.0f} ms (the pause between questions is not counted)"
        )
    missed = [r["id"] for r in asked if not (r["status"] == "answered" and r.get("cites_answer"))]
    if missed:
        lines.append(f"  not answered from an answering excerpt: {', '.join(missed)}")
    return "\n".join(lines)
