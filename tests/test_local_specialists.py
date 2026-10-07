"""The owner's two local specialists (2026-10-07, documents/local-models-decision.md).

Gemma 3 1B-it (coding, summarizing, teaching) and OLMo 2 1B (math) are registered as candidates:
each its own provider, its own family of the one local server, the local rung's ceiling, and
not in the ladder until the owner admits it for a specialty on the measurements.
"""

import random

import pytest

from vesper.cli import compare as compare_cli
from vesper.cli import models as models_cli
from vesper.core import local_llm
from vesper.core.enums import Sensitivity, Tier
from vesper.core.model_registry import (
    LOCAL_INCUMBENT,
    MODELS,
    ModelStatus,
    check_consistent,
    ladder,
    next_rung,
    record_for,
    specialists,
)
from vesper.core.policy import ModelPolicy
from vesper.core.provider_config import (
    DEFAULT_ORDER,
    GEMINI,
    GROQ,
    LOCAL,
    LOCAL_GEMMA3,
    LOCAL_OLMO2,
    PROVIDERS,
    SPECIALTIES,
    ProviderConfig,
)

SPECIALISTS = (LOCAL_GEMMA3, LOCAL_OLMO2)


def test_the_owners_assignment_is_what_the_configs_declare():
    assert LOCAL_GEMMA3.specialties == {"coding", "summarizing", "teaching"}
    assert LOCAL_OLMO2.specialties == {"math"}
    assert set(SPECIALTIES) == {"coding", "math", "summarizing", "teaching"}
    assert not (GEMINI.specialties or GROQ.specialties or LOCAL.specialties)


def test_a_specialist_never_leaves_the_machine():
    for config in SPECIALISTS:
        assert config.tier is Tier.LOCAL and config.max_sensitivity is Sensitivity.CRITICAL
        assert config.base_url == "http://127.0.0.1" and not config.secret_name
        assert config.options["max_tokens"] == local_llm.LIMITS.max_tokens
        assert config.model in local_llm.FAMILIES  # served by the one local server


def test_every_local_provider_is_a_family_and_every_family_a_provider():
    local = {c.model for c in PROVIDERS.values() if c.tier is Tier.LOCAL}
    assert local == set(local_llm.FAMILIES)


def test_only_a_local_model_may_be_a_specialist_and_only_of_a_known_kind():
    with pytest.raises(ValueError, match="only a local model"):
        ProviderConfig("x", "https://example.com", "k", "m", Tier.HOSTED, Sensitivity.NORMAL,
                       True, specialties=frozenset({"math"}))  # fmt: skip
    with pytest.raises(ValueError, match="unknown specialties"):
        ProviderConfig("y", "http://127.0.0.1", "", "m", Tier.LOCAL, Sensitivity.CRITICAL,
                       True, specialties=frozenset({"poetry"}))  # fmt: skip


def test_candidates_are_registered_but_not_in_the_ladder():
    assert check_consistent() == []
    assert tuple(c.name for c in ladder()) == DEFAULT_ORDER == ("gemini", "groq", "local")
    for config in SPECIALISTS:
        record = record_for(config.executed_id)
        assert record is not None and record.status is ModelStatus.CANDIDATE
        assert record.rung == 3  # the local rung's place, never above it
        assert config not in ladder() and config.name not in DEFAULT_ORDER
    assert {r.provider for r in specialists()} == {"local-gemma3-1b", "local-olmo2-1b"}
    assert {r.provider for r in MODELS} == set(PROVIDERS)  # every provider has a record
    assert LOCAL.executed_id == LOCAL_INCUMBENT


def test_a_specialist_is_never_a_shadow_and_never_explored_first():
    for config in SPECIALISTS:
        assert next_rung(config) is None
    policy = ModelPolicy(epsilon=0.99, rng=random.Random(3))
    for _ in range(30):
        order = policy.choose((GEMINI, GROQ, LOCAL_OLMO2)).order
        assert order[0].tier is not Tier.LOCAL and order[-1] is LOCAL_OLMO2


def test_compare_takes_a_specialist_by_name_and_refuses_a_renamed_local_model():
    configs = compare_cli.parse_models(["local-olmo2-1b", "local"])
    assert configs == [LOCAL_OLMO2, LOCAL]
    assert compare_cli.parse_models(["local:qwen3.5-2b"]) == [LOCAL]
    with pytest.raises(ValueError, match="chosen by its name"):
        compare_cli.parse_models(["local:gemma-3-1b-it"])
    # By default, compare asks the hosted models only: a local one loads when named.
    assert [c.name for c in compare_cli.parse_models(None)] == ["gemini", "groq"]


def test_the_gate_report_judges_each_specialist_against_the_local_model():
    text = models_cli.gate_report([])
    assert f"now {LOCAL_INCUMBENT}" in text
    for config in SPECIALISTS:
        line = next(line for line in text.splitlines() if config.executed_id in line)
        assert "insufficient" in line
    # A local model's comparisons never make it a candidate for the first rung.
    rows = [{"executed": LOCAL_OLMO2.executed_id, "result": "win", "compare_id": "c1"},
            {"executed": LOCAL.executed_id, "result": "loss", "compare_id": "c1"}]  # fmt: skip
    first_rung = text_before_specialists(models_cli.gate_report(rows))
    assert LOCAL_OLMO2.executed_id not in first_rung and LOCAL.executed_id not in first_rung


def text_before_specialists(text: str) -> str:
    return text.split("Admission gate for the local rung")[0]


def test_vesper_ask_can_name_a_specialist():
    import argparse

    from vesper.cli import ask as ask_cli

    parser = argparse.ArgumentParser()
    ask_cli.register(parser.add_subparsers())
    args = parser.parse_args(["ask", "--provider", "local-olmo2-1b", "what is 12 * 12"])
    assert args.provider == "local-olmo2-1b"


def test_vesper_models_lists_the_specialists_and_what_each_would_load(capsys, monkeypatch):
    class Planner:
        def plan(self, model=local_llm.MODEL_FAMILY):
            if model == "olmo-2-0425-1b-instruct":
                return "the local model cannot run safely now: test"
            family = local_llm.FAMILIES[model]
            return local_llm.Choice(family.variants[0], "gpu", "test reason", 0)

    monkeypatch.setattr(local_llm, "shared", lambda: Planner())
    models_cli.print_models(vault=None)
    out = capsys.readouterr().out
    assert "local-gemma3-1b" in out and "for coding, summarizing, teaching" in out
    assert "local-olmo2-1b" in out and "for math" in out
    assert "local-gemma3-1b now: gemma-3-1b-it-q4_k_m on the GPU (test reason)" in out
    assert "local-olmo2-1b now: the local model cannot run safely now" in out
    assert "local model now: qwen3.5-2b-q4_k_m on the GPU" in out
