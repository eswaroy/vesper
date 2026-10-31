"""``vesper`` with no arguments: an open prompt, so you just say what you want.

    $ vesper
    vesper ready (18 capabilities). Say what you want; :help lists the rest; :exit leaves.
    vesper> convert report.pdf to word
    vesper> set B3 to 45 in budget.xlsx on my desktop
    vesper> :undo 3

It is the same request path as ``vesper "..."`` (documents/personal-ai-layer-complete-plan.md,
section 0.6, "one front door"): each line goes to ``run_request`` and is traced, with
``entry_point = shell``. What changes is what you no longer have to do:

- **Type the command.** No ``& $vesper``, no quotes, no ``ask``.
- **Wait for the model to load.** The embedding model and the registry load once, when the
  shell starts (about half a second); every request after that starts warm.
- **Leave the prompt to undo, rate or look at your wish list.** ``:undo``, ``:good``,
  ``:bad`` and ``:gaps`` work in place.

A question or a request for text that no tool answers goes to a model: the router decides
(Phase 3, ``core/router.py``), measured on the golden set, and the same sensitivity gate and
cost governor as ``vesper ask`` run before anything leaves the machine. An instruction that
nothing does is never sent to a model: it is noted on your wish list (``:gaps``).

Confirmations work exactly as they do elsewhere (an action shows its plan and asks; opening a
program says it cannot be undone). Ctrl+C cancels what is running and stays in the shell.
"""

import argparse
import sys
import time
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_NEEDS_INPUT = 2
EXIT_FAILED = 1
PROMPT = "vesper> "
LEAVE = frozenset({"exit", "quit", ":exit", ":quit", ":q"})

HELP = """Say what you want, in your own words:
    convert report.pdf to word          set B3 to 45 in budget.xlsx on my desktop
    organise my downloads by type       create a text file called notes.txt on my desktop
    convert it to pdf                   do the same for notes.md        (it, that, again)

Commands (they start with a colon, so they never get mistaken for a request):
    :undo             put back the last thing vesper changed
    :undo list        what can be undone, numbered, newest first
    :undo 3           undo the 3rd one in that list, whichever task it was
    :gaps             what you asked for that vesper cannot do yet (your wish list)
    :good / :bad      rate the last answer or action
    :why [id]         why the last request (or that trace) went the way it did
    (vesper triggers pause stops every trigger at once; vesper jobs shows long work)
    :ask <question>   ask a hosted model (free tier: nothing private, please)
    :models           which models vesper can use and which have a key stored
    :compare <q>      ask each model the same question, blind, and pick the better answer
    :help             this        :exit  leave (or Ctrl+D)"""


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "shell",
        help="open the vesper prompt (also what plain `vesper` does at a terminal)",
        description="An interactive prompt: type what you want, one request per line. "
        "Loads once, so requests after the first start warm.",
    )
    parser.set_defaults(handler=cmd_shell)


def interactive() -> bool:
    try:
        return bool(sys.stdin.isatty())
    except (AttributeError, ValueError):
        return False


def _opening_briefing(session: Any) -> None:
    """What happened since the shell was last opened, printed once, unprompted — the owner's
    "it should feel like Jarvis" list, 2026-10-03. Never holds up the prompt: a failure here
    is swallowed, because the shell opening is not the place to surface it."""
    try:
        from vesper.cli import briefing as briefing_cli

        since = briefing_cli.last_briefing() or (time.time() - briefing_cli.DEFAULT_LOOKBACK_S)
        report = briefing_cli.gather(since, **_briefing_paths(session))
        briefing_cli.mark_given()
        if not report.quiet:
            print(briefing_cli.render(report))
    except Exception:  # noqa: S110, BLE001 - a briefing failure must never stop the shell opening
        pass


def _briefing_paths(session: Any) -> dict[str, Any]:
    """This session's own stores (never the global default, which a scratch home changes)."""
    data = session.store.db_path.parent
    return {"db_path": session.store.db_path, "jobs_dir": data / "jobs",
            "triggers_dir": data / "triggers"}  # fmt: skip


def cmd_shell(args: argparse.Namespace | None = None) -> int:
    tolerant_stdout()
    if not interactive():
        print('The shell needs a terminal. Use: vesper "convert report.pdf to word"')
        return EXIT_NEEDS_INPUT

    from vesper.cli.session import SessionError, open_session

    started = time.perf_counter()
    try:
        with open_session("shell") as session:
            loaded = time.perf_counter() - started
            shell = Shell(session)
            from vesper.cli.jobs import start_pool

            # Long work runs here while the prompt stays free (plan section 24); a job a
            # stopped process left behind is picked up again first.
            pool = start_pool(session, announce=True)
            if pool.recovered:
                print(f"Picking up {len(pool.recovered)} job(s) a stopped vesper left behind.")
            from vesper.cli.triggers import start_triggers

            # Enabled triggers only (every one ships disabled); nothing watches until then.
            ambient = start_triggers(session)
            if ambient is not None and (ambient.watchers or ambient.scheduler):
                print(f"Triggers on: {len(ambient.watchers)} folder(s) watched, "
                      f"{len(ambient.scheduler.schedules) if ambient.scheduler else 0} "
                      "schedule(s). :help lists how to pause them.")  # fmt: skip
            print(
                f"vesper ready ({len(session.registry)} capabilities, loaded in {loaded:.1f} s). "
                "Say what you want; :help lists the rest; :exit leaves."
            )
            from vesper.cli.request import say_recovered

            say_recovered(session)  # W03: what a stopped vesper left, settled as it opened
            _opening_briefing(session)
            try:
                return shell.run()
            finally:
                shell.close()
                if ambient is not None:
                    ambient.stop()
                if pool.busy():
                    print("A job is still running: it is picked up again the next time vesper "
                          "starts (the prompt, or vesper jobs work).")  # fmt: skip
                pool.stop(timeout=1.0)
    except SessionError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED


class Shell:
    """The prompt loop over a loaded session. ``read`` is injected so tests can script it."""

    def __init__(
        self,
        session: Any,
        *,
        read: Callable[[str], str] = input,
        confirm: Any = None,
        disambiguator: Any = None,
        ask_model: Callable[[str], int] | None = None,
        answerer: Any = None,
    ) -> None:
        self.session = session
        self.read = read
        self.confirm = confirm
        self.disambiguator = disambiguator
        self.answerer = answerer  # the router's model path; None: the session's own
        self._ask_model = ask_model
        self._client: Any = None
        self._shadow: Any = None  # one shadow runner for the shell's life (core/shadow.py)
        self.last_trace: str | None = None

    # ------------------------------------------------------------------ loop
    def run(self) -> int:
        while True:
            try:
                line = self.read(PROMPT)
            except EOFError:
                print()
                return 0
            except KeyboardInterrupt:
                print("\n(:exit or Ctrl+D leaves)")
                continue
            if not line.strip():
                continue
            try:
                if not self.handle(line.strip()):
                    return 0
            except KeyboardInterrupt:
                print("\nCancelled.")

    def close(self) -> None:
        if self._shadow is not None:
            self._shadow.drain()  # shadows finish before the trace writer closes
            self._shadow = None
        if self._client is not None:
            self._client.close()
            self._client = None

    def handle(self, line: str) -> bool:
        """Do one line. False means leave the shell."""
        lowered = line.lower()
        if lowered in LEAVE:
            return False
        if lowered in {"help", "?", ":help"}:
            print(HELP)
            return True
        if line.startswith(":"):
            self._command(line)
            return True
        self._request(line)
        return True

    # ------------------------------------------------------------------ a request
    def _request(self, text: str) -> None:
        from vesper.cli.request import _report, run_in_session

        outcome = run_in_session(
            self.session,
            text,
            confirm=self.confirm,
            disambiguator=self.disambiguator,
            answerer=self.answerer,
        )
        self.last_trace = outcome.trace_id
        _report(outcome, SimpleNamespace(dry_run=False, out=None, yes=False, text=[text]))

    def _answer(self, text: str) -> None:
        run = self._ask_model or self._default_ask
        run(text)
        latest = self.session.store.latest_request(self.session.entry_point)
        self.last_trace = latest["id"] if latest else self.last_trace

    def _default_ask(self, text: str) -> int:
        """Ask through the same path as `vesper ask`, with the shell's own trace writer."""
        from vesper.cli import ask as ask_cli
        from vesper.cli import secrets as secrets_cli
        from vesper.core.provider_config import DEFAULT_ORDER, PROVIDERS
        from vesper.safety.secrets import VaultError

        try:
            vault = self.session.vault or secrets_cli.vault_factory()
        except VaultError as error:
            print(f"error: {error}", file=sys.stderr)
            return EXIT_FAILED
        if self._client is None:
            self._client = ask_cli.http_client_factory()
        if self._shadow is None:
            self._shadow = ask_cli.shadow_runner(
                vault=vault, gate=self.session.gate, client=self._client,
                writer=self.session.writer, store=self.session.store,
            )  # fmt: skip
        self.session.writer.flush()  # so the shell's earlier rows are visible to the session logic
        return ask_cli.run_ask(
            text,
            providers=[PROVIDERS[name] for name in DEFAULT_ORDER],
            writer=self.session.writer,
            store=self.session.store,
            vault=vault,
            gate=self.session.gate,
            client=self._client,
            entry_point=self.session.entry_point,
            shadow=self._shadow,
        )

    # ------------------------------------------------------------------ colon commands
    def _command(self, line: str) -> None:
        name, _, rest = line[1:].partition(" ")
        name, rest = name.lower(), rest.strip()
        if name == "undo":
            self._undo(rest)
        elif name == "gaps":
            self._gaps(rest)
        elif name in {"good", "bad"}:
            self._rate(1 if name == "good" else -1)
        elif name == "ask":
            if rest:
                self._answer(rest)
            else:
                print("Usage: :ask <question>")
        elif name == "models":
            from vesper.cli import models as models_cli

            models_cli.print_models(self.session.vault)
        elif name == "compare":
            self._compare(rest)
        elif name == "why":
            self._why(rest)
        elif name == "briefing":
            self._briefing()
        else:
            print(f"I do not know :{name}. :help lists what I do.")

    def _why(self, rest: str) -> None:
        """The last request explained from its trace (memory/explorer.py): stored values only."""
        from vesper.cli.trace import open_read_only, print_explanation

        target = rest or self.last_trace
        if not target:
            print("Nothing to explain yet: make a request first, or give a trace id.")
            return
        self.session.writer.flush()  # the request just made must be on disk to be read
        conn = open_read_only(self.session.store.db_path)
        try:
            print_explanation(conn, target, self.session.journal.directory / "journal.sqlite")
        finally:
            conn.close()

    def _briefing(self) -> None:
        from vesper.cli import briefing as briefing_cli

        self.session.writer.flush()  # so a request just made counts in what is reported
        since = briefing_cli.last_briefing() or (time.time() - briefing_cli.DEFAULT_LOOKBACK_S)
        report = briefing_cli.gather(since, **_briefing_paths(self.session))
        print(briefing_cli.render(report))
        briefing_cli.mark_given()

    def _undo(self, rest: str) -> None:
        from vesper.cli import undo as undo_cli

        journal = self.session.journal
        if rest.lower() == "list":
            undo_cli.list_operations(journal)
            return
        if rest:
            if not rest.isdigit():
                print("Usage: :undo | :undo list | :undo <number from the list>")
                return
            operations = undo_cli.operation_number(journal, int(rest))
        else:
            operations = journal.undoable(limit=1)
        if operations is None:
            return
        undo_cli.undo_operations(
            journal,
            operations,
            text=f"vesper undo {rest}".strip(),
            entry_point=self.session.entry_point,
            writer=self.session.writer,
            ask=lambda: self._yes("Undo these changes? [y/N] "),
        )

    def _gaps(self, rest: str) -> None:
        from vesper.cli import gaps as gaps_cli

        days = int(rest) if rest.isdigit() else None
        since = time.time() - days * 86400 if days else 0.0
        self.session.writer.flush()
        report = gaps_cli.build_report(
            self.session.store.unmet_requests(since),
            self.session.store.capability_outcomes(since),
            days=days,
            embed=self.session.embedder.embed,
        )
        print(gaps_cli.render(report))

    def _rate(self, verdict: int) -> None:
        from vesper.cli.ask import latest_by_you

        target = self.last_trace
        if target is None:
            self.session.writer.flush()
            found = latest_by_you(self.session.store)
            target = found["id"] if found else None
        if target is None:
            print("Nothing to rate yet.")
            return
        from vesper.core import feedback

        feedback.rate(self.session.writer, target, verdict, "command")
        print(f"Rated {'good' if verdict > 0 else 'bad'}  [trace {target[:8]}]")

    def _compare(self, question: str) -> None:
        if not question:
            print("Usage: :compare <question>")
            return
        from vesper.cli import compare as compare_cli

        if self._client is None:
            from vesper.cli import ask as ask_cli

            self._client = ask_cli.http_client_factory()
        compare_cli.compare_in_session(self.session, question, client=self._client, read=self.read)

    # ------------------------------------------------------------------ small helpers
    def _yes(self, prompt: str) -> bool:
        try:
            return self.read(prompt).strip().lower() in {"y", "yes"}
        except (EOFError, KeyboardInterrupt):
            print()
            return False
