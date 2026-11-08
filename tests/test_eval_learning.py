"""W16's visible acceptance (vesper eval --learning), and that its cases catch what they claim
to: a progress rule that claims mastery over a recent wrong answer, and an explanation prompt
that carries the owner's history, each fail their case through the full request path."""

import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.eval import learning as harness


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


def test_every_acceptance_case_passes_and_the_report_is_content_free(registry):
    report = harness.score(RealisticEmbedder(), registry=registry)
    failed = [c["id"] for c in report["cases"] if not c["passed"]]
    assert failed == []
    assert report["total"] == 22 and report["untraced"] == 0
    rubric = report["rubric"]
    assert rubric["fixture_version"] == 3 and rubric["total"] == 54
    assert [seen["fixture_version"] for seen in report["rubric_seen"]] == [1, 2]
    text = repr(report)
    assert harness.MARKER not in text and "Softmax turns" not in text


def test_a_rule_that_claims_mastery_over_a_wrong_answer_fails_its_case(registry, tmp_path,
                                                                     monkeypatch):  # fmt: skip
    from vesper.core import progress

    def always_shown(attempts):
        return progress.State("demonstrated", [a.id for a in attempts], "broken on purpose")

    monkeypatch.setattr(progress, "skill_state", always_shown)
    row = harness._run("a-recent-wrong-answer-is-mixed", RealisticEmbedder(), registry,  # noqa: SLF001 - the case runner itself
                       tmp_path / "case")  # fmt: skip
    assert row["passed"] is False


def test_a_prompt_that_carries_the_owners_answers_fails_its_case(registry, tmp_path, monkeypatch):
    from vesper.capabilities.models import explain

    real = explain.ExplainConcept.messages

    def leaky(self, params):
        found = real(self, params)
        found[-1]["content"] += f"\n(attempt 1 was incorrect: {harness.MARKER})"
        return found

    monkeypatch.setattr(explain.ExplainConcept, "messages", leaky)
    row = harness._run("answers-never-reach-the-model", RealisticEmbedder(), registry,  # noqa: SLF001 - the case runner itself
                       tmp_path / "case")  # fmt: skip
    assert row["passed"] is False


def test_the_rubric_report_counts_false_credit_apart(tmp_path):
    slice_file = tmp_path / "r.yaml"
    slice_file.write_text(
        "version: 9\nanswers:\n"
        "  - {concept: dropout, label: incorrect, answer: \"Dropout randomly drops units of "
        "the network during training. It stops units from relying on each other, so the "
        "network overfits less.\"}\n",
        encoding="utf-8")  # fmt: skip
    report = harness.rubric_report(slice_file)
    assert report["false_credit"] == 1 and report["agree"] == 0
