"""Offline mode (Phase 5, deliverable 8; plan section 27): an explicit mode, not a string of
per-request failures. Providers are recorded fakes; the local model is refused (conftest)."""

from types import SimpleNamespace

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.core import network
from vesper.core.executor import Executor
from vesper.core.model_registry import ladder
from vesper.core.network import offline_now as REAL_OFFLINE_NOW  # before conftest's stand-in
from vesper.core.orchestrator import ModelAnswerer, run_request
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.sensitivity import EgressGate


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def world(tmp_path):
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        yield SimpleNamespace(writer=writer, store=store, tmp=tmp_path)


def request(world, registry, text, recorder, *, offline, providers=None, dry_run=False):
    from vesper.safety.undo import UndoJournal

    vault = vault_with_keys()
    with UndoJournal(world.tmp / "undo") as journal:
        outcome = run_request(
            text, registry=registry, embedder=RealisticEmbedder(),
            executor=Executor(runs_root=world.tmp / "runs"), writer=world.writer,
            store=world.store, gate=EgressGate(vault.redactor()), cwd=world.tmp,
            journal=journal, confirm=lambda gate: False, dry_run=dry_run,
            answerer=ModelAnswerer(providers if providers is not None else ladder(), vault,
                                   recorder.client(), lambda piece: None),
            offline=offline,
        )  # fmt: skip
    world.writer.flush()
    return outcome


def recorder():
    return Recorder({GEMINI_HOST: ok("online answer"), GROQ_HOST: ok("online answer")})


def test_offline_a_networked_capability_is_unavailable_and_says_why(world, registry):
    calls = recorder()
    outcome = request(world, registry, "search arxiv for papers about diffusion models", calls,
                      offline=True, dry_run=True)  # fmt: skip
    assert outcome.status == "unavailable"
    assert "needs the network and vesper is offline" in outcome.reason
    row = world.store.get(outcome.trace_id)
    assert row["decision_detail"]["offline"] == "forced"
    assert calls.requests == []


def test_the_same_request_online_dispatches(world, registry):
    outcome = request(world, registry, "search arxiv for papers about diffusion models",
                      recorder(), offline=False, dry_run=True)  # fmt: skip
    assert outcome.status == "dry_run" and outcome.resolution.capability.id == "arxiv.search"


def test_offline_a_question_goes_to_the_local_model_only(world, registry):
    calls = recorder()
    outcome = request(world, registry, "what is a b-tree", calls, offline=True)
    assert calls.requests == []  # no hosted rung was tried, so no timeout was waited out
    row = world.store.get(outcome.trace_id)
    attempts = [c["executed"] for c in world.store.children(outcome.trace_id)]
    assert all(executed.startswith("local/") for executed in attempts)
    assert row["decision_detail"]["offline"] == "forced"
    assert outcome.status in {"failed", "blocked"}  # the local model is refused in tests


def test_offline_with_no_local_model_says_so_plainly(world, registry):
    hosted = [p for p in ladder() if str(p.tier) != "local"]
    calls = recorder()
    outcome = request(world, registry, "what is a b-tree", calls, offline=True, providers=hosted)
    assert calls.requests == []
    assert (
        outcome.reason == "vesper is offline, and no model on this machine is available to answer"
    )


def test_windows_is_asked_once_per_burst_and_unknown_never_means_offline(monkeypatch):
    asked = []
    monkeypatch.setattr(network, "connected", lambda: asked.append(1) or None)
    network.forget_cached()
    assert REAL_OFFLINE_NOW(clock=lambda: 0.0) is False  # unknown is not offline
    assert REAL_OFFLINE_NOW(clock=lambda: 1.0) is False
    assert len(asked) == 1  # one question to Windows within CACHE_S
    monkeypatch.setattr(network, "connected", lambda: False)
    assert REAL_OFFLINE_NOW(clock=lambda: 100.0) is True
    network.forget_cached()
