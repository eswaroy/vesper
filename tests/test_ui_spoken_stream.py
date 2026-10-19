"""The page's spoken replies while the answer streams (2026-10-16, feature 2): sentences are said
aloud as they arrive and never shown twice; the page still gets every piece."""

import queue
from types import SimpleNamespace

from vesper.api.access import Keys
from vesper.api.events import EventHub
from vesper.api.server import App
from vesper.api.voice import PageSpeaker


class Voice:
    made: list["Voice"] = []

    def __init__(self):
        self.said = []
        Voice.made.append(self)

    def say(self, text):
        self.said.append(text)

    def close(self):
        pass


def test_speak_is_aloud_only_and_never_shown_again():
    """The words are never shown twice; the page only hears, without them, when vesper starts
    and stops speaking (the orb's gold, 2026-10-19: decision 15)."""
    published = []
    speaker = PageSpeaker(published.append, speaker_factory=Voice)
    speaker.speak("Not aloud: the switch is off.")
    assert published == [] and not any(v.said for v in Voice.made if v.said)
    speaker.aloud = True
    speaker.speak("A streamed sentence.")
    voice = Voice.made[-1]
    bracket = [{"type": "speaking", "on": True}, {"type": "speaking", "on": False}]
    assert published == bracket and voice.said == ["A streamed sentence."]
    speaker.say("On it.")
    assert published[2:] == [{"type": "said", "text": "On it."}, *bracket]
    assert voice.said[-1] == "On it."


def test_a_heard_requests_answer_reaches_the_page_and_the_voice_piece_by_piece(
        monkeypatch, tmp_path):  # fmt: skip
    import vesper.cli.session as session_cli

    monkeypatch.setattr(session_cli, "model_answerer",
                        lambda session, on_text: SimpleNamespace(on_text=on_text))  # fmt: skip

    def run(session, text, *, answerer, **options):
        answerer.on_text("It is noon. ")
        answerer.on_text("Bye.")
        return SimpleNamespace(trace_id="0123456789abcdef", status="answered",
                               reply="It is noon. Bye.", route=SimpleNamespace(reason="a rule"),
                               resolution=None)  # fmt: skip

    hub = EventHub()
    events = hub.subscribe()
    app = App(hub=hub, keys=Keys(), runner=None, cwd=tmp_path, static={}, run=run)
    spoken = []
    app.run_one(SimpleNamespace(vault=None), "r1", "what time is it", {}, "ui_voice",
                "what time is it", on_text=spoken.append)  # fmt: skip
    assert spoken == ["It is noon. ", "Bye."]
    shown = []
    while True:
        try:
            event = events.get_nowait()
        except queue.Empty:
            break
        if event["type"] == "text":
            shown.append(event["piece"])
    assert shown == ["It is noon. ", "Bye."]
