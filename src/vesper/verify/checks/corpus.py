"""Checks for the corpus index (Phase 5): the store re-read, never the run's own report trusted.

``corpus_index_consistent`` opens the index and checks that its three tables agree: every chunk
has its vector and its BM25 row, no vector or chunk outlives its file, and the run's counts add
up (every file seen was unchanged, indexed, skipped or could not be read). An orphaned vector is
a correctness bug and a privacy one: it would retrieve text whose file is gone.
"""

from collections.abc import Mapping
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check


def open_corpus() -> Any:
    """The index the capability wrote (tests replace this)."""
    from vesper.memory.corpus.store import CorpusStore, store_key

    return CorpusStore(key=store_key())


@check("corpus_index_consistent")
def corpus_index_consistent(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    counted = sum(int(result.get(k) or 0) for k in ("unchanged", "indexed", "skipped", "failed"))
    seen = int(result.get("files_seen") or 0)
    if counted != seen:
        return CheckResult.failed(
            f"{seen} file(s) seen but {counted} accounted for (unchanged, indexed, skipped, failed)"
        )
    with open_corpus() as store:
        found = store.integrity()
    wrong = {
        name: found[name]
        for name in ("vectors_without_chunk", "chunks_without_vector", "chunks_without_file")
        if found[name]
    }
    if found["fts_rows"] != found["chunks"]:
        wrong["fts_rows_vs_chunks"] = found["fts_rows"] - found["chunks"]
    if wrong:
        return CheckResult.failed(f"the index's tables disagree: {wrong}")
    return CheckResult.ok(
        f"{found['chunks']} chunk(s), each with its vector and BM25 row; {seen} file(s) "
        "accounted for"
    )
