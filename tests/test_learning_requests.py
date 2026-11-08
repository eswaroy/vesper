"""W16 through the real request path (documents/learning.md): the real registry, resolver,
parameters, executor, gate, verifiers and trace store; scratch stores. Rules only, so no model
is asked, except the one explanation, whose request is read back to show that the owner's
answers and marks never reach it."""

import json
from types import SimpleNamespace

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.core import practice
from vesper.core.executor import Executor
from vesper.core.model_registry import ladder
from vesper.core.orchestrator import ModelAnswerer, run_request
from vesper.memory import learning
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.sensitivity import EgressGate
from vesper.safety.undo import UndoJournal


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def world(tmp_path):
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        yield SimpleNamespace(writer=writer, store=store, tmp=tmp_path, asked=[])


def ask(world, registry, text, *, routes=None):
    vault = vault_with_keys()
    world.asked = []
    model = Recorder(routes or {})
    with UndoJournal(world.tmp / "undo", trash=lambda p: None) as journal:
        outcome = run_request(
            text, registry=registry, embedder=RealisticEmbedder(),
            executor=Executor(runs_root=world.tmp / "runs"), writer=world.writer,
            store=world.store, gate=EgressGate(vault.redactor()), cwd=world.tmp,
            journal=journal, confirm=lambda gate: world.asked.append(gate) or True,
            answerer=ModelAnswerer(ladder(), vault, model.client(), lambda piece: None),
        )  # fmt: skip
    world.writer.flush()
    if routes is None:
        assert model.requests == [], "no model is ever asked"
    return outcome, world.store.get(outcome.trace_id), model


def ran(row, capability):
    return (
        row["executed"] is not None
        and row["executed"].startswith(f"{capability}@")
        and row["outcome"] == "executed"
    )


def store():
    return learning.LearningStore(key=None)


def test_a_goal_practice_answers_and_progress_end_to_end(world, registry):
    outcome, row, _ = ask(world, registry, "I want to learn linear algebra, 2 hours a week")
    assert outcome.status == "executed" and ran(row, "learn.goal"), outcome.reason
    assert world.asked == []  # it writes only vesper's own store: nothing to confirm

    outcome, row, _ = ask(world, registry, "quiz me on linear algebra")
    assert ran(row, "learn.practice"), outcome.reason
    with store() as kept:
        item = kept.open_item()
    assert item.track == "math" and item.level == "beginner"

    outcome, row, _ = ask(world, registry, "answer: 123456789")
    assert ran(row, "learn.answer") and outcome.status == "executed", outcome.reason
    with store() as kept:
        [attempt] = kept.attempts()
    assert attempt.verdict == "incorrect"
    assert practice.shown_answer(item.as_practice()) in json.dumps(outcome.execution.result)

    right = practice.shown_answer(item.as_practice())
    outcome, row, _ = ask(world, registry, f"answer {item.id}: {right}")
    assert ran(row, "learn.answer")
    with store() as kept:
        assert [a.verdict for a in kept.attempts()] == ["incorrect", "correct"]

    outcome, row, _ = ask(world, registry, "how am I doing in linear algebra")
    assert ran(row, "learn.progress"), outcome.reason
    assert f"{item.skill}: mixed" in outcome.execution.result["said"]


def test_a_correction_and_the_history_through_the_request_path(world, registry):
    ask(world, registry, "I want to learn probability")
    ask(world, registry, "quiz me on probability")
    outcome, _, _ = ask(world, registry, "answer: 99")
    number = outcome.execution.result["attempt_id"]
    outcome, row, _ = ask(world, registry, f"attempt {number} was right because I misread it")
    assert ran(row, "learn.correct"), outcome.reason
    outcome, row, _ = ask(world, registry, "show my practice history")
    assert ran(row, "learn.history") and "you: correct" in outcome.execution.result["attempts"][0]


def test_forgetting_the_goals_request_removes_its_whole_history(world, registry):
    from vesper.safety import derived

    goal_outcome, _, _ = ask(world, registry, "I want to learn calculus")
    ask(world, registry, "quiz me on calculus")
    ask(world, registry, "answer: 1")
    removed = derived.remove_all(derived.stores(), [], None, ids=[goal_outcome.trace_id])
    assert removed.get("learning goals, questions and answers", 0) >= 3
    with store() as kept:
        assert kept.goals() == [] and kept.attempts() == []


def test_an_explanation_cites_the_materials_and_never_carries_the_owners_answers(
    world, registry, tmp_path, monkeypatch
):
    """The roadmap's acceptance, end to end: the hosted model's request is read back."""
    from vesper.memory.corpus import sources

    monkeypatch.setattr(sources, "program_folders", lambda: [])
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "softmax.md").write_text(
        "# Softmax\n\nSoftmax turns a vector of scores into probabilities that add up to one.\n",
        encoding="utf-8")  # fmt: skip
    ask(world, registry, "I want to learn transformers")
    outcome, row, _ = ask(world, registry, f"use {notes} for my transformers learning")
    assert ran(row, "learn.add_material"), outcome.reason
    ask(world, registry, "quiz me on transformers")
    ask(world, registry, "answer: PRIVATE-ANSWER-4410 is what I think")
    reply = ok("Softmax turns a vector of scores into probabilities that add up to one [1].")
    outcome, row, model = ask(world, registry, "explain softmax using my notes",
                              routes={GEMINI_HOST: reply, GROQ_HOST: reply})  # fmt: skip
    assert ran(row, "learn.explain"), outcome.reason
    assert "[1]" in outcome.execution.result["answer"]
    assert [r.url.host for r in model.requests] == [GEMINI_HOST]  # accepted first time
    sent = " ".join(request.content.decode("utf-8", "replace") for request in model.requests)
    assert sent and "Softmax turns a vector" in sent
    assert "PRIVATE-ANSWER-4410" not in sent
    for word in ("incorrect", "attempt", "demonstrated", "progress"):
        assert word not in sent.lower()
