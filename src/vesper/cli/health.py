"""``vesper health`` — does every capability still work on this machine? (plan section 25)

    vesper health              run every smoke test and environment check now (~a minute)
    vesper health --only ID    one capability
    vesper health --list       what is set aside, and why; runs nothing
    vesper health --fix        repair what vesper can itself, after asking, then check again
    vesper health --json       the same, machine-readable

A failed smoke test sets the capability aside (DEGRADED: the resolver says it cannot run, never
routes it elsewhere silently); a passing one, or a passing environment check, takes it back.
The weekly ``health.weekly`` trigger runs exactly this. Every run writes one content-free trace
row (``executed = maintenance.health``): counts and capability ids.

``--fix`` can restart the LibreOffice listener, the one local service vesper runs. A missing
program in ``tools/`` it does not fetch: GitHub serves release files through a signed redirect
the egress gate refuses, and loosening that is the owner's decision, so it prints where the file
comes from and its checksum instead.
"""

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_UNHEALTHY = 1
EXIT_REFUSED = 2


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "health",
        help="does every capability still work here? smoke tests, and what is set aside",
        description="Run every capability's smoke test and the environment its preconditions "
        "name; set aside what fails, take back what passes.",
    )
    parser.add_argument("--only", metavar="ID", help="one capability")
    parser.add_argument("--list", action="store_true", help="what is set aside; runs nothing")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="check and report; set nothing aside, take nothing back",
    )
    parser.add_argument("--fix", action="store_true", help="repair what vesper can, after asking")
    parser.add_argument("--yes", action="store_true", help="with --fix: do not ask first")
    parser.add_argument("--json", action="store_true", help="machine-readable")
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.capabilities import health
    from vesper.capabilities.registry import Registry, RegistryError

    state = health.HealthState.open()
    if args.list:
        return _list(state, args.json)
    try:
        registry = Registry.load()
    except RegistryError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_REFUSED
    if args.only and args.only not in registry:
        print(f"error: no capability {args.only!r}", file=sys.stderr)
        return EXIT_REFUSED
    if args.fix:
        code = _fix(args)
        if code:
            return code
    from vesper.capabilities import checkup

    if args.dry_run:  # the same checks against a throwaway copy of the marks
        scratch = Path(tempfile.mkdtemp(prefix="vesper-health-")) / "status.json"
        state = health.HealthState(scratch, dict(state.marks))
    started = time.perf_counter()
    report = checkup.run(registry, state, only=args.only, secrets_present=secret_names())
    elapsed_ms = round((time.perf_counter() - started) * 1000)
    if not args.dry_run:
        _trace(report, elapsed_ms)
    if args.json:
        extra = {"ms": elapsed_ms, "dry_run": args.dry_run}
        print(json.dumps(report.as_dict() | extra, indent=2))
    else:
        print(checkup.format_report(report))
        dry = " (dry run: nothing set aside or taken back)" if args.dry_run else ""
        print(f"checked in {elapsed_ms / 1000:.1f} s{dry}")
    return EXIT_UNHEALTHY if report.failed else 0


def _trace(report: Any, elapsed_ms: int) -> None:
    """One content-free row for the run (invariant 1): counts and capability ids."""
    from vesper.cli.store import store_key
    from vesper.core.enums import Outcome, ResolutionPath, Route, SideEffectLevel, Tier
    from vesper.memory.traces import TraceRecord, TraceWriter, default_db_path

    path = default_db_path()
    record = TraceRecord(
        entry_point="cli", raw_text="vesper health", sensitivity="NORMAL",
        retention_class="NORMAL", resolution_path=ResolutionPath.NONE, propensity=1.0,
        route=Route.TOOL, executed="maintenance.health", tier=Tier.TOOL,
        side_effect_level=SideEffectLevel.FILESYSTEM_READ, outcome=Outcome.EXECUTED,
        output_text=report.line(), params_json=report.trace_detail(), latency_ms_total=elapsed_ms,
    )  # fmt: skip
    with TraceWriter(path, key=store_key(path)) as writer:
        writer.submit(record)


def _list(state: Any, as_json: bool) -> int:
    from vesper.capabilities import health

    if as_json:
        print(json.dumps(health.as_rows(state.marks), indent=2))
        return 0
    if not state.marks:
        print("Nothing is set aside: every capability may be offered.")
        return 0
    for mark in sorted(state.marks.values(), key=lambda m: m.capability):
        print(f"{mark.capability} {mark.version}: {mark.describe()}")
    print("`vesper health` checks them again (a passing check takes a capability back).")
    return 0


def secret_names() -> list[str] | None:
    """The names of the secrets the vault holds (never their values); None when unreadable,
    so a capability needing one is reported as not configured only when that is known."""
    try:
        from vesper.cli import secrets as secrets_cli
        from vesper.cli.session import _secret_names

        return sorted(_secret_names(secrets_cli.vault_factory()))
    except Exception:  # noqa: BLE001 - no vault here: secrets are treated as unknown, not absent
        return None


def _fix(args: argparse.Namespace) -> int:
    """Plan the repairs vesper can make itself, ask, and make them. Then the check runs."""
    from vesper.capabilities import checkup

    plan = checkup.repairs()
    if not plan.steps and not plan.manual:
        print("Nothing for --fix to repair: every program is where it should be.")
        return 0
    for step in plan.manual:
        print(f"  by hand: {step}")
    if not plan.steps:
        return 0
    print("vesper would:")
    for step in plan.steps:
        print(f"  - {step.describe()}")
    if not args.yes:
        if not sys.stdin.isatty():
            print("Nothing was done: there is no terminal to ask in (--yes to go ahead).")
            return EXIT_REFUSED
        if input("Go ahead? [y/N] ").strip().lower() not in {"y", "yes"}:
            print("Nothing was done.")
            return EXIT_REFUSED
    for step in plan.steps:
        print(f"  {step.describe()}: {step.apply()}")
    return 0
