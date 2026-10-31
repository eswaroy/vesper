"""Training runs on Kaggle (2026-10-16, feature 1 of the engineer features): kaggle.run,
kaggle.status, kaggle.quota, the run alarm and the log reader.

Nothing reaches Kaggle or the owner's vault: the API is a recorded stand-in answering by method
name (as api.kaggle.com/v1/kernels.KernelsApiService/<Method>), the vault is in memory, the
resolver is fixed, and the run registry is scratch (conftest)."""

import base64
import json
import math

import httpx
import pytest

from fakes import InMemoryBackend
from vesper.capabilities.actions import kaggle as run_action
from vesper.capabilities.actions.filesystem import PlanError
from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.tools import kaggle
from vesper.core import alarms, kagglewords, trainlog
from vesper.memory import kaggleruns
from vesper.safety.undo import RemoteEffectUnclear

PUBLIC = "93.184.216.34"
LEGACY = "0123456789abcdef0123456789abcdef"


# ------------------------------------------------------------------ the log reader
HF_LOG = "\n".join(
    [
        "{'loss': 2.31, 'grad_norm': 1.9, 'learning_rate': 2e-05, 'epoch': 0.25}",
        "{'loss': 1.62, 'grad_norm': 1.4, 'learning_rate': 2e-05, 'epoch': 0.5}",
        "{'eval_loss': 1.71, 'eval_runtime': 3.2, 'epoch': 0.5}",
        "{'loss': 1.10, 'grad_norm': 1.1, 'learning_rate': 1e-05, 'epoch': 0.75}",
        "{'loss': 0.84, 'grad_norm': 0.9, 'learning_rate': 5e-06, 'epoch': 1.0}",
        "{'train_runtime': 412.3, 'train_samples_per_second': 9.7, 'train_loss': 1.47, "
        "'epoch': 1.0}",
    ]
)


def test_the_trainers_own_lines_become_a_curve_and_its_summary_line_is_left_out():
    reading = trainlog.read(HF_LOG)
    assert reading.train == [2.31, 1.62, 1.10, 0.84] and reading.eval == [1.71]
    assert reading.epoch == 1.0 and reading.verdict == "improving"
    assert reading.summary() == ("The training loss went from 2.31 to 0.84 (at epoch 1); "
                                 "evaluation loss 1.71, still improving.")  # fmt: skip


def test_keras_and_plain_prints_are_read_too():
    keras = "\n".join(f"Epoch {i}/5\n100/100 - 3s - loss: {v} - accuracy: 0.8 - val_loss: {v + 0.1}"
                      for i, v in enumerate([0.9, 0.7, 0.5, 0.45, 0.44], start=1))  # fmt: skip
    reading = trainlog.read(keras)
    assert reading.train == [0.9, 0.7, 0.5, 0.45, 0.44] and len(reading.eval) == 5
    plain = "step 10 loss=3.2\nstep 20 loss=2.9\nstep 30 train_loss 2.4\nstep 40 loss: 2.1"
    reading = trainlog.read(plain)
    assert reading.train == [3.2, 2.9, 2.4, 2.1] and reading.step == 40


def test_kaggles_log_wrapper_is_unwrapped():
    wrapped = json.dumps([
        {"stream_name": "stdout", "time": 1.2, "data": "loss: 1.0\n"},
        {"stream_name": "stdout", "time": 2.4, "data": "loss: 0.5\n"},
    ])  # fmt: skip
    assert trainlog.read(wrapped).train == [1.0, 0.5]


@pytest.mark.parametrize(("losses", "verdict"), [
    ([2.0, 1.5, 1.2, 1.0, 0.9, 0.8, 0.7, 0.6, 0.5, 0.4], "improving"),
    ([2.0, 1.0, 0.8, 0.7, 0.7, 0.7, 0.701, 0.7, 0.702, 0.7], "plateau"),
    ([2.0, 1.0, 0.5, 0.4, 0.4, 0.5, 0.7, 0.9, 1.2, 1.5], "diverging"),
    ([2.0, 1.0], "too few"),
])  # fmt: skip
def test_the_verdict_by_rules(losses, verdict):
    assert trainlog.read("\n".join(f"loss: {v}" for v in losses)).verdict == verdict


def test_a_nan_loss_is_found_with_its_line():
    reading = trainlog.read("loss: 1.2\nloss: 0.9\nloss: nan\nloss: nan")
    assert reading.verdict == "nan" and reading.nan_line == 3
    assert "NaN or infinite at line 3" in reading.summary()
    assert math.isnan(reading.train[-1])
    assert trainlog.read("nothing to see").verdict == "no loss"


# ------------------------------------------------------------------ the words
@pytest.mark.parametrize(("words", "asked"), [
    ("train finetune.ipynb on kaggle with a T4", True), ("run D:\\work\\train.py on kaggle", True),
    ("launch my notebook on kaggle", True), ("run a kaggle competition analysis", False),
    ("start training on kaggle", False), ("run the tests in this repo", False),
])  # fmt: skip
def test_a_run_is_asked_for_with_kaggle_and_a_notebook(words, asked):
    assert (kagglewords.run_asked(words) is not None) is asked


@pytest.mark.parametrize(("words", "asked", "name"), [
    ("how's my training run doing?", True, ""), ("is my kaggle run done", True, ""),
    ("status of my kaggle job", True, ""), ("what's the loss of my run", True, ""),
    ("how's my finetune run doing", True, "finetune"),
    ("is my lora-sweep training run finished", True, "lora-sweep"),
    ("how's my job interview going", False, ""), ("how's the job market", False, ""),
])  # fmt: skip
def test_how_a_run_is_doing_is_asked_with_whose_run_it_is(words, asked, name):
    assert (kagglewords.status_asked(words) is not None) is asked
    assert kagglewords.run_name(words) == name


@pytest.mark.parametrize(("words", "asked"), [
    ("how much gpu time do i have left on kaggle", True), ("kaggle quota", True),
    ("how many gpu hours do i have left", True), ("how much time do i have left", False),
    ("how much battery do i have left", False),
])  # fmt: skip
def test_the_quota_is_asked_for_by_name(words, asked):
    assert (kagglewords.quota_asked(words) is not None) is asked


@pytest.mark.parametrize(("words", "chip"), [
    ("train x.ipynb on kaggle with a T4", "t4"), ("on a p100 please", "p100"),
    ("run it on the cpu", "cpu"), ("without a gpu", "cpu"), ("train it on kaggle", "gpu"),
])  # fmt: skip
def test_the_accelerator_the_words_ask_for(words, chip):
    assert kagglewords.accelerator(words) == chip


# ------------------------------------------------------------------ a recorded Kaggle
class Kaggle:
    """Answers like api.kaggle.com by method name, and keeps every request it was sent."""

    def __init__(self, **answers):
        self.answers = {
            "GetAcceleratorQuotaStatistics": {"quotaRefreshTime": "2026-10-17T00:00:00Z",
                                              "gpuQuota": {"timeUsed": "26820s",
                                                           "totalTimeAllowed": "108000s"}},
            "SaveKernel": {"ref": "/code/ada/finetune-run", "url": "https://www.kaggle.com/code/ada/finetune-run",
                           "versionNumber": 3, "error": None},
            "GetKernelSessionStatus": {"status": "RUNNING"},
            "ListKernelSessionOutput": {"files": [{"fileName": "model.safetensors", "url": "x"}],
                                        "log": "loss: 2.0\nloss: 1.5\nloss: 1.2\nloss: 0.9\n"},
        }  # fmt: skip
        self.answers.update(answers)
        self.requests: list[httpx.Request] = []

    def client(self):
        def answer(request):
            self.requests.append(request)
            method = request.url.path.rsplit("/", 1)[-1]
            found = self.answers.get(method)
            if isinstance(found, int):
                return httpx.Response(found, json={"code": found})
            return httpx.Response(200, json=found or {})

        return httpx.Client(transport=httpx.MockTransport(answer), follow_redirects=False)

    def sent(self, method):
        return [json.loads(r.content) for r in self.requests if r.url.path.endswith("/" + method)]


@pytest.fixture
def account(monkeypatch):
    from vesper.safety.secrets import SecretsVault

    store = SecretsVault(InMemoryBackend())
    store.set("kaggle_username", "ada")
    store.set("kaggle_key", LEGACY)
    service = Kaggle()
    monkeypatch.setattr(kaggle, "vault_factory", lambda: store)
    monkeypatch.setattr(kaggle, "client_factory", service.client)
    monkeypatch.setattr(kaggle, "resolver", lambda host, port: [PUBLIC])
    service.vault = store
    return service


@pytest.fixture
def undo(tmp_path):
    """The journal a run is applied through (W03: the start is written down before the call)."""
    from vesper.safety.undo import UndoJournal

    with UndoJournal(tmp_path / "undo", trash=lambda path: None) as journal:
        yield journal


def test_the_calls_are_kaggles_own_with_the_legacy_key_as_basic(account):
    with kaggle.session() as session:
        session.call("GetKernelSessionStatus", {"userName": "ada", "kernelSlug": "x"})
    request = account.requests[0]
    assert str(request.url) == f"{kaggle.API}/kernels.KernelsApiService/GetKernelSessionStatus"
    assert request.method == "POST"
    assert request.headers["authorization"] == "Basic " + base64.b64encode(
        f"ada:{LEGACY}".encode()).decode()  # fmt: skip


def test_a_newer_api_token_goes_as_a_bearer(account):
    account.vault.set("kaggle_key", "KGAT_not_a_legacy_key_0000")
    with kaggle.session() as session:
        session.call("GetAcceleratorQuotaStatistics", {})
    assert account.requests[0].headers["authorization"] == "Bearer KGAT_not_a_legacy_key_0000"


def test_no_sign_in_says_how_to_add_it(monkeypatch):
    from vesper.safety.secrets import SecretsVault

    monkeypatch.setattr(kaggle, "vault_factory", lambda: SecretsVault(InMemoryBackend()))
    with pytest.raises(PreconditionError, match="vesper secrets set kaggle_username"):
        kaggle.session()


def test_a_refused_sign_in_is_said_in_words(account):
    account.answers["GetAcceleratorQuotaStatistics"] = 401
    with pytest.raises(PreconditionError, match="Kaggle refused the sign-in"):
        kaggle.quota()


def test_the_quota_in_hours(account):
    found = kaggle.quota()
    assert (found["used_hours"], found["allowed_hours"], found["left_hours"]) == (7.45, 30.0, 22.55)
    assert found["said"].startswith("You have 22.55 of 30.0 GPU hours left on Kaggle this week")


# ------------------------------------------------------------------ starting a run
def notebook(tmp_path, name="finetune.ipynb", source=None, meta=None):
    cells = [{"cell_type": "code", "source": source or ["import torch\n", "print('loss: 1.0')"],
              "outputs": [{"output_type": "stream", "text": ["old output"]}],
              "execution_count": 7},
             {"cell_type": "markdown", "source": ["# Fine-tune\n"]}]  # fmt: skip
    path = tmp_path / name
    path.write_text(json.dumps({"cells": cells, "metadata": {}, "nbformat": 4}), encoding="utf-8")
    if meta is not None:
        (tmp_path / "kernel-metadata.json").write_text(json.dumps(meta), encoding="utf-8")
    return path


def test_the_plan_sends_the_notebook_as_kaggles_client_does(account, tmp_path):
    path = notebook(tmp_path)
    plan = run_action.run.plan(source=str(path), accelerator="t4")
    body = plan.body
    assert body["slug"] == "ada/finetune" and body["newTitle"] == "finetune"
    assert body["isPrivate"] is True and body["enableGpu"] is True
    assert body["machineShape"] == "NvidiaTeslaT4" and body["kernelType"] == "notebook"
    sent = json.loads(body["text"])
    assert sent["cells"][0]["outputs"] == [] and sent["cells"][0]["source"] == (
        "import torch\nprint('loss: 1.0')")  # fmt: skip
    shown = plan.changes[0].describe()
    assert shown.startswith("run finetune.ipynb (2 cells) privately on Kaggle as ada/finetune")
    assert "a T4 GPU" in shown and "22.55 GPU hours left" in shown


def test_metadata_beside_it_is_used_and_a_public_one_refused(account, tmp_path):
    meta = {"id": "ada/lora-sweep", "title": "lora sweep", "dataset_sources": ["ada/corpus"],
            "enable_internet": False}  # fmt: skip
    path = notebook(tmp_path, meta=meta)
    plan = run_action.run.plan(source=str(path), accelerator="cpu")
    assert plan.body["slug"] == "ada/lora-sweep"
    assert plan.body["datasetDataSources"] == ["ada/corpus"]
    assert plan.body["enableInternet"] is False and plan.body["enableGpu"] is False
    notebook(tmp_path, meta={"id": "ada/lora-sweep", "is_private": False})
    with pytest.raises(PlanError, match="private only"):
        run_action.run.plan(source=str(path))
    notebook(tmp_path, meta={"id": "someone/else"})
    with pytest.raises(PlanError, match="not under your Kaggle account"):
        run_action.run.plan(source=str(path))


def test_a_key_in_the_notebook_never_leaves(account, tmp_path):
    path = notebook(tmp_path, source=['HF_TOKEN = "hf_abcdefghijklmnopqrstuvwxyz0123456789"\n'])
    with pytest.raises(PlanError, match="Kaggle's own Secrets"):
        run_action.run.plan(source=str(path))
    assert account.requests == []  # nothing was sent, not even the quota question


@pytest.mark.parametrize(("source", "problem"), [
    ("finetune.ipynb", "not a full path"), ("C:/no/such/file.ipynb", "does not exist"),
])  # fmt: skip
def test_what_is_never_run(account, source, problem):
    with pytest.raises(PlanError, match=problem):
        run_action.run.plan(source=source)


def test_a_wrong_file_type_and_too_little_gpu_are_refused(account, tmp_path):
    text = tmp_path / "notes.txt"
    text.write_text("hello", encoding="utf-8")
    with pytest.raises(PlanError, match="notebooks"):
        run_action.run.plan(source=str(text))
    nearly_spent = {"timeUsed": "107000s", "totalTimeAllowed": "108000s"}
    account.answers["GetAcceleratorQuotaStatistics"] = {"gpuQuota": nearly_spent}
    with pytest.raises(PlanError, match="GPU hours are left"):
        run_action.run.plan(source=str(notebook(tmp_path)))
    assert (
        run_action.run.plan(source=str(notebook(tmp_path)), accelerator="cpu").body["enableGpu"]
        is False
    )


def test_a_script_runs_as_a_script(account, tmp_path):
    script = tmp_path / "train_model.py"
    script.write_text("print('loss: 1.0')\n", encoding="utf-8")
    plan = run_action.run.plan(source=str(script))
    assert plan.body["kernelType"] == "script" and plan.body["text"] == "print('loss: 1.0')\n"
    assert plan.body["slug"] == "ada/train-model"


def test_applying_starts_it_once_and_records_it(account, tmp_path, undo):
    plan = run_action.run.plan(source=str(notebook(tmp_path)))
    result = run_action.run.apply(plan, journal=undo, trace_id="t1")
    (started,) = result["started"]
    assert (
        started["url"] == "https://www.kaggle.com/code/ada/finetune-run" and started["version"] == 3
    )
    assert account.sent("SaveKernel") == [plan.body]
    with kaggleruns.RunStore() as store:
        run = store.get(started["run_id"])
    assert run.ref == "ada/finetune" and run.trace_id == "t1" and run.active
    assert kaggleruns.run_ids_in([json.dumps(result)]) == [started["run_id"]]


def test_kaggle_refusing_it_starts_nothing(account, tmp_path, undo):
    plan = run_action.run.plan(source=str(notebook(tmp_path)))
    account.answers["SaveKernel"] = {"error": "Notebook not found"}
    result = run_action.run.apply(plan, journal=undo, trace_id="t1")
    assert result["started"] == [] and result["skipped"][0]["reason"] == "Notebook not found"
    assert kaggleruns.open_if_any() is None


def test_a_start_is_written_down_before_the_call_and_never_taken_back(account, tmp_path, undo):
    """W03: the journal's remote table holds the start, so after a stop recovery knows whether
    Kaggle accepted it; vesper cannot stop a run, so ``vesper undo`` offers nothing."""
    plan = run_action.run.plan(source=str(notebook(tmp_path)))
    run_action.run.apply(plan, journal=undo, trace_id="t1")
    (entry,) = undo.remote_entries("t1")
    assert entry.service == "kaggle" and entry.status == "done" and not entry.reversible
    assert entry.resource == "ada/finetune" and entry.after_state["version"] == 3
    assert "text" not in entry.after_state  # never the notebook's code
    assert undo.plan("t1") == []


def test_a_start_kaggle_refused_is_recorded_as_not_made(account, tmp_path, undo):
    plan = run_action.run.plan(source=str(notebook(tmp_path)))
    account.answers["SaveKernel"] = {"error": "Notebook not found"}
    run_action.run.apply(plan, journal=undo, trace_id="t1")
    (entry,) = undo.remote_entries("t1")
    assert entry.status == "failed"


def test_a_start_lost_to_the_network_is_unclear_not_reported_as_skipped(
    account, tmp_path, undo, monkeypatch
):
    plan = run_action.run.plan(source=str(notebook(tmp_path)))

    def lost_client():
        def lose(request):
            raise httpx.ConnectError("connection lost after send", request=request)

        return httpx.Client(transport=httpx.MockTransport(lose), follow_redirects=False)

    monkeypatch.setattr(kaggle, "client_factory", lost_client)
    with pytest.raises(RemoteEffectUnclear, match="cannot tell"):
        run_action.run.apply(plan, journal=undo, trace_id="t1")
    (entry,) = undo.remote_entries("t1")
    assert entry.status == "pending"


def test_recovery_records_an_accepted_start_once(account, tmp_path, undo):
    result = run_action.run.apply(run_action.run.plan(source=str(notebook(tmp_path))),
                                  journal=undo, trace_id="t1")  # fmt: skip
    (entry,) = undo.remote_entries("t1")
    assert run_action.record_recovered(entry, "t1") is False  # apply recorded it
    with kaggleruns.RunStore() as store:
        store.remove([result["started"][0]["run_id"]])  # as if the stop came before it did
    assert run_action.record_recovered(entry, "t1") is True
    assert run_action.record_recovered(entry, "t1") is False
    with kaggleruns.RunStore() as store:
        (run,) = store.all()
    assert run.trace_id == "t1" and run.ref == "ada/finetune" and run.title == "finetune"


# ------------------------------------------------------------------ how a run is doing
def started(store, title="finetune", slug="finetune"):
    return store.add(owner="ada", slug=slug, version=1, title=title, source=f"{slug}.ipynb",
                     accelerator="t4", url=kaggle.page("ada", slug))  # fmt: skip


def test_the_status_of_the_latest_run_or_the_one_named(account):
    with kaggleruns.RunStore() as store:
        started(store, "finetune", "finetune")
        started(store, "lora sweep", "lora-sweep")
    latest = kaggle.status()
    assert latest["ref"] == "ada/lora-sweep" and latest["status"] == "running"
    assert latest["said"].startswith("Your Kaggle run lora sweep is running (")
    assert "The training loss went from 2 to 0.9" in latest["said"]
    named = kaggle.status(run="finetune")
    assert named["ref"] == "ada/finetune" and named["outputs"] == ["model.safetensors"]
    with pytest.raises(PreconditionError, match="no Kaggle run called"):
        kaggle.status(run="nonexistent")


def test_no_run_yet_says_how_to_start_one(account):
    with pytest.raises(PreconditionError, match="has not started a Kaggle run yet"):
        kaggle.status()


def test_a_failed_run_says_what_kaggle_said(account):
    with kaggleruns.RunStore() as store:
        started(store)
    failed = {"status": "ERROR", "failureMessage": "CUDA out of memory\nmore"}
    account.answers["GetKernelSessionStatus"] = failed
    found = kaggle.status()
    assert found["status"] == "error" and "Kaggle says: CUDA out of memory" in found["said"]
    with kaggleruns.RunStore() as store:
        assert store.latest().ended_at is not None and not store.latest().active


# ------------------------------------------------------------------ the checks
def test_the_checks(account, tmp_path, undo):
    from vesper.verify.checks.kaggle import (
        kaggle_quota_holds,
        kaggle_run_started,
        kaggle_status_holds,
    )

    result = run_action.run.apply(run_action.run.plan(source=str(notebook(tmp_path))),
                                  journal=undo, trace_id="t")  # fmt: skip
    assert kaggle_run_started(result, {}, None).passed
    bad = {**result, "started": [{**result["started"][0], "url": "https://evil.example/x"}]}
    assert not kaggle_run_started(bad, {}, None).passed
    status = kaggle.status()
    assert kaggle_status_holds(status, {}, None).passed
    assert not kaggle_status_holds({**status, "status": "exploded"}, {}, None).passed
    quota = kaggle.quota()
    assert kaggle_quota_holds(quota, {}, None).passed
    assert not kaggle_quota_holds({**quota, "left_hours": 29.0}, {}, None).passed


# ------------------------------------------------------------------ the run alarm
class Told:
    def __init__(self):
        self.shown, self.said, self.rows = [], [], []

    def alarm(self, account, **kw):
        return alarms.KaggleRunAlarm(
            show=lambda t, b: self.shown.append(b), say=self.said.append,
            trace=self.rows.append, session=kaggle.session, **kw,
        )  # fmt: skip


def test_nothing_is_read_from_kaggle_while_no_run_is_going(account):
    told = Told()
    assert told.alarm(account).check() == [] and account.requests == []
    with kaggleruns.RunStore() as store:
        run_id = started(store)
        store.record_status(run_id, "complete")
    assert told.alarm(account).check() == [] and account.requests == []


def test_a_finished_run_is_said_once_with_its_loss(account):
    with kaggleruns.RunStore() as store:
        started(store)
    account.answers["GetKernelSessionStatus"] = {"status": "COMPLETE"}
    told = Told()
    (said,) = told.alarm(account).check()
    assert said.startswith("Your Kaggle run finetune finished after")
    assert "The training loss went from 2 to 0.9, still improving." in said
    assert told.said == [said] and told.rows[0].executed == "maintenance.kaggle_alert"
    assert "finetune" not in json.dumps(told.rows[0].params_json)
    assert told.alarm(account).check() == []  # once: claimed in the registry


def test_two_front_doors_say_an_end_once(account):
    with kaggleruns.RunStore() as store:
        run_id = started(store)
    account.answers["GetKernelSessionStatus"] = {"status": "COMPLETE"}
    first, second = Told(), Told()
    assert len(first.alarm(account).check()) == 1
    with kaggleruns.RunStore() as store:  # the second looked before the first's status landed
        store.record_status(run_id, "running")
    assert second.alarm(account).check() == []


def test_a_nan_loss_while_it_runs_is_said_once(account):
    with kaggleruns.RunStore() as store:
        started(store)
    account.answers["ListKernelSessionOutput"] = {"log": "loss: 1.0\nloss: nan\n"}
    told = Told()
    watch = told.alarm(account)
    (said,) = watch.check()
    assert "the loss went NaN or infinite" in said
    watch._log_checked.clear()
    assert watch.check() == []


def test_switched_off_or_signed_out_it_says_nothing(account, monkeypatch):
    with kaggleruns.RunStore() as store:
        started(store)
    account.answers["GetKernelSessionStatus"] = {"status": "COMPLETE"}
    told = Told()
    assert told.alarm(account, settings=lambda: {"enabled": False, "voice": True}).check() == []

    def signed_out():
        raise PreconditionError("vesper is not signed in to Kaggle")

    quiet = alarms.KaggleRunAlarm(show=lambda t, b: told.shown.append(b), session=signed_out)
    assert quiet.check() == [] and told.shown == []


def test_a_private_run_title_is_never_said(account):
    with kaggleruns.RunStore() as store:
        started(store, title="my divorce lawyer notes", slug="notes")
    account.answers["GetKernelSessionStatus"] = {"status": "ERROR", "failureMessage": "boom"}
    (said,) = Told().alarm(account).check()
    assert said.startswith("Your Kaggle run failed after") and "divorce" not in said


# ------------------------------------------------------------------ forget, briefing, command
def test_forget_reaches_the_run_it_started(account, tmp_path, undo):
    from vesper.safety.derived import remove_all, stores

    result = run_action.run.apply(run_action.run.plan(source=str(notebook(tmp_path))),
                                  journal=undo, trace_id="t")  # fmt: skip
    removed = remove_all(stores(), [json.dumps(result)], None)
    assert removed == {"Kaggle runs it started": 1}
    with kaggleruns.RunStore() as store:
        assert store.all() == []


def test_the_morning_briefing_says_the_runs(account):
    from datetime import datetime

    from vesper.core import morning

    with kaggleruns.RunStore() as store:
        started(store, "finetune", "finetune")
        done = started(store, "lora sweep", "lora-sweep")
        store.record_status(done, "complete")
    day = morning.gather(datetime.now(), session_factory=lambda: None, reminders=lambda: None,
                         offline=True, runs=lambda: kaggleruns.RunStore())  # fmt: skip
    said = morning.compose(day)
    assert "Your Kaggle run lora sweep finished." in said
    assert "One Kaggle run is still running." in said
    assert day.as_counts()["runs_active"] == 1


def test_vesper_kaggle_lists_runs_and_switches_alerts(account, capsys):
    from vesper.cli.main import main

    assert main(["kaggle"]) == 0
    assert "has started no Kaggle run" in capsys.readouterr().out
    with kaggleruns.RunStore() as store:
        started(store)
    assert main(["kaggle", "runs"]) == 0
    assert "finetune  [started, t4]" in capsys.readouterr().out
    assert main(["kaggle", "alerts", "off"]) == 0
    assert alarms.read_kaggle_alerts()["enabled"] is False
    assert main(["kaggle", "alerts", "on", "--voice", "off"]) == 0
    assert alarms.read_kaggle_alerts() == {"enabled": True, "voice": False}


def test_a_spoken_question_hears_the_answer_not_the_screen(account):
    from vesper.core.voice import spoken_result

    with kaggleruns.RunStore() as store:
        started(store)
    found = kaggle.status()
    assert spoken_result(found) == found["said"]
    assert spoken_result({"said": "  "}) == ""
