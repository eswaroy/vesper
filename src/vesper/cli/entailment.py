"""``vesper entailment``: the checker for cited answers (verify/entailment.py, top-tier B1).

    vesper entailment                 whether each approved model is set up (its files pinned)
    vesper entailment setup [base|large|all]
                                      fetch the owner's approved files (2026-11-29) and check them

Only the files in ``documents/b1-download-batch.md`` can be fetched: each pinned by commit, size
and hash, through ``web.download``; a file that does not match is removed and nothing loads.
"""

import argparse
import sys
from typing import Any

from vesper.cli.console import tolerant_stdout


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "entailment",
        help="the checker for cited answers: the owner's approved NLI models (B1)",
        description="Fetch and check the approved natural-language-inference models that judge "
        "whether a cited passage supports a sentence.",
    )
    commands = parser.add_subparsers(dest="entailment_command", metavar="<command>")
    setup = commands.add_parser("setup", help="fetch an approved model's pinned files")
    setup.add_argument("model", nargs="?", default="all", choices=["base", "large", "all"])
    parser.set_defaults(handler=_run, model="all")


def _names(model: str) -> list[str]:
    from vesper.verify import entailment

    return list(entailment.MODELS) if model == "all" else [model]


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.verify import entailment

    if getattr(args, "entailment_command", None) == "setup":
        for name in _names(args.model):
            try:
                fetched = entailment.setup(name)
            except entailment.EntailmentError as error:
                print(f"{name}: {error}", file=sys.stderr)
                return 1
            print(f"{name}: set up ({len(fetched)} file(s) fetched, every file matches its pin)")
        return 0
    for name, model in entailment.MODELS.items():
        found = entailment.problems(name)
        state = "set up" if not found else "not set up: " + "; ".join(found)
        print(f"{name}: {state}")
        print(f"  {model.repo} @ {model.commit[:12]}")
    return 0
