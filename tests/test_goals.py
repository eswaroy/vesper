"""W01 on the request path: the goal of a dispatched request, judged after it ran.

``core/goals.py`` turns what ran (an ``Execution`` or a ``CompositeRun``) into the evidence the
goal engine weighs: the run's own checks, and every file it made or copied out, re-read at the
end. The verdict lands in ``decision_detail.goal`` and on ``RequestOutcome.goal``.
"""

import contextlib
import dataclasses
import io
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from test_request_path import RealisticEmbedder
from test_tool_doc_convert import needs_office
from vesper.api.present import present
from vesper.capabilities.registry import Registry
from vesper.capabilities.spec import CapabilityClass
from vesper.cli.request import _report
from vesper.core import goals
from vesper.core.composite import CompositeRun, CompositeStatus, StepRun
from vesper.core.executor import Attempt, Execution, ExecutionStatus, Executor
from vesper.core.orchestrator import run_request
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate
from vesper.verify.contract import CheckOutcome
from vesper.verify.dispatch import CheckRun, Verification
from vesper.verify.goal import (
    Evidence,
    GoalContract,
    GoalStatus,
    Origin,
    Requirement,
    assess,
)

FIXTURES = Path(__file__).parent / "fixtures"

NOW = 1_800_000_000.0
SPEC = SimpleNamespace(
    id="doc.convert", version="1.1.0", capability_class=CapabilityClass.TOOL,
    output_schema={"properties": {"artifact": {"type": "file"}, "pages": {"type": "integer"}}},
)  # fmt: skip


def checked(outcome: CheckOutcome, reason: str = "the docx opens") -> Verification:
    run = CheckRun("docx_opens", outcome, reason, 1.0 if outcome is CheckOutcome.PASSED else 0.0,
                   False, 0.1)  # fmt: skip
    return Verification("doc.convert", outcome, run.score, (run,), 0.1)


def ran(status: ExecutionStatus, verification=None, value=None) -> Execution:
    attempt = Attempt(1, status, 5.0, None, value=value, verification=verification)
    return Execution("doc.convert", "1.1.0", status, {}, "r1", None, (attempt,), "said")


def made(tmp_path: Path) -> Path:
    path = tmp_path / "report.docx"
    path.write_bytes(b"a converted report")
    return path


def test_a_verified_run_completes_its_goal(tmp_path):
    output = made(tmp_path)
    execution = ran(ExecutionStatus.SUCCEEDED, checked(CheckOutcome.PASSED),
                    {"artifact": str(output), "pages": 3})  # fmt: skip
    verdict = goals.of_request(SPEC, execution, trace_id="t1", now=NOW)
    assert verdict.status is GoalStatus.COMPLETED
    assert verdict.as_trace_detail()["requirements"] == [
        {"id": "capability:doc.convert", "kind": "deliverable", "state": "met",
         "origins": ["check", "artifact"]},
    ]  # fmt: skip


def test_a_failed_check_contradicts_the_goal():
    execution = ran(ExecutionStatus.VERIFICATION_FAILED,
                    checked(CheckOutcome.FAILED, "the docx has 0 pages"))  # fmt: skip
    verdict = goals.of_request(SPEC, execution, trace_id="t1", now=NOW)
    assert verdict.status is GoalStatus.CONTRADICTED


def test_a_check_that_broke_leaves_the_goal_unverifiable():
    execution = ran(ExecutionStatus.UNVERIFIED, checked(CheckOutcome.BROKEN, "KeyError: pages"))
    verdict = goals.of_request(SPEC, execution, trace_id="t1", now=NOW)
    assert verdict.status is GoalStatus.UNVERIFIABLE


def test_a_run_that_never_reached_an_output_is_not_done():
    execution = ran(ExecutionStatus.PRECONDITION_FAILED)
    assert goals.of_request(SPEC, execution, trace_id="t1", now=NOW).status is (GoalStatus.NOT_DONE)


def test_an_output_gone_by_the_end_contradicts_the_goal(tmp_path):
    output = made(tmp_path)
    execution = ran(ExecutionStatus.SUCCEEDED, checked(CheckOutcome.PASSED),
                    {"artifact": str(output)})  # fmt: skip
    claim = goals.evidence_of(SPEC, execution, trace_id="t1", now=NOW)
    output.unlink()
    verdict = goals.judge(SPEC, claim, now=NOW)
    assert verdict.status is GoalStatus.CONTRADICTED


def test_a_copy_delivered_to_the_persons_folder_is_reread(tmp_path):
    output = made(tmp_path)
    copy = tmp_path / "Documents" / "report.docx"
    copy.parent.mkdir()
    copy.write_bytes(output.read_bytes())
    delivery = SimpleNamespace(source=output, destination=copy)
    execution = ran(ExecutionStatus.SUCCEEDED, checked(CheckOutcome.PASSED),
                    {"artifact": str(output)})  # fmt: skip
    claim = goals.evidence_of(SPEC, execution, trace_id="t1", now=NOW, deliveries=(delivery,))
    copy.unlink()
    assert goals.judge(SPEC, claim, now=NOW).status is GoalStatus.CONTRADICTED


COMPOSITE = SimpleNamespace(
    id="notes.compose", version="1.0.0", capability_class=CapabilityClass.COMPOSITE,
    output_schema={"properties": {"artifact": {"type": "file"}}},
)  # fmt: skip


def step(status: ExecutionStatus, verification=None) -> StepRun:
    return StepRun("s", "paper.fetch", False, ran(status, verification))


def composite(status: CompositeStatus, *steps: StepRun, result=None) -> CompositeRun:
    return CompositeRun("notes.compose", "1.0.0", "task", status, "said", steps, result)


def test_a_composite_completes_only_when_every_step_was_verified(tmp_path):
    output = made(tmp_path)
    run = composite(
        CompositeStatus.SUCCEEDED,
        step(ExecutionStatus.SUCCEEDED, checked(CheckOutcome.PASSED)),
        StepRun("t", "model.teach_paper", True),  # reused: verified in an earlier run
        result={"artifact": str(output)},
    )
    assert goals.of_request(COMPOSITE, run, trace_id="t1", now=NOW).status is (GoalStatus.COMPLETED)


def test_a_composite_that_stopped_before_its_failing_step_was_checked_is_not_done():
    """Earlier steps passed; the one that failed never reached a check. Not "met"."""
    run = composite(
        CompositeStatus.FAILED,
        step(ExecutionStatus.SUCCEEDED, checked(CheckOutcome.PASSED)),
        step(ExecutionStatus.TIMED_OUT),
    )
    assert goals.of_request(COMPOSITE, run, trace_id="t1", now=NOW).status is (GoalStatus.NOT_DONE)


def test_a_composite_whose_step_failed_its_check_is_contradicted():
    run = composite(
        CompositeStatus.FAILED,
        step(ExecutionStatus.SUCCEEDED, checked(CheckOutcome.PASSED)),
        step(ExecutionStatus.VERIFICATION_FAILED, checked(CheckOutcome.FAILED, "no citations")),
    )
    assert goals.of_request(COMPOSITE, run, trace_id="t1", now=NOW).status is (
        GoalStatus.CONTRADICTED
    )


def test_a_declined_composite_is_not_done():
    run = composite(
        CompositeStatus.DECLINED, step(ExecutionStatus.SUCCEEDED, checked(CheckOutcome.PASSED))
    )
    assert goals.of_request(COMPOSITE, run, trace_id="t1", now=NOW).status is (GoalStatus.NOT_DONE)


SEARCH = SimpleNamespace(
    id="arxiv.search", version="1.4.0", capability_class=CapabilityClass.TOOL,
    output_schema={"properties": {}}, steps=(),
    intent=SimpleNamespace(examples=("search arxiv for speculative decoding",), triggers=()),
)  # fmt: skip
ASKED = "summarize the recent research on speculative decoding and suggest one experiment"


def test_what_the_words_ask_beyond_a_search_is_not_done():
    found = ran(ExecutionStatus.SUCCEEDED, checked(CheckOutcome.PASSED), {"count": 3})
    verdict = goals.of_request(SEARCH, found, trace_id="t1", now=NOW, text=ASKED,
                               registry=SimpleNamespace(by_id={}))  # fmt: skip
    assert verdict.status is GoalStatus.PARTIAL
    assert verdict.done == ("arxiv.search",)
    assert verdict.not_done == ("the summary you asked for", "the suggestion you asked for")
    assert [r["id"] for r in verdict.as_trace_detail()["requirements"]] == [
        "capability:arxiv.search", "ask:summary", "ask:suggestion"]  # fmt: skip


def test_a_capability_that_writes_is_not_asked_for_more():
    teach = SimpleNamespace(id="model.teach_paper", capability_class=CapabilityClass.MODEL)
    composite_with_a_model = SimpleNamespace(
        capability_class=CapabilityClass.COMPOSITE,
        steps=(SimpleNamespace(capability="paper.fetch"),
               SimpleNamespace(capability="model.teach_paper")),
    )  # fmt: skip
    registry = SimpleNamespace(by_id={"model.teach_paper": teach, "paper.fetch": SEARCH})
    assert goals.writes(teach, registry) and goals.writes(composite_with_a_model, registry)
    assert not goals.writes(SEARCH, registry)
    only_fetches = SimpleNamespace(capability_class=CapabilityClass.COMPOSITE,
                                   steps=(SimpleNamespace(capability="paper.fetch"),))  # fmt: skip
    assert not goals.writes(only_fetches, registry)


def test_the_words_for_each_verdict():
    assert goals.headline(GoalStatus.COMPLETED, "Convert a document") == (
        "Done: convert a document"
    )
    assert goals.headline(GoalStatus.PARTIAL, "Search arXiv") == "Partly done: search arXiv"
    assert goals.footer_note(GoalStatus.COMPLETED) == ""
    assert goals.footer_note(GoalStatus.PARTIAL) == " | partly done"


# ------------------------------------------------------------------ on the request path
@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def asked(registry, tmp_path, monkeypatch):
    """A real request through run_request, and its stored row."""
    shutil.copy(FIXTURES / "three_page.pdf", tmp_path / "report.pdf")
    monkeypatch.chdir(tmp_path)
    with (
        TraceWriter(tmp_path / "traces.sqlite", redactor=Redactor()) as writer,
        TraceStore(writer.db_path) as store,
    ):

        def ask(text):
            outcome = run_request(
                text, registry=registry, embedder=RealisticEmbedder(),
                executor=Executor(runs_root=tmp_path / "runs"), writer=writer, store=store,
                gate=EgressGate(Redactor()), cwd=tmp_path, confirm=lambda gate: True,
            )  # fmt: skip
            writer.flush()
            return outcome, store.get(outcome.trace_id)

        yield ask


@needs_office
def test_an_executed_request_records_its_goal_on_the_row_and_the_outcome(asked):
    outcome, row = asked("convert report.pdf to word")
    assert outcome.status == "executed"
    assert outcome.goal.status is GoalStatus.COMPLETED
    assert row["decision_detail"]["goal"]["status"] == "completed"
    assert row["decision_detail"]["goal"]["requirements"][0]["origins"] == ["check", "artifact"]
    assert "13_goal" in row["latency_by_stage"]  # instrumented: its cost is on every row


def test_a_request_that_ran_nothing_records_no_goal(asked):
    outcome, row = asked("book a table at an italian restaurant")
    assert outcome.goal is None
    assert "goal" not in (row["decision_detail"] or {})


def _partly(outcome):
    papers = goals.requirement_of(outcome.resolution.capability)
    summary = Requirement("ask:summary", "the summary you asked for")
    found = Evidence(papers.id, Origin.CHECK, True, "1 check passed", "t", "x@1", 1.0)
    return dataclasses.replace(
        outcome, goal=assess(GoalContract((papers, summary)), [found], now=1.0)
    )


def _terminal(outcome, monkeypatch):
    out, err = io.StringIO(), io.StringIO()
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: True))
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        _report(outcome, SimpleNamespace(dry_run=False, out=None, yes=False, text=[]))
    return out.getvalue() + err.getvalue()


@needs_office
def test_a_partial_goal_reads_as_partial_at_the_terminal_and_on_the_page(asked, monkeypatch):
    outcome, _ = asked("convert report.pdf to word")
    partly = _partly(outcome)
    printed = _terminal(partly, monkeypatch)
    assert "Partly done: convert" in printed and "Done: convert" not in printed
    assert "Not done: the summary you asked for." in printed
    assert "| verified | partly done |" in printed
    view = present(partly)
    assert view["headline"] in printed and view["headline"].startswith("Partly done:")
    assert view["detail"] == partly.goal.summary()
    assert view["footer"].endswith("verified | partly done")


@needs_office
def test_a_completed_goal_reads_exactly_as_before(asked, monkeypatch):
    outcome, _ = asked("convert report.pdf to word")
    printed = _terminal(outcome, monkeypatch)
    assert "Done: convert" in printed and "Not done" not in printed
    view = present(outcome)
    assert "detail" not in view and view["footer"].endswith("ms | verified")


def test_the_page_renders_a_done_views_detail():
    from vesper.api.server import STATIC

    script = (STATIC / "app.js").read_text(encoding="utf-8")
    done = script[script.index("\n  done: (v) =>") :].split("\n")[1]
    assert "v.detail" in done, done


# ------------------------------------------------------------------ the trials read the claim
def test_a_trial_counts_vesper_as_claiming_done_only_when_its_goal_says_so():
    from vesper.eval import trial_runner

    trial = SimpleNamespace(id="x", workflow="F2", case="routine", scope="whole")

    def row(goal):
        return {"status": "executed", "goal": goal, "asked": 0, "picks_declined": 0,
                "question": False, "ms": 1.0}  # fmt: skip

    for goal, claimed in (("completed", True), ("partial", False), (None, False)):
        ran = trial_runner.Ran([row(goal)], {"question_answered": False}, 0)
        made = trial_runner.trial_row(trial, ("question_answered",), ran)
        assert made["assessment"]["claimed_complete"] is claimed, goal


def test_the_headline_keeps_the_descriptions_own_capitals():
    """Seen on the page (2026-11-15): lowering the whole description wrote "a document file i
    name". Only the first letter is lowered, and an opening acronym keeps its capitals."""
    from vesper.core.goals import headline
    from vesper.verify.goal import GoalStatus

    said = headline(GoalStatus.COMPLETED, "Answer my question about a document file I name")
    assert said == "Done: answer my question about a document file I name"
    assert headline(GoalStatus.COMPLETED, "Open a Word document").endswith("open a Word document")
    assert headline(GoalStatus.COMPLETED, "PDF to text").endswith(": PDF to text")
