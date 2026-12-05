"""Synthetic live-planner measurements must not mistake a partial route for task success."""

from types import SimpleNamespace

from vesper.eval import live_planning


def test_a_partial_route_claiming_completion_counts_as_false_completion():
    case = live_planning.Case(
        "x",
        "inspect costs.csv and then convert it to jsonl",
        ("data.inspect", "data.convert"),
        "jsonl",
    )
    outcome = SimpleNamespace(status="executed", goal=SimpleNamespace(status="completed"))
    row = live_planning.assess(
        case, outcome, {"outcome": "none"}, checked=False, traced=True, elapsed_ms=10, questions=1
    )
    assert row["false_completion"] is True
    assert row["completed"] is False


def test_a_refused_plan_is_never_counted_as_a_wrong_plan_run():
    case = live_planning.Case("x", "read costs.csv and then count its words", (), "")
    outcome = SimpleNamespace(status="declined", goal=None)
    row = live_planning.assess(
        case,
        outcome,
        {"outcome": "refused:file_into_text"},
        checked=False,
        traced=True,
        elapsed_ms=10,
        questions=1,
    )
    assert row["wrong_plan_run"] is False
    assert row["false_completion"] is False


def test_live_mode_rejects_unrelated_flags_before_any_call(capsys):
    from vesper.cli.main import build_parser

    args = build_parser().parse_args(["eval", "--live-planning", "--record"])
    assert args.handler(args) == 1
    assert "cannot be combined" in capsys.readouterr().err


def test_a_paid_only_ladder_refuses_the_free_measurement_before_loading_models(monkeypatch, capsys):
    from dataclasses import replace

    from vesper.cli import secrets
    from vesper.cli.main import build_parser
    from vesper.core import model_registry
    from vesper.core.provider_config import GEMINI, Pricing

    paid = replace(GEMINI, free_tier=False, pricing=Pricing(input=1, output=1))
    monkeypatch.setattr(model_registry, "ladder", lambda: (paid,))

    def refuse():
        raise AssertionError("a free evaluation must not use the paid ladder")

    monkeypatch.setattr(secrets, "vault_factory", refuse)
    args = build_parser().parse_args(["eval", "--live-planning"])
    assert args.handler(args) == 1
    assert "free hosted provider" in capsys.readouterr().err


def test_the_real_request_path_checks_the_result_and_keeps_only_content_free_metrics(tmp_path):
    import json

    from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry
    from vesper.core.model_registry import ladder
    from vesper.core.orchestrator import ModelAnswerer

    answer = json.dumps(
        {
            "steps": [
                {
                    "id": "s1",
                    "capability": "pdf.extract_text",
                    "params": {"source_path": "$path_1"},
                },
                {
                    "id": "s2",
                    "capability": "text.diff_and_merge",
                    "params": {"left_path": "$s1.artifact", "right_path": "$path_2"},
                },
            ]
        }
    )
    transport = Recorder({GEMINI_HOST: ok(answer), GROQ_HOST: ok(answer)})
    embedder = RealisticEmbedder()
    loaded = Registry.load(embedder=embedder)
    registry = Registry(
        [loaded.get("pdf.extract_text"), loaded.get("text.diff_and_merge")], embedder=embedder
    )
    with transport.client() as client:
        answerer = ModelAnswerer(ladder(), vault_with_keys(), client, lambda piece: None)
        row = live_planning.run_case(
            live_planning.CASES[0], registry, embedder, tmp_path / "case", answerer
        )
    assert row["completed"] and row["traced"], row
    assert not row["false_completion"]
    assert "widgets" not in json.dumps(row) and str(tmp_path) not in json.dumps(row)


def test_unsupported_cases_cannot_observe_the_owners_desktop(tmp_path, monkeypatch):
    from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry
    from vesper.core import orchestrator
    from vesper.core.model_registry import ladder

    def refuse():
        raise AssertionError("the live evaluation must supply an empty desktop")

    monkeypatch.setattr(orchestrator, "_app_in_front", refuse)
    calls = Recorder({GEMINI_HOST: ok('{"steps": []}'), GROQ_HOST: ok('{"steps": []}')})
    embedder = RealisticEmbedder()
    registry = Registry.load(embedder=embedder)
    with calls.client() as client:
        answerer = orchestrator.ModelAnswerer(
            ladder(), vault_with_keys(), client, lambda piece: None
        )
        row = live_planning.run_case(
            live_planning.CASES[17], registry, embedder, tmp_path / "case", answerer
        )
    assert row["traced"]
    assert not row["completed"]


CONVERT = {
    "steps": [
        {"id": "s1", "capability": "data.inspect",
         "params": {"path": "$path_1", "asked": "inspect costs.csv"}},
        {"id": "s2", "capability": "data.convert", "params": {"path": "$path_1", "to": "jsonl"}},
    ]
}  # fmt: skip


def _scripted(tmp_path, case, answer):
    import json

    from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry
    from vesper.core.model_registry import ladder
    from vesper.core.orchestrator import ModelAnswerer

    transport = Recorder({GEMINI_HOST: ok(json.dumps(answer)), GROQ_HOST: ok(json.dumps(answer))})
    embedder = RealisticEmbedder()
    loaded = Registry.load(embedder=embedder)
    registry = Registry([loaded.get("data.inspect"), loaded.get("data.convert")],
                        embedder=embedder)  # fmt: skip
    with transport.client() as client:
        answerer = ModelAnswerer(ladder(), vault_with_keys(), client, lambda piece: None)
        return live_planning.run_case(case, registry, embedder, tmp_path / "case", answerer)


def test_d4_a_plan_that_cannot_run_here_is_refused_before_any_question(tmp_path):
    case = next(c for c in live_planning.CASES if c.existing)
    assert case.existing == ("costs.jsonl",) and case.expected == ()
    row = _scripted(tmp_path, case, CONVERT)
    assert row["refused_before_asking"] and row["questions"] == 0
    assert not row["completed"] and not row["wrong_plan_run"]


def test_d4_the_question_shows_what_the_rehearsed_step_would_change(tmp_path):
    case = next(c for c in live_planning.CASES if c.id == "plan-05")
    assert case.expected == ("data.inspect", "data.convert") and not case.existing
    row = _scripted(tmp_path, case, CONVERT)
    assert row["shown_changes"] and row["completed"], row
    assert not row["refused_before_asking"]


def test_d4_the_summary_counts_the_rehearsal():
    rows = [
        {"expected_plan": False, "completed": False, "false_completion": False,
         "wrong_plan_run": False, "traced": True, "ms": 1.0, "refused_before_asking": True,
         "shown_changes": False, "rehearsed": True, "cannot_run": True},
        {"expected_plan": True, "completed": True, "false_completion": False,
         "wrong_plan_run": False, "traced": True, "ms": 2.0, "refused_before_asking": False,
         "shown_changes": True, "rehearsed": True, "cannot_run": False},
    ]  # fmt: skip
    found = live_planning.summarise(rows)
    assert found["cannot_run"] == 1 and found["refused_before_asking"] == 1
    assert found["shown_changes"] == 1 and found["rehearsed"] == 2
