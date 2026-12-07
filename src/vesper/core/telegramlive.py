"""What the phone shows while vesper works (the Telegram plan's T3): typing, an answer appearing as
it is written, a plan's steps. One thread per request sends at most one sign a second, so the
request never waits for Telegram, and only what may be shown early is:

- an answer's words only when the request path said so (``begins``), in whole sentences
  (``chattext.whole``), each draft through the egress gate at the web boundary. The first refusal
  ends the drafts; the finished answer then meets the share rule like any other;
- a step as its capability's id and state, never a value.
"""

import contextlib
import secrets
import threading
import time
from collections.abc import Callable
from typing import Any

from vesper.core import chattext

TYPING_S = 4.0  # Telegram shows "typing" for five seconds


class Live:
    """``draft(id, words)``, ``typing()`` and ``steps(message id, words, last) -> message id`` are
    the channel's own calls; any of them may raise."""

    def __init__(self, stop: threading.Event, *, draft: Callable[[int, str], Any],
                 typing: Callable[[], Any], steps: Callable[[int, str, bool], int],
                 limit: int, every_s: float = 1.0) -> None:  # fmt: skip
        self.stop, self._draft, self._typing, self._send_steps = stop, draft, typing, steps
        self.limit, self.every_s = limit, every_s
        self.draft_id = secrets.randbelow(2**31 - 2) + 1
        self.paused = False  # a question is open: vesper is waiting, not typing
        self._begun = self._open = False
        self._words = ""
        self._steps: dict[int, str] = {}
        self._message = 0
        self._shown = self._steps_shown = ""
        self._last = self._quiet_until = 0.0
        self._ended = threading.Event()
        self._thread = threading.Thread(target=self._run, name="telegram-live", daemon=True)

    # ------------------------------------------------ told by the request path
    def begins(self, may_be_shown: bool) -> None:
        self._begun, self._open = True, may_be_shown

    def text(self, piece: str) -> None:
        if self._begun:
            self._words += piece
            if self.stop.is_set():
                raise KeyboardInterrupt  # the request path's own way to stop an answer

    def step(self, event: Any) -> None:
        from vesper.cli.request import describe_progress

        self._steps[event.number] = describe_progress(event)

    def partial(self) -> str:
        """What had been written when it was stopped."""
        return self._words.strip()[: self.limit]

    # ------------------------------------------------ shown on the phone
    def start(self) -> "Live":
        self._thread.start()
        return self

    def end(self) -> None:
        """Before the reply is sent: no sign of work may come after it."""
        self._ended.set()
        self._thread.join(timeout=3.0)
        if self._message:
            with contextlib.suppress(Exception):
                self._send_steps(self._message, self._steps_text(), True)

    def _steps_text(self) -> str:
        return "\n".join(line for _, line in sorted(self._steps.items()))

    def _run(self) -> None:
        while not self._ended.is_set():
            if not self.paused and time.monotonic() >= self._quiet_until:
                try:
                    self._sign()
                except Exception as error:  # noqa: BLE001 - only how it looks; the reply follows
                    told = getattr(error, "retry_after", 0)
                    self._quiet_until = time.monotonic() + max(told, self.every_s)
                    if not told:
                        self._open = False  # a refused draft: nothing more of it is shown early
            self._ended.wait(self.every_s)

    def _sign(self) -> None:
        ready = chattext.whole(self._words) if self._open else ""
        steps = self._steps_text()
        if ready and ready != self._shown:
            self._draft(self.draft_id, chattext.split(ready, self.limit)[-1])
            self._shown = ready
        elif steps != self._steps_shown:
            self._message = self._send_steps(self._message, steps, False)
            self._steps_shown = steps
        elif time.monotonic() - self._last >= TYPING_S:
            self._typing()
        else:
            return
        self._last = time.monotonic()
