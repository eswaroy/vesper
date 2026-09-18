"""``vesper eval`` — score the router and the tools against the golden set.

Prints one number and every failure. Exit code 1 when an entry fails, so the same
command works in a pre-commit hook or CI: a routing change that breaks an entry
cannot land quietly.
"""

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from vesper.capabilities.registry import Registry, RegistryError, default_cache
from vesper.cli.console import tolerant_stdout
from vesper.eval import (
    DEFAULT_GOLDEN,
    GoldenSetError,
    check_against_registry,
    format_report,
    load_golden,
    run_eval,
)


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "eval",
        help="run the golden set and print the score",
        description="Resolve every request in the golden set, execute the entries that "
        "name fixtures, and print routing accuracy, recall@1, the false-dispatch rate "
        "and latency. Exit code 1 if anything was routed or executed wrongly; asking "
        "for clarification is reported but does not fail the command.",
    )
    parser.add_argument(
        "--golden", type=Path, default=DEFAULT_GOLDEN, help="golden set file to run"
    )
    parser.add_argument(
        "--only", metavar="PREFIX", default="", help="only entries whose id starts with PREFIX"
    )
    parser.add_argument(
        "--no-execute",
        action="store_true",
        help="score routing only; do not run any tool",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    try:
        golden = load_golden(args.golden)
    except GoldenSetError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    if args.only:
        golden = golden.matching(args.only)
        if not golden.entries:
            print(f"error: no entries start with {args.only!r}", file=sys.stderr)
            return 1

    from vesper.cli.capabilities import embedder_factory

    embedder = embedder_factory()
    try:
        registry = Registry.load(embedder=embedder, cache=default_cache())
    except RegistryError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    problems = check_against_registry(golden, registry)
    if problems:
        for problem in problems:
            print(f"error: {problem}", file=sys.stderr)
        return 1

    with tempfile.TemporaryDirectory(prefix="vesper-eval-") as scratch:
        report = run_eval(
            golden,
            registry,
            embedder,
            execute=not args.no_execute,
            runs_root=Path(scratch) / "runs",
        )
        if args.json:
            print(json.dumps(report.as_dict(), indent=2))
        else:
            print(format_report(report))
    # Only a wrong decision fails the command. Asking instead of deciding is reported
    # but never gates: it is what the resolver is meant to do near its threshold.
    return 1 if report.regressions else 0
