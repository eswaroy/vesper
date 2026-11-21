"""A task in the browser, one step at a time (2026-10-24, stage 3 of the task runner:
core/taskwords.py, core/taskloop.py, browser.task). The browser and the model are stand-ins:
nothing opens, nothing leaves."""

import json

import pytest

from vesper.core import browserwords, taskloop, webtaskwords


@pytest.fixture(autouse=True)
def no_installed_apps(monkeypatch):
    """Which applications are installed is this machine's: none, unless a test says."""
    monkeypatch.setattr(browserwords, "_installed", lambda name: False)


@pytest.mark.parametrize(("words", "query", "engine"), [
    ("open amazon and search for iq phone", "iq phone", "amazon"),
    ("go to flipkart and search for running shoes", "running shoes", "flipkart"),
    ("open youtube, then search for lofi beats", "lofi beats", "youtube"),
    ("visit amazon and search a phone case", "a phone case", "amazon"),
])  # fmt: skip
def test_opening_a_site_then_searching_it_is_the_sites_own_search(words, query, engine):
    """One step at the site's own search address: no model, no extension needed (2026-10-25:
    the owner's "open amazon and search for ..." went through the task loop instead)."""
    assert browserwords.search(words) == browserwords.Search(query, engine)
    assert webtaskwords.browser_task(words) is None


@pytest.mark.parametrize(("words", "query", "engine"), [
    ("open arxiv and search for paper called attention is all you need",
     "attention is all you need", "arxiv"),
    ("go to github and search for vesper", "vesper", "github"),
    ("open hugging face then search for whisper", "whisper", "huggingface"),
    ("open youtube and search for a song called despacito", "despacito", "youtube"),
])  # fmt: skip
def test_opening_a_site_vesper_also_searches_is_still_the_sites_own_search(words, query, engine):
    """2026-10-25: the owner's "open arxiv and search for paper called attention is all you
    need" went to the task loop, because arXiv's search is also vesper's own (arxiv.search), as
    for "search arxiv for ...". "Open" says the browser: the site's own search page opens, for
    what is named ("a paper called X" is a search for X)."""
    assert browserwords.search(words) == browserwords.Search(query, engine)
    assert webtaskwords.browser_task(words) is None


def test_searching_a_site_vesper_searches_itself_stays_vespers_own():
    assert browserwords.search("search arxiv for attention is all you need") is None
    assert browserwords.search("search github for vesper") is None


def test_opening_an_app_then_searching_it_is_the_apps_own_search():
    """As "search spotify for lofi" is: app.search opens Spotify's (the Store's) own search."""
    from vesper.core import systemwords

    words = "open spotify and search for lofi beats"
    assert systemwords.app_search(words) == systemwords.AppSearch("spotify", "lofi beats", False)
    assert browserwords.search(words) is None
    assert webtaskwords.browser_task(words) is None


def test_another_step_after_the_search_keeps_it_a_task():
    words = "go to flipkart and search for running shoes then sort by price"
    assert browserwords.search(words) is None
    assert webtaskwords.browser_task(words) is not None


def test_a_site_that_is_an_installed_app_is_the_apps_not_a_browser_task(monkeypatch):
    monkeypatch.setattr(browserwords, "_installed", lambda name: name.lower() == "spotify")
    assert webtaskwords.browser_task("open spotify and play lofi beats") is None
    assert webtaskwords.browser_task("open spotify in the browser and play lofi beats")
    assert webtaskwords.browser_task("open youtube and play lofi beats")


def test_the_task_trigger_names_only_sites_vesper_knows():
    """browser.task's trigger lists site names by hand: each must be a catalogued site."""
    import re
    from pathlib import Path

    import yaml

    from vesper.core import sites

    spec = Path(__file__).parents[1] / "src/vesper/capabilities/specs/actions/browser_task.yaml"
    triggers = yaml.safe_load(spec.read_text(encoding="utf-8"))["intent"]["triggers"]
    listed = next(t["regex"] for t in triggers if "amazon|flipkart" in t["regex"])
    names = re.search(r"\(\?:(amazon\|[^)]*)\)", listed).group(1).split("|")
    assert len(names) > 15
    for name in names:
        plain = name.replace(r"\s+", " ")
        assert sites.place(plain, bookmarks=False) is not None, name


# ------------------------------------------------------------------ which words are a task
@pytest.mark.parametrize("words", [
    "go to amazon, search for a usb c hub and open the cheapest one",
    "open youtube and play lofi beats",
    "on github, open my notifications and click the first one",
    "go to flipkart and search for running shoes then sort by price",
    "open the browser, go to wikipedia, look up alan turing and open his first paper",
])  # fmt: skip
def test_several_steps_on_a_site_are_a_task(words):
    assert webtaskwords.browser_task(words) is not None


@pytest.mark.parametrize("words", [
    "go to amazon",  # one step: browser.open_url
    "search amazon for a usb c hub",  # one step: browser.search
    # 2026-10-25: going to a site and searching it is its own search, for a site vesper also
    # searches itself too (this was a task while Wikipedia's search was only reference.lookup's).
    "open the browser, go to wikipedia and look up alan turing",
    "search claude ai and open the first link",  # browser.open_result
    "open the second result",  # browser.act
    "open excel and select a blank workbook",  # no site: the app's steps
    "convert a.pdf and b.pdf to word",
    "what is amazon and who founded it",  # a question
    "remind me to call amazon and cancel the order",
])  # fmt: skip
def test_one_step_or_no_site_is_never_a_task(words):
    assert webtaskwords.browser_task(words) is None


@pytest.mark.parametrize(("words", "read"), [
    ("open chrome and search for weather in hyderabad",
     "search for weather in hyderabad in chrome"),
    ("open the browser and search for claude ai", "search for claude ai"),
    ("open microsoft edge, then go to github", "go to github in edge"),
    ("please launch google chrome and open my github notifications",
     "open my github notifications in chrome"),
    ("open chrome and edge", "open chrome and edge"),  # two browsers named: nothing moved
    ("open chrome", "open chrome"),
])  # fmt: skip
def test_opening_the_browser_first_is_not_a_step_of_its_own(words, read):
    """The browser opens anyway when vesper opens a page: "open chrome and X" is "X in chrome"
    (parameters.courteous, read before every rule reader and every trigger)."""
    from vesper.core.parameters import courteous

    assert courteous(words) == read


def test_a_spoken_browser_task_is_never_split_into_separate_requests():
    """Split, "search for a usb c hub" would lose the "amazon" it belongs to (core/multitask.py:
    the voice, tray and page conversations all split there)."""
    from vesper.core import multitask

    task = "go to amazon and search for a usb c hub then open the cheapest one"
    assert multitask.split(task).steps == (task,)
    assert len(multitask.split("open excel and select a blank workbook").steps) == 2


@pytest.fixture(scope="module")
def registry():
    from vesper.capabilities import Registry

    return Registry.load()


@pytest.mark.parametrize(("words", "capability"), [
    ("open arxiv and search for paper called attention is all you need", "browser.search"),
    ("open hugging face then search for whisper", "browser.search"),
    ("go to github and search for vesper", "browser.search"),
    ("search on arxiv for paper called attention is all you need", "arxiv.search"),
])  # fmt: skip
def test_opening_a_site_vesper_searches_too_is_its_search_by_rule(registry, words, capability):
    """The owner's "open arxiv and search for ..." (2026-10-25) was multi_step: browser.search
    refused any request naming arXiv or Hugging Face (an anti-trigger keeping "search arxiv for
    X" for arxiv.search). Opening the site first says the browser; searching it stays vesper's."""
    from vesper.core.resolver import Resolver, Verdict

    resolution = Resolver(registry).resolve(words, None)
    assert resolution.verdict is Verdict.DISPATCH and resolution.capability.id == capability


@pytest.mark.parametrize("words", [
    "go to amazon, search for a usb c hub and open the cheapest one",
    "search amazon for a kettle and open the cheapest one",
    "open github and click the first link in my notifications",
])  # fmt: skip
def test_a_task_of_several_steps_is_never_cut_to_its_first(registry, words):
    """Opening the site, or searching it, is only the first step of these: browser.task's."""
    from vesper.core.parameters import named_in_request

    assert not named_in_request(registry.get("browser.open_url"), "url", words)
    assert not named_in_request(registry.get("browser.search"), "query", words)
    assert named_in_request(registry.get("browser.task"), "request", words)


@pytest.mark.parametrize(("capability", "name", "words"), [
    ("browser.open_url", "url", "go to amazon"),
    ("browser.search", "query", "search amazon for a kettle"),
    ("browser.search", "query", "open amazon and search for iq phone"),  # the owner's words
])  # fmt: skip
def test_one_step_stays_with_its_own_capability(registry, capability, name, words):
    from vesper.core.parameters import named_in_request

    assert named_in_request(registry.get(capability), name, words)
    assert not named_in_request(registry.get("browser.task"), "request", words)


# ------------------------------------------------------------------ the model's one step
PAGE = {
    "url": "https://www.amazon.in/", "title": "Amazon.in", "challenge": False, "secret_fields": 0,
    "elements": [
        {"id": 4, "role": "searchbox", "name": "Search Amazon.in", "input": "search"},
        {"id": 5, "role": "button", "name": "Go"},
        {"id": 9, "role": "link", "name": "Today's Deals", "url": "https://www.amazon.in/deals"},
        {"id": 11, "role": "button", "name": "Buy Now"},
        {"id": 12, "role": "textbox", "name": "Password", "input": "password",
         "secret": "password"},
    ],
    "results": [{"n": 1, "id": 20, "title": "Anker hub", "url": "https://www.amazon.in/dp/1"}],
    "text": "Welcome to Amazon",
}  # fmt: skip
TASK = "go to amazon and search for usb c hub"


def test_a_step_is_one_object_in_the_vocabulary_with_numbers_from_the_page():
    step, why = taskloop.parse_step('{"click": 9}', TASK, PAGE)
    assert step is not None and (step.kind, step.element["name"]) == ("click", "Today's Deals")
    step, _ = taskloop.parse_step('{"type": {"field": 4, "text": "usb c hub", "enter": true}}',
                                  TASK, PAGE)  # fmt: skip
    assert (step.kind, step.text, step.submit) == ("type", "usb c hub", True)
    step, _ = taskloop.parse_step('```json\n{"result": 1}\n```', TASK, PAGE)
    assert step.kind == "result" and step.address == "https://www.amazon.in/dp/1"
    step, _ = taskloop.parse_step('{"done": "The results for usb c hub are open."}', TASK, PAGE)
    assert step.kind == "done" and step.say.startswith("The results")


@pytest.mark.parametrize(("answer", "why"), [
    ('{"click": 99}', "not a number"),
    ('{"type": {"field": 4, "text": "cheap usb c hub deals", "enter": true}}', "own words"),
    ('{"type": {"field": 9, "text": "usb c hub"}}', "not a field"),
    ('{"result": 3}', "no result 3"),
    ('{"open": "https://evil.example/"}', "never named"),
    ('{"click": 5, "back": true}', "one step"),
    ("I will click the search box", "JSON"),
])  # fmt: skip
def test_a_step_off_the_page_or_off_the_words_is_sent_back(answer, why):
    step, problem = taskloop.parse_step(answer, TASK, PAGE)
    assert step is None and why in problem


def test_a_site_named_in_the_task_may_be_opened():
    step, _ = taskloop.parse_step('{"open": "amazon"}', TASK, PAGE)
    assert step.kind == "open" and step.address.startswith("https://www.amazon.in")


# ------------------------------------------------------------------ the loop
class Browser:
    """The extension: pages by tab, each command's effect on the next page."""

    def __init__(self, pages):
        self.pages, self.asked, self.tab = list(pages), [], 7

    def ask(self, name, /, timeout=15.0, **args):
        self.asked.append((name, args))
        if name == "banner":  # 2026-11-21: the bar with Stop; it moves to no other page
            return {}
        if name == "tabs":
            return [{"tab": 7, "title": "Amazon.in", "url": "https://www.amazon.in/", "last": 5}]
        if name == "snapshot":
            return self.pages[0]
        if len(self.pages) > 1:
            self.pages.pop(0)
        page = self.pages[0]
        reply = {"tab": 7, "url": page["url"], "title": page["title"]}
        return {"ok": True, **reply, "after": reply} if name == "act" else reply

    def close(self):
        pass


def planner(*answers):
    replies = list(answers)

    def plan(request, page, history):
        return taskloop.parse_step(replies.pop(0), request, page)

    return plan


RESULTS_PAGE = {**PAGE, "url": "https://www.amazon.in/s?k=usb+c+hub", "title": "usb c hub"}


def test_the_loop_takes_one_step_at_a_time_until_done():
    browser = Browser([PAGE, RESULTS_PAGE])
    outcome = taskloop.run_task(TASK, browser=browser, planner=planner(
        '{"type": {"field": 4, "text": "usb c hub", "enter": true}}',
        '{"done": "The results for usb c hub are open."}'))  # fmt: skip
    assert outcome.finished and outcome.said == "The results for usb c hub are open."
    assert [s["kind"] for s in outcome.steps] == ["type"]
    # W02: with what vesper saw of the field, which the page script compares before typing.
    assert ("act", {"tab": 7, "command": {"kind": "type", "id": 4, "text": "usb c hub",
                                          "submit": True,
                                          "expect": {"role": "searchbox",
                                                     "name": "Search Amazon.in"}}}
            ) in browser.asked  # fmt: skip


class Unreadable:
    """The page the person was on is one browsers let no extension script: the Chrome Web Store
    (2026-10-25: the owner's "open arxiv and search for ..." ended there, "The extensions gallery
    cannot be scripted."). ``everywhere``: so is every page the task reaches."""

    def __init__(self, everywhere=False):
        self.asked, self.everywhere = [], everywhere

    def ask(self, name, /, timeout=15.0, **args):
        from vesper.core.browserbridge import BridgeError

        self.asked.append((name, args))
        if name == "snapshot":
            if args.get("tab") == 3 or self.everywhere:
                raise BridgeError("The extensions gallery cannot be scripted.")
            return {"url": "https://arxiv.org/", "title": "arXiv.org", "elements": []}
        if name == "open":
            return {"tab": 8, "url": args["url"], "title": "arXiv.org"}
        if name == "banner":  # 2026-11-21: the bar with Stop across each tab a task works in
            return {}
        raise AssertionError(name)

    def close(self):
        pass


def test_a_page_the_extension_may_not_read_starts_the_task_in_a_tab_of_its_own():
    seen = []
    replies = ['{"open": "arxiv"}', '{"done": "arXiv is open."}']

    def plan(request, page, history):
        seen.append(page)
        return taskloop.parse_step(replies.pop(0), request, page)

    browser = Unreadable()
    outcome = taskloop.run_task("open arxiv and show me its new submissions", browser=browser,
                                planner=plan, tab=3)  # fmt: skip
    assert outcome.finished, outcome.stopped
    assert "cannot read" in taskloop.render("x", seen[0], [])  # the model is told, not shown it
    opened = [args for name, args in browser.asked if name == "open"]
    assert opened == [{"url": "https://arxiv.org", "new_tab": True}]  # the person's tab is left


def test_a_page_reached_that_the_extension_may_not_read_stops_the_task_and_says_where():
    browser = Unreadable(everywhere=True)
    outcome = taskloop.run_task("open arxiv and show me its new submissions", browser=browser,
                                planner=planner('{"open": "arxiv"}'))  # fmt: skip
    assert not outcome.finished
    assert "arxiv.org" in outcome.stopped and "no extension" in outcome.stopped


def test_a_step_that_cannot_be_taken_back_is_handed_over_never_pressed():
    browser = Browser([PAGE])
    outcome = taskloop.run_task(TASK, browser=browser, planner=planner('{"click": 11}'))
    assert not outcome.finished and "Buy Now" in outcome.stopped
    assert not any(name == "act" for name, _ in browser.asked)


def test_a_sign_in_a_human_check_or_a_question_stops_and_says_why():
    browser = Browser([{**PAGE, "challenge": True}])
    outcome = taskloop.run_task(TASK, browser=browser, planner=planner('{"click": 9}'))
    assert "prove you are a person" in outcome.stopped
    asked = taskloop.run_task(TASK, browser=Browser([PAGE]),
                              planner=planner('{"ask": "Which colour do you want?"}'))  # fmt: skip
    assert asked.question == "Which colour do you want?" and not asked.finished


def test_the_budgets_stop_a_task_that_goes_on():
    browser = Browser([PAGE] * 30)
    scrolls = planner(*['{"scroll": "down"}'] * 30)
    outcome = taskloop.run_task(TASK, browser=browser, planner=scrolls, max_steps=3)
    assert len(outcome.steps) == 3 and "3 steps" in outcome.stopped
    ticks = iter([0.0, 0.0, 100.0, 100.0, 100.0])
    slow = taskloop.run_task(TASK, browser=Browser([PAGE] * 5),
                             planner=planner(*['{"scroll": "down"}'] * 5),
                             clock=lambda: next(ticks), max_seconds=90)  # fmt: skip
    assert "90 s" in slow.stopped


def test_no_usable_step_stops_with_the_reason():
    def silent(request, page, history):
        return None, "no model answered"

    outcome = taskloop.run_task(TASK, browser=Browser([PAGE]), planner=silent)
    assert outcome.stopped == "no next step: no model answered"


# ------------------------------------------------------------------ browser.task's handler
def test_the_task_is_confirmed_once_then_run_with_its_model_calls_recorded(monkeypatch):
    from vesper.capabilities.actions import tasks

    browser = Browser([PAGE, RESULTS_PAGE])
    monkeypatch.setattr(tasks, "connect", lambda prefer=None: browser)
    plan = tasks.task.plan(request=TASK)
    said = plan.changes[0].describe()
    assert "one step at a time" in said and TASK in said
    answers = iter(['{"type": {"field": 4, "text": "usb c hub", "enter": true}}',
                    '{"done": "The results are open."}'])  # fmt: skip
    monkeypatch.setattr(tasks, "planner_for", lambda models: planner(*answers))
    result = tasks.task.apply(plan, journal=None, trace_id="t", models=object())
    assert result["finished"] and result["said"] == "The results are open."
    assert result["steps"][0]["kind"] == "type"
    json.dumps({k: v for k, v in result.items() if k != "_model"})  # what the trace keeps


def test_personal_task_words_never_reach_a_model(monkeypatch):
    from vesper.capabilities.actions import tasks
    from vesper.capabilities.actions.filesystem import PlanError

    monkeypatch.setattr(tasks, "connect", lambda prefer=None: Browser([PAGE]))
    with pytest.raises(PlanError, match="personal"):
        tasks.task.plan(request="go to amazon and send my number 9845012345 to the seller")


# ------------------------------------------------------------------ the whole request
def test_a_confirmed_task_plans_through_the_requests_own_model_runtime(tmp_path, monkeypatch):
    """The session's executor holds no model runtime (cli/session.py): the request path hands
    one to an ACTION that plans with a model, as it does to a MODEL or a COMPOSITE. Found
    2026-10-25: "open amazon and search for iq phone" was confirmed, then refused with "no
    model runtime is open" (those words are now Amazon's own search, one step: this is a task
    of several). Only the browser and the providers are stand-ins."""
    from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
    from test_request_path import RealisticEmbedder
    from vesper.capabilities import Registry
    from vesper.capabilities.actions import tasks
    from vesper.core.executor import Executor
    from vesper.core.model_registry import ladder
    from vesper.core.orchestrator import ModelAnswerer, run_request
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.sensitivity import EgressGate
    from vesper.safety.undo import UndoJournal

    words = "go to amazon, search for iq phone and sort by price"
    results = {**PAGE, "url": "https://www.amazon.in/s?k=iq+phone", "title": "iq phone"}
    monkeypatch.setattr(tasks, "connect", lambda prefer=None: Browser([PAGE, results]))
    answers = [ok('{"type": {"field": 4, "text": "iq phone", "enter": true}}'),
               ok('{"done": "The results for iq phone are open."}')]  # fmt: skip
    recorder = Recorder({GEMINI_HOST: lambda request: answers.pop(0)(request),
                         GROQ_HOST: ok("unused")})  # fmt: skip
    vault = vault_with_keys()
    registry = Registry.load(embedder=RealisticEmbedder())
    asked = []
    with (TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store,
          UndoJournal(tmp_path / "undo", trash=lambda path: None) as journal):  # fmt: skip
        outcome = run_request(
            words, registry=registry, embedder=RealisticEmbedder(),
            executor=Executor(runs_root=tmp_path / "runs"), writer=writer, store=store,
            gate=EgressGate(vault.redactor()), journal=journal,
            confirm=lambda gate: asked.append(gate.capability) or True,
            answerer=ModelAnswerer(ladder(), vault, recorder.client(), lambda piece: None),
        )  # fmt: skip
        writer.flush()
        row, children = store.get(outcome.trace_id), store.children(outcome.trace_id)
    assert asked == ["browser.task"]
    assert outcome.status == "executed", outcome.reason
    assert outcome.execution.result["said"] == "The results for iq phone are open."
    assert recorder.hosts() == [GEMINI_HOST, GEMINI_HOST]  # one planning call a step
    assert row["executed"].startswith("browser.task@") and row["tokens_in"]
    saved = json.loads(row["output_text"])
    assert saved["authority"][0] == {"decision": "allowed", "kind": "type", "step": 1}
    assert ladder()[0].executed_id in [child["executed"] for child in children]
