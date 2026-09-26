"""``model.compose_project_docs``: README, ARCHITECTURE and skills.md drafted from an outline.

A step of ``project.scaffold_docs`` only (``step_only``). What the model sees is the project's
**outline** (``code.outline``): file paths, top-level Python names and signatures, the first line
of each docstring, the project's name and the opening of its README. **No source code.** Why a
model (plan section 35): writing prose that explains a codebase is generation; no rule writes
it. The deterministic parts stay deterministic: the outline is a tool, the files are written by
an ACTION that never overwrites, and the check below refuses a document that cites a file the
outline does not have (a hallucinated path is the typical failure of this kind of writing).

Output format, chosen over JSON because long markdown inside JSON strings is where small models
break escaping::

    <<<FILE README.md>>>
    ...markdown...
    <<<END>>>
"""

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

PROMPT_VERSION = "project-docs-2"  # 2: paths as the file list writes them
TARGETS = ("README.md", "ARCHITECTURE.md", "skills.md")

_GUIDES = {
    "README.md": "what the project is for, how to install and run it, and where to start "
    "reading; only what the outline supports",
    "ARCHITECTURE.md": "the main parts (folders and modules) and how they fit together, "
    "naming the files and symbols the outline lists",
    "skills.md": "a short guide for an AI coding assistant working in this repository: where "
    "things live, the conventions visible in the outline, and what to check before changing "
    "something",
}

_INSTRUCTIONS = """You write documentation for a software project from its outline.

The outline lists the project's files, its top-level Python classes and functions with their
first docstring lines, and the opening of its README. You have not seen any code bodies.

Rules:
- Write each requested file as Markdown, starting with a "# " title.
- Put every file path in backticks, written exactly as the outline's file list shows it, and
  mention ONLY paths that appear in that list (or a folder that contains them). Never invent
  files, commands, options or features.
- Say plainly when something cannot be known from the outline.
- Use exactly this format and nothing else, one block per requested file:
<<<FILE name>>>
(the Markdown)
<<<END>>>"""

_BLOCK = re.compile(r"<<<FILE\s+([^>\n]+?)\s*>>>\s*\n(.*?)\n?<<<END>>>", re.DOTALL)


class ComposeProjectDocs:
    max_tokens = 3500

    def messages(self, params: Mapping[str, Any]) -> list[dict[str, str]]:
        targets = list(params.get("targets") or TARGETS)
        wanted = "\n".join(f"- {name}: {_GUIDES.get(name, 'documentation')}" for name in targets)
        outline_text = Path(str(params["outline"])).read_text(encoding="utf-8")
        return [
            {"role": "system", "content": _INSTRUCTIONS},
            {"role": "user", "content": f"Write these files:\n{wanted}\n\n{outline_text}"},
        ]

    def parse(self, text: str, params: Mapping[str, Any]) -> dict[str, Any]:
        targets = list(params.get("targets") or TARGETS)
        found = {name.strip(): body.strip() + "\n" for name, body in _BLOCK.findall(text)}
        missing = [name for name in targets if not found.get(name, "").strip()]
        if missing:
            raise ValueError(f"no block for {', '.join(missing)}; use the <<<FILE name>>> format")
        extra = sorted(set(found) - set(targets))
        if extra:
            raise ValueError(f"blocks for files that were not asked for: {', '.join(extra)}")
        return {"files": {name: found[name] for name in targets}}


compose_project_docs = ComposeProjectDocs()


def egress(**_: object) -> list[tuple[str, str]]:
    """What leaves: the outline (paths, names, first docstring lines; no code), to the ladder."""
    from urllib.parse import urlparse

    from vesper.core.model_registry import ladder

    hosts = sorted({urlparse(config.base_url).hostname or config.name for config in ladder()})
    return [
        (
            "the project's outline: file paths, names of top-level classes and functions, the "
            "first line of each docstring and the README's opening; no source code",
            ", ".join(hosts),
        )
    ]


_PATHLIKE = re.compile(r"`([^`\s]+)`")
_FILES_HEADING = re.compile(r"^## Files \(\d+\)$")
# Extensions of files, not of dotted names: `3.12`, `Registry.load` and `vesper.core` are not
# paths, and counting them would send the model back to repair a document that was right.
_FILE_EXTENSIONS = frozenset(
    [
        "py",
        "pyi",
        "md",
        "rst",
        "txt",
        "toml",
        "yaml",
        "yml",
        "json",
        "cfg",
        "ini",
        "lock",
        "js",
        "jsx",
        "ts",
        "tsx",
        "mjs",
        "css",
        "scss",
        "html",
        "sh",
        "ps1",
        "bat",
        "cmd",
        "sql",
        "csv",
        "xml",
        "ipynb",
        "rs",
        "go",
        "java",
        "kt",
        "c",
        "h",
        "cpp",
        "hpp",
        "cs",
        "rb",
        "php",
        "swift",
        "env",
    ]
)


def outline_paths(outline_text: str) -> set[str]:
    """Every file in the outline's file list, and every folder that holds one.

    Only the "## Files (N)" section is read: the README excerpt above it has list items too.
    """
    files: set[str] = set()
    reading = False
    for line in outline_text.splitlines():
        if _FILES_HEADING.match(line):
            reading, files = True, set()  # the outline's own heading is the last one
        elif reading and line.startswith("## "):
            reading = False
        elif reading and line.startswith("- ") and not line.startswith("- ... and "):
            files.add(line[2:].strip())
    known = set(files)
    for name in files:
        parts = name.split("/")
        known.update("/".join(parts[:i]) for i in range(1, len(parts)))
        known.update("/".join(parts[:i]) + "/" for i in range(1, len(parts)))
    return known


def is_known(token: str, known: set[str]) -> bool:
    """A cited path is known when it is in the outline, or is the tail of a path that is.

    Writers name files by their last parts (`_urls.py` for `httpx/_urls.py`): a real file,
    only less qualified. A name that ends no path in the outline is still invented (measured
    2026-09-27: bare names made 3 of 5 live runs fail a correct document).
    """
    bare = token.rstrip("/")
    return bare in known or token in known or any(name.endswith("/" + bare) for name in known)


def cited_paths(markdown: str) -> list[str]:
    """Backticked tokens that name a file or folder: a slash, or a file's extension.

    Not a path: an address, an option, a call, a glob or a placeholder (`data/<run id>/`).
    """
    cited = []
    for token in _PATHLIKE.findall(markdown):
        if token.startswith(("http", "-")) or any(c in token for c in "()*<>{}$=\\"):
            continue
        token = re.sub(r":\d+$", "", token.removeprefix("./")).rstrip(".,:;")
        suffix = token.rsplit(".", 1)[-1].lower() if "." in token.rsplit("/", 1)[-1] else ""
        if token and ("/" in token or suffix in _FILE_EXTENSIONS):
            cited.append(token)
    return cited
