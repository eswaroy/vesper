"""``vesper models`` — which models vesper can use, which have a key, and how they compare.

    vesper models              the models, in the order vesper tries them, and which keys are stored
    vesper models --results    your own verdicts from `vesper compare`, per model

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
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    if args.results:
        return print_results()
    print_models()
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
        if vault is None:
            key = "unknown (the vault is locked)"
        elif vault.has(config.secret_name):
            key = "stored"
        else:
            key = f"MISSING: vesper secrets set {config.secret_name}"
        free = "free tier" if config.free_tier else "paid"
        print(
            f"  {name:8} {config.model:26} {config.tier.value:7} {free:10} "
            f"accepts {config.max_sensitivity.value} only   key: {key}"
        )
        record = record_for(config.executed_id)
        if record is not None:
            print(
                f"           rung {record.rung}, {record.status}, evidence {record.evidence}: "
                f"{record.evidence_note}"
            )
    print(
        '\n  vesper ask --provider groq "..."    one model, no fallback\n'
        '  vesper compare "your question"       ask each, blind, and pick the better answer\n'
        "  vesper models --results              your picks so far\n"
        "\nFree tiers may train on what you send, so they only ever get ordinary content.\n"
        "Pins change only in src/vesper/core/provider_config.py, after a new measurement."
    )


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
    from vesper.core.model_registry import MIN_DECIDED, admit, ladder

    rungs = ladder()
    if not rungs:
        return "Admission gate: no production model."
    incumbent = rungs[0].executed_id
    candidates = [c.executed_id for c in rungs[1:]]
    candidates += sorted({r["executed"] for r in rows} - {incumbent} - set(candidates))
    lines = [f"Admission gate for the first rung (now {incumbent}; needs {MIN_DECIDED} decided "
             "head-to-head picks, then a significant win):"]  # fmt: skip
    for candidate in candidates:
        verdict = admit(candidate, incumbent, rows)
        lines.append(f"  {candidate:34} {verdict.decision}: {'; '.join(verdict.reasons)}")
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
