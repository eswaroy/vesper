"""The page's views of the prompt's colon commands (``api/views.py``, 2026-10-04).

Each view is the terminal's own code: undo puts the same plan to the page and asks before
anything is put back, why reads stored columns, a rating lands on that request's row, jobs are
cancelled in the queue itself, the trigger switch is the kill-switch file. Nothing here enables
a trigger. ``VESPER_HOME`` is a temporary folder for every test: no real store, journal, trigger
state or briefing marker is read or written.
"""

import contextlib
import shutil
import sys
import threading
import uuid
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
        if event["type"] == "question":
            asked.append(event)
            app.hub.answer(event["id"], answer)
        if event["type"] == kind:
            return event, asked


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


def test_a_rating_lands_on_that_requests_row(page):
    app, events, _ = page
    result = _request(app, events, "extract the text from report.pdf")
    status, body = app.views.rate({"trace": result["trace"], "verdict": -1})
    assert status == 200 and body["said"].startswith("Rated bad")

    def row(session):
        session.writer.flush()
        return session.store.get(result["trace"])

    assert app.runner.call(row)["explicit_feedback"] == -1
    for bad in ({"trace": result["trace"], "verdict": True}, {"trace": "abc", "verdict": 1},
                {"trace": result["trace"], "verdict": 2}):  # fmt: skip
        assert app.views.rate(bad)[0] == 400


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
