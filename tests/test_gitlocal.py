"""git.status, git.diff, git.log, git.branches: reading a local repository (github-expert.md).

Real git on scratch repositories; nothing leaves the machine."""

from pathlib import Path

import pytest

from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.tools import gitlocal
from vesper.core import gitrun, workfolder


def repo_with_work(root: Path) -> Path:
    repo = root / "app"
    repo.mkdir()
    gitrun.run(repo, "init", "-q", "-b", "main", write=True)
    (repo / "readme.md").write_text("hello\n", encoding="utf-8")
    (repo / "src").mkdir()
    (repo / "src" / "app.py").write_text("print('a')\n", encoding="utf-8")
    gitrun.run(repo, "add", "-A", write=True)
    gitrun.run(repo, "commit", "-q", "-m", "first commit", write=True)
    (repo / "readme.md").write_text("hello\nworld\n", encoding="utf-8")
    (repo / "src" / "app.py").write_text("print('b')\n", encoding="utf-8")
    gitrun.run(repo, "add", "src/app.py", write=True)
    (repo / "notes.txt").write_text("new\n", encoding="utf-8")
    return repo


def test_status_says_branch_changes_and_what_to_do_next(tmp_path):
    repo = repo_with_work(tmp_path)
    found = gitlocal.status(folder=str(repo))
    assert found["branch"] == "main"
    assert found["staged"] == ["src/app.py"]
    assert found["unstaged"] == ["readme.md"]
    assert found["untracked"] == ["notes.txt"]
    assert "main" in found["said"] and "3 files" in found["said"]
    assert any("commit" in step for step in found["next"])
    assert found["head"] == gitrun.run(repo, "rev-parse", "HEAD").strip()


def test_status_of_a_clean_repository(tmp_path):
    repo = repo_with_work(tmp_path)
    gitrun.run(repo, "add", "-A", write=True)
    gitrun.run(repo, "commit", "-q", "-m", "second", write=True)
    found = gitlocal.status(folder=str(repo))
    assert found["clean"] is True
    assert "nothing to commit" in found["said"].lower()


def test_status_uses_the_folder_in_front(tmp_path):
    repo = repo_with_work(tmp_path)
    (repo / "src" / "deep").mkdir()

    @workfolder.applied
    def run_request(text, *, entry_point="cli", cwd=None):
        return gitlocal.status()

    assert run_request("git status", cwd=repo / "src" / "deep")["branch"] == "main"


def test_status_with_no_repository_says_how_to_name_one(tmp_path):
    with pytest.raises(PreconditionError, match="folder"):
        gitlocal.status()
    with pytest.raises(PreconditionError, match="not inside a git repository"):
        gitlocal.status(folder=str(tmp_path))


def test_diff_lists_files_and_the_patch(tmp_path):
    repo = repo_with_work(tmp_path)
    found = gitlocal.diff(folder=str(repo))
    assert [f["path"] for f in found["files"]] == ["readme.md", "src/app.py"]
    assert "+world" in found["patch"]
    assert "notes.txt" in found["said"]  # a new file is said, since no diff shows it
    staged = gitlocal.diff(folder=str(repo), staged=True)
    assert [f["path"] for f in staged["files"]] == ["src/app.py"]


def test_diff_of_one_file_and_against_a_branch(tmp_path):
    repo = repo_with_work(tmp_path)
    one = gitlocal.diff(folder=str(repo), path="src/app.py")
    assert [f["path"] for f in one["files"]] == ["src/app.py"]
    against = gitlocal.diff(folder=str(repo), against="main")
    assert {f["path"] for f in against["files"]} == {"readme.md", "src/app.py"}


def test_diff_refuses_a_path_outside_the_repository(tmp_path):
    repo = repo_with_work(tmp_path)
    with pytest.raises(PreconditionError):
        gitlocal.diff(folder=str(repo), path="../elsewhere.txt")


def test_diff_never_shows_a_key(tmp_path):
    repo = repo_with_work(tmp_path)
    key = "sk-" + "proj" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4"
    (repo / "readme.md").write_text(f"OPENAI_API_KEY={key}\n", encoding="utf-8")
    found = gitlocal.diff(folder=str(repo))
    assert key not in found["patch"]


def test_log_lists_commits_with_their_pages(tmp_path):
    repo = repo_with_work(tmp_path)
    gitrun.run(repo, "remote", "add", "origin", "https://github.com/ada/tool.git", write=True)
    found = gitlocal.log(folder=str(repo), count=5)
    assert found["results"][0]["title"] == "first commit"
    assert found["results"][0]["url"].startswith("https://github.com/ada/tool/commit/")
    assert "eswaroy" in found["results"][0]["detail"]


def test_log_of_one_file(tmp_path):
    repo = repo_with_work(tmp_path)
    found = gitlocal.log(folder=str(repo), path="readme.md")
    assert found["count"] == 1


def test_branches_mark_the_current_one(tmp_path):
    repo = repo_with_work(tmp_path)
    gitrun.run(repo, "branch", "feature", write=True)
    found = gitlocal.branches(folder=str(repo))
    titles = [r["title"] for r in found["results"]]
    assert titles[0] == "main (current)"
    assert "feature" in titles
