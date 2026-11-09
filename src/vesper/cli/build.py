"""``vesper build``: the build loop's flight recorder and the two things only typed here (P10).

vesper build                       the builds on record, newest first
vesper build show N                each unit and iteration: strategy, cost, verdict, what failed
vesper build deps N FILE           a build's dependencies from a hash-pinned lockfile (D9): the one
                                   step with the network on; asks first
vesper build agent add NAME PROG   register an Agent Client Protocol agent (a full path)
vesper build agent list            the agents registered
vesper build proposals             proposed builds waiting in the inbox (nothing starts from one)

Builds start in words, each stage through the gate: "start a build of ...", "approve build 3".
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
    deps = sub.add_parser("deps", help="install a build's dependencies from a pinned lockfile")
    deps.add_argument("id", type=int)
    deps.add_argument("file")
    deps.set_defaults(handler=_deps)
    agent = sub.add_parser("agent", help="Agent Client Protocol agents")
    verbs = agent.add_subparsers(dest="verb", required=True)
    add = verbs.add_parser("add")
    add.add_argument("name")
    add.add_argument("program")
    add.add_argument("args", nargs="*")
    add.set_defaults(handler=_agent_add)
    verbs.add_parser("list").set_defaults(handler=_agent_list)
    sub.add_parser("proposals", help="proposed builds in the inbox").set_defaults(
        handler=_proposals
    )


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


def _deps(args: argparse.Namespace) -> int:
    import sys
    from pathlib import Path

    from vesper.jobs.build import environment

    lock = Path(args.file).read_text(encoding="utf-8")
    if problems := environment.lock_problems(lock):
        print("\n".join(problems))
        return 2
    pins = environment.pins(lock)
    print(f"Build {args.id} would install, wheels only, from PyPI, each checked against its hash:")
    for pin in pins:
        print(f"  {pin.name}=={pin.version}")
    print("This is the one step with the network on; everything after it runs offline.")
    if not sys.stdin.isatty() or input("Go ahead? [y/N] ").strip().lower() != "y":
        print("Nothing was installed.")
        return 1
    with _open() as store:
        if store.build(args.id) is None:
            print(f"No build {args.id}.")
            return 2
        try:
            made = environment.build_image(lock)
        except RuntimeError as error:
            print(str(error))
            return 1
        approvals = json.loads(store.build(args.id)["approvals"])
        approvals |= {"imports": made["imports"], "licences": made["licence_problems"]}
        store.set_build(args.id, lockfile=lock, image=made["image"],
                        approvals=json.dumps(approvals))  # fmt: skip
    for problem in made["licence_problems"]:
        print(problem)
    print(f"Build {args.id} now runs in {made['image']}, with the network off.")
    return 0


def _proposals(args: argparse.Namespace) -> int:
    with _open() as store:
        rows = store.proposals()
    if not rows:
        print("No proposed builds.")
    for row in rows:
        print(f"{row['id']:>4}  {row['goal']}")
    return 0


def _agent_add(args: argparse.Namespace) -> int:
    from vesper.jobs.build import acp

    try:
        acp.register(args.name, args.program, args.args)
    except acp.AcpError as error:
        print(str(error))
        return 2
    print(f'Registered. "start a build of ... with the {args.name} agent" uses it.')
    return 0


def _agent_list(args: argparse.Namespace) -> int:
    from vesper.jobs.build import acp

    for name, agent in acp.agents().items():
        print(f"{name}: {agent['program']}")
    return 0


def _show(args: argparse.Namespace) -> int:
    with _open() as store:
        build = store.build(args.id)
        if build is None:
            print(f"No build {args.id}.")
            return 2
        history = store.iterations(args.id)
        decisions = store.decisions(args.id)
        children = store.children(args.id)
        steps = {child["id"]: store.iterations(child["id"]) for child in children}
    print(f"{build['title']}: {build['stop'] or build['state']}, ${build['spent_usd']:.2f} spent")
    for step in history:
        failed = len(step.sensors.get("failed", {}))
        print(f"  {step.number:>3}  {step.strategy:<6} {step.verdict or step.stage:<9} "
              f"${step.cost_usd:<5.2f} {failed} failing  {step.summary[:60]}")  # fmt: skip
    for child in children:
        print(f"  {child['goal']}: {child['stop'] or child['state']}, ${child['spent_usd']:.2f}")
        for step in steps[child["id"]]:
            failed = len(step.sensors.get("failed", {}))
            print(f"    {step.number:>3}  {step.strategy:<6} {step.verdict or step.stage:<9} "
                  f"${step.cost_usd:<5.2f} {failed} failing  {step.summary[:60]}")  # fmt: skip
    for row in decisions:
        print(f"  asked at {row['iteration']}: {row['question']} -> {row['answer'] or '(stopped)'}")
    print(json.dumps(json.loads(build["budget"])))
    return 0
