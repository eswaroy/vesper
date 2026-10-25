"""``vesper browser`` — the bridge between vesper and your browser (2026-10-24, stage 2 of the
task runner; ``core/browserbridge.py`` and ``api/browserhost.py``; documents/task-runner.md).

    vesper browser setup     the bridge's key (in the vault), the host's launcher and manifest
                             (data/browser/), and the registry values Chrome, Edge, Comet, Brave
                             and Chromium read; then how to load the extension, once per browser
    vesper browser status    what is set up, and which browsers are connected now
    vesper browser remove    take all of it away (the extension itself is removed in the browser)

The extension reads a page, or acts on it, only when vesper asks, and vesper asks only for a
request you made: every action on a page is shown at the gate first. Nothing is sent anywhere.
"""

import argparse
import json
from collections.abc import Callable
from typing import Any

from vesper.cli.console import tolerant_stdout


def _default_vault() -> Any:
    from vesper.cli import secrets as secrets_cli

    return secrets_cli.vault_factory()


# Tests replace this with an in-memory vault; conftest refuses the real one.
vault_factory: Callable[[], Any] = _default_vault


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "browser", help="the bridge that lets vesper read and act on your browser's page",
        description="Set up, check or take away the bridge between vesper and your browser "
        "(Chrome, Edge, Comet, Brave). vesper reads or acts on a page only for a request you "
        "made, and shows every action at the gate first.",
    )  # fmt: skip
    sub = parser.add_subparsers(dest="browser_command", metavar="<action>")
    sub.add_parser("setup", help="the key, the host's files and the registry values"
                   ).set_defaults(handler=_setup)  # fmt: skip
    status = sub.add_parser("status", help="what is set up and which browsers are connected")
    status.add_argument("--json", action="store_true", help="print as JSON")
    status.set_defaults(handler=_status)
    sub.add_parser("remove", help="take the bridge away").set_defaults(handler=_remove)
    parser.set_defaults(handler=_status, json=False)


def _setup(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import browserbridge

    found = browserbridge.setup(vault_factory())
    print("The bridge is set up: its key is in the vault, the host's files are in data/browser/,")
    print(f"and {', '.join(found['registered'])} know where to find it.")
    print()
    if found["connected"]:
        print(f"Connected now: {', '.join(found['connected'])}.")
        return 0
    print("One step is yours, once in each browser you use (Chrome allows nothing else for an")
    print("extension that is not from its store):")
    print("  1. open chrome://extensions (in Edge: edge://extensions)")
    print("  2. switch Developer mode on")
    print('  3. click "Load unpacked" and choose this folder:')
    print(f"       {browserbridge.EXTENSION_DIR}")
    print(f"  4. the extension's id should read {browserbridge.EXTENSION_ID}")
    print("Then `vesper browser status` shows the browser as connected.")
    return 0


def _status(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import browserbridge

    found = browserbridge.status(vault_factory())
    if args.json:
        print(json.dumps(found, indent=1))
        return 0
    yes = {True: "yes", False: "no"}
    print("The browser bridge")
    print(f"  key in the vault     {yes[found['key']]}")
    print(f"  host's files         {yes[found['files']]}")
    print(f"  registered for       {', '.join(found['registered']) or 'no browser'}")
    connected = ", ".join(found["connected"])
    print(f"  connected now        {connected or 'no browser is connected'}")
    print(f"  extension folder     {found['extension_folder']}")
    print(f"  extension id         {found['extension_id']}")
    if not (found["key"] and found["files"] and found["registered"]):
        print("\nRun `vesper browser setup` to set it up.")
    elif not found["connected"]:
        print("\nLoad the extension in your browser (`vesper browser setup` says how), and keep")
        print("the browser open: it starts the bridge itself.")
    return 0


def _remove(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import browserbridge

    browserbridge.remove(vault_factory())
    print("The bridge is taken away: the key, the host's files and the registry values.")
    print("Remove the extension in the browser too (chrome://extensions), if you loaded it.")
    return 0
