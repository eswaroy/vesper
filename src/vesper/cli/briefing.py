"""``vesper briefing`` — what happened since you were last here, in one glance (2026-10-03,
the owner's "it should feel like Jarvis" list: a morning briefing).

    vesper briefing                     since the last briefing (or 24 hours, the first time)
    vesper briefing --since 2026-10-03  since a point in time instead
    vesper briefing morning [HH:MM|on|off|now]
                                        the day's briefing, said each morning (2026-10-16)

``vesper briefing morning`` is the other briefing (``core/morning.py``, feature 5 of
``documents/jarvis-features.md``): today's events, the reminders due and the unread mail, said
once each morning at the owner's time while ``vesper ui``, ``vesper tray`` or ``vesper voice``
is open. Off until switched on here; ``now`` gives it once at the terminal.

Every number here already has a column or a store of its own: requests (the trace store),
jobs (``jobs/queue.py``), triggers (``triggers/store.py``), model spend (``cli/cost.py``).
This reads them and writes nothing to any of them — it only remembers, in one small file,
*when* the last briefing was given, so the next one knows where to start.

**Counts only, like ``vesper usage`` and ``vesper cost``, never like ``vesper gaps``.** The
wish list's own command prints what you asked for and the gate it did not clear, because you
asked it to; a briefing speaks or prints unprompted (at a conversation's wake, when the tray
opens), so it never carries a word of your own requests — only how many landed where.
"""

import argparse
import json
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from vesper.cli.console import tolerant_stdout

DEFAULT_LOOKBACK_S = 24 * 60 * 60.0  # the first briefing ever: the last day


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "briefing",
        help="what happened since you were last here: jobs, triggers, cost, counts only",
        description="A short digest from the stores vesper already keeps: pending and "
        "finished jobs, trigger firings, model spend against the budget, and how many "
        "requests landed on the wish list. Counts only, never the words of a request.",
    )
    parser.add_argument(
        "--since", metavar="DATE", help="an ISO date/time instead of the last briefing"
    )
    parser.add_argument("--json", action="store_true", help="machine-readable")
    parser.add_argument(
        "action", nargs="?", choices=("morning",),
        help="morning: the day's briefing (calendar, reminders due, unread mail)",
    )  # fmt: skip
    parser.add_argument(
        "value", nargs="?", metavar="HH:MM|on|off|now",
        help="with morning: give it each day at a 24-hour time, switch it on or off, or now",
    )  # fmt: skip
    parser.set_defaults(handler=_run)


@dataclass(slots=True)
class Briefing:
    since: float
    requests: int = 0
    did_work: int = 0
    failed: int = 0
    jobs_active: int = 0
    jobs_done: int = 0
    jobs_failed: int = 0
    trigger_firings: int = 0
    triggers_fired: tuple[str, ...] = ()
    wish_list: int = 0
    open_loops: int = 0  # things said to be unfinished: a count, never their words
    reminders_due: int = 0  # open reminders due today or overdue (2026-10-09; a count only)
    # the capability factory (2026-10-18): groups ready for a tool, proposed tools to review
    tools_ready: int = 0
    tools_waiting: int = 0
    month_to_date_usd: float = 0.0
    monthly_cap_usd: float = 0.0
    used_pct: float = 0.0

    @property
    def quiet(self) -> bool:
        """Nothing happened: the briefing is "all quiet", not an empty report."""
        return not (self.requests or self.jobs_active or self.jobs_done or self.trigger_firings
                    or self.reminders_due or self.tools_waiting)  # fmt: skip

    def as_dict(self) -> dict[str, Any]:
        return {
            "since": datetime.fromtimestamp(self.since).isoformat(timespec="seconds"),
            "requests": self.requests,
            "did_work": self.did_work,
            "failed": self.failed,
            "jobs_active": self.jobs_active,
            "jobs_done": self.jobs_done,
            "jobs_failed": self.jobs_failed,
            "trigger_firings": self.trigger_firings,
            "triggers_fired": list(self.triggers_fired),
            "wish_list": self.wish_list,
            "open_loops": self.open_loops,
            "reminders_due": self.reminders_due,
            "tools_ready": self.tools_ready,
            "tools_waiting": self.tools_waiting,
            "month_to_date_usd": round(self.month_to_date_usd, 4),
            "monthly_cap_usd": self.monthly_cap_usd,
            "used_pct": round(self.used_pct, 1),
        }


def build(since: float, *, trace_conn: Any, jobs: Any, triggers: Any, cost_rows: Any,
          budget: Any) -> Briefing:  # fmt: skip
    """Pure over what its callers already read: no store is opened here."""
    from vesper.cli import cost as cost_cli
    from vesper.eval.usage import _kind

    requests = did_work = failed = 0
    if trace_conn is not None:
        for _, outcome, _latency in trace_conn:
            requests += 1
            kind = _kind(outcome)
            did_work += kind == "did_work"
            failed += kind == "failed"

    active = [job for job in jobs if job.state.value in ("PENDING", "RUNNING")]
    finished = [job for job in jobs if job.finished_at and job.finished_at >= since]
    jobs_done = sum(1 for job in finished if job.state.value == "DONE")
    jobs_failed = sum(1 for job in finished if job.state.value == "FAILED")

    fired = sorted({run["trigger_id"] for run in triggers})

    report = cost_cli.build(cost_rows, since, budget)

    return Briefing(
        since=since, requests=requests, did_work=did_work, failed=failed,
        jobs_active=len(active), jobs_done=jobs_done, jobs_failed=jobs_failed,
        trigger_firings=len(triggers), triggers_fired=tuple(fired),
        month_to_date_usd=report.total.usd, monthly_cap_usd=budget.monthly_usd_cap,
        used_pct=report.used_pct,
    )  # fmt: skip


def render(briefing: Briefing, *, spoken: bool = False) -> str:
    """The typed report, or (``spoken``) the handful of sentences worth saying aloud."""
    since = datetime.fromtimestamp(briefing.since).strftime("%a %H:%M")
    if briefing.quiet:
        return "All quiet since " + since + "." if spoken else f"Nothing since {since}."
    parts = []
    if briefing.requests:
        parts.append(f"{briefing.requests} request(s), {briefing.did_work} did work")
        if briefing.failed:
            parts.append(f"{briefing.failed} failed")
    if briefing.jobs_active:
        parts.append(f"{briefing.jobs_active} job(s) still running")
    if briefing.jobs_done or briefing.jobs_failed:
        parts.append(f"{briefing.jobs_done} job(s) finished" + (
            f", {briefing.jobs_failed} failed" if briefing.jobs_failed else ""
        ))  # fmt: skip
    if briefing.trigger_firings:
        names = ", ".join(briefing.triggers_fired)
        parts.append(f"{briefing.trigger_firings} trigger firing(s) ({names})")
    if briefing.wish_list:
        parts.append(f"{briefing.wish_list} new thing(s) on the wish list")
    if briefing.open_loops:
        parts.append(f'{briefing.open_loops} thing(s) left open (say "where were we")')
    if briefing.reminders_due:
        parts.append(f"{briefing.reminders_due} reminder(s) due today or overdue"
                     + ("" if spoken else " (vesper reminders)"))  # fmt: skip
    if briefing.tools_waiting:
        parts.append(f"{briefing.tools_waiting} tool(s) I wrote waiting for your review"
                     + ("" if spoken else " (vesper factory list)"))  # fmt: skip
    if briefing.tools_ready and not spoken:
        parts.append(f"{briefing.tools_ready} wish-list group(s) ready for a tool "
                     "(vesper factory gaps)")  # fmt: skip
    if spoken:
        sentence = "Since " + since + ": " + "; ".join(parts) + "."
        if briefing.used_pct >= 70:
            sentence += f" Model spend is at {briefing.used_pct:.0f}% of the month's budget."
        return sentence
    lines = [f"since {since}:", *(f"  {part}" for part in parts),
             f"  ${briefing.month_to_date_usd:.4f} of ${briefing.monthly_cap_usd:.2f} "
             f"this month ({briefing.used_pct:.1f}%)"]  # fmt: skip
    return "\n".join(lines)


# ------------------------------------------------------------------ remembering "last time"
def _state_path() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "briefing" / "last.json"


def last_briefing(path: Path | None = None) -> float | None:
    """When a briefing was last given, or ``None`` before the first one."""
    found = path or _state_path()
    if not found.is_file():
        return None
    try:
        return float(json.loads(found.read_text(encoding="utf-8"))["ts"])
    except (ValueError, KeyError, OSError):
        return None


def mark_given(now: float | None = None, path: Path | None = None) -> None:
    found = path or _state_path()
    found.parent.mkdir(parents=True, exist_ok=True)
    found.write_text(json.dumps({"ts": now if now is not None else time.time()}), encoding="utf-8")


# ------------------------------------------------------------------ the real stores
def _open_loops(conn: Any) -> int:
    """How many things were left open, per kind of front door; a count, never a word."""
    import time

    from vesper.memory import conversation_memory, digests

    count = 0
    try:
        for entry_point in ("ui", "cli", "voice"):
            found = conversation_memory.read(conn, entry_point, time.time())
            if found is not None:
                groups = [g for g in (found.current, *found.earlier) if g]
                count += len(digests.open_loops(groups))
    except Exception:  # noqa: BLE001 - the briefing is said without this count
        return 0
    return count


def gather(
    since: float, *, db_path: Path | None = None, jobs_dir: Path | None = None,
    triggers_dir: Path | None = None,
) -> Briefing:  # fmt: skip
    """``build`` with real stores, opened read-only.

    A bare ``vesper briefing`` wants the current ``VESPER_HOME``'s own stores, the defaults
    below. A caller that already has a session (the shell, voice) passes its *own* store's
    path instead (``session.store.db_path`` and its siblings): never the global default,
    which could be a different home when a scratch one is in use for testing a capability.
    """
    from vesper.core.governor import BUDGET, period_start
    from vesper.jobs.queue import JobStore, default_jobs_dir
    from vesper.memory import sqlite as db
    from vesper.memory.traces import default_db_path
    from vesper.triggers.store import TriggerStore, default_triggers_dir

    path = db_path or default_db_path()
    trace_conn: list[tuple[float, str | None, int | None]] = []
    cost_rows: list[dict[str, Any]] = []
    if path.is_file():
        from vesper.cli.store import store_key

        conn = db.connect(path, store_key(path), read_only=True)
        try:
            trace_conn = [
                (row[0], row[1], row[2])
                for row in conn.execute(
                    "SELECT ts, outcome, latency_ms_total FROM traces_live "
                    "WHERE parent_id IS NULL AND ts >= ? ORDER BY ts",
                    (since,),
                )
            ]
            month_start = period_start(time.time(), BUDGET.reset_day)
            cost_rows = [
                dict(row)
                for row in conn.execute(
                    "SELECT ts, tier, executed, tokens_in, tokens_out, cost_usd, is_shadow, "
                    "cost_detail FROM traces_costed WHERE ts >= ? AND cost_usd IS NOT NULL "
                    "ORDER BY ts",
                    (month_start,),
                )
            ]
            wish_list = conn.execute(
                "SELECT count(*) FROM traces_live WHERE parent_id IS NULL AND ts >= ? "
                "AND outcome IN ('no_capability', 'unavailable')",
                (since,),
            ).fetchone()[0]
            open_loops = _open_loops(conn)
        finally:
            conn.close()
    else:
        wish_list = open_loops = 0

    jobs = JobStore(jobs_dir or default_jobs_dir()).recent(limit=200)
    triggers = TriggerStore(triggers_dir or default_triggers_dir()).runs(since=since, limit=200)
    report = build(
        since, trace_conn=trace_conn, jobs=jobs, triggers=triggers, cost_rows=cost_rows,
        budget=BUDGET,
    )  # fmt: skip
    report.wish_list = wish_list
    report.open_loops = open_loops
    report.reminders_due = _reminders_due(path)
    report.tools_ready, report.tools_waiting = _factory_counts(path)
    return report


def _reminders_due(db_path: Path) -> int:
    """Open reminders due today or already late, counted (the words are never printed here).
    The reminder store sits beside the trace store and shares its key."""
    from datetime import datetime as moment

    from vesper.memory.reminders import REMINDERS_FILENAME, ReminderStore

    store_path = db_path.parent / "reminders" / REMINDERS_FILENAME
    if not store_path.is_file():
        return 0
    from vesper.cli.store import store_key
    from vesper.memory import sqlite as db

    key = store_key(db_path) if db.is_encrypted(store_path) else None
    now = moment.now()
    with ReminderStore(store_path, key=key) as store:
        due = [r.due for r in store.all("open")]
    return sum(1 for d in due if d is not None and (d.at.date() <= now.date()))


def _factory_counts(db_path: Path) -> tuple[int, int]:
    """(wish-list groups ready for a tool, proposed tools waiting for the owner): counts from the
    groups as last grouped (``vesper factory gaps``), never grouped here (the briefing is said
    when the shell opens). The factory's store sits beside the trace store and shares its key."""
    from vesper.factory import propose, store

    store_path = db_path.parent / "factory" / store.FILENAME
    if not store_path.is_file():
        return 0, 0
    from vesper.cli.store import store_key
    from vesper.memory import sqlite as db

    try:
        key = store_key(db_path) if db.is_encrypted(store_path) else None
        with store.FactoryStore(store_path, key=key) as kept:
            groups, proposals = kept.groups(), kept.proposals()
    except Exception:  # noqa: BLE001 - a count left out is better than no briefing
        return 0, 0
    waiting = sum(1 for p in proposals if p.status == store.VALIDATED)
    return propose.counts(groups)["ready"], waiting


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    if getattr(args, "action", None) == "morning":
        return _morning(args.value)
    if getattr(args, "value", None) is not None:
        print("error: a value goes with `vesper briefing morning`", file=sys.stderr)
        return 2
    if args.since:
        since = datetime.fromisoformat(args.since).timestamp()
    else:
        since = last_briefing() or (time.time() - DEFAULT_LOOKBACK_S)
    briefing = gather(since)
    if args.json:
        import json as _json

        print(_json.dumps(briefing.as_dict(), indent=2))
    else:
        print(render(briefing))
    mark_given()
    return 0


# ------------------------------------------------------------------ the day's briefing
def _morning(value: str | None) -> int:
    """``vesper briefing morning``: say whether it is on; switch it; or give it now."""
    from vesper.core import alarms

    settings = alarms.read_morning()
    if value is None:
        print(_morning_state(settings))
        return 0
    if value == "now":
        return _morning_now()
    if value in ("on", "off"):
        settings["enabled"] = value == "on"
    else:
        hour_minute = alarms.clock_time(value)
        if hour_minute is None:
            print(f"error: {value!r} is not a 24-hour time like 08:00, nor on, off or now",
                  file=sys.stderr)  # fmt: skip
            return 2
        settings = {"enabled": True, "at": f"{hour_minute[0]:02d}:{hour_minute[1]:02d}"}
    alarms.write_morning(settings)
    print(_morning_state(settings))
    if settings["enabled"]:
        now = datetime.now()
        hour, minute = alarms.clock_time(settings["at"]) or (0, 0)
        if now >= now.replace(hour=hour, minute=minute, second=0, microsecond=0):
            # Switched on after today's time: the first one is tomorrow's, never one at once.
            alarms.claim_morning(now.date())
            print(f"The first is tomorrow at {settings['at']}; "
                  "`vesper briefing morning now` gives today's here.")  # fmt: skip
    return 0


def _morning_state(settings: dict[str, Any]) -> str:
    if not settings["enabled"]:
        return ("The morning briefing is off. `vesper briefing morning 08:00` gives it each "
                "morning at that time while vesper ui, vesper tray or vesper voice is open; "
                "`vesper briefing morning now` gives it once here.")  # fmt: skip
    from vesper.core.alarms import MORNING_WINDOW_S

    return (f"The morning briefing is on: at {settings['at']} each day, while vesper ui, "
            "vesper tray or vesper voice is open (or when one opens within "
            f"{MORNING_WINDOW_S // 3600} hours after): a notification, the voice and a notice "
            "on the page. It reads today's events and how many emails are unread from your "
            "Google account, and the reminders due; a private event's title is never said. "
            "`vesper briefing morning off` turns it off.")  # fmt: skip


def _morning_now() -> int:
    """The day's briefing once, printed; one content-free row (it reads the Google account)."""
    from vesper.core import alarms

    started = time.perf_counter()
    text, day = alarms.morning_text()
    print(text)
    record = alarms.morning_record(
        day,
        [],
        entry_point="cli",
        how="command",
        latency_ms=round((time.perf_counter() - started) * 1000),
    )
    try:
        with _trace_writer() as writer:
            writer.submit(record)
    except Exception as failure:  # noqa: BLE001 - the briefing was given; say the row was not
        print(f"(the briefing was not traced: {type(failure).__name__})", file=sys.stderr)
    return 0


def _trace_writer() -> Any:
    from vesper.cli.store import store_key
    from vesper.memory.traces import TraceWriter, default_db_path
    from vesper.safety.secrets import SecretsVault

    key = store_key(default_db_path())  # the store's own key when it is encrypted
    return TraceWriter(redactor=SecretsVault().redactor(), key=key)
