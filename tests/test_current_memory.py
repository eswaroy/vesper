"""W05 current values, scoped precedence, history and lineage on scratch stores."""

import math

import pytest

from vesper.memory import facts


def keep(store, text, **options):
    return store.add(
        text, sensitivity="NORMAL", model="test", vector=(1.0, 0.0), now=100.0, **options
    )


def change(store, number, text, **options):
    return store.correct(
        number, text, sensitivity="NORMAL", model="test", vector=(1.0, 0.0), now=110.0, **options
    )


def test_old_store_migrates_without_inventing_scope_or_origin(tmp_path):
    from sqlite_vec import serialize_float32

    from vesper.memory import sqlite as db

    path = tmp_path / "facts.sqlite"
    conn = db.connect(path)
    conn.execute(
        "CREATE TABLE facts(id INTEGER PRIMARY KEY, text TEXT NOT NULL, "
        "created_at REAL NOT NULL, sensitivity TEXT NOT NULL, model TEXT NOT NULL, "
        "vector BLOB NOT NULL)"
    )
    conn.execute(
        "INSERT INTO facts VALUES(7, ?, 42, 'NORMAL', 'test', ?)",
        ("I prefer detailed reports", serialize_float32([1.0, 0.0])),
    )
    conn.close()
    for _ in range(2):
        with facts.FactStore(path) as store:
            row = store.current(now=100)[0]
            assert (row.id, row.text, row.created_at, row.vector) == (
                7,
                "I prefer detailed reports",
                42,
                (1.0, 0.0),
            )
            assert row.project_id is None and row.source_trace_id is None
            assert row.origin == "legacy_explicit"


def test_global_and_two_projects_coexist_and_rank_only_the_applicable_value(tmp_path):
    with facts.FactStore(tmp_path / "facts.sqlite") as store:
        keep(store, "Detailed reports", fact_key="reports.format")
        keep(store, "Concise reports", fact_key="reports.format", project_id=1)
        keep(store, "Bullet reports", fact_key="reports.format", project_id=2)
        keep(store, "Python on Windows")
        assert [f.text for f in store.current(now=100)] == ["Detailed reports", "Python on Windows"]
        assert [f.text for f in store.current(project_id=1, now=100)] == [
            "Concise reports",
            "Python on Windows",
        ]
        assert [f.text for f, _ in store.relevant((1, 0), "test", project_id=2, now=100)] == [
            "Bullet reports",
            "Python on Windows",
        ]


def test_correction_is_versioned_and_never_revives_an_expired_predecessor(tmp_path):
    with facts.FactStore(tmp_path / "facts.sqlite") as store:
        old = keep(
            store, "Detailed reports", fact_key="reports.format", source_trace_id="request-1"
        )
        new = change(store, old, "Concise reports", expires_at=120, source_trace_id="request-2")
        assert [f.id for f in store.current(now=115)] == [new]
        assert store.current(now=120) == []
        history = store.history(old)
        assert [f.text for f in history] == ["Detailed reports", "Concise reports"]
        assert history[1].replaces == old and history[1].root_id == old
        assert history[0].source_trace_id == "request-1"
        assert history[1].source_trace_id == "request-2"
        with pytest.raises(facts.FactError, match="superseded"):
            change(store, old, "Another value")


def test_a_conflict_never_silently_replaces_a_scoped_value(tmp_path):
    with facts.FactStore(tmp_path / "facts.sqlite") as store:
        keep(store, "Detailed reports", fact_key="reports.format")
        with pytest.raises(facts.FactError, match="conflict"):
            keep(store, "Concise reports", fact_key="reports.format")
        assert store.count() == 1


def test_correction_preserves_local_only_and_sensitivity(tmp_path):
    with facts.FactStore(tmp_path / "facts.sqlite") as store:
        old = store.add(
            "Private project format",
            sensitivity="HIGH",
            model="test",
            vector=(1, 0),
            local_only=True,
            now=100,
        )
        new = change(store, old, "Concise reports")
        row = store.get(new)
        assert row.sensitivity == "HIGH" and row.local_only
        assert "Private project format" not in repr(row)


def test_forgetting_one_version_erases_the_family_and_ids_are_never_reused(tmp_path):
    with facts.FactStore(tmp_path / "facts.sqlite") as store:
        old = keep(store, "Detailed reports")
        new = change(store, old, "Concise reports")
        unrelated = keep(store, "Use Python")
        assert store.remove([new]) == 2
        assert [f.id for f in store.all()] == [unrelated]
        store.remove([unrelated])
        assert keep(store, "Fresh statement") > unrelated


@pytest.mark.parametrize("expiry", [True, math.nan, math.inf, -1, 100])
def test_invalid_or_already_expired_new_values_are_refused(tmp_path, expiry):
    with facts.FactStore(tmp_path / "facts.sqlite") as store:
        with pytest.raises(facts.FactError):
            keep(store, "Concise reports", expires_at=expiry)
        assert store.count() == 0


def test_inferred_candidates_and_unbounded_history_are_not_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(facts, "MAX_FACTS", 2)
    with facts.FactStore(tmp_path / "facts.sqlite") as store:
        with pytest.raises(facts.FactError, match="explicit"):
            keep(store, "An inferred preference", explicit=False)
        first = keep(store, "Detailed reports")
        change(store, first, "Concise reports")
        with pytest.raises(facts.FactError, match="2"):
            keep(store, "Another statement")


def test_expiry_and_scope_change_the_cache_identity_without_a_scheduled_sweep(tmp_path):
    with facts.FactStore(tmp_path / "facts.sqlite") as store:
        keep(store, "Concise reports", expires_at=120)
        before = store.context_identity(now=110)
        assert before != store.context_identity(now=120)
        assert before != store.context_identity(project_id=1, now=110)


def test_project_identity_is_not_reused_after_deletion(tmp_path):
    from vesper.memory.projects import ProjectStore

    with ProjectStore(tmp_path / "projects.sqlite") as store:
        old = store.create("atlas", str(tmp_path))
        store.remove(projects=[old.id])
        new = store.create("boreal", str(tmp_path))
        assert new.id > old.id


def test_existing_project_ids_seed_the_sequence_before_any_deletion(tmp_path):
    from vesper.memory import sqlite as db
    from vesper.memory.projects import ProjectStore

    path = tmp_path / "projects.sqlite"
    with ProjectStore(path):
        pass
    conn = db.connect(path)
    conn.execute("DELETE FROM state")  # an old store had no identity counter
    conn.execute("INSERT INTO projects VALUES(7, 'atlas', 'atlas', 'D:/code/atlas', 42)")
    conn.close()
    with ProjectStore(path) as store:
        store.remove(projects=[7])
        assert store.create("boreal", str(tmp_path)).id > 7


def test_correction_cannot_hide_critical_content_behind_the_old_high_label(tmp_path):
    with facts.FactStore(tmp_path / "facts.sqlite") as store:
        old = store.add("Private format", sensitivity="HIGH", model="test", vector=(1, 0), now=100)
        with pytest.raises(facts.FactError, match="CRITICAL"):
            store.correct(
                old,
                "sensitive fixture",
                sensitivity="CRITICAL",
                model="test",
                vector=(1, 0),
                now=110,
            )
        assert [f.id for f in store.current(now=110)] == [old]


def test_two_connections_cannot_correct_the_same_old_version(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    path = tmp_path / "facts.sqlite"
    with facts.FactStore(path) as store:
        old = keep(store, "Detailed reports")
    barrier = Barrier(2)

    def edit(text):
        with facts.FactStore(path) as store:
            barrier.wait(timeout=5)
            try:
                return change(store, old, text)
            except facts.FactError:
                return None

    with ThreadPoolExecutor(2) as pool:
        edits = list(pool.map(edit, ("Concise reports", "Bullet reports")))
    assert sum(e is not None for e in edits) == 1
    with facts.FactStore(path) as store:
        assert len(store.history(old)) == 2
        assert len(store.current(now=115)) == 1


def test_encrypted_legacy_facts_migrate_and_correct_without_a_plaintext_copy(tmp_path):
    from vesper.memory import sqlite as db

    path = tmp_path / "facts.sqlite"
    key = "ab" * 32  # synthetic test key; never the owner's vault
    conn = db.connect(path, key)
    conn.execute(
        "CREATE TABLE facts (id INTEGER PRIMARY KEY, text TEXT NOT NULL, "
        "created_at REAL NOT NULL, sensitivity TEXT NOT NULL, model TEXT NOT NULL, "
        "vector BLOB NOT NULL)"
    )
    from sqlite_vec import serialize_float32

    conn.execute(
        "INSERT INTO facts VALUES (1, ?, 42, 'HIGH', 'fixture', ?)",
        ("Private fixture statement", serialize_float32([1.0, 0.0])),
    )
    conn.close()
    with facts.FactStore(path, key=key) as store:
        new = store.correct(
            1, "Revised private fixture", sensitivity="NORMAL", model="fixture", vector=(1, 0)
        )
        assert store.get(new).sensitivity == "HIGH"
        assert store.history(new)[0].created_at == 42
    assert db.is_encrypted(path)
    assert b"Private fixture statement" not in path.read_bytes()
    with facts.FactStore(path, key=key) as store:
        assert store.get(new).text == "Revised private fixture"
