"""The page's corner pill (2026-10-08): vesper ui, visible over every application.

Once vesper has acted inside another application, the browser tab holding the page is out of
sight, and a page cannot float over other windows. ``vesper ui`` therefore shows a small native
pill, always on top, in the bottom-right corner (above where ``vesper voice``'s indicator sits),
that **never takes the focus**: clicks and keys keep going to the person's application. It says
what the page would: ready, listening (the page's microphone), working on a request, or a
question waiting (red, with the plan in a few words).

Clicking it opens **the quick box**, right there:

- with nothing waiting, a line to type a request. Enter hands the keyboard back to the
  application that was in front **before** the request runs (so ``ui.click`` and the screen
  route act on that application, not on the box), then sends the words through
  ``App.submit(..., entry_point="ui")``: the page's own call, the same session thread, the same
  ``run_request``, the same trace;
- with a question waiting, the question itself, shown as the page shows it (the gate's plan row
  for row, the heard words, the top three) with the page's buttons. The answer goes to
  ``EventHub.answer``, exactly like the page's: whichever window answers first settles it, and
  the other closes its copy. Only an explicit "Go ahead" approves; there is no keyboard
  shortcut for it (the box never has the focus while a question shows).

The pill is one more listener on the page's event stream (``EventHub.subscribe``), so it counts
as somebody there to ask, which it is. It runs nothing of its own and asks nothing the page would
not: **no path around the gate**. A ``compare`` question (blind answers, picked on the page)
is not shown here; the box offers to open the page instead.

**The orb** (2026-10-19, decision 15 of documents/ui-frontend-decision.md, the owner's pick: the
galaxy glass with the four dots): the pill's words become a capsule beside the orb, a window of
its own (``cli/indicator.OrbWindow``), which shows what the page's orb shows (``orb_state``: a
question, speaking, listening, starting, working, waiting for "vesper", failed, ready) and moves
with the page's ``voice_level`` numbers. The capsule slides out for a few seconds when work
starts, a question arrives or something fails, and while the pointer is on the orb; clicking or
dragging the orb does what clicking or dragging the pill did. Without the orb (no Pillow, or the
window cannot be made) the pill is as it always was.

``PillModel`` and ``question_view`` are the pure parts (tested); ``Pill`` is the Tk window on the
main thread. ``cli/indicator.py`` (``vesper voice``'s pill) lends it its colours and the orb.
"""

import contextlib
import queue
import time
from collections.abc import Callable
from typing import Any

from vesper.cli.indicator import CAPSULE_S, COLOURS, OFF_SCREEN, frame_ms, make_orb

PILL_CHARS = 60  # the words that fit the pill
BOX_CHARS = 1_200  # a streamed answer shown in the box; the rest is on the page
RESULT_S = 8.0  # a finished request stays said in the pill this long
PUMP_MS = 100  # how often the Tk thread reads the event stream
OPEN_PAGE = object()  # a box button that opens the page instead of answering
LEVEL_S = 0.6  # a voice_level older than this is not heard any more: the orb settles
ABOVE = 96  # the orb sits this far above the taskbar: vesper voice's orb is below it


def _short(text: str, limit: int) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _tail(text: str, limit: int) -> str:
    """The end of a long path, where its name is."""
    text = " ".join(str(text).split())
    return text if len(text) <= limit else "…" + text[-(limit - 1) :]


# ------------------------------------------------------------------ the pure part
# A page in front counts at most this long after it last said so: api/presence.FOR_S (a test holds
# them equal; the pill runs nothing of vesper's but the indicator, so it does not import it).
PAGE_IN_FRONT_S = 45.0


def _held(seconds: Any) -> float:
    """How long a page's word counts: what the server said, never beyond its own bound."""
    if isinstance(seconds, bool) or not isinstance(seconds, int | float) or seconds <= 0:
        return PAGE_IN_FRONT_S
    return min(float(seconds), PAGE_IN_FRONT_S)


class PillModel:
    """What the pill says, read from the page's events. No Tk; one thread feeds it."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self.running: dict[str, str] = {}  # request id -> its words, oldest first
        self.questions: dict[str, dict[str, Any]] = {}  # question id -> the question, in order
        self.voice = "off"
        self.finished: tuple[float, dict[str, Any]] | None = None
        self.speaking = False  # vesper's voice, through the page (``speaking`` events)
        self.talk = "off"  # the paired phone's push-to-talk (``talk`` events)
        self.levels: dict[str, tuple[float, float]] = {}  # "in"/"out" -> (level, when heard)
        self.page_until = 0.0  # a laptop page of vesper's is in front until then (presence)

    def feed(self, event: dict[str, Any]) -> bool:
        """Take one event; True when what the pill says may have changed."""
        kind = event.get("type")
        if kind == "request":
            self.running[str(event.get("rid"))] = str(event.get("text") or "")
        elif kind == "result":
            self.running.pop(str(event.get("rid")), None)
            self.finished = (self.clock(), event)
        elif kind == "question":
            self.questions[str(event.get("id"))] = event
        elif kind == "question_closed":
            self.questions.pop(str(event.get("id")), None)
        elif kind == "voice":
            self.voice = str(event.get("state") or "off")
        elif kind == "speaking":
            self.speaking = event.get("on") is True
        elif kind == "talk":
            self.talk = str(event.get("state") or "off")
        elif kind == "presence":  # api/presence.py: on vesper's own page the orb is not needed
            self.page_until = (
                self.clock() + _held(event.get("for")) if event.get("here") is True else 0.0
            )
        elif kind == "voice_level":  # the orb's motion only: the words stay as they are
            with contextlib.suppress(TypeError, ValueError):  # not a number: ignored
                self.levels[str(event.get("dir"))] = (float(event.get("level")), self.clock())
            return False
        else:
            return False
        return True

    def page_in_front(self) -> bool:
        """One of this laptop's vesper pages is in front of the owner (the pill then hides)."""
        return self.clock() < self.page_until

    def failed(self) -> bool:
        """The last request failed, or was blocked, within ``RESULT_S``."""
        if self.finished is None or self.clock() - self.finished[0] >= RESULT_S:
            return False
        result = self.finished[1]
        return result.get("kind") in ("failed", "blocked") or result.get("status") == "error"

    def orb_state(self) -> str:
        """The orb's state (decision 15), most urgent first, as the page's own orb reads it."""
        if self.waiting() is not None:
            return "question"
        if self.speaking:
            return "speaking"
        if "listening" in (self.voice, self.talk):  # the laptop's microphone, or the phone's
            return "listening"
        if self.voice == "loading":
            return "loading"
        if self.running or self.talk == "hearing":
            return "working"
        if self.voice == "standby":
            return "standby"
        return "failed" if self.failed() else "ready"

    def level(self, state: str) -> float | None:
        """The voice the orb moves with: the microphone's while listening, vesper's while it
        speaks; None when none was heard just now (speaking then pulses steadily)."""
        found = self.levels.get({"listening": "in", "speaking": "out"}.get(state, ""))
        if found is None or self.clock() - found[1] > LEVEL_S:
            return None
        return found[0]

    def waiting(self) -> dict[str, Any] | None:
        """The oldest question still open, or None."""
        return next(iter(self.questions.values()), None)

    def view(self) -> tuple[str, str]:
        """(colour, words) for the pill, most urgent first."""
        question = self.waiting()
        if question is not None:
            more = f"  (+{len(self.questions) - 1})" if len(self.questions) > 1 else ""
            return COLOURS["confirming"], f"vesper  ·  {question_summary(question)}{more}"
        if self.running:
            words = next(iter(self.running.values()))
            more = f"  (+{len(self.running) - 1})" if len(self.running) > 1 else ""
            return COLOURS["working"], f"vesper  ·  Working: {_short(words, PILL_CHARS)}{more}"
        if self.voice == "listening":
            return COLOURS["listening"], "vesper  ·  Listening"
        if self.voice == "loading":
            return COLOURS["working"], "vesper  ·  Starting the microphone…"
        if self.finished is not None and self.clock() - self.finished[0] < RESULT_S:
            result = self.finished[1]
            said = result.get("headline") or result.get("text") or "Done."
            colour = COLOURS["paused"] if self.failed() else COLOURS["sleeping"]
            return colour, f"vesper  ·  {_short(said, PILL_CHARS)}"
        return COLOURS["sleeping"], "vesper  ·  Ready: click to type"


def question_summary(question: dict[str, Any]) -> str:
    """A question in a few words, for the pill (the box shows it whole)."""
    kind = question.get("kind")
    if kind == "confirm":
        gate = question.get("gate") or {}
        capability = str(gate.get("capability", "?"))
        doing = next(
            (f"{label} {_tail(text, PILL_CHARS - len(capability) - len(label) - 12)}"
             for label, text in gate.get("rows", ())
             if label in ("acts", "writes", "sends", "opens")),
            "",
        )  # fmt: skip
        return "Confirm " + _short(f"{capability}: {doing}" if doing else capability, PILL_CHARS)
    if kind == "choose":
        return "Which did you mean? Click to pick"
    if kind == "undo":
        return "Undo these changes? Click to answer"
    if kind == "compare":
        return "Pick the better answer, on the page"
    return _short(str(question.get("text") or "vesper asks"), PILL_CHARS)


def question_view(question: dict[str, Any]) -> dict[str, Any]:
    """A question as the page's sheet shows it: {title, lines, buttons: [(label, value)]}.

    The same words, the same buttons and the same values the page sends (``app.js``
    ``nextQuestion``), so an answer from the box means exactly what the page's would. The
    first button is the safe one, as on the page."""
    kind = question.get("kind")
    lines: list[str] = []
    if kind == "confirm":
        gate = question.get("gate") or {}
        if question.get("heard"):
            lines.append(f"I heard: “{question['heard']}”")
        lines.append(str(gate.get("headline") or ""))
        lines.extend(f"  - {reason}" for reason in gate.get("reasons", ()))
        lines.extend(f"{label:>7}  {text}" for label, text in gate.get("rows", ()))
        if gate.get("always"):
            lines.append("This always asks: nothing can pre-approve it.")
        buttons: list[tuple[str, Any]] = [("No", False), ("Go ahead", True)]
    elif kind == "choose":
        lines.append("That could mean more than one thing:")
        buttons = [("None of these", None)] + [
            (f"{c.get('id')}  ({float(c.get('score') or 0):.2f})", index)
            for index, c in enumerate(question.get("candidates") or ())
        ]  # fmt: skip
    elif kind == "undo":
        lines.append("Undo these changes?")
        lines.extend(str(question.get("plan") or "").rstrip().splitlines())
        buttons = [("No", False), ("Undo these changes", True)]
    elif kind == "compare":
        lines.append("Two answers to pick between, blind: that is done on the page.")
        buttons = [("Open the page", OPEN_PAGE)]
    else:
        lines.append(str(question.get("text") or ""))
        buttons = [("No", False), ("Yes", True)]
    return {"title": "vesper asks", "lines": lines, "buttons": buttons}


class Followed:
    """The request the quick box sent, as its events arrive: its words, its streamed answer,
    and its result once it ends. Pure (tested)."""

    def __init__(self, request_id: str, text: str) -> None:
        self.request_id = request_id
        self.text = text
        self.answer = ""
        self.result: dict[str, Any] | None = None

    def feed(self, event: dict[str, Any]) -> bool:
        if event.get("rid") != self.request_id:
            return False
        if event.get("type") == "text":
            self.answer += str(event.get("piece") or "")
        elif event.get("type") == "result":
            self.result = event
        else:
            return False
        return True

    def lines(self) -> list[str]:
        shown = [f"> {self.text}"]
        result = self.result or {}
        words = result.get("text") or self.answer
        if result.get("headline"):
            shown.append(str(result["headline"]))
        if result.get("detail"):
            shown.append(str(result["detail"]))
        if words:
            more = "  … (the rest is on the page)" if len(words) > BOX_CHARS else ""
            shown.append(words[:BOX_CHARS].rstrip() + more)
        if self.result is None:
            shown.append("Working…")
        elif result.get("footer"):
            shown.append(str(result["footer"]))
        return shown


# ------------------------------------------------------------------ Windows' focus
def _user32() -> Any:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.GetParent.argtypes = [wintypes.HWND]
    user32.GetParent.restype = wintypes.HWND
    return user32


GWL_EXSTYLE = -20
WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_EX_TOPMOST = 0x08000000, 0x00000080, 0x00000008


def _set_no_activate(widget: Any, on: bool) -> None:
    """Windows: a window that is never activated (clicks reach it, the keyboard stays where it
    was), with no taskbar button. The same styles ``cli/indicator.py`` gives its pill."""
    user32 = _user32()
    handle = user32.GetParent(widget.winfo_id()) or widget.winfo_id()
    style = user32.GetWindowLongW(handle, GWL_EXSTYLE) | WS_EX_TOOLWINDOW | WS_EX_TOPMOST
    style = style | WS_EX_NOACTIVATE if on else style & ~WS_EX_NOACTIVATE
    user32.SetWindowLongW(handle, GWL_EXSTYLE, style)


# ------------------------------------------------------------------ the window
class Pill:
    """The pill and its quick box. Build and ``run`` it on the main thread; ``close`` from
    anywhere. ``submit(text) -> (status, reply)`` is ``App.submit``; ``answer(id, value)`` is
    ``EventHub.answer``; ``open_page()`` opens the page in the browser on a fresh address."""

    def __init__(
        self, *, events: "queue.Queue[dict[str, Any]]", submit: Callable[[str], tuple[int, Any]],
        answer: Callable[[str, Any], bool], open_page: Callable[[], None],
    ) -> None:  # fmt: skip
        import tkinter as tk

        self.tk = tk
        self.events = events
        self.submit_words = submit
        self.answer_question = answer
        self.open_page = open_page
        self.model = PillModel()
        self.followed: Followed | None = None
        self.previous: Any = None  # the window in front when the pill was clicked
        self.showing: str | None = None  # the question id the box shows
        self.box_mode: str | None = None  # None (closed), "type" or "show"
        self.closing = False

        self.root = tk.Tk()
        self.root.title("vesper")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        with contextlib.suppress(tk.TclError):
            self.root.attributes("-alpha", 0.94)
        self.text = tk.Label(self.root, text="vesper", fg="white", bg=COLOURS["sleeping"],
                             font=("Segoe UI", 10, "bold"), padx=14, pady=6,
                             cursor="hand2")  # fmt: skip
        self.text.pack()
        self.text.bind("<ButtonPress-1>", lambda e: self._press_at(e.x_root, e.y_root))
        self.text.bind("<B1-Motion>", lambda e: self._drag_to(e.x_root, e.y_root))
        self.text.bind("<ButtonRelease-1>", lambda _: self._release())
        self._dragged: tuple[int, int, bool] | None = None
        self.offset: tuple[int, int] | None = None  # where the person dragged it, from the corner
        self._drawn: tuple[str, str] | None = None
        # The orb (decision 15): the words become its capsule. None: the pill as it always was.
        self.orb = make_orb(above=ABOVE, on_press=self._press_at, on_drag=self._drag_to,
                            on_release=self._release, on_hover=self._hover)  # fmt: skip
        self._hovering = False
        self._shown_until = 0.0
        self._capsule_shown = False
        self._animating = False
        self._away = False  # hidden: the owner is on one of vesper's own pages (presence)
        self._build_box()
        self.root.update_idletasks()
        _set_no_activate(self.root, True)
        self._redraw()
        self.root.after(PUMP_MS, self._pump)

    # -- from any thread
    def close(self) -> None:
        self.closing = True  # the pump sees it within PUMP_MS and ends the loop

    def run(self) -> None:
        self.root.mainloop()
        if self.orb is not None:
            self.orb.close()
        with contextlib.suppress(Exception):
            self.root.destroy()

    # -- the box
    def _build_box(self) -> None:
        tk = self.tk
        box = self.box = tk.Toplevel(self.root)
        box.overrideredirect(True)
        box.attributes("-topmost", True)
        box.configure(bg="#11131a", padx=10, pady=8, highlightthickness=1,
                      highlightbackground="#3a3f4b")  # fmt: skip
        top = tk.Frame(box, bg="#11131a")
        top.pack(fill="x")
        tk.Label(top, text="vesper", fg="#ffc27a", bg="#11131a",
                 font=("Segoe UI", 9, "bold")).pack(side="left")  # fmt: skip
        tk.Button(top, text="×", command=self._close_box, relief="flat", fg="#9aa3b2",
                  bg="#11131a", activebackground="#1d212b", bd=0).pack(side="right")  # fmt: skip
        tk.Button(top, text="Open the page", command=self.open_page, relief="flat",
                  fg="#8fb8ff", bg="#11131a", activebackground="#1d212b", bd=0,
                  font=("Segoe UI", 8)).pack(side="right", padx=8)  # fmt: skip
        self.entry = tk.Entry(box, width=52, font=("Segoe UI", 11), bg="#1b1f29", fg="white",
                              insertbackground="white", relief="flat")  # fmt: skip
        self.entry.bind("<Return>", lambda _: self._send())
        self.entry.bind("<Escape>", lambda _: self._close_box())
        self.body = tk.Label(box, text="", justify="left", anchor="w", wraplength=460,
                             fg="#e6e8ee", bg="#11131a", font=("Segoe UI", 9))  # fmt: skip
        self.body.pack(fill="x", pady=(6, 4))
        self.buttons = tk.Frame(box, bg="#11131a")
        self.buttons.pack(fill="x")
        box.withdraw()
        box.update_idletasks()
        _set_no_activate(box, True)

    def _open_box(self, mode: str) -> None:
        self.box_mode = mode
        if mode == "type":
            self.entry.pack(fill="x", before=self.body)
            self.entry.delete(0, "end")
            _set_no_activate(self.box, False)
        else:
            self.entry.pack_forget()
            _set_no_activate(self.box, True)
        self._render_box()
        self.box.deiconify()
        self._place()
        if mode == "type":
            self.box.lift()
            self.box.focus_force()
            self.entry.focus_set()

    def _close_box(self) -> None:
        typing = self.box_mode == "type"
        self.box_mode, self.showing = None, None
        self.box.withdraw()
        if typing:
            self._give_back_focus()

    def _give_back_focus(self) -> None:
        """The keyboard goes back to the application that was in front before the box."""
        user32 = _user32()
        if self.previous and user32.IsWindow(self.previous):
            user32.SetForegroundWindow(self.previous)

    def _send(self) -> None:
        text = self.entry.get().strip()
        if not text:
            return
        if text.startswith(":"):
            self._show_lines(["The colon commands are on the page: Open the page."])
            return
        # Hand the keyboard back first: the request may act on the application in front.
        self.entry.pack_forget()
        _set_no_activate(self.box, True)
        self.box_mode = "show"
        self._give_back_focus()
        status, reply = self.submit_words(text)
        if status != 202:
            self._show_lines([f"> {text}", str((reply or {}).get("error") or f"status {status}")])
            return
        self.followed = Followed(str(reply["rid"]), text)
        self._render_box()

    def _render_box(self) -> None:
        for child in self.buttons.winfo_children():
            child.destroy()
        question = self.model.waiting()
        if question is not None and self.box_mode == "show":
            self.showing = str(question.get("id"))
            view = question_view(question)
            self._show_lines(view["lines"])
            for label, value in view["buttons"]:
                self.tk.Button(
                    self.buttons, text=label, relief="flat", padx=10,
                    fg="#08070d" if label in ("Go ahead", "Undo these changes", "Yes") else "white",
                    bg="#ffc27a" if label in ("Go ahead", "Undo these changes", "Yes")
                    else "#2a2f3a",
                    command=lambda q=self.showing, v=value: self._answer(q, v),
                ).pack(side="left", padx=(0, 6), pady=(2, 0))  # fmt: skip
            self.box.update_idletasks()  # placed with its buttons, so it never covers the pill
            self._place()
            return
        self.showing = None
        if self.followed is not None:
            self._show_lines(self.followed.lines())
        elif self.box_mode == "type":
            self._show_lines(["Type what you want; Enter sends it (as on the page). Esc closes."])
        else:
            self._show_lines([])

    def _show_lines(self, lines: list[str]) -> None:
        self.body.configure(text="\n".join(lines))
        self.box.update_idletasks()
        self._place()

    def _answer(self, question_id: str | None, value: Any) -> None:
        if value is OPEN_PAGE:
            self.open_page()
            return
        if question_id is not None:
            self.answer_question(question_id, value)
        self.showing = None

    # -- the pill (or the orb): a press, a drag, a release, at a point in Tk's units
    def _press_at(self, x_root: int, y_root: int) -> None:
        self._dragged = (x_root, y_root, False)
        self.previous = _user32().GetForegroundWindow()  # never this pill: it is not activated

    def _drag_to(self, x_root: int, y_root: int) -> None:
        if self._dragged is None:
            return
        x, y, _ = self._dragged
        if abs(x_root - x) + abs(y_root - y) > 4:
            self._dragged = (x, y, True)
            if self.orb is not None:  # the orb follows the pointer; its words and box follow it
                scale, half = self.orb.scale, self.orb.side // 2
                self.orb.move_to(round(x_root * scale) - half, round(y_root * scale) - half)
                self._place()
                return
            width, height = self.root.winfo_width(), self.root.winfo_height()
            corner_x = self.root.winfo_screenwidth() - width - 16
            corner_y = self.root.winfo_screenheight() - height - 64 - 40
            self.offset = (x_root - width // 2 - corner_x, y_root - height // 2 - corner_y)
            self._place()

    def _hover(self, inside: bool) -> None:
        self._hovering = inside
        self._capsule()

    def _capsule(self) -> None:
        """The words beside the orb: a few seconds after work starts, a question arrives or
        something fails, and while the pointer is on the orb. Shown and hidden by where they are
        placed, never by showing a window, which could take the keyboard."""
        if self.orb is None:
            return
        shown = self._hovering or time.monotonic() < self._shown_until
        if shown != self._capsule_shown:
            self._capsule_shown = shown
            self._place()
        if shown and not self._hovering:
            self.root.after(int(CAPSULE_S * 1000) + 50, self._capsule)

    def _animate(self) -> None:
        if self._animating or self.orb is None:
            return
        self._animating = True
        self.root.after(frame_ms(self.orb.state), self._frame)

    def _frame(self) -> None:
        orb = self.orb
        orb.level(self.model.level(orb.state))
        if self._away:
            self._animating = False  # nothing drawn while hidden; _hide_for_the_page restarts it
        elif orb.tick():
            self.root.after(frame_ms(self.orb.state), self._frame)
        else:
            self._animating = False  # still: no frames until the state changes

    def _release(self) -> None:
        if self._away:
            return
        dragged = self._dragged is not None and self._dragged[2]
        self._dragged = None
        if dragged:
            return
        if self.box_mode is not None:
            self._close_box()
        elif self.model.waiting() is not None:
            self._open_box("show")
        else:
            self.followed = None
            self._open_box("type")

    def _hide_for_the_page(self) -> None:
        """Out of sight while one of vesper's own pages is in front (the owner's word: the page
        already shows all of it), back when they leave it. The box closes without taking the
        keyboard anywhere: the owner is on the page now."""
        away = self.model.page_in_front()
        if away == self._away:
            return
        self._away = away
        if away and self.box_mode is not None:
            self.box_mode, self.showing = None, None
            self.box.withdraw()
        if self.orb is not None:
            self.orb.hide(away)
        self._place()
        if not away:
            self._animate()

    def _redraw(self) -> None:
        self._hide_for_the_page()
        if self.orb is not None:
            now = self.model.orb_state()
            if now != self.orb.state:
                if now in ("working", "question", "failed"):  # the words slide out for a while
                    self._shown_until = time.monotonic() + CAPSULE_S
                self.orb.set(now)
                self._capsule()
                self._animate()
        drawn = self.model.view()
        if drawn == self._drawn:
            return
        self._drawn = drawn
        self.text.configure(text=drawn[1], bg=drawn[0])
        self.root.update_idletasks()
        self._place()

    def _place(self) -> None:
        if self._away:  # the words wait where the orb's words always wait: off the screen
            self.root.geometry(f"+{OFF_SCREEN}+{OFF_SCREEN}")
            return
        width, height = self.root.winfo_reqwidth(), self.root.winfo_reqheight()
        if self.orb is not None:  # the words left of the orb, level with its middle; the box above
            left, top, right, bottom = self.orb.bounds()
            x, y = left - width - 6, (top + bottom) // 2 - height // 2
            hidden = f"+{OFF_SCREEN}+{OFF_SCREEN}"
            self.root.geometry(f"+{x}+{y}" if self._capsule_shown else hidden)
            anchor_right, anchor_top = right, top
        else:
            x = self.root.winfo_screenwidth() - width - 16
            y = self.root.winfo_screenheight() - height - 64 - 40  # above vesper voice's pill
            if self.offset is not None:
                x, y = x + self.offset[0], y + self.offset[1]
            self.root.geometry(f"+{x}+{y}")
            anchor_right, anchor_top = x + width, y
        if self.box_mode is not None:
            box_w, box_h = self.box.winfo_reqwidth(), self.box.winfo_reqheight()
            self.box.geometry(f"+{max(0, anchor_right - box_w)}+{max(0, anchor_top - box_h - 8)}")

    def _pump(self) -> None:
        if self.closing:
            self.root.quit()
            return
        changed = False
        while True:
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                break
            changed = self.model.feed(event) or changed
            if self.followed is not None and self.followed.feed(event):
                changed = True
        self._redraw()  # cheap when nothing changed; a finished request's words also expire
        if changed and (self.box_mode == "show" or (self.box_mode is None and self._asks_now())):
            self._follow_up()
        self.root.after(PUMP_MS, self._pump)

    def _asks_now(self) -> bool:
        """A question for the request this box sent opens the box by itself (without the
        focus): the person just asked for it. Others only turn the pill red."""
        question = self.model.waiting()
        return (
            question is not None and self.followed is not None
            and question.get("rid") == self.followed.request_id
        )  # fmt: skip

    def _follow_up(self) -> None:
        question = self.model.waiting()
        wanted = str(question.get("id")) if question is not None else None
        if question is None and self.followed is None:
            if self.box_mode == "show":  # answered (here or on the page), nothing else to say
                self._close_box()
            return
        if self.box_mode is None:
            self._open_box("show")
        elif wanted != self.showing or (wanted is None and self.followed is not None):
            self._render_box()  # a new question, or more of the followed request's answer
