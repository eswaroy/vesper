"""Staying reachable with the lid closed (W13, documents/phone-continuity.md section 2).

The owner's idea: give vesper a task from the phone while away. A sleeping laptop freezes every
desktop program, vesper included, so the working case is a laptop that stays on with its lid
closed. **Off until the owner types ``vesper remote stay on``**, which changes one Windows setting:
the lid's action **while plugged in**, from what it is to "do nothing". On battery the lid still
does what it did, so a laptop unplugged and put in a bag still sleeps.

While it is on, ``StayAwake`` holds the system awake on its own thread (the documented
``SetThreadExecutionState``: nothing is left set if vesper stops), only while plugged in, and it
**sleeps the laptop itself if it runs hot** three readings running: a closed laptop in a bag is the
one way this mode could do harm, and nobody is there to notice.

``vesper remote stay off`` puts back the exact setting it found. A Windows setting is the owner's:
nothing here changes it except that typed command.
"""

import contextlib
import json
import re
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

LID_ACTIONS = {0: "do nothing", 1: "sleep", 2: "hibernate", 3: "shut down"}
DO_NOTHING = 0
EVERY_S = 30.0
READ_TEMPERATURE_EVERY_S = 60.0
# The firmware's own thermal zone, read without admin rights. 45 C idle on this laptop (2026-11-07,
# on battery). Laptops throttle near 95-100 C; 90 here leaves room, in a bag, with nobody near.
HOT_C = 90.0
COOLED_C = 75.0
HOT_READINGS = 3
# ES_CONTINUOUS | ES_SYSTEM_REQUIRED: the system, not the display. Cleared with ES_CONTINUOUS alone.
_ES_CONTINUOUS = 0x80000000
_ES_SYSTEM_REQUIRED = 0x00000001
_TEMPERATURE = (
    "(Get-CimInstance Win32_PerfFormattedData_Counters_ThermalZoneInformation | "
    "Measure-Object -Property HighPrecisionTemperature -Maximum).Maximum"
)
_CURRENT = re.compile(r"Current (AC|DC) Power Setting Index:\s*0x([0-9a-fA-F]+)")


class ReachableError(RuntimeError):
    """Windows did not do what was asked: nothing is said to be on that is not."""


@dataclass(frozen=True, slots=True)
class Lid:
    plugged_in: int
    on_battery: int

    def said(self, value: int) -> str:
        return LID_ACTIONS.get(value, f"setting {value}")


def _path() -> Path:
    from vesper.api.remote import default_dir

    return default_dir() / "reachable.json"


def _read() -> dict[str, Any]:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(data: dict[str, Any]) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8", newline="\n")
    temporary.replace(path)


def is_on() -> bool:
    return _read().get("on") is True


def _powercfg(*arguments: str, run: Callable[..., Any] | None = None) -> str:
    from vesper.core.binaries import resolve_binary

    runner = run or subprocess.run
    done = runner(  # noqa: S603 - a fixed program, fixed settings; no words of anyone's
        [str(resolve_binary("powercfg")), *arguments],
        capture_output=True, text=True, timeout=20, check=False,
    )  # fmt: skip
    if done.returncode != 0:
        raise ReachableError(f"Windows refused the power setting (exit {done.returncode})")
    return done.stdout or ""


def read_lid(*, run: Callable[..., Any] | None = None) -> Lid | None:
    """What closing the lid does now, from Windows itself; None when it cannot be read. ``/qh``:
    a plain ``/q`` hides this setting on some laptops, this one among them (found 2026-11-07)."""
    try:
        text = _powercfg("/qh", "SCHEME_CURRENT", "SUB_BUTTONS", "LIDACTION", run=run)
    except (OSError, subprocess.SubprocessError, ReachableError, KeyError):
        return None
    found = {kind: int(value, 16) for kind, value in _CURRENT.findall(text)}
    if "AC" not in found or "DC" not in found:
        return None
    return Lid(found["AC"], found["DC"])


def _set_plugged_in(value: int, *, run: Callable[..., Any] | None = None) -> None:
    _powercfg("/setacvalueindex", "SCHEME_CURRENT", "SUB_BUTTONS", "LIDACTION", str(value), run=run)
    _powercfg("/setactive", "SCHEME_CURRENT", run=run)


def turn_on(*, run: Callable[..., Any] | None = None) -> Lid:
    """Lid does nothing while plugged in; the setting it found is kept, and read back to be sure.
    Returns the lid as it was. On twice keeps the first setting found: off restores the owner's."""
    before = read_lid(run=run)
    if before is None:
        raise ReachableError("Windows did not say what closing the lid does here")
    saved = _read()
    original = saved["lid_before"] if saved.get("on") is True else before.plugged_in
    _set_plugged_in(DO_NOTHING, run=run)
    now = read_lid(run=run)
    if now is None or now.plugged_in != DO_NOTHING:
        with contextlib.suppress(OSError, subprocess.SubprocessError, ReachableError):
            _set_plugged_in(before.plugged_in, run=run)
        raise ReachableError("Windows did not keep the new lid setting: it was put back")
    _write({"on": True, "lid_before": original, "since": time.time()})
    return Lid(original, before.on_battery)


def turn_off(*, run: Callable[..., Any] | None = None) -> int | None:
    """The lid as it was found, and off. Returns the setting restored; None when it was not on."""
    saved = _read()
    if saved.get("on") is not True:
        return None
    original = saved.get("lid_before")
    if not isinstance(original, int) or original not in LID_ACTIONS:
        original = 1  # never leave a closed laptop running on an unreadable record
    _set_plugged_in(original, run=run)
    _write({"on": False})
    return original


def temperature_c(*, run: Callable[..., Any] | None = None) -> float | None:
    """The hottest thermal zone Windows reports, read without admin rights; None when it says
    nothing. PowerShell starts in about a third of a second: read once a minute, only while on."""
    from vesper.core.binaries import resolve_binary

    runner = run or subprocess.run
    try:
        done = runner(  # noqa: S603 - a fixed program and script
            [str(resolve_binary("powershell")), "-NoProfile", "-NonInteractive", "-Command",
             _TEMPERATURE],
            capture_output=True, text=True, timeout=20, check=False,
        )  # fmt: skip
        tenths_kelvin = float((done.stdout or "").strip())
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return None
    celsius = tenths_kelvin / 10.0 - 273.15
    return round(celsius, 1) if -20.0 < celsius < 130.0 else None


def _hold() -> None:
    import ctypes

    ctypes.windll.kernel32.SetThreadExecutionState(_ES_CONTINUOUS | _ES_SYSTEM_REQUIRED)


def _release() -> None:
    import ctypes

    ctypes.windll.kernel32.SetThreadExecutionState(_ES_CONTINUOUS)


def _sleep_now() -> None:
    import ctypes

    ctypes.windll.powrprof.SetSuspendState(0, 0, 0)  # sleep, not hibernate; wake events allowed


class StayAwake:
    """The thread that keeps the system up while the owner's switch is on and the laptop is
    plugged in. Every part of the machine is handed in, so the tests touch nothing of Windows.

    ``state``: ``off``, ``battery`` (Windows may sleep, as it would), ``held``, ``hot``. A hot
    laptop goes to sleep once and stays released until it has cooled, so it never loops."""

    def __init__(self, *, on: Callable[[], bool] = is_on, power: Callable[[], Any] | None = None,
                 temperature: Callable[[], float | None] = temperature_c,
                 hold: Callable[[], None] = _hold, release: Callable[[], None] = _release,
                 sleep: Callable[[], None] = _sleep_now,
                 said: Callable[[str, str], None] | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:  # fmt: skip
        self._on, self._temperature = on, temperature
        self._power = power
        self._hold, self._release, self._sleep = hold, release, sleep
        self._said = said or (lambda title, body: None)
        self._clock = clock
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._holding = False
        self._hot_readings = 0
        self._last_read = float("-inf")
        self.state = "off"
        self.temperature: float | None = None

    def _plugged_in(self) -> bool:
        if self._power is not None:
            status = self._power()
        else:
            from vesper.core import power

            status = power.read()
        return status is not None and not status.on_battery

    def tick(self) -> str:
        if not self._on():
            self._let_go()
            self.state = "off"
            return self.state
        if self._clock() - self._last_read >= READ_TEMPERATURE_EVERY_S:
            self._last_read = self._clock()
            self.temperature = self._temperature()
            if self.temperature is not None and self.temperature >= HOT_C:
                self._hot_readings += 1
            elif self.temperature is None or self.temperature < COOLED_C:
                self._hot_readings = 0
        if self._hot_readings >= HOT_READINGS:
            if self.state != "hot":
                self.state = "hot"
                self._let_go()
                self._said("Your laptop ran hot", "vesper put it to sleep. Plug it in somewhere "
                           "open, or open the lid, then wake it.")  # fmt: skip
                self._sleep()
            return self.state
        if not self._plugged_in():
            self._let_go()
            self.state = "battery"
            return self.state
        if not self._holding:
            self._hold()
            self._holding = True
        self.state = "held"
        return self.state

    def _let_go(self) -> None:
        if self._holding:
            self._release()
            self._holding = False

    def _run(self) -> None:
        try:
            while not self._stop.is_set():
                with contextlib.suppress(Exception):  # a bad reading must not end the guard
                    self.tick()
                self._stop.wait(EVERY_S)
        finally:
            self._let_go()

    def start(self) -> "StayAwake":
        self._thread = threading.Thread(target=self._run, name="vesper-stay-awake", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(2.0)


def running_here(port: int, *, timeout: float = 0.5) -> bool:
    """Is ``vesper ui`` answering on this machine? A connection to 127.0.0.1, nothing sent."""
    import socket

    with contextlib.suppress(OSError), socket.create_connection(("127.0.0.1", port), timeout):
        return True
    return False


def last_background_failure() -> str:
    """Why the last start with no console failed; "" when it did not, or none has been tried."""
    from vesper.api.remote import default_dir

    try:
        return (default_dir() / "background.txt").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def check(*, port: int, run: Callable[..., Any] | None = None) -> list[tuple[str, bool, str]]:
    """Each thing the owner's idea needs, read now and read-only: (what, fine, what to do)."""
    from vesper.api import remote
    from vesper.capabilities.actions import signin
    from vesper.core import power

    lid = read_lid(run=run)
    status = power.read()
    plugged = status is not None and not status.on_battery
    settings = remote.current()
    lid_said = "unreadable" if lid is None else lid.said(lid.plugged_in)
    heat = temperature_c(run=run)
    return [
        ("remote access", settings is not None, "vesper remote on"),
        ("vesper ui is running", running_here(port),
         f"last start failed: {last_background_failure()}" if last_background_failure()
         else "vesper ui, or vesper remote startup on"),
        ("starts when you sign in", signin.registered() is not None, "vesper remote startup on"),
        (f"lid while plugged in: {lid_said}", lid is not None and lid.plugged_in == DO_NOTHING,
         "vesper remote stay on"),
        ("plugged in", plugged, "a closed laptop stays up only while plugged in"),
        (f"temperature: {'unreadable' if heat is None else f'{heat:.0f} C'}",
         heat is not None and heat < HOT_C, "without a reading the hot-laptop guard cannot act"),
    ]  # fmt: skip
