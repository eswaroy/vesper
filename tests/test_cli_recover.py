"""``vesper recover`` (W03): what an interrupted vesper left, listed, checked and settled."""

import os

from test_cli_session import home  # noqa: F401 - the scratch vesper home fixture
from vesper.cli.main import main
from vesper.memory.traces import TraceStore, default_db_path
from vesper.safety.undo import UndoJournal, default_journal_dir


def left_part_made(home):  # noqa: F811 - the fixture's value, passed in
    """An organise that made one folder of its two changes, then its process died."""
    folder = home / "Downloads"
    folder.mkdir()
    with UndoJournal(default_journal_dir(), trash=lambda path: None) as journal:
        op = journal.ledger.begin("t-dead", capability="fs.organise", version="1.0.0",
                                  params={"folder": str(folder)}, planned=2, journaled=True,
                                  entry_point="cli")  # fmt: skip
        journal.make_dir("t-dead", folder / "PDF")
        journal._db.execute(  # noqa: SLF001 - the process that held it has gone
            "UPDATE operations SET holder = ? WHERE id = ?", (f"{os.getpid()}:1", op)
        )
        journal.ledger.release(op)
    return op


def test_check_then_the_list_then_settling_it(home, capsys):  # noqa: F811
    op = left_part_made(home)
    assert main(["recover"]) == 0
    assert "1 interrupted operation(s) not read back yet" in capsys.readouterr().out
    assert main(["recover", "check"]) == 0
    assert "was interrupted part way: 1 of its 2 changes were made" in capsys.readouterr().out
    assert main(["recover"]) == 0
    listed = capsys.readouterr().out
    assert f"{op}. fs.organise (trace t-dead)" in listed
    assert "made      mkdir" in listed and str(home / "Downloads" / "PDF") in listed
    assert f"vesper recover settle {op}" in listed and "not read back yet" not in listed
    assert main(["recover", "settle", str(op)]) == 0
    assert f"Settled: operation {op} (fs.organise)" in capsys.readouterr().out
    assert main(["recover", "settle", str(op)]) == 2  # nothing waits any more
    assert main(["recover"]) == 0
    assert "Nothing is waiting for you" in capsys.readouterr().out
    with TraceStore(default_db_path()) as store:
        stopped = store.get("t-dead")
        settled = store.latest_request("cli")
    assert stopped["outcome"] == "interrupted" and stopped["raw_text"] is None
    assert settled["executed"] == "recover.settle"
    assert settled["decision_detail"]["recovery"] == {
        "settled": op, "earlier": "t-dead", "capability": "fs.organise"}  # fmt: skip


def test_a_check_with_nothing_left_says_so(home, capsys):  # noqa: F811
    assert main(["recover", "check"]) == 0
    assert "Nothing was left mid-way." in capsys.readouterr().out
