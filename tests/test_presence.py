"""The corner orb hides while one of the laptop's vesper pages is in front (2026-11-22, the owner:
"the side orb should only appear when i leave vesper ... if i am in vesper site it should not
appear"). The page says when it is in front (api/presence.py); the pill reads it (cli/pill.py)."""

import queue
from pathlib import Path

import pytest

from vesper.api import presence
from vesper.api.events import EventHub
from vesper.api.presence import FOR_S, Presence
from vesper.cli.pill import PAGE_IN_FRONT_S, PillModel


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def made(clock=None):
    sent = []
    return Presence(lambda event, **kw: sent.append((event, kw)), clock=clock or Clock()), sent


# ------------------------------------------------------------------ the server's side
def test_a_page_in_front_is_said_to_the_pill_and_not_kept_for_replay():
    here, sent = made()
    assert here.said({"page": "pageA1234", "here": True}) == (200, {"here": True})
    event, kw = sent[-1]
    assert event == {"type": "presence", "here": True, "for": FOR_S}
    assert kw == {"kept": False}  # a heartbeat must not fill the ring a reconnecting page reads


def test_the_last_page_leaving_says_not_here():
    here, sent = made()
    here.said({"page": "pageA1234", "here": True})
    here.said({"page": "pageB1234", "here": True})
    assert here.said({"page": "pageA1234", "here": False}) == (200, {"here": True})
    assert here.said({"page": "pageB1234", "here": False}) == (200, {"here": False})
    assert sent[-1][0]["here"] is False


def test_a_page_that_went_silent_stops_counting():
    clock = Clock()
    here, _ = made(clock)
    here.said({"page": "pageA1234", "here": True})
    clock.now += FOR_S + 1  # a tab that crashed: no blur, no pagehide
    assert here.here() is False
    assert here.said({"page": "pageB1234", "here": False}) == (200, {"here": False})


@pytest.mark.parametrize("body", [
    {}, {"page": "pageA1234"}, {"page": "pageA1234", "here": "yes"}, {"page": "x", "here": True},
    {"page": "bad page id!", "here": True}, {"page": 12345678, "here": True},
])  # fmt: skip
def test_a_malformed_report_is_refused_and_changes_nothing(body):
    here, sent = made()
    status, _ = here.said(body)
    assert status == 400 and sent == [] and here.here() is False


def test_pages_are_capped():
    here, _ = made()
    for n in range(presence.MAX_PAGES + 10):
        here.said({"page": f"page{n:06d}", "here": True})
    assert len(here._pages) == presence.MAX_PAGES


def test_an_event_not_kept_reaches_pages_but_is_never_replayed():
    hub = EventHub()
    page = hub.subscribe()
    hub.publish({"type": "result", "rid": "r1"})
    hub.publish({"type": "presence", "here": True, "for": FOR_S}, kept=False)
    assert [page.get_nowait()["type"] for _ in range(2)] == ["result", "presence"]
    again = hub.subscribe(after=0)
    replayed = []
    while True:
        try:
            replayed.append(again.get_nowait()["type"])
        except queue.Empty:
            break
    assert replayed == ["result"]


# ------------------------------------------------------------------ the pill's side
def test_the_pill_and_the_server_share_one_bound():
    assert PAGE_IN_FRONT_S == FOR_S


def test_the_pill_hides_while_a_page_is_in_front_and_returns_when_it_is_left():
    clock = Clock()
    model = PillModel(clock=clock)
    assert model.page_in_front() is False
    assert model.feed({"type": "presence", "here": True, "for": 45}) is True
    assert model.page_in_front() is True
    assert model.feed({"type": "presence", "here": False, "for": 45}) is True
    assert model.page_in_front() is False


def test_the_pill_returns_by_itself_when_the_page_stops_saying_so():
    clock = Clock()
    model = PillModel(clock=clock)
    model.feed({"type": "presence", "here": True, "for": 45})
    clock.now += 46
    assert model.page_in_front() is False


@pytest.mark.parametrize("seconds", ["45", -1, 0, 10_000, None, True])
def test_a_strange_time_is_held_to_the_known_bound(seconds):
    clock = Clock()
    model = PillModel(clock=clock)
    model.feed({"type": "presence", "here": True, "for": seconds})
    clock.now += FOR_S + 0.5
    assert model.page_in_front() is False  # never longer than the server's own bound


# ------------------------------------------------------------------ through the server
def test_the_route_counts_the_laptop_page_and_never_the_phone():
    from vesper.api import server

    source = Path(server.__file__).read_text(encoding="utf-8")
    assert '"/api/presence"' in source
    assert "app.presence.said(b)" in source
    # the phone is not in front of the laptop: its report is answered and never counted
    assert '(200, {"counted": False}) if phone else app.presence.said(b)' in source


# ------------------------------------------------------------------ the pill itself, with stand-ins
class _Orb:
    def __init__(self) -> None:
        self.hidden: list[bool] = []

    def hide(self, on: bool) -> None:
        self.hidden.append(on)


class _Window:
    def __init__(self) -> None:
        self.placed: list[str] = []
        self.withdrawn = 0

    def geometry(self, where: str) -> None:
        self.placed.append(where)

    def withdraw(self) -> None:
        self.withdrawn += 1


def _pill(clock):
    from vesper.cli import pill

    made = pill.Pill.__new__(pill.Pill)  # no Tk: only the hiding is under test
    made.model = PillModel(clock=clock)
    made.orb, made.root, made.box = _Orb(), _Window(), _Window()
    made._away, made.box_mode, made.showing = False, None, None
    made.animated = 0
    made._animate = lambda: setattr(made, "animated", made.animated + 1)
    made._give_back_focus = lambda: pytest.fail("the keyboard is the owner's: they are on the page")
    return made


def test_the_pill_hides_on_the_page_closes_its_box_and_comes_back_when_left():
    from vesper.cli.indicator import OFF_SCREEN

    clock = Clock()
    made = _pill(clock)
    made.box_mode, made.showing = "type", "q1"
    made.model.feed({"type": "presence", "here": True, "for": FOR_S})
    made._hide_for_the_page()
    assert made.orb.hidden == [True] and made.box_mode is None and made.box.withdrawn == 1
    assert made.root.placed == [f"+{OFF_SCREEN}+{OFF_SCREEN}"]
    made._hide_for_the_page()  # nothing changed: nothing done again
    assert made.orb.hidden == [True]
    made._release()  # a click that reached it while hidden does nothing
    assert made.box_mode is None
    made.model.feed({"type": "presence", "here": False, "for": FOR_S})
    made._place = lambda: made.root.placed.append("shown")
    made._hide_for_the_page()
    assert made.orb.hidden == [True, False] and made.animated == 1
    assert made.root.placed[-1] == "shown"
