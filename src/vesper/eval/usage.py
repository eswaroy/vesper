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
# no_capability, unavailable, declined, blocked, cancelled, nothing_to_do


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
        kind = (
            "unrecorded"
            if outcome is None
            else "did_work"
            if outcome in DID_WORK
            else "failed"
            if outcome in FAILED
            else "stopped"
        )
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
