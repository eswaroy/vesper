"""S10, the night shift: safe work while the laptop is plugged in and idle.

The safety properties, each tested: nothing runs on battery, nothing runs while the machine is in
use, nothing runs that would need a question, send anything, or write outside vesper's own stores
(refused when the list is read, not by convention), and a running task gives way within 2 seconds
of input. Off until the owner switches it on.
"""

import json
import subprocess
import sys
import time

import pytest

from vesper.jobs import nightshift as ns


@pytest.fixture
def switched_on():
    ns.write_settings(enabled=True)


def moment(on_ac=True, idle_s=3600.0):
    return lambda: ns.Moment(on_ac=on_ac, idle_s=idle_s)


class Recorded:
    """A writer that keeps the rows it is handed."""

    def __init__(self):
        self.rows = []

    def submit(self, row):
        self.rows.append(row)


class Instant:
    """A task process that finishes at once with a result."""

    def __init__(self, task, result=None):
        self.task, self.result_ = task, result or {"ok": True}
        self.stopped = False

    def poll(self):
        return 0

    def stop(self):
        self.stopped = True

    def result(self):
        return self.result_


def shift(writer=None, **kw):
    launched = []

    def launch(task):
        launched.append(task.name)
        return Instant(task)

    night = ns.NightShift(writer or Recorded(), launch=kw.pop("launch", launch),
                          moment=kw.pop("moment", moment()), **kw)  # fmt: skip
    return night, launched


# ------------------------------------------------------------------ when it may run
def test_it_is_off_until_the_owner_switches_it_on():
    night, launched = shift()
    assert night.tick() == [] and launched == []
    assert ns.read_settings()["enabled"] is False


def test_nothing_runs_on_battery(switched_on):
    night, launched = shift(moment=moment(on_ac=False))
    assert night.tick() == [] and launched == []
    assert night.why_not == "on battery"


def test_nothing_runs_when_the_power_state_cannot_be_read(switched_on):
    night, launched = shift(moment=moment(on_ac=None))
    assert night.tick() == [] and launched == []


def test_nothing_runs_while_the_machine_is_in_use(switched_on):
    night, launched = shift(moment=moment(idle_s=30.0))
    assert night.tick() == [] and launched == []
    assert night.why_not == "in use"


def test_nothing_runs_once_tonight_s_budget_is_spent(switched_on):
    ns.write_settings(enabled=True, budget_minutes=1)
    ns.spend(61.0)
    night, launched = shift()
    assert night.tick() == [] and night.why_not == "tonight's budget is spent"


def test_plugged_in_and_idle_it_runs_each_due_task_once(switched_on):
    writer = Recorded()
    night, launched = shift(writer)
    ran = night.tick()
    assert sorted(launched) == sorted(t.name for t in ns.TASKS) and len(ran) == len(ns.TASKS)
    assert night.tick() == []  # each is due again only after its own interval
    rows = [r for r in writer.rows if r.executed == "maintenance.night"]
    assert len(rows) == len(ns.TASKS)
    assert all(r.params_json["outcome"] == "done" for r in rows)
    assert all(set(r.params_json) <= {"task", "outcome", "seconds", "result", "why"} for r in rows)


def test_two_front_doors_never_both_run_the_night_shift(switched_on):
    first, ran_first = shift()
    second, ran_second = shift()
    first.hold()
    assert second.tick() == [] and ran_second == []
    assert second.why_not == "another vesper window runs the night shift"
    first.release()


# ------------------------------------------------------------------ what may run at all
@pytest.mark.parametrize("change", [
    {"effect": "writes_files"}, {"network": True}, {"asks": True}, {"effect": ""},
])  # fmt: skip
def test_a_task_that_could_change_more_than_vesper_s_own_stores_is_refused(change):
    task = ns.NightTask(**{"name": "x", "says": "x", "effect": "reads", "every_s": 3600,
                           "target": "vesper.jobs.nighttasks:ledger_verify", **change})  # fmt: skip
    with pytest.raises(ns.UnsafeTask):
        ns.check(task)


def test_every_listed_task_reads_or_writes_only_vesper_s_own_stores():
    for task in ns.TASKS:
        ns.check(task)
        assert task.effect in ("reads", "own_store") and not task.network and not task.asks


@pytest.mark.parametrize("capability, safe", [
    ("corpus.reindex", True),  # TOOL, AUTO, reads the owner's folders, writes only its own index
    ("web.search", False),  # sends the words out
    ("fs.organise", False),  # an ACTION that moves the owner's files
    ("reminders.create", False),  # asks when the words say "remind"
    ("gmail.send", False),  # irreversible, always asks
])  # fmt: skip
def test_a_capability_runs_at_night_only_if_its_spec_says_it_is_safe(capability, safe):
    from vesper.capabilities.registry import Registry

    spec = Registry.load().get(capability)
    if safe:
        assert ns.capability_task(spec).effect == "own_store"
    else:
        with pytest.raises(ns.UnsafeTask):
            ns.capability_task(spec)


def test_the_supervisor_rechecks_a_task_before_it_starts(switched_on, monkeypatch):
    """A task list changed after import is still checked when a task is about to run."""
    rogue = ns.NightTask(name="rogue", says="x", effect="reads", every_s=60, network=True,
                         target="vesper.jobs.nighttasks:ledger_verify")  # fmt: skip
    monkeypatch.setattr(ns, "TASKS", (rogue,))
    night, launched = shift()
    assert night.tick() == [] and launched == []


# ------------------------------------------------------------------ giving way
def test_a_running_task_gives_way_within_two_seconds_of_input(switched_on, monkeypatch):
    """A real child process that would run a minute; the person touches the machine."""
    touched = {"at": None}

    def now_moment():
        idle = 3600.0 if touched["at"] is None else 0.2
        return ns.Moment(on_ac=True, idle_s=idle)

    def launch(task):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        return ns.Running(task, child)

    monkeypatch.setattr(ns, "TASKS", ns.TASKS[:1])
    writer = Recorded()
    night = ns.NightShift(writer, launch=launch, moment=now_moment)
    started = time.monotonic()

    def touch():
        time.sleep(1.0)
        touched["at"] = time.monotonic()

    import threading

    threading.Thread(target=touch, daemon=True).start()
    ran = night.tick()
    gave_way = time.monotonic() - touched["at"]
    assert ran and ran[0]["outcome"] == "gave way"
    assert gave_way < 2.0, gave_way
    assert time.monotonic() - started < 10


def test_unplugging_stops_a_running_task_too(switched_on, monkeypatch):
    state = {"ac": True}

    def now_moment():
        return ns.Moment(on_ac=state["ac"], idle_s=3600.0)

    def launch(task):
        state["ac"] = False  # pulled out as it starts
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        return ns.Running(task, child)

    monkeypatch.setattr(ns, "TASKS", ns.TASKS[:1])
    night = ns.NightShift(Recorded(), launch=launch, moment=now_moment)
    assert night.tick()[0]["outcome"] == "gave way"


# ------------------------------------------------------------------ the tasks themselves
def test_the_record_check_runs_in_a_child_and_says_only_counts(switched_on, tmp_path, monkeypatch):
    from fakes import children_get_an_empty_vault
    from vesper.memory.traces import TraceRecord, TraceWriter, default_db_path

    monkeypatch.setenv("VESPER_HOME", str(tmp_path))  # the child reads its home from here
    # Its vault too: it once read the owner's ledger_signing_key and expected a signed head
    # this test's writer (an empty stand-in vault) never made.
    children_get_an_empty_vault(monkeypatch, tmp_path)

    with TraceWriter(default_db_path()) as writer:
        writer.submit(TraceRecord(entry_point="cli", raw_text="a private request"))
        writer.flush()
    task = next(t for t in ns.TASKS if t.name == "ledger.verify")
    running = ns.launch(task)
    deadline = time.monotonic() + 60
    while running.poll() is None and time.monotonic() < deadline:
        time.sleep(0.1)
    result = running.result()
    assert result["traces"]["ok"] is True
    assert "private" not in json.dumps(result)


def test_the_canary_self_test_is_a_night_task():
    from vesper.jobs import nighttasks
    from vesper.safety import canaries

    canaries.install(canaries.generate())
    found = nighttasks.canary_selftest()
    assert found["stopped"] == found["tried"] > 0


# ------------------------------------------------------------------ in the morning
def test_the_morning_briefing_says_what_ran_overnight(switched_on):
    night, _ = shift()
    night.tick()
    said = ns.overnight_sentence()
    assert said.startswith("Overnight, plugged in and idle,") and "vesper nightshift" in said


def test_a_night_with_a_finding_is_said_first():
    ns.log_run("ledger.verify", "done", 1.0, {"traces": {"ok": False, "problems": 2}}, "t1")
    assert "found something" in ns.overnight_sentence()


def test_nothing_overnight_says_nothing():
    assert ns.overnight_sentence() == ""


# ------------------------------------------------------------------ where it is reached
def test_every_front_door_runs_the_night_shift_supervisor():
    from vesper.core import alarms

    assert ("the night shift will not run", "start_night_shift") in alarms.ALARMS
    started = alarms.start_night_shift(Recorded())
    try:
        assert isinstance(started, ns.NightShift)
    finally:
        started.stop()


def test_the_morning_briefing_carries_the_night(switched_on):
    from datetime import datetime

    from vesper.core import morning

    night, _ = shift()
    night.tick()
    day = morning.gather(datetime.now(), session_factory=lambda: None, reminders=lambda: None,
                         offline=True)  # fmt: skip
    assert day.night.startswith("Overnight")
    assert day.night in morning.compose(day)


def test_vesper_nightshift_switches_it_and_says_what_ran(capsys):
    from vesper.cli.main import main

    assert main(["nightshift"]) == 0
    assert "off" in capsys.readouterr().out
    assert main(["nightshift", "on"]) == 0 and ns.read_settings()["enabled"] is True
    assert main(["nightshift", "budget", "30"]) == 0
    assert ns.read_settings()["budget_minutes"] == 30
    ns.log_run("ledger.verify", "done", 2.0, {"ok": True}, "abcdef0123456789")
    capsys.readouterr()
    assert main(["nightshift"]) == 0
    out = capsys.readouterr().out
    assert "ledger.verify" in out and "abcdef01" in out
    assert main(["nightshift", "off"]) == 0 and ns.read_settings()["enabled"] is False


def test_settings_on_the_page_show_the_switch_as_a_command():
    from vesper.api import menu

    rows = {row["name"]: row for row in menu.settings_rows()}
    row = rows["The night shift (safe work while plugged in and idle)"]
    assert row["on"] is False and row["command"] == "vesper nightshift on"
