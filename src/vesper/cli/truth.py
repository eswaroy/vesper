"""``vesper truth``: earlier answers whose cited passages have changed (S8).

vesper truth              what no longer holds, newest first
vesper truth show N       one of them: what you asked, where it stood, what that place says now
vesper truth window DAYS  how far back answers are watched (30 days unless you change it)

Notices are a source of the attention policy, off until you type
``vesper triggers enable attention.truth``.
"""

import argparse
import time


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "truth", help="earlier answers whose cited passages have changed since (S8)"
    )
    actions = parser.add_subparsers(dest="truth_action")
    parser.set_defaults(handler=_list)
    show = actions.add_parser("show", help="one of them in full")
    show.add_argument("number", type=int)
    show.set_defaults(handler=_show)
    window = actions.add_parser("window", help="how many days back answers are watched")
    window.add_argument("days", type=int, nargs="?")
    window.set_defaults(handler=_window)


def _findings() -> list:
    from vesper.core import truth

    return truth.check_now()


def _list(args: argparse.Namespace) -> int:
    from vesper.core import truth

    found = _findings()
    days = truth.window_days()
    if not found:
        print(f"Every answer from the last {days} days still matches what it drew on.")
        return 0
    print(f"{len(found)} earlier answer{'s' if len(found) != 1 else ''} may no longer hold "
          f"(the last {days} days):")  # fmt: skip
    for number, finding in enumerate(found, 1):
        print(f"  {number:>3}  {truth.said(finding)}")
    print("See one: vesper truth show N")
    return 0


def _show(args: argparse.Namespace) -> int:
    from vesper.core import truth

    found = _findings()
    if not 1 <= args.number <= len(found):
        print(f"There is no {args.number} in the list now: `vesper truth` lists them.")
        return 2
    finding = found[args.number - 1]
    print(truth.said(finding))
    print(f"You asked ({time.strftime('%d %b %Y %H:%M', time.localtime(finding.ts))}): "
          f"{finding.question}")  # fmt: skip
    if finding.now_text:
        print(f"That place now reads:\n  {finding.now_text}")
    elif finding.state == "changed":
        print("Nothing is under that heading now.")
    print(f"The answer as given: vesper trace {finding.trace_id}")
    return 0


def _window(args: argparse.Namespace) -> int:
    from vesper.core import truth

    if args.days is None:
        print(f"Answers from the last {truth.window_days()} days are watched.")
        return 0
    try:
        truth.set_window_days(args.days)
    except ValueError as error:
        print(f"error: {error}")
        return 2
    print(f"Answers from the last {args.days} days are watched now.")
    return 0
