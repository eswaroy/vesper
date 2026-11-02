"""One loaded vesper, and the wish list filling from a plain typed request.

`open_session` is what the one-shot command and the shell share: it loads the embedding
model, the registry, the trace store and the undo journal once. The last test is the owner's
scenario end to end: ask for something in PowerShell that no capability does, and find it
noted, so the next thing to build is easy to see.
"""

import json
import shutil
from pathlib import Path

import pytest

from fakes import vault_with_keys
from test_request_path import RealisticEmbedder
from vesper.cli import capabilities as capabilities_cli
from vesper.cli import gaps as gaps_cli
from vesper.cli import secrets as secrets_cli
from vesper.cli.main import main
from vesper.cli.request import EXIT_NOTHING_MATCHED
from vesper.cli.session import SessionError, open_session
from vesper.safety.secrets import VaultError

UNKNOWN_WISH = "book a table at an italian restaurant"


@pytest.fixture
def home(monkeypatch, tmp_path):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    # The registry checks every spec's smoke-test fixture under the vesper home.
    shutil.copytree(Path(__file__).parent / "fixtures", tmp_path / "tests" / "fixtures")
    monkeypatch.setattr(capabilities_cli, "embedder_factory", RealisticEmbedder)
    monkeypatch.setattr(secrets_cli, "vault_factory", vault_with_keys)
    monkeypatch.setattr(gaps_cli, "_embedder", lambda requests: gaps_cli._exact_text_embedding)
    return tmp_path


def test_a_session_carries_everything_a_request_needs(home):
    with open_session("shell") as session:
        assert session.entry_point == "shell"
        assert len(session.registry) >= 18
        assert session.vault is not None
        for part in ("embedder", "executor", "writer", "store", "gate", "journal"):
            assert getattr(session, part) is not None


def test_the_default_entry_point_is_the_typed_command(home):
    with open_session() as session:
        assert session.entry_point == "cli"


def test_an_unavailable_fact_store_keeps_a_content_free_error_for_every_front_door(
    home, monkeypatch
):
    from vesper.cli import session as sessions
    from vesper.memory.sqlite import StoreLockedError

    def locked():
        raise StoreLockedError("fixture detail must not be retained")

    monkeypatch.setattr(sessions, "_open_facts", locked)
    with sessions.open_session("shell") as session:
        assert session.facts is None
        assert session.memory_error == "StoreLockedError"


def test_a_locked_vault_does_not_stop_local_work(home, monkeypatch):
    def locked():
        raise VaultError("no credential store here")

    monkeypatch.setattr(secrets_cli, "vault_factory", locked)
    with open_session("cli") as session:
        assert session.vault is None  # a hosted model is unavailable; local tools still run
        assert session.gate is not None


def test_an_unreadable_store_is_a_sentence_not_a_traceback(home, monkeypatch):
    from vesper.memory import traces
    from vesper.memory.sqlite import StoreLockedError

    def locked(*args, **kwargs):
        raise StoreLockedError("the trace store is encrypted and its key is not here")

    monkeypatch.setattr(traces, "TraceStore", locked)
    with pytest.raises(SessionError, match="encrypted"), open_session("cli"):
        pass


def test_a_session_opening_settles_what_a_stopped_vesper_left(home):
    """W03: a vesper that died mid-change (its process gone) left an operation with no trace
    row; the next session to open reads it back, writes that row, and says what it found."""
    import os

    from vesper.safety.undo import UndoJournal, default_journal_dir

    target = home / "notes.txt"
    with UndoJournal(default_journal_dir(), trash=lambda path: None) as journal:
        op = journal.ledger.begin("t-dead", capability="fs.write_text", version="1.2.0",
                                  params={"path": str(target), "content": "hi"}, planned=1,
                                  journaled=True, entry_point="cli")  # fmt: skip
        journal.create_file("t-dead", target, lambda handle: handle.write(b"hi"))
        journal._db.execute(  # noqa: SLF001 - the process that held it has gone
            "UPDATE operations SET holder = ? WHERE id = ?", (f"{os.getpid()}:1", op)
        )
        journal.ledger.release(op)
    with open_session("cli") as session:
        (found,) = session.recovered
        session.writer.flush()
        row = session.store.get("t-dead")
    assert found.verdict == "complete" and "recorded now" in found.noted
    assert row["outcome"] == "interrupted" and row["raw_text"] is None
    with open_session("cli") as session:
        assert session.recovered == []  # once


def test_a_request_typed_at_the_prompt_that_nothing_does_lands_on_the_wish_list(home, capsys):
    """The scenario: ask in PowerShell, get told it is noted, see it in `vesper gaps`."""
    assert main([UNKNOWN_WISH]) == EXIT_NOTHING_MATCHED
    captured = capsys.readouterr()
    assert "Nothing here does that" in captured.out
    assert "Noted on your wish list" in captured.err and "vesper gaps" in captured.err

    assert main(["gaps", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    (wish,) = report["wishes"]
    assert wish["latest"] == UNKNOWN_WISH
    assert wish["kind"] == "do" and wish["entry_points"] == ["cli"]
    assert wish["suggested"].startswith("TOOL") or wish["suggested"].startswith("ACTION")


def test_a_request_that_worked_is_not_on_the_wish_list(home, capsys):
    assert main(["ModuleNotFoundError: No module named 'pandas'"]) == 0
    capsys.readouterr()
    assert main(["gaps", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["wishes"] == []
