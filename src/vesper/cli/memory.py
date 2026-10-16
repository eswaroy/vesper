"""``vesper memory`` — what you asked vesper to remember (Phase 5, Revision 5), and the
conversation memory (2026-10-16).

    vesper memory               every fact kept, numbered
    vesper memory forget N      remove fact N (asks first, unless --yes)
    vesper memory context       what a model is given of the conversation, and how to change it
    vesper memory context on|off [--turns N] [--sessions N] [--earlier hosted|local|off]

Facts are kept only when you say "remember that ..." (``vesper "remember that I prefer short
answers"``), and used in later answers a model gives when they are relevant.

The conversation memory keeps no store of its own: when a model answers, it is given the last
turns of this conversation and related exchanges from your last few conversations, read from the
trace store (``memory/conversation_memory.py``). Only words that already went to Gemini or Groq
go to them again; "start a new conversation" begins afresh; ``vesper forget`` removes a turn.
"""

import argparse
import sys
from datetime import datetime
from typing import Any


def register(subparsers: Any) -> None:
    from vesper.memory import conversation_memory as memory

    parser = subparsers.add_parser(
        "memory",
        help='what you asked vesper to remember ("remember that ..."), forgetting it, and '
        "the conversation memory",
        description='The facts and preferences kept on an explicit "remember that ...", and '
        "what a model is given of the conversation so far.",
    )
    sub = parser.add_subparsers(dest="memory_command", metavar="<action>")
    parser.set_defaults(handler=_list)
    forget = sub.add_parser("forget", help="remove one fact")
    forget.add_argument("number", type=int)
    forget.add_argument("--yes", action="store_true", help="do not ask first")
    forget.set_defaults(handler=_forget)
    context = sub.add_parser(
        "context",
        help="the conversation memory: show it, or turn it on or off and size it",
        description="When a model answers, it is given the last turns of this conversation and "
        "related exchanges from earlier ones. Shown with no options; changed with them.",
    )
    context.add_argument("state", nargs="?", choices=("on", "off"), help="turn it on or off")
    context.add_argument("--turns", type=int, metavar="N",
                         help=f"earlier turns of this conversation given (0-{memory.MAX_TURNS}, "
                         f"default {memory.DEFAULT_TURNS})")  # fmt: skip
    sessions = (
        f"earlier conversations searched for related exchanges "
        f"(0-{memory.MAX_SESSIONS}, default {memory.DEFAULT_SESSIONS})"
    )
    context.add_argument("--sessions", type=int, metavar="N", help=sessions)
    context.add_argument("--earlier", choices=memory.EARLIER_CHOICES,
                         help="earlier conversations for every model (hosted), only for the "
                         "model on this machine (local), or not at all (off)")  # fmt: skip
    context.set_defaults(handler=_context)


def open_facts() -> Any:
    from vesper.cli.store import store_key
    from vesper.memory.facts import default_path, open_if_any
    from vesper.memory.traces import default_db_path

    if not default_path().is_file():
        return None
    return open_if_any(key=store_key(default_db_path()))


def _list(args: argparse.Namespace) -> int:
    from vesper.memory.conversation_memory import read_settings

    store = open_facts()
    facts = store.all() if store is not None else []
    if store is not None:
        store.close()
    if not facts:
        print('No facts are kept. Say "remember that ..." to keep a fact or a preference.')
    for fact in facts:
        when = datetime.fromtimestamp(fact.created_at).strftime("%Y-%m-%d")
        kept = "" if fact.sensitivity == "NORMAL" else "  (personal: never sent off this machine)"
        print(f"  {fact.id:>3}. {fact.text}  [{when}]{kept}")
    state = "on" if read_settings().enabled else "off"
    print(f"Conversation memory is {state}: `vesper memory context` says what it gives a model.")
    return 0


def _forget(args: argparse.Namespace) -> int:
    store = open_facts()
    if store is None:
        print("Nothing is remembered.")
        return 0
    with store:
        fact = next((f for f in store.all() if f.id == args.number), None)
        if fact is None:
            print(f"vesper memory: there is no fact {args.number}", file=sys.stderr)
            return 1
        if not args.yes:
            answer = input(f"Forget {fact.text!r}? [y/N] ")
            if answer.strip().lower() not in {"y", "yes"}:
                print("Kept.")
                return 0
        store.remove([fact.id])
    print(f"Forgotten: {fact.text}")
    return 0


def _context(args: argparse.Namespace) -> int:
    """Show the conversation memory's settings, or change them (data/memory/conversation.json).
    Changes nothing else and prints no turn's words."""
    from dataclasses import replace

    from vesper.memory import conversation_memory as memory

    settings = memory.read_settings()
    changes: dict[str, Any] = {}
    if args.state is not None:
        changes["enabled"] = args.state == "on"
    if args.turns is not None:
        if not 0 <= args.turns <= memory.MAX_TURNS:
            print(f"vesper memory context: --turns is 0 to {memory.MAX_TURNS}", file=sys.stderr)
            return 2
        changes["turns"] = args.turns
    if args.sessions is not None:
        if not 0 <= args.sessions <= memory.MAX_SESSIONS:
            print(f"vesper memory context: --sessions is 0 to {memory.MAX_SESSIONS}",
                  file=sys.stderr)  # fmt: skip
            return 2
        changes["sessions"] = args.sessions
    if args.earlier is not None:
        changes["earlier"] = args.earlier
    if changes:
        settings = replace(settings, **changes)
        memory.write_settings(settings)
        print("Saved.")
    print(describe(settings))
    return 0


def describe(settings: Any) -> str:
    """The settings in words, as ``vesper memory context`` prints them."""
    if not settings.enabled:
        return ("Conversation memory is off: a model is given only your current words "
                "(`vesper memory context on` turns it back on).")  # fmt: skip
    earlier = {
        "hosted": f"related exchanges from your last {settings.sessions} conversations, for "
        "every model (only words that already went to Gemini or Groq go to them again)",
        "local": f"related exchanges from your last {settings.sessions} conversations, only "
        "when the model on this machine answers",
        "off": "nothing from earlier conversations",
    }[settings.earlier if settings.sessions else "off"]
    return "\n".join([
        "Conversation memory is on. When a model answers, it is given:",
        f"  - the last {settings.turns} turns of this conversation (the page, the terminal, "
        "voice and the hotkey window are each their own; 30 quiet minutes start a new one)",
        f"  - {earlier}",
        'Say "start a new conversation" to begin afresh. Change it with '
        "`vesper memory context on|off --turns N --sessions N --earlier hosted|local|off`.",
    ])  # fmt: skip
