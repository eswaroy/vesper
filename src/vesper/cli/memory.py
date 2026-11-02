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
    keep = sub.add_parser("keep", help="keep an explicit statement with optional scope and expiry")
    keep.add_argument("text")
    keep.add_argument("--project", default="", help="an existing project name; otherwise global")
    keep.add_argument("--key", help="an explicit preference key, e.g. reports.format")
    keep.add_argument("--expires", help="YYYY-MM-DD (UTC) or a timestamp with timezone")
    keep.add_argument("--local-only", action="store_true")
    keep.set_defaults(handler=_write)
    correct = sub.add_parser(
        "correct", help="replace one version, preserving its scope and history"
    )
    correct.add_argument("number", type=int)
    correct.add_argument("text")
    correct.add_argument("--key", help="explicitly label this version's preference key")
    ends = correct.add_mutually_exclusive_group()
    ends.add_argument("--expires", help="a new explicit expiry")
    ends.add_argument("--no-expiry", action="store_true", help="explicitly clear the old expiry")
    correct.add_argument("--local-only", action="store_true")
    correct.add_argument("--yes", action="store_true")
    correct.set_defaults(handler=_write)
    for name in ("inspect", "history"):
        view = sub.add_parser(name, help="inspect a fact or its replacement history")
        view.add_argument("number", type=int)
        view.set_defaults(handler=_inspect)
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
    from vesper.memory.facts import default_path, open_if_any, store_key

    if not default_path().is_file():
        return None
    return open_if_any(key=store_key())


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
        scope = f"project #{fact.project_id}" if fact.project_id is not None else "global"
        private = " local-only" if fact.local_only else ""
        print(f"  {fact.id:>3}. {fact.text}  [{when}; {scope}{private}]{kept}")
    state = "on" if read_settings().enabled else "off"
    print(f"Conversation memory is {state}: `vesper memory context` says what it gives a model.")
    return 0


def _forget(args: argparse.Namespace) -> int:
    store = open_facts()
    if store is None:
        print("Nothing is remembered.")
        return 0
    with store:
        fact = store.get(args.number)
        if fact is None:
            print(f"vesper memory: there is no fact {args.number}", file=sys.stderr)
            return 1
        if not args.yes:
            try:
                answer = input(
                    f"Forget all versions of fact {fact.id}, its source request history "
                    "and those requests' stored results? This cannot be undone. [y/N] "
                )
            except (EOFError, KeyboardInterrupt):
                answer = ""
            if answer.strip().lower() not in {"y", "yes"}:
                print("Kept.")
                return 0
        from vesper.memory.facts import FactError
        from vesper.memory.maintenance import erase

        reports = []
        try:
            erase(store, fact.id, reports=reports)
        except FactError as error:
            print(f"Forgetting needs review: {error}")
            return 1
    print(f"Forgotten: fact {fact.id}, its versions and recorded request history.")
    return 0 if erasure_report(reports) else 1


def erasure_report(reports: list[Any]) -> bool:
    """Expose incomplete cleanup by saved-store names and public entry IDs, never words."""
    unreadable = sorted({name for r in reports for name, count in r.derived.items() if count < 0})
    entries = sorted({entry for r in reports for entry in r.derived_slice_entries})
    for name in unreadable:
        print(f"Review needed: saved results in {name} could not be cleared.")
    if entries:
        print("Review needed: committed paraphrase entries remain: " + ", ".join(entries))
    return not unreadable and not entries


def _write(args: argparse.Namespace) -> int:
    from vesper.memory import maintenance
    from vesper.memory.facts import UNCHANGED, FactError

    number = getattr(args, "number", None)
    if number is not None and not args.yes:
        try:
            answer = input(f"Replace fact {number}, keeping its history? [y/N] ")
        except (EOFError, KeyboardInterrupt):
            answer = ""
        if answer.strip().lower() not in {"y", "yes"}:
            print("Kept.")
            return 0
    expires = None if getattr(args, "no_expiry", False) else args.expires or UNCHANGED
    try:
        result = maintenance.write(
            args.text,
            number=number,
            project=getattr(args, "project", ""),
            fact_key=args.key,
            expires=expires,
            local_only=args.local_only,
        )
    except FactError as error:
        print(f"Not kept: {error}")
        return 1
    print(
        f"Fact {result.get('fact_id') or result.get('already')}: kept. "
        "Inspect with vesper memory inspect N."
    )
    return 0


def _inspect(args: argparse.Namespace) -> int:
    import time

    store = open_facts()
    if store is None:
        print("Nothing is remembered.")
        return 1
    with store:
        rows = (
            store.history(args.number)
            if args.memory_command == "history"
            else [store.get(args.number)]
        )
        if not rows or rows[0] is None:
            print(f"There is no fact {args.number}.")
            return 1
        for fact in rows:
            state = (
                "superseded"
                if fact.superseded_by
                else "expired"
                if (fact.expires_at is not None and fact.expires_at <= time.time())
                else "current"
            )
            scope = "global" if fact.project_id is None else f"project #{fact.project_id}"
            ends = (
                datetime.fromtimestamp(fact.expires_at).astimezone().isoformat()
                if fact.expires_at
                else "none"
            )
            print(
                f"{fact.id}. {fact.text}\n  {state}; {scope}; key {fact.fact_key or 'none'}; "
                f"{fact.sensitivity}; local-only {fact.local_only}; expiry {ends}\n  "
                f"recorded {datetime.fromtimestamp(fact.created_at).astimezone().isoformat()}; "
                f"origin {fact.origin}; source {fact.source_trace_id or 'unknown'}; "
                f"replaces {fact.replaces or 'none'}"
            )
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
