"""The facts-and-preferences memory (Phase 5, Revision 5): written only on "remember that",
surfaced as labelled context, never sent above NORMAL, removed by forget. Scratch stores only;
providers are recorded fakes."""

import json
from types import SimpleNamespace

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
from test_request_path import RealisticEmbedder
from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.registry import Registry
from vesper.capabilities.tools import memory as handler
from vesper.core.executor import Executor
from vesper.core.model_registry import ladder
from vesper.core.orchestrator import ModelAnswerer, run_request
from vesper.core.parameters import FACT, named_in_request
from vesper.memory import facts as facts_module
from vesper.memory.facts import FactStore
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.sensitivity import EgressGate
from vesper.verify.checks import memory as checks

CARD = "4111 1111 1111 1111"


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def world(tmp_path, monkeypatch):
    path = tmp_path / "facts.sqlite"
    monkeypatch.setattr(handler, "_store", lambda: FactStore(path))
    monkeypatch.setattr(handler, "_embedder", RealisticEmbedder)
    monkeypatch.setattr(checks, "open_facts", lambda: FactStore(path))
    monkeypatch.setattr(facts_module, "RELEVANT", 0.3)  # bag-of-words similarities run low
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        yield SimpleNamespace(writer=writer, store=store, tmp=tmp_path, path=path)


def ask(world, registry, text, recorder):
    from vesper.safety.undo import UndoJournal

    vault = vault_with_keys()
    with UndoJournal(world.tmp / "undo") as journal, FactStore(world.path) as facts:
        outcome = run_request(
            text, registry=registry, embedder=RealisticEmbedder(),
            executor=Executor(runs_root=world.tmp / "runs"), writer=world.writer,
            store=world.store, gate=EgressGate(vault.redactor()), cwd=world.tmp,
            journal=journal, confirm=lambda gate: False,
            answerer=ModelAnswerer(ladder(), vault, recorder.client(), lambda piece: None),
            facts=facts,
        )  # fmt: skip
    world.writer.flush()
    return outcome


def sent(recorder) -> str:
    return " ".join(request.content.decode("utf-8", "replace") for request in recorder.requests)


def recorder(text="An answer."):
    return Recorder({GEMINI_HOST: ok(text), GROQ_HOST: ok("unused")})


# ------------------------------------------------------------------ the rule
@pytest.mark.parametrize(
    ("words", "fact"),
    [
        ("remember that my laptop has an MX450.", "my laptop has an MX450"),
        ("vesper, remember: I prefer short answers", "I prefer short answers"),
        ("please remember that the build server is in room 4", "the build server is in room 4"),
        ("do you remember my laptop?", None),
        ("remember the milk", None),
        ("I remember that day well", None),
    ],
)
def test_only_an_explicit_remember_that_is_read(words, fact, registry):
    found = FACT.match(words)
    assert (found.group(1).strip() if found else None) == fact
    assert named_in_request(registry.get("memory.remember"), "fact", words) is (fact is not None)


# ------------------------------------------------------------------ the handler and its check
def test_a_fact_is_kept_once_and_checked(world):
    first = handler.remember("my laptop has an MX450")
    assert first["fact_id"] == 1 and first["count"] == 1
    assert checks.fact_is_kept(first, {}, None).passed
    again = handler.remember("My laptop has an MX450")
    assert "fact_id" not in again and again["already"] == 1 and again["count"] == 1
    wrong = {**first, "remembered": "something else"}
    assert not checks.fact_is_kept(wrong, {}, None).passed


def test_a_card_number_is_never_kept(world):
    with pytest.raises(PreconditionError, match="never keeps"):
        handler.remember(f"my card is {CARD}")
    with FactStore(world.path) as store:
        assert store.count() == 0


# ------------------------------------------------------------------ through run_request
def test_remember_that_dispatches_and_keeps_the_words(world, registry):
    calls = recorder()
    outcome = ask(world, registry, "remember that I prefer answers in short bullet points", calls)
    assert outcome.status == "executed" and outcome.resolution.capability.id == "memory.remember"
    assert calls.requests == []  # no model reads or writes a fact
    with FactStore(world.path) as store:
        assert [f.text for f in store.all()] == ["I prefer answers in short bullet points"]
    row = world.store.get(outcome.trace_id)
    assert json.loads(row["output_text"])["fact_id"] == 1


def test_a_relevant_fact_is_added_as_context_and_never_into_the_question(world, registry):
    handler.remember("I prefer answers in short bullet points")
    calls = recorder("- short\n- answer")
    question = "what format do I prefer for answers"
    outcome = ask(world, registry, question, calls)
    assert outcome.status == "answered"
    body = sent(calls)
    assert "asked you to remember" in body and "short bullet points" in body
    row = world.store.get(outcome.trace_id)
    assert row["decision_detail"]["facts"]["surfaced"] == [1]
    user_messages = [m for m in json.loads(calls.requests[0].content)["messages"]
                     if m["role"] == "user"]  # fmt: skip
    assert user_messages == [{"role": "user", "content": question}]  # untouched


def test_a_personal_fact_never_leaves_the_machine(world, registry):
    with FactStore(world.path) as store:
        store.add(
            "my blood pressure medicine is daily",
            sensitivity="HIGH",
            model=RealisticEmbedder.model_name,
            vector=RealisticEmbedder().embed(["my blood pressure medicine is daily"])[0],
        )
    calls = recorder()
    outcome = ask(world, registry, "what is my medicine schedule", calls)
    assert "blood pressure" not in sent(calls)
    row = world.store.get(outcome.trace_id)
    # W05: the HIGH question permits only the local rung. The fact is selected for that
    # local answer, and still never appears in either hosted provider's captured requests.
    assert row["decision_detail"]["facts"]["local"] is True
    assert row["decision_detail"]["facts"]["surfaced"] == [1]


def test_what_do_you_remember_is_a_list_by_a_rule(world, registry):
    handler.remember("my main project is vesper")
    calls = recorder()
    outcome = ask(world, registry, "what do you remember", calls)
    assert outcome.status == "answered" and calls.requests == []
    assert outcome.reply.startswith("You asked me to remember: 1. my main project is vesper")


def test_forgetting_the_request_forgets_the_fact(world, registry):
    from vesper.safety.retention import forget

    outcome = ask(world, registry, "remember that my main project is vesper", recorder())
    world.writer.flush()
    report = forget(world.store.db_path, outcome.trace_id[:8], world.tmp / "backups",
                    world.tmp / "runs", [], trash=lambda path: None,
                    facts_path=world.path)  # fmt: skip
    assert report.facts == 1
    with FactStore(world.path) as store:
        assert store.count() == 0


def test_vesper_memory_lists_and_forgets(world, monkeypatch, capsys):
    from vesper.cli import memory as memory_cli
    from vesper.cli.main import main

    handler.remember("my main project is vesper")
    monkeypatch.setattr(memory_cli, "open_facts", lambda: FactStore(world.path))
    assert main(["memory"]) == 0
    assert "1. my main project is vesper" in capsys.readouterr().out
    assert main(["memory", "forget", "1", "--yes"]) == 0
    with FactStore(world.path) as store:
        assert store.count() == 0
