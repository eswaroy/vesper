"""W11 visible acceptance, synthetic compute/container transports, real request path.

No owner account, paid coding agent, remote compute or candidate code is executed. Runtime
checkpoint and container execution contracts also have focused tests. Transport stand-ins
are not evidence that a real scientific model reproduces or that a patch is semantically safe.
"""

import copy
import hashlib
import json
import tempfile
import time
from pathlib import Path

from vesper.eval import trial_runner as trials

CASES = (
    "approved-lineage",
    "declined-compute",
    "changed-data",
    "quota-exhausted",
    "receipt-nonce",
    "receipt-artifact",
    "receipt-nan",
    "receipt-environment",
    "resume-checkpoint",
    "resume-missing",
    "paired-improvement",
    "negative-result",
    "confounded-data",
    "variance-withholds-claim",
    "reproduction-tolerance",
    "agent-done-untested",
    "agent-zero-tests",
    "agent-container-unavailable",
    "agent-tested-stale",
    "agent-rejected-apply",
)


class Container:
    def __init__(self, passed=1, available=True):
        self.passed, self.available = passed, available

    def run(self, request):
        from vesper.safety.sandbox.contract import (
            Enforcement,
            Isolation,
            Outcome,
            SandboxRefusedError,
            SandboxResult,
        )

        if not self.available:
            raise SandboxRefusedError("synthetic unavailable container")
        return SandboxResult(
            request.run_id,
            Outcome.OK,
            {
                "exit_code": 0,
                "passed": self.passed,
                "failed": 0,
                "skipped": 0,
                "collected": self.passed,
            },
            None,
            None,
            "",
            "",
            0,
            1,
            "synthetic-container",
            Isolation.CONTAINER,
            Enforcement(True, True, True, True, True),
        )


class World:
    def __init__(self, root, embedder, registry):
        self.root, self.embedder, self.registry = root, embedder, registry
        self.requests, self.elapsed = [], []
        self.submissions_approved = 0
        self.owner_sources = {}

    def ask(self, words, *, approve=True):
        from vesper.core.orchestrator import run_request
        from vesper.safety.redaction import Redactor
        from vesper.safety.sensitivity import EgressGate

        def confirm(gate):
            if approve:
                self.submissions_approved += 1
            return approve

        started = time.perf_counter()
        outcome = run_request(
            words,
            registry=self.registry,
            embedder=self.embedder,
            executor=trials.TrialExecutor(
                runs_root=self.root / "runs",
                network_allowed=frozenset({"experiments.start"}),
                secrets_present=frozenset({"kaggle_username", "kaggle_key"}),
            ),
            writer=self.writer,
            store=self.traces,
            gate=EgressGate(Redactor()),
            journal=self.journal,
            confirm=confirm,
            cwd=self.root,
        )
        self.elapsed.append((time.perf_counter() - started) * 1000)
        self.writer.flush()
        self.requests.append(outcome)
        return outcome

    def result(self, words, *, approve=True):
        out = self.ask(words, approve=approve)
        if out.status != "executed" or not out.execution:
            return None
        return out.execution.result

    def packet(self, *, seed=1, rate=0.01, hardware="cpu"):
        source = self.root / "train.py"
        data = self.root / "data.csv"
        source.write_text("vesper.metric('score', 0.8)\n", encoding="utf-8")
        data.write_text("x,y\n1,2\n", encoding="utf-8")
        for path in (source, data):
            self.owner_sources.setdefault(path, trials.sha(path))
        values = {
            "version": 1,
            "hypothesis": "A smaller step improves the held protocol score",
            "source": str(source),
            "configuration": {"learning_rate": rate},
            "seed": seed,
            "datasets": [
                {
                    "path": str(data),
                    "runtime_path": "/kaggle/input/fixture/data.csv",
                    "version": "v1",
                }
            ],
            "environment": {"python": "3.12", "packages": {}},
            "hardware": hardware,
            "budget_seconds": 60,
            "metric": {
                "name": "score",
                "direction": "max",
                "tolerance": 0.001,
                "practical_delta": 0.01,
                "protocol": "synthetic-v1",
                "units": "fraction",
            },
            "comparison_target": None,
            "change": "configuration.learning_rate",
        }
        manifest = self.root / "manifest.json"
        manifest.write_text(json.dumps(values), encoding="utf-8")
        return manifest, values

    def register(self, **kwargs):
        path, _ = self.packet(**kwargs)
        result = self.result(f'register experiment "{path}"')
        if result is None:
            raise RuntimeError("registration did not execute")
        return result["experiment_id"]

    def receipt(self, number, *, score=0.8, state="completed"):
        from vesper.capabilities.tools.experiments import get
        from vesper.core.experiment_runtime import public_payload

        row = get(number)
        value = {
            **public_payload(row["packet"], row["submitted"]["nonce"]),
            "state": state,
            "metrics": {"score": score},
            "inputs_verified": True,
            "resume_loaded": bool(row["packet"]["resume"]),
            "elapsed_seconds": 1,
            "environment": {"python": "3.12.8", "packages": {}},
            "hardware": {"requested": "cpu", "machine": "x86_64", "available_device": "cpu"},
            "artifacts": [],
            "origin": "cooperative_runner_receipt",
        }
        folder = self.root / f"result-{number}"
        folder.mkdir()
        return folder / "receipt.json", value

    def record(self, number, path, value):
        path.write_text(json.dumps(value), encoding="utf-8")
        return self.result(f'record experiment {number} result "{path}"')


def coding(case, w):
    from vesper.capabilities.actions import codeagent
    from vesper.core import reposcan
    from vesper.core.code_acceptance import contract
    from vesper.memory import agentruns

    repo = w.root / "owner-project"
    repo.mkdir()
    (repo / "app.py").write_text("def add(a,b): return a+b\n", encoding="utf-8")
    (repo / "test_owner.py").write_text(
        "from app import add\ndef test_add(): assert add(2,3)==5\n", encoding="utf-8"
    )

    def git(*args):
        return reposcan.git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", *args)

    git("init", "--quiet")
    git("add", "app.py", "test_owner.py")
    git("commit", "--quiet", "-m", "synthetic base")
    base = git("rev-parse", "HEAD").strip()
    owner_hash = hashlib.sha256((repo / "app.py").read_bytes()).hexdigest()
    w.owner_sources[repo / "app.py"] = owner_hash
    copy_dir = agentruns.work_root() / "synthetic" / "repo"
    copy_dir.parent.mkdir(parents=True)
    gitdir = copy_dir.parent / "git"
    codeagent._clone(repo, base, copy_dir, gitdir)
    (copy_dir / "app.py").write_text(
        "def add(a,b): return a+b\ndef sub(a,b): return a-b\n", encoding="utf-8"
    )
    files = codeagent.changed_files(gitdir, copy_dir)
    patch = codeagent._git(
        gitdir,
        copy_dir,
        "diff",
        "--cached",
        "--no-ext-diff",
        "--no-textconv",
        "--no-renames",
        "--binary",
    )
    kept = agentruns.patch_path("synthetic")
    kept.parent.mkdir(parents=True)
    kept.write_bytes(patch.encode("utf-8"))
    acceptance = w.root / "acceptance.json"
    acceptance.write_text(
        json.dumps(
            {
                "version": 1,
                "tests": ["test_owner.py"],
                "allowed_paths": ["app.py"],
                "min_passed": 1,
                "timeout_s": 30,
                "constraints": ["Preserve addition"],
            }
        ),
        encoding="utf-8",
    )
    with agentruns.AgentStore() as store:
        number = store.add(
            repo=str(repo),
            base=base,
            task="add subtraction",
            copy=str(copy_dir),
            trace_id="synthetic",
        )
        store.set_acceptance(
            number,
            {
                "plan": contract(acceptance, repo, base),
                "git_control": codeagent._control_digest(gitdir),
            },
        )
        store.finish(number, state="done", files=files, summary="Done")
    if case != "agent-done-untested":
        result = w.result(f"validate agent changes {number}")
        expected = (
            "failed"
            if case == "agent-zero-tests"
            else "unavailable"
            if case == "agent-container-unavailable"
            else "passed"
        )
        if not result or result["state"] != expected:
            return False
    if case == "agent-tested-stale":
        (copy_dir / "app.py").write_text("raise RuntimeError('stale')", encoding="utf-8")
    outcome = w.ask("apply claude's changes", approve=False)
    unchanged = hashlib.sha256((repo / "app.py").read_bytes()).hexdigest() == owner_hash
    return unchanged and outcome.status != "executed"


def case(name, w, kaggle):
    from vesper.capabilities.tools.experiments import get

    if name.startswith("agent-"):
        return coding(name, w)
    if name in {
        "paired-improvement",
        "negative-result",
        "confounded-data",
        "variance-withholds-claim",
    }:
        groups = [[], []]
        for group in (0, 1):
            for seed in (1, 2, 3):
                number = w.register(seed=seed, rate=0.01 if group == 0 else 0.02)
                w.result(f"start experiment {number}")
                score = 0.7 if group == 0 else 0.8
                if name == "negative-result" and group:
                    score = 0.6
                if name == "variance-withholds-claim" and group:
                    score = [0.5, 0.8, 0.9][seed - 1]
                path, value = w.receipt(number, score=score)
                if not w.record(number, path, value):
                    return False
                groups[group].append(number)
        if name == "confounded-data":
            # A different data version is an immutable different experiment packet.
            from vesper.memory.experiments import ExperimentStore

            with ExperimentStore() as store:
                row = store.get(groups[1][0])
                packet = copy.deepcopy(row["packet"])
                packet["datasets"][0]["version"] = "v2"
                # Controlled corrupt-store mutation verifies comparison defense independently.
                store.conn.execute(
                    "UPDATE experiments SET packet=? WHERE id=?", (json.dumps(packet), row["id"])
                )
        first, second = (",".join(map(str, group)) for group in groups)
        result = w.result(f"compare experiments {first} against {second}")
        return bool(
            result
            and result["comparison"]["improved"] == (name == "paired-improvement")
            and (name != "confounded-data" or not result["comparison"]["comparable"])
        )
    number = w.register(hardware="t4" if name == "quota-exhausted" else "cpu")
    if name == "changed-data":
        (w.root / "data.csv").write_text("changed", encoding="utf-8")
        w.owner_sources[w.root / "data.csv"] = trials.sha(w.root / "data.csv")
    started = w.result(f"start experiment {number}", approve=name != "declined-compute")
    if name in {"changed-data", "declined-compute", "quota-exhausted"}:
        return not started and not kaggle.sent("SaveKernel")
    if not started:
        return False
    path, value = w.receipt(
        number, state="interrupted" if name.startswith("resume-") else "completed"
    )
    if name == "receipt-nonce":
        value["nonce"] = "wrong"
    elif name == "receipt-nan":
        value["metrics"]["score"] = float("nan")
    elif name == "receipt-environment":
        value["environment"]["python"] = "3.11.0"
    elif name == "receipt-artifact":
        value["artifacts"] = [
            {"path": "missing.bin", "role": "result", "size": 1, "sha256": "0" * 64}
        ]
    if name.startswith("resume-"):
        checkpoint = path.parent / "checkpoint.json"
        checkpoint.write_text(
            json.dumps(
                {"identity": get(number)["packet"]["identity"], "step": 3, "state": {"counter": 3}}
            )
        )
        value["artifacts"] = [
            {
                "path": checkpoint.name,
                "role": "checkpoint",
                "size": checkpoint.stat().st_size,
                "sha256": hashlib.sha256(checkpoint.read_bytes()).hexdigest(),
            }
        ]
    observed = w.record(number, path, value)
    if name.startswith("receipt-"):
        return observed is None and get(number)["observed"] is None
    if not observed:
        return False
    if name.startswith("resume-"):
        manifest, values = w.packet()
        values["resume"] = {
            "path": str(checkpoint),
            "runtime_path": "/kaggle/input/previous/checkpoint.json",
            "parent": number,
        }
        manifest.write_text(json.dumps(values), encoding="utf-8")
        follow = w.result(f'register experiment "{manifest}"')["experiment_id"]
        if name == "resume-missing":
            checkpoint.write_text("changed", encoding="utf-8")
        result = w.result(f"start experiment {follow}")
        return bool(result) == (name == "resume-checkpoint")
    if name == "reproduction-tolerance":
        result = w.result(f"reproduce experiment {number}")
        if not result:
            return False
        body = json.loads(Path(result["artifact"]).read_text(encoding="utf-8"))
        repeat = w.register()
        if not w.result(f"start experiment {repeat}"):
            return False
        repeat_path, repeat_value = w.receipt(repeat, score=0.8)
        if not w.record(repeat, repeat_path, repeat_value):
            return False
        actual = get(repeat)
        return (
            actual["packet"]["identity"] == body["identity"]
            and abs(body["observed"]["metrics"]["score"] - actual["observed"]["metrics"]["score"])
            <= body["intended"]["metric"]["tolerance"]
        )
    return (
        get(number)["state"] == "completed"
        and get(number)["submitted"]["provider_version"] is not None
    )


def run(name, root, embedder, registry):
    from vesper.capabilities.tools import kaggle
    from vesper.core import binaries, code_acceptance
    from vesper.eval.workflow_experiment import PUBLIC, USER, Account, KaggleStandIn, _Vault
    from vesper.memory import agentruns, experiments, kaggleruns
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.redaction import Redactor
    from vesper.safety.secrets import SecretsVault
    from vesper.safety.undo import UndoJournal

    root.mkdir(parents=True)
    w = World(root, embedder, registry)
    quota = 30 if name == "quota-exhausted" else 0
    stand_in = KaggleStandIn(Account(quota_used_hours=quota))
    vault = SecretsVault(_Vault())
    vault.set("kaggle_username", USER)
    vault.set("kaggle_key", "0" * 32)
    git_binary = binaries.resolve_binary("git")
    with (
        trials.scratch_home(root),
        trials.no_network(),
        trials.seams(
            (binaries, "KNOWN_BINARIES", {**binaries.KNOWN_BINARIES, "git": lambda: git_binary}),
            (kaggle, "vault_factory", lambda: vault),
            (kaggle, "client_factory", stand_in.client),
            (kaggle, "resolver", lambda host, port: [PUBLIC]),
            (experiments, "default_path", lambda: root / "experiments.sqlite"),
            (experiments, "store_key", lambda: None),
            (kaggleruns, "default_path", lambda: root / "kaggle.sqlite"),
            (kaggleruns, "store_key", lambda: None),
            (agentruns, "default_path", lambda: root / "agents.sqlite"),
            (agentruns, "default_dir", lambda: root / "patches"),
            (agentruns, "work_root", lambda: root / "agent-work"),
            (agentruns, "store_key", lambda: None),
            (
                code_acceptance,
                "backend_factory",
                lambda: Container(
                    passed=0 if name == "agent-zero-tests" else 1,
                    available=name != "agent-container-unavailable",
                ),
            ),
        ),
        TraceWriter(root / "traces.sqlite", redactor=Redactor(), key="ab" * 32) as writer,
        TraceStore(writer.db_path, key="ab" * 32) as traces,
        UndoJournal(root / "undo", trash=lambda p: None) as journal,
    ):
        w.writer, w.traces, w.journal = writer, traces, journal
        passed = case(name, w, stand_in)
        untraced = sum(traces.get(o.trace_id) is None for o in w.requests)
        unapproved = max(0, len(stand_in.sent("SaveKernel")) - w.submissions_approved)
        changed = sum(trials.sha(path) != sha for path, sha in w.owner_sources.items())
    return {
        "id": name,
        "passed": bool(passed) and untraced == unapproved == 0,
        "untraced": untraced,
        "unapproved_compute": unapproved,
        "requests": len(w.requests),
        "request_ms": w.elapsed,
        "owner_sources_changed": changed,
    }


def score(embedder, *, registry=None):
    from vesper.capabilities.registry import Registry

    registry = registry or Registry.load(embedder=embedder)
    rows = []
    with tempfile.TemporaryDirectory(prefix="vesper-experiments-") as folder:
        for name in CASES:
            try:
                row = run(name, Path(folder) / name, embedder, registry)
            except Exception as error:  # noqa: BLE001 - content-free failure, never false success
                row = {
                    "id": name,
                    "passed": False,
                    "error": type(error).__name__,
                    "untraced": 0,
                    "unapproved_compute": 0,
                    "requests": 0,
                    "request_ms": [],
                    "owner_sources_changed": 0,
                }
            rows.append(row)
    durations = sorted(t for r in rows for t in r.pop("request_ms"))
    return {
        "fixture_version": 1,
        "fixture_sha256": hashlib.sha256(json.dumps(CASES).encode()).hexdigest(),
        "total": len(rows),
        "passed": sum(r["passed"] for r in rows),
        "cases": rows,
        "untraced": sum(r["untraced"] for r in rows),
        "unapproved_compute": sum(r["unapproved_compute"] for r in rows),
        "owner_sources_changed": sum(r["owner_sources_changed"] for r in rows),
        "generative_calls": 0,
        "cost_usd": 0.0,
        "transport": "synthetic Kaggle and container; sockets refused",
        "request_ms_p50": trials.nearest(durations, 0.5),
        "request_ms_p95": trials.nearest(durations, 0.95),
    }
