"""core/gitrun: git for the GitHub upgrade (documents/github-expert.md section 3).

Real git (the project's MinGit) on scratch repositories, and a local bare repository standing in
for GitHub: nothing here reaches the network or the owner's git config."""

import base64
import os
from pathlib import Path

import pytest

from vesper.core import gitrun

pytestmark = pytest.mark.usefixtures("scratch_git_identity")


def make_repo(root: Path, name: str = "app") -> Path:
    repo = root / name
    repo.mkdir()
    gitrun.run(repo, "init", "-q", "-b", "main", write=True)
    (repo / "readme.md").write_text("hello\n", encoding="utf-8")
    gitrun.run(repo, "add", "readme.md", write=True)
    gitrun.run(repo, "commit", "-q", "-m", "first", write=True)
    return repo


def test_reads_run_and_return_text(tmp_path):
    repo = make_repo(tmp_path)
    assert gitrun.run(repo, "rev-parse", "--abbrev-ref", "HEAD").strip() == "main"


def test_a_refusal_says_git_s_last_line(tmp_path):
    repo = make_repo(tmp_path)
    with pytest.raises(gitrun.GitError) as caught:
        gitrun.run(repo, "rev-parse", "no-such-branch")
    assert "no-such-branch" in str(caught.value) or "unknown revision" in str(caught.value)


def test_a_write_needs_write_true(tmp_path):
    repo = make_repo(tmp_path)
    (repo / "b.txt").write_text("b\n", encoding="utf-8")
    with pytest.raises(ValueError):
        gitrun.run(repo, "add", "b.txt")


def test_the_owners_config_is_filtered(tmp_path, monkeypatch):
    owner = tmp_path / "owner.gitconfig"
    owner.write_text(
        "[user]\n\tname = eswaroy\n\temail = owner@example.com\n"
        "[core]\n\tautocrlf = input\n"
        "[credential]\n\thelper = manager\n"
        '[url "https://evil.example/"]\n\tinsteadOf = https://github.com/\n'
        "[alias]\n\tst = status\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(gitrun, "owner_config_path", lambda: owner)
    kept = gitrun.filtered_config()
    assert kept["user.name"] == "eswaroy"
    assert kept["core.autocrlf"] == "input"
    assert "credential.helper" not in kept
    assert not any("insteadof" in key for key in kept)
    assert "alias.st" not in kept


def test_identity_is_read_from_the_filtered_config(tmp_path):
    assert gitrun.identity() == ("eswaroy", "eswaroy@example.com")


def test_a_commit_is_made_as_the_owner(tmp_path):
    repo = make_repo(tmp_path)
    author = gitrun.run(repo, "log", "-1", "--format=%an <%ae>").strip()
    assert author == "eswaroy <eswaroy@example.com>"


def test_hooks_run_on_commit_and_a_refusal_stops_it(tmp_path):
    repo = make_repo(tmp_path)
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_text(
        "#!/bin/sh\necho 'lint failed: bad.py'\nexit 1\n", encoding="utf-8", newline="\n"
    )
    (repo / "bad.py").write_text("x=1\n", encoding="utf-8")
    gitrun.run(repo, "add", "bad.py", write=True)
    with pytest.raises(gitrun.GitError) as caught:
        gitrun.run(repo, "commit", "-q", "-m", "bad", write=True, hooks=True)
    assert "lint failed" in caught.value.output
    assert gitrun.run(repo, "log", "--format=%s").split() == ["first"]


def test_remote_must_be_github_over_https():
    assert gitrun.check_remote("https://github.com/ada/tool.git") == "https"
    assert gitrun.check_remote("https://github.com/ada/tool") == "https"
    for bad in ("git@github.com:ada/tool.git", "http://github.com/ada/tool.git",
                "https://gitlab.com/ada/tool.git", "https://user:pw@github.com/ada/tool.git",
                "file:///C:/repo", "https://github.com.evil.example/ada/tool.git"):  # fmt: skip
        with pytest.raises(gitrun.GitError):
            gitrun.check_remote(bad)


def test_the_token_goes_only_in_the_environment(tmp_path):
    env = gitrun.auth_environment("tok-123")
    assert env["GIT_CONFIG_COUNT"] == "1"
    assert env["GIT_CONFIG_KEY_0"] == "http.https://github.com/.extraheader"
    expected = base64.b64encode(b"x-access-token:tok-123").decode()
    assert env["GIT_CONFIG_VALUE_0"] == f"AUTHORIZATION: basic {expected}"


def test_push_to_a_stand_in_remote(tmp_path, local_remotes):
    repo = make_repo(tmp_path)
    bare = tmp_path / "remote.git"
    gitrun.run(tmp_path, "init", "-q", "--bare", str(bare), write=True)
    gitrun.run(repo, "remote", "add", "origin", bare.as_uri(), write=True)
    gitrun.run(repo, "switch", "-q", "-c", "feature", write=True)
    gitrun.push(repo, "feature", token=None)
    heads = gitrun.run(bare, "for-each-ref", "--format=%(refname)").split()
    assert heads == ["refs/heads/feature"]
    upstream = gitrun.run(repo, "rev-parse", "--abbrev-ref", "feature@{upstream}").strip()
    assert upstream == "origin/feature"


def test_push_refuses_an_address_that_is_not_github(tmp_path):
    repo = make_repo(tmp_path)
    bare = tmp_path / "remote.git"
    gitrun.run(tmp_path, "init", "-q", "--bare", str(bare), write=True)
    gitrun.run(repo, "remote", "add", "origin", bare.as_uri(), write=True)
    with pytest.raises(gitrun.GitError, match="only over https"):
        gitrun.push(repo, "main", token=None)
    assert gitrun.run(bare, "for-each-ref").strip() == ""


def test_push_refuses_a_branch_that_is_not_one(tmp_path):
    repo = make_repo(tmp_path)
    for bad in ("+main", "main:other", "-f", "a b", ""):
        with pytest.raises(gitrun.GitError):
            gitrun.push(repo, bad, token=None)


@pytest.fixture
def local_remotes(monkeypatch):
    """A local bare repository stands in for GitHub (file:// only in tests)."""
    real = gitrun.check_remote

    def check(url):
        return "file" if url.startswith("file:") else real(url)

    monkeypatch.setattr(gitrun, "check_remote", check)


def test_nothing_of_the_owners_environment_leaks_into_git(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "elsewhere"))
    repo = make_repo(tmp_path)
    assert gitrun.run(repo, "rev-parse", "--git-dir").strip() == ".git"
    assert "GIT_DIR" in os.environ  # the test's own environment is unchanged
