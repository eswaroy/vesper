"""``vesper "convert report.pdf to word"`` — the bare request, and Phase 1's exit.

No subcommand, because this is the thing itself: a person types what they want and
vesper decides what to do about it. Everything on this path is local and deterministic
— triggers, a bi-encoder, rules for the parameters — so it makes **no model calls** and
answers in well under a second before the tool itself starts work.

What it will not do matters as much:

- It never guesses a missing parameter. A path that is not on disk, or a request that
  names two target formats, comes back as a question.
- It never picks between two capabilities that scored too closely. It shows both.
- It writes into ``data/runs/<run id>/`` and tells you where. ``--out`` copies the
  result into a folder you chose: the folder must already exist (a missing one is a
  question, asked before anything runs), nothing there is ever overwritten, and every
  copy goes through the undo journal, so ``vesper undo`` takes it back.
"""

import argparse
import sys
import textwrap
from pathlib import Path
from typing import Any

from vesper.cli.console import tolerant_stdout
from vesper.core.enums import ResolutionPath

EXIT_FAILED = 1
EXIT_NEEDS_INPUT = 2
EXIT_NOTHING_MATCHED = 4
MAX_TRIES = 3
CONFIRM_LIST_LIMIT = 30  # changes shown before asking
# Said whenever a request could not be acted on, so the person knows it was not lost: it is
# already in the trace store, and `vesper gaps` groups it with the others like it.
WISH_NOTE = "Noted on your wish list: `vesper gaps` shows what you have asked for that I cannot do."


class AskThePerson:
    """Phase 1's disambiguator: when two capabilities are too close, the owner picks.

    The resolver is built to hand close calls to a disambiguator — a cross-encoder or
    a hosted model in later phases. Here it is the person, which is measurably better
    than either: step 4 found the right capability inside the top three 90% of the
    time, and asking costs no model call.

    With no terminal to ask in — a pipe, a script, a hook — it declines, and the
    request comes back as a question instead of a guess.
    """

    path = ResolutionPath.CLARIFY

    def __init__(self, input_stream: Any = None, output: Any = None) -> None:
        self.input = input_stream or sys.stdin
        self.output = output or sys.stdout

    @property
    def interactive(self) -> bool:
        try:
            return bool(self.input.isatty())
        except (AttributeError, ValueError):
            return False

    def choose(self, text: str, candidates: Any) -> Any:
        if not self.interactive:
            return None
        shortlist = list(candidates[:3])
        print("That could mean more than one thing:", file=self.output)
        for position, match in enumerate(shortlist, start=1):
            print(
                f"  {position}. {match.spec.id:28} {match.score:.2f}  "
                f"{match.spec.intent.description}",
                file=self.output,
            )
        for _ in range(MAX_TRIES):
            print(f"Which one? [1-{len(shortlist)}, or Enter to stop] ", end="", file=self.output)
            self.output.flush()
            answer = (self.input.readline() or "").strip()
            if not answer:
                return None
            if answer.isdigit() and 1 <= int(answer) <= len(shortlist):
                return shortlist[int(answer) - 1]
            print(f"  not one of 1-{len(shortlist)}", file=self.output)
        return None


class AskToConfirm:
    """The confirmation gate's question, asked at the terminal.

    Shows what the person is saying yes to — the reasons, the exact files read, where
    writes go, whether and how it can be undone, the cost — then asks. With no terminal
    (a pipe, a script, a hook) it returns None and nothing runs.
    """

    def __init__(self, input_stream: Any = None, output: Any = None) -> None:
        self.input = input_stream or sys.stdin
        self.output = output or sys.stdout

    def __call__(self, gate: Any) -> bool | None:
        try:
            interactive = bool(self.input.isatty())
        except (AttributeError, ValueError):
            interactive = False
        if not interactive:
            return None
        print_gate(gate, file=self.output, limit=CONFIRM_LIST_LIMIT)
        print("\nGo ahead? [y/N] ", end="", file=self.output)
        self.output.flush()
        return (self.input.readline() or "").strip().lower() in {"y", "yes"}


# What each confirmed step state reads as, at the terminal and on the page alike (W04 item 7).
_PROGRESS_SAID = {
    "running": "running",
    "done": "done, its checks passed",
    "reused": "done in an earlier run, kept",
    "waiting": "waiting for your answer",
    "failed": "did not succeed",
    "stopped": "stopped before it started",
}


def describe_progress(event: Any) -> str:
    """One step's state as the person reads it: "[2/3] text.diff_and_merge: running"."""
    said = _PROGRESS_SAID.get(event.state, event.state)
    return f"[{event.number}/{event.of}] {event.capability}: {said}"


def print_progress(event: Any) -> None:
    """The terminal's listener: each confirmed step state on its own line, as it happens."""
    print(f"  {describe_progress(event)}", flush=True)


def print_gate(gate: Any, file: Any = None, limit: int | None = None) -> None:
    """The plan the gate asks about, in the person's words.

    ``limit`` caps a long list of changes and says how many more there are; a dry run
    passes none and shows every one.
    """
    out = file or sys.stdout
    from vesper.safety.confirm import headline  # here: the parser stays light (startup test)

    print(headline(gate), file=out)
    for reason in gate.reasons:
        print(f"  - {reason}", file=out)
    # When everything happens inside one folder the person named, say the folder once and
    # write each change relative to it: exactly the same files, and readable.
    base = _common_folder(gate)
    if base is not None:
        print(f"  {'in':7} {base}", file=out)
    for label, items in (
        ("reads", gate.reads),
        ("opens", gate.opens),
        ("acts", getattr(gate, "acts", ())),
        ("writes", gate.writes),
        ("sends", gate.sends),
    ):
        if base is not None and label == "reads":
            continue  # the folder itself, already shown
        shown = items if limit is None else items[:limit]
        for item in shown:
            print(f"  {label:7} {_relative_to(item, base)}", file=out)
        if len(items) > len(shown):
            print(
                f"  {'':7} ... and {len(items) - len(shown)} more (--dry-run lists every one)",
                file=out,
            )
    for line in getattr(gate, "runs", ()) or ():
        print(f"  {'runs':7} {line}", file=out)
    code = getattr(gate, "code", "") or ""
    if code:  # the code in full: never cut by ``limit``, it is what runs
        print(f"  {'code':7} |", file=out)
        for line in code.splitlines():
            print(f"  {'':7} | {line}", file=out)
    print(f"  {'undo':7} {gate.undo}", file=out)
    print(f"  {'cost':7} {gate.cost}", file=out)


def _common_folder(gate: Any) -> str | None:
    """The single folder read, when it is a folder and every write sits inside it."""
    if len(gate.reads) != 1 or not Path(gate.reads[0]).is_dir() or not gate.writes:
        return None
    base = str(Path(gate.reads[0]))
    prefix = base.rstrip("\\/") + ("\\" if "\\" in base else "/")
    return base if all(prefix in item for item in gate.writes) else None


def _changes_folder(changes: list[Any]) -> str | None:
    """The folder every change happens under, when there is one: say it once."""
    import os

    paths = [str(p) for c in changes for p in (c.target, c.source) if p is not None]
    if len(changes) < 2 or not paths:
        return None
    try:
        common = Path(os.path.commonpath(paths))
    except ValueError:  # different drives
        return None
    if common == Path(common.anchor) or common in {c.target for c in changes}:
        return None
    return str(common)


def _folder_of(paths: list[Path]) -> str | None:
    """The folder all ``paths`` sit under, when there is a useful one."""
    import os

    if len(paths) < 2:
        return str(paths[0].parent) if paths else None
    try:
        common = Path(os.path.commonpath([str(p) for p in paths]))
    except ValueError:  # different drives
        return None
    return None if common == Path(common.anchor) else str(common)


def _relative_to(item: str, base: str | None) -> str:
    if base is None:
        return item
    prefix = base.rstrip("\\/") + ("\\" if "\\" in base else "/")
    return item.replace(prefix, "")


def register(subparsers: Any) -> None:
    """``vesper run <request>``, the explicit form of the bare request."""
    parser = subparsers.add_parser(
        "run",
        help='do something: vesper run "convert report.pdf to word"',
        description="Resolve a request to a capability, fill its parameters from the "
        "request, run it and verify the result. Makes no model calls.",
    )
    _add_arguments(parser)


def _add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("text", nargs="*", help="what you want done")
    parser.add_argument(
        "--out",
        type=Path,
        metavar="DIR",
        help="also copy the result into this existing folder (never overwrites; undoable)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="show what would run: parameters, files read and written, undo, cost; then stop",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="answer yes to the confirmation, where one may be pre-approved "
        "(never for irreversible work, which always asks at a terminal)",
    )
    parser.add_argument(
        "--fresh",
        action="store_true",
        help="ask a model again rather than reuse an earlier answer from the cache",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="work as if there were no network: nothing networked is offered, and a question "
        "goes to the local model only (vesper also notices on its own when Windows is offline)",
    )
    parser.set_defaults(handler=cmd_request)


def build_request_parser() -> argparse.ArgumentParser:
    """The parser for the bare form, where there is no subcommand to name."""
    parser = argparse.ArgumentParser(prog="vesper", description="Do something.")
    _add_arguments(parser)
    return parser


def cmd_request(args: argparse.Namespace) -> int:
    tolerant_stdout()
    text = " ".join(args.text).strip()
    if not text:
        print('error: nothing to do. Usage: vesper "convert report.pdf to word"', file=sys.stderr)
        return EXIT_NEEDS_INPUT

    from vesper.cli.session import SessionError, open_session

    # The person typed --out, so resolving it against the working folder is reading what
    # they said, not guessing. Whether it exists is run_request's question to ask.
    deliver_to = (Path.cwd() / args.out.expanduser()).resolve() if args.out else None
    try:
        with open_session("cli") as session:
            say_recovered(session, sys.stderr)
            outcome = run_in_session(
                session,
                text,
                dry_run=args.dry_run,
                deliver_to=deliver_to,
                pre_approved=args.yes,
                fresh=args.fresh,
                offline=True if getattr(args, "offline", False) else None,
            )
            if outcome.status == "queued":
                # Long work, queued once confirmed: this command waits for it in the
                # foreground (the prompt would run it in the background instead).
                from vesper.cli.jobs import run_in_foreground

                print(
                    f"{outcome.resolution.capability.id} takes a while: running it as job "
                    f"{outcome.job.id[:8]} (Ctrl+C stops it).",
                    file=sys.stderr,
                    flush=True,
                )
                return _report_job(run_in_foreground(session, outcome.job))
    except SessionError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    return _report(outcome, args)


def say_recovered(session: Any, file: Any = None) -> None:
    """W03: what the session found a stopped vesper had left mid-way, said once as it opens."""
    for found in getattr(session, "recovered", ()) or ():
        print(found.noted, file=file or sys.stdout)


def _report_job(job: Any) -> int:
    """A job's end, as a one-shot command reports it. Its trace row is written already."""
    from vesper.jobs.queue import State

    result = (job.result or {}).get("result") or {}
    trace = job.trace_id[:8]
    if job.state is State.DONE:
        print(f"Done: {job.capability}")
        for change in result.get("applied") or []:  # an ACTION's changes, as the gate said them
            source, target = change.get("source"), change.get("target")
            print(f"  placed {target}" if source else f"  {change.get('operation')} {target}")
        for name, value in result.items():
            if name in {"applied", "journal", "planned"} or (name == "skipped" and not value):
                continue
            print(f"  {name}: {_short(value)}")
        if result.get("applied"):
            print("  vesper undo takes it back.")
        print(f"-- job {job.id[:8]} | verified | trace {trace}", file=sys.stderr)
        return 0
    if job.state is State.CANCELLED:
        print(f"Stopped: {job.capability} was cancelled. Nothing was kept from it.")
        print(f"[trace {trace}]", file=sys.stderr)
        return EXIT_NEEDS_INPUT
    print(f"{job.capability} did not work: {job.error or job.state}")
    print(f"[trace {trace}]", file=sys.stderr)
    return EXIT_FAILED


# A model reads a request the rules could not place (core/interpreter.py, 2026-10-03).
# The tests turn it off (tests/conftest.py) unless they opt in, as with exploration and shadows.
UNDERSTAND = True
# Questions of fact answered from the trusted sources, with citations (core/factual.py,
# 2026-10-24); the owner's switch is `vesper sources grounding on|off`. Tests turn it off.
REFERENCES = True


def run_in_session(
    session: Any,
    text: str,
    *,
    dry_run: bool = False,
    deliver_to: Path | None = None,
    pre_approved: bool = False,
    confirm: Any = None,
    disambiguator: Any = None,
    answerer: Any = None,
    fresh: bool = False,
    entry_point: str | None = None,
    offline: bool | None = None,
    model: str | None = None,
    heard: dict[str, Any] | None = None,
    pasted: tuple[str, ...] = (),
    progress: Any = None,
    should_stop: Any = None,
    cwd: Path | None = None,
) -> Any:
    """Hand one request to the request path with a loaded session's parts.

    ``cwd``: where a file named without a folder is looked for; the page gives the folder its
    attached files were kept in (memory/uploads.py), every other caller the process's own.

    ``entry_point`` overrides the session's own: the tray serves the hotkey window and voice
    from one session. ``model`` is the web page's pick of the model that answers (an ``id`` from
    ``core/model_registry.selectable``; ``ui`` and ``ui_voice`` only; None is the ladder).
    ``heard`` is how a spoken request's words were cut from the sound (``voice.Endpoint``,
    numbers only), recorded in its trace. ``pasted`` is what the page or the tray's window saw
    pasted into ``text`` (W02, ``core/provenance.py``). ``progress`` hears a composite's steps as
    they happen (the terminal prints them, ``print_progress``; the page shows them as events);
    ``should_stop`` is the front door's stop between them.

    The one-shot command and the interactive shell both come through here, so a request
    means the same thing whichever way it arrived. A question no tool answers goes to a
    model (the router decides, Phase 3); its answer streams to the terminal as it arrives.
    """
    from vesper.cli.ask import _print_piece
    from vesper.cli.session import model_answerer
    from vesper.core.orchestrator import run_request
    from vesper.memory.cache import AnswerCache

    if answerer is None:
        answerer = model_answerer(session, _print_piece)

    return run_request(
        text,
        registry=session.registry,
        embedder=session.embedder,
        executor=session.executor,
        writer=session.writer,
        store=session.store,
        gate=session.gate,
        cwd=cwd or Path.cwd(),
        dry_run=dry_run,
        disambiguator=disambiguator or AskThePerson(),
        deliver_to=deliver_to,
        journal=session.journal,
        confirm=confirm or AskToConfirm(),
        pre_approved=pre_approved,
        entry_point=entry_point or session.entry_point,
        answerer=answerer,
        cache=_session_cache(session, AnswerCache),
        fresh=fresh,
        triage=getattr(session, "triage", None),
        jobs=getattr(session, "jobs", None),
        understand=UNDERSTAND,
        corpus=getattr(session, "corpus", None),
        library=getattr(session, "library", None),
        offline=offline,
        facts=getattr(session, "facts", None),
        memory_error=getattr(session, "memory_error", None),
        conversations=getattr(session, "conversations", None),
        model=model,
        heard=heard,
        trusted_sources=_references() if REFERENCES else None,
        pasted=pasted,
        progress=progress if progress is not None else print_progress,
        should_stop=should_stop,
        strong=_strong(),
    )


def _strong() -> Any:
    """The stronger model the owner chose for "think hard" (top-tier B6), read each time so
    `vesper models strong off` takes effect at the next request; None when none is chosen."""
    from vesper.core.strongmodel import chosen

    try:
        return chosen()
    except Exception:  # noqa: BLE001 - a settings problem never stops a request
        return None


def _references() -> Any:
    """The trusted sources for this request (the owner's switches, read each time: ~0.2 ms)."""
    from vesper.core.factual import for_session

    try:
        return for_session()
    except Exception:  # noqa: BLE001 - a settings problem never stops a request
        return None


def _session_cache(session: Any, factory: Any) -> Any:
    """The session's one answer cache, so the shell builds its semantic index only once."""
    if getattr(session, "cache", None) is None:
        session.cache = factory(session.store)
    return session.cache


# ------------------------------------------------------------------ what the person sees
def _report(outcome: Any, args: argparse.Namespace) -> int:
    short = outcome.trace_id[:8]

    def note(line: str) -> None:
        """stdout must finish before stderr writes, or the two interleave."""
        sys.stdout.flush()
        print(line, file=sys.stderr)

    resolution = outcome.resolution

    reply = getattr(outcome, "reply", None)
    if reply and outcome.status in ("answered", "no_capability"):
        # Usually a model read the request and answered in a sentence (core/interpreter.py);
        # "what can you do" is answered by a rule instead, and the trace says so honestly.
        route = getattr(outcome, "route", None)
        by = "read by a rule" if route and "a rule" in route.reason else "read by a model"
        print(reply)
        note(f"[trace {short} | {by}]")
        return 0 if outcome.status == "answered" else EXIT_NOTHING_MATCHED

    if _routed_to_a_model(outcome):
        return _report_model(outcome, note, short)

    if outcome.status == "no_capability":
        print(f"Nothing here does that.\n  {resolution.reason}")
        _print_near_misses(resolution)
        note(f"[trace {short}]")
        note(WISH_NOTE)
        return EXIT_NOTHING_MATCHED

    if outcome.status == "unavailable":
        print(f"That capability cannot run right now.\n  {resolution.reason}")
        note(f"[trace {short}]")
        note(WISH_NOTE)
        return EXIT_NOTHING_MATCHED

    if outcome.status == "ambiguous":
        print("That could mean more than one thing, so I have not picked:")
        for position, match in enumerate(resolution.candidates[:3], start=1):
            print(f"  {position}. {match.spec.id:28} {match.score:.2f}  {_purpose(match.spec)}")
        print("\nSay which one, or phrase the request the way that capability describes it.")
        note(f"[trace {short}]")
        return EXIT_NEEDS_INPUT

    spec = resolution.capability
    if outcome.status == "queued":  # at the prompt: the pool runs it in the background
        print(
            f"{spec.id} takes a while: queued as job {outcome.job.id[:8]}. It runs in the "
            "background; I will say when it is done (vesper jobs shows its progress)."
        )
        note(f"[trace {short}, written when it ends]")
        return 0
    found = getattr(outcome, "recovered", None)
    if found is not None:  # W03: an earlier run of it was interrupted; read back before this one
        print(found.said)
        note(f"[trace {short} | the interrupted request {found.earlier[:8]}]")
        return 0 if outcome.status == "recovered" else EXIT_NEEDS_INPUT
    if spec is None and outcome.question:  # "do it again" with nothing that can be repeated
        print(f"Nothing was run: {outcome.question}.")
        note(f"[trace {short}]")
        return EXIT_NEEDS_INPUT
    if outcome.status == "needs_input" and outcome.question:
        print(f"{spec.id} is ready, but {outcome.question}.")
        print("Nothing was run.")
        note(f"[trace {short}]")
        return EXIT_NEEDS_INPUT
    if outcome.status == "cancelled":  # stopped between its steps, as the person asked (W04)
        print(f"Stopped as you asked: {outcome.reason}")
        note(f"[trace {short}]")
        return EXIT_CANCELLED
    if outcome.status == "blocked":
        print(f"{spec.id} was not run, and nothing left this machine.")
        print(f"  {outcome.reason}")
        if outcome.gate is not None and outcome.gate.sends:
            print("\nIt would have sent:")
            for item in outcome.gate.sends:
                print(f"  {item}")
        note(f"[trace {short}]")
        return EXIT_FAILED
    if outcome.status == "dry_run":
        print(f"Would run {spec.id} ({_purpose(spec)})")
        _print_params(outcome.extraction)
        print()
        print_gate(outcome.gate)
        if outcome.gate.required:
            print("\nIt would ask you before running.")
        note(f"[trace {short}]")
        return 0
    if outcome.status == "declined":
        if outcome.gate.always and not sys.stdin.isatty():
            print(f"{spec.id} needs your yes at a terminal: this cannot be pre-approved.")
        else:
            print("Nothing was run.")
        note(f"[trace {short}]")
        return EXIT_NEEDS_INPUT
    if outcome.status == "needs_input":
        extraction = outcome.extraction
        if args.dry_run:
            print(f"Would run {spec.id} ({_purpose(spec)})")
            _print_params(extraction)
            print("\nStill needed:")
            for problem in extraction.problems:
                print(f"  - {problem}")
            note(f"[trace {short}]")
            return EXIT_NEEDS_INPUT
        print(f"{spec.id} is the right tool, but I need more:")
        for problem in extraction.problems:
            print(f"  - {problem}")
        _print_params(extraction)
        note(f"[trace {short}]")
        return EXIT_NEEDS_INPUT

    if outcome.status == "nothing_to_do":
        print(f"Nothing to change: {spec.id} found nothing to do.")
        note(f"[trace {short}]")
        return 0
    execution = outcome.execution
    if outcome.status == "failed" and execution is None:
        print(f"{spec.id} cannot run: {outcome.reason}")
        note(f"[trace {short}]")
        return EXIT_FAILED
    if outcome.status == "failed" and execution.succeeded:
        print(f"{spec.id} worked, but the result could not be copied where you asked.")
        _print_success(outcome, spec, args)
        note(f"[trace {short}]")
        return EXIT_FAILED
    if outcome.status == "failed":
        print(f"{spec.id} did not work: {execution.reason}")
        note(f"[trace {short}]")
        return EXIT_FAILED

    _print_success(outcome, spec, args)
    goal = getattr(outcome, "goal", None)
    said = ""
    if goal is not None and not goal.accepts_completion:  # W01: ran and checked is not all
        from vesper.core.goals import footer_note

        print(goal.summary())
        said = footer_note(goal.status)
    note(f"-- {spec.id} | {execution.duration_ms:.0f} ms | verified{said} | trace {short}")
    return 0


EXIT_BLOCKED = 3
EXIT_CANCELLED = 130


def _routed_to_a_model(outcome: Any) -> bool:
    from vesper.core.enums import Route

    route = getattr(outcome, "route", None)
    return (
        route is not None
        and route.route is Route.MODEL
        and (outcome.answer is not None or outcome.status in {"dry_run", "answered"})
    )


def _report_model(outcome: Any, note: Any, short: str) -> int:
    """A request the router sent to a model: the answer has already streamed."""
    from vesper.cli.ask import PRIVACY_NOTE, _summary

    answer = outcome.answer
    found = getattr(outcome, "grounded", None)
    if outcome.status == "answered" and found is not None:  # from the owner's files
        where = "on this machine" if found.local else found.call.result.config.executed_id
        note(f"-- from {len(found.sources)} excerpt(s) of your files, answered by {where} | "
             f"trace {short}")  # fmt: skip
        return 0
    if outcome.status == "answered" and answer is None:  # served from the answer cache
        print(flush=True)
        note(
            f"-- an earlier answer, from the cache | trace {short} | "
            "`vesper rate bad` if it no longer holds; --fresh asks a model again"
        )
        return 0
    if outcome.status == "dry_run":
        from vesper.core.model_registry import ladder

        order = " -> ".join(c.executed_id for c in ladder())
        print(f"No tool does this, so a model would answer it ({order}). Nothing was sent.")
        note(f"[trace {short}]")
        return 0
    cascade = answer.cascade
    if outcome.status == "answered" and cascade and cascade.completion:
        if not cascade.completion.text.endswith("\n"):
            print(flush=True)
        note(_summary(cascade, short) + " | no tool does this, so a model answered")
        return 0
    if outcome.status == "blocked":
        note(f"Not sent to any model: {outcome.reason}\n{PRIVACY_NOTE}  [trace {short}]")
        return EXIT_BLOCKED
    if outcome.status == "cancelled":
        note(f"\nCancelled.  [trace {short}]")
        return EXIT_CANCELLED
    error = outcome.reason or (cascade.error if cascade else "no provider answered")
    note(f"\nerror: no model answered. {error}  [trace {short}]")
    return EXIT_FAILED


def _headline(outcome: Any, spec: Any) -> str:
    """The first line: "Done: ..." when the request was achieved, else what was (W01)."""
    from vesper.core.goals import headline
    from vesper.verify.goal import GoalStatus

    goal = getattr(outcome, "goal", None)
    return headline(goal.status if goal is not None else GoalStatus.COMPLETED, _purpose(spec))


def _print_success(outcome: Any, spec: Any, args: argparse.Namespace) -> None:
    execution = outcome.execution
    result = execution.result or {}
    properties = spec.output_schema.get("properties", {})
    print(_headline(outcome, spec))
    for binding in getattr(outcome, "references", ()):
        print(f"  from your session: {binding.describe()}")

    files = _files_in(spec, result)
    for path in files:
        print(f"  {path}")

    shown = {str(path) for path in files}
    for name, value in result.items():
        if name in shown or (isinstance(value, str) and value in shown):
            continue
        display = properties.get(name, {}).get("display")
        if display == "hidden":
            continue
        if display and value:
            _print_displayed(display, value)
        elif not display:
            print(f"  {name}: {_short(value)}")

    if outcome.deliveries:
        print(f"\nCopied into {outcome.deliveries[0].destination.parent}:")
        for delivery in outcome.deliveries:
            renamed = delivery.destination.name != delivery.source.name
            print(
                f"  {delivery.destination.name}"
                f"{'  (renamed: that name was taken)' if renamed else ''}"
            )
        print("  vesper undo takes the copies back.")


def _print_displayed(display: str, value: Any) -> None:
    """Render an output field the way its spec says it reads.

    A diagnosis is prose, facts and commands someone has to act on; printed as a dict
    dump clipped at 70 characters it is useless, which is exactly how it looked first.
    """
    if display == "paragraph":
        print()
        for line in textwrap.wrap(str(value), width=88):
            print(f"  {line}")
        return
    if display == "sources":  # file.ask: the passages cited, word for word, never facts
        print("\n  From the file:")
        for line in value:
            print(f"    {line}")
        return
    if display == "statements":
        print("\n  What is true on this machine:")
        for item in value:
            statement = item.get("statement") if isinstance(item, dict) else str(item)
            if statement:
                print(f"    - {statement}")
        return
    if display == "asks":  # what can be said next; each is a request of its own, asked as usual
        print("\n  You can say next:")
        for words in value:
            print(f"    {words}")
        return
    if display == "commands":
        # Never run, only shown: a capability that diagnoses does not also fix.
        print("\n  What would fix it (nothing here has been run):")
        for command in value:
            print(f"    {command}")
        return
    if display == "changes":
        from vesper.capabilities.actions.filesystem import Change

        changes = [
            Change(
                item["operation"],
                Path(item["target"]),
                Path(item["source"]) if item.get("source") else None,
                size=item.get("bytes"),
                note=item.get("note"),
            )
            for item in value
        ]
        base = _changes_folder(changes)
        print(f"\n  Changed ({len(value)}; vesper undo puts them back):")
        if base is not None:
            print(f"    in {base}")
        for change in changes[:CONFIRM_LIST_LIMIT]:
            print(f"    {_relative_to(change.describe(), base)}")
        if len(value) > CONFIRM_LIST_LIMIT:
            print(f"    ... and {len(value) - CONFIRM_LIST_LIMIT} more (vesper undo --list)")
        return
    if display == "files":
        base = _folder_of([Path(str(item)) for item in value])
        print(f"\n  Files named like it ({len(value)}):")
        if base is not None:
            print(f"    in {base}")
        for item in value[:CONFIRM_LIST_LIMIT]:
            print(f"    {_relative_to(str(item), base)}")
        return
    if display == "lines":
        base = _folder_of([Path(str(item.get("path"))) for item in value])
        print(f"\n  Lines that mention it ({len(value)}):")
        if base is not None:
            print(f"    in {base}")
        for item in value[:CONFIRM_LIST_LIMIT]:
            where = _relative_to(str(item.get("path")), base)
            print(f"    {where}:{item.get('line')}  {str(item.get('text', '')).strip()[:120]}")
        return
    if display == "sections":
        print(f"\n  Sections ({len(value)}):")
        for item in value:
            indent = "  " * (int(item.get("level") or 1) - 1)
            where = f"page {item.get('page')}, {item.get('words')} words"
            print(f"    {indent}{item.get('title')}  ({where})")
        return
    if display == "grid":
        cells = [["" if v is None else str(v) for v in row] for row in value]
        widths = [
            min(24, max((len(row[i]) for row in cells if i < len(row)), default=0))
            for i in range(max((len(row) for row in cells), default=0))
        ]
        print()
        for row in cells:
            line = "  ".join(
                (text if len(text) <= widths[i] else text[: widths[i] - 1] + "~").ljust(widths[i])
                for i, text in enumerate(row)
            )
            print(f"  {line}".rstrip())
        return
    if display == "acted":
        print(f"\n  Done in the app ({len(value)}; nothing on disk changed, and vesper cannot "
              "take this back):")  # fmt: skip
        for item in value:
            target = item.get("target")
            print(f"    {item.get('action')} '{target}' in {item.get('where')} ({item.get('how')})")
        return
    if display == "posted":
        print(f"\n  Posted publicly ({len(value)}; vesper cannot take a post back: delete it on "
              "Bluesky, and it may already have been seen):")  # fmt: skip
        for item in value:
            print(f"    {item.get('url')}")
            print(f"    {item.get('text')}")
        return
    if display == "opened":
        print(f"\n  Opened ({len(value)}; close the program yourself to take it back):")
        for item in value:
            via = f" with {item['via']}" if item.get("via") else ""
            print(f"    {item.get('target')}{via}")
        return
    if display == "events":  # calendar.agenda: soonest first, one line each
        print(f"\n  {len(value)} on the calendar:" if value else "\n  Nothing on the calendar.")
        for item in value:
            where = f"  ({item.get('location')})" if item.get("location") else ""
            print(f"  {item.get('day')}  {item.get('when'):<13} {item.get('title')}{where}")
        return
    if display == "reminders":  # reminders.*: overdue and due first, each with its number
        print(f"\n  Reminders ({len(value)}):" if value else "\n  No reminders.")
        for item in value:
            late = ", overdue" if item.get("overdue") else ""
            due = f"  (due {item.get('due')}{late})" if item.get("due") else ""
            state = f"  [{item.get('status')}]" if item.get("status") != "open" else ""
            print(f"  {item.get('id'):>3}. {item.get('text')}{due}{state}")
        return
    if display == "commitments":  # commitments.* (W07): each with its number, state and detail
        print(f"\n  Commitments ({len(value)}):" if value else "\n  No commitments.")
        for item in value:
            late = ", overdue" if item.get("overdue") else ""
            due = f"  (due {item.get('due')}{late})" if item.get("due") else ""
            state = f"  [{item.get('status')}]" if item.get("status") != "open" else ""
            print(f"  {item.get('id'):>3}. {item.get('text')}{due}{state}")
            if item.get("detail"):
                print(f"       {item.get('detail')}")
        return
    if display == "results":
        print(f"\n  Found {len(value)}:" if value else "\n  Nothing found.")
        for number, item in enumerate(value, start=1):
            print(f"  {number:>2}. {item.get('title')}")
            if item.get("detail"):
                print(f"      {item.get('detail')}")
            if item.get("url"):  # a library passage has none (found 2026-11-15: it said "None")
                print(f"      {item.get('url')}")
        return
    if display == "skipped":
        print(f"\n  Not changed ({len(value)}):")
        for item in value[:CONFIRM_LIST_LIMIT]:
            print(f"    {item.get('target')}: {item.get('reason')}")


def _files_in(spec: Any, result: dict) -> list[Path]:
    names = [
        name
        for name, prop in spec.output_schema.get("properties", {}).items()
        if prop.get("type") == "file"
    ]
    return [Path(result[name]) for name in names if isinstance(result.get(name), str)]


def _print_params(extraction: Any) -> None:
    if extraction.notes:
        print("\nUsing:")
        for note in extraction.notes:
            print(f"  {note}")


def _print_near_misses(resolution: Any) -> None:
    if not resolution.candidates:
        return
    print("\nThe closest things it does:")
    for match in resolution.candidates[:3]:
        print(f"  {match.spec.id:28} {match.score:.2f}  {_purpose(match.spec)}")


def _purpose(spec: Any) -> str:
    return spec.intent.description


def _short(value: Any) -> str:
    text = str(value)
    return text if len(text) <= 70 else text[:67] + "..."
