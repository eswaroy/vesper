"""Capability resolution: triggers, then the intent index, then thresholds.

Plan section 15, stages 1-3, with the thresholds re-measured instead of assumed.

**Dispatching the wrong capability is the most damaging failure in the system**, so
every rule here trades coverage for precision. When the index cannot separate the
top candidates, the resolver does not guess: it asks the person to pick from the top
three. That costs one keystroke and no model call, and on held-out requests the
right capability is among those three 90% of the time.

Measured on the starter twelve with bge-small (2026-09-16, each example held out
of its own capability, 57 requests plus 8 generic control questions):

- **Floor 0.70, not the plan's 0.55.** bge-small compresses similarities: all eight
  generic questions score 0.58-0.68, so a 0.55 floor would offer capabilities for
  "explain how b-trees work". At 0.70 all eight fall through to a plain answer.
- **Gap 0.05, not 0.15.** When the top candidate is right the median gap to the
  runner-up is 0.054; when it is wrong the gap never exceeded 0.081. A 0.15 gap
  almost never fires.
- **Direct 0.80, as planned.** With gap 0.05: 13 direct dispatches, none wrong.

These are **provisional**. Thirteen correct dispatches is not a precision estimate
to rely on, and catalogue examples are cleaner than real requests. Step 8's golden
set re-measures them; until then they live in one dataclass so that measurement can
change them without touching logic.

A disambiguator (a cross-encoder in Phase 1-3, a hosted model in Phase 3) plugs in
where the resolver would otherwise ask. None ships yet: one earns its place only by
beating "ask the person" on the golden set.
"""

import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any, Protocol

from vesper.capabilities.index import Match
from vesper.capabilities.registry import Registry
from vesper.capabilities.spec import CapabilitySpec, Status
from vesper.core.enums import ResolutionPath, Sensitivity


@dataclass(frozen=True, slots=True)
class Thresholds:
    """Decision boundaries on the anti-example-adjusted score. See the module docstring."""

    # Raised from 0.70 to 0.76 on 2026-09-18, on evidence from outside the golden set:
    # 400 random questions from the imported history, resolved at each floor. At 0.70,
    # **18.5% of ordinary questions produced a clarification** — one in five, for requests
    # no capability handles. 0.76 brings that to 4.2% and costs nothing measurable: the
    # dispatch rate on that sample is unchanged, and golden-set recall@1 is unchanged at
    # every floor because the low-scoring true positives arrive by trigger, not embedding.
    # 0.78 and 0.80 score better still on the golden set and were rejected: they collapse
    # the clarification band into nothing, and asking is the behaviour that makes a close
    # call safe. Change this only with a new measurement on both distributions.
    floor: float = 0.76  # below this, no capability: a plain answer
    direct: float = 0.80  # at or above this, with a clear gap, dispatch directly
    gap: float = 0.05  # the lead over the runner-up that counts as clear
    candidates: int = 3  # how many to offer when asking

    def __post_init__(self) -> None:
        if not 0.0 <= self.floor <= self.direct <= 1.0:
            raise ValueError("thresholds must satisfy 0 <= floor <= direct <= 1")
        if self.gap < 0 or self.candidates < 2:
            raise ValueError("gap must be >= 0 and at least two candidates must be offered")


class Verdict(StrEnum):
    DISPATCH = "dispatch"  # run this capability
    CLARIFY = "clarify"  # ask the person to choose between close candidates
    MULTI_STEP = "multi_step"  # strong matches in different domains: a plan (Phase 7)
    NO_CAPABILITY = "no_capability"  # nothing fits: a plain model answer
    UNAVAILABLE = "unavailable"  # the right capability exists but cannot run now


@dataclass(frozen=True, slots=True)
class Resolution:
    verdict: Verdict
    path: ResolutionPath
    reason: str
    capability: CapabilitySpec | None = None
    candidates: tuple[Match, ...] = ()  # best first, anti-example-adjusted
    duration_ms: float = 0.0
    triggers: tuple[str, ...] = ()  # capabilities whose exact trigger fired
    held_back_by_mood: tuple[str, ...] = ()  # intent.mood the request's grammar did not meet
    held_back_by_needs: tuple[str, ...] = ()  # intent.needs the request did not name
    held_back_by_rule: tuple[str, ...] = ()  # an intent.anti_triggers rule matched
    # The capabilities held back only because the words did not name what they need (not by
    # mood, a rule, or availability), ranked as if offered, and those whose trigger fired: what
    # the request was probably for, so vesper can say what is missing rather than deny it
    # (core/missing.py; found live 2026-10-10: "I cannot send emails yet").
    held_back_matches: tuple[Match, ...] = ()
    held_back_fired: tuple[str, ...] = ()
    # The top candidate's lead over the runner-up in the whole ranking (C4): ``candidates`` of an
    # asked request holds only those above the floor, and the runner-up's score went with it.
    lead: float | None = None

    @property
    def top(self) -> Match | None:
        return self.candidates[0] if self.candidates else None

    @property
    def runner_up(self) -> Match | None:
        return self.candidates[1] if len(self.candidates) > 1 else None

    @property
    def gap(self) -> float | None:
        if self.top is None or self.runner_up is None:
            return None
        return self.top.score - self.runner_up.score

    def clarification(self) -> str | None:
        """The one question to ask when the verdict is CLARIFY."""
        if self.verdict is not Verdict.CLARIFY:
            return None
        options = "\n".join(
            f"  {number}. {match.spec.intent.description} ({match.spec.id})"
            for number, match in enumerate(self.candidates, start=1)
        )
        return f"Which of these did you mean?\n{options}"

    def as_trace_fields(self) -> dict[str, Any]:
        """The resolution columns of the trace row.

        ``matched_capability`` holds the index's top candidate whenever there is one,
        dispatched or not: a below-floor or clarified request is exactly the data that
        calibrates the thresholds. Per-capability usage must therefore filter on
        ``resolution_path``. ``propensity`` is 1.0 because this policy is deterministic;
        it becomes a real probability when exploration starts (Phase 3).
        """
        chosen = self.capability or (self.top.spec if self.top else None)
        return {
            "matched_capability": chosen.id if chosen else None,
            "match_score": round(self.top.score, 4) if self.top else None,
            "match_runner_up": self.runner_up.spec.id if self.runner_up else None,
            "match_gap": round(self.gap, 4) if self.gap is not None else None,
            "resolution_path": self.path,
            "propensity": 1.0,
        }

    def as_decision_detail(self, thresholds: "Thresholds") -> dict[str, Any]:
        """For ``decision_detail`` (migration 10): everything the verdict was decided from.

        The explorer prints this instead of re-resolving: a re-run explains today's registry
        and thresholds, not the ones in force when the request was made. Capability ids,
        scores and the resolver's own wording only (which names capabilities and numbers,
        never the request).
        """
        return {
            "verdict": str(self.verdict),
            "reason": self.reason,
            "candidates": [
                [match.spec.id, round(match.score, 4)] for match in self.candidates[:_KEPT]
            ],
            "thresholds": {
                "floor": thresholds.floor,
                "direct": thresholds.direct,
                "gap": thresholds.gap,
            },
            "lead": round(self.lead, 4) if self.lead is not None else None,
            "triggers": list(self.triggers),
            "held_back": {
                "mood": list(self.held_back_by_mood),
                "needs": list(self.held_back_by_needs),
                "rule": list(self.held_back_by_rule),
                "closest": [
                    [match.spec.id, round(match.score, 4)] for match in self.held_back_matches[:3]
                ],
                "fired": list(self.held_back_fired),
            },
            "resolve_ms": round(self.duration_ms, 3),
        }


_KEPT = 5  # candidates kept in decision_detail: enough to see what nearly won


def triggered(registry: Registry, text: str) -> list[CapabilitySpec]:
    """The specs whose exact trigger fires on the request as written, or on it without the
    courtesy that opens it ("can you remember that ...": core/parameters.courteous). Most
    triggers are anchored at the command's verb; measured 2026-10-10 over every spec's own
    examples, "can you" in front cost 31 of 337 their dispatch. Also the reading
    core/provenance.py uses for the typed words alone (W02)."""
    from vesper.core.parameters import courteous

    found = list(registry.triggers(text))
    bare = courteous(text)
    if bare != text:
        seen = {spec.id for spec in found}
        found += [spec for spec in registry.triggers(bare) if spec.id not in seen]
    order = _standing_order(registry, bare)
    return [order] if order is not None else found


ORDER_CAPABILITY = "orders.propose"


def _standing_order(registry: Registry, text: str) -> CapabilitySpec | None:
    """Standing orders (2026-11-22): words that put a request on a schedule ("every weekday at
    8am, is CI passing on eswaroy/vesper") are an order to keep, never the request to run now,
    so they are its exact trigger alone, whatever the request's own capability's trigger says.
    Rules only (core/orderwords.py), microseconds."""
    from vesper.core import orderwords

    lowered = text.lower()
    if "every" not in lowered and "each" not in lowered:
        return None
    if orderwords.propose_asked(text) is None:
        return None
    return registry.by_id.get(ORDER_CAPABILITY)


class Disambiguator(Protocol):
    """Picks between close candidates, or returns None to fall back to asking."""

    path: ResolutionPath  # RERANK for a cross-encoder, MODEL for a hosted model

    def choose(self, text: str, candidates: Sequence[Match]) -> Match | None: ...


class Resolver:
    def __init__(
        self,
        registry: Registry,
        thresholds: Thresholds | None = None,
        disambiguator: Disambiguator | None = None,
    ) -> None:
        self.registry = registry
        self.thresholds = thresholds or Thresholds()
        self.disambiguator = disambiguator
        self._unsuited: frozenset[str] = frozenset()  # set per request by resolve()
        self._fired: tuple[str, ...] = ()  # set per request by _decide()

    def resolve(
        self,
        text: str,
        vector: Sequence[float] | None,
        *,
        offline: bool = False,
        sensitivity: Sensitivity | None = None,
        secrets_present: Iterable[str] | None = None,
        context: Mapping[str, Any] | None = None,
    ) -> Resolution:
        """Decide what a request should run (``_resolve``), each grammar reading the words once
        for the whole decision (``parameters.one_reading``, G2, 2026-11-28)."""
        from vesper.core.parameters import one_reading

        with one_reading():
            return self._resolve(text, vector, offline=offline, sensitivity=sensitivity,
                                 secrets_present=secrets_present, context=context)  # fmt: skip

    def _resolve(
        self,
        text: str,
        vector: Sequence[float] | None,
        *,
        offline: bool = False,
        sensitivity: Sensitivity | None = None,
        secrets_present: Iterable[str] | None = None,
        context: Mapping[str, Any] | None = None,
    ) -> Resolution:
        """Decide what a request should run. Never raises for an unmatched request.

        ``vector`` is the request embedding from triage; without it only exact
        triggers can resolve. ``context`` is what the session knows that the words point at
        (``draft_in_focus``: "send it" after an email was written; core/session.py).
        """
        started = time.perf_counter()
        secrets = None if secrets_present is None else frozenset(secrets_present)
        # A request that vesper give itself a new capability ("teach yourself to convert csv
        # files", "build yourself a tool for ...") is never a task to run now: nothing is offered,
        # and the interpreter's rule says how the capability factory works (2026-10-18; probed:
        # "teach yourself to convert csv files" had reached doc.convert).
        from vesper.core.factorywords import teach_asked
        from vesper.safety.sensitivity import unread_script

        if unread_script(text):
            # The embedder and every rule read English: a score here would mean nothing, and a
            # capability must never run from words nothing could read (W12). core/telugu reads
            # what it can into English before this; what is left goes to the local model.
            self._fired = ()
            return _with_duration(
                Resolution(Verdict.NO_CAPABILITY, ResolutionPath.NONE,
                           "words in a script the rules cannot read: nothing is dispatched"),
                started,
            )  # fmt: skip
        if teach_asked(text):
            self._fired = ()
            everything = self.registry.available(
                offline=offline, sensitivity=sensitivity, secrets_present=secrets
            )
            return _with_duration(
                Resolution(
                    Verdict.NO_CAPABILITY, ResolutionPath.NONE,
                    "the words ask vesper to give itself a new capability: the factory's, "
                    "never a task to run now",
                    candidates=self._rank(vector, everything),
                ),
                started,
            )  # fmt: skip
        # A capability that asks for an instruction is not offered for a question about
        # it: "how should I organise my downloads" asks for words, and by the level
        # definition changes nothing. Excluded from triggers, ranking and the
        # unavailable check alike, so it is neither dispatched nor reported as blocked.
        # A capability that needs a named thing (intent.needs: "psf/requests") is not offered
        # for a request that names none ("clone the flask repository").
        by_mood = _unsuited_for(text, self.registry.specs)
        unnamed = _unnamed_for(text, self.registry.specs, context)
        by_rule = frozenset(
            spec.id
            for spec in self.registry.specs
            if any(rule.matches(text) for rule in spec.intent.anti_triggers)
        )
        self._unsuited = by_mood | unnamed | by_rule
        everything = self.registry.available(
            offline=offline, sensitivity=sensitivity, secrets_present=secrets
        )
        available = [spec for spec in everything if spec.id not in self._unsuited]
        available_ids = {spec.id for spec in available}
        ranked = self._rank(vector, available)
        # Held back only for a missing name (never mood or a rule): ranked, for what to say.
        needs_only = unnamed - by_mood - by_rule
        held_ranked = (
            self._rank(vector, [spec for spec in everything if spec.id in needs_only])
            if needs_only
            else ()
        )
        held_fired = tuple(spec.id for spec in self._triggered(text) if spec.id in needs_only)

        resolution = self._decide(
            text, vector, ranked, available_ids, offline, sensitivity, secrets
        )
        if self._unsuited and resolution.verdict is not Verdict.DISPATCH:
            notes = []
            if by_mood:
                notes.append(
                    f"{', '.join(sorted(by_mood))} not offered: the request reads as a "
                    "question or a request for text, not an instruction"
                )
            if unnamed:
                notes.append(
                    f"{', '.join(sorted(unnamed))} not offered: the request names no "
                    "owner/name or address for it"
                )
            if by_rule:
                notes.append(f"{', '.join(sorted(by_rule))} not offered: an anti-trigger rule")
            resolution = replace(resolution, reason=resolution.reason + f" ({'; '.join(notes)})")
        resolution = replace(
            resolution,
            triggers=self._fired,
            held_back_by_mood=tuple(sorted(by_mood)),
            held_back_by_needs=tuple(sorted(unnamed)),
            held_back_by_rule=tuple(sorted(by_rule)),
            held_back_matches=tuple(held_ranked),
            held_back_fired=held_fired,
            lead=ranked[0].score - ranked[1].score if len(ranked) > 1 else None,
        )
        return _with_duration(resolution, started)

    def _triggered(self, text: str) -> list[CapabilitySpec]:
        return triggered(self.registry, text)

    # ------------------------------------------------------------------ stages
    def _decide(
        self,
        text: str,
        vector: Sequence[float] | None,
        ranked: tuple[Match, ...],
        available_ids: set[str],
        offline: bool,
        sensitivity: Sensitivity | None,
        secrets: frozenset[str] | None,
    ) -> Resolution:
        limits = self.thresholds
        fired = tuple(s for s in self._triggered(text) if s.id not in self._unsuited)
        self._fired = tuple(spec.id for spec in fired)
        trigger_note = ""

        # Stage 1: exact triggers. One trigger is a decision; two are a bug in the specs.
        if len(fired) == 1:
            (spec,) = fired
            if spec.id not in available_ids:
                return Resolution(
                    Verdict.UNAVAILABLE,
                    ResolutionPath.UNAVAILABLE,
                    f"{spec.id} matched exactly but "
                    f"{_why_unavailable(spec, offline, sensitivity, secrets, self._aside(spec))}",
                    candidates=ranked,
                )
            return Resolution(
                Verdict.DISPATCH,
                ResolutionPath.TRIGGER,
                f"exact trigger for {spec.id}",
                capability=spec,
                candidates=ranked,
            )
        if len(fired) > 1:
            trigger_note = (
                f" (triggers of {', '.join(s.id for s in fired)} all fired, so none was trusted)"
            )

        # Stage 2 needs the request embedding.
        if vector is None:
            return Resolution(
                Verdict.NO_CAPABILITY,
                ResolutionPath.NONE,
                "no trigger fired and the request was not embedded" + trigger_note,
            )

        # The best match overall may be one that cannot run right now. Say so rather
        # than silently routing to a worse capability that can.
        blocked = self._best_unavailable(vector, available_ids)
        if blocked is not None and (not ranked or blocked.score > ranked[0].score):
            return Resolution(
                Verdict.UNAVAILABLE,
                ResolutionPath.UNAVAILABLE,
                f"{blocked.spec.id} fits best but "
                + _why_unavailable(
                    blocked.spec, offline, sensitivity, secrets, self._aside(blocked.spec)
                )
                + trigger_note,
                candidates=(blocked, *ranked),
            )

        if not ranked or ranked[0].score < limits.floor:
            best = f" (best {ranked[0].spec.id} at {ranked[0].score:.3f})" if ranked else ""
            return Resolution(
                Verdict.NO_CAPABILITY,
                ResolutionPath.NONE,
                f"no capability scored {limits.floor:.2f} or more{best}" + trigger_note,
                candidates=ranked,
            )

        top = ranked[0]
        runner_up = ranked[1] if len(ranked) > 1 else None
        lead = top.score - runner_up.score if runner_up else 1.0

        # Stage 3: thresholds.
        if top.score >= limits.direct and lead >= limits.gap:
            return Resolution(
                Verdict.DISPATCH,
                ResolutionPath.EMBEDDING,
                f"{top.spec.id} scored {top.score:.3f}, {lead:.3f} ahead of the next"
                + trigger_note,
                capability=top.spec,
                candidates=ranked,
            )

        if (
            runner_up is not None
            and runner_up.score >= limits.direct
            and _domain(top.spec) != _domain(runner_up.spec)
        ):
            return Resolution(
                Verdict.MULTI_STEP,
                ResolutionPath.PLANNER,
                f"{top.spec.id} and {runner_up.spec.id} both fit strongly and do different "
                "things; this is likely a request with several steps" + trigger_note,
                candidates=ranked,
            )

        close = tuple(match for match in ranked if match.score >= limits.floor)
        close = close[: limits.candidates]

        if self.disambiguator is not None and len(close) > 1:
            choice = self.disambiguator.choose(text, close)
            if choice is not None:
                return Resolution(
                    Verdict.DISPATCH,
                    self.disambiguator.path,
                    f"{choice.spec.id} chosen by {self.disambiguator.path} from "
                    f"{len(close)} close candidates" + trigger_note,
                    capability=choice.spec,
                    candidates=ranked,
                )

        # A single candidate above the floor but short of "direct" is asked about too:
        # confirming one option is still a question, not a guess.
        return Resolution(
            Verdict.CLARIFY,
            ResolutionPath.CLARIFY,
            f"top score {top.score:.3f} with a lead of {lead:.3f} is too close to dispatch "
            f"(needs {limits.direct:.2f} and {limits.gap:.2f})" + trigger_note,
            candidates=close,
        )

    def _rank(
        self, vector: Sequence[float] | None, available: Sequence[CapabilitySpec]
    ) -> tuple[Match, ...]:
        if vector is None or not available:
            return ()
        return self.registry.match(vector, limit=len(available), among=available)

    def _aside(self, spec: CapabilitySpec) -> str:
        """Why this machine set ``spec`` aside, when it did (Phase 6, capabilities/health.py)."""
        reason = getattr(self.registry, "degraded_reason", None)
        return reason(spec.id) if callable(reason) else ""

    def _best_unavailable(self, vector: Sequence[float], available_ids: set[str]) -> Match | None:
        """The strongest capability excluded by the current conditions, if it would have
        dispatched: ACTIVE but offline, above its ceiling or without its key, or set aside on
        this machine (DEGRADED, Phase 6)."""
        excluded = [
            spec
            for spec in self.registry.specs
            if spec.status in (Status.ACTIVE, Status.DEGRADED)
            and not spec.intent.step_only
            and spec.id not in available_ids
            and spec.id not in self._unsuited
        ]
        if not excluded:
            return None
        matches = self.registry.match(vector, limit=1, among=excluded)
        if not matches or matches[0].score < self.thresholds.direct:
            return None
        return matches[0]


def _unnamed_for(
    text: str, specs: Iterable[CapabilitySpec], context: Mapping[str, Any] | None = None
) -> frozenset[str]:
    """Capabilities whose ``intent.needs`` the request does not name (rules, under 1 ms)."""
    wanting = [spec for spec in specs if spec.intent.needs]
    if not wanting:
        return frozenset()
    from vesper.core.parameters import named_in_request

    return frozenset(
        spec.id
        for spec in wanting
        if not all(named_in_request(spec, name, text, context) for name in spec.intent.needs)
    )


def _unsuited_for(text: str, specs: Iterable[CapabilitySpec]) -> frozenset[str]:
    """Capabilities whose ``intent.mood`` the request's grammar does not meet.

    ``instruction``: offered only when a clause is an instruction. ``not_question``: offered
    unless every clause is a question (a request for text still reaches it).
    """
    wanting = [spec for spec in specs if spec.intent.mood in ("instruction", "not_question")]
    if not wanting:
        return frozenset()
    from vesper.safety.side_effects import Mood, clauses

    moods = [mood for _, mood in clauses(text)]
    instructed = any(mood is Mood.INSTRUCTION for mood in moods)
    only_questions = bool(moods) and all(mood is Mood.QUESTION for mood in moods)
    return frozenset(
        spec.id
        for spec in wanting
        if (spec.intent.mood == "instruction" and not instructed)
        or (spec.intent.mood == "not_question" and only_questions)
    )


def _domain(spec: CapabilitySpec) -> str:
    return spec.id.split(".", 1)[0]


def _why_unavailable(
    spec: CapabilitySpec,
    offline: bool,
    sensitivity: Sensitivity | None,
    secrets: frozenset[str] | None,
    degraded: str = "",
) -> str:
    from vesper.core.modes import held_reason

    held = held_reason(spec.id)  # the request's mode (core/modes.py): said before anything else
    if held:
        return held
    if offline and spec.requires_network:
        return "it needs the network and vesper is offline"
    if sensitivity is not None and not spec.allows(sensitivity):
        return (
            f"this content is {sensitivity} and {spec.id} may only see "
            f"{spec.max_sensitivity} or lower"
        )
    if secrets is not None:
        missing = [name for name in spec.requires_secrets if name not in secrets]
        if missing:
            from vesper.safety.secrets import how_to_add

            ways = sorted({how_to_add(name).replace(f" {name}", "") for name in missing})
            return f"it needs {', '.join(missing)}; {'; '.join(ways)}"
    if spec.status is Status.DEGRADED:
        why = f": {degraded}" if degraded else ""
        return f"it is set aside on this machine{why} (`vesper health` checks it again)"
    return f"it is {spec.status}"


def _with_duration(resolution: Resolution, started: float) -> Resolution:
    return replace(resolution, duration_ms=(time.perf_counter() - started) * 1000)
