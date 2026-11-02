"""Explicit memory maintenance is inspectable, traced and erased by the same lineage."""

import json

import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.tools import memory
from vesper.memory.facts import FactStore
from vesper.memory.projects import ProjectStore


@pytest.fixture(autouse=True)
def local(tmp_path, monkeypatch):
    from vesper.memory import maintenance

    monkeypatch.setattr(maintenance, "trace_path", lambda: tmp_path / "history.sqlite")
    monkeypatch.setattr(memory, "_embedder", RealisticEmbedder)


def test_keep_inspect_correct_and_history_use_one_scoped_store(tmp_path, capsys):
    from vesper.cli.main import main
    from vesper.memory import maintenance
    from vesper.memory.traces import TraceStore

    with ProjectStore() as projects:
        project = projects.create("atlas", str(tmp_path))
    assert (
        main(
            [
                "memory",
                "keep",
                "Use concise reports",
                "--key",
                "reports.format",
                "--project",
                "atlas",
                "--local-only",
            ]
        )
        == 0
    )
    with FactStore() as store:
        first = store.current(project_id=project.id)[0]
        assert first.local_only and first.source_trace_id
    assert main(["memory", "inspect", str(first.id)]) == 0
    assert "Use concise reports" in capsys.readouterr().out
    assert main(["memory", "correct", str(first.id), "Use bullet reports", "--yes"]) == 0
    assert main(["memory", "history", str(first.id)]) == 0
    output = capsys.readouterr().out
    assert "Use concise reports" in output and "Use bullet reports" in output
    with FactStore() as store, TraceStore(maintenance.trace_path()) as traces:
        current = store.current(project_id=project.id)[0]
        assert current.replaces == first.id and current.local_only
        source = traces.get(current.source_trace_id)
        assert source is not None and source["raw_text"] is None
        assert "bullet reports" not in json.dumps(source).lower()


def test_scope_and_expiry_errors_change_nothing(capsys):
    from vesper.cli.main import main

    assert main(["memory", "keep", "Use concise reports", "--project", "unknown"]) != 0
    assert main(["memory", "keep", "Use concise reports", "--expires", "not-a-date"]) != 0
    with FactStore() as store:
        assert store.count() == 0


@pytest.mark.parametrize("options", [["--local-only"], ["--expires", "2099-01-01"]])
def test_duplicate_keep_cannot_silently_ignore_a_new_privacy_or_expiry_policy(options, capsys):
    from vesper.cli.main import main

    assert main(["memory", "keep", "A fixture preference"]) == 0
    capsys.readouterr()
    assert main(["memory", "keep", "A fixture preference", *options]) == 1
    assert "correct" in capsys.readouterr().out.lower()
    with FactStore() as store:
        assert store.count() == 1
        fact = store.all()[0]
        assert not fact.local_only and fact.expires_at is None


def test_forgetting_a_version_removes_history_and_its_source_requests(capsys):
    from vesper.cli.main import main
    from vesper.memory import maintenance
    from vesper.memory.traces import TraceStore

    assert main(["memory", "keep", "Use concise reports"]) == 0
    with FactStore() as store:
        first = store.all()[0]
    assert main(["memory", "correct", str(first.id), "Use bullet reports", "--yes"]) == 0
    with FactStore() as store:
        origins = {f.source_trace_id for f in store.history(first.id)}
    assert main(["memory", "forget", str(first.id), "--yes"]) == 0
    with FactStore() as store, TraceStore(maintenance.trace_path()) as traces:
        assert store.count() == 0
        assert all(traces.get(identity) is None for identity in origins)


def test_critical_content_is_never_kept_or_echoed_to_the_cli_trace(capsys):
    from vesper.cli.main import main
    from vesper.memory import maintenance
    from vesper.memory.traces import TraceStore

    secret = "4111 1111 1111 1111"
    assert main(["memory", "keep", f"my card is {secret}"]) != 0
    assert secret not in capsys.readouterr().out
    with FactStore() as store, TraceStore(maintenance.trace_path()) as traces:
        assert store.count() == 0
        assert secret not in json.dumps(
            [list(r) for r in traces._conn().execute("SELECT raw_text, output_text FROM traces")]
        )


def test_a_known_vault_value_is_never_remembered(monkeypatch):
    from fakes import vault_with_keys
    from vesper.capabilities.errors import PreconditionError

    vault = vault_with_keys()
    vault.set("private_fixture", "opaque-fixture-credential-86420")
    monkeypatch.setattr(memory, "vault_factory", lambda: vault, raising=False)
    with pytest.raises(PreconditionError, match="never keeps"):
        memory.remember("my fixture is opaque-fixture-credential-86420")
    with FactStore() as store:
        assert store.count() == 0


def test_project_removal_forgets_its_preferences_but_keeps_global_facts(tmp_path, capsys):
    from vesper.cli.main import main

    with ProjectStore() as projects:
        projects.create("atlas", str(tmp_path))
    main(["memory", "keep", "Use concise reports", "--project", "atlas"])
    main(["memory", "keep", "Use Python"])
    assert main(["projects", "remove", "atlas", "--yes"]) == 0
    with FactStore() as store:
        assert [f.text for f in store.all(history=True)] == ["Use Python"]


@pytest.mark.parametrize("command", ["memory", "project"])
def test_incomplete_saved_result_cleanup_is_reported_without_claiming_success(
    tmp_path, monkeypatch, capsys, command
):
    from vesper.cli.main import main
    from vesper.safety import retention

    with ProjectStore() as projects:
        projects.create("atlas", str(tmp_path))
    main(["memory", "keep", "Use concise fixture reports", "--project", "atlas"])
    capsys.readouterr()
    report = retention.DeletionReport(
        derived={"fixture locked store": -1}, derived_slice_entries=["public-entry-1"]
    )
    monkeypatch.setattr(retention, "forget", lambda *args, **kw: report)
    args = (
        ["memory", "forget", "1", "--yes"]
        if command == "memory"
        else ["projects", "remove", "atlas", "--yes"]
    )
    assert main(args) == 1
    output = capsys.readouterr().out
    assert "fixture locked store" in output and "public-entry-1" in output
    assert "review" in output.lower()
    from vesper.memory import maintenance
    from vesper.memory.traces import TraceStore

    with TraceStore(maintenance.trace_path()) as traces:
        rows = (
            traces._conn()
            .execute(
                "SELECT outcome FROM traces WHERE parent_id IS NOT NULL "
                "AND executed = 'maintenance.memory.forget'"
            )
            .fetchall()
        )
    assert any(row[0] == "needs_input" for row in rows)


def test_rejected_correction_does_not_echo_a_credential_in_confirmation(capsys, monkeypatch):
    from vesper.cli.main import main

    credential = "sk-" + "x" * 48
    prompts = []
    monkeypatch.setattr("builtins.input", lambda prompt: prompts.append(prompt) or "yes")
    assert main(["memory", "correct", "1", credential]) == 1
    assert credential not in "".join(prompts) + capsys.readouterr().out


def test_a_dropped_maintenance_intent_cannot_write_a_fact(monkeypatch, capsys):
    from vesper.cli.main import main
    from vesper.memory.facts import open_if_any
    from vesper.memory.traces import TraceWriter

    monkeypatch.setattr(TraceWriter, "submit", lambda *args, **kw: False)
    assert main(["memory", "keep", "Concise fixture reports"]) == 1
    store = open_if_any()
    if store is not None:
        with store:
            assert store.count() == 0
