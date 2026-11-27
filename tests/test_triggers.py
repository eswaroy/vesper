"""The trigger bus: the six safety properties, the sources, and tracing as a typed request.

No real folder is watched, no OS hook registered, no toast shown: sources run on temporary
folders with fake clocks, notifications go to a recorder, the webhook binds 127.0.0.1 on a
free port.
"""

import json
import time
import urllib.request

import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.cli.main import main
from vesper.core.executor import Executor
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate
from vesper.safety.undo import UndoJournal
from vesper.triggers import scheduler as sched
from vesper.triggers.bus import Event, Fired, TriggerBus
from vesper.triggers.spec import (
    Autonomy,
    TriggerError,
    TriggerSpec,
    check_against,
    load_triggers,
    render,
)
from vesper.triggers.store import TriggerStore
from vesper.triggers.watchers import FolderWatcher, WatchRefused, journal_writer, watchable
from vesper.triggers.webhook import HOST, WebhookServer, handle_post


def spec_data(**changes):
    data = {
        "id": "test.new_file",
        "description": "a new file arrived",
        "source": "FILE_WATCH",
        "enabled": True,
        "config": {"path": "C:/watched", "patterns": ["*.pdf"], "debounce_ms": 1000},
        "conditions": [{"file_size_mb": {"lt": 100}}],
        "action": {"capability": "pdf.extract_text", "params": {"source_path": "{event.path}"},
                   "request": "extract the text from {event.name}"},
        "rate_limit": {"max_per_hour": 5, "max_per_day": 20},
        "loop_guard": {"max_depth": 1, "ignore_self_writes": True},
    }  # fmt: skip
    data.update(changes)
    return {k: v for k, v in data.items() if v is not None}


def make(**changes):
    return TriggerSpec.from_mapping(spec_data(**changes))


# ------------------------------------------------------------------ the spec
def test_silence_means_notify_only():
    assert make().autonomy is Autonomy.NOTIFY_ONLY  # property 4


@pytest.mark.parametrize(
    ("change", "complaint"),
    [
        ({"rate_limit": None}, "rate_limit is required"),  # property 2
        ({"loop_guard": None}, "loop_guard needs"),  # property 1
        ({"loop_guard": {"max_depth": 9, "ignore_self_writes": True}}, "max_depth must be 0-3"),
        ({"rate_limit": {"max_per_hour": 50, "max_per_day": 10}}, "max_per_hour <= max_per_day"),
        ({"config": {"path": "relative/dir", "patterns": ["*.pdf"]}}, "config.path"),
        ({"config": {"path": "C:/x", "patterns": ["*.pdf"], "recursive": True}}, "recursive"),
        ({"config": {"path": "C:/x", "patterns": ["*.pdf"], "debounce_ms": 10}}, "debounce_ms"),
        ({"conditions": [{"sentiment": "happy"}]}, "unknown condition"),
        ({"action": {"capability": "x.y", "request": "go {event.secret}"}}, "template field"),
        ({"status": "planned"}, "planned_reason"),
        ({"source": "WEBHOOK", "config": {"host": "0.0.0.0"}}, "binds 127.0.0.1"),  # noqa: S104 - the refused example
        ({"source": "SCHEDULE", "config": {"at": "whenever"}}, "config.at"),
    ],
)
def test_a_spec_missing_a_guard_does_not_load(change, complaint):
    with pytest.raises(TriggerError, match=complaint):
        make(**change)


def test_the_starter_triggers_load_disabled_and_notify_only():
    specs, problems = load_triggers()
    # W08 three disabled sources; P11 one; S8 one; the browser extension's pagewatch one; GitHub's
    # notices one (2026-11-27)
    assert problems == [] and len(specs) == 14
    assert all(not spec.enabled and spec.autonomy is Autonomy.NOTIFY_ONLY for spec in specs)
    planned = {spec.id for spec in specs if spec.planned}
    # downloads.new_pdf became active with its action (deliverable 5), the hotkey with the tray
    # (deliverable 8), the corpus reindex with corpus.reindex (Phase 5); all still disabled
    assert planned == {"screenshots.new_file"}


class Cap:
    def __init__(self, side_effects="FILESYSTEM_WRITE", confirmation="AUTO"):
        self.id, self.status, self.side_effects = "x.do", "ACTIVE", side_effects
        self.confirmation = confirmation
        self.intent = type("I", (), {"step_only": False})()
        self.input_schema = {"properties": {"source_path": {}}}


class FakeRegistry:
    def __init__(self, cap):
        self.by_id = {"pdf.extract_text": cap}


def test_no_irreversible_and_no_always_confirm_in_auto():  # property 5
    spec = make(autonomy="AUTO")
    assert check_against(spec, FakeRegistry(Cap("IRREVERSIBLE")))
    assert check_against(spec, FakeRegistry(Cap(confirmation="ALWAYS_CONFIRM")))
    assert check_against(spec, FakeRegistry(Cap())) == []
    assert check_against(make(), FakeRegistry(Cap("IRREVERSIBLE"))) == []  # NOTIFY_ONLY is fine


def test_the_starters_pass_the_registry(registry):
    specs, _ = load_triggers()
    assert [p for spec in specs for p in check_against(spec, registry)] == []


def test_templates_fill_only_event_fields():
    event = {"path": "C:/d/a.pdf", "name": "a.pdf"}
    assert render("extract {event.name}", event) == "extract a.pdf"
    assert render(5, event) == 5


# ------------------------------------------------------------------ the bus
class Recorder:
    def __init__(self, status="dry_run"):
        self.status, self.calls, self.told = status, [], []

    def fire(self, spec, event, level, depth):
        self.calls.append((spec.id, level, depth))
        return Fired("t" * 32, self.status, f"would run on {event.data.get('name')}")

    def notify(self, title, message):
        self.told.append((title, message))


@pytest.fixture
def files(tmp_path):
    folder = tmp_path / "watched"
    folder.mkdir()
    (folder / "a.pdf").write_bytes(b"%PDF small")
    return folder


def bus_for(tmp_path, recorder, spec=None, self_write=None, clock=time.time, registry=None):
    return TriggerBus(
        [spec or make()], TriggerStore(tmp_path / "t", clock=clock), recorder.fire,
        notify=recorder.notify, self_write=self_write, registry=registry, clock=clock,
    )  # fmt: skip


def event(files, name="a.pdf"):
    path = files / name
    return Event("test.new_file", "created", {"path": str(path), "name": name,
                                              "folder": str(files)})  # fmt: skip


def test_notify_only_fires_a_dry_run_and_says_so(tmp_path, files):
    rec = Recorder()
    bus = bus_for(tmp_path, rec)
    assert bus.handle(event(files)) == "notified"
    assert rec.calls == [("test.new_file", Autonomy.NOTIFY_ONLY, 0)]
    assert rec.told and "noticed" in rec.told[0][0]
    (run,) = bus.store.runs("test.new_file")
    assert run["trace_id"] == "t" * 32 and run["outcome"] == "notified"


def test_the_kill_switch_stops_everything(tmp_path, files):  # property 3
    rec = Recorder()
    bus = bus_for(tmp_path, rec)
    bus.store.pause()
    assert bus.handle(event(files)) == "paused" and rec.calls == []
    assert bus.store.resume() and bus.handle(event(files)) == "notified"


def test_a_disabled_trigger_only_records(tmp_path, files):
    rec = Recorder()
    bus = bus_for(tmp_path, rec, spec=make(enabled=False))
    assert bus.handle(event(files)) == "disabled" and rec.calls == []


def test_conditions_are_rules(tmp_path, files):
    rec = Recorder()
    bus = bus_for(tmp_path, rec, spec=make(conditions=[{"filename_not_matches": "^a"}]))
    assert bus.handle(event(files)) == "filtered" and rec.calls == []


def test_vesper_own_writes_never_trigger(tmp_path, files):  # property 1
    rec = Recorder()
    bus = bus_for(tmp_path, rec, self_write=lambda path: "w" * 32)
    assert bus.handle(event(files)) == "self_write" and rec.calls == []


def test_depth_past_the_limit_stops(tmp_path, files):  # property 1, when self-writes count
    rec = Recorder()
    spec = make(loop_guard={"max_depth": 1, "ignore_self_writes": False})
    bus = bus_for(tmp_path, rec, spec=spec, self_write=lambda path: "w" * 32)
    bus.store.record("test.new_file", "ran", trace_id="w" * 32, depth=1)
    assert bus.handle(event(files)) == "loop_guard" and rec.calls == []


def test_a_thousand_events_an_hour_fire_only_the_limit(tmp_path, files):  # property 2
    rec = Recorder()
    bus = bus_for(tmp_path, rec)
    outcomes = [bus.handle(event(files)) for _ in range(1000)]
    assert len(rec.calls) == 5  # max_per_hour
    assert outcomes.count("rate_limited") == 995
    assert sum("rate limit" in title for title, _ in rec.told) == 1  # said once, not 995 times


def test_confirm_proposes_and_auto_runs(tmp_path, files, registry):
    rec = Recorder("executed")
    bus = bus_for(tmp_path, rec, registry=registry)
    bus.store.set_state("test.new_file", autonomy="CONFIRM")
    assert bus.handle(event(files)) == "proposed"
    assert "approve" in rec.told[-1][1]
    bus.store.set_state("test.new_file", autonomy="AUTO")
    assert bus.handle(event(files)) == "ran" and rec.calls[-1][1] is Autonomy.AUTO


def test_a_stored_promotion_is_checked_again_at_every_firing(tmp_path, files):
    rec = Recorder()
    bus = bus_for(tmp_path, rec, registry=FakeRegistry(Cap("IRREVERSIBLE")))
    bus.store.set_state("test.new_file", autonomy="AUTO")  # say someone edited the state
    bus.handle(event(files))
    assert rec.calls[-1][1] is Autonomy.NOTIFY_ONLY  # property 5 does not trust state


def test_failure_can_disable_the_trigger(tmp_path, files):
    rec = Recorder("failed")
    bus = bus_for(tmp_path, rec, spec=make(on_failure="DISABLE_TRIGGER"))
    assert bus.handle(event(files)) == "failed"
    assert bus.store.state("test.new_file").enabled is False


def test_a_raising_fire_never_takes_the_bus_down(tmp_path, files):
    def explode(*args):
        raise RuntimeError("boom")

    bus = TriggerBus([make()], TriggerStore(tmp_path / "t"), explode)
    assert bus.handle(event(files)) == "failed"


# ------------------------------------------------------------------ file watch
class Tick:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_the_watcher_reports_a_finished_new_file_once(tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    (folder / "old.pdf").write_bytes(b"x")
    seen, clock = [], Tick()
    watcher = FolderWatcher(folder, ["*.pdf"], seen.append, debounce_ms=1000, clock=clock)
    assert watcher.poll() == []  # the baseline: files already there are not events
    (folder / "new.pdf").write_bytes(b"part")
    (folder / "big.crdownload").write_bytes(b"part")
    (folder / "notes.txt").write_bytes(b"x")
    assert watcher.poll() == []  # just appeared
    (folder / "new.pdf").write_bytes(b"part and more")  # still being written
    clock.now += 2
    assert watcher.poll() == []  # changed since the last look
    clock.now += 2
    assert [p.name for p in watcher.poll()] == ["new.pdf"]
    clock.now += 5
    assert watcher.poll() == [] and [p.name for p in seen] == ["new.pdf"]  # once


def test_a_locked_file_waits(tmp_path, monkeypatch):
    from vesper.triggers import watchers

    folder = tmp_path / "in"
    folder.mkdir()
    clock = Tick()
    watcher = FolderWatcher(folder, ["*.pdf"], lambda p: None, debounce_ms=500, clock=clock)
    watcher.poll()
    (folder / "x.pdf").write_bytes(b"x")
    monkeypatch.setattr(watchers, "_locked", lambda path: True)
    watcher.poll()
    clock.now += 1
    assert watcher.poll() == []
    monkeypatch.setattr(watchers, "_locked", lambda path: False)
    assert [p.name for p in watcher.poll()] == ["x.pdf"]


def test_vesper_own_folders_are_never_watched(tmp_path, monkeypatch):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    (tmp_path / "data").mkdir()
    with pytest.raises(WatchRefused):
        watchable(tmp_path / "data")
    with pytest.raises(WatchRefused):
        watchable(tmp_path / "missing")
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir()
    assert watchable(outside) == outside.resolve()


def test_a_journalled_write_is_known_as_vesper_own(tmp_path):
    target = tmp_path / "made"
    with UndoJournal(tmp_path / "undo", trash=lambda p: None) as journal:
        journal.make_dir("a" * 32, target)
    lookup = journal_writer(tmp_path / "undo" / "journal.sqlite")
    assert lookup(str(target)) == "a" * 32
    assert lookup(str(tmp_path / "other")) is None


# ------------------------------------------------------------------ schedules
def local(year, month, day, hour, minute):
    import datetime

    return datetime.datetime(year, month, day, hour, minute).timestamp()


def test_next_run_times():
    monday_9 = local(2026, 9, 28, 9, 0)  # a Monday
    assert sched.next_after("daily 07:00", monday_9) == local(2026, 9, 29, 7, 0)
    assert sched.next_after("daily 23:00", monday_9) == local(2026, 9, 28, 23, 0)
    assert sched.next_after("weekly sun 02:00", monday_9) == local(2026, 10, 4, 2, 0)
    assert sched.next_after("every 30m", monday_9) == monday_9 + 1800


def test_a_missed_run_is_caught_up_once(tmp_path):
    clock = Tick()
    clock.now = local(2026, 9, 28, 6, 0)
    store = TriggerStore(tmp_path, clock=clock)
    fired = []
    scheduler = sched.Scheduler({"s.daily": "daily 07:00"}, store, fired.append, clock=clock)
    assert scheduler.tick() == []  # a new schedule starts counting now
    clock.now = local(2026, 10, 1, 12, 0)  # asleep through three 07:00s
    assert scheduler.tick() == ["s.daily"]
    assert scheduler.tick() == []  # once, not three times
    clock.now = local(2026, 10, 2, 7, 1)
    assert scheduler.tick() == ["s.daily"]


def test_task_scheduler_command_is_built_not_run():
    command = sched.schtasks_command("health.weekly", "weekly sun 02:00", "C:/v/vesper.exe")
    assert command[:2] == ["schtasks", "/Create"] and "WEEKLY" in command and "SUN" in command


# ------------------------------------------------------------------ webhook
def test_webhook_rules():
    seen = []
    expected = "test-token"  # a fake, only for this test

    def post(path, sent=expected, body=b"{}"):
        return handle_post(
            path, {"x-vesper-token": sent}, body, triggers={"hook.one"}, token=expected,
            on_event=lambda t, d: seen.append((t, d)) or "ok",
        )  # fmt: skip

    assert post("/trigger/other")[0] == 404
    assert post("/trigger/hook.one", sent="wrong")[0] == 401
    assert post("/trigger/hook.one", body=b"x" * 20_000)[0] == 413
    assert post("/trigger/hook.one", body=b"not json")[0] == 400
    status, reply = post("/trigger/hook.one", body=b'{"path": "C:/a.pdf", "extra": "dropped"}')
    assert status == 202 and seen == [("hook.one", {"path": "C:/a.pdf"})]


def test_the_webhook_listens_on_loopback_only():
    server = WebhookServer(0, {"hook.one"}, "secret", lambda t, d: "notified").start()
    try:
        host, port = server.address
        assert host == HOST == "127.0.0.1"
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/trigger/hook.one", data=b"{}", method="POST",
            headers={"X-Vesper-Token": "secret", "Content-Type": "application/json"},
        )  # fmt: skip
        with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310 - loopback test
            assert response.status == 202 and json.loads(response.read())["outcome"] == "notified"
    finally:
        server.stop()


# ------------------------------------------------------------------ firing, traced as typed
@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


def test_a_trigger_fires_through_the_request_path(registry, tmp_path, files, monkeypatch):
    from vesper.cli.session import Session
    from vesper.cli.triggers import make_fire

    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    with (
        TraceWriter(tmp_path / "traces.sqlite", redactor=Redactor()) as writer,
        TraceStore(writer.db_path) as store,
        UndoJournal(tmp_path / "undo") as journal,
    ):
        session = Session(registry, RealisticEmbedder(), Executor(runs_root=tmp_path / "runs"),
                          writer, store, EgressGate(Redactor()), journal, None, "cli")  # fmt: skip
        rec = Recorder()
        bus = TriggerBus([make()], TriggerStore(tmp_path / "t"), make_fire(session),
                         notify=rec.notify, registry=registry)  # fmt: skip
        assert bus.handle(event(files)) == "notified"
        writer.flush()
        (run,) = bus.store.runs("test.new_file")
        row = store.get(run["trace_id"])
    assert row["entry_point"] == "trigger:test.new_file"  # property 6
    assert row["outcome"] == "dry_run" and row["raw_text"] == "extract the text from a.pdf"
    assert row["resolution_path"] == "trigger" and row["route"] == "tool"
    assert row["decision_detail"]["trigger"]["autonomy"] == "NOTIFY_ONLY"
    assert row["params_json"]["source_path"] == str(files / "a.pdf")
    assert "would run pdf.extract_text" in rec.told[0][1]


def test_a_maintenance_report_is_traced_too(registry, tmp_path, monkeypatch):
    from vesper.cli.session import Session
    from vesper.cli.triggers import make_fire

    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    spec = make(source="SCHEDULE", config={"at": "daily 23:00"}, conditions=[],
                action={"maintenance": "budget", "request": "what have I spent"})  # fmt: skip
    with (
        TraceWriter(tmp_path / "traces.sqlite", redactor=Redactor()) as writer,
        TraceStore(writer.db_path) as store,
        UndoJournal(tmp_path / "undo") as journal,
    ):
        session = Session(registry, RealisticEmbedder(), Executor(), writer, store,
                          EgressGate(Redactor()), journal, None, "cli")  # fmt: skip
        fired = make_fire(session)(spec, Event(spec.id, "schedule", {}), Autonomy.NOTIFY_ONLY, 0)
        writer.flush()
        row = store.get(fired.trace_id)
    assert fired.status == "executed" and "$0.00" in fired.summary
    assert row["executed"] == "maintenance.budget" and row["entry_point"] == f"trigger:{spec.id}"


# ------------------------------------------------------------------ the command
def test_vesper_triggers_lists_pauses_and_refuses_what_it_should(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    assert main(["triggers"]) == 0
    listing = capsys.readouterr().out
    assert "downloads.new_pdf" in listing and "planned" in listing and "disabled" in listing
    assert main(["triggers", "pause"]) == 0 and TriggerStore().paused()
    assert "PAUSED" in (main(["triggers"]), capsys.readouterr().out)[1]
    assert main(["triggers", "resume"]) == 0 and not TriggerStore().paused()
    assert main(["triggers", "enable", "screenshots.new_file"]) == 2  # planned: not built yet
    assert main(["triggers", "enable", "project.docs_stale"]) == 2  # the owner names the folder
    capsys.readouterr()
    assert main(["triggers", "promote", "health.weekly"]) == 2  # no evidence yet
    assert "needed to judge" in capsys.readouterr().out
    assert main(["triggers", "schedule-command", "health.weekly"]) == 0
    assert "schtasks" in capsys.readouterr().out


def test_approve_lists_what_waits_and_never_crashes_on_a_short_or_shared_id(
    tmp_path, monkeypatch, capsys
):
    """2026-10-03: `vesper triggers approve 1` raised a traceback (two run ids start with 1)."""
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    store = TriggerStore()
    event = {"name": "paper.pdf", "path": str(tmp_path / "paper.pdf")}
    waiting = store.record("downloads.new_pdf", "proposed", event=event)
    store.record("downloads.new_pdf", "notified", event={"name": "other.pdf"})
    assert main(["triggers", "approve"]) == 2
    out = capsys.readouterr().out
    assert waiting[:8] in out and "paper.pdf" in out
    assert main(["triggers", "approve", "1"]) == 2
    assert "too short" in capsys.readouterr().out
    assert main(["triggers", "runs"]) == 0
    assert waiting[:8] in capsys.readouterr().out
