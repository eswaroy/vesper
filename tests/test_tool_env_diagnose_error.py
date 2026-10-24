"""env.diagnose_error: facts read from this machine, and fixes that are never run."""

import socket
import tempfile
from pathlib import Path

import pytest

from vesper.capabilities.registry import Registry
from vesper.capabilities.tools.environment import (
    diagnose_error,
    probe_command,
    probe_git,
    probe_package,
    venv_interpreter,
)
from vesper.core.executor import ExecutionStatus, Executor
from vesper.verify.checks.environment import diagnosis_facts_hold, diagnosis_is_actionable
from vesper.verify.contract import CheckContext

MISSING_PACKAGE = "definitely_not_installed_xyz"


@pytest.fixture(scope="module")
def spec():
    return Registry.load().get("env.diagnose_error")


def context(spec):
    return CheckContext(spec=spec)


# ------------------------------------------------------------------ the binding rules
def test_the_spec_keeps_the_rules_the_swap_record_set(spec):
    """documents/starter-twelve-swaps.md makes these binding; changing one needs that record."""
    assert spec.handler.sandbox is False  # the environment is the thing being diagnosed
    assert spec.side_effects.value == "FILESYSTEM_READ"
    assert spec.max_sensitivity.value == "CRITICAL"
    assert spec.requires_network is False
    assert len(spec.intent.triggers) >= 9  # triggers first: one per error signature


@pytest.mark.parametrize(
    ("text", "signature"),
    [
        ("ModuleNotFoundError: No module named 'pandas'", "module_not_found"),
        ("ImportError: No module named requests", "module_not_found"),
        ("'ffmpeg' is not recognized as an internal or external command", "not_recognized"),
        ("bash: ffmpeg: command not found", "not_recognized"),
        ("OSError: [Errno 98] Address already in use", "port_in_use"),
        ("! [rejected]  main -> main (fetch first)", "git_rejected"),
        ("error: failed to push some refs to 'origin'", "git_rejected"),
        ("SyntaxError: (unicode error) 'unicodeescape' codec can't decode bytes", "path_escape"),
        ("FileNotFoundError: [Errno 2] No such file or directory: 'report.pdf'", "file_not_found"),
        ("PermissionError: [Errno 13] Permission denied: 'book.xlsx'", "permission"),
        # Shapes the golden set found missing on its first run, 2026-09-18.
        (
            "FileNotFoundError: [WinError 2] The system cannot find the file specified",
            "file_not_found",
        ),
        (r"java.io.FileNotFoundException: C:\hadoop\VERSION (Access is denied)", "permission"),
        ("pkl : The term 'pkl' is not recognized as the name of a cmdlet", "not_recognized"),
        ("Error: JAVA_HOME is not set and no 'java' command could be found", "java_env"),
        (
            "Activate.ps1 cannot be loaded because running scripts is disabled on this system",
            "venv_activation",
        ),
        ("Segmentation fault (core dumped)", "unrecognised"),
    ],
)
def test_every_signature_is_recognised(text, signature, tmp_path):
    assert diagnose_error(text, str(tmp_path))["signature"] == signature


# ------------------------------------------------------------------ the diagnosis
def test_a_missing_package_is_reported_against_this_projects_interpreter():
    result = diagnose_error(f"ModuleNotFoundError: No module named '{MISSING_PACKAGE}'")
    fact = next(f for f in result["facts"] if f["kind"] == "package_missing")
    assert fact["subject"] == MISSING_PACKAGE
    assert fact["interpreter"] == result["interpreter"]
    assert any("pip install" in fix for fix in result["fix_commands"])


def test_a_package_that_is_installed_points_at_the_interpreter_mismatch_instead():
    """The corpus's commonest case: installed, but the failing run used another python."""
    result = diagnose_error("ModuleNotFoundError: No module named 'pytest'")
    assert any(f["kind"] == "package_present" for f in result["facts"])
    assert "different interpreter" in result["summary"]
    assert not any("pip install" in fix for fix in result["fix_commands"])


def test_a_fix_command_is_only_ever_text():
    """Diagnose, never fix: the package must still be missing after a diagnosis."""
    interpreter = venv_interpreter(Path.cwd())
    assert not probe_package(interpreter, MISSING_PACKAGE)
    diagnose_error(f"ModuleNotFoundError: No module named '{MISSING_PACKAGE}'")
    assert not probe_package(interpreter, MISSING_PACKAGE)


def test_an_unrecognised_error_says_so_instead_of_guessing(tmp_path):
    result = diagnose_error("Segmentation fault (core dumped)", str(tmp_path))
    assert result["fix_commands"] == []
    assert "does not match any signature" in result["summary"]


def test_a_port_actually_in_use_is_reported_as_busy():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as held:
        held.bind(("127.0.0.1", 0))
        held.listen(1)
        port = held.getsockname()[1]
        result = diagnose_error(f"OSError: [Errno 98] Address already in use: port {port}")
        fact = next(f for f in result["facts"] if f["kind"].startswith("port_"))
        assert fact == {
            "kind": "port_busy",
            "subject": port,
            "statement": f"port {port} is in use on 127.0.0.1",
        }
        assert result["fix_commands"]


def test_a_free_port_is_not_claimed_to_be_busy():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    result = diagnose_error(f"OSError: [Errno 98] Address already in use: port {port}")
    assert any(f["kind"] == "port_free" for f in result["facts"])
    assert "free now" in result["summary"]


def test_a_file_that_does_exist_points_at_the_working_directory(tmp_path):
    (tmp_path / "report.pdf").write_bytes(b"%PDF-1.4\n")
    result = diagnose_error(
        "FileNotFoundError: [Errno 2] No such file or directory: 'report.pdf'", str(tmp_path)
    )
    assert any(f["kind"] == "path_present" for f in result["facts"])
    assert "different working directory" in result["summary"]


def test_an_error_that_names_no_path_still_says_something_useful(tmp_path):
    """A recognised signature with no fix commands fails diagnosis_is_actionable."""
    for text in (
        "FileNotFoundError: [WinError 2] The system cannot find the file specified",
        "java.io.FileNotFoundException: VERSION (Access is denied)",
    ):
        result = diagnose_error(text, str(tmp_path))
        assert result["fix_commands"], text
        assert result["facts"], text
        assert str(tmp_path) in result["summary"] or result["facts"][0]["subject"] == str(tmp_path)


# ------------------------------------------------------------- git, without running git
def make_repo(tmp_path, *, upstream_commit=None, packed=False):
    git = tmp_path / ".git"
    (git / "refs" / "heads").mkdir(parents=True)
    (git / "refs" / "remotes" / "origin").mkdir(parents=True)
    (git / "HEAD").write_text("ref: refs/heads/work\n", encoding="utf-8")
    (git / "refs" / "heads" / "work").write_text("a" * 40 + "\n", encoding="utf-8")
    (git / "config").write_text(
        '[branch "work"]\n\tremote = origin\n\tmerge = refs/heads/work\n', encoding="utf-8"
    )
    if upstream_commit and packed:
        (git / "packed-refs").write_text(
            f"# pack-refs with: peeled\n{upstream_commit} refs/remotes/origin/work\n",
            encoding="utf-8",
        )
    elif upstream_commit:
        (git / "refs" / "remotes" / "origin" / "work").write_text(
            upstream_commit + "\n", encoding="utf-8"
        )
    return tmp_path


def test_git_state_is_read_from_the_repository_not_from_running_git(tmp_path):
    state = probe_git(make_repo(tmp_path, upstream_commit="b" * 40))
    assert state["branch"] == "work" and state["upstream"] == "work"
    assert state["diverged"] is True


def test_a_packed_upstream_ref_is_found(tmp_path):
    state = probe_git(make_repo(tmp_path, upstream_commit="a" * 40, packed=True))
    assert state["remote_commit"] == "a" * 40 and state["diverged"] is False


def _repo(git, branch, *, remote="origin", merge=None, local="a" * 40, upstream="b" * 40):
    merge = merge or branch
    (git / "refs" / "heads" / branch).parent.mkdir(parents=True, exist_ok=True)
    (git / "refs" / "heads" / branch).write_text(local + "\n", encoding="utf-8")
    (git / "refs" / "remotes" / remote / merge).parent.mkdir(parents=True, exist_ok=True)
    (git / "refs" / "remotes" / remote / merge).write_text(upstream + "\n", encoding="utf-8")
    (git / "config").write_text(
        f'[branch "{branch}"]\n\tremote = {remote}\n\tmerge = refs/heads/{merge}\n',
        encoding="utf-8",
    )


def test_a_branch_name_with_a_slash_is_kept_whole(tmp_path):
    """Found 2026-10-24: "feat/skill-stack" was read as "skill-stack", its upstream was never
    found, and the fix offered was ``git push -u origin skill-stack``: a stray new branch."""
    git = tmp_path / ".git"
    git.mkdir()
    (git / "HEAD").write_text("ref: refs/heads/feat/skill-stack\n", encoding="utf-8")
    _repo(git, "feat/skill-stack")
    state = probe_git(tmp_path)
    assert state["branch"] == "feat/skill-stack" and state["upstream"] == "feat/skill-stack"
    assert state["diverged"] is True
    result = diagnose_error("! [rejected] feat/skill-stack -> feat/skill-stack (fetch first)",
                            str(tmp_path))  # fmt: skip
    assert result["fix_commands"][:2] == ["git pull --rebase origin feat/skill-stack",
                                          "git push origin feat/skill-stack"]  # fmt: skip


def test_an_upstream_on_another_remote_under_another_name_is_pulled_and_pushed_there(tmp_path):
    git = tmp_path / ".git"
    git.mkdir()
    (git / "HEAD").write_text("ref: refs/heads/dev\n", encoding="utf-8")
    _repo(git, "dev", remote="upstream", merge="main")
    result = diagnose_error("! [rejected] dev -> main (non-fast-forward)", str(tmp_path))
    assert result["fix_commands"][:2] == ["git pull --rebase upstream main",
                                          "git push upstream dev:main"]  # fmt: skip


@pytest.mark.parametrize("relative", [True, False])
def test_a_git_worktree_is_a_repository(tmp_path, relative):
    """Found 2026-10-07 (local-models handover, section 7): in a worktree ``.git`` is a file
    naming the worktree's own folder, whose ``commondir`` leads to the shared refs and config."""
    main = tmp_path / "main" / ".git"
    own = main / "worktrees" / "wt"
    own.mkdir(parents=True)
    (own / "HEAD").write_text("ref: refs/heads/feature/x\n", encoding="utf-8")
    (own / "commondir").write_text("../..\n", encoding="utf-8")
    _repo(main, "feature/x", local="c" * 40, upstream="c" * 40)
    tree = tmp_path / "wt"
    tree.mkdir()
    pointer = "../main/.git/worktrees/wt" if relative else str(own)
    (tree / ".git").write_text(f"gitdir: {pointer}\n", encoding="utf-8")
    state = probe_git(tree)
    assert state["repository"] is True and state["branch"] == "feature/x"
    assert state["local_commit"] == state["remote_commit"] == "c" * 40
    assert state["diverged"] is False


def test_a_git_file_that_points_nowhere_is_not_a_repository(tmp_path):
    (tmp_path / ".git").write_text("gitdir: ../missing/.git\n", encoding="utf-8")
    assert probe_git(tmp_path) == {"repository": False}
    (tmp_path / ".git").write_text("not a pointer\n", encoding="utf-8")
    assert probe_git(tmp_path) == {"repository": False}


def test_a_diverged_branch_is_told_the_remote_is_ahead(tmp_path):
    repo = make_repo(tmp_path, upstream_commit="b" * 40)
    result = diagnose_error("! [rejected] work -> work (fetch first)", str(repo))
    assert "the remote has work this branch does not" in result["summary"]
    assert result["fix_commands"][0] == "git pull --rebase origin work"


def test_a_branch_with_no_upstream_is_told_that_instead(tmp_path):
    repo = make_repo(tmp_path)
    (repo / ".git" / "config").write_text("[core]\n", encoding="utf-8")
    result = diagnose_error("error: failed to push some refs", str(repo))
    assert "no upstream branch configured" in result["summary"]
    assert result["fix_commands"] == ["git push -u origin work"]


def test_a_directory_that_is_not_a_repository_is_not_diagnosed_as_one(tmp_path):
    result = diagnose_error("! [rejected] main -> main", str(tmp_path))
    assert "not a git repository" in result["facts"][0]["statement"]


# ------------------------------------------------------------------ the checks
def test_facts_that_hold_pass_and_a_falsified_fact_fails(spec):
    result = diagnose_error(f"ModuleNotFoundError: No module named '{MISSING_PACKAGE}'")
    assert diagnosis_facts_hold(result, {}, context(spec)).passed

    lied = dict(result)
    lied["facts"] = [
        {**fact, "kind": "package_present"} if fact["kind"] == "package_missing" else fact
        for fact in result["facts"]
    ]
    checked = diagnosis_facts_hold(lied, {}, context(spec))
    assert not checked.passed and "package missing is true" in checked.reason
    assert not checked.repairable


def test_a_claim_about_a_command_is_re_checked(spec):
    fact = {"kind": "command_found", "subject": "a-command-that-does-not-exist", "resolved": "x"}
    assert probe_command(fact["subject"]) is None
    result = {"facts": [fact], "summary": "s", "fix_commands": []}
    assert not diagnosis_facts_hold(result, {}, context(spec)).passed


def test_a_git_claim_the_repository_contradicts_fails(spec, tmp_path):
    repo = make_repo(tmp_path, upstream_commit="a" * 40)  # not diverged
    result = diagnose_error("! [rejected] work -> work", str(repo))
    forged = dict(result, summary="the remote has work this branch does not, so it was refused")
    checked = diagnosis_facts_hold(forged, {}, context(spec))
    assert not checked.passed and "no divergence" in checked.reason


def test_a_recognised_error_with_nothing_to_do_is_not_a_diagnosis(spec):
    result = {"signature": "module_not_found", "summary": "it is missing", "fix_commands": []}
    checked = diagnosis_is_actionable(result, {}, context(spec))
    assert not checked.passed and "offers nothing to do" in checked.reason


def test_an_unrecognised_error_may_not_carry_fix_commands(spec):
    result = {"signature": "unrecognised", "summary": "no idea", "fix_commands": ["pip install x"]}
    checked = diagnosis_is_actionable(result, {}, context(spec))
    assert not checked.passed and "must say it does not know" in checked.reason


def test_fix_commands_must_be_text(spec):
    result = {"signature": "module_not_found", "summary": "s", "fix_commands": [["pip", "install"]]}
    checked = diagnosis_is_actionable(result, {}, context(spec))
    assert not checked.passed and "never runs them" in checked.reason


# ------------------------------------------------------------------ end to end
@pytest.mark.parametrize(
    "text",
    [
        "ModuleNotFoundError: No module named 'pandas'",
        "'ffmpeg' is not recognized as an internal or external command",
        "! [rejected]  main -> main (fetch first)",
        "Segmentation fault (core dumped)",
    ],
)
def test_the_whole_run_passes_verification(spec, text):
    executor = Executor(runs_root=Path(tempfile.mkdtemp()) / "runs")
    run = executor.execute(spec, {"error_text": text, "project_path": str(Path.cwd())})
    assert run.status is ExecutionStatus.SUCCEEDED, run.reason
