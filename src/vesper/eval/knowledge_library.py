"""The pinned mini-library the knowledge slices are asked of (P0 and P3).

Open-licensed sources only, kept in ``data/eval/knowledge/mini/`` (gitignored; the manifest of what
was fetched is committed in ``golden/knowledge_library.yaml``). ``build`` ingests them into a
scratch library with the real pipeline, so a change to a parser changes what the slice measures.
"""

import time
from pathlib import Path
from typing import Any

import yaml

MANIFEST = Path(__file__).parent / "golden" / "knowledge_library.yaml"


def mini_dir() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "eval" / "knowledge" / "mini"


def _book_files(root: Path, book: dict[str, Any]) -> list[Path]:
    found: list[Path] = []
    for pattern in book["files"]:
        found.extend(sorted(root.glob(pattern)))
    return [path for path in found if path.is_file()]


def build(store: Any, gate: Any, embedder: Any = None, *, root: Path | None = None,
          limit: int | None = None) -> dict[str, Any]:  # fmt: skip
    """Everything in the manifest into ``store``; returns counts, and how long words took."""
    from vesper.memory.knowledge import ingest

    root = root or mini_dir()
    data = yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))
    started = time.perf_counter()
    held: list[str] = []
    done = 0
    for book in data["books"]:
        for path in _book_files(root, book)[:limit]:
            card = ingest.ingest_file(store, path, gate=gate, embedder=embedder, own_file=True,
                                      licence_class=book["licence_class"], kind="book",
                                      book=book["title"])  # fmt: skip
            done += 1
            if card.status not in ("ready", "duplicate"):
                held.append(f"{path.name}: {card.reason}")
    for paper in data["papers"][:limit]:
        path = root / "papers" / (paper["id"].replace("/", "_") + ".tex")
        if not path.is_file():
            held.append(f"{paper['id']}: not fetched")
            continue
        card = ingest.ingest_file(store, path, gate=gate, embedder=embedder, own_file=True,
                                  licence_class="open", kind="paper")  # fmt: skip
        done += 1
        if card.status not in ("ready", "duplicate"):
            held.append(f"{paper['id']}: {card.reason}")
    return {"files": done, "held_back": held, "seconds": round(time.perf_counter() - started, 1),
            **store.counts()}  # fmt: skip
