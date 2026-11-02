"""Forgetting a fact/source reaches versions and derived context, preserving unrelated rows."""

import json

import pytest

from vesper.memory.facts import FactStore
from vesper.memory.traces import TraceRecord, TraceStore, TraceWriter
from vesper.safety import retention

SOURCE, CORRECTION, ANSWER, FOLLOWUP, UNRELATED = (str(n) * 32 for n in range(1, 6))


@pytest.mark.parametrize("root", [SOURCE, "7" * 32])
@pytest.mark.parametrize("parented", [False, True])
def test_duplicate_memory_is_a_dependency_without_becoming_the_owner(tmp_path, root, parented):
    traces, facts = prepare(tmp_path)
    with TraceWriter(traces) as writer:
        if parented:
            writer.submit(
                TraceRecord(
                    id="8" * 32,
                    entry_point="cli",
                    route="composite",
                    raw_text="A duplicate remember task",
                )
            )
        writer.submit(
            TraceRecord(
                id="7" * 32,
                entry_point="cli",
                parent_id="8" * 32 if parented else None,
                matched_capability="memory.remember",
                output_text=json.dumps({"already": 1, "remembered": "Detailed reports"}),
            )
        )
    retention.forget(
        traces,
        "8" * 32 if parented and root != SOURCE else root,
        tmp_path / "backups",
        tmp_path / "runs",
        [],
        facts_path=facts,
        derived=[],
        trash=lambda path: None,
    )
    with TraceStore(traces) as history, FactStore(facts) as store:
        assert history.get("7" * 32) is None
        if parented:
            assert history.get("8" * 32) is None
        assert (history.get(SOURCE) is None) == (root == SOURCE)
        assert store.count() == (0 if root == SOURCE else 2)


def prepare(tmp_path, *, missing_output=False):
    facts = tmp_path / "facts.sqlite"
    traces = tmp_path / "traces.sqlite"
    with FactStore(facts) as store:
        old = store.add(
            "Detailed reports",
            sensitivity="NORMAL",
            model="test",
            vector=(1, 0),
            source_trace_id=SOURCE,
        )
        new = store.correct(
            old,
            "Concise reports",
            sensitivity="NORMAL",
            model="test",
            vector=(1, 0),
            source_trace_id=CORRECTION,
        )
    with TraceWriter(traces) as writer:
        for identity, ts, output in (
            (SOURCE, 100, {"fact_id": old, "fact_root": old}),
            (CORRECTION, 200, {"fact_id": new, "fact_root": old}),
        ):
            writer.submit(
                TraceRecord(
                    id=identity,
                    ts=ts,
                    entry_point="cli",
                    raw_text="fixture",
                    matched_capability="memory.remember",
                    route="tool",
                    executed="memory.remember@1.1.0",
                    outcome="executed",
                    output_text=None if missing_output else json.dumps(output),
                )
            )
        writer.submit(
            TraceRecord(
                id=ANSWER,
                ts=300,
                entry_point="cli",
                raw_text="fixture",
                route="model",
                outcome="answered",
                output_text="Old preference",
                decision_detail={"facts": {"surfaced": [old]}},
            )
        )
        writer.submit(
            TraceRecord(
                id=FOLLOWUP,
                ts=400,
                entry_point="cli",
                raw_text="fixture",
                route="model",
                outcome="answered",
                output_text="Derived answer",
                plan_json={"conversation": {"turns": [ANSWER]}},
            )
        )
        writer.submit(
            TraceRecord(
                id=UNRELATED,
                ts=500,
                entry_point="cli",
                raw_text="fixture",
                route="model",
                outcome="answered",
                output_text="Unrelated",
            )
        )
    return traces, facts


@pytest.mark.parametrize("mode", ["forget", "purge", "memory"])
def test_lineage_erasure_clears_saved_library_copies_reminders_and_drafts(
    tmp_path, monkeypatch, mode
):
    from test_request_path import RealisticEmbedder
    from vesper.memory import drafts, maintenance, reminders
    from vesper.memory.corpus import library, sources
    from vesper.memory.corpus import store as corpus_store
    from vesper.memory.corpus.indexer import Indexer
    from vesper.memory.corpus.store import CorpusStore
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    traces, facts = prepare(tmp_path)
    root, index = tmp_path / "library", tmp_path / "corpus.sqlite"
    reminder_path, draft_path = tmp_path / "reminders.sqlite", tmp_path / "drafts.sqlite"
    for identity in (ANSWER, UNRELATED):
        folder = root / identity
        folder.mkdir(parents=True)
        (folder / "notes.md").write_text(
            "# Fixture notes\n\nSynthetic report preference.\n", "utf-8"
        )
    monkeypatch.setattr(sources, "program_folders", lambda: [])
    with CorpusStore(index) as corpus:
        corpus.add_source(root.resolve())
        Indexer(corpus, RealisticEmbedder(), EgressGate(Redactor())).run()
        assert corpus.counts()["files"] == 2
    with reminders.ReminderStore(reminder_path) as todo, drafts.DraftStore(draft_path) as mail:
        linked_reminder = todo.add("Derived fixture reminder", None, sensitivity="NORMAL")
        kept_reminder = todo.add("Unrelated reminder", None, sensitivity="NORMAL")
        linked_draft = mail.add(["fixture@example.invalid"], "Fixture", "Derived fixture body")
        kept_draft = mail.add(["fixture@example.invalid"], "Other", "Unrelated body")
    with TraceWriter(traces) as writer:
        writer.submit(
            TraceRecord(
                id="9" * 32,
                parent_id=ANSWER,
                entry_point="cli",
                output_text=json.dumps({"reminder_id": linked_reminder, "draft_id": linked_draft}),
            )
        )
    binned = []
    options = dict(
        facts_path=facts,
        corpus_path=index,
        library_root=root,
        reminders_path=reminder_path,
        drafts_path=draft_path,
        derived=[],
        trash=binned.append,
    )
    if mode == "forget":
        retention.forget(traces, SOURCE, tmp_path / "backups", tmp_path / "runs", [], **options)
    elif mode == "purge":
        retention.purge(
            traces, tmp_path / "backups", tmp_path / "runs", before=150, now=600, **options
        )
    else:
        monkeypatch.setattr(maintenance, "trace_path", lambda: traces)
        monkeypatch.setattr(maintenance, "_trash", binned.append)
        monkeypatch.setattr(library, "library_dir", lambda: root)
        monkeypatch.setattr(corpus_store, "default_path", lambda: index)
        monkeypatch.setattr(reminders, "default_path", lambda: reminder_path)
        monkeypatch.setattr(drafts, "default_path", lambda: draft_path)
        with FactStore(facts) as store:
            maintenance.erase(store, 1)
    assert str(root / ANSWER) in binned and str(root / UNRELATED) not in binned
    with CorpusStore(index) as corpus:
        assert corpus.counts()["files"] == 1
        assert all(ANSWER not in row.path for row in corpus.files())
    with reminders.ReminderStore(reminder_path) as todo, drafts.DraftStore(draft_path) as mail:
        assert todo.get(linked_reminder) is None and mail.get(linked_draft) is None
        assert todo.get(kept_reminder) is not None and mail.get(kept_draft) is not None


@pytest.mark.parametrize("mode", ["forget", "purge"])
def test_recent_dependent_run_and_labelled_copy_are_erased_with_an_old_source(tmp_path, mode):
    traces, facts = prepare(tmp_path)
    folder = tmp_path / "runs" / ("e" * 32)
    folder.mkdir(parents=True)
    artifact = folder / "derived.txt"
    artifact.write_text("Derived fixture preference", "utf-8")
    labels = tmp_path / "side_effects"
    labels.mkdir()
    samples = labels / "samples.json"
    derived_id = "a" * 32
    samples.write_text(
        json.dumps(
            [
                {"trace_id": derived_id, "text": "Derived fixture preference"},
                {"trace_id": UNRELATED, "text": "Unrelated fixture"},
            ]
        ),
        "utf-8",
    )
    with TraceWriter(traces) as writer:
        writer.submit(
            TraceRecord(
                id=derived_id,
                entry_point="cli",
                ts=500,
                output_text=json.dumps({"artifact": str(artifact)}),
                plan_json={"conversation": {"turns": [ANSWER]}},
            )
        )
    binned = []
    if mode == "forget":
        retention.forget(
            traces,
            SOURCE,
            tmp_path / "backups",
            tmp_path / "runs",
            [labels],
            facts_path=facts,
            derived=[],
            trash=binned.append,
        )
    else:
        retention.purge(
            traces,
            tmp_path / "backups",
            tmp_path / "runs",
            before=150,
            now=600,
            private_dirs=[labels],
            facts_path=facts,
            derived=[],
            trash=binned.append,
        )
    assert str(folder) in binned
    text = samples.read_text(encoding="utf-8")
    assert derived_id not in text and "Derived fixture preference" not in text
    assert UNRELATED in text and "Unrelated fixture" in text


@pytest.mark.parametrize("source", [SOURCE, CORRECTION])
def test_forgetting_either_version_reaches_derived_answers_and_the_whole_lineage(tmp_path, source):
    traces, facts = prepare(tmp_path)
    report = retention.forget(
        traces,
        source,
        tmp_path / "backups",
        tmp_path / "runs",
        [],
        facts_path=facts,
        derived=[],
        trash=lambda p: None,
    )
    assert report.rows == 4
    with FactStore(facts) as store, TraceStore(traces) as history:
        assert store.count() == 0
        assert history.get(UNRELATED) is not None
        assert all(history.get(i) is None for i in (SOURCE, CORRECTION, ANSWER, FOLLOWUP))


def test_forgetting_an_answer_does_not_delete_its_source_fact(tmp_path):
    traces, facts = prepare(tmp_path)
    report = retention.forget(
        traces,
        ANSWER,
        tmp_path / "backups",
        tmp_path / "runs",
        [],
        facts_path=facts,
        derived=[],
        trash=lambda p: None,
    )
    assert report.rows == 2
    with FactStore(facts) as store:
        assert store.count() == 2


def test_source_provenance_survives_the_gap_before_the_result_trace_is_written(tmp_path):
    traces, facts = prepare(tmp_path, missing_output=True)
    retention.forget(
        traces,
        SOURCE,
        tmp_path / "backups",
        tmp_path / "runs",
        [],
        facts_path=facts,
        derived=[],
        trash=lambda p: None,
    )
    with FactStore(facts) as store, TraceStore(traces) as history:
        assert store.count() == 0
        assert history.get(ANSWER) is None and history.get(FOLLOWUP) is None
        assert history.get(UNRELATED) is not None


def test_purge_uses_the_same_transitive_memory_lineage(tmp_path):
    traces, facts = prepare(tmp_path)
    report = retention.purge(
        traces,
        tmp_path / "backups",
        tmp_path / "runs",
        before=150,
        now=600,
        facts_path=facts,
        derived=[],
        trash=lambda p: None,
    )
    assert report.rows == 4
    with FactStore(facts) as store:
        assert store.count() == 0


def test_forgetting_reaches_legacy_past_answers_snapshots_and_all_index_tables(tmp_path):
    from test_request_path import RealisticEmbedder
    from vesper.memory.corpus import conversations
    from vesper.memory.corpus.store import CorpusStore
    from vesper.memory.encryption import snapshot
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    traces, facts = prepare(tmp_path)
    index = tmp_path / "conversations.sqlite"
    with CorpusStore(index) as corpus, TraceStore(traces) as history:
        conversations.sync(corpus, history._conn(), RealisticEmbedder(), EgressGate(Redactor()))
        chunk = corpus.conn.execute(
            "SELECT id FROM corpus_chunks WHERE source_path = ?", (f"conversation:{SOURCE}",)
        ).fetchone()[0]
    past = "6" * 32
    with TraceWriter(traces) as writer:
        writer.submit(
            TraceRecord(
                id=past,
                entry_point="cli",
                ts=600,
                raw_text="past fixture",
                route="model",
                outcome="answered",
                output_text="Historical answer",
                plan_json={"past": {"turns": [chunk]}},
            )
        )
    backup = snapshot(traces, tmp_path / "backups", "test")
    retention.forget(
        traces,
        SOURCE,
        tmp_path / "backups",
        tmp_path / "runs",
        [],
        facts_path=facts,
        conversations_path=index,
        derived=[],
        trash=lambda p: None,
    )
    for path in (traces, backup):
        with TraceStore(path) as history:
            assert history.get(past) is None and history.get(SOURCE) is None
            assert history.get(UNRELATED) is not None
    with CorpusStore(index) as corpus:
        paths = [r[0] for r in corpus.conn.execute("SELECT source_path FROM corpus_chunks")]
        assert paths == [f"conversation:{UNRELATED}"]
        assert corpus.conn.execute("SELECT count(*) FROM corpus_vec").fetchone()[0] == 1
        assert corpus.conn.execute("SELECT count(*) FROM corpus_fts").fetchone()[0] == 1


@pytest.mark.parametrize("operation", ["forget", "purge"])
def test_transitive_forget_reaches_journals_of_other_versions(tmp_path, operation):
    from vesper.safety.undo import UndoJournal

    traces, facts = prepare(tmp_path)
    with UndoJournal(tmp_path / "undo") as journal:
        journal.create_file(CORRECTION, tmp_path / "written.txt", lambda f: f.write(b"fixture"))
        if operation == "forget":
            report = retention.forget(
                traces,
                SOURCE,
                tmp_path / "backups",
                tmp_path / "runs",
                [],
                facts_path=facts,
                derived=[],
                trash=lambda p: None,
                journal=journal,
            )
        else:
            report = retention.purge(
                traces,
                tmp_path / "backups",
                tmp_path / "runs",
                before=150,
                now=600,
                facts_path=facts,
                derived=[],
                trash=lambda p: None,
                journal=journal,
            )
        assert report.journal_entries == 1
