"""Retention, purge and forget: deletion reaches every copy and leaves no text behind.

Temporary stores only; the Recycle Bin is an injected list.
"""

import json
import os

import pytest

from fakes import FakeEmbedder
from vesper.memory import encryption
from vesper.memory.traces import TraceRecord, TraceStore, TraceWriter
from vesper.safety.retention import RetentionError, forget, plan_purge, purge
from vesper.safety.undo import UndoJournal

NOW = 1_800_000_000.0
DAY = 86_400
RUN = "ab" * 16


def add(writer, text, *, days_old, cls="NORMAL", parent=None, output=None):
    embedder = FakeEmbedder()
    record = TraceRecord(
        entry_point="cli",
        raw_text=text,
        ts=NOW - days_old * DAY,
        sensitivity=cls,
        retention_class=cls,
        parent_id=parent,
        output_text=output,
    )
    writer.submit(record, vector=embedder.embed([text])[0], vector_model="fake")
    return record


@pytest.fixture
def store(tmp_path):
    path = tmp_path / "traces.sqlite"
    with TraceWriter(path) as writer:
        records = {
            "old_critical": add(writer, "OLDCRITICALTEXT", days_old=31, cls="CRITICAL"),
            "new_critical": add(writer, "NEWCRITICALTEXT", days_old=5, cls="CRITICAL"),
            "old_high": add(writer, "OLDHIGHTEXT", days_old=200, cls="HIGH"),
            "new_high": add(writer, "NEWHIGHTEXT", days_old=100, cls="HIGH"),
            "old_normal": add(writer, "OLDNORMALTEXT", days_old=900),
        }
        records["child"] = add(
            writer, "CHILDTEXT", days_old=31, cls="CRITICAL", parent=records["old_critical"].id
        )
        writer.flush()
    return path, records


def ids(path):
    with TraceStore(path) as s:
        return {row["id"] for row in s._conn().execute("SELECT id FROM traces")}


def vectors(path):
    with TraceStore(path) as s:
        return s._conn().execute("SELECT count(*) FROM trace_vec").fetchone()[0]


# ------------------------------------------------------------------ purge
def test_purge_deletes_what_is_past_retention_and_nothing_else(store, tmp_path):
    path, r = store
    counts, _ = plan_purge(path, now=NOW)
    assert counts == {("CRITICAL", "live"): 1, ("HIGH", "live"): 1}
    binned: list[str] = []
    report = purge(path, tmp_path / "backups", tmp_path / "runs", now=NOW, trash=binned.append)
    assert report.requests == 2 and report.rows == 3  # the old CRITICAL's child goes too
    assert ids(path) == {r["new_critical"].id, r["new_high"].id, r["old_normal"].id}
    assert vectors(path) == 3


def test_deleted_text_does_not_linger_in_the_file(store, tmp_path):
    path, _ = store
    purge(path, tmp_path / "backups", tmp_path / "runs", now=NOW, trash=lambda _: None)
    raw = path.read_bytes() + b"".join(
        p.read_bytes() for p in path.parent.glob("traces.sqlite-*") if p.is_file()
    )
    for gone in (b"OLDCRITICALTEXT", b"OLDHIGHTEXT", b"CHILDTEXT"):
        assert gone not in raw
    assert b"NEWCRITICALTEXT" in raw  # plaintext test store: kept rows are still there


def test_purge_snapshots_first_and_reaches_every_snapshot(store, tmp_path):
    path, r = store
    backups = tmp_path / "backups"
    older = encryption.snapshot(path, backups, "older")
    report = purge(
        path, backups, tmp_path / "runs", now=NOW, trash=lambda _: None,
        take_snapshot=lambda: encryption.snapshot(path, backups, "before-purge"),
    )  # fmt: skip
    assert report.snapshot_taken is not None
    for copy in (older, report.snapshot_taken):
        assert r["old_critical"].id not in ids(copy)
        assert r["old_normal"].id in ids(copy)  # everything else survives in the snapshot


def test_purge_prunes_old_snapshots_and_run_folders(store, tmp_path):
    path, _ = store
    backups, runs = tmp_path / "backups", tmp_path / "runs"
    stale = encryption.snapshot(path, backups, "stale")
    old_run, new_run = runs / ("aa" * 16), runs / ("bb" * 16)
    old_run.mkdir(parents=True)
    new_run.mkdir()
    for p, days in ((stale, 15), (old_run, 91), (new_run, 10)):
        os.utime(p, (NOW - days * DAY, NOW - days * DAY))
    binned: list[str] = []
    report = purge(path, backups, runs, now=NOW, trash=binned.append)
    assert str(stale) in binned and str(old_run) in binned and str(new_run) not in binned
    assert report.snapshots_pruned == [stale]


def test_purge_prunes_old_coding_agent_copies_as_run_folders(store, tmp_path):
    path, _ = store
    agents = tmp_path / "agent-copies"
    old_copy, new_copy = agents / "t-old", agents / "t-new"
    old_copy.mkdir(parents=True)
    new_copy.mkdir()
    os.utime(old_copy, (NOW - 91 * DAY, NOW - 91 * DAY))
    os.utime(new_copy, (NOW - 10 * DAY, NOW - 10 * DAY))
    binned: list[str] = []
    purge(path, tmp_path / "backups", tmp_path / "runs", now=NOW, trash=binned.append,
          agents_root=agents)  # fmt: skip
    assert binned == [str(old_copy)]


def test_purge_prunes_old_task_checkpoints(store, tmp_path):
    path, *_ = store
    tasks = tmp_path / "tasks"
    old, new = tasks / "old-task", tasks / "new-task"
    old.mkdir(parents=True)
    new.mkdir()
    os.utime(old, (NOW - 91 * DAY, NOW - 91 * DAY))
    binned = []

    report = purge(
        path,
        tmp_path / "backups",
        tmp_path / "runs",
        now=NOW,
        tasks_root=tasks,
        trash=binned.append,
    )
    assert str(old) in binned and str(new) not in binned
    assert report.tasks == [old]


def test_purge_before_a_date_takes_every_class(store, tmp_path):
    path, r = store
    purge(path, tmp_path / "b", tmp_path / "r", now=NOW, before=NOW - 150 * DAY,
          trash=lambda _: None)  # fmt: skip
    assert r["old_normal"].id not in ids(path) and r["old_high"].id not in ids(path)
    assert r["new_high"].id in ids(path)


def test_an_encrypted_store_and_its_snapshots_are_purged_with_the_key(tmp_path):
    key = "ab" * 32
    path = tmp_path / "traces.sqlite"
    with TraceWriter(path, key=key) as writer:
        gone = add(writer, "OLDCRITICALTEXT", days_old=40, cls="CRITICAL")
        kept = add(writer, "KEPT", days_old=1)
        writer.flush()
    backups = tmp_path / "backups"
    encryption.snapshot(path, backups, "s", key=key)
    purge(path, backups, tmp_path / "runs", now=NOW, key=key, trash=lambda _: None)
    with TraceStore(path, key=key) as s:
        assert s.get(gone.id) is None and s.get(kept.id) is not None
    (copy,) = backups.glob("*.sqlite")
    with TraceStore(copy, key=key) as s:
        assert s.get(gone.id) is None


# ------------------------------------------------------------------ forget
@pytest.fixture
def world(tmp_path):
    path = tmp_path / "traces.sqlite"
    runs = tmp_path / "runs"
    (runs / RUN).mkdir(parents=True)
    with TraceWriter(path) as writer:
        target = add(writer, "FORGETME please", days_old=1,
                     output=json.dumps({"artifact": str(runs / RUN / "out.md")}))  # fmt: skip
        attempt = add(writer, "attempt row", days_old=1, parent=target.id)
        other = add(writer, "keep me", days_old=1)
        writer.flush()
    with TraceStore(path) as s:
        text_hash = s.get(target.id)["text_hash"]
    private = tmp_path / "private"
    private.mkdir()
    (private / "labels.json").write_text(
        json.dumps({"labels": {text_hash: {"label": "PERSONAL"}, "other": {"label": "NORMAL"}}})
    )
    (private / "candidates.json").write_text(
        json.dumps([{"id": target.id, "text_hash": text_hash}, {"id": other.id}])
    )
    (private / "scores.tsv").write_text(f"{text_hash}\t1\nsomething-else\t0\n")
    (private / "derived_sources.json").write_text(
        json.dumps({"d07": {"trace_id": target.id, "text_hash": text_hash}})
    )
    return path, runs, private, target, attempt, other


def test_forget_reaches_every_derived_store(world, tmp_path):
    path, runs, private, target, attempt, other = world
    binned: list[str] = []
    journal = UndoJournal(tmp_path / "undo", trash=binned.append)
    made = tmp_path / "made.txt"
    journal.create_file(target.id, made, lambda handle: handle.write(b"x"))
    backups = tmp_path / "backups"
    encryption.snapshot(path, backups, "before")

    report = forget(
        path, attempt.id[:8], backups, runs, [private], journal=journal,
        trash=binned.append, derived_sources=[private / "derived_sources.json"],
    )  # fmt: skip

    assert ids(path) == {other.id}  # asked by the attempt's id, forgot the whole request
    assert report.rows == 2 and vectors(path) == 1
    assert str(runs / RUN) in binned
    assert report.journal_entries == 1 and journal.entries(target.id) == []
    assert report.derived_slice_entries == ["d07"]  # a committed paraphrase, named
    assert set(report.private_mentions) == {
        str(private / name)
        for name in ("labels.json", "candidates.json", "scores.tsv", "derived_sources.json")
    }
    assert "FORGETME" not in (private / "labels.json").read_text()
    # a tombstone keeps the position that index-based label files refer to
    assert json.loads((private / "candidates.json").read_text()) == [
        {"forgotten": True},
        {"id": other.id},
    ]
    assert (private / "scores.tsv").read_text() == "something-else\t0\n"
    (copy,) = backups.glob("*.sqlite")
    assert target.id not in ids(copy) and other.id in ids(copy)
    assert b"FORGETME" not in path.read_bytes()


@pytest.mark.parametrize(("prefix", "message"), [("ab", "at least 4"), ("ffffffff", "no trace")])
def test_forget_refuses_what_it_cannot_resolve(world, tmp_path, prefix, message):
    path, runs, private, *_ = world
    with pytest.raises(RetentionError, match=message):
        forget(path, prefix, tmp_path / "b", runs, [private], trash=lambda _: None)


def test_nothing_is_deleted_when_forget_cannot_resolve(world, tmp_path):
    path, runs, private, *_ = world
    before = ids(path)
    with pytest.raises(RetentionError):
        forget(path, "zzzz", tmp_path / "b", runs, [private], trash=lambda _: None)
    assert ids(path) == before
