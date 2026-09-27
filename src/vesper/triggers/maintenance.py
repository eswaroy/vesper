"""vesper's own read-only reports, for scheduled triggers (plan section 7's starter set).

Three of the plan's starter triggers are about vesper itself, not a capability a request runs:

- ``retention_preview`` (daily 23:00): what ``vesper purge`` **would** remove, as counts by
  class and source. It never deletes: purging real data waits for the owner
  (``documents/data-lifecycle.md``), so the trigger reports and the owner decides.
- ``budget`` (daily 23:00, the plan's "budget rollup"): month-to-date model spend against the
  budget, the same numbers as ``vesper cost``.
- ``health`` (weekly Sunday 02:00): the spec checks ``vesper capabilities check`` runs (every
  handler imports, every check and fixture exists). The plan's full health job also runs every
  smoke test (section 25, not in Phase 4's table); this is the part that needs no execution and
  sends nothing anywhere.

Each returns one line for the notification and a content-free detail for the trace row: counts,
dollars and capability ids, never the text of a request.
"""

import time
from typing import Any


def run(name: str, context: Any) -> tuple[str, dict[str, Any]]:
    """(one line, detail). ``context`` supplies ``store_path``, ``store_key`` and ``registry``."""
    if name == "retention_preview":
        return retention_preview(context)
    if name == "budget":
        return budget(context)
    if name == "health":
        return health(context)
    if name == "nightly":  # the plan's "retention purge, budget rollup", as reports
        kept, kept_detail = retention_preview(context)
        spent, spent_detail = budget(context)
        return f"{kept}; {spent}", {"retention": kept_detail, "budget": spent_detail}
    raise ValueError(f"unknown maintenance report {name!r}")


def retention_preview(context: Any) -> tuple[str, dict[str, Any]]:
    from vesper.safety.retention import plan_purge

    counts, _ = plan_purge(context.store_path, now=time.time(), key=context.store_key)
    total = sum(counts.values())
    detail = {f"{cls}/{source}": n for (cls, source), n in sorted(counts.items())}
    line = (
        f"a purge would remove {total} request(s) past their retention; nothing was deleted "
        "(vesper purge --dry-run shows them)"
        if total
        else "nothing is past its retention"
    )
    return line, {"would_remove": detail, "total": total}


def budget(context: Any) -> tuple[str, dict[str, Any]]:
    from vesper.cli.cost import build
    from vesper.core.governor import BUDGET, period_start
    from vesper.memory import sqlite as db

    since = period_start(time.time(), BUDGET.reset_day)
    conn = db.connect(context.store_path, context.store_key, read_only=True)
    try:
        rows = [
            dict(row)
            for row in conn.execute(
                "SELECT ts, tier, executed, tokens_in, tokens_out, cost_usd, is_shadow "
                "FROM traces_costed WHERE ts >= ? AND cost_usd IS NOT NULL",
                (since,),
            )
        ]
    finally:
        conn.close()
    report = build(rows, since, BUDGET)
    data = report.as_dict()
    line = (
        f"${data['total']['usd']:.2f} of ${BUDGET.monthly_usd_cap:.2f} this month "
        f"({data['used_pct']}%), {data['total']['calls']} model call(s)"
    )
    return line, {"usd": data["total"]["usd"], "used_pct": data["used_pct"],
                  "calls": data["total"]["calls"]}  # fmt: skip


def health(context: Any) -> tuple[str, dict[str, Any]]:
    from vesper.capabilities.registry import Registry, RegistryError

    try:
        registry = Registry.load(embedder=context.embedder, cache=context.vector_cache)
    except RegistryError as error:
        problems = [str(p) for p in getattr(error, "problems", [str(error)])]
        return f"capability specs have {len(problems)} problem(s): vesper capabilities check", {
            "healthy": False,
            "problems": len(problems),
        }
    return f"{len(registry)} capability specs valid", {"healthy": True, "specs": len(registry)}
