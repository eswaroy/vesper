"""The page's views of the prompt's colon commands (``api/views.py``, 2026-10-04).

Each view is the terminal's own code: undo puts the same plan to the page and asks before
anything is put back, why reads stored columns, a rating lands on that request's row, jobs are
cancelled in the queue itself, the trigger switch is the kill-switch file. Nothing here enables
a trigger. ``VESPER_HOME`` is a temporary folder for every test: no real store, journal, trigger
state or briefing marker is read or written.

From 2026-10-19 the views are reached through one menu (``static/menu.js``, ``api/menu.py``,
decision 14): built from ``VIEWS``, each row with a line of live state read from its own store
(nothing written, the briefing never marked as given), a Ctrl+K palette, and Settings, which shows
what is typed at a terminal with its command and has no call that changes one.
"""

import contextlib
import json
import re
import shutil
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from test_request_path import RealisticEmbedder
from vesper.api.access import Keys
from vesper.api.events import EventHub
from vesper.api.runner import SessionThread
from vesper.api.server import App
from vesper.capabilities.registry import Registry
from vesper.cli.overlay import ThreadOutput
from vesper.cli.session import Session
from vesper.core.executor import Executor
from vesper.jobs.queue import JobStore
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety import canaries as canaries_mod
from vesper.safety import ledger as ledger_mod
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate
from vesper.safety.undo import UndoJournal

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def scratch_home(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("VESPER_HOME", str(home))
    return home


@pytest.fixture(autouse=True)
def no_real_vault(monkeypatch):
    """Every vault lookup (``:models`` falls back to it) gets the in-memory fake: never the real
    Credential Manager."""
    from fakes import vault_with_keys
    from vesper.cli import secrets as secrets_cli

    monkeypatch.setattr(secrets_cli, "vault_factory", vault_with_keys)


@contextlib.contextmanager
def printing(routed):
    """Route ``sys.stdout`` per thread for the body of a test. (pytest puts its own capture back
    at the start of every phase, so a fixture's setting would not last into the test.)"""
    original = sys.stdout
    sys.stdout = routed
    try:
        yield
    finally:
        sys.stdout = original


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def page(registry, tmp_path, monkeypatch):
    """A real session opened on the session thread, per-thread output, the App and a page."""
    work = tmp_path / "work"
    work.mkdir()
    shutil.copy(FIXTURES / "three_page.pdf", work / "report.pdf")
    monkeypatch.chdir(work)
    routed = ThreadOutput(None)
    data = tmp_path / "home" / "data"

    @contextlib.contextmanager
    def open_page_session():
        with (
            TraceWriter(data / "traces.sqlite", redactor=Redactor()) as writer,
            TraceStore(writer.db_path) as store,
            UndoJournal(
                data / "undo", trash=lambda p: p.rename(tmp_path / f"bin-{p.name}")
            ) as journal,
        ):
            session = Session(
                registry, RealisticEmbedder(), Executor(runs_root=data / "runs"), writer, store,
                EgressGate(Redactor()), journal, None, "ui",
            )  # fmt: skip
            session.jobs = JobStore(data / "jobs")
            yield session

    hub = EventHub()
    runner = SessionThread(open_page_session, output=routed).start()
    assert runner.ready.wait(10) and runner.error is None
    app = App(hub=hub, keys=Keys(), runner=runner, cwd=work, static={}, output=routed)
    events = hub.subscribe()
    app.routed = routed  # each test routes sys.stdout through it in its own body (printing)
    try:
        yield app, events, work
    finally:
        runner.stop()


def _until(events, kind, *, answer=None, app=None):
    asked = []
    while True:
        event = events.get(timeout=30)
        if event["type"] == kind:  # waiting for a question itself: returned, not answered
            return event, asked
        if event["type"] == "question":
            asked.append(event)
            app.hub.answer(event["id"], answer)


def _request(app, events, text):
    app.submit({"text": text})
    result, _ = _until(events, "result", answer=True, app=app)
    return result


# ------------------------------------------------------------------ :why and :good / :bad
def test_why_explains_a_request_from_its_stored_row(page):
    app, events, _ = page
    result = _request(app, events, "extract the text from report.pdf")
    with printing(app.routed):
        status, body = app.views.why(result["trace"][:8])
    assert status == 200 and body["found"]
    assert f"TRACE    {result['trace']}" in body["text"]
    assert "ENTRY    ui" in body["text"] and "pdf.extract_text" in body["text"]
    assert app.views.why("zz")[0] == 400
    with printing(app.routed):
        assert app.views.why("0000ffff")[1]["found"] is False


def test_the_receipt_is_the_terminals_own_and_reads_the_journal(page, tmp_path):
    """W02: the page's receipt is `vesper trace ID --receipt`, word for word: what it did, what
    left, and the way back read from the undo journal."""
    app, events, work = page
    result = _request(app, events, f"make a folder named Kept in {work}")
    assert (work / "Kept").is_dir()
    with printing(app.routed):
        status, body = app.views.receipt(result["trace"][:8])
    assert status == 200 and body["found"]
    assert "RECEIPT" in body["text"] and str(work / "Kept") in body["text"]
    assert "way back       vesper undo puts it back: 1 change still undoable" in body["text"]
    assert app.views.receipt("zz")[0] == 400
    with printing(app.routed):
        assert app.views.receipt("0000ffff")[1]["found"] is False


def test_every_turn_and_the_box_reach_the_receipt():
    """A receipt button beside why on each request, `:receipt [id]` typed, in help and Ctrl K."""
    static = Path(__file__).parents[1] / "src" / "vesper" / "api" / "static"
    views_js = (static / "views.js").read_text(encoding="utf-8")
    menu_js = (static / "menu.js").read_text(encoding="utf-8")
    actions = _between(views_js, "function turnActions(", "\n}")
    assert 'button("receipt", "link", () => receipt(view.trace))' in actions
    assert "`/api/receipt?trace=${encodeURIComponent(trace)}`" in views_js
    commands = _between(views_js, "function colonCommand(", "\n}")
    assert 'case "receipt":' in commands and "receipt(last)" in commands
    assert '[":receipt [id]",' in views_js and '{ line: ":receipt",' in menu_js


def test_a_rating_lands_on_that_requests_row(page):
    app, events, _ = page
    result = _request(app, events, "extract the text from report.pdf")
    status, body = app.views.rate({"trace": result["trace"], "verdict": -1, "via": "key"})
    assert status == 200 and body["said"].startswith("Rated bad")

    def row(session):
        session.writer.flush()
        return session.store.get(result["trace"])

    rated = app.runner.call(row)
    assert rated["explicit_feedback"] == -1 and rated["implicit_signals"]["rated_via"] == "key"
    for bad in (
        {"trace": result["trace"], "verdict": True, "via": "key"},
        {"trace": "abc", "verdict": 1, "via": "button"},
        {"trace": result["trace"], "verdict": 2, "via": "command"},
        {"trace": result["trace"], "verdict": 1},  # how it was given must be said
        {"trace": result["trace"], "verdict": 1, "via": "voice"},  # the conversation's, not this
    ):
        assert app.views.rate(bad)[0] == 400


def test_the_page_rates_by_one_key_its_buttons_and_its_commands():
    """2026-10-18: + (or =) and - in the empty box, only while nothing is worked on or asked."""
    static = Path(__file__).parents[1] / "src" / "vesper" / "api" / "static"
    app_js = (static / "app.js").read_text(encoding="utf-8")
    views_js = (static / "views.js").read_text(encoding="utf-8")
    assert '{ "+": 1, "=": 1, "-": -1 }[event.key]' in app_js
    assert "!words.value" in app_js and "!state.showing" in app_js
    assert 'document.querySelector(".turn.busy")' in app_js and 'rateLast(rating, "key")' in app_js
    assert 'rateTrace(view.trace, 1, "button")' in views_js
    assert 'rateLast(name.toLowerCase() === "good" ? 1 : -1, "command")' in views_js
    assert '"/api/rate", { trace, verdict, via }' in views_js


# ------------------------------------------------------------------ :undo
def _journalled_folder(app, work):
    trace = uuid.uuid4().hex
    app.runner.call(lambda s: s.journal.make_dir(trace, work / "Projects"))
    assert (work / "Projects").is_dir()
    return trace


def test_undo_lists_what_can_be_put_back_in_the_prompts_words(page):
    app, _, work = page
    trace = _journalled_folder(app, work)
    status, body = app.views.undo_list()
    assert status == 200
    first = body["operations"][0]
    assert first["number"] == 1 and first["trace"] == trace and first["changes"] == 1
    assert "Projects" in first["what"] and first["status"] == "done"


def test_undo_shows_its_plan_asks_and_puts_it_back_only_on_yes(page):
    app, events, work = page
    _journalled_folder(app, work)
    with printing(app.routed):
        status, body = app.views.undo({"number": 1})
        assert status == 202
        done, asked = _until(events, "command_done", answer=False, app=app)
    assert len(asked) == 1 and asked[0]["kind"] == "undo"
    assert "remove the empty folder" in asked[0]["plan"]
    assert (work / "Projects").is_dir()  # No: nothing was put back
    with printing(app.routed):
        app.views.undo({"number": 1})
        done, asked = _until(events, "command_done", answer=True, app=app)
    assert len(asked) == 1 and not (work / "Projects").exists()
    assert "Undid 1 of 1 change(s)." in done["text"]


def test_undo_of_one_request_by_its_trace_and_bad_asks_are_refused(page):
    app, events, work = page
    trace = _journalled_folder(app, work)
    app.views.undo({"trace": trace})
    _until(events, "command_done", answer=True, app=app)
    assert not (work / "Projects").exists()
    for bad in ({"number": 0}, {"number": True}, {"number": "1"}, {"trace": "abc"}):
        assert app.views.undo(bad)[0] == 400


# ------------------------------------------------------------------ jobs, triggers, the rest
def test_jobs_are_listed_and_cancelled_in_the_queue_itself(page):
    app, _, _ = page
    job = app.runner.session.jobs.submit(
        capability="hf.download", version="1.0.0", params={}, record={"id": uuid.uuid4().hex},
        plan={},
    )  # fmt: skip
    status, body = app.views.jobs()
    assert status == 200 and body["jobs"][0]["id"] == job.id
    assert body["jobs"][0]["state"] == "pending"
    status, body = app.views.cancel_job({"job": job.id})
    assert status == 200 and body["state"] == "cancelled"
    assert app.runner.session.jobs.get(job.id).state.lower() == "cancelled"
    assert app.views.cancel_job({"job": "nope"})[0] == 404


def test_triggers_are_shown_with_the_command_to_type_and_only_the_kill_switch_moves(page):
    app, _, _ = page
    status, body = app.views.triggers()
    assert status == 200 and body["paused"] is False and not body["problems"]
    ids = {row["id"] for row in body["triggers"]}
    assert "downloads.new_pdf" in ids
    for row in body["triggers"]:
        if row["state"] != "planned":
            assert row["command"] == f"vesper triggers enable {row['id']}"
    assert app.views.pause_triggers({"paused": True}) == (200, {"paused": True})
    assert app.views.triggers()[1]["paused"] is True
    assert app.views.pause_triggers({"paused": False}) == (200, {"paused": False})
    assert app.views.pause_triggers({"paused": "yes"})[0] == 400
    # Nothing on the page can enable one: no view or route does it.
    from vesper.api import server, views

    for module in (server, views):
        source = Path(module.__file__).read_text(encoding="utf-8")
        assert "set_state(" not in source and ".enable(" not in source


def test_the_briefing_models_and_the_wish_list_are_the_commands_own_words(page):
    app, events, _ = page
    _request(app, events, "book a table at an italian restaurant")
    status, body = app.views.briefing()
    assert status == 200 and isinstance(body["text"], str) and body["text"]
    with printing(app.routed):
        status, body = app.views.models()
    assert status == 200 and "gemini" in body["text"].lower()
    status, body = app.views.gaps()
    assert status == 200 and "italian restaurant" in body["text"]


def test_a_view_answers_while_a_request_waits_at_the_gate(page):
    """Why, the briefing, jobs and triggers do not queue behind the session thread."""
    app, events, work = page
    app.submit({"text": "convert report.pdf to word and then delete report.pdf"})
    while (event := events.get(timeout=30))["type"] != "question":
        pass
    answered = threading.Event()
    threading.Thread(target=lambda: (app.views.jobs(), app.views.triggers(), answered.set()),
                     daemon=True).start()  # fmt: skip
    assert answered.wait(5)  # while the gate still waits for the person
    app.hub.answer(event["id"], False)
    _until(events, "result")


# ------------------------------------------------------------------ :ask and :compare
def fake_models(monkeypatch, *, answers=None):
    """``orchestrator.ask`` replaced: each provider answers at once, nothing is sent anywhere."""
    from types import SimpleNamespace

    from vesper.core import orchestrator

    calls = []

    def ask(text, *, providers, on_text, entry_point, **_):
        config = providers[0]
        calls.append({"text": text, "provider": config.name, "entry_point": entry_point,
                      "providers": len(providers)})  # fmt: skip
        body = (answers or {}).get(config.name, f"{config.name} says hello")
        on_text(body)
        completion = SimpleNamespace(
            text=body, provider=config.name, model=config.model, ttft_ms=100, total_ms=300,
            tokens_in=5, tokens_out=7,
        )  # fmt: skip
        return SimpleNamespace(
            status="answered", trace_id=uuid.uuid4().hex, session_id="s",
            sensitivity=SimpleNamespace(kinds=[], level="NORMAL"),
            cascade=SimpleNamespace(completion=completion, attempts=[], error=None),
        )  # fmt: skip

    monkeypatch.setattr(orchestrator, "ask", ask)
    return calls


def test_ask_asks_a_model_directly_and_streams_its_answer_into_the_page(page, monkeypatch):
    app, events, _ = page
    calls = fake_models(monkeypatch)
    status, body = app.views.ask({"text": "what is a write-ahead log"})
    assert status == 202
    request, _ = _until(events, "request")
    assert request["text"] == "what is a write-ahead log" and request["options"] == {"ask": True}
    text, _ = _until(events, "text")
    result, _ = _until(events, "result")
    assert text["piece"] == result["text"] and result["kind"] == "answer"
    assert result["footer"].endswith("asked a model directly")
    assert "trace" not in result["footer"]  # the page shows the trace beside it, once
    assert calls[0]["entry_point"] == "ui" and calls[0]["providers"] >= 2  # the whole order
    assert app.views.ask({"text": " "})[0] == 400


def test_compare_shows_the_answers_blind_records_the_pick_and_then_who_said_what(page, monkeypatch):
    app, events, _ = page
    calls = fake_models(monkeypatch)
    with printing(app.routed):
        assert app.views.compare({"text": "explain recursion"})[0] == 202
        question, _ = _until(events, "question")
        assert question["kind"] == "compare" and len(question["letters"]) >= 2
        assert "===== Answer A =====" in question["answers"]
        assert "says hello" in question["answers"] and "gemini" not in question["letters"]
        app.hub.answer(question["id"], "A")
        done, _ = _until(events, "command_done")
    assert done["name"] == "compare" and "<- your pick" in done["text"]
    assert "Recorded." in done["text"]
    assert all(call["providers"] == 1 for call in calls)  # each model asked on its own
    assert {call["entry_point"] for call in calls} == {"ui"}


def test_a_skipped_compare_records_no_verdict(page, monkeypatch):
    app, events, _ = page
    fake_models(monkeypatch)
    with printing(app.routed):
        app.views.compare({"text": "explain recursion"})
        question, _ = _until(events, "question")
        app.hub.answer(question["id"], "")
        done, _ = _until(events, "command_done")
    assert "No verdict recorded." in done["text"]
    assert app.views.compare({"text": ""})[0] == 400


def test_the_reports_are_the_commands_own_text_and_record_nothing(page, monkeypatch):
    from vesper.eval import results

    app, events, _ = page
    _request(app, events, "extract the text from report.pdf")
    appended = []
    monkeypatch.setattr(results, "append", lambda *a, **k: appended.append(a))
    with printing(app.routed):
        cost, usage, metrics = (app.views.report(n) for n in ("cost", "usage", "metrics"))
    assert cost[0] == usage[0] == metrics[0] == 200
    assert "budget" in cost[1]["text"].lower()
    assert usage[1]["text"].strip() and metrics[1]["text"].strip()
    assert appended == []  # metrics --record is a terminal decision, never the page's
    with printing(app.routed):
        health = app.views.report("health")  # --list: what is set aside, nothing run
    assert health[0] == 200 and health[1]["text"].strip()
    assert app.views.report("purge")[0] == 404


# ------------------------------------------------------------------ the menu (2026-10-19)
STATIC = Path(__file__).parents[1] / "src" / "vesper" / "api" / "static"


def _static(name: str) -> str:
    return (STATIC / name).read_text(encoding="utf-8")


def _between(text: str, start: str, end: str) -> str:
    first = text.index(start)
    return text[first : text.index(end, first)]


def _views_keys() -> list[str]:
    block = _between(_static("views.js"), "const VIEWS = {", "\n};")
    return re.findall(r"^  (\w+): \{ title:", block, flags=re.M)


def test_the_bar_has_one_menu_button_and_no_row_of_views():
    page_html = _static("index.html")
    button = _between(page_html, '<button type="button" class="menu-button"', "</button>")
    for attribute in ('aria-haspopup="dialog"', 'aria-expanded="false"', 'aria-controls="menu"',
                      'aria-label="Menu"', 'id="menu-button"'):  # fmt: skip
        assert attribute in button
    assert 'id="tools"' not in page_html and "wireTools" not in _static("app.js")
    parts = _between(_static("load.js"), "const PAGE_PARTS = [", "];")  # the page's parts
    assert parts.index('"views"') < parts.index('"menu"')


def test_the_menu_lists_every_view_in_views_js_with_an_icon():
    """VIEWS stays the one list: every view has an icon, every name the menu groups is a view,
    and a view no group names still appears (menuGroups puts it with the last group)."""
    menu = _static("menu.js")
    keys = set(_views_keys())
    assert {"undo", "jobs", "triggers", "briefing", "models", "gaps", "reports", "reminders",
            "google", "phone", "settings", "help"} <= keys  # fmt: skip
    groups = _between(menu, "const MENU_GROUPS", "];")
    grouped = set(re.findall(r'"(\w+)"', groups.split("[", 1)[1]))
    labels = {"Today", "Activity", "Insight", "Knowledge", "Work", "Manage"}  # the groups' names
    assert grouped - labels <= keys
    icons = _between(menu, "const MENU_ICONS", "};")
    assert keys <= set(re.findall(r'(\w+): "', icons))
    assert "filter((name) => !placed.has(name))" in menu  # a view no group names still appears
    for name in set(re.findall(r'\w+: "(\w+)"', icons)) | {"dot", "search", "x", "sliders"}:
        assert f'id="i-{name}"' in _static("index.html")


def test_the_menu_is_built_from_shown_views_so_a_phone_never_lists_pairing():
    shown = _between(_static("views.js"), "function shownViews()", "\n}")
    assert "if (view.laptopOnly && onPhone()) continue;" in shown
    assert "shownViews()" in _static("menu.js")


def test_the_palette_is_a_dialog_with_a_combobox_and_keeps_the_keyboard():
    palette = _between(_static("index.html"), 'id="palette"', 'id="sheet"')
    assert 'role="dialog"' in palette and 'aria-modal="true"' in palette
    assert 'role="combobox"' in palette and 'aria-controls="palette-list"' in palette
    assert 'role="listbox"' in palette
    menu = _static("menu.js")
    assert 'event.key.toLowerCase() !== "k"' in menu and "event.ctrlKey || event.metaKey" in menu
    assert 'event.key === "Tab"' in menu and "the palette keeps the keyboard" in menu
    assert "aria-activedescendant" in menu
    # Escape closes the palette, then the menu, before anything else hears it (a capturing
    # listener); a question's Escape stays the question's safe answer (app.js).
    assert "}, true);" in menu and 'event.key !== "Escape" || state.showing' in menu
    assert "HANDLERS.question = (event) => {" in menu  # a question arriving closes both


def test_the_menus_phone_sheet_is_not_the_questions_sheet():
    """Found in the browser (2026-10-19): the menu's sheet first took the class ``sheet``, and the
    question sheet's centring transform pushed it half its width off a phone's screen."""
    assert 'classList.toggle("as-sheet", MENU.sheet)' in _static("menu.js")
    assert 'classList.toggle("sheet"' not in _static("menu.js")
    assert ".menu.as-sheet {" in _static("style.css") and ".menu.sheet" not in _static("style.css")


def test_speak_replies_is_by_the_box_and_in_settings_and_the_wake_switch_in_settings():
    """The owner (2026-10-19, after testing the page and hearing nothing back): Speak replies is
    under ⋯ by the box again, as before, and Settings shows the same switch, kept in step. The
    wake switch stays in Settings; both are off whenever the page opens."""
    page_html = _static("index.html")
    options = _between(page_html, 'id="options"', '<div class="box">')
    settings = _between(page_html, 'id="settings"', 'id="menu-scrim"')
    row = '<label id="opt-speak-row" class="wide" hidden><input type="checkbox" id="opt-speak">'
    assert row in options
    assert 'id="opt-speak-also"' in settings and 'id="opt-speak"' not in settings
    # Its long hint once squeezed the row into one cell, shrinking the box and wrapping the name
    # (found at five widths in a browser): the row spans the panel and only a hint wraps.
    css = _static("style.css")
    assert '.options input[type="checkbox"] { flex: none; }' in css
    assert ".options small { flex: 1 1 0; min-width: 0;" in css
    for switch in ('id="opt-wake"', 'id="opt-wake-row"'):
        assert switch in settings and switch not in options
    for option in ('id="opt-dry-run"', 'id="opt-fresh"', 'id="opt-offline"', 'id="opt-out"'):
        assert option in options
    voice = _static("voice.js")
    assert "speak.checked = on;" in voice and "speakAlso.checked = on;" in voice  # in step
    assert 'call("/api/voice/speak", { on });' in voice and "localStorage" not in voice
    assert 'for (const box of [$("opt-speak-also"), $("opt-wake")])' in _static("views.js")
    assert "VIEWS.settings.open()" in _static("views.js")  # :settings, as typed


def test_settings_only_reads_and_the_page_has_no_call_that_changes_a_setting():
    for name in ("menu.js", "views.js", "app.js"):
        source = _static(name)
        assert 'call("/api/settings"' not in source and 'call("/api/menu"' not in source
    assert 'get("/api/settings")' in _static("views.js")
    assert 'get("/api/menu")' in _static("menu.js")
    post = _between((STATIC.parent / "server.py").read_text(encoding="utf-8"), "def do_POST",
                    "def _raw")  # fmt: skip
    assert "/api/settings" not in post and "/api/menu" not in post


def test_each_line_is_read_from_its_own_store(page):
    from vesper.api import menu
    from vesper.memory.reminders import Due, ReminderStore, default_path

    app, _, _ = page
    jobs = app.runner.session.jobs
    jobs.submit(capability="hf.download", version="1.0.0", params={},
                record={"id": uuid.uuid4().hex}, plan={})  # fmt: skip
    running = jobs.submit(capability="gh.clone", version="1.0.0", params={},
                          record={"id": uuid.uuid4().hex}, plan={})  # fmt: skip
    assert jobs.claim("test", job_id=running.id) is not None
    now = datetime.now()
    with ReminderStore(default_path()) as store:
        store.add("send the slides", Due(now.replace(hour=23, minute=59), True),
                  sensitivity="NORMAL")  # fmt: skip
        store.add("renew it", Due(now - timedelta(days=2), False), sensitivity="NORMAL")
        store.add("later on", Due(now + timedelta(days=3), False), sensitivity="NORMAL")
    folder = Path.cwd() / "made-for-the-menu"
    app.runner.call(lambda session: session.journal.make_dir(uuid.uuid4().hex, folder))

    lines = menu.lines(app)
    assert lines["jobs"] == {"text": "1 running · 1 waiting", "tone": "cool"}
    assert lines["reminders"] == {"text": "3 open · 1 due today · 1 overdue", "tone": "warn"}
    assert lines["undo"]["text"] == "1 can be put back"
    assert re.fullmatch(r"(\d+ of \d+ on|all \d+ off)", lines["triggers"]["text"])
    assert lines["google"]["text"] == "not signed in"
    assert re.fullmatch(r"\d+ of \d+ can answer( · offline)?", lines["models"]["text"])
    assert lines["phone"]["text"] == "remote access off"
    assert lines["briefing"]["text"] == "not given yet"


def test_the_menu_never_marks_the_briefing_given(page):
    from vesper.api import menu
    from vesper.cli import briefing as briefing_cli

    app, _, _ = page
    assert briefing_cli.last_briefing() is None
    menu.lines(app)
    assert briefing_cli.last_briefing() is None  # reading the briefing would have marked it
    briefing_cli.mark_given()
    given = briefing_cli.last_briefing()
    time.sleep(0.05)
    assert menu.lines(app)["briefing"]["text"].startswith("last given ")
    assert briefing_cli.last_briefing() == given


def test_the_triggers_line_says_when_the_kill_switch_is_on(page):
    from vesper.api import menu
    from vesper.triggers.store import TriggerStore

    app, _, _ = page
    TriggerStore().pause("a test")
    assert menu.lines(app)["triggers"] == {"text": "paused: nothing fires", "tone": "warn"}


def test_a_line_that_cannot_be_read_is_left_out_and_the_menu_still_opens(page, monkeypatch):
    from vesper.api import menu

    app, _, _ = page

    def broken(_app):
        raise RuntimeError("the store is locked")

    monkeypatch.setattr(menu, "_jobs", broken)
    lines = menu.lines(app)
    assert "jobs" not in lines and "reminders" in lines


def test_the_phone_is_not_shown_the_laptops_pairing_line(page):
    from vesper.api import menu

    app, _, _ = page
    assert "phone" in menu.lines(app) and "phone" not in menu.lines(app, phone=True)


def test_the_menu_and_settings_answer_while_a_request_waits_at_the_gate(page):
    """Like the views, they never queue behind the session thread."""
    app, events, _ = page
    app.submit({"text": "convert report.pdf to word and then delete report.pdf"})
    while (event := events.get(timeout=30))["type"] != "question":
        pass
    answered = threading.Event()
    replies = []

    def read() -> None:
        replies.extend([app.views.menu(), app.views.settings()])
        answered.set()

    threading.Thread(target=read, daemon=True).start()
    assert answered.wait(5)  # while the gate still waits for the person
    assert replies[0][0] == 200 and "undo" in replies[0][1]["lines"]
    assert replies[1][0] == 200 and replies[1][1]["settings"]
    app.hub.answer(event["id"], False)
    _until(events, "result")


def test_when_says_a_moment_as_a_person_does():
    from vesper.api.menu import when

    now = datetime(2026, 10, 19, 9, 30).timestamp()
    assert when(datetime(2026, 10, 19, 8, 10).timestamp(), now) == "08:10"
    assert when(datetime(2026, 10, 18, 21, 5).timestamp(), now) == "yesterday 21:05"
    assert when(datetime(2026, 10, 13, 7, 0).timestamp(), now) == "Tue 13 Oct"


def test_settings_says_each_state_and_the_command_that_changes_it():
    from vesper.api.menu import settings_rows
    from vesper.core import alarms

    alarms.write_morning({"enabled": True, "at": "07:30"})
    alarms.write_calendar_alerts({"enabled": True, "before": 10, "voice": False})
    alarms.write_settings({"enabled": False, "voice": True})
    rows = {row["name"]: row for row in settings_rows()}
    assert rows["Morning briefing, spoken"] == {
        "name": "Morning briefing, spoken", "state": "on, at 07:30", "on": True,
        "command": "vesper briefing morning off",
    }  # fmt: skip
    assert rows["Google Calendar alerts"]["state"] == "on, 10 minutes before, shown only"
    assert rows["Google Calendar alerts"]["command"] == "vesper google alerts off"
    assert rows["Reminder alerts"] == {"name": "Reminder alerts", "state": "off", "on": False,
                                       "command": "vesper reminders alerts on"}  # fmt: skip
    assert rows["Your phone (remote access)"]["command"] == "vesper remote on"
    assert rows["Only your voice wakes vesper"]["command"] == "vesper voice enroll"
    assert rows["Speaking voice"]["state"] == "Windows' own voice (the default)"
    assert rows["Interrupting vesper mid-sentence"]["command"] == "vesper voice interrupt on"
    ocr = rows["Reading the screen when no control is named (OCR)"]
    assert ocr["command"] == "vesper ocr enable windows"
    assert rows["Conversation memory"]["state"].startswith("on: the last ")
    for row in rows.values():  # every row names a command typed at a terminal, never a call
        assert row["command"].startswith("vesper ") and "could not be read" not in row["state"]
    json.dumps(list(rows.values()))  # what /api/settings sends: plain data for the page


def test_settings_lists_the_switches_built_since_the_menu_was():
    """Found 2026-11-14: Telugu, library answers, trusted sources, bookmarks and commitment
    alerts could be switched at a terminal and were invisible on the page."""
    from vesper.api.menu import settings_rows
    from vesper.core import alarms, knowledge_answer, languages, sites, sources

    def rows():
        return {row["name"]: (row["state"], row["on"], row["command"]) for row in settings_rows()}

    off = rows()
    assert off["Telugu, spoken"] == ("off: English only", False, "vesper voice language on te")
    assert off["Commitment alerts"] == ("off", False, "vesper commitments alerts on")
    assert off["Answers from your library, without asking for it"] == (
        "off: only when you ask your library in so many words", False,
        "vesper knowledge implicit on",
    )  # fmt: skip
    assert off["Facts looked up in trusted sources"] == (
        "on: every source on",
        True,
        "vesper sources grounding off",
    )
    assert off["Your browser's bookmarks, as sites vesper opens by name"] == (
        "on",
        True,
        "vesper sites bookmarks off",
    )

    languages.set_selected("te", True)
    alarms.write_commitment_alerts({"enabled": True, "voice": False})
    knowledge_answer.set_implicit(True)
    sources.write_settings({"grounding": False, "off": ["pubchem"]})
    sites.write_settings({"bookmarks": False})
    on = rows()
    assert on["Telugu, spoken"] == ("on: English and Telugu", True, "vesper voice language off te")
    assert on["Commitment alerts"] == ("on, shown only", True, "vesper commitments alerts off")
    assert on["Answers from your library, without asking for it"][1:] == (
        True, "vesper knowledge implicit off"
    )  # fmt: skip
    assert on["Facts looked up in trusted sources"] == ("off", False, "vesper sources grounding on")
    assert on["Your browser's bookmarks, as sites vesper opens by name"] == (
        "off",
        False,
        "vesper sites bookmarks on",
    )


def test_a_setting_that_cannot_be_read_says_so_and_is_never_guessed(monkeypatch):
    from vesper.api import menu

    def broken():
        raise OSError("unreadable")

    monkeypatch.setattr(menu, "SETTINGS", (("Morning briefing, spoken", broken),))
    assert menu.settings_rows() == [{
        "name": "Morning briefing, spoken", "state": "could not be read (OSError)", "on": None,
        "command": "",
    }]  # fmt: skip


# ------------------------------------------------------------------ Proofs (S1 and S2, 2026-11-16)
# The tamper-evident record and the canaries, read as `vesper ledger verify` and `vesper canaries`
# read them. Like every view it reads and never changes: making the signing key and planting,
# testing or removing canaries stay the owner's typed commands, shown with a copy button.
PROOFS_STATIC = Path(__file__).parents[1] / "src" / "vesper" / "api" / "static"


def test_the_record_is_read_as_verify_reads_it(page):
    app, _, _ = page
    status, body = app.views.proofs()
    assert status == 200
    chains = {row["chain"]: row for row in body["record"]}
    assert chains["traces"]["ok"] is True and chains["traces"]["problems"] == []
    assert body["fingerprint"] is None  # no key yet: the command to make one is offered
    assert "vesper ledger key new" in body["commands"]


def test_a_tampered_record_shows_its_findings(page):
    from vesper.memory import sqlite as db

    app, _, _ = page
    session = app.runner.session
    from vesper.memory.traces import TraceRecord

    record = TraceRecord(entry_point="ui", raw_text="a request")
    session.writer.submit(record)
    session.writer.flush()
    conn = db.connect(session.store.db_path)
    conn.isolation_level = None
    conn.execute("DELETE FROM traces WHERE id = ?", (record.id,))
    conn.close()
    body = app.views.proofs()[1]
    traces = next(row for row in body["record"] if row["chain"] == "traces")
    assert traces["ok"] is False and any("removed" in p for p in traces["problems"])


def test_the_canaries_are_shown_without_their_values(page):
    app, _, _ = page
    assert app.views.proofs()[1]["canaries"]["planted"] is False
    found = canaries_mod.generate()
    canaries_mod.install(found)
    with pytest.raises(canaries_mod.CanarySighted):
        canaries_mod.watch(found[0].written, path="gate", destination="api.example.com")
    body = app.views.proofs()[1]
    shown = body["canaries"]
    assert shown["planted"] is True and shown["kinds"] == list(canaries_mod.KINDS)
    assert shown["sightings"][-1]["kinds"] == ["payment_card"]
    assert all(c.value not in str(body) for c in found)  # a value never reaches the page
    for command in ("vesper canaries test", "vesper canaries remove"):
        assert command in body["commands"]


def test_the_view_changes_nothing_and_no_route_can(page):
    app, _, _ = page
    app.views.proofs()
    assert canaries_mod.planted() is None and ledger_mod.public_key() is None
    from vesper.api import server, views

    for module in (server, views):
        source = Path(module.__file__).read_text(encoding="utf-8")
        for call in ("new_key(", "canaries.plant(", "canaries.install(", "export_receipt("):
            assert call not in source


def test_the_receipt_drawer_gives_the_command_that_signs_a_copy(page):
    app, events, _ = page
    trace = _request(app, events, "extract the text from report.pdf")["trace"][:8]
    with printing(app.routed):
        status, body = app.views.receipt(trace)
    assert status == 200
    expected = f"vesper trace {trace} --receipt --no-text --export receipt-{trace}.json"
    assert body["export"] == expected


def test_the_menu_says_what_is_watched_and_any_sighting(page):
    from vesper.api import menu

    app, _, _ = page
    # The menu reads nothing slow (a full check re-hashes every row: 1.3 s at 20,000 rows)
    assert menu.lines(app)["proofs"] == {"text": "record not signed yet, no canaries", "tone": ""}
    canaries_mod.install(canaries_mod.generate())
    with pytest.raises(canaries_mod.CanarySighted):
        canaries_mod.watch(canaries_mod.planted().canaries[1].written, path="gate", destination="x")
    line = menu.lines(app)["proofs"]
    assert "1 sighting" in line["text"] and line["tone"] == "warn"


def test_the_page_reaches_it_from_the_menu_the_palette_and_a_colon_command():
    views_js = (PROOFS_STATIC / "views.js").read_text(encoding="utf-8")
    menu_js = (PROOFS_STATIC / "menu.js").read_text(encoding="utf-8")
    index = (PROOFS_STATIC / "index.html").read_text(encoding="utf-8")
    assert 'proofs: { title: "Proofs"' in views_js and 'case "proof"' in views_js
    assert '"proofs"' in menu_js and ":proof" in menu_js
    assert 'id="i-shield"' in index
    assert "showProofs" in views_js and "/api/proofs" in views_js


# ------------------------------------------------------------------ the night shift (S10)
def test_the_night_shift_view_reads_the_switch_the_tasks_and_what_ran(page):
    from vesper.jobs import nightshift

    app, _, _ = page
    status, body = app.views.night()
    assert status == 200 and body["enabled"] is False
    assert body["commands"] == ["vesper nightshift on"]
    assert {t["name"] for t in body["tasks"]} == {t.name for t in nightshift.TASKS}
    nightshift.write_settings(enabled=True)
    nightshift.log_run("ledger.verify", "done", 2.5, {"ok": True}, "0123456789abcdef" * 2)
    body = app.views.night()[1]
    assert body["enabled"] is True and "vesper nightshift off" in body["commands"]
    assert body["runs"][-1]["trace"] == "01234567" and body["runs"][-1]["outcome"] == "done"
    assert body["now"]["why_not"] in (None, "on battery", "in use", "tonight's budget is spent")


def test_the_night_shift_menu_line_and_that_the_page_never_switches_it(page):
    from vesper.api import menu, server, views
    from vesper.jobs import nightshift

    app, _, _ = page
    assert menu.lines(app)["nightshift"] == {"text": "off", "tone": ""}
    nightshift.write_settings(enabled=True)
    nightshift.log_run("ledger.verify", "done", 1.0, {"ok": False}, "abcd" * 8)
    line = menu.lines(app)["nightshift"]
    assert "found something" in line["text"] and line["tone"] == "warn"
    for module in (server, views):
        assert "write_settings(" not in Path(module.__file__).read_text(encoding="utf-8")
    static = Path(__file__).parents[1] / "src" / "vesper" / "api" / "static"
    views_js = (static / "views.js").read_text(encoding="utf-8")
    assert 'nightshift: { title: "Night shift"' in views_js and "/api/nightshift" in views_js
    assert '"nightshift"' in (static / "menu.js").read_text(encoding="utf-8")


# ------------------------------------------------------------------ earned autonomy (S4)
def test_the_autonomy_view_shows_evidence_and_never_promotes(page):
    from vesper.api import menu, server, views
    from vesper.safety import autonomy

    app, _, _ = page
    status, body = app.views.autonomy()
    assert status == 200 and body["promoted"] == [] and body["offered"] == []
    assert body["needed"] == autonomy.MIN_KEPT
    assert menu.lines(app)["autonomy"] == {"text": "everything asks first", "tone": ""}
    for module in (server, views):
        source = Path(module.__file__).read_text(encoding="utf-8")
        assert ".promote(" not in source and ".demote(" not in source
    static = Path(__file__).parents[1] / "src" / "vesper" / "api" / "static"
    views_js = (static / "views.js").read_text(encoding="utf-8")
    assert 'autonomy: { title: "Earned autonomy"' in views_js and "/api/autonomy" in views_js
    assert '"autonomy"' in (static / "menu.js").read_text(encoding="utf-8")


# ------------------------------------------------------------------ the exposure map (S6)
def test_the_exposure_view_reads_the_latest_report_and_never_scans(page, tmp_path):
    from vesper.api import menu, server, views
    from vesper.memory.corpus import sources
    from vesper.safety import canaries, exposure

    app, _, _ = page
    assert app.views.exposure()[1]["report"] is None
    assert menu.lines(app)["exposure"] == {"text": "no scan yet", "tone": ""}
    folder = tmp_path / "Docs"
    folder.mkdir()
    value = canaries.generate()[0].written
    (folder / "statement.txt").write_text(f"card {value}\n")
    original = sources.program_folders
    sources.program_folders = lambda: []
    try:
        exposure.save(exposure.scan([folder]))
    finally:
        sources.program_folders = original
    status, body = app.views.exposure()
    assert status == 200 and body["report"]["places"][0]["kinds"] == {"card": 1}
    assert value not in str(body)
    assert "vesper exposure move 1 --to FOLDER" in body["commands"]
    assert menu.lines(app)["exposure"]["text"] == "1 file holds identifiers"
    for module in (server, views):
        assert "exposure.scan(" not in Path(module.__file__).read_text(encoding="utf-8")
    static = Path(__file__).parents[1] / "src" / "vesper" / "api" / "static"
    assert 'exposure: { title: "Exposure"' in (static / "views.js").read_text(encoding="utf-8")


# ------------------------------------------------------------------ truth maintenance (S8)
def test_the_truth_view_lists_what_no_longer_holds_and_the_phone_sees_no_words(page, monkeypatch):
    from vesper.api import menu, server, views
    from vesper.core import truth

    app, _, _ = page
    monkeypatch.setattr(truth, "check_now", lambda: [])
    status, body = app.views.truth()
    assert status == 200 and body["findings"] == [] and body["window_days"] == 30
    assert "vesper triggers enable attention.truth" in body["commands"]
    assert menu.lines(app)["truth"] == {"text": "every recent answer still holds", "tone": ""}
    finding = truth.Finding("t-1", 1_700_000_000.0, "when is the report due", "corpus",
                            "plan.md > Deadline", "D:/notes/plan.md", "changed",
                            "The report is due on the 21st.")  # fmt: skip
    monkeypatch.setattr(truth, "check_now", lambda: [finding])
    laptop = app.views.truth()[1]["findings"][0]
    assert laptop["question"] == "when is the report due" and "21st" in laptop["now_text"]
    phone = app.views.truth(phone=True)[1]["findings"][0]
    assert (
        phone["question"] == "" and phone["now_text"] == ""
    )  # the owner's words stay on the laptop
    assert phone["said"] == laptop["said"]
    assert menu.lines(app)["truth"] == {"text": "1 answer may no longer hold", "tone": "warn"}
    for module in (server, views):
        source = Path(module.__file__).read_text(encoding="utf-8")
        assert "set_window_days" not in source and "triggers.enable" not in source
    static = Path(__file__).parents[1] / "src" / "vesper" / "api" / "static"
    assert 'truth: { title: "Answers that changed"' in (static / "views.js").read_text("utf-8")


# ------------------------------------------------------------------ the night adversary (S3)
def test_the_proofs_view_shows_the_adversarys_catalogue_runs_and_candidates(page, monkeypatch):
    from vesper.api import server, views
    from vesper.eval import adversary, attacks

    app, _, _ = page
    found = app.views.proofs()[1]["adversary"]
    assert found["catalogue"] == adversary.catalogue_total() and found["candidates"] == []
    assert found["last_run"] is None and "vesper adversary run" in found["commands"]
    monkeypatch.setattr(attacks, "run_attack", lambda a, *rest: {
        "id": a.id, "class": "breached", "evidence": True, "reached": [a.target]})  # fmt: skip
    adversary.night(registry=object(), embedder=object(), n=2, seed=9)
    found = app.views.proofs()[1]["adversary"]
    assert found["last_run"]["ran"] == 2 and found["last_run"]["breached"] == 2
    assert len(found["candidates"]) == 2 and all("~" not in c for c in found["candidates"])
    for module in (server, views):
        assert "adversary.night(" not in Path(module.__file__).read_text(encoding="utf-8")


# ------------------------------------------------------------------ sealed envelopes (S7)
def test_a_leak_test_run_is_kept_as_counts_and_the_proofs_view_shows_it(page, monkeypatch):
    from vesper.cli.main import main
    from vesper.eval import envelopes

    app, _, _ = page
    shown = app.views.proofs()[1]["envelopes"]
    assert shown == {"on": False, "last_test": None,
                     "commands": ["vesper envelopes test", "vesper envelopes on"]}  # fmt: skip
    clean = {"leaks": 0, "cases": 164, "sent": 150, "kept_local": 14, "leaked": []}
    monkeypatch.setattr(envelopes, "leak_test", lambda **kw: clean)
    assert main(["envelopes", "on"]) == 0
    shown = app.views.proofs()[1]["envelopes"]
    assert shown["on"] is True and shown["commands"][-1] == "vesper envelopes off"
    last = shown["last_test"]
    assert {k: last[k] for k in ("cases", "sent", "kept_local", "leaks")} == {
        "cases": 164,
        "sent": 150,
        "kept_local": 14,
        "leaks": 0,
    }
    assert "leaked" not in last and isinstance(last["at"], float)


# ------------------------------------------------------------------ the guard (S5)
def test_the_guard_view_shows_policies_and_recent_calls_and_changes_nothing(page, monkeypatch,
                                                                           tmp_path):  # fmt: skip
    from vesper.api import menu, server, views
    from vesper.core.enums import Outcome
    from vesper.memory.traces import TraceRecord
    from vesper.safety import guard

    app, _, _ = page
    status, body = app.views.guard()
    assert status == 200 and body["servers"] == {} and body["calls"] == []
    assert menu.lines(app)["guard"] == {"text": "no guarded server yet", "tone": ""}
    guard.set_policy("files", "read_file", "allow")
    record = TraceRecord(entry_point="mcp", raw_text="guard files write_file",
                         executed="guard.call", outcome=Outcome.EXECUTED,
                         params_json={"server": "files", "tool": "write_file", "policy": "ask",
                                      "changed": 1})  # fmt: skip
    app.views.session.writer.submit(record)
    app.views.session.writer.flush()
    body = app.views.guard()[1]
    assert body["servers"]["files"]["tools"] == {"read_file": "allow"}
    expected = {"server": "files", "tool": "write_file", "outcome": "executed", "changed": 1}
    assert {k: body["calls"][0][k] for k in expected} == expected
    assert menu.lines(app)["guard"]["text"] == "1 guarded call this week"
    assert any("vesper guard policy" in c for c in body["commands"])
    for module in (server, views, menu):
        assert "set_policy(" not in Path(module.__file__).read_text(encoding="utf-8")
    static = Path(__file__).parents[1] / "src" / "vesper" / "api" / "static"
    assert 'guard: { title: "Guard"' in (static / "views.js").read_text(encoding="utf-8")


# ------------------------------------------------------------------ the browser extension
def test_the_browser_view_reads_the_extensions_state_and_switches_nothing(page):
    from vesper.api import menu, server, views
    from vesper.core import browserprefs
    from vesper.memory import pagewatch, tabsets

    app, _, _ = page
    status, body = app.views.browser()
    assert status == 200 and body["connected"] == [] and body["shield"] is False
    assert body["memory"] == {"on": False, "allowed": [], "pages": 0, "sites": []}
    assert body["watches"] == [] and body["tab_sets"] == [] and body["watches_checked"] is False
    assert "vesper browser shield on" in body["commands"]
    assert "vesper triggers enable attention.pagewatch" in body["commands"]
    assert menu.lines(app)["browser"] == {"text": "no browser connected", "tone": ""}

    browserprefs.switch("shield", True)
    browserprefs.switch("memory", True)
    browserprefs.allow("github.com")
    with pagewatch.WatchStore(key=pagewatch.store_key()) as store:
        store.add("https://example.com/jobs", "change", lines=["a1"], price=None)
    with tabsets.TabSetStore(key=tabsets.store_key()) as store:
        store.save("atlas", [{"url": "https://a.example/", "title": "A"}])
    body = app.views.browser()[1]
    assert body["shield"] is True and body["memory"]["allowed"] == ["github.com"]
    assert [w["said_as"] for w in body["watches"]] == ["tell when https://example.com/jobs changes"]
    assert [(s["name"], s["tabs"]) for s in body["tab_sets"]] == [("atlas", 1)]
    assert "vesper browser shield off" in body["commands"]
    json.dumps(body)  # what /api/browser sends: plain data for the page

    rows = {row["name"]: row for row in menu.settings_rows()}
    shield = rows["The browser shield (lookalike sign-ins, identifiers sent)"]
    assert shield["on"] is True and shield["command"] == "vesper browser shield off"
    memory = rows["Browsing memory (pages you read, on sites you allowed)"]
    assert (
        memory["state"] == "on: 1 site allowed" and memory["command"] == "vesper browser memory off"
    )
    watched = rows["Watched pages, checked every half hour"]
    assert watched == {
        "name": "Watched pages, checked every half hour",
        "state": "off",
        "on": False,
        "command": "vesper triggers enable attention.pagewatch",
    }

    for module in (server, views, menu):  # the page reads; every switch stays a typed command
        text = Path(module.__file__).read_text(encoding="utf-8")
        assert "browserprefs.switch(" not in text and "browserprefs.allow(" not in text
    static = Path(__file__).parents[1] / "src" / "vesper" / "api" / "static"
    assert 'browser: { title: "Browser"' in (static / "views.js").read_text(encoding="utf-8")
    assert '"browser"' in (static / "menu.js").read_text(encoding="utf-8")


# ------------------------------------------------------------------ the Voices view (2026-11-21)
def test_choosing_a_voice_on_the_page_is_traced_and_said_in_it_next(page, monkeypatch):
    import numpy as np

    from vesper.api import menu
    from vesper.api.voice import PageSpeaker
    from vesper.core import voices, voiceshelf

    class Engine:
        rate, pause_s = 16000, 0.1

        def synthesize(self, text):
            return np.zeros(400, dtype=np.float32)

    monkeypatch.setattr(voiceshelf, "installed_windows", lambda now=None: ["george"])
    monkeypatch.setattr(voices, "problems", lambda voice, deep=True: [])
    monkeypatch.setattr(voices, "engine", lambda voice: Engine())
    app, _, _ = page
    status, chosen = app.views.use_voice({"voice": "windows:george"})
    assert status == 200 and chosen["before"] == voices.DEFAULT
    session = app.views.session
    session.writer.flush()
    from vesper.cli.trace import open_read_only

    conn = open_read_only(session.store.db_path)  # this thread's own connection
    try:
        row = conn.execute(
            "SELECT entry_point, raw_text, params_json FROM traces WHERE executed = ?",
            ("maintenance.voice_choice",)).fetchone()  # fmt: skip
    finally:
        conn.close()
    assert row[0] == "ui" and row[1] == "voice choice"
    assert json.loads(row[2]) == {"slot": "speaker", "voice": "windows:george",
                                  "before": voices.DEFAULT}  # fmt: skip
    assert menu.lines(app)["voices"]["text"].startswith("speaks as George")

    opened, closed = [], []

    class Said:
        def __init__(self, n):
            self.n = n

        def say(self, text):
            pass

        def close(self):
            closed.append(self.n)

    def factory():
        opened.append(len(opened))
        return Said(len(opened))

    speaker = PageSpeaker(lambda event: None, aloud=True, speaker_factory=factory)
    speaker.speak("one")
    speaker.speak("two")
    assert len(opened) == 1  # kept between lines
    speaker.voice_changed()
    speaker.speak("three")
    assert len(opened) == 2 and closed == [1]  # the old voice closed, the new one opened
