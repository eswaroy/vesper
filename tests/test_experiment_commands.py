import pytest

from vesper.capabilities.registry import Registry
from vesper.core import parameters
from vesper.core.experimentwords import parse


@pytest.mark.parametrize(
    ("words", "capability", "params"),
    [
        (
            'register experiment "C:/runs/run.json"',
            "experiments.register",
            {"source_path": "C:/runs/run.json"},
        ),
        ("start experiment 4", "experiments.start", {"experiment_id": 4}),
        (
            'record experiment 4 result "C:/runs/receipt.json"',
            "experiments.observe",
            {"experiment_id": 4, "source_path": "C:/runs/receipt.json"},
        ),
        (
            "compare experiments 1,2,3 against 4,5,6",
            "experiments.compare",
            {"first": [1, 2, 3], "second": [4, 5, 6]},
        ),
        ("reproduce experiment 4", "experiments.recipe", {"experiment_id": 4}),
        ("validate agent changes 2", "code.validate_agent_changes", {"run": 2}),
    ],
)
def test_explicit_commands_extract_without_a_model(words, capability, params):
    assert parse(words) == (capability, params)
    spec = Registry.load().get(capability)
    extracted = parameters.extract(spec, words)
    assert extracted.complete and all(extracted.params[k] == v for k, v in params.items())
    assert all(parameters.named_in_request(spec, name, words) for name in spec.intent.needs)


@pytest.mark.parametrize(
    "words",
    [
        "start experiment",
        "start experiment 1 and send email",
        "how do experiments work?",
        "compare experiments 1,1 against 2",
        "validate agent changes -1",
        "reproduce experiment 1 then apply changes",
    ],
)
def test_ambiguous_or_compound_commands_do_not_dispatch(words):
    assert parse(words) is None


@pytest.mark.parametrize(
    "words",
    [
        "compare experiments 1,1 against 2",
        "compare experiments 1 against 1",
        "compare experiments 0 against 2",
    ],
)
def test_invalid_record_comparisons_cannot_fall_back_to_a_model(words):
    from vesper.core.enums import Route
    from vesper.core.resolver import Resolution, Verdict
    from vesper.core.router import decide_route
    from vesper.safety.side_effects import classify

    assert parse(words) is None
    resolution = Resolution(Verdict.NO_CAPABILITY, "none", "invalid comparison")
    assert decide_route(resolution, classify(words), words).route is Route.WISH


@pytest.mark.parametrize(
    "words",
    [
        "compare experiments in physics and chemistry",
        "how do I compare experiments 1 and 2?",
        "explain how to compare experiments 1 and 2",
    ],
)
def test_experiment_advice_still_routes_to_text(words):
    from vesper.core.enums import Route
    from vesper.core.resolver import Resolution, Verdict
    from vesper.core.router import decide_route
    from vesper.safety.side_effects import classify

    resolution = Resolution(Verdict.NO_CAPABILITY, "none", "advice needs no records")
    assert decide_route(resolution, classify(words), words).route is Route.MODEL
