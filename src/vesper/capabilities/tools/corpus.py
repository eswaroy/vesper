"""``corpus.reindex``: bring the index of the owner's files up to date (Phase 5).

The same incremental run as ``vesper corpus index`` (``memory/corpus/indexer.py``), reachable
from a typed request ("update the index of my files") and from the ``corpus.nightly_reindex``
trigger. It reads only the folders the owner added with ``vesper corpus add`` and writes only
vesper's own index (``data/corpus/``); it never changes a file of the owner's. With no folder
added it refuses, naming the command.

**In process, not sandboxed** (a written reason, like ``env.diagnose_error``): the sandbox
strips the environment, and with it the location of vesper's home and the vault the index's key
comes from; and it writes no file output (a count is its result), which is what the executor's
rule on in-process handlers protects. Its timeout stops the wait, not the work; every file is
its own transaction, so a run cut short leaves each file indexed or untouched.
"""

from typing import Any

from vesper.capabilities.errors import PreconditionError


def _store() -> Any:
    from vesper.memory.corpus.store import CorpusStore, store_key

    return CorpusStore(key=store_key())


def _embedder() -> Any:
    from vesper.triage.embed import BgeSmallEmbedder

    return BgeSmallEmbedder()


def _gate() -> Any:
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    try:
        from vesper.safety.secrets import SecretsVault

        return EgressGate(SecretsVault().redactor())
    except Exception:  # noqa: BLE001 - a locked vault: patterns still mask keys
        return EgressGate(Redactor())


def reindex(folder: str = "") -> dict[str, Any]:
    from pathlib import Path

    from vesper.memory.corpus.indexer import Indexer

    with _store() as store:
        roots = [source.path for source in store.sources() if source.kind == "index"]
        if not roots:
            raise PreconditionError(
                "no folder is indexed yet: add one with `vesper corpus add FOLDER` "
                "(`vesper corpus preview FOLDER` shows what it holds first)"
            )
        only = None
        if folder:
            wanted = Path(folder)
            only = next((root for root in roots if wanted.is_absolute() and root == wanted), None)
            if only is None:
                raise PreconditionError(
                    f"{folder} is not one of the indexed folders (vesper corpus lists them)"
                )
        report = Indexer(store, _embedder(), _gate()).run(only=only)
        totals = store.counts()
    return {
        "summary": report.summary(),
        "files_seen": report.seen,
        "indexed": report.indexed,
        "unchanged": report.unchanged + report.touched,
        "removed": report.removed,
        "skipped": report.skipped,
        "failed": report.failed,
        "chunks_added": report.chunks_added,
        "chunks_removed": report.chunks_removed,
        "chunks_total": totals["chunks"],
        "stage_ms": {k: round(v, 1) for k, v in report.stage_ms.items()},
    }
