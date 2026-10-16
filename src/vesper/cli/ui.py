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
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    if args.port is not None and not 0 <= args.port <= 65535:
        print("error: --port must be between 0 and 65535", file=sys.stderr)
        return EXIT_FAILED
    return run_ui(open_browser=not args.no_browser, port=args.port, pill=not args.no_pill)


def run_ui(*, open_browser: bool = True, port: int | None = None, pill: bool = True) -> int:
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
        return start_pool(session, notify=lambda title, body: hub.publish(
            {"type": "notice", "title": title, "body": body}))  # fmt: skip

    runner = SessionThread(lambda: open_session("ui"), output=output, on_ready=on_ready)
    started = time.perf_counter()
    runner.start()
    runner.ready.wait(LOAD_TIMEOUT_S)
    if runner.error or runner.session is None:
        print(f"error: {runner.error or 'vesper did not load'}", file=sys.stderr)
        return EXIT_FAILED
    keys = Keys()
    app = App(hub=hub, keys=keys, runner=runner, cwd=Path.cwd(), output=output)
    app.info = runner.call(describe)
    try:
        server = _serve(PageServer, app, port)
    except OSError as error:
        print(f"error: the page could not be served on {HOST}:{port}: {error}", file=sys.stderr)
        _stop(runner)
        return EXIT_FAILED
    address = f"http://{HOST}:{server.port}/"
    print(f"vesper ui is ready at {address} (this machine only; loaded in "
          f"{time.perf_counter() - started:.1f} s). Files named without a folder are looked "
          f"for in {app.cwd}.")  # fmt: skip
    _open(address, keys, open_browser)
    print("Press Enter here for another window; Ctrl+C stops vesper ui.", flush=True)
    again = functools.partial(_open, address, keys, open_browser)  # another page, on its own code
    alarms = [_reminder_alarm(runner, app, hub), _morning_alarm(runner, app, hub)]
    try:
        if not (pill and _run_pill(app, again)):
            _wait_for_enter(again)
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
        for alarm in alarms:
            if alarm is not None:
                alarm.stop()
        _stop(runner)
        print("vesper ui stopped.")
    return 0


def _reminder_alarm(runner: Any, app: Any, hub: Any) -> Any:
    """Reminders said when they fall due while the page is open (core/alarms.py): a Windows
    notification, the page's own voice (the microphone muted while it speaks) and a notice."""
    from vesper.core.alarms import start_reminder_alarm

    try:
        return start_reminder_alarm(runner.session.writer, say=app.voice.announce, page=hub.publish)
    except Exception as error:  # noqa: BLE001 - the page runs without it, and says so
        print(f"(reminders will not be said when due: {type(error).__name__})", file=sys.stderr)
        return None


def _morning_alarm(runner: Any, app: Any, hub: Any) -> Any:
    """The morning briefing at the owner's time while the page is open (core/alarms.py): a
    notification, the page's own voice and a notice; nothing until ``vesper briefing morning
    HH:MM`` switches it on."""
    from vesper.core.alarms import start_morning_alarm

    try:
        return start_morning_alarm(runner.session.writer, say=app.voice.announce, page=hub.publish)
    except Exception as error:  # noqa: BLE001 - the page runs without it, and says so
        print(f"(the morning briefing will not be given: {type(error).__name__})",
              file=sys.stderr)  # fmt: skip
        return None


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


def _stop(runner: Any) -> None:
    pool = runner.started
    if pool is not None:
        pool.stop(timeout=1.0)
    runner.stop()
