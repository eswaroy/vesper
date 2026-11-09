"""``vesper build``: the build loop's flight recorder (P9). Reads only; nothing starts a build yet.

vesper build              the builds on record, newest first
vesper build show N       each iteration: strategy, cost, verdict, what failed
"""

import argparse
import json


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser("build", help="the build loop's flight recorder")
    sub = parser.add_subparsers(dest="action")
    parser.set_defaults(handler=_list)
    show = sub.add_parser("show", help="one build, iteration by iteration")
    show.add_argument("id", type=int)
    show.set_defaults(handler=_show)


def _open() -> object:
    from vesper.cli.store import store_key
    from vesper.memory import builds
    from vesper.memory.traces import default_db_path

    return builds.BuildStore(key=store_key(default_db_path()))


def _list(args: argparse.Namespace) -> int:
    with _open() as store:
        rows = store.builds()
    if not rows:
        print("No builds on record.")
    for row in rows:
        state = row["stop"] or row["state"]
        print(f"{row['id']:>4}  {state:<14} ${row['spent_usd']:<6.2f} {row['title']}")
    return 0


def _show(args: argparse.Namespace) -> int:
    with _open() as store:
        build = store.build(args.id)
        if build is None:
            print(f"No build {args.id}.")
            return 2
        history = store.iterations(args.id)
        decisions = store.decisions(args.id)
    print(f"{build['title']}: {build['stop'] or build['state']}, ${build['spent_usd']:.2f} spent")
    for step in history:
        failed = len(step.sensors.get("failed", {}))
        print(f"  {step.number:>3}  {step.strategy:<6} {step.verdict or step.stage:<9} "
              f"${step.cost_usd:<5.2f} {failed} failing  {step.summary[:60]}")  # fmt: skip
    for row in decisions:
        print(f"  asked at {row['iteration']}: {row['question']} -> {row['answer'] or '(stopped)'}")
    print(json.dumps(json.loads(build["budget"])))
    return 0
