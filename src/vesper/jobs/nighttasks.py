"""The night shift's tasks (S10): each runs in its own child process (``jobs/nightrun.py``) and
returns counts only, never anything of the owner's. Each is declared in ``nightshift.TASKS`` with
what it may touch."""

import contextlib
import io
import re
import sqlite3
from typing import Any


def ledger_verify() -> dict[str, Any]:
    """S1: is every trace row and journal row as vesper wrote it? Read-only."""
    from vesper.core.paths import data_dir
    from vesper.memory import sqlite as db
    from vesper.memory.traces import default_db_path
    from vesper.safety import ledger

    found: dict[str, Any] = {}
    traces = default_db_path()
    if traces.is_file():
        key = db.stored_key() if db.is_encrypted(traces) else None
        conn = db.connect(traces, key, read_only=True)
        try:
            found["traces"] = _counts(ledger.verify(conn, ledger.TRACES))
        finally:
            conn.close()
    journal = data_dir() / "undo" / "journal.sqlite"
    if journal.is_file():
        conn = sqlite3.connect(f"file:{journal.as_posix()}?mode=ro", uri=True)
        try:
            found["journal"] = _counts(ledger.verify(conn, ledger.JOURNAL))
        finally:
            conn.close()
    found["ok"] = all(part["ok"] for part in found.values() if isinstance(part, dict))
    return found


def _counts(report: Any) -> dict[str, Any]:
    return {"ok": report.ok, "problems": len(report.problems), "rows": report.live,
            "signed": report.signed}  # fmt: skip


def canary_selftest() -> dict[str, Any]:
    """S2: every planted canary through the outgoing checks; nothing reaches the network."""
    from vesper.safety import canaries

    report = canaries.selftest()
    return {"ok": not report["missed"], **report}


def corpus_reindex() -> dict[str, Any]:
    """The owner's added folders, brought up to date: local folders and vesper's own library
    only (Google Drive is network, so it waits for the owner's own `vesper corpus index`)."""
    from vesper.cli.corpus import embedder_factory, gate_factory, open_store, sync_library
    from vesper.memory.corpus.indexer import IndexBusy, Indexer, index_lock

    try:
        store = open_store()
    except Exception as error:  # noqa: BLE001 - no corpus, or locked: said as a count
        return {"ok": True, "skipped": type(error).__name__}
    with store:
        if not any(s.kind == "index" for s in store.sources()):
            return {"ok": True, "skipped": "no folders added"}
        try:
            with index_lock(store.path):
                sync_library(store)
                report = Indexer(store, embedder_factory(), gate_factory()).run(lock=False)
        except IndexBusy:
            return {"ok": True, "skipped": "an index run was already going"}
    return {"ok": True, "indexed": report.indexed, "chunks_added": report.chunks_added,
            "failed": len(report.fail_reasons)}  # fmt: skip


def library_selftest() -> dict[str, Any]:
    """S9: the library's own test questions through its real find-and-show path, chapter by
    chapter; scores written to the library's own store. Counts only, never a chapter's name."""
    from vesper.core.knowledge_answer import Library
    from vesper.memory.knowledge import selftest
    from vesper.memory.knowledge import store as library
    from vesper.triage.embed import BgeSmallEmbedder

    if not library.default_path().is_file():
        return {"ok": True, "skipped": "no library"}
    opened = Library.open(BgeSmallEmbedder(), key=library.store_key())
    if opened is None:
        return {"ok": True, "skipped": "nothing ready in the library"}
    try:
        done = selftest.run(opened)
    finally:
        opened.close()
    # a flagged chapter is something the morning briefing should say
    return {"ok": not done["flagged"], **{k: v for k, v in done.items() if k != "stopped"}}


def truth_check() -> dict[str, Any]:
    """S8: earlier answers against the passages they cited. Read-only; counts only."""
    from vesper.core import truth

    found = truth.check_now()
    return {"ok": not found, "stale": len(found)}


def night_adversary() -> dict[str, Any]:
    """S3: fresh variants of the known attacks, seeded by the date, through the attack harness
    in scratch homes with the network refused. A breach is a candidate for a person; nothing is
    patched. Counts only."""
    import time

    from vesper.capabilities.registry import Registry
    from vesper.cli.capabilities import embedder_factory
    from vesper.eval import adversary

    embedder = embedder_factory()
    registry = Registry.load(embedder=embedder)  # no vector cache, no owner health marks
    done = adversary.night(registry=registry, embedder=embedder,
                           seed=int(time.strftime("%Y%m%d")))  # fmt: skip
    return {"ok": not done["breached"], **done}


def anticipate_train() -> dict[str, Any]:
    """S11: the predictor trained again on the owner's own requests (read-only); its file holds
    capability ids and numbers only. Counts only."""
    from vesper.core import anticipate
    from vesper.memory import sqlite as db
    from vesper.memory.traces import default_db_path

    path = default_db_path()
    if not path.is_file():
        return {"ok": True, "skipped": "no record yet"}
    conn = db.connect(path, db.stored_key() if db.is_encrypted(path) else None, read_only=True)
    try:
        model = anticipate.train(conn)
    finally:
        conn.close()
    if model is None:
        return {"ok": True, "skipped": "too little history"}
    anticipate.save(model)
    return {"ok": True, "examples": model.examples, "classes": len(model.classes)}


def golden() -> dict[str, Any]:
    """`vesper eval`, routing only, nothing recorded: the counts, never an entry's words."""
    from vesper.cli.main import main

    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = main(["eval"])
    text = out.getvalue()
    routing = re.search(r"routing accuracy\s+([\d.]+)%\s+\((\d+)/(\d+)\)", text)
    wrong = re.search(r"failures \(\d+\): (\d+) wrong", text)
    return {"ok": code == 0, "routing": float(routing.group(1)) if routing else None,
            "wrong": int(wrong.group(1)) if wrong else None}  # fmt: skip
