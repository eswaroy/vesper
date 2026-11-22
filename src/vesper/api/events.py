"""What happens, streamed to the page, and the questions put to it (2026-10-04).

Every connected page gets every event (a model's answer as it arrives, a request's result, a
job's end, what the microphone heard). A **question** (the confirmation gate's "Go ahead?",
which of three capabilities, "Undo these changes?") is an event that waits for one answer: the
first page to answer it settles it, and a page that reloads mid-question is shown it again.

A question nobody can answer is declined, never assumed: if no page is connected for
``NOBODY_THERE_S`` in a row, or nobody answers within ``timeout``, the asker gets ``None``, which
the gate records as nobody to ask and runs nothing.
"""

import collections
import contextlib
import itertools
import queue
import secrets
import threading
import time
from collections.abc import Callable
from typing import Any

QUEUE_LIMIT = 2000  # events held for a slow page; past this the oldest page is behind and drops
RING = 600  # events kept for a page that reconnects
_NOT_REPLAYED = frozenset({"question", "question_closed", "ping"})  # open ones are re-sent anyway
NOBODY_THERE_S = 30.0  # no page connected this long while a question waits: declined
ANSWER_TIMEOUT_S = 600.0  # the window and the voice front ends wait ten minutes too


class Numbered(dict):
    """An event with its place in the stream (W13): equal to its plain dict, so it reads as one."""

    seq = 0


class EventHub:
    def __init__(self, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._lock = threading.Lock()
        # The last events, in memory only, so a page that reconnects (a phone that slept, a tunnel
        # that dropped) catches up on what it missed instead of showing half an answer (W13).
        self._ring: collections.deque[Numbered] = collections.deque(maxlen=RING)
        self._seq = 0
        self.on_question: Callable[[dict[str, Any]], Any] | None = (
            None  # who to tell, if nobody sees
        )
        self._pages: list[queue.Queue[dict[str, Any]]] = []
        self._open: dict[str, dict[str, Any]] = {}  # question id -> its event and answer slot
        self._ids = itertools.count(1)
        # This run's own prefix (2026-11-15, the page plan's A06): ids counted from 1 in every
        # run, so a pill or page holding an old run's q1 could have answered a new run's q1.
        self._run = secrets.token_hex(4)
        self._clock = clock

    # ------------------------------------------------------------ pages
    def subscribe(self, after: int | None = None) -> "queue.Queue[dict[str, Any]]":
        """A queue of every event from now on, starting with what this page missed since ``after``
        (its last seen place; nothing when it is new or that is gone) and the questions still open.
        Under one lock with ``publish``, so nothing is delivered twice or falls between."""
        page: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=QUEUE_LIMIT)
        with self._lock:
            self._pages.append(page)
            if after is not None and self._ring and self._ring[0].seq <= after + 1:
                for event in self._ring:
                    if event.seq > after and event.get("type") not in _NOT_REPLAYED:
                        page.put_nowait(event)
            for slot in self._open.values():
                page.put_nowait(slot["event"])
        return page

    def unsubscribe(self, page: "queue.Queue[dict[str, Any]]") -> None:
        with self._lock, contextlib.suppress(ValueError):
            self._pages.remove(page)

    @property
    def pages(self) -> int:
        with self._lock:
            return len(self._pages)

    def publish(self, event: dict[str, Any], *, kept: bool = True) -> None:
        """Deliver ``event`` to every page and the pill. ``kept=False``: now only, never numbered
        or replayed to a page that reconnects (presence's heartbeat, api/presence.py)."""
        with self._lock:
            delivered: dict[str, Any] = dict(event)  # not kept: no place in the stream
            if kept:
                self._seq += 1
                numbered = Numbered(event)
                numbered.seq = self._seq
                self._ring.append(numbered)
                delivered = numbered
            for page in self._pages:
                with contextlib.suppress(queue.Full):  # a page this far behind reloads to catch up
                    page.put_nowait(delivered)

    def place(self) -> int:
        """The place of the newest event: where a page that just connected starts from."""
        with self._lock:
            return self._seq

    # ------------------------------------------------------------ questions
    def ask(self, kind: str, payload: dict[str, Any], *, timeout: float = ANSWER_TIMEOUT_S,
            patient: bool = False) -> Any:  # fmt: skip
        """Put a question to the page and wait for its answer; None when nobody answers.
        ``patient``: asked of a phone, whose page sleeps in a pocket. No page connected is not
        nobody there; it waits its whole time, and ``on_question`` says something waits."""
        question_id = f"q{self._run}-{next(self._ids)}"
        event = {"type": "question", "id": question_id, "kind": kind,
                 "at": time.time(), **payload}  # fmt: skip
        slot: dict[str, Any] = {"event": event, "answered": threading.Event(), "value": None}
        with self._lock:
            self._open[question_id] = slot
        self.publish(event)
        if self.on_question is not None:
            with contextlib.suppress(Exception):  # telling the phone must not stop the question
                self.on_question(event)
        started = alone_since = self._clock()
        try:
            while not slot["answered"].wait(0.25):
                now = self._clock()
                if self.pages:
                    alone_since = now
                if (not patient and now - alone_since >= NOBODY_THERE_S) or (
                    now - started >= timeout
                ):
                    return None
            return slot["value"]
        finally:
            with self._lock:
                self._open.pop(question_id, None)
            self.publish({"type": "question_closed", "id": question_id})

    def answer(self, question_id: str, value: Any) -> bool:
        """Deliver a page's answer; False when no such question is waiting (already settled)."""
        with self._lock:
            slot = self._open.get(question_id)
            if slot is None or slot["answered"].is_set():
                return False
            slot["value"] = value
            slot["answered"].set()
            return True

    def open_questions(self) -> list[str]:
        with self._lock:
            return list(self._open)

    def open_events(self) -> list[dict[str, Any]]:
        """Every question still waiting, as it was asked: the phone shows the exact one."""
        with self._lock:
            return [dict(slot["event"]) for slot in self._open.values()]

    def question(self, question_id: str) -> dict[str, Any] | None:
        """The event of a question still waiting (whether it is one the phone may confirm:
        api/remote.py), or None."""
        with self._lock:
            slot = self._open.get(question_id)
            return dict(slot["event"]) if slot is not None else None
