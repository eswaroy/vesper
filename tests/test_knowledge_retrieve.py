"""P4: finding the passage. Fixed vectors and a scratch store; no real model, no real library."""

import numpy as np
import pytest

from vesper.capabilities.tools import knowledge as tools
from vesper.core import knowledgewords
from vesper.memory.knowledge import context, rerank, retrieve, vectors
from vesper.memory.knowledge.retrieve import Retriever
from vesper.memory.knowledge.store import KnowledgeStore
from vesper.memory.knowledge.vectors import Matrix
from vesper.verify import checks as _registered  # noqa: F401 - registers the checks
from vesper.verify.checks import knowledge as checks


class Stub:
    model_name = "stub-2"

    def __init__(self, answers):
        self.answers = answers

    def embed(self, texts):
        return [self.answers[text] for text in texts]


def _unit(angle: float) -> list[float]:
    return [float(np.cos(angle)), float(np.sin(angle))]


def _add(store, title, chunks, *, domain=""):
    source = store.add_source(
        kind="book", title=title, sha256=title, origin="own", licence_class="open"
    )
    if domain:
        store.conn.execute("UPDATE kb_sources SET domain = ? WHERE id = ?", (domain, source))
    store.store_chunks(source, [
        {"text": text, "header": header, "sensitivity": "NORMAL", "may_leave": True,
         "type": kind, "pair_index": pair}
        for header, text, kind, pair in chunks
    ])  # fmt: skip
    store.set_status(source, "ready")
    rows = store.chunks_of(source)
    store.add_vectors([
        (row["chunk_no"], "stub-2", 2,
         np.asarray(_unit(0.1 * row["chunk_no"]), dtype=np.float32).tobytes())
        for row in rows
    ])  # fmt: skip
    return source, rows


@pytest.fixture
def store(tmp_path):
    with KnowledgeStore(tmp_path / "kb.sqlite") as kb:
        yield kb


def test_words_alone_still_search_when_the_matrix_will_not_fit(store, monkeypatch):
    _add(store, "Book", [("Book > One", "Gradient descent lowers a loss.", "prose", None)])
    monkeypatch.setattr(vectors, "free_gb", lambda: 0.5)
    found = Retriever(store, Stub({"gradient descent": _unit(0.1)}), matrix=Matrix()).search(
        "gradient descent"
    )
    assert found.words_only and "words only" in found.notes[0]
    assert found.passages and found.answerable is None


def test_the_rule_says_when_nothing_is_near(store, monkeypatch):
    monkeypatch.setattr(vectors, "free_gb", lambda: 8.0)
    _add(store, "Book", [("Book > One", "Gradient descent lowers a loss.", "prose", None)])
    near = Retriever(store, Stub({"q": _unit(0.1)}), matrix=Matrix()).search("q")
    far = Retriever(store, Stub({"q": _unit(0.1 + 1.4)}), matrix=Matrix()).search("q")
    assert near.answerable is True and near.best_cosine > retrieve.ANSWERABLE_COSINE
    assert far.answerable is False


def test_at_most_three_from_a_source_unless_one_was_named(store):
    chunks = [(f"Bishop > S{i}", f"Kernels and kernel methods part {i}.", "prose", None)
              for i in range(6)]  # fmt: skip
    _add(store, "Bishop", chunks)
    _add(store, "Murphy", [("Murphy > S", "Kernels again in another book.", "prose", None)])
    plain = Retriever(store, matrix=Matrix()).search("kernels", ways=("bm25",))
    named = Retriever(store, matrix=Matrix()).search("what are kernels in Bishop", ways=("bm25",))
    assert sum(p.title == "Bishop" for p in plain.passages) == 3
    assert len(named.passages) == 6 and {p.title for p in named.passages} == {"Bishop"}


def test_a_named_source_that_is_absent_is_said(store):
    _add(store, "Murphy", [("Murphy > S", "Kernels are similarity functions.", "prose", None)])
    found = Retriever(store, matrix=Matrix()).search("what are kernels in Bishop", ways=("bm25",))
    assert found.passages and "Bishop" in " ".join(found.notes)


def test_a_chapter_named_narrows_the_search(store):
    _add(store, "Book", [
        ("Book > Chapter 2 > A", "Entropy measures surprise.", "prose", None),
        ("Book > Chapter 3 > B", "Entropy returns in chapter three.", "prose", None),
    ])  # fmt: skip
    found = Retriever(store, matrix=Matrix()).search("entropy from chapter 3", ways=("bm25",))
    assert [p.header for p in found.passages] == ["Book > Chapter 3 > B"]


def test_my_physics_books_narrows_to_that_domain(store):
    _add(
        store,
        "Mechanics",
        [("M > S", "Energy is conserved here.", "prose", None)],
        domain="physics",
    )
    _add(
        store, "Finance", [("F > S", "Energy prices rose quickly.", "prose", None)], domain="money"
    )
    found = Retriever(store, matrix=Matrix()).search("energy in my physics books", ways=("bm25",))
    assert [p.title for p in found.passages] == ["Mechanics"]


def test_rrf_uses_the_papers_constant():
    assert retrieve.RRF_K == 60
    assert retrieve.rrf({"a": [7], "b": [7]})[7] == pytest.approx(2 / 61)


def test_query_analysis_only_labels_the_kind():
    assert retrieve.analyse("derive the ELBO").kind == "derivation"
    assert retrieve.analyse("gradient descent").kind == "general"


def test_a_reranker_file_that_differs_is_refused(tmp_path):
    pin = rerank.Pinned("x", "x", "m.onnx", "0" * 64)
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "m.onnx").write_bytes(b"not the pinned bytes")
    with pytest.raises(rerank.RerankerUnavailable):
        rerank.CrossEncoder(pin, folder=tmp_path)


def _passage(text, header="B > S", chunk=1):
    return retrieve.Passage(chunk, 1, "B", header, text, "prose", None, 1.0, "NORMAL", True, ())


def test_compression_keeps_whole_sentences_word_for_word():
    text = ("Cats sleep a lot. The gradient of the loss points uphill. Dogs bark at night. "
            "We step against the gradient to lower the loss.")  # fmt: skip
    kept = context.compress("gradient of the loss", [_passage(text)], budget_tokens=24)
    out = kept[0].text
    assert "gradient of the loss points uphill." in out and "Cats sleep" not in out
    for part in out.split(context.ELISION):
        assert part.strip() in text


def test_an_equation_is_never_cut():
    equation = "$$\\log p(x) \\geq \\mathbb{E}_q[\\log p(x,z) - \\log q(z)]$$"
    text = (
        f"Some filler words about nothing at all. The bound on the evidence is {equation} as shown."
    )
    kept = context.compress("bound on the evidence", [_passage(text)], budget_tokens=40)
    assert equation in kept[0].text


def test_a_protected_sentence_survives_the_budget():
    text = "Alpha is first. Beta is second and unrelated. Gamma holds the cited number 42."
    kept = context.compress("alpha", [_passage(text)], budget_tokens=12, protect=("number 42",))
    assert "Gamma holds the cited number 42." in kept[0].text


def test_compression_stays_inside_the_budget():
    sentences = " ".join(f"Sentence number {i} says something about loss." for i in range(200))
    kept = context.compress(
        "loss", [_passage(sentences), _passage(sentences, chunk=2)], budget_tokens=100
    )
    assert sum(context.tokens(p.text) for p in kept) <= 100


def test_a_proof_comes_with_its_theorem_when_there_is_room(store):
    _, rows = _add(store, "Book", [
        ("Book > T", "Theorem 1. Every bounded sequence has a limit point.", "theorem", None),
        ("Book > T", "Proof. Take nested intervals and halve them.", "proof", 0),
    ])  # fmt: skip
    theorem = _passage(rows[0]["text"], "Book > T", rows[0]["chunk_no"])
    grown = context.small_to_big(store, [theorem], budget_tokens=200)
    assert "Take nested intervals" in " ".join(p.text for p in grown)
    assert len(context.small_to_big(store, [theorem], budget_tokens=12)) == 1


@pytest.mark.parametrize("words, query", [
    ("what does my library say about the evidence lower bound?", "the evidence lower bound"),
    ("what do my books say about entropy", "entropy"),
    ("search my knowledge base for backpropagation", "backpropagation"),
    ("look up entropy in my library", "entropy"),
])  # fmt: skip
def test_the_words_that_search_the_library(words, query):
    assert knowledgewords.parse(words) == ("knowledge.search", {"query": query})


@pytest.mark.parametrize("words", [
    "what does my doctor say about entropy",
    "search the web for entropy",
    "search my files for entropy",
    "what is entropy",
    "find entropy in my notes",
])  # fmt: skip
def test_words_that_do_not_name_the_library_are_left_alone(words):
    assert knowledgewords.parse(words) is None


def _handler(store, monkeypatch, vector):
    monkeypatch.setattr(tools, "_store", lambda: _Open(store))
    monkeypatch.setattr(tools, "_embedder", lambda: Stub({"entropy": vector}))
    monkeypatch.setattr(vectors, "free_gb", lambda: 8.0)
    vectors.SHARED._held = None
    return tools.search("entropy")


class _Open:
    def __init__(self, store):
        self.store = store

    def __enter__(self):
        return self.store

    def __exit__(self, *_):
        return None


def test_the_tool_shows_passages_and_where_they_come_from(store, monkeypatch):
    _add(store, "Book", [("Book > Info", "Entropy measures surprise.", "prose", None)])
    out = _handler(store, monkeypatch, _unit(0.1))
    assert out["count"] == 1 and out["results"][0]["detail"] == "Entropy measures surprise."
    assert out["results"][0]["title"] == "Book > Info" and out["answerable"] is True


def test_the_tool_says_when_nothing_is_close(store, monkeypatch):
    _add(store, "Book", [("Book > Info", "Entropy measures surprise.", "prose", None)])
    out = _handler(store, monkeypatch, _unit(1.5))
    assert out["count"] == 0 and "Nothing in your library" in out["said"]


def test_the_check_refuses_a_passage_altered_after_the_search(store, monkeypatch):
    _add(store, "Book", [("Book > Info", "Entropy measures surprise.", "prose", None)])
    out = _handler(store, monkeypatch, _unit(0.1))
    monkeypatch.setattr(checks, "_open", lambda: _Open(store))
    good = checks.knowledge_passages_are_the_librarys(out, {}, None)
    out["results"][0]["detail"] = "Entropy is a made-up thing."
    bad = checks.knowledge_passages_are_the_librarys(out, {}, None)
    assert good.passed and not bad.passed
