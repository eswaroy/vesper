"""setup.ps1, the first thing a new user runs (2026-12-13, documents/first-run.md).

The CI job `first-run` runs the whole script on a fresh runner; these tests hold the parts a
runner cannot show: that Windows PowerShell 5.1 parses it, and how Python 3.12 is found.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from vesper.core.binaries import KNOWN_BINARIES

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "setup.ps1"

pytestmark = pytest.mark.skipif(not KNOWN_BINARIES["powershell"]().is_file(),
                                reason="Windows PowerShell is not here")  # fmt: skip


def powershell(command: str, *, env: dict[str, str] | None = None) -> str:
    done = subprocess.run(
        [str(KNOWN_BINARIES["powershell"]()), "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True, text=True, timeout=60, env=env, check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def functions(*names: str) -> str:
    """The script's own definitions of these functions, as PowerShell's parser reads them."""
    found = []
    for name in names:
        found.append(
            "[System.Management.Automation.Language.Parser]::ParseFile("
            f"'{SCRIPT}', [ref]$null, [ref]$null).FindAll({{ param($n) "
            "$n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and "
            f"$n.Name -eq '{name}' }}, $true) | ForEach-Object {{ $_.Extent.Text }}"
        )
    return powershell("; ".join(found))


def test_windows_powershell_parses_the_script():
    errors = powershell(
        f"$e = $null; [void][System.Management.Automation.Language.Parser]::ParseFile("
        f"'{SCRIPT}', [ref]$null, [ref]$e); $e.Count"
    )
    assert errors == "0"


def fake_python(folder: Path, prints: str) -> None:
    folder.mkdir(parents=True)
    line = f"@echo {prints}" if prints else "@echo."  # "@echo." prints an empty line
    (folder / "python.cmd").write_bytes(f"{line}\r\n".encode("ascii"))


def found_on(path: list[Path]) -> str:
    import os

    env = dict(os.environ, PATH=os.pathsep.join(str(p) for p in path))
    return powershell(functions("Find-PythonOnPath") + "; Find-PythonOnPath", env=env)


def test_a_python_312_on_path_is_found(tmp_path):
    fake_python(tmp_path / "py312", r"C:\runner\Python312\python.exe")
    assert found_on([tmp_path / "py312"]) == r"C:\runner\Python312\python.exe"


def test_another_version_on_path_is_passed_over(tmp_path):
    fake_python(tmp_path / "py311", "")  # the check prints nothing: not 3.12
    fake_python(tmp_path / "py312", r"C:\runner\Python312\python.exe")
    assert found_on([tmp_path / "py311", tmp_path / "py312"]) == r"C:\runner\Python312\python.exe"


def test_the_store_stub_is_never_run(tmp_path):
    # Windows' python.exe in WindowsApps installs Python from the Store instead of running it.
    fake_python(tmp_path / "WindowsApps", r"C:\would\be\wrong.exe")
    assert found_on([tmp_path / "WindowsApps"]) == ""


def test_the_launcher_comes_first():
    text = functions("Find-Python312")
    assert text.index("$launchers") < text.index("Find-PythonOnPath")


def test_a_warning_on_stderr_is_not_a_failure():
    # Captured output (CI, a redirected run): Windows PowerShell 5.1 turns a program's stderr into
    # error records, and under 'Stop' the first pip warning would end setup. Exit codes decide.
    said = powershell(
        functions("Stop-Setup", "Invoke-Checked")
        + "; $ErrorActionPreference = 'Stop'"
        + "; Invoke-Checked 'a warning' { & $env:ComSpec /c 'echo a warning 1>&2' }; 'went on'"
    )
    assert said.endswith("went on")


def test_a_failing_program_still_stops_setup():
    done = subprocess.run(
        [str(KNOWN_BINARIES["powershell"]()), "-NoProfile", "-NonInteractive", "-Command",
         functions("Stop-Setup", "Invoke-Checked")
         + "; $ErrorActionPreference = 'Stop'"
         + "; Invoke-Checked 'pip' { & $env:ComSpec /c 'exit 3' }; 'went on'"],
        capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip
    assert done.returncode == 1
    assert "pip failed (exit 3)" in done.stdout
    assert "went on" not in done.stdout


def test_update_on_a_folder_that_is_not_a_clone_says_so_and_changes_nothing(tmp_path):
    """A ZIP download has no history to pull (plan, section 8): say what to do, run nothing."""
    import shutil

    shutil.copy2(SCRIPT, tmp_path / "setup.ps1")
    venv = tmp_path / ".venv" / "Scripts"
    venv.mkdir(parents=True)
    (venv / "python.exe").write_bytes(b"")  # only its presence is read before the clone check
    before = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*"))
    done = subprocess.run(
        [str(KNOWN_BINARIES["powershell"]()), "-NoProfile", "-NonInteractive",
         "-ExecutionPolicy", "Bypass", "-File", str(tmp_path / "setup.ps1"), "-Update"],
        capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip
    assert done.returncode == 1
    assert "needs a git clone" in done.stdout
    assert sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*")) == before
