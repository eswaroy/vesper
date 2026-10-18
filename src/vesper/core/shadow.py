"""Shadow execution: on a sampled 5% of model answers, also ask the next rung up, and log both.

Plan section 14 (revision 2), trace-instrumentation section 6. The person saw one answer; the
shadow is the answer the model one rung above would have given to the same words. Paired, they
are the honest counterfactual labels that the reward model, off-policy evaluation and the
``would_escalation_help`` question need, and they **cannot be collected afterwards**: a
request that was not shadowed on the day has no counterfactual, ever.

Rules, each enforced here and tested:

- **Never a side effect.** A shadow is a model call and nothing else: it is offered only for a
  model's text answer (the router's model route, which nothing executes), and it writes
  nothing but its own trace row.
  Tool and action requests are never shadowed: the rung above a file conversion is not a
  model, and a second run of an action is a second change to the person's files.
- **The same gates.** It goes through ``stream_chat`` (the egress gate, the provider's
  ceiling), the circuit breaker, and the cost governor; its spend counts (``traces_costed``
  includes shadow rows). The governor and the breaker read the trace store, which belongs to
  the request's thread, so both are consulted *there*, before the shadow's thread starts;
  only the network call runs in the background.
- **Never in the person's way.** It runs on a background thread after the answer was shown;
  nothing it produces is displayed; a failed shadow is a row with an ``error``, never an error
  the person sees. ``drain`` waits for it before the trace writer closes.
- **Its own row**: ``is_shadow = 1``, ``parent_id`` = the answer it shadows, ``route = model``,
  the full ``output_text``, tokens, cost, latency; ``params_json`` says which rung it shadowed
  and the sampling rate (the shadow's own propensity). Excluded from success and latency
  metrics (``traces_live``), counted in cost (``traces_costed``). Its ``executed`` and
  ``error`` also feed the circuit breaker, like any other call to that provider.
- **Only when there is a rung above.** An answer from the top of the ladder has no shadow.
- **The draw is on the answer's own row** (``decision_detail.shadow``: the rate, the rung above,
  whether it was sampled; 2026-10-18). The owner's store held 1 shadow row against about 8 due,
  and a sample whose shadow never wrote its row left no mark; now sampled against written is a
  count (feature 11 of ``documents/engineer-features.md``).
"""

import hashlib
import random
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from vesper.core.enums import Route
from vesper.core.governor import CostCheck, Governor, by_model_detail, costs_by_model
from vesper.core.provider_config import ProviderConfig

SHADOW_RATE = 0.05
DRAIN_TIMEOUT_S = 30.0


@dataclass(frozen=True, slots=True)
class Draw:
    """Whether one answer was sampled for a shadow, recorded on the answer's own row."""

    rate: float
    above: ProviderConfig | None  # the rung above the one that answered; None at the top
    sampled: bool

    def as_trace_detail(self) -> dict[str, Any]:
        rung = self.above.executed_id if self.above is not None else None
        return {"rate": self.rate, "rung_above": rung, "sampled": self.sampled}


@dataclass(frozen=True, slots=True)
class ShadowJob:
    record: Any  # the shadow's TraceRecord, filled in as it runs
    messages: Sequence[Any]
    config: ProviderConfig  # the rung above the one that answered
    cost: CostCheck


class ShadowRunner:
    """Samples model answers and runs their shadows off the request thread."""

    def __init__(
        self,
        *,
        vault: Any,
        gate: Any,
        client: Any,
        writer: Any,
        governor: Governor,
        breaker: Any = None,
        rate: float = SHADOW_RATE,
        rng: random.Random | None = None,
        background: bool = True,
    ) -> None:
        if not 0.0 <= rate <= 1.0:
            raise ValueError("rate must be within [0, 1]")
        self.rate = rate
        self._rng = rng or random.Random()  # noqa: S311 - sampling, not a secret
        self._vault, self._gate, self._client = vault, gate, client
        self._writer, self._governor, self._breaker = writer, governor, breaker
        self._background = background
        self._threads: list[threading.Thread] = []
        self.submitted = 0

    def maybe_shadow(
        self,
        parent: Any,
        messages: Sequence[Any],
        answered_by: ProviderConfig,
        next_rung: Callable[[ProviderConfig], ProviderConfig | None],
    ) -> bool:
        """Sample, and when chosen start the shadow. True when a shadow row will be written."""
        draw = self.draw(answered_by, next_rung)
        self.start(parent, messages, answered_by, draw)
        return draw.sampled

    def draw(
        self,
        answered_by: ProviderConfig,
        next_rung: Callable[[ProviderConfig], ProviderConfig | None],
    ) -> Draw:
        """Sample one answer: drawn before its row is written, so the row can say so."""
        above = next_rung(answered_by)
        sampled = above is not None and self._rng.random() < self.rate
        return Draw(self.rate, above, sampled)

    def start(
        self, parent: Any, messages: Sequence[Any], answered_by: ProviderConfig, draw: Draw
    ) -> None:
        """Run a sampled answer's shadow (nothing for one not sampled): its row is written
        whether the call runs, is refused by the budget or the breaker, or fails."""
        above = draw.above
        if not draw.sampled or above is None:
            return
        from vesper.memory.traces import TraceRecord

        record = TraceRecord(
            entry_point=parent.entry_point,
            parent_id=parent.id,
            session_id=parent.session_id,
            is_shadow=True,
            route=Route.MODEL,
            sensitivity=parent.sensitivity,
            retention_class=parent.retention_class,
            side_effect_level=parent.side_effect_level,
            params_json={
                "shadow_of": answered_by.executed_id,
                "rung_above": above.executed_id,
                "sample_rate": draw.rate,
            },
        )
        self.submitted += 1
        # On this thread: both read the trace store, which belongs to it.
        cost = self._governor.check([above], messages)
        record.cost_detail = cost.as_trace_detail()
        why_open = self._breaker.why_open(above) if self._breaker is not None else None
        if not cost.allowed or why_open is not None:
            record.error = f"shadow not run: {cost.reason or why_open}"
            self._writer.submit(record)
            return
        job = ShadowJob(record, tuple(messages), above, cost)
        if not self._background:
            self._run(job)
            return
        thread = threading.Thread(target=self._run, args=(job,), name="vesper-shadow", daemon=True)
        self._threads.append(thread)
        thread.start()

    def drain(self, timeout: float = DRAIN_TIMEOUT_S) -> None:
        """Wait for running shadows (before the trace writer closes)."""
        deadline = time.monotonic() + timeout
        for thread in self._threads:
            thread.join(max(0.0, deadline - time.monotonic()))
        self._threads = [t for t in self._threads if t.is_alive()]

    def _run(self, job: ShadowJob) -> None:
        """The network call only; the store is never touched from this thread."""
        from vesper.core.cascade import Check, run_verified

        record, config = job.record, job.config
        started = time.perf_counter()
        try:
            result = run_verified(
                [config], job.messages, lambda text: Check(bool(text.strip()), "empty answer"),
                vault=self._vault, gate=self._gate, client=self._client, repairs=0,
            )  # fmt: skip
            record.executed = config.executed_id
            record.tier = config.tier
            completion = result.completion
            # Its spend counts, a billed failure's too (governor.costs_by_model).
            by_model = costs_by_model(result.outputs, result.attempts, job.cost.estimates_usd)
            record.cost_usd = sum(by_model.values())
            record.cost_detail = {**(record.cost_detail or {}),
                                  "by_model": by_model_detail(by_model)}  # fmt: skip
            if completion is not None:
                record.tokens_in = completion.tokens_in
                record.tokens_out = completion.tokens_out
                record.output_text = record.output_preview = completion.text
                record.output_hash = hashlib.sha256(completion.text.encode("utf-8")).hexdigest()
                if completion.ttft_ms is not None:
                    record.add_stage_latency("13_first_word", completion.ttft_ms)
            else:
                record.error = result.error
        except Exception as error:  # a shadow must never reach the person as an error
            record.error = f"shadow failed: {type(error).__name__}: {error}"
        record.latency_ms_total = round((time.perf_counter() - started) * 1000)
        self._writer.submit(record)
