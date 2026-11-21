"""The browser extension's capabilities (2026-11-21, the extension at its fullest;
documents/browser-extension.md): tidying and reopening tabs through the undo journal, sets of
tabs kept by name, watching a page for a change or a price, finding a page read before, and the
task loop's bar with Stop, its request id and the files it downloaded.

The browser is a stand-in (the bridge's own commands, answered from a list of tabs); pages are
recorded text; every store is scratch (conftest). Nothing opens, nothing leaves.
"""

import json
from datetime import datetime, timedelta

import pytest

from vesper.capabilities.actions import tabs as tabs_action
from vesper.capabilities.actions.filesystem import PlanError
from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.tools import browsing as recall_tool
from vesper.capabilities.tools import pagewatch as watch_tool
from vesper.capabilities.tools import tabsets as tabsets_tool
from vesper.core import (
    browserbridge,
    browsingwords,
    tabwords,
    taskloop,
    watchwords,
)
from vesper.memory import browsing, pagewatch, tabsets
from vesper.safety.undo import UndoJournal
from vesper.verify.checks import browserext
from vesper.verify.contract import CheckContext


def tab(number, url, *, title="", window=1, index=None, last=0.0, active=False, pinned=False,
        group=-1, incognito=False):  # fmt: skip
    return {"tab": number, "url": url, "title": title or url, "window": window,
            "index": number if index is None else index, "last": last, "active": active,
            "pinned": pinned, "group": group, "incognito": incognito}  # fmt: skip


class FakeBrowser:
    """The extension's tab commands over a list of tabs, as background.js answers them."""

    def __init__(self, tabs=(), *, connected=True):
        self.tabs = [dict(t) for t in tabs]
        self.asked: list[tuple[str, dict]] = []
        self.connected = connected
        self.downloads: list = []
        self._next = 500

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def close(self):
        pass

    def ask(self, name, /, timeout=15.0, **args):
        self.asked.append((name, args))
        if name == "tabs":
            return [dict(t) for t in self.tabs]
        if name == "close":
            wanted = set(args["tabs"])
            closed = [t["tab"] for t in self.tabs if t["tab"] in wanted]
            self.tabs = [t for t in self.tabs if t["tab"] not in wanted]
            return {"closed": closed}
        if name == "open":
            self._next += 1
            self.tabs.append(tab(self._next, args["url"], index=len(self.tabs), last=9e9))
            return {"tab": self._next, "url": args["url"]}
        if name == "group":
            for t in self.tabs:
                if t["tab"] in args["tabs"]:
                    t["group"] = 77
            return {"group": 77}
        if name == "ungroup":
            for t in self.tabs:
                if t["tab"] in args["tabs"]:
                    t["group"] = -1
            return {}
        if name == "downloads":
            return self.downloads
        raise AssertionError(name)


@pytest.fixture
def browser(monkeypatch):
    found = FakeBrowser()

    def connect(*_, **__):
        if not found.connected:
            raise browserbridge.BridgeError("no browser has vesper's extension connected")
        return found

    monkeypatch.setattr(browserbridge, "connect", connect)
    return found


@pytest.fixture
def journal(tmp_path):
    with UndoJournal(tmp_path / "undo", trash=lambda p: None) as opened:
        yield opened


def passes(name, result):
    found = getattr(browserext, name)(result, {}, CheckContext(spec=None))
    return found.passed, found.reason


# ------------------------------------------------------------------ the words
@pytest.mark.parametrize(("words", "op"), [
    ("close my duplicate tabs", {"op": "duplicates"}),
    ("close duplicate tabs.", {"op": "duplicates"}),
    ("get rid of the duplicated browser tabs", {"op": "duplicates"}),
    ("group my tabs by site", {"op": "group"}),
    ("organise the tabs", {"op": "group"}),
    ("tidy up my tabs", {"op": "tidy"}),
    ("declutter my browser tabs", {"op": "tidy"}),
    ("close all the youtube tabs", {"op": "close_site", "site": "youtube"}),
    ("close my tabs from reddit.com", {"op": "close_site", "site": "reddit.com"}),
    ("close every github tab", {"op": "close_site", "site": "github"}),
])  # fmt: skip
def test_what_to_do_with_the_tabs_is_read_by_rule(words, op):
    assert tabwords.tidy_asked(words) == op


@pytest.mark.parametrize("words", [
    "close the other tabs in excel", "close duplicate rows in this sheet",
    "group my photos by date", "close all the windows", "tidy my desktop", "close the tab",
    "close my old tabs", "how do I close duplicate tabs", "close the excel tab", "close every tab",
])  # fmt: skip
def test_words_about_something_else_are_not_a_tab_change(words):
    assert tabwords.tidy_asked(words) is None


def test_a_set_is_named_by_the_words_and_never_by_the_browsers_own_reopening():
    assert tabwords.save_asked("save my tabs as atlas research") == "atlas research"
    assert tabwords.save_asked('keep these tabs under "kv cache"') == "kv cache"
    assert tabwords.save_asked("save my tabs") is None
    assert tabwords.open_asked("open my atlas research tabs") == "atlas research"
    assert tabwords.open_asked("restore the tab set called weekend") == "weekend"
    assert tabwords.open_asked("reopen the last closed tab") is None
    assert tabwords.open_asked("open a new tab") is None


@pytest.mark.parametrize(("words", "kind", "threshold", "currency"), [
    ("watch https://example.com/pricing for changes", "change", None, ""),
    ("keep an eye on https://example.com/status", "change", None, ""),
    ("tell me when https://example.com/jobs changes", "change", None, ""),
    ("tell me when the price on https://www.amazon.in/dp/B0CX drops below ₹54,999",
     "below", 54999.0, "₹"),
    ("watch the price of https://shop.example.com/item until it is under $40", "below", 40.0,
     "$"),
    ("alert me when the price of https://shop.example.com/x falls below 1,250 rupees", "below",
     1250.0, "₹"),
])  # fmt: skip
def test_a_watch_is_read_from_a_written_address(words, kind, threshold, currency):
    found = watchwords.watch_asked(words)
    assert found is not None
    assert (found["kind"], found["threshold"], found["currency"]) == (kind, threshold, currency)
    assert found["url"].startswith("https://")


@pytest.mark.parametrize("words", [
    "watch a movie", "watch my downloads folder for new pdfs", "watch releases of vllm/vllm",
    "tell me when my reminder is due", "watch amazon for changes",
    "watch https://a.example.com and https://b.example.com for changes",
    "stop watching https://example.com",
])  # fmt: skip
def test_no_address_two_addresses_or_another_thing_watched_is_not_a_watch(words):
    assert watchwords.watch_asked(words) is None


def test_stopping_and_listing_watches_are_read_by_rule():
    assert watchwords.stop_asked("stop watching 3") == "3"
    assert watchwords.stop_asked("stop watching number 12.") == "12"
    assert watchwords.stop_asked("stop watching https://example.com/jobs") == (
        "https://example.com/jobs"
    )
    assert watchwords.stop_asked("stop watching tv") is None
    assert watchwords.list_asked("what pages am I watching") == "watching"
    assert watchwords.list_asked("show my watched pages") == "watching"
    assert watchwords.list_asked("what am I watching on netflix") is None


@pytest.mark.parametrize(("words", "topic"), [
    ("the article I read about LoRA last week", "LoRA"),
    ("what was that blog post I saw on vector databases", "vector databases"),
    ("pages I visited about kv cache yesterday", "kv cache"),
    ("what did I read online about rust", "rust"),
    ("what did I read online yesterday", ""),
])  # fmt: skip
def test_a_page_read_before_is_asked_for_with_a_reading_and_a_web_word(words, topic):
    found = browsingwords.asked(words)
    assert found is not None and found["topic"] == topic


@pytest.mark.parametrize("words", [
    "the paper I read about attention", "what did I ask you about rust", "read this article",
    "summarize this page", "what is a blog post", "what did I decide about the database",
])  # fmt: skip
def test_the_library_past_conversations_and_reading_now_are_not_browsing_memory(words):
    assert browsingwords.asked(words) is None


# ------------------------------------------------------------------ tidying tabs
TABS = [
    tab(1, "https://github.com/a/b", window=1, last=10.0),
    tab(2, "https://github.com/a/b#readme", window=1, last=50.0, active=True),
    tab(3, "https://github.com/c/d", window=1, last=5.0),
    tab(4, "https://www.youtube.com/watch?v=1", window=1, last=4.0),
    tab(5, "https://m.youtube.com/watch?v=2", window=2, last=3.0),
    tab(6, "https://www.youtube.com/watch?v=1", window=2, last=2.0, pinned=True),
    tab(7, "https://notyoutube.com/", window=2, last=1.0),
]


def test_a_duplicate_is_closed_and_the_one_in_front_most_recently_stays():
    plan = tabs_action.plan_tidy({"op": "duplicates"}, TABS)
    assert [(c.operation, c.tabs) for c in plan.changes] == [("close", (1,))]
    # Tab 6 is pinned: never closed, so tab 4 is not counted its duplicate either.
    assert plan.as_trace_detail() == {"tabs": {"asked": "duplicates", "changes": {"close": 1}}}


def test_a_sites_tabs_are_closed_but_never_a_pinned_one_or_a_lookalike_name():
    plan = tabs_action.plan_tidy({"op": "close_site", "site": "youtube"}, TABS)
    assert sorted(c.tabs[0] for c in plan.changes) == [4, 5]
    with pytest.raises(PlanError, match="no tab of vimeo"):
        tabs_action.plan_tidy({"op": "close_site", "site": "vimeo"}, TABS)


def test_grouping_puts_two_loose_tabs_of_a_site_in_one_window_together():
    plan = tabs_action.plan_tidy({"op": "group"}, TABS)
    assert [(c.operation, c.label, c.tabs) for c in plan.changes] == [
        ("group", "github.com", (1, 2, 3)),
    ]
    grouped = [dict(t, group=3) if t["tab"] in (1, 2) else t for t in TABS]
    with pytest.raises(PlanError, match="no site has two loose tabs"):
        tabs_action.plan_tidy({"op": "group"}, grouped)


def test_tidying_closes_the_duplicate_first_and_groups_what_is_left():
    plan = tabs_action.plan_tidy({"op": "tidy"}, TABS)
    assert [(c.operation, c.tabs) for c in plan.changes] == [("close", (1,)),
                                                             ("group", (2, 3))]  # fmt: skip


def test_a_large_tidy_makes_sixty_changes_closes_first_and_says_the_rest_wait(browser, journal):
    many = [tab(n, f"https://site{n % 30}.example/", last=float(n)) for n in range(1, 101)]
    plan = tabs_action.plan_tidy({"op": "tidy"}, many)
    assert len(plan.changes) == tabs_action.MAX_CHANGES and plan.left == 10
    assert {c.operation for c in plan.changes} == {"close"}  # 70 closes; the rest wait
    browser.tabs = many
    result = tabs_action.tidy_tabs.apply(plan, journal=journal, trace_id="t-many")
    assert result["left"] == 10 and result["done"].endswith("10 more changes next time: ask again.")


def test_nothing_to_tidy_is_said_never_an_empty_change():
    with pytest.raises(PlanError, match="no tab is open twice"):
        tabs_action.plan_tidy({"op": "duplicates"}, [tab(1, "https://a.example/")])


def test_the_plan_reads_web_tabs_only(browser):
    browser.tabs = [*TABS, tab(8, "http://127.0.0.1:47613/"), tab(9, "chrome://settings/"),
                    tab(10, "https://github.com/a/b", incognito=True, last=99.0)]  # fmt: skip
    plan = tabs_action.tidy_tabs.plan("close my duplicate tabs")
    # vesper's own page, a browser page and a private window's tab are never in it.
    assert [c.tabs for c in plan.changes] == [(1,)]


def test_a_tidy_is_made_through_the_journal_and_undo_opens_the_tab_again(browser, journal):
    browser.tabs = [dict(t) for t in TABS]
    plan = tabs_action.tidy_tabs.plan("tidy my tabs")
    result = tabs_action.tidy_tabs.apply(plan, journal=journal, trace_id="t-tidy")
    assert result["counts"] == {"close": 1, "group": 1} and result["planned"] == 2
    assert result["done"].startswith("Closed 1 tab; made 1 group.")
    assert passes("tabs_changed_as_planned", result)[0]
    assert [t["tab"] for t in browser.tabs if t["group"] == 77] == [2, 3]
    assert 1 not in [t["tab"] for t in browser.tabs]
    rows = journal.remote_entries("t-tidy")
    assert [(r.service, r.operation, r.status, r.reversible) for r in rows] == [
        ("browser", "cancel", "done", True),
        ("browser", "update", "done", True),
    ]
    undone = journal.undo("t-tidy")
    assert all(u.reversed for u in undone), [u.reason for u in undone]
    assert any(t["url"] == "https://github.com/a/b" for t in browser.tabs)
    assert not [t for t in browser.tabs if t["group"] == 77]


def test_undo_is_refused_while_the_browser_is_away_and_when_the_page_is_open_again(
    browser, journal
):
    browser.tabs = [tab(1, "https://a.example/x"), tab(2, "https://a.example/x", active=True)]
    plan = tabs_action.tidy_tabs.plan("close my duplicate tabs")
    tabs_action.tidy_tabs.apply(plan, journal=journal, trace_id="t-away")
    browser.connected = False
    (first,) = journal.undo("t-away")
    assert not first.reversed and "not connected" in first.reason
    browser.connected = True
    browser.tabs.append(tab(3, "https://a.example/x#top"))
    (second,) = journal.undo("t-away")
    assert not second.reversed and "open again already" in second.reason


@pytest.mark.parametrize(("reopened_by_hand", "undone"), [(0, 2), (1, 1), (2, 0)])
def test_undo_gives_a_page_back_the_tabs_it_had_never_more(browser, journal, reopened_by_hand,
                                                            undone):  # fmt: skip
    browser.tabs = [
        tab(1, "https://a.example/x"),
        tab(2, "https://a.example/x"),
        tab(3, "https://a.example/x", active=True),
        tab(4, "https://b.example/"),
    ]
    plan = tabs_action.tidy_tabs.plan("close my duplicate tabs")
    assert [(c.tabs, c.left_open, c.closed_with) for c in plan.changes] == [
        ((1,), 1, 2),
        ((2,), 1, 2),
    ]
    tabs_action.tidy_tabs.apply(plan, journal=journal, trace_id="t-three")
    for number in range(reopened_by_hand):
        browser.tabs.append(tab(10 + number, "https://a.example/x"))
    results = journal.undo("t-three")
    assert sum(r.reversed for r in results) == undone
    assert sum(t["url"] == "https://a.example/x" for t in browser.tabs) == 3


def test_a_check_finds_a_change_without_its_journal_row():
    ok = {"applied": [{"operation": "close", "undo_id": 4, "status": "done", "reversible": True,
                       "tabs": 1}], "planned": 1, "counts": {"close": 1}}  # fmt: skip
    assert passes("tabs_changed_as_planned", ok)[0]
    assert not passes("tabs_changed_as_planned", {**ok, "planned": 2})[0]
    missing = {**ok, "applied": [{**ok["applied"][0], "undo_id": None}]}
    assert not passes("tabs_changed_as_planned", missing)[0]


# ------------------------------------------------------------------ sets of tabs
def test_saving_keeps_the_window_in_front_in_its_order_web_pages_only(browser):
    browser.tabs = [
        tab(1, "https://arxiv.org/abs/1", window=1, index=2, last=10.0),
        tab(2, "https://huggingface.co/x", window=1, index=0, last=90.0),
        tab(3, "http://127.0.0.1:47613/", window=1, index=1, last=95.0),
        tab(4, "https://example.org/other-window", window=2, index=0, last=20.0),
        tab(5, "https://private.example/", window=1, index=3, last=99.0, incognito=True),
    ]
    result = tabsets_tool.save("save my tabs as atlas research")
    assert result["saved"] == "atlas research" and result["replaced"] is False
    assert result["tabs"] == ["https://huggingface.co/x", "https://arxiv.org/abs/1"]
    assert passes("tabset_kept", result)[0]
    again = tabsets_tool.save("save my tabs as Atlas  Research")
    assert again["replaced"] is True and again["tabset_id"] == result["tabset_id"]


def test_nothing_to_save_and_no_name_are_said(browser):
    browser.tabs = [tab(1, "chrome://newtab/")]
    with pytest.raises(PreconditionError, match="no web page is open"):
        tabsets_tool.save("save my tabs as empty")
    with pytest.raises(PreconditionError, match="say the name"):
        tabsets_tool.save("save my tabs")


def test_a_saved_set_opens_each_tab_once_and_undo_closes_only_what_is_unchanged(browser, journal):
    with tabsets.TabSetStore(key=tabsets.store_key()) as store:
        store.save("weekend", [{"url": "https://a.example/1", "title": "One"},
                               {"url": "https://b.example/2", "title": "Two"}])  # fmt: skip
    plan = tabs_action.open_tab_set.plan("open my weekend tabs")
    assert [c.describe() for c in plan.changes] == [
        "open https://a.example/1 in a new tab",
        "open https://b.example/2 in a new tab",
    ]
    result = tabs_action.open_tab_set.apply(plan, journal=journal, trace_id="t-open")
    assert result["counts"] == {"open": 2} and passes("tabs_changed_as_planned", result)[0]
    opened = [t for t in browser.tabs if t["url"].endswith(("/1", "/2"))]
    assert len(opened) == 2
    # The owner moved the second tab on to another page: undo leaves it open.
    opened[1]["url"] = "https://elsewhere.example/"
    results = journal.undo("t-open")
    assert sorted(r.reversed for r in results) == [False, True]
    assert any("moved on" in r.reason for r in results if not r.reversed)
    assert [t["url"] for t in browser.tabs] == ["https://elsewhere.example/"]
    open_calls = [a for name, a in browser.asked if name == "open"]
    assert all(a.get("trace") == "t-open" for a in open_calls)


def test_a_set_not_saved_names_the_ones_that_are(browser):
    with tabsets.TabSetStore(key=tabsets.store_key()) as store:
        store.save("atlas", [{"url": "https://a.example/", "title": ""}])
    with pytest.raises(PlanError, match=r"no set of tabs is saved as 'beach'.*saved: atlas"):
        tabs_action.open_tab_set.plan("open my beach tabs")


def test_forget_reaches_a_saved_set_by_its_result(browser):
    from vesper.safety import derived

    with tabsets.TabSetStore(key=tabsets.store_key()) as store:
        kept, _ = store.save("forget me", [{"url": "https://a.example/", "title": ""}])
    removed = derived._remove_tabsets(tabsets.default_path(), [json.dumps({"tabset_id": kept.id})],
                                      None)  # fmt: skip
    assert removed == 1
    with tabsets.TabSetStore(key=tabsets.store_key()) as store:
        assert store.get("forget me") is None


# ------------------------------------------------------------------ watching a page
def test_prices_are_read_with_their_currency_in_the_pages_order():
    text = ("Deal: ₹52,999 (M.R.P. Rs. 1,23,456)\nUS$ 12 shipping, or $40.50 express; €9,99,"
            " €1.234,56 or £1,299.00. 100 200 people")  # fmt: skip
    assert watch_tool.prices(text) == [("₹", 52999.0), ("₹", 123456.0), ("$", 12.0),
                                       ("$", 40.5), ("€", 9.99), ("€", 1234.56),
                                       ("£", 1299.0)]  # fmt: skip


def test_a_clock_or_a_counter_is_not_a_change():
    before = watch_tool.lines_of("\n".join(f"line {n}" for n in range(100)))
    one = watch_tool.lines_of("\n".join(f"line {n}" if n else "11:42" for n in range(100)))
    many = watch_tool.lines_of("\n".join(f"line {n}" if n > 9 else f"new {n}" for n in range(100)))
    assert watch_tool.changed(before, one) == 0
    assert watch_tool.changed(before, many) == 20


def page(*lines):
    return lambda url, **_: ("A page", "\n".join(lines))


def test_watching_keeps_a_baseline_and_says_how_to_switch_the_checks_on(monkeypatch):
    monkeypatch.setattr(watch_tool, "read", page("Jobs", "Engineer", "Designer"))
    result = watch_tool.watch("watch https://example.com/jobs for changes")
    assert result["kind"] == "change" and result["watching"] == "https://example.com/jobs"
    assert "vesper triggers enable attention.pagewatch" in result["said"]
    assert f'"stop watching {result["watch_id"]}"' in result["said"]
    assert passes("watch_kept", result)[0]
    assert watch_tool.watch_egress("watch https://example.com/jobs for changes") == [
        ("the address https://example.com/jobs (and any address it redirects to)", "example.com")
    ]


def test_a_price_watch_needs_a_price_on_the_page_and_says_when_it_already_is(monkeypatch):
    monkeypatch.setattr(watch_tool, "read", page("No prices here at all"))
    with pytest.raises(PreconditionError, match="no price written"):
        watch_tool.watch("tell me when the price on https://shop.example/x drops below 500")
    monkeypatch.setattr(watch_tool, "read", page("Now ₹52,999", "Was ₹59,999"))
    result = watch_tool.watch(
        "tell me when the price on https://shop.example/x drops below ₹54,999"
    )
    assert (result["price"], result["threshold"], result["currency"]) == (52999.0, 54999.0, "₹")
    assert result["said"].startswith("Watching shop.example: its first price is ₹52,999;")
    assert "It already is." in result["said"]


def stored(watch_id):
    with pagewatch.WatchStore(key=pagewatch.store_key()) as store:
        return store.get(watch_id)


def test_a_price_is_said_once_as_it_crosses_below_the_amount(monkeypatch):
    monkeypatch.setattr(watch_tool, "read", page("Price $60"))
    made = watch_tool.watch("watch the price of https://shop.example/item until it is under $50")
    said = []
    for moment, price in [(1, 55), (2, 49), (3, 45), (4, 58), (5, 47)]:
        found = watch_tool.check(stored(made["watch_id"]), now=moment,
                                 read_page=page(f"Price ${price}"))  # fmt: skip
        said.append(found and found["price"])
    assert said == [None, "$49", None, None, "$47"]
    assert stored(made["watch_id"]).checked == 5


def test_a_change_is_said_once_and_the_next_is_measured_from_it(monkeypatch):
    first = [f"row {n}" for n in range(20)]
    monkeypatch.setattr(watch_tool, "read", page(*first))
    made = watch_tool.watch("keep an eye on https://example.com/status")
    second = [*first[:15], "down", "degraded", "incident", "eta", "update"]
    found = watch_tool.check(stored(made["watch_id"]), now=10, read_page=page(*second))
    assert found == {"kind": "change", "host": "example.com", "lines": 10}
    assert watch_tool.check(stored(made["watch_id"]), now=20, read_page=page(*second)) is None


def test_a_page_that_cannot_be_read_is_tried_again_never_a_false_alarm(monkeypatch):
    monkeypatch.setattr(watch_tool, "read", page("a", "b", "c"))
    made = watch_tool.watch("keep an eye on https://example.com/status")

    def unreachable(url, **_):
        raise PreconditionError("the site did not answer")

    assert watch_tool.check(stored(made["watch_id"]), now=30, read_page=unreachable) is None
    assert stored(made["watch_id"]).checked == 30


def test_stopping_listing_and_forgetting_watches(monkeypatch):
    from vesper.safety import derived

    monkeypatch.setattr(watch_tool, "read", page("a", "b"))
    one = watch_tool.watch("watch https://one.example/ for changes")
    two = watch_tool.watch("watch https://two.example/ for changes")
    listed = watch_tool.watches("what pages am I watching")
    assert listed["count"] == 2 and passes("watches_listed", listed)[0]
    stopped = watch_tool.unwatch(f"stop watching {one['watch_id']}")
    assert stopped["stopped"] == ["https://one.example/"] and passes("watch_stopped", stopped)[0]
    stopped = watch_tool.unwatch("stop watching https://two.example/")
    assert stopped["said"] == "Stopped watching two.example."
    with pytest.raises(PreconditionError, match="no page is watched as 99"):
        watch_tool.unwatch("stop watching 99")
    assert watch_tool.watches("what pages am I watching")["said"] == "No page is watched."
    outputs = [json.dumps({"watch_id": two["watch_id"]})]
    removed = derived._remove_watches(pagewatch.default_path(), outputs, None)
    assert removed == 1 and stored(two["watch_id"]) is None


class Hub:
    def __init__(self):
        self.offered = []

    def offer(self, notice):
        self.offered.append(notice)
        return "n1"


def test_a_due_watch_becomes_a_notice_with_the_site_and_price_never_the_pages_words(
    monkeypatch,
):
    from vesper.core import attention_sources

    monkeypatch.setattr(watch_tool, "read", page("Price $60", "Secret plans inside"))
    made = watch_tool.watch("watch the price of https://shop.example/item until it is under $50")
    hub = Hub()
    later = stored(made["watch_id"]).checked + pagewatch.CHECK_EVERY_S + 1
    monkeypatch.setattr(watch_tool, "read", page("Price $45", "Secret plans inside"))
    assert attention_sources._pagewatch_scan(hub, later) == 1
    (notice,) = hub.offered
    assert notice.kind == "page.changed" and notice.facts == {"watch_id": made["watch_id"]}
    assert notice.display["body"] == "The price on shop.example is now $45, below your $50."
    assert "Secret" not in json.dumps(notice.display) and notice.source_trace_id is None
    # Read again at once: nothing is due, so nothing is read or said.
    assert attention_sources._pagewatch_scan(hub, later + 1) == 0


def test_with_no_watch_kept_the_source_reads_nothing():
    from vesper.core import attention_sources

    assert attention_sources._pagewatch_scan(Hub(), 1000.0) == 0
    assert not pagewatch.default_path().exists()


# ------------------------------------------------------------------ pages read before
def keep(url, title, body, *, at, sensitivity="NORMAL"):
    with browsing.BrowsingStore(key=browsing.store_key()) as store:
        return store.keep(url, "example.com", title, body, sensitivity=sensitivity,
                          trace_id=f"t-{url}", now=at)[0]  # fmt: skip


def test_with_nothing_kept_recall_says_how_to_switch_memory_on():
    result = recall_tool.recall("the article I read about LoRA last week")
    assert result["found"] == [] and "vesper browser memory on" in result["said"]


def test_a_page_read_is_found_by_its_words_and_the_day_named():
    noon = datetime.combine(datetime.now().date() - timedelta(days=1), datetime.min.time())
    yesterday = noon.replace(hour=12).timestamp()
    old = yesterday - 20 * 86400
    keep("https://example.com/lora", "LoRA explained", "Low-rank adapters " * 30, at=yesterday)
    keep("https://example.com/old-lora", "LoRA, older", "Low-rank adapters again " * 30, at=old)
    keep("https://example.com/rust", "Rust ownership", "Borrowing rules " * 30, at=yesterday)
    found = recall_tool.recall("pages I visited about LoRA yesterday")
    assert found["count"] == 1 and found["found"][0].startswith("LoRA explained (example.com,")
    assert passes("pages_recalled_from_memory", found)[0]
    both = recall_tool.recall("the article I read about LoRA")
    assert both["count"] == 2 and both["said"].startswith("2 pages you read")
    none = recall_tool.recall("the article I read about kubernetes yesterday")
    assert none["said"] == "I found no page you read about kubernetes then."


def test_a_private_pages_matching_line_is_never_shown():
    now = datetime.now().timestamp()
    keep("https://example.com/bank", "My statement", "statement balance " * 30, at=now,
         sensitivity="HIGH")  # fmt: skip
    found = recall_tool.recall("the page I read about statement")
    assert found["count"] == 1 and found["matched"] == []


def test_a_check_finds_a_page_listed_that_memory_does_not_hold():
    keep("https://example.com/a", "A", "words " * 60, at=datetime.now().timestamp())
    assert not passes("pages_recalled_from_memory", {"page_ids": [1, 999]})[0]


def test_memory_keeps_the_newest_pages_and_drops_those_past_the_cap_or_the_age(monkeypatch):
    monkeypatch.setattr(browsing, "MAX_PAGES", 3)
    now = datetime.now().timestamp()
    keep("https://example.com/ancient", "Ancient", "kv cache " * 30, at=now - 100 * 86400)
    for number in range(5):
        keep(f"https://example.com/{number}", f"Page {number}", "kv cache " * 30, at=now + number)
    with browsing.BrowsingStore(key=browsing.store_key()) as store:
        kept = store.find(["kv"], limit=10)
        assert sorted(p.title for p in kept) == ["Page 2", "Page 3", "Page 4"]
        assert all(p.snippet for p in kept)  # the matching line, made for the pages shown
        assert store.conn.execute("SELECT count(*) FROM pages_fts").fetchone()[0] == 3


# ------------------------------------------------------------------ the task loop
STEP_PAGE = {
    "url": "https://www.amazon.in/", "title": "Amazon.in", "challenge": False,
    "secret_fields": 0, "results": [], "text": "",
    "elements": [{"id": 4, "role": "searchbox", "name": "Search Amazon.in", "input": "search"}],
}  # fmt: skip
TASK = "go to amazon and search for usb c hub"


class TaskBrowser:
    def __init__(self, *, stopped=False, no_banner=False):
        self.asked, self.stopped, self.no_banner = [], stopped, no_banner

    def ask(self, name, /, timeout=15.0, **args):
        self.asked.append((name, args))
        if name == "banner":
            if self.no_banner:
                raise browserbridge.BridgeError("unknown command: banner")
            return {}
        if name == "snapshot":
            return STEP_PAGE
        if name == "act":
            if self.stopped:
                raise browserbridge.BridgeError(taskloop.OWNER_STOPPED + ": nothing more is done")
            reply = {"tab": 7, "url": STEP_PAGE["url"], "title": STEP_PAGE["title"]}
            return {"ok": True, **reply, "after": reply}
        if name == "open":
            return {"tab": 8, "url": args["url"], "title": "arXiv.org"}
        raise AssertionError(name)


def steps(*answers):
    replies = list(answers)
    return lambda request, page, history: taskloop.parse_step(replies.pop(0), request, page)


def test_the_bar_goes_up_once_per_tab_with_the_request_and_comes_down_at_the_end():
    browser = TaskBrowser()
    outcome = taskloop.run_task(TASK, browser=browser, tab=7, trace="t-task", planner=steps(
        '{"type": {"field": 4, "text": "usb c hub", "enter": true}}',
        '{"done": "The results are open."}'))  # fmt: skip
    assert outcome.finished and outcome.bannered == [7]
    assert [a for n, a in browser.asked if n == "banner"] == [{"tab": 7, "on": True, "words": TASK}]
    assert all(a.get("trace") == "t-task" for n, a in browser.asked if n == "act")
    taskloop.take_down(browser, outcome)
    assert browser.asked[-1] == ("banner", {"tab": 7, "on": False})


def test_a_task_that_opens_its_own_tab_puts_the_bar_there():
    browser = TaskBrowser()
    outcome = taskloop.run_task("open arxiv and then read the newest listing", browser=browser,
                                trace="t-new", planner=steps('{"open": "arxiv"}',
                                                             '{"done": "Open."}'))  # fmt: skip
    assert outcome.bannered == [8]
    (opened,) = [a for n, a in browser.asked if n == "open"]
    assert opened["new_tab"] is True and opened["trace"] == "t-new"
    assert opened["url"].startswith("https://arxiv.org")


def test_stop_on_the_page_ends_the_task_and_says_so():
    browser = TaskBrowser(stopped=True)
    outcome = taskloop.run_task(TASK, browser=browser, tab=7, planner=steps(
        '{"type": {"field": 4, "text": "usb c hub", "enter": true}}'))  # fmt: skip
    assert not outcome.finished and outcome.stopped == "you pressed Stop on the page"
    assert outcome.authority[-1]["reason"] == "owner_stopped"


def test_an_older_extension_without_the_bar_still_runs_the_task():
    browser = TaskBrowser(no_banner=True)
    outcome = taskloop.run_task(TASK, browser=browser, tab=7, planner=steps(
        '{"type": {"field": 4, "text": "usb c hub", "enter": true}}',
        '{"done": "The results are open."}'))  # fmt: skip
    assert outcome.finished
    taskloop.take_down(browser, outcome)  # refused quietly as well


def test_the_files_a_task_downloaded_are_the_complete_ones_newest_first():
    from vesper.capabilities.actions import tasks

    found = FakeBrowser()
    found.downloads = [{"path": "D:/Downloads/paper.pdf", "state": "complete"},
                       {"path": "D:/Downloads/big.zip", "state": "in_progress"},
                       {"state": "complete"}, "junk"]  # fmt: skip
    assert tasks._downloaded(found, 0.0) == ["D:/Downloads/paper.pdf"]
    assert ("downloads", {"since": 0.0}) in found.asked

    class Refusing:
        def ask(self, name, /, **args):
            raise browserbridge.BridgeError("the downloads permission was not granted")

    assert tasks._downloaded(Refusing(), 0.0) == []
