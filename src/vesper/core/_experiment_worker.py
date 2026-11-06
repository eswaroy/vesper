"""Standard-library cooperative worker, copied to approved Kaggle runs; never auto-run locally."""

import hashlib
import importlib.metadata
import json
import math
import platform
import random
import runpy
import sys
import time
from pathlib import Path


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _hash(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        while chunk := stream.read(1024**2):
            digest.update(chunk)
    return digest.hexdigest()


def _tuples(value):
    return tuple(_tuples(v) for v in value) if isinstance(value, list) else value


class Context:
    def __init__(self, payload, output_dir):
        self.payload = payload
        self.configuration = json.loads(_json(payload["configuration"]))
        self.seed = payload["seed"]
        self.output = Path(output_dir)
        self.output.mkdir(parents=True, exist_ok=True)
        self.metrics = {}
        self.resume_loaded = False
        self.inputs_verified = False
        self.started = time.monotonic()
        self._artifacts = []
        random.seed(self.seed)

    def environment(self):
        packages = {}
        for name in self.payload["environment"]["packages"]:
            try:
                packages[name] = importlib.metadata.version(name)
            except importlib.metadata.PackageNotFoundError:
                packages[name] = "unavailable"
        return {"python": platform.python_version(), "packages": packages}

    def check_inputs(self):
        actual = self.environment()
        required = self.payload["environment"]
        if actual["python"] != required["python"] and not actual["python"].startswith(
            required["python"] + "."
        ):
            raise ValueError("Python version differs from the pinned environment")
        if actual["packages"] != required["packages"]:
            raise ValueError("package versions differ from the pinned environment")
        for item in self.payload["datasets"]:
            path = Path(item["runtime_path"])
            if not path.is_file() or path.is_symlink() or _hash(path) != item["sha256"]:
                raise ValueError("a mounted dataset differs from its selected version")
        self.inputs_verified = True

    def metric(self, name, value):
        if (
            not isinstance(name, str)
            or not 1 <= len(name) <= 100
            or (len(self.metrics) >= 100 and name not in self.metrics)
            or type(value) not in {int, float}
            or not math.isfinite(value)
        ):
            raise ValueError("metrics must have bounded names and finite numeric values")
        self.metrics[name] = value

    def artifact(self, path, *, role="result"):
        original = Path(path)
        if any(p.is_symlink() for p in (original, *original.parents)):
            raise ValueError("artifact links are refused")
        path = original.resolve()
        if (
            not path.is_file()
            or not path.is_relative_to(self.output.resolve())
            or path.is_symlink()
            or role not in {"result", "checkpoint"}
            or (
                len(self._artifacts) >= 20
                and not any(
                    a["path"] == path.relative_to(self.output.resolve()).as_posix()
                    for a in self._artifacts
                )
            )
        ):
            raise ValueError("artifacts must be regular files inside this run's output folder")
        item = {
            "path": path.relative_to(self.output.resolve()).as_posix(),
            "role": role,
            "sha256": _hash(path),
            "size": path.stat().st_size,
        }
        self._artifacts = [a for a in self._artifacts if a["path"] != item["path"]] + [item]
        return item

    def checkpoint(self, step, state):
        if type(step) is not int or step < 0 or not isinstance(state, dict):
            raise ValueError("checkpoint needs a nonnegative step and JSON state")
        body = {
            "version": 1,
            "identity": self.payload["identity"],
            "step": step,
            "state": state,
            "random_state": random.getstate(),
            "resume_loaded": self.resume_loaded,
            "files": [a for a in self._artifacts if a["path"] != "checkpoint.json"],
        }
        encoded = _json(body)
        if len(encoded.encode()) > 8 * 1024**2:
            raise ValueError("structured checkpoint exceeds 8 MiB; use hashed artifact files")
        target = self.output / "checkpoint.json"
        staged = target.with_suffix(".pending")
        staged.write_text(encoded, encoding="utf-8")
        staged.replace(target)
        return target

    def resume_state(self):
        selected = self.payload.get("resume")
        if not selected:
            return 0, {}
        path = Path(selected["runtime_path"])
        if not path.is_file() or path.is_symlink() or _hash(path) != selected["sha256"]:
            raise ValueError("selected checkpoint hash differs")
        body = json.loads(path.read_text(encoding="utf-8"))
        if body.get("identity") != self.payload["identity"]:
            raise ValueError("checkpoint identity differs from code/data/config/seed/environment")
        if (
            type(body.get("step")) is not int
            or body["step"] < 0
            or not isinstance(body.get("state"), dict)
        ):
            raise ValueError("checkpoint has no valid step and state")
        _json(body)
        for item in body.get("files", []):
            selected_file = path.parent / item["path"]
            if (
                not selected_file.resolve().is_relative_to(path.parent.resolve())
                or not selected_file.is_file()
                or selected_file.is_symlink()
                or _hash(selected_file) != item["sha256"]
            ):
                raise ValueError("a checkpoint artifact differs from its recorded bytes")
        random.setstate(_tuples(body["random_state"]))
        self.resume_loaded = True
        return body["step"], body["state"]

    def receipt(self, state, *, error_type=None):
        if state == "completed" and not self.inputs_verified:
            raise ValueError("completed runs require verified inputs")
        if state == "completed" and self.payload["metric"]["name"] not in self.metrics:
            raise ValueError("the declared finite metric was not recorded")
        if state == "completed" and self.payload.get("resume") and not self.resume_loaded:
            raise ValueError("a resumed job did not load its verified checkpoint")
        checkpoint = self.output / "checkpoint.json"
        if checkpoint.is_file():
            try:
                self.artifact(checkpoint, role="checkpoint")
            except ValueError:
                if state == "completed":
                    raise
                # Preserve an honest failure receipt even when a checkpoint cannot be listed.
        hardware = {
            "requested": self.payload["hardware"],
            "machine": platform.machine(),
            "available_device": "cpu" if self.payload["hardware"] == "cpu" else "unknown",
        }
        torch = sys.modules.get("torch")
        if torch is not None and torch.cuda.is_available():
            hardware["available_device"] = torch.cuda.get_device_name()
        return {
            "version": 1,
            "nonce": self.payload["nonce"],
            "identity": self.payload["identity"],
            "state": state,
            "error_type": error_type,
            "metrics": dict(self.metrics),
            "configuration": self.configuration,
            "seed": self.seed,
            "code_sha256": self.payload["code_sha256"],
            "datasets": self.payload["datasets"],
            "environment": self.environment(),
            "hardware": hardware,
            "resume_loaded": self.resume_loaded,
            "inputs_verified": self.inputs_verified,
            "elapsed_seconds": time.monotonic() - self.started,
            "artifacts": list(self._artifacts),
            "origin": "cooperative_runner_receipt",
        }


def worker(payload_path, source_path, output_dir):
    payload = json.loads(Path(payload_path).read_text(encoding="utf-8"))
    context = Context(payload, output_dir)
    state, error_type = "completed", None
    try:
        context.check_inputs()
        if _hash(source_path) != payload["code_sha256"]:
            raise ValueError("source bytes differ from the selected script")
        # The approved remote script runs only in this bounded child process on Kaggle.
        runpy.run_path(source_path, init_globals={"vesper": context}, run_name="__main__")
        report = context.receipt(state)
    except BaseException as error:
        state = "interrupted" if isinstance(error, (KeyboardInterrupt, SystemExit)) else "failed"
        error_type = type(error).__name__
        report = context.receipt(state, error_type=error_type)
    target = context.output / "receipt.json"
    staged = target.with_suffix(".pending")
    staged.write_text(_json(report), encoding="utf-8")
    staged.replace(target)
    return 0 if state == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(worker(*sys.argv[1:]))
