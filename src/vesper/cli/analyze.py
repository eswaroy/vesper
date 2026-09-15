"""``vesper analyze tasks`` — which tasks recur in your history, and what could tools handle?

The terminal output is content-free: sizes, conversations, tools, file types and
matches. Keywords and example questions go only into a private local report.
"""

import argparse
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any


def _default_embedder() -> Any:
    from vesper.triage import embed

    if not embed.is_installed():
        print("error: embedding model missing; run `vesper import claude` first", file=sys.stderr)
        raise SystemExit(1)
    return embed.BgeSmallEmbedder()


# Tests replace this; nothing else should.
embedder_factory: Callable[[], Any] = _default_embedder


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "analyze", help="analyse your traces locally (e.g. which tasks recur)"
    )
    kinds = parser.add_subparsers(dest="analysis", metavar="<analysis>", required=True)
    tasks = kinds.add_parser(
        "tasks",
        help="cluster your questions into recurring tasks and estimate tool coverage",
        description="Clusters your questions on this machine. The terminal shows counts only; "
        "keywords and example questions are written to a private report in data/reports/.",
    )
    tasks.add_argument("--min-cluster-size", type=int, default=None, help="HDBSCAN setting")
    tasks.add_argument("--min-samples", type=int, default=None, help="HDBSCAN setting")
    tasks.add_argument(
        "--show-keywords",
        action="store_true",
        help="also print cluster keywords in the terminal (they reveal topics)",
    )
    tasks.add_argument("--report", type=Path, help="report path (default: data/reports/...)")
    tasks.set_defaults(handler=cmd_tasks)


def cmd_tasks(args: argparse.Namespace) -> int:
    from vesper.core import paths
    from vesper.memory.bootstrap import analysis as task_analysis
    from vesper.memory.traces import TraceStore, default_db_path

    if not default_db_path().exists():
        print("error: no trace store yet; run `vesper import claude` first", file=sys.stderr)
        return 1
    with TraceStore() as store:
        if store.pending_embedding_count():
            print(
                "note: some traces are not embedded yet and are left out; "
                "run `vesper import claude` again to embed them",
                file=sys.stderr,
            )
        result = task_analysis.analyze(
            store,
            embedder_factory(),
            min_cluster_size=args.min_cluster_size or task_analysis.DEFAULT_MIN_CLUSTER_SIZE,
            min_samples=args.min_samples or task_analysis.DEFAULT_MIN_SAMPLES,
        )
    if result.questions == 0:
        print("No embedded questions to analyse yet.")
        return 0

    report = args.report or (
        paths.data_dir() / "reports" / f"task-analysis-{datetime.now():%Y-%m-%d}.md"
    )
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(task_analysis.render_report(result), encoding="utf-8")
    report.with_suffix(".json").write_text(task_analysis.assignments_json(result), encoding="utf-8")

    for line in task_analysis.summary_lines(result, show_keywords=args.show_keywords):
        print(line)
    print()
    print(f"Private report (keywords and example questions, local only): {report}")
    return 0
