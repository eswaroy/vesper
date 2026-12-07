"""``vesper mode``: work, personal, and which front door is in which (2026-11-22; core/modes.py,
documents/openclaw-features.md).

    vesper mode                         the current mode, every mode, and the bindings
    vesper mode use work|personal|off   make one current (also said: "switch to work mode")
    vesper mode bind signal personal    a front door always in a mode (off: unbind it)
    vesper mode hold work gmail.*       hold a capability or a family back in a mode
    vesper mode allow work social.*     offer it again
    vesper mode memory personal global  active | global | project:NAME
    vesper mode add study               a mode of your own (holds nothing until you say)

A mode is focus, not a lock: what it offers still meets the confirmation gate as before.
"""

import argparse
import sys
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_FAILED = 1


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "mode", help="work and personal modes: what vesper offers, which memory it uses",
    )  # fmt: skip
    sub = parser.add_subparsers(dest="mode_command")
    parser.set_defaults(handler=_show)
    use = sub.add_parser("use", help="make a mode current, or off")
    use.add_argument("name")
    use.set_defaults(handler=_use)
    bind = sub.add_parser("bind", help="a front door always in a mode (off: unbind)")
    bind.add_argument("entry_point", help="cli, shell, voice, hotkey, ui, ui_voice, ui_remote, "
                      "ui_remote_voice, signal, telegram, telegram_voice")  # fmt: skip
    bind.add_argument("name")
    bind.set_defaults(handler=_bind)
    for name, text in (("hold", "hold capabilities back in a mode"),
                       ("allow", "offer them again")):  # fmt: skip
        one = sub.add_parser(name, help=text)
        one.add_argument("name")
        one.add_argument("patterns", nargs="+", help="a capability id or a family: gh.*")
        one.set_defaults(handler=_change, change=name)
    memory = sub.add_parser("memory", help="which facts a mode uses")
    memory.add_argument("name")
    memory.add_argument("scope", help="active | global | project:NAME")
    memory.set_defaults(handler=_memory)
    add = sub.add_parser("add", help="a mode of your own")
    add.add_argument("name")
    add.set_defaults(handler=_add)


def _show(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import modes

    now = modes.current()
    print(f"Current mode: {now or 'none (every capability offered)'}")
    for mode in modes.modes().values():
        held = ", ".join(mode.without) or "nothing"
        print(f"  {mode.name:10} holds back {held}; memory {mode.memory}")
    bound = modes.bindings()
    for entry, name in sorted(bound.items()):
        print(f"  {entry} is always in {name} mode")
    print("A mode is focus, not a lock: what it offers still asks first as before.")
    return 0


def _fail(error: Exception) -> int:
    print(f"error: {error}", file=sys.stderr)
    return EXIT_FAILED


def _use(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import modes

    try:
        modes.use(None if args.name == "off" else args.name)
    except modes.ModeError as error:
        return _fail(error)
    print("No mode now." if args.name == "off" else f"In {args.name} mode now.")
    return 0


def _bind(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import modes

    try:
        modes.bind(args.entry_point, None if args.name == "off" else args.name)
    except modes.ModeError as error:
        return _fail(error)
    print(f"{args.entry_point} follows the current mode again." if args.name == "off"
          else f"{args.entry_point} is always in {args.name} mode.")  # fmt: skip
    return 0


def _change(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import modes

    try:
        if args.name not in modes.modes():
            raise modes.ModeError(f"there is no {args.name} mode (vesper mode add {args.name})")
        found = modes.change(args.name, **{args.change: tuple(args.patterns)})
    except modes.ModeError as error:
        return _fail(error)
    print(f"{found.name} mode holds back {', '.join(found.without) or 'nothing'}.")
    return 0


def _memory(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import modes

    try:
        if args.name not in modes.modes():
            raise modes.ModeError(f"there is no {args.name} mode")
        found = modes.change(args.name, memory=args.scope)
    except modes.ModeError as error:
        return _fail(error)
    print(f"{found.name} mode uses memory: {found.memory}.")
    return 0


def _add(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import modes

    try:
        if modes.checked_name(args.name) in modes.modes():
            raise modes.ModeError(f"{args.name} mode is there already")
        found = modes.change(args.name)
    except modes.ModeError as error:
        return _fail(error)
    print(f"Added {found.name} mode, holding nothing back: vesper mode hold {found.name} ...")
    return 0
