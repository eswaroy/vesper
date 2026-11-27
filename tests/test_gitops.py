"""git.commit, .switch, .stash, .pull, .revert, .push (documents/github-expert.md).

Real git on scratch repositories, a local bare repository standing in for GitHub (file:// only,
allowed here and nowhere else), an in-memory vault with a stand-in write token, a real undo
journal. Nothing reaches the network or the owner's git config."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from fakes import InMemoryBackend
from vesper.capabilities.actions import gitops
from vesper.capabilities.actions.filesystem import PlanError
from vesper.capabilities.tools import github
from vesper.core import gitrun
from vesper.safety.secrets import SecretsVault
from vesper.safety.undo import UndoJournal

WRITE_TOKEN = "github_pat_" + "11WRITE0000000000000000_" + "x" * 50


@pytest.fixture
def local_remotes(monkeypatch):
    real = gitrun.check_remote
    monkeypatch.setattr(gitrun, "check_remote",
                        lambda url: "file" if url.startswith("file:") else real(url))  # fmt: skip


@pytest.fixture
def vault(monkeypatch):
    backend = InMemoryBackend()
    opened = SecretsVault(backend=backend)
    opened.set(github.WRITE_VAULT_NAME, WRITE_TOKEN)
    monkeypatch.setattr(github, "vault_factory", lambda: opened)
    monkeypatch.setattr(github, "client_factory", lambda: SimpleNamespace(close=lambda: None))
    return opened


@pytest.fixture
def journal(tmp_path):
    with UndoJournal(tmp_path / "undo", trash=lambda p: None) as opened:
        yield opened


def setup(repo, *args):
    """Test setup only: git with the file transport allowed (a local bare repository)."""
    gitrun.execute(Path(repo), *args, write=True, overrides=("-c", "protocol.file.allow=always"))


def make_repo(root: Path, *, remote: bool = True) -> Path:
    repo = root / "app"
    repo.mkdir()
    gitrun.run(repo, "init", "-q", "-b", "main", write=True)
    (repo / "readme.md").write_text("hello\n", encoding="utf-8")
    gitrun.run(repo, "add", "-A", write=True)
    gitrun.run(repo, "commit", "-q", "-m", "first", write=True)
    if remote:
        bare = root / "remote.git"
        gitrun.run(root, "init", "-q", "--bare", "-b", "main", str(bare), write=True)
        gitrun.run(repo, "remote", "add", "origin", bare.as_uri(), write=True)
        setup(repo, "push", "-q", "origin", "main")
        setup(repo, "fetch", "-q", "origin")
        gitrun.run(repo, "remote", "set-head", "origin", "main", write=True)
    return repo


def apply(action, plan, journal, trace="t-1"):
    return action.apply(plan, journal=journal, trace_id=trace)


# ------------------------------------------------------------------ commit
def test_a_commit_on_main_goes_on_a_new_branch_named_from_the_message(tmp_path, journal):
    repo = make_repo(tmp_path)
    (repo / "readme.md").write_text("hello world\n", encoding="utf-8")
    plan = gitops.commit(folder=str(repo), message="Fix the greeting")
    said = plan.changes[0].describe()
    assert "new branch, fix-the-greeting" in said and "as eswaroy" in said
    done = apply(gitops.commit, plan, journal)
    assert done["branch"] == "fix-the-greeting"
    assert gitrun.run(repo, "log", "-1", "--format=%s %an").strip() == "Fix the greeting eswaroy"
    assert gitrun.run(repo, "rev-parse", "main").strip() != done["commit"]


def test_a_commit_on_a_feature_branch_stays_there(tmp_path, journal):
    repo = make_repo(tmp_path)
    gitrun.run(repo, "switch", "-q", "-c", "feature", write=True)
    (repo / "a.py").write_text("x = 1\n", encoding="utf-8")
    plan = gitops.commit(folder=str(repo), message="Add a")
    assert plan.detail["new_branch"] == ""
    done = apply(gitops.commit, plan, journal)
    assert done["branch"] == "feature"
    assert gitrun.run(repo, "status", "--porcelain").strip() == ""


def test_only_the_files_named_are_committed(tmp_path, journal):
    repo = make_repo(tmp_path)
    gitrun.run(repo, "switch", "-q", "-c", "feature", write=True)
    (repo / "a.py").write_text("a\n", encoding="utf-8")
    (repo / "b.py").write_text("b\n", encoding="utf-8")
    apply(gitops.commit, gitops.commit(folder=str(repo), message="Add a", paths=["a.py"]), journal)
    assert gitrun.run(repo, "show", "--name-only", "--format=", "HEAD").split() == ["a.py"]
    assert "b.py" in gitrun.run(repo, "status", "--porcelain")


def test_nothing_to_commit_is_said(tmp_path):
    repo = make_repo(tmp_path)
    with pytest.raises(PlanError, match="nothing to commit"):
        gitops.commit(folder=str(repo), message="x")


def test_a_message_is_made_from_the_file_names_without_a_model(tmp_path):
    repo = make_repo(tmp_path)
    (repo / "readme.md").write_text("changed\n", encoding="utf-8")
    plan = gitops.commit(folder=str(repo))
    assert plan.detail["message"] == "Update readme.md"
    assert "made from the file names" in plan.changes[0].describe()


def test_a_commit_as_someone_else_is_refused(tmp_path, scratch_git_identity):
    scratch_git_identity.write_text("[user]\n\tname = someone\n\temail = s@example.com\n",
                                    encoding="utf-8")  # fmt: skip
    repo = make_repo(tmp_path, remote=False)
    (repo / "readme.md").write_text("changed\n", encoding="utf-8")
    with pytest.raises(PlanError, match="made as eswaroy"):
        gitops.commit(folder=str(repo), message="x")


def test_a_key_in_the_change_makes_the_gate_always_ask(tmp_path):
    repo = make_repo(tmp_path)
    key = "sk-" + "proj" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4"
    (repo / "config.py").write_text(f'OPENAI = "{key}"\n', encoding="utf-8")
    plan = gitops.commit(folder=str(repo), message="Add config")
    assert "looks like" in plan.changes[0].always_ask
    assert key not in plan.changes[0].always_ask


def test_a_refusing_hook_leaves_nothing_made(tmp_path, journal):
    repo = make_repo(tmp_path)
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\necho 'ruff: E501 line too long'\nexit 1\n", encoding="utf-8",
                    newline="\n")  # fmt: skip
    (repo / "readme.md").write_text("changed\n", encoding="utf-8")
    plan = gitops.commit(folder=str(repo), message="Change readme")
    assert "pre-commit hook" in plan.changes[0].describe()
    with pytest.raises(gitops.GitRefused, match="E501"):
        apply(gitops.commit, plan, journal)
    assert gitrun.run(repo, "branch", "--show-current").strip() == "main"
    assert gitrun.run(repo, "branch", "--list", "change-readme").strip() == ""
    assert gitrun.run(repo, "diff", "--cached", "--name-only").strip() == ""
    assert journal.remote_entries("t-1")[0].status == "failed"


def test_undo_takes_a_commit_back_and_keeps_the_changes(tmp_path, journal):
    repo = make_repo(tmp_path)
    (repo / "readme.md").write_text("changed\n", encoding="utf-8")
    apply(gitops.commit, gitops.commit(folder=str(repo), message="Change it"), journal)
    journal.undo("t-1")
    assert gitrun.run(repo, "branch", "--show-current").strip() == "main"
    assert gitrun.run(repo, "branch", "--list", "change-it").strip() == ""
    assert (repo / "readme.md").read_text(encoding="utf-8") == "changed\n"
    assert gitrun.run(repo, "log", "--format=%s").split() == ["first"]


def test_undo_leaves_a_repository_that_moved_on(tmp_path, journal):
    repo = make_repo(tmp_path)
    gitrun.run(repo, "switch", "-q", "-c", "feature", write=True)
    (repo / "a.py").write_text("a\n", encoding="utf-8")
    apply(gitops.commit, gitops.commit(folder=str(repo), message="Add a"), journal)
    (repo / "b.py").write_text("b\n", encoding="utf-8")
    gitrun.run(repo, "add", "b.py", write=True)
    gitrun.run(repo, "commit", "-q", "-m", "owner's own", write=True)
    results = journal.undo("t-1")
    assert not results[0].reversed and "moved on" in results[0].reason
    assert gitrun.run(repo, "log", "-1", "--format=%s").strip() == "owner's own"


# ------------------------------------------------------------------ switch, stash, revert
def test_switch_creates_and_undo_deletes_an_unused_branch(tmp_path, journal):
    repo = make_repo(tmp_path)
    plan = gitops.switch(folder=str(repo), branch="fix-login", create=True)
    apply(gitops.switch, plan, journal)
    assert gitrun.run(repo, "branch", "--show-current").strip() == "fix-login"
    journal.undo("t-1")
    assert gitrun.run(repo, "branch", "--show-current").strip() == "main"
    assert gitrun.run(repo, "branch", "--list", "fix-login").strip() == ""


def test_switch_to_a_missing_branch_says_how_to_make_one(tmp_path):
    repo = make_repo(tmp_path)
    with pytest.raises(PlanError, match="create a branch called nope"):
        gitops.switch(folder=str(repo), branch="nope")


def test_stash_and_undo(tmp_path, journal):
    repo = make_repo(tmp_path)
    (repo / "readme.md").write_text("work\n", encoding="utf-8")
    (repo / "new.txt").write_text("n\n", encoding="utf-8")
    apply(gitops.stash, gitops.stash(folder=str(repo)), journal)
    assert gitrun.run(repo, "status", "--porcelain").strip() == ""
    journal.undo("t-1")
    assert (repo / "readme.md").read_text(encoding="utf-8") == "work\n"
    assert (repo / "new.txt").exists()


def test_revert_the_last_commit_and_undo_it(tmp_path, journal):
    repo = make_repo(tmp_path)
    (repo / "readme.md").write_text("two\n", encoding="utf-8")
    gitrun.run(repo, "commit", "-q", "-am", "second", write=True)
    apply(gitops.revert, gitops.revert(folder=str(repo)), journal)
    assert (repo / "readme.md").read_text(encoding="utf-8") == "hello\n"
    journal.undo("t-1")
    assert (repo / "readme.md").read_text(encoding="utf-8") == "two\n"


# ------------------------------------------------------------------ push and pull
def test_push_a_feature_branch(tmp_path, journal, vault, local_remotes):
    repo = make_repo(tmp_path)
    gitrun.run(repo, "switch", "-q", "-c", "feature", write=True)
    (repo / "a.py").write_text("a\n", encoding="utf-8")
    gitrun.run(repo, "add", "a.py", write=True)
    gitrun.run(repo, "commit", "-q", "-m", "Add a", write=True)
    plan = gitops.push(folder=str(repo))
    change = plan.changes[0]
    assert "1 commit(s), Add a" in change.describe() and change.irreversible
    done = apply(gitops.push, plan, journal)
    assert done["commits"] == 1
    remote = tmp_path / "remote.git"
    assert gitrun.run(remote, "rev-parse", "feature").strip() == gitrun.run(
        repo, "rev-parse", "feature").strip()  # fmt: skip
    assert journal.remote_entries("t-1")[0].reversible is False


def test_the_default_branch_is_never_pushed(tmp_path, vault, local_remotes):
    repo = make_repo(tmp_path)
    (repo / "readme.md").write_text("x\n", encoding="utf-8")
    gitrun.run(repo, "commit", "-q", "-am", "on main", write=True)
    with pytest.raises(PlanError, match="pull requests"):
        gitops.push(folder=str(repo))


def test_push_without_a_write_token_says_how_to_make_one(tmp_path, monkeypatch, local_remotes):
    monkeypatch.setattr(github, "vault_factory", lambda: SecretsVault(backend=InMemoryBackend()))
    monkeypatch.setattr(github, "client_factory", lambda: SimpleNamespace(close=lambda: None))
    repo = make_repo(tmp_path)
    gitrun.run(repo, "switch", "-q", "-c", "feature", write=True)
    gitrun.run(repo, "commit", "-q", "--allow-empty", "-m", "e", write=True)
    with pytest.raises(PlanError, match="github_write_token"):
        gitops.push(folder=str(repo))


def test_push_of_nothing_new_is_said(tmp_path, vault, local_remotes):
    repo = make_repo(tmp_path)
    gitrun.run(repo, "switch", "-q", "-c", "feature", write=True)
    setup(repo, "push", "-q", "origin", "feature")
    with pytest.raises(PlanError, match="nothing GitHub does not have"):
        gitops.push(folder=str(repo))


def test_a_branch_that_moved_after_the_plan_is_not_pushed(tmp_path, journal, vault, local_remotes):
    repo = make_repo(tmp_path)
    gitrun.run(repo, "switch", "-q", "-c", "feature", write=True)
    gitrun.run(repo, "commit", "-q", "--allow-empty", "-m", "one", write=True)
    plan = gitops.push(folder=str(repo))
    gitrun.run(repo, "commit", "-q", "--allow-empty", "-m", "two", write=True)
    with pytest.raises(gitops.GitRefused, match="moved on"):
        apply(gitops.push, plan, journal)


def test_pull_fast_forwards_and_undo_puts_it_back(tmp_path, journal, vault, local_remotes):
    repo = make_repo(tmp_path)
    gitrun.run(repo, "branch", "--set-upstream-to=origin/main", "main", write=True)
    other = tmp_path / "other"
    setup(tmp_path, "clone", "-q", (tmp_path / "remote.git").as_uri(), str(other))
    (other / "readme.md").write_text("from github\n", encoding="utf-8")
    gitrun.run(other, "commit", "-q", "-am", "upstream change", write=True)
    setup(other, "push", "-q", "origin", "main")
    before = gitrun.run(repo, "rev-parse", "HEAD").strip()
    done = apply(gitops.pull, gitops.pull(folder=str(repo)), journal)
    assert done["commits"] == 1
    assert (repo / "readme.md").read_text(encoding="utf-8") == "from github\n"
    journal.undo("t-1")
    assert gitrun.run(repo, "rev-parse", "HEAD").strip() == before
