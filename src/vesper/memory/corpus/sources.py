"""Which files the corpus reads (plan section 18, "Sources"; retrieval-corpus skill section 1).

**Nothing is indexed that the owner did not add.** A source is a folder the owner named with
``vesper corpus add``; inside it, ``never_index`` entries are never read at all and
``local_only`` entries are retrieved but never sent off this machine (privacy-egress section 4).

What is refused as a source: a drive root, a system folder, the home folder itself (it holds
AppData and every program's settings: name the folders inside it), and vesper's own private
folders. What is never read, whatever the owner adds:

- **vesper's own folders** under its home (``data/``, ``exported_data/``, ``tools/``,
  ``models/``, ``.venv/``): the traces, the private chat exports (never read into a prompt,
  CLAUDE.md), vendored programs and downloaded models; refused by absolute path, so a project's
  own ``data/`` folder elsewhere is not affected;
- folders nobody wants searched (``.git``, ``node_modules``, ``__pycache__``, virtual
  environments, caches, build output) and every hidden folder (a leading dot);
- **anything a ``.gitignore`` ignores**, read with git's own semantics (``pathspec``), so a
  code project is indexed as its author keeps it in version control;
- files named like credentials (``.env``, keys, certificates, ``secrets.json``), skipped by name
  before they are read, with the same rules as ``code.context_bundle``;
- **cloud placeholders** (OneDrive "files on demand"): opening one downloads it, so it is skipped
  and said, never fetched by indexing;
- Office lock and temporary files, and files over the size caps.

Rules only, on the file system's own answers; no model and no content read to decide.
"""

import os
import stat as stat_module
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from vesper.core import paths

# Supported file types, by suffix. Code is chunked by symbol for Python, by block otherwise.
DOCUMENT_TYPES = {
    ".md": "markdown",
    ".markdown": "markdown",
    ".txt": "text",
    ".rst": "text",
    ".pdf": "pdf",
    ".docx": "docx",
    ".xlsx": "xlsx",
    ".pptx": "pptx",
    ".ipynb": "notebook",
}
CODE_TYPES = {
    ".py": "python",
    **dict.fromkeys(
        (
            ".js", ".jsx", ".ts", ".tsx", ".java", ".kt", ".c", ".h", ".cpp", ".hpp", ".cc",
            ".cs", ".go", ".rs", ".rb", ".php", ".swift", ".scala", ".r", ".sql", ".sh",
            ".ps1", ".lua", ".dart", ".m", ".toml", ".yaml", ".yml", ".ini", ".cfg",
        ),
        "code",
    ),
}  # fmt: skip
SUPPORTED = {**DOCUMENT_TYPES, **CODE_TYPES}

# Size caps: past these a file is data or an archive, not something a person wrote to reread.
MAX_BYTES = {
    "pdf": 50_000_000,
    "docx": 20_000_000,
    "pptx": 50_000_000,
    "xlsx": 10_000_000,
    "notebook": 10_000_000,
}
MAX_TEXT_BYTES = 2_000_000  # markdown, text and code

SKIPPED_DIRECTORIES = frozenset(
    {
        "node_modules", "__pycache__", "venv", "env", "site-packages", "dist", "build",
        "target", "bin", "obj", "$recycle.bin", "system volume information",
    }
)  # fmt: skip
VESPER_PRIVATE = ("data", "exported_data", "tools", "models", ".venv", "wakeupword")
_PROTECTED_TOP = frozenset(
    {"windows", "program files", "program files (x86)", "programdata", "$recycle.bin"}
)
_CREDENTIAL_STEMS = ("credentials", "credential", "secrets", "secret")
_CREDENTIAL_DATA = ("", ".json", ".yaml", ".yml", ".ini", ".cfg", ".conf", ".toml", ".txt")
_KEY_NAMES = ("id_rsa", "id_dsa", "id_ecdsa", "id_ed25519")
_KEY_SUFFIXES = (".pem", ".key", ".pfx", ".p12", ".jks", ".keystore", ".crt", ".cer", ".ppk")
_TEMPORARY = ("~$", ".~lock", "~lock.")
# Windows file attributes of a cloud file whose content is not on this disk.
_CLOUD_ATTRIBUTES = 0x1000 | 0x40000 | 0x400000  # OFFLINE, RECALL_ON_OPEN, RECALL_ON_DATA_ACCESS


class SourceError(ValueError):
    """A folder cannot be a corpus source. The message says why."""


@dataclass(frozen=True, slots=True)
class Candidate:
    """A file the indexer may read: its path, type and what the file system says of it."""

    path: Path
    file_type: str
    mtime_ns: int
    size: int
    local_only: bool


@dataclass(frozen=True, slots=True)
class Skipped:
    """A file of a supported type that is not read, and why (counted, never silently lost)."""

    path: Path
    file_type: str
    reason: str
    mtime_ns: int
    size: int


def vesper_private_folders() -> list[Path]:
    try:
        home = paths.home().resolve()
    except paths.VesperHomeError:
        return []
    return [home / name for name in VESPER_PRIVATE]


def check_source(path: Path, kind: str = "index") -> Path:
    """``path`` resolved, if it may be a source of this kind; SourceError naming why not."""
    path = Path(path)
    if not path.is_absolute():
        raise SourceError(f"{path} is not a full path; vesper never guesses where a folder is")
    if kind == "index" and not path.is_dir():
        raise SourceError(f"{path} is not a folder on this machine")
    if kind != "index" and not path.exists():
        raise SourceError(f"{path} does not exist")
    resolved = path.resolve()
    if resolved == Path(resolved.anchor):
        raise SourceError(f"{path} is a drive root: name the folders on it to index instead")
    if resolved.relative_to(resolved.anchor).parts[0].lower() in _PROTECTED_TOP:
        raise SourceError(f"{path} is inside a system folder")
    if kind == "index" and resolved == Path.home().resolve():
        raise SourceError(
            f"{path} is your home folder itself (it holds every program's settings): add the "
            "folders inside it you want searched, such as Documents"
        )
    if kind == "index" and any(resolved.is_relative_to(p) for p in program_folders()):
        raise SourceError(f"{path} is inside AppData, where programs keep their own files")
    for private in vesper_private_folders():
        if resolved == private or resolved.is_relative_to(private):
            raise SourceError(f"{path} is one of vesper's own private folders")
    return resolved


def program_folders() -> list[Path]:
    """Where programs keep their own files under the home folder (tests point it elsewhere:
    pytest's temporary folders live in AppData)."""
    return [Path.home().resolve() / "AppData"]


def file_type(path: Path) -> str | None:
    return SUPPORTED.get(path.suffix.lower())


def credential_like(name: str) -> bool:
    """Named like a credential store: skipped before it is read (code.context_bundle's rules)."""
    lowered = name.lower()
    if lowered.startswith(".env") or ".env." in lowered or lowered.endswith(".env"):
        return True
    stem, suffix = Path(lowered).stem, Path(lowered).suffix
    if stem in _KEY_NAMES or lowered.endswith(_KEY_SUFFIXES):
        return True
    return stem in _CREDENTIAL_STEMS and suffix in _CREDENTIAL_DATA


def walk(
    root: Path,
    *,
    local_only: bool = False,
    never: Sequence[Path] = (),
    local_only_under: Sequence[Path] = (),
    other_roots: Sequence[Path] = (),
) -> Iterator[Candidate | Skipped]:
    """Every supported file under ``root`` that may be read, or why it is not.

    ``never``: folders or files never read. ``local_only_under``: folders whose files stay on
    this machine. ``other_roots``: other index sources inside this one, walked on their own so
    a file belongs to exactly one source. Unsupported types are passed over without a word
    (a photo or an installer is not a document); supported ones that are not read say why.
    """
    root = Path(root)
    never_set = [Path(p) for p in never]
    private = vesper_private_folders()
    stack: list[tuple[Path, list[str]]] = [(root, _ignore_lines(root, []))]
    while stack:
        folder, ignore_lines = stack.pop()
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name.lower())
        except OSError:
            continue
        spec = _spec(ignore_lines)
        for entry in entries:
            path = Path(entry.path)
            relative = path.relative_to(root).as_posix()
            try:
                is_dir = entry.is_dir(follow_symlinks=False)
            except OSError:
                continue
            if is_dir:
                name = entry.name.lower()
                if (
                    name.startswith(".")
                    or name in SKIPPED_DIRECTORIES
                    or any(path == p or path.is_relative_to(p) for p in never_set)
                    or any(path == p for p in private)
                    or any(path == p for p in other_roots)
                    or (spec is not None and spec.match_file(relative + "/"))
                    or entry.is_symlink()
                ):
                    continue
                stack.append((path, _ignore_lines(path, ignore_lines, root)))
                continue
            kind = file_type(path)
            if kind is None or entry.is_symlink():
                continue
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            reason = _skip_reason(path, entry.name, kind, info, never_set, spec, relative)
            if reason is not None:
                yield Skipped(path, kind, reason, info.st_mtime_ns, info.st_size)
                continue
            stays = local_only or any(path.is_relative_to(p) for p in local_only_under)
            yield Candidate(path, kind, info.st_mtime_ns, info.st_size, stays)


def _skip_reason(
    path: Path, name: str, kind: str, info: os.stat_result, never: list[Path], spec, relative: str
) -> str | None:
    if any(path == p or path.is_relative_to(p) for p in never):
        return "marked never_index"
    if credential_like(name):
        return "named like a credentials file"
    if name.lower().startswith(_TEMPORARY):
        return "a temporary or lock file"
    if spec is not None and spec.match_file(relative):
        return "ignored by .gitignore"
    if getattr(info, "st_file_attributes", 0) & _CLOUD_ATTRIBUTES:
        return "a cloud placeholder (not on this disk; indexing would download it)"
    if not stat_module.S_ISREG(info.st_mode):
        return "not a regular file"
    cap = MAX_BYTES.get(kind, MAX_TEXT_BYTES)
    if info.st_size > cap:
        return f"larger than {cap // 1_000_000} MB"
    if info.st_size == 0:
        return "empty"
    return None


def _ignore_lines(folder: Path, inherited: list[str], root: Path | None = None) -> list[str]:
    """The .gitignore lines in force in ``folder``: its parents' and its own, rooted at the
    source (a nested .gitignore's patterns are relative to its own folder)."""
    ignore_file = folder / ".gitignore"
    if not ignore_file.is_file():
        return inherited
    root = root or folder
    prefix = folder.relative_to(root).as_posix()
    lines = list(inherited)
    try:
        text = ignore_file.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return inherited
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        lines.append(stripped if prefix in {"", "."} else f"{prefix}/{stripped.lstrip('/')}")
    return lines


def _spec(lines: list[str]):
    if not lines:
        return None
    import pathspec

    return pathspec.PathSpec.from_lines("gitignore", lines)
