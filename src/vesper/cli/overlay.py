"""The prompt window: what the hotkey and the tray open (Phase 4, deliverable 8).

A small window over whatever the person is doing: type a request, see the answer, close it with
Esc. It is the same front door as the prompt (``run_in_session``, ``entry_point = hotkey``):
the same gates, trace and wish list. Questions are put in the window: the gate's full plan with
Yes and No (a keyboard is there, so this surface may confirm what always asks, as the terminal
does), and the top three when two capabilities are too close.

**What you copied** is read once, when the window opens from the hotkey, never watched. It is
shown as one line (secrets masked by the redactor), and it goes into the request only while
"include what you copied" is ticked: the words typed, a blank line, then the copied text, exactly
as if it had been pasted into the prompt. Nothing is attached silently.

``compose`` and ``OverlayController`` hold the logic and are tested without a window;
``PromptWindow`` is the thin Tk view, run on the tray's main thread.
"""

import contextlib
import io
import queue
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MAX_CLIPBOARD_CHARS = 20_000  # a longer copy is refused, not cut: a cut copy misleads


@dataclass(frozen=True, slots=True)
class Copied:
    """What was on the clipboard when the window opened."""

    text: str
    preview: str  # one line, secrets masked
    too_long: bool

    @classmethod
    def of(cls, text: str | None) -> "Copied | None":
        text = (text or "").strip()
        if not text:
            return None
        from vesper.safety.redaction import Redactor

        first = Redactor().redact(text.splitlines()[0])
        preview = first[:80] + ("..." if len(first) > 80 or "\n" in text else "")
        return cls(text, preview, len(text) > MAX_CLIPBOARD_CHARS)


def compose(typed: str, copied: Copied | None, include: bool) -> tuple[str | None, str | None]:
    """(request, problem): the words typed, then the copied text when it is included."""
    typed = typed.strip()
    if not typed:
        return None, "type what you want first"
    if not include or copied is None:
        return typed, None
    if copied.too_long:
        return None, (
            f"what you copied is {len(copied.text):,} characters; the window takes up to "
            f"{MAX_CLIPBOARD_CHARS:,}. Untick it, or save it to a file and name the file"
        )
    return f"{typed}\n\n{copied.text}", None


_SINKS = threading.local()


class ThreadOutput(io.TextIOBase):
    """``sys.stdout`` for the tray: a thread that has a sink writes there, others to ``fallback``.

    The request path prints its report and streams a model's answer to ``sys.stdout``; in the
    tray those words belong in the window of the request that made them, and a job finishing on
    another thread must not land in it. Installed once by the tray.
    """

    def __init__(self, fallback: Any) -> None:
        self.fallback = fallback
        self._local = _SINKS  # shared, so stdout and stderr follow one ``to()``

    @contextlib.contextmanager
    def to(self, sink: Callable[[str], None]) -> Any:
        self._local.sink = sink
        try:
            yield
        finally:
            self._local.sink = None

    def write(self, text: str) -> int:
        sink = getattr(self._local, "sink", None)
        if sink is not None:
            sink(text)
        elif self.fallback is not None:
            self.fallback.write(text)
        return len(text)

    def flush(self) -> None:
        if getattr(self._local, "sink", None) is None and self.fallback is not None:
            self.fallback.flush()


class RequestRunner:
    """The one thread that owns the session and runs every request the tray is given.

    SQLite connections never cross threads, so the session is opened *on* this thread and every
    request (the window's, voice's) runs here, one at a time, with its own entry point, its own
    way of asking, and its own place for output (``ThreadOutput``). ``on_ready(session)`` runs
    once the session is open (the tray starts the job pool and the triggers there).
    """

    def __init__(
        self, open_session: Callable[[], Any], *, output: ThreadOutput | None = None,
        on_ready: Callable[[Any], Any] | None = None, run: Callable[..., Any] | None = None,
        report: Callable[[Any], None] | None = None,
    ) -> None:  # fmt: skip
        self._open = open_session
        self.output = output
        self.on_ready = on_ready
        self._run = run
        self._report = report
        self._queue: queue.Queue[Any] = queue.Queue()
        self.ready = threading.Event()
        self.session: Any = None
        self.started: Any = None  # what on_ready returned (the tray's pool and triggers)
        self.error: str | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> "RequestRunner":
        self._thread = threading.Thread(target=self._serve, name="vesper-requests", daemon=True)
        self._thread.start()
        return self

    def _serve(self) -> None:
        try:
            with self._open() as session:
                self.session = session
                if self.on_ready is not None:
                    self.started = self.on_ready(session)
                self.ready.set()
                while (item := self._queue.get()) is not None:
                    self._one(session, *item)
        except Exception as error:  # noqa: BLE001 - reported by the tray; nothing runs without it
            self.error = f"{type(error).__name__}: {error}"
            self.ready.set()

    def _one(self, session: Any, text: str, entry_point: str, confirm: Any, chooser: Any,
             sink: Callable[[str], None], done: Callable[[Any], None],
             on_text: Callable[[str], None] | None = None,
             pasted: tuple[str, ...] = ()) -> None:  # fmt: skip
        outcome = None
        routed = self.output.to(sink) if self.output is not None else contextlib.nullcontext()
        try:
            with routed:
                run = self._runner()
                extra: dict[str, Any] = {}
                if on_text is not None:
                    extra["answerer"] = _answerer(session, on_text)
                if pasted:  # W02: what was copied, known as such (core/provenance.py)
                    extra["pasted"] = pasted
                outcome = run(session, text, confirm=confirm, disambiguator=chooser,
                              entry_point=entry_point, **extra)  # fmt: skip
                self._reporter()(outcome)
        except Exception as error:  # noqa: BLE001 - one request failing never stops the thread
            sink(f"\nerror: {type(error).__name__}: {error}\n")
        finally:
            done(outcome)

    def _runner(self) -> Callable[..., Any]:
        if self._run is None:
            from vesper.cli.request import run_in_session

            self._run = run_in_session
        return self._run

    def _reporter(self) -> Callable[[Any], None]:
        if self._report is None:
            from types import SimpleNamespace

            from vesper.cli.request import _report

            self._report = lambda outcome: _report(
                outcome, SimpleNamespace(dry_run=False, out=None, yes=False, text=[])
            )
        return self._report

    def submit(self, text: str, *, entry_point: str, confirm: Any, chooser: Any,
               sink: Callable[[str], None], done: Callable[[Any], None],
               on_text: Callable[[str], None] | None = None,
               pasted: tuple[str, ...] = ()) -> None:  # fmt: skip
        """``on_text`` also takes a model's answer as it streams (said as it is written);
        ``pasted`` is what the window knows was copied into ``text``."""
        self._queue.put((text, entry_point, confirm, chooser, sink, done, on_text, pasted))

    def run_and_wait(self, text: str, *, entry_point: str, confirm: Any, chooser: Any,
                     sink: Callable[[str], None], timeout: float = 3600.0,
                     on_text: Callable[[str], None] | None = None) -> Any:  # fmt: skip
        """For a caller on another thread that needs the outcome (voice)."""
        finished = threading.Event()
        box: list[Any] = [None]

        def done(outcome: Any) -> None:
            box[0] = outcome
            finished.set()

        self.submit(text, entry_point=entry_point, confirm=confirm, chooser=chooser, sink=sink,
                    done=done, on_text=on_text)  # fmt: skip
        finished.wait(timeout)
        return box[0]

    def stop(self, timeout: float = 5.0) -> None:
        self._queue.put(None)
        if self._thread is not None:
            self._thread.join(timeout)


def _answerer(session: Any, on_text: Callable[[str], None]) -> Any:
    """The session's model path, its answer printed (to the request's sink) and handed to
    ``on_text`` as it streams."""
    from vesper.cli.ask import _print_piece
    from vesper.cli.session import model_answerer

    def both(piece: str) -> None:
        _print_piece(piece)
        on_text(piece)

    return model_answerer(session, both)


class OverlayController:
    """What the window does with a typed line: compose it, hand it to the runner, one at a time.

    ``show(text)`` appends to the window from any thread; ``confirm`` and ``chooser`` put the
    questions in the window (``WindowConfirm``, ``WindowChooser``).
    """

    def __init__(self, runner: Any, *, show: Callable[[str], None], confirm: Any,
                 chooser: Any) -> None:  # fmt: skip
        self.runner = runner
        self.show = show
        self.confirm = confirm
        self.chooser = chooser
        self.busy = threading.Event()
        self.last_trace: str | None = None

    def submit(self, typed: str, copied: Copied | None, include: bool) -> str | None:
        """Hand the request over; a problem string when it cannot go."""
        if self.busy.is_set():
            return "still working on the last request"
        text, problem = compose(typed, copied, include)
        if problem:
            return problem
        self.busy.set()
        # W02: the copied text is material, known as such, not only by the blank line before it.
        pasted = (copied.text,) if include and copied is not None and copied.text.strip() else ()
        self.runner.submit(text, entry_point="hotkey", confirm=self.confirm,
                           chooser=self.chooser, sink=self.show, done=self._done,
                           pasted=pasted)  # fmt: skip
        return None

    def _done(self, outcome: Any) -> None:
        if outcome is not None:
            self.last_trace = outcome.trace_id
        self.busy.clear()
        self.show("\n")


class Asker:
    """Puts one question to the UI thread and waits for the answer (worker side)."""

    def __init__(self, post: Callable[[Callable[[], None]], None]) -> None:
        self.post = post  # runs a function on the UI thread

    def ask(self, build: Callable[[Callable[[Any], None]], None], timeout: float = 600.0) -> Any:
        answered = threading.Event()
        box: list[Any] = [None]

        def answer(value: Any) -> None:
            box[0] = value
            answered.set()

        self.post(lambda: build(answer))
        return box[0] if answered.wait(timeout) else None  # no answer in 10 minutes: declined


# ------------------------------------------------------------------ the Tk view
class PromptWindow:
    """The window itself. Built on the tray's main thread; ``open`` is called there too."""

    def __init__(self, root: Any, controller_factory: Callable[["PromptWindow"], Any]) -> None:
        import tkinter as tk
        from tkinter import ttk

        self.tk, self.ttk = tk, ttk
        self.root = root
        self.inbox: queue.Queue[Callable[[], None]] = queue.Queue()
        self.window = tk.Toplevel(root)
        self.window.title("vesper")
        self.window.attributes("-topmost", True)
        self.window.protocol("WM_DELETE_WINDOW", self.hide)
        self.window.bind("<Escape>", lambda _: self.hide())
        frame = ttk.Frame(self.window, padding=8)
        frame.pack(fill="both", expand=True)
        self.include = tk.BooleanVar(value=False)
        self.copied_line = ttk.Checkbutton(frame, variable=self.include)
        self.copied_line.pack(anchor="w")
        # Named files are looked for here, as at the prompt; a name not found is a question.
        ttk.Label(frame, text=f"a file named without its folder is looked for in {Path.cwd()}",
                  foreground="gray").pack(anchor="w")  # fmt: skip
        self.entry = ttk.Entry(frame, width=90)
        self.entry.pack(fill="x", pady=(4, 6))
        self.entry.bind("<Return>", lambda _: self._submit())
        self.output = tk.Text(frame, height=16, width=90, wrap="word", state="disabled")
        self.output.pack(fill="both", expand=True)
        self.copied: Copied | None = None
        self.controller = controller_factory(self)
        self.window.withdraw()
        self._pump()

    # -- called on the UI thread
    def open(self, *, with_clipboard: bool) -> None:
        self.copied = None
        if with_clipboard:
            with contextlib.suppress(Exception):  # an empty or non-text clipboard is nothing
                self.copied = Copied.of(self.root.clipboard_get())
        if self.copied is not None:
            self.copied_line.configure(
                text=f"include what you copied ({len(self.copied.text):,} characters): "
                f"{self.copied.preview}", state="normal",
            )  # fmt: skip
            self.include.set(True)
        else:
            self.copied_line.configure(text="nothing copied to include", state="disabled")
            self.include.set(False)
        self.window.deiconify()
        self.window.lift()
        self.entry.focus_force()

    def hide(self) -> None:
        self.window.withdraw()

    def _submit(self) -> None:
        typed = self.entry.get()
        problem = self.controller.submit(typed, self.copied, self.include.get())
        if problem:
            self._append(f"{problem}\n")
            return
        self._append(f"> {typed.strip()}\n")
        self.entry.delete(0, "end")

    def _append(self, text: str) -> None:
        self.output.configure(state="normal")
        self.output.insert("end", text)
        self.output.see("end")
        self.output.configure(state="disabled")

    def _pump(self) -> None:
        while True:
            try:
                self.inbox.get_nowait()()
            except queue.Empty:
                break
        self.root.after(50, self._pump)

    # -- called from any thread
    def post(self, function: Callable[[], None]) -> None:
        self.inbox.put(function)

    def show(self, text: str) -> None:
        self.post(lambda: self._append(text))

    # -- questions, built on the UI thread
    def confirm_dialog(self, gate: Any, answer: Callable[[Any], None]) -> None:
        from vesper.cli.request import print_gate

        buffer = io.StringIO()
        print_gate(gate, file=buffer)
        self._dialog(buffer.getvalue(), [("Go ahead", True), ("No", False)], answer)

    def choose_dialog(self, shortlist: list[Any], answer: Callable[[Any], None]) -> None:
        options = [(f"{m.spec.id}  ({m.score:.2f})", m) for m in shortlist]
        self._dialog("That could mean more than one thing:", [*options, ("None of these", None)],
                     answer)  # fmt: skip

    def _dialog(self, text: str, buttons: list[tuple[str, Any]], answer: Callable) -> None:
        tk, ttk = self.tk, self.ttk
        dialog = tk.Toplevel(self.window)
        dialog.title("vesper asks")
        dialog.attributes("-topmost", True)
        dialog.transient(self.window)
        done = [False]

        def pick(value: Any) -> None:
            if not done[0]:
                done[0] = True
                answer(value)
            dialog.destroy()

        dialog.protocol("WM_DELETE_WINDOW", lambda: pick(None))
        dialog.bind("<Escape>", lambda _: pick(None))
        ttk.Label(dialog, text=text, justify="left", padding=10, wraplength=640).pack(anchor="w")
        row = ttk.Frame(dialog, padding=(10, 0, 10, 10))
        row.pack(fill="x")
        for label, value in buttons:
            ttk.Button(row, text=label, command=lambda v=value: pick(v)).pack(side="left", padx=4)
        dialog.grab_set()
        dialog.focus_force()


class WindowConfirm:
    """The gate's question in the window (worker side). None when nobody answers."""

    def __init__(self, window: PromptWindow) -> None:
        self.asker = Asker(window.post)
        self.window = window

    def __call__(self, gate: Any) -> bool | None:
        return self.asker.ask(lambda answer: self.window.confirm_dialog(gate, answer))


class WindowChooser:
    """Two capabilities too close: the person picks in the window (worker side)."""

    def __init__(self, window: PromptWindow) -> None:
        from vesper.core.enums import ResolutionPath

        self.asker = Asker(window.post)
        self.window = window
        self.path = ResolutionPath.CLARIFY

    def choose(self, text: str, candidates: Any) -> Any:
        shortlist = list(candidates[:3])
        return self.asker.ask(lambda answer: self.window.choose_dialog(shortlist, answer))


def install_thread_output() -> ThreadOutput:
    """Route ``sys.stdout`` and ``sys.stderr`` per thread (the tray calls this once): a
    request's report, its trace id and a streamed answer all land in its window."""
    if not isinstance(sys.stderr, ThreadOutput):
        sys.stderr = ThreadOutput(sys.stderr)
    if isinstance(sys.stdout, ThreadOutput):
        return sys.stdout
    routed = ThreadOutput(sys.stdout)
    sys.stdout = routed
    return routed
