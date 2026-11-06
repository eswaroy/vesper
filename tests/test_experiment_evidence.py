import copy
import hashlib
import json

import pytest

from test_experiment_actions import account as _account
from test_experiment_actions import inputs as _inputs
from test_experiment_actions import undo as _undo
from vesper.capabilities.actions import experiments as actions
from vesper.capabilities.tools import experiments as tools
from vesper.core.experiment_runtime import public_payload
from vesper.memory.experiments import ExperimentStore

inputs, account, undo = _inputs, _account, _undo


def submitted(inputs, account, undo):
    number = tools.register(str(inputs[0]), _request_id="origin")["experiment_id"]
    plan = actions.start.plan(experiment_id=number)
    actions.start.apply(plan, journal=undo, trace_id="submission")
    return tools.get(number)


def receipt(row, folder, *, state="completed"):
    public = copy.deepcopy(public_payload(row["packet"], row["submitted"]["nonce"]))
    value = {
        **public,
        "state": state,
        "metrics": {"score": 0.8},
        "inputs_verified": True,
        "resume_loaded": False,
        "elapsed_seconds": 1,
        "artifacts": [],
        "environment": {"python": "3.12.8", "packages": {}},
        "hardware": {"requested": "cpu", "machine": "x86_64", "available_device": "cpu"},
        "origin": "cooperative_runner_receipt",
    }
    path = folder / "receipt.json"
    path.write_text(json.dumps(value))
    return path, value


def test_import_binds_submission_and_rejects_a_second_receipt(inputs, account, undo, tmp_path):
    row = submitted(inputs, account, undo)
    path, value = receipt(row, tmp_path)
    value["nonce"] = "other"
    path.write_text(json.dumps(value))
    with pytest.raises(ValueError, match="nonce"):
        tools.observe(row["id"], str(path))
    value["nonce"] = row["submitted"]["nonce"]
    path.write_text(json.dumps(value))
    assert tools.observe(row["id"], str(path), _request_id="import")["state"] == "completed"
    with pytest.raises(ValueError, match="previous"):
        tools.observe(row["id"], str(path))
    assert tools.get(row["id"])["report_source_trace_id"] == "import"


@pytest.mark.parametrize(
    "fault", ["nan", "environment", "budget", "inputs", "truthy_inputs", "artifact"]
)
def test_observed_receipt_must_hold_finite_pinned_bounded_evidence(
    inputs, account, undo, tmp_path, fault
):
    row = submitted(inputs, account, undo)
    path, value = receipt(row, tmp_path)
    if fault == "nan":
        value["metrics"]["score"] = float("nan")
    elif fault == "environment":
        value["environment"]["python"] = "3.11.0"
    elif fault == "budget":
        value["elapsed_seconds"] = 999999
    elif fault == "inputs":
        value["inputs_verified"] = False
    elif fault == "truthy_inputs":
        value["inputs_verified"] = "false"
    else:
        (tmp_path / "weights.bin").write_bytes(b"changed")
        value["artifacts"] = [
            {"path": "weights.bin", "role": "result", "size": 7, "sha256": "0" * 64}
        ]
    path.write_text(json.dumps(value))
    with pytest.raises(ValueError):
        tools.observe(row["id"], str(path))
    assert tools.get(row["id"])["observed"] is None


def test_resume_requires_the_recorded_checkpoint_and_same_identity(inputs, account, undo, tmp_path):
    row = submitted(inputs, account, undo)
    path, value = receipt(row, tmp_path, state="interrupted")
    checkpoint = tmp_path / "checkpoint.json"
    checkpoint.write_text(
        json.dumps({"identity": row["packet"]["identity"], "step": 2, "state": {"counter": 2}})
    )
    value["artifacts"] = [
        {
            "path": "checkpoint.json",
            "role": "checkpoint",
            "size": checkpoint.stat().st_size,
            "sha256": hashlib.sha256(checkpoint.read_bytes()).hexdigest(),
        }
    ]
    path.write_text(json.dumps(value))
    tools.observe(row["id"], str(path))
    manifest, values, *_ = inputs
    values["resume"] = {
        "path": str(checkpoint),
        "runtime_path": "/kaggle/input/previous/checkpoint.json",
        "parent": row["id"],
    }
    manifest.write_text(json.dumps(values))
    number = tools.register(str(manifest))["experiment_id"]
    assert (
        actions.start.plan(experiment_id=number).experiment["identity"] == row["packet"]["identity"]
    )
    values["seed"] += 1
    manifest.write_text(json.dumps(values))
    wrong = tools.register(str(manifest))["experiment_id"]
    with pytest.raises(ValueError, match="identity"):
        actions.start.plan(experiment_id=wrong)


def test_recovered_submission_is_immutable_and_forgetting_report_erases_record(inputs):
    from vesper.core.experiments import manifest

    with ExperimentStore() as store:
        number = store.add(manifest(inputs[0]), source_trace_id="origin")
        store.claim(number, nonce="n", body_hash="h", trace_id="submission")
        store.conn.execute("UPDATE experiments SET state='uncertain' WHERE id=?", (number,))
        store.submitted(number, nonce="n", run_id=1, version=2)
        assert store.get(number)["state"] == "submitted"
        with pytest.raises(ValueError, match="immutable"):
            store.submitted(number, nonce="n", run_id=2, version=3)
        row = store.get(number)
        report = {"nonce": "n", "identity": row["packet"]["identity"], "state": "failed"}
        store.observe(number, report, file_hash="h", source_trace_id="report")
        assert store.forget(["report"]) == 1 and store.get(number) is None


def test_multiple_factor_values_within_one_group_cannot_support_improvement(inputs):
    from test_experiments import completed
    from vesper.core.experiments import compare, manifest

    packet = manifest(inputs[0])
    first = [completed(packet, seed, 0.7) for seed in (1, 2, 3)]
    second = [completed(packet, seed, 0.9, rate=0.02 * seed) for seed in (1, 2, 3)]
    result = compare(copy.deepcopy(first), second)
    assert not result["comparable"] and not result["improved"]


def test_forgetting_parent_erases_derived_packets_even_before_their_trace_finishes(inputs):
    from vesper.core.experiments import manifest

    packet = manifest(inputs[0])
    with ExperimentStore() as store:
        parent = store.add(packet, source_trace_id="original")
        child_packet = copy.deepcopy(packet)
        child_packet["intended"]["comparison_target"] = parent
        child = store.add(child_packet)
        assert store.forget(["original"]) == 2
        assert store.get(parent) is None and store.get(child) is None


@pytest.mark.parametrize("field", ["seed", "configuration"])
def test_receipt_boolean_cannot_impersonate_an_integer_setting(
    inputs, account, undo, tmp_path, field
):
    path, values, *_ = inputs
    values["seed"] = 1
    values["configuration"]["learning_rate"] = 1
    path.write_text(json.dumps(values))
    row = submitted(inputs, account, undo)
    receipt_path, value = receipt(row, tmp_path)
    if field == "seed":
        value["seed"] = True
    else:
        value["configuration"]["learning_rate"] = True
    receipt_path.write_text(json.dumps(value))
    with pytest.raises(ValueError, match=field):
        tools.validate_receipt(row, str(receipt_path))


def test_boolean_numeric_confounder_cannot_be_hidden_by_python_equality(inputs):
    from test_experiments import completed
    from vesper.core.experiments import compare, manifest

    packet = manifest(inputs[0])
    first = [completed(packet, seed, 0.7) for seed in (1, 2, 3)]
    second = [completed(packet, seed, 0.9, rate=0.02) for seed in (1, 2, 3)]
    for row in first:
        row["packet"]["intended"]["configuration"]["other_factor"] = 1
    for row in second:
        row["packet"]["intended"]["configuration"]["other_factor"] = True
    result = compare(first, second)
    assert not result["comparable"] and not result["improved"]
