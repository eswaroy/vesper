"""Whether this laptop is on battery right now (2026-10-03, the owner's "it should know the
laptop's power state" request).

A rule, not a model, and cheap enough to read on every request that reaches the confirmation
gate: Windows already keeps this number updated, so reading it is one ctypes call, not a
measurement vesper has to take. Used for exactly one thing today: **saying so** before a slow
capability runs on battery, next to its already-measured cost (``safety/confirm.py``). It
never changes *what* runs — model choice is `core/local_llm.py` and
`core/model_registry.py`'s job, already tuned and measured for the GPU/CPU/memory limits that
actually matter; this module only adds a sentence to what the person is shown.

``read()`` touches the OS and is not called from a pure function: callers that must stay pure
(``confirm.decide``) take a ``PowerStatus | None`` instead, read once by *their* caller, the
same pattern ``local_llm.LocalModel`` uses for ``gpu()`` and ``ram()``.
"""

import sys
from dataclasses import dataclass

SLOW_MS = 5_000  # a capability's p95 at or above this is worth mentioning on battery
LOW_PCT = 30  # worth naming the percentage once it is this low


@dataclass(frozen=True, slots=True)
class PowerStatus:
    on_battery: bool
    percent: int | None  # 0-100, or None when Windows does not report one (always plugged in)

    def note(self) -> str | None:
        """One short clause for the confirmation gate's cost line, or None when there is
        nothing worth saying (plugged in, or no battery to report)."""
        if not self.on_battery:
            return None
        if self.percent is not None and self.percent <= LOW_PCT:
            return f"on battery, {self.percent}%"
        return "on battery"


def read() -> PowerStatus | None:
    """The current power state, or ``None`` off Windows or when it cannot be read (a desktop
    with no battery reports ``on_battery=False`` instead of ``None``; only a real failure to
    ask the OS is ``None``, so a caller can tell "plugged in" from "could not find out")."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class SystemPowerStatus(ctypes.Structure):
        _fields_ = [  # noqa: RUF012
            ("ac_line_status", ctypes.c_ubyte),
            ("battery_flag", ctypes.c_ubyte),
            ("battery_life_percent", ctypes.c_ubyte),
            ("reserved", ctypes.c_ubyte),
            ("battery_life_time", wintypes.DWORD),
            ("battery_full_life_time", wintypes.DWORD),
        ]

    status = SystemPowerStatus()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
        return None
    # ac_line_status: 0 offline, 1 online, 255 unknown. battery_flag 128 = no battery present.
    # battery_life_percent 255 = unknown; treated as "not reported", never as 255%.
    on_battery = status.ac_line_status == 0
    percent = status.battery_life_percent
    reported = percent != 255 and status.battery_flag != 128  # 255 or "no battery": unknown
    return PowerStatus(on_battery, percent if reported else None)
