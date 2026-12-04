"""Conversation mode: wake once, then keep listening, working, and talking (2026-10-03).

The owner's request: "I call it once and it keeps hearing my instructions one by one; while it
does a task I can give another, it notes it and talks to me; tasks run in parallel; if I say
wait it holds." This module is that loop. Every device is injected (frames, wake word,
transcriber, speaker), and so is the request path, so the tests never touch a microphone,
speakers or a real application.

**The listener** (one thread) sleeps on the wake word. Once woken it stays awake: each
utterance is a task, a control phrase, or the answer to a question a task is asking. It goes
back to sleep after ``idle_s`` with nothing said, or on "go to sleep" / "stop listening".

**Tasks** (``TaskRunner``, ``workers`` threads, two by default) run in parallel. Each worker
holds its own vesper session (SQLite connections never cross threads). A task is one thing
said: it is split into ordered steps (``core/multitask.py``), and each step is an ordinary
request through ``run_request`` (traced, gated, the wish list), one after another. A step that
does not succeed stops the rest of its task: later steps usually depend on it ("open excel"
before "select a blank workbook"), and the person is told.

**Control phrases** (rules, whole utterance): "wait" / "hold on" / "pause" holds the newest
active task after its current step (a step in flight is not torn in half); "continue" /
"resume" releases it; "cancel" / "stop" / "never mind" drops it; "what are you doing" reports;
"... all" / "... everything" applies to every task.

**Ratings** (2026-10-18, ``core/feedback.py``): "good answer", "thumbs down", "that was wrong"
said whole rate the conversation's newest request (within ten minutes), through the front door's
``rate``; never while a task is still running, so a rating is never pinned on the wrong answer.

**Speech** goes through one queue (``SpeechQueue``), so replies never talk over each other;
while vesper speaks, the microphone's blocks are dropped (it never hears itself). "cancel" and
"go to sleep" also clear whatever is still queued but not yet spoken (``SpeechQueue.interrupt``):
the person is not held through a now-stale backlog of status lines. **Interrupting a sentence in
progress** (declined on 2026-10-03 until it could be measured; built 2026-10-16 as feature 4,
``BargeIn``, off unless the owner runs ``vesper voice interrupt on``): while vesper speaks, the
microphone's sound has vesper's own voice taken out (``core/echo.py``) and goes to ``BargeIn``
instead of being dropped; only the owner's voice (their voiceprint, against vesper's own) stops
it, at once (``SpeechQueue.stop_now``). Measured on synthetic speech in a simulated room
(``eval/barge_bench.py``): vesper never interrupted itself; the owner stopped it in 30 of 48
tries. The owner's own room and speakers are theirs to try before relying on it.

**Questions** a task asks (the confirmation gate's "Go ahead?", which of two capabilities)
go through ``QuestionBox``: spoken, and the next thing the person says answers them instead of
becoming a new task. One question at a time.

Unchanged from ``vesper voice`` (and enforced by the gate, not here): audio is never stored or
sent; a spoken yes never confirms what always asks (IRREVERSIBLE, ALWAYS_CONFIRM); every spoken
action is read back and asked about.
"""

import collections
import contextlib
import itertools
import queue
import re
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from typing import Any

from vesper.core import capture as capturing
from vesper.core import corrections, feedback, languages, spokenwords, voiceturns
from vesper.core.speech import clean_for_speech
from vesper.core.voice import (
    END_SILENCE_MS,
    HOLD_MS,
    MAX_UTTERANCE_MS,
    READ_BACK_BELOW,
    TURN_AFTER_MS,
    TURN_DONE,
    TURN_WAIT_MS,
    WAKE_THRESHOLD,
    Endpoint,
    NoiseFloor,
    endpoint,
    hold_for_more,
    number,
    quiet_waited,
    spoken_id,
    spoken_reply,
    spoken_result,
    strip_wake_word,
    triggered,
    tuned_silence,
    utterance,
    yes_or_no,
)

IDLE_S = 120.0  # awake and nothing said this long: back to sleep
LISTEN_WINDOW_MS = 4000  # one listening window while awake; the idle clock keeps running
ANSWER_TIMEOUT_S = 45.0  # a question unanswered this long counts as no
ECHO_TAIL_S = 0.35  # after vesper stops speaking, the room still carries its voice briefly
WORKERS = 2
FRAME_MS = 80
PRE_ROLL = 4  # frames kept from just before a phrase starts (320 ms), so its first word is whole
# Quiet that ends a phrase while asleep, before the wake word is heard in it. Once the wake word
# has fired, the phrase is a request and ends as an awake utterance does (end_silence_ms), so
# "hey vesper, find a paper [pause] about transformers" is not cut at the pause (2026-10-10).
END_GAP_MS = 560
MAX_PHRASE_MS = MAX_UTTERANCE_MS  # a phrase with the wake word in it is a request
SPOT_MAX_MS = 3500  # a phrase this short is checked by speech-to-text for "vesper" while asleep
# How much of a phrase's start is heard to check for the wake word (2026-10-16): enough for
# "okay vesper" after the pre-roll. A longer phrase is checked as soon as it is this long, so
# "vesper, find me a paper about ..." in one breath wakes vesper (it used to be dropped unseen:
# only phrases up to SPOT_MAX_MS were ever checked).
HEAD_MS = 2000
# Step outcomes after which the task goes on to its next step.
# recovered (W03): the step's change was made before an interruption, and is in place
ON_IT = "On it."
ON_IT_MORE = "On it, alongside the rest."
ACKNOWLEDGING = frozenset(
    (ON_IT, ON_IT_MORE, languages.phrase("on_it", "te", ON_IT),
     languages.phrase("on_it_more", "te", ON_IT_MORE))
)  # fmt: skip
CORRECT_WITHIN_S = 120.0  # "make that nine" this long after a task ended still means that task
MAX_CORRECTIONS = 3  # one step, however many times it is corrected
GOES_ON = frozenset({"executed", "answered", "queued", "nothing_to_do", "dry_run", "recovered"})

_TRIM = re.compile(r"[^a-z' ]+")
_SLEEP = re.compile(
    r"^(?:ok(?:ay)? |thanks? |thank you )?(?:vesper )?(?:stop listening|go to sleep|sleep now|"
    r"that'?s all|that is all|bye|goodbye|good night|you can stop listening|dismissed)\b"
)
_PAUSE = re.compile(
    r"^(?:wait|hold on|hold it|hold that|hang on|pause|one (?:second|moment|sec))"
    r"(?: (?:that|it|this|all|everything|please|a second|a moment|a sec))*$"
)
_RESUME = re.compile(r"^(?:continue|resume|go on|carry on|keep going|unpause|you can continue)"
                     r"(?: (?:that|it|this|all|everything|please))*$")  # fmt: skip
_CANCEL = re.compile(r"^(?:cancel|stop|abort|never ?mind|forget (?:it|that)|drop (?:it|that))"
                     r"(?: (?:that|it|this|all|everything|please|the task))*$")  # fmt: skip
_STATUS = re.compile(
    r"^(?:what are you doing|what'?s happening|status|what'?s left|"
    r"are you (?:done|finished|still working)|how(?:'s| is) it going)\b"
)
# "What happened while I was away" — distinct from _STATUS, which is about a task running
# right now. The owner's "it should feel like Jarvis" list, 2026-10-03.
_BRIEFING = re.compile(
    r"^(?:give me (?:a |the )?briefing|what(?:'s| is) (?:the )?brief(?:ing)?|"
    r"any updates|catch me up|what did i miss|brief me)\b"
)
_EVERY = re.compile(r"\b(?:all|everything)\b")
# "okay", "thanks": an acknowledgement, never a task (the owner, 2026-10-03: "it thinks okay is a
# command"). With no question waiting, nothing is run and nothing is said back.
_ACK = re.compile(
    r"^(?:(?:ok|okay|okey|alright|all right|thanks|thank you(?: very much| so much)?|cool|great|"
    r"nice|good|perfect|fine|got it|understood|yeah|yes|no|sure|right|awesome|wow)"
    r"(?: (?:vesper|then|thanks|thank you))*)$"
)


def acknowledgement(text: str) -> bool:
    return bool(_ACK.match(normal(text)))


def normal(text: str) -> str:
    return " ".join(_TRIM.sub(" ", text.lower()).split())


def control_of(text: str) -> str | None:
    """ "sleep", "pause", "resume", "cancel", "status", or None for a task."""
    said = normal(text)
    for name, pattern in (("sleep", _SLEEP), ("pause", _PAUSE), ("resume", _RESUME),
                          ("cancel", _CANCEL), ("status", _STATUS),
                          ("briefing", _BRIEFING)):  # fmt: skip
        if pattern.match(said):
            return name
    return None


# ------------------------------------------------------------------ speaking
class SpeechQueue:
    """One voice: lines are spoken in order on one thread. ``busy()`` is true while it speaks
    and for ``ECHO_TAIL_S`` after, so the listener can drop what the microphone heard of it."""

    def __init__(self, speaker: Any, *, background: bool = True,
                 echo_tail_s: float = ECHO_TAIL_S) -> None:  # fmt: skip
        self.speaker = speaker
        self.echo_tail_s = echo_tail_s
        self._lines: queue.Queue[tuple[str, threading.Event, bool] | None] = queue.Queue()
        self._speaking = threading.Event()
        self._quiet_since = 0.0
        self.said: list[str] = []
        self._awaiting: collections.deque[voiceturns.Turn] = collections.deque()
        self._background = background
        self._thread: threading.Thread | None = None
        if background:
            self._thread = threading.Thread(target=self._run, name="vesper-speech", daemon=True)
            self._thread.start()

    def say(self, text: str, *, show: bool = True) -> threading.Event:
        """Queue a line; the event is set once it has been spoken. ``show=False``: a line already
        on the screen (an answer said as it streams, ``SpokenStream``), spoken by a speaker that
        also shows what it says (the page's) through its ``speak`` alone."""
        done = threading.Event()
        line = clean_for_speech(text)
        if not line:
            done.set()
            return done
        if self._background:
            self._lines.put((line, done, show))
        else:
            self._speak(line, show)
            done.set()
        return done

    def say_and_wait(self, text: str, timeout: float = 60.0) -> None:
        self.say(text).wait(timeout)

    def busy(self) -> bool:
        return (
            self._speaking.is_set()
            or (time.monotonic() - self._quiet_since < self.echo_tail_s)
            or not self._lines.empty()
        )

    def awaits(self, turn: voiceturns.Turn) -> None:
        """The next line said after an acknowledgement is this turn's first useful audio."""
        self._awaiting.append(turn)

    def _speak(self, line: str, show: bool = True) -> None:
        self._speaking.set()
        started = time.monotonic()
        turn = None
        if self._awaiting:
            if line in ACKNOWLEDGING:
                self._awaiting[-1].acknowledged(started)
            else:
                turn = self._awaiting.popleft()
        try:
            self.said.append(line)
            speak = self.speaker.say if show else getattr(self.speaker, "speak", self.speaker.say)
            speak(line)
        finally:
            self._quiet_since = time.monotonic()
            self._speaking.clear()
            if turn is not None:  # the chosen voice says how long its first sound took
                last = getattr(self.speaker, "last", None)
                extra = last.get("first_audio_ms", 0.0) if isinstance(last, dict) else 0.0
                turn.sounded(started, extra)

    def _run(self) -> None:
        while (item := self._lines.get()) is not None:
            line, done, show = item
            try:
                self._speak(line, show)
            except Exception:  # noqa: BLE001 - a voice that fails must not stop the others
                self._quiet_since = time.monotonic()
            finally:
                done.set()

    def close(self) -> None:
        if self._thread is not None:
            self._lines.put(None)
            self._thread.join(5.0)

    def stop_now(self) -> int:
        """Silence vesper at once (feature 4, the owner interrupting): the queued lines are
        dropped and the one being said is stopped mid-sentence (``VoiceSpeaker.stop``, or today's
        SAPI process ended). Returns how many queued lines were dropped."""
        dropped = self.interrupt()
        stop = getattr(self.speaker, "stop", None)
        if stop is not None and self._speaking.is_set():
            stop()
        return dropped

    def interrupt(self) -> int:
        """Drop every queued line not yet started speaking; returns how many.

        The line already in progress finishes on its own — SAPI's ``Speak()`` has no cancel
        of its own (``core/speech.Speaker``), so a half-said sentence is not attempted. What
        this buys: when several lines are queued (a few tasks reporting at once), the person
        is not held through all of them once something clears the backlog.
        """
        dropped = 0
        while self._awaiting:  # what will now never be said: its turn is written as it stands
            self._awaiting.popleft().flush()
        while True:
            try:
                item = self._lines.get_nowait()
            except queue.Empty:
                return dropped
            if item is None:  # close() was called too: put its sentinel back, never swallow it
                self._lines.put(None)
                return dropped
            _, done, _ = item
            done.set()  # a say_and_wait() caller must not hang on a line that will never speak
            dropped += 1


class SpokenStream:
    """A model's answer said sentence by sentence while it is still being written (2026-10-16,
    feature 2, the owner: "speak while it thinks"). ``feed`` takes the answer's pieces as they
    stream (the cascade's ``on_text``); each sentence goes to ``say`` the moment the next one
    has begun, so the person hears the first sentence while the model writes the second.
    ``finish`` says what is left.

    What is said is exactly what is shown: the cascade fails over before the first word only
    (``core/cascade.run_cascade``), so a streamed sentence is never replaced by another model's
    answer. Not said: a grounded answer's source list (``STOP_AT``), citation marks (``[2]``),
    and anything past ``limit`` characters (whole sentences only; then "The rest is on screen.").
    A sentence is not cut after an abbreviation or an initial, nor inside a code block."""

    # core/grounded.render's and core/factual.render's footers: shown, never read out
    STOP_AT = ("\nFrom your files:", "\nFrom trusted sources:")
    _END = re.compile(
        r"[.!?][\"')\]]*\s+(?=\S)"  # a sentence's end, once the next has begun
        r"|\n\s*\n"  # a paragraph
        r"|\n(?=\s*(?:[-*+•]|\d{1,2}[.)])\s)"  # a list item
    )
    _CITATION = re.compile(r"\s?\[\d{1,2}\]")
    _BULLET = re.compile(r"^(?:[-*+•]|\d{1,2}[.)])\s+")
    _ABBREVIATIONS = frozenset(("mr", "mrs", "ms", "dr", "prof", "st", "vs", "etc", "e.g", "i.e",
                                "approx", "no", "fig", "inc", "ltd", "jr", "sr"))  # fmt: skip
    REST = "The rest is on screen."

    def __init__(self, say: Callable[[str], Any], *, limit: int = 400) -> None:
        self._say = say
        self.limit = limit
        self._text = ""
        self._start = 0
        self._chars = 0
        self._closed = False  # past the source list or the limit: nothing more is said
        self._cut_short = False
        self.parts: list[str] = []
        self.first_at: float | None = None  # monotonic time the first sentence was handed on
        self._lock = threading.Lock()

    @property
    def said(self) -> bool:
        return bool(self.parts)

    def feed(self, piece: str) -> None:
        with self._lock:
            self._text += piece
            self._emit(final=False)

    def finish(self) -> None:
        with self._lock:
            self._emit(final=True)
            if self._cut_short:
                self._cut_short = False
                self._say(self.REST)

    def _emit(self, *, final: bool) -> None:
        if self._closed:
            return
        text = self._text
        found = [i for i in (text.find(mark, self._start) for mark in self.STOP_AT) if i >= 0]
        speech_ends = min(found) if found else len(text)
        while not self._closed and (cut := self._next_end(text, speech_ends)) is not None:
            self._utter(text[self._start : cut])
            self._start = cut
        if self._closed:
            return
        if found:
            self._utter(text[self._start : speech_ends])
            self._start = speech_ends
            self._closed = True
        elif final:
            self._utter(text[self._start :])
            self._start = len(text)

    def _next_end(self, text: str, end: int) -> int | None:
        for match in self._END.finditer(text, self._start, end):
            if text.count("```", 0, match.start()) % 2:
                continue  # inside a code block: wait for it to close
            before = text[self._start : match.start()].rstrip()
            word = before.rsplit(None, 1)[-1].rstrip(".!?\"')]").lower() if before else ""
            if match.group(0)[0] in ".!?" and (word in self._ABBREVIATIONS or len(word) == 1):
                continue
            return match.end()
        return None

    def _utter(self, part: str) -> None:
        line = " ".join(self._CITATION.sub("", part).split())
        line = self._BULLET.sub("", line)  # a list item is said without its marker
        if not any(ch.isalnum() for ch in line):
            return
        if self.parts and self._chars + len(line) > self.limit:
            self._closed = True
            self._cut_short = True
            return
        self._chars += len(line)
        self.parts.append(line)
        if self.first_at is None:
            self.first_at = time.monotonic()
        self._say(line)


# ------------------------------------------------------------------ asking
class QuestionBox:
    """A task's question to the person, answered by the next thing they say. One at a time."""

    def __init__(self, say_and_wait: Callable[[str], None]) -> None:
        self._say = say_and_wait
        self._one = threading.Lock()
        self._pending: dict[str, Any] | None = None
        self._guard = threading.Lock()

    @property
    def waiting(self) -> bool:
        return self._pending is not None

    @property
    def asked_by(self) -> int | None:
        """The thread whose question is waiting: a correction belongs to its task and no other."""
        slot = self._pending
        return slot["asker"] if slot is not None else None

    @property
    def choosing(self) -> bool:
        """The waiting question offers a list: "make that 2" picks from it, and changes nothing."""
        slot = self._pending
        return slot is not None and slot["choice"]

    def ask(self, question: str, timeout: float = ANSWER_TIMEOUT_S, *,
            choice: bool = False) -> str | None:  # fmt: skip
        with self._one:  # another task's question waits its turn
            slot: dict[str, Any] = {"answered": threading.Event(), "text": None, "choice": choice,
                                    "asker": threading.get_ident()}  # fmt: skip
            with self._guard:
                self._pending = slot
            try:
                self._say(question)
                slot["answered"].wait(timeout)
                return slot["text"]
            finally:
                with self._guard:
                    self._pending = None

    def answer(self, text: str) -> bool:
        """Deliver what was said to the waiting question; False when none is waiting."""
        with self._guard:
            slot = self._pending
            if slot is None or slot["answered"].is_set():
                return False
            slot["text"] = text
            slot["answered"].set()
            return True

    def ask_yes_no(self, question: str, tries: int = 2) -> bool:
        """Anything but a clear yes, twice (or silence), is a no."""
        for _ in range(tries):
            heard = self.ask(question)
            if heard is None:
                return False
            answer = yes_or_no(heard)
            if answer is not None:
                return answer
            question = "Please say yes or no."
        return False


class ConversationConfirm:
    """The gate's question, asked in the conversation for one step. Never for what always asks
    (the gate declines that for a spoken entry point before asking)."""

    def __init__(self, box: QuestionBox, step: str, show: Callable[[Any], None] | None = None,
                 heard_checked: bool = False) -> None:  # fmt: skip
        self.box = box
        self.step = step
        self.show = show
        self.heard_checked = heard_checked

    def __call__(self, gate: Any) -> bool | None:
        if gate.always:
            return None
        if self.show is not None:
            self.show(gate)
        from vesper.safety.confirm import SPOKEN_REASON

        heard = "" if self.heard_checked else f"For '{self.step}': "
        return self.box.ask_yes_no(f"{heard}{spoken_plan(gate, SPOKEN_REASON)} Go ahead?")


def spoken_plan(gate: Any, spoken_reason: str = "") -> str:
    """The gate's plan in one spoken sentence: what will be done (the first thing pressed,
    typed or opened, as the screen shows it), why it asks, and whether it can be undone."""
    acts = list(getattr(gate, "acts", ()) or getattr(gate, "opens", ()))
    what = acts[0] if acts else f"that runs {spoken_id(gate.capability)}"
    more = f", and {len(acts) - 1} more" if len(acts) > 1 else ""
    others = [reason for reason in gate.reasons if reason != spoken_reason]
    why = f"; it asks first: {others[0]}" if others and not acts else ""
    changes = bool(acts) or "your files" in " ".join(others)
    undo = (" It can be undone." if gate.reversible else " It cannot be undone.") if (
        changes) else ""  # fmt: skip
    return f"{what}{more}{why}.{undo}"


class ConversationChooser:
    """Two capabilities too close to call: the top three read out, a number said back."""

    def __init__(self, box: QuestionBox) -> None:
        from vesper.core.enums import ResolutionPath

        self.box = box
        self.path = ResolutionPath.CLARIFY

    def choose(self, text: str, candidates: Any) -> Any:
        shortlist = list(candidates[:3])
        options = "; ".join(f"{i}, {spoken_id(m.spec.id)}" for i, m in enumerate(shortlist, 1))
        heard = self.box.ask(f"For '{text}', which one: {options}?", choice=True)
        if heard is None or yes_or_no(heard) is False:
            return None
        picked = number(heard, len(shortlist))
        return shortlist[picked - 1] if picked is not None else None


# ------------------------------------------------------------------ tasks
@dataclass(slots=True)
class Task:
    id: int
    words: str
    unsure: bool = False  # heard with low confidence: read back before anything is done
    heard: dict[str, Any] | None = None  # how the words were cut from the sound (numbers only)
    steps: list[str] = field(default_factory=list)
    index: int = 0
    state: str = "queued"  # queued | running | paused | done | stopped | cancelled
    note: str = ""
    go: threading.Event = field(default_factory=threading.Event)
    cancelled: bool = False
    # The step's answer was said as it streamed (``SpokenStream``): not said again after it.
    streamed: bool = False
    language: str = "en"  # the language it was said in (W12)
    revised: str = ""  # the words a correction made of the step being asked about
    corrected: int = 0
    outcome: Any = None  # the last step's: what a later correction can change
    last_step: str = ""
    finished_at: float = 0.0
    turn: voiceturns.Turn | None = None

    def __post_init__(self) -> None:
        self.go.set()

    @property
    def finished(self) -> bool:
        return self.state in ("done", "stopped", "cancelled")

    def current(self) -> str:
        """The words of what is being done or asked about now."""
        return self.steps[self.index] if self.steps else self.words

    def describe(self) -> str:
        if len(self.steps) > 1 and self.state in ("running", "paused"):
            return f"{self.steps[self.index]} (step {self.index + 1} of {len(self.steps)})"
        return self.words


def step_reply(step: str, outcome: Any) -> str:
    """What is said after one step: short; the screen shows the rest."""
    if outcome is None:
        return f"I could not finish '{step}'."
    status = outcome.status
    if getattr(outcome, "reply", None):
        return spoken_reply(outcome)  # the model's own sentence
    if status == "executed":
        said = spoken_result(getattr(getattr(outcome, "execution", None), "result", None))
        return said or f"Done: {step}."
    if status in ("answered", "needs_input", "ambiguous", "queued", "blocked"):
        return spoken_reply(outcome)
    if status == "declined":
        if getattr(getattr(outcome, "gate", None), "always", False):
            # Not a no the person gave: it waits for a typed yes, and they must be told (W12).
            return f"I did not do '{step}': {spoken_reply(outcome)}"
        return f"Skipped: {step}."
    if status in ("no_capability", "unavailable"):
        return f"I can't do '{step}' yet; it's on the wish list."
    if status == "failed":
        return f"'{step}' did not work; the reason is on screen."
    return spoken_reply(outcome)


class TaskRunner:
    """Workers that run tasks in parallel, each with its own vesper session.

    ``open_session()`` is a context manager giving a worker its session; ``run_step(session,
    step, task)`` runs one step and returns the request's outcome; ``split(session, words)``
    returns the ordered steps (``core/multitask.split``); ``say`` speaks; ``ask_yes_no`` reads a
    low-confidence task back; ``on_change(tasks)`` shows the state (the indicator)."""

    def __init__(
        self, open_session: Callable[[], AbstractContextManager[Any]],
        run_step: Callable[[Any, str, Task], Any], *, say: Callable[[str], Any],
        split: Callable[[Any, str], list[str]], ask_yes_no: Callable[[str], bool] | None = None,
        workers: int = WORKERS, on_change: Callable[[list[Task]], None] | None = None,
        on_ready: Callable[[Any, int], None] | None = None,
    ) -> None:  # fmt: skip
        self._open = open_session
        self._run_step = run_step
        self._say = say
        self._split = split
        self._ask = ask_yes_no
        self._on_change = on_change
        self._on_ready = on_ready
        self._queue: queue.Queue[Task | None] = queue.Queue()
        self._running_on: dict[int, Task] = {}  # the worker thread each running task is on
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self._opening = threading.Lock()
        self.tasks: list[Task] = []
        self.ready = threading.Event()
        self.errors: list[str] = []
        self._threads = [
            threading.Thread(target=self._work, args=(n,), name=f"vesper-task-{n}", daemon=True)
            for n in range(workers)
        ]
        self._started = 0

    def start(self) -> "TaskRunner":
        for thread in self._threads:
            thread.start()
        return self

    # -- the listener's side
    def submit(self, words: str, *, unsure: bool = False, heard: dict[str, Any] | None = None,
               language: str = "en", turn: voiceturns.Turn | None = None) -> Task:  # fmt: skip
        task = Task(next(self._ids), words, unsure, heard, language=language, turn=turn)
        with self._lock:
            self.tasks.append(task)
        self._queue.put(task)
        self._changed()
        return task

    def active(self) -> list[Task]:
        with self._lock:
            return [t for t in self.tasks if not t.finished]

    def task_on(self, thread: int | None) -> Task | None:
        with self._lock:
            return self._running_on.get(thread) if thread is not None else None

    def revise_waiting(self, correct: Callable[[str], Any]) -> tuple[Task | None, Any]:
        """Correct the one task that has not started its step: queued, or held before a step.

        Atomic with the worker taking it up (``_start``), so a task that began a moment ago is
        never altered. (None, None) unless there is exactly one active task and it is waiting."""
        with self._lock:
            active = [t for t in self.tasks if not t.finished]
            if len(active) != 1 or active[0].state not in ("queued", "paused"):
                return None, None
            task = active[0]
            fixed = correct(task.current())
            if fixed.words:
                if task.steps:
                    task.steps[task.index] = fixed.words
                else:
                    task.words = fixed.words
                task.corrected += 1
            return task, fixed

    def last_finished(self, within_s: float) -> Task | None:
        """The newest task, when it finished this recently and nothing has started since."""
        with self._lock:
            if not self.tasks or not self.tasks[-1].finished:
                return None
            last = self.tasks[-1]
        return last if time.monotonic() - last.finished_at <= within_s else None

    def pause(self, every: bool = False) -> list[Task]:
        chosen = self._targets(every, ("running", "queued"))
        for task in chosen:
            task.go.clear()
            if task.state == "queued":
                task.state = "paused"
        self._changed()
        return chosen

    def resume(self, every: bool = False) -> list[Task]:
        chosen = [t for t in self.active() if not t.go.is_set()]
        chosen = chosen if every else chosen[-1:]
        for task in chosen:
            task.go.set()
        self._changed()
        return chosen

    def cancel(self, every: bool = False) -> list[Task]:
        chosen = self._targets(every, ("running", "queued", "paused"))
        for task in chosen:
            task.cancelled = True
            task.go.set()  # a paused task wakes to find itself cancelled
        self._changed()
        return chosen

    def _targets(self, every: bool, states: tuple[str, ...]) -> list[Task]:
        chosen = [t for t in self.active() if t.state in states]
        return chosen if every else chosen[-1:]

    def status(self) -> str:
        active = self.active()
        if not active:
            return "Nothing is running. What would you like?"
        parts = []
        for task in active:
            held = " (on hold)" if not task.go.is_set() else ""
            parts.append(f"{task.describe()}{held}")
        return f"{len(active)} task{'s' if len(active) > 1 else ''}: " + "; ".join(parts) + "."

    def wait_idle(self, timeout: float = 10.0) -> bool:
        """For the tests and shutdown: True once every task has finished."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not self.active() and self._queue.empty():
                return True
            time.sleep(0.01)
        return False

    def stop(self, timeout: float = 5.0) -> None:
        self.cancel(every=True)
        for _ in self._threads:
            self._queue.put(None)
        for thread in self._threads:
            if thread.is_alive():
                thread.join(timeout)

    # -- the workers
    def _work(self, number: int) -> None:
        try:
            with contextlib.ExitStack() as stack:
                with self._opening:  # one session opens at a time (migrations, caches)
                    session = stack.enter_context(self._open())
                    if self._on_ready is not None:
                        self._on_ready(session, number)
                with self._lock:
                    self._started += 1
                    if self._started == len(self._threads):
                        self.ready.set()
                while (task := self._queue.get()) is not None:
                    self._run(session, task)
        except Exception as error:  # noqa: BLE001 - reported; the others keep working
            self.errors.append(f"worker {number}: {type(error).__name__}: {error}")
            self.ready.set()

    def _run(self, session: Any, task: Task) -> None:
        with self._lock:
            if not task.cancelled:
                task.state = "running"  # from here on a correction no longer rewrites it
                self._running_on[threading.get_ident()] = task
        if task.cancelled:
            task.state = "cancelled"
            task.finished_at = time.monotonic()
            self._changed()
            if task.turn is not None:
                task.turn.finish("cancelled")
            return
        self._changed()
        try:
            unsure = task.unsure and self._ask is not None
            if unsure and not self._ask(languages.phrase(
                    "read_back", task.language, "I heard: {words}. Is that right?",
                    words=task.words)):  # fmt: skip
                if not task.revised:
                    self._say("Okay, I won't do that.")
                    task.state = "cancelled"
                    return
                task.words, task.revised = task.revised, ""  # still asked at the gate, as ever
                task.corrected += 1
                self._say(f"Changing that to: {task.words}.")
            task.steps = list(self._split(session, task.words)) or [task.words]
            if len(task.steps) > 1:
                self._say(f"{len(task.steps)} steps: " + ", then ".join(task.steps) + ".")
            for index, step in enumerate(task.steps):
                task.index = index
                self._changed()
                if not task.go.is_set():
                    task.state = "paused"
                    self._changed()
                    self._say(f"Holding before: {step}.")
                    task.go.wait()
                    with self._lock:
                        task.state = "running"
                        step = task.steps[index]  # a correction may have changed it while held
                    self._changed()
                if task.cancelled:
                    task.state = "cancelled"
                    left = len(task.steps) - index
                    self._say(f"Cancelled{f'; {left} step(s) not done' if left else ''}.")
                    return
                outcome = self._step(session, step, index, task)
                step = task.steps[index]
                status = getattr(outcome, "status", None)
                if not (task.streamed and status == "answered"):
                    self._say(step_reply(step, outcome))  # an answer said as it came: said
                if status not in GOES_ON:
                    left = len(task.steps) - index - 1
                    task.state = "stopped"
                    task.note = str(status)
                    if left:
                        self._say(f"I stopped there; {left} later step(s) were not done.")
                    return
            task.state = "done"
        except Exception as error:  # noqa: BLE001 - one task failing never stops the worker
            task.state = "stopped"
            task.note = f"{type(error).__name__}: {error}"
            self._say("Something went wrong with that; the reason is on screen.")
        finally:
            with self._lock:
                self._running_on.pop(threading.get_ident(), None)
            task.finished_at = time.monotonic()
            self._changed()
            if task.turn is not None:
                task.turn.corrected = task.corrected
                task.turn.finish(task.state)

    def _step(self, session: Any, step: str, index: int, task: Task) -> Any:
        """One step, and again with the corrected words each time the person, asked about it,
        said what they meant: a new request through its own gate. The "no" that came with the
        correction ended the last one before it ran; if it ran anyway, nothing is run twice."""
        while True:
            task.streamed = False
            task.revised = ""
            outcome = self._run_step(session, step, task)
            task.outcome, task.last_step = outcome, step
            if task.turn is not None:
                task.turn.answered()
            revised = task.revised
            if not revised or task.corrected >= MAX_CORRECTIONS:
                return outcome
            task.revised = ""
            if getattr(outcome, "status", None) in GOES_ON:
                self._say("That had already run, so I did not change it.")
                return outcome
            task.corrected += 1
            task.steps[index] = step = revised
            task.heard = {**(task.heard or {}), "corrected": task.corrected}
            self._say(f"Changing that to: {step}.")

    def _changed(self) -> None:
        if self._on_change is not None:
            with contextlib.suppress(Exception):  # a display must never stop a task
                self._on_change(list(self.tasks))


# ------------------------------------------------------------------ interrupting vesper
class BargeIn:
    """While vesper speaks, **the owner** can stop it (2026-10-16, feature 4: "interrupting vesper
    mid-sentence"; documents/jarvis-features.md section 4). The microphone's sound has vesper's
    own voice taken out first (``core/echo.py``): without that, the owner over vesper was heard in
    3 of 48 synthetic tries.

    Two things stop it, both measured on that cancelled sound (``eval/barge_bench.py``):

    - **The owner talking over vesper.** Every ``EVERY_MS`` the last ``LISTEN_MS`` are checked:
      at least ``LOUD_DB`` loud (vesper's left-over voice: p99 -38 dB) and leaning to the owner's
      voiceprint by ``LEAN`` over vesper's own voice (``OwnerCheck.lean``; vesper alone: p99
      +0.15). Twice running (~1 s of the owner talking), so a cough or a "hmm" does not do it.
      Synthetic, per window: vesper alone passed 0 of 229; the owner 6 dB over vesper 26 of 32,
      as loud 25 of 32, 6 dB under 14 of 32.
    - **The wake word.** The wake-word model fires (the same model and threshold as when
      asleep); the 1.5 s before and 0.4 s after are heard by Whisper **with** vesper's vocabulary
      (while vesper speaks the cancelled sound is too distorted for the unprompted check: it heard
      "hey vesper" as "give us a good one"), which must find the wake word anywhere
      (``wake_word_anywhere``), and the two-way check must find the voice closer to the owner than
      to vesper's own (``OwnerCheck.interruption``). The vocabulary's near-misses are guarded by
      that check: vesper's own voice never passed it (0 of 8,892 synthetic phrases).

    Off unless the owner switches it on (``vesper voice interrupt on``), and only with a
    voiceprint that knows the voice vesper speaks with: vesper must never interrupt itself. After
    an interruption vesper stops, drops what the microphone recorded while it was still speaking,
    and listens afresh: "vesper" [it stops] "what about tomorrow?". Audio is held only in this
    short window, in memory."""

    PRE_MS = 1500
    POST_MS = 400
    EVERY_MS = 480
    LISTEN_MS = 1600
    LOUD_DB = -40.0
    LEAN = 0.10
    STREAK = 2

    def __init__(self, wake: Any, transcriber: Any, owner: Any, *, threshold: float,
                 margin: float = 0.0) -> None:  # fmt: skip
        import collections

        self.wake = wake
        self.transcriber = transcriber
        self.owner = owner
        self.threshold = threshold
        self.margin = margin
        self._recent: collections.deque[Any] = collections.deque(
            maxlen=(self.PRE_MS + self.POST_MS) // FRAME_MS)  # fmt: skip
        self._previous = 0.0
        self._since: int | None = None  # blocks since the wake word fired
        self._blocks = 0
        self._streak = 0
        self.counts = {"fired": 0, "voice": 0, "talking": 0, "not_the_word": 0,
                       "not_the_owner": 0, "accepted": 0}  # fmt: skip
        self.last: Any = None  # the last verdict

    def reset(self) -> None:
        self._recent.clear()
        self._since = None
        self._previous = 0.0
        self._streak = 0

    def feed(self, frame: Any) -> str | None:
        """One block heard while vesper speaks (vesper's voice already taken out): what followed
        the wake word, or "" when the owner talked over vesper; None to go on."""
        score = self.wake.score(frame)
        fired = triggered(score, self._previous, self.threshold)
        self._previous = score
        self._recent.append(frame)
        self._blocks += 1
        if self._since is not None:
            self._since += 1
            return self._word() if self._since * FRAME_MS >= self.POST_MS else None
        if fired:
            self._since = 0
            self.counts["fired"] += 1
            return None
        if self._blocks % (self.EVERY_MS // FRAME_MS) == 0:
            if self._owner_talking():
                self._streak += 1
                self.counts["voice"] += 1
                if self._streak >= self.STREAK:
                    self.counts["talking"] += 1
                    self.counts["accepted"] += 1
                    self.reset()
                    return ""
            else:
                self._streak = 0
        return None

    def _word(self) -> str | None:
        import numpy as np

        from vesper.core.voice import wake_word_anywhere

        window = list(self._recent)
        self._since = None
        self.wake.reset()
        audio = np.concatenate([np.asarray(f, dtype=np.int16) for f in window])
        samples = audio.astype(np.float32) / 32768.0
        heard = self.transcriber.transcribe(samples, prompt=True)
        rest = wake_word_anywhere(heard.text)
        if rest is None:
            self.counts["not_the_word"] += 1
            return None
        verdict = self.owner.interruption(samples, margin=self.margin)
        self.last = verdict
        if not verdict.accepted:
            self.counts["not_the_owner"] += 1
            return None
        self.counts["accepted"] += 1
        self.reset()
        return rest

    def _owner_talking(self) -> bool:
        """The owner's voice over vesper's in the last ``LISTEN_MS``: loud enough, and leaning to
        the owner by ``LEAN``."""
        import numpy as np

        count = self.LISTEN_MS // FRAME_MS
        if len(self._recent) < count:
            return False
        recent = list(self._recent)[-count:]
        samples = np.concatenate([np.asarray(f, dtype=np.int16) for f in recent])
        samples = samples.astype(np.float32) / 32768.0
        loudness = 10 * np.log10(float(np.mean(samples.astype(np.float64) ** 2)) + 1e-12)
        if loudness < self.LOUD_DB:
            return False
        try:
            lean = self.owner.lean(samples)
        except ValueError:  # too little speech to tell
            return False
        return lean is not None and lean >= self.LEAN


# ------------------------------------------------------------------ the conversation
class _Frames:
    """The microphone's blocks, without what was heard while vesper spoke; knows when it ended.

    A block is dropped while vesper speaks by when it is *read*, so before vesper speaks the
    blocks already recorded are taken aside (``keep_backlog``) and read first, unmuted: they are
    the person's words, said before vesper's voice began (2026-10-16: "vesper ... open excel"
    with a breath between lost "open excel" to the "Yes?").

    With ``barge`` (feature 4), a block heard while vesper speaks goes to it instead of being
    dropped; when the owner interrupts, ``on_barge`` stops vesper, what the microphone recorded
    meanwhile is drained (vesper's voice is in it), and the next blocks are heard."""

    def __init__(self, frames: Iterable[Any], muted: Callable[[], bool], *,
                 barge: BargeIn | None = None,
                 on_barge: Callable[[str], None] | None = None,
                 heard: Callable[[Any], None] | None = None) -> None:  # fmt: skip
        import collections

        self._source = frames
        self._frames = iter(frames)
        self._muted = muted
        self._kept: collections.deque[Any] = collections.deque()
        self.ended = False
        self.barge = barge
        self.on_barge = on_barge
        self._heard_until = 0.0  # after an interruption, vesper's echo tail is not muted
        # Every block read (S12's buffer): never one dropped while vesper speaks, so vesper's
        # own voice is never in it.
        self.heard = heard

    def __iter__(self) -> Iterator[Any]:
        return self

    def keep_backlog(self) -> int:
        """Take aside what the microphone recorded and was not read yet; returns how many."""
        backlog = getattr(self._source, "backlog", None)
        if not callable(backlog):
            return 0
        taken = list(backlog())
        self._kept.extend(taken)
        return len(taken)

    def __next__(self) -> Any:
        if self._kept:
            return self._read(self._kept.popleft())
        for frame in self._frames:
            if time.monotonic() < self._heard_until or not self._muted():
                return self._read(frame)
            if self.barge is not None:
                rest = self.barge.feed(frame)
                if rest is not None and self.on_barge is not None:
                    self.on_barge(rest)
                    drain = getattr(self._source, "drain", None)
                    if callable(drain):
                        drain()  # recorded while vesper still spoke: its own voice, dropped
                    # vesper has stopped: what comes next is the owner's, even in the echo tail
                    self._heard_until = time.monotonic() + ECHO_TAIL_S + 0.5
        self.ended = True
        raise StopIteration

    def _read(self, frame: Any) -> Any:
        if self.heard is not None:
            self.heard(frame)
        return frame


def _briefing() -> str:
    """The day ahead, spoken (2026-10-16, feature 5; until then the counts of ``vesper
    briefing``): today's events, the reminders due and the unread mail (``core/morning.py``),
    with vesper's own news since the last briefing when it needs the owner. Marks itself given."""
    from vesper.core.alarms import give_briefing

    return give_briefing()


class Conversation:
    """The listener: sleeps on the wake word, then hears one request after another."""

    def __init__(
        self, frames: Iterable[Any], *, wake: Any, transcriber: Any, speech: SpeechQueue,
        runner: TaskRunner, box: QuestionBox, show: Callable[[str, str], None] | None = None,
        idle_s: float = IDLE_S, threshold: float | None = None,
        clock: Callable[[], float] = time.monotonic, mute_while_speaking: bool = True,
        on_heard: Callable[[str, float], None] | None = None, spotting: bool = True,
        end_silence_ms: int = END_SILENCE_MS, hold_ms: int = HOLD_MS,
        owner: Any = None, on_not_owner: Callable[[Any], None] | None = None,
        barge: BargeIn | None = None, briefing: Callable[[], str] | None = None,
        rate: Callable[[int], str] | None = None,
        on_wake_miss: Callable[[float], None] | None = None,
        capture: Any = None, note: Callable[[Any], str] | None = None,
        turn: Callable[[Any], float] | None = None, turn_after_ms: int = TURN_AFTER_MS,
        turn_done: float = TURN_DONE, turn_wait_ms: int | None = TURN_WAIT_MS,
    ) -> None:  # fmt: skip
        # The end of a turn read from the sound (top-tier E2, core/turnend): the chance the
        # speaker has finished, asked once a quiet run after speech reaches ``turn_after_ms``;
        # None: the fixed rule alone (``end_silence_ms`` and the word hold).
        self.turn = turn
        self.turn_after_ms = turn_after_ms
        self.turn_done = turn_done
        self.turn_wait_ms = turn_wait_ms
        # S12, "note what I just said": the last 90 seconds read, in memory only
        # (core/capture.Recent; None: off, or no owner check to tell voices apart), and the front
        # door's keeper of a note (core/capture.keep with its trace writer).
        self.capture = capture
        self.note = note
        self._wake_mark: int | None = None  # where the phrase that woke vesper began
        self._request_mark: int | None = None  # where the newest request heard awake began
        # The wake-word model fired but the words did not open with the wake word (2026-10-18):
        # told to the front door with the model's peak score only, never the words, so the owner
        # can see that vesper heard something and why it did not wake.
        self.on_wake_miss = on_wake_miss
        # "brief me": the day (core/alarms.give_briefing, with the front door's trace writer);
        # None reads it the same way without a row.
        self.briefing = briefing
        # "good answer", "thumbs down" (core/feedback.py, 2026-10-18): the front door rates the
        # conversation's newest request and says what it did; None: nowhere to keep a rating.
        self.rate = rate
        # The owner's voiceprint (core/speaker_id.OwnerCheck; None: not enrolled or off): a
        # phrase that opens with the wake word must also be the owner's voice (2026-10-16).
        self.owner = owner
        self.on_not_owner = on_not_owner
        self._owner_verdict: Any = None  # the last wake's check, for the request it woke
        self._refused_voice = False  # the last check heard the wake word in another voice
        self.barge = barge  # interrupting vesper while it speaks (feature 4); None: off
        self.interruptions = 0
        self.spotting = spotting
        self.end_silence_ms = end_silence_ms
        self.hold_ms = hold_ms  # 0: words that end unfinished are handed on at once
        muted = speech.busy if mute_while_speaking else (lambda: False)
        self.frames = _Frames(frames, muted, barge=barge, on_barge=self._barged,
                              heard=capture.add if capture is not None else None)  # fmt: skip
        self.wake = wake
        self.transcriber = transcriber
        self.speech = speech
        self.runner = runner
        self.box = box
        self.show = show or (lambda state, detail: None)
        self.idle_s = idle_s
        self.threshold = threshold if threshold is not None else getattr(
            wake, "threshold", WAKE_THRESHOLD)  # fmt: skip
        self.clock = clock
        self.silence = tuned_silence()
        # The room's level, fed every block heard asleep or awake: speech starts above it, so a
        # steady noise louder than the tuned level never makes one endless phrase (2026-10-18).
        self.floor = NoiseFloor()
        self.on_heard = on_heard
        self.awake = False
        self.last_heard = 0.0
        self.handled = 0
        # The wake word alone, then nothing said: the nearest a room can tell of a false wake.
        self._handled_at_wake: int | None = None

    def run(self, should_stop: Callable[[], bool] = lambda: False) -> int:
        """Listen until the frames end or ``should_stop()``; returns the requests handled."""
        while not should_stop() and not self.frames.ended:
            if not self.awake and self.box.waiting:
                # A task asks while vesper was asleep (its question was just spoken): listen
                # for the answer without making the person say the wake word first.
                self.awake = True
                self.last_heard = self.clock()
                self.show("listening", "")
            if not self.awake:
                self._asleep()
                continue
            checks: list[float] = []
            audio = utterance(self.frames, no_speech_ms=LISTEN_WINDOW_MS,
                              silence_rms=self.silence, floor=self.floor,
                              end_silence_ms=self.end_silence_ms,
                              **self._turn_settings(checks))  # fmt: skip
            if audio is None:
                if self.clock() - self.last_heard >= self.idle_s and not self.box.waiting:
                    if self._handled_at_wake == self.handled:
                        voiceturns.event("empty_wake")
                    self._handled_at_wake = None
                    self.sleep("I'll go quiet. Say hey vesper when you need me.")
                continue
            heard = self.transcriber.transcribe(audio)
            audio, heard, cut = self._hold(audio, heard, lambda h: strip_wake_word(h.text), checks)
            self._request_mark = self._mark_of(len(audio))
            del audio  # held only until it was transcribed
            text = strip_wake_word(heard.text)
            if not text:
                continue
            self.last_heard = self.clock()
            if self.on_heard is not None:
                self.on_heard(text, heard.confidence)
            self.handle(text, heard.confidence, cut, spoken=heard)
        if self.capture is not None:
            self.capture.clear()  # nothing outlives the listening
        return self.handled

    def _mark_of(self, samples: int) -> int | None:
        """Where a phrase of ``samples`` that just ended began, in the capture buffer."""
        return self.capture.mark_back(samples) if self.capture is not None else None

    def _waited(self, cut: Any) -> int:
        if not isinstance(cut, Endpoint):
            return self.end_silence_ms + (self.hold_ms if getattr(cut, "held", 0) else 0)
        return quiet_waited(cut, self.end_silence_ms, self.hold_ms, self.turn_after_ms,
                            self.turn_wait_ms, self.turn_done)  # fmt: skip

    def _turn_settings(self, checks: list[float]) -> dict[str, Any]:
        return {"turn": self.turn, "turn_after_ms": self.turn_after_ms,
                "turn_done": self.turn_done, "turn_wait_ms": self.turn_wait_ms,
                "turn_checks": checks}  # fmt: skip

    def _hold(self, audio: Any, heard: Any, words: Callable[[Any], str],
              checks: list[float] | None = None) -> tuple[Any, Any, Any]:  # fmt: skip
        """Words that end unfinished wait for the rest (``voice.hold_for_more``): never a control
        phrase ("go on" ends on "on"), an acknowledgement, or the answer to a question asked."""

        def judged(h: Any) -> str:
            said = words(h)
            if self.box.waiting or control_of(said) or acknowledgement(said):
                return ""
            return said

        checks = [] if checks is None else checks
        audio, heard, held, joined = hold_for_more(
            self.frames, self.transcriber, audio, heard, words=judged,
            silence_rms=self.silence, end_silence_ms=self.end_silence_ms, hold_ms=self.hold_ms,
            frame_ms=FRAME_MS, floor=self.floor, **self._turn_settings(checks),
        )  # fmt: skip
        return audio, heard, endpoint(audio, heard, held, joined, self.silence, self.floor,
                                      checks, self.turn_done)  # fmt: skip

    def _asleep(self) -> None:
        """Listen for one phrase while asleep, and wake if it was for vesper.

        A phrase is speech until ``END_GAP_MS`` of quiet. It is heard for the wake word when the
        wake-word model fired during it or (``spotting``) any time, and it is for vesper **only
        when its first ``HEAD_MS``, heard without vesper's vocabulary in Whisper's prompt, opens
        with the wake word** (``_opens_with_wake_word``). Neither signal alone is trusted any
        more (2026-10-16, measured on synthetic speech, documents/conversation-memory.md): the
        "hey vesper" model scored "hey there" up to 0.985 (above the lowest real "hey vesper",
        0.819), and with the vocabulary as its prompt (which makes requests come back right:
        "open Excel", not "open XL") Whisper heard "Vesper" in "whisper", "best for" and
        "Jasper". A phrase longer than ``SPOT_MAX_MS`` is checked once it is ``HEAD_MS`` long:
        "vesper, find me a paper about ..." in one breath wakes vesper, where it used to be
        dropped unseen. The owner's "vesper" model scored 0.001 for the bare word through this
        laptop's microphone (2026-10-03), so the bare word relies on this check.

        Words after the wake word are the first request ("vesper, open excel"), so nobody waits
        for "Yes?". A phrase that was not for vesper is dropped as soon as it is checked: never
        shown or kept. (S12, only when the owner has typed ``vesper voice capture on``: its sound
        stays in memory for up to 90 seconds, untranscribed, in case they ask to note it.)
        """
        import collections

        import numpy as np

        from vesper.core.voice import after_wake_word, rms

        head_frames = max(1, HEAD_MS // FRAME_MS)
        lead: collections.deque[Any] = collections.deque(maxlen=PRE_ROLL)
        recent: collections.deque[Any] = collections.deque(maxlen=head_frames)
        burst: list[Any] = []
        fired, previous, peak, silent_ms = False, 0.0, 0.0, 0
        checked: tuple[str | None, Any] | None = None  # the head heard without the vocabulary
        for frame in self.frames:
            if not burst and (self.awake or self.box.waiting):
                return  # woken another way (the page's button), or a task asks: listen now
            score = self.wake.score(frame)
            fired = fired or triggered(score, previous, self.threshold)
            previous, peak = score, max(peak, score)
            loudness = rms(frame)
            self.floor.observe(loudness)
            loud = loudness >= self.floor.speech_from(self.silence)
            if not burst:
                recent.append(frame)
                if loud:
                    burst = [*lead, frame]
                elif fired:
                    # The wake word with nothing above the speech level (a faint microphone):
                    # checked on the last HEAD_MS, as any phrase is.
                    self.wake.reset()
                    found, heard = self._opens_with_wake_word(list(recent))
                    if found is not None:
                        self._wake_mark = self._mark_of(sum(len(f) for f in recent))
                        self._woken("", heard.confidence)
                    elif not self._refused_voice:
                        self._missed(peak)
                    return
                else:
                    lead.append(frame)
                continue
            burst.append(frame)
            silent_ms = 0 if loud else silent_ms + FRAME_MS
            if checked is None and self.spotting and len(burst) >= head_frames:
                checked = self._opens_with_wake_word(burst)  # a long phrase, at its start
            spoken_to = fired or (checked is not None and checked[0] is not None)
            gap = self.end_silence_ms if spoken_to else END_GAP_MS
            if silent_ms >= gap or len(burst) * FRAME_MS >= MAX_PHRASE_MS:
                break
        else:
            return  # the frames ended
        short = len(burst) * FRAME_MS <= SPOT_MAX_MS
        if not (fired or (self.spotting and (short or checked is not None))):
            return  # long speech, spotting off, and the wake word not heard: not for vesper
        if checked is None:
            checked = self._opens_with_wake_word(burst)
        if checked[0] is None:
            self.wake.reset()
            if fired and not self._refused_voice:
                self._missed(peak)
            return  # not for vesper: the words are dropped here
        # The check heard all of the phrase: its speech, without the quiet that ended it, fits.
        whole = len(burst) - silent_ms // FRAME_MS <= head_frames
        audio = np.concatenate([np.asarray(f, dtype=np.int16) for f in burst])
        audio = audio.astype(np.float32) / 32768.0
        del burst
        if checked[0] == "" and whole:
            # The wake word alone, heard as such: nothing more to transcribe.
            heard, rest = checked[1], ""
        else:
            heard = self.transcriber.transcribe(audio)  # with the vocabulary: the request's words
            rest = after_wake_word(heard.text)
            if rest is None and getattr(heard, "language", "en") != "en":
                rest = ""  # the check's English head cannot read what came after: "Yes?", say it
            elif rest is None:
                # The check heard the wake word; the request is what came after it, if anything.
                rest = checked[0]
        self.wake.reset()
        cut = None
        if rest:  # "vesper, find a paper about [pause]": the request waits for the rest
            audio, heard, cut = self._hold(audio, heard, lambda h: after_wake_word(h.text) or "")
            rest = after_wake_word(heard.text) or rest
        self._wake_mark = self._mark_of(len(audio))  # S12: the waking phrase is never noted
        del audio  # held only until transcribed
        self._woken(rest or "", heard.confidence, cut, heard)

    def _opens_with_wake_word(self, burst: list[Any]) -> tuple[str | None, Any]:
        """The first ``HEAD_MS`` of a phrase heard without vesper's vocabulary: (what follows the
        wake word, "" for the wake word alone, or None when the phrase does not open with it, or
        when the owner has enrolled and it is not their voice; the transcription)."""
        import numpy as np

        from vesper.core.voice import after_wake_word

        head = burst[: max(1, HEAD_MS // FRAME_MS)]
        audio = np.concatenate([np.asarray(f, dtype=np.int16) for f in head])
        samples = audio.astype(np.float32) / 32768.0
        heard = self.transcriber.transcribe(samples, prompt=False)
        found = after_wake_word(heard.text)
        if found is None and self.owner is not None:
            # The owner's own way of being heard ("Whisper." for an Indian-English "vesper",
            # 2026-10-18): the wake word only if the voice is theirs, checked next.
            found = after_wake_word(heard.text, also=getattr(self.owner, "spellings", ()))
        self._refused_voice = False
        if found is not None and self.owner is not None:
            verdict = self.owner.wake(samples)
            if not verdict.accepted:
                self._refused_voice = True
                voiceturns.event("voice_refused")
                if self.on_not_owner is not None:
                    self.on_not_owner(verdict)
                return None, heard  # another voice said it: not for vesper, dropped here
            self._owner_verdict = verdict
        return found, heard

    def _missed(self, peak: float) -> None:
        """The wake-word model fired and the words did not open with the wake word."""
        voiceturns.event("wake_miss")
        if self.on_wake_miss is not None:
            self.on_wake_miss(peak)

    def _barged(self, rest: str) -> None:
        """The owner interrupted while vesper spoke (feature 4): it stops at once, mid-sentence,
        drops what it still had to say, and listens for what they say next."""
        self.speech.stop_now()
        self.interruptions += 1
        voiceturns.event("interrupted")
        self.awake = True
        self.last_heard = self.clock()
        self.show("listening", "")

    def _woken(self, request: str, confidence: float, cut: Any = None, spoken: Any = None) -> None:
        voiceturns.event("wake")
        if not request:
            self.wake_up()
            return
        self.awake = True
        self.last_heard = self.clock()
        self.show("listening", "")
        if self.on_heard is not None:
            self.on_heard(request, confidence)
        self.handle(request, confidence, cut, spoken=spoken)

    def wake_up(self) -> None:
        self._handled_at_wake = self.handled
        self.awake = True
        self.last_heard = self.clock()
        self.show("listening", "")
        self.frames.keep_backlog()  # said before "Yes?" began: the person's, kept (2026-10-16)
        self.speech.say("Yes?")

    def sleep(self, said: str = "") -> None:
        self.awake = False
        if self.capture is not None:
            self.capture.clear()  # S12: going to sleep forgets what was heard
        self.show("sleeping", "")
        self.speech.interrupt()  # going to sleep: no point finishing a now-stale backlog
        if said:
            self.speech.say(said)

    def handle(self, text: str, confidence: float = 1.0, cut: Any = None, *,
               spoken: Any = None) -> None:  # fmt: skip
        """One thing the person said while vesper was awake. ``cut`` (``voice.Endpoint``) is
        how its words were cut from the sound; a task carries it into its trace. ``spoken``
        (``speech.Heard``): what the language path made of it, and how long hearing took."""
        self.handled += 1
        mark = self._wake_mark if self._wake_mark is not None else self._request_mark
        self._wake_mark = None
        kept = capturing.asked(text)
        if kept is not None:  # "note what I just said", "forget what I just said": never a task
            self._captured(kept, mark)
            return
        language = getattr(spoken, "language", "en")
        if not self.box.choosing:
            correction = corrections.read(text)
            if correction is not None and self._correct(correction, language):
                return  # it changed one request, or said why it could not
        if self.box.waiting and self.box.answer(text):
            return  # it answered a task's question
        if acknowledgement(text):
            return  # "okay", "thanks": heard, nothing to do
        verdict = feedback.spoken_rating(text)
        if verdict is not None:  # "good answer", "thumbs down": kept, never a task
            if self.runner.active():
                self.speech.say("I'm still working: rate it again when it's done.")
            elif self.rate is None:
                self.speech.say("Ratings aren't kept here: say it in vesper voice or on the page.")
            else:
                self.speech.say(self.rate(verdict))
            return
        control = control_of(text)
        every = bool(_EVERY.search(normal(text)))
        runner = self.runner
        if control == "sleep":
            self.sleep("Okay. Say hey vesper when you need me.")
        elif control == "pause":
            held = runner.pause(every)
            self.speech.say(f"Holding {self._names(held)}; it stops after the current step."
                            if held else "Nothing is running to hold.")  # fmt: skip
        elif control == "resume":
            released = runner.resume(every)
            self.speech.say(f"Continuing {self._names(released)}." if released
                            else "Nothing is on hold.")  # fmt: skip
        elif control == "cancel":
            self.speech.interrupt()  # cancelling: whatever is still queued is now stale
            dropped = runner.cancel(every)
            self.speech.say(f"Cancelling {self._names(dropped)}." if dropped
                            else "Nothing is running to cancel.")  # fmt: skip
        elif control == "status":
            self.speech.say(runner.status())
        elif control == "briefing":
            self.speech.say((self.briefing or _briefing)())
        else:
            busy = bool(runner.active())
            heard = cut.as_trace_detail() if cut is not None else None
            if self._owner_verdict is not None:  # the wake that began this: whose voice, numbers
                heard = {**(heard or {}), "owner": self._owner_verdict.as_detail()}
                self._owner_verdict = None
            if language != "en":  # which path heard it, and whether the rules read it: no words
                heard = {**(heard or {}), "language": language,
                         "read": getattr(spoken, "read", "")}  # fmt: skip
            words = spokenwords.normalise(text)
            # Nothing can run from words the rules could not read, so they are not read back; what
            # the Telugu rules made of a request always is, in the English it will run as.
            unread = languages.unread_script(words)
            unsure = not unread and (confidence < READ_BACK_BELOW or language != "en")
            turn = voiceturns.Turn(
                language=language,
                endpoint_ms=self._waited(cut),
                stt_ms=float(getattr(spoken, "elapsed_ms", 0.0) or 0.0),
            )  # fmt: skip
            self.speech.awaits(turn)
            runner.submit(words, unsure=unsure, heard=heard, language=language, turn=turn)
            self.speech.say(languages.phrase("on_it_more", language, ON_IT_MORE) if busy
                            else languages.phrase("on_it", language, ON_IT))  # fmt: skip

    def _captured(self, kind: str, mark: int | None) -> None:
        """S12. The words before ``mark`` (the phrase that asked), the owner's voice only, kept
        by the front door; or the buffer forgotten. Said in counts, never the words."""
        say = self.speech.say
        held = self.capture if self.owner is not None else None
        if kind == "forget":
            if held is None:
                say("Nothing is held: noting what you said is off.")
                return
            held.clear()
            say("Cleared. Nothing you said before now is held.")
            return
        if held is None or self.note is None:
            say("Noting what you just said is off. Type vesper voice capture on to switch it on; "
                "it keeps only your own voice.")  # fmt: skip
            return
        if mark is None:
            say("I couldn't tell where your request began, so I noted nothing.")
            return
        audio, asked = held.before(mark), held.after(mark)
        held.clear()  # used once: what was heard is not kept for a second note
        try:
            noted = capturing.note(audio, self.transcriber, self.owner, reference=asked,
                                   speech_from=self.floor.speech_from(self.silence))  # fmt: skip
            said = self.note(noted)
        except Exception as error:  # noqa: BLE001 - said; a note that fails never stops listening
            said = f"I couldn't keep that note ({type(error).__name__}); nothing was kept."
        finally:
            del audio, asked
        say(said)

    def _correct(self, correction: corrections.Correction, language: str) -> bool:
        """Fit a correction to the one request it can belong to; False when there is none and the
        words go on as an ordinary request. Never another task: what cannot be tied to one thing
        changes nothing and is said (W12, the roadmap's "ambiguity cannot alter a different
        running task")."""
        runner, say = self.runner, self.speech.say
        if self.box.waiting:
            task = runner.task_on(self.box.asked_by)
            if task is None:
                return False  # a question from outside a task: its own words answer it
            fixed = corrections.apply(task.current(), correction)
            if fixed.words:
                task.revised = fixed.words
            else:
                say(f"I can't change that: {fixed.why}. I won't go ahead with it.")
            self.box.answer("no")  # this plan ends unrun; the worker asks again with the new words
            return True
        if runner.active():
            task, fixed = runner.revise_waiting(lambda words: corrections.apply(words, correction))
            if task is None:
                running = runner.active()
                say(f"'{running[0].current()}' is already running, so I won't change it. "
                    "Say cancel to stop it." if len(running) == 1 else
                    f"{len(running)} tasks are going and I can't tell which you mean, so I changed "
                    "nothing. Say cancel to stop one.")  # fmt: skip
            elif fixed.words:
                say(f"Changed it to: {task.current()}.")
            else:
                say(f"I can't change that: {fixed.why}.")
            return True
        last = runner.last_finished(CORRECT_WITHIN_S)
        status = getattr(last.outcome, "status", None) if last is not None else None
        if last is None or status is None or status == "answered":
            return False  # nothing it could change: "make it shorter"-like words carry on
        step = last.last_step or last.words
        if status in GOES_ON:
            fixed = corrections.after_done(step, last.outcome, correction)
            if not fixed.words:
                say(f"I can't change that by voice: {fixed.why}. "
                    "If it should not stand, vesper undo takes back what it can.")  # fmt: skip
                return True
        else:  # nothing ran: declined, or it asked for more
            fixed = corrections.apply(step, correction)
            if not fixed.words:
                say(f"I can't change that: {fixed.why}.")
                return True
        say(f"Okay: {fixed.words}.")
        runner.submit(fixed.words, heard={"corrected": 1}, language=language)
        return True

    @staticmethod
    def _names(tasks: list[Task]) -> str:
        if len(tasks) > 1:
            return f"{len(tasks)} tasks"
        return f"'{tasks[0].words}'" if tasks else "it"
