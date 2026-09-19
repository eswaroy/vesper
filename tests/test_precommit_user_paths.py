"""The pre-commit rule that keeps absolute user paths out of git.

It found two (a ``cd`` example and a Week 0 note) only after they were written; this test
keeps the rule itself honest: real account names are blocked in every spelling a file
can hold them, placeholders are not.
"""

import re
from pathlib import Path

import pytest
import yaml

CONFIG = Path(__file__).resolve().parents[1] / ".pre-commit-config.yaml"


@pytest.fixture(scope="module")
def rule() -> re.Pattern[str]:
    hooks = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))["repos"][0]["hooks"]
    (hook,) = [h for h in hooks if h["id"] == "block-user-paths"]
    assert hook["language"] == "pygrep"
    return re.compile(hook["entry"])


@pytest.mark.parametrize(
    "line",
    [
        r"cd C:\Users\alex\Desktop\vesper",
        "file:///C:/Users/alex/Desktop/vesper/tools/profile",
        "path: C:/Users/alex/Downloads",
        '"C:\\\\Users\\\\alex\\\\project"',  # as it appears inside Python source
        r"D:\users\Alex Smith\notes.txt",
        r"c:/USERS/alex/x",
    ],
)
def test_a_real_account_path_is_blocked(rule, line):
    assert rule.search(line)


@pytest.mark.parametrize(
    "line",
    [
        "path: C:/Users/<you>/Downloads",
        r"cd C:\Users\<account>\Desktop",
        r'path = r"C:\Users\you\project"',
        "C:/Users/someone/OneDrive/vesper/data",
        '"C:\\\\Users\\\\..." are not the characters you typed',
        "the Users folder",
        r"C:\Program Files\LibreOffice",
    ],
)
def test_placeholders_and_other_paths_pass(rule, line):
    assert not rule.search(line)


def test_the_repository_is_clean_under_the_rule(rule):
    import subprocess

    tracked = subprocess.run(
        ["git", "ls-files"], capture_output=True, text=True, check=True, cwd=CONFIG.parent
    ).stdout.split()
    offending = []
    for name in tracked:
        if name == "tests/test_precommit_user_paths.py":
            continue  # this file's made-up examples, excluded from the hook the same way
        path = CONFIG.parent / name
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue  # binary fixtures: pre-commit checks text files only
        if rule.search(text):
            offending.append(name)
    assert offending == []
