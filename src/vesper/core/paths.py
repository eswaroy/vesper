"""Filesystem locations vesper owns.

Everything lives under one home directory: the repository root by default, or
``VESPER_HOME`` when set. Functions here only compute paths; they never create
directories.

Live data must never sit inside a cloud-synced folder. Sync clients copy SQLite
files while they are being written, which corrupts them.
"""

import os
from pathlib import Path

_SYNCED_FOLDER_MARKERS = ("onedrive", "google drive", "my drive", "dropbox", "icloud")


class VesperHomeError(RuntimeError):
    """The vesper home directory cannot be determined."""


class UnsafeDataLocationError(RuntimeError):
    """The data directory is inside a cloud-synced folder."""


def home() -> Path:
    """Return the vesper home directory.

    Defaults to the repository root, which is only correct for an editable
    install run from the repository. Otherwise set ``VESPER_HOME``.
    """
    override = os.environ.get("VESPER_HOME")
    if override:
        return Path(override).expanduser().resolve()

    repo_root = Path(__file__).resolve().parents[3]  # src/vesper/core/paths.py -> repo root
    if not (repo_root / "pyproject.toml").is_file():
        raise VesperHomeError(
            f"Cannot locate the vesper repository from {__file__}. Set VESPER_HOME."
        )
    return repo_root


def data_dir() -> Path:
    """Directory for live data (traces, cache, jobs). Refuses cloud-synced locations."""
    path = home() / "data"
    check_not_synced(path)
    return path


def tools_dir() -> Path:
    """Directory for project-local third-party programs such as LibreOffice."""
    return home() / "tools"


def exports_dir() -> Path:
    """Directory holding private chat-history exports used by the bootstrap import."""
    return home() / "exported_data"


def check_not_synced(path: Path) -> None:
    """Raise UnsafeDataLocationError if any component of ``path`` is a synced folder."""
    for part in path.resolve().parts:
        lowered = part.lower()
        if any(marker in lowered for marker in _SYNCED_FOLDER_MARKERS):
            raise UnsafeDataLocationError(
                f"{path} is inside a cloud-synced folder ({part!r}). Live SQLite data "
                "would be corrupted by the sync client. Keep vesper data on local disk "
                "and copy snapshots to Drive instead."
            )
