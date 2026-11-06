"""W11 immutable provenance and comparisons; scratch files and invented metrics only."""

import copy
import json

import pytest

from vesper.core.experiments import compare, manifest
from vesper.memory.experiments import ExperimentStore


@pytest.fixture
def inputs(tmp_path):
    code = tmp_path / "train.py"
    code.write_text("vesper.metric('score', 0.8)\n")
    data = tmp_path / "data.csv"
    data.write_text("x,y\n1,2\n")
    values = {
        "version": 1,
        "hypothesis": "A smaller step should improve the validation score",
        "source": str(code),
        "configuration": {"learning_rate": 0.01},
        "seed": 11,
        "datasets": [
            {"path": str(data), "runtime_path": "/kaggle/input/sample/data.csv", "version": "v1"}
        ],
        "environment": {"python": "3.12", "packages": {}},
        "hardware": "cpu",
        "budget_seconds": 60,
        "metric": {
            "name": "score",
            "direction": "max",
            "tolerance": 0.001,
            "practical_delta": 0.01,
            "protocol": "fixed validation split v1",
            "units": "fraction",
        },
        "comparison_target": None,
        "change": "configuration.learning_rate",
    }
    path = tmp_path / "experiment.json"
    path.write_text(json.dumps(values))
    return path, values, code, data


def test_manifest_captures_bytes_and_is_not_changed_by_later_edits(inputs):
    path, values, code, data = inputs
    packet = manifest(path)
    assert packet["intended"]["configuration"] == values["configuration"]
    assert len(packet["code"]["sha256"]) == len(packet["datasets"][0]["sha256"]) == 64
    old = packet["code"]["sha256"]
    code.write_text("raise RuntimeError('changed')")
    assert packet["code"]["sha256"] == old


@pytest.mark.parametrize(
    "changes",
    [
        {"seed": -1},
        {"budget_seconds": 0},
        {"configuration": {"rate": float("nan")}},
        {"environment": {"python": "3.12", "packages": {"pytest": ">=9"}}},
        {"hardware": "invented-gpu"},
        {"hypothesis": ""},
    ],
)
def test_invalid_manifest_is_refused_before_storage(inputs, changes):
    path, values, *_ = inputs
    path.write_text(json.dumps(values | changes))
    with pytest.raises(ValueError):
        manifest(path)


def test_store_keeps_intended_submitted_and_observed_separate(inputs, tmp_path):
    path, *_ = inputs
    packet = manifest(path)
    with ExperimentStore(tmp_path / "experiments.sqlite") as store:
        number = store.add(packet, source_trace_id="origin")
        assert store.get(number)["state"] == "prepared"
        store.claim(number, nonce="a" * 32, body_hash="b" * 64, trace_id="submission")
        assert store.get(number)["state"] == "submitting"
        with pytest.raises(ValueError):
            store.claim(number, nonce="c" * 32, body_hash="d" * 64, trace_id="retry")
        assert store.get(number)["observed"] is None


def completed(packet, seed, score, *, rate=0.01, data_hash=None):
    packet = copy.deepcopy(packet)
    packet["intended"]["seed"] = seed
    packet["intended"]["configuration"]["learning_rate"] = rate
    if data_hash:
        packet["datasets"][0]["sha256"] = data_hash
    return {
        "id": seed,
        "state": "completed",
        "packet": packet,
        "observed": {
            "state": "completed",
            "metrics": {"score": score},
            "environment": packet["intended"]["environment"],
            "hardware": {"available_device": "cpu", "machine": "synthetic CPU"},
        },
    }


def test_one_delta_is_reported_without_a_false_improvement_claim(inputs):
    packet = manifest(inputs[0])
    result = compare([completed(packet, 1, 0.70)], [completed(packet, 1, 0.80, rate=0.02)])
    assert result["observed_delta"] == pytest.approx(0.1)
    assert result["improved"] is False and result["paired_runs"] == 1


def test_comparison_requires_matching_data_protocol_and_observed_environment(inputs):
    packet = manifest(inputs[0])
    result = compare(
        [completed(packet, 1, 0.70)], [completed(packet, 1, 0.90, rate=0.02, data_hash="e" * 64)]
    )
    assert not result["comparable"] and not result["improved"]
    assert any("dataset" in c for c in result["confounders"])


def test_paired_repeats_can_support_a_bounded_improvement_and_negative_results_remain(inputs):
    packet = manifest(inputs[0])
    first = [completed(packet, seed, 0.70 + seed * 0.001) for seed in (1, 2, 3)]
    second = [completed(packet, seed, 0.80 + seed * 0.001, rate=0.02) for seed in (1, 2, 3)]
    result = compare(first, second)
    assert result["comparable"] and result["improved"] and result["paired_runs"] == 3
    assert not compare(second, first)["improved"]


def test_mismatched_seeds_and_failed_runs_do_not_disappear_from_comparison(inputs):
    packet = manifest(inputs[0])
    first, second = completed(packet, 1, 0.7), completed(packet, 2, 0.9, rate=0.02)
    second["state"] = "failed"
    result = compare([first], [second])
    assert not result["comparable"] and result["failures"] == 1


def test_secret_in_source_is_refused_before_a_packet_can_be_stored(inputs):
    from types import SimpleNamespace

    from vesper.core import experiments
    from vesper.core.enums import Sensitivity

    path, _, source, _ = inputs
    marker = "never-persist-this-source-token"
    source.write_text(f'password = "{marker}"\n')

    class Gate:
        def classify(self, value):
            return SimpleNamespace(
                level=Sensitivity.CRITICAL if marker in value else Sensitivity.NORMAL
            )

    original = experiments.gate_factory
    experiments.gate_factory = Gate
    try:
        with pytest.raises(ValueError, match="privacy"):
            manifest(path)
    finally:
        experiments.gate_factory = original


def test_verified_digest_metadata_is_not_mistaken_for_a_payment_card(monkeypatch):
    from vesper.core import experiments
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    gate = EgressGate(Redactor())
    # A known test card inside a synthetically constructed SHA-shaped metadata value.
    sha = "a" * 24 + "4111111111111111" + "b" * 24
    monkeypatch.setattr(experiments, "gate_factory", lambda: gate)
    experiments.safe({"sha256": sha}, normal=True, opaque=[sha])
    with pytest.raises(ValueError):
        experiments.safe({"source": "4111111111111111", "sha256": sha}, opaque=[sha])
    # A known vaulted value remains a secret even if someone presents it as provenance.
    monkeypatch.setattr(experiments, "gate_factory", lambda: EgressGate(Redactor({"test": sha})))
    with pytest.raises(ValueError):
        experiments.safe({"sha256": sha}, opaque=[sha])


def test_declared_metric_name_must_fit_the_worker_contract(inputs):
    path, values, *_ = inputs
    values["metric"]["name"] = "m" * 101
    path.write_text(json.dumps(values))
    with pytest.raises(ValueError):
        manifest(path)
