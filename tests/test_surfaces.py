"""The confirmation surface by entry point (Phase 4, deliverable 10).

One table (``safety/confirm.SURFACES``) says, for every entry point, whether anyone can be
asked there and what an answer there may confirm. These tests pin it entry point by entry
point, so a new front door cannot forget a rule and a changed rule shows up here.
"""

import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from vesper.core.enums import FIXED_ENTRY_POINTS, SideEffectLevel, validate_entry_point
from vesper.safety.confirm import (
    APPROVED,
    NO_TERMINAL,
    NOT_ASKED,
    NOT_BY_VOICE,
    NOT_FROM_THE_PHONE,
    PRE_APPROVED,
    SPOKEN_ENTRY_POINTS,
    SURFACES,
    settle,
    surface_for,
)


def decision(*, required=True, always=False):
    return SimpleNamespace(required=required, always=always, capability="x.y",
                           level=SideEffectLevel.FILESYSTEM_WRITE)  # fmt: skip


def yes(asked):
    def ask(gate):
        asked.append(gate)
        return True

    return ask


# (entry point, surface, CONFIRM asked -> answer, ALWAYS asked -> answer, asks every dispatch)
TABLE = [
    ("cli", "terminal", APPROVED, APPROVED, False),
    ("shell", "terminal", APPROVED, APPROVED, False),
    ("hotkey", "window", APPROVED, APPROVED, False),
    ("ui", "window", APPROVED, APPROVED, False),  # the web page, typed (2026-10-04)
    ("voice", "spoken", APPROVED, NOT_BY_VOICE, True),
    ("ui_voice", "heard", APPROVED, NOT_BY_VOICE, True),  # the web page, spoken
    ("ui_remote", "phone", APPROVED, NOT_FROM_THE_PHONE, False),  # typed on the paired phone
    # the paired phone's push-to-talk (2026-10-19): heard is checked first, so not_by_voice
    ("ui_remote_voice", "phone_heard", APPROVED, NOT_BY_VOICE, True),
    # Signal's Note to Self (2026-11-22): typed on the phone, as the paired phone's page
    ("signal", "signal", APPROVED, NOT_FROM_THE_PHONE, False),
    # the owner's own Telegram bot (2026-12-07): as Signal
    ("telegram", "telegram", APPROVED, NOT_FROM_THE_PHONE, False),
    ("telegram_voice", "telegram_heard", APPROVED, NOT_BY_VOICE, True),  # a voice note (T6)
    ("api", "nobody", NO_TERMINAL, NO_TERMINAL, False),
    ("schedule", "nobody", NO_TERMINAL, NO_TERMINAL, False),
    ("trigger:downloads.new_pdf", "nobody", NO_TERMINAL, NO_TERMINAL, False),
    ("import:claude", "nobody", NO_TERMINAL, NO_TERMINAL, False),
    ("something-new", "nobody", NO_TERMINAL, NO_TERMINAL, False),  # unknown: fail closed
]


@pytest.mark.parametrize(("entry", "name", "confirm", "always", "every"), TABLE)
def test_each_entry_point_asks_where_it_can_and_confirms_only_what_it_may(
    entry, name, confirm, always, every
):
    where = surface_for(entry)
    assert where.name == name and where.asks_every_dispatch is every
    asked = []
    assert settle(decision(), pre_approved=False, ask=yes(asked), entry_point=entry)[1] == confirm
    assert settle(decision(always=True), pre_approved=False, ask=yes(asked),
                  entry_point=entry)[1] == always  # fmt: skip
    # Where nobody can be asked, ``ask`` is never even called, whatever a caller passes.
    assert bool(asked) == where.can_ask
    assert settle(decision(required=False), pre_approved=False, ask=None,
                  entry_point=entry) == (True, NOT_ASKED)  # fmt: skip


@pytest.mark.parametrize("entry", [row[0] for row in TABLE])
def test_yes_covers_what_it_may_everywhere_and_never_an_always_decision(entry):
    assert settle(decision(), pre_approved=True, ask=None, entry_point=entry) == (
        True, PRE_APPROVED,
    )  # fmt: skip
    ok, _ = settle(decision(always=True), pre_approved=True, ask=None, entry_point=entry)
    assert not ok


def test_every_fixed_entry_point_has_a_declared_surface():
    """A new front door added to FIXED_ENTRY_POINTS must be given a surface here first."""
    for entry in FIXED_ENTRY_POINTS:
        assert entry in SURFACES, f"{entry} has no confirmation surface"
        validate_entry_point(entry)


def test_approving_a_triggers_proposal_asks_at_the_terminal():
    asked = []
    where = surface_for("trigger:downloads.new_pdf", "terminal")
    assert settle(decision(always=True), pre_approved=False, ask=yes(asked), surface=where) == (
        True, APPROVED,
    )  # fmt: skip
    assert asked


def test_only_voice_is_spoken():
    assert frozenset({"voice"}) == SPOKEN_ENTRY_POINTS


def test_every_heard_entry_point_keeps_both_spoken_protections():
    """Words that were heard (``vesper voice``, the web page's microphone, the paired phone's
    push-to-talk) may be mis-heard: every dispatch asks, and what always asks never runs from
    speech, whoever answers."""
    from vesper.safety.confirm import HEARD_ENTRY_POINTS

    assert (
        frozenset({"voice", "ui_voice", "ui_remote_voice", "telegram_voice"}) == HEARD_ENTRY_POINTS
    )
    for entry in HEARD_ENTRY_POINTS:
        where = surface_for(entry)
        assert where.heard and where.asks_every_dispatch and not where.may_confirm_always
    for entry in FIXED_ENTRY_POINTS - HEARD_ENTRY_POINTS:
        assert not surface_for(entry).heard


def test_the_surface_is_on_the_trace(tmp_path):
    """The explorer shows where the question was put, from the stored row."""
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry
    from vesper.core.executor import Executor
    from vesper.core.orchestrator import run_request
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    shutil.copy(Path(__file__).parent / "fixtures" / "three_page.pdf", tmp_path / "report.pdf")
    registry = Registry.load(embedder=RealisticEmbedder())
    with (
        TraceWriter(tmp_path / "traces.sqlite", redactor=Redactor()) as writer,
        TraceStore(writer.db_path) as store,
    ):
        outcome = run_request(
            "convert report.pdf to word and then delete report.pdf", registry=registry,
            embedder=RealisticEmbedder(), executor=Executor(runs_root=tmp_path / "runs"),
            writer=writer, store=store, gate=EgressGate(Redactor()), cwd=tmp_path,
            confirm=lambda gate: False, entry_point="hotkey",
        )  # fmt: skip
        writer.flush()
        row = store.get(outcome.trace_id)
    assert outcome.status == "declined"  # asked in the window, and the answer was no
    gate = row["side_effect_detail"]["gate"]
    assert gate["surface"] == "window" and gate["answer"] == "rejected" and gate["always"]
    assert (tmp_path / "report.pdf").exists()
