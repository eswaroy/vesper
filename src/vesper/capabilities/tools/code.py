"""Gathering a codebase for a conversation: ``code.context_bundle``.

The most common shape of the owner's coding questions is "here is my project, now
help me with X", answered by pasting file after file by hand. This walks a project
once and writes a single markdown bundle: a tree, then every source file in a
fenced block labelled with its path.

Three rules, because the output is meant to be pasted into somebody else's model:

- **``.gitignore`` decides**, using git's own matching (``pathspec``), plus a
  built-in deny list for directories nobody ever wants bundled (``.git``,
  ``.venv``, ``node_modules``) and for this project's own private folders.
- **Nothing that looks like a credential is included at all** — ``.env`` files,
  keys and certificates are skipped whole, by name, before they are read.
- **Everything that is included goes through the redactor**, so a key pasted into
  a source file becomes ``[REDACTED:...]`` rather than travelling.

The result reports what it skipped and why. A bundle that quietly dropped half the
project would be answered against as though it were complete.
"""

from pathlib import Path

from vesper.capabilities.errors import PreconditionError

MAX_FILE_BYTES = 200_000
MAX_BUNDLE_BYTES = 4_000_000

# Never walked into, whatever .gitignore says.
DENIED_DIRECTORIES = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        "dist",
        "build",
        ".idea",
        ".vscode",
        "data",  # vesper's own: traces, run outputs
        "exported_data",  # vesper's own: private chat history
        "tools",  # vesper's own: vendored programs
    }
)
# Skipped by name before being read: these exist to hold credentials.
SECRET_NAMES = ("id_rsa", "id_dsa", "id_ecdsa", "id_ed25519")
# "secrets" and "credentials" name a credential *store* only as data. Source code by
# those names is ordinary code — vesper's own safety/secrets.py was skipped by the first
# draft, which is how this was found.
SECRET_STEMS = ("credentials", "credential", "secrets", "secret")
SECRET_DATA_SUFFIXES = ("", ".json", ".yaml", ".yml", ".ini", ".cfg", ".conf", ".toml", ".txt")
SECRET_SUFFIXES = (".pem", ".key", ".pfx", ".p12", ".jks", ".keystore", ".crt", ".cer", ".ppk")
# Binary and generated formats: bundling them is noise at best.
BINARY_SUFFIXES = (
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".webp", ".svg",
    ".pdf", ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp",
    ".zip", ".gz", ".tar", ".7z", ".rar", ".jar", ".whl",
    ".exe", ".dll", ".so", ".dylib", ".pyd", ".bin", ".onnx", ".pt", ".safetensors",
    ".mp3", ".mp4", ".wav", ".mov", ".avi", ".ttf", ".otf", ".woff", ".woff2",
    ".sqlite", ".sqlite3", ".db", ".pyc", ".lock",
)  # fmt: skip
FENCE = "```"


def context_bundle(root_path: str, output_name: str = "context-bundle.md") -> dict:
    root = Path(root_path)
    if not root.is_dir():
        raise PreconditionError(f"{root_path} is not a directory")
    _check_output_name(output_name)

    from vesper.safety.redaction import Redactor

    ignore = _gitignore(root)
    redactor = Redactor()

    included: list[tuple[str, str]] = []
    skipped: dict[str, list[str]] = {}
    redactions = 0
    total = 0
    for path in sorted(root.rglob("*")):
        if path.is_dir():
            continue
        relative = path.relative_to(root).as_posix()
        reason = _skip_reason(path, relative, root, ignore)
        if reason:
            skipped.setdefault(reason, []).append(relative)
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            skipped.setdefault("not utf-8 text", []).append(relative)
            continue
        if "\x00" in text:
            skipped.setdefault("not utf-8 text", []).append(relative)
            continue
        redactions += len(redactor.find(text))
        text = redactor.redact(text)
        if total + len(text) > MAX_BUNDLE_BYTES:
            skipped.setdefault("bundle size limit reached", []).append(relative)
            continue
        total += len(text)
        included.append((relative, text))

    if not included:
        raise PreconditionError(
            f"no text files to bundle under {root.name}: "
            f"{sum(len(paths) for paths in skipped.values())} file(s) were skipped"
        )

    bundle = _render(root.name, included)
    output = Path(output_name)
    try:
        output.write_text(bundle, encoding="utf-8")
    except OSError as error:
        raise PreconditionError(f"could not write {output.name}: {error}") from None

    return {
        "artifact": output.name,
        "files_included": len(included),
        "files_skipped": sum(len(paths) for paths in skipped.values()),
        "skipped_reasons": {reason: len(paths) for reason, paths in sorted(skipped.items())},
        "characters": len(bundle),
        "redactions": redactions,
    }


# ------------------------------------------------------------------ what goes in
def _skip_reason(path: Path, relative: str, root: Path, ignore) -> str | None:
    parts = path.relative_to(root).parts
    if any(part in DENIED_DIRECTORIES for part in parts[:-1]):
        return "in an excluded directory"
    name = path.name.lower()
    if name.startswith(".env") or ".env." in name or name.endswith(".env"):
        return "looks like a credentials file"
    stem, suffix = Path(name).stem, Path(name).suffix
    if stem in SECRET_NAMES or name.endswith(SECRET_SUFFIXES):
        return "looks like a credentials file"
    if stem in SECRET_STEMS and suffix in SECRET_DATA_SUFFIXES:
        return "looks like a credentials file"
    if name.endswith(BINARY_SUFFIXES):
        return "binary or generated"
    if ignore is not None and ignore.match_file(relative):
        return "ignored by .gitignore"
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return f"larger than {MAX_FILE_BYTES // 1000} KB"
    except OSError:
        return "could not be read"
    return None


def _gitignore(root: Path):
    """Every .gitignore in the tree, as git reads them. None when there are none."""
    import pathspec

    lines: list[str] = []
    for ignore_file in [root / ".gitignore", *sorted(root.rglob("*/.gitignore"))]:
        if not ignore_file.is_file():
            continue
        prefix = ignore_file.parent.relative_to(root).as_posix()
        for line in ignore_file.read_text(encoding="utf-8", errors="replace").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            # A nested .gitignore's patterns are relative to its own directory.
            lines.append(stripped if prefix in {"", "."} else f"{prefix}/{stripped.lstrip('/')}")
    if not lines:
        return None
    return pathspec.PathSpec.from_lines("gitignore", lines)  # git's own semantics


# ------------------------------------------------------------------ the bundle
def _render(name: str, files: list[tuple[str, str]]) -> str:
    tree = "\n".join(f"- {relative}" for relative, _ in files)
    parts = [f"# Context bundle: {name}\n", f"{len(files)} file(s).\n", f"{tree}\n"]
    for relative, text in files:
        fence = _fence_for(text)
        language = Path(relative).suffix.lstrip(".")
        parts.append(f"\n## {relative}\n\n{fence}{language}\n{text.rstrip()}\n{fence}\n")
    return "".join(parts)


def _fence_for(text: str) -> str:
    """A file containing ``` needs a longer fence, or it closes its own block early."""
    longest = 0
    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("``"):
            longest = max(longest, len(stripped) - len(stripped.lstrip("`")))
    return "`" * max(3, longest + 1)


def _check_output_name(output_name: str) -> None:
    candidate = Path(output_name)
    if candidate.name != output_name:
        raise PreconditionError(f"output_name must be a plain file name, not {output_name!r}")
    if candidate.suffix.lower() != ".md":
        raise PreconditionError(f"output_name {output_name!r} must end in .md")


# ------------------------------------------------------------------ code.outline (Phase 3)
# The shape of a project, not its contents: what project.scaffold_docs sends to a model. Paths,
# the names and signatures of top-level Python classes and functions, the first line of each
# docstring, the project's own name and one-line description, and the opening of its README.
# No function bodies. The same skip rules as the bundle (.gitignore, credentials, binaries,
# vesper's private folders), and the same redactor over everything written.
MAX_OUTLINE_FILES = 300
# The whole outline, in characters (~4 per token). It must fit every rung of the ladder with the
# drafting step's 3,500 output tokens: Groq's free tier refuses a request over 8,000 tokens a
# minute, and a 60,000-character outline (the first limit) was refused outright on a real
# package (measured 2026-09-27). About and the file list come first; symbols fill the rest.
MAX_OUTLINE_CHARS = 16_000
README_EXCERPT = 1_500


def outline(root_path: str, output_name: str = "outline.md") -> dict:
    root = Path(root_path)
    if not root.is_dir():
        raise PreconditionError(f"{root_path} is not a directory")
    _check_output_name(output_name)
    from vesper.safety.redaction import Redactor

    ignore = _gitignore(root)
    files: list[str] = []
    symbols: list[str] = []
    for path in sorted(root.rglob("*")):
        if path.is_dir():
            continue
        relative = path.relative_to(root).as_posix()
        if _skip_reason(path, relative, root, ignore):
            continue
        files.append(relative)
        if path.suffix == ".py" and len(symbols) < 2_000:
            symbols.extend(_python_symbols(path, relative))
    if not files:
        raise PreconditionError(f"no files to outline under {root.name}")

    lines = [f"# Outline of {root.name}", ""]
    about = _project_about(root)
    if about:
        lines += ["## About (from the project's own files)", "", about, ""]
    lines += [f"## Files ({len(files)})", ""]
    lines += [f"- {name}" for name in files[:MAX_OUTLINE_FILES]]
    if len(files) > MAX_OUTLINE_FILES:
        lines.append(f"- ... and {len(files) - MAX_OUTLINE_FILES} more")
    redactor = Redactor()
    text = redactor.redact("\n".join(lines) + "\n")
    if len(text) > MAX_OUTLINE_CHARS:
        text = text[:MAX_OUTLINE_CHARS] + "\n... (outline cut at its size limit)\n"
    listed = 0
    if symbols and len(text) < MAX_OUTLINE_CHARS:
        heading = "\n## Python symbols (top level; no bodies)\n\n"
        room = MAX_OUTLINE_CHARS - len(text) - len(heading) - 80
        kept: list[str] = []
        for symbol in symbols:
            line = redactor.redact(symbol) + "\n"
            if len(line) > room:
                break
            kept.append(line)
            room -= len(line)
        listed = len(kept)
        if kept:
            text += heading + "".join(kept)
        if listed < len(symbols):
            text += f"- ... and {len(symbols) - listed} more symbols, not listed (size limit)\n"
    output = Path(output_name)
    output.write_text(text, encoding="utf-8")
    return {
        "artifact": output.name,
        "files": len(files),
        "symbols": listed,  # the ones the outline holds, which is what a model is shown
        "characters": len(text),
    }


def _python_symbols(path: Path, relative: str) -> list[str]:
    import ast

    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError, OSError, ValueError):
        return []
    found: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            kinds = ast.FunctionDef | ast.AsyncFunctionDef
            methods = [
                n.name for n in node.body if isinstance(n, kinds) and not n.name.startswith("_")
            ]
            listed = f" (methods: {', '.join(methods[:12])})" if methods else ""
            found.append(f"- `{relative}` class `{node.name}`{_doc(node)}{listed}")
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and not node.name.startswith(
            "_"
        ):
            arguments = ", ".join(a.arg for a in node.args.args)
            found.append(f"- `{relative}` def `{node.name}({arguments})`{_doc(node)}")
    return found


def _doc(node) -> str:
    import ast

    doc = ast.get_docstring(node) or ""
    first = doc.strip().splitlines()[0] if doc.strip() else ""
    return f": {first[:160]}" if first else ""


def _project_about(root: Path) -> str:
    parts: list[str] = []
    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        import tomllib

        try:
            project = tomllib.loads(pyproject.read_text(encoding="utf-8")).get("project", {})
        except (tomllib.TOMLDecodeError, OSError, UnicodeDecodeError):
            project = {}
        if project.get("name"):
            parts.append(f"Name: {project['name']}. {project.get('description', '')}".strip())
    for name in ("README.md", "README.rst", "README.txt", "README"):
        readme = root / name
        if readme.is_file():
            try:
                excerpt = readme.read_text(encoding="utf-8")[:README_EXCERPT]
            except (OSError, UnicodeDecodeError):
                break
            parts.append(f"README ({name}), opening:\n\n{excerpt.strip()}")
            break
    return "\n\n".join(parts)
