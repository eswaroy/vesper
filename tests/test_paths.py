from pathlib import Path

import pytest

from vesper.core import paths


def test_home_defaults_to_repository_root(monkeypatch):
    monkeypatch.delenv("VESPER_HOME", raising=False)
    assert (paths.home() / "pyproject.toml").is_file()


def test_vesper_home_override(monkeypatch, tmp_path):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    assert paths.home() == tmp_path.resolve()
    assert paths.data_dir() == tmp_path.resolve() / "data"
    assert paths.tools_dir() == tmp_path.resolve() / "tools"


def test_path_functions_do_not_create_directories(monkeypatch, tmp_path):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    paths.data_dir()
    assert not (tmp_path / "data").exists()


@pytest.mark.parametrize(
    "synced",
    [
        "C:/Users/someone/OneDrive/vesper/data",
        "C:/Users/someone/OneDrive - Company/vesper/data",
        "G:/My Drive/vesper/data",
        "C:/Users/someone/Google Drive/vesper/data",
        "C:/Users/someone/Dropbox/vesper/data",
    ],
)
def test_synced_folders_are_refused(synced):
    with pytest.raises(paths.UnsafeDataLocationError):
        paths.check_not_synced(Path(synced))


def test_data_dir_refuses_synced_home(monkeypatch):
    monkeypatch.setenv("VESPER_HOME", "C:/Users/someone/OneDrive/vesper")
    with pytest.raises(paths.UnsafeDataLocationError):
        paths.data_dir()


def test_local_folder_is_accepted(tmp_path):
    paths.check_not_synced(tmp_path / "data")
