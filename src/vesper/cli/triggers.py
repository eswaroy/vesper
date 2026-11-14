"""``vesper triggers`` — the ambient layer (plan section 7; trigger-authoring skill).

    vesper triggers                      every trigger: source, state, autonomy, last run
    vesper triggers check                validate the specs against the registry
    vesper triggers show ID              one trigger and its recent runs
    vesper triggers dry-run ID [--path P]  what it would do for an event, as a dry run
    vesper triggers enable ID [--path P] / disable ID
    vesper triggers pause / resume       the global kill switch (works even if a bus is stuck)
    vesper triggers promote ID / demote ID   one step on NOTIFY_ONLY -> CONFIRM -> AUTO
    vesper triggers approve RUN          do what a CONFIRM trigger proposed (asks first, as typed)
    vesper triggers runs [--last 7d]     what fired, and what was filtered, paused or limited
    vesper triggers run                  run the enabled triggers here until Ctrl+C
    vesper triggers schedule-command ID  the Task Scheduler command for a schedule (not run)

Every trigger starts disabled and NOTIFY_ONLY. Enabling one that watches a folder or listens
is the owner's decision; promotion needs evidence (``triggers/promotion.py``, the one rule the
``triggers.promote`` capability reads too) and AUTO is refused for
anything IRREVERSIBLE or ALWAYS_CONFIRM, at load and at every firing.
"""

import argparse
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_FAILED = 1


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "triggers",
        help="ambient triggers: list, check, enable, pause, promote, approve, run",
        description="Triggers act on events (a new file, a schedule, a hotkey, a webhook). "
        "Every trigger starts disabled and NOTIFY_ONLY.",
    )
    parser.add_argument(
        "action",
        nargs="?",
        choices=(
            "check",
            "show",
            "dry-run",
            "enable",
            "disable",
            "pause",
            "resume",
            "promote",
            "demote",
            "approve",
            "runs",
            "run",
            "schedule-command",
        ),  # fmt: skip
    )
    parser.add_argument("target", nargs="?", help="a trigger id, or a run id for approve")
    parser.add_argument("--path", help="the folder or file (enable, dry-run)")
    parser.add_argument("--last", metavar="WINDOW", help="runs in 7d, 24h, ... (runs)")
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.triggers.spec import load_triggers
    from vesper.triggers.store import TriggerStore

    store = TriggerStore()
    specs, problems = load_triggers()
    by_id = {spec.id: spec for spec in specs}
    action = args.action
    if action == "pause":
        store.pause()
        print("Paused: no trigger fires until `vesper triggers resume`.")
        return 0
    if action == "resume":
        print("Resumed." if store.resume() else "Triggers were not paused.")
        return 0
    if problems:
        print("The trigger specs cannot be used:")
        for problem in problems:
            print(f"  - {problem}")
        return EXIT_FAILED
    if action is None:
        return _list(specs, store)
    if action == "runs":
        return _runs(store, args.last)
    if action == "check":
        return _check(specs)
    if action in ("run",):
        return _run_bus()
    if action == "approve":
        return _approve(store, by_id, args.target)
    spec = by_id.get(args.target or "")
    if spec is None:
        print(f"No trigger {args.target!r}. `vesper triggers` lists them.")
        return 2
    if action == "show":
        return _show(spec, store)
    if action == "enable":
        return _enable(spec, store, args.path)
    if action == "disable":
        store.set_state(spec.id, enabled=False)
        print(f"{spec.id} disabled.")
        return 0
    if action in ("promote", "demote"):
        return _promote(spec, store, up=action == "promote")
    if action == "dry-run":
        return _dry_run(spec, args.path)
    if action == "schedule-command":
        return _schedule_command(spec)
    return 2


# ------------------------------------------------------------------ listing and checking
def _list(specs: list[Any], store: Any) -> int:
    if store.paused():
        print("PAUSED: nothing fires (vesper triggers resume)\n")
    print(f"{'trigger':26} {'source':10} {'state':9} {'autonomy':11} last run")
    for spec in specs:
        state = store.state(spec.id)
        if spec.planned:
            status = "planned"
        else:
            enabled = spec.enabled if state.enabled is None else state.enabled
            status = "enabled" if enabled else "disabled"
        runs = store.runs(spec.id, limit=1)
        last = f"{_when(runs[0]['ts'])} {runs[0]['outcome']}" if runs else "-"
        print(f"{spec.id:26} {spec.source:10} {status:9} "
              f"{state.autonomy or spec.autonomy:11} {last}")  # fmt: skip
        if spec.planned:
            print(f"{'':26} ({spec.planned_reason})")
    return 0


def _check(specs: list[Any]) -> int:
    from vesper.triggers.spec import check_against

    registry = _registry()
    problems = [p for spec in specs for p in check_against(spec, registry)]
    for problem in problems:
        print(f"  - {problem}")
    active = sum(1 for spec in specs if not spec.planned)
    print(f"{len(specs)} trigger spec(s): {active} active, {len(specs) - active} planned; "
          + ("valid." if not problems else f"{len(problems)} problem(s)."))  # fmt: skip
    return EXIT_FAILED if problems else 0


def _action_name(action: Any) -> str:
    if action.capability:
        return action.capability
    if action.maintenance:
        return f"maintenance.{action.maintenance}"
    return f"ui.{action.ui}"


def _show(spec: Any, store: Any) -> int:
    state = store.state(spec.id)
    print(f"{spec.id}: {spec.description}")
    print(f"  source      {spec.source} {dict(spec.config)}")
    print(f"  action      {_action_name(spec.action)}"
          f"  ({spec.action.request!r})")  # fmt: skip
    print(f"  autonomy    {state.autonomy or spec.autonomy} (spec {spec.autonomy})")
    print(f"  limits      {spec.rate_limit.max_per_hour}/hour, {spec.rate_limit.max_per_day}/day;"
          f" loop depth {spec.loop_guard.max_depth}, self-writes ignored: "
          f"{spec.loop_guard.ignore_self_writes}")  # fmt: skip
    if state.path:
        print(f"  folder      {state.path}")
    if spec.planned:
        print(f"  planned     {spec.planned_reason}")
    for run in store.runs(spec.id, limit=10):
        trace = (run["trace_id"] or "")[:8]
        print(f"  {_when(run['ts'])}  {run['outcome']:13} {run['autonomy'] or '-':11} {trace}")
    return 0


def _runs(store: Any, last: str | None) -> int:
    from collections import Counter

    from vesper.memory.explorer import parse_window

    since = time.time() - parse_window(last) if last else 0.0
    runs = store.runs(since=since, limit=10_000)
    if not runs:
        print("No trigger has seen an event in that window.")
        return 0
    counts = Counter((run["trigger_id"], run["outcome"]) for run in runs)
    for (trigger_id, outcome), n in sorted(counts.items()):
        print(f"  {trigger_id:26} {outcome:14} {n:>5}")
    if any(run["outcome"] == "proposed" for run in runs):
        print()
        _print_proposals(store)
    return 0


# ------------------------------------------------------------------ changing state
def _enable(spec: Any, store: Any, path: str | None) -> int:
    from vesper.triggers.watchers import WatchRefused, watchable

    if spec.planned:
        print(f"{spec.id} is planned, not built: {spec.planned_reason}.")
        return 2
    if spec.source.value == "FILE_WATCH":
        folder = path or (None if spec.config["path"] == "ask" else _folder(spec, store))
        if folder is None:
            print(f"{spec.id} watches a folder you choose: vesper triggers enable {spec.id} "
                  "--path <folder>")  # fmt: skip
            return 2
        try:
            resolved = watchable(Path(folder))
        except WatchRefused as error:
            print(error)
            return 2
        store.set_state(spec.id, enabled=True, path=str(resolved))
        print(f"{spec.id} enabled on {resolved}, {store.state(spec.id).autonomy or spec.autonomy}.")
    else:
        store.set_state(spec.id, enabled=True)
        print(f"{spec.id} enabled, {store.state(spec.id).autonomy or spec.autonomy}.")
    print("It fires while vesper runs (the prompt, or vesper triggers run).")
    return 0


def _promote(spec: Any, store: Any, *, up: bool) -> int:
    from vesper.triggers.spec import LADDER, Autonomy, check_against

    current = Autonomy(store.state(spec.id).autonomy or spec.autonomy)
    index = LADDER.index(current)
    if not up:
        if index == 0:
            print(f"{spec.id} is already NOTIFY_ONLY.")
            return 0
        store.set_state(spec.id, autonomy=str(LADDER[index - 1]))
        print(f"{spec.id}: {current} -> {LADDER[index - 1]}.")
        return 0
    if index == len(LADDER) - 1:
        print(f"{spec.id} is already AUTO.")
        return 0
    target = LADDER[index + 1]
    if spec.action.ui:
        print(f"{spec.id} opens a window for you and runs nothing itself: there is nothing to "
              "promote (what you ask for in it passes the gate with you there).")  # fmt: skip
        return 0
    from vesper.triggers import promotion

    evidence = promotion.record(spec.id, store, current).refusal()  # needs no model loaded
    if evidence:
        print(f"Not promoted: {evidence}.")
        return 2
    refused = check_against(spec, _registry(), target)
    if refused:
        print("\n".join(f"Not promoted: {problem}" for problem in refused))
        return 2
    store.set_state(spec.id, autonomy=str(target))
    print(f"{spec.id}: {current} -> {target}. Any undo or refusal is a reason to demote it.")
    return 0


# ------------------------------------------------------------------ firing
@dataclass(slots=True)
class _Context:
    """What a maintenance report needs (triggers/maintenance.py)."""

    store_path: Path
    store_key: Any
    embedder: Any
    vector_cache: Any
    writer: Any = None


def make_fire(session: Any, *, journal_dir: Path | None = None, ui: Any = None) -> Any:
    """The bus's ``fire``: the request path for a capability, or a report, traced either way.

    ``ui`` maps a ``ui`` action (``triggers/spec.UI_ACTIONS``) to what opens it; only the tray
    passes one. A window opened for the person writes no trace row: the requests made in it do.

    Called on a watcher's or the scheduler's thread, so every call opens its own trace-store
    connection and undo journal (a connection never crosses threads).
    """
    from vesper.core.enums import Outcome, ResolutionPath, Route, SideEffectLevel, Tier
    from vesper.core.orchestrator import Preset, run_request
    from vesper.memory.traces import TraceRecord
    from vesper.safety.undo import UndoJournal
    from vesper.triggers.bus import Fired
    from vesper.triggers.spec import Autonomy, render

    def fire(spec: Any, event: Any, level: Any, depth: int) -> Any:
        data = dict(event.data)
        text = render(spec.action.request, data)
        detail = {"id": spec.id, "event": event.kind, "depth": depth, "autonomy": str(level)}
        if spec.action.maintenance:
            return _report(spec, text, detail)
        if spec.action.ui:
            opener = (ui or {}).get(spec.action.ui)
            if opener is None:
                return Fired(None, "failed", f"nothing here opens {spec.action.ui}")
            opener(spec, event)
            return Fired(None, "opened", f"opened {spec.action.ui}")
        capability = session.registry.by_id[spec.action.capability]
        params = {name: render(value, data) for name, value in spec.action.params.items()}
        store = session.store.another()
        journal = UndoJournal(journal_dir or session.journal.directory)
        try:
            outcome = run_request(
                text, registry=session.registry, embedder=session.embedder,
                executor=session.executor, writer=session.writer, store=store,
                gate=session.gate, dry_run=level is not Autonomy.AUTO, journal=journal,
                confirm=None, pre_approved=level is Autonomy.AUTO,
                entry_point=f"trigger:{spec.id}", jobs=getattr(session, "jobs", None),
                preset=Preset(capability, params, f"trigger {spec.id} fired ({event.kind})",
                              detail),
            )  # fmt: skip
        finally:
            journal.close()
            store.close()
        name = Path(str(data.get("path", ""))).name or event.kind
        if level is Autonomy.AUTO:
            summary = f"{capability.id} on {name}: {outcome.status}"
        elif (
            str(capability.capability_class) == "ACTION"
            and outcome.gate is not None
            and outcome.gate.writes
        ):  # the exact change an ACTION would make (a tool only writes into data/runs)
            summary = f"vesper would {outcome.gate.writes[0]}; nothing was changed."
        else:
            summary = f"vesper would run {capability.id} on {name}; nothing was changed."
        return Fired(outcome.trace_id, outcome.status, summary)

    def _report(spec: Any, text: str, detail: dict) -> Any:
        from vesper.cli.store import store_key
        from vesper.triggers import maintenance

        started = time.perf_counter()
        path = session.writer.db_path
        context = _Context(path, store_key(path), session.embedder, None, session.writer)
        record = TraceRecord(
            entry_point=f"trigger:{spec.id}", raw_text=text, sensitivity="NORMAL",
            retention_class="NORMAL", resolution_path=ResolutionPath.TRIGGER, propensity=1.0,
            route=Route.TOOL, executed=f"maintenance.{spec.action.maintenance}", tier=Tier.TOOL,
            side_effect_level=SideEffectLevel.FILESYSTEM_READ,
            decision_detail={"route_reason": f"trigger {spec.id}: vesper's own report",
                             "trigger": detail},
        )  # fmt: skip
        attention_source = spec.action.maintenance.startswith("attention_")
        if attention_source:
            record.sensitivity = record.retention_class = "HIGH"
            record.side_effect_level = (
                SideEffectLevel.FILESYSTEM_READ
                if spec.action.maintenance == "attention_datasets"
                else SideEffectLevel.NETWORK
            )
        try:
            line, facts = maintenance.run(spec.action.maintenance, context)
            record.outcome, record.output_text, record.params_json = Outcome.EXECUTED, line, facts
            status = "executed"
        except Exception as error:
            line = type(error).__name__ if attention_source else f"{type(error).__name__}: {error}"
            record.outcome, record.error, status = Outcome.FAILED, line, "failed"
        record.latency_ms_total = round((time.perf_counter() - started) * 1000)
        session.writer.submit(record)
        return Fired(record.id, status, line, notify=not attention_source or status == "failed")

    return fire


@dataclass(slots=True)
class Ambient:
    """What ``start_triggers`` started, so it can all be stopped."""

    bus: Any
    watchers: list[Any]
    scheduler: Any
    webhook: Any
    skipped: list[str]
    attention: Any = None
    hold: Any = None  # triggers/owner.Hold: this process runs the schedules and watchers

    @property
    def owner(self) -> bool:
        """Whether this process runs the schedules, watchers and webhooks (one vesper does)."""
        return self.hold is not None

    def stop(self) -> None:
        if self.attention is not None:
            self.attention.stop()
        for watcher in self.watchers:
            watcher.stop(timeout=2.0)
        if self.scheduler is not None:
            self.scheduler.stop(timeout=2.0)
        if self.webhook is not None:
            self.webhook.stop()
        if self.hold is not None:  # last: the next vesper to start may take the triggers
            self.hold.release()
            self.hold = None


def start_triggers(
    session: Any,
    *,
    notify: Any = None,
    webhooks: bool = False,
    hotkeys: Any = None,
    ui: Any = None,
) -> Ambient | None:
    """Start the sources of every enabled trigger. None when the specs are unusable (fail
    closed: a half-loaded set would be a trigger without its guards).

    ``hotkeys`` (``triggers/hotkeys.HotkeyListener``) registers the enabled HOTKEY triggers;
    only the tray passes one, with ``ui`` for what a hotkey opens.
    """
    from vesper.core.attention import shared
    from vesper.core.notify import toast
    from vesper.triggers import owner
    from vesper.triggers.bus import Event, TriggerBus
    from vesper.triggers.scheduler import Scheduler
    from vesper.triggers.spec import Source, check_against, load_triggers
    from vesper.triggers.store import TriggerStore
    from vesper.triggers.watchers import FolderWatcher, WatchRefused, journal_writer, watchable

    specs, problems = load_triggers()
    problems += [p for spec in specs for p in check_against(spec, session.registry)]
    if problems:
        return None
    store = TriggerStore()
    # One hub per process: the tray runs its alarms on the same one (core/attention.shared).
    # Every front door's session has a writer; a bare one (a test's) keeps the bus's own notify.
    writer = getattr(session, "writer", None)
    attention = shared(writer, toast=notify or toast) if writer is not None else None

    def attention_notice(title, body):
        if attention is None:
            (notify or toast)(title, body)
        else:  # a refusal is the hub's own trace (queue_full); the bus thread never stops
            attention.legacy("trigger", title, body)

    bus = TriggerBus(
        specs, store, make_fire(session, ui=ui), notify=attention_notice,
        self_write=journal_writer(session.journal.directory / "journal.sqlite"),
        registry=session.registry,
    )  # fmt: skip
    watchers, schedules, skipped, webhook = [], {}, [], None
    webhook_ids: set[str] = set()
    ports: set[int] = set()
    # One vesper at a time runs what would otherwise fire twice (triggers/owner.py); a hotkey
    # is Windows' to give to one process, so the tray registers its own either way.
    hold = owner.take(store.directory)
    for spec in bus.specs.values():
        if not bus.enabled(spec):
            continue
        if hold is None and spec.source is not Source.HOTKEY:
            skipped.append(f"{spec.id}: {owner.HELD_ELSEWHERE}")
            continue
        if spec.source is Source.FILE_WATCH:
            folder = _folder(spec, store)
            try:
                resolved = watchable(Path(folder)) if folder else None
            except WatchRefused as error:
                skipped.append(f"{spec.id}: {error}")
                continue
            if resolved is None:
                skipped.append(f"{spec.id}: no folder (vesper triggers enable {spec.id} --path)")
                continue

            def on_file(path: Path, trigger_id: str = spec.id) -> None:
                bus.handle(Event(trigger_id, "created", {
                    "path": str(path), "name": path.name, "folder": str(path.parent),
                    "time": time.strftime("%Y-%m-%d %H:%M"),
                }))  # fmt: skip

            watchers.append(FolderWatcher(
                resolved, list(spec.config["patterns"]), on_file,
                debounce_ms=int(spec.config.get("debounce_ms", 3000)),
                ignore_if_locked=bool(spec.config.get("ignore_if_locked", True)),
            ).start())  # fmt: skip
        elif spec.source is Source.SCHEDULE:
            schedules[spec.id] = spec.config["at"]
        elif spec.source is Source.WEBHOOK:
            if not webhooks:
                skipped.append(f"{spec.id}: webhooks start with `vesper triggers run` only")
                continue
            webhook_ids.add(spec.id)
            ports.add(int(spec.config.get("port", 8765)))
        elif spec.source is Source.HOTKEY:
            if hotkeys is None:
                skipped.append(f"{spec.id}: hotkeys are registered by `vesper tray` only")
                continue

            def on_key(trigger_id: str = spec.id) -> None:
                bus.handle(Event(trigger_id, "hotkey", {"time": time.strftime("%Y-%m-%d %H:%M")}))

            problem = hotkeys.add(str(spec.config["keys"]), on_key)
            if problem:
                skipped.append(f"{spec.id}: {problem}")
    scheduler = None
    if schedules:
        scheduler = Scheduler(schedules, store, lambda trigger_id: bus.handle(
            Event(trigger_id, "schedule", {"time": time.strftime("%Y-%m-%d %H:%M")})
        )).start()  # fmt: skip
    if webhook_ids:
        webhook = _start_webhook(session, bus, webhook_ids, ports, skipped)
    return Ambient(bus, watchers, scheduler, webhook, skipped, attention, hold)


def _start_webhook(session: Any, bus: Any, ids: set[str], ports: set[int], skipped: list) -> Any:
    """One 127.0.0.1 listener for the enabled WEBHOOK triggers; needs ``webhook_token``."""
    from vesper.triggers.bus import Event
    from vesper.triggers.webhook import WebhookServer

    if len(ports) != 1:
        skipped.append(f"webhooks: {sorted(ids)} name different ports; use one")
        return None
    try:
        token = session.vault.require(["webhook_token"])["webhook_token"].reveal()
    except Exception:
        skipped.append("webhooks: no webhook_token (vesper secrets set webhook_token)")
        return None

    def on_event(trigger_id: str, data: dict) -> str:
        if data.get("path"):
            target = Path(data["path"])
            data = {"path": str(target), "name": target.name, "folder": str(target.parent)}
        return bus.handle(Event(trigger_id, "webhook", data))

    return WebhookServer(ports.pop(), ids, token, on_event).start()


def _run_bus() -> int:
    from vesper.cli.session import SessionError, open_session

    try:
        with open_session("cli") as session:
            ambient = start_triggers(session, webhooks=True)
            if ambient is None:
                print("The trigger specs cannot be used: vesper triggers check says why.")
                return EXIT_FAILED
            for line in ambient.skipped:
                print(f"  skipped {line}")
            print(f"Watching {len(ambient.watchers)} folder(s), "
                  f"{len(ambient.scheduler.schedules) if ambient.scheduler else 0} schedule(s). "
                  "Ctrl+C stops.")  # fmt: skip
            try:
                while True:
                    time.sleep(1.0)
            except KeyboardInterrupt:
                print("\nStopped.")
            finally:
                ambient.stop()
    except SessionError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    return 0


def _dry_run(spec: Any, path: str | None) -> int:
    """What the trigger would do for one event: the whole bus path, forced to NOTIFY_ONLY
    semantics (a dry run through the request path), recorded like any firing."""
    from vesper.cli.session import SessionError, open_session
    from vesper.triggers.bus import Event
    from vesper.triggers.spec import Autonomy

    data: dict[str, Any] = {"time": time.strftime("%Y-%m-%d %H:%M")}
    if path:
        target = Path(path).expanduser().resolve()
        data |= {"path": str(target), "name": target.name, "folder": str(target.parent)}
    try:
        with open_session("cli") as session:
            fired = make_fire(session)(spec, Event(spec.id, "manual", data),
                                       Autonomy.NOTIFY_ONLY, 0)  # fmt: skip
    except SessionError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    print(fired.summary)
    print(f"[trace {(fired.trace_id or '')[:8]}: vesper trace {(fired.trace_id or '')[:8]}]")
    return 0


def _print_proposals(store: Any, *, usage: bool = False) -> int:
    """The proposals waiting for a yes, with the id ``approve`` takes (newest first)."""
    waiting = [r for r in store.runs(limit=10_000) if r["outcome"] == "proposed"]
    if usage:
        print("Usage: vesper triggers approve <run id>")
    if not waiting:
        print("No proposal is waiting. A trigger proposes only once promoted to CONFIRM "
              "(vesper triggers show <id> says its level).")  # fmt: skip
        return 0 if not usage else 2
    print("Waiting for your yes (vesper triggers approve <id>):")
    for run in waiting:
        when = time.strftime("%a %H:%M", time.localtime(run["ts"]))
        name = (run.get("event") or {}).get("name") or "-"
        print(f"  {run['id'][:8]}  {when}  {run['trigger_id']:22} {name}")
    return 0 if not usage else 2


def _approve(store: Any, by_id: dict[str, Any], prefix: str | None) -> int:
    """Do what a CONFIRM trigger proposed: the request path at this terminal, asking first."""
    from vesper.cli.request import AskToConfirm, _report
    from vesper.cli.session import SessionError, open_session
    from vesper.core.orchestrator import Preset, run_request
    from vesper.triggers.spec import render

    if not prefix:
        return _print_proposals(store, usage=True)
    if len(prefix) < 4:
        print(f"{prefix!r} is too short: give at least 4 characters of the run id.")
        return _print_proposals(store) or 2
    try:
        run = store.run(prefix)
    except ValueError as error:  # two runs share it: never pick one
        print(f"{error}; give more characters.")
        return 2
    if run is None or run["outcome"] != "proposed":
        print(f"No open proposal starts with {prefix}.")
        _print_proposals(store)
        return 1
    spec = by_id.get(run["trigger_id"])
    if spec is None or spec.action.capability is None:
        print(f"{run['trigger_id']} no longer proposes anything that can run.")
        return 1
    event = run["event"]
    try:
        with open_session("cli") as session:
            capability = session.registry.by_id[spec.action.capability]
            params = {n: render(v, event) for n, v in spec.action.params.items()}
            outcome = run_request(
                render(spec.action.request, event), registry=session.registry,
                embedder=session.embedder, executor=session.executor, writer=session.writer,
                store=session.store, gate=session.gate, journal=session.journal,
                confirm=AskToConfirm(), entry_point=f"trigger:{spec.id}",
                surface="terminal",  # the person approving is at this keyboard
                jobs=session.jobs,
                preset=Preset(capability, params, f"trigger {spec.id}: approved by the person",
                              {"id": spec.id, "event": event.get("kind"), "approved": run["id"]}),
            )  # fmt: skip
            store.mark(run["id"], "approved" if outcome.status != "declined" else "declined",
                       outcome.trace_id)  # fmt: skip
    except SessionError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    return _report(outcome, argparse.Namespace(dry_run=False, out=None, yes=False, text=[]))


def _schedule_command(spec: Any) -> int:
    from vesper.triggers.scheduler import schtasks_command

    if spec.source.value != "SCHEDULE":
        print(f"{spec.id} is not a schedule.")
        return 2
    exe = str(Path(sys.executable).with_name("vesper.exe"))
    print("To run it even when vesper is not up, the owner may register this (vesper does not):")
    print("  " + " ".join(schtasks_command(spec.id, spec.config["at"], exe)))
    return 0


# ------------------------------------------------------------------ helpers
def _folder(spec: Any, store: Any) -> str | None:
    """The watched folder (``triggers/watchers.folder_for``: the one rule for it)."""
    from vesper.triggers.watchers import folder_for

    return folder_for(spec, store)


def _registry() -> Any:
    from vesper.capabilities.registry import Registry, default_cache
    from vesper.cli.capabilities import embedder_factory

    return Registry.load(embedder=embedder_factory(), cache=default_cache())


def _when(ts: float) -> str:
    from datetime import datetime

    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
