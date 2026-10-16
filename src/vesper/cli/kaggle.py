"""``vesper kaggle`` — the Kaggle runs vesper started, and whether their ends are said
(2026-10-16, feature 1 of the engineer features).

    vesper kaggle                    the runs vesper started, newest first (no network)
    vesper kaggle runs               the same
    vesper kaggle alerts [on|off] [--voice on|off]
                                     whether a run's end is said (a notification, and aloud)

Starting a run, its status and the GPU quota are asked in words ("train finetune.ipynb on kaggle
with a T4", "how's my training run doing?", "how much GPU time is left on kaggle"); the sign-in
is two vault entries: ``vesper secrets set kaggle_username`` and ``vesper secrets set
kaggle_key`` (an API token from kaggle.com > Settings > API, or the key in kaggle.json).
"""

import argparse
import time
from datetime import datetime
from typing import Any

from vesper.cli.console import tolerant_stdout


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "kaggle", help="the Kaggle runs vesper started, and whether their ends are said",
        description="List the Kaggle runs vesper started, or switch whether their ends are said. "
        "Start a run in words: \"train finetune.ipynb on kaggle with a T4\".",
    )  # fmt: skip
    sub = parser.add_subparsers(dest="kaggle_command", metavar="<action>")
    runs = sub.add_parser("runs", help="the runs vesper started, newest first (no network)")
    runs.set_defaults(handler=_runs)
    alerts = sub.add_parser("alerts", help="whether a run's end is said")
    alerts.add_argument("switch", nargs="?", choices=("on", "off"), help="turn them on or off")
    alerts.add_argument("--voice", choices=("on", "off"), help="say them aloud, or only show")
    alerts.set_defaults(handler=_alerts)
    parser.set_defaults(handler=_runs)


def _runs(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.capabilities.tools.kaggle import duration_said
    from vesper.memory import kaggleruns

    store = kaggleruns.open_if_any(key=kaggleruns.store_key())
    if store is None:
        print('vesper has started no Kaggle run. Say "train <notebook>.ipynb on kaggle" to start '
              "one.")  # fmt: skip
        return 0
    now = time.time()
    with store:
        runs = list(reversed(store.all()))
    if not runs:
        print("vesper has started no Kaggle run.")
        return 0
    for run in runs:
        when = datetime.fromtimestamp(run.started_at).strftime("%a %d %b %H:%M")
        state = run.status or "started"
        took = duration_said(run.elapsed(now))
        print(f"{run.id:>3}  {run.title}  [{state}, {run.accelerator}]  started {when}, {took}")
        print(f"     {run.url}")
        if run.failure:
            print(f"     Kaggle says: {run.failure}")
    return 0


def _alerts(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core.alarms import read_kaggle_alerts, write_kaggle_alerts

    settings = read_kaggle_alerts()
    if args.switch is not None or args.voice is not None:
        if args.switch is not None:
            settings["enabled"] = args.switch == "on"
        if args.voice is not None:
            settings["voice"] = args.voice == "on"
        write_kaggle_alerts(settings)
    if not settings["enabled"]:
        print("A Kaggle run's end is not said (vesper kaggle alerts on to turn it back on).")
        return 0
    how = ("said aloud and shown as a notification" if settings["voice"]
           else "shown as a notification")  # fmt: skip
    print(f"When a Kaggle run vesper started ends, or its loss goes NaN, it is {how}, while vesper "
          "ui, vesper tray or vesper voice is open. Only runs vesper started are watched; nothing "
          "is read from Kaggle while none is running.")  # fmt: skip
    return 0
