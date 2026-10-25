"""Sites by name, a site's own search, the first result, and the owner's bookmarks (2026-10-24,
stage 1 of the task runner: core/sites.py, core/browserwords.py, browser.open_result). Nothing
opens and nothing leaves: the launch and the web search are replaced."""

import json
import re
from pathlib import Path

import pytest

from vesper.capabilities.actions import browser
from vesper.capabilities.actions.filesystem import PlanError
from vesper.core import browserwords, sites
from vesper.verify.checks.actions import first_result_opened
from vesper.verify.contract import CheckContext

READ_BOOKMARK_FILES = sites.bookmark_files  # the real one: conftest replaces it in every test


@pytest.fixture(autouse=True)
def no_bookmarks_and_no_apps(monkeypatch):
    monkeypatch.setattr(sites, "bookmark_files", lambda local_appdata=None: [])
    monkeypatch.setattr(browserwords, "_installed", lambda name: False)


# ------------------------------------------------------------------ the catalogue
def test_every_catalogued_site_is_an_https_address_named_once_with_a_well_formed_search():
    ids = [site.id for site in sites.CATALOGUE]
    assert len(ids) == len(set(ids))
    for site in sites.CATALOGUE:
        assert site.home.startswith("https://"), site.id
        assert site.search == "" or (site.search.startswith("https://") and "{}" in site.search)
        assert all(address.startswith("https://") for address in site.pages.values()), site.id
        assert site.names and all(name == name.strip() and name for name in site.names)


def test_no_name_leads_two_ways_without_saying_so():
    """A name two sites share is a question (Ambiguous), never a silent pick."""
    for name in sites._BY_NAME:
        found = {s.home for s in sites._BY_NAME[name]}
        if len(found) > 1:
            with pytest.raises(sites.Ambiguous):
                sites.place(name, bookmarks=False)


@pytest.mark.parametrize(("words", "address"), [
    ("github", "https://github.com"),
    ("Claude.ai", "https://claude.ai"),
    ("the claude website", "https://claude.ai"),
    ("my github notifications", "https://github.com/notifications"),
    ("notifications on github", "https://github.com/notifications"),
    ("youtube watch later", "https://www.youtube.com/playlist?list=WL"),
    ("new google doc", "https://docs.new"),
    ("amazon", "https://www.amazon.in"),
])  # fmt: skip
def test_a_name_leads_to_its_official_address(words, address):
    assert sites.place(words, bookmarks=False).address == address


@pytest.mark.parametrize("words", ["the report", "my notes", "githubb", "github stuff", ""])
def test_nothing_is_made_up_for_a_name_not_in_the_catalogue(words):
    assert sites.place(words, bookmarks=False) is None


def test_a_search_address_quotes_the_words_as_the_site_expects():
    amazon = sites.searchable("amazon")
    assert amazon.search_address("usb c hub") == "https://www.amazon.in/s?k=usb+c+hub"
    maps = sites.searchable("google maps")
    assert (
        maps.search_address("cafes near me")
        == "https://www.google.com/maps/search/cafes%20near%20me"
    )


def test_the_trigger_names_only_catalogued_sites():
    """browser.open_url 1.1.0's "open <site>" trigger lists names by hand: each must be one."""
    import yaml

    spec = Path(__file__).parents[1] / "src/vesper/capabilities/specs/actions/browser_open_url.yaml"
    triggers = yaml.safe_load(spec.read_text(encoding="utf-8"))["intent"]["triggers"]
    listed = next(t["regex"] for t in triggers if "github|gitlab" in t["regex"])
    names = re.search(r"\(\?:(github\|.*?)\)\\s\*", listed).group(1).split("|")
    for name in names:
        plain = name.replace(r"\s+", " ").replace("(?:", "").replace(")?", "")
        assert sites.place(plain.replace("claude ai", "claude"), bookmarks=False), name


# ------------------------------------------------------------------ the owner's bookmarks
def bookmarks_file(folder: Path, marks: list[tuple[str, str]]) -> Path:
    path = folder / "Bookmarks"
    children = [{"type": "url", "name": name, "url": url} for name, url in marks]
    document = {"roots": {"bookmark_bar": {"type": "folder", "children": children}}}
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def test_a_bookmark_is_found_by_its_title_its_first_part_or_its_sites_name(tmp_path):
    path = bookmarks_file(tmp_path, [("Kite - Zerodha", "https://kite.example.com/dashboard"),
                                     ("Team Wiki | Home", "https://wiki.example.org/"),
                                     ("bad", "javascript:alert(1)")])  # fmt: skip
    files = [("Chrome", path)]
    assert sites.bookmarked("kite", files)[0].address == "https://kite.example.com/dashboard"
    assert sites.bookmarked("team wiki", files)[0].address == "https://wiki.example.org/"
    assert sites.bookmarked("example", files)  # the site's own name
    assert sites.bookmarked("bad", files) == []  # never a javascript: address


def test_bookmarks_are_read_only_while_the_owner_says_so(tmp_path, monkeypatch):
    path = bookmarks_file(tmp_path, [("Lab Portal", "https://portal.example.edu/")])
    monkeypatch.setattr(sites, "bookmark_files", lambda local_appdata=None: [("Edge", path)])
    sites._BOOKMARK_CACHE.update({"stamp": None, "names": {}})
    assert sites.place("lab portal").address == "https://portal.example.edu/"
    sites.write_settings({"bookmarks": False})
    assert sites.place("lab portal") is None


def test_bookmark_files_are_every_profiles_of_every_chromium_browser(tmp_path):
    for browser_dir, profile in ((Path("Google/Chrome/User Data"), "Default"),
                                 (Path("Microsoft/Edge/User Data"), "Profile 1")):  # fmt: skip
        folder = tmp_path / browser_dir / profile
        folder.mkdir(parents=True)
        bookmarks_file(folder, [])
    found = READ_BOOKMARK_FILES(tmp_path)
    assert sorted(browser for browser, _ in found) == ["Chrome", "Edge"]


# ------------------------------------------------------------------ the words
@pytest.mark.parametrize(("words", "address"), [
    ("go to github on browser", "https://github.com"),
    ("open github", "https://github.com"),
    ("take me to claude ai", "https://claude.ai"),
    ("open my github notifications", "https://github.com/notifications"),
    ("visit amazon", "https://www.amazon.in"),
    ("open youtube watch later in chrome", "https://www.youtube.com/playlist?list=WL"),
    ("go to wikipedia.org", "https://wikipedia.org"),
])  # fmt: skip
def test_a_site_is_opened_by_its_name(words, address):
    assert browserwords.site(words) == address


@pytest.mark.parametrize("words", ["open the report", "open my notes", "open budget.xlsx",
                                   "open D:\\Work", "go to the design tab"])  # fmt: skip
def test_what_is_not_a_site_is_never_opened_as_one(words):
    assert browserwords.site(words) is None


def test_an_installed_application_is_the_apps_unless_a_site_is_said(monkeypatch):
    monkeypatch.setattr(browserwords, "_installed", lambda name: name == "spotify")
    assert browserwords.site("open spotify") is None  # app.open's
    assert browserwords.site("open the spotify website") == "https://open.spotify.com"
    assert browserwords.site("go to spotify") == "https://open.spotify.com"  # going is a site


@pytest.mark.parametrize(("words", "query", "engine"), [
    ("search for claude ai", "claude ai", "google"),
    ("search claude ai", "claude ai", "google"),
    ("can you search for the best budget phone", "the best budget phone", "google"),
    ("search amazon for wireless headphones", "wireless headphones", "amazon"),
    ("find a usb hub on flipkart", "a usb hub", "flipkart"),
    ("look up asyncio on stack overflow", "asyncio", "stackoverflow"),
    ("search github for rust web frameworks in chrome", "rust web frameworks", "github"),
    ("find restaurants on google maps", "restaurants", "google-maps"),
])  # fmt: skip
def test_a_search_is_read_with_where_it_goes(words, query, engine):
    found = browserwords.search(words)
    assert (found.query, found.engine) == (query, engine)


@pytest.mark.parametrize("words", [
    "search github for rust web frameworks",  # gh.search_repos lists them in vesper
    "search the web for flights to goa",  # web.search's
    "search for papers on diffusion",  # arxiv.search's
    "search my documents for the invoice",  # fs.search's
    "search hugging face for embedding models",  # hf.search's
    "search claude ai and open the first link",  # browser.open_result's
])  # fmt: skip
def test_a_search_another_capability_owns_is_never_the_browsers(words):
    assert browserwords.search(words) is None


@pytest.mark.parametrize(("words", "query"), [
    ("search claude ai and open the first link", "claude ai"),
    ("search claude ai on google and open the first link", "claude ai"),
    ("open the top result for rust lifetimes", "rust lifetimes"),
    ("go to the first result for fastapi tutorial", "fastapi tutorial"),
    ("google pytorch install, and then open the first result", "pytorch install"),
])  # fmt: skip
def test_the_first_result_is_read_with_its_words(words, query):
    assert browserwords.first_result(words) == query


# ------------------------------------------------------------------ the actions
def test_a_named_sites_search_is_planned_and_shown(monkeypatch):
    plan = browser.plan_search("wireless headphones", "amazon")
    assert plan.address == "https://www.amazon.in/s?k=wireless+headphones"
    assert (
        plan.changes[0].text == 'a Amazon search for "wireless headphones" in your default browser'
    )
    with pytest.raises(PlanError, match="not a search vesper opens"):
        browser.plan_search("x", "nowhere")


def test_personal_words_never_go_to_a_sites_search():
    with pytest.raises(PlanError, match="look personal"):
        browser.plan_search("someone@example.com orders", "amazon")


def listing(*urls):
    return lambda query, max_results=3: {
        "results": [{"url": url, "title": f"Title {n}"} for n, url in enumerate(urls, start=1)]
    }


def test_the_first_result_is_found_and_its_address_shown_before_anything_opens():
    found = listing("https://claude.ai/", "https://www.anthropic.com/")
    plan = browser.plan_open_result("claude ai", search=found)
    assert plan.address == "https://claude.ai/"
    assert plan.changes[0].text.startswith('https://claude.ai/ ("Title 1", the first web result')


def test_nothing_found_or_an_address_that_may_not_open_is_refused():
    with pytest.raises(PlanError, match="found nothing"):
        browser.plan_open_result("zzz", search=listing())
    with pytest.raises(PlanError, match="cannot be opened"):
        browser.plan_open_result("x", search=listing("https://user:pass@example.com/"))


def test_the_confirmed_address_is_opened_as_planned_and_the_search_is_not_asked_again(
    monkeypatch,
):
    opened = []
    monkeypatch.setattr(browser, "_launch", lambda address, program: opened.append(address))
    action = browser.OpenResultAction()
    action.search = listing("https://claude.ai/")
    plan = action.plan(query="claude ai")
    action.search = listing("https://elsewhere.example/")  # the ranking changed since the yes
    result = action.apply(plan, journal=None, trace_id="t")
    assert opened == ["https://claude.ai/"] and result["opened"][0]["address"] == opened[0]
    assert first_result_opened(result, {"query": "claude ai"}, CheckContext(spec=None)).passed


def test_a_search_page_is_never_passed_off_as_the_first_result():
    page = {"opened": [{"address": "https://www.google.com/search?q=x"}]}
    assert not first_result_opened(page, {"query": "x"}, CheckContext(spec=None)).passed


# ------------------------------------------------------------------ vesper sites
def test_the_command_lists_every_site_and_the_bookmarks_switch(capsys):
    from vesper.cli.main import main as cli_main

    assert cli_main(["sites", "--json"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["bookmarks"] is True
    assert len(shown["sites"]) == len(sites.CATALOGUE)
    github = next(row for row in shown["sites"] if row["id"] == "github")
    assert github["searches"] and "notifications" in github["pages"]
    assert cli_main(["sites"]) == 0
    assert f"{len(sites.CATALOGUE)} sites." in capsys.readouterr().out


def test_the_command_says_where_a_name_leads_and_never_picks_between_two(
    tmp_path, monkeypatch, capsys
):
    from vesper.cli.main import main as cli_main

    path = bookmarks_file(tmp_path, [("Lab Portal", "https://portal.example.edu/"),
                                     ("Lab Portal", "https://portal2.example.edu/")])  # fmt: skip
    monkeypatch.setattr(sites, "bookmark_files", lambda local_appdata=None: [("Edge", path)])
    sites._BOOKMARK_CACHE.update({"stamp": None, "names": {}})
    assert cli_main(["sites", "find", "github", "notifications"]) == 0
    assert "https://github.com/notifications" in capsys.readouterr().out
    assert cli_main(["sites", "find", "lab", "portal"]) == 1
    out = capsys.readouterr().out
    assert "2 different addresses" in out and "portal2.example.edu" in out
    assert cli_main(["sites", "find", "nothing", "called", "this"]) == 1


def test_the_bookmarks_switch_is_typed_and_kept(capsys):
    from vesper.cli.main import main as cli_main

    assert cli_main(["sites", "bookmarks", "off"]) == 0
    assert sites.read_settings() == {"bookmarks": False}
    assert cli_main(["sites", "bookmarks"]) == 0
    assert "off" in capsys.readouterr().out
    assert cli_main(["sites", "bookmarks", "on"]) == 0
    assert sites.read_settings() == {"bookmarks": True}
