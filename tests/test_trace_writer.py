"""TraceWriter: never blocks, never raises, never loses a batch to one bad row."""

import logging
import threading
import time

import pytest

from fakes import BrokenEmbedder, FakeEmbedder
from vesper.memory.traces import EMBEDDING_DIM, TraceRecord, TraceStore, TraceWriter
from vesper.safety.redaction import Redactor

GROQ = "gsk_" + "c" * 40


def rec(**kwargs):
    return TraceRecord(entry_point="cli", **kwargs)


def test_submitted_trace_is_persisted_with_json_round_trip(writer, store):
    record = rec(
        raw_text="convert report.pdf to word",
        tier="tool",
        propensity=1.0,
        params_json={"source_path": "C:/docs/report.pdf"},
        latency_by_stage={"13_execution": 2100.0},
    )
    assert writer.submit(record)
    assert writer.flush()
    row = store.get(record.id)
    assert row["raw_text"] == "convert report.pdf to word"
    assert row["tier"] == "tool"
    assert row["propensity"] == 1.0
    assert row["params_json"] == {"source_path": "C:/docs/report.pdf"}
    assert row["latency_by_stage"] == {"13_execution": 2100.0}
    assert writer.stats()["written"] == 1


def test_durability_acknowledgement_requires_a_complete_wal_checkpoint(writer, monkeypatch):
    from types import SimpleNamespace

    from vesper.memory import traces

    record = rec(raw_text="synthetic operation")
    writer.submit(record)
    assert writer.flush()
    real_connect = traces.connect

    class BusyCheckpoint:
        def __init__(self, *args):
            self.connection = real_connect(*args)

        def execute(self, sql, params=()):
            if sql == "PRAGMA wal_checkpoint(FULL)":
                return SimpleNamespace(fetchone=lambda: (1, 5, 2))
            return self.connection.execute(sql, params)

        def close(self):
            self.connection.close()

    monkeypatch.setattr(traces, "connect", BusyCheckpoint)
    assert writer.durable(record.id) is False


def test_secrets_never_reach_disk(writer, db_path):
    writer.submit(rec(raw_text=f"key {GROQ}", error=f"failed with {GROQ}", params_json={"k": GROQ}))
    writer.flush()
    assert GROQ.encode() not in db_path.read_bytes()
    wal = db_path.with_name(db_path.name + "-wal")
    assert not wal.exists() or GROQ.encode() not in wal.read_bytes()


def test_submit_does_not_wait_for_a_slow_database(db_path, monkeypatch):
    release = threading.Event()
    with TraceWriter(db_path) as slow:
        monkeypatch.setattr(slow, "_write_inserts", lambda conn, records: release.wait(10))
        start = time.perf_counter()
        for _ in range(1000):
            slow.submit(rec(raw_text="hello"))
        elapsed = time.perf_counter() - start
        release.set()
    assert elapsed < 0.5, f"1000 submits took {elapsed:.3f}s while the writer was stalled"


def test_full_queue_drops_instead_of_blocking(db_path, monkeypatch, caplog):
    release = threading.Event()
    with TraceWriter(db_path, max_queue=5) as tiny:
        monkeypatch.setattr(tiny, "_write_inserts", lambda conn, records: release.wait(10))
        with caplog.at_level(logging.WARNING):
            results = [tiny.submit(rec()) for _ in range(50)]
        release.set()
    assert results.count(False) > 0
    assert tiny.stats()["dropped"] == results.count(False)
    assert "trace queue full" in caplog.text


def test_one_bad_row_does_not_lose_the_batch(writer, store):
    first = rec(raw_text="one")
    duplicate = rec(raw_text="dup", id=first.id)  # primary-key violation
    third = rec(raw_text="three")
    for record in (first, duplicate, third):
        writer.submit(record)
    writer.flush()
    assert store.get(first.id)["raw_text"] == "one"
    assert store.get(third.id)["raw_text"] == "three"
    assert writer.stats()["written"] == 2
    assert writer.stats()["failed"] == 1


def test_storage_errors_never_raise_to_the_caller(writer, monkeypatch):
    def explode(*args):
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(writer, "_write_inserts", explode)
    assert writer.submit(rec()) is True
    assert writer.flush()  # the writer thread survived
    assert writer.stats()["failed"] == 1


def test_close_writes_everything_still_queued(db_path):
    trace_writer = TraceWriter(db_path)
    records = [rec(raw_text=f"item {i}") for i in range(200)]
    for record in records:
        trace_writer.submit(record)
    trace_writer.close()  # no explicit flush
    store = TraceStore(db_path)
    assert all(store.get(record.id) for record in records)
    assert trace_writer.submit(rec()) is False  # closed writers drop


def test_feedback_updates_and_merges_signals(writer, store):
    record = rec(raw_text="organise downloads")
    writer.submit(record)
    writer.record_feedback(record.id, implicit_signals={"reopened": True})
    writer.record_feedback(
        record.id, undone=True, explicit_feedback=-1, implicit_signals={"copied": GROQ}
    )
    writer.flush()
    row = store.get(record.id)
    assert row["undone"] == 1
    assert row["explicit_feedback"] == -1
    assert row["implicit_signals"] == {"reopened": True, "copied": "[REDACTED:groq_key]"}


def test_feedback_for_unknown_trace_is_counted_not_raised(writer):
    writer.record_feedback("does-not-exist", undone=True)
    writer.flush()
    assert writer.stats()["failed"] == 1


def test_invalid_feedback_value_raises_immediately(writer):
    with pytest.raises(ValueError):
        writer.record_feedback("x", explicit_feedback=3)


def test_embeddings_are_written_in_the_background(db_path):
    embedder = FakeEmbedder()
    with TraceWriter(db_path, embedder=embedder) as trace_writer:
        target = rec(raw_text="convert report.pdf to word")
        trace_writer.submit(target)
        trace_writer.submit(rec(raw_text="what is a b-tree"))
        trace_writer.submit(rec(raw_text=None))  # nothing to embed
        trace_writer.flush()
        assert trace_writer.stats()["embedded"] == 2
    store = TraceStore(db_path)
    (vector,) = embedder.embed(["convert report.pdf to word"])
    nearest_id, distance = store.nearest(vector, k=1)[0]
    assert nearest_id == target.id
    assert distance == pytest.approx(0.0, abs=1e-6)


def test_embedding_failure_keeps_the_trace_and_backfill_recovers(db_path):
    with TraceWriter(db_path, embedder=BrokenEmbedder()) as trace_writer:
        record = rec(raw_text="summarise this contract")
        trace_writer.submit(record)
        trace_writer.flush()
        assert trace_writer.stats()["embed_failed"] == 1
    store = TraceStore(db_path)
    assert store.get(record.id) is not None
    assert store.embed_pending(FakeEmbedder()) == 1
    assert store.embed_pending(FakeEmbedder()) == 0  # nothing left


def test_embedder_with_wrong_dimension_is_rejected(db_path):
    embedder = FakeEmbedder()
    embedder.dim = 768
    with pytest.raises(ValueError, match="dim"):
        TraceWriter(db_path, embedder=embedder)


# ------------------------------------------------------------------ supplied vectors
def test_a_caller_can_hand_over_a_vector_it_already_computed(tmp_path):
    """The resolver embeds every request to route it; recomputing that is waste."""
    db = tmp_path / "traces.sqlite"
    with TraceWriter(db, redactor=Redactor()) as writer:
        record = TraceRecord(entry_point="cli", raw_text="convert report.pdf to word")
        writer.submit(record, vector=[0.1] * EMBEDDING_DIM, vector_model="bge-small-test")
        writer.flush()
        assert writer.stats()["embedded"] == 1

    with TraceStore(db) as store:
        # flush covers the vector too, so a backfill straight afterwards finds nothing
        assert store.pending_embedding_count() == 0


def test_a_vector_without_its_model_name_is_refused(tmp_path):
    with (
        TraceWriter(tmp_path / "t.sqlite", redactor=Redactor()) as writer,
        pytest.raises(ValueError, match="must name the model"),
    ):
        writer.submit(TraceRecord(entry_point="cli"), vector=[0.1] * EMBEDDING_DIM)


def test_a_vector_of_the_wrong_width_is_dropped_rather_than_failing_the_trace(tmp_path, caplog):
    """Tracing must never break the request it is recording."""
    db = tmp_path / "traces.sqlite"
    with TraceWriter(db, redactor=Redactor()) as writer:
        writer.submit(
            TraceRecord(entry_point="cli", raw_text="hello"),
            vector=[0.1] * 7,
            vector_model="wrong",
        )
        writer.flush()
        assert writer.stats()["embed_failed"] == 1
        assert writer.stats()["written"] == 1  # the row itself still landed

    with TraceStore(db) as store:
        assert store.pending_embedding_count() == 1  # and a backfill can still fix it
