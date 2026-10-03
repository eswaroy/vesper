"""Whether this machine is offline right now (Phase 5, offline mode; plan section 27).

**Asking costs nothing and sends nothing.** Windows keeps its own answer (WinINet's
``InternetGetConnectedState``: is any connection up, through a network adapter, a modem or a
proxy); reading it is one local call, well under a millisecond, and no packet leaves the
machine to find out. It can say "connected" for a network that has no internet behind it
(a hotel's portal, a router with no line); that case is still caught where it always was, by
the cascade's first-word timeout and failover, so this check only ever saves time, never trusts
a connection it cannot see.

**Offline is an explicit mode, not a string of per-request failures**: when Windows says no
connection is up, the resolver leaves out every capability that needs the network (and says so
when one was the best fit), a model answer goes straight to the local model (no ten-second wait
per hosted rung), and the trace row says the request was decided offline. ``--offline`` forces
the mode whatever Windows says. Tools, actions and the corpus keep working.

Off Windows, or when the call fails, the answer is "not known to be offline": the mode never
turns on by guesswork.
"""

import sys
import time

CACHE_S = 5.0  # an answer is reused this long: one call per burst of requests, not per stage
_cached: tuple[float, bool | None] | None = None


def connected() -> bool | None:
    """True or False from Windows itself; None off Windows or when it cannot be asked."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    try:
        wininet = ctypes.windll.wininet  # type: ignore[attr-defined]  (Windows only, checked above)
        flags = wintypes.DWORD(0)
        return bool(wininet.InternetGetConnectedState(ctypes.byref(flags), 0))
    except (AttributeError, OSError):
        return None


def offline_now(clock=time.monotonic) -> bool:
    """True only when Windows says no connection is up (cached ``CACHE_S`` seconds)."""
    global _cached
    now = clock()
    if _cached is None or now - _cached[0] > CACHE_S:
        _cached = (now, connected())
    return _cached[1] is False


def forget_cached() -> None:
    """For tests, and after the machine wakes: ask Windows again next time."""
    global _cached
    _cached = None
