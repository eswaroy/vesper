"""``vesper learn``: the owner's learning, to inspect, correct and delete (W16, the roadmap's
"inspection, correction, retention and deletion of learning history"). Practising and answering
are requests ("quiz me on python", "answer: 3/4"); this is the record of them.

- ``vesper learn``: the goals, each with its track, level, time and how many answers it holds.
- ``vesper learn progress [N]`` and ``history [N]``: as the requests say them.
- ``vesper learn correct ATTEMPT right|partly|wrong [--why ...]``: the owner's verdict, kept
  beside the checker's.
- ``vesper learn delete N``: a goal and its whole history, asked first; ``vesper forget`` of a
  request removes what that request made. Learning history is kept until one of these: it is
  the owner's record, never pruned by itself.
"""

import argparse
import sys
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_FAILED = 1
_VERDICT = {"right": "correct", "correct": "correct", "partly": "partial", "partial": "partial",
            "wrong": "incorrect", "incorrect": "incorrect"}  # fmt: skip


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "learn", help="your learning goals, answers and progress",
        description="What you are learning and what you have shown. Practise by asking: "
        "\"quiz me on python\", then \"answer: ...\".",
    )  # fmt: skip
    sub = parser.add_subparsers(dest="learn_command", metavar="<action>")
    for name, helped, handler in (("progress", "skill by skill, with what it rests on",
                                   _progress),
                                  ("history", "your answers and how each was marked",
                                   _history)):  # fmt: skip
        command = sub.add_parser(name, help=helped)
        command.add_argument("goal", nargs="?", type=int, help="a goal's number")
        command.set_defaults(handler=handler)
    correct = sub.add_parser("correct", help="your own verdict on one answer")
    correct.add_argument("attempt", type=int)
    correct.add_argument("verdict", choices=sorted(_VERDICT))
    correct.add_argument("--why", default="", help="why, kept with it")
    correct.set_defaults(handler=_correct)
    delete = sub.add_parser("delete", help="a goal and its whole history (asked first)")
    delete.add_argument("goal", type=int)
    delete.add_argument("--yes", action="store_true", help="do not ask")
    delete.set_defaults(handler=_delete)
    parser.set_defaults(handler=_goals)


def _open() -> Any:
    from vesper.memory import learning

    return learning.LearningStore(key=learning.store_key())


def _exists() -> bool:
    from vesper.memory import learning

    return learning.default_path().is_file()


def _goals(args: argparse.Namespace) -> int:
    tolerant_stdout()
    if not _exists():
        print('No learning goal yet: say "I want to learn ..." to start.')
        return 0
    with _open() as store:
        goals = store.goals()
        counts = {g.id: len(store.attempts(g.id)) for g in goals}
        materials = {g.id: len(store.materials(g.id)) for g in goals}
    if not goals:
        print('No learning goal yet: say "I want to learn ..." to start.')
        return 0
    for goal in goals:
        extra = f", {materials[goal.id]} materials" if materials[goal.id] else ""
        print(f"  {goal.id:>3}  {goal.topic} ({goal.track}, {goal.level}, {goal.minutes_week} "
              f"min a week): {counts[goal.id]} answers{extra}")  # fmt: skip
    return 0


def _topic(store: Any, number: int | None) -> str:
    if number is None:
        return ""
    goal = store.goal(number)
    if goal is None:
        raise LookupError(f"there is no learning goal {number}")
    return goal.topic


def _progress(args: argparse.Namespace) -> int:
    from vesper.capabilities.errors import PreconditionError
    from vesper.capabilities.tools import learning as tools

    tolerant_stdout()
    try:
        with _open() as store:
            topic = _topic(store, args.goal)
        print(tools.progress(topic=topic)["said"])
    except (LookupError, PreconditionError) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    return 0


def _history(args: argparse.Namespace) -> int:
    from vesper.capabilities.errors import PreconditionError
    from vesper.capabilities.tools import learning as tools

    tolerant_stdout()
    try:
        with _open() as store:
            topic = _topic(store, args.goal)
        found = tools.history(topic=topic)
    except (LookupError, PreconditionError) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    print(found["said"])
    for line in found["attempts"]:
        print(f"  {line}")
    return 0


def _correct(args: argparse.Namespace) -> int:
    from vesper.capabilities.errors import PreconditionError
    from vesper.capabilities.tools import learning as tools

    tolerant_stdout()
    try:
        print(tools.correct(attempt=args.attempt, verdict=_VERDICT[args.verdict],
                            why=args.why)["said"])  # fmt: skip
    except PreconditionError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    return 0


def _delete(args: argparse.Namespace, *, ask: Any = input) -> int:
    from vesper.memory.learning import LearningError

    tolerant_stdout()
    with _open() as store:
        goal = store.goal(args.goal)
        if goal is None:
            print(f"error: there is no learning goal {args.goal}", file=sys.stderr)
            return EXIT_FAILED
        answers = len(store.attempts(goal.id))
        if not args.yes:
            if not sys.stdin or not sys.stdin.isatty():
                print("error: deleting asks first: run it at a terminal, or add --yes",
                      file=sys.stderr)  # fmt: skip
                return EXIT_FAILED
            reply = ask(f"Delete {goal.topic} and its {answers} answers? This cannot be undone. "
                        "[y/N] ")  # fmt: skip
            if reply.strip().lower() not in ("y", "yes"):
                print("Nothing deleted.")
                return 0
        try:
            counts = store.delete_goal(goal.id)
        except LearningError as error:
            print(f"error: {error}", file=sys.stderr)
            return EXIT_FAILED
    note = " Its repeating commitment stays: stop it as any commitment." if goal.series_id else ""
    print(f"Deleted {goal.topic}: {counts['items']} questions, {counts['attempts']} answers, "
          f"{counts['materials']} materials.{note}")  # fmt: skip
    return 0
