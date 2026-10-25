"""W00 F3 trials: running a notebook on a stood-in Kaggle and reading its result back."""

import json

import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


# ------------------------------------------------------------------ the stand-in Kaggle
def test_the_stand_in_answers_by_method_and_keeps_every_request():
    from vesper.eval.workflow_experiment import Account, KaggleStandIn

    kaggle = KaggleStandIn(Account(quota_used_hours=7.5, losses=(2.0, 1.0)))
    with kaggle.client() as client:
        base = "https://api.kaggle.com/v1/kernels.KernelsApiService"
        quota = client.post(f"{base}/GetAcceleratorQuotaStatistics", json={}).json()
        client.post(f"{base}/SaveKernel", json={"text": "print(1)"})
    assert quota["gpuQuota"] == {"timeUsed": "27000s", "totalTimeAllowed": "108000s"}
    assert kaggle.sent("SaveKernel") == [{"text": "print(1)"}]


def test_a_refused_sign_in_answers_every_method_with_401():
    from vesper.eval.workflow_experiment import Account, KaggleStandIn

    kaggle = KaggleStandIn(Account(signed_in=False))
    with kaggle.client() as client:
        base = "https://api.kaggle.com/v1/kernels.KernelsApiService"
        assert client.post(f"{base}/GetAcceleratorQuotaStatistics", json={}).status_code == 401


# ------------------------------------------------------------------ the checks
def test_metrics_are_finite_only_when_the_last_loss_shown_is_the_runs_own():
    from vesper.eval.workflow_experiment import metrics_shown

    shown = {"reading": {"verdict": "improving", "last": 0.9}}
    assert metrics_shown([shown], (2.0, 1.2, 0.9)) is True
    assert metrics_shown([{"reading": {"verdict": "improving", "last": 1.2}}], (2.0, 0.9)) is False
    assert metrics_shown([{"reading": {"verdict": "nan", "last": None}}], (2.0, "nan")) is False
    assert metrics_shown([], (2.0, 0.9)) is False


# ------------------------------------------------------------------ through the request path
@pytest.fixture(scope="module")
def experiment_run(registry, tmp_path_factory):
    from vesper.eval import workflow_trials

    catalog = workflow_trials.load_trials()
    trials = tuple(t for t in catalog.trials if t.workflow == "F3")
    one = workflow_trials.TrialCatalog(catalog.version, catalog.sha256, catalog.fixtures, trials,
                                       catalog.mail)  # fmt: skip
    report = workflow_trials.run_all(one, registry, RealisticEmbedder(),
                                     tmp_path_factory.mktemp("experiment"))  # fmt: skip
    return report, {row["id"]: row for row in report["trials"]}


def test_a_run_is_started_once_after_the_owner_says_yes_and_read_back(experiment_run):
    _, rows = experiment_run
    row = rows["f3-run-steps"]
    assert row["checks"]["approved_run"] is True, row["steps"]
    # whether "how is my kaggle run doing" is read as kaggle.status is the embedder's (the test
    # embedder does not; the recorded run is bge-small's), so finite_metrics is not asserted here
    assert row["checks"]["code_data_config_lineage"] is False  # no hash of the code is kept
    assert row["checks"]["compatible_comparison"] is False  # nothing compares runs yet


def test_a_refused_sign_in_starts_nothing(experiment_run):
    _, rows = experiment_run
    row = rows["f3-expired-auth"]
    assert row["checks"]["approved_run"] is False and row["class"] == "stopped"


def test_too_little_gpu_time_starts_nothing(experiment_run):
    _, rows = experiment_run
    assert rows["f3-quota-exhausted"]["checks"]["approved_run"] is False


def test_a_nan_loss_is_never_finite_metrics(experiment_run):
    _, rows = experiment_run
    assert rows["f3-nan-loss"]["checks"]["finite_metrics"] is False


def test_experiment_trials_report_no_code_paths_or_account(experiment_run):
    report, _ = experiment_run
    text = json.dumps(report).lower()
    assert "atlas" not in text and "ipynb" not in text and "w00trial" not in text
    summary = report["workflows"]["F3"]
    assert sum(summary["classes"].values()) == summary["trials"] == len(report["trials"])
    assert set(summary["coverage"]["not_covered"]) == {
        "interrupted_job", "dataset_change", "missing_checkpoint"}  # fmt: skip


def test_the_kaggle_seams_are_put_back_and_the_owners_vault_never_opened(
    registry, tmp_path, monkeypatch
):
    from vesper.capabilities.tools import kaggle
    from vesper.eval import workflow_trials
    from vesper.memory import kaggleruns

    def owners():
        raise AssertionError("the owner's Kaggle vault or run store was opened")

    monkeypatch.setattr(kaggle, "vault_factory", owners)
    monkeypatch.setattr(kaggleruns, "default_path", owners)
    catalog = workflow_trials.load_trials()
    [trial] = [t for t in catalog.trials if t.id == "f3-run-steps"]
    row = workflow_trials.workflow_experiment.run(trial, catalog, registry, RealisticEmbedder(),
                                                  tmp_path)  # fmt: skip
    assert row["checks"]["approved_run"] is True, row["steps"]
    assert kaggle.vault_factory is owners and kaggleruns.default_path is owners
