"""knowledge.add, .add_paper, .status, .list, .remove (P2): "include it in your knowledge base".

The handlers run in vesper's process (``sandbox: false``), as ``corpus.reindex`` does: they use the
trace store's key and write only vesper's own library. A job killed part way resumes
(``memory/knowledge/ingest.py``). Nothing here ever runs a model.
"""

import re
from pathlib import Path
from typing import Any

from vesper.capabilities.errors import CapabilityError, PreconditionError
from vesper.memory.knowledge import ingest as pipeline
from vesper.memory.knowledge import store as library


def _gate() -> Any:
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    return EgressGate(Redactor())


def _embedder() -> Any:
    from vesper.triage.embed import BgeSmallEmbedder

    return BgeSmallEmbedder()


def _store() -> library.KnowledgeStore:
    return library.KnowledgeStore(key=library.store_key())


def add(
    path: str, asked: str = "", all: bool = False, _request_id: str | None = None, **_: object
) -> dict:  # noqa: A002 - the parameter's name in the spec
    """Adds a file or a folder. A folder over the limits waits for "all of it"."""
    root = Path(path)
    if not root.exists():
        raise PreconditionError(f"{root} is not there")
    embedder = _embedder()
    with _store() as store:
        if root.is_dir():
            found = pipeline.read_folder(root)
            if pipeline.too_big_to_start(found) and not all:
                size = found.bytes / 1024**3
                return {
                    "said": f"That folder has {len(found.files)} files ({size:.1f} GB). To take "
                            "all "
                            f'of it, say "add all of {root} to my library".',
                    "files": len(found.files),
                    "waiting_for_yes": True,
                }  # fmt: skip
            cards = pipeline.ingest_folder(
                store, root, gate=_gate(), embedder=embedder, trace_id=_request_id or ""
            )
        else:
            cards = [
                pipeline.ingest_file(
                    store, root, gate=_gate(), embedder=embedder, trace_id=_request_id or ""
                )
            ]
    return _report(cards)


def _report(cards: list[pipeline.Card]) -> dict[str, Any]:
    if len(cards) == 1:
        card = cards[0]
        return {
            "said": card.said(),
            "status": card.status,
            "source_id": card.source_id,
            "cards": [card.as_dict()],
        }
    ready = sum(card.status == "ready" for card in cards)
    held = [card for card in cards if card.status in ("quarantined", "refused")]
    said = f"Added {ready} of {len(cards)} files."
    if held:
        said += " Held back: " + "; ".join(f"{c.title} ({c.reason})" for c in held[:5]) + "."
    return {"said": said, "status": "ready", "cards": [c.as_dict() for c in cards]}


def add_paper(
    paper: str, _request_id: str | None = None, client: Any = None, resolve: Any = None, **_: object
) -> dict:
    """An arXiv paper or a PDF's address: fetched through the egress-gated client, then ingested.
    ``client`` and ``resolve`` exist for tests, as in ``paper.fetch``."""
    from vesper.capabilities.tools import paper as paper_tool
    from vesper.capabilities.tools import web
    from vesper.memory.knowledge.store import default_dir

    reference = paper_tool.reference(paper)
    url = (f"{paper_tool.ARXIV}/pdf/{reference.value}" if reference.kind == "arxiv"
           else reference.value)  # fmt: skip
    owned = client is None
    client = client or web.open_client("application/pdf,application/gzip,*/*")
    target = default_dir() / "files"
    target.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^\w.-]+", "_", reference.value)[:60]
    try:
        tex = _eprint(client, reference, resolve) if reference.kind == "arxiv" else None
        if tex is not None:  # the source first: a formula stays a formula (P3)
            saved = target / f"{stem}.tex"
            saved.write_text(tex, encoding="utf-8")
        else:
            fetched = web.get(client, url, check_type=paper_tool._pdf_only, resolve=resolve,
                              max_bytes=paper_tool.MAX_PDF_BYTES, what="PDF")  # fmt: skip
            saved = target / f"{stem}.pdf"
            saved.write_bytes(fetched.body)
    finally:
        if owned:
            client.close()
    with _store() as store:
        card = pipeline.ingest_file(store, saved, gate=_gate(), embedder=_embedder(),
                                    licence_class="personal", kind="paper",
                                    trace_id=_request_id or "", own_file=True)  # fmt: skip
    return {
        "said": card.said(),
        "status": card.status,
        "source_id": card.source_id,
        "cards": [card.as_dict()],
    }


def _eprint(client: Any, reference: Any, resolve: Any) -> str | None:
    """An arXiv paper's TeX source, or None (withdrawn, PDF-only, or it could not be read)."""
    from vesper.capabilities.errors import CapabilityError as Failed
    from vesper.capabilities.tools import paper as paper_tool
    from vesper.capabilities.tools import web
    from vesper.memory.knowledge import parsers

    try:
        got = web.get(client, f"{paper_tool.ARXIV}/e-print/{reference.value}",
                      check_type=lambda *_: None, resolve=resolve,
                      max_bytes=paper_tool.MAX_PDF_BYTES, what="e-print")  # fmt: skip
    except Failed:
        return None
    return parsers.read_eprint(got.body)


def _citation(passage: Any) -> str:
    page = f", p. {passage.page}" if passage.page else ""
    return f"{passage.header}{page}"


def search(query: str, **_: object) -> dict:
    """The passages, word for word; no model reads the question or the answer."""
    from vesper.memory.knowledge.retrieve import Retriever

    with _store() as store:
        if not store.counts()["ready"]:
            return {"said": "Your library has nothing in it yet.", "count": 0, "results": []}
        found = Retriever(store, _embedder()).search(query, k=5)
    if found.answerable is False:
        said = "Nothing in your library is close to that."
        return {"said": said, "count": 0, "results": [], "chunks": [], "answerable": False,
                "notes": found.notes}  # fmt: skip
    results = [{"title": _citation(p), "detail": p.text} for p in found.passages]
    said = f"{len(results)} passages from your library, best first."
    if found.notes:
        said += " " + " ".join(note[0].upper() + note[1:] + "." for note in found.notes)
    return {"said": said, "count": len(results), "results": results, "notes": found.notes,
            "chunks": [p.chunk_no for p in found.passages],
            "answerable": bool(found.answerable)}  # fmt: skip


def status(asked: str = "", **_: object) -> dict:
    with _store() as store:
        counts = store.counts()
        held = store.sources("quarantined")
        waiting = [s for s in store.sources() if s.status not in ("ready", "quarantined")]
    said = (f"{counts['ready']} sources are searchable, {counts['passages']} passages, "
            f"{counts['vectors']} with meaning search.")  # fmt: skip
    if waiting:
        said += f" Still being added: {', '.join(s.title for s in waiting[:5])}."
    if held:
        said += " Held back: " + "; ".join(f"{s.title} ({s.reason})" for s in held[:5]) + "."
    return {"said": said, **counts, "waiting": len(waiting)}


def listing(asked: str = "", **_: object) -> dict:
    with _store() as store:
        rows = store.sources()
        counts = store.counts()
    if not rows:
        return {
            "said": 'The library is empty. Say "include <a file> in my library" to start.',
            **counts,
        }
    names = "; ".join(f"{s.id}. {s.title} ({s.status})" for s in rows[:40])
    return {"said": f"{counts['ready']} sources, {counts['passages']} passages: {names}.", **counts}


def remove(source: str, **_: object) -> dict:
    with _store() as store:
        matches = _named(store, source)
        if not matches:
            raise CapabilityError(f"Nothing in the library matches {source!r}")
        if len(matches) > 1:
            names = ", ".join(f"{m.id}. {m.title}" for m in matches[:6])
            raise CapabilityError(f"That could be any of: {names}. Name one by its number.")
        chosen = matches[0]
        removed = store.remove_source(chosen.id)
    return {
        "said": f"Removed {chosen.title} ({removed} passages).",
        "removed": removed,
        "source_id": chosen.id,
    }


def _named(store: library.KnowledgeStore, source: str) -> list[Any]:
    if source.isdigit():
        found = store.source(int(source))
        return [found] if found else []
    wanted = library.normal_title(source)
    return [s for s in store.sources() if wanted and wanted in library.normal_title(s.title)]
