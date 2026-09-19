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


def test_output_a_pipe_cannot_encode_is_replaced_never_fatal(monkeypatch):
    import io

    from vesper.cli import main as main_module

    buffer = io.BytesIO()
    piped = io.TextIOWrapper(buffer, encoding="cp1252")  # stdout when redirected on Windows
    monkeypatch.setattr(sys, "stdout", piped)
    main_module._printable_output()
    print("Image Classiﬁcation")  # noqa: T201  the point is print itself
    piped.flush()
    assert buffer.getvalue().startswith(b"Image Classi?cation")
