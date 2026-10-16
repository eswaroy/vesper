"""Reminders said when they fall due (2026-10-10, the owner's request: "if I set a reminder at
1pm it should notify me with voice and a notification that I have a reminder").

A reminder vesper keeps (``memory/reminders.py``) is said once when its time comes: a Windows
notification (``core/notify.toast``), a line spoken in the owner's chosen voice (on this
machine; ``core/voices.py``), and a notice on the page when ``vesper ui`` is open. A reminder
with a day and no time is said at ``DAY_HOUR`` that morning. Nothing is registered with
Windows: the alarm runs while ``vesper ui``, ``vesper tray`` or ``vesper voice`` is open (the
owner's rule for anything at sign-in), and a reminder missed while none was open is said when
one starts, within ``MISSED_WITHIN_S``; older ones are counted by the briefing.

**What is said**: the reminder's words when they are NORMAL. A personal reminder (HIGH: health,
money, people; ``safety/personal.py``) is said only as "a reminder is due" with its number,
because a notification can show on the lock screen and a voice is heard by whoever is in the
room; the page, which already lists reminders in full, shows its words.

**Never twice**: the store claims each reminder with one conditional UPDATE, so two open front
doors never say the same one twice. Every alert writes one content-free trace row
(``executed = maintenance.reminder_alert``: the reminder's number and how late, never its words).

Rules only, no model. ``vesper reminders alerts on|off`` (``data/reminders/alerts.json``).

**The morning briefing** (2026-10-16, ``documents/jarvis-features.md`` section 5) runs beside
the reminders: ``MorningAlarm`` gives ``core/morning``'s day (calendar, reminders, unread mail)
once a morning at the owner's time, only after ``vesper briefing morning HH:MM`` switches it on,
claimed by one file a day so two open front doors give it once.
"""

import contextlib
import json
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

POLL_S = 20.0
DAY_HOUR = 9
MISSED_WITHIN_S = 12 * 3600
SETTINGS_FILENAME = "alerts.json"


@dataclass(frozen=True, slots=True)
class Alert:
    reminder_id: int
    words: str | None  # None for a personal reminder: never on a toast or said aloud
    due: str  # the due label, e.g. "Sat 10 Oct 13:00"
    late_s: float  # how long after its moment it was said (missed while vesper was closed)

    def title(self) -> str:
        return "Reminder" if self.words is not None else f"Reminder {self.reminder_id} is due"

    def sentence(self) -> str:
        """What the notification shows and the voice says."""
        if self.words is None:
            return f"You have a reminder due, number {self.reminder_id}. Open vesper to see it."
        late = f" It was due at {self.due}." if self.late_s >= 15 * 60 else ""
        return f"Reminder: {self.words}.{late}"


def settings_path() -> Path:
    from vesper.memory.reminders import default_path

    return default_path().parent / SETTINGS_FILENAME


def read_settings(path: Path | None = None) -> dict[str, bool]:
    """``{"enabled": ..., "voice": ...}``; both on unless the owner turned them off."""
    settings = {"enabled": True, "voice": True}
    try:
        stored = json.loads((path or settings_path()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return settings
    if isinstance(stored, dict):
        settings.update({k: v for k, v in stored.items() if k in settings and isinstance(v, bool)})
    return settings


def write_settings(settings: dict[str, bool], path: Path | None = None) -> None:
    target = path or settings_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = target.with_suffix(".tmp")
    staged.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    staged.replace(target)  # whole or not at all


class ReminderAlarm:
    """Checks every ``poll_s`` for reminders that have fallen due and says each one once.

    ``open_store`` returns a ``ReminderStore`` or None (nothing asked for yet); ``channels``
    each take an ``Alert`` (toast, voice, page) and a failing one never stops the others or the
    alarm; ``trace`` writes the content-free row."""

    def __init__(
        self,
        open_store: Callable[[], Any],
        channels: Sequence[Callable[[Alert], Any]],
        *,
        trace: Callable[[Alert, list[str]], Any] | None = None,
        clock: Callable[[], float] = time.time,
        poll_s: float = POLL_S,
        day_hour: int = DAY_HOUR,
        missed_within_s: float = MISSED_WITHIN_S,
    ) -> None:
        self.open_store = open_store
        self.channels = tuple(channels)
        self.trace = trace
        self.clock = clock
        self.poll_s = poll_s
        self.day_hour = day_hour
        self.missed_within_s = missed_within_s
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def check(self) -> list[Alert]:
        """One look: every reminder due now, said once. Never raises."""
        now = self.clock()
        try:
            store = self.open_store()
            if store is None:
                return []
            with store:
                due = store.claim_due(
                    now, day_hour=self.day_hour, missed_within_s=self.missed_within_s
                )
        except Exception:  # noqa: BLE001 - a store that cannot be read now is read next time
            return []
        alerts = []
        for reminder in due:
            moment = reminder.alert_moment(self.day_hour) or now
            label = reminder.due.label() if reminder.due is not None else ""
            words = reminder.text if reminder.sensitivity == "NORMAL" else None
            alert = Alert(reminder.id, words, label, max(0.0, now - moment))
            failed = []
            for channel in self.channels:
                try:
                    channel(alert)
                except Exception as error:  # noqa: BLE001 - one channel failing is recorded
                    failed.append(f"{getattr(channel, '__name__', 'channel')}: "
                                  f"{type(error).__name__}")  # fmt: skip
            if self.trace is not None:
                with contextlib.suppress(Exception):  # the alert was given; the row is extra
                    self.trace(alert, failed)
            alerts.append(alert)
        return alerts

    def start(self) -> "ReminderAlarm":
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="vesper-reminder-alarm",
                                            daemon=True)  # fmt: skip
            self._thread.start()
        return self

    def stop(self, timeout: float = 1.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def _run(self) -> None:
        while not self._stop.is_set():
            self.check()
            self._stop.wait(self.poll_s)


# ------------------------------------------------------------------ the front doors' wiring
def say_once(text: str) -> None:
    """The owner's chosen voice (``core/voices.py``; Windows' SAPI voice until they choose),
    on this machine, for one line."""
    from vesper.core.voices import say_once as said

    said(text)


def start_reminder_alarm(
    writer: Any,
    *,
    say: Callable[[str], Any] | None = None,
    page: Callable[[dict[str, Any]], Any] | None = None,
    toast: Callable[[str, str], Any] | None = None,
    settings: dict[str, bool] | None = None,
) -> ReminderAlarm | None:
    """The alarm ``vesper ui``, ``vesper tray`` and ``vesper voice`` run; None when the owner
    turned alerts off. ``writer`` is the front door's own trace writer (one per process; its
    queue takes rows from any thread). ``say`` speaks a line (each front door's own voice, so a
    listening microphone is muted while it speaks); ``page`` publishes to the page."""
    from vesper.core import notify
    from vesper.memory import reminders

    settings = settings if settings is not None else read_settings()
    if not settings["enabled"]:
        return None
    key = reminders.store_key()  # read once: the vault is not asked every twenty seconds

    def open_store() -> Any:
        return reminders.open_if_any(key=key)

    show = toast or notify.toast

    def notification(alert: Alert) -> None:
        show(alert.title(), alert.sentence())

    # The voice last: it blocks while it speaks, and the notice and the page should not wait.
    channels: list[Callable[[Alert], Any]] = [notification]
    if page is not None:

        def page_notice(alert: Alert) -> None:
            page({"type": "reminder", "id": alert.reminder_id, "title": alert.title(),
                  "body": alert.sentence(), "words": alert.words, "due": alert.due})  # fmt: skip

        channels.append(page_notice)
    if say is not None and settings["voice"]:

        def voice(alert: Alert) -> None:
            say(alert.sentence())

        channels.append(voice)

    def trace(alert: Alert, failed: list[str]) -> None:
        writer.submit(alert_record(alert, failed))

    return ReminderAlarm(open_store, channels, trace=trace).start()


def alert_record(alert: Alert, failed: list[str]) -> Any:
    """One content-free row per alert (invariant 1): which reminder, how late, how it was said."""
    from vesper.core.enums import Outcome, ResolutionPath, SideEffectLevel
    from vesper.memory.traces import TraceRecord

    return TraceRecord(
        entry_point="schedule",
        raw_text="reminder alert",  # never the reminder's words
        resolution_path=ResolutionPath.NONE,
        propensity=1.0,
        executed="maintenance.reminder_alert",
        side_effect_level=SideEffectLevel.NONE,
        params_json={
            "reminder_id": alert.reminder_id,
            "late_s": round(alert.late_s),
            "personal": alert.words is None,
            "failed": failed,
        },  # fmt: skip
        outcome=Outcome.EXECUTED,
        latency_ms_total=0,
        decision_detail={"route_reason": "a reminder fell due (core/alarms.py)"},
    )


# ------------------------------------------------------------------ the morning briefing
MORNING_FILENAME = "morning.json"
MORNING_DEFAULT_AT = "08:00"
# A briefing missed by more than this (vesper was not open) is not given late that day.
MORNING_WINDOW_S = 4 * 3600
MORNING_POLL_S = 30.0


def morning_path() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "briefing" / MORNING_FILENAME


def read_morning(path: Path | None = None) -> dict[str, Any]:
    """``{"enabled": ..., "at": "HH:MM"}``: off until the owner switches it on
    (``vesper briefing morning 08:00``)."""
    settings: dict[str, Any] = {"enabled": False, "at": MORNING_DEFAULT_AT}
    try:
        stored = json.loads((path or morning_path()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return settings
    if isinstance(stored, dict):
        if isinstance(stored.get("enabled"), bool):
            settings["enabled"] = stored["enabled"]
        if isinstance(stored.get("at"), str) and clock_time(stored["at"]) is not None:
            settings["at"] = stored["at"]
    return settings


def write_morning(settings: dict[str, Any], path: Path | None = None) -> None:
    target = path or morning_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = target.with_suffix(".tmp")
    staged.write_text(json.dumps({"enabled": bool(settings["enabled"]), "at": settings["at"]},
                                 indent=2), encoding="utf-8")  # fmt: skip
    staged.replace(target)


def clock_time(text: str) -> tuple[int, int] | None:
    """ "08:00" -> (8, 0); None for anything that is not a 24-hour time."""
    import re

    match = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", text.strip())
    return (int(match.group(1)), int(match.group(2))) if match else None


class MorningAlarm:
    """Gives the morning briefing once a day at the owner's time (feature 5), while a front
    door is open. Two front doors open together give it once: each day's briefing is claimed by
    creating one file, which only one of them can create. Settings are read on every look, so
    switching it on or changing the time needs no restart."""

    def __init__(
        self, give: Callable[[], Any], *,
        settings: Callable[[], dict[str, Any]] = read_morning,
        claims: Path | None = None, clock: Callable[[], Any] | None = None,
        poll_s: float = MORNING_POLL_S, window_s: float = MORNING_WINDOW_S,
    ) -> None:  # fmt: skip
        from datetime import datetime

        self.give = give
        self.settings = settings
        self.claims = claims
        self.clock = clock or datetime.now
        self.poll_s = poll_s
        self.window_s = window_s
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def check(self) -> bool:
        """One look: True when the briefing was given now. Never raises."""
        try:
            settings = self.settings()
            hour_minute = clock_time(str(settings.get("at", "")))
            if not settings.get("enabled") or hour_minute is None:
                return False
            now = self.clock()
            moment = now.replace(hour=hour_minute[0], minute=hour_minute[1], second=0,
                                 microsecond=0)  # fmt: skip
            late = (now - moment).total_seconds()
            if late < 0 or late > self.window_s or not self._claim(now.date()):
                return False
        except Exception:  # noqa: BLE001 - a look that fails is tried again next time
            return False
        with contextlib.suppress(Exception):  # given or not, today's claim is spent
            self.give()
        return True

    def _claim(self, day: Any) -> bool:
        return claim_morning(day, self.claims)

    def start(self) -> "MorningAlarm":
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="vesper-morning-briefing",
                                            daemon=True)  # fmt: skip
            self._thread.start()
        return self

    def stop(self, timeout: float = 1.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def _run(self) -> None:
        while not self._stop.is_set():
            self.check()
            self._stop.wait(self.poll_s)


def claim_morning(day: Any, folder: Path | None = None) -> bool:
    """Claim ``day``'s briefing: True for the one caller that creates its file (two front doors
    open together, or a switch turned on after the day's time), False for every other."""
    import os

    folder = folder or morning_path().parent
    folder.mkdir(parents=True, exist_ok=True)
    try:
        handle = os.open(folder / f"morning-{day.isoformat()}.given",
                         os.O_CREAT | os.O_EXCL | os.O_WRONLY)  # fmt: skip
    except FileExistsError:
        return False
    os.close(handle)
    week_ago = time.time() - 7 * 86400
    for old in folder.glob("morning-*.given"):  # vesper's own marks: a week is plenty
        if old.name < f"morning-{day.isoformat()}" and old.stat().st_mtime < week_ago:
            with contextlib.suppress(OSError):
                old.unlink()
    return True


def morning_text(*, since: float | None = None, mark: bool = True) -> tuple[str, Any]:
    """(the briefing's sentences, the day it read) — ``core/morning``'s gather and compose,
    with vesper's own news since the last briefing when it needs the owner. ``mark`` remembers
    that a briefing was given (``cli/briefing``'s one file), as ``vesper briefing`` does."""
    from vesper.cli import briefing as briefing_cli
    from vesper.core import morning

    day = morning.gather()
    if since is None:
        since = briefing_cli.last_briefing() or (time.time() - briefing_cli.DEFAULT_LOOKBACK_S)
    day.vesper = morning.vesper_news(since)
    if mark:
        with contextlib.suppress(OSError):
            briefing_cli.mark_given()
    return morning.compose(day), day


def give_briefing(writer: Any = None, *, entry_point: str = "voice") -> str:
    """The briefing asked for in words ("brief me" in a conversation): the day read now and
    marked given, with one content-free row when the front door has a trace writer."""
    text, day = morning_text()
    if writer is not None:
        with contextlib.suppress(Exception):  # the briefing is said; the row is extra
            writer.submit(morning_record(day, [], entry_point=entry_point, how="asked"))
    return text


def start_morning_alarm(
    writer: Any,
    *,
    say: Callable[[str], Any] | None = None,
    page: Callable[[dict[str, Any]], Any] | None = None,
    toast: Callable[[str, str], Any] | None = None,
) -> MorningAlarm:
    """The morning briefing's alarm for ``vesper ui``, ``vesper tray`` and ``vesper voice``.
    It runs while they are open and gives nothing until the owner switches it on."""
    from vesper.core import morning, notify

    show = toast or notify.toast

    def give() -> None:
        text, day = morning_text()
        failed = []
        channels: list[tuple[str, Callable[[], Any]]] = [  # a notification holds the counts
            ("notification", lambda: show("Good morning", morning.summary(day)))
        ]
        if page is not None:
            channels.append(("page", lambda: page({"type": "briefing", "text": text})))
        if say is not None:  # the voice last: it blocks while it speaks
            channels.append(("voice", lambda: say(text)))
        for name, channel in channels:
            try:
                channel()
            except Exception as error:  # noqa: BLE001 - one channel failing is recorded
                failed.append(f"{name}: {type(error).__name__}")
        with contextlib.suppress(Exception):  # the briefing was given; the row is extra
            writer.submit(morning_record(day, failed))

    return MorningAlarm(give).start()


MORNING_REASONS = {
    "time": "the morning briefing's time (core/alarms.py)",
    "asked": "a briefing asked for in words (core/alarms.give_briefing)",
    "command": "vesper briefing morning now",
}


def morning_record(day: Any, failed: list[str], *, entry_point: str = "schedule",
                   how: str = "time", latency_ms: int = 0) -> Any:  # fmt: skip
    """One content-free row per briefing of the day (invariant 1: it reads the owner's Google
    account): counts only, never a title or a word. ``how``: its time came, it was asked for
    in words, or typed as a command."""
    from vesper.core.enums import Outcome, ResolutionPath, SideEffectLevel
    from vesper.memory.traces import TraceRecord

    return TraceRecord(
        entry_point=entry_point,
        raw_text="morning briefing",  # never what it said
        resolution_path=ResolutionPath.NONE,
        propensity=1.0,
        executed="maintenance.morning_briefing",
        side_effect_level=SideEffectLevel.NETWORK,  # it reads the owner's Google account
        params_json={**day.as_counts(), "how": how, "failed": failed},
        outcome=Outcome.EXECUTED,
        latency_ms_total=latency_ms,
        decision_detail={"route_reason": MORNING_REASONS[how]},
    )
