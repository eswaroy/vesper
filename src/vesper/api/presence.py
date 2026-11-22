"""Whether one of this laptop's vesper pages is in front of the owner (2026-11-22).

The owner: "the side orb should only appear when i leave vesper ... if i am in vesper site it should
not appear". The corner orb (``cli/pill.py``) is how vesper stays in sight over other windows; on
vesper's own page it is a second copy of what the page already shows. So each page says when it
comes to the front and when it goes (focus, blur, the tab hidden, the page closed), and says again
every ``BEAT_S`` while it stays in front. A page that stops saying so (a tab that crashed) stops
counting after ``FOR_S``, and the orb comes back by itself.

What is kept is a page's own random id and a time, in memory only: never a window title, an
address or anything about what else is open. The paired phone is never counted: it is not in front
of the laptop. Nothing here grants anything or changes what vesper does; it only hides a window.
"""

import re
import threading
import time
from collections.abc import Callable
from typing import Any

FOR_S = 45.0  # a page in front counts this long after it last said so
BEAT_S = 20.0  # how often a page in front says so again (app.js PRESENCE_BEAT_MS)
MAX_PAGES = 16  # pages counted at once; the oldest goes first
_PAGE = re.compile(r"[A-Za-z0-9_-]{8,64}")


class Presence:
    """``said(body)`` is ``POST /api/presence {page, here}``; ``here()`` whether a page is in
    front now. ``publish(event, kept=False)`` tells the pill (``EventHub.publish``)."""

    def __init__(self, publish: Callable[..., Any], *,
                 clock: Callable[[], float] = time.monotonic) -> None:  # fmt: skip
        self._publish = publish
        self._clock = clock
        self._lock = threading.Lock()
        self._pages: dict[str, float] = {}  # page id -> counted until

    def _anyone(self, now: float) -> bool:
        for page in [p for p, until in self._pages.items() if until <= now]:
            del self._pages[page]
        return bool(self._pages)

    def here(self) -> bool:
        with self._lock:
            return self._anyone(self._clock())

    def said(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        page, here = body.get("page"), body.get("here")
        if not isinstance(page, str) or not _PAGE.fullmatch(page) or not isinstance(here, bool):
            return 400, {"error": "say {page: the page's own id, here: true or false}"}
        now = self._clock()
        with self._lock:
            self._pages.pop(page, None)
            if here:
                self._pages[page] = now + FOR_S
                while len(self._pages) > MAX_PAGES:
                    del self._pages[min(self._pages, key=self._pages.__getitem__)]
            anyone = self._anyone(now)
        # Not kept for replay: a page that reconnects needs no heartbeat from an hour ago.
        self._publish({"type": "presence", "here": anyone, "for": FOR_S}, kept=False)
        return 200, {"here": anyone}
