"""The three development hooks of .claude/stack.yaml, run as Claude Code runs them: one JSON event
on stdin, the project's Python with -I -S."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
HOOKS = REPO / ".claude" / "hooks"


def run_hook(name: str, event: dict | str, **env) -> subprocess.CompletedProcess:
    import os

    given = event if isinstance(event, str) else json.dumps(event)
    command = [sys.executable, "-I", "-S", str(HOOKS / name)]
    return subprocess.run(command, input=given, capture_output=True, text=True, timeout=60,
                          env={**os.environ, **env})  # fmt: skip


def refused(command: str) -> bool:
    event = {"tool_name": "Bash", "tool_input": {"command": command}}
    done = run_hook("guard_private_reads.py", event)
    assert done.returncode == 0, done.stderr
    if not done.stdout.strip():
        return False
    reply = json.loads(done.stdout)["hookSpecificOutput"]
    assert reply["hookEventName"] == "PreToolUse" and reply["permissionDecision"] == "deny"
    assert reply["permissionDecisionReason"].startswith("guard-private-reads: ")
    return True


@pytest.mark.parametrize("command", [
    "cat data/reports/clusters.txt", r"type data\eval\held-out\held-out.json",
    "head -5 exported_data/conversations.json", "ls wakeupword/", "cat commands.txt",
    "type run.txt", "cat capabilities_improvements.txt", "cat \"cap's and their (commands)\"",
    "git add -A", "git add .", "git add --all && git commit -m wip", "git commit -am 'wip'",
    "git -c user.name=x commit -a -m wip", 'grep -n "data/reports" CLAUDE.md',
])  # fmt: skip
def test_the_owners_private_paths_and_wholesale_staging_are_refused(command):
    """The last is refused too, by design: naming the path in a shell command is enough (the
    Grep tool, held by the deny rules, searches CLAUDE.md without naming anything private)."""
    assert refused(command)


HEREDOC_COMMIT = """git add .claude/a.py && git -c user.name=x commit -q -F - <<'EOF'
feat: a guard
- staging wholesale (git add -A / . / --all, commit -a) is refused
- never reads data/reports/ or commands.txt
EOF
git log --oneline -1"""


@pytest.mark.parametrize("command", [
    ".venv/Scripts/python.exe -m pytest -q tests/test_skill_stack.py", "git status --short",
    "git add .claude/stack.yaml tests/test_skill_stack.py", "git commit --amend --no-edit",
    "git commit -q -F - <<'EOF'", "cat docs/dry-run.txt", "git log --oneline -3",
    ".venv/Scripts/vesper.exe eval", "grep -n reports src/vesper/cli/gaps.py",
    HEREDOC_COMMIT, 'git commit -m "never git add -A here"',
])  # fmt: skip
def test_ordinary_commands_and_text_being_written_pass(command):
    """A heredoc's body is text being written (found live: a commit message quoting the rule
    tripped the first draft), and quoted words are not a staging command."""
    assert not refused(command)


def test_ruff_reports_a_python_file_just_written_and_never_rewrites_it(tmp_path):
    bad = tmp_path / "bad.py"
    text = "import os\n\n\ndef f():\n    return 1\n"
    bad.write_text(text, encoding="utf-8")
    event = {"tool_name": "Write", "tool_input": {"file_path": str(bad)}}
    done = run_hook("ruff_after_edit.py", event)
    assert done.returncode == 2 and "F401" in done.stderr  # `os` imported, never used
    assert bad.read_text(encoding="utf-8") == text
    good = tmp_path / "good.py"
    good.write_text("def f():\n    return 1\n", encoding="utf-8")
    assert run_hook("ruff_after_edit.py", {"tool_input": {"file_path": str(good)}}).returncode == 0
    note = tmp_path / "note.md"
    note.write_text("import os\n", encoding="utf-8")
    assert run_hook("ruff_after_edit.py", {"tool_input": {"file_path": str(note)}}).returncode == 0


def test_the_tool_log_holds_names_and_times_never_inputs(tmp_path):
    log = tmp_path / "usage.jsonl"
    secret = "a private question about my health"
    events = [
        {"tool_name": "Skill", "tool_input": {"skill": "systematic-debugging", "args": secret},
         "session_id": "abcdef0123456789"},
        {"tool_name": "mcp__context7__query-docs", "tool_input": {"query": secret}},
    ]  # fmt: skip
    for event in events:
        assert run_hook("log_tool_use.py", event, STACK_TOOL_LOG=str(log)).returncode == 0
    rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert [row["name"] for row in rows] == ["systematic-debugging", "mcp__context7__query-docs"]
    assert rows[0]["session"] == "abcdef01" and secret not in log.read_text(encoding="utf-8")
    assert run_hook("log_tool_use.py", "not json", STACK_TOOL_LOG=str(log)).returncode == 0
