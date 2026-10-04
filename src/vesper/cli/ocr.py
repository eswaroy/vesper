"""``vesper ocr`` — reading a window's image when its controls cannot be read (Phase 5).

    vesper ocr                  is it on, and which engine
    vesper ocr enable windows   turn it on, with Windows' own OCR (built in, offline)
    vesper ocr disable          turn it off

Off by default. When it is on and the application in front has no control vesper can name,
the screen route reads the window's image for its words and can tell you what it says. It never
clicks, types or presses anything from what it read: acting stays on named controls only.
"""

import argparse
from datetime import datetime
from typing import Any


def register(subparsers: Any) -> None:
    from vesper.core.ocr import ENGINES

    parser = subparsers.add_parser(
        "ocr",
        help="read a window's image when its controls cannot be read (off by default)",
        description="The screen route's OCR fallback: reads, never acts.",
    )
    sub = parser.add_subparsers(dest="ocr_command", metavar="<action>")
    parser.set_defaults(handler=_status)
    enable = sub.add_parser("enable", help="turn the fallback on with an engine")
    enable.add_argument("engine", choices=ENGINES)
    enable.set_defaults(handler=_enable)
    disable = sub.add_parser("disable", help="turn the fallback off")
    disable.set_defaults(handler=_disable)


def _status(args: argparse.Namespace) -> int:
    from vesper.core import ocr

    settings = ocr.status()
    if not settings:
        print("OCR is off. `vesper ocr enable windows` turns on the screen fallback.")
        return 0
    when = settings.get("enabled_at")
    since = ""
    if isinstance(when, int | float):
        since = f" since {datetime.fromtimestamp(when):%Y-%m-%d}"
    print(f"OCR is on ({settings['engine']}){since}: used only when a window has no named "
          "control, and it never acts.")  # fmt: skip
    return 0


def _enable(args: argparse.Namespace) -> int:
    from vesper.core import ocr

    ocr.enable(args.engine)
    print(f"OCR is on ({args.engine}). When the window in front has no control vesper can name, "
          "its image is read for its words, to describe it; nothing is clicked or typed from "
          "them.")  # fmt: skip
    return 0


def _disable(args: argparse.Namespace) -> int:
    from vesper.core import ocr

    print("OCR is off." if ocr.disable() else "OCR was already off.")
    return 0
