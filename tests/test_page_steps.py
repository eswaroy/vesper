"""One step on the web page in front, read from the words by rules (2026-10-24, stage 2 of the
task runner: core/pagewords.py, browser.act). Nothing reaches a browser: the bridge is a fake."""

import pytest

from vesper.capabilities.actions import pages
from vesper.capabilities.actions.filesystem import PlanError
from vesper.core import browserbridge, pagewords
from vesper.verify.checks.actions import page_step_took_effect
from vesper.verify.contract import CheckContext


# ------------------------------------------------------------------ the words
@pytest.mark.parametrize(("words", "n"), [
    ("open the second result", 2),
    ("click the first link", 1),
    ("open the 3rd result", 3),
    ("open result 4", 4),
    ("open result number 5", 5),
    ("click on the last result", -1),
    ("open the top result", 1),
    ("go to the second search result", 2),
    ("please open the fourth result", 4),
])  # fmt: skip
def test_a_result_is_read_by_its_place(words, n):
    step = pagewords.page_step(words)
    assert step is not None and step.kind == "result" and step.n == n


def test_a_result_may_open_in_a_new_tab():
    step = pagewords.page_step("open the second result in a new tab")
    assert (step.kind, step.n, step.new_tab) == ("result", 2, True)


@pytest.mark.parametrize(("words", "target"), [
    ("switch to the gmail tab", "gmail"),
    ("go to my youtube tab", "youtube"),
    ("switch back to the inbox tab in chrome", "inbox"),
])  # fmt: skip
def test_a_tab_is_read_by_its_name(words, target):
    step = pagewords.page_step(words)
    assert (step.kind, step.target) == ("tab", target)


@pytest.mark.parametrize(("words", "kind"), [
    ("go back a page", "back"),
    ("go back to the previous page", "back"),
    ("previous page", "back"),
    ("go back in chrome", "back"),
    ("go forward a page", "forward"),
])  # fmt: skip
def test_back_and_forward_need_a_page_in_the_words(words, kind):
    assert pagewords.page_step(words).kind == kind


@pytest.mark.parametrize(("words", "direction"), [
    ("scroll down the page", "down"),
    ("scroll up a bit on the page", "up"),
    ("scroll down in chrome", "down"),
    ("scroll to the bottom of the page", "bottom"),
    ("scroll to the top of the page", "top"),
])  # fmt: skip
def test_scrolling_needs_a_page_in_the_words(words, direction):
    step = pagewords.page_step(words)
    assert (step.kind, step.direction) == ("scroll", direction)


@pytest.mark.parametrize(("words", "target", "site"), [
    ("click sign in on the page", "sign in", ""),
    ("click the pricing link", "pricing", ""),
    ("click on the issues tab on github", "issues", "github"),
    ("press the subscribe button on youtube", "subscribe", "youtube"),
    ("click accept all on this site", "accept all", ""),
    ("click download in chrome", "download", ""),
])  # fmt: skip
def test_a_click_names_its_element_and_says_the_page(words, target, site):
    step = pagewords.page_step(words)
    assert (step.kind, step.target, step.site) == ("click", target, site)


def test_typing_names_the_words_the_field_and_whether_to_send():
    step = pagewords.page_step("type usb c hub into the search box on amazon")
    assert (step.kind, step.text, step.target, step.site, step.submit) == (
        "type",
        "usb c hub",
        "search",
        "amazon",
        False,
    )
    sent = pagewords.page_step(
        'type "hello there" in the comment field on the page and press enter'
    )
    assert (sent.text, sent.target, sent.submit) == ("hello there", "comment", True)
    searched = pagewords.page_step("type lofi beats in the search bar in chrome and search")
    assert (searched.text, searched.target, searched.submit) == ("lofi beats", "search", True)


@pytest.mark.parametrize("words", [
    "click sign in",  # which application: ui.click's, never guessed as the browser's
    "scroll down",
    "go back",
    "open the second file",
    "what was the second result",
    "switch to dark mode",
    "open a new tab",
    "close this tab",
    "search amazon for a kettle",
    "open github",
    "type hello",
    "open the second one",
    "click the save button in word",
    "go to the second page of my report",
    "go to the insert tab",  # Word's ribbon: a tab is the browser's only when a site is named
    "switch to the data tab",
    "switch back to the inbox tab",
])  # fmt: skip
def test_what_is_not_a_step_on_a_page_is_never_read_as_one(words):
    assert pagewords.page_step(words) is None


def test_the_tab_trigger_names_only_sites_vesper_knows():
    """browser.act's tab trigger lists site names by hand: each must be one the reader takes."""
    import re
    from pathlib import Path

    import yaml

    spec = Path(__file__).parents[1] / "src/vesper/capabilities/specs/actions/browser_act.yaml"
    triggers = yaml.safe_load(spec.read_text(encoding="utf-8"))["intent"]["triggers"]
    listed = next(t["regex"] for t in triggers if "gmail|youtube" in t["regex"])
    names = re.search(r"\(\?:(gmail\|[^)]*)\)", listed).group(1).split("|")
    assert len(names) > 10
    for name in names:
        step = pagewords.page_step(f"switch to the {name} tab")
        assert step is not None and step.kind == "tab", name


# ------------------------------------------------------------------ never the app in front's
@pytest.fixture(scope="module")
def registry():
    from vesper.capabilities import Registry

    return Registry.load()


@pytest.mark.parametrize("words", [
    "click sign in on the page",
    "click the pricing link",
    "click download in chrome",
    "type usb c hub into the search box on amazon",
    "type hello there in the comment field on this site and press enter",
])  # fmt: skip
def test_a_step_said_to_be_on_a_web_page_is_never_the_app_in_fronts(registry, words):
    """ui.click and ui.type_text act on the app in front by UI Automation: a step the words put
    on a web page is browser.act's, through the page itself."""
    from vesper.core.parameters import named_in_request

    assert not named_in_request(registry.get("ui.click"), "target", words)
    assert not named_in_request(registry.get("ui.type_text"), "text", words)
    assert named_in_request(registry.get("browser.act"), "step", words)


@pytest.mark.parametrize(("capability", "name", "words"), [
    ("ui.click", "target", "click sign in"),
    ("ui.click", "target", "click the save button in excel"),
    ("ui.type_text", "text", "type hello world"),
])  # fmt: skip
def test_the_app_in_front_keeps_what_does_not_say_the_web(registry, capability, name, words):
    from vesper.core.parameters import named_in_request

    assert named_in_request(registry.get(capability), name, words)
    assert not named_in_request(registry.get("browser.act"), "step", words)


# ------------------------------------------------------------------ browser.act's plan and apply
OWN_PAGE = {"tab": 1, "title": "vesper", "url": "http://127.0.0.1:47613/", "last": 300}
RESULTS_TAB = {"tab": 2, "title": "claude ai - Search", "url": "https://www.bing.com/search?q=claude",
               "last": 200}  # fmt: skip
GMAIL_TAB = {"tab": 3, "title": "Inbox (3) - Gmail", "url": "https://mail.google.com/mail/u/0/",
             "last": 100}  # fmt: skip
RESULTS_PAGE = {
    "url": RESULTS_TAB["url"], "title": RESULTS_TAB["title"], "challenge": False,
    "elements": [{"id": 4, "role": "searchbox", "name": "Search", "input": "search"}],
    "results": [{"n": 1, "id": 5, "title": "Claude", "url": "https://claude.com/"},
                {"n": 2, "id": 7, "title": "Sign in - Claude", "url": "https://claude.ai/"}],
}  # fmt: skip


class FakeBridge:
    """The extension's answers: the tabs, each tab's page, and what each command did."""

    def __init__(self, tabs, pages_by_tab):
        self.tabs, self.pages, self.asked, self.closed = tabs, pages_by_tab, [], 0

    def ask(self, command, /, timeout=15.0, **args):  # as Bridge.ask: act has its own command
        self.asked.append((command, args))
        if command == "tabs":
            return self.tabs
        if command == "snapshot":
            return self.pages[args["tab"]]
        tab = args.get("tab")
        page = self.pages.get(tab, {})
        if command == "act":
            return {"ok": True, "url": page.get("url", ""), "title": page.get("title", ""),
                    "after": {"tab": tab, "url": page.get("url", "")}}  # fmt: skip
        if command == "open":
            return {"tab": tab, "url": args["url"], "title": "opened"}
        if command in ("back", "forward"):
            return {"tab": tab, "url": "https://earlier.example/", "title": "earlier"}
        if command == "activate":
            return {"tab": tab, "url": next(t["url"] for t in self.tabs if t["tab"] == tab)}
        raise AssertionError(command)

    def close(self):
        self.closed += 1


@pytest.fixture
def bridge(monkeypatch):
    fake = FakeBridge([OWN_PAGE, RESULTS_TAB, GMAIL_TAB], {2: dict(RESULTS_PAGE)})
    monkeypatch.setattr(pages, "connect", lambda prefer=None: fake)
    return fake


def check(result, params):
    return page_step_took_effect(result, params, CheckContext(spec=None))


def test_the_second_result_is_shown_with_its_real_address_and_opened_in_its_own_tab(bridge):
    plan = pages.act.plan(step="result", n=2)
    said = plan.changes[0].describe()
    assert "https://claude.ai/" in said and "2nd result" in said and "claude ai - Search" in said
    assert plan.tab == 2  # the page the person was on: never vesper's own page, though newer
    result = pages.act.apply(plan, journal=None, trace_id="t")
    assert ("open", {"url": "https://claude.ai/", "new_tab": False, "tab": 2}) in bridge.asked
    assert check(result, {"step": "result"}).passed
    assert bridge.closed == 2  # one connection to plan, one to apply, each closed


def test_vesper_s_own_page_is_never_the_page_acted_on(monkeypatch):
    fake = FakeBridge([OWN_PAGE], {})
    monkeypatch.setattr(pages, "connect", lambda prefer=None: fake)
    with pytest.raises(PlanError, match="no web page is open"):
        pages.act.plan(step="scroll", direction="down")


def test_a_page_without_results_or_asking_for_a_human_is_refused(bridge):
    bridge.pages[2] = {**RESULTS_PAGE, "results": []}
    with pytest.raises(PlanError, match="no search results"):
        pages.act.plan(step="result", n=1)
    bridge.pages[2] = {**RESULTS_PAGE, "challenge": True}
    with pytest.raises(PlanError, match="prove"):
        pages.act.plan(step="result", n=1)
    bridge.pages[2] = dict(RESULTS_PAGE)
    with pytest.raises(PlanError, match="shows 2 results"):
        pages.act.plan(step="result", n=5)


def test_a_result_whose_address_may_not_open_is_refused(bridge):
    local = {"n": 1, "id": 5, "title": "router", "url": "http://192.168.1.1/admin"}
    bridge.pages[2] = {**RESULTS_PAGE, "results": [local]}
    with pytest.raises(PlanError):
        pages.act.plan(step="result", n=1)


def page_with(*elements):
    return {"url": "https://example.org/", "title": "Example", "challenge": False,
            "results": [], "elements": list(elements)}  # fmt: skip


def test_a_click_names_its_element_and_a_publishing_button_always_asks(bridge):
    bridge.pages[2] = page_with({"id": 3, "role": "button", "name": "Sign in"},
                                {"id": 8, "role": "button", "name": "Post"})  # fmt: skip
    plain = pages.act.plan(step="click", target="sign in")
    assert "click 'Sign in' (button) on example.org" in plain.changes[0].describe()
    assert plain.changes[0].irreversible == ""
    post = pages.act.plan(step="click", target="post")
    assert post.changes[0].irreversible  # the gate makes it IRREVERSIBLE: always asked


def test_two_elements_that_fit_are_a_question_and_the_same_one_twice_is_not(bridge):
    bridge.pages[2] = page_with({"id": 3, "role": "link", "name": "Download for Windows"},
                                {"id": 4, "role": "link", "name": "Download for Mac"},
                                {"id": 5, "role": "link", "name": "Pricing"},
                                {"id": 9, "role": "link", "name": "Pricing"})  # fmt: skip
    with pytest.raises(PlanError, match="Download for Windows.*Download for Mac"):
        pages.act.plan(step="click", target="download")
    assert pages.act.plan(step="click", target="pricing").args["command"]["id"] == 5
    with pytest.raises(PlanError, match="nothing called 'checkout'"):
        pages.act.plan(step="click", target="checkout")


def test_typing_never_reaches_a_secret_field_and_personal_words_never_leave(bridge):
    bridge.pages[2] = page_with(
        {"id": 4, "role": "searchbox", "name": "Search", "input": "search"},
        {"id": 6, "role": "textbox", "name": "Password", "input": "password", "secret": "password"},
        {"id": 7, "role": "textbox", "name": "Add a comment", "input": "text"},
    )
    with pytest.raises(PlanError, match="yours"):
        pages.act.plan(step="type", target="password", text="hunter2")
    with pytest.raises(PlanError, match="type them yourself"):
        pages.act.plan(step="type", target="search", text="call me on 9845012345")
    searched = pages.act.plan(step="type", target="search", text="usb c hub", submit=True)
    assert searched.changes[0].irreversible == ""  # sending a search publishes nothing
    commented = pages.act.plan(step="type", target="comment", text="nice", submit=True)
    assert commented.changes[0].irreversible  # Enter in any other field may send it


def test_nothing_is_pressed_when_the_page_changed_since_the_yes(bridge):
    bridge.pages[2] = page_with({"id": 3, "role": "button", "name": "Sign in"})
    plan = pages.act.plan(step="click", target="sign in")
    bridge.pages[2] = page_with({"id": 3, "role": "button", "name": "Delete account"})
    result = pages.act.apply(plan, journal=None, trace_id="t")
    assert result["done"] == [] and "changed" in result["skipped"][0]["reason"]
    assert not any(command == "act" for command, _ in bridge.asked)
    assert not check(result, {"step": "click"}).passed


def test_a_tab_is_switched_to_by_its_name(bridge):
    plan = pages.act.plan(step="tab", target="gmail")
    assert "Inbox (3) - Gmail" in plan.changes[0].describe()
    result = pages.act.apply(plan, journal=None, trace_id="t")
    assert ("activate", {"tab": 3}) in bridge.asked and check(result, {"step": "tab"}).passed


def test_going_back_and_scrolling_reach_the_page_in_its_own_tab(bridge):
    back = pages.act.plan(step="back")
    assert "go back" in back.changes[0].describe()
    assert check(pages.act.apply(back, journal=None, trace_id="t"), {"step": "back"}).passed
    assert ("back", {"tab": 2}) in bridge.asked
    down = pages.act.plan(step="scroll", direction="bottom")
    pages.act.apply(down, journal=None, trace_id="t")
    assert ("act", {"tab": 2, "command": {"kind": "scroll", "direction": "bottom"}}) in bridge.asked


class Gallery(FakeBridge):
    """The person is on the Chrome Web Store, which Chrome lets no extension script (2026-10-25:
    Chrome answered "The extensions gallery cannot be scripted.")."""

    def ask(self, command, /, timeout=15.0, **args):
        if command == "snapshot":
            self.asked.append((command, args))
            raise browserbridge.BridgeError("The extensions gallery cannot be scripted.")
        return super().ask(command, timeout=timeout, **args)


def test_a_page_browsers_let_no_extension_read_is_said_plainly(monkeypatch):
    store = {"tab": 4, "title": "Chrome Web Store", "url": "https://chromewebstore.google.com/",
             "last": 250}  # fmt: skip
    monkeypatch.setattr(pages, "connect", lambda prefer=None: Gallery([OWN_PAGE, store], {}))
    with pytest.raises(PlanError, match=r"chromewebstore\.google\.com.* no extension"):
        pages.act.plan(step="click", target="add to chrome")


def test_the_bridge_not_set_up_or_a_browser_without_it_is_said(monkeypatch):
    def refused(prefer=None):
        raise browserbridge.BridgeError(
            "the browser bridge is not set up: run vesper browser setup"
        )

    monkeypatch.setattr(pages, "connect", refused)
    with pytest.raises(PlanError, match="vesper browser setup"):
        pages.act.plan(step="back")
    with pytest.raises(PlanError, match="Chrome, Edge, Comet"):
        pages.act.plan(step="back", browser="firefox")
