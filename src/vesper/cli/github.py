"""``vesper github`` — GitHub, read only: whether a token is stored, the CI runs being watched,
and whether their ends are said (2026-10-17, feature 4 of the engineer features).

    vesper github                         whether a token is stored (never its value), and the
                                          CI runs watched, newest first (no network)
    vesper github alerts [on|off] [--voice on|off]
                                          whether a watched run's end is said

CI, pull requests, release notes and the key scan are asked in words ("is CI passing on
pallets/flask", "tell me when CI finishes on pallets/flask", "what's waiting for my review",
"release notes for vllm-project/vllm", "scan D:\\code\\app for leaked keys"). A token is optional:
``vesper secrets set github_token`` (fine-grained, read-only: Actions, Contents, Pull requests).
"""

import argparse
from datetime import datetime
from typing import Any

from vesper.cli.console import tolerant_stdout


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "github", help="GitHub, read only: the token, CI runs watched, and their alerts",
        description="Say whether a GitHub token is stored and list the CI runs watched, or switch "
        "whether a watched run's end is said. Ask for CI, pull requests, release notes and key "
        "scans in words.",
    )  # fmt: skip
    sub = parser.add_subparsers(dest="github_command", metavar="<action>")
    alerts = sub.add_parser("alerts", help="whether a watched run's end is said")
    alerts.add_argument("switch", nargs="?", choices=("on", "off"), help="turn them on or off")
    alerts.add_argument("--voice", choices=("on", "off"), help="say them aloud, or only show")
    alerts.set_defaults(handler=_alerts)
    parser.set_defaults(handler=_status)


def _status(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.capabilities.tools.github import token_stored
    from vesper.memory import ciwatch

    if token_stored():
        print("A GitHub token is stored (github_token): 5,000 requests an hour, your private "
              "repositories, and your review requests.")  # fmt: skip
    else:
        print("No GitHub token: public repositories, 60 requests an hour. For more, store a "
              "fine-grained, read-only one: vesper secrets set github_token")  # fmt: skip
    store = ciwatch.open_if_any(key=ciwatch.store_key())
    watches = []
    if store is not None:
        with store:
            watches = list(reversed(store.all()))
    if not watches:
        print('No CI run is watched. Say "tell me when CI finishes on <owner/name>".')
        return 0
    for watch in watches[:20]:
        when = datetime.fromtimestamp(watch.started_at).strftime("%a %d %b %H:%M")
        state = "watching" if watch.active else (watch.conclusion or "ended")
        print(f"{watch.id:>3}  {watch.said()}  [{state}]  since {when}")
        if watch.url:
            print(f"     {watch.url}")
    return 0


def _alerts(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core.alarms import read_github_alerts, write_github_alerts

    settings = read_github_alerts()
    if args.switch is not None or args.voice is not None:
        if args.switch is not None:
            settings["enabled"] = args.switch == "on"
        if args.voice is not None:
            settings["voice"] = args.voice == "on"
        write_github_alerts(settings)
    state = "on" if settings["enabled"] else "off"
    voice = "aloud and shown" if settings["voice"] else "shown only"
    print(f"CI alerts are {state} ({voice}). They read GitHub only while a run you asked to "
          "watch is going.")  # fmt: skip
    return 0
