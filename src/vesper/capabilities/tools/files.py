"""File search: ``fs.search`` — which files are called this, and which ones mention it.

One search, two answers, both from ripgrep (``tools/ripgrep``, the official prebuilt
release, checksum-verified; resolved through ``KNOWN_BINARIES``, never ``PATH``):

- **names** — every file under the folder whose name contains the term (``rg --files``);
- **contents** — every line that contains the term (``rg --json``, fixed string, case
  insensitive), at most a few per file.

ripgrep's defaults decide what is searched: hidden files, files a ``.gitignore`` names
and binary files are skipped. Results are capped (``max_results``), and the result says
when it was cut short rather than pretending to be complete.

Read-only: nothing is written anywhere, not even in the run folder. The result can hold
lines from private files; it stays on this machine (``max_sensitivity: CRITICAL``, no
network).
"""

import json
import subprocess
from pathlib import Path

from vesper.capabilities.errors import CapabilityError, PreconditionError

PER_FILE = 3  # content matches kept per file: enough to see why it matched
_TIMEOUT_S = 50
_MAX_LINE = 240  # a matched line is clipped for display; the check re-reads the real one


def search(query: str, folder: str, max_results: int = 50, rg_path: str | None = None) -> dict:
    """Search ``folder`` for files named like ``query`` and lines that contain it."""
    term = query.strip()
    if not term:
        raise PreconditionError("there is nothing to search for")
    root = Path(folder)
    if not root.is_dir():
        raise PreconditionError(f"{root} is not a folder")
    rg = rg_path or _rg()

    names = _names(rg, root, term, max_results)
    contents, truncated = _contents(rg, root, term, max_results)
    return {
        "query": term,
        "folder": str(root),
        "name_matches": names,
        "content_matches": contents,
        "truncated": truncated or len(names) >= max_results,
    }


def _rg() -> str:
    from vesper.core.binaries import BinaryUnavailableError, resolve_binary

    try:
        return str(resolve_binary("rg"))
    except BinaryUnavailableError as error:
        raise PreconditionError(str(error)) from error


def _run(args: list[str]) -> str:
    try:
        completed = subprocess.run(  # noqa: S603  a known binary and an argument list
            args, capture_output=True, timeout=_TIMEOUT_S, check=False
        )
    except subprocess.TimeoutExpired as error:
        raise CapabilityError(f"the search took longer than {_TIMEOUT_S} s") from error
    if completed.returncode not in (0, 1):  # 1 means "nothing matched"
        message = completed.stderr.decode("utf-8", "replace").strip()
        raise CapabilityError(f"ripgrep failed: {message[:300]}")
    return completed.stdout.decode("utf-8", "replace")


def _names(rg: str, root: Path, term: str, limit: int) -> list[str]:
    listed = _run([rg, "--files", "--", str(root)])
    wanted = term.casefold()
    found = []
    for line in listed.splitlines():
        path = Path(line)
        if wanted in path.name.casefold():
            found.append(str(path if path.is_absolute() else root / path))
            if len(found) >= limit:
                break
    return found


def _contents(rg: str, root: Path, term: str, limit: int) -> tuple[list[dict], bool]:
    output = _run([
        rg, "--json", "--fixed-strings", "--ignore-case", "--max-count", str(PER_FILE),
        "--max-filesize", "20M", "--", term, str(root),
    ])  # fmt: skip
    matches: list[dict] = []
    for line in output.splitlines():
        event = json.loads(line)
        if event.get("type") != "match":
            continue
        data = event["data"]
        path = data["path"].get("text")
        text = data["lines"].get("text")
        if path is None or text is None:
            continue  # a path or line that is not valid UTF-8: not shown rather than mangled
        if len(matches) >= limit:
            return matches, True
        matches.append({
            "path": str(Path(path) if Path(path).is_absolute() else root / path),
            "line": data["line_number"],
            "text": text.rstrip("\r\n")[:_MAX_LINE],
        })  # fmt: skip
    return matches, False
