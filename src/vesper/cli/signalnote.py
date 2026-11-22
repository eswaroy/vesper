"""``vesper signal``: vesper in Signal's Note to Self (2026-11-22; core/signalchannel.py,
documents/openclaw-features.md). ``vesper channels``: every way into vesper and who it lets in.

    vesper signal            is it set up, linked, on; what it read and turned away this week
    vesper signal setup      what to install, and where (signal-cli and a Java runtime)
    vesper signal link       show the code to scan with Signal on your phone (typed only)
    vesper signal on         read your Note to Self while vesper core runs (typed only)
    vesper signal off        stop reading it (within a second)
    vesper signal unlink     forget the link here (remove "vesper" in Signal's Linked devices too)
    vesper channels          every channel, who it admits, its switch, who was turned away

Only your own Note to Self is read: a message from anyone else, a group, or one you sent to
someone else is never read or answered. A reply that holds anything private is not sent: it says
the answer is on the laptop.
"""

import argparse
import re
import subprocess  # signal-cli through the project's own Java, fixed arguments
import sys
import time
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_FAILED = 1
LINK_S = 300.0  # the code is scanned within five minutes
SETUP = """\
vesper reads Signal through signal-cli (github.com/AsamK/signal-cli, GPL-3.0), run by a Java
runtime, both in vesper's own tools folder; nothing is installed system-wide.

  1. A Java runtime, 21 or later: Eclipse Temurin's JRE for Windows x64, the .zip
     (adoptium.net/temurin/releases). Unzip it so that this file exists:
       {java}
  2. signal-cli: the latest release's signal-cli-<version>.tar.gz (not the -Linux-native one)
     from github.com/AsamK/signal-cli/releases; compare its SHA-256 with the release page
     (certutil -hashfile FILE SHA256). Unpack it so that this folder holds signal-cli-*.jar:
       {lib}
  3. vesper signal link    (a code to scan: Signal on your phone > Settings > Linked devices)
  4. vesper signal on      then vesper core start (or vesper core startup on)

vesper is then one of your linked devices, like Signal Desktop; Signal's Linked devices list
shows it, and removing it there ends it. Its account data stays in {data}.
"""


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "signal", help="vesper in Signal's Note to Self (off until you switch it on)",
        description="Write to your own Note to Self in Signal; vesper reads only that.",
    )  # fmt: skip
    sub = parser.add_subparsers(dest="signal_command")
    parser.set_defaults(handler=_status)
    for name, text, handler in (
        ("status", "is it set up, linked, on", _status),
        ("setup", "what to install, and where", _setup),
        ("link", "the code to scan with Signal on your phone", _link),
        ("on", "read your Note to Self while vesper core runs", _on),
        ("off", "stop reading it", _off),
        ("unlink", "forget the link here", _unlink),
    ):  # fmt: skip
        sub.add_parser(name, help=text).set_defaults(handler=handler)
    channels = subparsers.add_parser(
        "channels", help="every way into vesper, who it lets in, who was turned away",
    )  # fmt: skip
    channels.add_argument("--days", type=int, default=7, help="turned away in the last N days")
    channels.set_defaults(handler=_channels)


def masked(number: str) -> str:
    """+91•••••3210: enough to know which, never the whole number on a screen."""
    return f"{number[:3]}{'•' * max(0, len(number) - 7)}{number[-4:]}" if number else ""


def _status(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import channels, gateway, signalchannel

    found = signalchannel.settings()
    missing = signalchannel.installed()
    if missing:
        print(f"Signal is not set up: {missing}.")
        print("vesper signal setup says what to install and where.")
        return 0
    if not found.get("number"):
        print("Signal is installed but not linked: vesper signal link.")
        return 0
    on = found.get("on") is True
    print(f"Signal is linked to {masked(found['number'])} and {'on' if on else 'off'}.")
    if on and gateway.running() is None:
        print("It is read while vesper core runs, which is not running: vesper core start.")
    elif not on:
        print("vesper signal on reads your Note to Self while vesper core runs.")
    turned = channels.counts(7).get("signal", {})
    if turned:
        print("Turned away this week, never read: " + ", ".join(
            f"{n} {channels.REASONS[r]}" for r, n in sorted(turned.items())))  # fmt: skip
    return 0


def _setup(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import signalchannel
    from vesper.core.binaries import KNOWN_BINARIES
    from vesper.core.paths import tools_dir

    print(SETUP.format(java=KNOWN_BINARIES["java"](), lib=tools_dir() / "signal-cli" / "lib",
                       data=signalchannel.cli_dir()), end="")  # fmt: skip
    missing = signalchannel.installed()
    print(f"\nNow: {missing}." if missing else "\nNow: both are in place.")
    return 0


def _link(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import signalchannel

    if not sys.stdin.isatty():
        print("error: linking is done at a terminal, by you", file=sys.stderr)
        return EXIT_FAILED
    missing = signalchannel.installed()
    if missing:
        print(f"error: {missing}", file=sys.stderr)
        return EXIT_FAILED
    if signalchannel.settings().get("number"):
        print("vesper is already linked; vesper signal unlink first to link another account.")
        return EXIT_FAILED
    signalchannel.cli_dir().mkdir(parents=True, exist_ok=True)
    process = subprocess.Popen(  # noqa: S603 - the project's Java, fixed arguments
        signalchannel.command("link", "-n", "vesper"), stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=0x08000000,
    )  # fmt: skip
    number = link_from(process, show=_show_code)
    if not number:
        print("Not linked: the code was not scanned in five minutes, or Signal refused it.")
        return EXIT_FAILED
    signalchannel.save(number=number, on=False, linked=time.time())
    print(f"Linked to {masked(number)}. vesper signal on reads your Note to Self "
          "(nothing is read until then).")  # fmt: skip
    return 0


def link_from(process: Any, *, show: Any, wait_s: float = LINK_S) -> str:
    """Read signal-cli's ``link`` output: show the device-link address as a code, then the
    number it was linked to ("" when it was not). The address is shown once and never kept."""
    from vesper.core.signalchannel import checked_number

    deadline = time.monotonic() + wait_s
    number = ""
    assert process.stdout is not None  # noqa: S101 - piped above
    for raw in process.stdout:
        line = raw.decode("utf-8", "replace").strip() if isinstance(raw, bytes) else raw.strip()
        if line.startswith("sgnl://linkdevice") or line.startswith("tsdevice:"):
            show(line)
        found = re.search(r"Associated with:\s*(\+\d{7,15})", line)
        if found:
            try:
                number = checked_number(found.group(1))
            except ValueError:
                number = ""
        if time.monotonic() > deadline:
            break
    try:
        process.wait(5)
    except subprocess.TimeoutExpired:
        process.kill()
    return number


def _show_code(address: str) -> None:
    try:
        import segno
    except ImportError:
        print("The code needs segno in vesper's environment (the optional group `signal`):")
        print("  .venv\\Scripts\\python.exe -m pip install segno==1.6.6")
        print("then run vesper signal link again. (The link address itself is a secret: never "
              "paste it into a website to draw the code.)")  # fmt: skip
        return
    print("In Signal on your phone: Settings > Linked devices > Link new device, then scan:\n")
    segno.make(address, error="m").terminal(compact=True)
    print("\nWaiting for the scan (five minutes)...")


def _on(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import gateway, signalchannel

    if not sys.stdin.isatty():
        print("error: Signal is switched on at a terminal, by you", file=sys.stderr)
        return EXIT_FAILED
    found = signalchannel.settings()
    missing = signalchannel.installed()
    if missing or not found.get("number"):
        print(f"error: {missing or 'not linked: vesper signal link'}", file=sys.stderr)
        return EXIT_FAILED
    print(f"vesper will read the notes you write to yourself in Signal ({masked(found['number'])}),"
          " run each as a request while vesper core runs, and reply there. It never reads your "
          "chats with anyone else. A reply that holds anything private is not sent. What always "
          "asks (sending mail, posting) is never confirmed from Signal.")  # fmt: skip
    if input("Switch it on? [y/N] ").strip().lower() not in ("y", "yes"):
        print("Nothing changed.")
        return 0
    signalchannel.save(on=True, since=time.time())
    if gateway.running() is None:
        print("On. vesper core is not running: vesper core start.")
    else:
        print("On. vesper core reads it now, if it was linked when the core started; else "
              "restart it (vesper core stop, vesper core start).")  # fmt: skip
    return 0


def _off(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import signalchannel

    signalchannel.save(on=False)
    print("Off: vesper stops reading Signal within a second.")
    return 0


def _unlink(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import signalchannel

    signalchannel.save(on=False, number=None)
    print(
        'Unlinked here. Also remove "vesper" in Signal on your phone: Settings > Linked '
        f"devices. Its account data is still in {signalchannel.cli_dir()} until you delete it."
    )
    return 0


def _channels(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import channels

    for item in channels.described(max(1, args.days)):
        print(f"{item['label']}: {item['state']}")
        print(f"  lets in   {item['admits']}")
        print(f"  switch    {item['switch']}")
        if item["refused"]:
            print(f"  turned away in {args.days} days: {'; '.join(item['why'])}")
    print("Nobody is ever paired over a channel: pairing and linking are done on the laptop.")
    return 0
