"""The cost governor (plan section 23, stage 11): prediction without enforcement is not a budget.

Every model call passes here first, after the sensitivity gate and before any network I/O.
The governor estimates what each candidate provider would cost for *this* call, reads what
has been spent this month, and removes the providers the budget does not allow. What it saw
and decided is written to the request's ``cost_detail`` column, so a refusal is explainable
from the trace alone.

Rules, all of them deterministic (invariant 5: stage 11 has 1 ms):

- **Input tokens are an upper bound, not a prediction.** No provider tokenizer runs on this
  machine, but every tokenizer in use here is byte-level BPE, where a token is at least one
  byte, so the UTF-8 byte count plus a small per-message overhead bounds the input from above.
  A bound can only over-estimate, which is the safe direction for a budget.
- **Output tokens are the call's own ``max_tokens``** when it sets one, else
  ``Budget.default_output_tokens``. The plan's output-length predictor (a GBT on traces)
  replaces this once there are traces to train it on.
- **Month-to-date spend is read from the trace store** (``traces_costed``: live and shadow
  rows, never imported history), so there is one record of spend and nothing to drift.
- **Degraded mode at 100%** (``hard_stop_action``): ``LOCAL_ONLY`` switches every paid
  provider off and leaves free tiers, tools and actions working; ``REFUSE`` stops model
  calls altogether. The plan's third option, ``ASK``, is not built: nothing here asks.
- A **per-request cap** bounds the whole request, whatever the month. Providers are budgeted
  **cumulatively, in the order they may be tried**: a fallback or an escalation spends on top
  of what the rungs before it may already have spent (a verified call can repair on one rung
  and escalate to the next; a streamed answer can fail after its provider has billed it), so a
  rung is refused when reaching it could take the request over the cap or the month.
- **What a call cost** is itemised by model (``costs_by_model``): every output received, at its
  reported usage, and every call that failed *after* its provider accepted it (a broken stream,
  a timeout mid-answer, an answer of hidden reasoning only), at its estimate, because the
  provider billed it and rarely reports usage for it. Charging it is the safe direction.

Both configured providers are free tiers today (owner's decision, 2026-09-26: no paid
frontier until escalation data shows the free upper tier falls short), so every estimate is
$0.00 and nothing is refused on cost. The governor runs anyway, on every call, so the first
paid provider is governed from its first request (and ``ProviderConfig`` refuses a paid
provider without prices).

**Prompt caching** needs no switch on these providers: Gemini and Groq cache a repeated
prompt prefix on their own and report it as ``usage.prompt_tokens_details.cached_tokens``,
which ``providers.stream_chat`` records and ``Pricing.cost`` bills at the cached price. What
vesper owes the cache is prompt order: **stable instructions first, the request last**.
"""

import calendar
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

from vesper.core.provider_config import ProviderConfig

MESSAGE_OVERHEAD_TOKENS = 8  # role markers and separators, per message; generous
# An image in a message (passive image Q&A, Phase 5): Gemini counts 258 tokens per 768x768 tile;
# 3,000 covers a large screenshot's tiles with room to spare (an upper bound, like the rest).
IMAGE_TOKENS = 3_000
# A repair request (cascade.REPAIR_PROMPT with a check's reason, at most a few hundred
# characters) plus two messages' overhead, as a byte bound: generous, as bounds here are.
REPAIR_OVERHEAD_TOKENS = 600


class HardStop(StrEnum):
    """What happens once the month's budget is spent."""

    LOCAL_ONLY = "LOCAL_ONLY"  # paid providers off; free tiers, tools and actions work
    REFUSE = "REFUSE"  # no model calls at all until the budget resets


@dataclass(frozen=True, slots=True)
class Budget:
    """Decided 2026-09-15 (plan section 41, question 5): $20 a month, $0.15 a request."""

    monthly_usd_cap: float = 20.00
    per_request_usd_cap: float = 0.15
    warn_at_pct: float = 70.0
    hard_stop_action: HardStop = HardStop.LOCAL_ONLY
    reset_day: int = 1  # day of the month the budget starts again, local time
    default_output_tokens: int = 2048  # the bound used when a call sets no max_tokens

    def __post_init__(self) -> None:
        if self.monthly_usd_cap < 0 or self.per_request_usd_cap < 0:
            raise ValueError("budget caps cannot be negative")
        if not 0 < self.warn_at_pct <= 100:
            raise ValueError("warn_at_pct must be within (0, 100]")
        if not 1 <= self.reset_day <= 28:
            raise ValueError("reset_day must be 1-28, so every month has it")


BUDGET = Budget()


def estimate_input_tokens(messages: Sequence[Mapping[str, str]]) -> int:
    """An upper bound on the input tokens of ``messages`` (see the module docstring)."""
    from vesper.core.providers import images_in, message_text

    return sum(
        len(message_text(message).encode("utf-8")) + MESSAGE_OVERHEAD_TOKENS for message in messages
    ) + IMAGE_TOKENS * images_in(messages)  # an image counts by its own size, not its base64


def period_start(now: float, reset_day: int = 1) -> float:
    """Epoch seconds at local midnight on the most recent ``reset_day``."""
    today = datetime.fromtimestamp(now)
    year, month = today.year, today.month
    if today.day < reset_day:
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    day = min(reset_day, calendar.monthrange(year, month)[1])
    return datetime(year, month, day).timestamp()


@dataclass(frozen=True, slots=True)
class CostCheck:
    """The governor's verdict on one call."""

    allowed: tuple[ProviderConfig, ...]
    refused: tuple[tuple[str, str], ...]  # (provider executed id, why)
    estimates_usd: Mapping[str, float]  # provider executed id -> estimate for this call
    tokens_in_bound: int
    tokens_out_bound: int
    month_to_date_usd: float
    budget: Budget
    duration_ms: float = 0.0
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def used_pct(self) -> float:
        cap = self.budget.monthly_usd_cap
        return 100.0 if cap == 0 else round(100.0 * self.month_to_date_usd / cap, 2)

    @property
    def warn(self) -> bool:
        return self.used_pct >= self.budget.warn_at_pct

    @property
    def degraded(self) -> bool:
        return self.used_pct >= 100.0

    @property
    def reason(self) -> str | None:
        """One sentence when nothing may be called; None when something may."""
        if self.allowed:
            return None
        if not self.refused:
            return "no model is configured"
        return "; ".join(f"{name}: {why}" for name, why in self.refused)

    def as_trace_detail(self) -> dict[str, Any]:
        """For ``cost_detail``: numbers and provider ids only, never text."""
        return {
            "estimates_usd": {name: round(v, 6) for name, v in self.estimates_usd.items()},
            "tokens_in_bound": self.tokens_in_bound,
            "tokens_out_bound": self.tokens_out_bound,
            "month_to_date_usd": round(self.month_to_date_usd, 6),
            "monthly_cap_usd": self.budget.monthly_usd_cap,
            "per_request_cap_usd": self.budget.per_request_usd_cap,
            "used_pct": self.used_pct,
            "warn": self.warn,
            "degraded": self.degraded,
            "refused": [list(item) for item in self.refused],
        } | self.extra


class Governor:
    """Stage 11 for model calls. ``spend_since(ts)`` returns dollars spent since ``ts``."""

    def __init__(
        self,
        spend_since: Callable[[float], float],
        budget: Budget = BUDGET,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.budget = budget
        self._spend_since = spend_since
        self._clock = clock

    def check(
        self,
        providers: Sequence[ProviderConfig],
        messages: Sequence[Mapping[str, str]],
        *,
        max_output_tokens: int | None = None,
        calls_per_provider: int = 1,
    ) -> CostCheck:
        """``calls_per_provider`` bounds a verified call (``cascade.run_verified``): the answer
        plus its repairs on the same provider, each repair's input carrying the rejected answer
        and the reason. The estimate is the sum over those calls, so neither the per-request
        cap nor the month can be overrun by a repair."""
        started = time.perf_counter()
        budget = self.budget
        tokens_in = estimate_input_tokens(messages)
        tokens_out = max_output_tokens or budget.default_output_tokens
        spent = max(0.0, float(self._spend_since(period_start(self._clock(), budget.reset_day))))
        exhausted = spent >= budget.monthly_usd_cap
        allowed: list[ProviderConfig] = []
        refused: list[tuple[str, str]] = []
        estimates: dict[str, float] = {}
        before = 0.0  # what the providers allowed so far may spend before this one is tried
        for config in providers:
            # A paid model with its own answer bound is sent that bound (cascade.run_cascade),
            # so that is what it may bill (top-tier B6).
            out = config.answer_tokens or tokens_out
            # Call i (0-based) also carries i rejected answers and i repair requests.
            calls = [
                tokens_in + i * (out + REPAIR_OVERHEAD_TOKENS)
                for i in range(max(1, calls_per_provider))
            ]
            estimate = sum(config.pricing.cost(bound, out) for bound in calls)
            estimates[config.executed_id] = estimate
            why = self._refusal(config, estimate, spent, exhausted, before)
            if why is None:
                allowed.append(config)
                before += estimate
            else:
                refused.append((config.executed_id, why))
        return CostCheck(
            tuple(allowed),
            tuple(refused),
            estimates,
            tokens_in,
            tokens_out,
            spent,
            budget,
            duration_ms=(time.perf_counter() - started) * 1000,
        )

    def _refusal(
        self, config: ProviderConfig, estimate: float, spent: float, exhausted: bool,
        before: float = 0.0,
    ) -> str | None:  # fmt: skip
        budget = self.budget
        if exhausted and budget.hard_stop_action is HardStop.REFUSE:
            return f"this month's ${budget.monthly_usd_cap:.2f} is spent; model calls are off"
        if estimate <= 0.0:
            return None  # a free tier costs nothing, whatever the month
        if exhausted:
            return (
                f"this month's ${budget.monthly_usd_cap:.2f} is spent; paid models are off "
                "until the budget resets (tools, actions and free tiers still work)"
            )
        total = before + estimate
        after = f" after ${before:.4f} on the models tried before it" if before > 0 else ""
        if total > budget.per_request_usd_cap:
            return (
                f"this call could cost up to ${estimate:.4f}{after}, over the "
                f"${budget.per_request_usd_cap:.2f} per-request cap"
            )
        if spent + total > budget.monthly_usd_cap:
            return (
                f"this call could cost up to ${estimate:.4f}{after} and only "
                f"${budget.monthly_usd_cap - spent:.4f} of the month's budget is left"
            )
        return None


def call_cost(config: ProviderConfig, completion: Any, estimate: float = 0.0) -> float:
    """What a finished call cost, from its reported usage.

    A provider that reports no usage is charged the governor's estimate, which is an upper
    bound: under-counting spend is the failure a budget cannot afford.
    """
    if completion is None or completion.tokens_in is None or completion.tokens_out is None:
        return 0.0 if config.pricing.free else estimate
    return config.pricing.cost(
        completion.tokens_in, completion.tokens_out, completion.cached_tokens_in or 0
    )


def costs_by_model(
    outputs: Sequence[tuple[ProviderConfig, Any]],
    attempts: Sequence[Any],
    estimates_usd: Mapping[str, float],
) -> dict[str, float]:
    """What a model call cost, by model (``executed_id``): every output received, accepted or
    rejected, at its usage; and every attempt that failed after its provider accepted it
    (``Attempt.billed``), at the governor's estimate. Free tiers come to zero either way.

    A repair, an escalation or a broken stream is paid for all the same; counting only the
    accepted output would under-count spend, the failure a budget cannot afford.
    """
    by_model: dict[str, float] = {}
    for config, completion in outputs:
        cost = call_cost(config, completion, estimates_usd.get(config.executed_id, 0.0))
        by_model[config.executed_id] = by_model.get(config.executed_id, 0.0) + cost
    for attempt in attempts:
        if attempt.error_kind is not None and getattr(attempt, "billed", False):
            key = f"{attempt.provider}/{attempt.model}"
            by_model[key] = by_model.get(key, 0.0) + estimates_usd.get(key, 0.0)
    return by_model


def verified_cost(result: Any, estimates_usd: Mapping[str, float]) -> float:
    """What a verified call cost: every output it received and every billed failure."""
    if result is None:
        return 0.0
    return sum(costs_by_model(result.outputs, result.attempts, estimates_usd).values())


def by_model_detail(by_model: Mapping[str, float]) -> dict[str, float]:
    """For ``cost_detail.by_model``: which models a row's cost came from (``vesper cost``)."""
    return {name: round(usd, 6) for name, usd in sorted(by_model.items())}
