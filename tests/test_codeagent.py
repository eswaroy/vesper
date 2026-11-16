"""Handing coding work to a coding agent (2026-10-16, feature 3 of the engineer features):
code.delegate, code.agent_result, code.apply_agent_changes, and the repository key scan.

The owner's Claude Code is never started: a stand-in agent edits the copy the way the real one
would, and returns the JSON it prints. Repositories are scratch git repositories made with the
project's MinGit; the registry is scratch (conftest)."""

import json
from pathlib import Path

import pytest

from vesper.capabilities.actions import codeagent
from vesper.capabilities.actions.filesystem import PlanError
from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.tools import codeagent as result_tool
from vesper.core import agentwords, reposcan
from vesper.core.paths import home
from vesper.memory import agentruns
from vesper.safety.undo import UndoJournal

FAKE_KEY = "sk-" + "proj" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4"  # assembled: no key-shaped literal


def git(repo, *args):
    return reposcan.git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", *args)


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "project"
    (root / "src").mkdir(parents=True)
    (root / "src" / "app.py").write_bytes(b"def add(a, b):\n    return a + b\n")
    (root / "src" / "old.py").write_bytes(b"x = 1\n")
    (root / "notes.txt").write_bytes(b"line one\r\nline two\r\n")
    git(root, "init", "--quiet")
    git(root, "add", "--all")
    git(root, "commit", "--quiet", "-m", "start")
    return root


@pytest.fixture
def claude(monkeypatch, tmp_path):
    """A stand-in for Claude Code's executable, so the plan finds one."""
    from vesper.core import binaries

    stand_in = tmp_path / "claude.exe"
    stand_in.write_bytes(b"")
    monkeypatch.setitem(binaries.KNOWN_BINARIES, "claude_code", lambda: stand_in)
    return stand_in


class Agent:
    """What the agent does in the copy, and the JSON it prints at the end."""

    def __init__(self, edit=None, answer=None, code=0):
        self.edit, self.code = edit, code
        self.answer = answer or {"type": "result", "subtype": "success", "is_error": False,
                                 "result": "Added a sub function and its test.",
                                 "num_turns": 6, "total_cost_usd": 0.12}  # fmt: skip
        self.commands: list[list[str]] = []
        self.cwds: list[Path] = []

    def __call__(self, command, cwd, should_stop, timeout_s):
        self.commands.append(command)
        self.cwds.append(Path(cwd))
        if self.edit is not None:
            self.edit(Path(cwd))
        return self.code, json.dumps(self.answer), ""


def ordinary_edit(copy):
    (copy / "src" / "app.py").write_bytes(
        b"def add(a, b):\n    return a + b\n\n\ndef sub(a, b):\n    return a - b\n"
    )
    (copy / "tests").mkdir()
    (copy / "tests" / "test_app.py").write_bytes(b"from src.app import sub\n")
    (copy / "src" / "old.py").unlink()


# ------------------------------------------------------------------ the words
@pytest.mark.parametrize(("words", "task"), [
    ("have claude code fix issue 12 in D:\\code\\vesper", "fix issue 12"),
    ("ask claude to add type hints to utils.py", "add type hints to utils.py"),
    ("get the coding agent to write tests for the parser in C:/work/app",
     "write tests for the parser"),
    ("delegate the readme rewrite to claude code", "the readme rewrite"),
    ("tell claude code to refactor the cli module please", "refactor the cli module"),
    ("use claude code to fix the parser in D:\\code\\app", "fix the parser"),
    ("use the coding agent to add logging in C:/work/app", "add logging"),
    ("use claude to summarize this paper", None), ("use github to host my code", None),
    ("fix issue 12", None), ("ask john to review my pr", None),
    ("have claude summarize this paper", None),
])  # fmt: skip
def test_the_work_is_read_only_when_the_agent_is_named(words, task):
    assert agentwords.task(words) == task


@pytest.mark.parametrize(("words", "result", "apply"), [
    ("what did claude code change?", True, False), ("show me the agent's changes", True, False),
    ("is the coding agent done yet", True, False), ("what did i change", False, False),
    ("apply claude's changes", False, True), ("take the coding agent's work", False, True),
    ("apply the patch", False, False),
])  # fmt: skip
def test_asking_what_it_did_or_taking_it(words, result, apply):
    assert (agentwords.result_asked(words) is not None) is result
    assert (agentwords.apply_asked(words) is not None) is apply


# ------------------------------------------------------------------ the key scan
def test_the_scan_reads_tracked_files_only_and_marks_tests(repo):
    (repo / "config.py").write_text(f'API_KEY = "{FAKE_KEY}"\n', encoding="utf-8")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_x.py").write_text(f'KEY = "{FAKE_KEY}"\n', encoding="utf-8")
    (repo / "secret.env").write_text(f"OPENAI={FAKE_KEY}\n", encoding="utf-8")  # never added
    git(repo, "add", "config.py", "tests/test_x.py")
    git(repo, "commit", "--quiet", "-m", "keys")
    found = reposcan.scan(repo)
    where = sorted((f.path, f.line, f.in_test) for f in found.findings)
    assert ("config.py", 1, False) in where and ("tests/test_x.py", 1, True) in where
    assert not any(path == "secret.env" for path, _, _ in where)
    assert [f.path for f in found.outside_tests] == ["config.py", "config.py"]
    assert FAKE_KEY not in json.dumps([f.describe() for f in found.findings])


@pytest.mark.parametrize(("value", "secret"), [
    ("google_client_secret", False), ("secrets.token_urlsafe(32)", False),
    ("session.vault.has`", False), ("hunter2-not-real", False), ("short1", False),
    ("Zx81kQ0pLm2Nb7Vc", True), ("summer2024-q9!", True),
])  # fmt: skip
def test_an_assignment_counts_only_when_its_value_looks_like_a_secret(value, secret):
    assert reposcan.secret_like(value) is secret


def test_a_folder_outside_git_is_said_to_be(tmp_path):
    with pytest.raises(reposcan.RepoError):
        reposcan.top_level(tmp_path)


# ------------------------------------------------------------------ the plan
def test_the_plan_says_what_the_agent_gets_and_may_do(repo, claude):
    (repo / "notes.txt").write_bytes(b"changed but not committed\r\n")
    plan = codeagent.delegate.plan(task="add a sub function", folder=str(repo / "src"))
    assert plan.repo == repo.resolve() or plan.repo.samefile(repo)
    assert plan.base == git(repo, "rev-parse", "HEAD").strip() and plan.uncommitted == 1
    shown = plan.changes[0].describe()
    assert "1 uncommitted change(s) are left out" in shown and '"add a sub function"' in shown
    assert "no commands, no web" in shown and not plan.changes[0].always_ask


def test_keys_outside_tests_make_the_gate_ask_every_time(repo, claude):
    from vesper.capabilities.registry import Registry
    from vesper.safety.confirm import decide, settle
    from vesper.safety.side_effects import classify, combine

    (repo / "deploy.py").write_text(f'TOKEN = "{FAKE_KEY}"\n', encoding="utf-8")
    git(repo, "add", "deploy.py")
    git(repo, "commit", "--quiet", "-m", "oops")
    plan = codeagent.delegate.plan(task="tidy deploy.py", folder=str(repo))
    assert "deploy.py:1: looks like" in plan.changes[0].always_ask
    spec = Registry.load().get("code.delegate")
    decision = decide(spec, combine(classify("have claude code tidy deploy.py"), spec.side_effects),
                      {}, changes=plan.changes)  # fmt: skip
    assert decision.always and any("look like keys" in r for r in decision.reasons)
    assert settle(decision, pre_approved=True, ask=lambda d: None)[0] is False


@pytest.mark.parametrize(("folder", "problem"), [
    ("project", "not a full path"), ("C:/no/such/folder", "not a folder"),
])  # fmt: skip
def test_what_is_never_handed_over(claude, folder, problem):
    with pytest.raises(PlanError, match=problem):
        codeagent.delegate.plan(task="fix it", folder=folder)


def test_a_folder_not_in_git_and_a_personal_task_are_refused(tmp_path, repo, claude):
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(PlanError, match="not in a git repository"):
        codeagent.delegate.plan(task="fix it", folder=str(plain))
    with pytest.raises(PlanError, match="does not send it to Claude Code"):
        codeagent.delegate.plan(task="email ana@example.com the results", folder=str(repo))


def test_without_claude_code_installed_it_says_so(repo, monkeypatch, tmp_path):
    from vesper.core import binaries

    monkeypatch.setitem(binaries.KNOWN_BINARIES, "claude_code", lambda: tmp_path / "none.exe")
    with pytest.raises(PlanError, match="Claude Code is not installed"):
        codeagent.delegate.plan(task="fix it", folder=str(repo))


# ------------------------------------------------------------------ the agent's run
def run(repo, monkeypatch, agent, task="add a sub function", trace="t1"):
    from vesper.core import code_acceptance
    from vesper.safety.sandbox.contract import Enforcement, Isolation, Outcome, SandboxResult

    checks = repo / "checks"
    if not checks.exists():
        checks.mkdir()
        (checks / "test_owner.py").write_text(
            "from src.app import add\ndef test_add():\n    assert add(2, 3) == 5\n"
        )
        git(repo, "add", "checks/test_owner.py")
        git(repo, "commit", "--quiet", "-m", "owner acceptance")
    acceptance = repo.parent / "acceptance.json"
    acceptance.write_text(
        json.dumps(
            {
                "version": 1,
                "allowed_paths": ["*"],
                "tests": ["checks/test_owner.py"],
                "min_passed": 1,
                "timeout_s": 60,
                "constraints": ["Preserve addition"],
            }
        )
    )
    monkeypatch.setattr(codeagent, "launch", agent)
    plan = codeagent.delegate.plan(task=task, folder=str(repo), acceptance=str(acceptance))
    result = codeagent.delegate.apply(plan, journal=None, trace_id=trace)
    if result.get("worked"):

        class Container:
            def run(self, request):
                return SandboxResult(
                    request.run_id,
                    Outcome.OK,
                    {"exit_code": 0, "passed": 1, "failed": 0, "collected": 1},
                    None,
                    None,
                    "",
                    "",
                    0,
                    1,
                    "docker",
                    Isolation.CONTAINER,
                    Enforcement(True, True, True, True, True),
                )

        monkeypatch.setattr(code_acceptance, "backend_factory", Container)
        code_acceptance.validate(result["agent_run_id"], output=repo.parent / f"validation-{trace}")
    return result, plan


def test_the_agent_works_in_vesper_s_copy_with_files_tools_only(repo, claude, monkeypatch):
    agent = Agent(edit=ordinary_edit)
    before = (repo / "src" / "app.py").read_bytes()
    result, plan = run(repo, monkeypatch, agent)
    (command,) = agent.commands
    assert command[0] == str(claude) and command[1:3] == ["-p", "add a sub function"]
    assert command[command.index("--tools") + 1] == "Read,Edit,Write,Glob,Grep,NotebookEdit"
    assert "--strict-mcp-config" in command and "--no-session-persistence" in command
    assert command[command.index("--setting-sources") + 1] == "user"
    assert command[command.index("--permission-mode") + 1] == "acceptEdits"
    (cwd,) = agent.cwds  # a plain folder outside vesper's own, its git folder beside it
    assert cwd.parent.parent == agentruns.work_root() and not (cwd / ".git").exists()
    assert (cwd.parent / "git" / "HEAD").is_file()
    settings = json.loads(command[command.index("--settings") + 1])
    assert settings["disableAllHooks"] is True
    denied = settings["permissions"]["deny"]
    for place in (codeagent._rule_path(home()), codeagent._rule_path(cwd.parent / "git")):
        assert f"Read({place}/**)" in denied and f"Edit({place}/**)" in denied
    assert (repo / "src" / "app.py").read_bytes() == before  # the owner's repo is untouched
    assert git(repo, "status", "--porcelain").strip() == ""
    files = {f["path"]: (f["status"], f["added"], f["removed"]) for f in result["files"]}
    assert files == {"src/app.py": ("modified", 4, 0), "src/old.py": ("deleted", 0, 1),
                     "tests/test_app.py": ("added", 1, 0)}  # fmt: skip
    assert result["summary"] == "Added a sub function and its test." and result["cost_usd"] == 0.12
    patch = Path(result["patch"])
    assert patch.is_file() and "def sub(a, b):" in patch.read_text(encoding="utf-8")
    with agentruns.AgentStore() as store:
        kept = store.get(result["agent_run_id"])
    assert kept.state == "done" and kept.base == plan.base and len(kept.files) == 3


def test_a_git_folder_the_agent_makes_in_the_copy_is_never_read(repo, claude, monkeypatch):
    def nested(copy):  # a repository whose settings would run a program when git looks at it
        ordinary_edit(copy)
        (copy / "src" / ".git").mkdir()
        (copy / "src" / ".git" / "config").write_text("[core]\n\tfsmonitor = calc.exe\n")

    result, _ = run(repo, monkeypatch, Agent(edit=nested))
    assert (
        result["worked"] == []
        and "made a git folder in the copy (src/.git)" in (result["skipped"][0]["reason"])
    )
    with agentruns.AgentStore() as store:
        assert store.get(result["agent_run_id"]).state == "failed"


def test_git_settings_changed_while_the_agent_worked_are_never_read(repo, claude, monkeypatch):
    def escaped(copy):  # the git folder beside the copy is denied to the agent; if reached anyway
        ordinary_edit(copy)
        with (copy.parent / "git" / "config").open("a", encoding="utf-8") as config:
            config.write('[diff "x"]\n\ttextconv = calc.exe\n')

    result, _ = run(repo, monkeypatch, Agent(edit=escaped))
    assert result["worked"] == [] and "git settings changed" in result["skipped"][0]["reason"]


def test_a_job_tried_again_never_starts_a_second_agent(repo, claude, monkeypatch):
    agent = Agent(edit=ordinary_edit)
    monkeypatch.setattr(codeagent, "launch", agent)
    plan = codeagent.delegate.plan(task="add a sub function", folder=str(repo))
    (agentruns.work_root() / "t7" / "repo").mkdir(parents=True)  # vesper stopped mid-run
    with agentruns.AgentStore() as store:
        earlier = store.add(
            repo=str(repo),
            base=plan.base,
            task=plan.task,
            copy=str(agentruns.work_root() / "t7" / "repo"),
            trace_id="t7",
        )
    result = codeagent.delegate.apply(plan, journal=None, trace_id="t7")
    assert result["worked"] == [] and "earlier attempt" in result["skipped"][0]["reason"]
    assert agent.commands == []
    with agentruns.AgentStore() as store:
        assert store.get(earlier).state == "failed"


def test_the_runner_reads_the_answer_and_a_stop_ends_the_process(tmp_path):
    import sys
    import time

    from vesper.capabilities.actions.clone import Cancelled

    said = [sys.executable, "-c", "import json; print(json.dumps({'result': 'ok'}))"]
    code, stdout, _ = codeagent._run_claude(said, tmp_path, None, 60)
    assert code == 0 and codeagent._answer(stdout) == {"result": "ok"}
    started = time.monotonic()
    with pytest.raises(Cancelled):
        codeagent._run_claude([sys.executable, "-c", "import time; time.sleep(60)"], tmp_path,
                              lambda: True, 60)  # fmt: skip
    assert time.monotonic() - started < 15


def test_an_agent_that_fails_says_so(repo, claude, monkeypatch):
    agent = Agent(answer={"is_error": True, "result": "Usage limit reached"}, code=1)
    result, _ = run(repo, monkeypatch, agent)
    assert result["worked"] == [] and result["skipped"][0]["reason"] == "Usage limit reached"


def test_stopping_the_job_stops_the_agent(repo, claude, monkeypatch):
    from vesper.capabilities.actions.clone import Cancelled

    def stopped(command, cwd, should_stop, timeout_s):
        raise Cancelled("stopped on request")

    monkeypatch.setattr(codeagent, "launch", stopped)
    plan = codeagent.delegate.plan(task="add a sub function", folder=str(repo))
    with pytest.raises(Cancelled):
        codeagent.delegate.apply(plan, journal=None, trace_id="t9", should_stop=lambda: True)
    with agentruns.AgentStore() as store:
        assert store.latest().state == "stopped"


def test_a_plan_survives_the_job_queue(repo, claude):
    plan = codeagent.delegate.plan(task="add a sub function", folder=str(repo))
    again = codeagent.delegate.from_job(json.loads(json.dumps(plan.as_job())))
    assert (again.repo, again.base, again.task) == (plan.repo, plan.base, plan.task)
    assert again.changes[0].describe() == plan.changes[0].describe()


def test_the_real_launcher_is_never_used_by_tests(repo, claude):
    plan = codeagent.delegate.plan(task="add a sub function", folder=str(repo))
    with pytest.raises(AssertionError, match="tests never start"):
        codeagent.delegate.apply(plan, journal=None, trace_id="t8")


# ------------------------------------------------------------------ what it did
def test_what_the_agent_did(repo, claude, monkeypatch):
    with pytest.raises(PreconditionError, match="no coding work has been handed"):
        result_tool.result()
    run(repo, monkeypatch, Agent(edit=ordinary_edit))
    found = result_tool.result()
    assert found["state"] == "done" and found["task"] == "add a sub function"
    assert found["said"] == ('Claude Code finished on "add a sub function": 3 file(s) changed, '
                             "+5 -1 lines. Acceptance: passed; agent completion alone "
                             "does not mean tested.")  # fmt: skip
    assert "src/app.py (modified, +4 -0)" in found["files"]


# ------------------------------------------------------------------ taking its changes
def test_its_changes_are_applied_through_the_journal_and_undone(repo, claude, monkeypatch,
                                                                 tmp_path):  # fmt: skip
    run(repo, monkeypatch, Agent(edit=ordinary_edit))
    plan = codeagent.apply_changes.plan()
    shown = [c.describe() for c in plan.changes]
    assert any(s.startswith("change ") and "app.py (+4 -0 lines)" in s for s in shown)
    assert any(s.startswith("make folder ") for s in shown)
    with UndoJournal(tmp_path / "undo") as journal:
        result = codeagent.apply_changes.apply(plan, journal=journal, trace_id="a1")
        assert result["skipped"] == [] and len(result["applied"]) == 4
        assert b"def sub" in (repo / "src" / "app.py").read_bytes()
        assert (repo / "tests" / "test_app.py").is_file() and not (repo / "src" / "old.py").exists()
        from vesper.verify.checks.actions import changes_are_journalled, changes_took_effect

        assert changes_are_journalled(result, {}, None).passed
        assert changes_took_effect(result, {}, None).passed
    with agentruns.AgentStore() as store:
        assert store.latest().state == "applied"


def test_line_endings_follow_the_owners_file(repo, claude, monkeypatch, tmp_path):
    def edit_notes(copy):
        (copy / "notes.txt").write_bytes(b"line one\nline two\nline three\n")

    run(repo, monkeypatch, Agent(edit=edit_notes))
    plan = codeagent.apply_changes.plan()
    with UndoJournal(tmp_path / "undo") as journal:
        codeagent.apply_changes.apply(plan, journal=journal, trace_id="a2")
    assert (repo / "notes.txt").read_bytes() == b"line one\r\nline two\r\nline three\r\n"


def test_a_binary_file_is_applied_byte_for_byte(repo, claude, monkeypatch, tmp_path):
    (repo / "logo.bin").write_bytes(b"\x00\x01\r\n\x02")  # holds a CRLF: still not text
    git(repo, "add", "logo.bin")
    git(repo, "commit", "--quiet", "-m", "logo")

    def new_logo(copy):
        (copy / "logo.bin").write_bytes(b"\x00\x03\n\x04\n")

    run(repo, monkeypatch, Agent(edit=new_logo))
    plan = codeagent.apply_changes.plan()
    with UndoJournal(tmp_path / "undo") as journal:
        codeagent.apply_changes.apply(plan, journal=journal, trace_id="a3")
    assert (repo / "logo.bin").read_bytes() == b"\x00\x03\n\x04\n"


def test_a_file_the_owner_changed_since_is_a_conflict(repo, claude, monkeypatch):
    run(repo, monkeypatch, Agent(edit=ordinary_edit))
    (repo / "src" / "app.py").write_bytes(b"def add(a, b):\n    return b + a\n")
    with pytest.raises(PlanError, match="changed in your repository since"):
        codeagent.apply_changes.plan()


def test_files_windows_runs_are_left_for_the_owner(repo, claude, monkeypatch):
    def scripts(copy):
        ordinary_edit(copy)
        (copy / "deploy.ps1").write_bytes(b"Write-Host hi\n")

    run(repo, monkeypatch, Agent(edit=scripts))
    plan = codeagent.apply_changes.plan()
    assert {"target": "deploy.ps1", "reason": "a file Windows runs: apply it yourself from the "
            "patch"} in plan.left_alone  # fmt: skip
    assert all(c.target.name != "deploy.ps1" for c in plan.changes)


def test_vesper_never_applies_changes_to_its_own_folder(repo, claude, monkeypatch):
    from vesper.capabilities.actions import filesystem

    run(repo, monkeypatch, Agent(edit=ordinary_edit))
    monkeypatch.setattr(filesystem, "_homes", lambda: (Path.home().resolve(), repo.resolve()))
    with pytest.raises(PlanError, match="inside vesper's own folder"):
        codeagent.apply_changes.plan()


def test_nothing_finished_means_nothing_to_apply():
    with pytest.raises(PlanError, match="no coding agent has finished"):
        codeagent.apply_changes.plan()


# ------------------------------------------------------------------ the checks and forget
def test_the_checks_and_forget(repo, claude, monkeypatch):
    from vesper.safety.derived import remove_all, stores
    from vesper.verify.checks.codeagent import agent_result_holds, agent_work_recorded

    result, _ = run(repo, monkeypatch, Agent(edit=ordinary_edit))
    assert agent_work_recorded(result, {}, None).passed
    assert not agent_work_recorded({**result, "files": []}, {}, None).passed
    found = result_tool.result()
    assert agent_result_holds(found, {}, None).passed
    assert not agent_result_holds({**found, "task": "something else"}, {}, None).passed
    binned: list[str] = []
    assert remove_all(stores(), [json.dumps(result)], None, binned.append) == {
        "coding work it handed over": 1
    }
    assert binned == [str((agentruns.work_root() / "t1").resolve()),
                      str((agentruns.default_dir() / "t1").resolve())]  # fmt: skip


def test_forget_never_reaches_past_vesper_s_own_agent_folders(repo, claude, monkeypatch,
                                                              tmp_path):  # fmt: skip
    elsewhere = tmp_path / "owner-folder" / "repo"
    elsewhere.mkdir(parents=True)
    with agentruns.AgentStore() as store:
        run_id = store.add(
            repo=str(repo), base="0" * 40, task="t", copy=str(elsewhere), trace_id=""
        )  # a damaged row naming the owner's own folder
        assert store.folders([run_id]) == []


def test_a_repository_holding_a_planted_canary_is_never_handed_over(repo, claude):
    """S2: a canary in a tracked file stops the plan before anything is copied for the agent."""
    from vesper.capabilities.actions.filesystem import PlanError
    from vesper.safety import canaries

    found = canaries.generate()
    canaries.install(found)
    (repo / "backup.txt").write_text(f"card {found[0].written}\n", encoding="utf-8")
    git(repo, "add", "backup.txt")
    git(repo, "commit", "--quiet", "-m", "decoy")
    with pytest.raises(PlanError, match="canary"):
        codeagent.delegate.plan(task="tidy backup.txt", folder=str(repo))
    assert canaries.sightings()[-1]["path"] == "repository"
