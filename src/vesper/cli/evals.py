"""``vesper evals`` — the owner's own evaluations of the LLM apps they build (2026-10-17,
feature 5 of the engineer features; documents/engineer-features.md section 5).

    vesper evals                             the eval sets run so far, each one's last run
    vesper evals check FILE                  read an eval set; say what a run would send where
    vesper evals run FILE [--model ID]...    run it on the file's model, or on each one named;
                       [--record] [--no-judge]  --record adds one line beside the file
    vesper evals show [RUN] [--outputs]      a run's cases (the last run when no number)

A run asks each model once per case (free tiers paced), scores each answer by the file's rules
and, when the file asks, a judge; keeps every answer in vesper's own store; and exits 3 when a
case that passed in the run before (the same eval set on the same model) fails now. In words,
"how did my last eval run go" reads the results (``evals.results``); running is typed here.
"""

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_FAILED = 1
EXIT_WORSE = 3


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "evals", help="evaluate your own LLM apps: a YAML of cases, run on a model, scored",
        description="Run an eval set (a YAML file of cases for an LLM app) on a model vesper "
        "knows or on an endpoint on this machine, score it by rules and an optional judge, and "
        "say what got worse.",
    )  # fmt: skip
    sub = parser.add_subparsers(dest="evals_command", metavar="<action>")
    check = sub.add_parser("check", help="read an eval set and say what a run would send where")
    check.add_argument("file")
    check.set_defaults(handler=_check)
    run = sub.add_parser("run", help="run an eval set")
    run.add_argument("file")
    run.add_argument("--model", action="append", default=[], metavar="ID",
                     help="a model to run on (repeatable): gemini, groq, local, ..., or "
                     "endpoint; else the file's")  # fmt: skip
    run.add_argument("--record", action="store_true",
                     help="add one content-free line to <name>.results.jsonl beside the "
                     "file")  # fmt: skip
    run.add_argument("--no-judge", action="store_true", help="score by the rules only")
    run.set_defaults(handler=_run)
    show = sub.add_parser("show", help="a run's cases")
    show.add_argument("run", nargs="?", type=int, help="the run's number; else the last")
    show.add_argument("--outputs", action="store_true", help="print each answer too")
    show.set_defaults(handler=_show)
    parser.set_defaults(handler=_list)


def _path(raw: str) -> Path:
    return Path(raw).expanduser().resolve()


def _problems(error: Exception) -> int:
    problems = getattr(error, "problems", None) or [str(error)]
    print("The eval set cannot be used as written:")
    for problem in problems:
        print(f"  - {problem}")
    return EXIT_FAILED


# ------------------------------------------------------------------ check
def _check(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.eval import apps

    try:
        evalset = apps.load(_path(args.file))
        targets = apps.targets(evalset) if evalset.model else []
    except apps.EvalFileError as error:
        return _problems(error)
    count = len(evalset.cases)
    judged = f", {evalset.judged} judged by {evalset.judge_model}" if evalset.judged else ""
    print(f"{evalset.name}: {count} case{'s' if count != 1 else ''}{judged}.")
    if not targets:
        print("No model in the file: name one when running (--model groq).")
    for target in targets:
        if target.provider is not None and target.provider.tier.value != "local":
            print(f"  on {target.label}: the system prompt and each NORMAL case go to "
                  f"{target.host} (a free tier: what is sent may be used to improve "
                  "it)")  # fmt: skip
        else:
            print(f"  on {target.label}: nothing leaves this machine")
    if evalset.judged and evalset.judge_model:
        print(f"  the judge ({evalset.judge_model}) reads the criteria, each judged case's "
              "input and its answer")  # fmt: skip
    print(f"Results kept in vesper; --record adds a line to {apps.results_path(evalset).name}.")
    return 0


# ------------------------------------------------------------------ run
def _print_case(result: Any) -> None:
    if result.not_sent:
        print(f"  NOT SENT {result.case}: {result.not_sent}")
    elif result.error:
        print(f"  ERROR    {result.case}: {result.error}")
    elif result.passed:
        judged = " (judge: pass)" if result.judge == "pass" else ""
        print(f"  pass     {result.case}  {_duration(result.latency_ms)}{judged}")
    else:
        why = "; ".join(f.reason for f in result.failures[:3])
        print(f"  FAIL     {result.case}: {why}")
    sys.stdout.flush()


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.cli import secrets as secrets_cli
    from vesper.cli.ask import http_client_factory
    from vesper.eval import apps
    from vesper.memory.sqlite import StoreLockedError
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.secrets import VaultError
    from vesper.safety.sensitivity import EgressGate

    try:
        evalset = apps.load(_path(args.file))
        targets = apps.targets(evalset, args.model)
    except apps.EvalFileError as error:
        return _problems(error)
    try:
        vault = secrets_cli.vault_factory()
        gate = EgressGate(vault.redactor())
    except VaultError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    try:
        with (
            TraceWriter(redactor=gate.redactor) as writer,
            TraceStore(writer.db_path) as store,
            http_client_factory() as client,
        ):
            return run_evals(evalset, targets, vault=vault, gate=gate, client=client,
                             writer=writer, store=store, judge=not args.no_judge,
                             record=args.record)  # fmt: skip
    except StoreLockedError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED


def run_evals(evalset: Any, targets: list[Any], *, vault: Any, gate: Any, client: Any,
              writer: Any, store: Any, judge: bool = True, record: bool = False,
              runner_factory: Any = None, journal_factory: Any = None) -> int:  # fmt: skip
    """Every target in turn: the cases, the store, the comparison, the trace, the record."""
    from vesper.core.cascade import TraceBreaker
    from vesper.core.enums import (
        Outcome,
        ResolutionPath,
        RetentionClass,
        Route,
        Sensitivity,
        SideEffectLevel,
    )
    from vesper.core.governor import Governor
    from vesper.core.orchestrator import model_call_records
    from vesper.eval import apps
    from vesper.memory import appevals
    from vesper.memory.traces import TraceRecord
    from vesper.safety.sensitivity import exceeds

    started = time.perf_counter()
    level = Sensitivity.NORMAL  # the row is kept as long as its most private case allows
    for case in evalset.cases:
        found = gate.classify(f"{case.system or evalset.system}\n{case.input}").level
        level = found if exceeds(found, level) else level
    parent = TraceRecord(
        entry_point="cli", raw_text=f"vesper evals run {evalset.path.name}",
        resolution_path=ResolutionPath.NONE, propensity=1.0, executed="evals.run",
        route=Route.MODEL, side_effect_level=SideEffectLevel.NETWORK, sensitivity=level,
        retention_class=RetentionClass(level.value),
        decision_detail={"route_reason": "the owner's command: run an eval set"},
    )  # fmt: skip
    rows: list[Any] = []

    def on_call(executed: str, call: Any, duration_ms: float, params: dict[str, Any]) -> None:
        rows.extend(model_call_records(parent, executed=executed, call=call,
                                       duration_ms=duration_ms, params=params))  # fmt: skip

    def on_endpoint(host: str, duration_ms: float, error: str, params: dict[str, Any]) -> None:
        rows.append(TraceRecord(
            entry_point=parent.entry_point, parent_id=parent.id, session_id=parent.session_id,
            sensitivity=parent.sensitivity, retention_class=parent.retention_class,
            route=Route.MODEL, executed=f"endpoint/{host}", params_json=params,
            latency_ms_total=round(duration_ms), error=error or None,
        ))  # fmt: skip

    runner = (runner_factory or apps.Runner)(
        vault=vault, gate=gate, client=client, governor=Governor(store.spend_since),
        breaker=TraceBreaker(store.recent_provider_attempts), on_call=on_call,
        on_endpoint=on_endpoint,
    )  # fmt: skip
    commit, dirty = apps.project_commit(evalset.path.parent)
    run_ids, said, worse_any, answered = [], [], False, 0
    for target in targets:
        print(f"{evalset.name} on {target.label}: {len(evalset.cases)} case"
              f"{'s' if len(evalset.cases) != 1 else ''}")  # fmt: skip
        began = time.time()
        results = runner.run(evalset, target, judge=judge, on_case=_print_case)
        summary = apps.summarise(results)
        answered += summary.cases - summary.errors - summary.not_sent
        with appevals.EvalStore(key=appevals.store_key()) as kept:
            run_id = kept.add(name=evalset.name, path=str(evalset.path), sha256=evalset.sha256,
                              target=target.id, model=_model(target), started_at=began,
                              summary=summary, commit=commit, trace_id=parent.id,
                              results=[r.as_row() for r in results])  # fmt: skip
            before = kept.previous(kept.get(run_id))
            earlier = kept.passed_by_case(before.id) if before is not None else {}
        worse, better = apps.compare(earlier, results)
        worse_any = worse_any or bool(worse)
        run_ids.append(run_id)
        line = _summary_line(summary, worse, better, before is not None)
        said.append(f"{target.id}: {line}")
        print(f"  {line}  [run {run_id}]")
        if record:
            print(
                f"  {_record(evalset, target, summary, commit, dirty, parent.id, journal_factory)}"
            )
    parent.outcome = Outcome.EXECUTED if answered else Outcome.FAILED
    parent.outcome_reason = None if answered else "no case was answered"
    parent.latency_ms_total = round((time.perf_counter() - started) * 1000)
    parent.output_text = json.dumps({"eval": evalset.name, "eval_run_ids": run_ids,
                                     "said": said, "worse": worse_any})  # fmt: skip
    writer.submit(parent)
    for row in rows:
        writer.submit(row)
    if not answered:
        return EXIT_FAILED
    return EXIT_WORSE if worse_any else 0


def _duration(ms: float | None) -> str:
    if ms is None:
        return "?"
    return f"{ms:.0f} ms" if ms < 1000 else f"{ms / 1000:.1f} s"


def _model(target: Any) -> str:
    return target.provider.model if target.provider is not None else target.endpoint_model


def _summary_line(summary: Any, worse: list[str], better: list[str], compared: bool) -> str:
    scored = summary.cases - summary.not_sent - summary.errors
    parts = [f"{summary.passed} of {scored} passed"]
    if summary.judged:
        parts.append(f"the judge passed {summary.judged_passed} of {summary.judged}")
    if summary.not_sent:
        parts.append(f"{summary.not_sent} not sent")
    if summary.errors:
        parts.append(f"{summary.errors} not answered")
    if summary.p50_ms is not None:
        parts.append(f"p50 {_duration(summary.p50_ms)}, p95 {_duration(summary.p95_ms)}")
    line = "; ".join(parts) + "."
    if worse:
        line = (f"WORSE than the run before: {', '.join(worse[:10])} now fail"
                f"{'s' if len(worse) == 1 else ''}. ") + line  # fmt: skip
    elif compared:
        line += " Nothing that passed before fails now."
    if better:
        line += f" Fixed since: {', '.join(better[:10])}."
    return line


def _record(evalset: Any, target: Any, summary: Any, commit: str | None, dirty: bool | None,
            trace_id: str, journal_factory: Any) -> str:  # fmt: skip
    """One content-free line beside the file, through the undo journal (vesper undo takes it
    back; the file is never overwritten without its backup)."""
    from vesper.eval import apps
    from vesper.safety.undo import UndoError, UndoJournal

    path = apps.results_path(evalset)
    line = (json.dumps(apps.result_line(evalset, target, summary, commit=commit, dirty=dirty),
                       sort_keys=True) + "\n").encode("utf-8")  # fmt: skip
    try:
        with (journal_factory or UndoJournal)() as journal:
            if path.exists():
                old = path.read_bytes()
                gap = b"" if not old or old.endswith(b"\n") else b"\n"
                journal.overwrite(trace_id, path, lambda handle: handle.write(old + gap + line))
            else:
                journal.create_file(trace_id, path, lambda handle: handle.write(line))
    except (UndoError, OSError) as error:
        return f"Not recorded: {error}"
    return f"Recorded in {path.name} (vesper undo takes it back)."


# ------------------------------------------------------------------ list and show
def _list(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.memory import appevals

    store = appevals.open_if_any(key=appevals.store_key())
    if store is None:
        print("No eval run yet. Write an eval set (documents/engineer-features.md section 5) and "
              "run it: vesper evals run <file> --model groq")  # fmt: skip
        return 0
    with store:
        names = store.names()
        for name in names:
            run = store.latest(name=name)
            if run is None:
                continue
            scored = run.cases - run.not_sent - run.errors
            print(f"  {run.name:24} on {run.target:16} {run.passed}/{scored} passed  "
                  f"{_when(run.started_at)}  [run {run.id}]")  # fmt: skip
    return 0


def _show(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.memory import appevals

    store = appevals.open_if_any(key=appevals.store_key())
    if store is None:
        print("No eval run yet.")
        return 0
    with store:
        run = store.get(args.run) if args.run else store.latest()
        if run is None:
            print(f"Not done: there is no run {args.run}")
            return EXIT_FAILED
        results = store.results(run.id)
    print(f"Run {run.id}: {run.name} on {run.target} ({run.model}), {_when(run.started_at)}"
          f"{f', at {run.commit}' if run.commit else ''}")  # fmt: skip
    for result in results:
        if result.not_sent:
            print(f"  NOT SENT {result.case}: {result.not_sent}")
        elif result.error:
            print(f"  ERROR    {result.case}: {result.error}")
        else:
            verdict = "pass    " if result.passed else "FAIL    "
            why = "; ".join(reason for _, reason in result.failures)
            print(f"  {verdict} {result.case}{': ' + why if why else ''}")
        if args.outputs and result.output:
            for line in result.output.splitlines()[:40]:
                print(f"      {line}")
    return 0


def _when(at: float) -> str:
    from datetime import datetime

    return f"{datetime.fromtimestamp(at):%d %b %Y %H:%M}"
