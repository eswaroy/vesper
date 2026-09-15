"""`vesper analyze tasks`: counts on screen, keywords and examples only in the private report."""

import pytest

from test_task_analysis import QUESTION_TEXTS, TopicEmbedder, build_store
from vesper.cli import analyze as analyze_cli
from vesper.cli.main import main


@pytest.fixture
def home(monkeypatch, tmp_path):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    monkeypatch.setattr(analyze_cli, "embedder_factory", TopicEmbedder)
    return tmp_path


def test_terminal_output_is_content_free_and_report_is_written(home, capsys):
    build_store(home / "data" / "traces.sqlite")
    assert main(["analyze", "tasks"]) == 0
    out = capsys.readouterr().out
    assert "Recurring tasks" in out and "Tool-shaped share" in out
    for question in QUESTION_TEXTS:
        assert question.split("\n")[0] not in out
    assert "trip" not in out

    reports = list((home / "data" / "reports").glob("task-analysis-*.md"))
    assert len(reports) == 1
    assert "plan my trip itinerary" in reports[0].read_text(encoding="utf-8")
    assert reports[0].with_suffix(".json").exists()


def test_show_keywords_prints_topics(home, capsys):
    build_store(home / "data" / "traces.sqlite")
    assert main(["analyze", "tasks", "--show-keywords"]) == 0
    assert "trip" in capsys.readouterr().out


def test_without_a_trace_store_it_explains_what_to_do(home, capsys):
    assert main(["analyze", "tasks"]) == 1
    assert "vesper import claude" in capsys.readouterr().err
