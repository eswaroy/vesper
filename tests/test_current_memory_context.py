"""W05 scope/correction must apply to retrieval, caches and derived conversation context."""

import hashlib

import pytest

from test_facts import ask, recorder, sent
from test_facts import registry as registry
from test_facts import world as world
from test_request_path import RealisticEmbedder
from vesper.memory.facts import FactStore
from vesper.memory.projects import ProjectStore

QUESTION = "what format do I prefer for reports"


def add(store, text, **kw):
    return store.add(
        text,
        sensitivity="NORMAL",
        model=RealisticEmbedder.model_name,
        vector=RealisticEmbedder().embed([QUESTION])[0],
        **kw,
    )


def test_only_the_active_project_preference_reaches_the_hosted_prompt(world, registry):
    with ProjectStore() as projects:
        first = projects.create("atlas", str(world.tmp))
        second = projects.create("boreal", str(world.tmp))
        projects.set_active(first.id)
    with FactStore(world.path) as store:
        add(store, "Detailed reports", fact_key="reports.format")
        add(store, "Concise reports", fact_key="reports.format", project_id=first.id)
        add(store, "Bullet reports", fact_key="reports.format", project_id=second.id)
    calls = recorder("Concise reports were requested.")
    assert ask(world, registry, QUESTION, calls).status == "answered"
    body = sent(calls)
    assert "Concise reports" in body
    assert "Detailed reports" not in body and "Bullet reports" not in body


def test_project_switch_invalidates_answers_derived_from_the_previous_scope(world, registry):
    with ProjectStore() as projects:
        first = projects.create("atlas", str(world.tmp))
        second = projects.create("boreal", str(world.tmp))
        projects.set_active(first.id)
    with FactStore(world.path) as store:
        add(store, "Concise reports", fact_key="reports.format", project_id=first.id)
        add(store, "Bullet reports", fact_key="reports.format", project_id=second.id)
    ask(world, registry, QUESTION, recorder("Concise reports were requested."))
    with ProjectStore() as projects:
        projects.set_active(second.id)
    calls = recorder()
    ask(world, registry, QUESTION, calls)
    assert "Bullet reports" in sent(calls)
    assert "Concise reports" not in sent(calls)


def test_local_only_normal_fact_never_enters_a_hosted_prompt(world, registry):
    with FactStore(world.path) as store:
        add(store, "A hidden fixture preference", local_only=True)
    calls = recorder()
    result = ask(world, registry, QUESTION, calls)
    assert "hidden fixture" not in sent(calls)
    assert world.store.get(result.trace_id)["decision_detail"]["facts"]["withheld"] == 1


def test_cache_lookup_rechecks_the_current_memory_identity(tmp_path):
    from vesper.memory.cache import AnswerCache
    from vesper.memory.traces import TraceRecord, TraceStore, TraceWriter

    digest = hashlib.sha256(b"explain a heap").hexdigest()
    with TraceWriter(tmp_path / "traces.sqlite") as writer, TraceStore(writer.db_path) as store:
        writer.submit(
            TraceRecord(
                entry_point="cli",
                ts=100,
                raw_text="explain a heap",
                text_hash=digest,
                sensitivity="NORMAL",
                route="model",
                outcome="answered",
                output_text="An earlier answer.",
                executed="gemini/model",
                decision_detail={"facts": {"context": "old"}},
            )
        )
        writer.flush()
        cache = AnswerCache(store, clock=lambda: 110)
        assert cache.lookup("explain a heap", digest, None, context="old").hit is not None
        assert cache.lookup("explain a heap", digest, None, context="new").hit is None


def test_expired_or_corrected_facts_cannot_return_via_an_earlier_answer(world, registry):
    with FactStore(world.path) as store:
        number = add(store, "Detailed reports", fact_key="reports.format")
    ask(world, registry, QUESTION, recorder("Detailed reports were requested."))
    with FactStore(world.path) as store:
        store.correct(
            number,
            "Concise reports",
            sensitivity="NORMAL",
            model=RealisticEmbedder.model_name,
            vector=RealisticEmbedder().embed([QUESTION])[0],
        )
    calls = recorder()
    ask(world, registry, QUESTION, calls)
    assert "Concise reports" in sent(calls)
    assert "Detailed reports" not in sent(calls)


def test_unrelated_history_is_preserved_while_memory_dependencies_are_checked(world, registry):
    import time

    from vesper.memory.traces import TraceRecord

    world.writer.submit(
        TraceRecord(
            entry_point="cli",
            ts=time.time() - 5,
            raw_text="what is a heap",
            output_text="Unrelated stable fixture",
            sensitivity="NORMAL",
            route="model",
            outcome="answered",
            executed="gemini/model",
            tier="hosted",
        )
    )
    world.writer.flush()
    with FactStore(world.path) as store:
        add(store, "Concise reports")
    calls = recorder()
    outcome = ask(world, registry, QUESTION, calls)
    assert "Unrelated stable fixture" in sent(calls)
    assert "error" not in world.store.get(outcome.trace_id)["decision_detail"].get(
        "conversation", {}
    )


def test_a_broken_active_scope_never_silently_uses_the_global_value(world, registry):
    with ProjectStore() as projects:
        projects.conn.execute("INSERT INTO state VALUES ('active', '999')")
    with FactStore(world.path) as store:
        add(store, "Detailed reports", fact_key="reports.format")
    calls = recorder()
    outcome = ask(world, registry, QUESTION, calls)
    assert "Detailed reports" not in sent(calls)
    assert "error" in world.store.get(outcome.trace_id)["decision_detail"]["facts"]


def test_direct_model_asking_uses_the_same_scoped_current_memory(world, registry):
    from fakes import vault_with_keys
    from vesper.core.model_registry import ladder
    from vesper.core.orchestrator import ask as direct_ask
    from vesper.safety.sensitivity import EgressGate

    with ProjectStore() as projects:
        project = projects.create("atlas", str(world.tmp))
        projects.set_active(project.id)
    calls = recorder()
    vault = vault_with_keys()
    with FactStore(world.path) as store, calls.client() as client:
        add(store, "Detailed reports", fact_key="reports.format")
        add(store, "Concise reports", fact_key="reports.format", project_id=project.id)
        result = direct_ask(
            QUESTION,
            providers=ladder(),
            writer=world.writer,
            store=world.store,
            vault=vault,
            gate=EgressGate(vault.redactor()),
            client=client,
            on_text=lambda piece: None,
            facts=store,
            embedder=RealisticEmbedder(),
        )
    assert result.status == "answered"
    assert "Concise reports" in sent(calls) and "Detailed reports" not in sent(calls)


def test_the_cli_model_front_door_uses_current_facts(world, monkeypatch, capsys):
    from fakes import vault_with_keys
    from vesper.cli import ask as cli
    from vesper.cli import capabilities
    from vesper.core.model_registry import ladder
    from vesper.memory import facts
    from vesper.safety.sensitivity import EgressGate

    monkeypatch.setattr(facts, "default_path", lambda: world.path)
    monkeypatch.setattr(capabilities, "embedder_factory", RealisticEmbedder)
    calls = recorder()
    vault = vault_with_keys()
    with FactStore(world.path) as store:
        add(store, "Concise reports")
    with calls.client() as client:
        assert (
            cli.run_ask(
                QUESTION,
                providers=ladder(),
                writer=world.writer,
                store=world.store,
                vault=vault,
                gate=EgressGate(vault.redactor()),
                client=client,
            )
            == 0
        )
    assert "Concise reports" in sent(calls)


def test_unavailable_memory_is_traced_without_reviving_old_context(world, monkeypatch, capsys):
    from fakes import vault_with_keys
    from vesper.cli import ask as cli
    from vesper.core.model_registry import ladder
    from vesper.memory import facts
    from vesper.memory.sqlite import StoreLockedError
    from vesper.safety.sensitivity import EgressGate

    def locked(**kwargs):
        raise StoreLockedError("synthetic locked memory")

    monkeypatch.setattr(facts, "open_if_any", locked)
    calls = recorder()
    vault = vault_with_keys()
    with calls.client() as client:
        assert (
            cli.run_ask(
                QUESTION,
                providers=ladder(),
                writer=world.writer,
                store=world.store,
                vault=vault,
                gate=EgressGate(vault.redactor()),
                client=client,
            )
            == 0
        )
    world.writer.flush()
    rows = (
        world.store._conn()
        .execute("SELECT decision_detail FROM traces WHERE parent_id IS NULL")
        .fetchall()
    )
    assert any("StoreLockedError" in row[0] for row in rows)


@pytest.mark.parametrize("level,local_only", [("HIGH", False), ("NORMAL", True)])
def test_private_memory_ratchets_the_answer_and_retention(world, registry, level, local_only):
    from fakes import vault_with_keys
    from vesper.core.executor import Executor
    from vesper.core.orchestrator import ModelAnswerer, run_request
    from vesper.core.provider_config import LOCAL
    from vesper.safety.sensitivity import EgressGate

    vault = vault_with_keys()
    calls = recorder()
    with FactStore(world.path) as store, calls.client() as client:
        store.add(
            "Private fixture format",
            sensitivity=level,
            local_only=local_only,
            model=RealisticEmbedder.model_name,
            vector=RealisticEmbedder().embed([QUESTION])[0],
        )
        outcome = run_request(
            QUESTION,
            registry=registry,
            embedder=RealisticEmbedder(),
            executor=Executor(runs_root=world.tmp / "runs"),
            writer=world.writer,
            store=world.store,
            gate=EgressGate(vault.redactor()),
            cwd=world.tmp,
            answerer=ModelAnswerer([LOCAL], vault, client, lambda p: None),
            facts=store,
        )
    world.writer.flush()
    row = world.store.get(outcome.trace_id)
    assert row["sensitivity"] == "HIGH" and row["retention_class"] == "HIGH"
    assert calls.requests == []


def test_private_conversation_derived_from_memory_keeps_its_privacy_label(world, registry):
    import time

    from fakes import vault_with_keys
    from vesper.core.executor import Executor
    from vesper.core.orchestrator import ModelAnswerer, run_request
    from vesper.core.provider_config import LOCAL
    from vesper.memory.traces import TraceRecord
    from vesper.safety.sensitivity import EgressGate

    previous = TraceRecord(
        entry_point="cli",
        ts=time.time() - 1,
        raw_text="fixture question",
        output_text="A private fixture answer",
        route="model",
        outcome="answered",
        sensitivity="HIGH",
        retention_class="HIGH",
        tier="local",
        executed=LOCAL.executed_id,
    )
    world.writer.submit(previous)
    world.writer.flush()
    vault, calls = vault_with_keys(), recorder()
    with FactStore(world.path) as store, calls.client() as client:
        outcome = run_request(
            QUESTION,
            registry=registry,
            embedder=RealisticEmbedder(),
            executor=Executor(runs_root=world.tmp / "runs"),
            writer=world.writer,
            store=world.store,
            gate=EgressGate(vault.redactor()),
            cwd=world.tmp,
            answerer=ModelAnswerer([LOCAL], vault, client, lambda p: None),
            facts=store,
        )
    world.writer.flush()
    row = world.store.get(outcome.trace_id)
    assert row["decision_detail"]["conversation"]["shown"] == 1
    assert row["sensitivity"] == "HIGH" and row["retention_class"] == "HIGH"
    assert calls.requests == []


def test_private_answers_cannot_schedule_a_background_model_shadow(world):
    from types import SimpleNamespace

    from vesper.core.orchestrator import ModelAnswer, _submit_answer
    from vesper.core.provider_config import LOCAL
    from vesper.memory.traces import TraceRecord

    class Shadow:
        def draw(self, *args):
            raise AssertionError("private memory offered to a background provider")

    parent = TraceRecord(
        entry_point="cli", sensitivity="HIGH", retention_class="HIGH", executed=LOCAL.executed_id
    )
    answer = ModelAnswer(
        "answered",
        SimpleNamespace(completion=True, attempts=()),
        ({"role": "system", "content": "Private fixture preference"},),
        (LOCAL,),
        Shadow(),
    )
    _submit_answer(parent, answer, world.writer)
    world.writer.flush()
    assert world.store.get(parent.id)["sensitivity"] == "HIGH"


def test_a_duplicate_remember_turn_cannot_revive_a_corrected_fact_locally(world, registry):
    from fakes import vault_with_keys
    from vesper.core.executor import Executor
    from vesper.core.orchestrator import ModelAnswerer, run_request
    from vesper.core.provider_config import LOCAL
    from vesper.safety.sensitivity import EgressGate

    words = "remember that I prefer detailed reports"
    ask(world, registry, words, recorder())
    ask(world, registry, words, recorder())
    vault, calls = vault_with_keys(), recorder()
    with FactStore(world.path) as store, calls.client() as client:
        store.correct(
            store.all()[0].id,
            "I prefer concise reports",
            sensitivity="NORMAL",
            model=RealisticEmbedder.model_name,
            vector=RealisticEmbedder().embed([QUESTION])[0],
        )
        result = run_request(
            QUESTION,
            registry=registry,
            embedder=RealisticEmbedder(),
            executor=Executor(runs_root=world.tmp / "runs"),
            writer=world.writer,
            store=world.store,
            gate=EgressGate(vault.redactor()),
            cwd=world.tmp,
            answerer=ModelAnswerer([LOCAL], vault, client, lambda p: None),
            facts=store,
        )
    prompt = " ".join(message["content"] for message in result.answer.messages)
    assert "I prefer concise reports" in prompt
    assert "I prefer detailed reports" not in prompt


@pytest.mark.parametrize("result", [{"fact_id": 1}, {"already": 1}])
def test_a_parent_task_inherits_stale_memory_dependencies_from_its_steps(world, result):
    import json
    import time

    from vesper.memory import conversation_memory as memory
    from vesper.memory.traces import TraceRecord

    now = time.time()
    parent = TraceRecord(
        entry_point="cli",
        ts=now - 2,
        raw_text="I prefer detailed reports",
        matched_capability="demo.plan",
        route="composite",
        outcome="executed",
        executed="demo.plan@1.0.0",
        sensitivity="NORMAL",
    )
    child = TraceRecord(
        entry_point="cli",
        parent_id=parent.id,
        matched_capability="memory.remember",
        output_text=json.dumps(result),
    )
    other = TraceRecord(
        entry_point="cli",
        ts=now - 1,
        raw_text="Explain sorting",
        route="model",
        outcome="answered",
        output_text="Unrelated fixture answer",
        sensitivity="NORMAL",
        tier="local",
        executed="local/fixture",
    )
    for row in (parent, child, other):
        world.writer.submit(row)
    world.writer.flush()
    context = memory.assemble(
        world.store._conn(),
        entry_point="cli",
        now=now,
        local=True,
        settings=memory.Settings(),
        valid_fact_ids=frozenset({2}),
    )
    assert context is not None
    prompt = " ".join(message["content"] for message in context.pairs)
    assert "Unrelated fixture answer" in prompt
    assert "I prefer detailed reports" not in prompt
