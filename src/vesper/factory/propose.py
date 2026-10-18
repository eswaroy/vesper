"""Proposing a tool for one wish-list group: written, scanned, validated, kept for review
(2026-10-18, the capability factory; documents/engineer-features.md section 10).

``vesper factory propose N`` (typed at the owner's terminal, never from words) runs this:

1. **refuse early**, before any call: a group the factory may not write for (``gaps.why_not``),
   one already settled or awaiting review, no Docker sandbox to validate in, no request of
   the group that may leave this machine;
2. **ask first**, with exactly what leaves (the NORMAL requests' words, vesper's capability
   ids, to which model hosts): the owner says go ahead or nothing is sent;
3. **write**: one verified model call (``generate``), the draft into its quarantine folder;
4. **validate** in the container (``validate``); on a failure, **one** regeneration with the
   reasons (never the owner's words or answers), validated again; then it stops, whatever the
   result, and says so. It never loops.

A proposal that passes is VALIDATED and waits for the owner (``vesper factory show`` and
``approve``); nothing of it is loaded, registered or run anywhere else until then.
"""

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from vesper.factory import gaps, generate, store, validate

ATTEMPTS = 2  # the first, and one regeneration with the failure's reasons


@dataclass(slots=True)
class Outcome:
    status: str  # a proposal status, or "refused"/"declined" when nothing was written
    said: str
    proposal_id: int | None = None
    calls: list[tuple[Any, float]] = field(default_factory=list)  # (ModelCall, ms) to trace
    report: Any = None


def leaving(group: Any, traces: Any, gate: Any) -> tuple[list[str], list[validate.LoggedCase], int]:
    """(the requests' words that may leave, every request as a logged case, how many stay).
    A request leaves only when it was stored NORMAL and the egress gate still rates it so."""
    from vesper.core.enums import Sensitivity

    texts: list[str] = []
    cases: list[validate.LoggedCase] = []
    kept = 0
    vectors = traces.vectors_for(list(group.trace_ids))
    for trace_id in group.trace_ids:
        row = traces.get(trace_id)
        if row is None or not row.get("raw_text"):
            continue
        text = str(row["raw_text"]).strip()
        level = str(row.get("sensitivity") or Sensitivity.NORMAL.value)
        cases.append(validate.LoggedCase(trace_id, text, vectors.get(trace_id), level))
        if level == Sensitivity.NORMAL.value and gate.classify(text).level is Sensitivity.NORMAL:
            if text.casefold() not in {t.casefold() for t in texts}:
                texts.append(text)
        else:
            kept += 1
    return texts, cases, kept


def propose(
    group_id: int,
    *,
    factory: Any,
    traces: Any,
    registry: Any,
    runtime: Any,
    gate: Any,
    route_factory: Callable[[Any], Callable[[validate.LoggedCase], dict[str, Any]]],
    confirm: Callable[[str], bool],
    backend: Any = None,
    anyway: bool = False,
    trace_id: str | None = None,
    hosts: Sequence[str] = (),
) -> Outcome:
    from vesper.safety.sandbox.docker import DockerBackend

    group = factory.group(group_id)
    if group is None:
        return Outcome("refused", f"there is no wish-list group {group_id}: vesper factory gaps")
    if group.status in {store.CLOSED, store.DISMISSED}:
        return Outcome("refused", f"group {group_id} is {group.status.lower()}")
    reason = gaps.why_not(group)
    if reason and not (anyway and group.near_miss and gaps.why_not(_not_near(group)) is None):
        return Outcome("refused", f"group {group_id}: {reason}")
    waiting = [p for p in factory.proposals(group_id)
               if p.status in {store.WRITTEN, store.VALIDATED}]  # fmt: skip
    if waiting:
        return Outcome("refused", f"group {group_id} already has proposal {waiting[0].id} "
                       f"waiting for you: vesper factory show {waiting[0].id}")  # fmt: skip
    backend = backend if backend is not None else DockerBackend()
    unavailable = backend.unavailable_reason()
    if unavailable:
        return Outcome("refused", f"nothing is written without the sandbox to test it in: "
                       f"{unavailable}")  # fmt: skip
    texts, cases, kept = leaving(group, traces, gate)
    if not texts:
        return Outcome("refused", f"none of group {group_id}'s requests may leave this machine "
                       "(above NORMAL), so no hosted model may read them")  # fmt: skip
    known = {spec.id for spec in registry.declared}
    closest = _closest(registry, group)
    question = _what_leaves(texts, kept, hosts, len(known))
    if not confirm(question):
        return Outcome("declined", "nothing was sent")

    conversation = generate.messages(texts, known_ids=known, closest=closest)
    outcome = Outcome(store.WRITTEN, "")
    proposal = None
    report = None
    for attempt in range(1, ATTEMPTS + 1):
        started = time.perf_counter()
        call = runtime.complete(
            conversation,
            lambda text: generate.check_answer(
                text, known_ids=known, requests=texts, known_specs=registry.declared
            ),
            max_tokens=generate.MAX_TOKENS,
        )
        outcome.calls.append((call, (time.perf_counter() - started) * 1000))
        result = call.result
        if result is None:
            outcome.status, outcome.said = "refused", f"no model may be asked now: {call.refused}"
            break
        draft = result.value if result.succeeded else None
        if not isinstance(draft, generate.Draft):
            why = _no_draft(result)
            if proposal is not None:  # the regeneration did not keep the contract: the first stays
                outcome.said = f"proposal {proposal.id}: the second attempt failed too ({why})"
                break
            outcome.status, outcome.said = store.REFUSED, why
            break
        if proposal is None:
            proposal = factory.add_proposal(group_id, store.proposals_dir() / "pending",
                                            trace_id=trace_id)  # fmt: skip
            folder = store.proposals_dir() / str(proposal.id)
            factory.update_proposal(proposal.id, folder=str(folder))
        folder = store.proposals_dir() / str(proposal.id)
        header = _header(draft, group, proposal.id, result, attempt)
        generate.write_quarantine(folder, draft, header)
        report = validate.validate(
            draft.module, draft.tests, generate.candidate(draft), cases,
            route=route_factory(generate.candidate(draft)), backend=backend,
        )  # fmt: skip
        hashes = generate.write_quarantine(folder, draft, header, cost=report.run_ms or None)
        status = store.VALIDATED if report.passed else store.FAILED
        factory.update_proposal(
            proposal.id, capability_id=draft.capability_id, status=status,
            reason="; ".join(report.reasons) or None, report=report.as_dict(), hashes=hashes,
            model=result.config.name if result.config is not None else None, attempts=attempt,
        )  # fmt: skip
        outcome.status, outcome.proposal_id, outcome.report = status, proposal.id, report
        if report.passed:
            factory.set_status(group_id, store.PROPOSED)
            outcome.said = (f"proposal {proposal.id} ({draft.capability_id}) passed: "
                            f"{report.summary()}. Read all of it: vesper factory show "
                            f"{proposal.id}")  # fmt: skip
            break
        outcome.said = (f"proposal {proposal.id} ({draft.capability_id}) did not pass: "
                        f"{'; '.join(report.reasons)}")  # fmt: skip
        if attempt < ATTEMPTS:
            advice = generate.feedback(report)
            if not _may_leave(gate, advice):
                outcome.said += ". Not tried again: the reasons would carry private words"
                break
            conversation = generate.with_feedback(conversation, result.completion.text, advice)
    if outcome.proposal_id is None and proposal is not None:
        outcome.proposal_id = proposal.id
    return outcome


def _closest(registry: Any, group: Any) -> list[tuple[str, str]]:
    """The capabilities the group's requests came nearest: ids and their own descriptions."""
    named = [group.closest] if group.closest else []
    return [(cid, registry.by_id[cid].intent.description) for cid in named if cid in registry.by_id]


def _what_leaves(texts: Sequence[str], kept: int, hosts: Sequence[str], ids: int) -> str:
    lines = [f"To write a tool, these {len(texts)} request(s) of yours leave this machine:"]
    lines += [f"  - {text}" for text in texts]
    if kept:
        lines.append(f"  ({kept} more stay here: above NORMAL)")
    where = ", ".join(hosts) or "the hosted models"
    lines.append(f"with vesper's {ids} capability ids and its contract for tools, to {where}. "
                 "Nothing of your files is sent.")  # fmt: skip
    lines.append("What comes back runs only in the Docker sandbox until you approve it.")
    return "\n".join(lines)


def _header(draft: Any, group: Any, proposal_id: int, result: Any, attempt: int) -> list[str]:
    model = result.config.name if result.config is not None else "?"
    when = datetime.now().strftime("%Y-%m-%d")
    return [
        f"{draft.capability_id} — written by vesper's capability factory (prompt "
        f"{generate.PROMPT_VERSION}, {model}, attempt {attempt}) on {when}",
        f"for wish-list group {group.id}: {group.requests} requests in {group.conversations} "
        f"separate conversations; proposal {proposal_id}. Its spec is vesper's own (factory/",
        "generate.build_spec): the model chose its words, names and types, never what it may do.",
    ]


def _no_draft(result: Any) -> str:
    refusals = [reason for _, reason in result.checks if reason.startswith("the model said")]
    if refusals:
        return refusals[-1]
    return f"the model's answer did not keep vesper's contract ({result.error or 'no answer'})"


def _may_leave(gate: Any, text: str) -> bool:
    from vesper.core.enums import Sensitivity

    return gate.classify(text).level is Sensitivity.NORMAL


def _not_near(group: Any) -> Any:
    from dataclasses import replace

    return replace(group, near_miss=False)


def counts(groups: Sequence[Any]) -> Mapping[str, int]:
    """How many groups are ready, waiting for the owner, or closed: for the briefing."""
    return {
        "ready": sum(1 for g in groups if g.status == store.OPEN and gaps.actionable(g)),
        "waiting": sum(1 for g in groups if g.status == store.PROPOSED),
        "closed": sum(1 for g in groups if g.status == store.CLOSED),
    }
