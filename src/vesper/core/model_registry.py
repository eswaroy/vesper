"""The model registry and the admission gate (plan section 28, revisions 3 and 4).

**One record per model vesper can call**, so every tier is tracked the same way: which pin it
is, which rung of the ladder it stands on, how far the evidence for it can be trusted, and
whether it is in production. The pins themselves stay in ``core/provider_config.py`` (the
binding rule: a pin changes only there, with a measurement); a record refers to a pin by its
executed id and a test keeps the two in step.

**The ladder.** Rung 1 answers first; a failure the verifier can see escalates exactly one
rung (``core/cascade.py``). With no paid frontier (owner's decision, 2026-09-26) the ladder is
the two free models: ``gemini-3.5-flash-lite`` then ``openai/gpt-oss-120b``.

**The admission gate** decides whether a candidate may take an incumbent's rung. Its evidence
is the owner's own verdicts from ``vesper compare`` (``implicit_signals.compare``): blind,
randomised, on the owner's questions. In order:

1. **compatibility** - an exact model id (never an alias), a provider vesper knows;
2. **the owner's slice** - at least ``MIN_DECIDED`` head-to-head verdicts between the two,
   ties set aside, and the candidate wins significantly more than it loses (a one-sided sign
   test at ``ALPHA``): "beats the tier it would displace", not merely "looks promising";
3. **latency** - its median answer time in those comparisons is no more than ``MAX_SLOWDOWN``
   times the incumbent's (p95 decides whether vesper gets used at all);
4. **failures** - every comparison it lost is listed, to be read by a person;
5. **decision** - ``production``, ``experimental`` (won, but slower) or ``reject``; or
   ``insufficient`` when the slice is too small to say anything.

The gate **recommends; it never changes a pin**. Promotion is the owner applying the verdict
in ``provider_config.py`` and recording it, which is what keeps a model change a measured,
reviewed decision rather than something that happened on its own.
"""

import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from statistics import median
from typing import Any

from vesper.core.provider_config import DEFAULT_ORDER, PROVIDERS, ProviderConfig

MIN_DECIDED = 20  # decided (non-tie) head-to-head verdicts before the gate says anything
ALPHA = 0.05  # one-sided sign test
MAX_SLOWDOWN = 2.0  # a winner more than twice as slow is experimental, not production


class Evidence(StrEnum):
    STRONG = "strong"  # measured by vesper on the owner's own slice
    MODERATE = "moderate"  # measured by vesper, but not on answer quality
    WEAK = "weak"  # the provider's or the model card's claims
    UNKNOWN = "unknown"


class ModelStatus(StrEnum):
    CANDIDATE = "candidate"
    EXPERIMENTAL = "experimental"
    PRODUCTION = "production"
    RETIRED = "retired"


@dataclass(frozen=True, slots=True)
class ModelRecord:
    """One model or adapter vesper can call (plan section 28)."""

    executed_id: str  # "<provider>/<model>", as written to traces.executed
    provider: str  # key into provider_config.PROVIDERS
    rung: int  # 1 answers first; escalation goes up exactly one
    evidence: Evidence
    evidence_note: str  # where the evidence comes from, in a sentence
    status: ModelStatus
    kind: str = "model"  # model | adapter
    source: str = "provider"  # provider | own | third_party
    format: str = "hosted"  # hosted | safetensors | gguf-<quant>
    terms: str = ""  # the data-use terms that set its sensitivity ceiling
    manifest: str | None = None  # manifests/models/<id>.json once a gate decision is recorded

    @property
    def config(self) -> ProviderConfig:
        base = PROVIDERS[self.provider]
        if base.executed_id != self.executed_id:
            raise LookupError(f"{self.executed_id} is not the pin for {self.provider}")
        return base


_FREE_TERMS = "free tier: the provider may train on and human-review what it receives; NORMAL only"
_PAID_TERMS = "paid, under the governor's caps; NORMAL only by the owner's Q2 (2026-11-27)."

MODELS: tuple[ModelRecord, ...] = (
    ModelRecord(
        executed_id="gemini/gemini-3.5-flash-lite",
        provider="gemini",
        rung=1,
        evidence=Evidence.STRONG,
        evidence_note=(
            "first word 1.5 s measured by vesper (documents/provider-benchmarks.md, "
            "2026-09-15); the owner's blind picks (2026-09-27): preferred 14 of 23 against "
            "gpt-oss-120b, not a significant lead (one-sided p = 0.20); median answer 12.1 s"
        ),
        status=ModelStatus.PRODUCTION,
        terms=_FREE_TERMS,
    ),
    ModelRecord(
        executed_id="groq/openai/gpt-oss-120b",
        provider="groq",
        rung=2,
        evidence=Evidence.STRONG,
        evidence_note=(
            "first word 1.3 s measured by vesper (documents/provider-benchmarks.md, "
            "2026-09-15); the rung above flash-lite by the owner's decision of 2026-09-26; "
            "the owner's blind picks (2026-09-27): preferred 9 of 23, so the admission gate "
            "rejects it for rung 1 (p = 0.895); median answer 6.0 s, half flash-lite's"
        ),
        status=ModelStatus.PRODUCTION,
        terms=_FREE_TERMS + " (Groq's terms not yet reviewed, so treated the same)",
    ),
    ModelRecord(
        executed_id="local/qwen3.5-2b",
        provider="local",
        rung=3,
        evidence=Evidence.MODERATE,
        evidence_note=(
            "the owner's decision (2026-10-03): the backup after both free models, and the only "
            "model for HIGH and CRITICAL requests. Measured by vesper on this laptop: an "
            "800-token prompt in 4.4 s (Q4_K_M) / 5.2 s (IQ3_M) on the MX450, 11 s on the CPU; "
            "40 / 39 / 14 tokens a second; answer quality not yet measured on the owner's slice"
        ),
        status=ModelStatus.PRODUCTION,
        source="third_party",
        format="gguf-q4_k_m|gguf-iq3_m",
        terms="runs on this machine: nothing it reads leaves it; any sensitivity",
    ),
    # The owner's two specialists (2026-10-07): candidates for the local rung's place on their
    # specialties, against the incumbent local/qwen3.5-2b; not in the ladder until admitted.
    ModelRecord(
        executed_id="local-gemma3-1b/gemma-3-1b-it",
        provider="local-gemma3-1b",
        rung=3,
        evidence=Evidence.MODERATE,
        evidence_note=(
            "the owner's assignment (2026-10-07): coding, summarizing, teaching. Measured by "
            "vesper on this laptop: 925 MiB of the GPU, a ~1,000-token prompt in 1.6 s, 58-62 "
            "tokens a second. vesper eval --local-models (2026-10-07): summaries kept 21/32 "
            "facts (Qwen3.5-2B 29/32); code parses 8/8 like Qwen's; teaching answers a third as "
            "long, two wrong by hand; faster at p50 everywhere. Does not beat the local model"
        ),
        status=ModelStatus.CANDIDATE,
        source="third_party",
        format="gguf-q4_k_m",
        terms="runs on this machine: nothing it reads leaves it; any sensitivity (Gemma terms)",
    ),
    ModelRecord(
        executed_id="local-olmo2-1b/olmo-2-0425-1b-instruct",
        provider="local-olmo2-1b",
        rung=3,
        evidence=Evidence.MODERATE,
        evidence_note=(
            "the owner's assignment (2026-10-07): math. Measured by vesper on this laptop: "
            "1,423 MiB of the GPU, a ~1,000-token prompt in 2.0 s, 63-68 tokens a second. "
            "vesper eval --local-models (2026-10-07): 28/30 (93%) word problems against "
            "Qwen3.5-2B's 85/90 (94%), p50 1.7 s against 2.4 s: a tie, not a win"
        ),
        status=ModelStatus.CANDIDATE,
        source="third_party",
        format="gguf-q4_k_m",
        terms="runs on this machine: nothing it reads leaves it; any sensitivity (Apache-2.0)",
    ),
    # The stronger models for hard requests (top-tier B6, the owner's Q2): paid candidates on a
    # rung of their own (STRONG_RUNG), never in the ladder and never a shadow. One is asked
    # first only when the owner has chosen it and a request asks vesper to think hard
    # (core/strongmodel.py); admitted, like any rung, by `vesper compare` and A3's test set.
    ModelRecord(
        executed_id="gemini-paid/gemini-4-neon",
        provider="gemini-paid",
        rung=4,
        evidence=Evidence.WEAK,
        evidence_note=(
            "Google's price list (2026-12-06): $3.00 in, $0.15 cached, $15.00 out a million "
            "tokens; the same host and protocol as the free rung. Not yet asked by vesper: no "
            "key stored"
        ),
        status=ModelStatus.CANDIDATE,
        terms=_PAID_TERMS + " Google's paid tier: content not used to improve its products",
    ),
    ModelRecord(
        executed_id="openai/gpt-6.2-sol",
        provider="openai",
        rung=4,
        evidence=Evidence.WEAK,
        evidence_note=(
            "OpenAI's price list (2026-12-06): $2.00 in, $0.10 cached, $10.00 out a million "
            "tokens. Not yet asked by vesper: no key stored"
        ),
        status=ModelStatus.CANDIDATE,
        terms=_PAID_TERMS + " OpenAI's API: not used for training unless opted in; abuse "
        "monitoring logs kept up to 30 days",
    ),
    ModelRecord(
        executed_id="anthropic/claude-sonnet-5-5",
        provider="anthropic",
        rung=4,
        evidence=Evidence.WEAK,
        evidence_note=(
            "Anthropic's price list (2026-12-06): $2.00 in, $0.10 cached, $10.00 out a million "
            "tokens; through its OpenAI-compatible layer, which it offers for testing and "
            "comparing, not production: measurement only. Not yet asked by vesper: no key stored"
        ),
        status=ModelStatus.CANDIDATE,
        terms=_PAID_TERMS + " Anthropic's commercial API: inputs and outputs not used for "
        "training by default",
    ),
)

# The stronger models' rung: above the whole ladder, reached only as top-tier B6 says.
STRONG_RUNG = 4

# The model a specialist must beat on its specialty to take the local rung's place for it.
LOCAL_INCUMBENT = "local/qwen3.5-2b"


def ladder(records: Iterable[ModelRecord] = MODELS) -> tuple[ProviderConfig, ...]:
    """Production models, lowest rung first: the order the cascade tries them in."""
    live = sorted((r for r in records if r.status is ModelStatus.PRODUCTION), key=lambda r: r.rung)
    return tuple(r.config for r in live)


def record_for(executed_id: str, records: Iterable[ModelRecord] = MODELS) -> ModelRecord | None:
    return next((r for r in records if r.executed_id == executed_id), None)


def specialists(records: Iterable[ModelRecord] = MODELS) -> tuple[ModelRecord, ...]:
    """Every local model that declares specialties, admitted or not."""
    return tuple(r for r in records if r.config.specialties)


# ------------------------------------------------------------------ the person's own pick
# The front doors where a person may pick the model for one question (2026-10-07: the web page's
# picker; documents/local-models-decision.md, decision 3). The terminal has `vesper ask
# --provider`; voice, the tray, triggers and the API keep the ladder. The paired phone's
# push-to-talk (2026-10-19) carries the phone's pick, as its typed requests do.
PICKABLE_ENTRY_POINTS = frozenset({"ui", "ui_voice", "ui_remote", "ui_remote_voice"})


def selectable(
    *,
    has_secret: Callable[[str], bool] | None = None,
    offline: bool = False,
    records: Iterable[ModelRecord] = MODELS,
) -> list[dict[str, Any]]:
    """The models a person may pick to answer one question: the picker's whole list.

    One entry per ``provider_config.PROVIDERS`` entry, the ladder's order first, then the rest,
    so a provider added there appears here with nothing else to change. No network, no model
    loaded: ``has_secret`` (a vault's ``has``) says whether a hosted model's key is stored, and
    ``offline`` marks hosted models unavailable; a local model is available when its pinned
    files are in ``models/`` (whether the GPU can take it is decided when it is asked). The
    ``id`` is what ``pick`` takes back; sending none means the ladder, as always.
    """
    from vesper.core.enums import Sensitivity, Tier

    records = tuple(records)
    names = list(DEFAULT_ORDER) + [name for name in PROVIDERS if name not in DEFAULT_ORDER]
    entries = []
    for name in names:
        config = PROVIDERS[name]
        record = record_for(config.executed_id, records)
        local = config.tier is Tier.LOCAL
        if local:
            why = _local_files_missing(config.model)
        elif offline:
            why = "vesper is offline"
        elif has_secret is not None and not has_secret(config.secret_name):
            why = f"no key stored: vesper secrets set {config.secret_name}"
        else:
            why = None
        entries.append({
            "id": name,
            "label": config.label or name,
            "model": config.model,
            "where": "local" if local else "hosted",
            "rung": record.rung if record else None,
            "status": str(record.status) if record else "unregistered",
            "specialties": sorted(config.specialties),
            "accepts": "any" if config.max_sensitivity is Sensitivity.CRITICAL
            else f"{config.max_sensitivity.value} only",
            "available": why is None,
            "why_unavailable": why,
        })  # fmt: skip
    return entries


def pick(model: str, entry_point: str) -> ProviderConfig:
    """The person's pick for one question, checked: a known model, from a front door that offers
    the choice. Anything else is a programming error, refused, never quietly ignored."""
    if entry_point not in PICKABLE_ENTRY_POINTS:
        raise ValueError(f"a model is picked on the web page only ({sorted(PICKABLE_ENTRY_POINTS)}"
                         f"), not from {entry_point!r}")  # fmt: skip
    if model not in PROVIDERS:
        raise ValueError(f"{model!r} is not a model vesper knows ({', '.join(PROVIDERS)})")
    return PROVIDERS[model]


def _local_files_missing(model: str) -> str | None:
    from vesper.core import local_llm
    from vesper.core.paths import home

    family = local_llm.FAMILIES.get(model)
    if family is None:
        return f"{model} is not a local model vesper knows"
    folder = home() / "models" / family.folder
    if any((folder / variant.file).is_file() for variant in family.variants):
        return None
    return f"its files are not in models/{family.folder}"


def next_rung(
    config: ProviderConfig, records: Iterable[ModelRecord] = MODELS
) -> ProviderConfig | None:
    """The production model one rung above ``config``, or None at the top of the ladder.

    Never the local model: a shadow run (the only caller) is a background second answer, and the
    local model must load only when a request needs it (core/local_llm.py's memory limits)."""
    from vesper.core.enums import Tier

    records = tuple(records)
    current = record_for(config.executed_id, records)
    if current is None:
        return None
    above = [
        r for r in records if r.status is ModelStatus.PRODUCTION and r.rung == current.rung + 1
    ]
    if not above or above[0].config.tier is Tier.LOCAL:
        return None
    return above[0].config


def remote_hosts(configs: Iterable[ProviderConfig] | None = None) -> list[str]:
    """Where a model step's words may go off this machine: the ladder's hosted rungs only (the
    local model's 127.0.0.1 is not leaving it)."""
    from urllib.parse import urlparse

    from vesper.core.enums import Tier

    return sorted({urlparse(c.base_url).hostname or c.name for c in (configs or ladder())
                   if c.tier is not Tier.LOCAL})  # fmt: skip


def check_consistent(records: Sequence[ModelRecord] = MODELS) -> list[str]:
    """Problems between the registry and the pins; empty when they agree."""
    problems = []
    for record in records:
        try:
            record.config  # noqa: B018 - resolving the pin is the check
        except (KeyError, LookupError) as error:
            problems.append(f"{record.executed_id}: {error}")
    order = tuple(c.name for c in ladder(records)) if not problems else ()
    if not problems and order != DEFAULT_ORDER:
        problems.append(f"ladder {order} disagrees with DEFAULT_ORDER {DEFAULT_ORDER}")
    rungs = [r.rung for r in records if r.status is ModelStatus.PRODUCTION]
    if len(rungs) != len(set(rungs)):
        problems.append("two production models share a rung")
    return problems


# ------------------------------------------------------------------ the admission gate
class GateDecision(StrEnum):
    PRODUCTION = "production"
    EXPERIMENTAL = "experimental"
    REJECT = "reject"
    INSUFFICIENT = "insufficient"


@dataclass(frozen=True, slots=True)
class HeadToHead:
    wins: int  # comparisons the candidate won against the incumbent
    losses: int
    ties: int
    candidate_ms: tuple[int, ...]  # answer times in those comparisons
    incumbent_ms: tuple[int, ...]
    lost: tuple[str, ...]  # compare ids the candidate lost: the failures to read

    @property
    def decided(self) -> int:
        return self.wins + self.losses


@dataclass(frozen=True, slots=True)
class AdmissionVerdict:
    candidate: str
    incumbent: str
    decision: GateDecision
    reasons: tuple[str, ...]
    record: HeadToHead
    p_value: float | None = None
    steps: Mapping[str, str] = field(default_factory=dict)

    def as_manifest(self) -> dict[str, Any]:
        """What ``manifests/models/<id>.json`` records when the owner applies a verdict."""
        h = self.record
        return {
            "artifact": f"model:{self.candidate}",
            "displaces": self.incumbent,
            "decision": str(self.decision),
            "evidence": "strong" if h.decided >= MIN_DECIDED else "moderate",
            "slice": "vesper compare verdicts (blind, randomised, the owner's questions)",
            "head_to_head": {"wins": h.wins, "losses": h.losses, "ties": h.ties},
            "p_value": self.p_value,
            "median_ms": {
                "candidate": median(h.candidate_ms) if h.candidate_ms else None,
                "incumbent": median(h.incumbent_ms) if h.incumbent_ms else None,
            },
            "steps": dict(self.steps),
            "failures_to_read": list(h.lost),
            "approved_by": None,  # the owner, when the pin changes
        }


def head_to_head(rows: Sequence[Mapping[str, Any]], candidate: str, incumbent: str) -> HeadToHead:
    """Pair the two models' answers within each comparison (``TraceStore.compare_results``)."""
    by_compare: dict[str, dict[str, Mapping[str, Any]]] = {}
    for row in rows:
        if row.get("compare_id") and row.get("executed") in {candidate, incumbent}:
            by_compare.setdefault(row["compare_id"], {})[row["executed"]] = row
    wins = losses = ties = 0
    cand_ms: list[int] = []
    inc_ms: list[int] = []
    lost: list[str] = []
    for compare_id, pair in by_compare.items():
        if candidate not in pair or incumbent not in pair:
            continue
        result = pair[candidate].get("result")
        if result == "win":
            wins += 1
        elif result == "loss":
            losses += 1
            lost.append(compare_id)
        elif result == "tie":
            ties += 1
        else:
            continue
        for ms, target in ((pair[candidate], cand_ms), (pair[incumbent], inc_ms)):
            if ms.get("latency_ms_total"):
                target.append(int(ms["latency_ms_total"]))
    return HeadToHead(wins, losses, ties, tuple(cand_ms), tuple(inc_ms), tuple(lost))


def sign_test(wins: int, losses: int) -> float:
    """One-sided p-value that wins exceed losses by chance (binomial, p = 0.5, ties dropped)."""
    n = wins + losses
    if n == 0:
        return 1.0
    return sum(math.comb(n, k) for k in range(wins, n + 1)) / 2**n


def admit(candidate: str, incumbent: str, rows: Sequence[Mapping[str, Any]]) -> AdmissionVerdict:
    """Run the admission gate for ``candidate`` taking ``incumbent``'s rung."""
    steps: dict[str, str] = {}
    model = candidate.split("/", 1)[1] if "/" in candidate else ""
    if not model or "latest" in model.lower() or candidate.split("/", 1)[0] not in PROVIDERS:
        steps["compatibility"] = "fail: not an exact model id of a known provider"
        return AdmissionVerdict(
            candidate, incumbent, GateDecision.REJECT, (steps["compatibility"],),
            HeadToHead(0, 0, 0, (), (), ()), steps=steps,
        )  # fmt: skip
    steps["compatibility"] = "pass: exact id, known provider"

    h = head_to_head(rows, candidate, incumbent)
    if h.decided < MIN_DECIDED:
        steps["slice"] = f"{h.decided} decided comparisons of {MIN_DECIDED} needed"
        return AdmissionVerdict(
            candidate, incumbent, GateDecision.INSUFFICIENT,
            (f"only {h.decided} decided head-to-head verdicts; the gate needs {MIN_DECIDED}",),
            h, steps=steps,
        )  # fmt: skip
    p = sign_test(h.wins, h.losses)
    steps["slice"] = f"{h.wins} wins, {h.losses} losses, {h.ties} ties; one-sided p = {p:.4f}"
    if p > ALPHA:
        return AdmissionVerdict(
            candidate, incumbent, GateDecision.REJECT,
            (f"does not beat {incumbent} on your verdicts (p = {p:.3f} > {ALPHA})",),
            h, p, steps,
        )  # fmt: skip

    reasons = [f"beats {incumbent} on your verdicts ({h.wins}-{h.losses}, p = {p:.4f})"]
    decision = GateDecision.PRODUCTION
    if h.candidate_ms and h.incumbent_ms:
        ratio = median(h.candidate_ms) / max(median(h.incumbent_ms), 1)
        steps["latency"] = f"median {ratio:.2f}x the incumbent's"
        if ratio > MAX_SLOWDOWN:
            decision = GateDecision.EXPERIMENTAL
            reasons.append(f"but {ratio:.1f}x slower than {incumbent}: experimental only")
    else:
        steps["latency"] = "no timings recorded"
    steps["failures"] = f"{len(h.lost)} lost comparison(s) to read before promoting"
    return AdmissionVerdict(candidate, incumbent, decision, tuple(reasons), h, p, steps)
