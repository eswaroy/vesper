"""Programs are found in the project, never on PATH, and missing ones say where to look."""

import importlib.util
import subprocess
import sys

import pytest

from vesper.core import binaries


def test_an_unknown_program_is_refused_and_lists_the_known_ones():
    with pytest.raises(binaries.BinaryUnavailableError, match="not a known program") as raised:
        binaries.resolve_binary("wkhtmltopdf")
    assert "soffice" in str(raised.value)


def test_a_known_program_that_is_not_installed_names_its_expected_location(tmp_path, monkeypatch):
    expected = tmp_path / "libreoffice" / "program" / "soffice.com"
    monkeypatch.setitem(binaries.KNOWN_BINARIES, "soffice", lambda: expected)
    with pytest.raises(binaries.BinaryUnavailableError, match="expected it at"):
        binaries.resolve_binary("soffice")


def test_a_locator_that_cannot_import_its_package_is_reported_not_raised(monkeypatch):
    def broken():
        raise ImportError("no module named imageio_ffmpeg")

    monkeypatch.setitem(binaries.KNOWN_BINARIES, "ffmpeg", broken)
    with pytest.raises(binaries.BinaryUnavailableError, match="not installed in this project"):
        binaries.resolve_binary("ffmpeg")


@pytest.mark.skipif(
    importlib.util.find_spec("imageio_ffmpeg") is None, reason="tools extra not installed"
)
def test_ffmpeg_resolves_inside_the_virtual_environment():
    path = binaries.resolve_binary("ffmpeg")
    assert path.is_file()
    assert ".venv" in path.parts


def test_importing_the_handler_errors_module_does_not_load_the_registry():
    # Every sandboxed call imports this in a fresh process. Eager package exports cost
    # 107 ms per call before they were made lazy.
    probe = (
        "import sys, vesper.capabilities.errors; "
        "print(sorted(m for m in ('yaml', 'numpy', 'vesper.capabilities.registry', "
        "'vesper.verify') if m in sys.modules))"
    )
    loaded = subprocess.run(
        [sys.executable, "-I", "-c", probe], capture_output=True, text=True, check=True
    ).stdout.strip()
    assert loaded == "[]"


def test_lazy_package_exports_still_resolve():
    import vesper.capabilities as capabilities

    assert capabilities.Registry.__name__ == "Registry"
    assert "CapabilitySpec" in dir(capabilities)
    with pytest.raises(AttributeError, match="no attribute 'Nope'"):
        _ = capabilities.Nope
