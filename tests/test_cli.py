import subprocess
import sys

import pytest

from vesper import __version__
from vesper.cli.main import main


def test_version_flag_prints_version(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"vesper {__version__}"


def test_no_arguments_prints_help_and_succeeds(capsys):
    assert main([]) == 0
    assert "usage: vesper" in capsys.readouterr().out


def test_module_runs_as_a_program():
    result = subprocess.run(
        [sys.executable, "-m", "vesper.cli.main", "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert result.stdout.strip() == f"vesper {__version__}"
