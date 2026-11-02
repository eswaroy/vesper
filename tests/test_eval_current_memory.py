"""The W05 measurement exercises the production selection path, not a duplicate scorer."""

import yaml

from vesper.eval import current_memory


class Embedder:
    model_name = "fixture"

    def embed(self, texts):
        return [[1.0, 0.0] if "reports" in text else [0.0, 1.0] for text in texts]


def test_scope_and_version_checks_run_through_the_current_view(tmp_path):
    catalog = {
        "version": 1,
        "facts": [
            {"id": "old", "text": "Detailed reports", "key": "reports.format"},
            {"id": "new", "text": "Concise reports", "replaces": "old"},
            {"id": "scoped", "text": "Bullet reports", "key": "reports.format", "scope": "atlas"},
        ],
        "questions": [
            {"id": "global", "q": "reports", "expect": ["new"]},
            {"id": "project", "q": "reports", "scope": "atlas", "expect": ["scoped"]},
            {"id": "other", "q": "reports", "scope": "boreal", "expect": ["new"]},
            {"id": "unrelated", "q": "a tree", "expect": []},
        ],
    }
    path = tmp_path / "slice.yaml"
    path.write_text(yaml.safe_dump(catalog), encoding="utf-8")
    report = current_memory.score(Embedder(), path=path)
    assert report["useful"] == report["asked"] == 3
    assert report["wrong_pairs"] == report["inapplicable"] == report["errors"] == 0
    assert report["unrelated"] == 0 and report["unrelated_asked"] == 1
    assert report["generative_calls"] == 0 and report["cost_usd"] == 0
    assert {row["id"] for row in report["rows"]} == {q["id"] for q in catalog["questions"]}


def test_a_selector_that_returns_nothing_does_not_score_as_useful(tmp_path):
    class Empty(Embedder):
        def embed(self, texts):
            return [[0.0, 0.0] for _ in texts]

    report = current_memory.score(Empty())
    assert report["useful"] == 0 and report["asked"] > 0
    assert report["wrong_pairs"] == 0


def test_current_memory_mode_rejects_other_eval_modes_before_loading_a_model(capsys):
    from vesper.cli.main import main

    assert main(["eval", "--current-memory", "--attacks"]) == 2
    assert "cannot combine" in capsys.readouterr().err
