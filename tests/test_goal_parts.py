"""W04: a request said in parts is done only when what ran does every part.

Found live (2026-10-31): six of eight two-part requests were dispatched to the capability of
their first part ("extract the text from report.pdf and then compare it with notes.txt" ran
pdf.extract_text alone) and judged completed. Each part is attributed by rule to what ran: its
trigger fires on the part, or it is the part's own nearest capability at the resolver's floor.
"""

import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


def parts(registry, words, capability):
    from vesper.core.goalwords import parts_not_done

    return parts_not_done(words, registry.get(capability), registry)


def test_a_part_the_capability_does_not_do_is_named_in_the_person_s_words(registry):
    words = "extract the text from report.pdf and then compare it with notes.txt"
    found = parts(registry, words, "pdf.extract_text")
    assert [(ask.kind, ask.label) for ask in found] == [("part2", '"compare it with notes.txt"')]


def test_a_request_in_one_part_has_no_other_parts(registry):
    assert parts(registry, "extract the text from report.pdf", "pdf.extract_text") == ()


def test_unattributable_parts_never_claim_the_whole_request_completed(registry):
    found = parts(registry, "make it nicer and then make it shorter", "pdf.extract_text")
    assert [ask.kind for ask in found] == ["coverage"]


def test_a_meaning_dispatch_cannot_certify_both_requested_operations(registry):
    from types import SimpleNamespace

    from vesper.core import goals
    from vesper.verify.contract import CheckOutcome

    spec = registry.get("data.convert")
    passed = SimpleNamespace(outcome=CheckOutcome.PASSED, diagnosis=lambda: "checks passed")
    run = SimpleNamespace(capability_id=spec.id, capability_version=spec.version, succeeded=True,
                          result={}, verification=passed, params={})  # fmt: skip
    verdict = goals.of_request(
        spec,
        run,
        trace_id="t",
        registry=registry,
        text="inspect costs.csv and then convert it to jsonl",
    )
    assert str(verdict.status) == "partial"
    assert verdict.not_done


def test_the_verdict_says_partly_done_and_names_the_part(registry, tmp_path):
    from types import SimpleNamespace

    from vesper.core import goals
    from vesper.verify.contract import CheckOutcome

    spec = registry.get("pdf.extract_text")
    passed = SimpleNamespace(outcome=CheckOutcome.PASSED, diagnosis=lambda: "checks passed")
    run = SimpleNamespace(capability_id=spec.id, capability_version=spec.version, succeeded=True,
                          result={}, verification=passed, params={})  # fmt: skip
    words = "extract the text from report.pdf and then compare it with notes.txt"
    verdict = goals.of_request(spec, run, trace_id="t", text=words, registry=registry)
    assert str(verdict.status) == "partial"
    assert verdict.not_done == ('"compare it with notes.txt"',)
    alone = goals.of_request(spec, run, trace_id="t", text="extract the text from report.pdf",
                             registry=registry)  # fmt: skip
    assert str(alone.status) == "completed"


def test_a_plan_the_owner_approved_step_by_step_is_not_called_partial(registry, tmp_path):
    """A plan's steps were read from the whole request and shown at the gate, one by one; its
    parts cannot be told apart by trigger (text.diff_and_merge's needs two files named)."""
    from vesper.core.goalwords import parts_not_done
    from vesper.core.planner import build

    pdf = tmp_path / "report.pdf"
    notes = tmp_path / "notes.txt"
    pdf.write_bytes(b"%PDF-1.4")
    notes.write_text("notes", encoding="utf-8")
    words = "extract the text from report.pdf and then compare it with notes.txt"
    answer = (
        '{"steps": [{"id": "s1", "capability": "pdf.extract_text", "params": {"source_path": '
        '"$path_1"}}, {"id": "s2", "capability": "text.diff_and_merge", "params": {"left_path": '
        '"$s1.artifact", "right_path": "$path_2"}}]}'
    )
    offered = (registry.get("pdf.extract_text"), registry.get("text.diff_and_merge"))
    planned = build(answer, text=words, offered=offered, paths=(pdf, notes), registry=registry)
    assert parts_not_done(words, planned.spec, registry) == ()
