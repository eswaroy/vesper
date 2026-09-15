"""`vesper import claude`: counts only on screen, content never shown."""

import pytest

from bootstrap_fixtures import PRIVATE_MARKERS, SECRET, write_export
from fakes import FakeEmbedder, InMemoryBackend
from vesper.cli import importer as import_cli
from vesper.cli import secrets as secrets_cli
from vesper.cli.main import main
from vesper.memory.traces import TraceStore
from vesper.safety.secrets import SecretsVault


@pytest.fixture
def setup(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("VESPER_HOME", str(home))
    vault = SecretsVault(InMemoryBackend())
    vault.set("custom_token", SECRET)
    monkeypatch.setattr(secrets_cli, "vault_factory", lambda: vault)
    monkeypatch.setattr(import_cli, "embedder_factory", FakeEmbedder)
    export_dir = write_export(tmp_path / "export")
    return home, export_dir


def db(home):
    return home / "data" / "traces.sqlite"


def test_import_then_embed(setup, capsys):
    home, export_dir = setup
    assert main(["import", "claude", "--path", str(export_dir)]) == 0
    out = capsys.readouterr()
    assert "Questions found:    7" in out.out
    assert "Imported now:       7  (+2 tool-call rows)" in out.out
    assert "Embedded:           7" in out.out
    with TraceStore(db(home)) as store:
        assert store.pending_embedding_count() == 0


def test_output_never_shows_message_content(setup, capsys):
    _, export_dir = setup
    main(["import", "claude", "--path", str(export_dir)])
    out = capsys.readouterr()
    shown = out.out + out.err
    for fragment in ("convert report.pdf", "Here is your file", "4111", SECRET, *PRIVATE_MARKERS):
        assert fragment not in shown


def test_second_run_imports_nothing_new(setup, capsys):
    _, export_dir = setup
    main(["import", "claude", "--path", str(export_dir)])
    capsys.readouterr()
    assert main(["import", "claude", "--path", str(export_dir)]) == 0
    out = capsys.readouterr().out
    assert "Imported now:       0" in out and "Already present:    7" in out


def test_dry_run_creates_nothing(setup, capsys):
    home, export_dir = setup
    assert main(["import", "claude", "--path", str(export_dir), "--dry-run"]) == 0
    assert "Dry run - nothing written" in capsys.readouterr().out
    assert not db(home).exists()


def test_no_embed_skips_embedding(setup, capsys):
    home, export_dir = setup
    assert main(["import", "claude", "--path", str(export_dir), "--no-embed"]) == 0
    assert "Embedded" not in capsys.readouterr().out
    with TraceStore(db(home)) as store:
        assert store.pending_embedding_count() == 7


def test_missing_export_fails_clearly(setup, tmp_path, capsys):
    assert main(["import", "claude", "--path", str(tmp_path / "nowhere")]) == 1
    assert "no conversations*.json" in capsys.readouterr().err
