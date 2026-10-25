"""Routines (2026-10-24, stage 4 of the task runner: memory/routines.py, core/routinewords.py,
routine.run, vesper routines): a task done once, done again without a model, or watched once;
approved only by the owner, typed. The browser and the model are stand-ins."""

import json

import pytest

from vesper.capabilities.actions.filesystem import PlanError
from vesper.core import browserwords, routinewords, taskloop
from vesper.memory import routines

TYPED = {"kind": "type", "role": "searchbox", "name": "Search Amazon.in", "text": "usb c hub",
         "submit": True}  # fmt: skip
OPENED = {"kind": "result", "n": 1, "address": "https://www.amazon.in/dp/old"}
PAGE = {
    "url": "https://www.amazon.in/", "title": "Amazon.in", "challenge": False,
    "elements": [{"id": 4, "role": "searchbox", "name": "Search Amazon.in", "input": "search"},
                 {"id": 8, "role": "button", "name": "Post"}],
    "results": [{"n": 1, "id": 20, "title": "Anker hub", "url": "https://www.amazon.in/dp/1"}],
}  # fmt: skip


@pytest.fixture(autouse=True)
def no_installed_apps(monkeypatch):
    monkeypatch.setattr(browserwords, "_installed", lambda name: False)


# ------------------------------------------------------------------ the store
def test_a_routine_is_kept_pending_with_only_its_replayable_steps(tmp_path):
    with routines.RoutineStore(tmp_path / "r.sqlite") as kept:
        extra = [{"kind": "evil"}, {"kind": "click", "role": "button", "name": "Go", "html": "x"}]
        routine = kept.add("usb hub search", [TYPED, OPENED, *extra], phrase="go to amazon")
        assert not routine.approved and len(routine.steps) == 3
        assert routine.steps[2] == {"kind": "click", "role": "button", "name": "Go"}
        assert kept.add("usb hub search", [TYPED]).name == "usb hub search (2)"
        assert kept.approve(routine.id).approved
        assert [r.id for r in kept.named("usb hub search")] == [routine.id]
        assert len(kept.named("usb hub")) == 2
        assert kept.remove([routine.id]) == 1 and kept.get(routine.id) is None
        with pytest.raises(ValueError):
            kept.add("nothing", [{"kind": "evil"}])


def test_forget_finds_the_routines_a_request_made():
    outputs = [json.dumps({"routine_id": 3}), None, "not json", json.dumps({"routine_id": True})]
    assert routines.routine_ids_in(outputs) == [3]


# ------------------------------------------------------------------ the words
@pytest.mark.parametrize(("words", "name"), [
    ("run my usb hub search routine", "usb hub search"),
    ("do the morning news routine", "morning news"),
    ("please start my workout playlist routine", "workout playlist"),
    ("replay my job applications routine", "job applications"),
])  # fmt: skip
def test_a_routine_is_named_in_the_words(words, name):
    assert routinewords.routine_named(words) == name


@pytest.mark.parametrize("words", [
    "what is a routine", "set up a morning routine", "my routine is boring",
    "run the tests", "do my homework",
])  # fmt: skip
def test_what_does_not_run_a_routine_is_never_read_as_one(words):
    assert routinewords.routine_named(words) is None


# ------------------------------------------------------------------ "watch me"
def test_what_was_watched_becomes_replayable_steps():
    watched = [
        {"kind": "type", "role": "searchbox", "name": "Search", "text": "lofi", "url": "u"},
        {"kind": "submit", "role": "form", "name": "Search", "url": "u"},
        {"kind": "click", "role": "link", "name": "Lofi Girl", "href": "https://x", "url": "u"},
        {"kind": "check", "role": "checkbox", "name": "Autoplay", "on": True, "url": "u"},
    ]
    steps = routines.from_watching(watched)
    assert steps[0] == {"kind": "type", "role": "searchbox", "name": "Search", "text": "lofi",
                        "submit": True}  # fmt: skip
    assert [s["kind"] for s in steps] == ["type", "click", "check"]


# ------------------------------------------------------------------ routine.run
class Browser:
    def __init__(self, pages):
        self.pages, self.asked = list(pages), []

    def ask(self, name, /, timeout=15.0, **args):
        self.asked.append((name, args))
        if name == "tabs":
            return [{"tab": 7, "title": "Amazon.in", "url": "https://www.amazon.in/", "last": 5}]
        if name == "snapshot":
            return self.pages[0]
        if len(self.pages) > 1:
            self.pages.pop(0)
        reply = {"tab": 7, "url": self.pages[0]["url"], "title": self.pages[0]["title"]}
        return {"ok": True, **reply, "after": reply} if name == "act" else reply

    def close(self):
        pass


@pytest.fixture
def kept(monkeypatch, tmp_path):
    from vesper.capabilities.actions import routines as routine_actions

    path = tmp_path / "routines.sqlite"
    monkeypatch.setattr(routines, "default_path", lambda: path)
    monkeypatch.setattr(routines, "store_key", lambda: None)
    with routines.RoutineStore(path) as store:
        approved = store.add("usb hub search", [TYPED, OPENED], phrase="go to amazon and search")
        store.approve(approved.id)
        pending = store.add("pending one", [TYPED])
    return routine_actions, approved, pending


def test_an_approved_routine_is_shown_then_replayed_without_a_model(kept, monkeypatch):
    actions, approved, _ = kept
    results = {**PAGE, "url": "https://www.amazon.in/s?k=usb", "title": "usb c hub"}
    browser = Browser([PAGE, results])
    monkeypatch.setattr(actions, "connect", lambda prefer=None: browser)
    plan = actions.run.plan(name="usb hub search")
    said = plan.changes[0].describe()
    assert "usb hub search" in said and "2 steps" in said
    result = actions.run.apply(plan, journal=None, trace_id="t", models=None)
    assert result["finished"] and [s["kind"] for s in result["steps"]] == ["type", "result"]
    assert (
        "open",
        {"url": "https://www.amazon.in/dp/1", "new_tab": False, "tab": 7},
    ) in browser.asked  # the result now in its place, not the address it had then
    assert "_model" not in result


def test_a_routine_waiting_for_approval_or_not_kept_never_runs(kept):
    actions, _, pending = kept
    with pytest.raises(PlanError, match="vesper routines approve"):
        actions.run.plan(name="pending one")
    with pytest.raises(PlanError, match="no routine"):
        actions.run.plan(name="cooking")


def test_a_changed_page_stops_the_replay_unless_a_model_may_carry_on(kept, monkeypatch):
    actions, approved, _ = kept
    moved = {**PAGE, "elements": [{"id": 9, "role": "searchbox", "name": "Find things"}]}
    monkeypatch.setattr(actions, "connect", lambda prefer=None: Browser([moved]))
    plan = actions.run.plan(name="usb hub search")
    stopped = actions.run.apply(plan, journal=None, trace_id="t", models=None)
    assert not stopped["finished"] and "Search Amazon.in" in stopped["stopped"]

    def planner(request, page, history):
        return taskloop.parse_step('{"done": "Searched with the new box."}', request, page)

    monkeypatch.setattr(actions, "planner_for", lambda models: planner)
    monkeypatch.setattr(actions, "connect", lambda prefer=None: Browser([moved]))
    carried = actions.run.apply(plan, journal=None, trace_id="t", models=object())
    assert carried["finished"] and "page had changed at step 1" in carried["said"]


def test_a_routine_never_presses_what_cannot_be_taken_back(kept, monkeypatch, tmp_path):
    actions, _, _ = kept
    with routines.RoutineStore(routines.default_path()) as store:
        posting = store.add("post it", [{"kind": "click", "role": "button", "name": "Post"}])
        store.approve(posting.id)
    browser = Browser([PAGE])
    monkeypatch.setattr(actions, "connect", lambda prefer=None: browser)
    result = actions.run.apply(actions.run.plan(name="post it"), journal=None, trace_id="t",
                               models=None)  # fmt: skip
    assert not result["finished"] and "Post" in result["stopped"]
    assert not any(name == "act" for name, _ in browser.asked)


# ------------------------------------------------------------------ vesper routines
def test_the_command_lists_shows_approves_and_removes(capsys):
    from vesper.cli.main import main as cli_main

    with routines.RoutineStore() as store:
        made = store.add("usb hub search", [TYPED, OPENED], phrase="go to amazon")
    assert cli_main(["routines"]) == 0
    assert "usb hub search (2 steps, waiting for your approval)" in capsys.readouterr().out
    assert cli_main(["routines", "show", str(made.id)]) == 0
    assert "usb c hub" in capsys.readouterr().out
    assert cli_main(["routines", "approve", str(made.id)]) == 0
    with routines.RoutineStore() as store:
        assert store.get(made.id).approved
    assert cli_main(["routines", "remove", str(made.id)]) == 0
    with routines.RoutineStore() as store:
        assert store.get(made.id) is None
    assert cli_main(["routines", "approve", "999"]) == 1
