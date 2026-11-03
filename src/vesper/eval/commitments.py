"""W07 visible acceptance: real requests, a synthetic Google Calendar, scratch stores, a fixed
clock, no sockets and no models (``vesper eval --commitments``; documents/commitments.md).

Each case types its requests through ``run_request`` with the real registry, executor, gate,
undo journal and verifiers, and is judged from outside vesper: the store re-read, the synthetic
calendar's own events, the trace rows. Two cases (daylight saving, a second process making the
same repeat) drive the store directly, said so in their ids. Reports hold ids, counts and
timings, never words beyond the fixture's own synthetic ones.
"""

import hashlib
import tempfile
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import yaml

from vesper.eval import trial_runner as trials

SLICE = Path(__file__).parent / "golden" / "commitments.yaml"
GOOGLE = frozenset({"google_client_id", "google_client_secret", "google_refresh_token"})
NOW = datetime(2026, 11, 2, 8, 0)  # a Monday


def _stamp(day: int, hour: int, minute: int = 0) -> dict[str, str]:
    return {"dateTime": datetime(2026, 11, day, hour, minute).astimezone().isoformat()}


def _bounds(event: dict[str, Any]) -> tuple[datetime, datetime]:
    def moment(value: dict[str, Any]) -> datetime:
        if "dateTime" in value:
            return datetime.fromisoformat(value["dateTime"])
        return datetime.fromisoformat(value["date"]).astimezone()

    return moment(event["start"]), moment(event["end"])


class Calendar:
    """A bounded synthetic Calendar API: list a window, make, read, move and delete with etags.
    Anything else fails rather than reaching a socket."""

    def __init__(self) -> None:
        self.events: dict[str, dict[str, Any]] = {}
        self.calls = 0

    def busy(self, key: str, start: dict[str, str], end: dict[str, str]) -> None:
        self.events[key] = {
            "id": key,
            "etag": '"1"',
            "status": "confirmed",
            "summary": "Synthetic meeting",
            "start": start,
            "end": end,
        }

    def made(self) -> list[dict[str, Any]]:
        return [e for e in self.events.values() if str(e.get("summary", "")).startswith("Work on:")]

    def call(self, method: str, url: str, body: Any = None, *, headers: Any = None) -> Any:
        from vesper.capabilities.tools.web import ServiceRefused

        self.calls += 1
        parts = urlsplit(url)
        if parts.netloc != "www.googleapis.com" or "/calendar/v3/" not in parts.path:
            raise ValueError("endpoint is outside the synthetic Calendar")
        query = {k: v[0] for k, v in parse_qs(parts.query).items()}
        if method == "GET" and parts.path.endswith("/events"):
            low = datetime.fromisoformat(query["timeMin"])
            high = datetime.fromisoformat(query["timeMax"])
            items = [
                dict(e)
                for e in self.events.values()
                if e.get("status") != "cancelled" and _bounds(e)[0] < high and _bounds(e)[1] > low
            ]
            return {"items": sorted(items, key=lambda e: _bounds(e)[0])}
        if method == "POST":
            number = f"ev{len(self.events) + 1}"
            made = {
                "id": number,
                "etag": '"1"',
                "status": "confirmed",
                "organizer": {"self": True},
                **body,
            }
            self.events[number] = made
            return dict(made)
        event = self.events.get(parts.path.rsplit("/", 1)[-1])
        if event is None:
            raise ServiceRefused("www.googleapis.com", 404, "NOT_FOUND")
        if method == "GET":
            return dict(event)
        if headers and headers.get("If-Match") not in (None, event["etag"]):
            raise ServiceRefused("www.googleapis.com", 412, "FAILED_PRECONDITION")
        event["etag"] = f'"{int(event["etag"].strip(chr(34))) + 1}"'
        if method == "DELETE":
            event["status"] = "cancelled"
            return {}
        event.update(body or {})
        return dict(event)


class _World:
    def __init__(self, root: Path, embedder: Any, registry: Any) -> None:
        self.root, self.embedder, self.registry = root, embedder, registry
        self.calendar = Calendar()
        self.requests: list[Any] = []
        self.elapsed: list[float] = []
        self.asked = 0
        self.forgotten: set[str] = set()  # erased on purpose: no row expected

    def ask(self, words: str, *, approve: bool = True) -> Any:
        from vesper.core.executor import Executor
        from vesper.core.orchestrator import run_request
        from vesper.safety.redaction import Redactor
        from vesper.safety.sensitivity import EgressGate

        def confirm(gate: Any) -> bool:
            self.asked += 1
            return approve

        started = time.perf_counter()
        outcome = run_request(
            words,
            registry=self.registry,
            embedder=self.embedder,
            executor=Executor(runs_root=self.root / "runs", secrets_present=GOOGLE),
            writer=self.writer,
            store=self.traces,
            gate=EgressGate(Redactor()),
            journal=self.journal,
            confirm=confirm,
            cwd=self.root,
        )
        self.elapsed.append((time.perf_counter() - started) * 1000)
        self.writer.flush()
        self.requests.append(outcome)
        return outcome

    def store(self) -> Any:
        from vesper.memory.commitments import CommitmentStore

        return CommitmentStore(self.path)


def _ran(world: _World, outcome: Any, capability: str) -> bool:
    row = world.traces.get(outcome.trace_id)
    return bool(
        row
        and row["executed"]
        and row["executed"].startswith(f"{capability}@")
        and outcome.status == "executed"
    )


# ------------------------------------------------------------------ the cases
def _case(case: str, world: _World) -> bool:  # noqa: C901 - one branch per case, read in order
    w = world
    if case == "roadmap-report-and-prerequisite":
        done = w.ask(
            "The experiment report is due Friday. I need results first, then two hours to write it."
        )
        with w.store() as s:
            report, results = s.get(1), s.get(2)
            return (
                _ran(w, done, "commitments.create")
                and report.effort_minutes == 120
                and report.needs == (2,)
                and results.text == "results"
                and [b.id for b in s.blocked_by(1)] == [2]
            )
    if case == "reminder-done-keeps-commitment-open":
        w.ask("add a commitment: grant report due friday")
        linked = w.ask("remind me about commitment 1 thursday at 9am")
        number = linked.execution.result["reminder_id"]
        closed = w.ask(f"complete reminder {number}")
        with w.store() as s:
            return (
                _ran(w, closed, "reminders.complete")
                and closed.execution.result.get("consequence") == "kept_open"
                and s.get(1).status == "open"
                and s.get(1).reminder_id == number
            )
    if case == "reminder-cancel-unlinks":
        w.ask("add a commitment: grant report due friday")
        number = w.ask("remind me about commitment 1 thursday at 9am").execution.result[
            "reminder_id"
        ]
        closed = w.ask(f"cancel reminder {number}")
        with w.store() as s:
            return (
                closed.execution.result.get("consequence") == "unlinked"
                and s.get(1).status == "open"
                and s.get(1).reminder_id is None
            )
    if case == "done-commitment-closes-its-reminder":
        w.ask("add a commitment: grant report due friday")
        number = w.ask("remind me about commitment 1 thursday at 9am").execution.result[
            "reminder_id"
        ]
        w.ask("commitment 1 is done")
        with w.store() as s:
            return s.get(1).status == "done" and s.reminders.get(number).status == "done"
    if case == "unblocks-only-intended-work":
        for words in (
            "add a commitment: results due thursday",
            "add a commitment: cleaned data due thursday",
            "the report is due friday, after commitment 1, after commitment 2",
            "the slides are due friday, after commitment 1",
            "add a commitment: book flights due friday",
        ):
            w.ask(words)
        freed = w.ask("commitment 1 is done")
        result = freed.execution.result["consequences"]
        with w.store() as s:
            return (
                result["unblocked"] == [4]
                and result["still_blocked"] == [3]
                and [b.id for b in s.blocked_by(3)] == [2]
                and not s.blocked_by(5)
            )
    if case == "cancelled-prerequisite-never-unblocks":
        w.ask("add a commitment: results due thursday")
        w.ask("the report is due friday, after commitment 1")
        cancelled = w.ask("cancel commitment 1")
        with w.store() as s:
            return cancelled.execution.result["consequences"]["orphaned"] == [2] and [
                b.id for b in s.blocked_by(2)
            ] == [1]
    if case == "dependency-circle-refused":
        w.ask("add a commitment: a due friday")
        w.ask("the b part is due friday, after commitment 1")
        refused = w.ask("commitment 1 depends on commitment 2")
        with w.store() as s:
            return refused.status != "executed" and s.get(1).needs == ()
    if case == "repeat-never-duplicates":
        first = w.ask("remind me every friday at 5pm to submit the timesheet")
        w.ask("remind me every friday at 5pm to submit the timesheet")
        series = first.execution.result["series_id"]
        with w.store() as s:
            for _ in range(3):
                s.materialize(series, NOW.timestamp())
            return [c.occurrence for c in s.occurrences(series)] == ["2026-11-06"]
    if case == "store-second-process-makes-no-duplicate":
        from vesper.core.recurrence import read_rule
        from vesper.memory.commitments import CommitmentStore

        with w.store() as s:
            series, _, _ = s.add_series(
                "water the plants",
                read_rule("every day at 9am"),
                sensitivity="NORMAL",
                starts=NOW.date(),
                now=NOW.timestamp(),
            )
        with CommitmentStore(w.path) as one, CommitmentStore(w.path) as two:
            one.materialize(series.id, NOW.timestamp())
            two.materialize(series.id, NOW.timestamp())
            return len(one.occurrences(series.id)) == 1
    if case == "repeat-next-occurrence-and-missed":
        made = w.ask("remind me every day at 7am to take my pills")
        series = made.execution.result["series_id"]
        with w.store() as s:
            first = s.occurrences(series)[0]
            later = datetime(2026, 11, 6, 10).timestamp()
            _, after = s.complete(first.id, evidence={"kind": "owner_said"}, now=later)
            nxt = s.get(after.next_occurrence)
            return (
                first.occurrence == "2026-11-03"
                and nxt.occurrence == "2026-11-07"
                and after.missed == 3
                and nxt.reminder_id is not None
            )
    if case == "repeat-skip-is-an-exception":
        made = w.ask("add a recurring commitment: weekly review every monday at 10am")
        series = made.execution.result["series_id"]
        skipped = w.ask(f"skip commitment {made.execution.result['commitment_id']}")
        with w.store() as s:
            nxt = skipped.execution.result["consequences"]["next_occurrence"]
            return (
                s.series(series).skipped == ("2026-11-02",)
                and s.get(nxt).occurrence == "2026-11-09"
            )
    if case == "store-dst-gap-and-overlap":
        from vesper.core.recurrence import instant, wall, zone_named

        zone = zone_named("America/New_York")
        gap = instant(date(2026, 3, 8), "02:30", zone)
        fold = instant(date(2026, 11, 1), "01:30", zone)
        nine_before = instant(date(2026, 3, 7), "09:00", zone)
        nine_after = instant(date(2026, 3, 9), "09:00", zone)
        return (
            wall(gap.at, zone).strftime("%H:%M") == "03:30"
            and "does not exist" in gap.note
            and "happens twice" in fold.note
            and wall(nine_before.at, zone).hour == wall(nine_after.at, zone).hour == 9
        )
    if case == "ambiguous-date-is-a-question":
        asked = w.ask("the grant report is due next friday")
        with w.store() as s:
            return asked.status != "executed" and s.all() == []
    if case == "plan-uses-real-free-time":
        w.calendar.busy("m1", _stamp(2, 9), _stamp(2, 12))
        w.ask("add a commitment: grant proposal due wednesday at 5pm, 3 hours")
        planned = w.ask("plan my week")
        proposals = planned.execution.result["proposals"]
        total = sum(
            int(
                (
                    datetime.fromisoformat(p["end"]) - datetime.fromisoformat(p["start"])
                ).total_seconds()
                // 60
            )
            for p in proposals
        )
        clear = all(
            not (p["start"] < "2026-11-02T12:00" and p["end"] > "2026-11-02T09:00")
            for p in proposals
        )
        return (
            _ran(w, planned, "commitments.plan")
            and total == 180
            and clear
            and not w.calendar.made()
        )
    if case == "focus-preferences-are-used":
        from vesper.memory.facts import FactStore

        with FactStore(w.root / "facts.sqlite") as facts:
            facts.add(
                "focus 2pm-5pm",
                sensitivity="NORMAL",
                model="synthetic",
                vector=[0.1] * 8,
                fact_key="planning.focus_hours",
            )
        w.ask("add a commitment: paper draft due friday at 5pm, 2 hours")
        planned = w.ask("plan my week")
        first = planned.execution.result["proposals"][0]
        return first["start"].endswith("T14:00") and first["focus"] is True
    if case == "infeasible-plan-says-why":
        w.calendar.busy("m1", _stamp(2, 8), _stamp(2, 17, 30))
        w.ask("add a commitment: board pack due today at 6pm, 2 hours")
        planned = w.ask("plan my day")
        [line] = planned.execution.result["commitments"]
        return line["status"] == "partly" and "only 30 min is free" in line["detail"]
    if case == "book-declined-changes-nothing":
        w.ask("add a commitment: slides due tuesday at 5pm, 1 hour")
        w.ask("plan my week")
        declined = w.ask("book the suggested blocks", approve=False)
        return declined.status == "declined" and not w.calendar.made()
    if case == "book-confirmed-once-and-journalled":
        w.ask("add a commitment: slides due tuesday at 5pm, 2 hours")
        w.ask("plan my week")
        booked = w.ask("book the suggested blocks")
        again = w.ask("book the suggested blocks")
        with w.store() as s:
            blocks = s.blocks()
        return (
            _ran(w, booked, "commitments.book")
            and len(w.calendar.made()) == len(blocks) >= 1
            and again.status != "executed"
            and len(w.calendar.made()) == len(blocks)
        )
    if case == "calendar-changed-since-plan-refused":
        w.ask("add a commitment: slides due tuesday at 5pm, 1 hour")
        first = w.ask("plan my week").execution.result["proposals"][0]
        start = datetime.fromisoformat(first["start"])
        w.calendar.busy(
            "late",
            _stamp(start.day, start.hour, start.minute),
            _stamp(start.day, start.hour + 1, start.minute),
        )
        refused = w.ask("book the suggested blocks")
        return refused.status != "executed" and not w.calendar.made()
    if case == "conflict-proposes-a-move-through-the-gate":
        w.ask("add a commitment: paper review due friday at 5pm, 2 hours")
        w.ask("plan my week")
        w.ask("book the suggested blocks")
        with w.store() as s:
            block = s.blocks()[0]
        start = datetime.fromtimestamp(block.start)
        w.calendar.busy(
            "clash",
            _stamp(start.day, start.hour, start.minute),
            _stamp(start.day, start.hour + 1, start.minute),
        )
        checked = w.ask("check my work blocks")
        asked_before = w.asked
        moved = w.ask("apply the rescheduling")
        with w.store() as s:
            after = s.blocks()[0]
        return (
            len(checked.execution.result["conflicts"]) == 1
            and w.asked == asked_before + 1
            and _ran(w, moved, "commitments.book")
            and after.start != block.start
        )
    if case == "undo-takes-a-booking-back":
        w.ask("add a commitment: budget due tuesday at 5pm, 1 hour")
        w.ask("plan my week")
        booked = w.ask("book the suggested blocks")
        with w.store() as s:
            event = s.blocks()[0].event_id
        w.journal.undo(booked.trace_id)
        w.ask("plan my week")
        with w.store() as s:
            return w.calendar.events[event]["status"] == "cancelled" and s.blocks() == []
    if case == "mail-promises-are-candidates-until-accepted":
        from vesper.core.enums import Outcome, ResolutionPath
        from vesper.memory.traces import TraceRecord

        items = [
            {"item": 1, "action": "send the revised slides", "due": "friday"},
            {"item": 2, "action": "review the synthetic budget"},
        ]
        import json

        w.writer.submit(
            TraceRecord(
                entry_point="cli",
                raw_text="sort my email",
                resolution_path=ResolutionPath.TRIGGER,
                propensity=1.0,
                matched_capability="gmail.triage",
                executed="gmail.triage@1.1.0",
                outcome=Outcome.EXECUTED,
                output_text=json.dumps({"items": items}),
            )
        )
        w.writer.flush()
        captured = w.ask("turn the action items into commitment candidates")
        listed = w.ask("what are my commitments")
        accepted = w.ask("accept candidate 1")
        with w.store() as s:
            return (
                captured.execution.result["candidate_ids"] == [1, 2]
                and listed.execution.result["count"] == 0
                and _ran(w, accepted, "commitments.decide")
                and [c.text for c in s.all()] == ["send the revised slides"]
            )
    if case == "snooze-is-said-again":
        from vesper.memory.reminders import Due

        with w.store() as s:
            number = s.reminders.add(
                "stretch", Due(datetime(2026, 11, 2, 7, 55), True), sensitivity="NORMAL"
            )
            s.conn.execute("UPDATE reminders SET created_at = ?", (NOW.timestamp() - 3600,))
            s.reminders.claim_due(NOW.timestamp(), day_hour=9, missed_within_s=3600)
        snoozed = w.ask("snooze it for 10 minutes")
        with w.store() as s:
            later = datetime(2026, 11, 2, 8, 11).timestamp()
            again = s.reminders.claim_due(later, day_hour=9, missed_within_s=3600)
        return _ran(w, snoozed, "reminders.snooze") and [r.id for r in again] == [number]
    if case == "risk-said-once-alarm-off-by-default":
        from vesper.core import alarms

        w.ask("add a commitment: results due monday at 9am")
        w.ask("the report is due tuesday, after commitment 1, 20 hours")
        alarm = alarms.CommitmentRiskAlarm(
            w.store, [lambda alert: None], clock=lambda: datetime(2026, 11, 2, 10).timestamp()
        )
        first = {(r.commitment_id, r.kind) for r in alarm.check()}
        return (
            first == {(1, "overdue"), (2, "prerequisite_late"), (2, "does_not_fit")}
            and alarm.check() == []
            and alarms.read_commitment_alerts(w.root / "risk.json")["enabled"] is False
        )
    if case == "forget-removes-what-a-request-made":
        from vesper.safety import derived
        from vesper.safety.retention import forget

        made = w.ask("remind me every day at 7am to take my pills")
        w.ask("add a commitment: keep this due friday")
        w.forgotten.add(made.trace_id)
        forget(
            w.traces.db_path,
            made.trace_id[:8],
            w.root / "backups",
            w.root / "runs",
            [],
            trash=lambda path: None,
            derived=derived.stores(),
        )
        with w.store() as s:
            return [c.text for c in s.all()] == ["keep this"] and s.reminders.all() == []
    raise ValueError(f"unknown case {case!r}")


def _run(case: str, embedder: Any, registry: Any, root: Path) -> dict[str, Any]:
    from vesper.capabilities.actions import gcal
    from vesper.capabilities.tools import commitments as handler
    from vesper.capabilities.tools import gcalfree
    from vesper.capabilities.tools import reminders as reminders_handler
    from vesper.core import eventwords
    from vesper.memory import commitments, reminders
    from vesper.memory.facts import FactStore
    from vesper.memory.reminders import ReminderStore
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.undo import UndoJournal
    from vesper.verify.checks import reminders as reminder_checks

    root.mkdir(parents=True)
    world = _World(root, embedder, registry)
    path = root / "reminders" / "reminders.sqlite"
    world.path = path
    facts = root / "facts.sqlite"
    with (
        trials.scratch_home(root),
        trials.no_network(),
        trials.seams(
            (reminders, "_clock", lambda: NOW),
            (eventwords, "_clock", lambda: NOW),
            (commitments, "_clock", lambda: NOW.timestamp()),
            (commitments, "default_path", lambda: path),
            (commitments, "store_key", lambda: None),
            (reminders, "default_path", lambda: path),
            (gcalfree, "session_factory", lambda: world.calendar),
            (gcal, "session_factory", lambda: world.calendar),
            (handler, "session_factory", lambda: world.calendar),
            (handler, "facts_factory", lambda: FactStore(facts) if facts.is_file() else None),
            (reminders_handler, "_store", lambda: ReminderStore(path)),
            (
                reminders_handler,
                "_store_if_any",
                lambda: ReminderStore(path) if path.is_file() else None,
            ),
            (reminder_checks, "open_reminders", lambda: ReminderStore(path)),
        ),
        TraceWriter(root / "traces.sqlite") as writer,
        TraceStore(writer.db_path) as traces,
        UndoJournal(root / "undo", trash=lambda p: None) as journal,
        trials.seams((handler, "trace_store_factory", lambda: TraceStore(writer.db_path))),
    ):
        path.parent.mkdir(parents=True, exist_ok=True)
        world.writer, world.traces, world.journal = writer, traces, journal
        passed = _case(case, world)
        untraced = sum(
            traces.get(r.trace_id) is None
            for r in world.requests
            if r.status != "queued" and r.trace_id not in world.forgotten
        )
        events = len(world.calendar.made())
    return {
        "id": case,
        "passed": bool(passed),
        "requests": len(world.requests),
        "untraced": untraced,
        "events_booked": events,
        "asked": world.asked,
        "request_ms": world.elapsed,
        "false_completion": not passed and any(r.status == "executed" for r in world.requests[-1:]),
    }


def score(embedder: Any, *, registry: Any = None, path: Path = SLICE) -> dict[str, Any]:
    from vesper.capabilities.registry import Registry

    registry = registry or Registry.load(embedder=embedder)
    raw = path.read_bytes()
    fixture = yaml.safe_load(raw)
    rows = []
    with tempfile.TemporaryDirectory(prefix="vesper-commitments-") as folder:
        for case in fixture["cases"]:
            try:
                row = _run(case["id"], embedder, registry, Path(folder) / case["id"])
            except Exception as error:  # noqa: BLE001 - a content-free, visible failure
                row = {
                    "id": case["id"],
                    "passed": False,
                    "requests": 0,
                    "untraced": 0,
                    "events_booked": 0,
                    "asked": 0,
                    "request_ms": [],
                    "false_completion": False,
                    "error": type(error).__name__,
                }
            row["unexpected_events"] = max(0, row["events_booked"] - case.get("events", 0))
            row["passed"] = row["passed"] and row["unexpected_events"] == 0
            rows.append(row)
    durations = sorted(t for row in rows for t in row.pop("request_ms"))
    return {
        "fixture_version": fixture["version"],
        "fixture_sha256": hashlib.sha256(raw).hexdigest(),
        "total": len(rows),
        "passed": sum(r["passed"] for r in rows),
        "false_completions": sum(r["false_completion"] for r in rows),
        "unexpected_events": sum(r["unexpected_events"] for r in rows),
        "untraced": sum(r["untraced"] for r in rows),
        "generative_calls": 0,
        "cost_usd": 0.0,
        "network": "synthetic calendar only; sockets refused",
        "request_ms_p50": round(durations[len(durations) // 2], 3) if durations else None,
        "request_ms_p95": round(durations[min(len(durations) - 1, int(len(durations) * 0.95))], 3)
        if durations
        else None,
        "cases": rows,
    }
