"""``vesper models`` — which models vesper can use, which have a key, and how they compare.

    vesper models              the models, in the order vesper tries them, and which keys are stored
    vesper models --results    your own verdicts from `vesper compare`, per model
    vesper models install ID   place a verified Hugging Face download in tools/models/ (Phase 4)
    vesper models strong [NAME|off]  the paid model asked first when you say "think hard"
                                     (top-tier B6; choosing is typed at a terminal, by you)

Which model answers is decided by measurement, not by taste (documents/provider-benchmarks.md):
the two pinned today were chosen for how fast the first word arrives on the free tiers, and
nobody has yet measured which gives the better *answer* on your questions. `vesper compare`
is how that gets measured: it asks each model the same question, hides who said what, and
records which one you pick. `--results` reads those picks back. The pins change only in
``core/provider_config.py``, with a new measurement, and never to an alias such as ``*-latest``.
"""

import argparse
import sys
from statistics import median
from typing import Any

from vesper.cli.console import tolerant_stdout


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "models",
        help="which models vesper can use, which have a key, and how they compare",
        description="List the models vesper can use and whether each has a key stored. "
        "--results shows your own verdicts from `vesper compare`.",
    )
    parser.add_argument(
        "--results", action="store_true", help="wins and losses from your `vesper compare` picks"
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="the models a person may pick for one question, as JSON: the same list the web "
        "page's model picker reads (core/model_registry.selectable)",
    )
    parser.add_argument(
        "action", nargs="?", choices=("install", "strong"),
        help="install a download; strong: choose the paid model for \"think hard\"",
    )  # fmt: skip
    parser.add_argument(
        "trace_id", nargs="?", metavar="ID|NAME",
        help="install: the hf.download request's trace id; strong: a stronger model, or off",
    )  # fmt: skip
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    if args.action == "install":
        return install(args.trace_id)
    if args.action == "strong":
        return strong(args.trace_id)
    if args.results:
        return print_results()
    if getattr(args, "json", False):
        return print_selectable()
    print_models()
    return 0


def print_selectable(vault: Any = None) -> int:
    """`vesper models --json`: ``model_registry.selectable`` with this machine's keys and network
    state, the list a picker offers (no model is loaded, nothing is sent)."""
    import json

    from vesper.cli import secrets as secrets_cli
    from vesper.core.model_registry import selectable
    from vesper.core.network import offline_now
    from vesper.safety.secrets import VaultError

    if vault is None:
        try:
            vault = secrets_cli.vault_factory()
        except VaultError:
            vault = None
    has = vault.has if vault is not None else None  # a locked vault: keys unknown, not missing
    print(json.dumps(selectable(has_secret=has, offline=offline_now()), indent=2))
    return 0


def print_models(vault: Any = None) -> None:
    from vesper.cli import secrets as secrets_cli
    from vesper.core.provider_config import DEFAULT_ORDER, PROVIDERS
    from vesper.safety.secrets import VaultError

    if vault is None:
        try:
            vault = secrets_cli.vault_factory()
        except VaultError:
            vault = None

    from vesper.core.model_registry import record_for

    print(f"Models vesper can use (tried in this order: {' -> '.join(DEFAULT_ORDER)})")
    for name in DEFAULT_ORDER:
        config = PROVIDERS[name]
        if not config.secret_name:
            key = "none needed (it runs on this machine)"
        elif vault is None:
            key = "unknown (the vault is locked)"
        elif vault.has(config.secret_name):
            key = "stored"
        else:
            key = f"MISSING: vesper secrets set {config.secret_name}"
        free = "free tier" if config.free_tier else "paid"
        accepts = (
            "any sensitivity"
            if config.max_sensitivity.value == "CRITICAL"
            else f"{config.max_sensitivity.value} only"
        )
        print(
            f"  {name:8} {config.model:26} {config.tier.value:7} {free:10} "
            f"accepts {accepts}   key: {key}"
        )
        record = record_for(config.executed_id)
        if record is not None:
            print(
                f"           rung {record.rung}, {record.status}, evidence {record.evidence}: "
                f"{record.evidence_note}"
            )
    from vesper.core import strongmodel

    choice = strongmodel.chosen()
    print("\nStronger models (paid, NORMAL only, under the $20 a month and $0.15 a request caps; "
          "asked first only when you say \"think hard\" and have chosen one; chosen: "
          f"{choice.name if choice else 'none'})")  # fmt: skip
    for name in strongmodel.CANDIDATES:
        config = PROVIDERS[name]
        price = f"${config.pricing.input:.2f}/${config.pricing.output:.2f} per M in/out"
        print(f"  {name:12} {config.model:20} {price:28} key: {_key_state(config, vault)}")
    others = [
        name for name in PROVIDERS
        if name not in DEFAULT_ORDER and name not in strongmodel.CANDIDATES
    ]  # fmt: skip
    if others:
        print("\nLocal specialists (never tried by the ladder until admitted for a specialty; "
              "on this machine, any sensitivity)")  # fmt: skip
        for name in others:
            config = PROVIDERS[name]
            meant = ", ".join(sorted(config.specialties)) or "no specialty"
            print(f"  {name:16} {config.model:26} for {meant}")
            record = record_for(config.executed_id)
            if record is not None:
                print(f"           {record.status}, evidence {record.evidence}: "
                      f"{record.evidence_note}")  # fmt: skip
    _print_local_plan()
    print(
        '\n  vesper ask --provider groq "..."    one model, no fallback\n'
        '  vesper compare "your question"       ask each, blind, and pick the better answer\n'
        '  vesper compare --with local-olmo2-1b --with local "..."   a specialist against '
        "the local model\n"
        "  vesper models --results              your picks so far\n"
        "\nFree tiers may train on what you send, so they only ever get ordinary content.\n"
        "Pins change only in src/vesper/core/provider_config.py, after a new measurement."
    )


def _key_state(config: Any, vault: Any) -> str:
    if not config.secret_name:
        return "none needed (it runs on this machine)"
    if vault is None:
        return "unknown (the vault is locked)"
    if vault.has(config.secret_name):
        return "stored"
    return f"MISSING: vesper secrets set {config.secret_name}"


def strong(name: str | None, vault: Any = None) -> int:
    """`vesper models strong [NAME|off]` (top-tier B6): the paid model asked first when you say
    "think hard". Choosing one is typed at a terminal by you, and its key must already be stored;
    switching it off loosens nothing, so it works anywhere."""
    from vesper.cli import secrets as secrets_cli
    from vesper.core import strongmodel
    from vesper.safety.secrets import VaultError

    if name is None:
        choice = strongmodel.chosen()
        named = f"{choice.name} ({choice.label})" if choice else "none"
        print(f"The stronger model: {named}")
        print(
            f"Candidates: {', '.join(strongmodel.CANDIDATES)}. Choose one with "
            "`vesper models strong NAME` once its key is stored; `vesper models strong off`."
        )
        return 0
    if name == "off":
        was = strongmodel.clear()
        print("The stronger model is off: \"think hard\" goes to the free models."
              if was else "No stronger model was chosen.")  # fmt: skip
        return 0
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("Choosing a paid model is typed at a terminal by you, and nowhere else.")
        return 2
    if vault is None:
        try:
            vault = secrets_cli.vault_factory()
        except VaultError as error:
            print(f"The vault cannot be read: {error}")
            return 1
    try:
        config = strongmodel.choose(name, has_secret=vault.has)
    except strongmodel.StrongModelError as error:
        print(str(error))
        return 1
    caps = "$20 a month and $0.15 a request"
    print(f"Chosen: {config.label}. Ask vesper to \"think hard\" and it answers first, NORMAL "
          f"content only, under the {caps}; `vesper cost` shows the spend. Measure it with "
          f"`vesper compare --with {config.name} \"...\"`.")  # fmt: skip
    return 0


def _print_local_plan() -> None:
    """What each local model would load right now, and why: the GPU and RAM limits decide.
    One runs at a time; asking for another swaps it."""
    from vesper.core import local_llm
    from vesper.core.enums import Tier
    from vesper.core.provider_config import PROVIDERS

    plan = getattr(local_llm.shared(), "plan", None)
    if plan is None:
        return
    print()
    for name, config in PROVIDERS.items():
        if config.tier is not Tier.LOCAL:
            continue
        try:
            chosen = plan(config.model)
        except local_llm.LocalModelUnavailable as error:
            chosen = str(error)
        what = "local model" if name == "local" else name
        if isinstance(chosen, local_llm.Choice):
            print(f"  {what} now: {chosen.label} ({chosen.why})")
        else:
            print(f"  {what} now: {chosen}")
    print("  A local model loads only when a request reaches it, one at a time (asking for "
          "another swaps it), and unloads after 10 idle minutes.")  # fmt: skip


def print_results() -> int:
    from vesper.memory.sqlite import StoreLockedError
    from vesper.memory.traces import TraceStore

    try:
        with TraceStore() as store:
            rows = store.compare_results()
    except StoreLockedError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(summarise(rows))
    print()
    print(gate_report(rows))
    if rows:
        print("Each question, both answers and your pick: vesper compare --history")
    return 0


def gate_report(rows: list[dict[str, Any]]) -> str:
    """The admission gate's verdict for every model that could take the first rung.

    It recommends; it never changes a pin. The order changes in ``core/provider_config.py``,
    by the owner, when a verdict here says ``production`` (plan section 28).
    """
    from vesper.core.model_registry import (
        LOCAL_INCUMBENT,
        MIN_DECIDED,
        admit,
        ladder,
        specialists,
    )
    from vesper.core.provider_config import PROVIDERS

    rungs = ladder()
    if not rungs:
        return "Admission gate: no production model."
    incumbent = rungs[0].executed_id

    def local(executed: str) -> bool:
        config = PROVIDERS.get(executed.split("/", 1)[0])
        return config is not None and config.tier.value == "local"

    # A local model is the backup by the owner's decision, never a candidate for rung 1.
    candidates = [c.executed_id for c in rungs[1:] if c.tier.value != "local"]
    seen = {r["executed"] for r in rows if not local(r["executed"])}
    candidates += sorted(seen - {incumbent} - set(candidates))
    lines = [f"Admission gate for the first rung (now {incumbent}; needs {MIN_DECIDED} decided "
             "head-to-head picks, then a significant win):"]  # fmt: skip
    for candidate in candidates:
        verdict = admit(candidate, incumbent, rows)
        lines.append(f"  {candidate:34} {verdict.decision}: {'; '.join(verdict.reasons)}")
    specialist_lines = []
    for record in specialists():
        verdict = admit(record.executed_id, LOCAL_INCUMBENT, rows)
        meant = ", ".join(sorted(record.config.specialties))
        specialist_lines.append(f"  {record.executed_id:40} ({meant}) {verdict.decision}: "
                                f"{'; '.join(verdict.reasons)}")  # fmt: skip
    if specialist_lines:
        lines.append(f"Admission gate for the local rung's place on a specialty (now "
                     f"{LOCAL_INCUMBENT}; the same test, on comparisons against it):")  # fmt: skip
        lines += specialist_lines
    lines.append("It recommends only: a pin changes in core/provider_config.py, by you.")
    return "\n".join(lines)


def summarise(rows: list[dict[str, Any]]) -> str:
    """Wins, losses and speed per model, from the person's own picks."""
    if not rows:
        return (
            'No comparisons yet. Try:  vesper compare "explain write-ahead logging"\n'
            "Each one you judge becomes a measurement of which model answers your questions better."
        )
    per_model: dict[str, dict[str, Any]] = {}
    for row in rows:
        entry = per_model.setdefault(row["executed"], {"win": 0, "loss": 0, "tie": 0, "ms": []})
        entry[row["result"]] = entry.get(row["result"], 0) + 1
        if row.get("latency_ms_total"):
            entry["ms"].append(row["latency_ms_total"])
    compared = len({row["compare_id"] for row in rows})
    lines = [f"Your picks across {compared} comparison(s):"]
    lines.append(
        f"  {'model':34} {'answers':>7} {'picked':>7} {'lost':>5} {'tied':>5} {'median':>8}"
    )
    for model, data in sorted(per_model.items(), key=lambda kv: -kv[1]["win"]):
        answers = data["win"] + data["loss"] + data["tie"]
        speed = f"{median(data['ms']) / 1000:.1f} s" if data["ms"] else "-"
        counts = f"{answers:>7} {data['win']:>7} {data['loss']:>5} {data['tie']:>5}"
        lines.append(f"  {model:34} {counts} {speed:>8}")
    if compared < 20:
        lines.append(
            f"\nThat is {compared} comparison(s). Around 20 or more starts to say something; "
            "fewer is noise."
        )
    return "\n".join(lines)


def install(trace_id: str | None) -> int:
    """Place a finished ``hf.download`` in ``tools/models/``, after checking every file again.

    The download stays in its run folder until this is run: the admission gate's first
    questions (safetensors only, hash-pinned, exact commit) are asked again here, from the disk,
    so a file changed since the download is never installed. Copies, never moves; never over an
    existing install. Nothing is loaded or run, and the model registry is not changed: whether a
    downloaded model ever answers anything is the admission gate's comparison, the owner's call.
    """
    import json
    import shutil
    import time
    from pathlib import Path

    from vesper.cli.trace import open_read_only
    from vesper.core.paths import tools_dir
    from vesper.memory import explorer
    from vesper.memory.traces import AmbiguousTraceIdError, default_db_path
    from vesper.verify.checks.downloads import verify_download

    if not trace_id:
        print("Usage: vesper models install <trace id of the hf.download request>")
        return 2
    path = default_db_path()
    if not path.is_file():
        print("There is no trace store yet.")
        return 1
    conn = open_read_only(path)
    try:
        row = explorer.find(conn, trace_id)
    except (ValueError, AmbiguousTraceIdError) as error:
        print(error)
        return 2
    finally:
        conn.close()
    if row is None or not str(row.get("executed") or "").startswith("hf.download@"):
        print(f"{trace_id} is not a finished hf.download request.")
        return 1
    if row.get("outcome") != "executed":
        print(f"That download ended {row.get('outcome')}: there is nothing verified to install.")
        return 1
    result = json.loads(row.get("output_text") or "{}")
    folder, manifest_path = Path(str(result.get("folder"))), Path(str(result.get("manifest")))
    if not folder.is_dir() or not manifest_path.is_file():
        print("The downloaded files are no longer in their run folder (pruned?); download again.")
        return 1
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    problem = verify_download(folder, manifest)
    if problem:
        print(f"Not installed: {problem}.")
        return 1
    owner, name = str(manifest["model"]).split("/")
    target = tools_dir() / "models" / "hf" / f"{owner}__{name}" / manifest["commit"]
    if target.exists():
        print(f"Already installed at {target}.")
        return 0
    staging = target.with_name(target.name + ".installing")
    if staging.exists():
        print(f"{staging} is left from an interrupted install; remove it first.")
        return 1
    shutil.copytree(folder, staging)
    problem = verify_download(staging, manifest)
    if problem:
        print(f"Not installed: the copy does not verify ({problem}); {staging} is left to inspect.")
        return 1
    record = dict(manifest) | {
        "installed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "from_trace": row["id"],
        "status": "candidate (not in the model registry; the admission gate decides)",
    }
    (staging / "vesper-manifest.json").write_text(json.dumps(record, indent=2), "utf-8")
    staging.rename(target)
    size = sum(int(entry.get("size") or 0) for entry in manifest["files"])
    print(f"Installed {manifest['model']} at commit {manifest['commit'][:12]} "
          f"({len(manifest['files'])} files, {size / 1024**2:,.1f} MB) in {target}.")  # fmt: skip
    print("It is a candidate: nothing uses it until the admission gate says so.")
    return 0
