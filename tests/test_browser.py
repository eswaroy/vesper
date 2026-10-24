"""Browser actions (2026-10-16, feature 7 of documents/jarvis-features.md): browser.open_url,
browser.search, browser.read_page, and the rule that a press that may publish or send is never
pre-approved (ui.act).

No browser opens and no window is read: the launch is recorded, the desktop is a fake injected
through ``desktop.backend``, and nothing reaches the network."""

import pytest

from vesper.capabilities.actions import browser, desktop, ui
from vesper.capabilities.actions.desktop import Control, Window
from vesper.capabilities.actions.filesystem import PlanError
from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.registry import Registry
from vesper.capabilities.tools import browser as page_tool
from vesper.core import browserwords
from vesper.core.enums import SideEffectLevel
from vesper.safety.confirm import decide, settle
from vesper.safety.side_effects import classify, combine

CHROME = Window(201, "Rust lifetimes - Google Chrome", "chrome.exe", 21)
EDGE = Window(202, "Weather - Microsoft\u200b Edge", "msedge.exe", 22)
EXCEL = Window(203, "Book1 - Excel", "excel.exe", 23)
TEAMS = Window(204, "Chat | Microsoft Teams", "ms-teams.exe", 24)


@pytest.fixture(scope="module")
def registry():
    return Registry.load()


@pytest.fixture
def launched(monkeypatch):
    opened = []
    monkeypatch.setattr(browser, "_launch", lambda address, program: opened.append(
        (address, program)))  # fmt: skip
    return opened


# ------------------------------------------------------------------ reading the words
@pytest.mark.parametrize(("words", "address"), [
    ("open youtube.com", "https://youtube.com"),
    ("go to https://news.ycombinator.com/", "https://news.ycombinator.com/"),
    ("open github.com/pallets/flask in chrome", "https://github.com/pallets/flask"),
    ("visit www.bbc.co.uk.", "https://www.bbc.co.uk"),
    ("take me to docs.python.org/3/library/re.html please",
     "https://docs.python.org/3/library/re.html"),
    ("open the website example.org in my browser", "https://example.org"),
])  # fmt: skip
def test_an_address_to_open_is_read_from_the_words(words, address):
    assert browserwords.site(words) == address


@pytest.mark.parametrize("words", [
    "open notes.md", "open budget.xlsx", "open javascript:alert(1)",
    "open file:///C:/x.html", "open D:\\Work\\report.pdf", "open my downloads folder",
    "open https://user:pw@example.com", "read https://example.com", "open the pdf at example.com",
    "open youtubee", "open the report",
])  # fmt: skip
def test_never_an_address_that_was_not_written_or_named(words):
    """Since browser.open_url 1.1.0 (2026-10-24) a site may be named ("open youtube" is a
    catalogued site: tests/test_sites.py); anything else that was not written as an address
    still never becomes one."""
    assert browserwords.site(words) is None


@pytest.mark.parametrize(("words", "query", "engine"), [
    ("search for best pizza near me in my browser", "best pizza near me", "google"),
    ("google weather in chennai in chrome", "weather in chennai", "google"),
    ("open a google search for rust lifetimes", "rust lifetimes", "google"),
    ("search youtube for lofi beats", "lofi beats", "youtube"),
    ("find cat videos on youtube", "cat videos", "youtube"),
    ("look up python docs on bing in edge", "python docs", "bing"),
    ("in chrome, search for new laptops", "new laptops", "google"),
    ("look up life on the edge in my browser", "life on the edge", "google"),
])  # fmt: skip
def test_a_search_in_the_browser_is_read_with_its_engine(words, query, engine):
    assert browserwords.search(words) == browserwords.Search(query, engine)


@pytest.mark.parametrize("words", [
    "search the web for llama recipes",  # web.search's: the results come back to vesper
    "google how to tie a tie",
    "search my documents for the invoice in my browser",  # the owner's own things, never
    "find my keys",
])  # fmt: skip
def test_not_a_search_in_the_browser(words):
    assert browserwords.search(words) is None


@pytest.mark.parametrize(("words", "named"), [
    ("open github.com in chrome", "chrome"), ("search for x in microsoft edge", "edge"),
    ("open example.org in my browser", "default"), ("open example.org", "default"),
    ("search for life on the edge in firefox", "firefox"),
])  # fmt: skip
def test_the_browser_is_the_one_the_words_say(words, named):
    assert browserwords.browser(words) == named


@pytest.mark.parametrize(("words", "asked"), [
    ("read the page in my browser", True), ("read this web page", True),
    ("what does the page in chrome say", True), ("read me the article I have open", True),
    ("what's on this tab", True), ("read page 3", False), ("read the page", False),
    ("read the page at https://example.com", False), ("summarize the page in my browser", False),
])  # fmt: skip
def test_reading_the_page_open_in_the_browser_is_asked_for_in_words(words, asked):
    assert (browserwords.page(words) is not None) is asked


# ------------------------------------------------------------------ opening an address
def test_an_address_opens_in_the_default_browser(launched):
    plan = browser.open_url.plan(url="https://example.org/a?b=1")
    assert plan.program is None and plan.changes[0].operation == "open"
    assert plan.changes[0].describe() == "https://example.org/a?b=1 in your default browser"
    result = browser.open_url.apply(plan, journal=None, trace_id="t")
    assert launched == [("https://example.org/a?b=1", None)]
    assert result["planned"] == 1 and result["skipped"] == []
    assert result["opened"][0]["address"] == "https://example.org/a?b=1"


@pytest.mark.parametrize(("url", "problem"), [
    ("javascript:alert(1)", "only http and https"),
    ("file:///C:/secrets.txt", "only http and https"),
    ("https://user:pw@example.com", "user name or password"),
    ("https://example.com/cb?token=abc123def456", "token"),
    ("", "say which address"),
])  # fmt: skip
def test_what_is_never_opened(url, problem):
    with pytest.raises(PlanError, match=problem):
        browser.open_url.plan(url=url)


def test_a_named_browser_from_windows_own_records_or_refused(monkeypatch, tmp_path, launched):
    from vesper.capabilities.actions import apps

    chrome = tmp_path / "chrome.exe"
    monkeypatch.setattr(apps, "resolve_application_name",
                        lambda name: "chrome" if name == "chrome" else None)  # fmt: skip
    monkeypatch.setattr(apps, "application_path", lambda key: chrome if key == "chrome" else None)
    monkeypatch.setattr(apps, "forgotten_apps", lambda: set())
    plan = browser.open_url.plan(url="https://example.org", browser="chrome")
    assert plan.program == chrome
    browser.open_url.apply(plan, journal=None, trace_id="t")
    assert launched == [("https://example.org", chrome)]
    with pytest.raises(PlanError, match="Firefox is not installed"):
        browser.open_url.plan(url="https://example.org", browser="firefox")
    monkeypatch.setattr(apps, "forgotten_apps", lambda: {"chrome"})
    with pytest.raises(PlanError, match="forget Chrome"):
        browser.open_url.plan(url="https://example.org", browser="chrome")


def test_checked_again_when_it_opens(monkeypatch, launched):
    plan = browser.open_url.plan(url="https://example.org")

    def gone(**params):
        raise PlanError("Chrome is not installed on this machine")

    monkeypatch.setattr(browser.open_url, "plan", gone)
    result = browser.open_url.apply(plan, journal=None, trace_id="t")
    assert launched == [] and result["opened"] == []
    assert "not installed" in result["skipped"][0]["reason"]


# ------------------------------------------------------------------ a search in the browser
def test_a_search_opens_the_engines_own_results_page(launched):
    plan = browser.search.plan(query="rust lifetimes", engine="google")
    assert plan.address == "https://www.google.com/search?q=rust+lifetimes"
    shown = plan.changes[0].describe()
    assert shown == 'a Google search for "rust lifetimes" in your default browser'
    browser.search.apply(plan, journal=None, trace_id="t")
    assert launched == [("https://www.google.com/search?q=rust+lifetimes", None)]
    youtube = browser.search.plan(query="lofi beats", engine="youtube")
    assert youtube.address == "https://www.youtube.com/results?search_query=lofi+beats"


def test_personal_words_never_go_to_a_search_engine():
    with pytest.raises(PlanError, match="look personal"):
        browser.search.plan(query="my divorce lawyer near me")
    with pytest.raises(PlanError, match="Google, Bing, DuckDuckGo, YouTube, or a site"):
        browser.search.plan(query="x", engine="altavista")


def test_what_leaves_is_shown():
    assert browser.open_url_egress(url="https://example.org/x") == [
        ("the address https://example.org/x, opened by your default browser", "example.org")
    ]
    assert browser.search_egress(query="rust", engine="youtube", browser="edge") == [
        ('the words "rust", searched by Edge', "www.youtube.com")]  # fmt: skip


# ------------------------------------------------------------------ reading the page
class PageDesktop:
    def __init__(self, front=CHROME, windows=(CHROME, EDGE), text="Hello page.", address=""):
        self.front, self._windows, self.text, self.address = front, list(windows), text, address
        self.read = []

    def foreground(self):
        return self.front

    def windows(self):
        return list(self._windows)

    def page_text(self, window, limit):
        self.read.append((window.handle, limit))
        return self.text[:limit], self.address


@pytest.fixture
def pages(monkeypatch):
    fake = PageDesktop(address="https://doc.rust-lang.org/book/")
    monkeypatch.setattr(desktop, "backend", fake)
    return fake


def test_the_page_in_front_is_read_with_its_title_and_address(pages):
    result = page_tool.read_page()
    assert pages.read == [(CHROME.handle, page_tool.MAX_CHARACTERS + 1)]
    assert result["title"] == "Rust lifetimes" and result["browser"] == "chrome"
    assert result["address"] == "https://doc.rust-lang.org/book/"
    assert result["text"] == "Hello page." and result["words"] == 2 and result["cut"] is False


def test_the_frontmost_browser_when_another_app_is_in_front_or_the_one_named(pages):
    pages.front = EXCEL
    pages._windows = [EXCEL, EDGE, CHROME]
    page_tool.read_page()
    assert pages.read[-1][0] == EDGE.handle
    page_tool.read_page(browser="chrome")
    assert pages.read[-1][0] == CHROME.handle
    pages._windows = [EXCEL]
    with pytest.raises(PreconditionError, match="no browser window is open"):
        page_tool.read_page()


def test_a_long_page_is_cut_and_said_to_be_and_secrets_are_masked(pages):
    pages.text = "word " * 10_000 + "card 4111 1111 1111 1111 here"
    result = page_tool.read_page()
    assert result["cut"] is True and result["characters"] <= page_tool.MAX_CHARACTERS
    pages.text = "Pay with 4111 1111 1111 1111 today."
    assert "4111" not in page_tool.read_page()["text"]
    assert page_tool.read_page()["excerpt"].startswith("Pay with")


def test_an_empty_page_says_why(pages):
    pages.text = "  \n "
    with pytest.raises(PreconditionError, match="no text to read"):
        page_tool.read_page()


# ------------------------------------------------------------------ never auto-post (ui.act)
class ActDesktop:
    def __init__(self, front, controls):
        self.front, self._controls = front, controls

    def foreground(self):
        return self.front

    def windows(self):
        return [self.front]

    def controls(self, window, limit):
        return list(self._controls)

    def minimized(self, window):
        return False


@pytest.fixture
def act_on(monkeypatch):
    def install(window, *names):
        fake = ActDesktop(window, [Control(name, "Button") for name in names])
        monkeypatch.setattr(desktop, "backend", fake)
        monkeypatch.setattr(desktop, "WAIT_S", 0.0)
        monkeypatch.setattr(desktop, "_POLL_S", 0.0)
        return fake

    return install


def gate(registry, plan, words="click post"):
    spec = registry.get("ui.act")
    return decide(spec, combine(classify(words), spec.side_effects), plan.params,
                  changes=plan.changes)  # fmt: skip


@pytest.mark.parametrize("name", ["Post", "Send", "Reply all", "Submit", "Publish",
                                  "Place your order", "Buy now", "Tweet", "Comment"])  # fmt: skip
def test_a_press_that_may_publish_or_send_is_never_pre_approved(registry, act_on, name):
    act_on(CHROME, name)
    plan = ui.act.plan([{"op": "click", "target": name, "kind": "Button"}], CHROME.handle, "chrome")
    decision = gate(registry, plan)
    assert decision.always and decision.level is SideEffectLevel.IRREVERSIBLE
    assert any("cannot be taken back" in reason for reason in decision.reasons)
    assert settle(decision, pre_approved=True, ask=lambda d: None) == (False, "no_terminal")
    assert settle(decision, pre_approved=False, ask=lambda d: True, entry_point="voice")[1] == (
        "not_by_voice"
    )


def test_typing_then_enter_in_a_browser_or_a_chat_app_is_sending(registry, act_on):
    steps = [{"op": "type", "text": "hello team"}, {"op": "key", "key": "enter"}]
    for window in (CHROME, TEAMS):
        act_on(window)
        decision = gate(registry, ui.act.plan(steps, window.handle, window.app),
                        words="type hello team and press enter")  # fmt: skip
        assert decision.always and decision.level is SideEffectLevel.IRREVERSIBLE


def test_an_ordinary_press_or_enter_in_excel_still_asks_as_before(registry, act_on):
    act_on(CHROME, "Insert", "Back")
    plan = ui.act.plan([{"op": "click", "target": "Back", "kind": "Button"}], CHROME.handle,
                       "chrome")  # fmt: skip
    decision = gate(registry, plan, words="click back")
    assert decision.required and not decision.always
    act_on(EXCEL)
    steps = [{"op": "type", "text": "42"}, {"op": "key", "key": "enter"}]
    decision = gate(registry, ui.act.plan(steps, EXCEL.handle, "excel"), words="type 42")
    assert not decision.always and decision.level is not SideEffectLevel.IRREVERSIBLE


# ------------------------------------------------------------------ the checks
def test_the_checks_hold_what_was_opened_to_what_was_asked():
    from vesper.verify.checks.actions import browser_opened_as_asked
    from vesper.verify.checks.lookup import page_was_read

    opened = {"planned": 1, "skipped": [],
              "opened": [{"operation": "open", "address": "https://example.org"}]}  # fmt: skip
    assert browser_opened_as_asked(opened, {"url": "https://example.org"}, None).passed
    assert not browser_opened_as_asked(opened, {"url": "https://other.org"}, None).passed
    searched = {"planned": 1, "skipped": [], "opened": [
        {"operation": "open", "address": "https://www.google.com/search?q=rust"}]}  # fmt: skip
    assert browser_opened_as_asked(searched, {"query": "rust", "engine": "google"}, None).passed
    assert not browser_opened_as_asked(searched, {"query": "go", "engine": "google"}, None).passed
    assert not browser_opened_as_asked({"planned": 1, "skipped": [], "opened": []},
                                       {"url": "https://example.org"}, None).passed  # fmt: skip

    read = {"title": "T", "address": "", "browser": "chrome", "excerpt": "Hi.", "text": "Hi.",
            "characters": 3, "words": 1, "cut": False}  # fmt: skip
    assert page_was_read(read, {}, None).passed
    assert not page_was_read({**read, "words": 7}, {}, None).passed
    assert not page_was_read({**read, "text": ""}, {}, None).passed


def test_spoken_the_page_title_and_its_opening():
    from vesper.core.voice import spoken_result

    result = {"title": "Rust lifetimes", "excerpt": "Lifetimes name scopes. ...", "words": 3,
              "text": "Lifetimes name scopes. And more.", "characters": 32}  # fmt: skip
    assert spoken_result(result) == "Rust lifetimes. Lifetimes name scopes."
