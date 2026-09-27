"""``vesper tray`` — the warm process made permanent (Phase 4, deliverable 8).

    vesper tray                     an icon in the notification area; runs until Quit
    vesper tray --startup-command   how to start it when you sign in (vesper never adds it)

One process holds the loaded session (about 0.5 s paid once), the job workers, the enabled
triggers, the prompt window and, when switched on, the voice listener. The icon's menu:

- **Open the prompt** (also a left click): the prompt window, ``entry_point = hotkey``.
- **Pause triggers / Resume triggers**: the kill switch (``data/triggers/PAUSED``), the same
  file ``vesper triggers pause`` writes, so it holds even if this process is stuck.
- **Start listening / Stop listening**: voice, exactly as ``vesper voice``, only while on.
- Jobs and the hotkey's state, shown greyed; **Quit vesper**.

**The hotkey** (``hotkey.clipboard_prompt``, Ctrl+Alt+Space) is registered only when that
trigger is enabled (``vesper triggers enable hotkey.clipboard_prompt``): a global hotkey is an OS
hook, the owner's decision. It opens the prompt window on what was copied.

**Nothing starts vesper at sign-in** unless the owner adds it; ``--startup-command`` prints
what to add. Threads: the Tk window on the main thread, the icon and the hotkey each on their
own message loop, and one request thread owning the session (``overlay.RequestRunner``).
Without a console (``pythonw``) nothing is logged: a log would hold request text outside the
encrypted trace store.
"""

import argparse
import signal
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_FAILED = 1
REFRESH_MS = 5000


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "tray",
        help="keep vesper loaded in the notification area: prompt window, hotkey, voice, jobs",
        description="An icon in the notification area holding one warm vesper: the prompt "
        "window, the enabled triggers and hotkey, the job workers, and voice when switched on.",
    )
    parser.add_argument(
        "--startup-command", action="store_true",
        help="print how to start the tray when you sign in (vesper never adds it)",
    )  # fmt: skip
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    if args.startup_command:
        print(startup_command())
        return 0
    return run_tray()


def startup_command() -> str:
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    return (
        "To start vesper in the tray when you sign in, make a shortcut in your Startup folder\n"
        "(press Win+R, type shell:startup, Enter) whose target is:\n\n"
        f'    "{pythonw}" -m vesper.cli.main tray\n\n'
        "vesper never adds or removes it: a startup entry is yours to make and to delete."
    )


# ------------------------------------------------------------------ what the menu shows
class TrayState:
    """The menu, built from the current state each time it opens. Pure but for its callbacks."""

    def __init__(
        self, *, open_prompt: Callable[[], None], paused: Callable[[], bool],
        pause: Callable[[], None], resume: Callable[[], None], voice: Any,
        jobs: Callable[[], tuple[int, int]], hotkeys: Callable[[], list[str]],
        quit_: Callable[[], None],
    ) -> None:  # fmt: skip
        self.open_prompt = open_prompt
        self.paused = paused
        self.pause = pause
        self.resume = resume
        self.voice = voice
        self.jobs = jobs
        self.hotkeys = hotkeys
        self.quit = quit_

    def menu(self) -> list[Any]:
        from vesper.cli.tray_icon import Item

        items = [Item("Open the prompt", self.open_prompt, default=True), Item("")]
        if self.paused():
            items.append(Item("Resume triggers (now paused)", self.resume))
        else:
            items.append(Item("Pause triggers", self.pause))
        if self.voice is None:
            items.append(Item("Voice: not set up (vesper voice check)"))
        elif self.voice.listening:
            items.append(Item("Stop listening", self.voice.stop))
        else:
            items.append(Item("Start listening (voice)", self.voice.start))
        running, waiting = self.jobs()
        items.append(Item(f"Jobs: {running} running, {waiting} waiting"))
        bound = self.hotkeys()
        off = "Hotkey: off (vesper triggers enable hotkey.clipboard_prompt)"
        items.append(Item(f"Hotkey: {', '.join(bound)}" if bound else off))
        items += [Item(""), Item("Quit vesper", self.quit)]
        return items

    def tooltip(self) -> str:
        running, waiting = self.jobs()
        parts = ["vesper", "triggers paused" if self.paused() else "triggers on"]
        if self.voice is not None and self.voice.listening:
            parts.append("listening")
        if running or waiting:
            parts.append(f"{running + waiting} job(s)")
        return " - ".join(parts)


# ------------------------------------------------------------------ voice, switched on and off
class VoiceHost:
    """The voice listener inside the tray: on only while the person has switched it on."""

    def __init__(self, runner: Any, notify: Callable[[str, str], Any]) -> None:
        self.runner = runner
        self.notify = notify
        self.listening = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._microphone: Any = None

    def start(self) -> None:
        if self.listening:
            return
        self._stop.clear()
        self.listening = True
        self._thread = threading.Thread(target=self._listen, name="vesper-voice", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._microphone is not None:
            self._microphone.close()
        self.listening = False

    def _listen(self) -> None:
        from vesper.cli.voice import Microphone
        from vesper.core import speech, voice

        speaker = None
        try:
            wake, transcriber = voice.WakeWord(), speech.Transcriber()
            speaker, self._microphone = speech.Speaker(), Microphone()
            loop: Any = None

            def handle(text: str) -> str:
                outcome = self.runner.run_and_wait(
                    text, entry_point="voice", confirm=voice.VoiceConfirm(loop),
                    chooser=voice.VoiceChooser(loop), sink=lambda _: None,
                )  # fmt: skip
                self._microphone.drain()
                return voice.spoken_reply(outcome) if outcome is not None else "That failed."

            loop = voice.VoiceLoop(self._microphone, wake=wake, transcriber=transcriber,
                                   speaker=speaker, handle=handle,
                                   drain=self._microphone.drain)  # fmt: skip
            self.notify("vesper is listening", 'Say "vesper", then your request.')
            loop.run(should_stop=self._stop.is_set)
        except Exception as error:  # noqa: BLE001 - said in a notification, the tray lives on
            self.notify("vesper could not listen", f"{type(error).__name__}: {error}")
        finally:
            if speaker is not None:
                speaker.close()
            self.listening = False


def voice_ready() -> bool:
    try:
        import faster_whisper  # noqa: F401 - only whether the optional group is installed
        import openwakeword  # noqa: F401
        import sounddevice  # noqa: F401

        from vesper.core.speech import verify_models
    except ImportError:
        return False
    return not verify_models()


# ------------------------------------------------------------------ the process
def run_tray() -> int:
    import tkinter as tk

    from vesper.cli.overlay import (
        OverlayController,
        PromptWindow,
        RequestRunner,
        WindowChooser,
        WindowConfirm,
        install_thread_output,
    )
    from vesper.cli.session import open_session
    from vesper.cli.tray_icon import TrayIcon
    from vesper.core.notify import toast
    from vesper.jobs.queue import JobStore
    from vesper.triggers.hotkeys import HotkeyListener
    from vesper.triggers.store import TriggerStore

    output = install_thread_output()
    root = tk.Tk()
    root.withdraw()
    hotkeys = HotkeyListener()
    holder: dict[str, Any] = {}

    def open_window(with_clipboard: bool) -> None:
        window = holder.get("window")
        if window is not None:
            window.post(lambda: window.open(with_clipboard=with_clipboard))

    def on_ready(session: Any) -> Any:
        from vesper.cli.jobs import start_pool
        from vesper.cli.triggers import start_triggers

        pool = start_pool(session)
        ambient = start_triggers(
            session, hotkeys=hotkeys,
            ui={"prompt_overlay": lambda spec, event: open_window(True)},
        )  # fmt: skip
        hotkeys.start()
        return pool, ambient

    runner = RequestRunner(lambda: open_session("hotkey"), output=output, on_ready=on_ready)
    runner.start()
    started = time.perf_counter()
    runner.ready.wait(120.0)
    if runner.error or runner.session is None:
        print(f"error: {runner.error or 'vesper did not load'}", file=sys.stderr)
        return EXIT_FAILED

    window = holder["window"] = PromptWindow(
        root, lambda w: OverlayController(runner, show=w.show, confirm=WindowConfirm(w),
                                          chooser=WindowChooser(w)),
    )  # fmt: skip
    triggers = TriggerStore()
    jobs = JobStore()
    voice = VoiceHost(runner, toast) if voice_ready() else None

    def job_counts() -> tuple[int, int]:
        active = jobs.recent(limit=50, active_only=True)
        running = sum(1 for job in active if str(job.state).upper() == "RUNNING")
        return running, len(active) - running

    def quit_() -> None:
        window.post(root.quit)

    state = TrayState(
        open_prompt=lambda: open_window(False), paused=triggers.paused,
        pause=lambda: triggers.pause("the tray menu"), resume=triggers.resume, voice=voice,
        jobs=job_counts,
        hotkeys=lambda: [k for k in hotkeys.bindings if k not in hotkeys.refused],
        quit_=quit_,
    )  # fmt: skip
    icon = TrayIcon(state.tooltip(), state.menu).start()
    if icon.error:
        print(f"error: the tray icon could not be shown: {icon.error}", file=sys.stderr)

    def refresh() -> None:
        icon.set_tooltip(state.tooltip())
        root.after(REFRESH_MS, refresh)

    root.after(REFRESH_MS, refresh)
    signal.signal(signal.SIGINT, lambda *_: window.post(root.quit))
    ambient = runner.started[1] if runner.started else None
    print(f"vesper is in the tray (loaded in {time.perf_counter() - started:.1f} s). "
          "Right-click its icon for the menu; Quit there or Ctrl+C here stops it.")  # fmt: skip
    for line in ambient.skipped if ambient is not None else []:
        print(f"  {line}")
    for keys, why in hotkeys.refused.items():
        print(f"  hotkey {keys}: {why}")
    try:
        root.mainloop()
    finally:
        if voice is not None:
            voice.stop()
        hotkeys.stop()
        if runner.started:
            pool, ambient = runner.started
            if ambient is not None:
                ambient.stop()
            pool.stop(timeout=1.0)
        runner.stop()
        icon.stop()
        root.destroy()
    return 0
