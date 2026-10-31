"""The daily-use metric (Phase 2 step 8): is vesper actually used, and is use falling?

Phase 2 exits when vesper is in daily use, and from Phase 2 the guardrails' **stop rule**
applies: *two consecutive weeks of falling daily invocations means feature work stops
until latency and reliability are fixed.* This module is that number and that rule.

- **An invocation** is a top-level live request: a row of ``traces_live`` (not imported,
  not a shadow run) with no parent. Counted per **local calendar day**.
- **By outcome**, so use is not confused with usefulness: *did work* (executed, answered,
  undone, partly undone), *stopped by design* (a dry run, a question asked, nothing
  matched, declined, blocked, nothing to do, cancelled), *failed*. Rows from before
  outcomes were recorded (migration 4) are counted as *unrecorded*.
- **Weekly**: the mean daily invocations of each Monday-Sunday week, days without use
  counting as zero. Only **complete** weeks are judged; the current week is shown, never
  judged. The rule fires when the last three complete weeks fell twice in a row.
- Alongside, per week, what the rule says to fix: p50/p95 latency and the failure rate.

Counts only: no request text is read. ``since`` starts the count at a date, because the
earliest live rows are development runs, not the owner's daily use.
"""

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

DID_WORK = frozenset({"executed", "answered", "undone", "partly_undone"})
FAILED = frozenset({"failed"})
# everything else recorded is designed behaviour: dry_run, needs_input, ambiguous,
# no_capability, unavailable, declined, blocked, cancelled, nothing_to_do; and (W03) interrupted
# (a Ctrl+C or a crash: the row cannot tell which) and recovered (a retry that found the earlier
# request's work made and did nothing again)


@dataclass(frozen=True, slots=True)
class Day:
    day: date
    invocations: int
    did_work: int
    stopped: int
    failed: int
    unrecorded: int


@dataclass(frozen=True, slots=True)
class Week:
    start: date  # a Monday
    complete: bool
    days_counted: int
    invocations: int
    mean_per_day: float
    failure_rate: float | None
    latency_p50: float | None
    latency_p95: float | None


@dataclass(slots=True)
class UsageReport:
    since: date | None
    today: date
    days: list[Day] = field(default_factory=list)
    weeks: list[Week] = field(default_factory=list)

    @property
    def stop(self) -> bool:
        """Two consecutive weeks of falling daily invocations (complete weeks only)."""
        judged = [week for week in self.weeks if week.complete]
        if len(judged) < 3:
            return False
        a, b, c = (week.mean_per_day for week in judged[-3:])
        return c < b < a

    @property
    def verdict(self) -> str:
        judged = [week for week in self.weeks if week.complete]
        if self.stop:
            return (
                "STOP: daily use fell two weeks running. Feature work stops until latency "
                "and reliability are fixed (guardrails, Phase 2 stop rule)."
            )
        if len(judged) < 3:
            return f"not judged yet: {len(judged)} complete week(s), the rule needs 3"
        return "use is not falling two weeks running"

    def as_dict(self) -> dict[str, Any]:
        return {
            "since": self.since.isoformat() if self.since else None,
            "today": self.today.isoformat(),
            "stop": self.stop,
            "verdict": self.verdict,
            "days": [
                {
                    "day": d.day.isoformat(),
                    "invocations": d.invocations,
                    "did_work": d.did_work,
                    "stopped": d.stopped,
                    "failed": d.failed,
                    "unrecorded": d.unrecorded,
                }
                for d in self.days
            ],
            "weeks": [
                {
                    "start": w.start.isoformat(),
                    "complete": w.complete,
                    "days_counted": w.days_counted,
                    "invocations": w.invocations,
                    "mean_per_day": round(w.mean_per_day, 2),
                    "failure_rate": w.failure_rate,
                    "latency_p50": w.latency_p50,
                    "latency_p95": w.latency_p95,
                }
                for w in self.weeks
            ],
        }


def _kind(outcome: str | None) -> str:
    if outcome is None:
        return "unrecorded"
    if outcome in DID_WORK:
        return "did_work"
    return "failed" if outcome in FAILED else "stopped"


def invocations(conn: Any, since: date | None = None) -> list[tuple[float, str | None, int | None]]:
    """(ts, outcome, latency_ms) of every top-level live request. No text is read."""
    sql = (
        "SELECT ts, outcome, latency_ms_total FROM traces_live "
        "WHERE parent_id IS NULL AND ts >= ? ORDER BY ts"
    )
    start = datetime.combine(since, datetime.min.time()).timestamp() if since else 0.0
    return [(row[0], row[1], row[2]) for row in conn.execute(sql, (start,))]


def build_report(
    rows: list[tuple[float, str | None, int | None]], *, today: date, since: date | None = None
) -> UsageReport:
    """Days and weeks from ``rows`` (local time). Pure: tests hand it rows directly."""
    report = UsageReport(since=since, today=today)
    if not rows and since is None:
        return report
    first = since or datetime.fromtimestamp(rows[0][0]).date()
    per_day: dict[date, Counter[str]] = {}
    latencies: dict[date, list[int]] = {}
    for ts, outcome, latency in rows:
        day = datetime.fromtimestamp(ts).date()
        if day < first or day > today:
            continue
        kind = _kind(outcome)
        per_day.setdefault(day, Counter())[kind] += 1
        if latency is not None:
            latencies.setdefault(day, []).append(latency)

    day = first
    while day <= today:  # every day, zeros included: a day without use is a data point
        counts = per_day.get(day, Counter())
        report.days.append(
            Day(day, sum(counts.values()), counts["did_work"], counts["stopped"],
                counts["failed"], counts["unrecorded"])
        )  # fmt: skip
        day += timedelta(days=1)

    by_week: dict[date, list[Day]] = {}
    for entry in report.days:
        by_week.setdefault(entry.day - timedelta(days=entry.day.weekday()), []).append(entry)
    for start, days in sorted(by_week.items()):
        total = sum(d.invocations for d in days)
        recorded = sum(d.did_work + d.stopped + d.failed for d in days)
        failed = sum(d.failed for d in days)
        week_latencies = sorted(x for d in days for x in latencies.get(d.day, []))
        report.weeks.append(
            Week(
                start=start,
                complete=start + timedelta(days=6) < today and len(days) == 7,
                days_counted=len(days),
                invocations=total,
                mean_per_day=total / len(days),
                failure_rate=round(failed / recorded, 3) if recorded else None,
                latency_p50=_percentile(week_latencies, 0.50),
                latency_p95=_percentile(week_latencies, 0.95),
            )
        )
    return report


# --------------------------------------------------------------- by capability
# Which capability a request used, so "vesper is the default for conversion and
# organisation" is a count rather than a judgement. `matched_capability` holds the top
# candidate even when nothing was dispatched (the resolver keeps it to calibrate
# thresholds), so a request counts for a capability only if it got past resolution.
UNDO = "vesper undo"
ASK = "vesper ask"
NOT_DISPATCHED = "(no capability)"
_NOT_DISPATCHED_OUTCOMES = frozenset({"ambiguous", "no_capability", "unavailable"})
_NOT_DISPATCHED_PATHS = frozenset({"none", "unavailable"})  # rows from before outcomes

# The Phase 2 exit's "conversion and organisation" (documents/phase-2-state-of-the-build.md
# section 11): the capabilities that turn one file into another, and fs.organise.
CONVERSION = frozenset({"doc.convert", "docx.create_from_markdown", "pdf.extract_text"})
ORGANISATION = frozenset({"fs.organise"})


def capability_of(
    executed: str | None, resolution_path: str | None, matched: str | None, outcome: str | None
) -> str:
    """The capability a top-level request row used, from its columns alone.

    Phase 6 fix: since the Phase 3 router, a question a model answers keeps its closest
    capability in ``matched_capability`` with outcome ``answered``, and was counted as that
    capability's use (11 spoken questions as "deck.compose", 12 as "social.post_bluesky").
    A capability is used when it ran, or when resolution dispatched it (a dry run, a
    confirmation declined); never by an answer it did not give.
    """
    if executed == "vesper.undo":
        return UNDO
    if resolution_path is None:  # only `vesper ask` rows skip resolution
        return ASK
    ran = (executed or "").split("@", 1)[0] if "@" in (executed or "") else None
    if ran:
        return ran  # it ran (the interpreter may have dispatched other than the top match)
    if matched is None or outcome in _NOT_DISPATCHED_OUTCOMES or outcome == "answered":
        return NOT_DISPATCHED
    if resolution_path in _NOT_DISPATCHED_PATHS:
        return NOT_DISPATCHED
    return matched


def capability_invocations(
    conn: Any, since: date | None = None
) -> list[tuple[float, str | None, str]]:
    """(ts, outcome, capability) of every top-level live request. No text is read."""
    sql = (
        "SELECT ts, outcome, executed, resolution_path, matched_capability FROM traces_live "
        "WHERE parent_id IS NULL AND ts >= ? ORDER BY ts"
    )
    start = datetime.combine(since, datetime.min.time()).timestamp() if since else 0.0
    return [
        (row[0], row[1], capability_of(row[2], row[3], row[4], row[1]))
        for row in conn.execute(sql, (start,))
    ]


@dataclass(frozen=True, slots=True)
class CapabilityWeek:
    start: date  # a Monday
    complete: bool
    capability: str
    uses: int
    did_work: int
    stopped: int
    failed: int
    work_days: frozenset[date]  # the days on which it did work

    @property
    def days_used(self) -> int:
        return len(self.work_days)


def by_capability(
    rows: list[tuple[float, str | None, str]], *, today: date, since: date | None = None
) -> list[CapabilityWeek]:
    """Per week, per capability: uses, outcomes and days it did work. Pure."""
    if not rows and since is None:
        return []
    first = since or datetime.fromtimestamp(rows[0][0]).date()
    counts: dict[tuple[date, str], Counter[str]] = {}
    work_days: dict[tuple[date, str], set[date]] = {}
    for ts, outcome, capability in rows:
        day = datetime.fromtimestamp(ts).date()
        if day < first or day > today:
            continue
        key = (day - timedelta(days=day.weekday()), capability)
        kind = _kind(outcome)
        counts.setdefault(key, Counter())[kind] += 1
        if kind == "did_work":
            work_days.setdefault(key, set()).add(day)
    result = []
    for (start, capability), c in sorted(counts.items()):
        result.append(
            CapabilityWeek(
                start=start,
                # the weekly report's rule: all seven days counted, and the week over
                complete=start >= first and start + timedelta(days=6) < today,
                capability=capability,
                uses=sum(c.values()),
                did_work=c["did_work"],
                stopped=c["stopped"],
                failed=c["failed"],
                work_days=frozenset(work_days.get((start, capability), ())),
            )
        )
    return result


def format_by_capability(weeks: list[CapabilityWeek]) -> str:
    lines = ["by capability"]
    if not weeks:
        lines.append("  no live requests yet")
        return "\n".join(lines)
    lines.append(
        f"  {'week of':10} {'capability':26} {'uses':>5} {'did work':>8} {'failed':>6} {'days':>4}"
    )
    current = None
    for w in weeks:
        if current is not None and w.start != current:
            lines.append("")
        current = w.start
        flag = "" if w.complete else "  (in progress)"
        lines.append(
            f"  {w.start.isoformat()} {w.capability:26} {w.uses:>5} {w.did_work:>8} "
            f"{w.failed:>6} {w.days_used:>4}{flag}"
        )
    lines.append("")
    lines.append(
        "  conversion = " + ", ".join(sorted(CONVERSION))
        + "; organisation = " + ", ".join(sorted(ORGANISATION))
    )  # fmt: skip
    for start in sorted({w.start for w in weeks}):
        week = [w for w in weeks if w.start == start]
        chosen = [w for w in week if w.capability in CONVERSION | ORGANISATION]
        did = sum(w.did_work for w in chosen)
        days = len(frozenset().union(*(w.work_days for w in chosen)))
        lines.append(
            f"  {start.isoformat()} conversion and organisation: {did} did work on {days} "
            f"day(s), {sum(w.failed for w in chosen)} failed"
        )
    return "\n".join(lines)


def _percentile(values: list[int], share: float) -> float | None:
    if not values:
        return None
    index = min(len(values) - 1, round(share * (len(values) - 1)))
    return float(values[index])


def format_usage(report: UsageReport, *, days_shown: int = 14) -> str:
    lines = [f"daily use{' since ' + report.since.isoformat() if report.since else ''}"]
    if not report.days:
        lines.append("  no live requests yet")
        return "\n".join(lines)
    lines.append(f"  {'day':10} {'uses':>5}  {'did work':>8} {'stopped':>7} {'failed':>6}")
    for d in report.days[-days_shown:]:
        extra = f"  (+{d.unrecorded} unrecorded)" if d.unrecorded else ""
        lines.append(
            f"  {d.day.isoformat()} {d.invocations:>5}  {d.did_work:>8} {d.stopped:>7} "
            f"{d.failed:>6}{extra}"
        )
    lines.append("")
    lines.append(f"  {'week of':10} {'per day':>7} {'uses':>5} {'fail':>6} {'p50 ms':>7} "
                 f"{'p95 ms':>7}")  # fmt: skip
    for w in report.weeks:
        rate = f"{w.failure_rate:.0%}" if w.failure_rate is not None else "-"
        p50 = f"{w.latency_p50:.0f}" if w.latency_p50 is not None else "-"
        p95 = f"{w.latency_p95:.0f}" if w.latency_p95 is not None else "-"
        flag = "" if w.complete else f"  (in progress, {w.days_counted} day(s); not judged)"
        lines.append(
            f"  {w.start.isoformat()} {w.mean_per_day:>7.1f} {w.invocations:>5} {rate:>6} "
            f"{p50:>7} {p95:>7}{flag}"
        )
    lines.append("")
    lines.append(f"  {report.verdict}")
    return "\n".join(lines)
