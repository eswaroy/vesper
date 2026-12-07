"""Signal's Note to Self and every channel's admission (2026-11-22; core/signalchannel.py,
core/channels.py, cli/signalnote.py). The client is the stand-in in tests/fixtures/signal, a real
process speaking JSON-RPC over stdio as signal-cli does; no network, no account, no Java."""

import json
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from vesper.core import channels, signalchannel
from vesper.core.signalchannel import PREFIX, SignalChannel, admit
from vesper.safety.confirm import (
    APPROVED,
    NOT_FROM_THE_PHONE,
    SIGNAL,
    settle,
    surface_for,
)
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate

OWN = "+15550000001"
OTHER = "+15550000002"
FAKE = Path(__file__).parent / "fixtures" / "signal" / "fake_signal_cli.py"


def note(text, *, source=OWN, destination=OWN, **sent):
    """A copy of a message the account sent, as signal-cli reports it to a linked device."""
    return {"source": source, "sourceNumber": source, "sourceDevice": 1, "timestamp": 1,
            "syncMessage": {"sentMessage": {"destination": destination,
                                            "destinationNumber": destination, "timestamp": 1,
                                            "message": text, **sent}}}  # fmt: skip


def message(text, *, source=OTHER, **data):
    return {"source": source, "sourceNumber": source, "timestamp": 1,
            "dataMessage": {"timestamp": 1, "message": text, **data}}  # fmt: skip


# ------------------------------------------------------------------ who is read
def test_only_the_owners_own_note_to_self_is_read():
    assert admit(note("is CI passing on eswaroy/vesper"), OWN) == (
        "is CI passing on eswaroy/vesper", "")  # fmt: skip


@pytest.mark.parametrize(("envelope", "why"), [
    (message("hi, run my reminders"), "stranger"),  # someone else writing to the owner
    (message("hi all", groupInfo={"groupId": "x"}), "group"),
    (note("hello", source=OTHER), "stranger"),  # a sync claiming to be from someone else
    (note("", attachments=[{"id": "a"}]), "attachment"),
    (note("x" * (signalchannel.MAX_CHARS + 1)), "too_long"),
])  # fmt: skip
def test_anyone_else_is_never_read_and_is_counted(envelope, why):
    assert admit(envelope, OWN) == ("", why)


@pytest.mark.parametrize("envelope", [
    note("see you at 6", destination=OTHER),  # the owner's own chat with someone else
    note("dinner?", groupInfo={"groupId": "x"}),  # the owner's own group message
    note(PREFIX + "CI is green."),  # vesper's own reply, seen again
    message(PREFIX + "CI is green.", source=OWN),  # the same, delivered as a message to itself
    {"source": OTHER, "receiptMessage": {"isDelivery": True}},
    {"source": OTHER, "typingMessage": {"action": "STARTED"}},
    "not an envelope",
])  # fmt: skip
def test_the_owners_other_chats_and_vespers_own_words_are_ignored_and_never_counted(envelope):
    assert admit(envelope, OWN) == ("", "")


def test_a_number_must_be_whole_with_its_country_code():
    assert signalchannel.checked_number("+1 555 000-0001") == OWN
    for bad in ("5550000001", "+0123456789", "+1555", "call me"):
        with pytest.raises(ValueError):
            signalchannel.checked_number(bad)


# ------------------------------------------------------------------ the channel, end to end
class Fake:
    """The stand-in signal-cli: notes go in through its inbox folder, its calls come out."""

    def __init__(self, folder):
        self.inbox, self.sent = folder / "inbox", folder / "sent.jsonl"
        self.inbox.mkdir()
        self.count = 0
        self.argv = [sys.executable, "-I", str(FAKE), str(self.inbox), str(self.sent)]

    def write(self, envelope):
        self.count += 1
        temporary = self.inbox / f"{self.count:04d}.tmp"
        temporary.write_text(json.dumps(envelope), encoding="utf-8")
        temporary.replace(self.inbox / f"{self.count:04d}.json")

    def calls(self):
        if not self.sent.exists():
            return []
        return [json.loads(line) for line in self.sent.read_text(encoding="utf-8").splitlines()]

    def replies(self):
        return [c["params"]["message"] for c in self.calls() if c["method"] == "send"]


def wait_for(condition, seconds=10.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.02)
    return False


RUNNER = SimpleNamespace(call=lambda function, timeout=0: function(None))


@pytest.fixture
def fake(tmp_path):
    return Fake(tmp_path)


def channel_with(fake, handle, **options):
    return SignalChannel(RUNNER, OWN, argv=fake.argv, handle=handle, always_on=True,
                         **options).start()  # fmt: skip


def test_a_note_is_run_and_answered_in_note_to_self(fake):
    heard = []
    channel = channel_with(fake, lambda session, text, ch: heard.append(text) or "CI is green.")
    try:
        fake.write(note("is CI passing on eswaroy/vesper"))
        assert wait_for(lambda: fake.replies())
        assert heard == ["is CI passing on eswaroy/vesper"]
        (call,) = [c for c in fake.calls() if c["method"] == "send"]
        assert call["params"] == {"noteToSelf": True, "notifySelf": True,
                                  "message": PREFIX + "CI is green."}  # fmt: skip
    finally:
        channel.stop()


def test_a_stranger_is_never_run_never_answered_and_counted(fake):
    heard = []
    channel = channel_with(fake, lambda session, text, ch: heard.append(text) or "x")
    try:
        fake.write(message("run my reminders"))
        fake.write(note("see you at 6", destination=OTHER))
        fake.write(note("what is my battery"))  # the owner's own, after them
        assert wait_for(lambda: heard == ["what is my battery"])
        # the reply is sent on the reader's thread after the request is heard: wait for it too
        # (asserting at once failed under a loaded machine, 2026-12-03)
        assert wait_for(lambda: len(fake.replies()) == 1)
        assert heard == ["what is my battery"] and len(fake.replies()) == 1
        assert channels.counts().get("signal") == {"stranger": 1}
    finally:
        channel.stop()


def test_a_question_is_a_note_and_the_next_note_answers_it(fake):
    answers = []

    def handle(session, text, ch):
        answers.append(ch.ask("Make the folder Reports in Documents? Reply yes or no."))
        return "Made it." if answers[-1] == "yes" else "Nothing done."

    channel = channel_with(fake, handle)
    try:
        fake.write(note("make a folder called Reports in my documents"))
        assert wait_for(lambda: len(fake.replies()) == 1)
        assert fake.replies()[0].endswith("Reply yes or no.")
        fake.write(note("yes"))
        assert wait_for(lambda: len(fake.replies()) == 2)
        assert answers == ["yes"] and fake.replies()[1] == PREFIX + "Made it."
    finally:
        channel.stop()


def test_a_question_nobody_answers_is_a_no(fake):
    answers = []
    channel = channel_with(fake, lambda s, t, ch: answers.append(ch.ask("Go ahead?")) or "",
                           question_s=0.3)  # fmt: skip
    try:
        fake.write(note("make a folder called Reports in my documents"))
        assert wait_for(lambda: answers == [None])
        assert wait_for(lambda: fake.replies()[-1] == PREFIX + "No answer, so nothing was done.")
    finally:
        channel.stop()


def test_an_older_signal_cli_still_gets_the_reply_without_ringing(fake):
    (fake.inbox / "OLD").write_text("", encoding="utf-8")
    channel = channel_with(fake, lambda s, t, ch: "CI is green.")
    try:
        fake.write(note("is CI passing on eswaroy/vesper"))
        assert wait_for(lambda: any("notifySelf" not in c["params"] for c in fake.calls()))
        last = fake.calls()[-1]["params"]
        assert last == {"noteToSelf": True, "message": PREFIX + "CI is green."}
        assert channel.notify_self is False
    finally:
        channel.stop()


def test_too_many_notes_at_once_are_not_read(fake, monkeypatch):
    monkeypatch.setattr(signalchannel, "RATE", (2, 600.0))
    heard = []
    channel = channel_with(fake, lambda s, text, ch: heard.append(text) or "")
    try:
        for n in range(4):
            fake.write(note(f"what is my battery {n}"))
        assert wait_for(lambda: channels.counts().get("signal", {}).get("rate") == 2)
        assert heard == ["what is my battery 0", "what is my battery 1"]
        assert sum("the next ones are not read" in r for r in fake.replies()) == 1
    finally:
        channel.stop()


def test_switched_off_signal_cli_stops_within_seconds_and_starts_when_on_again(fake):
    signalchannel.save(number=OWN, on=True)
    channel = SignalChannel(RUNNER, OWN, argv=fake.argv, handle=lambda s, t, ch: "").start()
    try:
        assert channel.rpc is not None and channel.rpc.alive
        signalchannel.save(on=False)
        assert wait_for(lambda: channel.rpc is None, 5)
        assert channel.status()["running"] is False
        signalchannel.save(on=True)
        assert wait_for(lambda: channel.rpc is not None and channel.rpc.alive, 5)
    finally:
        channel.stop()


def test_signal_cli_ending_by_itself_is_started_again(fake):
    channel = channel_with(fake, lambda s, t, ch: "", restart_s=(0.1, 0.2))
    try:
        channel.rpc.process.kill()
        assert wait_for(lambda: channel.counts["restarts"] >= 1 and channel.rpc.alive, 10)
    finally:
        channel.stop()


# ------------------------------------------------------------------ what may be sent back
GATE = EgressGate(Redactor())


@pytest.mark.parametrize(("row", "reply", "why"), [
    ({"sensitivity": "HIGH"}, "You have two appointments.", "a private matter"),
    ({"sensitivity": "NORMAL", "plan_json": json.dumps({"corpus": {"cited": []}})},
     "The decision was X.", "your own files"),
    ({"sensitivity": "NORMAL", "plan_json": {"past": {"found": 2}}}, "You asked.", "past"),
    ({"sensitivity": "NORMAL", "decision_detail": json.dumps({"facts": {"surfaced": [3]}})},
     "Your sister is Asha.", "remember"),
    ({"sensitivity": "NORMAL"}, "Write to someone@example.com today.", "something private"),
    (None, "Card 4111 1111 1111 1111 expires soon.", "something private"),
])  # fmt: skip
def test_a_private_reply_stays_on_the_laptop(row, reply, why):
    assert why in signalchannel.private(row, reply, GATE)


def test_a_plain_reply_may_be_sent():
    row = {"sensitivity": "NORMAL", "plan_json": "{}", "decision_detail": "{}"}
    assert signalchannel.private(row, "CI is passing on eswaroy/vesper.", GATE) == ""


def test_a_withheld_answer_says_where_it_is(fake, monkeypatch):
    class Session:
        gate = GATE
        writer = SimpleNamespace(flush=lambda: None)
        store = SimpleNamespace(get=lambda trace: {"sensitivity": "HIGH"})

    outcome = SimpleNamespace(status="answered", trace_id="abcdef1234", answer=None, reply="ok",
                              execution=None)  # fmt: skip
    monkeypatch.setattr("vesper.cli.request.run_in_session", lambda *a, **k: outcome)
    monkeypatch.setattr("vesper.cli.session.model_answerer", lambda *a, **k: None)
    channel = SimpleNamespace(counts={"withheld": 0, "answered": 0})
    said = signalchannel.handle_note(Session(), "how is my health", channel)
    assert said.startswith("The answer stays on the laptop: it was about a private matter")
    assert "vesper trace abcdef12" in said and channel.counts["withheld"] == 1


def test_a_long_answer_is_cut_and_says_where_the_rest_is():
    completion = SimpleNamespace(text="word " * 600)
    outcome = SimpleNamespace(status="answered", trace_id="abcdef1234", reply=None,
                              answer=SimpleNamespace(cascade=SimpleNamespace(
                                  completion=completion)))  # fmt: skip
    text = signalchannel.reply_text(outcome)
    assert len(text) < signalchannel.REPLY_CHARS + 60 and text.endswith("vesper trace abcdef12)")


# ------------------------------------------------------------------ the gate, from Signal
def gate(always):
    return SimpleNamespace(required=True, always=always, capability="fs.make_folder",
                           reasons=["it makes a folder in your files"], acts=(), opens=(),
                           reversible=True)  # fmt: skip


def test_signal_confirms_what_asks_first_never_what_always_asks():
    assert surface_for("signal") is SIGNAL
    assert settle(gate(False), pre_approved=False, ask=lambda g: True,
                  entry_point="signal") == (True, APPROVED)  # fmt: skip
    asked = []
    assert settle(gate(True), pre_approved=False, ask=lambda g: asked.append(g) or True,
                  entry_point="signal") == (False, NOT_FROM_THE_PHONE)  # fmt: skip
    assert asked == []  # never even asked


def test_the_note_confirm_reads_a_yes_and_never_confirms_always():
    sent = []
    channel = SimpleNamespace(ask=lambda q: sent.append(q) or "yes please")
    assert signalchannel.NoteConfirm(channel)(gate(False)) is True
    assert "Reply yes to go ahead, or no." in sent[0]
    assert signalchannel.NoteConfirm(SimpleNamespace(ask=lambda q: "no"))(gate(False)) is False
    assert signalchannel.NoteConfirm(SimpleNamespace(ask=lambda q: None))(gate(False)) is False
    assert signalchannel.NoteConfirm(channel)(gate(True)) is None


def test_the_note_chooser_takes_a_number():
    def match(cid):
        return SimpleNamespace(spec=SimpleNamespace(id=cid, intent=SimpleNamespace(
            description=f"does {cid}")))  # fmt: skip

    shortlist = [match("a.b"), match("c.d"), match("e.f")]
    asked = []
    chooser = signalchannel.NoteChooser(SimpleNamespace(ask=lambda q: asked.append(q) or "2"))
    assert chooser.choose("x", shortlist).spec.id == "c.d"
    assert "1. does a.b; 2. does c.d; 3. does e.f" in asked[0]
    assert signalchannel.NoteChooser(SimpleNamespace(ask=lambda q: None)).choose(
        "x", shortlist) is None  # fmt: skip


# ------------------------------------------------------------------ set up, switched, started
def test_nothing_runs_until_installed_linked_and_switched_on(monkeypatch):
    core = SimpleNamespace(runner=RUNNER)
    assert signalchannel.state().startswith("not set up")  # tests have no signal-cli
    assert signalchannel.start_service(core) is None
    monkeypatch.setattr(signalchannel, "installed", lambda: "")
    assert signalchannel.state().startswith("not linked")
    assert signalchannel.start_service(core) is None
    signalchannel.save(number=OWN)
    assert signalchannel.state() == "off" and not signalchannel.is_on()
    signalchannel.save(on=True)
    assert signalchannel.state() == "on" and signalchannel.is_on()


def test_a_settings_file_vesper_did_not_write_is_not_trusted():
    signalchannel.folder().mkdir(parents=True)
    (signalchannel.folder() / "settings.json").write_text(
        json.dumps({"number": "anyone", "on": True}), encoding="utf-8")  # fmt: skip
    assert "number" not in signalchannel.settings() and not signalchannel.is_on()


def test_the_core_runs_the_signal_channel_as_a_service():
    from vesper.cli import core

    assert "signal" in [name for name, _ in core.SERVICES]


def test_linking_and_switching_on_are_typed_at_a_terminal(monkeypatch):
    from vesper.cli import signalnote

    monkeypatch.setattr("sys.stdin", SimpleNamespace(isatty=lambda: False))
    assert signalnote._link(SimpleNamespace()) == signalnote.EXIT_FAILED
    assert signalnote._on(SimpleNamespace()) == signalnote.EXIT_FAILED
    assert not signalchannel.is_on()


def test_linking_reads_the_code_and_the_number_and_keeps_neither_address():
    from vesper.cli import signalnote

    lines = [b"sgnl://linkdevice?uuid=abc&pub_key=def\n", b"Associated with: +15550000001\n"]
    process = SimpleNamespace(stdout=iter(lines), wait=lambda timeout: 0, kill=lambda: None)
    shown = []
    assert signalnote.link_from(process, show=shown.append) == OWN
    assert shown == ["sgnl://linkdevice?uuid=abc&pub_key=def"]
    process = SimpleNamespace(stdout=iter([b"Link request timed out\n"]), wait=lambda t: 0,
                              kill=lambda: None)  # fmt: skip
    assert signalnote.link_from(process, show=shown.append) == ""


def test_the_number_is_never_shown_whole():
    from vesper.cli import signalnote

    assert signalnote.masked("+919876543210") == "+91••••••3210"


# ------------------------------------------------------------------ every channel
T = 1_790_000_000.0  # 2026-09-21


def test_refusals_are_counted_by_kind_only_and_written_at_most_every_ten_seconds():
    channels.refused("signal", "stranger", now=T)
    channels.refused("signal", "stranger", now=T + 1)  # kept in memory, not yet written
    channels.refused("phone", "unpaired", now=T + 2)
    channels.refused("signal", "a made-up reason", now=T + 3)  # never kept
    channels.refused("nowhere", "stranger", now=T + 3)
    written = json.loads(channels.path().read_text(encoding="utf-8"))
    assert sum(r.get("stranger", 0) for d in written.values() for r in d.values()) == 1
    assert channels.counts(now=T + 3, days=2) == {"signal": {"stranger": 2},
                                                       "phone": {"unpaired": 1}}  # fmt: skip
    channels.flush(now=T + 4)
    channels._pending.clear()
    assert channels.counts(now=T + 4, days=2) == {"signal": {"stranger": 2},
                                                       "phone": {"unpaired": 1}}  # fmt: skip
    assert "+1555" not in channels.path().read_text(encoding="utf-8")


def test_counts_older_than_a_month_are_dropped():
    old = time.time() - 40 * 86400
    channels.refused("signal", "stranger", now=old)
    channels.refused("signal", "group", now=time.time())
    channels.flush()
    kept = json.loads(channels.path().read_text(encoding="utf-8"))
    assert time.strftime("%Y-%m-%d", time.localtime(old)) not in kept


def test_every_channel_says_who_it_lets_in_and_its_switch(monkeypatch):
    monkeypatch.setattr("vesper.core.browserbridge.registered", lambda *a, **k: [])
    found = {item["name"]: item for item in channels.described()}
    assert set(found) == {"page", "phone", "signal", "telegram", "mcp", "browser", "voice"}
    assert found["signal"]["state"].startswith("not set up")
    assert "only your own Note to Self" in found["signal"]["admits"]
    assert found["phone"]["switch"] == "vesper remote on|off"
    assert all(item["admits"] and item["switch"] for item in found.values())


def test_one_unreadable_channel_never_hides_the_others(monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("no registry")

    monkeypatch.setattr("vesper.core.browserbridge.registered", broken)
    found = {item["name"]: item["state"] for item in channels.described()}
    assert found["browser"] == "could not be read" and found["page"]


def test_every_entry_point_a_channel_names_is_a_known_one():
    from vesper.core.enums import FIXED_ENTRY_POINTS

    for channel in channels.CHANNELS:
        assert set(channel.entry_points) <= FIXED_ENTRY_POINTS


def test_the_channels_command_prints_every_channel(monkeypatch, capsys):
    from vesper.cli import signalnote

    monkeypatch.setattr("vesper.core.browserbridge.registered", lambda *a, **k: [])
    channels.refused("signal", "stranger")
    assert signalnote._channels(SimpleNamespace(days=7)) == 0
    out = capsys.readouterr().out
    assert "Signal, Note to Self" in out and "1 a message from someone who is not you" in out
    assert "pairing and linking are done on the laptop" in out


def test_a_thread_safe_count(monkeypatch):
    monkeypatch.setattr(channels, "WRITE_EVERY_S", 1e9)

    def knock():
        for _ in range(200):
            channels.refused("signal", "rate")

    threads = [threading.Thread(target=knock) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert channels.counts()["signal"]["rate"] == 800
