"""``vesper demo``: a guided tour of what vesper does differently, on the real request path.

    vesper demo           seven stops (eight with the local model), Enter between them; you
                          answer vesper's own questions
    vesper demo --check   the same stops unattended, each verified by its trace row and its
                          files; exit 1 when any fails (the CI job's check)

The tour runs in a folder of its own, ``%LOCALAPPDATA%\\vesper\\demo\\<time>``: its files, its
trace store, its undo journal, its run folders and a bin for what undo takes away. It reads no
key (a stand-in credential store with nothing in it) and stays offline, so nothing leaves the
machine, and none of it reaches your own stores, numbers or wish list. The folder is outside
vesper's own because vesper's file actions refuse to change their own folder;
``vesper setup --outside`` lists it, and deleting it removes everything the tour made.
"""

import argparse
import hashlib
import json
import os
import re
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from dataclasses import dataclass, field
from datetime import datetime
from io import StringIO
from pathlib import Path
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_FAILED = 1
EXIT_NEEDS_INPUT = 2
ENTRY_POINT = "demo"

SUM = "what is 17.5% of 2480"
FOLDER = "make a folder called Reports in {files}"  # the tour's folder, named in full
CELL = "set B3 to 45 in budget.xlsx"
CARD = "4111 1111 1111 1111"  # the well-known test number: made up, nobody's card
PRIVATE = f"my card number is {CARD}, is it safe to send it by email?"
WISH = "book me a flight to Goa"
LOCAL = "in one sentence, what does a spreadsheet do?"


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "demo",
        help="a guided tour of vesper: offline, no key, about three minutes",
        description="Seven stops on the real request path, in a folder of the tour's own: an "
        "exact answer checked, a decision explained, a change asked about then undone, an "
        "exact edit restored byte for byte, a private request kept here, a request vesper "
        "cannot do said plainly, and a receipt.",
    )
    parser.add_argument(
        "--check", action="store_true",
        help="run every stop unattended, verify each, exit 1 on any failure",
    )  # fmt: skip
    parser.add_argument(
        "--picture", type=Path, metavar="FILE.gif",
        help="with --check: also draw what the tour printed as an animated picture (the README's)",
    )  # fmt: skip
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    picture = getattr(args, "picture", None)
    if picture and not args.check:
        print("--picture draws the unattended tour: add --check.")
        return EXIT_NEEDS_INPUT
    return run(check=args.check, picture=picture)


# ------------------------------------------------------------------ seams (tests replace them)
def _tour_root() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    return (Path(local) if local else Path.home() / "AppData" / "Local") / "vesper" / "demo"


def _parts() -> tuple[Any, Any]:
    """The registry (with this machine's health marks: a capability set aside is said) and the
    embedder, as every front door loads them."""
    from vesper.capabilities.health import HealthState
    from vesper.capabilities.registry import Registry, default_cache
    from vesper.cli.capabilities import embedder_factory

    embedder = embedder_factory()
    registry = Registry.load(embedder=embedder, cache=default_cache(), health=HealthState.open())
    return registry, embedder


def _local_model_present() -> bool:
    from vesper.core import installer, paths

    return installer.local_model_present(paths.home())


def _interactive() -> bool:
    try:
        return bool(sys.stdin.isatty())
    except (AttributeError, ValueError):
        return False


class _NoKeys:
    """A credential store with nothing in it: the tour reads no key of yours and keeps none."""

    def get_password(self, service: str, username: str) -> None:
        return None

    def set_password(self, service: str, username: str, password: str) -> None:
        raise RuntimeError("the tour keeps no key")

    def delete_password(self, service: str, username: str) -> None:
        raise RuntimeError("the tour keeps no key")


@contextmanager
def _session(folder: Path) -> Iterator[Any]:
    """A session over the tour's own stores: the request path is the one every front door uses."""
    from vesper.cli.session import Session
    from vesper.core.executor import Executor
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.secrets import SecretsVault
    from vesper.safety.sensitivity import EgressGate
    from vesper.safety.undo import UndoJournal

    registry, embedder = _parts()
    vault = SecretsVault(_NoKeys())
    gate = EgressGate(vault.redactor())
    stores = folder / "stores"
    bin_ = folder / "bin"

    def to_bin(path: Path) -> None:  # what undo takes away: the tour's bin, never your Recycle Bin
        bin_.mkdir(exist_ok=True)
        target = bin_ / path.name
        number = 1
        while target.exists():
            number += 1
            target = bin_ / f"{path.stem} ({number}){path.suffix}"
        path.rename(target)

    with (
        TraceWriter(stores / "traces.sqlite", redactor=gate.redactor) as writer,
        TraceStore(writer.db_path) as store,
        UndoJournal(stores / "undo", trash=to_bin) as journal,
    ):
        executor = Executor(runs_root=stores / "runs", secrets_present=frozenset())
        session = Session(registry, embedder, executor, writer, store, gate, journal, vault,
                          ENTRY_POINT)  # fmt: skip
        try:
            yield session
        finally:
            session.close_models()


# ------------------------------------------------------------------ the tour
# A list of capability ids long enough to bury the point of a stop (the explanation's "held back"
# lines, a "not offered" reason): on a tour it is shown as its first few and a count. Display
# only: every check reads the full text.
_ID = r"[a-z][a-z0-9_]*\.[a-z0-9_.]*[a-z0-9_]"
_LONG_LIST = re.compile(rf"{_ID}(?:, {_ID}){{7,}}")
SHOWN = 4


def brief(line: str) -> str:
    def shorten(match: re.Match[str]) -> str:
        ids = match.group(0).split(", ")
        return ", ".join(ids[:SHOWN]) + f" and {len(ids) - SHOWN} more"

    return _LONG_LIST.sub(shorten, line)


class _Brief:
    """The tour's output, each finished line through ``brief``. A line still being written (a
    question waiting for its answer, a model's words as they stream) is written when flushed."""

    def __init__(self, out: Any) -> None:
        self._out = out
        self._line = ""

    def write(self, text: str) -> int:
        self._line += text
        while "\n" in self._line:
            line, self._line = self._line.split("\n", 1)
            self._out.write(brief(line) + "\n")
        return len(text)

    def flush(self) -> None:
        if self._line:
            self._out.write(self._line)
            self._line = ""
        self._out.flush()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._out, name)


class _Both:
    """The screen, and a copy of what it was shown (for ``--picture``)."""

    def __init__(self, screen: Any, copy: StringIO) -> None:
        self._screen, self._copy = screen, copy

    def write(self, text: str) -> int:
        self._copy.write(text)
        return self._screen.write(text)

    def flush(self) -> None:
        self._screen.flush()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._screen, name)


@dataclass(slots=True)
class Result:
    state: str  # "ok", "failed" or "skipped"
    said: str  # what was checked, or why not


@dataclass(slots=True)
class Tour:
    session: Any
    folder: Path
    check: bool
    out: Any
    confirm: Any
    undo_ask: Any
    traces: dict[int, str] = field(default_factory=dict)

    @property
    def files(self) -> Path:
        return self.folder / "files"

    def say(self, *lines: str) -> None:
        for line in lines:
            print(line, file=self.out)
        self.out.flush()

    def ask(self, text: str, *, cwd: Path | None = None) -> Any:
        """One request, typed as a person would, and vesper's own report of it."""
        from vesper.cli.request import _report, run_in_session

        self.say(f'\n> vesper "{text}"')
        outcome = run_in_session(self.session, text, confirm=self.confirm, offline=True,
                                 entry_point=ENTRY_POINT, cwd=cwd or self.files)  # fmt: skip
        _report(outcome, argparse.Namespace(dry_run=False))
        sys.stdout.flush()
        return outcome

    def row(self, trace_id: str) -> dict[str, Any]:
        self.session.writer.flush()
        return dict(self.session.store.get(trace_id) or {})

    def read(self, show: Callable[[Any, Path], int]) -> tuple[int, str]:
        """A read-only view of the tour's store (``:why``, the receipt), printed and kept."""
        from vesper.memory import sqlite as db

        self.session.writer.flush()
        conn = db.connect(self.session.store.db_path, None, read_only=True)
        printed = StringIO()
        try:
            with redirect_stdout(printed):
                code = show(conn, self.session.journal.directory / "journal.sqlite")
        finally:
            conn.close()
        self.say(printed.getvalue().rstrip())
        return code, printed.getvalue()

    def sent(self, trace_id: str) -> str:
        """What left the machine for one request, in the receipt's own words (its "sent" line:
        the egress the gate recorded and every hosted model call beneath the request)."""
        from vesper.memory import explorer, receipt
        from vesper.memory import sqlite as db

        self.session.writer.flush()
        conn = db.connect(self.session.store.db_path, None, read_only=True)
        try:
            row = explorer.find(conn, trace_id)
            lines = receipt.render(explorer.tree(conn, row), [], show_text=False) if row else []
        finally:
            conn.close()
        for line in lines:
            label, _, rest = line.strip().partition(" ")
            if label == "sent":
                return rest.strip()
        return "unknown"

    def undo(self, trace_id: str) -> int:
        from vesper.cli.undo import undo_operations

        self.say("\n> vesper undo")
        return undo_operations(self.session.journal, [trace_id], entry_point=ENTRY_POINT,
                               writer=self.session.writer, ask=self.undo_ask)  # fmt: skip


def _executed(outcome: Any, capability: str) -> str | None:
    """Why ``outcome`` is not ``capability`` run and verified; None when it is."""
    status = str(outcome.status)
    if status == "unavailable":
        return f"{capability} is set aside on this machine: {outcome.reason}"
    if status != "executed":
        return f"ended {status}: {outcome.reason}"
    execution = outcome.execution
    if execution is None or execution.capability_id != capability:
        return f"ran {getattr(execution, 'capability_id', 'nothing')}, not {capability}"
    verification = execution.verification
    if verification is None or not verification.passed:
        return "its checks did not pass"
    return None


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stop_sum(tour: Tour) -> Result:
    outcome = tour.ask(SUM)
    tour.traces[1] = outcome.trace_id
    wrong = _executed(outcome, "calc.evaluate")
    if wrong:
        return Result("failed", wrong)
    if "434" not in json.dumps(outcome.execution.result, default=str):
        return Result("failed", "the answer was not 434")
    return Result("ok", "434, computed exactly by a tool and checked by a second path; "
                        "no model was asked")  # fmt: skip


def stop_why(tour: Tour) -> Result:
    from vesper.cli.trace import print_explanation

    if 1 not in tour.traces:
        return Result("skipped", "stop 1 did not run")
    tour.say("\n> :why")
    code, shown = tour.read(lambda conn, journal: print_explanation(conn, tour.traces[1], journal))
    if code != 0 or "calc.evaluate" not in shown:
        return Result("failed", "the decision could not be explained from its stored row")
    return Result("ok", "explained from the stored row alone: nothing was worked out again")


def stop_folder(tour: Tour) -> Result:
    outcome = tour.ask(FOLDER.format(files=tour.files))
    tour.traces[3] = outcome.trace_id
    made = tour.files / "Reports"
    if str(outcome.status) == "declined" and not tour.check:
        return Result("ok", "You said no, so nothing was made: asking first is the point")
    wrong = _executed(outcome, "fs.make_folder")
    if wrong:
        return Result("failed", wrong)
    if not made.is_dir():
        return Result("failed", "the folder is not there")
    code = tour.undo(outcome.trace_id)
    if made.exists():
        if not tour.check and code != 0:
            return Result("ok", "You kept the folder: it stays in the tour's folder")
        return Result("failed", "undo did not take the folder away")
    return Result("ok", "asked first with the exact change, made, then taken back by undo")


def _budget(path: Path) -> None:
    """The tour's own small workbook (written here, in the tour's folder, never yours)."""
    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    sheet.title = "Budget"
    for row in (("Item", "Amount"), ("Rent", 1200), ("Coffee", 30), ("Books", 60)):
        sheet.append(row)
    book.save(path)


def stop_cell(tour: Tour) -> Result:
    from openpyxl import load_workbook

    budget = tour.files / "budget.xlsx"
    _budget(budget)
    before = _sha256(budget)
    tour.say(f"(budget.xlsx in the tour's folder: B3 is 30, SHA-256 {before[:16]})")
    outcome = tour.ask(CELL)
    if str(outcome.status) == "declined" and not tour.check:
        return Result("ok", "You said no, so the workbook was not touched")
    wrong = _executed(outcome, "xlsx.set_cell")
    if wrong:
        return Result("failed", wrong)
    book = load_workbook(budget, read_only=True)
    try:
        value = book["Budget"]["B3"].value
    finally:
        book.close()
    if value != 45:
        return Result("failed", f"B3 holds {value!r}, not 45")
    code = tour.undo(outcome.trace_id)
    after = _sha256(budget)
    if after != before:
        if not tour.check and code != 0:
            return Result("ok", "You kept the change: B3 stays 45")
        return Result("failed", "undo did not restore the workbook")
    tour.say(f"(budget.xlsx after undo: SHA-256 {after[:16]})")
    return Result("ok", "B3 set to 45 and checked against the backup, then restored byte for "
                        "byte (the same SHA-256)")  # fmt: skip


NOTHING_SENT = "nothing left this machine"  # the receipt's words (memory/receipt.py)


def stop_private(tour: Tour) -> Result:
    outcome = tour.ask(PRIVATE)
    row = tour.row(outcome.trace_id)
    level = str(row.get("sensitivity") or "").lower()
    sent = tour.sent(outcome.trace_id)
    stored = row.get("raw_text") or ""
    tour.say(f"\nThe gate rated this {level.upper() or 'unrated'}: it holds a card number.",
             f"Sent: {sent}. Kept in the trace as:", f'  "{stored}"')  # fmt: skip
    if level != "critical":
        return Result("failed", f"rated {level or 'nothing'}, not critical")
    if sent != NOTHING_SENT:
        return Result("failed", f"sent: {sent}")
    if CARD.replace(" ", "") in stored.replace(" ", ""):
        return Result("failed", "the card number was stored as typed")
    return Result("ok", "rated CRITICAL, sent nowhere, and stored with the number masked")


def stop_wish(tour: Tour) -> Result:
    from vesper.core.enums import Route

    outcome = tour.ask(WISH)
    route = getattr(outcome.route, "route", None)
    if str(outcome.status) != "no_capability" or route is not Route.WISH:
        return Result("failed", f"ended {outcome.status} on the {route} route, not the wish list")
    tour.say("(The tour keeps its own wish list: yours is unchanged.)")
    return Result("ok", "said plainly that nothing here does it; no model was asked to pretend")


def stop_receipt(tour: Tour) -> Result:
    from vesper.cli.trace import print_receipt

    if 3 not in tour.traces:
        return Result("skipped", "stop 3 did not run")
    tour.say(f"\n> vesper trace {tour.traces[3][:8]} --receipt")
    code, shown = tour.read(lambda conn, journal: print_receipt(conn, tour.traces[3], journal))
    if code != 0 or not shown.strip():
        return Result("failed", "no receipt could be read")
    return Result("ok", "what ran, what changed, what left the machine and the way back, "
                        "from the stored record")  # fmt: skip


def stop_local(tour: Tour) -> Result:
    if not _local_model_present():
        return Result("skipped", "needs the local model: `vesper setup --local-model`")
    from vesper.core.local_llm import UNSAFE_NOW

    outcome = tour.ask(LOCAL)
    if UNSAFE_NOW in str(outcome.reason or ""):  # installed; vesper's limits refused it, rightly
        return Result(
            "skipped",
            "the local model is installed but cannot run safely now (too "
            "little free memory or room on the card; the reason is above)",
        )
    if str(outcome.status) != "answered":
        return Result("failed", f"ended {outcome.status}: {outcome.reason}")
    sent = tour.sent(outcome.trace_id)
    if sent != NOTHING_SENT:
        return Result("failed", f"sent: {sent}")
    return Result("ok", "answered by the model on this machine; nothing was sent")


@dataclass(frozen=True, slots=True)
class Stop:
    number: int
    title: str
    why: str
    run: Callable[[Tour], Result]


STOPS = (
    Stop(1, "An exact answer, checked", "A tool computes it exactly; no model guesses a number.",
         stop_sum),
    Stop(2, "Why it went that way", "Every decision is explained from the row it left behind.",
         stop_why),
    Stop(3, "Asked first, then undone", "A change to your files is shown exactly and asked "
         "about first; undo puts it back.", stop_folder),
    Stop(4, "An exact edit", "One cell changed, checked against a backup, then restored byte "
         "for byte.", stop_cell),
    Stop(5, "Private stays here", "A card number is rated CRITICAL: no hosted model is ever sent "
         "it, and the trace masks it.", stop_private),
    Stop(6, "No pretending", "What vesper cannot do is said plainly and kept as a wish, never "
         "claimed done.", stop_wish),
    Stop(7, "The receipt", "One request's record: what ran, what changed, what left, the way "
         "back.", stop_receipt),
    Stop(8, "A model on this machine", "With the local model, a question is answered here and "
         "nothing is sent.", stop_local),
)  # fmt: skip


def _check_yes(gate: Any) -> bool:
    """--check answers the gate's question itself, after printing it as a person would see it."""
    from vesper.cli.request import CONFIRM_LIST_LIMIT, print_gate

    print_gate(gate, limit=CONFIRM_LIST_LIMIT)
    print("\nGo ahead? [y/N] y   (--check answers yes)")
    return True


def _check_undo() -> bool:
    print("\nUndo these changes? [y/N] y   (--check answers yes)")
    return True


def _stamp(when: datetime) -> str:
    """A tour folder's name. Never "20261213-064524": 14 digits in a row can pass the card
    rule's Luhn check (that one did), and then every receipt shows the path masked. Here no run
    of digits and dashes is longer than a date, far under a card's 13."""
    return when.strftime("%Y-%m-%d_%H.%M.%S")


def _folder() -> Path:
    root = _tour_root()
    stamp = _stamp(datetime.now())
    folder, number = root / stamp, 1
    while folder.exists():
        number += 1
        folder = root / f"{stamp}-{number}"
    (folder / "files").mkdir(parents=True)
    return folder


def run(check: bool = False, *, out: Any = None, wait: Callable[[], str] | None = None,
        confirm: Any = None, undo_ask: Callable[[], bool] | None = None,
        picture: Path | None = None) -> int:  # fmt: skip
    """The tour. ``wait`` reads the person's Enter (or q); ``confirm`` and ``undo_ask`` answer
    vesper's own questions (the terminal's prompts when None); ``picture``, with ``check``, is
    where to draw what it printed. Exit code."""
    screen = out or sys.stdout
    kept = StringIO() if picture else None
    out = _Brief(_Both(screen, kept) if kept else screen)
    if not check and not _interactive():
        print("vesper demo asks you to press Enter and answer its questions at a terminal. "
              "Run `vesper demo --check` to run every stop unattended.", file=out)  # fmt: skip
        return EXIT_NEEDS_INPUT
    if check:
        confirm, undo_ask = _check_yes, _check_undo
    wait = wait or (lambda: input("Press Enter for this stop (q ends the tour): "))
    folder = _folder()
    print("vesper demo: seven stops, offline, with no key. Everything happens in a folder of "
          f"the tour's own:\n  {folder}\nNothing leaves this machine, and nothing reaches your "
          "files, your stores or your numbers.", file=out)  # fmt: skip
    results: list[tuple[Stop, Result]] = []
    with redirect_stdout(out), redirect_stderr(out), _session(folder) as session:
        if confirm is None:
            from vesper.cli.request import AskToConfirm

            confirm = AskToConfirm()
        tour = Tour(session, folder, check, out, confirm, undo_ask)
        for stop in STOPS:
            tour.say(f"\n--- Stop {stop.number}: {stop.title}", stop.why)
            if not check and (wait() or "").strip().lower() in {"q", "quit"}:
                tour.say("Tour ended.")
                break
            try:
                result = stop.run(tour)
            except Exception as error:  # noqa: BLE001 - a broken stop is reported, and the tour goes on
                result = Result("failed", f"{type(error).__name__}: {error}")
            results.append((stop, result))
            label = {"ok": "ok", "skipped": "skipped"}.get(result.state, "FAILED")
            tour.say(f"[{label}] stop {stop.number}: {result.said}")
    counted = [r for _, r in results if r.state != "skipped"]
    passed = sum(1 for r in counted if r.state == "ok")
    print(f"\n{passed} of {len(counted)} stops checked. The tour's folder: {folder}\n"
          "Delete it whenever you like. Next: `vesper` opens the prompt; "
          '`vesper "convert report.pdf to word"` runs one request.', file=out)  # fmt: skip
    out.flush()
    if kept is not None and picture is not None:
        from vesper.cli import demopicture

        size = demopicture.render(demopicture.public(kept.getvalue(), Path.home()), picture)
        print(f"The picture: {picture} ({size // 1024} KB)", file=screen)
    return EXIT_FAILED if passed < len(counted) else 0
