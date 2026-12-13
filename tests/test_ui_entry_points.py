"""The web page's two entry points, ``ui`` and ``ui_voice`` (2026-10-04).

A front door adds no power and loses none (plan section 0.6): a request typed into the page is
resolved, gated and run exactly as the same words typed at the terminal, and one spoken into it
keeps every protection a spoken request has. Only where the question is put differs, and the
trace says where. documents/ui-frontend-decision.md, decision 3.
"""

import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from test_request_path import RAISED, RealisticEmbedder, gated, parent_row
from test_tool_doc_convert import needs_office
from vesper.capabilities.registry import Registry
from vesper.core import feedback
from vesper.core.enums import FIXED_ENTRY_POINTS, TOURS, Route
from vesper.core.orchestrator import _worth_reading
from vesper.eval import holdout, metrics
from vesper.memory.conversation_memory import FAMILIES
from vesper.memory.corpus import conversations
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.confirm import HEARD_ENTRY_POINTS, SPOKEN_REASON, SURFACES, surface_for
from vesper.safety.redaction import Redactor

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def work(tmp_path):
    shutil.copy(FIXTURES / "three_page.pdf", tmp_path / "report.pdf")
    return tmp_path


@pytest.fixture
def traces(tmp_path):
    with (
        TraceWriter(tmp_path / "traces.sqlite", redactor=Redactor()) as writer,
        TraceStore(writer.db_path) as store,
    ):
        yield writer, store


# What a request's row says about how it was decided and run: identical whichever door it
# came through. (Ids, times, run folders and the session differ by design.)
DECIDED = (
    "matched_capability", "match_score", "match_runner_up", "match_gap", "resolution_path",
    "route", "propensity", "outcome", "error", "executed", "tier", "side_effect_level",
    "sensitivity", "retention_class", "verifier_score", "repaired", "escalated",
)  # fmt: skip


def _rows(text, entries, *, registry, traces, work, tmp_path, answer):
    rows = {}
    for entry in entries:
        asked = []
        outcome = gated(
            text, registry=registry, traces=traces, work=work, tmp_path=tmp_path,
            confirm=lambda gate, asked=asked: asked.append(gate) or answer, entry_point=entry,
        )  # fmt: skip
        rows[entry] = (outcome, parent_row(traces, outcome), asked)
    return rows


@needs_office
def test_a_request_typed_into_the_page_runs_exactly_as_at_the_terminal(
    registry, traces, work, tmp_path
):
    rows = _rows("convert report.pdf to word", ("cli", "ui"), registry=registry, traces=traces,
                 work=work, tmp_path=tmp_path, answer=True)  # fmt: skip
    (cli_outcome, cli, cli_asked), (ui_outcome, ui, ui_asked) = rows["cli"], rows["ui"]
    assert cli_outcome.status == ui_outcome.status == "executed"
    assert cli_asked == ui_asked == []  # a plain conversion asks nobody, wherever it was typed
    assert {c: cli[c] for c in DECIDED} == {c: ui[c] for c in DECIDED}
    assert cli["decision_detail"]["verdict"] == ui["decision_detail"]["verdict"]
    assert ui["entry_point"] == "ui" and cli["entry_point"] == "cli"
    assert ui["side_effect_detail"]["gate"]["surface"] == "window"


def test_the_page_asks_what_the_terminal_asks_and_records_where(registry, traces, work, tmp_path):
    rows = _rows(RAISED, ("cli", "ui"), registry=registry, traces=traces, work=work,
                 tmp_path=tmp_path, answer=False)  # fmt: skip
    (_, cli, cli_asked), (outcome, ui, ui_asked) = rows["cli"], rows["ui"]
    assert outcome.status == "declined" and (work / "report.pdf").exists()
    assert len(cli_asked) == len(ui_asked) == 1
    assert cli_asked[0].reasons == ui_asked[0].reasons and ui_asked[0].always
    cli_gate, ui_gate = cli["side_effect_detail"]["gate"], ui["side_effect_detail"]["gate"]
    assert cli_gate["answer"] == ui_gate["answer"] == "rejected"
    assert (cli_gate["surface"], ui_gate["surface"]) == ("terminal", "window")
    assert {c: cli[c] for c in DECIDED} == {c: ui[c] for c in DECIDED}


def test_a_request_spoken_into_the_page_asks_even_when_typed_it_would_not(
    registry, traces, work, tmp_path
):
    """A mis-heard request can route elsewhere: every spoken dispatch is shown and asked."""
    rows = _rows("convert report.pdf to word", ("ui_voice",), registry=registry, traces=traces,
                 work=work, tmp_path=tmp_path, answer=False)  # fmt: skip
    outcome, row, asked = rows["ui_voice"]
    assert outcome.status == "declined" and len(asked) == 1
    assert SPOKEN_REASON in asked[0].reasons
    gate = row["side_effect_detail"]["gate"]
    assert gate["surface"] == "heard" and gate["answer"] == "rejected"


@needs_office
def test_a_spoken_page_request_runs_once_the_person_says_go_ahead(registry, traces, work, tmp_path):
    rows = _rows("convert report.pdf to word", ("ui_voice",), registry=registry, traces=traces,
                 work=work, tmp_path=tmp_path, answer=True)  # fmt: skip
    outcome, row, asked = rows["ui_voice"]
    assert outcome.status == "executed" and len(asked) == 1
    assert row["entry_point"] == "ui_voice" and row["side_effect_detail"]["gate"]["answer"] == (
        "approved"
    )


def test_a_spoken_page_request_never_runs_what_always_asks(registry, traces, work, tmp_path):
    """Declined without asking, even with --yes's pre-approval; the reason says how to go on."""
    asked = []
    outcome = gated(
        RAISED, registry=registry, traces=traces, work=work, tmp_path=tmp_path,
        confirm=lambda gate: asked.append(gate) or True, pre_approved=True,
        entry_point="ui_voice",
    )  # fmt: skip
    assert outcome.status == "declined" and outcome.execution is None and asked == []
    row = parent_row(traces, outcome)
    assert row["side_effect_detail"]["gate"]["answer"] == "not_by_voice"
    assert row["outcome_reason"] == (
        "this always asks, and a spoken request never runs it: send it typed"
    )
    assert (work / "report.pdf").exists()


def test_the_interpreter_reads_every_heard_request_and_typed_ones_only_when_near():
    """Speech is loose: a heard request nothing dispatched is always read by the interpreter.
    A typed question nothing comes near goes straight to a model's answer (no second call)."""
    far = SimpleNamespace(top=SimpleNamespace(score=0.30))
    question = SimpleNamespace(route=Route.MODEL)
    wish = SimpleNamespace(route=Route.WISH)
    doors = ("cli", "ui", "voice", "ui_voice", "ui_remote", "ui_remote_voice")
    read = {entry: _worth_reading(question, far, entry) for entry in doors}
    assert read == {"cli": False, "ui": False, "voice": True, "ui_voice": True,
                    "ui_remote": False, "ui_remote_voice": True}  # fmt: skip
    assert all(_worth_reading(wish, far, entry) for entry in read)


def test_every_person_list_names_the_same_entry_points():
    """Where a person makes a request = where a person can be asked. Every list that says so
    (held-out sampling, tool coverage, past-conversation recall) names the same entry points,
    so a new front door cannot be counted in one and forgotten in another."""
    # A tour (`vesper demo`) asks a person at the keyboard, but its requests are never use.
    can_ask = {entry for entry in FIXED_ENTRY_POINTS if surface_for(entry).can_ask} - TOURS
    assert TOURS and all(surface_for(entry).can_ask for entry in TOURS)
    assert can_ask == set(holdout.PERSON) == set(metrics.PERSON) == set(feedback.PERSON)
    assert not TOURS & (set(conversations.LIVE_ENTRY_POINTS) | set(FAMILIES))
    assert set(holdout._SOURCES) == can_ask  # noqa: SLF001 - the mapping is the thing tested
    assert {e for e, source in holdout._SOURCES.items() if source == "spoken"} == set(  # noqa: SLF001
        HEARD_ENTRY_POINTS
    )
    assert can_ask <= set(conversations.LIVE_ENTRY_POINTS)
    assert {"ui", "ui_voice"} <= set(SURFACES)
