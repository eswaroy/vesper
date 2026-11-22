"""``vesper ui`` — vesper in a page on this machine (2026-10-04).

    vesper ui                 start the page and open it in your browser
    vesper ui --no-browser    print the page's address instead of opening it
    vesper ui --port 8765     use this port (default: 47613, else one the system picks)
    vesper ui --no-pill       without the corner pill (``cli/pill.py``)

The same front door as the terminal, in a browser: what you type there goes to ``run_request``
with ``entry_point = ui``, through every gate, into the same trace; a question (Go ahead? which
one?) is put on the page. It is served to **127.0.0.1 only**, never to the network, and only to
the page this command opened: the address carries a one-time code that the page trades for this
run's token. Press Enter here for another window's address; Ctrl+C stops it.

A small pill stays in the corner of the screen over every application (2026-10-08): it says what
vesper is doing, and a click opens a quick box that sends a request through the page's own call
and shows the gate's question as the page does (``cli/pill.py``; decision 8 of the record).

One process: the session loads once (the tray's single request thread, ``api/runner.py``), and
the job workers run here, so a long request queued from the page runs and reports to it.
**Triggers do not run here** (the shell and the tray run them; two buses would fire every event
twice). Nothing is logged: request text goes only to the encrypted trace store.
Why it exists, what it is not: documents/ui-frontend-decision.md.
"""

import argparse
import functools
import sys
import time
from pathlib import Path
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_FAILED = 1
LOAD_TIMEOUT_S = 180.0
# The same port each run, so the browser remembers the microphone permission it gave the page
# (a permission belongs to an origin, and an origin includes its port). The token is still new
# each run. Taken by something else: a port the system picks, said in the terminal.
DEFAULT_PORT = 47613


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "ui",
        help="vesper in a page on this machine (127.0.0.1 only): type or say what you want",
        description="A local web page over the same front door as the terminal: every request "
        "goes through the same gates into the same trace. Served to this machine only.",
    )
    parser.add_argument("--no-browser", action="store_true",
                        help="print the page's address instead of opening it")  # fmt: skip
    parser.add_argument(
        "--port", type=int, default=None,
        help=f"the port on 127.0.0.1 (default {DEFAULT_PORT}; 0: any free one)",
    )  # fmt: skip
    parser.add_argument("--no-pill", action="store_true",
                        help="no corner pill (it stays over other windows, says what vesper is "
                        "doing and opens a quick box when clicked)")  # fmt: skip
    parser.add_argument("--background", action="store_true",
                        help="nothing on screen, for starting at sign-in (vesper remote startup): "
                        "no browser and no pill; press Enter is not read")  # fmt: skip
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    if args.port is not None and not 0 <= args.port <= 65535:
        print("error: --port must be between 0 and 65535", file=sys.stderr)
        return EXIT_FAILED
    return run_ui(
        open_browser=not args.no_browser and not args.background,
        port=args.port,
        pill=not args.no_pill and not args.background,
        background=args.background,
    )


def run_ui(*, open_browser: bool = True, port: int | None = None, pill: bool = True,
           background: bool = False) -> int:  # fmt: skip
    from vesper.api.access import HOST, Keys
    from vesper.api.events import EventHub
    from vesper.api.runner import SessionThread
    from vesper.api.server import App, PageServer, describe
    from vesper.cli.overlay import install_thread_output
    from vesper.cli.session import open_session

    output = install_thread_output()  # what a request prints lands on its own page
    hub = EventHub()

    def on_ready(session: Any) -> Any:
        from vesper.cli.jobs import start_pool

        # Long work runs here; its end is said on the page rather than as a Windows toast.
        pool = start_pool(session, notify=lambda title, body: hub.publish(
            {"type": "notice", "title": title, "body": body}))  # fmt: skip
        return pool, start_page_triggers(session, hub.publish)

    runner = SessionThread(lambda: open_session("ui"), output=output, on_ready=on_ready)
    started = time.perf_counter()
    runner.start()
    runner.ready.wait(LOAD_TIMEOUT_S)
    if runner.error or runner.session is None:
        print(f"error: {runner.error or 'vesper did not load'}", file=sys.stderr)
        if background:
            note_background(f"it did not load: {runner.error or 'no session'}")
        _stop(runner)  # a thread left running would keep a failed start alive, unseen
        return EXIT_FAILED
    keys = Keys()
    # At sign-in Windows starts it in System32, which is nobody's idea of "this folder".
    folder = Path.home() if background else Path.cwd()
    app = App(hub=hub, keys=keys, runner=runner, cwd=folder, output=output)
    app.info = runner.call(describe)
    try:
        server = _serve(PageServer, app, port)
    except OSError as error:
        print(f"error: the page could not be served on {HOST}:{port}: {error}", file=sys.stderr)
        if background:
            note_background(f"the page could not be served: {error}")
        _stop(runner)
        return EXIT_FAILED
    address = f"http://{HOST}:{server.port}/"
    print(f"vesper ui is ready at {address} (this machine only; loaded in "
          f"{time.perf_counter() - started:.1f} s). Files named without a folder are looked "
          f"for in {app.cwd}.")  # fmt: skip
    if background:
        note_background("")
    else:
        _open(address, keys, open_browser)
        print("Press Enter here for another window; Ctrl+C stops vesper ui.", flush=True)
    again = functools.partial(_open, address, keys, open_browser)  # another page, on its own code
    alarms = _alarms(runner, app, hub)
    alarms += _phone(app, alarms)
    alarms += _browser(app, keys, server.port, runner)
    from vesper.core.reachable import StayAwake

    # Reads the owner's switch every 30 s; holds nothing and reads no temperature while it is off.
    stay = StayAwake(said=lambda title, body: hub.publish(
        {"type": "notice", "title": title, "body": body})).start()  # fmt: skip
    app.stay = stay
    try:
        if background:
            app.stopping.wait()  # until Windows ends the process: nothing here reads a console
        elif not (pill and _run_pill(app, again)):
            _wait_for_enter(again)
    except KeyboardInterrupt:
        pass
    finally:
        stay.stop()
        server.stop()
        for alarm in alarms:
            alarm.stop()
        _stop(runner)
        print("vesper ui stopped.")
    return 0


def note_background(why: str) -> None:
    """With no console, a failed start would be seen by nobody (found 2026-11-07: pythonw has no
    stderr). One line beside the remote settings, said by ``vesper remote stay``; "" is a clean
    start. Why it failed, never a request's words: nothing has been asked yet."""
    from vesper.api.remote import default_dir

    folder = default_dir()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "background.txt").write_text(why[:300], encoding="utf-8", newline="\n")


def _alarms(runner: Any, app: Any, hub: Any) -> list[Any]:
    """Reminders when due, the morning briefing and calendar alerts while the page is open
    (core/alarms.py): a Windows notification, the page's own voice (the microphone muted while
    it speaks) and a notice on the page."""
    from vesper.core.alarms import start_alarms

    running, problems = start_alarms(runner.session.writer, say=app.voice.announce, name="ui",
                                     page=hub.publish)  # fmt: skip
    for problem in problems:
        print(f"({problem})", file=sys.stderr)
    return running


def _phone(app: Any, running: list[Any]) -> list[Any]:
    """W13: the phone as one more channel of the one notification policy (W08), and the watch
    that says when a capture's wait came true. Without the policy's hub nobody is told, and the
    watch still marks what is ready on the page."""
    from vesper.api.phone import InboxWatch
    from vesper.core import webpush
    from vesper.core.attention import Attention

    hub = next((item for item in running if isinstance(item, Attention)), None)
    if hub is not None:
        hub.add_channels(phone=webpush.wake_phones)
        app.attention = hub
    return [InboxWatch(app).start()]


def _browser(app: Any, keys: Any, port: int, runner: Any) -> list[Any]:
    """The browser extension's inbox (2026-11-21, documents/browser-extension.md): what the
    popup, the side panel, the menu, the shield and browsing memory ask of vesper while this page
    runs. Nothing starts without the bridge's key (`vesper browser setup`); one that cannot start
    is said, never fatal."""
    try:
        from vesper.api import browserevents

        return [browserevents.start(port=port, keys=keys, writer=runner.session.writer)]
    except Exception as error:  # noqa: BLE001 - the page runs without the extension's inbox
        print(f"(the browser extension's inbox did not start: {error})", file=sys.stderr)
        return []


def _serve(page_server: Any, app: Any, port: int | None) -> Any:
    """The server on the port asked for; with none asked, DEFAULT_PORT, else any free one."""
    if port is not None:
        return page_server(app, port=port).start()
    try:
        return page_server(app, port=DEFAULT_PORT).start()
    except OSError:
        print(f"Port {DEFAULT_PORT} is taken here, so another was picked: the browser may ask "
              "again for the microphone.")  # fmt: skip
        return page_server(app, port=0).start()


def _open(address: str, keys: Any, open_browser: bool) -> None:
    """A one-time address for one more page: opened in the browser, or printed."""
    link = f"{address}#launch={keys.new_code()}"
    if open_browser:
        import webbrowser

        if webbrowser.open(link):
            print("Opened in your browser.", flush=True)
            return
    print(f"Open this address (it works once): {link}", flush=True)


def _run_pill(app: Any, again: Any) -> bool:
    """The corner pill (``cli/pill.py``) on this thread, the main one (Tk's), until Ctrl+C;
    Enter is read on another thread. False when it cannot be shown: the page works without."""
    import signal
    import threading

    events = app.hub.subscribe()
    try:
        from vesper.cli.pill import Pill

        pill = Pill(
            events=events, answer=app.hub.answer, open_page=again,
            submit=lambda text: app.submit({"text": text}, entry_point="ui"),
        )  # fmt: skip
    except Exception as error:  # noqa: BLE001 - no Tk, no display: said, and carried on without
        app.hub.unsubscribe(events)
        print(f"The corner pill could not be shown ({type(error).__name__}: {error}); the page "
              "works without it.", flush=True)  # fmt: skip
        return False
    print("The pill in the corner of the screen shows what vesper is doing over any window; "
          "click it to type a request there.", flush=True)  # fmt: skip
    threading.Thread(target=_poll_for_enter, args=(again,), name="vesper-ui-enter",
                     daemon=True).start()  # fmt: skip
    previous = signal.signal(signal.SIGINT, lambda *_: pill.close())
    try:
        pill.run()
    finally:
        signal.signal(signal.SIGINT, previous)
        app.hub.unsubscribe(events)
    return True


def _poll_for_enter(again: Any, *, console: Any = None, nap: float = 0.2) -> None:
    """Enter, on the pill's side thread: the console is polled, never read with a blocking call.

    Measured (handover 4.10): a thread still blocked reading the console (or a pipe) when the
    interpreter shuts down crashed ``vesper ui`` on its way out (0xC0000005, after "vesper ui
    stopped."). Polled, this thread is only ever asleep at exit. Without a console there is
    nothing to read: the pill's "Open the page" and Ctrl+C remain."""
    if console is None:
        if not sys.stdin.isatty():
            return
        import msvcrt

        console = msvcrt
    while True:
        if not console.kbhit():
            time.sleep(nap)
        elif console.getwch() in ("\r", "\n"):  # any other key is read and set aside
            again()


def _wait_for_enter(again: Any) -> None:
    """Each Enter opens another window; without a console, wait for Ctrl+C."""
    while True:
        try:
            input()
        except EOFError:
            while True:  # time.sleep, unlike an untimed wait, lets Ctrl+C through on Windows
                time.sleep(0.5)
        again()


def start_page_triggers(session: Any, publish: Any) -> Any:
    """The enabled schedules and folder watchers, run by the page when no other vesper window
    already runs them (``triggers/owner.py``: one at a time, so nothing fires twice). Until
    2026-11-14 the page started none, and an owner who kept only the page open had triggers
    switched on that never fired. What a firing says is a notice on the page; a hotkey stays the
    tray's, and webhooks ``vesper triggers run``'s. A set of specs that cannot be used starts
    nothing (None), as everywhere."""
    from vesper.cli.triggers import start_triggers

    return start_triggers(session, notify=lambda title, body: publish(
        {"type": "notice", "title": title, "body": body}))  # fmt: skip


def _stop(runner: Any) -> None:
    pool, ambient = runner.started or (None, None)
    if ambient is not None:
        ambient.stop()
    if pool is not None:
        pool.stop(timeout=1.0)
    runner.stop()
