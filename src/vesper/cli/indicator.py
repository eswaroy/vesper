"""The on-screen vesper indicator (2026-10-03): is it listening, what is it doing, and where.

A small pill in the bottom-right corner, above the taskbar, always on top. **It never takes the
focus** (Windows' no-activate and tool-window styles): the person's clicks and keystrokes keep
going to their application, and ``ui.click`` / ``ui.type_text`` keep acting on it. It shows:

- grey "Say 'hey vesper'" while asleep; green "Listening" once woken;
- blue "Working: <step> (step n of m)" while tasks run, with how many;
- amber "On hold: ..." when a task is held;
- red "Confirm: <the plan, in a few words>" right as the gate is about to ask "Go ahead?"
  (2026-10-03) — so the plan is readable at a glance, not only in whatever vesper says or
  prints, before saying yes or no;
- the application in front, and a short highlight when the person switches applications, so
  they can see vesper noticed the new interface.

``label`` is the pure part (tested); ``Indicator`` is the Tk window, run on the main thread;
other threads post to it.
"""

import contextlib
import queue
from collections.abc import Callable, Sequence
from typing import Any

COLOURS = {
    "sleeping": "#6b7280",
    "listening": "#15803d",
    "working": "#1d4ed8",
    "paused": "#b45309",
    "confirming": "#b91c1c",
    "flash": "#7c3aed",
}
PLAN_CHARS = 90  # how much of the plan sentence fits the pill


def label(state: str, tasks: Sequence[Any] = (), app: str = "", detail: str = "") -> tuple[
    str, str
]:  # fmt: skip
    """(colour, text) for the pill. ``tasks`` are the conversation's active tasks; ``detail``
    is the plan sentence while ``state == "confirming"``, ignored otherwise."""
    where = f"  ·  {app}" if app else ""
    if state == "confirming" and detail:
        short = detail if len(detail) <= PLAN_CHARS else detail[: PLAN_CHARS - 1] + "…"
        return COLOURS["confirming"], f"vesper  ·  Confirm: {short}"
    active = [t for t in tasks if not getattr(t, "finished", False)]
    held = [t for t in active if getattr(t, "state", "") == "paused"]
    running = [t for t in active if getattr(t, "state", "") == "running"]
    if state == "sleeping" and not active:
        return COLOURS["sleeping"], f"vesper  ·  Say 'hey vesper'{where}"
    if running:
        more = f"  (+{len(active) - 1} more)" if len(active) > 1 else ""
        return COLOURS["working"], f"vesper  ·  Working: {running[0].describe()}{more}{where}"
    if held:
        return COLOURS["paused"], f"vesper  ·  On hold: {held[0].describe()}{where}"
    if active:
        return COLOURS["working"], f"vesper  ·  {len(active)} task(s) waiting{where}"
    return COLOURS["listening"], f"vesper  ·  Listening{where}"


class Indicator:
    """The pill. Build and ``run`` it on the main thread; call the rest from anywhere."""

    def __init__(self) -> None:
        import tkinter as tk

        self._inbox: queue.Queue[Callable[[], None]] = queue.Queue()
        self.root = tk.Tk()
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        with contextlib.suppress(tk.TclError):
            self.root.attributes("-alpha", 0.92)
        self.text = tk.Label(self.root, text="vesper", fg="white", bg=COLOURS["sleeping"],
                             font=("Segoe UI", 10, "bold"), padx=14, pady=6)  # fmt: skip
        self.text.pack()
        self.state, self.tasks, self.app, self.detail = "sleeping", [], "", ""
        self.root.update_idletasks()
        self._no_focus()
        self._place()
        self._redraw()
        self.root.after(60, self._pump)

    # -- from any thread
    def post(self, function: Callable[[], None]) -> None:
        self._inbox.put(function)

    def set_state(self, state: str, detail: str = "") -> None:
        self.post(lambda: self._set(state=state, detail=detail))

    def set_tasks(self, tasks: Sequence[Any]) -> None:
        snapshot = list(tasks)
        self.post(lambda: self._set(tasks=snapshot))

    def set_app(self, app: str) -> None:
        self.post(lambda: self._switched(app))

    def close(self) -> None:
        self.post(self.root.quit)

    # -- on the Tk thread
    def run(self) -> None:
        self.root.mainloop()
        with contextlib.suppress(Exception):
            self.root.destroy()

    def _set(
        self, *, state: str | None = None, tasks: Sequence[Any] | None = None, detail: str = ""
    ) -> None:
        if state is not None:
            self.state, self.detail = state, detail
        if tasks is not None:
            self.tasks = list(tasks)
            self.detail = ""  # a task update supersedes any pending "confirm" plan text
        self._redraw()

    def _switched(self, app: str) -> None:
        if app == self.app:
            return
        self.app = app
        self._redraw()
        self.text.configure(bg=COLOURS["flash"])  # the person sees vesper noticed the change
        self.root.after(900, self._redraw)

    def _redraw(self) -> None:
        colour, words = label(self.state, self.tasks, self.app, self.detail)
        self.text.configure(text=words[:110], bg=colour)
        self.root.update_idletasks()
        self._place()

    def _place(self) -> None:
        width, height = self.root.winfo_reqwidth(), self.root.winfo_reqheight()
        x = self.root.winfo_screenwidth() - width - 16
        y = self.root.winfo_screenheight() - height - 64  # above the taskbar
        self.root.geometry(f"+{x}+{y}")

    def _no_focus(self) -> None:
        """Windows: never activate, no taskbar button, always on top."""
        import ctypes

        user32 = ctypes.windll.user32
        handle = user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
        style = user32.GetWindowLongW(handle, -20)  # GWL_EXSTYLE
        user32.SetWindowLongW(handle, -20, style | 0x08000000 | 0x00000080 | 0x00000008)

    def _pump(self) -> None:
        while True:
            try:
                function = self._inbox.get_nowait()
            except queue.Empty:
                break
            with contextlib.suppress(Exception):
                function()
        self.root.after(60, self._pump)
