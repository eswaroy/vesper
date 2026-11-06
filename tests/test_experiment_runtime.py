import hashlib
import json
import random

import pytest

from test_experiments import inputs as _inputs
from vesper.core.experiment_runtime import Context, public_payload, render
from vesper.core.experiments import manifest

inputs = _inputs


def test_checkpoint_reuses_verified_state_and_python_random_state(inputs, tmp_path):
    packet = manifest(inputs[0])
    payload = public_payload(packet, "a" * 32)
    # A reviewed synthetic dataset stands in for its explicitly named Kaggle mount.
    payload["datasets"][0]["runtime_path"] = str(inputs[3])
    one = Context(payload, tmp_path / "first")
    one.check_inputs()
    random.random()
    checkpoint = one.checkpoint(5, {"counter": 5})
    expected_next = random.random()
    resumed = dict(
        payload,
        resume={
            "runtime_path": str(checkpoint),
            "sha256": hashlib.sha256(checkpoint.read_bytes()).hexdigest(),
        },
    )
    two = Context(resumed, tmp_path / "second")
    two.check_inputs()
    step, state = two.resume_state()
    assert step == state["counter"] == 5 and random.random() == expected_next
    two.metric("score", 0.8)
    receipt = two.receipt("completed")
    assert receipt["resume_loaded"] and receipt["metrics"] == {"score": 0.8}


def test_checkpoint_mismatch_and_nonfinite_metrics_refuse(inputs, tmp_path):
    packet = manifest(inputs[0])
    payload = public_payload(packet, "a" * 32)
    one = Context(payload, tmp_path / "first")
    checkpoint = one.checkpoint(5, {"counter": 5})
    resumed = dict(
        payload,
        identity="f" * 64,
        resume={
            "runtime_path": str(checkpoint),
            "sha256": hashlib.sha256(checkpoint.read_bytes()).hexdigest(),
        },
    )
    two = Context(resumed, tmp_path / "second")
    with pytest.raises(ValueError, match="identity"):
        two.resume_state()
    with pytest.raises(ValueError):
        one.metric("score", float("nan"))
    with pytest.raises(ValueError):
        one.receipt("completed")  # no finite required metric is not a completed experiment


def test_public_submission_omits_host_paths_and_separates_configuration(inputs):
    import ast

    packet = manifest(inputs[0])
    payload = public_payload(packet, "a" * 32)
    assert str(inputs[0].parent) not in json.dumps(payload)
    source = render(packet, "a" * 32)
    ast.parse(source)
    assert "start_new_session=True" in source and "killpg" in source
    assert str(inputs[0].parent) not in source


def test_bounded_metric_and_artifact_names_can_be_updated(inputs, tmp_path):
    payload = public_payload(manifest(inputs[0]), "a" * 32)
    context = Context(payload, tmp_path / "out")
    for index in range(100):
        context.metric(f"m{index}", index)
    context.metric("m0", 7)
    for index in range(20):
        path = context.output / f"a{index}.txt"
        path.write_text("value")
        context.artifact(path)
    context.artifact(context.output / "a0.txt")
    assert len(context.metrics) == 100 and context.metrics["m0"] == 7


def test_failure_receipt_survives_an_unusable_checkpoint_manifest(inputs, tmp_path):
    payload = public_payload(manifest(inputs[0]), "a" * 32)
    context = Context(payload, tmp_path / "out")
    for index in range(20):
        path = context.output / f"a{index}.txt"
        path.write_text("value")
        context.artifact(path)
    context.checkpoint(1, {"counter": 1})
    receipt = context.receipt("failed", error_type="SyntheticFailure")
    assert receipt["state"] == "failed" and receipt["error_type"] == "SyntheticFailure"


def test_wire_metadata_keeps_the_normal_http_privacy_gate_intact(inputs):
    from vesper.capabilities.tools.web import _check_body

    packet = manifest(inputs[0])
    # Stand-ins for valid computed bytes whose hex spelling resembles PII.
    packet["code"]["sha256"] = "a" * 24 + "4111111111111111" + "b" * 24
    packet["datasets"][0]["size"] = 7123456789
    source = render(packet, "a" * 16 + "4111111111111111")
    _check_body({"text": source}, "api.kaggle.com", None)
    from vesper.core.experiment_runtime import restore_payload, wire_payload

    restored = restore_payload(wire_payload(packet, "a" * 16 + "4111111111111111"))
    assert restored == public_payload(packet, "a" * 16 + "4111111111111111")
