"""Explicit scoped statements/corrections and runtime-bound provenance, no model calls."""

import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.tools import memory
from vesper.memory.facts import FactStore
from vesper.memory.projects import ProjectStore


@pytest.fixture(autouse=True)
def embedder(monkeypatch):
    monkeypatch.setattr(memory, "_embedder", RealisticEmbedder)


def activate(tmp_path):
    with ProjectStore() as store:
        project = store.create("atlas", str(tmp_path))
        store.set_active(project.id)
    return project.id


def test_project_words_never_become_global_when_scope_is_unknown():
    with pytest.raises(PreconditionError, match="project"):
        memory.remember("for this project use concise reports")
    with FactStore() as store:
        assert store.count() == 0


def test_global_and_project_preferences_have_distinct_provenance(tmp_path):
    number = activate(tmp_path)
    global_ = memory.remember("I prefer detailed reports")
    scoped = memory.remember("for this project use concise reports")
    with FactStore() as store:
        assert [f.text for f in store.current()] == ["I prefer detailed reports"]
        assert [f.text for f in store.current(project_id=number)] == ["use concise reports"]
        assert store.get(global_["fact_id"]).project_id is None
        assert store.get(scoped["fact_id"]).project_id == number


def test_correction_is_explicit_and_ambiguous_replacement_changes_nothing():
    first = memory.remember("I prefer detailed reports")
    with pytest.raises(PreconditionError, match="fact.*ID|fact.*number"):
        memory.remember("that preference replaces my earlier one")
    new = memory.remember(f"replace fact {first['fact_id']} with I prefer concise reports")
    with FactStore() as store:
        assert [f.id for f in store.current()] == [new["fact_id"]]
        assert len(store.history(first["fact_id"])) == 2


def test_the_request_id_is_runtime_metadata_and_is_read_back_by_the_verifier(tmp_path):
    from vesper.capabilities.registry import Registry
    from vesper.core.executor import Executor
    from vesper.core.orchestrator import run_request
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    project = activate(tmp_path)
    embedder = RealisticEmbedder()
    registry = Registry.load(embedder=embedder)
    with TraceWriter(tmp_path / "traces.sqlite") as writer, TraceStore(writer.db_path) as traces:
        result = run_request(
            "remember that for this project use concise reports",
            registry=registry,
            embedder=embedder,
            executor=Executor(runs_root=tmp_path / "runs"),
            writer=writer,
            store=traces,
            gate=EgressGate(Redactor()),
            cwd=tmp_path,
        )
        assert result.status == "executed", result.reason
        writer.flush()
        with FactStore() as store:
            fact = store.current(project_id=project)[0]
            assert fact.source_trace_id == result.trace_id
        row = traces.get(result.trace_id)
        assert row["verifier_score"] == 1
        assert "_request_id" not in row["params_json"]


def test_readback_cannot_certify_words_different_from_the_explicit_statement():
    from vesper.verify.checks.memory import fact_is_kept

    first = memory.remember("I prefer detailed reports")
    result = fact_is_kept(first, {"fact": "I prefer concise reports"}, None)
    assert not result.passed


def test_a_correction_is_not_mistaken_for_a_duplicate_in_another_lineage():
    first = memory.remember("Use Python")
    unrelated = memory.remember("Use Rust")
    changed = memory.remember(f"replace fact {first['fact_id']} with Use Rust")
    assert "fact_id" in changed
    with FactStore() as store:
        assert store.get(first["fact_id"]).superseded_by == changed["fact_id"]
        assert store.get(unrelated["fact_id"]).superseded_by is None


def test_duplicate_casing_verifies_without_reassigning_the_origin(tmp_path):
    from vesper.capabilities.registry import Registry
    from vesper.core.executor import Executor

    spec = Registry.load().get("memory.remember")
    executor = Executor(runs_root=tmp_path / "runs")
    first = executor.execute(spec, {"fact": "Use Python"}, trace_id="source-1")
    second = executor.execute(spec, {"fact": "use python"}, trace_id="source-2")
    assert first.succeeded and second.succeeded
    with FactStore() as store:
        assert store.count() == 1
        assert store.all()[0].source_trace_id == "source-1"


def test_an_explicit_replace_command_uses_the_same_memory_capability():
    from vesper.capabilities.registry import Registry
    from vesper.core.parameters import FACT

    words = "replace fact 12 with I prefer concise reports"
    parsed = FACT.match(words)
    assert parsed is not None and parsed.group(1) == words
    assert [s.id for s in Registry.load().triggers(words)] == ["memory.remember"]


def test_a_planned_memory_step_keeps_the_originating_request_id(tmp_path):
    from capability_fixtures import composite
    from vesper.capabilities.registry import Registry
    from vesper.capabilities.spec import CapabilitySpec
    from vesper.core.composite import CompositeRunner
    from vesper.core.executor import Executor

    spec = CapabilitySpec.from_mapping(
        composite(
            id="demo.remember",
            input_schema={
                "type": "object",
                "required": ["fact"],
                "properties": {"fact": {"type": "string"}},
            },
            output_schema={"type": "object", "properties": {"remembered": {"type": "string"}}},
            verifier=["output_matches_schema"],
            steps=[
                {
                    "id": "keep",
                    "capability": "memory.remember",
                    "params": {"fact": "$fact"},
                    "produces": ["remembered"],
                }
            ],
        )
    )
    run = CompositeRunner(
        executor=Executor(runs_root=tmp_path / "runs"),
        registry=Registry.load(),
        tasks_root=tmp_path / "tasks",
    ).run(spec, {"fact": "Use concise fixture reports"}, trace_id="fixture-origin")
    assert run.succeeded, run.reason
    with FactStore() as store:
        assert store.all()[0].source_trace_id == "fixture-origin"


def test_a_queued_memory_request_keeps_the_originating_trace_id(tmp_path):
    from dataclasses import asdict
    from types import SimpleNamespace

    from vesper.capabilities.registry import Registry
    from vesper.core.executor import Executor
    from vesper.core.orchestrator import run_job
    from vesper.memory.traces import TraceRecord, TraceWriter

    registry = Registry.load()
    spec = registry.get("memory.remember")
    record = TraceRecord(
        entry_point="cli",
        raw_text="remember that Use concise fixture reports",
        matched_capability=spec.id,
        sensitivity="NORMAL",
        retention_class="NORMAL",
    )
    job = SimpleNamespace(
        id="fixture-job",
        attempts=1,
        created_at=0.0,
        capability=spec.id,
        version=spec.version,
        params={"fact": "Use concise fixture reports"},
        record=asdict(record),
        plan={},
    )
    with TraceWriter(tmp_path / "traces.sqlite") as writer:
        result = run_job(
            job,
            registry=registry,
            executor=Executor(runs_root=tmp_path / "runs"),
            writer=writer,
            clock=lambda: 1.0,
        )
    assert result.status == "executed", result.reason
    with FactStore() as store:
        assert store.all()[0].source_trace_id == record.id
