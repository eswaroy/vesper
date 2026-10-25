"""ui.click, ui.type_text and office.new_document (2026-10-03): acting inside the app on screen.

Every test runs against a fake desktop injected through ``desktop.backend``: no real window is
read, activated, clicked or typed into, and Office is never started.
"""

import pytest

from vesper.capabilities.actions import desktop, ui
from vesper.capabilities.actions.desktop import Control, DesktopError, Window
from vesper.capabilities.actions.filesystem import PlanError
from vesper.capabilities.registry import Registry
from vesper.core.executor import Executor
from vesper.core.parameters import extract
from vesper.safety.confirm import decide
from vesper.safety.side_effects import classify, combine
from vesper.safety.undo import UndoJournal
from vesper.verify.checks.actions import app_action_done

EXCEL = Window(101, "Book1 - Excel", "excel.exe", 11)
WORD = Window(102, "Document1 - Word", "winword.exe", 12)
TERMINAL = Window(103, "vesper", "windowsterminal.exe", 13)
START = Window(104, "Search", "searchhost.exe", 14)


class FakeDesktop:
    def __init__(self, front=EXCEL, windows=(EXCEL, WORD), controls=None, minimized=()):
        self.front = front
        self._windows = list(windows)
        self._controls = controls if controls is not None else {
            EXCEL.handle: [Control("Blank workbook", "ListItem"), Control("Save", "Button"),
                           Control("Insert", "TabItem"), Control("Save", "Text")],
            WORD.handle: [Control("Blank document", "ListItem")],
        }  # fmt: skip
        self._minimized = set(minimized)
        self.done: list[tuple] = []

    def foreground(self):
        return self.front

    def windows(self):
        return list(self._windows)

    def controls(self, window, limit):
        return list(self._controls.get(window.handle, []))[:limit]

    def minimized(self, window):
        return window.handle in self._minimized

    def invoke(self, window, control):
        self.done.append(("invoke", window.handle, control.name, control.kind))
        return "invoked"

    def type_text(self, window, text):
        self.done.append(("type", window.handle, text))

    def activate(self, window):
        self.done.append(("activate", window.handle))

    def office_new(self, app):
        self.done.append(("office_new", app))
        return f"added a new item through {app}"


@pytest.fixture
def desk(monkeypatch):
    fake = FakeDesktop()
    monkeypatch.setattr(desktop, "backend", fake)
    monkeypatch.setattr(desktop, "WAIT_S", 0.0)  # nothing waits for a window that is not there
    monkeypatch.setattr(desktop, "_POLL_S", 0.0)
    monkeypatch.setattr(ui, "APPLY_WAIT_S", 0.0)
    return fake


@pytest.fixture(scope="module")
def registry():
    return Registry.load()


@pytest.fixture
def journal(tmp_path):
    with UndoJournal(tmp_path / "undo") as undo:
        yield undo


# ------------------------------------------------------------------ which window, which control
def test_app_names_in_words_become_one_key():
    assert desktop.app_key("Microsoft Excel") == "excel"
    assert desktop.app_key("WINWORD.EXE") == "word"
    assert desktop.app_key("ms word") == "word"
    assert desktop.app_key("notepad") == "notepad"


def test_the_named_app_wins_over_the_one_in_front(desk):
    assert desktop.working_window("word") == WORD
    assert desktop.working_window("") == EXCEL


def test_a_terminal_in_front_is_never_the_app_worked_in(desk):
    desk.front = TERMINAL
    desk._windows = [TERMINAL, START, WORD, EXCEL]
    assert desktop.working_window("") == WORD  # the next real window behind it


def test_no_window_of_the_app_is_said_not_guessed(desk):
    with pytest.raises(DesktopError, match="no powerpoint window is open"):
        desktop.wait_for_window("powerpoint", timeout=0)


# A Store app's window (2026-10-25): a frame of ApplicationFrameHost.exe holding the app's own
# window, in its own process ("open calculator and type 12*7" had no Calculator window to find).
CALCULATOR = Window(105, "Calculator", "calculatorapp.exe", 15)
CAMERA = Window(106, "Camera", "windowscamera.exe", 16)
SUSPENDED = Window(107, "Clock", "applicationframehost.exe", 17)  # only the frame is left
NAMED_CAMERA = Window(108, "camera - Word", "winword.exe", 18)  # a document, not the app


def test_a_store_app_is_found_by_its_own_process_or_its_title(desk):
    desk._windows = [NAMED_CAMERA, CALCULATOR, CAMERA, SUSPENDED]
    assert desktop.working_window("calculator") == CALCULATOR
    assert desktop.working_window("camera") == CAMERA
    assert desktop.working_window("clock") == SUSPENDED


def test_a_document_named_like_an_app_is_never_the_app(desk):
    desk._windows = [NAMED_CAMERA]
    assert desktop.working_window("camera") is None
    assert desktop.working_window("word") == NAMED_CAMERA  # it is Word's window


@pytest.mark.parametrize(
    ("wanted", "name", "least"),
    [("save", "Save", 1.0), ("blank", "Blank workbook", 0.92), ("workbook", "Blank workbook", 0.85),
     ("adress bar", "Address bar", 0.75)],
)  # fmt: skip
def test_names_match_as_a_person_would_say_them(wanted, name, least):
    assert desktop.match_score(wanted, name) >= least


def test_unrelated_and_too_short_names_do_not_match():
    assert desktop.match_score("print", "Save") == 0.0
    assert desktop.match_score("s", "Save") == 0.0  # one letter is not a name


def test_an_interactive_control_beats_a_label_of_the_same_name(desk):
    control, seen = desktop.find_control(EXCEL, "save", timeout=0)
    assert (control.name, control.kind) == ("Save", "Button")
    assert "Blank workbook" in seen


def test_a_missing_control_names_the_nearest_ones(desk):
    with pytest.raises(
        DesktopError, match="nothing named 'Blank workbok'.*nearest: Blank document"
    ):
        desktop.find_control(WORD, "Blank workbok", timeout=0)


def test_the_watcher_reports_each_change_of_app_and_ignores_terminals(desk):
    seen: list[Window] = []
    watcher = desktop.ForegroundWatcher(seen.append, desk=desk)
    watcher.poll()
    watcher.poll()  # the same window: reported once
    desk.front = TERMINAL
    watcher.poll()
    desk.front = WORD
    watcher.poll()
    assert seen == [EXCEL, WORD]


# ------------------------------------------------------------------ ui.click
def test_click_plans_the_exact_control_and_where(desk):
    plan = ui.click.plan("blank workbook", "excel")
    assert plan.found == "Blank workbook"
    assert [c.describe() for c in plan.changes] == [
        "click 'Blank workbook' (listitem) in Excel (Book1 - Excel)"
    ]
    assert desk.done == []  # planning is read-only


def test_click_applies_exactly_the_planned_control(desk, journal):
    plan = ui.click.plan("save", "")
    result = ui.click.apply(plan, journal=journal, trace_id="t")
    assert result["done"] == [{"action": "click", "target": "Save", "kind": "Button",
                               "where": "Excel (Book1 - Excel)", "how": "invoked"}]  # fmt: skip
    assert desk.done == [("activate", EXCEL.handle), ("invoke", EXCEL.handle, "Save", "Button")]
    assert journal.entries("t") == []  # nothing on disk changed


def test_click_on_a_minimized_window_says_it_will_bring_it_forward(desk):
    desk._minimized = {EXCEL.handle}
    plan = ui.click.plan("insert", "excel")
    assert plan.changes[0].describe().startswith("bring Excel (Book1 - Excel) to the front")


def test_click_refuses_what_is_not_on_screen(desk):
    with pytest.raises(PlanError, match="nothing named 'Print'"):
        ui.click.plan("Print", "word")
    with pytest.raises(PlanError, match="say what to click"):
        ui.click.plan("  ", "")


def test_a_control_gone_by_apply_is_reported_not_done(desk, journal):
    plan = ui.click.plan("save", "")
    desk._controls[EXCEL.handle] = []
    result = ui.click.apply(plan, journal=journal, trace_id="t")
    assert result["done"] == [] and "nothing named 'Save'" in result["skipped"][0]["reason"]
    assert not app_action_done(result, {}, None).passed


# ------------------------------------------------------------------ ui.type_text
def test_type_plans_and_types_the_words_exactly(desk, journal):
    plan = ui.type_text.plan("Dear team, {draft}", "word")
    assert plan.changes[0].describe() == 'type "Dear team, {draft}" into Word (Document1 - Word)'
    result = ui.type_text.apply(plan, journal=journal, trace_id="t")
    assert desk.done == [("type", WORD.handle, "Dear team, {draft}")]
    assert app_action_done(result, {}, None).passed


def test_type_refuses_nothing_and_too_much(desk):
    with pytest.raises(PlanError, match="say what to type"):
        ui.type_text.plan("   ", "")
    with pytest.raises(PlanError, match="5,000"):
        ui.type_text.plan("x" * 5001, "")


# ------------------------------------------------------------------ office.new_document
def test_new_document_names_the_app_and_whether_it_starts(desk, journal):
    plan = ui.new_document.plan("excel")
    assert plan.changes[0].describe() == "a new blank workbook in Excel"
    starting = ui.new_document.plan("powerpoint")
    assert starting.changes[0].describe() == "a new blank presentation in Powerpoint (starting " \
                                             "Powerpoint)"  # fmt: skip
    result = ui.new_document.apply(plan, journal=journal, trace_id="t")
    assert desk.done == [("office_new", "excel")] and app_action_done(result, {}, None).passed


def test_new_document_refuses_an_app_that_is_not_office(desk):
    with pytest.raises(PlanError, match="say which"):
        ui.new_document.plan("notepad")


# ------------------------------------------------------------------ the check
def test_the_check_needs_something_done_and_nothing_skipped():
    assert not app_action_done({"done": [], "skipped": []}, {}, None).passed
    assert not app_action_done({"planned": 1}, {}, None).passed
    ok = app_action_done({"done": [{"action": "click", "target": "OK", "where": "Word"}],
                          "skipped": []}, {}, None)  # fmt: skip
    assert ok.passed and "click 'OK' in Word" in ok.reason


# ------------------------------------------------------------------ specs, gate, executor
@pytest.mark.parametrize("capability", ["ui.click", "ui.type_text", "office.new_document"])
def test_the_specs_are_honest_about_what_they_are(registry, capability):
    spec = registry.get(capability)
    assert str(spec.side_effects) == "APP_STATE" and spec.reversible is False
    assert str(spec.confirmation) == "CONFIRM"  # APP_STATE may never be AUTO
    assert str(spec.capability_class) == "ACTION"


def test_the_gate_asks_shows_the_act_and_promises_no_undo(registry, desk):
    spec = registry.get("ui.click")
    plan = ui.click.plan("save", "excel")
    words = classify("click the save button in excel")
    decision = decide(spec, combine(words, spec.side_effects), plan.params, changes=plan.changes)
    assert decision.required and not decision.always
    assert decision.acts == ("click 'Save' (button) in Excel (Book1 - Excel)",)
    assert decision.writes == () and decision.opens == ()
    assert "vesper undo" not in decision.undo and "cannot take it back" in decision.undo


def test_a_spoken_click_still_asks(registry, desk):
    spec = registry.get("ui.click")
    plan = ui.click.plan("save", "excel")
    words = classify("click save")
    decision = decide(spec, combine(words, spec.side_effects), plan.params, changes=plan.changes,
                      spoken=True)  # fmt: skip
    assert decision.required


def test_through_the_executor_planned_applied_and_verified(registry, desk, journal, tmp_path):
    spec = registry.get("ui.click")
    executor = Executor(runs_root=tmp_path / "runs")
    params = {"target": "insert", "app": "excel"}
    planned = executor.plan_action(spec, params)
    assert planned.planned, planned.reason
    execution = executor.execute(spec, params, journal=journal, trace_id="t1", plan=planned.plan)
    assert execution.succeeded, execution.reason
    assert ("invoke", EXCEL.handle, "Insert", "TabItem") in desk.done
    assert {c.name for c in execution.verification.runs} >= {"app_action_done"}


def test_a_plan_that_cannot_be_made_reaches_the_person(registry, desk, tmp_path):
    planned = Executor(runs_root=tmp_path / "runs").plan_action(
        registry.get("ui.click"), {"target": "Print", "app": "word"}
    )
    assert not planned.planned and "nothing named 'Print'" in planned.reason


# ------------------------------------------------------------------ from the words
@pytest.mark.parametrize(
    ("text", "target", "app"),
    [
        ("click the save button", "save", ""),
        ("select Insert tab in excel", "Insert", "excel"),
        ("click on File in microsoft word", "File", "word"),
        ("click 'Blank workbook' in excel", "Blank workbook", "excel"),
        ("tap the Address and search bar in chrome", "Address and search bar", "chrome"),
        ("click the user's profile", "user's profile", ""),
    ],
)
def test_what_to_click_and_where_from_the_words(registry, text, target, app):
    extraction = extract(registry.get("ui.click"), text)
    assert extraction.params["target"] == target
    assert extraction.params.get("app", "") == app


@pytest.mark.parametrize(
    ("text", "typed", "app"),
    [
        ("type hello world", "hello world", ""),
        ("type meet me in the park in word", "meet me in the park", "word"),
        ("type hello into file explorer", "hello", "file explorer"),
        ("enter 42 in excel", "42", "excel"),
        ("type 'Dear team, in short' in word", "Dear team, in short", "word"),
        ("type don't stop, it's fine", "don't stop, it's fine", ""),
    ],
)
def test_what_to_type_and_where_from_the_words(registry, text, typed, app):
    extraction = extract(registry.get("ui.type_text"), text)
    assert extraction.params["text"] == typed
    assert extraction.params.get("app", "") == app


@pytest.mark.parametrize(
    ("text", "app"),
    [("select a blank workbook", "excel"), ("open a new presentation", "powerpoint"),
     ("create a new blank document in word", "word")],
)  # fmt: skip
def test_which_office_app_from_the_words(registry, text, app):
    assert extract(registry.get("office.new_document"), text).params["app"] == app


def test_two_office_apps_are_a_question(registry):
    extraction = extract(registry.get("office.new_document"), "a blank sheet in powerpoint")
    assert "app" not in extraction.params and extraction.missing == ("app",)


@pytest.mark.parametrize(
    ("capability", "name", "text", "named"),
    [
        ("ui.click", "target", "click the save button", True),
        ("ui.click", "target", "select Insert tab in excel", True),
        ("ui.click", "target", "the search box in chrome", False),  # no pressing verb
        ("ui.click", "target", "best search engines for papers", False),
        ("ui.type_text", "text", "type hello world in notepad", True),
        ("ui.type_text", "text", "hello world in notepad", False),
        ("office.new_document", "app", "select a blank workbook", True),
        ("office.new_document", "app", "a blank sheet in powerpoint", True),  # asked, not hidden
        ("office.new_document", "app", "open a new blank one", False),
    ],
)
def test_offered_only_when_the_words_press_type_or_name_office(registry, capability, name, text,
                                                                named):  # fmt: skip
    from vesper.core.parameters import named_in_request

    assert named_in_request(registry.get(capability), name, text) is named
