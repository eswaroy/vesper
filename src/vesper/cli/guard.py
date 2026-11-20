"""``vesper guard``: vesper around another agent's MCP server (S5).

vesper guard --name NAME -- PROGRAM [ARGS...]   serve PROGRAM's tools to an agent, guarded
vesper guard policy NAME                        the policy of each tool of NAME
vesper guard policy NAME TOOL allow|ask|refuse  set one (typed here only)
vesper guard status                             every server's policy, and any interrupted call

Point the agent at the guard instead of the server, for example:
  claude mcp add files -- <python> -m vesper.cli.main guard --name files -- <server program>

A seatbelt for the tools routed through it, not a sandbox: an agent with its own shell can go
around it.
"""

import argparse
import sys
from pathlib import Path


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "guard", help="put vesper's gate, record and undo around another agent's MCP server (S5)"
    )
    parser.add_argument("--name", help="the server's name in the policy (default: the program's)")
    said = "-- PROGRAM [ARGS...], or: policy NAME [TOOL POLICY], or: status"
    parser.add_argument("rest", nargs=argparse.REMAINDER, help=said)
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    rest = list(args.rest)
    if rest and rest[0] == "--":
        rest = rest[1:]
    if not rest or rest[0] == "status":
        return _status()
    if rest[0] == "policy":
        return _policy(rest[1:])
    return _serve(args.name or Path(rest[0]).stem, rest[0], rest[1:])


def _status() -> int:
    from vesper.safety import guard

    every = guard.every_policy()
    if not every:
        print("No guarded server has a policy yet: every tool of every server is asked about.")
    for name, policy in every.items():
        print(f"{name}: tools not listed are {policy['default']}")
        for tool, chosen in sorted(policy["tools"].items()):
            print(f"  {tool}: {chosen}")
    left = guard.orphaned_copies()
    if left:
        print(f"{len(left)} copy(ies) from calls that never finished, the files as they were "
              "before:")  # fmt: skip
        for path in left:
            print(f"  {path}")
    return 0


def _policy(words: list[str]) -> int:
    from vesper.safety import guard

    if len(words) == 1:
        found = guard.policy_for(words[0])
        print(f"{words[0]}: tools not listed are {found['default']}")
        for tool, chosen in sorted(found["tools"].items()):
            print(f"  {tool}: {chosen}")
        return 0
    if len(words) != 3:
        print("usage: vesper guard policy NAME [TOOL allow|ask|refuse]", file=sys.stderr)
        return 2
    try:
        guard.set_policy(*words)
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(f"{words[0]}: {words[1]} is now {words[2]}.")
    return 0


def _serve(name: str, program: str, arguments: list[str]) -> int:
    """stdout carries the protocol and nothing else: every other print goes to stderr."""
    from vesper.core import mcp
    from vesper.memory.attention import store_key
    from vesper.memory.traces import TraceWriter, default_db_path
    from vesper.safety import guard
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate
    from vesper.safety.undo import UndoJournal

    channel = sys.stdout.buffer
    sys.stdout = sys.stderr
    if not Path(program).is_absolute():
        print("error: give the server's program as a full path; vesper never looks it up",
              file=sys.stderr)  # fmt: skip
        return 2
    client = mcp.StdioClient(program, arguments, cwd=Path.cwd())  # relative paths read from here
    redactor = Redactor()
    with TraceWriter(default_db_path(), key=store_key(), redactor=redactor) as writer, \
            UndoJournal() as journal:  # fmt: skip
        guarded = guard.Guard(name, client, journal=journal, writer=writer,
                              gate=EgressGate(redactor))  # fmt: skip
        try:
            mcp.serve(guarded.handle, sys.stdin.buffer, channel)
        finally:
            guarded.close()
    return 0
