"""``vesper rerank``: the second retrieval stage (memory/corpus/rerank.py, top-tier B2).

    vesper rerank                     whether each approved reranker is set up (its files pinned)
    vesper rerank setup [minilm|mxbai|bge|all]
                                      fetch the owner's approved files (2026-12-02), check them,
                                      and make bge's int8 graph from its pinned fp32 one

Only the files in ``documents/b2-download-batch.md`` can be fetched: each pinned by commit, size
and hash, through ``web.download``; a file that does not match is removed and nothing loads.
"""

import argparse
import sys
from typing import Any

from vesper.cli.console import tolerant_stdout


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "rerank",
        help="the second retrieval stage: the owner's approved rerankers (B2)",
        description="Fetch and check the approved cross-encoders that reorder the first stage's "
        "hits from the owner's files.",
    )
    commands = parser.add_subparsers(dest="rerank_command", metavar="<command>")
    setup = commands.add_parser("setup", help="fetch an approved model's pinned files")
    setup.add_argument("model", nargs="?", default="all", choices=["minilm", "mxbai", "bge", "all"])
    parser.set_defaults(handler=_run, model="all")


def _names(model: str) -> list[str]:
    from vesper.memory.corpus import rerank

    return list(rerank.MODELS) if model == "all" else [model]


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.memory.corpus import rerank

    if getattr(args, "rerank_command", None) == "setup":
        for name in _names(args.model):
            try:
                fetched = rerank.setup(name)
            except rerank.RerankError as error:
                print(f"{name}: {error}", file=sys.stderr)
                return 1
            done = ", ".join(fetched) or "nothing new"
            print(f"{name}: set up ({done}); every file matches its pin")
        return 0
    for name, model in rerank.MODELS.items():
        found = rerank.problems(name)
        state = "set up" if not found else "not set up: " + "; ".join(found)
        print(f"{name}: {state}")
        print(f"  {model.repo} @ {model.commit[:12]}")
    return 0
