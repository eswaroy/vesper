"""Answering from the owner's files (Phase 5): the necessity gate, where it is answered, the
verified citations, the fallback, and the trace, through the real request path.

A scratch corpus built from tmp_path files; providers are the recorded fakes (no network); the
local model is refused by conftest, as everywhere in the suite.
"""

import json
from types import SimpleNamespace

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.core import grounded
from vesper.core.executor import Executor
from vesper.core.model_registry import ladder
from vesper.core.orchestrator import ModelAnswerer, run_request
from vesper.memory.corpus import sources
from vesper.memory.corpus.context import NOT_FOUND, PROMPT_VERSION
from vesper.memory.corpus.indexer import Indexer
from vesper.memory.corpus.retrieve import Hit, Retrieval
from vesper.memory.corpus.store import CorpusStore
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate

QUESTION = "what did I decide about the storage engine for the project"


@pytest.fixture(autouse=True)
def no_appdata_rule_for_tmp_path(monkeypatch):
    monkeypatch.setattr(sources, "program_folders", lambda: [])


@pytest.fixture(autouse=True)
def gate_open_to_any_shared_word(monkeypatch):
    """The fake embedder's distances are bag-of-words: these tests are about the answer path,
    so any shared word opens the gate (a question sharing none stays out). The gate's own
    thresholds are tested in test_the_gate_reads_the_retrievals_own_numbers."""
    if "test_the_gate_reads" not in __import__("os").environ.get("PYTEST_CURRENT_TEST", ""):
        monkeypatch.setattr(grounded, "MAX_DENSE_DISTANCE", 0.99)


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def world(tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "decisions.md").write_text(
        "# Project\n\n## Storage engine\n\nWe decided on SQLite for the storage engine, "
        "with WAL mode, because one file is enough for the project.\n",
        encoding="utf-8",
    )
    private = tmp_path / "private"
    private.mkdir()
    (private / "salary.md").write_text(
        "# Offer\n\n## Storage engine decision\n\nthe storage engine for the project is "
        "PRIVATEWORD and I decided it with my manager.\n",
        encoding="utf-8",
    )
    store = CorpusStore(tmp_path / "corpus.sqlite")
    store.add_source(notes.resolve())
    embedder = RealisticEmbedder()
    Indexer(store, embedder, EgressGate(Redactor())).run()
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as traces:
        yield SimpleNamespace(
            writer=writer, traces=traces, tmp=tmp_path, store=store, embedder=embedder,
            private=private.resolve(),
        )  # fmt: skip
    store.close()


def ask(world, registry, recorder, text=QUESTION, *, corpus=True):
    from vesper.safety.undo import UndoJournal

    shown: list[str] = []
    vault = vault_with_keys()
    with UndoJournal(world.tmp / "undo") as journal:
        outcome = run_request(
            text, registry=registry, embedder=world.embedder,
            executor=Executor(runs_root=world.tmp / "runs"), writer=world.writer,
            store=world.traces, gate=EgressGate(vault.redactor()), cwd=world.tmp,
            journal=journal, confirm=lambda gate: False,
            answerer=ModelAnswerer(ladder(), vault, recorder.client(), shown.append),
            corpus=grounded.Corpus(world.store, world.embedder) if corpus else None,
        )  # fmt: skip
    world.writer.flush()
    return outcome, "".join(shown)


def sent(recorder) -> str:
    return " ".join(request.content.decode("utf-8", "replace") for request in recorder.requests)


# ------------------------------------------------------------------ the gate
def hit(**overrides):
    values = dict(chunk_id="c", source_path="p", title="t", text="x", locator={},
                  sensitivity="NORMAL", local_only=False, score=0.03, bm25_rank=None,
                  dense_rank=1, dense_distance=0.5)  # fmt: skip
    values.update(overrides)
    return Hit(**values)


def test_the_gate_reads_the_retrievals_own_numbers():
    assert grounded.needed(Retrieval("q", []))[0] is False
    close = hit(dense_distance=grounded.MAX_DENSE_DISTANCE - 0.01)
    assert grounded.needed(Retrieval("q", [close]))[0] is True
    # words and vectors agreeing is not enough: it held for 49 of 51 general questions
    agree = hit(bm25_rank=1, dense_rank=1, dense_distance=0.9)
    assert grounded.needed(Retrieval("q", [agree]))[0] is False
    middling = hit(dense_distance=grounded.CUE_DENSE_DISTANCE - 0.01)
    assert grounded.needed(Retrieval("what is a b-tree", [middling]))[0] is False
    use, reason = grounded.needed(Retrieval("what did I decide about the cache", [middling]))
    assert use is True and "your own work" in reason
    far = hit(dense_distance=0.9)
    use, reason = grounded.needed(Retrieval("q", [far]))
    assert use is False and "nothing close enough" in reason


# ------------------------------------------------------------------ through run_request
def test_a_question_the_files_answer_is_answered_from_them_with_citations(world, registry):
    recorder = Recorder({GEMINI_HOST: ok("We chose SQLite with WAL mode [1]."),
                         GROQ_HOST: ok("unused")})  # fmt: skip
    outcome, shown = ask(world, registry, recorder)
    assert outcome.status == "answered" and outcome.grounded is not None
    assert "We chose SQLite with WAL mode [1]." in shown
    assert "From your files:" in shown and "decisions.md > Project > Storage engine" in shown
    assert "SQLite for the storage engine" in sent(recorder)  # the excerpt was added...
    assert QUESTION in sent(recorder)  # ...and the question went exactly as typed
    row = world.traces.get(outcome.trace_id)
    assert row["route"] == "model" and row["outcome"] == "answered"
    assert row["decision_detail"]["corpus"]["use"] is True
    assert row["decision_detail"]["corpus"]["answer"]["status"] == "answered"
    assert "7_retrieval" in row["latency_by_stage"] and "13_grounded" in row["latency_by_stage"]
    assert "WAL mode, because" not in json.dumps(row["decision_detail"])  # ids, never text
    # S8: the one passage cited, fingerprinted, so a later change to it can be noticed
    cited = row["plan_json"]["corpus"]["cited"]
    assert len(cited) == 1 and cited[0]["path"].endswith("decisions.md")
    assert len(cited[0]["hash"]) == 64 and "WAL mode" not in json.dumps(cited)
    children = world.traces.children(outcome.trace_id)
    call = next(c for c in children if c["executed"] == f"grounded@{PROMPT_VERSION}")
    assert call["params_json"]["excerpts"] >= 1 and call["params_json"]["status"] == "answered"


def test_an_answer_citing_an_excerpt_it_was_not_given_is_repaired(world, registry):
    from fakes import sse, text_events

    answers = iter(["We chose SQLite [7].", "We chose SQLite [1]."])

    def respond(request):
        import httpx

        body = sse(*text_events(next(answers), usage={"prompt_tokens": 5, "total_tokens": 9}))
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

    recorder = Recorder({GEMINI_HOST: respond, GROQ_HOST: ok("unused")})
    outcome, shown = ask(world, registry, recorder)
    assert outcome.status == "answered" and "We chose SQLite [1]." in shown
    assert "[7]" not in shown  # never shown before the check passed


def test_not_in_the_files_falls_back_to_the_ordinary_answer(world, registry):
    from fakes import sse, text_events

    answers = iter([NOT_FOUND, "A general answer."])

    def respond(request):
        import httpx

        body = sse(*text_events(next(answers), usage={"prompt_tokens": 5, "total_tokens": 9}))
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

    recorder = Recorder({GEMINI_HOST: respond, GROQ_HOST: ok("unused")})
    outcome, shown = ask(world, registry, recorder)
    assert outcome.status == "answered" and outcome.grounded is None
    assert shown == "A general answer."
    row = world.traces.get(outcome.trace_id)
    assert row["decision_detail"]["corpus"]["answer"]["status"] == "not_found"


def test_a_local_only_excerpt_never_leaves_and_without_a_local_model_is_not_used(world, registry):
    world.store.add_source(world.private, local_only=True)
    Indexer(world.store, world.embedder, EgressGate(Redactor())).run()
    recorder = Recorder({GEMINI_HOST: ok("A general answer."), GROQ_HOST: ok("unused")})
    outcome, shown = ask(world, registry, recorder, "what was the storage engine decision")
    # the local model is refused in tests: the files are not used, and nothing private left
    assert "PRIVATEWORD" not in sent(recorder)
    assert outcome.status == "answered" and outcome.grounded is None


def test_with_no_corpus_nothing_changes(world, registry):
    recorder = Recorder({GEMINI_HOST: ok("A general answer."), GROQ_HOST: ok("unused")})
    outcome, shown = ask(world, registry, recorder, corpus=False)
    assert outcome.status == "answered" and shown == "A general answer."
    row = world.traces.get(outcome.trace_id)
    assert "corpus" not in (row["decision_detail"] or {})


def test_a_general_question_the_gate_turns_away_is_answered_as_before(world, registry, monkeypatch):
    monkeypatch.setattr(grounded, "MAX_DENSE_DISTANCE", 0.0)  # the gate says no
    recorder = Recorder({GEMINI_HOST: ok("Canberra."), GROQ_HOST: ok("unused")})
    outcome, shown = ask(world, registry, recorder, "what is the capital of australia")
    assert shown == "Canberra." and outcome.grounded is None
    row = world.traces.get(outcome.trace_id)
    assert row["decision_detail"]["corpus"]["use"] is False
    assert "SQLite" not in sent(recorder)


def test_the_explorer_explains_a_grounded_answer_from_its_row(world, registry):
    from vesper.memory import explorer
    from vesper.memory import sqlite as db

    recorder = Recorder({GEMINI_HOST: ok("We chose SQLite with WAL mode [1]."),
                         GROQ_HOST: ok("unused")})  # fmt: skip
    outcome, _ = ask(world, registry, recorder)
    conn = db.connect(world.traces.db_path, read_only=True)
    try:
        text = explorer.explain(explorer.tree(conn, explorer.find(conn, outcome.trace_id[:8])),
                                show_text=False)  # fmt: skip
    finally:
        conn.close()
    assert "FILES" in text and "gate           used:" in text
    assert "answer         answered (ground-1" in text
    assert "SQLite" not in text  # ids and numbers, never the excerpts
