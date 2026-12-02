"""W04 item 7: a task's progress, said as confirmed facts, and a stop between its steps.

The runner reports only what happened: a step started, verified and done, reused from an earlier
run, waiting for the owner's answer, failed, or stopped. Never a guessed percentage. The terminal
and the page show the same line for each (``cli/request.describe_progress``).
"""

import pytest

from test_composite import pipeline, runner_for


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "input.txt"
    path.write_text("one two three", encoding="utf-8")
    return path


def states(events):
    return [(e.step_id, e.state, e.number, e.of) for e in events]


def test_each_step_is_reported_when_it_starts_and_when_it_is_verified(tmp_path, source):
    events = []
    run = runner_for(tmp_path).run(pipeline(), {"source_path": str(source)}, task_id="p1",
                                   progress=events.append)  # fmt: skip
    assert run.succeeded, run.reason
    assert states(events) == [
        ("extract", "running", 1, 2), ("extract", "done", 1, 2),
        ("count", "running", 2, 2), ("count", "done", 2, 2),
    ]  # fmt: skip
    assert events[0].capability == "demo.extract"


def test_a_step_reused_from_an_earlier_run_says_so(tmp_path, source):
    runner = runner_for(tmp_path)
    runner.run(pipeline(), {"source_path": str(source)}, task_id="p2")
    events = []
    runner.run(pipeline(), {"source_path": str(source)}, task_id="p2", progress=events.append)
    assert states(events) == [("extract", "reused", 1, 2), ("count", "reused", 2, 2)]


def test_a_stop_asked_for_ends_the_task_between_steps(tmp_path, source):
    from vesper.core.composite import CompositeStatus

    events = []
    run = runner_for(tmp_path).run(
        pipeline(), {"source_path": str(source)}, task_id="p3", progress=events.append,
        should_stop=lambda: any(e.state == "done" for e in events),
    )  # fmt: skip
    assert run.status is CompositeStatus.CANCELLED
    assert states(events)[-1] == ("count", "stopped", 2, 2)
    assert ("count", "running", 2, 2) not in states(events)


def test_a_failed_step_is_reported_failed(tmp_path, source):
    from test_replan import BROKEN, FILE_PATH  # noqa: F401  (a step that always raises)

    steps = [{"id": "extract", "capability": "demo.extract",
              "params": {"source_path": "$source_path"}, "produces": ["text_file"]},
             {"id": "boom", "capability": "demo.broken",
              "params": {"source_path": "$text_file"}, "produces": ["words"]}]  # fmt: skip
    events = []
    runner_for(tmp_path, BROKEN).run(pipeline(steps), {"source_path": str(source)},
                                     task_id="p4", progress=events.append)  # fmt: skip
    assert states(events)[-1] == ("boom", "failed", 2, 2)


def test_an_action_step_waits_for_the_owner_before_it_runs(tmp_path):
    from test_xlsx_total import book
    from vesper.capabilities.registry import Registry
    from vesper.core.composite import CompositeRunner
    from vesper.core.executor import Executor
    from vesper.safety.undo import UndoJournal

    registry = Registry.load()
    spec = registry.get("xlsx.add_total")
    events = []
    runner = CompositeRunner(Executor(runs_root=tmp_path / "runs"), registry,
                             tasks_root=tmp_path / "tasks")  # fmt: skip
    with UndoJournal(tmp_path / "undo", trash=lambda p: None) as journal:
        run = runner.run(spec, {"workbook": book(tmp_path / "sep.xlsx"), "column": "amount",
                                "sheet": ""}, journal=journal, trace_id="t",
                         confirm_step=lambda *a, **k: True, progress=events.append)  # fmt: skip
    assert run.succeeded, run.reason
    assert [(e.step_id, e.state) for e in events] == [
        ("locate", "running"),
        ("locate", "done"),
        ("write", "waiting"),
        ("write", "running"),
        ("write", "done"),
    ]


def test_a_progress_listener_that_breaks_never_stops_the_task(tmp_path, source):
    def broken(event):
        raise RuntimeError("the page went away")

    run = runner_for(tmp_path).run(pipeline(), {"source_path": str(source)}, task_id="p5",
                                   progress=broken)  # fmt: skip
    assert run.succeeded, run.reason


# ------------------------------------------------------------------ what the person reads
def test_the_line_said_for_each_state():
    from vesper.cli.request import describe_progress
    from vesper.core.composite import Progress

    def said(state):
        return describe_progress(Progress("s2", "text.diff_and_merge", 2, 3, state))

    assert said("running") == "[2/3] text.diff_and_merge: running"
    assert said("done") == "[2/3] text.diff_and_merge: done, its checks passed"
    assert said("reused") == "[2/3] text.diff_and_merge: done in an earlier run, kept"
    assert said("waiting") == "[2/3] text.diff_and_merge: waiting for your answer"
    assert said("failed") == "[2/3] text.diff_and_merge: did not succeed"
    assert said("stopped") == "[2/3] text.diff_and_merge: stopped before it started"


# ------------------------------------------------------------------ on the request path
def _request(tmp_path, source, monkeypatch, spec, **kwargs):
    from fakes import FakeEmbedder
    from test_composite import COUNT, EXTRACT
    from vesper.capabilities.registry import Registry
    from vesper.core.orchestrator import Preset, run_request
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    monkeypatch.setenv("VESPER_HOME", str(tmp_path / "home"))
    params = {"source_path": str(source)}
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        outcome = run_request(
            "count the words", registry=Registry([pipeline(), EXTRACT, COUNT]),
            embedder=FakeEmbedder(), executor=runner_for(tmp_path).executor, writer=writer,
            store=store, gate=EgressGate(Redactor()), preset=Preset(spec, params, "test", {}),
            understand=False, confirm=lambda gate: True, **kwargs,
        )  # fmt: skip
        writer.flush()
        return outcome, store.get(outcome.trace_id)


def test_the_request_path_hands_the_runner_its_listener(tmp_path, source, monkeypatch):
    events = []
    outcome, _ = _request(tmp_path, source, monkeypatch, pipeline(), progress=events.append)
    assert outcome.status == "executed", outcome.reason
    assert [e.state for e in events] == ["running", "done", "running", "done"]


def test_a_tool_says_nothing_new_so_the_terminal_reads_as_before(tmp_path, source, monkeypatch):
    from test_composite import EXTRACT

    events = []
    outcome, _ = _request(tmp_path, source, monkeypatch, EXTRACT, progress=events.append)
    assert outcome.status == "executed", outcome.reason
    assert events == []


def test_a_stop_the_owner_asked_for_ends_the_request_cancelled(tmp_path, source, monkeypatch):
    outcome, row = _request(tmp_path, source, monkeypatch, pipeline(), should_stop=lambda: True)
    assert outcome.status == "cancelled"
    assert row["outcome"] == "cancelled" and row["error"] is None


def test_the_terminal_prints_each_line_the_page_shows(capsys):
    from vesper.cli.request import describe_progress, print_progress
    from vesper.core.composite import Progress

    event = Progress("s1", "pdf.extract_text", 1, 2, "done")
    print_progress(event)
    assert capsys.readouterr().out == f"  {describe_progress(event)}\n"


# ------------------------------------------------------------------ on the page
def _page(run):
    from pathlib import Path
    from types import SimpleNamespace

    from test_ui_server import Inline
    from vesper.api.access import Keys
    from vesper.api.events import EventHub
    from vesper.api.server import App

    hub = EventHub()
    app = App(hub=hub, keys=Keys(), runner=Inline(SimpleNamespace(vault=None)), cwd=Path.cwd(),
              run=run)  # fmt: skip
    return app, hub.subscribe()


def _drain(page):
    import queue

    events = []
    while True:
        try:
            events.append(page.get_nowait())
        except queue.Empty:
            return events


def test_the_page_gets_each_step_as_an_event_with_the_terminal_s_line():
    from types import SimpleNamespace

    from vesper.cli.request import describe_progress
    from vesper.core.composite import Progress

    step = Progress("s1", "pdf.extract_text", 1, 2, "running")

    def run(session, text, **options):
        options["progress"](step)
        return SimpleNamespace(trace_id="0123456789abcdef", status="answered", reply="ok",
                               route=SimpleNamespace(reason="a rule"), resolution=None)  # fmt: skip

    app, page = _page(run)
    app.run_one(SimpleNamespace(vault=None), "r1", "words", {}, "ui", None)
    shown = [e for e in _drain(page) if e["type"] == "progress"]
    assert shown == [{"type": "progress", "rid": "r1", "step": "s1",
                      "capability": "pdf.extract_text", "number": 1, "of": 2,
                      "state": "running", "line": describe_progress(step)}]  # fmt: skip


def test_stop_reaches_the_running_request_and_nothing_else():
    import threading
    from types import SimpleNamespace

    asked = threading.Event()
    seen = {}

    def run(session, text, **options):
        asked.set()
        for _ in range(200):  # until the stop arrives, as a runner between steps would see it
            if options["should_stop"]():
                seen["stopped"] = True
                break
            threading.Event().wait(0.01)
        # the stop is what is tested; how a cancelled outcome is shown is the page's own test
        return SimpleNamespace(trace_id="0123456789abcdef", status="answered", reply="ok",
                               route=SimpleNamespace(reason="a rule"), resolution=None)  # fmt: skip

    app, _ = _page(run)
    session = SimpleNamespace(vault=None)
    worker = threading.Thread(target=app.run_one, args=(session, "r2", "w", {}, "ui", None))
    worker.start()
    assert asked.wait(5)
    assert app.stop_request({"rid": "nope"})[0] == 404
    assert app.stop_request({"rid": "r2"}) == (200, {"stopping": True})
    worker.join(5)
    assert seen == {"stopped": True}
    assert app.stop_request({"rid": "r2"})[0] == 404  # finished: nothing left to stop


def test_the_page_says_a_stopped_request_was_stopped(tmp_path, source, monkeypatch):
    from vesper.api.present import present

    outcome, _ = _request(tmp_path, source, monkeypatch, pipeline(), should_stop=lambda: True)
    view = present(outcome)
    assert view["status"] == "cancelled" and view["kind"] == "cancelled"
    assert view["headline"].startswith("Stopped as you asked: stopped after 0 of 2 steps")


def test_the_terminal_says_it_in_the_same_words(tmp_path, source, monkeypatch, capsys):
    from types import SimpleNamespace

    from vesper.cli.request import EXIT_CANCELLED, _report

    outcome, _ = _request(tmp_path, source, monkeypatch, pipeline(), should_stop=lambda: True)
    capsys.readouterr()
    code = _report(outcome, SimpleNamespace(dry_run=False, out=None, yes=False, text=[]))
    printed = capsys.readouterr().out
    assert code == EXIT_CANCELLED
    assert printed.splitlines()[0] == f"Stopped as you asked: {outcome.reason}"
