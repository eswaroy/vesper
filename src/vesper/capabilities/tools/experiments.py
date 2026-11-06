"""W11 owner-selected experiment packets, result evidence, comparisons and recipes."""

import json
import math
from pathlib import Path, PurePosixPath

from vesper.core import experiments as contract
from vesper.memory import experiments as storage
from vesper.memory.experiments import ExperimentStore


def sources(row):
    return list(
        dict.fromkeys(
            v
            for v in [
                row["source_trace_id"],
                (row.get("submitted") or {}).get("trace_id"),
                row.get("report_source_trace_id"),
            ]
            if v
        )
    )


def register(source_path: str, *, _request_id=None):
    packet = contract.manifest(Path(source_path))
    with ExperimentStore(key=storage.store_key()) as store:
        target = packet["intended"]["comparison_target"]
        if target is not None and store.get(target) is None:
            raise ValueError("the comparison target is not recorded here")
        dependencies = [target] if target is not None else []
        if packet["resume"]:
            dependencies.append(packet["resume"]["parent"])
        ancestry = []
        for parent_id in dependencies:
            parent = store.get(parent_id)
            if parent is None:
                raise ValueError("the experiment parent is not recorded here")
            ancestry.extend(sources(parent))
        number = store.add(packet, source_trace_id=_request_id)
    return {
        "experiment_id": number,
        "identity": packet["identity"],
        "state": "prepared",
        "summary": f"Experiment {number} recorded with immutable inputs; no compute was submitted.",
        "_sensitivity": "HIGH",
        "experiment_sources": list(
            dict.fromkeys([*ancestry, *([_request_id] if _request_id else [])])
        ),
    }


register.accepts_request_id = True


def get(number):
    with ExperimentStore(key=storage.store_key()) as store:
        row = store.get(number)
    if row is None:
        raise ValueError("experiment is not recorded here")
    return row


def validate_receipt(row, source_path):
    from vesper.core.experiment_runtime import public_payload

    report, selected = contract.read_json(Path(source_path))
    packet, submission = row["packet"], row["submitted"]
    if not submission or type(submission.get("provider_version")) is not int:
        raise ValueError("the submission has no confirmed provider version")
    public = public_payload(packet, submission["nonce"])
    opaque = [
        submission["nonce"],
        packet["identity"],
        packet["code"]["sha256"],
        *(d["sha256"] for d in packet["datasets"]),
    ]
    if (
        not isinstance(report, dict)
        or type(report.get("version")) is not int
        or report["version"] != 1
    ):
        raise ValueError("result receipt must follow version 1")
    for name in ("nonce", "identity", "code_sha256", "seed", "configuration", "datasets"):
        if contract.canonical(report.get(name)) != contract.canonical(public[name]):
            raise ValueError("observed " + name + " differs from the approved submission")
    state = report.get("state")
    if state not in {"completed", "failed", "interrupted", "timed_out"}:
        raise ValueError("unknown result state")
    metrics = report.get("metrics")
    if (
        not isinstance(metrics, dict)
        or len(metrics) > 100
        or any(not 1 <= len(name) <= 100 for name in metrics)
        or any(type(v) not in {int, float} or not math.isfinite(v) for v in metrics.values())
    ):
        raise ValueError("result metrics must be bounded and finite")
    if state == "completed":
        if (
            packet["intended"]["metric"]["name"] not in metrics
            or report.get("inputs_verified") is not True
        ):
            raise ValueError("completed result lacks verified inputs or its required metric")
        if packet["resume"] and report.get("resume_loaded") is not True:
            raise ValueError("resumed result did not load its verified checkpoint")
        environment = report.get("environment") or {}
        expected = packet["intended"]["environment"]
        actual_python = str(environment.get("python") or "")
        if environment.get("packages") != expected["packages"] or not (
            actual_python == expected["python"]
            or actual_python.startswith(expected["python"] + ".")
        ):
            raise ValueError("observed environment differs from its exact pins")
        elapsed = report.get("elapsed_seconds")
        if (
            type(elapsed) not in {int, float}
            or not 0 <= elapsed <= packet["intended"]["budget_seconds"]
        ):
            raise ValueError("completed result exceeds its approved compute budget")
    hardware = report.get("hardware")
    if (
        not isinstance(hardware, dict)
        or hardware.get("requested") != packet["intended"]["hardware"]
        or not isinstance(hardware.get("available_device"), str)
        or not hardware.get("machine")
    ):
        raise ValueError("report actual hardware separately from its intended selection")
    artifacts = report.get("artifacts")
    if not isinstance(artifacts, list) or len(artifacts) > 20:
        raise ValueError("receipt needs a bounded artifact manifest")
    root = Path(source_path).parent.resolve()
    names = set()
    for item in artifacts:
        if not isinstance(item, dict) or set(item) != {"path", "role", "sha256", "size"}:
            raise ValueError("an artifact needs relative path, role, size and SHA-256")
        relative = PurePosixPath(item["path"])
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or "\\" in item["path"]
            or item["path"] in names
            or ":" in item["path"]
        ):
            raise ValueError("artifact paths must be distinct relative descendants")
        names.add(item["path"])
        path = root / relative
        if not path.resolve().is_relative_to(root):
            raise ValueError("artifact escapes the selected receipt folder")
        actual = contract.fingerprint(path)
        if actual["sha256"] != item["sha256"] or actual["size"] != item["size"]:
            raise ValueError("artifact bytes differ from the result receipt")
        opaque.append(actual["sha256"])
        if item["role"] not in {"result", "checkpoint"}:
            raise ValueError("unknown artifact role")
        if item["role"] == "checkpoint":
            body, _ = contract.read_json(path, limit=16 * contract.MAX_JSON)
            if (
                body.get("identity") != packet["identity"]
                or type(body.get("step")) is not int
                or body["step"] < 0
            ):
                raise ValueError("checkpoint identity or step differs from the experiment")
    if contract.fingerprint(Path(source_path), limit=contract.MAX_JSON) != selected:
        raise ValueError("result receipt changed during verification")
    contract.safe(report, opaque=opaque)
    return report, selected


def observe(experiment_id: int, source_path: str, *, _request_id=None):
    row = get(experiment_id)
    report, selected = validate_receipt(row, source_path)
    with ExperimentStore(key=storage.store_key()) as store:
        store.observe(
            experiment_id, report, file_hash=selected["sha256"], source_trace_id=_request_id
        )
    return {
        "experiment_id": experiment_id,
        "state": report["state"],
        "receipt_hash": selected["sha256"],
        "summary": f"Experiment {experiment_id}: {report['state']}. "
        "Runner receipt and artifact bytes checked; "
        "this is not an independent attestation of scientific validity.",
        "_sensitivity": "HIGH",
        "experiment_sources": sources(row),
    }


observe.accepts_request_id = True


def validate_code(run: int, acceptance: str = "", *, _request_id=None):
    from vesper.core.code_acceptance import validate

    return validate(run, acceptance=acceptance, source_trace_id=_request_id)


validate_code.accepts_request_id = True


def compare(first: list[int], second: list[int]):
    if not first or not second or len(first) + len(second) > 100:
        raise ValueError("select two bounded lists of recorded experiment ids")
    rows = [get(n) for n in [*first, *second]]
    result = contract.compare(rows[: len(first)], rows[len(first) :])
    if not result["comparable"]:
        summary = "Comparison is confounded: " + "; ".join(result["confounders"])
    elif result["improved"]:
        summary = "Matched repeats support an improvement within the declared metric contract."
    else:
        summary = "Observed delta recorded; no supported improvement claim."
    return {
        "comparison": result,
        "first": first,
        "second": second,
        "summary": summary,
        "experiment_sources": list(dict.fromkeys(s for r in rows for s in sources(r))),
        "_sensitivity": "HIGH",
    }


def recipe_packet(experiment_id: int):
    row = get(experiment_id)
    packet = row["packet"]
    contract.check_inputs(packet)
    body = {
        "version": 1,
        "experiment_id": experiment_id,
        "identity": packet["identity"],
        "hypothesis": packet["intended"]["hypothesis"],
        "intended": packet["intended"],
        "code": {k: v for k, v in packet["code"].items() if k != "text"},
        "datasets": packet["datasets"],
        "submission": row["submitted"],
        "observed": row["observed"],
        "commands": [
            [".venv/Scripts/vesper.exe", "experiments", "register", packet["manifest"]["path"]],
            [".venv/Scripts/vesper.exe", "experiments", "start", "<new-experiment-id>"],
        ],
        "next_proposal": "Review the recorded inputs, pins and tolerance, "
        "then approve a fresh run. "
        "No command in this recipe was executed.",
    }
    return {
        "experiment_id": experiment_id,
        "recipe": body,
        "summary": "Pinned reproduction inputs read; no compute submitted.",
        "experiment_sources": sources(row),
        "_sensitivity": "HIGH",
    }


def write_recipe(recipe: dict):
    if len(contract.canonical(recipe).encode()) > contract.MAX_JSON:
        raise ValueError("reproduction packet exceeds 1 MiB")
    target = Path.cwd() / "reproduction.json"
    if target.exists():
        raise ValueError("reproduction output is already present in this workspace")
    target.write_text(json.dumps(recipe, indent=2, allow_nan=False), encoding="utf-8")
    return {
        "experiment_id": recipe["experiment_id"],
        "artifact": str(target),
        "summary": "Pinned reproduction recipe created; no compute or delegated code ran.",
        "experiment_sources": [],  # the composite's first step carries its source lineage
        "_sensitivity": "HIGH",
    }
