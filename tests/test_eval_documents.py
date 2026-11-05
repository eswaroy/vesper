"""W09's visible acceptance (vesper eval --documents), its checks, and a mutation check through
the full request path: a handler that computes a wrong number is stopped by its own verifier
(the request fails, nothing is reported done); one that drops a contradiction or a table's
total passes vesper's checks (they confirm what was found, not what was missed) and is caught by
the case's hand-worked expectations. The checks' limit is said, not hidden."""

from pathlib import Path

import openpyxl
import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.tools import doccheck, sheets
from vesper.eval import documents as harness
from vesper.verify.checks import numbers as checks


def test_every_acceptance_case_passes_with_every_source_intact():
    report = harness.score(RealisticEmbedder())
    failed = [c for c in report["cases"] if not c["passed"]]
    assert failed == []
    assert report["total"] == 18
    assert report["sources_changed"] == report["untraced"] == 0
    assert report["generative_calls"] == 0 and report["cost_usd"] == 0.0


@pytest.fixture
def run_folder(tmp_path, monkeypatch):
    folder = tmp_path / "run"
    folder.mkdir()
    monkeypatch.chdir(folder)
    return folder


def _xlsx(path: Path, rows: list) -> Path:
    book = openpyxl.Workbook()
    for row in rows:
        book.active.append(row)
    book.save(path)
    return path


def test_the_analysis_check_recomputes_and_catches_a_wrong_number(tmp_path, run_folder):
    path = _xlsx(tmp_path / "s.xlsx", [["G", "V"], ["a", 1.5], ["b", 2], ["a", 3]])
    result = sheets.analyze(str(path), "sum", "v", "g")
    assert checks.analysis_holds(result, {"column": "v", "by": "g"}, None).passed
    tampered = dict(
        result, results=[result["results"][0], ["a", "", "4.6", 2], result["results"][2]]
    )
    assert not checks.analysis_holds(tampered, {"column": "v", "by": "g"}, None).passed
    uncounted = dict(result, excluded_count=1)  # a row neither used nor left out
    assert not checks.analysis_holds(uncounted, {"column": "v", "by": "g"}, None).passed


def test_the_reconciliation_check_rekeys_both_tables(tmp_path, run_folder):
    a = _xlsx(tmp_path / "a.xlsx", [["Id", "V"], ["x", 1], ["y", 2]])
    b = _xlsx(tmp_path / "b.xlsx", [["Id", "V"], ["x", 1], ["z", 3]])
    result = sheets.reconcile(str(a), str(b), key="id")
    assert checks.reconciliation_holds(result, {}, None).passed
    assert not checks.reconciliation_holds(dict(result, matched=2), {}, None).passed
    assert not checks.reconciliation_holds(dict(result, only_right_count=0), {}, None).passed


def test_the_comparison_check_needs_real_sections_and_figures(tmp_path):
    first, second = tmp_path / "a.md", tmp_path / "b.md"
    first.write_text("# Costs\nCost was 40.\n", encoding="utf-8")
    second.write_text("# Costs\nCost was 55.\n", encoding="utf-8")
    result = doccheck.compare(str(first), str(second))
    assert result["contradictions"] and checks.comparison_holds(result, {}, None).passed
    invented = dict(result, findings=result["findings"] + [["changed", "§ Nowhere", ""]])
    assert not checks.comparison_holds(invented, {}, None).passed
    wrong = dict(result, contradictions=[["cost", "41", "§ Costs", "55", "§ Costs"]])
    assert not checks.comparison_holds(wrong, {}, None).passed


def test_the_report_check_refuses_a_complete_claim_with_things_unchecked(tmp_path):
    report = tmp_path / "r.md"
    report.write_text("# A\nHeadcount: 42.\n", encoding="utf-8")
    result = doccheck.check_report(str(report))
    assert checks.report_check_holds(result, {}, None).passed
    assert not checks.report_check_holds(dict(result, complete=True), {}, None).passed


def test_a_source_changed_after_it_was_read_fails_every_check(tmp_path, run_folder):
    path = _xlsx(tmp_path / "s.xlsx", [["V"], [1], [2]])
    result = sheets.analyze(str(path), "sum", "v")
    _xlsx(path, [["V"], [1], [9]])
    verdict = checks.analysis_holds(result, {"column": "v"}, None)
    assert not verdict.passed and "changed" in verdict.reason


@pytest.mark.parametrize(
    ("case", "owner", "name", "broken"),
    [
        # a sum one too high: the check's own recomputation disagrees
        (
            "analyze-sum-by-group",
            sheets,
            "_aggregate",
            lambda real: lambda op, values: (real(op, values) or 0) + 1,
        ),
        # a contradiction dropped: the case's own expected figures are no longer found
        (
            "compare-contradiction-and-missing",
            doccheck,
            "_contradictions",
            lambda real: lambda a, b: [],
        ),
        # every table total accepted: the mismatched total is no longer reported
        (
            "report-mismatched-totals",
            doccheck,
            "_check_table",
            lambda real: lambda grid, where, stated: [],
        ),
    ],
)
def test_a_broken_handler_never_passes_its_case(case, owner, name, broken, monkeypatch, tmp_path):
    import os

    from vesper.capabilities.registry import Registry
    from vesper.core import executor

    def in_this_process(self, spec, params, directory, should_stop):  # so the broken one runs
        here = Path.cwd()
        os.chdir(directory)
        try:
            return executor._run_in_process(spec, params, spec.handler.timeout_s)
        finally:
            os.chdir(here)

    embedder = RealisticEmbedder()
    registry = Registry.load(embedder=embedder)
    monkeypatch.setattr(executor.Executor, "_run_sandboxed", in_this_process)
    assert harness._run(case, embedder, registry, tmp_path / "intact")["passed"]
    monkeypatch.setattr(owner, name, broken(getattr(owner, name)))
    statuses = []
    real_ask = harness._World.ask
    monkeypatch.setattr(
        harness._World,
        "ask",
        lambda self, words: statuses.append(real_ask(self, words)) or statuses[-1],
    )
    assert not harness._run(case, embedder, registry, tmp_path / "broken")["passed"]
    if case == "analyze-sum-by-group":  # the verifier itself stopped it
        assert [o.status for o in statuses] == ["failed"]
