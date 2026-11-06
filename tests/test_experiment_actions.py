import json

import pytest

from test_experiments import inputs as _inputs
from test_kaggle import account as _account
from test_kaggle import undo as _undo
from vesper.capabilities.actions import experiments
from vesper.capabilities.tools import experiments as tools
from vesper.memory.experiments import ExperimentStore

inputs, account, undo = _inputs, _account, _undo


def test_registration_submits_nothing_and_one_approved_apply_starts_once(inputs, account, undo):
    registered = tools.register(str(inputs[0]), _request_id="origin")
    number = registered["experiment_id"]
    assert not [r for r in account.requests if r.url.path.endswith("SaveKernel")]
    plan = experiments.start.plan(experiment_id=number)
    assert plan.body["enableInternet"] is False
    result = experiments.start.apply(plan, journal=undo, trace_id="submit")
    assert result["started"]
    with ExperimentStore() as store:
        row = store.get(number)
    assert row["state"] == "submitted" and row["observed"] is None
    assert row["submitted"]["body_hash"]
    with pytest.raises(ValueError):
        experiments.start.apply(plan, journal=undo, trace_id="retry")
    assert len([r for r in account.requests if r.url.path.endswith("SaveKernel")]) == 1


def test_changed_data_after_review_refuses_before_submission(inputs, account, undo):
    number = tools.register(str(inputs[0]))["experiment_id"]
    plan = experiments.start.plan(experiment_id=number)
    inputs[3].write_text("x,y\n3,4")
    with pytest.raises(ValueError, match="changed"):
        experiments.start.apply(plan, journal=undo, trace_id="submit")
    assert not [r for r in account.requests if r.url.path.endswith("SaveKernel")]


def test_gpu_budget_requires_fresh_sufficient_quota(inputs, account, undo):
    path, values, *_ = inputs
    values["hardware"] = "t4"
    path.write_text(json.dumps(values))
    number = tools.register(str(path))["experiment_id"]
    plan = experiments.start.plan(experiment_id=number)
    account.answers["GetAcceleratorQuotaStatistics"] = {
        "gpuQuota": {"timeUsed": "108000s", "totalTimeAllowed": "108000s"}
    }
    with pytest.raises(ValueError, match="quota"):
        experiments.start.apply(plan, journal=undo, trace_id="submit")
    assert not [r for r in account.requests if r.url.path.endswith("SaveKernel")]


def test_recovery_finishes_experiment_when_kaggle_run_was_already_recorded(
    inputs, account, undo, monkeypatch
):
    from vesper.capabilities.actions import kaggle

    number = tools.register(str(inputs[0]))["experiment_id"]
    plan = experiments.start.plan(experiment_id=number)
    original = ExperimentStore.submitted

    def stop_once(self, *args, **kwargs):
        monkeypatch.setattr(ExperimentStore, "submitted", original)
        raise RuntimeError("synthetic stop between the two local stores")

    monkeypatch.setattr(ExperimentStore, "submitted", stop_once)
    with pytest.raises(RuntimeError):
        experiments.start.apply(plan, journal=undo, trace_id="submit")
    assert tools.get(number)["state"] == "uncertain"
    entry = undo.remote_entries("submit")[0]
    assert kaggle.record_recovered(entry, "submit") is False  # Kaggle row already existed
    assert tools.get(number)["state"] == "submitted"
    assert kaggle.record_recovered(entry, "submit") is False
    with pytest.raises(ValueError):
        experiments.start.apply(plan, journal=undo, trace_id="retry")
    assert len([r for r in account.requests if r.url.path.endswith("SaveKernel")]) == 1


def test_authenticated_account_identifiers_work_with_the_complete_vault_redactor(
    inputs, account, monkeypatch
):
    from vesper.core import experiments as contract
    from vesper.safety.sensitivity import EgressGate

    owner = "synthetic_research_owner"
    account.vault.set("kaggle_username", owner)
    monkeypatch.setattr(contract, "gate_factory", lambda: EgressGate(account.vault.redactor()))
    metadata = inputs[0].parent / "kernel-metadata.json"
    metadata.write_text(json.dumps({"dataset_sources": [owner + "/selected-data"]}))
    number = tools.register(str(inputs[0]))["experiment_id"]
    plan = experiments.start.plan(experiment_id=number)
    assert plan.body["slug"].startswith(owner + "/")
    assert plan.body["datasetDataSources"] == [owner + "/selected-data"]
    # The same vaulted value in user content is still refused, not treated as an identifier.
    metadata.write_text(json.dumps({"title": owner}))
    with pytest.raises(ValueError, match="privacy"):
        experiments.start.plan(experiment_id=number)
