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

**Calendar alerts** (2026-10-16, section 6 of the same record): ``CalendarAlarm`` says each timed
event on the owner's Google Calendar a few minutes before it starts ("Standup starts in 10
minutes."), a private one as "a private event", only after ``vesper google alerts on``.

**Kaggle runs** (2026-10-16, the engineer features, ``documents/engineer-features.md``):
``KaggleRunAlarm`` watches only the runs vesper itself started (``kaggle.run``) and says, once,
when each one ends and what its loss did, or that the loss went NaN while it runs.
"""

import contextlib
import json
import math
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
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
                due += self._at_places(store, now)
        except Exception:  # noqa: BLE001 - a store that cannot be read now is read next time
            return []
        alerts = []
        for reminder in due:
            if reminder.place:  # said as the phone arrived or left (core/nodes.py): never late
                words = reminder.text if reminder.sensitivity == "NORMAL" else None
                alert = Alert(reminder.id, words, reminder.as_item()["due"], 0.0)
                self._say(alert)
                alerts.append(alert)
                continue
            moment = reminder.alert_moment(self.day_hour) or now
            label = reminder.due.label() if reminder.due is not None else ""
            words = reminder.text if reminder.sensitivity == "NORMAL" else None
            alert = Alert(reminder.id, words, label, max(0.0, now - moment))
            self._say(alert)
            alerts.append(alert)
        return alerts

    def _say(self, alert: Alert) -> None:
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

    @staticmethod
    def _at_places(store: Any, now: float) -> list[Any]:
        """Reminders waiting for the phone to arrive at or leave a place, claimed once each."""
        from vesper.core import nodes

        events = nodes.recent(now - nodes.KEEP_S, now=now)
        return store.claim_place(events, now) if events else []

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
    attention: Any = None,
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
    if attention is not None:  # W08: one policy decides when and where it is said

        def offered(alert: Alert) -> None:
            _offered(attention, "reminder", alert.title(), alert.sentence(),
                     voice=settings["voice"], facts={"reminder_id": alert.reminder_id})  # fmt: skip

        channels, page, say = [offered], None, None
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
    attention: Any = None,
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
        if attention is not None:  # W08: one policy; the briefing itself is spoken and shown
            channels = [("attention", lambda: _offered(attention, "morning", "Good morning",
                                                       morning.summary(day), spoken=text,
                                                       page_text=text, voice=True))]  # fmt: skip
        elif page is not None:
            channels.append(("page", lambda: page({"type": "briefing", "text": text})))
        if say is not None and attention is None:  # the voice last: it blocks while it speaks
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


# ------------------------------------------------------------------ calendar alerts
CALENDAR_FILENAME = "calendar-alerts.json"
CALENDAR_BEFORE_MIN = 10  # the owner's example: "standup in 10 minutes"
CALENDAR_BEFORE_RANGE = (1, 120)
CALENDAR_LOOK_S = 15.0  # how often the events in hand are held against the clock
CALENDAR_FETCH_S = 300.0  # how often Google is asked for what is coming
CALENDAR_RETRY_S = 1800.0  # after Google's sign-in ended: how often it is tried again
CALENDAR_HORIZON_S = 3 * 3600  # how far ahead each read looks
CALENDAR_LATE_S = 120  # an event that began longer ago than this is not announced
NOT_ANNOUNCED = frozenset({"outOfOffice"})  # nothing to go to
SIGNED_OUT = "signed_out"


def calendar_path() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "google" / CALENDAR_FILENAME


def read_calendar_alerts(path: Path | None = None) -> dict[str, Any]:
    """``{"enabled", "before" (minutes), "voice"}``: off until ``vesper google alerts on``."""
    settings: dict[str, Any] = {"enabled": False, "before": CALENDAR_BEFORE_MIN, "voice": True}
    try:
        stored = json.loads((path or calendar_path()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return settings
    if isinstance(stored, dict):
        for name in ("enabled", "voice"):
            if isinstance(stored.get(name), bool):
                settings[name] = stored[name]
        before = stored.get("before")
        low, high = CALENDAR_BEFORE_RANGE
        if isinstance(before, int) and not isinstance(before, bool) and low <= before <= high:
            settings["before"] = before
    return settings


def write_calendar_alerts(settings: dict[str, Any], path: Path | None = None) -> None:
    target = path or calendar_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = target.with_suffix(".tmp")
    kept = {"enabled": bool(settings["enabled"]), "before": int(settings["before"]),
            "voice": bool(settings["voice"])}  # fmt: skip
    staged.write_text(json.dumps(kept, indent=2), encoding="utf-8")
    staged.replace(target)


@dataclass(frozen=True, slots=True)
class EventAlert:
    key: str  # never shown: which occurrence was said
    start: datetime
    title: str | None  # None: a private event, never said or shown
    minutes: int  # whole minutes until it starts when said; 0: it is starting now

    def sentence(self) -> str:
        """What the voice says."""
        what = self.title if self.title is not None else "A private event"
        if self.minutes <= 0:
            return f"{what} is starting now."
        if self.minutes == 1:
            return f"{what} starts in a minute."
        return f"{what} starts in {self.minutes} minutes."

    def body(self) -> str:
        """What the notification and the page show: the sentence and the time."""
        from vesper.core.morning import spoken_time

        return f"{self.sentence()[:-1]} ({spoken_time(self.start)})."


def claim_alert(key: str, folder: Path | None = None) -> bool:
    """Claim one occurrence's alert: True for the one caller that creates its file (two front
    doors open together say it once), False for every other. Marks older than two days go."""
    import os

    folder = folder or calendar_path().parent / "alerted"
    folder.mkdir(parents=True, exist_ok=True)
    try:
        handle = os.open(folder / f"{key}.given", os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    os.close(handle)
    two_days_ago = time.time() - 2 * 86400
    for old in folder.glob("*.given"):  # vesper's own marks
        with contextlib.suppress(OSError):
            if old.stat().st_mtime < two_days_ago:
                old.unlink()
    return True


class CalendarAlarm:
    """Says each timed event on the owner's Google Calendar ``before`` minutes before it starts
    (feature 6), while a front door is open, once the owner switches it on.

    Google is asked what the next three hours hold every ``fetch_s`` (never while switched off,
    never offline); the events in hand are held against the clock every ``look_s``. Each
    occurrence is claimed by one file, so two front doors say it once and a moved event is said
    again at its new time. ``show`` takes a notification's title and body; ``page`` a message;
    ``say`` a sentence; ``trace`` a row. A failing channel never stops the others."""

    def __init__(
        self, *, show: Callable[[str, str], Any],
        page: Callable[[dict[str, Any]], Any] | None = None,
        say: Callable[[str], Any] | None = None,
        trace: Callable[[Any], Any] | None = None,
        fetch: Callable[[datetime], list[Any]] | None = None,
        settings: Callable[[], dict[str, Any]] = read_calendar_alerts,
        claims: Path | None = None, clock: Callable[[], datetime] | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        offline: Callable[[], bool] | None = None,
        look_s: float = CALENDAR_LOOK_S, fetch_s: float = CALENDAR_FETCH_S,
        retry_s: float = CALENDAR_RETRY_S, attention: Any = None,
    ) -> None:  # fmt: skip
        self.show, self.page, self.say, self.trace = show, page, say, trace
        self.attention = attention  # W08: the one policy, when a front door runs it
        self.fetch = fetch
        self.settings = settings
        self.claims = claims
        self.clock = clock or datetime.now
        self.monotonic = monotonic
        self.offline = offline
        self.look_s, self.fetch_s, self.retry_s = look_s, fetch_s, retry_s
        self.events: list[Any] = []
        self.paused = ""  # why Google is not being read ("" while it is)
        self._fetched_at: float | None = None
        self._session: Any = None
        self._gate: Any = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def check(self) -> list[EventAlert]:
        """One look: every event whose moment has come, said once. Never raises."""
        try:
            settings = self.settings()
        except Exception:  # noqa: BLE001 - a setting that cannot be read is read next time
            return []
        if not settings.get("enabled"):
            self._forget()  # switched off: nothing in hand, nothing read, no session kept
            return []
        now = self.clock()
        self._refresh(now)
        before = timedelta(minutes=int(settings.get("before", CALENDAR_BEFORE_MIN)))
        alerts = []
        for event in list(self.events):
            if event.start is None or event.kind in NOT_ANNOUNCED or not event.key:
                continue
            if now < event.start - before or (now - event.start).total_seconds() > CALENDAR_LATE_S:
                continue
            try:
                if not claim_alert(event.key, self.claims):
                    continue
            except OSError:
                continue
            minutes = max(0, math.ceil((event.start - now).total_seconds() / 60))
            alert = EventAlert(event.key, event.start, event.title, minutes)
            failed = self._tell(alert, voice=bool(settings.get("voice", True)))
            if self.trace is not None:
                with contextlib.suppress(Exception):  # the alert was given; the row is extra
                    self.trace(calendar_alert_record(alert, failed))
            alerts.append(alert)
        return alerts

    def _tell(self, alert: EventAlert, *, voice: bool) -> list[str]:
        if self.attention is not None:
            try:
                _offered(self.attention, "calendar", "Calendar", alert.body(),
                         spoken=alert.sentence(), voice=voice)  # fmt: skip
            except Exception as error:  # noqa: BLE001 - recorded, as a failing channel is
                return [f"attention: {type(error).__name__}"]
            return []
        channels: list[tuple[str, Callable[[], Any]]] = [
            ("notification", lambda: self.show("Calendar", alert.body()))
        ]
        if self.page is not None:
            page = self.page
            channels.append(("page", lambda: page({"type": "calendar", "title": "Calendar",
                                                   "body": alert.body()})))  # fmt: skip
        if self.say is not None and voice:  # the voice last: it blocks while it speaks
            say = self.say
            channels.append(("voice", lambda: say(alert.sentence())))
        failed = []
        for name, channel in channels:
            try:
                channel()
            except Exception as error:  # noqa: BLE001 - one channel failing is recorded
                failed.append(f"{name}: {type(error).__name__}")
        return failed

    def _refresh(self, now: datetime) -> None:
        wait = self.retry_s if self.paused == SIGNED_OUT else self.fetch_s
        if self._fetched_at is not None and self.monotonic() - self._fetched_at < wait:
            return
        from vesper.core import network

        offline = False
        with contextlib.suppress(Exception):  # not knowing is not offline
            offline = bool((self.offline or network.offline_now)())
        if offline:
            return  # what was read before still counts; Google is asked at the next look
        self._fetched_at = self.monotonic()
        try:
            self.events = (self.fetch or self._read)(now)
        except Exception as error:  # noqa: BLE001 - said once when it is the sign-in, else kept
            from vesper.capabilities.tools.google import NotSignedIn

            if isinstance(error, NotSignedIn):
                if self.paused != SIGNED_OUT:
                    self._signed_out()
                self.paused = SIGNED_OUT
                self.events = []
            else:
                self.paused = "unreachable"  # the events read before are kept
            return
        self.paused = ""

    def _signed_out(self) -> None:
        """Said once (never aloud: nobody asked for it now), and one row."""
        with contextlib.suppress(Exception):
            self.show("Calendar alerts paused", "Google's sign-in has ended: run vesper google "
                      "auth at a terminal. Alerts start again by themselves after it.")  # fmt: skip
        if self.trace is not None:
            with contextlib.suppress(Exception):
                self.trace(calendar_alert_record(None, [], paused=SIGNED_OUT))

    def _read(self, now: datetime) -> list[Any]:
        from vesper.core import morning

        if self._gate is None:
            from vesper.safety.redaction import Redactor
            from vesper.safety.sensitivity import EgressGate

            self._gate = EgressGate(Redactor())
        if self._session is None:
            self._session = morning._google_session()
        first = now - timedelta(seconds=CALENDAR_LATE_S)
        last = now + timedelta(seconds=CALENDAR_HORIZON_S)
        return morning.calendar_between(self._session, first, last, self._gate)

    def _forget(self) -> None:
        self.events, self._fetched_at, self.paused = [], None, ""
        session, self._session = self._session, None
        if session is not None:
            with contextlib.suppress(Exception):
                session.close()

    def start(self) -> "CalendarAlarm":
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="vesper-calendar-alarm",
                                            daemon=True)  # fmt: skip
            self._thread.start()
        return self

    def stop(self, timeout: float = 1.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
        self._forget()

    def _run(self) -> None:
        while not self._stop.is_set():
            self.check()
            self._stop.wait(self.look_s)


def start_calendar_alarm(
    writer: Any,
    *,
    say: Callable[[str], Any] | None = None,
    page: Callable[[dict[str, Any]], Any] | None = None,
    toast: Callable[[str, str], Any] | None = None,
    attention: Any = None,
) -> CalendarAlarm:
    """Calendar alerts for ``vesper ui``, ``vesper tray`` and ``vesper voice``. It runs while
    they are open, reads the switch at every look, and reads nothing until it is on."""
    from vesper.core import notify

    def trace(record: Any) -> None:
        writer.submit(record)

    return CalendarAlarm(
        show=toast or notify.toast, page=page, say=say, trace=trace, attention=attention
    ).start()


def calendar_alert_record(alert: EventAlert | None, failed: list[str], *,
                          paused: str = "") -> Any:  # fmt: skip
    """One content-free row per alert (or per pause): how long before, whether private, how it
    was said; never a title, a time or an event's id."""
    from vesper.core.enums import Outcome, ResolutionPath, SideEffectLevel
    from vesper.memory.traces import TraceRecord

    params: dict[str, Any] = (
        {"paused": paused} if alert is None
        else {"minutes": alert.minutes, "private": alert.title is None, "failed": failed}
    )  # fmt: skip
    return TraceRecord(
        entry_point="schedule",
        raw_text="calendar alert",  # never the event's title
        resolution_path=ResolutionPath.NONE,
        propensity=1.0,
        executed="maintenance.calendar_alert",
        side_effect_level=SideEffectLevel.NETWORK,  # it reads the owner's Google Calendar
        params_json=params,
        outcome=Outcome.FAILED if alert is None else Outcome.EXECUTED,
        error="Google's sign-in has ended" if alert is None else None,
        latency_ms_total=0,
        decision_detail={"route_reason": "an event on the calendar is near (core/alarms.py)"},
    )


# ------------------------------------------------------------------ every alarm, one call
ALARMS = (
    ("reminders will not be said when due", "start_reminder_alarm"),
    ("the morning briefing will not be given", "start_morning_alarm"),
    ("calendar alerts will not be given", "start_calendar_alarm"),
    ("Kaggle runs will not be watched", "start_kaggle_alarm"),
    ("GitHub CI runs will not be watched", "start_github_alarm"),
    ("commitment risks will not be said", "start_commitment_alarm"),
    ("canary sightings will not be said", "start_canary_alarm"),
    ("the night shift will not run", "start_night_shift"),
)


def start_night_shift(writer: Any, *, say: Any = None, page: Any = None,
                      attention: Any = None) -> Any:  # fmt: skip
    """S10 (``jobs/nightshift.py``): every front door runs the supervisor; it does nothing
    until the owner types `vesper nightshift on`, reads that switch every 30 s (no restart), and
    only one vesper process at a time runs tasks (an OS-released lock)."""
    from vesper.jobs.nightshift import NightShift

    return NightShift(writer).start()


# ------------------------------------------------------------------ canaries (S2)
CANARY_POLL_S = 15.0  # one stat a poll; a sighting made outside a request is said within this


class CanaryAlarm:
    """Settles canary sightings made outside a request (an alarm's own Google read, the
    briefing): its row and its alarm (``safety/canaries.settle``; a request settles its own).
    Claimed per sighting, so two front doors say each once."""

    def __init__(self, writer: Any, poll_s: float = CANARY_POLL_S) -> None:
        self.writer, self.poll_s = writer, poll_s
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def check(self) -> int:
        from vesper.safety import canaries

        return canaries.settle(self.writer)

    def start(self) -> "CanaryAlarm":
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="vesper-canary-alarm",
                                            daemon=True)  # fmt: skip
            self._thread.start()
        return self

    def stop(self, timeout: float = 1.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def _run(self) -> None:
        while not self._stop.is_set():
            with contextlib.suppress(Exception):  # an alarm that fails must not end the loop
                self.check()
            self._stop.wait(self.poll_s)


def start_canary_alarm(writer: Any, *, say: Any = None, page: Any = None,
                       attention: Any = None) -> CanaryAlarm:  # fmt: skip
    """Always on: with nothing planted it reads one missing file every 15 s. Its alarm is a
    safety alarm (``canaries.ALARM``), never held by quiet hours, so the hub is not used."""
    return CanaryAlarm(writer).start()


def start_alarms(
    writer: Any, *, say: Callable[[str], Any] | None = None,
    page: Callable[[dict[str, Any]], Any] | None = None, name: str = "front door",
) -> tuple[list[Any], list[str]]:  # fmt: skip
    """Every alarm a front door runs (reminders when due, the morning briefing, calendar
    alerts) and one sentence for each that could not start: the front door runs without it
    (found 2026-10-16: a locked trace store key had stopped ``vesper voice`` as a whole).

    When ``vesper core`` runs (``core/gateway.py``, 2026-11-22), the core owns the alarms: the
    front door subscribes instead, and what the core says and shows reaches it through ``say``
    and ``page``; should the core stop, the front door's own alarms start as before."""
    from vesper.core import gateway

    if not gateway.IN_CORE and gateway.running() is not None:
        link = gateway.Subscription(
            name=name, say=say, page=page,
            local=lambda: _start_local(writer, say=say, page=page),
        )  # fmt: skip
        return [link.start()], []
    return _start_local(writer, say=say, page=page)


def _start_local(
    writer: Any, *, say: Callable[[str], Any] | None = None,
    page: Callable[[dict[str, Any]], Any] | None = None,
) -> tuple[list[Any], list[str]]:  # fmt: skip
    """This process's own alarms (``start_alarms`` before the core, unchanged)."""
    import sys

    from vesper.core.attention import shared

    try:  # one hub for the process; its policy is read now, so a locked store is said
        attention = shared(writer, say=say, page=page)
    except Exception as error:  # noqa: BLE001 - fail closed: no raw-channel fallback
        return [], [f"notification policy could not start: {type(error).__name__}"]

    module = sys.modules[__name__]
    running, problems = [attention], []
    for why, name in ALARMS:
        try:
            alarm = getattr(module, name)(writer, say=None, page=None, attention=attention)
        except Exception as error:  # noqa: BLE001 - said by the front door, which runs on
            problems.append(f"{why}: {type(error).__name__}")
            continue
        if alarm is not None:
            running.append(alarm)
    return running, problems


def _offered(hub: Any, source: str, title: str, body: str, **extra: Any) -> None:
    """Offer one alarm's notice to the W08 hub (``core/attention.py``); raises when it was
    refused (untraced, or the queue full), so the alarm records a failed channel."""
    if hub.legacy(source, title, body, **extra) is None:
        raise RuntimeError("the notice was not accepted")


# ------------------------------------------------------------------ Kaggle runs
KAGGLE_FILENAME = "alerts.json"
KAGGLE_POLL_S = 120.0  # a run's status, while one vesper started is still going
KAGGLE_LOG_S = 600.0  # its log, for a NaN loss, at most this often per run


def kaggle_settings_path() -> Path:
    from vesper.memory.kaggleruns import default_path

    return default_path().parent / KAGGLE_FILENAME


def read_kaggle_alerts(path: Path | None = None) -> dict[str, bool]:
    """``{"enabled": ..., "voice": ...}``: on unless the owner turned them off. They watch only
    runs vesper started, so nothing is read from Kaggle until there is one."""
    settings = {"enabled": True, "voice": True}
    try:
        stored = json.loads((path or kaggle_settings_path()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return settings
    if isinstance(stored, dict):
        settings.update({k: v for k, v in stored.items() if k in settings and isinstance(v, bool)})
    return settings


def write_kaggle_alerts(settings: dict[str, bool], path: Path | None = None) -> None:
    target = path or kaggle_settings_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = target.with_suffix(".tmp")
    staged.write_text(json.dumps({"enabled": bool(settings["enabled"]),
                                  "voice": bool(settings["voice"])}, indent=2),
                      encoding="utf-8")  # fmt: skip
    staged.replace(target)


def _run_words(title: str) -> str:
    """A run's title, as said: a title the egress gate rates above NORMAL is never said."""
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate, Sensitivity

    if title and EgressGate(Redactor()).classify(title).level == Sensitivity.NORMAL:
        return f"Your Kaggle run {title}"
    return "Your Kaggle run"


def run_ended_sentence(run: Any, status: str, reading: Any, now: float) -> str:
    """What is said when a run ends: how, after how long, and what the loss did."""
    from vesper.capabilities.tools.kaggle import duration_said

    who = _run_words(run.title)
    took = duration_said(max(0.0, now - run.started_at))
    if status == "complete":
        said = f"{who} finished after {took}."
        if reading is not None and reading.verdict != "no loss":
            said += f" {reading.summary()}"
        return said
    if status == "error":
        said = f"{who} failed after {took}."
        failure = getattr(run, "failure", "") or ""
        if failure and _run_words(failure) != "Your Kaggle run":  # NORMAL only
            said += f" Kaggle says: {failure[:160]}"
        return said
    return f"{who} was cancelled after {took}."


class KaggleRunAlarm:
    """Says when a Kaggle run vesper started ends, once, and when its loss goes NaN.

    Nothing is read from Kaggle unless a run vesper started is still going: every ``poll_s``
    its status, and at most every ``log_s`` its log. An end is claimed in the run registry
    (one conditional UPDATE), so two front doors say it once. ``session`` makes a Kaggle
    session (missing sign-in: nothing is said, the run stays as it is)."""

    def __init__(
        self, *, show: Callable[[str, str], Any],
        page: Callable[[dict[str, Any]], Any] | None = None,
        say: Callable[[str], Any] | None = None,
        trace: Callable[[Any], Any] | None = None,
        settings: Callable[[], dict[str, bool]] = read_kaggle_alerts,
        open_store: Callable[[], Any] | None = None,
        session: Callable[[], Any] | None = None,
        clock: Callable[[], float] = time.time,
        poll_s: float = KAGGLE_POLL_S, log_s: float = KAGGLE_LOG_S, attention: Any = None,
    ) -> None:  # fmt: skip
        self.show, self.page, self.say, self.trace = show, page, say, trace
        self.attention = attention  # W08: the one policy, when a front door runs it
        self.settings = settings
        self.open_store = open_store
        self.session = session
        self.clock = clock
        self.poll_s, self.log_s = poll_s, log_s
        self._log_checked: dict[int, float] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _store(self) -> Any:
        if self.open_store is not None:
            return self.open_store()
        from vesper.memory import kaggleruns

        return kaggleruns.open_if_any(key=kaggleruns.store_key())

    def _session(self) -> Any:
        if self.session is not None:
            return self.session()
        from vesper.capabilities.tools import kaggle

        return kaggle.session()

    def check(self) -> list[str]:
        """One look: what was said. Never raises."""
        said: list[str] = []
        try:
            settings = self.settings()
            if not settings.get("enabled"):
                return said
            store = self._store()
            if store is None:
                return said
        except Exception:  # noqa: BLE001 - a store that cannot be read now is read next time
            return said
        with store:
            try:
                active = store.active()
            except Exception:  # noqa: BLE001
                return said
            if not active:
                return said
            try:
                kaggle = self._session()
            except Exception:  # noqa: BLE001 - not signed in, or no network: next time
                return said
            try:
                for run in active:
                    found = self._look(store, kaggle, run, voice=bool(settings.get("voice")))
                    if found:
                        said.append(found)
            finally:
                close = getattr(kaggle, "close", None)
                if close is not None:
                    close()
        return said

    def _look(self, store: Any, kaggle: Any, run: Any, *, voice: bool) -> str:
        from vesper.capabilities.tools import kaggle as service
        from vesper.core import trainlog
        from vesper.memory.kaggleruns import ENDED

        now = self.clock()
        try:
            status, failure = service.run_status(kaggle, run.owner, run.slug)
        except Exception:  # noqa: BLE001 - asked again at the next look
            return ""
        store.record_status(run.id, status, failure=failure, now=now)
        if status in ENDED and status != "cancel_requested":
            if not store.claim_ended(run.id, status):
                return ""
            reading = None
            if status == "complete":
                try:
                    _, log = service.run_output(kaggle, run.owner, run.slug)
                    reading = trainlog.read(log) if log else None
                except Exception:  # noqa: BLE001 - the end is said without the loss
                    reading = None
            fresh = store.get(run.id) or run
            sentence = run_ended_sentence(fresh, status, reading, now)
            self._tell("Kaggle run", sentence, voice=voice, kind=status, reading=reading)
            return sentence
        if status == "running" and now - self._log_checked.get(run.id, 0.0) >= self.log_s:
            self._log_checked[run.id] = now
            try:
                _, log = service.run_output(kaggle, run.owner, run.slug)
            except Exception:  # noqa: BLE001 - a running notebook may not have its log yet
                return ""
            reading = trainlog.read(log) if log else None
            if reading is not None and reading.verdict == "nan" and store.claim_nan(run.id):
                sentence = (
                    f"{_run_words(run.title)}: the loss went NaN or infinite. It is still "
                    "running; stop it from its page on Kaggle if it will not recover."
                )
                self._tell("Kaggle run", sentence, voice=voice, kind="nan", reading=reading)
                return sentence
        return ""

    def _tell(self, title: str, sentence: str, *, voice: bool, kind: str, reading: Any) -> None:
        failed = []
        channels: list[tuple[str, Callable[[], Any]]] = [
            ("notification", lambda: self.show(title, sentence[:240]))
        ]
        if self.attention is not None:  # W08: one policy decides when and where it is said
            hub = self.attention
            channels = [("attention", lambda: _offered(hub, "training", title, sentence[:240],
                                                       spoken=sentence, voice=voice))]  # fmt: skip
        if self.page is not None:
            page = self.page
            channels.append(("page", lambda: page({"type": "alert", "title": title,
                                                   "body": sentence})))  # fmt: skip
        if self.say is not None and voice:
            say = self.say
            channels.append(("voice", lambda: say(sentence)))
        for name, channel in channels:
            try:
                channel()
            except Exception as error:  # noqa: BLE001 - one channel failing is recorded
                failed.append(f"{name}: {type(error).__name__}")
        if self.trace is not None:
            with contextlib.suppress(Exception):  # the alert was given; the row is extra
                self.trace(kaggle_alert_record(kind, reading, failed))

    def start(self) -> "KaggleRunAlarm":
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="vesper-kaggle-alarm",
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


def start_kaggle_alarm(
    writer: Any,
    *,
    say: Callable[[str], Any] | None = None,
    page: Callable[[dict[str, Any]], Any] | None = None,
    toast: Callable[[str, str], Any] | None = None,
    attention: Any = None,
) -> KaggleRunAlarm:
    """The run alarm for ``vesper ui``, ``vesper tray`` and ``vesper voice``."""
    from vesper.core import notify

    def trace(record: Any) -> None:
        writer.submit(record)

    return KaggleRunAlarm(
        show=toast or notify.toast, page=page, say=say, trace=trace, attention=attention
    ).start()


def kaggle_alert_record(kind: str, reading: Any, failed: list[str]) -> Any:
    """One content-free row per run alert: how it ended and the loss's verdict; never the run's
    name or its log."""
    from vesper.core.enums import Outcome, ResolutionPath, SideEffectLevel
    from vesper.memory.traces import TraceRecord

    return TraceRecord(
        entry_point="schedule",
        raw_text="kaggle run alert",  # never the run's name
        resolution_path=ResolutionPath.NONE,
        propensity=1.0,
        executed="maintenance.kaggle_alert",
        side_effect_level=SideEffectLevel.NETWORK,  # it reads the owner's Kaggle account
        params_json={
            "kind": kind,
            "verdict": reading.verdict if reading is not None else None,
            "failed": failed,
        },  # fmt: skip
        outcome=Outcome.EXECUTED,
        latency_ms_total=0,
        decision_detail={"route_reason": "a Kaggle run vesper started changed (core/alarms.py)"},
    )


# ------------------------------------------------------------------ GitHub CI runs (2026-10-17)
GITHUB_POLL_S = 120.0  # a watched run's state while it goes (60 requests an hour without a token)
GITHUB_FILENAME = "alerts.json"


def github_settings_path() -> Path:
    from vesper.memory.ciwatch import default_dir

    return default_dir() / GITHUB_FILENAME


def read_github_alerts(path: Path | None = None) -> dict[str, bool]:
    """``{"enabled": ..., "voice": ...}``: on unless the owner turned them off. They watch only
    runs the owner asked about, so nothing is read from GitHub until there is one."""
    settings = {"enabled": True, "voice": True}
    try:
        stored = json.loads((path or github_settings_path()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return settings
    if isinstance(stored, dict):
        settings.update({k: v for k, v in stored.items() if k in settings and isinstance(v, bool)})
    return settings


def write_github_alerts(settings: dict[str, bool], path: Path | None = None) -> None:
    target = path or github_settings_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = target.with_suffix(".tmp")
    staged.write_text(json.dumps({"enabled": bool(settings["enabled"]),
                                  "voice": bool(settings["voice"])}, indent=2),
                      encoding="utf-8")  # fmt: skip
    staged.replace(target)


def _ci_words(watch: Any) -> str:
    """A watched run, as said: a repository or workflow the egress gate rates above NORMAL is
    never said (a notification can show on the lock screen)."""
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate, Sensitivity

    named = watch.said()
    if EgressGate(Redactor()).classify(named).level == Sensitivity.NORMAL:
        return named
    return "a CI run you watched"


class GitHubCiAlarm:
    """Says when a CI run the owner asked about ends, once, with the jobs that failed.

    Nothing is read from GitHub unless a watched run is still going: every ``poll_s`` its
    state. An end is claimed in the watch store (one conditional UPDATE), so two front doors say
    it once; a run still going after ``ciwatch.MAX_HOURS`` stops being watched, said once."""

    def __init__(
        self, *, show: Callable[[str, str], Any],
        page: Callable[[dict[str, Any]], Any] | None = None,
        say: Callable[[str], Any] | None = None,
        trace: Callable[[Any], Any] | None = None,
        settings: Callable[[], dict[str, bool]] = read_github_alerts,
        open_store: Callable[[], Any] | None = None,
        session: Callable[[], Any] | None = None,
        clock: Callable[[], float] = time.time,
        poll_s: float = GITHUB_POLL_S, attention: Any = None,
    ) -> None:  # fmt: skip
        self.show, self.page, self.say, self.trace = show, page, say, trace
        self.attention = attention  # W08: the one policy, when a front door runs it
        self.settings = settings
        self.open_store = open_store
        self.session = session
        self.clock = clock
        self.poll_s = poll_s
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _store(self) -> Any:
        if self.open_store is not None:
            return self.open_store()
        from vesper.memory import ciwatch

        return ciwatch.open_if_any(key=ciwatch.store_key())

    def _session(self) -> Any:
        if self.session is not None:
            return self.session()
        from vesper.capabilities.tools import github

        return github.session()

    def check(self) -> list[str]:
        """One look: what was said. Never raises."""
        said: list[str] = []
        try:
            settings = self.settings()
            if not settings.get("enabled"):
                return said
            store = self._store()
            if store is None:
                return said
        except Exception:  # noqa: BLE001 - a store that cannot be read now is read next time
            return said
        with store:
            try:
                active = store.active()
            except Exception:  # noqa: BLE001
                return said
            if not active:
                return said
            try:
                gh = self._session()
            except Exception:  # noqa: BLE001 - no network or no vault: next time
                return said
            try:
                for watch in active:
                    found = self._look(store, gh, watch, voice=bool(settings.get("voice")))
                    if found:
                        said.append(found)
            finally:
                close = getattr(gh, "close", None)
                if close is not None:
                    close()
        return said

    def _look(self, store: Any, gh: Any, watch: Any, *, voice: bool) -> str:
        from vesper.capabilities.tools import github
        from vesper.memory.ciwatch import MAX_HOURS

        now = self.clock()
        if now - watch.started_at > MAX_HOURS * 3600:
            if not store.claim_ended(watch.id, "expired", now=now):
                return ""
            named = _ci_words(watch)
            sentence = (f"{named[0].upper()}{named[1:]} was still going after {MAX_HOURS} "
                        "hours, so I stopped watching it.")  # fmt: skip
            self._tell(sentence, voice=voice, kind="expired", failed_jobs=0)
            return sentence
        try:
            run = gh.get(f"/repos/{watch.repo}/actions/runs/{watch.run_id}")
        except Exception:  # noqa: BLE001 - asked again at the next look
            return ""
        if run.get("status") != "completed":
            return ""
        conclusion = str(run.get("conclusion") or "ended")
        if not store.claim_ended(watch.id, conclusion, now=now):
            return ""
        failed: list[str] = []
        if conclusion in ("failure", "timed_out"):
            try:
                failed = github.failures(gh, watch.repo, watch.run_id)
            except Exception:  # noqa: BLE001 - the end is said without the jobs
                failed = []
        named = _ci_words(watch)
        sentence = f"{named[0].upper()}{named[1:]} {github.run_state(run)}."
        if failed and named != "a CI run you watched":
            sentence += " " + "; ".join(failed[:3]) + "."
        self._tell(sentence, voice=voice, kind=conclusion, failed_jobs=len(failed))
        return sentence

    def _tell(self, sentence: str, *, voice: bool, kind: str, failed_jobs: int) -> None:
        title = "GitHub CI"
        failed = []
        channels: list[tuple[str, Callable[[], Any]]] = [
            ("notification", lambda: self.show(title, sentence[:240]))
        ]
        if self.attention is not None:  # W08: one policy decides when and where it is said
            hub = self.attention
            channels = [("attention", lambda: _offered(hub, "ci", title, sentence[:240],
                                                       spoken=sentence, voice=voice))]  # fmt: skip
        if self.page is not None:
            page = self.page
            channels.append(("page", lambda: page({"type": "alert", "title": title,
                                                   "body": sentence})))  # fmt: skip
        if self.say is not None and voice:
            say = self.say
            channels.append(("voice", lambda: say(sentence)))
        for name, channel in channels:
            try:
                channel()
            except Exception as error:  # noqa: BLE001 - one channel failing is recorded
                failed.append(f"{name}: {type(error).__name__}")
        if self.trace is not None:
            with contextlib.suppress(Exception):  # the alert was given; the row is extra
                self.trace(github_alert_record(kind, failed_jobs, failed))

    def start(self) -> "GitHubCiAlarm":
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="vesper-github-alarm",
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


def start_github_alarm(
    writer: Any,
    *,
    say: Callable[[str], Any] | None = None,
    page: Callable[[dict[str, Any]], Any] | None = None,
    toast: Callable[[str, str], Any] | None = None,
    attention: Any = None,
) -> GitHubCiAlarm:
    """The CI alarm for ``vesper ui``, ``vesper tray`` and ``vesper voice``."""
    from vesper.core import notify

    def trace(record: Any) -> None:
        writer.submit(record)

    return GitHubCiAlarm(
        show=toast or notify.toast, page=page, say=say, trace=trace, attention=attention
    ).start()


def github_alert_record(kind: str, failed_jobs: int, failed: list[str]) -> Any:
    """One content-free row per CI alert: how the run ended and how many jobs failed; never the
    repository, the workflow or a job's name."""
    from vesper.core.enums import Outcome, ResolutionPath, SideEffectLevel
    from vesper.memory.traces import TraceRecord

    return TraceRecord(
        entry_point="schedule",
        raw_text="github ci alert",  # never the repository's name
        resolution_path=ResolutionPath.NONE,
        propensity=1.0,
        executed="maintenance.github_alert",
        side_effect_level=SideEffectLevel.NETWORK,  # it reads GitHub
        params_json={"kind": kind, "failed_jobs": failed_jobs, "failed": failed},
        outcome=Outcome.EXECUTED,
        latency_ms_total=0,
        decision_detail={"route_reason": "a CI run the owner watched ended (core/alarms.py)"},
    )


# ------------------------------------------------------------------ commitment risks (W07)
COMMITMENT_FILENAME = "risk-alerts.json"
COMMITMENT_POLL_S = 300.0  # deadlines move in hours, not seconds


def commitment_alerts_path() -> Path:
    from vesper.memory.reminders import default_path

    return default_path().parent / COMMITMENT_FILENAME


def read_commitment_alerts(path: Path | None = None) -> dict[str, bool]:
    """``{"enabled": ..., "voice": ...}``; **off** until the owner switches them on
    (``vesper commitments alerts on``), as every new notice is (W07)."""
    settings = {"enabled": False, "voice": False}
    try:
        stored = json.loads((path or commitment_alerts_path()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return settings
    if isinstance(stored, dict):
        settings.update({k: v for k, v in stored.items() if k in settings and isinstance(v, bool)})
    return settings


def write_commitment_alerts(settings: dict[str, bool], path: Path | None = None) -> None:
    target = path or commitment_alerts_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = target.with_suffix(".tmp")
    staged.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    staged.replace(target)


@dataclass(frozen=True, slots=True)
class RiskAlert:
    commitment_id: int
    kind: str  # prerequisite_late | does_not_fit | waiting_near_deadline | overdue
    words: str | None  # None for a personal commitment: never on a toast or said aloud
    detail: str  # numbers and days only

    def sentence(self) -> str:
        what = f"'{self.words}'" if self.words is not None else "a private commitment"
        return f"Commitment {self.commitment_id} ({what}) is at risk: {self.detail}."


class CommitmentRiskAlarm:
    """Looks every ``poll_s`` at the open commitments, **this machine only** (no calendar is
    read: what does not fit is measured against working hours alone, an upper bound), and says
    each risk once (``CommitmentStore.claim_notice``: one per commitment, kind and due time, so
    a moved deadline may be said again). Rules only; the reminder alerts are untouched."""

    def __init__(
        self,
        open_store: Callable[[], Any],
        channels: Sequence[Callable[[RiskAlert], Any]],
        *,
        trace: Callable[[RiskAlert, list[str]], Any] | None = None,
        clock: Callable[[], float] = time.time,
        poll_s: float = COMMITMENT_POLL_S,
        prefs: Any = None,
    ) -> None:
        self.open_store = open_store
        self.channels = tuple(channels)
        self.trace = trace
        self.clock = clock
        self.poll_s = poll_s
        self.prefs = prefs
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def risks(self, store: Any, now: float) -> list[RiskAlert]:
        from vesper.core import dayplan
        from vesper.core.dayplan import said_minutes

        prefs = self.prefs or dayplan.Preferences()
        moment = datetime.fromtimestamp(now)
        found: list[RiskAlert] = []
        for commitment in store.all():
            words = commitment.text if commitment.sensitivity == "NORMAL" else None
            due = datetime.fromtimestamp(commitment.due_at) if commitment.due_at else None
            work = dayplan.Work(
                commitment.id, commitment.text, due, commitment.due_has_time,
                commitment.effort_minutes,
            )  # fmt: skip
            deadline = dayplan.deadline_of(work, prefs)
            late = []
            for prerequisite in store.blocked_by(commitment.id):
                if not prerequisite.is_open or prerequisite.due_at is None:
                    continue
                other = dayplan.Work(
                    prerequisite.id, "", datetime.fromtimestamp(prerequisite.due_at),
                    prerequisite.due_has_time, None,
                )  # fmt: skip
                limit = dayplan.deadline_of(other, prefs)
                if limit is not None and limit <= moment:
                    late.append(prerequisite.id)
            if late:
                waits = ", ".join(f"commitment {n}" for n in late)
                found.append(RiskAlert(commitment.id, "prerequisite_late", words,
                                       f"it waits on {waits}, past due and not done"))  # fmt: skip
            if deadline is None:
                continue
            if deadline <= moment:
                found.append(RiskAlert(commitment.id, "overdue", words,
                                       f"it was due {deadline:%a %d %b %H:%M}"))  # fmt: skip
                continue
            if commitment.status == "waiting" and deadline - moment <= timedelta(days=2):
                found.append(RiskAlert(
                    commitment.id, "waiting_near_deadline", words,
                    f"it still waits on someone and is due {deadline:%a %d %b %H:%M}",
                ))  # fmt: skip
            if commitment.effort_minutes:
                booked = sum(
                    max(0, int((b.end - b.start) // 60)) for b in store.blocks(commitment.id)
                )
                remaining = commitment.effort_minutes - booked
                left = dayplan.working_minutes(moment, deadline, prefs)
                if remaining > left:
                    found.append(RiskAlert(
                        commitment.id, "does_not_fit", words,
                        f"it needs {said_minutes(remaining)} more and only {said_minutes(left)} "
                        f"of working time is left before {deadline:%a %d %b %H:%M}",
                    ))  # fmt: skip
        return found

    def check(self) -> list[RiskAlert]:
        """One look: every new risk, said once. Never raises."""
        now = self.clock()
        try:
            store = self.open_store()
            if store is None:
                return []
            with store:
                found = self.risks(store, now)
                due = [r for r in found if store.claim_notice(self._key(store, r), now)]
        except Exception:  # noqa: BLE001 - a store that cannot be read now is read next time
            return []
        for alert in due:
            failed = []
            for channel in self.channels:
                try:
                    channel(alert)
                except Exception as error:  # noqa: BLE001 - one channel failing is recorded
                    failed.append(f"{getattr(channel, '__name__', 'channel')}: "
                                  f"{type(error).__name__}")  # fmt: skip
            if self.trace is not None:
                with contextlib.suppress(Exception):
                    self.trace(alert, failed)
        return due

    @staticmethod
    def _key(store: Any, alert: RiskAlert) -> str:
        found = store.get(alert.commitment_id)
        due = int(found.due_at or 0) if found is not None else 0
        return f"risk:{alert.kind}:{alert.commitment_id}:{due}"

    def start(self) -> "CommitmentRiskAlarm":
        if self._thread is None:
            self._thread = threading.Thread(
                target=self._run, name="vesper-commitment-risks", daemon=True
            )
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


def start_commitment_alarm(
    writer: Any,
    *,
    say: Callable[[str], Any] | None = None,
    page: Callable[[dict[str, Any]], Any] | None = None,
    toast: Callable[[str, str], Any] | None = None,
    settings: dict[str, bool] | None = None,
    attention: Any = None,
) -> CommitmentRiskAlarm | None:
    """The risk alarm the front doors run; None until the owner switches it on."""
    from vesper.core import notify
    from vesper.memory import commitments

    settings = settings if settings is not None else read_commitment_alerts()
    if not settings["enabled"]:
        return None
    key = commitments.store_key()

    def open_store() -> Any:
        return commitments.open_if_any(key=key)

    show = toast or notify.toast

    def notification(alert: RiskAlert) -> None:
        show("Commitment at risk", alert.sentence())

    channels: list[Callable[[RiskAlert], Any]] = [notification]
    if attention is not None:  # W08: one policy decides when and where it is said

        def offered(alert: RiskAlert) -> None:
            _offered(
                attention,
                "commitment",
                "Commitment at risk",
                alert.sentence(),
                voice=settings["voice"],
                facts={"commitment_id": alert.commitment_id},
            )

        channels, page, say = [offered], None, None
    if page is not None:

        def page_notice(alert: RiskAlert) -> None:
            page({"type": "commitment_risk", "id": alert.commitment_id, "kind": alert.kind,
                  "title": "Commitment at risk", "body": alert.sentence()})  # fmt: skip

        channels.append(page_notice)
    if say is not None and settings["voice"]:

        def voice(alert: RiskAlert) -> None:
            say(alert.sentence())

        channels.append(voice)

    def trace(alert: RiskAlert, failed: list[str]) -> None:
        writer.submit(commitment_alert_record(alert, failed))

    return CommitmentRiskAlarm(open_store, channels, trace=trace).start()


def commitment_alert_record(alert: RiskAlert, failed: list[str]) -> Any:
    """One content-free row per risk said: which commitment and what kind, never its words."""
    from vesper.core.enums import Outcome, ResolutionPath, SideEffectLevel
    from vesper.memory.traces import TraceRecord

    return TraceRecord(
        entry_point="schedule",
        raw_text="commitment risk",  # never the commitment's words
        resolution_path=ResolutionPath.NONE,
        propensity=1.0,
        executed="maintenance.commitment_risk",
        side_effect_level=SideEffectLevel.NONE,
        params_json={
            "commitment_id": alert.commitment_id,
            "kind": alert.kind,
            "personal": alert.words is None,
            "failed": failed,
        },  # fmt: skip
        outcome=Outcome.EXECUTED,
        latency_ms_total=0,
        decision_detail={"route_reason": "a commitment's deadline is at risk (core/alarms.py)"},
    )
