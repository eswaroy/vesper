"""Owner-entered contact maintenance is traced without storing the contact text in receipts."""

import json

import pytest

from vesper.cli.main import main
from vesper.memory import sqlite as db
from vesper.memory.contacts import ContactStore


def test_contact_add_and_remove_write_content_free_durable_receipts(tmp_path, monkeypatch, capsys):
    from vesper.cli import contacts as command

    trace = tmp_path / "traces.sqlite"
    monkeypatch.setattr(command, "trace_path", lambda: trace)
    assert main(["contacts", "add", "Rahul", "rahul@example.com", "--alias", "research lead"]) == 0
    with ContactStore() as contacts:
        assert contacts.resolve("research lead") == "rahul@example.com"
    with db.connect(trace, read_only=True) as conn:
        rows = conn.execute("SELECT * FROM traces ORDER BY ts").fetchall()
        assert len(rows) == 2 and rows[-1]["outcome"] == "executed"
        assert "rahul@example.com" not in json.dumps([dict(r) for r in rows])
        assert rows[-1]["sensitivity"] == "HIGH"
    assert main(["contacts", "remove", "1", "--yes"]) == 0
    with ContactStore() as contacts:
        assert contacts.all() == []
    capsys.readouterr()


def test_contact_add_refuses_mutation_when_intent_cannot_be_traced(monkeypatch):
    from vesper.memory.traces import TraceWriter

    monkeypatch.setattr(TraceWriter, "durable", lambda self, *a, **kw: False)
    assert main(["contacts", "add", "Rahul", "rahul@example.com"]) == 1
    with ContactStore() as contacts:
        assert contacts.all() == []


@pytest.mark.parametrize(
    ("action", "expected"),
    [
        ("find", "find contact Rahul"),
        ("google", "search google contacts for Rahul"),
    ],
)
def test_contact_lookup_cli_uses_the_registered_request_command(monkeypatch, action, expected):
    from vesper.cli import request

    received = []

    def dispatch(args):
        received.append(" ".join(args.text))
        return 0

    monkeypatch.setattr(request, "cmd_request", dispatch)
    assert main(["contacts", action, "Rahul"]) == 0
    assert received == [expected]
