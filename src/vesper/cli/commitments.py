"""``vesper commitments`` — your commitments, their repeats and candidates (W07,
documents/commitments.md).

    vesper commitments                 the open ones, each with its number, due day and detail
    vesper commitments --all           closed ones too
    vesper commitments done N          mark commitment N done (its reminder closes with it)
    vesper commitments cancel N        cancel commitment N (what waits on it is said)
    vesper commitments reopen N        open commitment N again
    vesper commitments candidates      the promises found in mail, not yet commitments
    vesper commitments alerts [on|off] [--voice on|off]
                                       whether a commitment at risk is said (off until you say)

Commitments are kept when you ask ("the report is due friday, 2 hours", "add a commitment:
..."), and the same words work at the prompt and on the web page. "plan my week" proposes work
blocks in your real free time; "book the suggested blocks" asks before putting each one in your
Google Calendar. Closing a reminder never finishes a commitment.
"""

import argparse
import sys
from datetime import datetime
from typing import Any


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "commitments",
        help='your commitments ("the report is due friday"): list, done, cancel, reopen, alerts',
        description="The commitments kept when you asked, with their deadlines, prerequisites "
        "and repeats.",
    )
    parser.add_argument("--all", action="store_true", help="done and cancelled ones too")
    parser.set_defaults(handler=_list)
    sub = parser.add_subparsers(dest="commitments_command", metavar="<action>")
    for name, about in (
        ("done", "mark one done"),
        ("cancel", "cancel one"),
        ("reopen", "open one again"),
    ):
        action = sub.add_parser(name, help=about)
        action.add_argument("number", type=int)
        action.set_defaults(handler=_change, change=name)
    candidates = sub.add_parser("candidates", help="promises found in mail, not yet commitments")
    candidates.set_defaults(handler=_candidates)
    alerts = sub.add_parser("alerts", help="whether a commitment at risk is said (off by default)")
    alerts.add_argument("switch", nargs="?", choices=("on", "off"), help="turn risk notices on/off")
    alerts.add_argument("--voice", choices=("on", "off"), help="say them aloud, or only show")
    alerts.set_defaults(handler=_alerts)


def open_commitments() -> Any:
    from vesper.cli.store import store_key
    from vesper.memory.commitments import default_path, open_if_any

    path = default_path()
    if not path.is_file():
        return None
    return open_if_any(key=store_key(path))  # the file's own state: encrypted, or not


def _print(store: Any, commitment: Any, now: datetime) -> None:
    from vesper.capabilities.tools.commitments import item

    line = item(store, commitment, now)
    late = ", overdue" if line["overdue"] else ""
    due = f"  (due {line['due']}{late})" if line["due"] else ""
    state = f"  [{line['status']}]" if line["status"] != "open" else ""
    kept = "" if commitment.sensitivity == "NORMAL" else "  (personal: stays on this machine)"
    print(f"  {commitment.id:>3}. {commitment.text}{due}{state}{kept}")
    if line["detail"]:
        print(f"       {line['detail']}")


def _list(args: argparse.Namespace) -> int:
    store = open_commitments()
    if store is None:
        print('No commitments. Say "the report is due friday, 2 hours" to keep one.')
        return 0
    now = datetime.now()
    with store:
        shown = store.all(include_closed=args.all)
        if not shown:
            print('No commitments. Say "the report is due friday, 2 hours" to keep one.')
            return 0
        shown.sort(key=lambda c: (not c.is_open, c.due_at is None, c.due_at or 0.0, c.id))
        for commitment in shown:
            _print(store, commitment, now)
    return 0


def _change(args: argparse.Namespace) -> int:
    from vesper.capabilities.tools.commitments import _closed_said
    from vesper.memory.commitments import CommitmentError

    store = open_commitments()
    if store is None:
        print("There are no commitments.")
        return 0
    with store:
        try:
            if args.change == "reopen":
                changed = store.reopen(args.number)
                print(f"Commitment {changed.id} is open again: {changed.text}")
                return 0
            evidence = {"kind": "owner_said", "request": "vesper commitments"}
            closer = store.complete if args.change == "done" else store.cancel
            changed, after = closer(args.number, evidence=evidence)
        except CommitmentError as error:
            print(f"vesper commitments: {error}", file=sys.stderr)
            return 1
        print(_closed_said(store, changed, args.change, after))
    return 0


def _candidates(args: argparse.Namespace) -> int:
    store = open_commitments()
    found = store.candidates() if store is not None else []
    if store is not None:
        store.close()
    if not found:
        print(
            'No candidates. "turn the action items into commitment candidates" after "sort my '
            'email" keeps some.'
        )
        return 0
    for candidate in found:
        due = (
            f"  (due {datetime.fromtimestamp(candidate.due_at):%a %d %b})"
            if candidate.due_at
            else ""
        )
        print(f"  {candidate.id:>3}. {candidate.text}{due}  [from {candidate.source}]")
    print('Say "accept candidate N" or "reject candidate N". None is a commitment until accepted.')
    return 0


def _alerts(args: argparse.Namespace) -> int:
    from vesper.core.alarms import read_commitment_alerts, write_commitment_alerts

    settings = read_commitment_alerts()
    if args.switch is not None or args.voice is not None:
        if args.switch is not None:
            settings["enabled"] = args.switch == "on"
        if args.voice is not None:
            settings["voice"] = args.voice == "on"
        write_commitment_alerts(settings)
    if not settings["enabled"]:
        print("Commitments at risk are not said (vesper commitments alerts on turns it on).")
        return 0
    how = "said aloud and shown" if settings["voice"] else "shown as a notification"
    print(
        f"A commitment at risk is {how} once (a prerequisite past due, too little working "
        "time left, still waiting near its deadline, overdue), read on this machine only, "
        "while vesper ui, vesper tray or vesper voice is open. A personal one says only its "
        "number. A running vesper picks up a change when it next starts."
    )
    return 0
