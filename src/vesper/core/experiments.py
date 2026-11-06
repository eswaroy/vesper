"""Immutable experiment inputs, bounded evidence and conservative paired comparisons (W11)."""

import hashlib
import json
import math
import re
import statistics
from pathlib import Path, PurePosixPath

MAX_FILE = 8 * 1024**3
MAX_JSON = 1024**2
HARDWARE = frozenset({"cpu", "gpu", "t4", "p100"})


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def gate_factory():
    from vesper.capabilities.tools.memory import _gate

    return _gate()


def safe(value, *, normal=False, opaque=()):
    from vesper.core.enums import Sensitivity

    gate = gate_factory()
    raw = canonical(value)
    # Only callers' verified, generated SHA/nonce fields qualify. Free text is always checked
    # separately before those values exist. Exact vaulted values and credential patterns are
    # still checked over the complete, unmodified payload; nothing sent is redacted.
    if opaque and hasattr(gate, "redactor") and gate.redactor.find(raw):
        raise ValueError("experiment content exceeds the permitted privacy ceiling")
    classified = raw
    for token in opaque:
        if not isinstance(token, str) or not re.fullmatch(
            r"[0-9a-f]{32}|[0-9a-f]{40}|[0-9a-f]{64}", token
        ):
            raise ValueError("only verified generated digests/nonces qualify as opaque metadata")
        classified = classified.replace(token, "[computed provenance]")
    level = gate.classify(classified).level
    if level is Sensitivity.CRITICAL or (normal and level is not Sensitivity.NORMAL):
        raise ValueError("experiment content exceeds the permitted privacy ceiling")


def fingerprint(path: Path, *, limit=MAX_FILE) -> dict:
    path = Path(path)
    if (
        not path.is_absolute()
        or str(path).startswith("\\\\")
        or any(p.is_symlink() or p.is_junction() for p in (path, *path.parents))
    ):
        raise ValueError("select an absolute local regular file without links or junctions")
    first = path.stat()
    if not path.is_file() or first.st_size > limit:
        raise ValueError("experiment file is not regular or exceeds its size limit")
    if getattr(first, "st_file_attributes", 0) & (0x400 | 0x1000 | 0x40000):
        raise ValueError("cloud placeholders and reparse points are refused")
    sha, size = hashlib.sha256(), 0
    with path.open("rb") as stream:
        while chunk := stream.read(1024**2):
            size += len(chunk)
            if size > limit:
                raise ValueError("experiment file grew beyond its size limit")
            sha.update(chunk)
    last = path.stat()
    if (first.st_size, first.st_mtime_ns, first.st_ino) != (
        last.st_size,
        last.st_mtime_ns,
        last.st_ino,
    ):
        raise ValueError("experiment input changed while it was read")
    return {"path": str(path), "sha256": sha.hexdigest(), "size": size}


def read_json(path: Path, *, limit=MAX_JSON):
    before = fingerprint(path, limit=limit)
    value = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    canonical(value)
    if fingerprint(path, limit=limit) != before:
        raise ValueError("experiment JSON changed while it was read")
    return value, before


def runtime_path(value: str) -> str:
    path = PurePosixPath(value)
    if (
        not str(path).startswith("/kaggle/input/")
        or ".." in path.parts
        or "\\" in value
        or len(path.parts) < 5
        or len(value) > 512
    ):
        raise ValueError("provide an exact file path under /kaggle/input/")
    return str(path)


def text(value, name, *, limit=2000):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{name} needs bounded nonempty text")
    return value.strip()


def manifest(path: Path) -> dict:
    values, selected = read_json(path)
    required = {
        "version",
        "hypothesis",
        "source",
        "configuration",
        "seed",
        "datasets",
        "environment",
        "hardware",
        "budget_seconds",
        "metric",
        "comparison_target",
        "change",
    }
    if (
        not isinstance(values, dict)
        or set(values) - (required | {"resume"})
        or not required <= set(values)
    ):
        raise ValueError("experiment manifest fields do not match version 1")
    if values["version"] != 1 or type(values["version"]) is not int:
        raise ValueError("experiment manifest version must be 1")
    safe(values)
    values["hypothesis"] = text(values["hypothesis"], "hypothesis")
    values["change"] = text(values["change"], "the single intended change", limit=160)
    if type(values["seed"]) is not int or not 0 <= values["seed"] < 2**32:
        raise ValueError("seed must be a nonnegative 32-bit integer")
    if type(values["budget_seconds"]) is not int or not 1 <= values["budget_seconds"] <= 21600:
        raise ValueError("compute budget must be 1-21600 seconds")
    if values["hardware"] not in HARDWARE or not isinstance(values["configuration"], dict):
        raise ValueError("select supported hardware and a configuration object")
    if len(canonical(values["configuration"])) > 32768:
        raise ValueError("configuration exceeds 32 KiB")
    target = values["comparison_target"]
    if target is not None and (type(target) is not int or target < 1):
        raise ValueError("comparison target must be an experiment id or null")
    environment = values["environment"]
    if (
        not isinstance(environment, dict)
        or set(environment) != {"python", "packages"}
        or not re.fullmatch(r"\d+\.\d+(?:\.\d+)?", str(environment["python"]))
        or not isinstance(environment["packages"], dict)
        or len(environment["packages"]) > 50
    ):
        raise ValueError("pin Python and a bounded package-version mapping")
    for name, version in environment["packages"].items():
        if (
            not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,100}", name)
            or not isinstance(version, str)
            or not re.fullmatch(r"\d[A-Za-z0-9.!+_-]*", version)
        ):
            raise ValueError("package versions must be exact pins, never ranges")
    metric = values["metric"]
    if not isinstance(metric, dict) or set(metric) != {
        "name",
        "direction",
        "tolerance",
        "practical_delta",
        "protocol",
        "units",
    }:
        raise ValueError(
            "provide metric name, direction, tolerance, practical delta, protocol and units"
        )
    for name in ("name", "protocol", "units"):
        text(metric[name], "metric " + name, limit=100 if name == "name" else 500)
    if metric["direction"] not in {"min", "max"}:
        raise ValueError("metric direction must be min or max")
    for name in ("tolerance", "practical_delta"):
        if (
            type(metric[name]) not in {int, float}
            or not math.isfinite(metric[name])
            or metric[name] < 0
        ):
            raise ValueError("metric tolerances must be finite and nonnegative")
    code = fingerprint(Path(values["source"]), limit=2 * MAX_JSON)
    if Path(code["path"]).suffix.lower() != ".py":
        raise ValueError(
            "the checkpoint harness accepts Python scripts; existing notebook runs remain available"
        )
    code["text"] = Path(code["path"]).read_bytes().decode("utf-8")
    safe(code["text"])  # refuse secrets before persistence, not only before remote submission
    if fingerprint(Path(code["path"]), limit=2 * MAX_JSON)["sha256"] != code["sha256"]:
        raise ValueError("code changed during capture")
    code["revision"] = None
    try:
        from vesper.core import reposcan

        code["revision"] = reposcan.git(Path(code["path"]).parent, "rev-parse", "HEAD").strip()
    except Exception:  # noqa: BLE001 - a standalone script has a content hash, never an invented revision
        code["revision"] = None
    items = values["datasets"]
    if not isinstance(items, list) or not 1 <= len(items) <= 16:
        raise ValueError("select 1-16 versioned dataset files")
    datasets = []
    for item in items:
        if not isinstance(item, dict) or set(item) != {"path", "runtime_path", "version"}:
            raise ValueError("a dataset needs a local path, exact runtime path and version")
        datasets.append(
            fingerprint(Path(item["path"]))
            | {
                "runtime_path": runtime_path(item["runtime_path"]),
                "version": text(item["version"], "dataset version", limit=160),
            }
        )
    if len({d["runtime_path"] for d in datasets}) != len(datasets):
        raise ValueError("dataset runtime paths must be distinct")
    resume = None
    if values.get("resume") is not None:
        item = values["resume"]
        if not isinstance(item, dict) or set(item) != {"path", "runtime_path", "parent"}:
            raise ValueError(
                "resume needs a selected checkpoint, runtime path and parent experiment"
            )
        if type(item["parent"]) is not int or item["parent"] < 1:
            raise ValueError("resume parent must be a recorded experiment")
        resume = fingerprint(Path(item["path"]), limit=16 * MAX_JSON) | {
            "runtime_path": runtime_path(item["runtime_path"]),
            "parent": item["parent"],
        }
    packet = {
        "version": 1,
        "manifest": selected,
        "intended": values,
        "code": code,
        "datasets": datasets,
        "resume": resume,
    }
    packet["identity"] = identity(packet)
    return packet


def identity(packet):
    intended = packet["intended"]
    return digest(
        {
            "code": packet["code"]["sha256"],
            "data": data_identity(packet),
            **{
                k: intended[k]
                for k in ("configuration", "seed", "environment", "hardware", "metric")
            },
        }
    )


def data_identity(packet):
    return sorted((d["runtime_path"], d["sha256"], d["version"]) for d in packet["datasets"])


def check_inputs(packet):
    for item in [
        packet["code"],
        *packet["datasets"],
        *([packet["resume"]] if packet["resume"] else []),
    ]:
        if fingerprint(Path(item["path"]))["sha256"] != item["sha256"]:
            raise ValueError("a selected code, dataset or checkpoint changed since registration")


def compare(first: list[dict], second: list[dict]) -> dict:
    confounders, differences, deltas = set(), set(), []
    all_runs = [*first, *second]
    failures = sum(r["state"] != "completed" or not r.get("observed") for r in all_runs)
    if failures:
        confounders.add("failed or unobserved runs are present")
    if not first or not second:
        confounders.add("both comparison groups are required")
    baseline = first[0]["packet"] if first else second[0]["packet"] if second else None
    if baseline is None:
        return {
            "comparable": False,
            "improved": False,
            "confounders": sorted(confounders),
            "failures": failures,
            "paired_runs": 0,
            "observed_delta": None,
        }
    metric = baseline["intended"]["metric"]
    expected_change = baseline["intended"]["change"]
    for group in (first, second):
        variants = {
            digest(
                {
                    "code": r["packet"]["code"]["sha256"],
                    "configuration": r["packet"]["intended"]["configuration"],
                }
            )
            for r in group
        }
        if len(variants) > 1:
            confounders.add("code or configuration varies within a comparison group")
    for run in all_runs:
        packet, actual = run["packet"], run.get("observed")
        if actual and (actual.get("hardware") or {}).get("available_device") in (
            None,
            "",
            "unknown",
        ):
            confounders.add("actual accelerator hardware is unobserved")
        if data_identity(packet) != data_identity(baseline):
            confounders.add("dataset versions or hashes differ")
        for field in ("metric", "environment", "hardware", "change"):
            if packet["intended"][field] != baseline["intended"][field]:
                confounders.add(field + " contract differs")
        if actual and all_runs[0].get("observed"):
            for field in ("environment", "hardware"):
                if actual.get(field) != all_runs[0]["observed"].get(field):
                    confounders.add("observed " + field + " differs")
        if packet["code"]["sha256"] != baseline["code"]["sha256"]:
            differences.add("code")
        keys = set(packet["intended"]["configuration"]) | set(baseline["intended"]["configuration"])
        for key in keys:
            current = packet["intended"]["configuration"]
            original = baseline["intended"]["configuration"]
            if (
                key not in current
                or key not in original
                or canonical(current[key]) != canonical(original[key])
            ):
                differences.add("configuration." + key)
    if differences != {expected_change}:
        confounders.add("observed changes are not exactly the single declared factor")
    groups = [{r["packet"]["intended"]["seed"]: r for r in group} for group in (first, second)]
    if (
        len(groups[0]) != len(first)
        or len(groups[1]) != len(second)
        or set(groups[0]) != set(groups[1])
    ):
        confounders.add("seeds are unmatched or duplicated")
    for seed in groups[0].keys() & groups[1].keys():
        try:
            values = [group[seed]["observed"]["metrics"][metric["name"]] for group in groups]
            if any(type(v) not in {int, float} or not math.isfinite(v) for v in values):
                raise ValueError("nonfinite measurement")
            delta = (values[1] - values[0]) * (1 if metric["direction"] == "max" else -1)
            if not math.isfinite(delta):
                raise ValueError("nonfinite difference")
            deltas.append(delta)
        except (KeyError, TypeError, ValueError):
            confounders.add("a required finite measurement is absent")
    mean = deviation = lower = None
    try:
        mean = statistics.mean(deltas) if deltas else None
        deviation = statistics.stdev(deltas) if len(deltas) > 1 else None
        lower = mean - 4.303 * deviation / math.sqrt(len(deltas)) if len(deltas) >= 3 else None
        if any(v is not None and not math.isfinite(v) for v in (mean, deviation, lower)):
            raise ArithmeticError("nonfinite comparison uncertainty")
    except ArithmeticError:
        confounders.add("comparison uncertainty exceeds finite numeric bounds")
        mean = deviation = lower = None
    improved = bool(
        not confounders
        and lower is not None
        and lower > metric["tolerance"] + metric["practical_delta"]
    )
    return {
        "comparable": not confounders,
        "improved": improved,
        "confounders": sorted(confounders),
        "failures": failures,
        "paired_runs": len(deltas),
        "observed_delta": mean,
        "paired_stddev": deviation,
        "lower_bound": lower,
        "method": "conservative 95% paired t bound (4.303, at least 3 matched seeds)",
        "next_proposal": "Review confounders before rerunning."
        if confounders
        else "Run additional matched seeds before attributing an improvement."
        if lower is None
        else "Review this bounded result before proposing any further approved compute.",
    }
