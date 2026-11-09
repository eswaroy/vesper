"""P7 through the real request path: what a hosted model is actually sent about the owner."""

from types import SimpleNamespace

import pytest

from fakes import GEMINI_HOST, Recorder, ok, vault_with_keys
from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.core.enums import Tier
from vesper.core.executor import Executor
from vesper.core.model_registry import ladder
from vesper.core.orchestrator import ModelAnswerer, run_request
from vesper.memory.facts import FactStore
from vesper.memory.profile import ProfileStore
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.sensitivity import EgressGate
from vesper.safety.undo import UndoJournal

QUESTION = "what is a good way to learn about sorting algorithms"


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def world(tmp_path):
    embedder = RealisticEmbedder()
    facts = FactStore(tmp_path / "f.sqlite")
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as traces:
        yield SimpleNamespace(
            writer=writer, traces=traces, tmp=tmp_path, embedder=embedder, facts=facts
        )
    facts.close()


def keep(world, text, *, origin="owner_reviewed", key="", local_only=False):
    vector = world.embedder.embed([text])[0]
    world.facts.add(text, sensitivity="NORMAL", model=world.embedder.model_name, vector=vector,
                    fact_key=key, local_only=local_only, origin=origin)  # fmt: skip


def ask(world, registry, recorder):
    vault = vault_with_keys()
    hosted = [p for p in ladder() if p.tier is not Tier.LOCAL]
    with UndoJournal(world.tmp / "undo") as journal:
        outcome = run_request(
            QUESTION, registry=registry, embedder=world.embedder,
            executor=Executor(runs_root=world.tmp / "runs"), writer=world.writer,
            store=world.traces, gate=EgressGate(vault.redactor()), cwd=world.tmp,
            journal=journal, confirm=lambda gate: False, facts=world.facts,
            answerer=ModelAnswerer(hosted, vault, recorder.client(), lambda t: None),
        )  # fmt: skip
    world.writer.flush()
    return outcome


def sent(recorder):
    return " ".join(r.content.decode("utf-8", "replace") for r in recorder.requests)


def test_an_accepted_line_reaches_a_hosted_model_and_a_local_only_one_never_does(world, registry):
    keep(world, "my name is Kiran", key="name")
    keep(world, "I have diabetes", local_only=True, key="health")
    recorder = Recorder({GEMINI_HOST: ok("Try visualising them.")})
    outcome = ask(world, registry, recorder)
    body = sent(recorder)
    assert "Kiran" in body and "diabetes" not in body
    assert world.traces.get(outcome.trace_id)["decision_detail"]["card"]["fields"] == ["name"]


def test_a_line_the_owner_told_it_to_keep_is_not_in_the_card(world, registry):
    keep(world, "my name is Kiran", origin="owner_explicit", key="name")
    recorder = Recorder({GEMINI_HOST: ok("Try visualising them.")})
    outcome = ask(world, registry, recorder)
    assert "card" not in world.traces.get(outcome.trace_id)["decision_detail"]


def test_a_candidate_reaches_no_prompt_before_it_is_accepted(world, registry, tmp_path):
    from vesper.core import profilewords

    gate = EgressGate(vault_with_keys().redactor())
    with ProfileStore(tmp_path / "p.sqlite") as store:
        store.propose(profilewords.candidates("my name is Zanzibar", "ui", gate)[0], "t1")
    recorder = Recorder({GEMINI_HOST: ok("Try visualising them.")})
    ask(world, registry, recorder)
    assert "Zanzibar" not in sent(recorder)
