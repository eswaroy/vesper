"""P8 through the real request path: the gate, the journal and undo, on a scratch file."""

from types import SimpleNamespace

import pytest

from fakes import Recorder, vault_with_keys
from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.core.enums import Tier
from vesper.core.executor import Executor
from vesper.core.model_registry import ladder
from vesper.core.orchestrator import ModelAnswerer, run_request
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.sensitivity import EgressGate
from vesper.safety.undo import UndoJournal

TEXT = "It is important to note that the rate rose by 4%. Delve into the numbers.\n"


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def world(tmp_path):
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as traces:
        yield SimpleNamespace(
            writer=writer, traces=traces, tmp=tmp_path, embedder=RealisticEmbedder()
        )


def ask(world, registry, text, *, yes):
    vault = vault_with_keys()
    hosted = [p for p in ladder() if p.tier is not Tier.LOCAL]
    asked = []

    def confirm(gate):
        asked.append(gate)
        return yes

    with UndoJournal(world.tmp / "undo") as journal:
        outcome = run_request(
            text, registry=registry, embedder=world.embedder,
            executor=Executor(runs_root=world.tmp / "runs"), writer=world.writer,
            store=world.traces, gate=EgressGate(vault.redactor()), cwd=world.tmp,
            journal=journal, confirm=confirm,
            answerer=ModelAnswerer(hosted, vault, Recorder({}).client(), lambda t: None),
        )  # fmt: skip
    world.writer.flush()
    return outcome, asked


def test_saying_yes_edits_the_file_and_writes_the_audit(world, registry):
    file = world.tmp / "essay.md"
    file.write_text(TEXT, encoding="utf-8")
    outcome, asked = ask(world, registry, f"humanize {file}", yes=True)
    row = world.traces.get(outcome.trace_id)
    assert asked and row["outcome"] == "executed", row["error"]
    done = file.read_text(encoding="utf-8")
    assert "important to note" not in done and "4%" in done and done.startswith("The rate")
    assert (world.tmp / "essay.md.humanize-audit.json").is_file()


def test_saying_no_changes_nothing(world, registry):
    file = world.tmp / "essay.md"
    file.write_text(TEXT, encoding="utf-8")
    outcome, _ = ask(world, registry, f"humanize {file}", yes=False)
    assert (
        world.traces.get(outcome.trace_id)["outcome"] == "declined"
        and file.read_text(encoding="utf-8") == TEXT
    )
    assert not (world.tmp / "essay.md.humanize-audit.json").exists()


def test_checking_for_tells_asks_nothing_and_changes_nothing(world, registry):
    file = world.tmp / "essay.md"
    file.write_text(TEXT, encoding="utf-8")
    outcome, asked = ask(world, registry, f"check {file} for AI tells", yes=False)
    assert world.traces.get(outcome.trace_id)["outcome"] == "executed" and not asked
    assert file.read_text(encoding="utf-8") == TEXT


def test_only_a_handler_that_plans_with_a_model_is_given_one(registry):
    from vesper.core.executor import plans_with_models

    assert plans_with_models(registry.get("humanize.apply"))
    assert not plans_with_models(registry.get("fs.organise"))
