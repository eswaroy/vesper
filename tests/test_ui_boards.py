"""The page as the mockup boards draw it, part for part (2026-11-15; the owner kept only the
page's colours, the galaxy and the orb): the rail's notes and Today's sections, each read from
its own store; the task states of the States board; views as pages with where they are; the
phone's Today and Capture boards.

Readers run on scratch stores; the scripts are read as text, as the page's other tests read
them (their behaviour was checked in headless Chrome against a scratch vesper ui)."""

import re
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from vesper.api.server import STATIC


@pytest.fixture(autouse=True)
def scratch_home(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("VESPER_HOME", str(home))
    return home


def _static(name: str) -> str:
    return (Path(STATIC) / name).read_text(encoding="utf-8")


def _between(text: str, start: str, end: str) -> str:
    begin = text.index(start)
    return text[begin : text.index(end, begin + len(start))]


# ------------------------------------------------------------------ the rail's notes
def test_the_rail_notes_come_from_each_store_and_say_nothing_when_there_is_nothing():
    from vesper.api import spaces
    from vesper.memory import profile
    from vesper.memory.knowledge.store import KnowledgeStore
    from vesper.memory.projects import ProjectStore

    assert spaces.rail_notes() == {}
    with KnowledgeStore() as store:
        store.add_source(kind="book", title="LADR", sha256="a" * 64, origin="D:/b/ladr.pdf")
    with profile.ProfileStore() as store:
        store.propose(SimpleNamespace(statement="I use VS Code", category="tool", evidence="x",
                                      key="", local_only=False), "")  # fmt: skip
    with ProjectStore() as store:
        store.set_active(store.create("atlas", "D:/code/atlas").id)
    notes = spaces.rail_notes()
    assert notes == {"library": "1 source", "memory": "1 to review", "projects": "atlas"}


# ------------------------------------------------------------------ Today's reader
def test_today_reads_lines_waiting_builds_commitments_and_the_briefing():
    from vesper.api import spaces
    from vesper.memory import profile
    from vesper.memory.builds import BuildStore

    with profile.ProfileStore() as store:
        store.propose(SimpleNamespace(statement="I live in Hyderabad", category="location",
                                      evidence="x", key="", local_only=False), "")  # fmt: skip
    with BuildStore() as store:
        store.add("csv-cleaner", locks={}, budget={"usd": 10.0})
    found = spaces.today(calendar=lambda: [])
    assert found["memory"]["count"] == 1 and found["memory"]["since"] <= time.time()
    assert [b["title"] for b in found["builds"]] == ["csv-cleaner"]
    assert found["events"] == [] and found["calendar"] == ""
    assert found["briefing"] == {"opened_today": False, "last": None}


def test_the_calendar_is_never_waited_on_for_long_and_a_failure_is_said(monkeypatch):
    from vesper.api import spaces

    event = SimpleNamespace(start=None, title="Standup")
    assert spaces.today(calendar=lambda: [event])["events"] == [{"start": None, "title": "Standup"}]
    private = SimpleNamespace(start=None, title=None)
    assert spaces.today(calendar=lambda: [private])["events"][0]["title"] == "a private event"

    def broken():
        raise RuntimeError("sign-in ended")

    assert "sign-in ended" in spaces.today(calendar=broken)["calendar"]
    monkeypatch.setattr(spaces, "CALENDAR_WAIT_S", 0.05)

    def slow():
        time.sleep(0.5)
        return []

    assert spaces.today(calendar=slow)["calendar"] == "the calendar did not answer in time"


def test_without_a_google_grant_today_says_the_calendar_is_not_connected():
    from vesper.api import spaces

    found = spaces.today()
    assert found["events"] == [] and "not connected" in found["calendar"]


# ------------------------------------------------------------------ the States board
def test_every_state_of_the_board_has_its_own_mark_and_words():
    shell = _static("shell.js")
    states = _between(shell, "const TASK_STATES = {", "\n};")
    for name in ("Queued", "Running", "Needs your answer", "Stop requested", "Stopped",
                 "Partly done", "Done and checked", "Failed", "Outcome unknown",
                 "Disconnected"):  # fmt: skip
        assert f'name: "{name}"' in states, name
    marks = re.findall(r'mark: "([^"]+)"', states)
    assert (
        len(marks) == len(set(marks)) + 3
    )  # ✓ ✕ ■ are shared by sibling states, never colour alone


def test_done_is_said_only_when_the_server_said_its_checks_passed():
    view = _between(_static("shell.js"), "function stateOfView(view)", "\n}")
    assert '/\\| verified\\b/.test(view.footer || "") ? "checked" : "done"' in view
    assert 'if (view.detail) return "partly";' in view  # a goal not met is never done
    stream = _between(_static("shell.js"), "function streamState(up)", "\n}")
    assert '"disconnected"' in stream  # a lost connection is a connection state, not an outcome


# ------------------------------------------------------------------ pages and where you are
def test_a_view_is_a_page_and_the_bar_says_where_it_is():
    views = _static("views.js")
    opened = _between(views, "function drawer(title)", "\n}")
    assert "openPage(title);" in opened and 'el("h1", null, title)' in opened
    assert "closePage();" in _between(views, "function closeDrawer()", "\n}")
    crumbs = _between(_static("shell.js"), "function showCrumbs(key, title)", "\n}")
    assert '"Spaces"' in crumbs and "SPACE_GROUPS.includes(group)" in crumbs
    page = _static("index.html")
    places = _between(page, '<nav class="places" id="places"', "</nav>")
    assert re.findall(r'data-place="(\w+)"', places) == ["today", "conversation", "spaces"]


# ------------------------------------------------------------------ the phone's boards
def test_the_phones_today_answers_in_its_card_and_never_approves_what_only_the_laptop_may():
    today = _static("today.js")
    row = _between(today, "function questionRow(q, convo)", "\n}")
    assert "if (q.always) add(answers, no," in row  # no yes from the phone for what always asks
    assert "only the laptop can say yes" in row
    assert "with fingerprint" in row
    here = _between(today, "async function answerHere(q, value)", "\n}")
    assert "await answer(q, value)" in here and "/api/answer" not in today


def test_the_capture_board_runs_nothing_until_run_and_says_each_state():
    page = _static("capture.html")
    ways = _between(page, '<div class="ways">', "</div>")
    assert [w.strip() for w in re.findall(r">([^<]+)</button>", ways)] == [
        "Note", "Photo or file", "Voice note"
    ]  # fmt: skip
    assert "nothing starts until you press Run" in page
    tabs = _between(page, '<nav class="tabs"', "</nav>")
    assert re.findall(r'data-tab="(\w+)"', tabs) == ["chat", "capture", "today", "more"]
    script = _static("capture.js")
    shown = _between(script, "async function showCaptures()", "\n}")
    for words in ("Saved on this phone", "Sending", "Received, waiting for Run", "Running",
                  "Ran after your Run"):  # fmt: skip
        assert words in shown, words
    assert shown.count("run: item.id") == 1  # Run is offered only for a received, waiting one
    assert "serviceWorker.register" in script and "127.0.0.1" in script


def test_the_phones_tabs_are_words_alone():
    tabs = _between(_static("index.html"), '<nav id="tabs"', "</nav>")
    assert "<svg" not in tabs
