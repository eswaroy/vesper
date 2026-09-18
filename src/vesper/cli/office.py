"""``vesper office`` — the LibreOffice listener that ``doc.convert`` keeps running.

It starts on the first conversion that needs it and stays up, so later conversions
take ~0.5 s instead of ~4 s. It holds memory while idle; stop it when you want it back.
"""

import argparse
from typing import Any


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser("office", help="status of, or stop, the LibreOffice listener")
    actions = parser.add_subparsers(dest="office_action", metavar="<action>", required=True)
    actions.add_parser("status", help="is the listener running?").set_defaults(handler=_status)
    actions.add_parser("stop", help="stop the listener").set_defaults(handler=_stop)


def _status(args: argparse.Namespace) -> int:
    from vesper.core import services

    running = services.office_running()
    print("LibreOffice listener: running" if running else "LibreOffice listener: not running")
    return 0


def _stop(args: argparse.Namespace) -> int:
    from vesper.core import services

    if services.stop_office():
        print("LibreOffice listener stopped.")
    else:
        print("LibreOffice listener was not running.")
    return 0
