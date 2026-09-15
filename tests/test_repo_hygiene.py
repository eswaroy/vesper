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


@pytest.mark.skipif(GIT is None, reason="git not available")
@pytest.mark.parametrize("path", MUST_BE_IGNORED)
def test_private_and_generated_paths_are_gitignored(path):
    result = subprocess.run(
        [GIT, "check-ignore", "--quiet", "--no-index", path],
        cwd=home(),
        check=False,
    )
    assert result.returncode == 0, f"{path} is NOT ignored by git"
