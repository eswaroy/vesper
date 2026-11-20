"""``vesper autonomy`` — earned autonomy (S4; the owner's Z1).

    vesper autonomy                 shapes vesper offers, with their evidence, and the promoted ones
    vesper autonomy show KEY        one shape: its record and a replay of the last 30 days
    vesper autonomy promote KEY     stop asking for that shape (typed at a terminal, never else)
    vesper autonomy demote KEY      ask again (one undo or decline also does this by itself)

KEY is the shape's short id as listed. Vesper never promotes anything itself.
"""

import argparse
import sys
from typing import Any

from vesper.cli.console import tolerant_stdout


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "autonomy", help="what has earned the right to run without asking (S4); you promote",
        description="Reversible local actions you approve and keep can earn the right to run "
        "without asking. Vesper shows the evidence; you promote by typing; one undo or decline "
        "demotes at once.",
    )  # fmt: skip
    parser.set_defaults(handler=_list)
    actions = parser.add_subparsers(dest="action")
    for name, says, handler in (("show", "a shape's record and its 30-day replay", _show),
                                ("promote", "stop asking for a shape (typed only)", _promote),
                                ("demote", "ask again for a shape", _demote)):  # fmt: skip
        sub = actions.add_parser(name, help=says)
        sub.add_argument("key", help="the shape's short id, as listed")
        sub.set_defaults(handler=handler)


def _open() -> tuple[Any, Any]:
    from vesper.capabilities.registry import Registry
    from vesper.cli.trace import open_read_only
    from vesper.memory.traces import default_db_path

    return open_read_only(default_db_path()), Registry.load()


def _store() -> Any:
    from vesper.safety import autonomy

    return autonomy.AutonomyStore(key=autonomy.store_key())


def _line(evidence: Any) -> str:
    return (f"  {evidence.shape.key[:8]}  {evidence.shape.describe()}\n"
            f"            {evidence.kept} kept since the last decline or undo, "
            f"{evidence.declined} declined and {evidence.undone} undone ever; record "
            f"{evidence.lower_bound:.2f}; at most {evidence.max_changes} change(s) at once"
            )  # fmt: skip


def _list(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.safety import autonomy

    conn, registry = _open()
    try:
        offered = autonomy.proposals(conn, registry)
    finally:
        conn.close()
    with _store() as store:
        promoted = store.promotions()
    live = [p for p in promoted if p.demoted_at is None]
    if live:
        print("Runs without asking (promoted by you):")
        for p in live:
            print(f"  {p.shape.key[:8]}  {p.shape.describe()}; at most {p.cap} change(s)")
    held = {p.shape.key for p in live}
    fresh = [e for e in offered if e.shape.key not in held]
    if fresh:
        print("Vesper offers (your record earns these; `vesper autonomy show KEY` first):")
        for evidence in fresh:
            print(_line(evidence))
    if not live and not fresh:
        print(f"Nothing has earned it yet: a shape needs {autonomy.MIN_KEPT} kept approvals in a "
              f"row, typed, none declined or undone in {autonomy.QUIET_DAYS} days.")  # fmt: skip
    for p in promoted:
        if p.demoted_at is not None:
            print(f"  demoted {p.shape.key[:8]}: {p.demoted_why}")
    return 0


def _find(key: str) -> tuple[Any, Any, Any]:
    from vesper.safety import autonomy

    conn, registry = _open()
    try:
        found = [e for e in autonomy.ledger(conn) if e.shape.key.startswith(key.lower())]
        replay = autonomy.replay(conn, found[0]) if len(found) == 1 else None
    finally:
        conn.close()
    return (found[0] if len(found) == 1 else None), replay, registry


def _show(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.safety import autonomy

    evidence, replay, registry = _find(args.key)
    if evidence is None:
        print(f"No one shape starts with {args.key}.")
        return 2
    print(_line(evidence))
    spec = registry.get(evidence.shape.capability) if evidence.shape.capability in registry \
        else None  # fmt: skip
    why = autonomy.never_eligible(spec) or evidence.offer()
    print(f"  {'Not offered: ' + why if why else 'Offered.'}")
    print(f"  Had it been promoted these {autonomy.QUIET_DAYS} days: {replay.would_run} would have "
          f"run without asking ({replay.declined_among} of them declined, "
          f"{replay.undone_among} undone); {replay.asked_anyway} would still have asked."
          )  # fmt: skip
    for case in replay.cases[-10:]:
        print(f"    {case.trace[:8]}  {case.changes} change(s)")
    return 0


def _promote(args: argparse.Namespace) -> int:
    tolerant_stdout()
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("Promoting is typed at a terminal by you, and nowhere else.")
        return 2
    from vesper.safety import autonomy

    evidence, replay, registry = _find(args.key)
    if evidence is None:
        print(f"No one shape starts with {args.key}.")
        return 2
    print(_line(evidence))
    print(f"  Replay of {autonomy.QUIET_DAYS} days: {replay.would_run} would have run unasked.")
    typed = input(f"Type {evidence.shape.capability} to stop asking for exactly this shape: ")
    if typed.strip() != evidence.shape.capability:
        print("Nothing changed.")
        return 1
    spec = registry.get(evidence.shape.capability)
    try:
        with _store() as store:
            store.promote(evidence, spec)
    except autonomy.NotEarned as error:
        print(f"Not promoted: {error}.")
        return 2
    print("Promoted. It asks again by itself after one undo or decline; "
          f"`vesper autonomy demote {evidence.shape.key[:8]}` does it now.")  # fmt: skip
    return 0


def _demote(args: argparse.Namespace) -> int:
    tolerant_stdout()
    with _store() as store:
        found = [p for p in store.promotions()
                 if p.shape.key.startswith(args.key.lower()) and p.demoted_at is None]  # fmt: skip
        if len(found) != 1:
            print(f"No one promoted shape starts with {args.key}.")
            return 2
        store.demote(found[0].id, "demoted by the owner")
    print("It asks again from now on.")
    return 0
