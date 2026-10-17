"""``vesper mcp`` — MCP in both directions (2026-10-17, feature 6 of the engineer features).

    vesper mcp serve                         vesper as an MCP server on stdio for the owner's other
                                             agents (its read-only tools; api/mcpserver.py)
    vesper mcp                               the servers registered and their tools (none started)
    vesper mcp add NAME PROGRAM [ARGS...]    register a server: PROGRAM written out in full; its
                                             tools are listed once and kept
    vesper mcp tools NAME [--refresh]        a server's tools (--refresh starts it to list again)
    vesper mcp remove NAME                   forget a server
    vesper mcp call NAME TOOL [--args JSON] [WORDS...]
                                             call one tool through the gate (it always asks)

To let Claude Code use vesper's tools, the owner runs (once):
    claude mcp add vesper -- "<vesper's .venv python>" -m vesper.cli.main mcp serve
"""

import argparse
import re
import sys
from typing import Any

from vesper.cli.console import tolerant_stdout

_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,40}")


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "mcp", help="MCP both ways: vesper's tools for other agents, and servers vesper can call",
        description="Serve vesper's read-only tools to another agent over MCP (stdio), or "
        "register, list and call the MCP servers vesper may use.",
    )  # fmt: skip
    sub = parser.add_subparsers(dest="mcp_command", metavar="<action>")
    serve = sub.add_parser("serve", help="vesper as an MCP server on stdio (for another agent)")
    serve.set_defaults(handler=_serve)
    add = sub.add_parser("add", help="register an MCP server: its program written out in full")
    add.add_argument("name", help="a short name: lower case, digits, - and _")
    add.add_argument("program", help="the server's program, written out in full")
    add.add_argument("args", nargs=argparse.REMAINDER, help="the program's own arguments")
    add.set_defaults(handler=_add)
    tools = sub.add_parser("tools", help="a registered server's tools")
    tools.add_argument("name")
    tools.add_argument("--refresh", action="store_true", help="start it and list them again")
    tools.set_defaults(handler=_tools)
    remove = sub.add_parser("remove", help="forget a registered server")
    remove.add_argument("name")
    remove.set_defaults(handler=_remove)
    call = sub.add_parser("call", help="call one tool of a registered server (always asks)")
    call.add_argument("name")
    call.add_argument("tool")
    call.add_argument("words", nargs="*", help="the words, for a tool that takes one text")
    call.add_argument("--args", dest="arguments", default="", help="the arguments as JSON")
    call.set_defaults(handler=_call)
    parser.set_defaults(handler=_list)


# ------------------------------------------------------------------ vesper as a server
def _serve(args: argparse.Namespace) -> int:
    """stdout carries the protocol and nothing else: every other print goes to stderr."""
    from vesper.api.mcpserver import Server
    from vesper.cli.session import SessionError, open_session
    from vesper.core import mcp

    channel = sys.stdout.buffer
    sys.stdout = sys.stderr
    try:
        with open_session("mcp") as session:
            mcp.serve(Server(session).handle, sys.stdin.buffer, channel)
    except SessionError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


# ------------------------------------------------------------------ the servers vesper calls
def _list(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import mcp

    found = mcp.servers()
    if not found:
        print("No MCP server is registered. Add one with: vesper mcp add NAME PROGRAM [ARGS...]")
        print("Other agents can use vesper's own tools: vesper mcp serve (see `vesper mcp -h`).")
        return 0
    for name, record in sorted(found.items()):
        tools = ", ".join(t.get("name", "?") for t in record.get("tools") or []) or "no tools"
        print(f"{name}: {record.get('command')}  [{tools}]")
    return 0


def _add(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from pathlib import Path

    from vesper.core import mcp

    if not _NAME.fullmatch(args.name):
        print("A server's name is lower case letters, digits, - and _ (at most 41).")
        return 2
    program = Path(args.program)
    if not program.is_absolute() or not program.is_file():
        print(f"{args.program} is not a program written out in full; vesper never looks one up "
              "on PATH.")  # fmt: skip
        return 2
    try:
        with mcp.StdioClient(str(program), args.args) as client:
            tools = client.tools()
    except mcp.McpError as error:
        print(f"Not added: {error}.")
        return 1
    mcp.add_server(args.name, str(program), list(args.args), tools)
    print(f"Added {args.name} with {len(tools)} tool(s):")
    _print_tools(mcp.servers()[args.name])
    return 0


def _tools(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import mcp

    record = mcp.servers().get(args.name)
    if record is None:
        print(f"No MCP server named {args.name} is registered.")
        return 1
    if args.refresh:
        try:
            with mcp.StdioClient(str(record.get("command")), record.get("args") or []) as client:
                tools = client.tools()
        except mcp.McpError as error:
            print(f"Not listed: {error}.")
            return 1
        mcp.add_server(args.name, str(record.get("command")), list(record.get("args") or []),
                       tools)  # fmt: skip
        record = mcp.servers()[args.name]
    _print_tools(record)
    return 0


def _print_tools(record: dict[str, Any]) -> None:
    for tool in record.get("tools") or []:
        properties = (tool.get("inputSchema") or {}).get("properties") or {}
        print(f"  {tool.get('name')}({', '.join(properties)}): {tool.get('description') or ''}")


def _remove(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import mcp

    if mcp.remove_server(args.name):
        print(f"Forgot the MCP server {args.name}.")
        return 0
    print(f"No MCP server named {args.name} is registered.")
    return 1


def _call(args: argparse.Namespace) -> int:
    """One call through the gate at this terminal, recorded as any request is."""
    tolerant_stdout()
    from vesper.cli.request import AskToConfirm, _report
    from vesper.cli.session import SessionError, open_session
    from vesper.core.orchestrator import Preset, run_request

    words = " ".join(args.words)
    params = {"server": args.name, "tool": args.tool, "text": words, "arguments": args.arguments}
    try:
        with open_session("cli") as session:
            spec = session.registry.by_id["mcp.call"]
            outcome = run_request(
                f"call {args.tool} on the {args.name} mcp server", registry=session.registry,
                embedder=session.embedder, executor=session.executor, writer=session.writer,
                store=session.store, gate=session.gate, journal=session.journal,
                confirm=AskToConfirm(), entry_point="cli", jobs=session.jobs,
                preset=Preset(spec, params, "vesper mcp call, typed by the person",
                              {"server": args.name, "tool": args.tool}),
            )  # fmt: skip
    except SessionError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return _report(outcome, argparse.Namespace(dry_run=False, out=None, yes=False, text=[]))
