"""Retroactive capture (S12): "note what I just said", from the last 90 seconds held in memory.

Every device is a fake: frames are lists, the wake word, the transcriber and the owner's voice
check are scripted. The owner's voice is a square wave at ``LOUD``; another person's at
``OTHER``, so whose audio reached the transcriber can be read from the samples themselves.
"""

import ast
import builtins
import inspect
import io
import os
import pathlib
from dataclasses import dataclass

import numpy as np
import pytest

from test_conversation import WAIT, make, until
from test_voice import LOUD, FakeTranscriber, frame, said, silence, speech_
from vesper.core import capture, voice

OTHER = 9000  # int16 amplitude: someone else's voice
RATE = 16000


def other_(n):
    return [frame(OTHER) for _ in range(n)]


@dataclass
class Verdict:
    accepted: bool
    score: float = 0.9
    threshold: float = 0.5

    def as_detail(self):
        return {"accepted": self.accepted}


def level(samples):
    """The voice's level: its loudest sample (a quiet lead-in says nothing about whose it is)."""
    return float(np.abs(np.asarray(samples)).max()) * 32768 if len(samples) else 0.0


class FakeOwner:
    """The owner's voiceprint: a voice is told by its level (the owner's square wave is
    ``LOUD``, anyone else's ``OTHER``), as a unit vector; the wake check accepts only ``LOUD``."""

    spellings = ()

    def __init__(self):
        self.judged = []

    def wake(self, samples):
        return Verdict(abs(level(samples) - LOUD) < 500)

    def voice_of(self, samples):
        # The real model tells a voice from 0.1 s on: how short is too short is vesper's rule.
        self.judged.append(round(level(samples)))
        return np.array([1.0, 0.0]) if abs(level(samples) - LOUD) < 500 else np.array([0.0, 1.0])


def asking():
    """The request that asked for the note, in the owner's voice (int16)."""
    return np.concatenate(speech_(15))


class NoteTranscriber(FakeTranscriber):
    """Also keeps every sample it was given, to see whose voice reached it."""

    def __init__(self, *heard):
        super().__init__(*heard)
        self.samples = []

    def transcribe(self, audio, *, prompt=True):
        self.samples.append(np.asarray(audio).copy())
        return super().transcribe(audio, prompt=prompt)


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(capture, "is_on", lambda: True)


def recent():
    return capture.Recent(switch=lambda: True)


def conversation(*heard, frames, kept=None, owner=None, **kw):
    """A conversation whose ``seen`` is the loudest sample still held when the microphone's
    blocks ran out, before listening ended (which clears everything anyway)."""
    kept = kept if kept is not None else []
    holder = {}

    def probed():
        yield from frames
        held = holder["chat"].capture
        audio = held.before(held.total)
        holder["chat"].seen.append(int(np.abs(audio).max()) if len(audio) else 0)

    chat, runner, steps, speaker, _ = make(
        None, frames=probed(), owner=owner or FakeOwner(), capture=recent(),
        note=lambda noted: kept.append(noted) or f"noted {len(noted.text.split())} words", **kw
    )  # fmt: skip
    holder["chat"], chat.seen = chat, []
    chat.transcriber = NoteTranscriber(*heard)
    return chat, runner, steps, speaker, kept


# ------------------------------------------------------------------ the words that ask
@pytest.mark.parametrize(
    ("text", "kind"),
    [("note what I just said", "note"), ("Note what I said.", "note"),
     ("please write down what I was saying", "note"), ("save that thought", "note"),
     ("keep that thought", "note"), ("note that down", "note"), ("write that down", "note"),
     ("remember what I just said", "note"), ("jot down what I just said", "note"),
     ("forget what I just said", "forget"), ("clear what you heard", "forget"),
     ("forget what you just heard.", "forget"),
     ("note what I said about the budget in my report", None), ("remember that I like tea", None),
     ("what did I just say", None), ("forget it", None), ("note", None),
     ("write down the steps to install python", None), ("forget that", None)],
)  # fmt: skip
def test_only_whole_utterances_ask(text, kind):
    assert capture.asked(text) == kind


# ------------------------------------------------------------------ the buffer
def test_the_buffer_holds_only_the_last_ninety_seconds():
    held = recent()
    for _ in range(int(120 * 1000 / 80)):
        held.add(frame(LOUD))
    assert held.seconds == pytest.approx(capture.SECONDS, abs=0.1)
    assert len(held.before(held.total)) <= capture.SECONDS * RATE


def test_before_a_mark_leaves_out_what_came_after_it():
    held = recent()
    for block in [*speech_(10), *other_(5)]:
        held.add(block)
    audio = held.before(held.mark_back(5 * voice.FRAME_SAMPLES))
    assert len(audio) == 10 * voice.FRAME_SAMPLES and int(np.abs(audio).max()) == LOUD


def test_a_frame_kept_is_a_copy_never_the_microphones_own_buffer():
    held = recent()
    block = frame(LOUD)
    held.add(block)
    block[:] = 0  # a sound card reuses its buffer
    assert int(np.abs(held.before(held.total)).max()) == LOUD


def test_switched_off_while_listening_the_buffer_empties_and_stops():
    state = {"on": True}
    clock = {"t": 0.0}
    held = capture.Recent(switch=lambda: state["on"], clock=lambda: clock["t"])
    held.add(frame(LOUD))
    state["on"], clock["t"] = False, capture.SWITCH_EVERY_S + 1
    held.add(frame(LOUD))
    assert held.seconds == 0 and held.total == 0


def test_nothing_is_ever_written_to_disk(tmp_path, monkeypatch):
    """The plan's gate: no audio file is ever written. Every way of opening a file for writing
    is watched while the buffer fills and a note is made from it."""
    written = []
    real_open = builtins.open

    def watched(file, mode="r", *args, **kwargs):
        if any(c in str(mode) for c in "wax+"):
            written.append(str(file))
        return real_open(file, mode, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", watched)
    monkeypatch.setattr(io, "open", watched)
    monkeypatch.setattr(pathlib.Path, "write_bytes", lambda *a, **k: written.append("bytes"))
    monkeypatch.setattr(os, "open", lambda *a, **k: written.append("os.open"))
    held = recent()
    for block in [*speech_(25), *silence(10), *other_(20)]:
        held.add(block)
    transcriber = NoteTranscriber(("buy milk", 0.9))
    noted = capture.note(
        held.before(held.total), transcriber, FakeOwner(), speech_from=1000, reference=asking()
    )
    assert noted.text == "buy milk" and written == []


def test_the_module_cannot_write_audio():
    """No sound-file library, no file writing anywhere in the capture module itself."""
    tree = ast.parse(inspect.getsource(capture))
    imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    imported |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not imported & {"wave", "soundfile", "scipy.io.wavfile", "audioop"}
    calls = {n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Attribute)}  # fmt: skip
    assert not calls & {"write_bytes", "tofile", "save", "savez", "write"}


# ------------------------------------------------------------------ whose words are noted
def test_only_the_owners_phrases_are_transcribed():
    audio = np.concatenate([*speech_(25), *silence(10), *other_(25), *silence(10), *speech_(15)])
    transcriber = NoteTranscriber(("buy milk and call the plumber", 0.9))
    owner = FakeOwner()
    noted = capture.note(audio, transcriber, owner, speech_from=1000, reference=asking())
    assert (noted.phrases, noted.owners, noted.others) == (3, 2, 1)
    heard = transcriber.samples[0]
    assert int(np.abs(heard).max() * 32768) <= LOUD + 1  # no sample of the other voice
    assert transcriber.prompts == [False]  # heard as said, not through vesper's vocabulary


def test_a_phrase_too_short_to_tell_is_left_out_and_counted():
    audio = np.concatenate([*speech_(25), *silence(10), *speech_(6)])  # 0.48 s: too short
    transcriber = NoteTranscriber(("buy milk", 0.9))
    noted = capture.note(audio, transcriber, FakeOwner(), speech_from=1000, reference=asking())
    assert (noted.owners, noted.unsure) == (1, 1)


def test_without_the_owners_voice_nothing_is_transcribed():
    audio = np.concatenate([*other_(25), *silence(10), *other_(25)])
    transcriber = NoteTranscriber()
    noted = capture.note(audio, transcriber, FakeOwner(), speech_from=1000, reference=asking())
    assert noted.text == "" and noted.others == 2 and transcriber.samples == []


def test_silence_alone_notes_nothing():
    noted = capture.note(np.concatenate(silence(50)), NoteTranscriber(), FakeOwner(),
                         speech_from=1000, reference=asking())  # fmt: skip
    assert noted.text == "" and noted.phrases == 0


# ------------------------------------------------------------------ in a conversation
def test_note_what_i_just_said_keeps_the_thought_before_the_wake_word(on):
    frames = [*said(*speech_(25)), *said(*other_(25)), *said(*speech_(12))]
    chat, runner, steps, speaker, kept = conversation(
        ("I should buy milk", 0.9), ("they said hello", 0.9),
        ("Vesper, note what I just said", 0.9), ("Vesper, note what I just said", 0.9),
        ("I should buy milk", 0.9), frames=frames,
    )  # fmt: skip
    chat.run()
    assert len(kept) == 1 and kept[0].text == "I should buy milk"
    assert (kept[0].owners, kept[0].others) == (1, 1)  # the wake phrase itself is not in it
    noted = chat.transcriber.samples[-1]
    assert int(np.abs(noted).max() * 32768) <= LOUD + 1
    assert len(noted) < 3.5 * RATE  # the thought, never the request that asked for it
    assert steps.ran == [] and "noted 4 words" in speaker.said  # never a task
    assert chat.seen == [0]  # what was noted is not kept for a second time


def test_after_yes_the_wake_word_is_left_out_too(on):
    frames = [*said(*speech_(25)), *said(*speech_(4)),
              *said(*speech_(12))]  # fmt: skip
    chat, runner, steps, speaker, kept = conversation(
        ("I should buy milk", 0.9), ("Vesper.", 0.9), ("note what I just said", 0.9),
        ("I should buy milk", 0.9), frames=frames,
    )  # fmt: skip
    chat.run()
    assert len(kept) == 1 and kept[0].owners == 1


def test_going_to_sleep_clears_the_buffer(on):
    frames = [*said(*speech_(4)), *said(*speech_(20))]
    chat, runner, steps, speaker, kept = conversation(
        ("Vesper.", 0.9), ("go to sleep", 0.9), frames=frames,
    )  # fmt: skip
    chat.run()
    assert not chat.awake and chat.seen == [0]  # nothing said before sleep is held


def test_forget_what_i_just_said_clears_it_and_notes_nothing(on):
    frames = [*said(*speech_(25)), *said(*speech_(12))]
    chat, runner, steps, speaker, kept = conversation(
        ("my pin is one two three", 0.9), ("Vesper, forget what I just said", 0.9),
        ("Vesper, forget what I just said", 0.9), frames=frames,
    )  # fmt: skip
    chat.run()
    assert kept == [] and chat.seen == [0] and steps.ran == []
    assert any("cleared" in line.lower() for line in speaker.said)


def test_switched_off_it_says_so_and_runs_nothing():
    chat, runner, steps, speaker, _ = make(
        None, ("Vesper, note what I just said", 0.9), ("Vesper, note what I just said", 0.9),
        frames=said(*speech_(12)),
    )  # fmt: skip
    chat.run()
    assert runner.wait_idle(WAIT) and steps.ran == []
    assert any("vesper voice capture on" in line for line in speaker.said)


def test_what_vesper_says_is_never_in_the_buffer():
    chat, *_ = conversation(frames=[])
    chat.frames._muted = lambda: True  # vesper is speaking
    chat.frames._frames = iter(speech_(10))
    assert list(chat.frames) == []
    assert chat.capture.seconds == 0


def test_a_task_still_runs_while_capture_is_on(on):
    chat, runner, steps, speaker, kept = conversation(
        ("Vesper, open notepad", 0.9), ("Vesper, open Notepad", 0.9),
        frames=said(*speech_(8)),
    )  # fmt: skip
    chat.run()
    assert until(lambda: steps.ran == [(1, "open Notepad")]) and kept == []


# ------------------------------------------------------------------ the switch
def test_off_until_switched_on(tmp_path, monkeypatch):
    monkeypatch.setattr(voice, "settings_path", lambda: tmp_path / "settings.json")
    assert capture.is_on() is False


def test_switching_on_needs_the_owners_voiceprint_with_the_check_on(tmp_path, monkeypatch):
    monkeypatch.setattr(voice, "settings_path", lambda: tmp_path / "settings.json")
    monkeypatch.setattr(capture, "_voiceprint", lambda: None)
    with pytest.raises(capture.CaptureRefused, match="vesper voice enroll"):
        capture.set_on(True)
    monkeypatch.setattr(capture, "_voiceprint", lambda: type("V", (), {"wake_check": False})())
    with pytest.raises(capture.CaptureRefused, match="vesper voice owner on"):
        capture.set_on(True)
    monkeypatch.setattr(capture, "_voiceprint", lambda: type("V", (), {"wake_check": True})())
    capture.set_on(True)
    assert capture.is_on() is True
    capture.set_on(False)
    assert capture.is_on() is False


def test_a_front_door_holds_a_buffer_only_when_on_and_the_owner_is_checked(monkeypatch):
    monkeypatch.setattr(capture, "is_on", lambda: True)
    assert capture.for_front_door(None) is None  # no voiceprint check: nothing held
    assert isinstance(capture.for_front_door(FakeOwner()), capture.Recent)
    monkeypatch.setattr(capture, "is_on", lambda: False)
    assert capture.for_front_door(FakeOwner()) is None


# ------------------------------------------------------------------ kept, traced, forgotten
def test_a_note_goes_to_the_inbox_with_a_content_free_row(tmp_path, monkeypatch):
    from vesper.memory import inbox

    monkeypatch.setattr(inbox, "default_path", lambda: tmp_path / "inbox.sqlite")
    monkeypatch.setattr(inbox, "store_key", lambda: None)
    rows = []
    writer = type("W", (), {"submit": lambda self, record: rows.append(record)})()
    noted = capture.Noted("call the plumber about card 4111 1111 1111 1111", 30.0, 3, 2, 1, 0,
                          4.0, 900.0)  # fmt: skip
    said_back = capture.keep(noted, writer=writer, entry_point="voice")
    assert "inbox" in said_back and "another voice" in said_back
    (record,) = rows
    assert record.executed == "maintenance.voice_note"
    assert "plumber" not in record.raw_text and "plumber" not in str(record.params_json)
    with inbox.InboxStore(tmp_path / "inbox.sqlite") as store:
        (item,) = store.all()
    assert item.kind == "note" and item.trace_id == record.id and item.device == "voice"
    assert "4111 1111 1111 1111" not in item.words and "plumber" in item.words  # masked
    assert item.sensitivity == "CRITICAL"


def test_nothing_in_the_owners_voice_keeps_nothing_and_still_traces(tmp_path, monkeypatch):
    from vesper.memory import inbox

    monkeypatch.setattr(inbox, "default_path", lambda: tmp_path / "inbox.sqlite")
    monkeypatch.setattr(inbox, "store_key", lambda: None)
    rows = []
    writer = type("W", (), {"submit": lambda self, record: rows.append(record)})()
    said_back = capture.keep(capture.Noted("", 30.0, 2, 0, 2, 0, 0.0, 10.0), writer=writer)
    assert "nothing" in said_back.lower() and rows[0].params_json["kept"] is False
    assert not (tmp_path / "inbox.sqlite").exists()


def test_forget_reaches_a_note_by_its_row(tmp_path, monkeypatch):
    from vesper.memory import inbox
    from vesper.safety import derived

    monkeypatch.setattr(inbox, "default_path", lambda: tmp_path / "inbox.sqlite")
    monkeypatch.setattr(inbox, "store_key", lambda: None)
    rows = []
    writer = type("W", (), {"submit": lambda self, record: rows.append(record)})()
    capture.keep(capture.Noted("buy milk", 10.0, 1, 1, 0, 0, 1.0, 5.0), writer=writer)
    store = next(s for s in derived.stores() if "voice" in s.name and s.by_ids is not None)
    assert store.by_ids(store.path(), [rows[0].id], None, None) == 1
    with inbox.InboxStore(tmp_path / "inbox.sqlite") as kept:
        assert kept.all() == []


# ------------------------------------------------------------------ on the page
def test_the_page_says_what_is_held_and_the_command_never_a_switch(monkeypatch):
    from vesper.api.menu import settings_rows
    from vesper.core import speaker_id

    def row():
        found = {r["name"]: r for r in settings_rows()}["Noting what you just said"]
        return found["state"], found["on"], found["command"]

    assert row() == ("off: nothing you say is held", False, "vesper voice capture on")
    monkeypatch.setattr(capture, "is_on", lambda: True)
    monkeypatch.setattr(speaker_id, "load", lambda **_: None)
    assert row()[1:] == (False, "vesper voice owner on")  # on, but nothing can be held
    monkeypatch.setattr(speaker_id, "load", lambda **_: type("V", (), {"wake_check": True})())
    state, on, command = row()
    assert on and "your voice only" in state and command == "vesper voice capture off"


def test_a_request_in_another_voice_notes_nothing():
    """Someone else saying "note what I just said" never gets their own words kept as the
    owner's: the request itself must pass the owner check."""
    audio = np.concatenate([*other_(25), *silence(10), *speech_(25)])
    transcriber = NoteTranscriber()
    noted = capture.note(audio, transcriber, FakeOwner(), speech_from=1000,
                         reference=np.concatenate(other_(15)))  # fmt: skip
    assert noted.refused and noted.text == "" and transcriber.samples == []
    rows = []
    writer = type("W", (), {"submit": lambda self, record: rows.append(record)})()
    assert "didn't sound like your voice" in capture.keep(noted, writer=writer)
    assert rows[0].params_json["refused"] is True and rows[0].params_json["kept"] is False


def test_a_request_too_short_to_tell_notes_nothing():
    audio = np.concatenate([*speech_(25)])
    noted = capture.note(audio, NoteTranscriber(), FakeOwner(), speech_from=1000,
                         reference=np.concatenate(speech_(5)))  # fmt: skip
    assert noted.refused and noted.text == ""


def test_the_asking_phrase_is_what_comes_after_the_mark():
    held = recent()
    for block in [*other_(10), *speech_(5)]:
        held.add(block)
    mark = held.mark_back(5 * voice.FRAME_SAMPLES)
    assert int(np.abs(held.after(mark)).max()) == LOUD and len(held.after(mark)) == 5 * 1280
    assert int(np.abs(held.before(mark)).max()) == OTHER


def test_when_listening_ends_nothing_is_held(on):
    chat, *_ = conversation(("the weather is nice", 0.9), frames=said(*speech_(20)))
    chat.run()  # the microphone's blocks end: vesper stops listening
    assert chat.capture.seconds == 0


def test_a_note_that_cannot_be_kept_is_said_and_listening_goes_on(on):
    def broken(noted):
        raise OSError("the inbox could not be opened")

    frames = [*said(*speech_(25)), *said(*speech_(12)), *said(*speech_(10))]
    chat, runner, steps, speaker, _ = conversation(
        ("I should buy milk", 0.9), ("Vesper, note what I just said", 0.9),
        ("Vesper, note what I just said", 0.9), ("I should buy milk", 0.9),
        ("open notepad", 0.9), frames=frames,
    )  # fmt: skip
    chat.note = broken
    chat.run()
    assert any("couldn't keep that note (OSError)" in line for line in speaker.said)
    assert until(lambda: steps.ran == [(1, "open notepad")])  # it kept listening
