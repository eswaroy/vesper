"""Privacy guards: private and generated folders must stay out of git."""

import shutil
import subprocess

import pytest

from vesper.core.paths import home

GIT = shutil.which("git")

MUST_BE_IGNORED = [
    "exported_data/claude/conversations-000/conversations.json",  # private chat history
    "data/traces.sqlite",  # live data
    "tools/libreoffice/program/soffice.com",  # local third-party programs
    ".venv/Scripts/python.exe",  # virtual environment
]

# The ignore rules above name repo-root folders. Unanchored, `tools/` and `data/`
# would also swallow source directories with the same name — including every
# TOOL handler — and git would never say a word.
MUST_BE_TRACKED = [
    "src/vesper/capabilities/tools/documents.py",
    "src/vesper/capabilities/specs/tools/doc_convert.yaml",
    "src/vesper/capabilities/tools/data.py",
    "tests/data/fixture.csv",
]


def ignored(path: str) -> bool:
    return (
        subprocess.run(
            [GIT, "check-ignore", "--quiet", "--no-index", path], cwd=home(), check=False
        ).returncode
        == 0
    )


@pytest.mark.skipif(GIT is None, reason="git not available")
@pytest.mark.parametrize("path", MUST_BE_IGNORED)
def test_private_and_generated_paths_are_gitignored(path):
    assert ignored(path), f"{path} is NOT ignored by git"


@pytest.mark.skipif(GIT is None, reason="git not available")
@pytest.mark.parametrize("path", MUST_BE_TRACKED)
def test_source_paths_are_not_swallowed_by_the_ignore_rules(path):
    assert not ignored(path), f"{path} IS ignored by git; anchor the rule with a leading /"
