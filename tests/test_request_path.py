"""`vesper "convert report.pdf to word"` — resolution, parameters, execution, trace.

This is Phase 1's exit criterion, so what it records matters as much as what it does:
one trace row carrying the decision *and* its outcome, a child row per attempt, and no
model call anywhere on the path.
"""

import shutil
from pathlib import Path

import pytest

from test_tool_doc_convert import needs_office
from vesper.capabilities.registry import Registry
from vesper.core.executor import Executor
from vesper.core.orchestrator import run_request
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate

FIXTURES = Path(__file__).parent / "fixtures"


class RealisticEmbedder:
    """Scores by how much a request overlaps a capability's own words.

    The real bge-small is exercised by `vesper eval`; here the point is the lifecycle,
    and a deterministic embedder keeps the suite fast and the assertions exact.
    """

    model_name = "request-path-fake-v1"
    dim = 384  # the trace store's vector width: a mismatch is dropped, not stored

    def embed(self, texts):
        import hashlib
        import math

        vectors = []
        for text in texts:
            words = {word.strip(".,'\"").lower() for word in text.split()}
            raw = [0.0] * self.dim
            for word in words:
                index = int(hashlib.sha256(word.encode()).hexdigest(), 16) % self.dim
                raw[index] += 1.0
            norm = math.sqrt(sum(value * value for value in raw)) or 1.0
            vectors.append([value / norm for value in raw])
        return vectors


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


def ask(text, *, registry, traces, work, tmp_path, dry_run=False):
    writer, store = traces
    return run_request(
        text,
        registry=registry,
        embedder=RealisticEmbedder(),
        executor=Executor(runs_root=tmp_path / "runs"),
        writer=writer,
        store=store,
        gate=EgressGate(Redactor()),
        cwd=work,
        dry_run=dry_run,
    )


def parent_row(traces, outcome):
    writer, store = traces
    writer.flush()
    return store.get(outcome.trace_id)


def child_rows(traces, outcome):
    writer, store = traces
    writer.flush()
    return store.children(outcome.trace_id)


# ------------------------------------------------------------------ the exit criterion
def test_a_pasted_error_is_diagnosed_end_to_end(registry, traces, work, tmp_path):
    """env.diagnose_error reaches execution by trigger, with the request as its input."""
    outcome = ask(
        "ModuleNotFoundError: No module named 'definitely_not_installed_xyz'",
        registry=registry,
        traces=traces,
        work=work,
        tmp_path=tmp_path,
    )
    assert outcome.status == "executed", outcome.resolution.reason
    assert outcome.resolution.capability.id == "env.diagnose_error"
    assert outcome.execution.succeeded
    assert outcome.execution.result["signature"] == "module_not_found"


def test_the_whole_decision_and_its_outcome_land_in_one_trace_row(registry, traces, work, tmp_path):
    outcome = ask(
        "ModuleNotFoundError: No module named 'pandas'",
        registry=registry,
        traces=traces,
        work=work,
        tmp_path=tmp_path,
    )
    parent = parent_row(traces, outcome)

    assert parent["matched_capability"] == "env.diagnose_error"
    assert parent["resolution_path"] == "trigger"
    assert parent["propensity"] == 1.0
    assert parent["executed"].startswith("env.diagnose_error@")
    assert parent["verifier_score"] == 1.0
    assert parent["side_effect_level"] == "FILESYSTEM_READ"
    assert parent["latency_ms_total"] > 0
    assert "6_resolution" in parent["latency_by_stage"]
    assert "9_parameters" in parent["latency_by_stage"]
    assert parent["tokens_in"] is None and parent["cost_usd"] in (None, 0)  # no model ran

    assert len(child_rows(traces, outcome)) == len(outcome.execution.attempts) == 1


# ------------------------------------------------------------------ side effects (Phase 2)
def test_the_trace_records_how_the_side_effect_level_was_reached(registry, traces, work, tmp_path):
    outcome = ask(
        "ModuleNotFoundError: No module named 'pandas'",
        registry=registry,
        traces=traces,
        work=work,
        tmp_path=tmp_path,
    )
    parent = parent_row(traces, outcome)
    detail = parent["side_effect_detail"]
    assert detail["declared"] == "FILESYSTEM_READ"
    assert detail["effective"] == parent["side_effect_level"] == outcome.side_effects.level
    assert detail["rules_version"]
    assert "3_side_effects" in parent["latency_by_stage"]


def test_with_nothing_matched_the_words_level_is_recorded_and_nothing_runs(
    registry, traces, work, tmp_path
):
    outcome = ask(
        "permanently wipe every old log", registry=registry, traces=traces, work=work,
        tmp_path=tmp_path,
    )  # fmt: skip
    assert outcome.execution is None
    parent = parent_row(traces, outcome)
    assert parent["side_effect_level"] == "IRREVERSIBLE"
    assert parent["side_effect_detail"]["declared"] is None
    assert parent["side_effect_detail"]["raised"] is False


def test_a_request_that_asks_for_more_than_its_capability_raises_the_level(
    registry, traces, work, tmp_path
):
    outcome = ask(
        "convert report.pdf to word and then delete report.pdf",
        registry=registry,
        traces=traces,
        work=work,
        tmp_path=tmp_path,
        dry_run=True,
    )
    assert outcome.resolution.capability.id == "doc.convert", outcome.resolution.reason
    assert outcome.side_effects.declared.value == "FILESYSTEM_WRITE"
    assert outcome.side_effects.level.value == "IRREVERSIBLE"
    assert outcome.side_effects.raised


# ------------------------------------------------------------------ --out (Phase 2 step 2)
@pytest.fixture
def journal(tmp_path):
    from vesper.safety.undo import UndoJournal

    recycled = tmp_path / "recycle-bin"
    recycled.mkdir()
    with UndoJournal(tmp_path / "undo", trash=lambda p: p.rename(recycled / p.name)) as opened:
        yield opened


def deliver_request(
    text, destination, *, registry, traces, work, tmp_path, journal, confirm=lambda gate: True
):
    writer, store = traces
    return run_request(
        text,
        registry=registry,
        embedder=RealisticEmbedder(),
        executor=Executor(runs_root=tmp_path / "runs"),
        writer=writer,
        store=store,
        gate=EgressGate(Redactor()),
        cwd=work,
        deliver_to=destination,
        journal=journal,
        confirm=confirm,
    )


@needs_office
def test_out_copies_through_the_journal_and_undo_takes_the_copy_back(
    registry, traces, work, tmp_path, journal
):
    out = tmp_path / "chosen folder"
    out.mkdir()
    outcome = deliver_request(
        "convert report.pdf to word", out, registry=registry, traces=traces, work=work,
        tmp_path=tmp_path, journal=journal,
    )  # fmt: skip
    assert outcome.status == "executed", outcome.resolution.reason
    [delivery] = outcome.deliveries
    assert delivery.destination == out / "report.docx" and delivery.destination.is_file()

    [child] = [c for c in child_rows(traces, outcome) if c["executed"] == "workspace.deliver"]
    assert child["params_json"]["undo_ids"] == [delivery.undo_id]
    assert child["side_effect_level"] == "FILESYSTEM_WRITE" and child["error"] is None

    [result] = journal.undo(outcome.trace_id)
    assert result.reversed and not delivery.destination.exists()


def test_a_missing_out_folder_is_asked_about_before_anything_runs(
    registry, traces, work, tmp_path, journal
):
    missing = tmp_path / "typo-folder"
    outcome = deliver_request(
        "convert report.pdf to word", missing, registry=registry, traces=traces, work=work,
        tmp_path=tmp_path, journal=journal,
    )  # fmt: skip
    assert outcome.status == "needs_input"
    assert "does not exist" in outcome.question
    assert outcome.execution is None  # the tool never ran
    assert not missing.exists()  # and the folder was not created


def test_delivery_without_the_journal_is_refused(registry, traces, work, tmp_path):
    writer, store = traces
    with pytest.raises(ValueError, match="undo journal"):
        run_request(
            "convert report.pdf to word", registry=registry, embedder=RealisticEmbedder(),
            executor=Executor(runs_root=tmp_path / "runs"), writer=writer, store=store,
            gate=EgressGate(Redactor()), cwd=work, deliver_to=tmp_path,
        )  # fmt: skip


# ------------------------------------------------------------------ the gate (Phase 2 step 3)
def gated(text, *, registry, traces, work, tmp_path, confirm=None, pre_approved=False,
          entry_point="cli"):  # fmt: skip
    writer, store = traces
    return run_request(
        text, registry=registry, embedder=RealisticEmbedder(),
        executor=Executor(runs_root=tmp_path / "runs"), writer=writer, store=store,
        gate=EgressGate(Redactor()), cwd=work, confirm=confirm, pre_approved=pre_approved,
        entry_point=entry_point,
    )  # fmt: skip


RAISED = "convert report.pdf to word and then delete report.pdf"


@needs_office
def test_a_plain_conversion_runs_without_asking(registry, traces, work, tmp_path):
    asked = []
    outcome = gated(
        "convert report.pdf to word", registry=registry, traces=traces, work=work,
        tmp_path=tmp_path, confirm=lambda gate: asked.append(gate) or True,
    )  # fmt: skip
    assert outcome.status == "executed" and asked == []
    assert parent_row(traces, outcome)["side_effect_detail"]["gate"]["answer"] == "not_asked"


def test_irreversible_words_are_never_pre_approved(registry, traces, work, tmp_path):
    outcome = gated(
        RAISED, registry=registry, traces=traces, work=work, tmp_path=tmp_path,
        pre_approved=True,
    )  # fmt: skip
    assert outcome.status == "declined" and outcome.execution is None
    parent = parent_row(traces, outcome)
    assert parent["outcome"] == "declined" and parent["error"] is None
    assert "no terminal" in parent["outcome_reason"]
    assert parent["side_effect_detail"]["gate"]["always"] is True
    assert (work / "report.pdf").exists()


def test_a_spoken_yes_never_confirms_what_always_asks(registry, traces, work, tmp_path):
    """Phase 4 voice: the gate declines it for entry point voice; nobody is even asked."""
    asked = []
    outcome = gated(
        RAISED, registry=registry, traces=traces, work=work, tmp_path=tmp_path,
        confirm=lambda gate: asked.append(gate) or True, pre_approved=True, entry_point="voice",
    )  # fmt: skip
    assert outcome.status == "declined" and outcome.execution is None and asked == []
    parent = parent_row(traces, outcome)
    assert parent["entry_point"] == "voice" and parent["outcome"] == "declined"
    assert "spoken yes never confirms" in parent["outcome_reason"]
    assert parent["side_effect_detail"]["gate"]["answer"] == "not_by_voice"
    assert (work / "report.pdf").exists()


def test_a_spoken_request_asks_even_when_typed_it_would_not(registry, traces, work, tmp_path):
    asked = []
    outcome = gated(
        "convert report.pdf to word", registry=registry, traces=traces, work=work,
        tmp_path=tmp_path, confirm=lambda gate: asked.append(gate) or False, entry_point="voice",
    )  # fmt: skip
    assert outcome.status == "declined" and len(asked) == 1
    assert "it was spoken" in asked[0].reasons[-1]
    assert parent_row(traces, outcome)["side_effect_detail"]["gate"]["answer"] == "rejected"


HEARD = {
    "speech_ms": 3200,
    "pauses": 1,
    "longest_pause_ms": 1200,
    "held": 1,
    "joined": 1,
    "confidence": 0.9,
}


@pytest.mark.parametrize(("entry_point", "kept"), [("voice", True), ("ui_voice", True),
                                                   ("cli", False)])  # fmt: skip
def test_how_a_spoken_request_was_heard_is_in_its_trace(registry, traces, work, tmp_path,
                                                        entry_point, kept):  # fmt: skip
    """2026-10-10: the endpoint's numbers (never audio) for a spoken request only."""
    writer, store = traces
    outcome = run_request(
        "convert report.pdf to word", registry=registry, embedder=RealisticEmbedder(),
        executor=Executor(runs_root=tmp_path / "runs"), writer=writer, store=store,
        gate=EgressGate(Redactor()), cwd=work, confirm=lambda gate: False,
        entry_point=entry_point, heard=HEARD,
    )  # fmt: skip
    detail = parent_row(traces, outcome)["decision_detail"]
    assert detail.get("heard") == (HEARD if kept else None)


@pytest.mark.parametrize(("read", "level"), [("translated", "HIGH"), ("request", "NORMAL")])
def test_a_translated_telugu_request_is_held_at_high(registry, traces, work, tmp_path, read,
                                                     level):  # fmt: skip
    """E5: "I have sugar, what food should I eat?" lost a Telugu speaker's diabetes in translation
    and was NORMAL by its English; a translated reading never leaves the machine."""
    writer, store = traces
    outcome = run_request(
        "what food should I eat", registry=registry, embedder=RealisticEmbedder(),
        executor=Executor(runs_root=tmp_path / "runs"), writer=writer, store=store,
        gate=EgressGate(Redactor()), cwd=work, confirm=lambda gate: False,
        entry_point="voice", heard={"language": "te", "read": read},
    )  # fmt: skip
    row = parent_row(traces, outcome)
    assert row["sensitivity"] == level
    assert (row["sensitivity_detail"].get("floor") == "translated") is (read == "translated")


def test_a_refusal_at_the_gate_runs_nothing_and_is_recorded(registry, traces, work, tmp_path):
    outcome = gated(
        RAISED, registry=registry, traces=traces, work=work, tmp_path=tmp_path,
        confirm=lambda gate: False,
    )  # fmt: skip
    assert outcome.status == "declined" and outcome.execution is None
    assert parent_row(traces, outcome)["side_effect_detail"]["gate"]["answer"] == "rejected"


@needs_office
def test_an_approved_run_does_only_what_the_capability_does(registry, traces, work, tmp_path):
    outcome = gated(
        RAISED, registry=registry, traces=traces, work=work, tmp_path=tmp_path,
        confirm=lambda gate: True,
    )  # fmt: skip
    assert outcome.status == "executed"
    assert (work / "report.pdf").exists()  # doc.convert converts; it never deletes
    parent = parent_row(traces, outcome)
    assert parent["side_effect_detail"]["gate"]["answer"] == "approved"
    assert "12_confirmation" in parent["latency_by_stage"]


def test_out_without_anyone_to_ask_is_declined(registry, traces, work, tmp_path, journal):
    out = tmp_path / "chosen"
    out.mkdir()
    outcome = deliver_request(
        "convert report.pdf to word", out, registry=registry, traces=traces, work=work,
        tmp_path=tmp_path, journal=journal, confirm=lambda gate: None,
    )  # fmt: skip
    assert outcome.status == "declined" and list(out.iterdir()) == []


# ------------------------------------------------------------------ ACTIONs (Phase 2 step 4)
@pytest.fixture
def action_registry(tmp_path):
    import yaml

    from test_executor_actions import ACTION_SPEC

    specs = tmp_path / "specs" / "actions"
    specs.mkdir(parents=True)
    (specs / "test_sort.yaml").write_text(yaml.safe_dump(ACTION_SPEC), encoding="utf-8")
    return Registry.load(tmp_path / "specs", embedder=RealisticEmbedder())


@pytest.fixture
def messy(tmp_path):
    folder = tmp_path / "messy"
    folder.mkdir()
    for name in ("a.pdf", "b.pdf", "c.jpg"):
        (folder / name).write_bytes(name.encode())
    return folder


def act(text, registry, traces, tmp_path, journal, **kw):
    writer, store = traces
    return run_request(
        text, registry=registry, embedder=RealisticEmbedder(),
        executor=Executor(runs_root=tmp_path / "runs"), writer=writer, store=store,
        gate=EgressGate(Redactor()), cwd=tmp_path, journal=journal, **kw,
    )  # fmt: skip


def test_an_action_shows_its_exact_plan_and_runs_only_when_confirmed(
    action_registry, traces, tmp_path, journal, messy
):
    shown = []
    outcome = act(
        f"sort this folder by extension {messy}", action_registry, traces, tmp_path, journal,
        confirm=lambda gate: shown.append(gate) or True,
    )  # fmt: skip
    assert outcome.status == "executed", outcome.execution and outcome.execution.reason
    [gate] = shown
    assert f"move {messy / 'a.pdf'} -> {messy / 'PDF' / 'a.pdf'}" in gate.writes
    assert f"make folder {messy / 'JPG'}" in gate.writes
    assert (messy / "PDF" / "b.pdf").exists() and (messy / "JPG" / "c.jpg").exists()

    parent = parent_row(traces, outcome)
    assert parent["tier"] == "action" and parent["outcome"] == "executed"
    assert "10_plan" in parent["latency_by_stage"]
    assert parent["side_effect_detail"]["gate"]["answer"] == "approved"
    assert journal.undoable() == [outcome.trace_id]  # the operation is this request


def test_an_action_that_is_not_confirmed_changes_nothing(
    action_registry, traces, tmp_path, journal, messy
):
    outcome = act(
        f"sort this folder by extension {messy}", action_registry, traces, tmp_path, journal,
        confirm=lambda gate: None,
    )  # fmt: skip
    assert outcome.status == "declined" and outcome.execution is None
    assert sorted(p.name for p in messy.iterdir()) == ["a.pdf", "b.pdf", "c.jpg"]
    assert journal.undoable() == []


def test_a_dry_run_of_an_action_lists_every_change_and_changes_nothing(
    action_registry, traces, tmp_path, journal, messy
):
    outcome = act(
        f"sort this folder by extension {messy}", action_registry, traces, tmp_path, journal,
        dry_run=True,
    )  # fmt: skip
    assert outcome.status == "dry_run"
    assert len(outcome.gate.writes) == 5  # two folders, three moves
    assert sorted(p.name for p in messy.iterdir()) == ["a.pdf", "b.pdf", "c.jpg"]


def test_an_action_with_nothing_to_change_asks_nothing(action_registry, traces, tmp_path, journal):
    empty = tmp_path / "empty"
    empty.mkdir()
    outcome = act(
        f"sort this folder by extension {empty}", action_registry, traces, tmp_path, journal,
        confirm=lambda gate: pytest.fail("nothing to change, so nothing to ask"),
    )  # fmt: skip
    assert outcome.status == "nothing_to_do"
    assert parent_row(traces, outcome)["outcome"] == "nothing_to_do"


def test_an_action_never_runs_without_the_journal(action_registry, traces, tmp_path, messy):
    with pytest.raises(ValueError, match="undo journal"):
        act(f"sort this folder by extension {messy}", action_registry, traces, tmp_path, None)


# ------------------------------------------------------------------ vesper undo
def undo_with(journal, traces, operations, *, answer):
    from vesper.core.orchestrator import run_undo

    writer, _ = traces
    return run_undo(
        operations, journal=journal, writer=writer, text="vesper undo", confirm=lambda plan: answer
    )


def seed_operation(traces, journal, home):
    """A request that made two changes, with its own trace row."""
    from vesper.memory.traces import TraceRecord

    writer, _ = traces
    request = TraceRecord(entry_point="cli", raw_text="organise it")
    writer.submit(request)
    (home / "a.pdf").write_bytes(b"a")
    journal.make_dir(request.id, home / "PDF")
    journal.move(request.id, home / "a.pdf", home / "PDF" / "a.pdf")
    return request.id


def test_undo_reverses_the_operation_and_marks_its_trace_undone(traces, journal, tmp_path):
    operation = seed_operation(traces, journal, tmp_path)
    outcome = undo_with(journal, traces, [operation], answer=True)
    assert outcome.status == "undone" and not outcome.left
    assert (tmp_path / "a.pdf").exists() and not (tmp_path / "PDF").exists()

    writer, store = traces
    writer.flush()
    assert store.get(operation)["undone"] == 1  # the autonomy dial reads this
    row = store.get(outcome.trace_id)
    assert row["executed"] == "vesper.undo"
    assert row["params_json"] == {
        "operations": [operation], "changes": 2, "reversed": 2, "outcome": "undone",
    }  # fmt: skip


def test_undo_that_is_not_confirmed_changes_nothing(traces, journal, tmp_path):
    operation = seed_operation(traces, journal, tmp_path)
    outcome = undo_with(journal, traces, [operation], answer=False)
    assert outcome.status == "declined"
    assert (tmp_path / "PDF" / "a.pdf").exists()
    assert journal.undoable() == [operation]


def test_a_partial_undo_is_recorded_as_an_error_with_counts(traces, journal, tmp_path):
    operation = seed_operation(traces, journal, tmp_path)
    (tmp_path / "a.pdf").write_bytes(b"a new file with the old name")
    outcome = undo_with(journal, traces, [operation], answer=True)
    assert outcome.status == "partial" and len(outcome.left) == 2  # the move, then the folder
    writer, store = traces
    writer.flush()
    assert store.get(outcome.trace_id)["error"] == "2 of 2 changes could not be undone"


def test_undo_with_nothing_to_undo_says_so(traces, journal):
    assert undo_with(journal, traces, [], answer=True).status == "nothing"


def test_a_credential_in_a_pasted_error_never_reaches_the_trace_store(
    registry, traces, work, tmp_path
):
    """Tracebacks carry environment dumps; the store must hold the mask, not the secret."""
    secret = "hunter2-not-a-real-password"  # noqa: S105  a fake, to prove it is masked
    outcome = ask(
        f"ModuleNotFoundError: No module named 'x' (ADMIN_PASSWORD={secret})",
        registry=registry,
        traces=traces,
        work=work,
        tmp_path=tmp_path,
    )
    stored = str(parent_row(traces, outcome)["raw_text"])
    assert secret not in stored
    assert "REDACTED" in stored


# ------------------------------------------------------------------ what it refuses to do
def test_a_missing_parameter_stops_before_execution(registry, traces, work, tmp_path):
    outcome = ask(
        "convert nowhere.pdf to word",
        registry=registry,
        traces=traces,
        work=work,
        tmp_path=tmp_path,
    )
    assert outcome.resolution.capability.id == "doc.convert"  # by trigger, not embedding
    assert outcome.status == "needs_input"
    assert outcome.execution is None
    assert outcome.extraction.missing == ("source_path",)
    parent = parent_row(traces, outcome)
    assert parent["executed"] is None  # nothing ran, and the trace says so
    assert parent["outcome"] == "needs_input" and parent["error"] is None  # a question
    assert "missing parameter" in parent["outcome_reason"]


def test_a_dry_run_decides_and_stops(registry, traces, work, tmp_path):
    outcome = ask(
        "ModuleNotFoundError: No module named 'pandas'",
        registry=registry,
        traces=traces,
        work=work,
        tmp_path=tmp_path,
        dry_run=True,
    )
    assert outcome.status == "dry_run" and outcome.execution is None
    assert outcome.extraction.complete  # it knew what to do; it just did not do it
    parent = parent_row(traces, outcome)
    assert parent["executed"] is None and parent["error"] is None
    assert parent["outcome"] == "dry_run"


def test_a_request_nothing_handles_is_refused(registry, traces, work, tmp_path):
    outcome = ask(
        "what is the capital of France",
        registry=registry,
        traces=traces,
        work=work,
        tmp_path=tmp_path,
    )
    assert outcome.status == "no_capability"
    assert outcome.execution is None and outcome.extraction is None
    parent = parent_row(traces, outcome)
    assert parent["executed"] is None and parent["error"] is None  # not a failure
    assert parent["outcome"] == "no_capability" and parent["outcome_reason"]


# ------------------------------------------------------------------ the CLI around it
def test_the_bare_form_is_not_mistaken_for_a_command():
    from vesper.cli.main import _is_bare_request, build_parser

    parser = build_parser()
    assert _is_bare_request(parser, ["convert report.pdf to word"])
    assert _is_bare_request(parser, ["--dry-run", "convert report.pdf to word"])
    assert not _is_bare_request(parser, ["eval"])
    assert not _is_bare_request(parser, ["capabilities", "check"])
    assert not _is_bare_request(parser, ["--help"])
    assert not _is_bare_request(parser, [])


def test_an_empty_request_explains_itself(capsys):
    from vesper.cli.request import build_request_parser, cmd_request

    code = cmd_request(build_request_parser().parse_args([]))
    assert code == 2
    assert "nothing to do" in capsys.readouterr().err


# ------------------------------------------------------------------ disambiguation
class FakeTerminal:
    """A stdin that claims to be a terminal, so the picker will ask."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.written = []

    def isatty(self):
        return True

    def readline(self):
        return self.answers.pop(0) if self.answers else ""

    def write(self, text):
        self.written.append(text)

    def flush(self):
        pass

    @property
    def shown(self):
        return "".join(self.written)


def shortlist():
    from vesper.capabilities.registry import Registry
    from vesper.core.resolver import Match

    registry = Registry.load()
    return [
        Match(
            spec=registry.get("pdf.extract_text"),
            score=0.78,
            positive=0.78,
            anti=0.0,
            matched_text="extract the text from this pdf",
        ),
        Match(
            spec=registry.get("doc.convert"),
            score=0.76,
            positive=0.76,
            anti=0.0,
            matched_text="convert this pdf to word",
        ),
    ]


def test_the_person_picks_between_close_candidates():
    from vesper.cli.request import AskThePerson

    terminal = FakeTerminal("2\n")
    chosen = AskThePerson(terminal, terminal).choose("get the text out", shortlist())
    assert chosen.spec.id == "doc.convert"
    assert "1. pdf.extract_text" in terminal.shown and "2. doc.convert" in terminal.shown


def test_pressing_enter_declines_to_choose():
    from vesper.cli.request import AskThePerson

    terminal = FakeTerminal("\n")
    assert AskThePerson(terminal, terminal).choose("x", shortlist()) is None


def test_a_bad_answer_is_asked_again_then_given_up_on():
    from vesper.cli.request import AskThePerson

    terminal = FakeTerminal("9\n", "no\n", "1\n")
    chosen = AskThePerson(terminal, terminal).choose("x", shortlist())
    assert chosen.spec.id == "pdf.extract_text"
    assert terminal.shown.count("not one of 1-2") == 2


def test_with_no_terminal_it_declines_rather_than_guessing():
    """A pipe, a script or a hook must get a question back, never a silent choice."""
    import io

    from vesper.cli.request import AskThePerson

    picker = AskThePerson(io.StringIO("1\n"), io.StringIO())
    assert not picker.interactive
    assert picker.choose("x", shortlist()) is None


def test_a_chosen_capability_is_recorded_as_clarified(registry, traces, work, tmp_path):
    """The trace must say the person picked, not that the embedding was confident."""
    from vesper.cli.request import AskThePerson

    writer, store = traces
    terminal = FakeTerminal("1\n")
    outcome = run_request(
        "ModuleNotFoundError: No module named 'pandas'",
        registry=registry,
        embedder=RealisticEmbedder(),
        executor=Executor(runs_root=tmp_path / "runs"),
        writer=writer,
        store=store,
        gate=EgressGate(Redactor()),
        cwd=work,
        disambiguator=AskThePerson(terminal, terminal),
    )
    # This one resolves by trigger, so the picker is never consulted.
    assert outcome.resolution.path.value == "trigger"
    assert terminal.written == []


def test_the_routing_vector_is_stored_with_the_trace(registry, traces, work, tmp_path):
    """Live traces are searchable at once: the resolver's vector is reused, not recomputed."""
    writer, store = traces
    outcome = ask(
        "ModuleNotFoundError: No module named 'pandas'",
        registry=registry,
        traces=traces,
        work=work,
        tmp_path=tmp_path,
    )
    writer.flush()
    assert store.embed_pending(RealisticEmbedder()) == 0  # nothing left to backfill
    assert writer.stats()["embedded"] >= 1
    assert outcome.trace_id


# ------------------------------------------------------------------ how a result reads
def test_a_diagnosis_is_printed_as_prose_facts_and_commands(capsys):
    """Spec-driven: `display:` says how each output field reads, per capability."""
    import argparse

    from vesper.capabilities.registry import Registry
    from vesper.cli.request import _print_success

    spec = Registry.load().get("env.diagnose_error")

    class FakeExecution:
        result = {
            "signature": "module_not_found",
            "summary": "pandas is not installed in the interpreter this project uses.",
            "facts": [{"kind": "package_missing", "statement": "pandas is not installed"}],
            "fix_commands": ["python.exe -m pip install pandas"],
            "interpreter": "python.exe",
        }

    class FakeOutcome:
        execution = FakeExecution()
        deliveries = ()

    _print_success(FakeOutcome(), spec, argparse.Namespace(out=None))
    printed = capsys.readouterr().out
    assert "pandas is not installed in the interpreter" in printed
    assert "What is true on this machine:\n    - pandas is not installed" in printed
    assert "nothing here has been run" in printed  # it diagnoses; it never fixes
    assert "python.exe -m pip install pandas" in printed
    assert "'kind'" not in printed  # not a dict dump


def test_a_display_hint_must_be_one_the_renderer_knows():
    """A typo would silently fall back to a dict dump, so the spec loader refuses it."""
    from vesper.capabilities.spec import CapabilitySpec, SpecError

    document = {
        "id": "x.y",
        "version": "1.0.0",
        "class": "TOOL",
        "intent": {"description": "d", "examples": ["e"]},
        "input_schema": {"type": "object", "properties": {"a": {"type": "string"}}},
        "output_schema": {"type": "object", "properties": {"b": {"type": "string",
                                                                 "display": "nonsense"}}},
        "verifier": ["output_matches_schema"],
        "side_effects": "NONE",
        "reversible": True,
        "confirmation": "AUTO",
        "handler": {"entrypoint": "vesper.memory.schema:migrate"},
    }  # fmt: skip
    with pytest.raises(SpecError) as raised:
        CapabilitySpec.from_mapping(document, source="x.yaml")
    assert any("display 'nonsense' is not a known form" in p for p in raised.value.problems)


# ------------------------------------------------------------------ what leaves the machine
def test_a_dry_run_says_exactly_what_would_leave_and_where(registry, traces, work, tmp_path):
    outcome = ask(
        "fetch https://example.com/guide and give me the clean text",
        registry=registry, traces=traces, work=work, tmp_path=tmp_path, dry_run=True,
    )  # fmt: skip
    assert outcome.status == "dry_run"
    assert outcome.gate.sends == (
        "the address https://example.com/guide (and any address it redirects to) to example.com",
    )
    detail = parent_row(traces, outcome)["sensitivity_detail"]
    assert detail["sends_to"] == ["example.com"] and detail["level"] == "NORMAL"


def test_an_address_hiding_personal_data_is_blocked_before_the_sandbox(
    registry, traces, work, tmp_path
):
    outcome = ask(
        "fetch https://example.com/?to=someone%40example.org",
        registry=registry, traces=traces, work=work, tmp_path=tmp_path,
    )  # fmt: skip
    assert outcome.status == "blocked" and outcome.execution is None
    assert "email" in outcome.reason and "not sent to example.com (accepts NORMAL" in outcome.reason
    row = parent_row(traces, outcome)
    assert row["outcome"] == "blocked" and row["sensitivity_detail"]["egress_blocked"] is True
    assert not (tmp_path / "runs").exists()  # nothing ran


def test_a_personal_matter_never_reaches_a_networked_capability(registry, traces, work, tmp_path):
    outcome = ask(
        "fetch https://example.com/guide, my doctor changed my medication",
        registry=registry, traces=traces, work=work, tmp_path=tmp_path,
    )  # fmt: skip
    assert outcome.status == "unavailable"
    detail = parent_row(traces, outcome)["sensitivity_detail"]
    assert detail["level"] == "HIGH" and detail["kinds"] == ["personal:health"]
    assert "personal_rules_version" in detail


def test_a_result_with_no_address_prints_no_address_line(capsys):
    """Found 2026-11-15: knowledge.search's passages have no address, and each printed "None"."""
    from vesper.cli.request import _print_displayed

    _print_displayed("results", [{"title": "Dropout", "detail": "keeps the expectation"},
                                 {"title": "Paper", "url": "https://arxiv.org/abs/1"}])  # fmt: skip
    printed = capsys.readouterr().out
    assert "None" not in printed
    assert (
        "   1. Dropout\n      keeps the expectation\n   2. Paper\n      https://arxiv.org/abs/1"
        in (printed)
    )
