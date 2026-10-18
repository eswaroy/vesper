"""What happens, streamed to the page, and the questions put to it (2026-10-04).

Every connected page gets every event (a model's answer as it arrives, a request's result, a
job's end, what the microphone heard). A **question** (the confirmation gate's "Go ahead?",
which of three capabilities, "Undo these changes?") is an event that waits for one answer: the
first page to answer it settles it, and a page that reloads mid-question is shown it again.

A question nobody can answer is declined, never assumed: if no page is connected for
``NOBODY_THERE_S`` in a row, or nobody answers within ``timeout``, the asker gets ``None``, which
the gate records as nobody to ask and runs nothing.
"""

import contextlib
import itertools
import queue
import threading
import time
from collections.abc import Callable
from typing import Any

QUEUE_LIMIT = 2000  # events held for a slow page; past this the oldest page is behind and drops
NOBODY_THERE_S = 30.0  # no page connected this long while a question waits: declined
ANSWER_TIMEOUT_S = 600.0  # the window and the voice front ends wait ten minutes too


class EventHub:
    def __init__(self, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._lock = threading.Lock()
        self._pages: list[queue.Queue[dict[str, Any]]] = []
        self._open: dict[str, dict[str, Any]] = {}  # question id -> its event and answer slot
        self._ids = itertools.count(1)
        self._clock = clock

    # ------------------------------------------------------------ pages
    def subscribe(self) -> "queue.Queue[dict[str, Any]]":
        """A queue of every event from now on, starting with the questions still open."""
        page: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=QUEUE_LIMIT)
        with self._lock:
            self._pages.append(page)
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

    def publish(self, event: dict[str, Any]) -> None:
        with self._lock:
            pages = list(self._pages)
        for page in pages:
            with contextlib.suppress(queue.Full):  # a page this far behind reloads to catch up
                page.put_nowait(event)

    # ------------------------------------------------------------ questions
    def ask(self, kind: str, payload: dict[str, Any], *, timeout: float = ANSWER_TIMEOUT_S) -> Any:
        """Put a question to the page and wait for its answer; None when nobody answers."""
        question_id = f"q{next(self._ids)}"
        event = {"type": "question", "id": question_id, "kind": kind, **payload}
        slot: dict[str, Any] = {"event": event, "answered": threading.Event(), "value": None}
        with self._lock:
            self._open[question_id] = slot
        self.publish(event)
        started = alone_since = self._clock()
        try:
            while not slot["answered"].wait(0.25):
                now = self._clock()
                if self.pages:
                    alone_since = now
                if now - alone_since >= NOBODY_THERE_S or now - started >= timeout:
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

    def question(self, question_id: str) -> dict[str, Any] | None:
        """The event of a question still waiting (whether it is one the phone may confirm:
        api/remote.py), or None."""
        with self._lock:
            slot = self._open.get(question_id)
            return dict(slot["event"]) if slot is not None else None
