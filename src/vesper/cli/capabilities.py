"""``vesper capabilities`` — list what is registered, check it, and see what matches.

``check`` is what the registry does at startup, run on demand: parse every spec,
import every handler, confirm every verifier check exists, resolve every step and
fixture, and refuse a trigger that fires on another capability's examples. Run it
before committing a spec.

``match`` prints the raw intent index for a request — scores only, no thresholds
and no dispatch. The resolver's thresholds are a separate, measured decision; this
is the instrument you look at while setting them.
"""

import argparse
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from vesper.cli.console import tolerant_stdout

if TYPE_CHECKING:
    from vesper.capabilities.registry import Registry

# The registry and loader are imported inside the commands that use them, so building the
# parser (which every vesper command does) does not load them.


def _default_embedder() -> Any:
    from vesper.triage import embed

    if not embed.is_installed():
        print("error: embedding model missing; run `vesper import claude` first", file=sys.stderr)
        raise SystemExit(1)
    return embed.BgeSmallEmbedder()


# Tests replace this; nothing else should.
embedder_factory: Callable[[], Any] = _default_embedder


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser("capabilities", help="list, check and match capability specs")
    kinds = parser.add_subparsers(dest="action", metavar="<action>", required=True)

    listing = kinds.add_parser("list", help="one line per registered capability")
    _add_specs_option(listing)
    listing.set_defaults(handler=_list)

    check = kinds.add_parser(
        "check",
        help="validate every spec, handler, check name, step reference and fixture",
        description="What the registry does at startup: parse every spec, import every "
        "handler, confirm every verifier check is registered, resolve every step and "
        "fixture, and refuse a trigger that fires on another capability's examples. "
        "Exit code 1 means something would fail at run time.",
    )
    _add_specs_option(check)
    check.set_defaults(handler=_check)

    match = kinds.add_parser(
        "match",
        help="show which capabilities a request looks like (scores only, no dispatch)",
        description="Raw intent-index output for a request: triggers that fire, then the "
        "ranked bi-encoder scores. No thresholds are applied and nothing is executed.",
    )
    match.add_argument("text", help="the request to match, in quotes")
    match.add_argument("--limit", type=int, default=5, help="how many to show (default 5)")
    _add_specs_option(match)
    match.set_defaults(handler=_match)


def _add_specs_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--specs", type=Path, default=None, help="specs directory to read")


def _load(args: argparse.Namespace, *, validate: bool = True) -> "Registry | None":
    """Load the registry, printing every problem rather than raising at the user."""
    from vesper.capabilities import loader
    from vesper.capabilities.registry import Registry, RegistryError

    try:
        if validate:
            return Registry.load(args.specs)
        return Registry(loader.load_specs(args.specs), specs_root=args.specs)
    except (RegistryError, loader.SpecCollectionError) as error:
        print(error)
    except FileNotFoundError as error:
        print(f"error: {error}")
    return None


def _list(args: argparse.Namespace) -> int:
    tolerant_stdout()
    # Listing does not validate: you want to see a broken capability, not be
    # refused the listing because of it. `check` is what judges.
    registry = _load(args, validate=False)
    if registry is None:
        return 1
    if not len(registry):
        print("No capabilities registered yet.")
        return 0

    width = max(len(spec.id) for spec in registry.specs)
    print(f"{len(registry)} capabilit{'y' if len(registry) == 1 else 'ies'}")
    for spec in registry.specs:
        print(
            f" {' ' if spec.resolvable else '!'} {spec.id:<{width}}  {spec.version:<8} "
            f"{spec.capability_class:<9} {spec.status:<11} {spec.side_effects}"
        )
    return 0


def _check(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.capabilities.registry import Registry, RegistryError

    try:
        Registry.load(args.specs)
    except RegistryError as error:
        print(f"{len(error.problems)} problem(s):")
        for problem in error.problems:
            print(f"  - {problem}")
        return 1
    except FileNotFoundError as error:
        print(f"error: {error}")
        return 1

    registry = _load(args, validate=False)
    if registry is None:
        return 1
    print(
        f"{len(registry)} spec(s) valid: handlers import, checks exist, steps resolve, "
        "fixtures present, triggers do not collide."
    )
    return 0


def _match(args: argparse.Namespace) -> int:
    tolerant_stdout()
    registry = _load(args)
    if registry is None:
        return 1
    if not len(registry):
        print("No capabilities registered yet.")
        return 0

    fired = registry.triggers(args.text)
    if fired:
        label = "trigger" if len(fired) == 1 else "triggers (more than one is a bug in the specs)"
        print(f"Exact {label}: {', '.join(spec.id for spec in fired)}")
    else:
        print("Exact triggers: none")

    from vesper.capabilities.registry import Registry, default_cache
    from vesper.core.resolver import Resolver, Verdict

    embedder = embedder_factory()
    with default_cache() as cache:
        registry = Registry(registry.specs, specs_root=registry.specs_root, cache=cache)
        (vector,) = embedder.embed([args.text])
        matches = registry.index(embedder).rank(vector, limit=args.limit)
        resolution = Resolver(registry).resolve(args.text, vector)

    print(f"\nIntent index (no thresholds applied):\n{'':<2}{'capability':<28} score   pos   anti")
    for match in matches:
        flag = " <- penalised by an anti_example" if match.penalised else ""
        print(
            f"  {match.spec.id:<28} {match.score:5.3f} {match.positive:5.3f} "
            f"{match.anti:5.3f}  {_quote(match.matched_text)}{flag}"
        )

    # What the resolver would do. Nothing is executed.
    target = f" {resolution.capability.id}" if resolution.capability else ""
    print(f"\nDecision: {resolution.verdict}{target} via {resolution.path} — {resolution.reason}")
    if resolution.verdict is Verdict.CLARIFY:
        print(resolution.clarification())
    return 0


def _quote(text: str, width: int = 44) -> str:
    shortened = text if len(text) <= width else text[: width - 3] + "..."
    return f'"{shortened}"'
