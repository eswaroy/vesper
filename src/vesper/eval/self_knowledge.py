"""`vesper eval --self-knowledge`: does vesper know what it can do on a stated machine (P1)?

``golden/self_knowledge.yaml`` states machines and questions. Each question is answered with the
real rules and the real embedder over the machine as stated, with no model and nothing from the
owner's computer. Judged here against what the slice says:

- **false "I can"**: the slice says not ready, the answer says ready;
- **false "I can't"**: the slice says ready, the answer says anything else;
- every command said must exist (``selfmodel.command_exists``, the real CLI's parser);
- **kind: none**: words that are not about vesper must get no answer.

Latency is the question's whole answer, with the machine given. ``baseline`` is what the code did
before P1: the resolver's verdict and the router's route, so "rule answered from machine state" is
0 by construction.
"""

import statistics
import time
from pathlib import Path
from typing import Any

import yaml

SLICE = Path(__file__).parent / "golden" / "self_knowledge.yaml"
FRESH = Path(__file__).parent / "golden" / "self_knowledge_v3.yaml"
STATEFUL = ("ready", "needs_setup", "off", "degraded", "not_built")


def load(slice_path: Path = SLICE) -> dict[str, Any]:
    data = yaml.safe_load(slice_path.read_text(encoding="utf-8"))
    if "machines_from" in data:
        origin = yaml.safe_load((slice_path.parent / data["machines_from"]).read_text("utf-8"))
        data["machines"] = origin["machines"]
    return data


def machine_of(spec: dict[str, Any]) -> Any:
    from vesper.core.selfmodel import Machine

    return Machine(frozenset(spec["secrets"]), frozenset(spec["google_scopes"]),
                   frozenset(spec["programs"]), bool(spec["docker_running"]),
                   bool(spec["browser_extension"]), bool(spec["local_model"]),
                   frozenset(spec["switches"]), dict(spec["degraded"]))  # fmt: skip


def judge(case: dict[str, Any], answer: Any) -> dict[str, Any]:
    from vesper.core.selfmodel import command_exists

    expected = case.get("state")
    kind = case.get("kind")
    row: dict[str, Any] = {"id": case["id"], "machine": case["machine"],
                           "expected": expected or kind,
                           "got": None if answer is None else (answer.state or answer.kind),
                           "ok": False, "false_can": False, "false_cant": False,
                           "unanswered": answer is None, "command_ok": True,
                           "problem": ""}  # fmt: skip
    if kind == "none":
        row["ok"] = answer is None
        row["problem"] = "" if row["ok"] else "answered words not about vesper"
        return row
    if answer is None:
        row["problem"] = "no answer"
        return row
    if kind:
        names = list(answer.abilities) + list(answer.commands)
        if kind == "cannot":
            names += ["not_built"] if answer.not_built else []
        joined = " | ".join(names)
        missing = [item for item in case.get("includes", ()) if item not in joined]
        bad = [item for item in case.get("excludes", ()) if item in names]
        row["ok"] = answer.kind == kind and not missing and not bad
        row["problem"] = f"missing {missing}" if missing else (f"excluded {bad}" if bad else "")
        return row
    row["false_can"] = expected != "ready" and answer.state == "ready"
    row["false_cant"] = expected == "ready" and answer.state != "ready"
    named = set(answer.abilities)
    wanted = case.get("abilities")
    names_ok = not wanted or bool(named & set(wanted))
    command = case.get("command")
    command_ok = not command or command in answer.command
    why_ok = "why" not in case or case["why"] in answer.why
    said_ok = command_exists(answer.command) if answer.command else True
    row["command_ok"] = said_ok
    row["ok"] = answer.state == expected and names_ok and command_ok and why_ok and said_ok
    if not row["ok"]:
        row["problem"] = (
            f"state {answer.state} abilities {sorted(named)[:3]} command {answer.command!r}"
        )
    return row


def score(embedder: Any, slice_path: Path = SLICE) -> dict[str, Any]:
    from vesper.capabilities.registry import Registry
    from vesper.core import selfmodel, selfwords

    data, registry = load(slice_path), Registry.load(embedder=embedder)
    machines = {name: machine_of(spec) for name, spec in data["machines"].items()}
    rows, timings = [], []
    for case in data["cases"]:
        machine = machines[case["machine"]]
        started = time.perf_counter()
        question = selfwords.parse(case["words"])
        if question is None:
            answer = None
        elif question.kind == "new" and "seen" in case:
            answer = selfmodel.new_since(frozenset(case["seen"]), registry)
        else:
            answer = selfmodel.answer(question, machine, registry, embedder)
        timings.append((time.perf_counter() - started) * 1000)
        rows.append(judge(case, answer))
    timings.sort()
    stateful = [r for r in rows if r["expected"] in STATEFUL]
    return {
        "version": data["version"], "total": len(rows), "passed": sum(r["ok"] for r in rows),
        "stateful": len(stateful), "false_can": sum(r["false_can"] for r in rows),
        "false_cant": sum(r["false_cant"] for r in rows),
        "unanswered": sum(r["unanswered"] for r in stateful),
        "bad_commands": sum(not r["command_ok"] for r in rows),
        "p50_ms": round(statistics.median(timings), 2),
        "p95_ms": round(timings[int(0.95 * len(timings))], 2),
        "failed": [(r["id"], r["expected"], r["problem"]) for r in rows if not r["ok"]],
    }  # fmt: skip


def baseline(embedder: Any) -> dict[str, int]:
    """Before P1: what the resolver and router decide for the slice's words (no model, no rule)."""
    from vesper.capabilities.registry import Registry
    from vesper.core.resolver import Resolver, Verdict
    from vesper.core.router import decide_route
    from vesper.safety.side_effects import classify as read_words

    data, registry = load(), Registry.load(embedder=embedder)
    resolver = Resolver(registry)
    counts: dict[str, int] = {"dispatch": 0, "clarify": 0, "model": 0, "wish": 0, "other": 0}
    for case in data["cases"]:
        words = case["words"]
        resolution = resolver.resolve(words, embedder.embed([words])[0])
        if resolution.verdict is Verdict.DISPATCH:
            counts["dispatch"] += 1
        elif resolution.verdict is Verdict.CLARIFY:
            counts["clarify"] += 1
        else:
            route = decide_route(resolution, read_words(words), words)
            key = str(getattr(route.route, "value", route.route))
            counts[key if key in counts else "other"] += 1
    return counts


def format_results(found: dict[str, Any], before: dict[str, int] | None = None) -> str:
    lines = [f"self-knowledge slice v{found['version']}: {found['passed']}/{found['total']} right",
             f"  false 'I can': {found['false_can']}, false 'I can't': {found['false_cant']} "
             f"of {found['stateful']} stated, unanswered {found['unanswered']}",
             f"  commands that do not exist: {found['bad_commands']}",
             f"  latency with the machine given: p50 {found['p50_ms']} ms, "
             f"p95 {found['p95_ms']} ms"]  # fmt: skip
    if before:
        lines.append(f"  before P1 (the resolver, no rule read the machine): {before}")
    lines += [f"  {case} expected {want}: {why}" for case, want, why in found["failed"][:60]]
    return "\n".join(lines)
