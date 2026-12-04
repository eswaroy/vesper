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
        quit_: Callable[[], None], local: Any = None,
    ) -> None:  # fmt: skip
        self.open_prompt = open_prompt
        self.paused = paused
        self.pause = pause
        self.resume = resume
        self.voice = voice
        self.jobs = jobs
        self.hotkeys = hotkeys
        self.quit = quit_
        self.local = local  # core/local_llm.LocalModel: what it holds, and unloading it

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
        if self.local is not None:
            status = self.local.status()
            if status.get("running") and status.get("borrowed_from"):
                # Another vesper window started it (top-tier B3): letting go frees nothing.
                items.append(Item(f"Local model: {status.get('model')}, shared from another "
                                  "vesper window"))  # fmt: skip
            elif status.get("running"):
                items.append(Item(f"Local model: {status.get('model')}"))
                items.append(Item("Unload the local model (frees its memory)",
                                  lambda: self.local.stop("unloaded from the tray")))  # fmt: skip
            else:
                items.append(Item("Local model: not loaded (loads when a request needs it)"))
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
        self._speaking: Any = None  # the conversation's voice, while it listens

    def announce(self, text: str) -> None:
        """A reminder falling due (core/alarms.py): in the conversation's own voice while it
        listens (the microphone is dropped while it speaks), else Windows' voice once."""
        from vesper.core.alarms import say_once

        speaking = self._speaking
        if speaking is not None:
            speaking.say_and_wait(text)
        else:
            say_once(text)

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

    def _brief(self) -> str:
        """The day for "brief me" (core/alarms.give_briefing), traced by the tray's writer."""
        from vesper.core.alarms import give_briefing

        session = getattr(self.runner, "session", None)
        return give_briefing(getattr(session, "writer", None), entry_point="voice")

    def _note(self, noted: Any) -> str:
        """S12's note, kept in the inbox and traced by the tray's writer."""
        from vesper.core import capture

        session = getattr(self.runner, "session", None)
        return capture.keep(noted, writer=getattr(session, "writer", None), entry_point="voice")

    def _rate(self, verdict: int) -> str:
        """ "good answer", "thumbs down" (core/feedback.py): the newest spoken request within ten
        minutes, through the tray's one session."""
        from vesper.core import feedback

        session = getattr(self.runner, "session", None)
        return feedback.rate_latest(
            verdict, writers=[session.writer] if session is not None else [],
            store=getattr(session, "store", None), entry_points=("voice",), via="voice",
        )  # fmt: skip

    def _listen(self) -> None:
        """The conversation, as ``vesper voice`` (core/conversation.py): "hey vesper" once,
        then request after request. Until the 2026-10-03 review the tray still used the first
        design (the wake word before every request). Every step goes to the tray's one request
        thread (it owns the session), so one task worker, and the split is by rules only."""
        import contextlib

        from vesper.cli.voice import Microphone, _interruption, _reference_push
        from vesper.core import conversation as talk
        from vesper.core import speaker_id, speech, voice, voices
        from vesper.core.multitask import split

        speaker = speaking = tasks = None
        try:
            wake, transcriber = voice.WakeWord(), speech.open_transcriber()
            owner, _ = speaker_id.load_check(voice=voices.chosen())  # None: not enrolled or off
            barge, canceller = _interruption(owner, wake, transcriber)  # off unless switched on
            tap = _reference_push() if barge is not None else None
            speaker, self._microphone = voices.following(tap=tap), Microphone(echo=canceller)
            speaking = self._speaking = talk.SpeechQueue(speaker)
            box = talk.QuestionBox(speaking.say_and_wait)

            def run_step(session: Any, step: str, task: Any) -> Any:
                stream = talk.SpokenStream(speaking.say)  # an answer, said as it is written
                try:
                    return self.runner.run_and_wait(
                        step, entry_point="voice", sink=lambda _: None,
                        confirm=talk.ConversationConfirm(box, step, heard_checked=task.unsure),
                        chooser=talk.ConversationChooser(box), on_text=stream.feed,
                    )  # fmt: skip
                finally:
                    stream.finish()
                    task.streamed = stream.said

            tasks = talk.TaskRunner(
                lambda: contextlib.nullcontext(None), run_step, say=speaking.say,
                split=lambda session, words: list(split(words).steps),
                ask_yes_no=box.ask_yes_no, workers=1,
            ).start()  # fmt: skip
            from vesper.core import capture as capturing

            chat = talk.Conversation(self._microphone, wake=wake, transcriber=transcriber,
                                     speech=speaking, runner=tasks, box=box, owner=owner,
                                     barge=barge, briefing=self._brief, rate=self._rate,
                                     capture=capturing.for_front_door(owner),
                                     note=self._note)  # fmt: skip
            self.notify("vesper is listening", 'Say "hey vesper" once, then keep talking.')
            chat.run(should_stop=self._stop.is_set)
        except Exception as error:  # noqa: BLE001 - said in a notification, the tray lives on
            self.notify("vesper could not listen", f"{type(error).__name__}: {error}")
        finally:
            self._speaking = None
            if tasks is not None:
                tasks.stop(timeout=2.0)
            if speaking is not None:
                speaking.close()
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


def _opening_briefing() -> None:
    """What happened since the tray was last opened — printed once, unprompted (2026-10-03).
    The tray always runs against the real ``VESPER_HOME`` (there is no scratch-home tray), so
    the global defaults are the right stores to read; never holds up the tray on a failure."""
    try:
        from vesper.cli import briefing as briefing_cli

        since = briefing_cli.last_briefing() or (time.time() - briefing_cli.DEFAULT_LOOKBACK_S)
        report = briefing_cli.gather(since)
        briefing_cli.mark_given()
        if not report.quiet:
            print(briefing_cli.render(report))
    except Exception:  # noqa: S110, BLE001 - a briefing failure must never stop the tray opening
        pass


# ------------------------------------------------------------------ the process
def _alarms(runner: Any, voice: Any) -> list[Any]:
    """Reminders when due, the morning briefing and calendar alerts while the tray runs
    (core/alarms.py): in the conversation's voice while it listens, else Windows' once."""
    from vesper.core.alarms import say_once, start_alarms

    say = voice.announce if voice is not None else say_once
    running, problems = start_alarms(runner.session.writer, say=say, name="tray")
    for problem in problems:
        print(f"({problem})", file=sys.stderr)
    return running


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
    from vesper.core import local_llm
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
        quit_=quit_, local=local_llm.shared(),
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
    _opening_briefing()
    alarms = _alarms(runner, voice)
    try:
        root.mainloop()
    finally:
        for alarm in alarms:
            alarm.stop()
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
