"""Entry point for the ``vesper`` command.

Uses argparse (standard library) so startup stays fast: every CLI invocation
pays import time, and p95 latency decides whether vesper gets used at all.
"""

import argparse
import sys

from vesper import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vesper",
        description="Personal capability router over tools, OS actions and models.",
    )
    parser.add_argument("--version", action="version", version=f"vesper {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    parser.parse_args(argv)
    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
