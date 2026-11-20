"""S11, anticipation: a linear predictor of the owner's next request from their own history,
and a pre-run of only what is provably safe (a read, local, nothing sent), held in memory for a
few minutes and discarded if unused. Scratch stores; synthetic history.
"""

import math
import time
from datetime import datetime

import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.core import anticipate
from vesper.core.executor import Executor
from vesper.memory.traces import TraceRecord, TraceStore, TraceWriter
from vesper.safety.redaction import Redactor


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def traces(tmp_path):
    with TraceWriter(tmp_path / "traces.sqlite", redactor=Redactor()) as writer, \
            TraceStore(writer.db_path) as store:  # fmt: skip
        yield writer, store


@pytest.fixture(autouse=True)
def plugged_in(monkeypatch):
    monkeypatch.setattr(anticipate, "on_battery", lambda: False)
    anticipate.reset()
    yield
    anticipate.reset()


def _at(day: int, hour: int, minute: int = 0) -> float:
    return datetime(2026, 11, day, hour, minute).timestamp()


def _history(writer, days=range(2, 22)):
    """Each morning the owner asks for the agenda, then the reminders; afternoons are other."""
    for day in days:
        for executed, hour, minute in (("calendar.agenda", 8, 0), ("reminders.list", 8, 2),
                                       ("gemini/flash", 14, 0), ("fs.search", 14, 5)):  # fmt: skip
            record = TraceRecord(entry_point="cli", raw_text="a private sentence",
                                 executed=executed,
                                 params_json={})  # fmt: skip
            record.ts = _at(day, hour, minute)
            writer.submit(record)
    writer.flush()


# ------------------------------------------------------------------ the gate: nothing with effect
def test_the_executor_refuses_every_capability_that_is_not_a_pure_local_read(registry, tmp_path):
    executor = Executor(runs_root=tmp_path / "runs")
    allowed = []
    for spec in registry.by_id.values():
        if anticipate.refusal(spec):
            with pytest.raises(anticipate.SpeculationRefused):
                executor.execute(spec, {}, speculative=True)
        else:
            allowed.append(spec.id)
    assert set(allowed) <= anticipate.AHEAD and allowed
    assert not list((tmp_path / "runs").glob("*"))  # refused before a run folder was made


def test_every_reviewed_capability_still_meets_the_spec_rule(registry):
    from vesper.capabilities.spec import CapabilityClass, Confirmation
    from vesper.core.enums import SideEffectLevel

    for capability in anticipate.AHEAD:
        spec = registry.by_id[capability]
        assert spec.capability_class is CapabilityClass.TOOL
        assert spec.side_effects in (SideEffectLevel.NONE, SideEffectLevel.FILESYSTEM_READ)
        assert spec.confirmation is Confirmation.AUTO and not spec.requires_network
        assert not spec.input_schema.get("required") and not getattr(spec, "undo_note", None)


def test_an_eligible_read_runs_ahead(registry, tmp_path):
    execution = Executor(runs_root=tmp_path / "runs").execute(
        registry.by_id["system.power_status"], {}, speculative=True
    )
    assert execution.succeeded


# ------------------------------------------------------------------ the predictor
def test_the_predictor_learns_the_morning_habit_and_says_nothing_otherwise(traces):
    writer, store = traces
    _history(writer)
    model = anticipate.train(store._conn(), now=_at(22, 0))
    assert model is not None and "reminders.list" in model.classes
    guess = model.predict(when=_at(23, 8, 1), previous="calendar.agenda")
    assert guess.capability == "reminders.list" and guess.probability >= anticipate.THRESHOLD
    afternoon = model.predict(when=_at(23, 14, 1), previous="gemini/flash")
    assert afternoon.capability is None  # "other" is never run ahead


def test_too_little_history_makes_no_model(traces):
    writer, store = traces
    _history(writer, days=range(2, 4))
    assert anticipate.train(store._conn(), now=_at(22, 0)) is None


def test_the_model_file_holds_no_words(traces, tmp_path, monkeypatch):
    monkeypatch.setattr(anticipate, "_folder", lambda: tmp_path / "anticipate")
    writer, store = traces
    _history(writer)
    model = anticipate.train(store._conn(), now=_at(22, 0))
    anticipate.save(model)
    text = (tmp_path / "anticipate" / "model.json").read_text(encoding="utf-8")
    assert "private" not in text and "sentence" not in text


# ------------------------------------------------------------------ held for minutes, then gone
def test_a_result_run_ahead_is_taken_once_by_the_next_request(registry, tmp_path):
    executor = Executor(runs_root=tmp_path / "runs")
    anticipate.run_ahead(registry.by_id["system.power_status"], {}, executor, wait=True)
    spec = registry.by_id["system.power_status"]
    found = anticipate.take(spec, {"request": "is it plugged in"})  # its words change nothing
    assert found is not None and found.execution.succeeded
    assert anticipate.take(spec, {}) is None  # taken once


def test_other_parameters_miss_and_the_run_counts_as_waste(registry, tmp_path, monkeypatch):
    monkeypatch.setattr(anticipate, "_folder", lambda: tmp_path / "anticipate")
    executor = Executor(runs_root=tmp_path / "runs")
    spec = registry.by_id["reminders.list"]
    anticipate.run_ahead(spec, {}, executor, wait=True)
    assert anticipate.take(spec, {"which": "done"}) is None  # another choice, another result
    assert anticipate.take(registry.by_id["jobs.list"], {}) is None  # another capability
    anticipate.discard()
    report = anticipate.report()
    assert report["runs"] == 1 and report["hits"] == 0 and report["wasted_ms"] > 0


def test_a_result_older_than_its_minutes_is_never_used(registry, tmp_path, monkeypatch):
    executor = Executor(runs_root=tmp_path / "runs")
    anticipate.run_ahead(registry.by_id["system.power_status"], {}, executor, wait=True)
    monkeypatch.setattr(anticipate, "_now", lambda: time.time() + anticipate.HOLD_S + 1)
    assert anticipate.take(registry.by_id["system.power_status"], {}) is None


def test_nothing_runs_ahead_on_battery_or_while_off(registry, tmp_path, monkeypatch, traces):
    writer, store = traces
    _history(writer)
    model = anticipate.train(store._conn(), now=_at(22, 0))
    monkeypatch.setattr(anticipate, "loaded", lambda: model)
    monkeypatch.setattr(anticipate, "_now", lambda: _at(23, 8, 1))
    executor = Executor(runs_root=tmp_path / "runs")
    monkeypatch.setattr(anticipate, "is_on", lambda: False)
    assert anticipate.after("calendar.agenda", registry, executor, wait=True) is None
    monkeypatch.setattr(anticipate, "is_on", lambda: True)
    monkeypatch.setattr(anticipate, "on_battery", lambda: True)
    assert anticipate.after("calendar.agenda", registry, executor, wait=True) is None
    monkeypatch.setattr(anticipate, "on_battery", lambda: False)
    started = anticipate.after("calendar.agenda", registry, executor, wait=True)
    assert started == "reminders.list"


def test_off_until_typed(tmp_path, monkeypatch):
    from vesper.cli.main import main

    assert anticipate.is_on() is False
    assert main(["anticipate", "on"]) == 0 and anticipate.is_on() is True
    assert main(["anticipate", "off"]) == 0 and anticipate.is_on() is False


# ------------------------------------------------------------------ through the request path
def test_the_request_path_uses_a_result_run_ahead_and_says_so(registry, tmp_path, traces):
    from vesper.core.orchestrator import run_request
    from vesper.safety.sensitivity import EgressGate
    from vesper.safety.undo import UndoJournal

    writer, store = traces
    executor = Executor(runs_root=tmp_path / "runs")
    anticipate.run_ahead(registry.by_id["system.power_status"], {}, executor, wait=True)
    with UndoJournal(tmp_path / "undo") as journal:
        outcome = run_request("what is my battery percentage", registry=registry,
                              embedder=RealisticEmbedder(), executor=executor, writer=writer,
                              store=store, gate=EgressGate(Redactor()), cwd=tmp_path,
                              journal=journal, confirm=lambda gate: False)  # fmt: skip
    writer.flush()
    row = store.get(outcome.trace_id)
    assert row["executed"].startswith("system.power_status")
    assert "anticipated" in row["decision_detail"]
    assert anticipate.take(registry.by_id["system.power_status"], {}) is None


# ------------------------------------------------------------------ measured on the past
def test_the_replay_counts_without_words(traces, registry):
    writer, store = traces
    _history(writer, days=range(2, 30))
    found = anticipate.replay(store._conn(), registry, now=_at(30, 0), days=7)
    assert set(found) >= {"requests", "runs", "hits", "wasted", "hit_rate"}
    # one run a morning, after the agenda, and the reminders asked for each time
    assert found["runs"] == 7 and found["hits"] == 7 and found["wasted"] == 0
    assert all(isinstance(v, (int, float)) for v in found.values())


def test_after_the_habit_ends_nothing_is_run_ahead(traces):
    """The reminders end the morning's habit: nothing follows them within minutes, so nothing
    is run ahead after them (a model asked "what comes next, whenever" ran the agenda again)."""
    writer, store = traces
    _history(writer)
    model = anticipate.train(store._conn(), now=_at(22, 0))
    assert model.predict(when=_at(23, 8, 2), previous="reminders.list").capability is None


# ------------------------------------------------------------------ the words never decide
def test_every_words_only_parameter_is_never_read_by_its_handler(registry):
    """A parameter left out of the match must not change the result: its handler never reads
    it (the body, past the docstring, never names it)."""
    import ast
    import importlib
    import inspect
    import textwrap

    for capability, names in anticipate.WORDS_ONLY.items():
        assert capability in anticipate.AHEAD
        spec = registry.by_id[capability]
        module, _, function = spec.handler.entrypoint.partition(":")
        handler = getattr(importlib.import_module(module), function)
        tree = ast.parse(textwrap.dedent(inspect.getsource(handler)))
        body = tree.body[0].body
        if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
            body = body[1:]  # the docstring
        used = {n.id for part in body for n in ast.walk(part) if isinstance(n, ast.Name)}
        properties = spec.input_schema.get("properties") or {}
        for name in names:
            assert name in properties, (capability, name)
            assert name not in used, f"{capability} reads {name}: it may change the result"


def test_the_shape_fills_defaults_and_drops_the_words(registry):
    agenda = registry.by_id["calendar.agenda"]
    assert anticipate.shape(agenda, {}) == anticipate.shape(agenda, {"day": "today"})
    assert anticipate.shape(agenda, {}) != anticipate.shape(agenda, {"day": "tomorrow"})
    reminders = registry.by_id["reminders.list"]
    assert anticipate.shape(reminders, {"asked": "reminders"}) == anticipate.shape(reminders, {})


def test_the_night_shift_trains_it_and_its_check_admits_it():
    from vesper.jobs import nightshift

    task = next(t for t in nightshift.TASKS if t.name == "anticipate.train")
    assert task.effect == "own_store"
    nightshift.check(task)


def test_the_page_shows_it_and_never_switches_it(registry, tmp_path):
    from pathlib import Path

    from vesper.api import server, views

    found = anticipate.overview()
    assert found["on"] is False and "vesper anticipate on" in found["commands"]
    for module in (server, views):
        assert "set_on(" not in Path(module.__file__).read_text(encoding="utf-8")


def test_each_layer_of_the_refusal_holds_on_its_own(registry):
    """The reviewed list and the spec rule both refuse: a spec on the list that changed to write,
    send, ask or need words is still refused (stand-ins of a listed id, each with one change)."""
    from dataclasses import replace

    from vesper.capabilities.spec import Confirmation
    from vesper.core.enums import SideEffectLevel

    base = registry.by_id["reminders.list"]
    assert anticipate.refusal(base) == ""
    changed = [
        replace(base, side_effects=SideEffectLevel.FILESYSTEM_WRITE),
        replace(base, confirmation=Confirmation.CONFIRM),
        replace(base, requires_network=True),
        replace(base, input_schema={**base.input_schema, "required": ["which"]}),
        replace(base, undo_note="it changes a store"),
        replace(base, id="fs.organise"),
    ]
    for spec in changed:
        assert anticipate.refusal(spec), spec


def test_a_class_other_than_tool_is_refused_whatever_else_holds(registry):
    from dataclasses import replace

    from vesper.capabilities.spec import CapabilityClass

    base = registry.by_id["reminders.list"]
    for kind in (CapabilityClass.ACTION, CapabilityClass.MODEL, CapabilityClass.COMPOSITE):
        assert anticipate.refusal(replace(base, capability_class=kind)), kind


def test_a_run_ahead_never_serves_another_capability_of_the_same_shape(
    registry, tmp_path, monkeypatch
):
    from dataclasses import replace

    monkeypatch.setattr(anticipate, "_folder", lambda: tmp_path / "anticipate")
    spec = registry.by_id["system.power_status"]
    anticipate.run_ahead(spec, {}, Executor(runs_root=tmp_path / "runs"), wait=True)
    twin = replace(spec, id="jobs.list")  # the same parameters, another capability
    assert anticipate.shape(twin, {}) == anticipate.shape(spec, {})
    assert anticipate.take(twin, {}) is None
    assert anticipate.report()["wasted"] == 0  # still waiting: only a later request discards it
    assert anticipate.take(spec, {}) is not None


def test_only_what_comes_within_minutes_is_learned_as_next():
    """A request asked an hour later is not 'next': a run ahead would have expired by then."""
    first = {"ts": 1000.0, "executed": "calendar.agenda", "params_json": "{}"}
    soon = {"ts": 1000.0 + anticipate.HOLD_S - 1, "executed": "reminders.list", "params_json": "{}"}
    late = {"ts": 1000.0 + anticipate.HOLD_S + 1, "executed": "reminders.list", "params_json": "{}"}
    assert anticipate._soon(first, soon) == "reminders.list"
    assert anticipate._soon(first, late) == anticipate.OTHER
    assert anticipate._soon(first, None) == anticipate.OTHER
    _, labels = anticipate._examples([first, late])
    assert labels == [anticipate.OTHER, anticipate.OTHER]


def test_a_guess_under_the_threshold_runs_nothing():
    """Two reads equally likely (0.45 each): neither is sure enough to run."""
    width = len(anticipate._features(0.0, anticipate.OTHER))
    model = anticipate.Model(
        classes=["calendar.agenda", anticipate.OTHER, "reminders.list"],
        coef=[[0.0] * width] * 3,
        intercept=[math.log(0.45), math.log(0.10), math.log(0.45)],
        examples=100,
        trained_at=0.0,
    )
    guess = model.predict(when=0.0, previous=anticipate.OTHER)
    assert guess.capability is None and 0.44 < guess.probability < 0.46
