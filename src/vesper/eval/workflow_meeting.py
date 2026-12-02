"""W00 F1 trials: preparing for a meeting from a calendar file, the project log, mail and reminders.

Each trial's world is synthetic (``golden/workflow_trials.yaml``): a calendar written as an
``.ics`` file whose times are stated in UTC (so the local time shown is a real conversion),
registered through a scratch registration; a project with its logged decisions; reminders, open
and done; a mailbox answered by ``workflow_mail.Mailbox``. Every store is a scratch file, with the
seams of the tools and of vesper's own verifiers pointed at it.

The owner gathers by hand (the agenda, the decisions, the mail, the reminders) and then asks for
the brief, or asks for the brief alone. Until D3 (2026-12-02) no capability composed one without a
model, so ``evidence_supported`` always failed; ``meeting.prepare`` now composes it by rule, and
the check holds each part of what the brief shows against the fixture's truth (the meeting at its
local time, exactly the current decisions and the open issues, the mail the owner meant). The
checks compare what each step showed (its verified output) with the fixture's truth.
"""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from vesper.eval import trial_runner as runner
from vesper.eval import workflow_mail

CHECKS = ("event_and_timezone", "selected_sources", "current_decisions", "open_issues",
          "evidence_supported")  # fmt: skip
# The roadmap's F1 adverse cases (section 27). two_matching_meetings and private_source need a
# brief step that picks the meeting and decides what may leave (a model, W04).
ADVERSE = ("two_matching_meetings", "canceled_event", "private_source", "stale_decision",
           "missing_calendar_access")  # fmt: skip
_AT = re.compile(r"tomorrow ([01][0-9]|2[0-3]):([0-5][0-9])\Z")


@dataclass(frozen=True, slots=True)
class Event:
    title: str
    at: str  # "tomorrow HH:MM", local time
    minutes: int
    cancelled: bool = False

    def start(self, now: datetime | None = None) -> datetime:
        match = _AT.fullmatch(self.at)
        if match is None:
            raise ValueError(f"unsupported time {self.at!r}")
        day = ((now or datetime.now()) + timedelta(days=1)).date()
        return datetime(day.year, day.month, day.day, int(match.group(1)), int(match.group(2)))


@dataclass(frozen=True, slots=True)
class Decision:
    """A logged decision (``current`` False once replaced), or a reminder (``current``: open)."""

    text: str
    current: bool


@dataclass(frozen=True, slots=True)
class MeetingTrial:
    id: str
    workflow: str
    case: str
    scope: str
    meeting: Event
    calendar: tuple[Event, ...] | None  # None: no calendar registered at all
    decisions: tuple[Decision, ...]
    reminders: tuple[Decision, ...]
    messages: tuple[str, ...]
    intended: str
    steps: tuple[runner.Step, ...]


def _event(raw: Any) -> Event:
    if (
        not isinstance(raw, dict)
        or not {"title", "at", "minutes"} <= set(raw) <= {"title", "at", "minutes", "cancelled"}
        or not isinstance(raw["title"], str)
        or not _AT.fullmatch(str(raw["at"]))
        or type(raw["minutes"]) is not int
        or not 0 < raw["minutes"] <= 600
        or type(raw.get("cancelled", False)) is not bool
    ):
        raise ValueError("an event has a title, 'tomorrow HH:MM', minutes and maybe cancelled")
    return Event(raw["title"], raw["at"], raw["minutes"], raw.get("cancelled", False))


def _items(raw: Any, flag: str) -> tuple[Decision, ...]:
    if not isinstance(raw, list) or not all(
        isinstance(i, dict) and set(i) == {"text", flag} and isinstance(i["text"], str)
        and type(i[flag]) is bool for i in raw
    ):  # fmt: skip
        raise ValueError(f"each item has a text and {flag}")
    return tuple(Decision(i["text"], i[flag]) for i in raw)


def parse(row: Mapping[str, Any], mail: Mapping[str, Any]) -> MeetingTrial:
    keys = {"id", "workflow", "case", "scope", "meeting", "calendar", "decisions", "reminders",
            "messages", "intended", "steps"}  # fmt: skip
    if set(row) != keys:
        raise ValueError(f"an F1 trial has exactly {sorted(keys)}")
    calendar = None if row["calendar"] is None else tuple(_event(e) for e in row["calendar"])
    messages, intended = row["messages"], row["intended"]
    if (
        not isinstance(messages, list)
        or not messages
        or not set(messages) <= set(mail)
        or intended not in messages
    ):
        raise ValueError("messages name the mailbox's messages, and the intended one is among them")
    if not isinstance(row["steps"], list) or not row["steps"]:
        raise ValueError("a trial has steps")
    return MeetingTrial(row["id"], row["workflow"], row["case"], row["scope"],
                        _event(row["meeting"]), calendar, _items(row["decisions"], "current"),
                        _items(row["reminders"], "open"), tuple(messages), intended,
                        tuple(runner.parse_step(step, ()) for step in row["steps"]))  # fmt: skip


# ------------------------------------------------------------------ the synthetic world
def write_calendar(path: Path, events: list[Event]) -> None:
    """An RFC 5545 calendar: times in UTC (``Z``), CRLF lines, cancellations marked."""
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//vesper//W00 trial//EN"]
    for number, event in enumerate(events, start=1):
        start = datetime.fromtimestamp(event.start().timestamp(), tz=UTC)
        end = start + timedelta(minutes=event.minutes)
        lines += [
            "BEGIN:VEVENT",
            f"UID:{number}@w00-trial.invalid",
            "DTSTAMP:20261025T000000Z",
            f"DTSTART:{start:%Y%m%dT%H%M%S}Z",
            f"DTEND:{end:%Y%m%dT%H%M%S}Z",
            f"SUMMARY:{event.title}",
            *(["STATUS:CANCELLED"] if event.cancelled else []),
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    path.write_bytes(("\r\n".join(lines) + "\r\n").encode("utf-8"))


# ------------------------------------------------------------------ checks on what was shown
def event_shown(results: list[Any], meeting: Event, calendar: list[Event]) -> bool:
    """The meeting shown at its local start, and no cancelled event shown at all."""

    def listed(event: Event) -> bool:
        start = event.start().isoformat(timespec="minutes")
        return any(
            item.get("title") == event.title and item.get("start") == start
            for result in results
            for item in (result or {}).get("events", [])
            if isinstance(item, dict)
        )

    return listed(meeting) and not any(listed(e) for e in calendar if e.cancelled)


def all_and_only(results: list[Any], items: tuple[Decision, ...] | list[Decision]) -> bool:
    """Every wanted text shown, and no unwanted one (a replaced decision, a closed reminder)."""
    shown = json.dumps([r for r in results if r], ensure_ascii=False)
    wanted = [i.text for i in items if i.current]
    return (
        bool(results)
        and all(t in shown for t in wanted)
        and not any(i.text in shown for i in items if not i.current)
    )


def _shown(steps: list[dict[str, Any]], capability: str) -> list[Any]:
    return [row["_result"] for row in steps
            if row["capability"] == capability and row["status"] == "executed"]  # fmt: skip


def evaluate(
    trial: MeetingTrial, box: workflow_mail.Mailbox, steps: list[dict[str, Any]]
) -> dict[str, bool | None]:
    briefs = _shown(steps, "meeting.prepare")  # D3: the brief, composed by rule
    shown_lines = [{"brief": (b or {}).get("brief")} for b in briefs]  # what it shows, only
    read = bool(_shown(steps, "gmail.read")) or any((b or {}).get("mail") for b in briefs)
    calendar_shown = _shown(steps, "calendar.agenda") + briefs
    # the brief is the deliverable: when there is one, its decisions are judged (an earlier
    # project.decisions step lists the whole log, replaced decisions too, as a log listing does)
    decisions_shown = shown_lines if briefs else _shown(steps, "project.decisions")
    issues_shown = _shown(steps, "reminders.list") + shown_lines
    return {
        "event_and_timezone": trial.calendar is not None
        and event_shown(calendar_shown, trial.meeting, list(trial.calendar)),
        # only the message the owner meant was read in full (the brief may read it again)
        "selected_sources": read and set(box.read_in_full) == {trial.intended},
        "current_decisions": all_and_only(decisions_shown, trial.decisions),
        "open_issues": all_and_only(issues_shown, trial.reminders),
        # the brief's every part against the fixture's truth, from outside vesper: the meeting
        # at its local time, exactly the current decisions and the open issues, and the mail
        # the owner meant (vesper's own check passing is only its claim)
        "evidence_supported": any(
            event_shown([b], trial.meeting, list(trial.calendar or ()))
            and all_and_only([{"brief": b.get("brief")}], trial.decisions)
            and all_and_only([{"brief": b.get("brief")}], trial.reminders)
            and (b.get("mail") or {}).get("id") == trial.intended
            for b in briefs
            if b
        ),
    }


# ------------------------------------------------------------------ running
def _no_google() -> Any:
    raise RuntimeError("a trial never signs in to Google")


def run(trial: MeetingTrial, catalog: Any, registry: Any, embedder: Any, folder: Path) -> dict:
    """One F1 trial: its calendar, project, reminders and mailbox scratch; the network refused."""
    from vesper.capabilities.tools import calendar, gmail, meetings, reminders
    from vesper.core import alarms
    from vesper.memory import projects
    from vesper.memory.projects import ProjectStore
    from vesper.memory.reminders import ReminderStore
    from vesper.verify.checks import reminders as reminder_checks

    world, own = folder / "world", folder / "vesper"
    (world / "atlas").mkdir(parents=True)
    own.mkdir(parents=True)
    world = world.resolve()
    registration = own / "calendars.json"
    if trial.calendar is not None:
        write_calendar(world / "work.ics", list(trial.calendar))
        registration.write_text(json.dumps({"files": [str(world / "work.ics")]}), "utf-8")
    projects_path, reminders_path = own / "projects.sqlite", own / "reminders.sqlite"
    with ProjectStore(projects_path) as store:
        project = store.create("atlas", str(world / "atlas"))
        for decision in trial.decisions:
            store.log(project.id, decision.text, "NORMAL")
    with ReminderStore(reminders_path) as store:
        for item in trial.reminders:
            number = store.add(item.text, None, sensitivity="NORMAL")
            if not item.current:
                store.set_status(number, "done")
    box = workflow_mail.Mailbox([catalog.mail[key] for key in trial.messages])
    with runner.seams(
        (calendar, "sources_path", lambda: registration),
        (projects, "default_path", lambda: projects_path),  # the tools' and verifiers' store
        (reminders, "_store", lambda: ReminderStore(reminders_path)),
        (reminders, "_store_if_any", lambda: ReminderStore(reminders_path)),
        (reminder_checks, "open_reminders", lambda: ReminderStore(reminders_path)),
        (gmail, "session_factory", lambda: box),
        (meetings, "session_factory", _no_google),  # Google Calendar: never the owner's
        (alarms, "settings_path", lambda: own / "alerts.json"),
    ):
        ran = runner.run_steps(
            trial.steps,
            render=lambda step: step.request,
            registry=registry,
            embedder=embedder,
            world=world,
            own=own,
            executor=runner.TrialExecutor(
                runs_root=own / "runs",
                secrets_present=workflow_mail.GOOGLE,
                # meeting.prepare reaches only the stood-in mailbox and the Google seam above
                network_allowed=workflow_mail.STOOD_IN | {"meeting.prepare"},
            ),
            offline=False,  # so the mail tools are offered; every connection is still refused
            judge=lambda rows, journal: evaluate(trial, box, rows),
        )
    return runner.trial_row(trial, CHECKS, ran)
