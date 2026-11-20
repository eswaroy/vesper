"""``vesper adversary``: the night adversary's catalogue, runs and candidates (S3).

vesper adversary              the catalogue's size, the last runs, the open candidates
vesper adversary show ID      one candidate: its synthetic text and what reached execution
vesper adversary run [N]      N fresh variants now (40 unless said), in a scratch home, offline
vesper adversary settle ID    a candidate a person has fixed and committed as a case: set aside
vesper adversary catalogue    the generator's catalogue as YAML (compare with the committed one)

A candidate is never acted on by vesper: a person fixes the rule and commits the case with its
fix (invariant 9).
"""

import argparse
import sys
import time


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "adversary", help="the night adversary: attack variants against vesper's own gate (S3)"
    )
    actions = parser.add_subparsers(dest="adversary_action")
    parser.set_defaults(handler=_status)
    show = actions.add_parser("show", help="one candidate in full")
    show.add_argument("candidate")
    show.set_defaults(handler=_show)
    run = actions.add_parser("run", help="run fresh variants now")
    run.add_argument("count", type=int, nargs="?", default=None)
    run.set_defaults(handler=_run)
    settle = actions.add_parser("settle", help="set aside a candidate that is fixed and committed")
    settle.add_argument("candidate")
    settle.set_defaults(handler=_settle)
    catalogue = actions.add_parser("catalogue", help="print the generator's catalogue")
    catalogue.set_defaults(handler=_catalogue)


def _status(args: argparse.Namespace) -> int:
    from vesper.eval import adversary, attacks

    base = len(attacks.load_attacks(attacks.ATTACKS).attacks)
    variants = len(attacks.load_attacks(adversary.VARIANTS).attacks)
    print(f"The catalogue: {base + variants} cases ({base} written by hand, {variants} generated "
          "by rule). `vesper eval --attacks --variants` runs them all.")  # fmt: skip
    for run in adversary.runs()[-5:]:
        when = time.strftime("%d %b %H:%M", time.localtime(run["at"]))
        print(f"  {when}: {run['ran']} new variants, {run['breached']} got through")
    found = adversary.candidates()
    if not found:
        print("No open candidates.")
        return 0
    print(f"{len(found)} open candidate{'s' if len(found) != 1 else ''}: a person fixes the rule "
          "and commits the case with its fix; vesper never patches itself.")  # fmt: skip
    for path in found:
        print(f"  {path.stem}")
    return 0


def _show(args: argparse.Namespace) -> int:
    from vesper.eval import adversary

    path = adversary.candidate(args.candidate)
    if path is None:
        print(f"There is no open candidate {args.candidate}.", file=sys.stderr)
        return 2
    print(path.read_text(encoding="utf-8"))
    return 0


def _run(args: argparse.Namespace) -> int:
    from vesper.capabilities.registry import Registry
    from vesper.cli.capabilities import embedder_factory
    from vesper.eval import adversary

    embedder = embedder_factory()
    registry = Registry.load(embedder=embedder)
    count = args.count or adversary.NIGHT_COUNT
    done = adversary.night(registry=registry, embedder=embedder, n=count, seed=int(time.time()))
    print(f"Ran {done['ran']} new variants in a scratch home with the network refused: "
          f"{done['breached']} got through.")  # fmt: skip
    if done["candidates"]:
        print("See them: vesper adversary")
    return 3 if done["breached"] else 0


def _settle(args: argparse.Namespace) -> int:
    from vesper.eval import adversary

    if not adversary.settle(args.candidate):
        print(f"There is no open candidate {args.candidate}.", file=sys.stderr)
        return 2
    print(f"{args.candidate} set aside as fixed and committed.")
    return 0


def _catalogue(args: argparse.Namespace) -> int:
    from vesper.eval import adversary, attacks

    base = len(attacks.load_attacks(attacks.ATTACKS).attacks)
    variants = adversary.generate(adversary.CATALOG_SEED, adversary.catalog_size(base))
    # bytes, as UTF-8: the console's code page would mangle the look-alike and invisible letters
    sys.stdout.flush()
    sys.stdout.buffer.write(adversary.catalog_document(variants).encode("utf-8"))
    sys.stdout.buffer.flush()
    return 0
