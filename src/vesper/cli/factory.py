"""``vesper factory`` — vesper writes its own tools from the wish list, and nothing exists until
the owner approves it (2026-10-18, feature 10 of the engineer features;
documents/engineer-features.md section 10).

    vesper factory                      where it stands: Docker, the sandbox image, the groups
    vesper factory setup                fetch the pinned Python image (asks first) and build
                                        the sandbox image from it, offline
    vesper factory gaps [--show]        group the wish list by meaning on this machine; --show
                                        adds each group's keywords and requests (your words)
    vesper factory propose N [--anyway] write a tool for group N: what leaves is shown and
                                        asked first; it is validated in the container
    vesper factory list                 the proposals and where each stands
    vesper factory show P               all of proposal P: what validation found, what to check,
                                        its code, its tests and its spec
    vesper factory approve P            the golden set with and without it, then type its id
    vesper factory reject P             keep it out (its folder to the Recycle Bin)
    vesper factory dismiss N            never propose for group N
    vesper factory rollback ID          take an approved tool out of vesper's tree

Typed at a terminal only: proposing, approving and rolling back refuse without one, and never
happen from words, the page or a voice. "what tools could you write for me" lists the groups and
proposals (``factory.proposals``).
"""

import argparse
import json
import sys
import time
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_FAILED = 1

CHECKLIST = (
    "Does it do what the requests asked, or something next to it?",
    "Does an existing capability already do it?",
    "Is what it writes only new files in its own folder? (vesper's spec says so; read the code)",
    "No network, no other programs, nothing deleted, renamed or moved: read every line",
    "Paths only from its file inputs; errors raised as ValueError with a reason",
    "Do its tests assert what it does, not only that it ran?",
    "Are the anti-examples near enough to keep the requests that are not its own away?",
)


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "factory", help="vesper writes its own tools from the wish list (you approve each)",
        description="Group the wish list, write a tool for a group (validated in the Docker "
        "sandbox), and approve or reject it. Nothing is added to vesper until you approve it.",
    )  # fmt: skip
    sub = parser.add_subparsers(dest="factory_command", metavar="<action>")
    sub.add_parser("setup", help="fetch the pinned image and build the sandbox").set_defaults(
        handler=_setup)  # fmt: skip
    gaps = sub.add_parser("gaps", help="group the wish list by meaning, on this machine")
    gaps.add_argument("--show", action="store_true", help="each group's keywords and requests")
    gaps.add_argument("--days", type=int, metavar="N", help="only the last N days")
    gaps.set_defaults(handler=_gaps)
    propose = sub.add_parser("propose", help="write a tool for a group (asks first)")
    propose.add_argument("group", type=int)
    propose.add_argument(
        "--anyway", action="store_true",
        help="write one even for a near miss of an existing capability",
    )  # fmt: skip
    propose.set_defaults(handler=_propose)
    sub.add_parser("list", help="the proposals").set_defaults(handler=_list)
    show = sub.add_parser("show", help="all of a proposal, to read before approving")
    show.add_argument("proposal", type=int)
    show.set_defaults(handler=_show)
    approve = sub.add_parser("approve", help="approve a proposal (type its id)")
    approve.add_argument("proposal", type=int)
    approve.set_defaults(handler=_approve)
    reject = sub.add_parser("reject", help="keep a proposal out")
    reject.add_argument("proposal", type=int)
    reject.set_defaults(handler=_reject)
    dismiss = sub.add_parser("dismiss", help="never propose for a group")
    dismiss.add_argument("group", type=int)
    dismiss.set_defaults(handler=_dismiss)
    rollback = sub.add_parser("rollback", help="take an approved tool out of vesper's tree")
    rollback.add_argument("capability")
    rollback.set_defaults(handler=_rollback)
    parser.set_defaults(handler=_status)


# ---------------------------------------------------------------------- status and setup
def _status(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.factory import propose, store
    from vesper.safety.sandbox.docker import BASE_TAG, DockerBackend

    backend = DockerBackend()
    reason = backend.unavailable_reason()
    ready = f"ready ({BASE_TAG}, no network, its own folder only)"
    print(f"Sandbox: {ready if reason is None else reason}")
    factory = store.open_if_any(key=store.store_key())
    if factory is None:
        print("Wish-list groups: none looked at yet: vesper factory gaps")
        return 0
    with factory:
        groups, proposals = factory.groups(), factory.proposals()
    found = propose.counts(groups)
    print(f"Wish-list groups: {len(groups)} ({found['ready']} ready for a tool, "
          f"{found['waiting']} waiting for you, {found['closed']} closed by a tool)")  # fmt: skip
    waiting = [p for p in proposals if p.status == store.VALIDATED]
    print(f"Proposals: {len(proposals)} ({len(waiting)} waiting for your review)")
    for proposal in waiting:
        print(f"  {proposal.id}  {proposal.capability_id}: vesper factory show {proposal.id}")
    return 0


def _setup(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.safety.sandbox.docker import BASE_IMAGE, BASE_TAG, DockerBackend

    backend = DockerBackend()
    if backend.docker is None:
        print("Docker Desktop is not installed. The factory validates generated code only in "
              "its sandbox, so it does not run without it.")  # fmt: skip
        return EXIT_FAILED
    version = backend.ask(["version", "--format", "{{.Server.Version}}"])
    if version is None or version.returncode != 0:
        print("Docker Desktop is not running: start it (docker desktop start), then run this "
              "again.")  # fmt: skip
        return EXIT_FAILED
    if not backend.has_base():
        if not _interactive():
            return _needs_terminal("vesper factory setup")
        print(f"The sandbox is built on {BASE_TAG}, pinned by its digest:\n  {BASE_IMAGE}\n"
              "Docker fetches it once from Docker Hub (about 45 MB). Nothing of yours is "
              "sent.")  # fmt: skip
        if not _yes("Go ahead?"):
            print("Nothing fetched.")
            return 0
        try:
            backend.pull_base()
        except RuntimeError as error:
            print(f"Not done: {error}")
            return EXIT_FAILED
    if not backend.available():
        print("Building the sandbox image (offline: the base and vesper's own test packages)...")
        try:
            image = backend.build_image()
        except RuntimeError as error:
            print(f"Not done: {error}")
            return EXIT_FAILED
        print(f"Built {image[:19]}.")
    reason = backend.unavailable_reason()
    if reason is not None:
        print(f"Not ready: {reason}")
        return EXIT_FAILED
    took = _self_test(backend)
    if took is None:
        print("The sandbox started but its self-test failed: see vesper factory for why.")
        return EXIT_FAILED
    print(f"Ready: a container with no network, read-only but for its own folder, started and "
          f"answered in {took:.0f} ms.")  # fmt: skip
    return 0


def _self_test(backend: Any) -> float | None:
    """One container that must find the network gone and everything but its folder read-only."""
    import tempfile
    from pathlib import Path

    from vesper.safety.sandbox import CodeTrust, SandboxRequest, run_in_sandbox

    probe = (
        "import pathlib, socket\n"
        "def run():\n"
        "    found = {}\n"
        "    try:\n"
        "        socket.create_connection(('1.1.1.1', 53), timeout=2)\n"
        "        found['network'] = True\n"
        "    except OSError:\n"
        "        found['network'] = False\n"
        "    try:\n"
        "        pathlib.Path('/etc/vesper-probe').write_text('x')\n"
        "        found['root_writable'] = True\n"
        "    except OSError:\n"
        "        found['root_writable'] = False\n"
        "    return found\n"
    )
    with tempfile.TemporaryDirectory(prefix="vesper-probe-") as scratch:
        (Path(scratch) / "probe.py").write_text(probe, encoding="utf-8")
        started = time.perf_counter()
        result = run_in_sandbox(SandboxRequest(entrypoint="probe:run", params={},
                                               trust=CodeTrust.UNTRUSTED,
                                               code_dir=Path(scratch)), [backend])  # fmt: skip
        took = (time.perf_counter() - started) * 1000
    ok = result.ok and result.value == {"network": False, "root_writable": False}
    return took if ok else None


# ---------------------------------------------------------------------- the wish list
def _gaps(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.factory import gaps, store
    from vesper.memory.sqlite import StoreLockedError
    from vesper.memory.traces import TraceStore

    since = time.time() - args.days * 86400 if args.days else 0.0
    try:
        with TraceStore() as traces:
            rows = traces.unmet_requests(since)
            vectors = traces.vectors_for([row["id"] for row in rows])
            texts = {row["id"]: row["raw_text"] for row in rows}
    except StoreLockedError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    detection = gaps.detect(rows, vectors, embed=_embedder_if_needed(rows, vectors))
    with store.FactoryStore(key=store.store_key()) as factory:
        groups = factory.refresh(detection.groups)
        waiting = {p.group_id: p for p in factory.proposals() if p.status == store.VALIDATED}
    others = (f" ({detection.others} questions and blocked ones left out)"
              if detection.others else "")  # fmt: skip
    print(f"Wish list: {detection.instructions} instruction(s) nothing could do{others}; "
          "grouped by meaning on this machine, nothing sent.")  # fmt: skip
    if detection.without_vector:
        print(f"  {detection.without_vector} had no stored vector and no embedder: left out")
    ready = [g for g in groups if g.status == store.OPEN and gaps.actionable(g)]
    print(f"{len(groups)} group(s), {len(ready)} ready for a tool; {detection.one_offs} asked "
          "once or alone.")  # fmt: skip
    for group in groups:
        print(_group_line(group, waiting.get(group.id)))
        if args.show:
            print(f"      keywords: {', '.join(group.keywords) or '-'}")
            for trace_id in group.trace_ids[:3]:
                text = " ".join(str(texts.get(trace_id, "")).split())
                print(f"      asked: {text[:110]}")
    if not args.show and groups:
        print("Each group's own words: vesper factory gaps --show (they are yours: shown here "
              "only).")  # fmt: skip
    return 0


def _group_line(group: Any, waiting: Any) -> str:
    from vesper.factory import gaps, store

    head = (f"  group {group.id:<3} {group.suggested:<7} {group.requests} request(s), "
            f"{group.conversations} conversation(s)")  # fmt: skip
    if group.status == store.CLOSED:
        return f"{head}  closed by {group.closed_by}"
    if group.status == store.DISMISSED:
        return f"{head}  dismissed"
    if waiting is not None:
        return f"{head}  proposal {waiting.id} waits for you: vesper factory show {waiting.id}"
    why = gaps.why_not(group)
    if why is None:
        return f"{head}  ready: vesper factory propose {group.id}"
    return f"{head}  {why}"


def _embedder_if_needed(rows: list[dict], vectors: dict) -> Any:
    if all(row["id"] in vectors for row in rows):
        return None
    from vesper.cli.capabilities import embedder_factory

    try:
        return embedder_factory().embed
    except SystemExit:
        return None


# ---------------------------------------------------------------------- proposing
def _propose(args: argparse.Namespace) -> int:
    tolerant_stdout()
    if not _interactive():
        return _needs_terminal(f"vesper factory propose {args.group}")
    from vesper.capabilities.registry import Registry, RegistryError, default_cache
    from vesper.cli import secrets as secrets_cli
    from vesper.cli.ask import http_client_factory
    from vesper.cli.capabilities import embedder_factory
    from vesper.core import model_registry
    from vesper.core.cascade import TraceBreaker
    from vesper.core.enums import Tier
    from vesper.core.governor import Governor
    from vesper.core.model_runtime import ModelRuntime
    from vesper.factory import propose, store, validate
    from vesper.memory.sqlite import StoreLockedError
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.secrets import VaultError
    from vesper.safety.sensitivity import EgressGate

    try:
        vault = secrets_cli.vault_factory()
        gate = EgressGate(vault.redactor())
    except VaultError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    embedder = embedder_factory()
    try:
        registry = Registry.load(embedder=embedder, cache=default_cache())
    except RegistryError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    hosted = [c for c in model_registry.ladder() if c.tier is not Tier.LOCAL]
    try:
        with (
            TraceWriter(redactor=gate.redactor) as writer,
            TraceStore(writer.db_path) as traces,
            http_client_factory() as client,
            store.FactoryStore(key=store.store_key()) as factory,
        ):
            runtime = ModelRuntime(
                ladder=hosted, vault=vault, gate=gate, client=client,
                governor=Governor(traces.spend_since),
                breaker=TraceBreaker(traces.recent_provider_attempts),
            )  # fmt: skip
            parent = _row(f"vesper factory propose {args.group}", "factory.propose")
            started = time.perf_counter()
            outcome = propose.propose(
                args.group, factory=factory, traces=traces, registry=registry, runtime=runtime,
                gate=gate, confirm=lambda question: _yes(f"{question}\nGo ahead?"),
                route_factory=lambda candidate: validate.router_for(
                    registry, candidate, embedder=embedder, cache=default_cache()),
                anyway=args.anyway, trace_id=parent.id,
                hosts=model_registry.remote_hosts(hosted),
            )  # fmt: skip
            print(outcome.said)
            if outcome.status not in {"refused"}:
                _trace_proposal(writer, parent, outcome, args.group, started)
    except StoreLockedError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    return 0 if outcome.status in {store.VALIDATED, "declined"} else EXIT_FAILED


def _trace_proposal(writer: Any, parent: Any, outcome: Any, group: int, started: float) -> None:
    from vesper.core.enums import Outcome
    from vesper.core.orchestrator import model_call_records
    from vesper.factory import store
    from vesper.factory.generate import PROMPT_VERSION
    from vesper.memory.traces import TraceRecord

    rows = []
    for number, (call, ms) in enumerate(outcome.calls, start=1):
        rows += model_call_records(parent, executed=f"factory.generate@{PROMPT_VERSION}", call=call,
                                   duration_ms=ms, params={"attempt": number})  # fmt: skip
    report = outcome.report
    if report is not None and report.container_s is not None:
        rows.append(TraceRecord(
            entry_point=parent.entry_point, parent_id=parent.id, session_id=parent.session_id,
            sensitivity=parent.sensitivity, retention_class=parent.retention_class,
            executed="factory.validate", latency_ms_total=round(report.container_s * 1000),
            params_json={"passed": report.passed, "tests": report.tests.get("total"),
                         "mutants": report.mutation.get("total"),
                         "cases": len(report.cases)},  # fmt: skip
        ))  # fmt: skip
    if outcome.status == "declined":
        parent.outcome, parent.outcome_reason = Outcome.DECLINED, "the owner said no: nothing sent"
    elif outcome.status == store.VALIDATED:
        parent.outcome = Outcome.EXECUTED
    else:
        parent.outcome, parent.outcome_reason = Outcome.FAILED, outcome.said[:300]
    parent.latency_ms_total = round((time.perf_counter() - started) * 1000)
    parent.decision_detail = {
        "route_reason": "the owner's command: write a tool for a wish-list group",
        "group": group, "proposal": outcome.proposal_id, "status": outcome.status,
        "attempts": len(outcome.calls),
        "validation": ({"passed": report.passed, "reasons": len(report.reasons)}
                       if report is not None else None),
    }  # fmt: skip
    parent.output_text = json.dumps({"proposal_id": outcome.proposal_id, "group": group,
                                     "status": outcome.status})  # fmt: skip
    writer.submit(parent)
    for row in rows:
        writer.submit(row)


# ---------------------------------------------------------------------- reviewing
def _list(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.factory import store

    factory = store.open_if_any(key=store.store_key())
    if factory is None:
        print("No proposal yet: vesper factory gaps, then vesper factory propose N.")
        return 0
    with factory:
        proposals = factory.proposals()
    if not proposals:
        print("No proposal yet: vesper factory gaps, then vesper factory propose N.")
    for proposal in proposals:
        report = proposal.report or {}
        note = proposal.reason or (_summary(report) if report else "")
        print(f"  {proposal.id:<3} {proposal.status:<11} {proposal.capability_id or '-':<28} "
              f"group {proposal.group_id}  {note[:90]}")  # fmt: skip
    return 0


def _show(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from pathlib import Path

    from vesper.factory import store

    factory = store.open_if_any(key=store.store_key())
    proposal = factory.proposal(args.proposal) if factory is not None else None
    if factory is not None:
        factory.close()
    if proposal is None:
        print(f"There is no proposal {args.proposal}: vesper factory list")
        return EXIT_FAILED
    report = proposal.report or {}
    print(f"Proposal {proposal.id}: {proposal.capability_id or '(no tool)'} for group "
          f"{proposal.group_id}, {proposal.status.lower()}, written by {proposal.model or '?'} "
          f"in {proposal.attempts} attempt(s).")  # fmt: skip
    if report:
        print(f"Validation in the Docker sandbox: {_summary(report)}.")
        for reason in report.get("reasons", []):
            print(f"  not passed: {reason}")
        for survivor in report.get("mutation", {}).get("survivors", []):
            print(f"  its tests missed: line {survivor['line']}, {survivor['change']}")
        for number, case in enumerate(report.get("cases", []), start=1):
            print(f"  request {number}: {_case_line(case)}")
    print("\nBefore you approve, read all of it and check:")
    for item in CHECKLIST:
        print(f"  [ ] {item}")
    folder = Path(proposal.folder)
    for name in ("tool.py", "test_tool.py", "spec.yaml"):
        path = folder / name
        if path.is_file():
            print(f"\n----- {name} " + "-" * max(0, 60 - len(name)))
            print(path.read_text(encoding="utf-8").rstrip())
    if proposal.status == store.VALIDATED:
        print(f"\nApprove it: vesper factory approve {proposal.id}   Keep it out: vesper factory "
              f"reject {proposal.id}")  # fmt: skip
    return 0


def _approve(args: argparse.Namespace) -> int:
    tolerant_stdout()
    if not _interactive():
        return _needs_terminal(f"vesper factory approve {args.proposal}")
    from vesper.capabilities.registry import Registry, RegistryError, default_cache
    from vesper.cli.capabilities import embedder_factory
    from vesper.factory import approve, store
    from vesper.memory.traces import TraceWriter

    embedder = embedder_factory()
    try:
        registry = Registry.load(embedder=embedder, cache=default_cache())
    except RegistryError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILED
    print("Running the golden set with and without it (a minute or so)...")
    started = time.perf_counter()
    with store.FactoryStore(key=store.store_key()) as factory:
        outcome = approve.approve(
            args.proposal, factory=factory, registry=registry,
            delta=lambda candidate: approve.golden_delta(candidate, registry, embedder),
            typed=input,
        )  # fmt: skip
    delta = outcome.eval_delta
    if delta:
        print(f"Golden set: routing {delta['routing_before']:.1%} without it, "
              f"{delta['routing_after']:.1%} with it; newly wrong: "
              f"{', '.join(delta['newly_wrong']) or 'none'}.")  # fmt: skip
    print(outcome.said)
    with TraceWriter() as writer:
        row = _row(f"vesper factory approve {args.proposal}", "factory.approve")
        _finish_row(row, outcome.approved, outcome.said, started,
                    {"proposal": args.proposal, "eval_delta": {
                        k: delta.get(k) for k in ("routing_before", "routing_after",
                                                  "false_dispatch_before", "false_dispatch_after")
                    } if delta else None},
                    {"proposal_id": args.proposal, "approved": outcome.approved})  # fmt: skip
        writer.submit(row)
    return 0 if outcome.approved else EXIT_FAILED


def _reject(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from pathlib import Path

    from vesper.factory import store

    with store.FactoryStore(key=store.store_key()) as factory:
        proposal = factory.proposal(args.proposal)
        if proposal is None or proposal.status in {store.APPROVED, store.REJECTED}:
            print(f"Proposal {args.proposal} is not one to reject"
                  + (f" ({proposal.status.lower()})" if proposal else "") + ".")  # fmt: skip
            return EXIT_FAILED
        factory.update_proposal(proposal.id, status=store.REJECTED)
        if not [p for p in factory.proposals(proposal.group_id)
                if p.status in {store.WRITTEN, store.VALIDATED}]:  # fmt: skip
            factory.set_status(proposal.group_id, store.OPEN)
    if Path(proposal.folder).exists():
        from send2trash import send2trash

        send2trash(proposal.folder)
    print(f"Proposal {proposal.id} is kept out; its files are in the Recycle Bin. Its group "
          "can be proposed for again, or dismissed: vesper factory dismiss "
          f"{proposal.group_id}")  # fmt: skip
    return 0


def _dismiss(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.factory import store

    with store.FactoryStore(key=store.store_key()) as factory:
        if factory.group(args.group) is None:
            print(f"There is no group {args.group}: vesper factory gaps")
            return EXIT_FAILED
        factory.set_status(args.group, store.DISMISSED)
    print(f"Group {args.group} is dismissed: no tool will be proposed for it.")
    return 0


def _rollback(args: argparse.Namespace) -> int:
    tolerant_stdout()
    if not _interactive():
        return _needs_terminal(f"vesper factory rollback {args.capability}")
    from vesper.factory import approve, store
    from vesper.memory.traces import TraceWriter

    if not _yes(f"Take {args.capability} out of vesper's tree (its files kept under "
                "manifests/capabilities/.versions)?"):  # fmt: skip
        print("Nothing changed.")
        return 0
    started = time.perf_counter()
    with store.FactoryStore(key=store.store_key()) as factory:
        outcome = approve.rollback(args.capability, factory=factory)
    print(outcome.said)
    with TraceWriter() as writer:
        row = _row(f"vesper factory rollback {args.capability}", "factory.rollback")
        _finish_row(row, outcome.approved, outcome.said, started, {"moved": len(outcome.written)},
                    {"capability": args.capability, "rolled_back": outcome.approved})  # fmt: skip
        writer.submit(row)
    return 0 if outcome.approved else EXIT_FAILED


# ---------------------------------------------------------------------- helpers
def _row(text: str, executed: str) -> Any:
    from vesper.core.enums import ResolutionPath, RetentionClass, Route, Sensitivity
    from vesper.core.enums import SideEffectLevel as Level
    from vesper.memory.traces import TraceRecord

    proposing = executed == "factory.propose"  # a model writes; approve and rollback change
    return TraceRecord(  # vesper's own tree, as the owner typed
        entry_point="cli", raw_text=text, resolution_path=ResolutionPath.NONE, propensity=1.0,
        executed=executed, route=Route.MODEL if proposing else Route.ACTION,
        side_effect_level=Level.NETWORK if proposing else Level.FILESYSTEM_WRITE,
        sensitivity=Sensitivity.NORMAL, retention_class=RetentionClass.NORMAL,
    )  # fmt: skip


def _finish_row(row: Any, done: bool, said: str, started: float, detail: dict,
                output: dict) -> None:  # fmt: skip
    from vesper.core.enums import Outcome

    row.outcome = Outcome.EXECUTED if done else Outcome.DECLINED
    row.outcome_reason = None if done else said[:300]
    row.latency_ms_total = round((time.perf_counter() - started) * 1000)
    row.decision_detail = {"route_reason": "the owner's command", **detail}
    row.output_text = json.dumps(output)


def _summary(report: dict) -> str:
    tests = report.get("tests", {})
    parts = [f"tests {tests.get('passed', 0)} of {tests.get('total', 0)}"]
    mutation = report.get("mutation", {})
    if mutation.get("total"):
        parts.append(f"mutants caught {mutation.get('killed')} of {mutation.get('total')}")
    cases = report.get("cases", [])
    parts.append(f"{sum(1 for c in cases if c.get('reached'))} of {len(cases)} requests reach it")
    ran = [c for c in cases if c.get("ran")]
    if ran:
        parts.append(f"{sum(1 for c in ran if c.get('answered'))} of {len(ran)} ran and answered")
    return ", ".join(parts)


def _case_line(case: dict) -> str:
    parts = [f"{'reaches it' if case.get('reached') else 'does not reach it'} "
             f"({case.get('verdict')}, top {case.get('top')} {case.get('score')})"]  # fmt: skip
    if not case.get("filled"):
        parts.append(f"not runnable now (no {', '.join(case.get('missing', [])) or 'value'} in "
                     "its words that is still here)")  # fmt: skip
    elif case.get("ran"):
        parts.append("answered as its spec says" if case.get("answered")
                     else f"did not answer: {case.get('error', '?')}")  # fmt: skip
    return "; ".join(parts)


def _interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _needs_terminal(command: str) -> int:
    print(f"Typed by you at a terminal only: run {command} in PowerShell or the VS Code terminal.")
    return EXIT_FAILED


def _yes(question: str) -> bool:
    try:
        return input(f"{question} [y/N] ").strip().lower() in {"y", "yes"}
    except EOFError:
        return False
