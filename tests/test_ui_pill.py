"""The page's corner pill (cli/pill.py): what it says, the questions it shows, the request it
follows, and how ``vesper ui`` starts it. No Tk window is made here: the window is checked live
(handover 4.10)."""

import ast
import queue
from pathlib import Path

import pytest

from vesper.api.events import EventHub
from vesper.cli import pill as pill_module
from vesper.cli import ui as ui_cli
from vesper.cli.indicator import COLOURS
from vesper.cli.pill import (
    OPEN_PAGE,
    RESULT_S,
    Followed,
    PillModel,
    question_summary,
    question_view,
)

GATE = {
    "capability": "fs.make_folder",
    "headline": "fs.make_folder asks first, because:",
    "reasons": ["it writes to your files"],
    "rows": [["in", "C:/work"], ["writes", "Projects"], ["undo", "vesper undo"], ["cost", "1 ms"]],
    "always": False,
}


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


# ------------------------------------------------------------------ what the pill says
def test_idle_then_working_then_done_then_idle_again():
    clock = Clock()
    model = PillModel(clock)
    assert model.view() == (COLOURS["sleeping"], "vesper  ·  Ready: click to type")
    assert model.feed({"type": "request", "rid": "r1", "text": "make a folder called X"})
    colour, words = model.view()
    assert colour == COLOURS["working"] and words.endswith("Working: make a folder called X")
    assert model.feed({"type": "result", "rid": "r1", "kind": "done", "headline": "Made X."})
    assert model.view() == (COLOURS["sleeping"], "vesper  ·  Made X.")
    clock.now += RESULT_S + 0.1
    assert model.view()[1] == "vesper  ·  Ready: click to type"


def test_a_question_is_most_urgent_and_names_the_plan():
    model = PillModel(Clock())
    model.feed({"type": "voice", "state": "listening"})
    model.feed({"type": "request", "rid": "r1", "text": "make a folder"})
    model.feed({"type": "question", "id": "q1", "kind": "confirm", "rid": "r1", "gate": GATE})
    colour, words = model.view()
    assert colour == COLOURS["confirming"]
    assert words == "vesper  ·  Confirm fs.make_folder: writes Projects"
    model.feed({"type": "question", "id": "q2", "kind": "undo", "plan": "x"})
    assert model.view()[1].endswith("(+1)")
    model.feed({"type": "question_closed", "id": "q1"})
    model.feed({"type": "question_closed", "id": "q2"})
    assert model.view()[1].startswith("vesper  ·  Working: ")  # then the request again
    model.feed({"type": "result", "rid": "r1", "kind": "done", "headline": "ok"})
    model.feed({"type": "result", "rid": "r1"})  # a result twice is harmless
    assert model.running == {}


def test_listening_and_a_failure_are_said():
    clock = Clock()
    model = PillModel(clock)
    model.feed({"type": "voice", "state": "loading"})
    assert "Starting the microphone" in model.view()[1]
    model.feed({"type": "voice", "state": "listening"})
    assert model.view() == (COLOURS["listening"], "vesper  ·  Listening")
    model.feed({"type": "voice", "state": "off"})
    model.feed({"type": "result", "rid": "r", "kind": "failed", "headline": "x did not work"})
    assert model.view() == (COLOURS["paused"], "vesper  ·  x did not work")


def test_events_it_does_not_show_change_nothing():
    model = PillModel(Clock())
    for event in ({"type": "ping"}, {"type": "console", "rid": "r", "text": "x"},
                  {"type": "text", "rid": "r", "piece": "x"}, {"type": "hello"}):  # fmt: skip
        assert model.feed(event) is False
    assert model.view()[1] == "vesper  ·  Ready: click to type"


def test_long_words_are_cut_to_fit():
    model = PillModel(Clock())
    model.feed({"type": "request", "rid": "r", "text": "word " * 40})
    assert len(model.view()[1]) < 100 and model.view()[1].endswith("…")


# ------------------------------------------------------------------ the questions, as the page asks
def test_the_gate_is_shown_row_for_row_with_the_pages_buttons():
    view = question_view({"kind": "confirm", "gate": {**GATE, "always": True}, "heard": "mk dir"})
    assert view["lines"][0] == "I heard: “mk dir”"
    assert "fs.make_folder asks first, because:" in view["lines"]
    assert "  - it writes to your files" in view["lines"]
    assert any(line.split() == ["writes", "Projects"] for line in view["lines"])
    assert view["lines"][-1] == "This always asks: nothing can pre-approve it."
    # The safe answer first; only an explicit "Go ahead" is True (app.js sends the same values).
    assert view["buttons"] == [("No", False), ("Go ahead", True)]


def test_the_other_questions_carry_the_values_the_page_sends():
    choose = question_view({"kind": "choose", "candidates": [
        {"id": "a.b", "score": 0.81}, {"id": "c.d", "score": 0.8}]})  # fmt: skip
    assert choose["buttons"] == [("None of these", None), ("a.b  (0.81)", 0), ("c.d  (0.80)", 1)]
    undo = question_view({"kind": "undo", "plan": "move a -> b\nremove c\n"})
    assert undo["lines"] == ["Undo these changes?", "move a -> b", "remove c"]
    assert undo["buttons"] == [("No", False), ("Undo these changes", True)]
    heard = question_view({"kind": "heard", "text": "Did you say 'open excel'?"})
    assert heard["buttons"] == [("No", False), ("Yes", True)]
    compare = question_view({"kind": "compare", "answers": "A ... B ..."})
    assert compare["buttons"] == [("Open the page", OPEN_PAGE)]  # never answered from here


def test_a_long_path_shows_its_name_and_the_pill_stays_small():
    path = "make folder C:/" + "deep/" * 40 + "QuickBox"
    summary = question_summary({"kind": "confirm", "gate": {
        "capability": "fs.make_folder", "rows": [["writes", path]]}})  # fmt: skip
    assert summary.startswith("Confirm fs.make_folder: writes …")
    assert summary.endswith("QuickBox")
    assert len(summary) <= len("Confirm ") + pill_module.PILL_CHARS


def test_summaries_say_what_is_waiting():
    assert question_summary({"kind": "choose"}).startswith("Which did you mean?")
    assert question_summary({"kind": "undo"}).startswith("Undo these changes?")
    assert question_summary({"kind": "compare"}).endswith("on the page")
    assert question_summary({"kind": "heard", "text": "Did you say x?"}) == "Did you say x?"
    no_rows = {"kind": "confirm", "gate": {"capability": "x.y", "rows": [["cost", "1 ms"]]}}
    assert question_summary(no_rows) == "Confirm x.y"


# ------------------------------------------------------------------ the request the box sent
def test_the_box_follows_its_own_request_only():
    followed = Followed("r1", "what is 2 + 2")
    assert followed.lines() == ["> what is 2 + 2", "Working…"]
    assert not followed.feed({"type": "text", "rid": "r2", "piece": "other"})
    assert followed.feed({"type": "text", "rid": "r1", "piece": "Four"})
    assert followed.feed({"type": "text", "rid": "r1", "piece": "."})
    assert followed.lines() == ["> what is 2 + 2", "Four.", "Working…"]
    followed.feed({"type": "result", "rid": "r1", "kind": "answer", "text": "Four.",
                   "footer": "gemini-3.5-flash-lite · 0.9 s"})  # fmt: skip
    assert followed.lines() == ["> what is 2 + 2", "Four.", "gemini-3.5-flash-lite · 0.9 s"]


def test_a_long_answer_points_to_the_page():
    followed = Followed("r1", "q")
    followed.feed({"type": "result", "rid": "r1", "kind": "answer", "text": "x" * 5000})
    assert followed.lines()[1].endswith("(the rest is on the page)")
    declined = Followed("r2", "q")
    declined.feed({"type": "result", "rid": "r2", "kind": "declined",
                   "headline": "Nothing was run.", "detail": "you said no"})  # fmt: skip
    assert declined.lines() == ["> q", "Nothing was run.", "you said no"]


# ------------------------------------------------------------------ vesper ui and the pill
class FakeApp:
    def __init__(self) -> None:
        self.hub = EventHub()
        self.sent: list[tuple[dict, str]] = []

    def submit(self, body, *, entry_point="ui", heard=None):
        self.sent.append((body, entry_point))
        return 202, {"rid": "r1"}


class FakePill:
    made: list["FakePill"] = []

    def __init__(self, *, events, submit, answer, open_page) -> None:
        self.events, self.submit, self.answer, self.open_page = events, submit, answer, open_page
        FakePill.made.append(self)

    def run(self) -> None:
        return

    def close(self) -> None:
        return


def test_vesper_ui_gives_the_pill_the_pages_own_calls(monkeypatch):
    monkeypatch.setattr(pill_module, "Pill", FakePill)
    monkeypatch.setattr(ui_cli, "_poll_for_enter", lambda again: None)
    app = FakeApp()
    opened: list[bool] = []
    assert ui_cli._run_pill(app, lambda: opened.append(True)) is True
    made = FakePill.made[-1]
    # Typed into the box: the page's own submit, entry point ui (the same gate, the same trace).
    assert made.submit("make a folder called X") == (202, {"rid": "r1"})
    assert app.sent == [({"text": "make a folder called X"}, "ui")]
    assert made.answer == app.hub.answer  # an answer is the hub's, as the page's is
    made.open_page()
    assert opened == [True]
    assert app.hub.pages == 0  # unsubscribed once the pill closed


class Keys:
    """A console with keys waiting; once they are read, the test ends the loop."""

    def __init__(self, keys):
        self.keys = list(keys)
        self.naps = 0

    def kbhit(self):
        if not self.keys:
            raise StopIteration  # the loop never ends by itself: this ends the test
        return self.keys[0] is not None

    def getwch(self):
        return self.keys.pop(0)


def test_enter_is_polled_never_read_with_a_blocking_call(monkeypatch):
    """A thread blocked reading the console when vesper ui shuts down crashed it (handover
    4.10): Enter is polled, and with no console nothing is read at all."""
    opened = []
    console = Keys(["a", "\r", None, "b", "\n"])
    real_sleep = ui_cli.time.sleep
    monkeypatch.setattr(ui_cli.time, "sleep", lambda s: console.keys.pop(0) if console.keys and
                        console.keys[0] is None else real_sleep(0))  # fmt: skip
    with pytest.raises(StopIteration):
        ui_cli._poll_for_enter(lambda: opened.append(True), console=console, nap=0)
    assert opened == [True, True]  # each Enter (CR or LF) is another window; "a", "b" are not

    class NotAConsole:
        def isatty(self):
            return False

    monkeypatch.setattr(ui_cli.sys, "stdin", NotAConsole())
    assert ui_cli._poll_for_enter(lambda: opened.append(True)) is None  # returns at once


def test_without_tk_the_page_carries_on(monkeypatch, capsys):
    def broken(**_):
        raise RuntimeError("no display")

    monkeypatch.setattr(pill_module, "Pill", broken)
    app = FakeApp()
    assert ui_cli._run_pill(app, lambda: None) is False
    assert "could not be shown" in capsys.readouterr().out
    assert app.hub.pages == 0


def test_no_pill_is_a_switch(monkeypatch):
    import argparse

    parser = argparse.ArgumentParser()
    ui_cli.register(parser.add_subparsers())
    seen = {}
    monkeypatch.setattr(ui_cli, "run_ui", lambda **kwargs: seen.update(kwargs) or 0)
    args = parser.parse_args(["ui", "--no-pill", "--no-browser"])
    assert args.handler(args) == 0
    assert seen == {"open_browser": False, "port": None, "pill": False, "background": False}
    args = parser.parse_args(["ui", "--background"])  # W13: started at sign-in, nothing shown
    assert args.handler(args) == 0 and seen["background"] is True
    args = parser.parse_args(["ui"])
    args.handler(args)
    assert seen["pill"] is True


def test_the_pill_answers_through_the_hub_only():
    """The pill's module runs nothing: no request path, no store, no gate of its own."""
    tree = ast.parse(Path(pill_module.__file__).read_text(encoding="utf-8"))
    imported = {
        node.module if isinstance(node, ast.ImportFrom) else alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        for alias in node.names
    }
    assert {n for n in imported if n and n.startswith("vesper")} == {"vesper.cli.indicator"}
    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {
        n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)
    }
    assert not used & {"run_request", "run_in_session", "settle", "decide", "SessionThread"}


@pytest.mark.parametrize("answer", [True, False, None])
def test_an_answer_from_the_pill_settles_the_question_for_the_page_too(answer):
    hub = EventHub()
    page = hub.subscribe()
    box = queue.Queue()
    result = {}

    import threading

    asker = threading.Thread(target=lambda: result.update(value=hub.ask("confirm", {"gate": GATE})))
    asker.start()
    question = page.get(timeout=2)
    assert hub.answer(question["id"], answer)  # what the pill's button calls
    asker.join(2)
    assert result["value"] is answer
    assert page.get(timeout=2) == {"type": "question_closed", "id": question["id"]}
    assert box.empty()


# ------------------------------------------------------------------ the orb (2026-10-19)
# Decision 15: the corner's orb says what the page's orb says, read from the same events.
def test_the_orb_says_what_the_pages_orb_says_most_urgent_first():
    clock = Clock()
    model = PillModel(clock)
    assert model.orb_state() == "ready"
    model.feed({"type": "voice", "state": "standby"})
    assert model.orb_state() == "standby"
    model.feed({"type": "request", "rid": "r1", "text": "make a folder"})
    assert model.orb_state() == "working"
    model.feed({"type": "voice", "state": "loading"})
    assert model.orb_state() == "loading"
    model.feed({"type": "voice", "state": "listening"})
    assert model.orb_state() == "listening"
    assert model.feed({"type": "speaking", "on": True})
    assert model.orb_state() == "speaking"
    model.feed({"type": "question", "id": "q1", "kind": "confirm", "rid": "r1", "gate": GATE})
    assert model.orb_state() == "question"
    model.feed({"type": "question_closed", "id": "q1"})
    model.feed({"type": "speaking", "on": False})
    model.feed({"type": "voice", "state": "off"})
    assert model.orb_state() == "working"
    model.feed({"type": "result", "rid": "r1", "kind": "failed", "headline": "no"})
    assert model.orb_state() == "failed"
    clock.now += RESULT_S + 0.1
    assert model.orb_state() == "ready"
    assert model.feed({"type": "talk", "state": "listening"})  # the paired phone's press
    assert model.orb_state() == "listening"
    model.feed({"type": "talk", "state": "hearing"})
    assert model.orb_state() == "working"
    model.feed({"type": "talk", "state": "off"})
    assert model.orb_state() == "ready"


def test_the_orb_moves_with_the_pages_numbers_and_the_words_stay():
    clock = Clock()
    model = PillModel(clock)
    before = model.view()
    assert model.feed({"type": "voice_level", "dir": "in", "level": 0.7}) is False
    assert model.view() == before  # numbers move the orb; they never change the words
    assert model.level("listening") == 0.7 and model.level("speaking") is None
    model.feed({"type": "voice_level", "dir": "out", "level": 0.4})
    assert model.level("speaking") == 0.4 and model.level("working") is None
    clock.now += 1.0  # nothing heard just now: the dots settle, and speaking pulses steadily
    assert model.level("listening") is None and model.level("speaking") is None
    for odd in ({"type": "voice_level", "dir": "in", "level": "loud"},
                {"type": "voice_level", "dir": "in"}):  # fmt: skip
        assert model.feed(odd) is False and model.level("listening") is None
