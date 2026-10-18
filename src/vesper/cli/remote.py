"""``vesper remote`` — the page from the owner's phone, over their own tailnet (2026-10-18,
feature 12 of the engineer features; ``api/remote.py`` holds the rules).

    vesper remote                           whether it is on, for which tailnet name and login
    vesper remote on [--host NAME.ts.net] [--login LOGIN]
                                            switch it on (typed at a terminal only); without the
                                            two, they are read from this laptop's Tailscale and
                                            shown before anything is kept
    vesper remote off                       switch it off: every phone is refused at its next call

vesper still listens on 127.0.0.1 only. What reaches it from the phone comes through the owner's
own ``tailscale serve`` (their command: vesper never changes Tailscale's settings), and a phone
is paired with a short code shown on the laptop's page (``:phone``).
"""

import argparse
import json
import subprocess
import sys
import time
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_FAILED = 1
STATUS_TIMEOUT_S = 10.0


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "remote", help="the page from your phone, over your own tailnet (off until you say)",
        description="Reach vesper ui from your phone through your own Tailscale: switch it on or "
        "off, and see whether it is on. A phone is paired on the laptop's page (:phone).",
    )  # fmt: skip
    sub = parser.add_subparsers(dest="remote_command", metavar="<action>")
    on = sub.add_parser("on", help="switch it on (typed at a terminal)")
    on.add_argument("--host", default="", help="the laptop's tailnet name, NAME.TAILNET.ts.net")
    on.add_argument("--login", default="", help="your Tailscale login, such as you@gmail.com")
    on.set_defaults(handler=_on)
    off = sub.add_parser("off", help="switch it off: phones are refused at once")
    off.set_defaults(handler=_off)
    parser.set_defaults(handler=_status)


def _status(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.api import remote

    state = remote.described()
    if not state["on"]:
        print("Remote access is off: vesper ui answers this laptop only.")
        print("To reach it from your phone: vesper remote on (your own Tailscale on both).")
        return 0
    print(f"Remote access is on for {state['host']}, signed in as {state['login']} "
          f"(since {_when(state['since'])}).")  # fmt: skip
    _steps(str(state["host"]))
    return 0


def _on(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.api import remote

    if not sys.stdin.isatty():
        print("error: remote access is switched on at a terminal, by you", file=sys.stderr)
        return EXIT_FAILED
    host, login = args.host, args.login
    if not host or not login:
        found = tailscale_self()
        if found is None:
            print("error: Tailscale is not running on this laptop, so its tailnet name and your "
                  "login cannot be read: install it and sign in, or give --host and --login",
                  file=sys.stderr)  # fmt: skip
            return EXIT_FAILED
        host, login = host or found[0], login or found[1]
    try:
        host, login = remote.checked(host, login)
    except remote.SettingsError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    print(f"The page would answer https://{host}/ for devices signed in to your tailnet as "
          f"{login}, and for nobody else.")  # fmt: skip
    print(
        "A paired phone could ask anything the laptop's page can and say Go ahead to what "
        "asks first; what always asks (sending mail, posting, ...) waits for the laptop."
    )
    if input("Switch remote access on? [y/N] ").strip().lower() not in {"y", "yes"}:
        print("Nothing changed.")
        return 0
    started = time.perf_counter()
    remote.turn_on(host, login)
    _trace("remote.on", "vesper remote on", started)
    print("Remote access is on.")
    _steps(host)
    return 0


def _off(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.api import remote

    started = time.perf_counter()
    remote.turn_off()
    _trace("remote.off", "vesper remote off", started)
    print("Remote access is off: every phone is refused from its next call.")
    print("Tailscale still passes the name on until you run: tailscale serve --https=443 off")
    return 0


def _steps(host: str) -> None:
    from vesper.cli.ui import DEFAULT_PORT

    print("Then, once:")
    print(f"  1. On this laptop: tailscale serve --bg --https=443 http://127.0.0.1:{DEFAULT_PORT}")
    print("     (Tailscale may ask you to switch on HTTPS certificates for your tailnet.)")
    print(f"  2. Start vesper ui here (it must be on port {DEFAULT_PORT}), type :phone on its "
          "page and press Pair a phone.")  # fmt: skip
    print(f"  3. On your phone, with Tailscale on: open https://{host}/ and type the code shown.")


def tailscale_self() -> tuple[str, str] | None:
    """(this laptop's tailnet name, the signed-in login) from ``tailscale status --json``; None
    when Tailscale is not installed, not running or not signed in. It reads, changes nothing."""
    from vesper.core.binaries import BinaryUnavailableError, resolve_binary

    try:
        program = resolve_binary("tailscale")
    except BinaryUnavailableError:
        return None
    try:
        done = subprocess.run(  # noqa: S603 - a fixed program from KNOWN_BINARIES, fixed arguments
            [str(program), "status", "--json"], capture_output=True, timeout=STATUS_TIMEOUT_S,
            check=False,
        )  # fmt: skip
        status = json.loads(done.stdout.decode("utf-8", errors="replace") or "{}")
        me = status.get("Self") or {}
        name = str(me.get("DNSName") or "").rstrip(".")
        users = status.get("User") or {}
        login = str((users.get(str(me.get("UserID"))) or {}).get("LoginName") or "")
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError, TypeError):
        return None
    return (name, login) if name and login else None


def _when(ts: Any) -> str:
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(float(ts)))
    except (TypeError, ValueError):
        return "?"


def _trace(executed: str, text: str, started: float) -> None:
    """One content-free row (invariant 1): which switch, when; never the name, login or token."""
    from vesper.core.enums import Outcome, ResolutionPath, SideEffectLevel
    from vesper.memory.traces import TraceRecord, TraceWriter

    record = TraceRecord(
        entry_point="cli", raw_text=text, resolution_path=ResolutionPath.NONE, propensity=1.0,
        executed=executed, side_effect_level=SideEffectLevel.FILESYSTEM_WRITE,
        outcome=Outcome.EXECUTED, latency_ms_total=round((time.perf_counter() - started) * 1000),
        decision_detail={"route_reason": "the owner's command: remote access"},
    )  # fmt: skip
    try:
        from vesper.cli.store import store_key
        from vesper.memory.traces import default_db_path

        with TraceWriter(key=store_key(default_db_path())) as writer:
            writer.submit(record)
    except Exception as failure:  # noqa: BLE001 - the switch stands; say the trace did not
        print(f"(this was not traced: {type(failure).__name__})", file=sys.stderr)
