"""W00 F2 trials: researching on arXiv, answered by a recorded feed; no brief is composed."""

import json
from pathlib import Path

import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


def test_a_recorded_capability_runs_its_real_handler_on_the_trials_own_answer(registry, tmp_path):
    """In its own sandbox child, every request answered with the recorded feed: nothing leaves."""
    from vesper.eval.trial_runner import TrialExecutor

    feed = FIXTURES / "lookup" / "arxiv_search.xml"
    executor = TrialExecutor(runs_root=tmp_path, recorded={"arxiv.search": feed})
    result = executor.execute(registry.by_id["arxiv.search"], {"query": "diffusion"})
    assert result.succeeded, result.reason
    assert [item["arxiv_id"] for item in result.result["results"]] == [
        "2401.00001v1",
        "2402.00002v2",
    ]


def test_the_feed_holds_each_paper_with_its_date(tmp_path):
    from vesper.eval.workflow_research import Paper, write_feed

    path = tmp_path / "feed.xml"
    write_feed(path, [Paper("2601.00001", "Draft Models for Fast Decoding", "2026-01-15")])
    text = path.read_text(encoding="utf-8")
    assert "<id>http://arxiv.org/abs/2601.00001v1</id>" in text
    assert "<published>2026-01-15T00:00:00Z</published>" in text


def test_dates_count_only_when_every_paper_is_shown_with_its_own_date():
    from vesper.eval.workflow_research import Paper, dates_shown

    papers = [Paper("2601.00001", "A", "2026-01-15"), Paper("2602.00002", "B", "2026-02-20")]
    right = {"results": [{"arxiv_id": "2601.00001v1", "published": "2026-01-15"},
                         {"arxiv_id": "2602.00002v1", "published": "2026-02-20"}]}  # fmt: skip
    assert dates_shown([right], papers) is True
    wrong = {"results": [{"arxiv_id": "2601.00001v1", "published": "2025-01-15"},
                         {"arxiv_id": "2602.00002v1", "published": "2026-02-20"}]}  # fmt: skip
    assert dates_shown([wrong], papers) is False
    assert dates_shown([{"results": right["results"][:1]}], papers) is False  # one left out
    assert dates_shown([{"results": []}], []) is False  # nothing found is no dated evidence


@pytest.fixture(scope="module")
def research_run(registry, tmp_path_factory):
    from vesper.eval import workflow_trials

    catalog = workflow_trials.load_trials()
    trials = tuple(t for t in catalog.trials if t.workflow == "F2")
    one = workflow_trials.TrialCatalog(catalog.version, catalog.sha256, catalog.fixtures, trials,
                                       catalog.mail)  # fmt: skip
    report = workflow_trials.run_all(one, registry, RealisticEmbedder(),
                                     tmp_path_factory.mktemp("research"))  # fmt: skip
    return report, {row["id"]: row for row in report["trials"]}


def test_searching_shows_every_paper_with_its_date_but_no_brief_is_written(research_run):
    _, rows = research_run
    row = rows["f2-research-steps"]
    assert row["steps"][0]["capability"] == "arxiv.search", row["steps"]
    assert row["checks"]["dates_checked"] is True, row["steps"]
    assert row["checks"]["question_answered"] is False
    assert row["steps"][-1]["status"] != "executed" and row["class"] == "stopped"


def test_with_no_paper_found_there_is_no_dated_evidence(research_run):
    _, rows = research_run
    assert rows["f2-no-papers"]["checks"]["dates_checked"] is False


def test_research_trials_report_no_titles_or_questions(research_run):
    report, _ = research_run
    text = json.dumps(report).lower()
    assert "speculative" not in text and "decoding" not in text and "2601." not in text
    summary = report["workflows"]["F2"]
    assert sum(summary["classes"].values()) == summary["trials"] == len(report["trials"])
    assert set(summary["coverage"]["not_covered"]) == {
        "contradictory_papers", "broken_link", "unsupported_citation"}  # fmt: skip
