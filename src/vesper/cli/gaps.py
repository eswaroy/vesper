"""``vesper gaps`` — the wish list: what you asked for that vesper cannot do yet.

Every request, typed at a prompt or (from Phase 4) spoken, is traced with its outcome. One
that ended with no capability, or with a capability that could not run, is a feature you
wanted; this groups those so the next thing to build is easy to see:

    vesper gaps                what you asked for and vesper could not do, most-asked first
    vesper gaps --days 14      only the last two weeks
    vesper gaps --all          every phrasing under each group, not just the latest
    vesper gaps --export       also write it to data/reports/ (private, never committed)
    vesper gaps --json         the same, for a script

It reads the trace store and writes nothing to it. Requests are grouped by meaning on this
machine; nothing is sent anywhere. A near miss (the closest capability scored just under the
floor) usually means "improve that capability", not "build a new one", and the list says so.
Existing capabilities that failed, needed more from you, were undone or were confused with
another are listed after it: those are the improvements.
"""

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_FAILED = 1
SHOWN_BY_DEFAULT = 3  # phrasings under a group, unless --all


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "gaps",
        help="what you asked for that vesper cannot do yet (the wish list)",
        description="Group the requests vesper could not act on, by meaning, most-asked "
        "first, with the closest existing capability and what kind of thing would satisfy "
        "each. Reads the local trace store; writes nothing to it.",
    )
    parser.add_argument("--days", type=int, metavar="N", help="only the last N days")
    parser.add_argument("--all", action="store_true", help="show every phrasing in each group")
    parser.add_argument(
        "--similarity",
        type=float,
        default=None,
        metavar="X",
        help="how alike two requests must be to count as one wish (default 0.82)",
    )
    parser.add_argument(
        "--export",
        nargs="?",
        const="",
        metavar="FILE",
        help="also write it as markdown (default: data/reports/wishlist-<date>.md, private)",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.memory.sqlite import StoreLockedError
    from vesper.memory.traces import TraceStore

    since = time.time() - args.days * 86400 if args.days else 0.0
    try:
        with TraceStore() as store:
            rows = store.unmet_requests(since)
            outcomes = store.capability_outcomes(since)
    except StoreLockedError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED

    report = build_report(rows, outcomes, days=args.days, similarity=args.similarity)
    if args.json:
        print(json.dumps(report.as_dict(), indent=2, ensure_ascii=False))
    else:
        print(render(report, show_all=args.all))
    if args.export is not None:
        path = _export_path(args.export)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render(report, show_all=True, markdown=True), encoding="utf-8")
        print(f"\nWritten to {path} (private: data/ is never committed).", file=sys.stderr)
    return 0


class Report:
    """The wish list, ready to print."""

    def __init__(self, wishes: list[Any], struggles: list[Any], days: int | None) -> None:
        self.wishes, self.struggles, self.days = wishes, struggles, days

    def as_dict(self) -> dict[str, Any]:
        return {
            "days": self.days,
            "wishes": [
                {
                    "kind": w.kind,
                    "count": w.count,
                    "latest": w.latest.text,
                    "phrasings": sorted({r.text for r in w.requests}),
                    "first_seen": w.first_ts,
                    "last_seen": w.latest.ts,
                    "entry_points": w.entry_points,
                    "closest": w.closest[0],
                    "closest_score": w.closest[1],
                    "near_miss": w.near_miss,
                    "suggested": w.suggested,
                    "trace_ids": [r.trace_id for r in w.requests],
                }
                for w in self.wishes
            ],
            "struggling_capabilities": [
                {
                    "capability": s.capability,
                    "executed": s.executed,
                    "failed": s.failed,
                    "needs_input": s.needs_input,
                    "undone": s.undone,
                    "confused_with": dict(s.confused_with),
                }
                for s in self.struggles
            ],
        }


def build_report(
    rows: list[dict[str, Any]],
    outcomes: list[dict[str, Any]],
    *,
    days: int | None = None,
    similarity: float | None = None,
    embed: Any = None,
) -> Report:
    """Group unmet requests and pick out the capabilities that stumbled."""
    from vesper.memory import gaps

    requests = [gaps.classify_request(row) for row in rows]
    wishes: list[Any] = []
    if requests:
        wishes = gaps.cluster(
            requests, embed or _embedder(requests), similarity or gaps.DEFAULT_SIMILARITY
        )
    return Report(wishes, gaps.struggles(outcomes), days)


def _embedder(requests: list[Any]) -> Any:
    """The local embedder, or exact-text grouping if the model is not installed."""
    from vesper.cli.capabilities import embedder_factory

    try:
        return embedder_factory().embed
    except SystemExit:
        print("note: embedding model missing; grouping identical requests only", file=sys.stderr)
        return _exact_text_embedding


def _exact_text_embedding(texts: Any) -> list[list[float]]:
    """One orthogonal direction per distinct text: identical requests group, others do not."""
    normalised = [" ".join(t.lower().split()) for t in texts]
    distinct = {text: position for position, text in enumerate(dict.fromkeys(normalised))}
    return [
        [1.0 if column == distinct[text] else 0.0 for column in range(len(distinct))]
        for text in normalised
    ]


# ------------------------------------------------------------------ rendering
def render(report: Report, *, show_all: bool = False, markdown: bool = False) -> str:
    from vesper.memory import gaps

    span = f"the last {report.days} days" if report.days else "all live history"
    total = sum(w.count for w in report.wishes)
    lines: list[str] = []
    heading = "# " if markdown else ""
    lines.append(
        f"{heading}Wish list ({span}: {total} request(s) in {len(report.wishes)} group(s))"
    )
    if not report.wishes:
        lines.append("\nNothing yet. Anything you ask vesper that it cannot do is noted here.")
    for kind in (gaps.DO, gaps.ASK, gaps.BLOCKED):
        group = [w for w in report.wishes if w.kind == kind]
        if not group:
            continue
        lines.append(f"\n{'## ' if markdown else ''}{gaps.KIND_TITLES[kind]}")
        for number, wish in enumerate(group, start=1):
            lines.extend(_wish_lines(number, wish, show_all))
    if report.struggles:
        lines.append(f"\n{'## ' if markdown else ''}Existing capabilities that stumbled")
        for item in report.struggles:
            lines.append(_struggle_line(item))
    return "\n".join(lines)


def _wish_lines(number: int, wish: Any, show_all: bool) -> list[str]:
    from vesper.memory import gaps

    when = datetime.fromtimestamp(wish.latest.ts).strftime("%Y-%m-%d")
    via = ", ".join(wish.entry_points)
    times = f"x{wish.count}" if wish.count > 1 else "  "
    if wish.kind == gaps.BLOCKED:
        name = wish.closest[0] or "a capability"
        lines = [f"  {number}. {times} {name} could not run  (last {when}, via {via})"]
        reason = wish.latest.reason
        if reason:
            lines.append(f"        why: {gaps.preview(reason, 110)}")
        return lines
    lines = [
        f"  {number}. {times} {gaps.preview(wish.latest.text)!r}  (last {when}, via {via})",
    ]
    name, score = wish.closest
    if name:
        note = "  <- a near miss: improve it before building anything new" if wish.near_miss else ""
        lines.append(f"        closest today: {name} ({score:.2f}){note}")
    lines.append(f"        would be: {wish.suggested}")
    phrasings = sorted({r.text for r in wish.requests} - {wish.latest.text})
    shown = phrasings if show_all else phrasings[: SHOWN_BY_DEFAULT - 1]
    for phrasing in shown:
        lines.append(f"        also said: {gaps.preview(phrasing, 90)!r}")
    if len(phrasings) > len(shown):
        lines.append(f"        ... and {len(phrasings) - len(shown)} more phrasing(s) (--all)")
    return lines


def _struggle_line(item: Any) -> str:
    parts = [f"executed {item.executed}"]
    if item.failed:
        parts.append(f"failed {item.failed}")
    if item.needs_input:
        parts.append(f"needed more from you {item.needs_input}")
    if item.undone:
        parts.append(f"undone {item.undone}")
    for other, count in item.confused_with:
        parts.append(f"confused with {other} x{count}")
    return f"  {item.capability:22} " + ", ".join(parts)


def _export_path(given: str) -> Path:
    if given:
        return Path(given).expanduser()
    from vesper.core.paths import data_dir

    return data_dir() / "reports" / f"wishlist-{datetime.now().strftime('%Y-%m-%d')}.md"
