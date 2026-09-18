"""Entry point for the ``vesper`` command.

Uses argparse (standard library) so startup stays fast: every CLI invocation
pays import time, and p95 latency decides whether vesper gets used at all.
Heavy dependencies (keyring, models) are imported only by the commands that need them.
"""

import argparse
import sys

from vesper import __version__
from vesper.cli import analyze as analyze_cli
from vesper.cli import ask as ask_cli
from vesper.cli import capabilities as capabilities_cli
from vesper.cli import eval as eval_cli
from vesper.cli import importer as import_cli
from vesper.cli import office as office_cli
from vesper.cli import secrets as secrets_cli


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vesper",
        description="Personal capability router over tools, OS actions and models.",
    )
    parser.add_argument("--version", action="version", version=f"vesper {__version__}")
    subparsers = parser.add_subparsers(dest="command", metavar="<command>")
    analyze_cli.register(subparsers)
    ask_cli.register(subparsers)
    capabilities_cli.register(subparsers)
    eval_cli.register(subparsers)
    import_cli.register(subparsers)
    office_cli.register(subparsers)
    secrets_cli.register(subparsers)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    handler = getattr(args, "handler", None)
    if handler is None:
        parser.print_help()
        return 0
    return handler(args)


if __name__ == "__main__":
    sys.exit(main())
