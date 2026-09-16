"""``vesper capabilities`` — list what is registered, and check that it is reachable.

``check`` is what the registry does at startup, run on demand: parse every spec,
import every handler, resolve every COMPOSITE step, and confirm every smoke-test
fixture exists. Run it before committing a spec.
"""

import argparse
from pathlib import Path
from typing import Any

from vesper.capabilities import loader
from vesper.capabilities.spec import CapabilitySpec, SpecError
from vesper.core.paths import home


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser("capabilities", help="list and check capability specs")
    kinds = parser.add_subparsers(dest="action", metavar="<action>", required=True)

    listing = kinds.add_parser("list", help="one line per registered capability")
    listing.add_argument("--specs", type=Path, default=None, help="specs directory to read")
    listing.set_defaults(handler=_list)

    check = kinds.add_parser(
        "check",
        help="validate every spec, handler, step reference and smoke-test fixture",
        description="What the registry does at startup: parse every spec, import every "
        "handler, confirm every verifier check is registered, resolve every step and "
        "fixture. Exit code 1 means something would fail at run time.",
    )
    check.add_argument("--specs", type=Path, default=None, help="specs directory to read")
    check.set_defaults(handler=_check)


def _load(args: argparse.Namespace) -> tuple[CapabilitySpec, ...] | None:
    try:
        return loader.load_specs(args.specs)
    except (loader.SpecCollectionError, SpecError) as error:
        print(error)
        return None
    except FileNotFoundError as error:
        print(f"error: {error}")
        return None


def _list(args: argparse.Namespace) -> int:
    specs = _load(args)
    if specs is None:
        return 1
    if not specs:
        print("No capabilities registered yet.")
        return 0

    width = max(len(spec.id) for spec in specs)
    print(f"{len(specs)} capabilit{'y' if len(specs) == 1 else 'ies'}")
    for spec in specs:
        marker = " " if spec.resolvable else "!"
        print(
            f" {marker} {spec.id:<{width}}  {spec.version:<8} {spec.capability_class:<9} "
            f"{spec.status:<11} {spec.side_effects}"
        )
    return 0


def _check(args: argparse.Namespace) -> int:
    specs = _load(args)
    if specs is None:
        return 1

    # Imported here, not at module scope: verify depends on capabilities, so the
    # dependency only ever points one way.
    from vesper import verify

    problems = [
        *loader.check_handlers(specs),
        *loader.check_composite_references(specs),
        *loader.check_fixtures(specs, home()),
        *(
            f"{spec.id}: verifier names no such check: {', '.join(missing)}"
            for spec in specs
            if (missing := verify.unknown_checks(spec))
        ),
    ]
    if problems:
        print(f"{len(problems)} problem(s):")
        for problem in problems:
            print(f"  - {problem}")
        return 1

    print(
        f"{len(specs)} spec(s) valid: handlers import, checks exist, steps resolve, "
        "fixtures present."
    )
    return 0
