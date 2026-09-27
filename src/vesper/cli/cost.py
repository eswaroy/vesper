"""``vesper cost`` — what model calls have cost this budget month, and what is left.

    vesper cost            month-to-date against the budget, by tier, by model and by day
    vesper cost --json     the same, machine-readable

Read from the trace store (``traces_costed``: live requests and shadow runs, never imported
history), the same figure the cost governor checks before every model call. Counts, tokens
and dollars only; no request text is read, and looking writes no trace.
"""

import argparse
import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from vesper.cli.console import tolerant_stdout


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "cost",
        help="model spend this budget month, by tier, model and day, against the budget",
        description="Month-to-date model spend from the trace store, against the budget "
        "the cost governor enforces. Counts and dollars only.",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable")
    parser.set_defaults(handler=_run)


@dataclass(slots=True)
class Line:
    calls: int = 0
    shadow_calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    usd: float = 0.0

    def add(self, row: dict[str, Any]) -> None:
        self.calls += 1
        self.shadow_calls += int(bool(row.get("is_shadow")))
        self.tokens_in += int(row.get("tokens_in") or 0)
        self.tokens_out += int(row.get("tokens_out") or 0)
        self.usd += float(row.get("cost_usd") or 0.0)

    def as_dict(self) -> dict[str, Any]:
        return {
            "calls": self.calls,
            "shadow_calls": self.shadow_calls,
            "tokens_in": self.tokens_in,
            "tokens_out": self.tokens_out,
            "usd": round(self.usd, 6),
        }


@dataclass(slots=True)
class CostReport:
    since: float
    budget: Any  # vesper.core.governor.Budget
    total: Line = field(default_factory=Line)
    by_tier: dict[str, Line] = field(default_factory=lambda: defaultdict(Line))
    by_model: dict[str, Line] = field(default_factory=lambda: defaultdict(Line))
    by_day: dict[str, Line] = field(default_factory=lambda: defaultdict(Line))

    @property
    def used_pct(self) -> float:
        cap = self.budget.monthly_usd_cap
        return 100.0 if cap == 0 else 100.0 * self.total.usd / cap

    def as_dict(self) -> dict[str, Any]:
        return {
            "since": datetime.fromtimestamp(self.since).isoformat(timespec="seconds"),
            "monthly_cap_usd": self.budget.monthly_usd_cap,
            "per_request_cap_usd": self.budget.per_request_usd_cap,
            "used_pct": round(self.used_pct, 2),
            "total": self.total.as_dict(),
            "by_tier": {k: v.as_dict() for k, v in sorted(self.by_tier.items())},
            "by_model": {k: v.as_dict() for k, v in sorted(self.by_model.items())},
            "by_day": {k: v.as_dict() for k, v in sorted(self.by_day.items())},
        }


def build(rows: list[dict[str, Any]], since: float, budget: Any) -> CostReport:
    """Rows are model calls that carry a cost: request parents, model steps and shadow runs.

    "By model" names the models that were paid, from the row's ``cost_detail.by_model``
    (written from Phase 3's audit on): a composite's model step, or the extractor, records its
    capability as ``executed``, and a request that failed over paid two models. Rows from
    before it fall back to ``executed``.
    """
    report = CostReport(since, budget)
    for row in rows:
        report.total.add(row)
        report.by_tier[str(row.get("tier") or "unknown")].add(row)
        paid = _paid_models(row)
        for name, share in paid.items():
            # A row paid to two models (a failover, an escalation) cannot split its tokens by
            # model without guessing: they stay in the totals, by tier and by day.
            split = {} if len(paid) == 1 else {"tokens_in": 0, "tokens_out": 0}
            report.by_model[name].add(row | {"cost_usd": share} | split)
        report.by_day[datetime.fromtimestamp(row["ts"]).date().isoformat()].add(row)
    return report


def _paid_models(row: dict[str, Any]) -> dict[str, float]:
    detail = row.get("cost_detail")
    if isinstance(detail, str):
        try:
            detail = json.loads(detail)
        except ValueError:
            detail = None
    by_model = detail.get("by_model") if isinstance(detail, dict) else None
    if isinstance(by_model, dict) and by_model:
        return {str(name): float(usd or 0.0) for name, usd in by_model.items()}
    return {str(row.get("executed") or "unknown"): float(row.get("cost_usd") or 0.0)}


def render(report: CostReport) -> str:
    budget = report.budget
    start = datetime.fromtimestamp(report.since).date().isoformat()
    lines = [
        f"model spend since {start} (budget resets on day {budget.reset_day} of each month)",
        f"  ${report.total.usd:.4f} of ${budget.monthly_usd_cap:.2f}  ({report.used_pct:.1f}%)"
        f"   per-request cap ${budget.per_request_usd_cap:.2f}   warns at {budget.warn_at_pct:g}%",
        f"  {report.total.calls} call(s), {report.total.shadow_calls} of them shadow runs; "
        f"{report.total.tokens_in:,} tokens in, {report.total.tokens_out:,} out",
    ]
    if report.used_pct >= 100:
        lines.append("  DEGRADED: the month's budget is spent; paid models are off until it resets")
    elif report.used_pct >= budget.warn_at_pct:
        lines.append(f"  WARNING: {report.used_pct:.0f}% of the month's budget is spent")
    for title, table in (("by tier", report.by_tier), ("by model", report.by_model)):
        if table:
            lines.append(f"\n  {title}")
            for name, line in sorted(table.items(), key=lambda kv: -kv[1].usd):
                lines.append(f"    {name:40} {line.calls:>5} calls  ${line.usd:.4f}")
    if report.by_day:
        lines.append("\n  by day")
        for day, line in sorted(report.by_day.items()):
            lines.append(f"    {day}  {line.calls:>5} calls  ${line.usd:.4f}")
    if not report.total.calls:
        lines.append("\n  No model calls this month.")
    return "\n".join(lines)


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    import time

    from vesper.cli.store import store_key
    from vesper.core.governor import BUDGET, period_start
    from vesper.memory import sqlite as db
    from vesper.memory.traces import default_db_path

    since = period_start(time.time(), BUDGET.reset_day)
    path = default_db_path()
    rows: list[dict[str, Any]] = []
    if path.is_file():
        conn = db.connect(path, store_key(path), read_only=True)
        try:
            rows = [
                dict(row)
                for row in conn.execute(
                    "SELECT ts, tier, executed, tokens_in, tokens_out, cost_usd, is_shadow, "
                    "cost_detail "
                    "FROM traces_costed WHERE ts >= ? AND cost_usd IS NOT NULL ORDER BY ts",
                    (since,),
                )
            ]
        finally:
            conn.close()
    report = build(rows, since, BUDGET)
    print(json.dumps(report.as_dict(), indent=2) if args.json else render(report))
    return 0
