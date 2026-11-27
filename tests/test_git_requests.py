"""git requests on the whole request path (documents/github-expert.md): the words, the rules'
dispatch, the gate's question, the journal, the trace and vesper undo, with real git on scratch
repositories and a local bare repository standing in for GitHub."""

from types import SimpleNamespace

import pytest

from fakes import InMemoryBackend
from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.capabilities.tools import github
from vesper.core import gitrun
from vesper.core.executor import Executor
from vesper.core.orchestrator import run_request
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.redaction import Redactor
from vesper.safety.secrets import SecretsVault
from vesper.safety.sensitivity import EgressGate
from vesper.safety.undo import UndoJournal

WRITE_TOKEN = "github_pat_" + "11WRITE0000000000000000_" + "y" * 50


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def world(tmp_path, monkeypatch):
    real = gitrun.check_remote
    monkeypatch.setattr(gitrun, "check_remote",
                        lambda url: "file" if url.startswith("file:") else real(url))  # fmt: skip
    vault = SecretsVault(backend=InMemoryBackend())
    vault.set(github.WRITE_VAULT_NAME, WRITE_TOKEN)
    monkeypatch.setattr(github, "vault_factory", lambda: vault)
    monkeypatch.setattr(github, "client_factory", lambda: SimpleNamespace(close=lambda: None))
    repo = tmp_path / "app"
    repo.mkdir()
    gitrun.run(repo, "init", "-q", "-b", "main", write=True)
    (repo / "readme.md").write_text("hello\n", encoding="utf-8")
    gitrun.run(repo, "add", "-A", write=True)
    gitrun.run(repo, "commit", "-q", "-m", "first", write=True)
    bare = tmp_path / "remote.git"
    gitrun.run(tmp_path, "init", "-q", "--bare", "-b", "main", str(bare), write=True)
    gitrun.run(repo, "remote", "add", "origin", bare.as_uri(), write=True)
    allow = ("-c", "protocol.file.allow=always")
    gitrun.execute(repo, "push", "-q", "origin", "main", write=True, overrides=allow)
    gitrun.execute(repo, "fetch", "-q", "origin", write=True, overrides=allow)
    gitrun.run(repo, "remote", "set-head", "origin", "main", write=True)
    return SimpleNamespace(root=tmp_path, repo=repo, bare=bare)


def ask(registry, world, words, *, confirm=lambda gate: True, entry_point="cli"):
    asked: list = []
    with (
        TraceWriter(world.root / "traces.sqlite", redactor=Redactor()) as writer,
        TraceStore(writer.db_path) as store,
        UndoJournal(world.root / "undo", trash=lambda p: None) as journal,
    ):
        outcome = run_request(
            words, registry=registry, embedder=RealisticEmbedder(), executor=Executor(),
            writer=writer, store=store, gate=EgressGate(Redactor()), journal=journal,
            confirm=lambda gate: asked.append(gate) or confirm(gate), cwd=world.repo,
            entry_point=entry_point,
        )  # fmt: skip
        writer.flush()
        return outcome, asked, journal


def test_commit_my_changes_from_a_terminal_in_the_repository(registry, world):
    (world.repo / "readme.md").write_text("hello world\n", encoding="utf-8")
    outcome, asked, _ = ask(registry, world, "commit my changes as 'Say hello to the world'")
    assert outcome.status == "executed", outcome.reason
    assert outcome.resolution.capability.id == "git.commit"
    assert asked and "say-hello-to-the-world" in str(asked[0].writes)
    assert gitrun.run(world.repo, "log", "-1", "--format=%s").strip() == "Say hello to the world"
    assert gitrun.run(world.repo, "branch", "--show-current").strip() == "say-hello-to-the-world"


def test_a_no_at_the_gate_commits_nothing(registry, world):
    (world.repo / "readme.md").write_text("changed\n", encoding="utf-8")
    outcome, _, _ = ask(registry, world, "commit my changes", confirm=lambda gate: False)
    assert outcome.status == "declined"
    assert gitrun.run(world.repo, "log", "--format=%s").split() == ["first"]


def test_commit_and_push_asks_twice_and_reaches_the_remote(registry, world):
    (world.repo / "readme.md").write_text("pushed\n", encoding="utf-8")
    outcome, asked, _ = ask(registry, world, "commit and push my changes with message 'Push it'")
    assert outcome.status == "executed", outcome.reason
    assert outcome.resolution.capability.id == "git.commit_and_push"
    branch = "push-it"
    assert gitrun.run(world.bare, "rev-parse", branch).strip() == gitrun.run(
        world.repo, "rev-parse", branch).strip()  # fmt: skip
    assert len(asked) >= 2  # the composite, then each step with its own exact change


def test_the_page_has_no_folder_in_front(registry, world):
    (world.repo / "readme.md").write_text("changed\n", encoding="utf-8")
    outcome, _, _ = ask(registry, world, "commit my changes", entry_point="ui")
    assert outcome.status != "executed"
    assert "folder" in (outcome.reason or "") or "repository" in (outcome.reason or "")
    assert gitrun.run(world.repo, "log", "--format=%s").split() == ["first"]


def test_git_status_answers_with_no_question(registry, world):
    (world.repo / "new.txt").write_text("n\n", encoding="utf-8")
    outcome, asked, _ = ask(registry, world, "git status")
    assert outcome.status == "executed", outcome.reason
    assert not asked
    assert "1 file changed" in outcome.execution.result["said"]
