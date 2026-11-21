"""``vesper browser`` — the bridge between vesper and your browser (2026-10-24, stage 2 of the
task runner; ``core/browserbridge.py`` and ``api/browserhost.py``; documents/task-runner.md).

    vesper browser setup     the bridge's key (in the vault), the host's launcher and manifest
                             (data/browser/), and the registry values Chrome, Edge, Comet, Brave
                             and Chromium read; then how to load the extension, once per browser
    vesper browser status    what is set up, and which browsers are connected now
    vesper browser remove    take all of it away (the extension itself is removed in the browser)
    vesper browser shield on|off
                             the shield: warns on a sign-in page that only looks like a site
                             vesper knows, and holds a form about to send a card, Aadhaar, PAN,
                             key or planted canary to an unknown site (off until typed)
    vesper browser memory on|off|status
    vesper browser memory allow|disallow SITE
    vesper browser memory forget SITE|all
                             browsing memory: pages you read on sites you allow, kept on this
                             computer, encrypted, found again by asking (off until typed)

The extension reads a page, or acts on it, only when vesper asks, and vesper asks only for a
request you made: every action on a page is shown at the gate first. Nothing is sent anywhere.
"""

import argparse
import json
import sys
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
    shield = sub.add_parser(
        "shield", help="warn on look-alike sign-ins and risky forms (off until typed)"
    )
    shield.add_argument("state", nargs="?", choices=("on", "off"))
    shield.set_defaults(handler=_shield)
    memory = sub.add_parser(
        "memory", help="keep pages you read on sites you allow (off until typed)"
    )
    memory.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=("on", "off", "status", "allow", "disallow", "forget"),
    )
    memory.add_argument("site", nargs="?", help="a site, like github.com; for forget, or 'all'")
    memory.set_defaults(handler=_memory)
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


def _told(reached: list[str]) -> str:
    return (f"Told {', '.join(reached)} now." if reached
            else "Your browser is told when vesper ui next reaches it.")  # fmt: skip


def _shield(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import browserprefs

    if args.state is None:
        on = browserprefs.read()["shield"]
        other = "off" if on else "on"
        print(f"The shield is {'on' if on else 'off'}. `vesper browser shield {other}` changes it.")
        return 0
    browserprefs.switch("shield", args.state == "on")
    if args.state == "on":
        print("The shield is on. On a page asking for a password whose address only looks like a")
        print("site vesper knows, the browser shows a warning; a form about to send a card,")
        print("Aadhaar, PAN, key or one of your planted canaries to a site vesper does not know is")
        print("held until you say Send anyway or Cancel. Only the kind of value is checked:")
        print("nothing you type is kept or sent. Forms sent by a page's own code are not seen.")
    else:
        print("The shield is off: no page is watched.")
    print(_told(browserprefs.tell_browsers()))
    return 0


def _memory(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import browserprefs
    from vesper.memory import browsing

    action, site = args.action, (args.site or "").strip()
    if action == "status":
        settings = browserprefs.read()
        print(f"Browsing memory is {'on' if settings['memory'] else 'off'}; sites allowed: "
              f"{', '.join(settings['memory_sites']) or 'none'}.")  # fmt: skip
        store = browsing.open_if_any(key=browsing.store_key())
        if store is not None:
            with store:
                counts = store.counts()
            print(f"Kept: {counts['pages']} page(s), at most {browsing.KEEP_DAYS} days each.")
        return 0
    if action in ("on", "off"):
        browserprefs.switch("memory", action == "on")
        if action == "on":
            sites = browserprefs.read()["memory_sites"]
            print("Browsing memory is on. A page you read for 20 seconds, tab in front, on a site")
            print("you allowed is kept on this computer, encrypted, for 90 days, so you can ask")
            print('"the article about LoRA I read last week". Never a page with a password field,')
            print("never a private window, never a bank, payment, health, mail or sign-in site.")
            if not sites:
                print("No site is allowed yet: `vesper browser memory allow github.com`.")
        else:
            print("Browsing memory is off: nothing more is kept (what is kept stays until you")
            print("`vesper browser memory forget all`).")
        print(_told(browserprefs.tell_browsers()))
        return 0
    if not site:
        print(
            f"error: say which site: `vesper browser memory {action} github.com`", file=sys.stderr
        )
        return 1
    if action == "forget":
        store = browsing.open_if_any(key=browsing.store_key())
        if store is None:
            print("Nothing is kept.")
            return 0
        with store:
            gone = (
                store.forget_all()
                if site == "all"
                else store.forget_site(browserprefs.site_of(site))
            )
        print(f"Forgot {gone} page(s).")
        return 0
    try:
        said = browserprefs.allow(site) if action == "allow" else browserprefs.disallow(site)
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(said[0].upper() + said[1:] + ".")
    print(_told(browserprefs.tell_browsers()))
    return 0
