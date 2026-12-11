"""Voice notes sent to the bot (the Telegram plan's T6): decoded and heard in memory, every
dispatch asked, a note never the answer to a question. The sound here is a made-up tone."""

import builtins
import io
from types import SimpleNamespace

import numpy as np
import pytest

from test_telegram_channel import OWNER, STRANGER, api, message, start, wait_for  # noqa: F401
from vesper.core import channels, chatchannel, voicenote
from vesper.core.telegramchannel import admit


def ogg(seconds, codec="libopus", container="ogg"):
    """A voice note as Telegram sends one: OGG/Opus, 48 kHz mono."""
    import av

    out = io.BytesIO()
    with av.open(out, "w", format=container) as made:
        stream = made.add_stream(codec, rate=48_000, layout="mono")
        tone = np.sin(np.arange(int(48_000 * seconds)) * 2 * np.pi * 220 / 48_000) * 9000
        frame = av.AudioFrame.from_ndarray(tone.astype(np.int16)[None, :], "s16", "mono")
        frame.sample_rate = 48_000
        for packet in [*stream.encode(frame), *stream.encode(None)]:
            made.mux(packet)
    return out.getvalue()


class Ears:
    """The speech-to-text stand-in: says ``text`` for any sound, and keeps what it was given."""

    def __init__(self, text="what is my battery percentage", confidence=0.9):
        self.text, self.confidence, self.given = text, confidence, []

    def transcribe(self, samples, prompt=True):
        self.given.append(samples)
        return SimpleNamespace(text=self.text, confidence=self.confidence, elapsed_ms=5.0,
                               language="en")  # fmt: skip


def note(n=10, seconds=2, sender=OWNER, **more):
    found = message("", sender=sender, n=n, **more)
    found["message"].pop("text", None)
    found["message"]["voice"] = {"file_id": "v", "duration": seconds, "file_size": 9000}
    return found


# ------------------------------------------------------------------ the sound
def test_a_note_becomes_16_khz_samples():
    samples = voicenote.decode(ogg(2.0))
    assert samples.dtype == np.float32 and abs(len(samples) / 16_000 - 2.0) < 0.05
    assert 0.1 < float(np.abs(samples).max()) <= 1.0


def test_a_note_longer_than_it_says_is_not_heard():
    with pytest.raises(voicenote.NotHeard, match="2 minutes"):
        voicenote.decode(ogg(voicenote.MAX_S + 5))


@pytest.mark.parametrize("data", [b"", b"not sound at all", b"OggS" + b"0" * 400])
def test_what_is_not_a_voice_note_is_refused(data):
    with pytest.raises(voicenote.NotHeard):
        voicenote.decode(data)


def test_another_kind_of_sound_file_is_refused():
    with pytest.raises(voicenote.NotHeard):
        voicenote.decode(ogg(1.0, codec="pcm_s16le", container="wav"))


def test_the_sound_is_never_written(monkeypatch):
    data, real = ogg(1.0), builtins.open
    voicenote.decode(data)  # PyAV and its codecs are loaded now

    def refuse(file, mode="r", *rest, **more):
        assert not set(mode) & set("wax+"), file
        return real(file, mode, *rest, **more)

    monkeypatch.setattr(builtins, "open", refuse)
    monkeypatch.setattr("tempfile.NamedTemporaryFile", lambda *a, **k: pytest.fail("a temp file"))
    words, detail = voicenote.hear(data, Ears("Hey Vesper, what is my battery percentage."))
    assert words == "what is my battery percentage"  # the wake word and Whisper's full stop
    assert detail["voice_note"] is True
    assert all(isinstance(value, int | float) for value in detail.values())  # numbers only


# ------------------------------------------------------------------ who is heard
def test_only_the_owners_own_note_is_taken():
    assert admit(note(), OWNER).voice.file_id == "v"
    assert admit(note(sender=STRANGER), OWNER).why == "stranger"
    assert admit(note(forward_origin={"type": "user"}), OWNER).why == "forwarded"


def listening(api, start, ears, **options):  # noqa: F811
    seen = []

    def handle(session, inbound, channel):
        seen.append(inbound)
        return chatchannel.Reply("done")

    api.files["v"] = ogg(1.0)
    start(handle, ears=lambda: ears, **options)
    return seen


def test_what_was_heard_is_said_first_then_run_as_heard(api, start):  # noqa: F811
    seen = listening(api, start, Ears())
    api.give(note())
    assert wait_for(lambda: len(api.sent) == 2)
    assert api.sent == ['Heard: "what is my battery percentage"', "done"]
    assert seen[0].words == "what is my battery percentage" and seen[0].heard["voice_note"]


def test_a_note_over_two_minutes_is_not_fetched(api, start):  # noqa: F811
    seen = listening(api, start, Ears())
    api.files.clear()
    api.give(note(seconds=121))
    assert wait_for(lambda: api.sent)
    assert "2 minutes" in api.sent[0] and seen == []


def test_nothing_heard_runs_nothing(api, start):  # noqa: F811
    seen = listening(api, start, Ears(""))
    api.give(note())
    assert wait_for(lambda: api.sent)
    assert "hear" in api.sent[0] and seen == []


def test_without_the_speech_model_it_says_how_to_get_it(api, start):  # noqa: F811
    from vesper.core.speech import SpeechModelError

    def missing():
        raise SpeechModelError("not here")

    api.files["v"] = ogg(1.0)
    start(lambda *a: pytest.fail("ran"), ears=missing)
    api.give(note())
    assert wait_for(lambda: api.sent)
    assert "vesper voice setup" in api.sent[0]


def test_private_words_are_not_echoed_but_the_request_runs(api, start):  # noqa: F811
    seen = listening(api, start, Ears("my card is four one one one"))

    def refuse(words):
        if "my card" in words:
            raise ValueError("private")

    api.refuse = refuse
    api.give(note())
    assert wait_for(lambda: len(api.sent) == 2)
    assert api.sent[0] == voicenote.NOT_ECHOED and len(seen) == 1


def test_a_note_never_answers_a_question_and_the_question_stays(api, start):  # noqa: F811
    asked = chatchannel.Question("Make the folder?", "Make the folder? yes or no",
                                 (chatchannel.Choice("Go ahead", "yes"),
                                  chatchannel.Choice("No", "no")))  # fmt: skip
    answers = []

    def handle(session, inbound, channel):
        answers.append(channel.ask(asked))
        return chatchannel.Reply("done")

    api.files["v"] = ogg(1.0)
    start(handle, ears=lambda: Ears("yes"))
    api.give(message("make a folder", n=10))
    assert wait_for(lambda: len(api.sent) == 1)
    api.give(note(n=300))
    assert wait_for(lambda: len(api.sent) == 2)
    assert api.sent[1] == voicenote.ANSWER_FIRST and answers == []
    api.give(message("yes", n=301))
    assert wait_for(lambda: answers == ["yes"])


def test_a_command_said_is_the_command(api, start):  # noqa: F811
    seen = listening(api, start, Ears("Status."))
    api.give(note())
    assert wait_for(lambda: len(api.sent) == 2)
    assert "vesper core is running" in api.sent[1] and seen == []


def test_it_said_after_a_file_is_that_file(api, start):  # noqa: F811
    seen = listening(api, start, Ears("what is in it"))
    api.files["f"] = b"a,b\n1,2\n"
    table = message("", n=10, document={"file_id": "f", "file_name": "train.csv"})
    api.give(table)
    assert wait_for(lambda: len(api.sent) == 1)
    api.give(note(n=11))
    assert wait_for(lambda: len(seen) == 1)
    assert "train.csv" in seen[0].words and seen[0].heard


# ------------------------------------------------------------------ the request
def test_a_heard_message_runs_at_the_heard_entry_point(monkeypatch):
    from test_chat_channel import NORMAL, StandIn, outcome, session

    ran = []
    monkeypatch.setattr("vesper.cli.request.run_in_session",
                        lambda s, text, **options: ran.append(options) or outcome())  # fmt: skip
    monkeypatch.setattr("vesper.cli.session.model_answerer", lambda *a, **k: None)
    channel = StandIn()
    channel.heard_entry_point = "telegram_voice"
    heard = {"voice_note": True}
    chatchannel.handle(session(NORMAL), chatchannel.Inbound("hi", heard=heard), channel)
    chatchannel.handle(session(NORMAL), chatchannel.Inbound("hi"), channel)
    assert [(o["entry_point"], o["heard"]) for o in ran] == [
        ("telegram_voice", heard), ("signal", None)]  # fmt: skip


def test_the_heard_entry_point_is_the_telegram_channels():
    assert "telegram_voice" in channels.BY_NAME["telegram"].entry_points


def test_a_path_heard_is_repeated_without_the_home_folder(api, start):  # noqa: F811
    from pathlib import Path

    listening(api, start, Ears(f"what is in {Path.home() / 'Documents'}"))
    api.give(note())
    assert wait_for(lambda: len(api.sent) == 2)
    assert str(Path.home()) not in api.sent[0] and "Documents" in api.sent[0]
