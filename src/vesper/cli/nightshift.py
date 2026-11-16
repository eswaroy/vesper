"""``vesper nightshift`` — safe work while the laptop is plugged in and idle (S10).

    vesper nightshift                  on or off, the conditions now, what ran (with receipts)
    vesper nightshift on | off         the owner's switch (off until typed)
    vesper nightshift budget MINUTES   at most this much work a night (default 60)
    vesper nightshift idle MINUTES     start only after this long without input (default 10)

Only the tasks in ``jobs/nightshift.TASKS`` run: they read, or write only vesper's own stores,
send nothing and never ask. Each run is a trace row: ``vesper trace ID --receipt``.
"""

import argparse
import time
from typing import Any

from vesper.cli.console import tolerant_stdout


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "nightshift", help="safe work while plugged in and idle (S10); off until you switch it on",
        description="Checks and indexing that read, or write only vesper's own stores, run while "
        "the laptop is on AC power and idle, and stop the moment you touch it.",
    )  # fmt: skip
    parser.set_defaults(handler=_status)
    actions = parser.add_subparsers(dest="action")
    actions.add_parser("on", help="switch it on").set_defaults(handler=_switch, on=True)
    actions.add_parser("off", help="switch it off").set_defaults(handler=_switch, on=False)
    for name, says in (("budget", "minutes of work a night"),
                       ("idle", "minutes without input before it starts")):  # fmt: skip
        sub = actions.add_parser(name, help=says)
        sub.add_argument("minutes", type=int)
        sub.set_defaults(handler=_minutes, setting=f"{name}_minutes")


def _status(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.jobs import nightshift

    settings = nightshift.read_settings()
    if not settings["enabled"]:
        print("The night shift is off. `vesper nightshift on` switches it on.")
    else:
        moment = nightshift.read_moment()
        reason = nightshift.why_not(moment, settings, nightshift.spent_tonight())
        idle = "unknown" if moment.idle_s is None else f"{moment.idle_s / 60:.0f} min"
        print(f"The night shift is on: after {settings['idle_minutes']} idle minutes on AC power, "
              f"up to {settings['budget_minutes']} minutes a night.")  # fmt: skip
        print(f"Now: {'could run' if reason is None else reason} (idle {idle}; "
              f"{nightshift.spent_tonight() / 60:.0f} min spent tonight).")  # fmt: skip
    print("Tasks:")
    for task in nightshift.TASKS:
        print(f"  {task.name:<18} {task.says}")
    recent = nightshift.runs(since=time.time() - 7 * 86_400)
    if recent:
        print("Ran in the last 7 days (each a receipt: vesper trace ID --receipt):")
        for run in recent[-20:]:
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(run["at"]))
            trace = (run.get("trace") or "")[:8]
            print(f"  {when}  {run['task']:<18} {run['outcome']:<9} {run['seconds']:>6.1f} s  "
                  f"{trace}")  # fmt: skip
    return 0


def _switch(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.jobs import nightshift

    nightshift.write_settings(enabled=args.on)
    print("The night shift is on: it starts only on AC power, idle, and gives way at once."
          if args.on else "The night shift is off.")  # fmt: skip
    return 0


def _minutes(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.jobs import nightshift

    try:
        nightshift.write_settings(**{args.setting: args.minutes})
    except ValueError as error:
        print(error)
        return 2
    print(f"{args.setting.replace('_', ' ')}: {args.minutes}")
    return 0
