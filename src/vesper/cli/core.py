"""``vesper core``: the always-on process (2026-11-22; core/gateway.py, documents/vesper-core.md).

    vesper core              is it running, what it runs, which front doors are attached
    vesper core run          run it here, in this terminal (Ctrl+C stops it)
    vesper core start        start it in the background, nothing on screen
    vesper core stop         stop the one running
    vesper core startup on   start it when you sign in (typed only; off until you say)
    vesper core startup off

The core runs the alarms, the triggers, and (as they are built) the standing orders and channels,
once, whether or not the page, the tray or ``vesper voice`` is open. A front door opened while it
runs attaches to it instead of starting its own alarms.
"""

import argparse
import contextlib
import subprocess  # starts vesper's own interpreter, never a program from PATH
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_FAILED = 1
START_WAIT_S = 60.0  # the session (embedder, registry, stores) takes a few seconds to open


# What the core runs besides the alarms and the triggers: each ``(core) -> object with stop()``,
# or None when it is switched off. ``core`` gives the session's thread (``runner``), the relay
# and the notification hub (``hub``).
def _orders(core: Any) -> Any:
    from vesper.core.orders import start_service

    return start_service(core)


def _telegram(core: Any) -> Any:
    from vesper.core.telegramchannel import start_service

    return start_service(core)


def _signal(core: Any) -> Any:
    from vesper.core.signalchannel import start_service

    return start_service(core)


SERVICES: list[tuple[str, Callable[[Any], Any]]] = [
    ("standing orders", _orders),
    ("signal", _signal),
    ("telegram", _telegram),
]


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "core", help="the always-on vesper: alarms, triggers, standing orders, channels",
        description="vesper core runs the alarms and triggers once, whether or not a page, the "
        "tray or vesper voice is open; those attach to it while it runs.",
    )  # fmt: skip
    sub = parser.add_subparsers(dest="core_command")
    parser.set_defaults(handler=_status)
    sub.add_parser("status", help="is it running").set_defaults(handler=_status)
    sub.add_parser("run", help="run it in this terminal").set_defaults(handler=_run)
    sub.add_parser("start", help="start it in the background").set_defaults(handler=_start)
    sub.add_parser("stop", help="stop the one running").set_defaults(handler=_stop)
    startup = sub.add_parser("startup", help="start it when you sign in (off until you say)")
    startup.add_argument("state", nargs="?", choices=("on", "off"))
    startup.set_defaults(handler=_startup)


# ------------------------------------------------------------------ reading
def _status(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.capabilities.actions import signin
    from vesper.core import gateway

    info = gateway.running()
    at_signin = "starts when you sign in" if signin.core_registered() else (
        "does not start by itself (vesper core startup on)")  # fmt: skip
    if info is None:
        print(f"vesper core is not running; it {at_signin}.")
        print("`vesper core start` starts it in the background.")
        return 0
    try:
        state = gateway.ask(info, "/status")
    except OSError as error:
        print(f"vesper core is running (process {info.pid}) but did not answer: {error}")
        return EXIT_FAILED
    since = time.strftime("%Y-%m-%d %H:%M", time.localtime(info.started))
    relay = state.get("relay", {})
    print(f"vesper core is running since {since} (process {info.pid}); it {at_signin}.")
    print(f"  alarms       {_listed(state.get('alarms'))}")
    print(f"  triggers     {state.get('triggers') or 'held by another vesper, or none enabled'}")
    print(f"  services     {_listed(state.get('services'))}")
    print(f"  attached     {relay.get('clients', 0)} front door(s), "
          f"{relay.get('speak', 0)} that can speak, {relay.get('pages', 0)} page(s)")  # fmt: skip
    for problem in state.get("problems") or []:
        print(f"  ({problem})")
    return 0


def _listed(names: Any) -> str:
    return ", ".join(names) if names else "none"


# ------------------------------------------------------------------ running it
def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    stop = threading.Event()
    core = Core(stop)
    problem = core.start()
    if problem:
        print(f"error: {problem}", file=sys.stderr)
        return EXIT_FAILED
    print("vesper core is running: alarms, triggers and services, once for this machine. "
          "Ctrl+C stops it.")  # fmt: skip
    try:
        while not stop.wait(0.5):
            pass
    except KeyboardInterrupt:
        pass
    finally:
        core.stop()
    print("vesper core stopped.")
    return 0


class Core:
    """The core process's parts: the hold, the session thread, the server, what it runs."""

    def __init__(self, stop: threading.Event, *, open_session: Any = None) -> None:
        self.stop_event = stop
        self._open = open_session
        self.hold: Any = None
        self.server: Any = None
        self.runner: Any = None
        self.relay: Any = None
        self.alarms: list[Any] = []
        self.triggers: Any = None
        self.services: list[tuple[str, Any]] = []
        self.problems: list[str] = []
        self.hub: Any = None
        self.started = time.time()

    def start(self) -> str | None:
        """None when running; else why it could not start (nothing left running)."""
        from vesper.api.runner import SessionThread
        from vesper.core import gateway
        from vesper.core.alarms import say_once

        self.hold = gateway.take()
        if self.hold is None:
            return "vesper core is already running (vesper core status)"
        gateway.IN_CORE = True
        self.relay = gateway.Relay(fallback_say=say_once)
        self.runner = SessionThread(self._open or _open_core_session,
                                    on_ready=self._ready).start()  # fmt: skip
        self.runner.ready.wait(START_WAIT_S)
        if self.runner.error or self.runner.session is None:
            why = self.runner.error or "the session did not open in time"
            self.stop()
            return f"the core could not open its session: {why}"
        self.server = gateway.Server(self.relay, status=self.status,
                                     on_stop=self.stop_event.set).start()  # fmt: skip
        gateway.write_info(gateway.Info(_pid(), self.server.port, self.server.token,
                                        self.started))  # fmt: skip
        _trace(self.runner, "maintenance.core_start", {"alarms": len(self.alarms)})
        return None

    def _ready(self, session: Any) -> None:
        """On the session's thread: the alarms, the triggers, the services."""
        from vesper.core.alarms import start_alarms
        from vesper.core.attention import Attention

        self.alarms, problems = start_alarms(session.writer, say=self.relay.say,
                                             page=self.relay.page, name="core")  # fmt: skip
        self.problems.extend(problems)
        hub = next((item for item in self.alarms if isinstance(item, Attention)), None)
        self.hub = hub
        if hub is not None:
            with contextlib.suppress(Exception):  # W13: the paired phone, as the page adds it
                from vesper.core import webpush

                hub.add_channels(phone=webpush.wake_phones)
        try:
            from vesper.cli.triggers import start_triggers

            self.triggers = start_triggers(session)
        except Exception as error:  # noqa: BLE001 - said in status; the alarms still run
            self.problems.append(f"triggers could not start: {type(error).__name__}")
        for name, starter in SERVICES:
            try:
                running = starter(self)
            except Exception as error:  # noqa: BLE001 - one service failing never stops the core
                self.problems.append(f"{name} could not start: {type(error).__name__}: {error}")
                continue
            if running is not None:
                self.services.append((name, running))

    def status(self) -> dict[str, Any]:
        names = [type(item).__name__ for item in self.alarms]
        triggers = None
        if self.triggers is not None:
            held = getattr(self.triggers, "hold", None)
            triggers = "running" if held is not None else None
        return {"pid": _pid(), "started": self.started, "alarms": names,
                "triggers": triggers, "services": [n for n, _ in self.services],
                "service_state": _service_states(self.services),
                "problems": list(self.problems)}  # fmt: skip

    def stop(self) -> None:
        from vesper.core import gateway

        if self.runner is not None and self.runner.session is not None:
            _trace(self.runner, "maintenance.core_stop", {})
        for _, running in self.services:
            with contextlib.suppress(Exception):
                running.stop()
        self.services = []
        if self.triggers is not None:
            with contextlib.suppress(Exception):
                self.triggers.stop()
            self.triggers = None
        for item in self.alarms:
            with contextlib.suppress(Exception):
                item.stop()
        self.alarms = []
        if self.server is not None:
            self.server.stop()
            self.server = None
            gateway.clear_info()
        if self.runner is not None:
            with contextlib.suppress(Exception):
                self.runner.stop()
        if self.hold is not None:
            self.hold.release()
            self.hold = None
        gateway.IN_CORE = False


def _service_states(services: list[tuple[str, Any]]) -> dict[str, Any]:
    """Each running service's own counts (``status()``, numbers and words of vesper's own, never
    content): what the page's views read through ``/status`` (2026-11-22, the Signal view)."""
    found: dict[str, Any] = {}
    for name, running in services:
        read = getattr(running, "status", None)
        if callable(read):
            with contextlib.suppress(Exception):
                found[name] = read()
    return found


def _pid() -> int:
    import os

    return os.getpid()


@contextlib.contextmanager
def _open_core_session() -> Any:
    from vesper.cli.session import open_session

    with open_session("schedule") as session:
        yield session


def _trace(runner: Any, executed: str, detail: dict[str, Any]) -> None:
    """One content-free row on the session's own thread (its writer)."""
    from vesper.core.enums import Outcome, ResolutionPath, SideEffectLevel
    from vesper.memory.traces import TraceRecord

    def write(session: Any) -> None:
        session.writer.submit(TraceRecord(
            entry_point="schedule", raw_text=executed.split(".", 1)[1].replace("_", " "),
            resolution_path=ResolutionPath.NONE, propensity=1.0, executed=executed,
            side_effect_level=SideEffectLevel.FILESYSTEM_READ, params_json=detail,
            outcome=Outcome.EXECUTED, decision_detail={"route_reason": "vesper core"},
        ))  # fmt: skip
        session.writer.flush()

    with contextlib.suppress(Exception):  # the core runs whether or not the row is written
        runner.call(write, timeout=10)


# ------------------------------------------------------------------ in the background
def _start(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import gateway

    if gateway.running() is not None:
        print("vesper core is already running.")
        return 0
    program = Path(sys.executable).with_name("pythonw.exe")
    if not program.is_file():
        print(f"error: {program} is not there: vesper cannot run with no console",
              file=sys.stderr)  # fmt: skip
        return EXIT_FAILED
    flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(  # noqa: S603 - vesper's own interpreter beside this one, fixed arguments
        [str(program), "-m", "vesper.cli.main", "core", "run"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=flags, close_fds=True,
    )  # fmt: skip
    deadline = time.monotonic() + START_WAIT_S
    while time.monotonic() < deadline:
        if gateway.running() is not None:
            print("vesper core is running in the background. `vesper core stop` stops it.")
            return 0
        time.sleep(0.5)
    print("error: vesper core did not answer within a minute (vesper core run shows why)",
          file=sys.stderr)  # fmt: skip
    return EXIT_FAILED


def _stop(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import gateway

    info = gateway.running()
    if info is None:
        print("vesper core is not running.")
        return 0
    try:
        gateway.ask(info, "/stop", method="POST")
    except OSError as error:
        print(f"error: vesper core did not answer: {error}", file=sys.stderr)
        return EXIT_FAILED
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline and gateway.running() is not None:
        time.sleep(0.3)
    print("vesper core stopped." if gateway.running() is None
          else "vesper core was asked to stop and is still finishing.")  # fmt: skip
    return 0


def _startup(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.capabilities.actions import signin

    if args.state is None:
        print(
            "vesper core starts when you sign in."
            if signin.core_registered()
            else "vesper core does not start by itself: vesper core startup on changes that."
        )
        return 0
    if args.state == "off":
        print("vesper core will not start by itself." if signin.unregister_core()
              else "It was already off.")  # fmt: skip
        return 0
    if not sys.stdin.isatty():
        print("error: starting at sign-in is typed at a terminal, by you", file=sys.stderr)
        return EXIT_FAILED
    print("This adds one entry to your own Windows sign-in list (per user, no admin): vesper core, "
          "with nothing on screen, running your alarms, triggers, standing orders and the "
          "channels you switched on. `vesper core startup off` removes it.")  # fmt: skip
    if input("Go ahead? [y/N] ").strip().lower() not in ("y", "yes"):
        print("Nothing changed.")
        return 0
    try:
        signin.register_core()
    except OSError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    print("vesper core starts when you sign in, from your next sign-in on.")
    return 0
