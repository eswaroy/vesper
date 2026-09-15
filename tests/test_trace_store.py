"""TraceStore: reads, forgetting, and default location."""

import pytest

from fakes import FakeEmbedder
from vesper.core import paths
from vesper.memory.traces import TRACE_DB_FILENAME, TraceRecord, TraceStore, TraceWriter


def test_children_returns_plan_steps_in_order(writer, store):
    parent = TraceRecord(entry_point="cli", raw_text="convert and extract dates")
    steps = [
        TraceRecord(entry_point="cli", parent_id=parent.id, executed=f"s{i}", ts=parent.ts + i)
        for i in (2, 1, 3)
    ]
    for record in (parent, *steps):
        writer.submit(record)
    writer.flush()
    assert [row["executed"] for row in store.children(parent.id)] == ["s1", "s2", "s3"]


def test_forget_removes_trace_descendants_and_vectors(db_path):
    with TraceWriter(db_path, embedder=FakeEmbedder()) as trace_writer:
        parent = TraceRecord(entry_point="cli", raw_text="parent request")
        step = TraceRecord(entry_point="cli", parent_id=parent.id, raw_text="step one")
        shadow = TraceRecord(
            entry_point="cli", parent_id=step.id, raw_text="shadow", is_shadow=True
        )
        keep = TraceRecord(entry_point="cli", raw_text="unrelated request")
        for record in (parent, step, shadow, keep):
            trace_writer.submit(record)
        trace_writer.flush()

    store = TraceStore(db_path)
    assert store.forget(parent.id) == 3
    assert store.get(parent.id) is None
    assert store.get(step.id) is None
    assert store.get(shadow.id) is None
    assert store.get(keep.id) is not None
    remaining = {trace_id for trace_id, _ in store.nearest([0.1] * 384, k=10)}
    assert remaining == {keep.id}


def test_forget_unknown_trace_deletes_nothing(store):
    assert store.forget("missing") == 0


def test_get_unknown_trace_returns_none(store):
    assert store.get("missing") is None


def test_default_location_is_the_local_data_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    store = TraceStore()
    assert store.db_path == tmp_path.resolve() / "data" / TRACE_DB_FILENAME
    assert store.db_path.is_file()


def test_default_location_refuses_synced_folders(monkeypatch):
    monkeypatch.setenv("VESPER_HOME", "C:/Users/someone/OneDrive/vesper")
    with pytest.raises(paths.UnsafeDataLocationError):
        TraceStore()
