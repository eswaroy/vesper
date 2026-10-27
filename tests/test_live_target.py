"""W02: a step on a web page acts only on the element vesper saw, as it saw it.

The page script stamps each element it reads with a number and acts on the element holding that
number. Between vesper reading the page and the step (a planning call of seconds in a browser
task, the person's yes in `browser.act`) a page can relabel or retarget that element: "Read
help" becomes "Buy now", a link's address changes. Every command now carries what vesper saw
(`browserbridge.expectation`: the role, the name, a link's address), and the page script refuses
in the same moment as the click when the element no longer matches (api/browser_extension/
content.js; checked live in headless Chrome). These tests hold the Python side: what is sent, and
what a refusal does.
"""

import copy

from test_task_loop import PAGE, TASK, Browser, planner
from vesper.core import browserbridge, taskloop

CHANGED = {
    "ok": False,
    "changed": True,
    "error": "that element changed since vesper looked at the page; nothing was done",
}


def sent(browser):
    return [args["command"] for name, args in browser.asked if name == "act"]


def test_what_vesper_saw_is_role_name_and_a_links_address_never_more():
    link = {"id": 9, "role": "link", "name": "Today's Deals", "url": "https://www.amazon.in/deals",
            "in_view": True}  # fmt: skip
    assert browserbridge.expectation(link) == {
        "role": "link",
        "name": "Today's Deals",
        "url": "https://www.amazon.in/deals",
    }
    field = {"id": 4, "role": "searchbox", "name": "Search Amazon.in", "input": "search",
             "filled": False}  # fmt: skip
    assert browserbridge.expectation(field) == {"role": "searchbox", "name": "Search Amazon.in"}


def test_a_task_step_carries_what_vesper_saw_of_its_element():
    browser = Browser([copy.deepcopy(PAGE)] * 3)
    outcome = taskloop.run_task(TASK, browser=browser, planner=planner(
        '{"type": {"field": 4, "text": "usb c hub", "enter": true}}', '{"click": 9}',
        '{"done": "searched"}'))  # fmt: skip
    assert outcome.finished
    typed, clicked = sent(browser)
    assert typed["expect"] == {"role": "searchbox", "name": "Search Amazon.in"}
    assert clicked["expect"] == {"role": "link", "name": "Today's Deals",
                                 "url": "https://www.amazon.in/deals"}  # fmt: skip


class Changing(Browser):
    """The page relabelled the element after vesper read it: the page script refuses."""

    def ask(self, name, /, timeout=15.0, **args):
        if name == "act":
            self.asked.append((name, args))
            return dict(CHANGED)
        return super().ask(name, timeout=timeout, **args)


def test_a_step_on_an_element_that_changed_stops_the_task_and_says_so():
    browser = Changing([copy.deepcopy(PAGE)] * 2)
    outcome = taskloop.run_task(TASK, browser=browser,
                                planner=planner('{"click": 9}', '{"done": "x"}'))  # fmt: skip
    assert not outcome.finished and not outcome.steps  # nothing counted as done
    assert "changed since vesper looked" in outcome.stopped
    assert outcome.authority[-1] == {"decision": "denied", "reason": "target_changed",
                                     "kind": "click", "step": 1}  # fmt: skip


def test_a_routine_step_carries_what_vesper_saw_of_its_element():
    from vesper.capabilities.actions.routines import RoutineAction

    browser = Browser([copy.deepcopy(PAGE)])
    step = {"kind": "click", "role": "link", "name": "Today's Deals"}
    done, _ = RoutineAction()._step(browser, 7, step, PAGE, "chrome.exe")
    assert done == ""
    (command,) = sent(browser)
    assert command["expect"] == {"role": "link", "name": "Today's Deals",
                                 "url": "https://www.amazon.in/deals"}  # fmt: skip


def test_a_confirmed_page_step_carries_what_the_gate_showed():
    from vesper.capabilities.actions import pages

    page = copy.deepcopy(PAGE)

    class Bridge(Browser):
        def ask(self, name, /, timeout=15.0, **args):
            if name == "tabs":
                self.asked.append((name, args))
                return [{"tab": 7, "title": "Amazon.in", "url": "https://www.amazon.in/",
                         "last": 5, "active": True}]  # fmt: skip
            return super().ask(name, timeout=timeout, **args)

    bridge = Bridge([page])
    original = pages._open
    pages._open = lambda browser: bridge
    try:
        plan = pages.plan_step(step="click", target="today's deals", site="amazon",
                               browser="chrome")  # fmt: skip
    finally:
        pages._open = original
    assert plan.args["command"]["expect"] == {"role": "link", "name": "Today's Deals",
                                              "url": "https://www.amazon.in/deals"}  # fmt: skip
