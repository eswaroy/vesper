"""``vesper remote`` — the page from the owner's phone, over their own tailnet (2026-10-18,
feature 12 of the engineer features; ``api/remote.py`` holds the rules).

    vesper remote                           whether it is on, for which tailnet name and login
    vesper remote on [--host NAME.ts.net] [--login LOGIN]
                                            switch it on (typed at a terminal only); without the
                                            two, they are read from this laptop's Tailscale and
                                            shown before anything is kept
    vesper remote off                       switch it off: every phone is refused at its next call
    vesper remote voice [on|off]            push-to-talk from the paired phone (decision 13 of
                                            documents/ui-frontend-decision.md): on is typed at a
                                            terminal, asked first, and only while remote access
                                            is on; switching that off or on again turns it off
    vesper remote app [setup|build] [--host NAME] [--from FOLDER]
                                            the Android app (E6, documents/android-wrapper.md):
                                            setup fetches the pinned kit, build makes the app
                                            for the tailnet name; nothing: what is in place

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
    voice = sub.add_parser(
        "voice", help="push-to-talk from the paired phone (off until you say)",
        description="Let the paired phone's page use its microphone, push-to-talk only: the "
        "sound goes to this laptop over your tailnet, is heard here and never kept.",
    )  # fmt: skip
    voice.add_argument(
        "state", nargs="?", choices=("on", "off"),
        help="on (typed at a terminal, asked first) or off; nothing: whether it is on",
    )  # fmt: skip
    voice.set_defaults(handler=_voice)
    stay = sub.add_parser(
        "stay", help="stay reachable with the lid closed, while plugged in (off until you say)",
        description="Closed laptops sleep, and a sleeping laptop runs nothing. This changes what "
        "the lid does while plugged in (on battery it stays as it is), keeps the system awake "
        "while plugged in, and puts it to sleep if it runs hot. Nothing: what is ready.",
    )  # fmt: skip
    stay.add_argument(
        "state",
        nargs="?",
        choices=("on", "off"),
        help="on (typed at a terminal, asked first) or off; nothing: a check",
    )
    stay.set_defaults(handler=_stay)
    startup = sub.add_parser(
        "startup", help="start vesper when you sign in, with nothing on screen (off until you say)",
    )  # fmt: skip
    startup.add_argument(
        "state",
        nargs="?",
        choices=("on", "off"),
        help="on (typed at a terminal, asked first) or off; nothing: which",
    )
    startup.set_defaults(handler=_startup)
    devices = sub.add_parser("devices", help="the phones paired with this laptop")
    devices.set_defaults(handler=_devices)
    revoke = sub.add_parser("revoke", help="a lost phone: refused from its next call")
    revoke.add_argument("device", help="its id, from vesper remote devices")
    revoke.set_defaults(handler=_revoke)
    app = sub.add_parser(
        "app", help="vesper's Android app: a capture tile and the assistant gesture (E6)",
        description="A thin Android app around the page you already use from your phone: a "
        "quick settings tile and the phone's assistant gesture open the capture box. It holds no "
        "permission and no logic. setup fetches the pinned build kit (about 330 MB, once), build "
        "makes the app for your tailnet name, and the phone's page offers it to install.",
    )  # fmt: skip
    _app_arguments(app)
    app.set_defaults(handler=_app)
    parser.set_defaults(handler=_status)


def _app_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "step",
        nargs="?",
        choices=("setup", "build", "status"),
        default="status",
        help="setup: fetch the kit; build: make the app; nothing: status",
    )
    parser.add_argument(
        "--host", default="", help="the laptop's tailnet name (default: the one remote access uses)"
    )
    parser.add_argument("--from", dest="archives", default="",
                        help="a folder already holding the kit's archives (setup)")  # fmt: skip


def main_app(argv: list[str]) -> int:
    """``vesper remote app ...`` from a list of words (the tests' way in)."""
    parser = argparse.ArgumentParser(prog="vesper remote app")
    _app_arguments(parser)
    return _app(parser.parse_args(argv))


def _app(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from pathlib import Path

    from vesper.api import remote
    from vesper.core import androidapp

    if args.step == "setup":
        missing = [a for a in androidapp.ARCHIVES if not androidapp.installed(a)]
        if not missing:
            print("The Android build kit is in place (tools/android).")
            return 0
        size = sum(a.size for a in missing) / 1e6
        print(f"Fetching {', '.join(a.name for a in missing)} ({size:,.0f} MB), each checked "
              "against its pin, into tools/android ...")  # fmt: skip
        started = time.perf_counter()
        try:
            done = androidapp.setup(archives_from=Path(args.archives) if args.archives else None)
        except (androidapp.AppError, OSError) as error:
            print(f"error: {error}")
            return EXIT_FAILED
        _trace("remote.app_setup", "vesper remote app setup", started)
        print(f"Set up: {', '.join(done) or 'nothing new'}. Next: vesper remote app build")
        return 0
    if args.step == "build":
        host = args.host or str(remote.described().get("host") or "")
        if not host:
            print("No tailnet name is known yet: give it with --host NAME.TAILNET.ts.net, or "
                  "switch remote access on first (vesper remote on).")  # fmt: skip
            return EXIT_FAILED
        started = time.perf_counter()
        try:
            built = androidapp.build(host)
        except androidapp.AppError as error:
            print(f"error: {error}")
            return EXIT_FAILED
        _trace("remote.app_build", "vesper remote app build", started)
        print(_built_line(built))
        print(
            "On the phone: open vesper's page, Settings, Install the Android app; then allow "
            "installing from your browser when Android asks (that step is yours)."
        )
        return 0
    problems = androidapp.problems()
    print("The build kit is " + ("in place." if not problems
                                 else "not set up: vesper remote app setup"))  # fmt: skip
    built = androidapp.current()
    if built is None:
        print("The app is not built yet: vesper remote app build")
    else:
        print(_built_line(built))
    return 0


def _built_line(built: Any) -> str:
    return (f"The app for {built.host}: version {built.version_code}, {built.size / 1e3:,.0f} KB, "
            f"SHA-256 {built.sha256[:16]}..., built {_when(built.built_at)}.")  # fmt: skip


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
    print("Push-to-talk from the phone is " + ("on (vesper remote voice off to stop it)."
          if state["voice"] else "off (vesper remote voice on to allow it)."))  # fmt: skip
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


def _voice(args: argparse.Namespace) -> int:
    """Push-to-talk from the paired phone (decision 13): on only at a terminal, asked first."""
    tolerant_stdout()
    from vesper.api import remote

    if args.state is None:
        if remote.current() is None:
            print("Push-to-talk from the phone is off: remote access is off (vesper remote on).")
        elif remote.voice_on():
            print("Push-to-talk from the phone is on: vesper remote voice off stops it.")
        else:
            print("Push-to-talk from the phone is off: vesper remote voice on allows it.")
        return 0
    if args.state == "off":
        started = time.perf_counter()
        remote.turn_voice(False)
        _trace("remote.voice_off", "vesper remote voice off", started)
        print("Push-to-talk from the phone is off: a press is refused from its next call.")
        return 0
    if not sys.stdin.isatty():
        print("error: the phone's microphone is allowed at a terminal, by you", file=sys.stderr)
        return EXIT_FAILED
    if remote.current() is None:
        print("error: remote access is off: switch it on first (vesper remote on)",
              file=sys.stderr)  # fmt: skip
        return EXIT_FAILED
    print(
        "The paired phone's page would show a microphone button. While you hold it (or "
        "between two taps, 30 seconds at most), its sound goes to this laptop over your "
        "tailnet, is heard by the same speech-to-text as vesper voice, and is never kept."
    )
    print(
        "Every spoken request is shown on the phone with the words heard and asked before "
        "it runs; what always asks (sending mail, posting, ...) never runs from speech."
    )
    if input("Allow push-to-talk from the phone? [y/N] ").strip().lower() not in {"y", "yes"}:
        print("Nothing changed.")
        return 0
    started = time.perf_counter()
    remote.turn_voice(True)
    _trace("remote.voice_on", "vesper remote voice on", started)
    print("Push-to-talk from the phone is on. It turns off when remote access is switched off "
          "or on again; vesper remote voice off stops it now.")  # fmt: skip
    return 0


def _stay(args: argparse.Namespace) -> int:
    """``vesper remote stay [on|off]`` (W13): a closed laptop that stays up, while plugged in."""
    from vesper.cli.ui import DEFAULT_PORT
    from vesper.core import reachable

    started = time.perf_counter()
    if args.state is None:
        print("Stay-reachable is " + ("on." if reachable.is_on() else "off."))
        for what, fine, fix in reachable.check(port=DEFAULT_PORT):
            print(f"  {'ok ' if fine else 'NO '} {what}" + ("" if fine else f": {fix}"))
        return 0
    if args.state == "off":
        try:
            restored = reachable.turn_off()
        except (OSError, reachable.ReachableError) as error:
            print(f"error: {error}", file=sys.stderr)
            return EXIT_FAILED
        if restored is None:
            print("Stay-reachable was already off.")
            return 0
        print(f"Stay-reachable is off: closing the lid while plugged in will "
              f"{reachable.LID_ACTIONS[restored]} again.")  # fmt: skip
        _trace("remote.stay", "stop staying reachable", started)
        return 0
    if not sys.stdin.isatty():
        print("error: this changes a Windows setting, so it is typed at a terminal, by you",
              file=sys.stderr)  # fmt: skip
        return EXIT_FAILED
    lid = reachable.read_lid()
    if lid is None:
        print("error: Windows did not say what closing the lid does here", file=sys.stderr)
        return EXIT_FAILED
    print(
        f"This changes one Windows setting. While plugged in, closing the lid goes from "
        f"'{lid.said(lid.plugged_in)}' to 'do nothing'. On battery it stays "
        f"'{lid.said(lid.on_battery)}'. While vesper ui runs and the laptop is plugged in, it "
        "stays awake; if it runs hot, vesper puts it to sleep. Do not leave it plugged in and "
        "running inside a closed bag. `vesper remote stay off` puts the setting back."
    )
    if input("Go ahead? [y/N] ").strip().lower() not in ("y", "yes"):
        print("Nothing changed.")
        return 0
    try:
        reachable.turn_on()
    except (OSError, reachable.ReachableError) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    print("Stay-reachable is on. Close the lid while plugged in and check the page from your "
          "phone: that test is the one that counts.")  # fmt: skip
    _trace("remote.stay", "stay reachable with the lid closed", started)
    return 0


def _startup(args: argparse.Namespace) -> int:
    """``vesper remote startup [on|off]`` (W13, the owner's yes): vesper ui at sign-in."""
    from vesper.capabilities.actions import signin

    started = time.perf_counter()
    if args.state is None:
        held = signin.registered()
        print(
            "vesper starts when you sign in."
            if held
            else "vesper does not start by itself: vesper remote startup on changes that."
        )
        return 0
    if args.state == "off":
        print("vesper will not start by itself." if signin.unregister() else
              "It was already off.")  # fmt: skip
        _trace("remote.startup", "stop starting vesper at sign-in", started)
        return 0
    if not sys.stdin.isatty():
        print("error: starting at sign-in is typed at a terminal, by you", file=sys.stderr)
        return EXIT_FAILED
    print("This adds one entry to your own Windows sign-in list (per user, no admin): vesper ui "
          "with nothing on screen, answering this machine, and your phone only while remote "
          "access is on. `vesper remote startup off` removes it.")  # fmt: skip
    if input("Go ahead? [y/N] ").strip().lower() not in ("y", "yes"):
        print("Nothing changed.")
        return 0
    try:
        signin.register()
    except OSError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    print("vesper starts when you sign in, from your next sign-in on.")
    _trace("remote.startup", "start vesper at sign-in", started)
    return 0


def _devices(args: argparse.Namespace) -> int:
    from vesper.api.remote import Pairing

    phones = Pairing().listing()
    if not phones:
        print("No phone is paired with this laptop.")
        return 0
    for phone in phones:
        print(f"  {phone['id']}  paired {_when(phone['paired'])}, last used {_when(phone['used'])}"
              f"{', fingerprint set' if phone['fingerprint'] else ''}")  # fmt: skip
    print("A lost phone: vesper remote revoke ID. Remove it from your tailnet as well.")
    return 0


def _revoke(args: argparse.Namespace) -> int:
    from vesper.api.remote import Pairing
    from vesper.core import webpush

    started = time.perf_counter()
    if not Pairing().revoke(args.device):
        print(f"error: no phone {args.device}: vesper remote devices lists them", file=sys.stderr)
        return EXIT_FAILED
    webpush.unsubscribe(args.device)
    from vesper.core import nodes

    nodes.forget_device(args.device)  # its abilities (a place's arrive and leave) go with it
    print("That phone is refused from its next call, and is no longer told anything. Remove it "
          "from your tailnet too: Tailscale's admin page, Machines.")  # fmt: skip
    _trace("remote.revoke", "revoke a phone", started)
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
