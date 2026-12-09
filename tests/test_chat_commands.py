"""The words that are commands in a chat, and what the buttons under a result do
(core/chatcommands.py, the Telegram plan's T2): undo asks first, and an explanation or a receipt
with something private in it stays on the laptop."""

from types import SimpleNamespace

import pytest

from vesper.core import chatcommands, telegramchannel
from vesper.memory.traces import TraceRecord, TraceStore, TraceWriter
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate
from vesper.safety.undo import UndoJournal

POLICY = telegramchannel.Policy()


@pytest.mark.parametrize(("words", "name"), [
    ("undo", "undo"), ("/undo", "undo"), ("  Undo ", "undo"), ("/undo@my_bot", "undo"),
    ("/why", "why"), ("lock", "lock"), ("/help", "help"),
    # "why" alone is a follow-up to the answer just given.
    ("why", None), ("why?", None),
    ("undo that", None), ("undo the last commit", None), ("stop the timer", None),
    ("/unknown", None), ("", None), ("new folder", None), ("status?", None),
])  # fmt: skip
def test_a_command_is_the_whole_message(words, name):
    assert chatcommands.parse(words) == name


@pytest.fixture
def session(tmp_path):
    with (
        TraceWriter(tmp_path / "t.sqlite", redactor=Redactor()) as writer,
        TraceStore(writer.db_path) as store,
        UndoJournal(tmp_path / "undo", trash=lambda path: None) as journal,
    ):
        yield SimpleNamespace(writer=writer, store=store, journal=journal,
                              gate=EgressGate(Redactor()))  # fmt: skip


def made(session, where, capability="fs.make_folder", **columns):
    """A request that made the folder ``where``."""
    record = TraceRecord(entry_point="telegram", raw_text="make it", executed=capability,
                         matched_capability=capability, outcome="executed",
                         **{"sensitivity": "NORMAL", **columns})  # fmt: skip
    session.writer.submit(record)
    session.writer.flush()
    session.journal.make_dir(record.id, where)
    return record.id


def asks(answer, seen):
    def ask(question):
        seen.append(question)
        return answer

    return ask


def test_undo_asks_first_and_takes_the_folder_back(session, tmp_path):
    trace, seen = made(session, tmp_path / "taxes"), []
    reply = chatcommands.undo(session, trace, asks("yes", seen), POLICY)
    assert not (tmp_path / "taxes").exists() and "Undone" in reply.words
    assert "taxes" in seen[0].words and seen[0].capabilities == ("fs.make_folder",)
    session.writer.flush()
    row = session.store.latest_request("telegram")
    assert (row["executed"], row["outcome"]) == ("vesper.undo", "undone")


@pytest.mark.parametrize("answer", ["no", None, "what?"])
def test_anything_but_a_yes_undoes_nothing(session, tmp_path, answer):
    trace = made(session, tmp_path / "taxes")
    reply = chatcommands.undo(session, trace, asks(answer, []), POLICY)
    assert (tmp_path / "taxes").exists() and reply.words == "Nothing was changed."


def test_undone_already_there_is_nothing_to_ask(session, tmp_path):
    trace, seen = made(session, tmp_path / "taxes"), []
    chatcommands.undo(session, trace, asks("yes", seen), POLICY)
    reply = chatcommands.undo(session, trace, asks("yes", seen), POLICY)
    assert len(seen) == 1 and "Nothing left to undo" in reply.words


def test_undoing_something_private_is_asked_for_on_the_laptop(session, tmp_path):
    trace, seen = made(session, tmp_path / "clinic", sensitivity="HIGH"), []
    reply = chatcommands.undo(session, trace, asks("yes", seen), POLICY)
    assert seen == [] and (tmp_path / "clinic").exists()
    assert "clinic" not in reply.words and "laptop" in reply.words


def test_the_undo_list_names_the_newest_first_and_never_a_private_one(session, tmp_path):
    first = made(session, tmp_path / "taxes")
    made(session, tmp_path / "from-mail", capability="reminders.from_mail")
    last = made(session, tmp_path / "photos")
    reply = chatcommands.undo_list(session, POLICY)
    assert [offer.answer for offer in reply.offers] == [f"undo:{last}", f"undo:{first}"]
    assert "photos" in reply.offers[0].label and "from-mail" not in str(reply)
    assert "1 private" in reply.words


def test_nothing_to_undo_is_said(session):
    assert chatcommands.undo_list(session, POLICY).words == "There is nothing to undo."


def test_why_says_the_decision_in_a_few_lines(session):
    record = TraceRecord(
        entry_point="telegram", raw_text="make it", executed="fs.make_folder@1.1.0",
        matched_capability="fs.make_folder", outcome="executed", sensitivity="NORMAL",
        latency_ms_total=622, decision_detail={"reason": "exact trigger for fs.make_folder"},
        side_effect_detail={"gate": {"required": True, "answer": "approved"}},
    )  # fmt: skip
    session.writer.submit(record)
    words = chatcommands.why(session, record.id, POLICY).words
    for part in ("fs.make_folder", "exact trigger", "approved", "622 ms"):
        assert part in words
    assert len(words.splitlines()) <= 8 and "make it" not in words


def test_why_and_receipt_without_an_id_are_about_the_newest_request_here(session, tmp_path):
    made(session, tmp_path / "taxes")
    assert "fs.make_folder" in chatcommands.why(session, "", POLICY).words
    words = chatcommands.receipt(session, "", POLICY).words
    assert "RECEIPT" in words and "taxes" in words


def test_nothing_asked_yet_is_said(session):
    assert "Nothing" in chatcommands.why(session, "", POLICY).words


@pytest.mark.parametrize("columns", [
    {"sensitivity": "HIGH"},
    {"executed": "gmail.search"},
    # Declined: the reply was vesper's own sentence, but a receipt would show what was asked.
    {"executed": None, "matched_capability": "gmail.send", "outcome": "declined"},
    {"raw_text": "write to someone.private@example.com"},
])  # fmt: skip
def test_a_receipt_with_a_private_part_stays_on_the_laptop(session, columns):
    base = {"entry_point": "telegram", "raw_text": "Asha Clinic", "executed": "fs.make_folder",
            "outcome": "executed", "sensitivity": "NORMAL"}  # fmt: skip
    record = TraceRecord(**base | columns)
    session.writer.submit(record)
    reply = chatcommands.receipt(session, record.id, POLICY)
    assert reply.withheld and "Asha" not in reply.words and "example.com" not in reply.words


def test_the_briefing_stays_when_a_part_of_it_is_kept_off(session, monkeypatch):
    from vesper.core import alarms

    monkeypatch.setattr(alarms, "give_briefing", lambda writer, entry_point: "Standup at 9.")
    assert chatcommands.briefing(session, POLICY).words == "Standup at 9."
    telegramchannel.save(share_off=["calendar"])
    reply = chatcommands.briefing(session, POLICY)
    assert reply.withheld and "Standup" not in reply.words


def test_mode_offers_each_mode_in_words_the_rules_read(session, monkeypatch):
    from vesper.core import modes

    for name in modes.modes():
        assert modes.switch_asked(f"switch to {name} mode") == name
    reply = chatcommands.mode(session, POLICY)
    assert all(offer.answer.startswith("say:") for offer in reply.offers)


def test_every_command_has_a_line_in_help_and_the_menu():
    assert set(chatcommands.COMMANDS) >= {"help", "status", "stop", "undo", "why", "receipt",
                                          "new", "briefing", "mode", "lock"}  # fmt: skip
    for name in chatcommands.COMMANDS:
        assert f"/{name}" in chatcommands.HELP
