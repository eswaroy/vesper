"""``vesper setup`` — what vesper needs, fetched and checked, in one command (first-run plan, 3.2).

    vesper setup                       read this machine, show the plan, ask once, fetch, then say
                                       what works now
    vesper setup --profile NAME        minimal (tools only), standard (the default: the local
                                       model sized to this machine) or full (adds LibreOffice and
                                       the voice files)
    vesper setup --local-model         the model that answers on this machine with no key
    vesper setup --plan                the plan only: nothing fetched
    vesper setup --yes                 no question (scripts and CI)
    vesper setup --status              what works now, and how to add the rest
    vesper setup --verify              every installed component checked again against its pin
    vesper setup --outside             what vesper put outside its folder, and how to take it away

Every file comes from a fixed address over HTTPS and is checked by size and SHA-256 before it is
used (``core/components.py``). Nothing is sent about you. With no terminal and no ``--yes`` it
shows the plan and fetches nothing. Nothing someone else put in vesper's folders is replaced.
"""

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from vesper.cli.console import tolerant_stdout
from vesper.core.components import PROFILES, size_of

EXIT_FAILED = 1
EXIT_NEEDS_INPUT = 2
EXIT_CANCELLED = 130
MB = 2**20
GEMINI_KEY_PAGE = "https://aistudio.google.com/apikey"


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "setup",
        help="fetch and check what vesper needs (tools, the local model), then say what works",
        description="Read this machine, show what would be fetched and why, ask once, fetch each "
        "file over HTTPS and check it against its pinned SHA-256, then say what works now.",
    )
    parser.add_argument("--profile", choices=PROFILES,
                        help="minimal, standard (the default) or full")  # fmt: skip
    parser.add_argument("--local-model", action="store_true",
                        help="the model that answers on this machine with no key")  # fmt: skip
    parser.add_argument("--yes", action="store_true", help="fetch without asking")
    view = parser.add_mutually_exclusive_group()
    view.add_argument("--plan", action="store_true", help="show the plan; fetch nothing")
    view.add_argument("--status", action="store_true", help="what works now")
    view.add_argument("--verify", action="store_true",
                      help="check every installed component against its pin again")  # fmt: skip
    view.add_argument("--outside", action="store_true",
                      help="what vesper put outside its folder (names only)")  # fmt: skip
    parser.set_defaults(handler=_setup)


# ------------------------------------------------------------------ seams (tests replace them)
def _home() -> Path:
    from vesper.core import paths

    return paths.home()


def _data_dir() -> Path:
    from vesper.core import paths

    return paths.data_dir()


def _machine(home: Path) -> Any:
    from vesper.core import machine

    return machine.read(home)


def _vault_names() -> set[str]:
    try:
        from vesper.core.outside import vault_names_default

        return set(vault_names_default()())
    except Exception:  # noqa: BLE001 - a locked vault is a vault with nothing in it, here
        return set()


def _grant() -> Any:
    from vesper.capabilities.tools import google

    return google.read_grant()


# ------------------------------------------------------------------ the command
def _setup(args: argparse.Namespace) -> int:
    tolerant_stdout()
    if args.outside:
        return _outside()
    if args.status:
        _print_status(_home())
        return 0
    if args.verify:
        return _verify(_home())
    if args.local_model and args.profile == "minimal":
        print("error: the minimal profile has no local model; leave out --profile or choose "
              "standard", file=sys.stderr)  # fmt: skip
        return EXIT_FAILED
    return _install(args.profile or "standard", plan_only=args.plan, yes=args.yes)


def _install(profile: str, *, plan_only: bool, yes: bool) -> int:
    from vesper.core import installer

    home = _home()
    machine = _machine(home)
    chosen = installer.plan(machine, profile, home=home)
    _print_plan(chosen, machine)
    if chosen.refusal:
        print(f"error: {chosen.refusal}", file=sys.stderr)
        return EXIT_FAILED
    if not chosen.to_fetch:
        print(f"\nEverything for the {profile} profile is in place.")
        _print_status(home)
        return 0
    total = chosen.bytes_to_fetch / MB
    if plan_only:
        print("\nNothing fetched (--plan).")
        return 0
    if not yes:
        if not sys.stdin.isatty():
            print("\nNo terminal to ask, so nothing was fetched. Run `vesper setup --yes` to "
                  "fetch it.")  # fmt: skip
            return EXIT_NEEDS_INPUT
        print(f"\nFetch {total:,.0f} MB now? [y/N] ", end="", flush=True)
        if sys.stdin.readline().strip().lower() not in ("y", "yes"):
            print("Nothing fetched.")
            return 0
    started = time.perf_counter()
    try:
        done = installer.install(chosen.to_fetch, home=home, on_progress=_Progress())
    except installer.InstallError as error:
        print(f"\nerror: {error}", file=sys.stderr)
        _record(profile, [], started, f"failed: {type(error).__name__}")
        return EXIT_FAILED
    except KeyboardInterrupt:
        print("\nStopped. Nothing half-fetched is used; `vesper setup` carries on from here.",
              file=sys.stderr)  # fmt: skip
        _record(profile, [], started, "stopped")
        return EXIT_CANCELLED
    seconds = time.perf_counter() - started
    print(f"\nInstalled {len(done)} component(s) in {seconds:,.0f} s; every file matched its "
          "pin.")  # fmt: skip
    _record(profile, done, started, "done")
    _print_status(home)
    print('\nTry it:  vesper "what is 17.5% of 2480"')
    return 0


def _print_plan(chosen: Any, machine: Any) -> None:
    print(f"vesper setup: the {chosen.profile} profile")
    for line in chosen.why:
        print(f"  {line}")
    print()
    width = max(len(c.name) for c in chosen.components)
    for component in chosen.components:
        state = chosen.state[component.name]
        size = f"{size_of(component) / MB:>7,.0f} MB" if state == "missing" else " " * 10
        print(f"  {component.name:<{width}}  {size}  {state:<10}  {component.purpose}")
    total = chosen.bytes_to_fetch / MB
    left = "" if machine.disk_free_mb is None else (
        f"; about {machine.disk_free_mb - total:,.0f} MB free after")  # fmt: skip
    print(f"\n  To fetch: {total:,.0f} MB{left}.")


class _Progress:
    """One line per file: redrawn in place at a terminal, else once when it ends."""

    def __init__(self) -> None:
        self._shown: tuple[str, int] | None = None
        self._live = sys.stdout.isatty()

    def __call__(self, what: str, done: int, total: int) -> None:
        percent = 100 * done // total if total else 100
        if self._shown == (what, percent):
            return
        self._shown = (what, percent)
        line = f"  {what}  {percent:3d}%  ({done / MB:,.0f} of {total / MB:,.0f} MB)"
        if self._live:
            print("\r" + line, end="\n" if done >= total else "", flush=True)
        elif done >= total:
            print(line)


def _record(profile: str, done: list[str], started: float, outcome: str) -> None:
    """One content-free line per run (``data/setup/history.jsonl``): what, how long, how it
    ended. Setup is not a request, so it writes no trace row (it runs before a store exists)."""
    folder = _data_dir() / "setup"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        line = {"at": datetime.now().astimezone().isoformat(timespec="seconds"),
                "profile": profile, "installed": done, "outcome": outcome,
                "seconds": round(time.perf_counter() - started, 1)}  # fmt: skip
        with (folder / "history.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(line) + "\n")
    except OSError:
        pass  # a history line is never worth failing a finished setup


# ------------------------------------------------------------------ what works now
def ready(home: Path, keys: set[str], grant: Any) -> list[tuple[str, str]]:
    """Each part of vesper and its state: "ready", or what to type to add it."""
    import importlib.util

    from vesper.core import installer
    from vesper.core.components import by_name

    def present(*names: str) -> bool:
        return any(installer.state_of(by_name(n), home) in ("installed", "in place")
                   for n in names)  # fmt: skip

    tools = all(present(n) for n in ("embedder", "git", "ripgrep"))
    local = present("llama.cpp-cpu", "llama.cpp-cuda") and present("qwen-q4", "qwen-iq3")
    where = "on the card" if present("llama.cpp-cuda") else "on the CPU"
    hosted = bool(keys & {"gemini_api_key", "groq_api_key"})
    voice = present("voice") and importlib.util.find_spec("faster_whisper") is not None
    return [
        ("Tools (files, documents, search)", "ready" if tools else "run `vesper setup`"),
        ("Local model (no key, nothing leaves)",
         f"ready, {where}" if local else "optional: `vesper setup --local-model`"),
        ("Hosted models (Gemini, Groq)",
         "ready" if hosted else f"add a free key, about a minute: {GEMINI_KEY_PAGE}, then "
         "`vesper secrets set gemini_api_key`"),
        ("Document conversion (LibreOffice)",
         "ready" if present("libreoffice") else "optional: `vesper setup --profile full`"),
        ("Voice (speech to text)",
         "ready" if voice else "optional: `.\\setup.ps1 -Profile full`"),
        ("Google (calendar, mail)",
         "connected" if grant is not None else "optional: `vesper google auth`"),
    ]  # fmt: skip


def _print_status(home: Path) -> None:
    try:
        grant = _grant()
    except Exception:  # noqa: BLE001 - an unreadable grant record is no grant, here
        grant = None
    rows = ready(home, _vault_names(), grant)
    width = max(len(what) for what, _ in rows)
    print("\nWhat works now:")
    for what, state in rows:
        print(f"  {what:<{width}}  {state}")


def _verify(home: Path) -> int:
    from vesper.core import installer
    from vesper.core.components import COMPONENTS

    found = installer.verify(COMPONENTS, home)
    shown = {name: state for name, state in found.items() if state != "missing"}
    if not shown:
        print("Nothing setup installs is here yet: run `vesper setup`.")
        return 0
    width = max(len(name) for name in shown)
    for name, state in shown.items():
        print(f"  {name:<{width}}  {state}")
    changed = [n for n, s in shown.items() if s.startswith("changed")]
    if changed:
        print(f"\n{len(changed)} changed since setup installed them. Move each away (it is "
              "not used while it does not match), then run `vesper setup` again.")  # fmt: skip
        return EXIT_FAILED
    return 0


def _outside() -> int:
    from vesper.core import outside

    found = outside.read()
    if not found:
        print("Nothing of vesper's is outside its folder. Uninstalling is deleting the folder.")
        return 0
    print("Outside vesper's folder (names only; nothing here removes anything):\n")
    for item in found:
        print(f"  {item.what}")
        if item.where:
            print(f"      where:   {item.where}")
        if item.remove:
            print(f"      remove:  {item.remove}")
    print("\nUninstalling is: the commands above, then deleting vesper's folder.")
    return 0
