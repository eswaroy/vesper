"""``vesper connectors`` — what each connected account lets vesper do, reviewed for the least that
works (W02, ``core/connectors.py``).

    vesper connectors           Google, GitHub, the MCP servers, Kaggle, Bluesky, Tavily, the
                                model keys, the browser extension, and the agents given vesper
    vesper connectors --json    the same as JSON

Read-only: names and scopes only (never a value), nothing sent, no trace written. Narrowing an
account is done at the service; each finding says where.
"""

import argparse
import json
from typing import Any

from vesper.cli.console import tolerant_stdout


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "connectors", help="what each connected account lets vesper do (read-only)",
        description="Review every account and connection vesper uses: what it allows, what uses "
        "it, and whether that is the least that works. Names and scopes only; nothing is sent.",
    )  # fmt: skip
    parser.add_argument("--json", action="store_true", help="print the review as JSON")
    parser.set_defaults(handler=_review)


def _review(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.capabilities.registry import Registry
    from vesper.core import connectors

    found = connectors.review(connectors.read(), Registry.load())
    if args.json:
        print(json.dumps([connector.as_dict() for connector in found], indent=1))
        return 0
    print("What each connected account lets vesper do (names and scopes only; nothing sent)")
    seen = {None: "not visible to vesper", True: "yes", False: "no"}
    for connector in found:
        print(f"\n{connector.name:<28}{connector.verdict}")
        print(f"  connected  {seen[connector.connected]}")
        if connector.allows:
            print(f"  allows     {'; '.join(connector.allows)}")
        if connector.used_by:
            print(f"  used by    {', '.join(connector.used_by)}")
        for note in connector.findings:
            print(f"  - {note}")
    return 0
