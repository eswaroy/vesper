"""``vesper cache`` — how often an earlier answer was served, and how often that was wrong.

    vesper cache            hits and false hits, by tier, over all live history
    vesper cache --json     the same, machine-readable

The hit rate alone is a vanity metric: serving a stale answer is much worse than missing a hit
(plan section 20). A **false hit** is a served answer the person then rated bad or asked again
for at once; its source is never served again. Counts only; no text is read, and looking
writes no trace.
"""

import argparse
import json
from typing import Any

from vesper.cli.console import tolerant_stdout


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "cache",
        help="how often an earlier model answer was reused, and how often that was wrong",
        description="Answer-cache hits and false hits (rated bad or re-asked), by tier.",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable")
    parser.set_defaults(handler=_run)


def render(data: dict[str, Any]) -> str:
    lines = [
        "answer cache (model answers only; a tool's work is never served from it)",
        f"  {data['hits']} hit(s) of {data['model_requests']} request(s) a model would answer "
        f"({data['hit_rate'] * 100:.1f}%)",
        f"  {data['false_hits']} false hit(s) ({data['false_hit_rate'] * 100:.1f}% of hits): "
        "rated bad or asked again at once",
    ]
    for tier, counts in sorted(data["by_tier"].items()):
        lines.append(f"    {tier:9} {counts['hits']:>5} hit(s)  {counts['false_hits']:>4} false")
    if not data["hits"]:
        lines.append("  No answer has been served from the cache yet.")
    return "\n".join(lines)


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.memory import cache
    from vesper.memory.traces import TraceStore, default_db_path

    if not default_db_path().is_file():
        data = cache.stats_empty()
    else:
        from vesper.cli.store import store_key

        with TraceStore(key=store_key(default_db_path())) as store:
            data = cache.stats(store)
    print(json.dumps(data, indent=2) if args.json else render(data))
    return 0
