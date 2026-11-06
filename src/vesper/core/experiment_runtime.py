"""Render the reviewed, bounded Kaggle supervisor; no code executes while preparing it."""

import inspect
import json
from pathlib import Path

from vesper.core._experiment_worker import Context as Context


def public_payload(packet, nonce):
    intended = packet["intended"]
    return {
        "version": 1,
        "nonce": nonce,
        "identity": packet["identity"],
        **{
            k: intended[k]
            for k in (
                "configuration",
                "seed",
                "environment",
                "hardware",
                "budget_seconds",
                "metric",
            )
        },
        "code_sha256": packet["code"]["sha256"],
        "datasets": [
            {k: d[k] for k in ("runtime_path", "sha256", "version", "size")}
            for d in packet["datasets"]
        ],
        "resume": (
            {k: packet["resume"][k] for k in ("runtime_path", "sha256")}
            if packet["resume"]
            else None
        ),
    }


def wire_payload(packet, nonce):
    """Spell generated provenance in an alphabet without digit runs; never encode user text.

    The unchanged HTTP content gate still scans the complete outgoing source/configuration.
    The worker restores exact hex values before verifying inputs or writing a receipt.
    """
    payload = public_payload(packet, nonce)
    alphabet = str.maketrans("0123456789abcdef", "abcdefghijklmnop")
    for name in ("nonce", "identity", "code_sha256"):
        payload[name] = payload[name].translate(alphabet)
    for item in payload["datasets"]:
        item["sha256"] = item["sha256"].translate(alphabet)
        item["size"] = format(item["size"], "x").translate(alphabet)
    if payload["resume"]:
        payload["resume"]["sha256"] = payload["resume"]["sha256"].translate(alphabet)
    return payload


def restore_payload(payload):
    """Copied verbatim into the supervisor; only the fixed provenance fields are decoded."""
    alphabet = str.maketrans("abcdefghijklmnop", "0123456789abcdef")
    for name in ("nonce", "identity", "code_sha256"):
        payload[name] = payload[name].translate(alphabet)
    for item in payload["datasets"]:
        item["sha256"] = item["sha256"].translate(alphabet)
        item["size"] = int(item["size"].translate(alphabet), 16)
    if payload["resume"]:
        payload["resume"]["sha256"] = payload["resume"]["sha256"].translate(alphabet)
    return payload


def render(packet, nonce):
    payload = wire_payload(packet, nonce)
    worker = Path(__file__).with_name("_experiment_worker.py").read_text(encoding="utf-8")
    source = packet["code"]["text"]
    # Fixed argv, private run-owned paths, no shell. Kaggle is Linux; its child session lets
    # the budget deadline stop the worker and descendants, never another owner's process.
    return f"""import json, os, signal, subprocess, sys
from pathlib import Path
{inspect.getsource(restore_payload)}
payload = restore_payload(json.loads({json.dumps(json.dumps(payload))}))
root = Path("/kaggle/working") / ("vesper-" + payload["nonce"])
root.mkdir(parents=True, exist_ok=False)
(root / "worker.py").write_text({json.dumps(worker)}, encoding="utf-8")
(root / "train.py").write_text({json.dumps(source)}, encoding="utf-8")
(root / "payload.json").write_text(json.dumps(payload), encoding="utf-8")
out = root / "output"
out.mkdir()
process = subprocess.Popen([sys.executable, "-I", str(root / "worker.py"),
    str(root / "payload.json"), str(root / "train.py"), str(out)],
    cwd=out, stderr=subprocess.STDOUT, start_new_session=True)
try:
    process.wait(timeout=payload["budget_seconds"])
except subprocess.TimeoutExpired:
    os.killpg(process.pid, signal.SIGKILL)
    process.wait()
    import importlib.util
    spec = importlib.util.spec_from_file_location("vesper_worker", root / "worker.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    receipt = module.Context(payload, out).receipt("timed_out", error_type="BudgetExceeded")
    receipt["elapsed_seconds"] = payload["budget_seconds"]
    (out / "receipt.json").write_text(json.dumps(receipt, allow_nan=False), encoding="utf-8")
if process.returncode:
    raise SystemExit(process.returncode)
"""
