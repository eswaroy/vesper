"""Hybrid retrieval (Phase 5, deliverable 4) and the corpus slice's scoring (eval/corpus.py).

Scratch folders and a deterministic fake embedder only. The fake makes texts that share words
share vector components, so "dense" behaves like a crude semantic match without a model.
"""

import hashlib
import re
from pathlib import Path

import pytest

from vesper.eval import corpus as slice_eval
from vesper.memory.corpus import sources
from vesper.memory.corpus.indexer import Indexer
from vesper.memory.corpus.retrieve import RRF_K, Retriever, bm25_query
from vesper.memory.corpus.store import CorpusError, CorpusStore
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate


class BagOfWords:
    """Each word lights one of 64 buckets; vectors are L2-normalised counts."""

    model_name = "bag-of-words@1"
    dim = 64

    def embed(self, texts):
        out = []
        for text in texts:
            vector = [0.0] * self.dim
            for word in re.findall(r"[a-z0-9]+", text.lower()):
                vector[int(hashlib.sha256(word.encode()).hexdigest(), 16) % self.dim] += 1.0
            norm = sum(v * v for v in vector) ** 0.5 or 1.0
            out.append([v / norm for v in vector])
        return out


@pytest.fixture(autouse=True)
def no_appdata_rule_for_tmp_path(monkeypatch):
    monkeypatch.setattr(sources, "program_folders", lambda: [])


@pytest.fixture
def indexed(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "decisions.md").write_text(
        "# Project\n\n## Storage\n\nWe decided on SQLite with WAL mode for the index.\n\n"
        "## Retrieval\n\nHybrid: BM25 plus dense vectors, fused by reciprocal rank.\n\n"
        "## Budget\n\nThe monthly cap is twenty dollars.\n",
        encoding="utf-8",
    )
    (root / "errors.txt").write_text("ERR_CONN_REFUSED_4471 happened twice on Monday.\n", "utf-8")
    (root / "private.md").write_text("# Health\n\nMy blood pressure readings.\n", "utf-8")
    store = CorpusStore(tmp_path / "c.sqlite")
    store.add_source(root.resolve())
    store.add_source((root / "private.md").resolve(), kind="local_only")
    embedder = BagOfWords()
    Indexer(store, embedder, EgressGate(Redactor())).run()
    yield store, embedder, root.resolve()
    store.close()


def test_bm25_query_quotes_every_word_and_drops_stopwords():
    assert bm25_query("what did I decide about the WAL mode?") == '"wal" OR "mode"'
    assert bm25_query('a "quoted" AND OR NEAR(x)') == '"quoted" OR "near" OR "x"'
    assert bm25_query("what is it") is None


def test_an_exact_identifier_is_found_by_bm25(indexed):
    store, embedder, _ = indexed
    found = Retriever(store, embedder).search("ERR_CONN_REFUSED_4471", k=3)
    assert found.hits[0].title == "errors.txt > line 1"
    assert found.hits[0].bm25_rank == 1


def test_hybrid_fuses_both_lists_by_reciprocal_rank(indexed):
    store, embedder, _ = indexed
    found = Retriever(store, embedder).search("which storage did we decide on sqlite", k=5)
    top = found.hits[0]
    assert "Storage" in top.title
    expected = sum(1 / (RRF_K + r) for r in (top.bm25_rank, top.dense_rank) if r is not None)
    assert top.score == pytest.approx(expected)
    assert set(found.timings) >= {"bm25", "embed", "dense", "fuse"}


def test_each_list_can_run_alone(indexed):
    store, embedder, _ = indexed
    retriever = Retriever(store, embedder)
    only_bm25 = retriever.search("monthly cap dollars", use_dense=False)
    assert only_bm25.dense_found == 0 and all(h.dense_rank is None for h in only_bm25.hits)
    only_dense = retriever.search("monthly cap dollars", use_bm25=False)
    assert only_dense.bm25_found == 0 and only_dense.hits


def test_hits_carry_the_columns_the_assembler_reads(indexed):
    store, embedder, root = indexed
    found = Retriever(store, embedder).search("blood pressure readings", k=5)
    private = next(h for h in found.hits if h.source_path.endswith("private.md"))
    assert private.local_only is True and private.sensitivity == "HIGH"
    detail = found.as_trace_detail()
    assert "blood" not in str(detail) and detail["hits"][0]["chunk"]


def test_a_reranker_reorders_the_candidates(indexed):
    store, embedder, _ = indexed

    class Prefers:
        model_name = "test-reranker"

        def score(self, query, passages):
            return [1.0 if "Budget" in p else 0.0 for p in passages]

    found = Retriever(store, embedder, reranker=Prefers()).search("sqlite storage", k=2)
    assert found.reranked and "Budget" in found.hits[0].title
    assert found.hits[0].rerank_score == 1.0 and "rerank" in found.timings


def test_a_query_from_another_embedder_is_refused(indexed):
    store, _, _ = indexed

    class Other(BagOfWords):
        model_name = "other@1"

    with pytest.raises(CorpusError, match="would not compare"):
        Retriever(store, Other())


def test_a_deleted_chunk_never_comes_back(indexed):
    store, embedder, root = indexed
    store.remove_files([str(root / "errors.txt")])
    found = Retriever(store, embedder).search("ERR_CONN_REFUSED_4471", k=5)
    assert all(not h.source_path.endswith("errors.txt") for h in found.hits)


# ------------------------------------------------------------------ the slice's scoring
def test_the_shipped_slice_loads_and_has_negatives():
    entries, k = slice_eval.load_slice()
    assert k == 5 and len(entries) >= 30
    assert any(e.negative for e in entries)
    assert all(e.contains for e in entries if not e.negative)


def test_an_entry_is_answered_only_by_a_chunk_holding_every_phrase():
    entry = slice_eval.SliceEntry("x", "q", contains=("SQLite", "WAL"), file="decisions.md")
    assert entry.answered_by("C:/p/decisions.md", "decisions.md > Storage", "sqlite with wal")
    assert not entry.answered_by("C:/p/other.md", "other.md", "sqlite with wal")
    assert not entry.answered_by("C:/p/decisions.md", "t", "sqlite only")


def test_scoring_ranks_and_unanswerable_entries(indexed):
    store, embedder, _ = indexed
    entries = [
        slice_eval.SliceEntry("hit", "what did we decide about sqlite storage", ("sqlite",)),
        slice_eval.SliceEntry("gone", "something absent", ("nowhere-in-corpus",)),
        slice_eval.SliceEntry("neg", "capital of australia", negative=True),
    ]
    reachable = slice_eval.answerable(store, entries)
    assert reachable == {"hit": True, "gone": False}
    (hybrid,) = slice_eval.score(Retriever(store, embedder), entries, modes=["hybrid"],
                                 reachable=reachable)  # fmt: skip
    assert hybrid.ranks == {"hit": 1} and hybrid.recall(1) == 1.0 and hybrid.mrr() == 1.0
    text = slice_eval.format_results([hybrid], 5, unanswerable=["gone"], header="h")
    assert "slice errors" in text and "gone" in text


def test_the_slice_can_rerank_fewer_candidates(indexed):
    store, embedder, _ = indexed

    class Counts:
        model_name = "counting"
        seen: list[int] = []

        def score(self, query, passages):
            self.seen.append(len(passages))
            return [0.0] * len(passages)

    ranker = Counts()
    entries = [slice_eval.SliceEntry("hit", "what did we decide about sqlite storage", ("sqlite",))]
    slice_eval.score(Retriever(store, embedder, reranker=ranker), entries, modes=["hybrid"],
                     candidates=2)  # fmt: skip
    assert ranker.seen and max(ranker.seen) <= 2


def test_materialise_never_writes_outside_its_folder(tmp_path, monkeypatch):
    import io
    import subprocess
    import tarfile

    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        for name in ("documents/a.md", "../escape.md"):
            data = b"x"
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))

    class Done:
        stdout = buffer.getvalue()

    monkeypatch.setattr(slice_eval, "_git", lambda: Path("git"))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: Done())
    target = tmp_path / "out"
    assert slice_eval.materialise(tmp_path, target) == 1
    assert (target / "documents" / "a.md").is_file()
    assert not (tmp_path / "escape.md").exists()


def test_the_live_exit_measure_counts_grounded_answers_and_closed_gates(indexed, monkeypatch):
    from dataclasses import dataclass, field
    from types import SimpleNamespace

    from vesper.core import grounded
    from vesper.core.cascade import Check

    store, embedder, _ = indexed
    # the counting is under test, not the gate: it opens for "sqlite" questions only
    monkeypatch.setattr(grounded, "needed", lambda r: ("sqlite" in r.query, "stub"))

    @dataclass
    class FakeRuntime:
        ladder: list = field(default_factory=lambda: [SimpleNamespace(tier="hosted")])

        def complete(self, messages, check, max_tokens=None):
            verdict = check("We decided on SQLite with WAL [1].")
            assert isinstance(verdict, Check) and verdict.passed, verdict.reason
            config = SimpleNamespace(executed_id="fake/model", tier="hosted")
            result = SimpleNamespace(succeeded=True, value=verdict.value, config=config,
                                     blocked=None, error=None)  # fmt: skip
            return SimpleNamespace(result=result, refused=None)

    entries = [
        slice_eval.SliceEntry("hit", "what did we decide about sqlite storage", ("sqlite",)),
        slice_eval.SliceEntry("neg", "zebra quasar xylophone", negative=True),
    ]
    rows = slice_eval.live_answers(store, embedder, FakeRuntime(), entries, sleep=lambda s: None)
    first, second = rows
    assert first["status"] == "answered" and first["cites_answer"] and first["text_right"]
    assert second["gate"] is False and second["status"] == "gate_closed"
    text = slice_eval.format_live(rows)
    assert "answered from the files    1" in text
