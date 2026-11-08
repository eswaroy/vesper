"""The one thread that owns the session, and the page's way of asking (2026-10-04).

``vesper ui`` runs the tray's architecture (``cli/overlay.RequestRunner``): one thread opens the
session and runs every request on it, one at a time, because SQLite connections never cross
threads. ``SessionThread`` adds one thing, **without changing a line of the tray's code**:
running any function on that thread, so undo, a rating or the explorer use the same session the
requests do, in the same queue.

``PageConfirm`` and ``PageChooser`` are the confirmation gate's question and the top-three pick,
put to the page through the event hub. They are what ``run_request`` is given in place of the
terminal's ``AskToConfirm`` and ``AskThePerson``: the gate itself, and every rule it enforces,
is unchanged (``safety/confirm.py``).
"""

import contextlib
import threading
from collections.abc import Callable
from typing import Any

from vesper.api.events import EventHub
from vesper.api.present import gate_view
from vesper.cli.overlay import RequestRunner
from vesper.core.enums import ResolutionPath

_CALL = object()  # marks a function, not a typed request, in the runner's queue


class SessionThread(RequestRunner):
    """``RequestRunner`` plus ``call``: run ``function(session)`` on the session's thread."""

    def submit_call(
        self, function: Callable[[Any], Any], *, sink: Callable[[str], None] | None = None
    ) -> None:
        """Queue ``function(session)``; whatever it prints goes to ``sink``. Does not wait."""
        self._queue.put((_CALL, function, sink))

    def call(
        self, function: Callable[[Any], Any], *, sink: Callable[[str], None] | None = None,
        timeout: float = 600.0,
    ) -> Any:  # fmt: skip
        """Run ``function(session)`` on the session thread and return its result (or raise)."""
        done = threading.Event()
        box: dict[str, Any] = {}

        def wrapped(session: Any) -> None:
            try:
                box["value"] = function(session)
            except Exception as error:  # noqa: BLE001 - handed back to the caller's thread
                box["error"] = error
            finally:
                done.set()

        self.submit_call(wrapped, sink=sink)
        if not done.wait(timeout):
            raise TimeoutError("the session thread did not answer in time")
        if "error" in box:
            raise box["error"]
        return box.get("value")

    def _one(self, session: Any, *item: Any) -> None:
        if not item or item[0] is not _CALL:
            super()._one(session, *item)  # the tray's own way, unchanged
            return
        _, function, sink = item
        routed = (
            self.output.to(sink)
            if self.output is not None and sink is not None
            else contextlib.nullcontext()
        )
        try:
            with routed:
                function(session)
        except Exception as error:  # noqa: BLE001 - one call failing never stops the thread
            if sink is not None:
                sink(f"\nerror: {type(error).__name__}: {error}\n")


class PageConfirm:
    """The gate's question, put on the page (called on the session thread).

    True only for the page's explicit "Go ahead"; None when nobody answered (the gate then
    runs nothing and records that nobody could be asked). ``heard``: the words, when they were
    spoken into the page, shown above the plan so a mis-hearing is caught before anything runs.
    """

    def __init__(self, hub: EventHub, request_id: str, *, heard: str | None = None,
                 patient: bool = False) -> None:  # fmt: skip
        self.hub = hub
        self.request_id = request_id
        self.heard = heard
        self.patient = patient  # the phone's own request: its page may be asleep in a pocket

    def __call__(self, gate: Any) -> bool | None:
        # `always`: what always asks (IRREVERSIBLE, ALWAYS_CONFIRM) is confirmed on the laptop
        # only; the paired phone may say no to it, never go ahead (api/remote.py, 2026-10-18).
        always = bool(getattr(gate, "always", False))
        answer = self.hub.ask("confirm", {"rid": self.request_id, "gate": gate_view(gate),
                                          "heard": self.heard, "always": always},
                              patient=self.patient)  # fmt: skip
        if answer is None:
            return None
        return answer is True


class PageChooser:
    """Two capabilities too close to call: the page shows the top three and the person picks."""

    path = ResolutionPath.CLARIFY

    def __init__(self, hub: EventHub, request_id: str) -> None:
        self.hub = hub
        self.request_id = request_id

    def choose(self, text: str, candidates: Any) -> Any:
        shortlist = list(candidates[:3])
        options = [
            {
                "id": m.spec.id,
                "score": round(float(m.score), 2),
                "description": m.spec.intent.description,
            }  # fmt: skip
            for m in shortlist
        ]
        picked = self.hub.ask("choose", {"rid": self.request_id, "candidates": options})
        if isinstance(picked, int) and not isinstance(picked, bool) and 0 <= picked < len(options):
            return shortlist[picked]
        return None
