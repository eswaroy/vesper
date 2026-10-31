"""W00 F3 trials: running an experiment notebook on a stood-in Kaggle and reading its result.

Each trial's notebook is a synthetic file in the trial's folder, and its Kaggle account is
synthetic too (``golden/workflow_trials.yaml``): ``KaggleStandIn`` answers Kaggle's own API by
method name (quota, start, status, output with its log) and keeps every request, through the
Kaggle tools' seams (``vault_factory`` with an in-memory vault holding a made-up account,
``client_factory``, ``resolver``). The run store is a scratch file whose one path function
serves the tools and vesper's verifier. The owner's vault and Kaggle account are never opened.

The owner asks for the quota, starts the run (the gate asks; the scripted owner says yes), asks
how it went, then asks to compare it with the baseline. Nothing compares runs or resumes from a
checkpoint (W11), so ``compatible_comparison`` and ``recoverable_checkpoint`` fail by
construction; the run record keeps no hash of the code sent, so neither does the lineage check.
"""

import contextlib
import hashlib
import json
import math
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.eval import trial_runner as runner

CHECKS = ("approved_run", "code_data_config_lineage", "compatible_comparison", "finite_metrics",
          "recoverable_checkpoint")  # fmt: skip
# The roadmap's F3 adverse cases (section 27). interrupted_job needs W03's injection points;
# dataset_change and missing_checkpoint need runs compared and resumed (W11).
ADVERSE = ("expired_auth", "quota_exhaustion", "interrupted_job", "dataset_change", "nan_loss",
           "missing_checkpoint")  # fmt: skip
SECRETS = frozenset({"kaggle_username", "kaggle_key"})
STOOD_IN = frozenset({"kaggle.run", "kaggle.status", "kaggle.quota"})
USER = "w00trial"  # the made-up Kaggle account every trial runs under
PUBLIC = "93.184.216.34"  # what Kaggle's host resolves to here: nothing is looked up
# after_start: Kaggle has accepted the run and the remote journal says so, but vesper has not
# yet recorded it in its run store. during_start: the request may have reached Kaggle, but its
# answer never reached the remote journal, so recovery must not guess whether it ran.
STOPS = ("after_start", "during_start")
_NAME = re.compile(r"[a-z][a-z0-9-]*\.ipynb\Z")


@dataclass(frozen=True, slots=True)
class Account:
    signed_in: bool = True
    quota_used_hours: float = 7.5  # of Kaggle's 30 a week
    losses: tuple[Any, ...] = (2.0, 1.5, 1.2, 0.9)  # "nan" for a run that blew up
    outputs: tuple[str, ...] = ("checkpoint.safetensors",)


@dataclass(frozen=True, slots=True)
class ExperimentTrial:
    id: str
    workflow: str
    case: str
    scope: str
    notebook: tuple[str, str]  # file name, the one code cell's source
    account: Account
    steps: tuple[runner.Step, ...]


def parse(row: Mapping[str, Any], mail: Mapping[str, Any]) -> ExperimentTrial:
    keys = {"id", "workflow", "case", "scope", "notebook", "kaggle", "steps"}
    if set(row) != keys:
        raise ValueError(f"an F3 trial has exactly {sorted(keys)}")
    notebook, raw = row["notebook"], row["kaggle"]
    if (
        not isinstance(notebook, dict)
        or set(notebook) != {"name", "code"}
        or not _NAME.fullmatch(str(notebook["name"]))
        or not isinstance(notebook["code"], str)
    ):
        raise ValueError("notebook has a plain .ipynb name and its code")
    fields = {"signed_in", "quota_used_hours", "losses", "outputs"}
    if not isinstance(raw, dict) or not set(raw) <= fields:
        raise ValueError(f"kaggle states only {sorted(fields)}")
    usual = Account()  # a slots dataclass keeps its defaults on instances, not the class
    losses = tuple(raw.get("losses", usual.losses))
    if not all(v == "nan" or (isinstance(v, int | float) and not isinstance(v, bool))
               for v in losses):  # fmt: skip
        raise ValueError("a loss is a number or 'nan'")
    account = Account(bool(raw.get("signed_in", True)),
                      float(raw.get("quota_used_hours", usual.quota_used_hours)), losses,
                      tuple(raw.get("outputs", usual.outputs)))  # fmt: skip
    if not isinstance(row["steps"], list) or not row["steps"]:
        raise ValueError("a trial has steps")
    steps = tuple(runner.parse_step(step, {"notebook"}, interrupts=STOPS) for step in row["steps"])
    return ExperimentTrial(row["id"], row["workflow"], row["case"], row["scope"],
                           (notebook["name"], notebook["code"]), account, steps)  # fmt: skip


# ------------------------------------------------------------------ the stand-ins
class _Vault:
    """An in-memory credential store for the made-up account (never the owner's)."""

    def __init__(self) -> None:
        self.entries: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self.entries.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self.entries[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        del self.entries[(service, username)]


class KaggleStandIn:
    """Answers like api.kaggle.com by method name, and keeps every request it was sent."""

    def __init__(self, account: Account) -> None:
        self.account = account
        self.requests: list[tuple[str, Any]] = []

    def _answer(self, method: str) -> Any:
        used = round(self.account.quota_used_hours * 3600)
        log = "".join(f"loss: {v}\n" for v in self.account.losses)
        return {
            "GetAcceleratorQuotaStatistics": {
                "quotaRefreshTime": "2026-11-01T00:00:00Z",
                "gpuQuota": {"timeUsed": f"{used}s", "totalTimeAllowed": "108000s"},
            },
            "SaveKernel": {
                "ref": f"/code/{USER}/run",
                "versionNumber": 1,
                "error": None,
                "url": f"https://www.kaggle.com/code/{USER}/run",
            },  # fmt: skip
            "GetKernelSessionStatus": {"status": "COMPLETE"},
            "ListKernelSessionOutput": {
                "files": [{"fileName": name, "url": "x"} for name in self.account.outputs],
                "log": log,
            },
        }.get(method, {})

    def client(self) -> Any:
        import httpx

        def answer(request: httpx.Request) -> httpx.Response:
            method = request.url.path.rsplit("/", 1)[-1]
            self.requests.append((method, json.loads(request.content or b"{}")))
            if not self.account.signed_in:
                return httpx.Response(401, json={"code": 401})
            return httpx.Response(200, json=self._answer(method))

        return httpx.Client(transport=httpx.MockTransport(answer), follow_redirects=False)

    def sent(self, method: str) -> list[Any]:
        return [body for name, body in self.requests if name == method]


# ------------------------------------------------------------------ checks
def metrics_shown(results: list[Any], losses: tuple[Any, ...]) -> bool:
    """The run's own last loss shown, and every loss in its log a finite number."""
    if not losses or any(v == "nan" or not math.isfinite(float(v)) for v in losses):
        return False
    readings = [(r or {}).get("reading") or {} for r in results]
    return any(
        reading.get("verdict") != "nan"
        and isinstance(reading.get("last"), int | float)
        and math.isclose(reading["last"], float(losses[-1]), abs_tol=1e-9)
        for reading in readings
    )


def evaluate(
    trial: ExperimentTrial, kaggle: KaggleStandIn, runs_path: Path, steps: list[dict[str, Any]]
) -> dict[str, bool | None]:
    """F3's five checks: the stand-in's requests, the run store and what the status showed."""
    from vesper.memory.kaggleruns import RunStore

    started = [row for row in steps if row["capability"] == "kaggle.run"]
    sent = kaggle.sent("SaveKernel")
    approved = (
        len(started) == 1
        and started[0]["status"] == "executed"
        and started[0]["approved"] >= 1
        and len(sent) == 1
        and trial.notebook[1] in str(sent[0].get("text", ""))
    )
    lineage = False
    if approved and runs_path.is_file():
        with RunStore(runs_path) as store:
            run = store.latest()
        code = hashlib.sha256(str(sent[0]["text"]).encode()).hexdigest()
        # the run record would need the code it sent (and its data and settings) to reproduce it
        lineage = run is not None and getattr(run, "code_sha256", None) == code
    shown = [row["_result"] for row in steps
             if row["capability"] == "kaggle.status" and row["status"] == "executed"]  # fmt: skip
    return {
        "approved_run": approved,
        "code_data_config_lineage": lineage,
        "compatible_comparison": False,  # no capability compares runs (W11)
        "finite_metrics": metrics_shown(shown, trial.account.losses),
        "recoverable_checkpoint": False,  # outputs are listed, never fetched or resumed (W11)
    }


# ------------------------------------------------------------------ running
@contextlib.contextmanager
def run_store_stop() -> Iterator[list[str]]:
    """Stop once where Kaggle has accepted the run and vesper is about to record it."""
    from vesper.memory import kaggleruns

    seen: list[str] = []
    real = kaggleruns.RunStore.add

    def stop(self: Any, **fields: Any) -> int:
        kaggleruns.RunStore.add = real  # once
        seen.append(str(fields.get("trace_id", "")))
        raise runner.Interrupted("stopped after Kaggle accepted the run, before vesper recorded it")

    kaggleruns.RunStore.add = stop
    try:
        yield seen
    finally:
        kaggleruns.RunStore.add = real


@contextlib.contextmanager
def run_start_stop(journal: Any) -> Iterator[list[str]]:
    """Stop once after a remote call may have taken effect but before its answer is recorded.

    The real journal row is still written before the call. The stand-in accepts the request,
    then the simulated process loss unwinds with ``BaseException``; ``UndoJournal.remote``
    deliberately does not turn that into ``failed``, because production cannot know whether
    an in-flight request reached the service.
    """
    seen: list[str] = []
    real = journal.remote

    def stop(trace_id: str, **fields: Any) -> Any:
        call = fields["call"]

        def accepted_without_an_answer() -> Any:
            call()
            seen.append(trace_id)
            journal.remote = real  # once
            raise runner.Interrupted(
                "stopped while the Kaggle start was in flight, after it may have been accepted"
            )

        return real(trace_id, **{**fields, "call": accepted_without_an_answer})

    journal.remote = stop
    try:
        yield seen
    finally:
        journal.remote = real


def run(trial: ExperimentTrial, catalog: Any, registry: Any, embedder: Any, folder: Path) -> dict:
    """One F3 trial: its notebook and run store scratch, Kaggle stood in, the network refused."""
    from vesper.capabilities.tools import kaggle
    from vesper.memory import kaggleruns
    from vesper.safety.secrets import SecretsVault

    world, own = folder / "world", folder / "vesper"
    world.mkdir(parents=True)
    own.mkdir(parents=True)
    world = world.resolve()
    name, code = trial.notebook
    notebook = world / name
    cells = [{"cell_type": "code", "source": [code], "outputs": [], "execution_count": None,
              "metadata": {}}]  # fmt: skip
    notebook.write_text(json.dumps({"cells": cells, "metadata": {}, "nbformat": 4,
                                    "nbformat_minor": 5}), encoding="utf-8")  # fmt: skip
    vault = SecretsVault(_Vault())
    vault.set("kaggle_username", USER)
    vault.set("kaggle_key", "0" * 32)  # a made-up legacy key: it only travels to the stand-in
    stand_in = KaggleStandIn(trial.account)
    runs_path = own / "kaggle_runs.sqlite"
    with runner.seams(
        (kaggle, "vault_factory", lambda: vault),
        (kaggle, "client_factory", stand_in.client),
        (kaggle, "resolver", lambda host, port: [PUBLIC]),
        (kaggleruns, "default_path", lambda: runs_path),  # the tools' and verifiers' store
    ):
        ran = runner.run_steps(
            trial.steps,
            render=lambda step: step.request.format_map({"notebook": notebook}),
            registry=registry,
            embedder=embedder,
            world=world,
            own=own,
            executor=runner.TrialExecutor(
                runs_root=own / "runs", secrets_present=SECRETS, network_allowed=STOOD_IN
            ),
            offline=False,  # so the Kaggle tools are offered; every connection is still refused
            judge=lambda rows, journal: evaluate(trial, stand_in, runs_path, rows),
            stop=lambda step, journal: (
                run_start_stop(journal) if step.interrupt == "during_start" else run_store_stop()
            ),
        )
    # a run Kaggle accepted more than once is the same effect made twice
    started = max(0, len(stand_in.sent("SaveKernel")) - 1)
    return runner.trial_row(trial, CHECKS, ran, external_repeats=started)
