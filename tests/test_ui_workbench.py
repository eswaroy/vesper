"""The page as the plan's mockups drew it (2026-11-15, documents/ui-next-level-plan.md): the
backend each part stands on. Per-file reading states (api/reading.py), the box's draft kept in
memory over a reload, the approval card's title and rows (api/present.gate_view), an answer's
coverage rows on the Evidence level, a passage's version and neighbours, recent conversations
and one read back (api/history.py), and the Builds, Automation and Accounts spaces.

Synthetic files in scratch folders, scratch stores; nothing reaches a provider or a service."""

import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from vesper.api.events import EventHub
from vesper.api.server import App, Keys


@pytest.fixture(autouse=True)
def scratch_home(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("VESPER_HOME", str(home))
    return home


def _pdf(path: Path, pages: list[str]) -> Path:
    import pymupdf

    document = pymupdf.open()
    for text in pages:
        page = document.new_page()
        if text:
            page.insert_text((72, 72), text)
    document.save(path)
    document.close()
    return path


# ------------------------------------------------------------------ reading an attached file
def test_a_pdf_is_read_page_by_page_and_a_scanned_page_is_said(tmp_path):
    from vesper.api.reading import assess

    seen = []
    whole = _pdf(tmp_path / "lease.pdf", ["Pets need consent.", "A deposit is due."])
    assert assess(whole, "document", progress=lambda page, of: seen.append((page, of))) == {
        "state": "read", "pages": 2, "detail": "2 pages, text on every page"
    }  # fmt: skip
    assert seen[0] == (1, 2) and seen[-1] == (2, 2)
    partly = assess(_pdf(tmp_path / "scan.pdf", ["Typed page.", ""]), "document")
    assert partly["state"] == "partial" and "page 2" in partly["detail"]
    blank = assess(_pdf(tmp_path / "blank.pdf", ["", ""]), "document")
    assert blank["state"] == "unreadable" and "OCR" in blank["detail"]


def test_documents_text_images_and_data_each_say_what_they_hold(tmp_path):
    from vesper.api.reading import assess

    notes = tmp_path / "notes.md"
    notes.write_text("# A\n\nOne.\n\n## B\n\nTwo.\n", encoding="utf-8")
    assert assess(notes, "document") == {"state": "read", "detail": "7 lines, every one read"}
    image = tmp_path / "x.png"
    image.write_bytes(b"\x89PNG" + b"0" * 2000)
    assert assess(image, "image")["state"] == "kept"
    data = tmp_path / "rows.csv"
    data.write_text("a,b\n1,2\n", encoding="utf-8")
    assert assess(data, "data")["state"] == "kept"


def test_the_page_is_told_each_state_and_a_reload_finds_the_latest(tmp_path):
    from vesper.api.reading import Readings

    told = []
    readings = Readings(told.append)
    readings.start("b1", "lease.pdf", _pdf(tmp_path / "lease.pdf", ["One."]), "document").join(5)
    assert [e["state"] for e in told][0] == "reading" and told[-1]["state"] == "read"
    assert all(e["type"] == "attach_state" and e["name"] == "lease.pdf" for e in told)
    assert readings.state("b1", "lease.pdf")["detail"] == "1 page, text on every page"
    readings.forget("b1")
    assert readings.state("b1", "lease.pdf") is None


# ------------------------------------------------------------------ the draft, over a reload
def test_a_draft_survives_a_reload_in_memory_and_is_gone_once_sent(tmp_path):
    def run(session, text, **options):
        return SimpleNamespace(trace_id="0" * 32, status="answered", reply="ok",
                               route=SimpleNamespace(reason="a rule"), resolution=None)  # fmt: skip

    app = App(hub=EventHub(), keys=Keys(), runner=None, cwd=tmp_path, static={}, run=run)
    assert app.keep_draft({"words": "summarise the lease", "names": []}, phone=False) == (
        200, {"kept": True})  # fmt: skip
    assert app.draft(phone=False)[1]["words"] == "summarise the lease"
    assert app.draft(phone=True)[1]["words"] == ""  # each screen its own
    assert app.keep_draft({"words": "x" * 100_001}, phone=False)[0] == 400
    assert app.keep_draft({"words": "", "names": []}, phone=False)[1] == {"kept": False}
    app.keep_draft({"words": "summarise the lease"}, phone=False)
    app.drafts.pop("laptop")  # what submit does once the request is taken
    assert app.draft(phone=False)[1] == {"words": "", "batch": "", "files": []}


def test_submitting_a_typed_request_drops_that_screens_draft(tmp_path):
    class Runner:
        def submit_call(self, function, *, sink=None):
            pass

    app = App(hub=EventHub(), keys=Keys(), runner=Runner(), cwd=tmp_path, static={})
    app.keep_draft({"words": "hello there"}, phone=False)
    app.keep_draft({"words": "from the phone"}, phone=True)
    app.submit({"text": "hello there"}, entry_point="ui")
    assert "laptop" not in app.drafts and app.drafts["phone"]["words"] == "from the phone"


# ------------------------------------------------------------------ the approval card
def test_the_approval_card_asks_one_plain_question_from_the_gates_own_lists():
    from vesper.api.present import approval_rows, approval_title

    def gate(**fields):
        base = {"capability": "docx.create_from_markdown", "writes": (), "acts": (), "opens": (),
                "sends": (), "always": False, "reversible": True,
                "undo": "vesper undo sends it to the Recycle Bin"}  # fmt: skip
        return SimpleNamespace(**(base | fields))

    from vesper.api.present import approval

    # The workbench board's card: "Save one new Word file?", "Save the file", "Don't save"
    made = gate(writes=("create file D:/Home/lease-notes.docx (1200 bytes)",))
    assert approval(made) == ("Save one new Word file?", "Save the file", "Don't save")
    rows = approval_rows(made)
    assert rows[0] == ["Operation", "docx.create_from_markdown"]
    assert ["Writes", "D:/Home/lease-notes.docx (new; never over a file)"] in rows
    assert ["Sends", "Nothing leaves this laptop"] in rows and rows[-1][0] == "Undo"
    assert approval_title(gate(writes=("change D:/notes.md: add a line",))) == "Change notes.md?"
    assert approval_title(gate(writes=("create D:/Home/notes.docx",))) == (
        "Make this change to your files?")  # fmt: skip
    assert approval(gate(sends=("the words to api.groq.com",))) == (
        "Send this off this machine?", "Send it", "Don't send")  # fmt: skip
    assert approval(gate(capability="gmail.send", sends=("mail",))) == (
        "Send the email?", "Send it", "Don't send")  # fmt: skip
    assert approval_title(gate(writes=("make folder D:/a", "make folder D:/b"))) == (
        "Make 2 new folders?")  # fmt: skip
    assert approval_title(gate()) == "Run docx.create_from_markdown?"


# ------------------------------------------------------------------ evidence: coverage, passages
def test_a_file_answer_says_what_was_read_given_checked_and_not(tmp_path):
    from vesper.api.present import GROUNDED_NOT_CHECKED, coverage

    notes = tmp_path / "notes.md"
    notes.write_text("# Notes\n\n## Scaling\n\nDivided by 8.\n\n## Heads\n\nEight heads.\n",
                     encoding="utf-8")  # fmt: skip
    outcome = SimpleNamespace(
        resolution=SimpleNamespace(capability=SimpleNamespace(id="file.ask")),
        extraction=SimpleNamespace(params={"document": str(notes), "question": "scaling?"}),
    )
    rows = dict(coverage(outcome))
    assert rows["Read"].startswith("notes.md: all 2 passages")
    assert rows["Given to the model"].startswith("the whole file")
    assert rows["Not checked"] == GROUNDED_NOT_CHECKED
    assert coverage(SimpleNamespace()) == []  # nothing to say: nothing said


def test_a_passage_read_back_says_its_version_and_what_stands_around_it(tmp_path):
    from vesper.api.views import passage

    notes = tmp_path / "notes.md"
    notes.write_text("# Notes\n\n## A\n\nFirst.\n\n## B\n\nSecond.\n\n## C\n\nThird.\n",
                     encoding="utf-8")  # fmt: skip
    row = {"matched_capability": "file.ask", "ts": time.time() + 5, "decision_detail": {},
           "params_json": {"document": str(notes), "question": "summarise"}}  # fmt: skip
    middle = passage(row, 2, corpus=None)
    assert middle["text"] == "Second." and middle["version"].startswith("The copy read at")
    assert middle["around"] == "before it: Notes > A; after it: Notes > C"


# ------------------------------------------------------------------ conversations
def test_recent_conversations_are_grouped_as_the_memory_groups_them(tmp_path):
    from resume_rows import answered, resume, write
    from vesper.api import history
    from vesper.memory import sqlite as db

    now = time.time()
    path = tmp_path / "traces.sqlite"
    first = answered("what is a b-tree", "A tree.", ts=now - 3 * 86400)
    second = answered("and a heap?", "Priority.", ts=now - 3 * 86400 + 60)
    other = answered("my blood results", "Local.", ts=now - 86400, sensitivity="HIGH")
    from vesper.memory.traces import TraceRecord

    review = TraceRecord(
        entry_point="ui",
        raw_text="memory review: accept line 1",
        executed="profile.review",
        outcome="executed",
        ts=now - 86400 + 60,
    )
    write(path, first, second, other, review, resume(second.id, ts=now - 30))
    conn = db.connect(path, read_only=True)
    try:
        listed = history.conversations(conn)
        assert [c["title"] for c in listed] == ["my blood results", "what is a b-tree"]
        assert listed[1]["last"] == second.id and listed[1]["turns"] == 2
        assert listed[0]["turns"] == 1  # vesper's own command is never a turn
        for found in listed:  # every conversation listed reads back
            assert history.conversation(conn, found["last"])["turns"]
        assert history.conversations(conn, phone=True)[0]["title"] == "a private conversation"
        read = history.conversation(conn, second.id)
        assert [t["words"] for t in read["turns"]] == ["what is a b-tree", "and a heap?"]
        assert read["turns"][1]["answer"] == "Priority."
        with pytest.raises(LookupError):
            history.conversation(conn, "f" * 32)
        with pytest.raises(ValueError):
            history.conversation(conn, "'; drop table traces; --")
    finally:
        conn.close()


# ------------------------------------------------------------------ the spaces
def test_builds_automation_and_accounts_read_their_own_stores_and_make_none(
    scratch_home, monkeypatch
):
    from fakes import vault_with_keys
    from vesper.api import spaces
    from vesper.capabilities.registry import Registry

    assert spaces.builds() == {"builds": [], "proposals": []}
    assert spaces.automation() == {"routines": [], "groups": [], "proposals": []}
    made = (
        list((scratch_home / "data").rglob("*.sqlite")) if (scratch_home / "data").exists() else []
    )
    assert made == []  # nothing made by looking
    with monkeypatch.context() as real:
        real.delenv("VESPER_HOME")  # the registry checks its fixtures in the repository
        registry = Registry.load()
    found = spaces.accounts(registry, vault_factory=lambda: vault_with_keys("groq_api_key"))
    assert found["connectors"]
    assert all({"name", "connected", "verdict"} <= set(c) for c in found["connectors"])


def test_builds_show_state_spend_and_waiting_proposals(scratch_home):
    from vesper.api import spaces
    from vesper.memory.builds import BuildStore

    with BuildStore() as store:
        number = store.add("a csv cleaner", locks={}, budget={"usd": 2.0})
        store.propose("a markdown linter", source="wish list")
    found = spaces.builds()
    (build,) = found["builds"]
    assert build["number"] == number and build["title"] == "a csv cleaner"
    assert build["state"] == "DEVELOP" and build["budget_usd"] == 2.0
    assert [p["goal"] for p in found["proposals"]] == ["a markdown linter"]


def test_routines_waiting_for_approval_say_the_typed_command(scratch_home):
    from vesper.api import spaces
    from vesper.memory.routines import RoutineStore

    with RoutineStore() as store:
        store.add("morning tabs", [{"kind": "open", "target": "https://example.org"}])
    (routine,) = spaces.automation()["routines"]
    assert routine["approved"] is False and routine["command"] == "vesper routines approve 1"
