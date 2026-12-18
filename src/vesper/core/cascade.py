"""The model cascade: provider fallback, a circuit breaker, and verified escalation.

Two ways to ask, because what the person has already seen differs:

- ``run_cascade`` **streams** a plain answer as it arrives. It fails over to the next
  provider on any failure *before the first word is shown*, and never after: printed words
  cannot be taken back, and a second answer spliced onto the first would be worse than an
  honest error. A failover is not an escalation (``escalated`` stays false).
- ``run_verified`` asks for output a program will use (parameters, a document's markdown).
  Nothing is shown until a check has passed, so it can do what streaming cannot: **repair**
  a failure the check calls repairable (once, same model, with the reason fed back), then
  **escalate exactly one rung** (the next model on the ladder), then surface the diagnosis.
  Never straight to the top: that hides which rung was actually sufficient.

Each provider applies its own sensitivity ceiling (the gate runs inside the client), so a
fallback or an escalation can never receive content its predecessor refused.

**Circuit breaker.** A provider whose last ``BREAKER_FAILURES`` calls all failed is skipped
for ``BREAKER_COOLDOWN_S`` after the most recent failure, then tried again once (half-open);
another failure restarts the cooldown. Its state is read from the provider's own attempt rows
in the trace store (``TraceStore.recent_provider_attempts``), not kept in memory, so a
one-shot command learns what the previous one saw. A skipped provider is recorded as an
attempt with ``error_kind = circuit_open`` and nothing sent. A dead provider degrades the
system to the next one; it never hangs it.
"""

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from vesper.core.enums import Tier
from vesper.core.provider_config import ProviderConfig
from vesper.core.providers import Completion, Message, ProviderError, stream_chat
from vesper.safety.secrets import SecretsVault, VaultError
from vesper.safety.sensitivity import EgressBlockedError, EgressGate

BREAKER_FAILURES = 3  # consecutive failed calls that open the breaker
BREAKER_COOLDOWN_S = 120.0  # how long an open breaker skips the provider
CIRCUIT_OPEN = "circuit_open"
# Not the provider's fault: a missing key is configuration, and a skip sent nothing.
_NOT_FAILURES = frozenset({"missing_secret", CIRCUIT_OPEN})
REPAIR_PROMPT = "That answer was rejected: {reason}. Answer again, fixing only that."


@dataclass(frozen=True, slots=True)
class Attempt:
    """One provider call. Written to the trace store as a child row."""

    provider: str
    model: str
    tier: Tier
    started_at: float  # epoch seconds
    latency_ms: float
    ttft_ms: float | None
    error_kind: str | None  # None means success
    error: str | None
    emitted_chars: int
    billed: bool = False  # failed after the provider accepted the call: charged all the same
    # The local rung only: which quantisation and device answered ("qwen3.5-2b-q4_k_m on the
    # GPU"), or why it could not run; into the attempt row's params_json.
    served_by: str | None = None


@dataclass(frozen=True, slots=True)
class CascadeResult:
    completion: Completion | None
    attempts: tuple[Attempt, ...]
    blocked: EgressBlockedError | None  # set when a provider refused the content
    partial_text: str
    error: str | None

    @property
    def answered(self) -> bool:
        return self.completion is not None


# ------------------------------------------------------------------ circuit breaker
class Breaker(Protocol):
    def why_open(self, config: ProviderConfig) -> str | None:
        """A sentence when the provider must be skipped now; None when it may be called."""
        ...


class TraceBreaker:
    """A circuit breaker whose memory is the trace store's attempt rows."""

    def __init__(
        self,
        recent: Callable[[str, int], Sequence[Mapping[str, Any]]],
        clock: Callable[[], float] = time.time,
        failures: int = BREAKER_FAILURES,
        cooldown_s: float = BREAKER_COOLDOWN_S,
    ) -> None:
        self._recent = recent  # (executed id, limit) -> attempt rows, newest first
        self._clock = clock
        self.failures = failures
        self.cooldown_s = cooldown_s

    def why_open(self, config: ProviderConfig) -> str | None:
        rows = [
            row
            for row in self._recent(config.executed_id, self.failures * 4)
            if _error_kind(row) not in _NOT_FAILURES
        ][: self.failures]
        if len(rows) < self.failures or any(row.get("error") is None for row in rows):
            return None
        waited = self._clock() - float(rows[0]["ts"])
        if waited >= self.cooldown_s:
            return None  # half-open: one more try
        return (
            f"circuit open: its last {self.failures} calls failed, the latest "
            f"{waited:.0f} s ago; skipped for {self.cooldown_s - waited:.0f} s more"
        )


def _error_kind(row: Mapping[str, Any]) -> str | None:
    params = row.get("params_json")
    return params.get("error_kind") if isinstance(params, Mapping) else None


def _skip(config: ProviderConfig, breaker: Breaker | None) -> Attempt | None:
    why = breaker.why_open(config) if breaker is not None else None
    if why is None:
        return None
    return Attempt(
        provider=config.name, model=config.model, tier=config.tier, started_at=time.time(),
        latency_ms=0.0, ttft_ms=None, error_kind=CIRCUIT_OPEN, error=why, emitted_chars=0,
    )  # fmt: skip


def _bounded(config: ProviderConfig, extra: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
    """``extra`` with the answer's bound as this provider takes it: its own ``answer_tokens``
    (what the governor priced) over the call's ``max_tokens``, in its ``output_cap_field``."""
    bound = config.answer_tokens or (extra or {}).get("max_tokens")
    if bound is None:
        return extra
    rest = {name: value for name, value in (extra or {}).items() if name != "max_tokens"}
    return {**rest, config.output_cap_field: bound}


# ------------------------------------------------------------------ streamed answers
def run_cascade(
    providers: Sequence[ProviderConfig],
    messages: Sequence[Message],
    *,
    vault: SecretsVault,
    gate: EgressGate,
    client: httpx.Client,
    on_text: Callable[[str], None],
    breaker: Breaker | None = None,
    paid_max_tokens: int | None = None,
) -> CascadeResult:
    """Stream one answer, failing over before the first word only.

    ``paid_max_tokens`` is the cost governor's output bound: sent to a paid provider in its own
    field (``ProviderConfig.output_cap_field``), so the estimate the budget was checked against
    is really an upper bound; a paid model with its own ``answer_tokens`` is sent that, which is
    what the governor priced for it. A free tier is sent none (its answers are never cut short
    to save nothing).
    """
    attempts: list[Attempt] = []
    errors: list[str] = []
    blocked: EgressBlockedError | None = None

    for config in providers:
        skipped = _skip(config, breaker)
        if skipped is not None:
            attempts.append(skipped)
            errors.append(f"{config.name}: {skipped.error}")
            continue
        capped = paid_max_tokens is not None and not config.pricing.free
        outcome = _try_provider(
            config, messages, vault=vault, gate=gate, client=client, on_text=on_text,
            extra={"max_tokens": paid_max_tokens} if capped else None,
        )  # fmt: skip
        if outcome.attempt is not None:
            attempts.append(outcome.attempt)
        if outcome.completion is not None:
            return CascadeResult(outcome.completion, tuple(attempts), None, "", None)
        if outcome.blocked is not None:
            blocked = outcome.blocked
        errors.append(outcome.error or f"{config.name}: unknown failure")
        if outcome.attempt is not None and outcome.attempt.emitted_chars:
            # Text already reached the user: an honest error beats a spliced second answer.
            return CascadeResult(
                None, tuple(attempts), blocked, outcome.partial_text, outcome.error
            )

    return CascadeResult(None, tuple(attempts), blocked, "", "; ".join(errors) or "no providers")


# ------------------------------------------------------------------ verified output
@dataclass(frozen=True, slots=True)
class Check:
    """A verifier's verdict on one model output."""

    passed: bool
    reason: str = ""
    repairable: bool = False  # worth asking the same model again with the reason
    value: Any = None  # the parsed, checked output (and whatever the caller wants back)
    # A check that could not run (BROKEN) means vesper's own code is wrong: never a pass,
    # never escalated to another model, which could not fix it. Stop and surface.
    final: bool = False


@dataclass(frozen=True, slots=True)
class VerifiedResult:
    value: Any  # what ``check`` produced for the accepted output; None when nothing passed
    completion: Completion | None
    config: ProviderConfig | None  # the model whose output was accepted
    attempts: tuple[Attempt, ...]
    escalated: bool
    escalation_reason: str | None
    repaired: bool
    blocked: EgressBlockedError | None
    error: str | None  # why nothing passed, in a sentence
    checks: tuple[tuple[str, str], ...] = ()  # (model, "pass" or the reason) per output
    # Every output received, accepted or not: each was billed, so each is counted in spend
    # and tokens (a repaired or escalated call costs its rejected outputs too).
    outputs: tuple[tuple[ProviderConfig, Completion], ...] = ()
    # Every rung the gate refused, nothing sent (the talk plan's P0, 2026-12-18): kept when a
    # later rung answers too, so a row can say where it was refused and what was found.
    refusals: tuple[EgressBlockedError, ...] = ()

    @property
    def succeeded(self) -> bool:
        return self.completion is not None and self.error is None

    def tokens(self) -> tuple[int | None, int | None]:
        """Input and output tokens over every output received; None when none reported."""
        ins = [c.tokens_in for _, c in self.outputs if c.tokens_in is not None]
        outs = [c.tokens_out for _, c in self.outputs if c.tokens_out is not None]
        return (sum(ins) if ins else None, sum(outs) if outs else None)


def run_verified(
    ladder: Sequence[ProviderConfig],
    messages: Sequence[Message],
    check: Callable[[str], Check],
    *,
    vault: SecretsVault,
    gate: EgressGate,
    client: httpx.Client,
    breaker: Breaker | None = None,
    extra: Mapping[str, Any] | None = None,
    repairs: int = 1,
    local_extra: Mapping[str, Any] | None = None,
) -> VerifiedResult:
    """Ask the lowest rung; repair, then escalate one rung at a time, on a failed check.

    ``local_extra`` adds request fields for the local rung only (top-tier B4: a
    ``response_format`` schema, which llama-server turns into a grammar); hosted rungs never
    receive it.

    ``ladder`` is lowest rung first (``model_registry.ladder``). A transport failure moves to
    the next provider without counting as an escalation; a *check* failure that is not
    repairable (or has used its repairs) is an escalation, with the reason recorded.
    """
    attempts: list[Attempt] = []
    checks: list[tuple[str, str]] = []
    outputs: list[tuple[ProviderConfig, Completion]] = []
    escalated, reason, repaired = False, None, False
    blocked: EgressBlockedError | None = None
    refusals: list[EgressBlockedError] = []
    last_error = "no model is configured"
    for config in ladder:
        skipped = _skip(config, breaker)
        if skipped is not None:
            attempts.append(skipped)
            last_error = f"{config.name}: {skipped.error}"
            continue
        conversation: list[Message] = list(messages)
        for round_number in range(repairs + 1):
            outcome = _try_provider(
                config, conversation, vault=vault, gate=gate, client=client,
                on_text=_discard, extra=extra, local_extra=local_extra,
            )  # fmt: skip
            if outcome.attempt is not None:
                attempts.append(outcome.attempt)
            if outcome.blocked is not None:
                # Refused by the gate, nothing sent: a rung with a higher ceiling (the local
                # model, 2026-10-03) may still take it; if none does, the result says blocked.
                blocked = outcome.blocked
                refusals.append(outcome.blocked)
                last_error = str(outcome.blocked)
                break
            if outcome.completion is None:
                last_error = outcome.error or f"{config.name}: no answer"
                break  # a transport failure: the next provider, not a repair
            outputs.append((config, outcome.completion))
            verdict = check(outcome.completion.text)
            checks.append((config.executed_id, "pass" if verdict.passed else verdict.reason))
            if verdict.passed:
                return VerifiedResult(
                    verdict.value, outcome.completion, config, tuple(attempts), escalated,
                    reason, repaired, None, None, tuple(checks), tuple(outputs), tuple(refusals),
                )  # fmt: skip
            last_error = f"{config.executed_id}: {verdict.reason}"
            if verdict.final:
                return VerifiedResult(
                    verdict.value, None, config, tuple(attempts), escalated, reason, repaired,
                    None, f"a check could not run ({verdict.reason})", tuple(checks),
                    tuple(outputs), tuple(refusals),
                )  # fmt: skip
            if not verdict.repairable or round_number == repairs:
                escalated, reason = True, last_error
                break
            conversation = [
                *conversation,
                {"role": "assistant", "content": outcome.completion.text},
                {"role": "user", "content": REPAIR_PROMPT.format(reason=verdict.reason)},
            ]
            repaired = True
    if blocked is not None and not outputs:
        said = str(blocked) if last_error == str(blocked) else f"{blocked}; then {last_error}"
        return VerifiedResult(
            None, None, None, tuple(attempts), escalated, reason, repaired, blocked, said,
            tuple(checks), tuple(outputs), tuple(refusals),
        )  # fmt: skip
    return VerifiedResult(
        None, None, None, tuple(attempts), escalated, reason, repaired, None,
        f"no model produced output that passed its check ({last_error})", tuple(checks),
        tuple(outputs), tuple(refusals),
    )  # fmt: skip


def attempts_with_checks(
    attempts: Sequence[Any], checks: Sequence[tuple[str, str]]
) -> list[tuple[Any, str | None]]:
    """Each provider attempt with its output's check verdict ("pass" or the reason).

    A call that failed in transport produced no output, so it has no verdict; every other call
    was checked, in order. The verdict is why an output was accepted, repaired or escalated,
    and belongs on the call's trace row.
    """
    verdicts = iter(checks)
    return [
        (attempt, None if attempt.error is not None else next(verdicts, (None, None))[1])
        for attempt in attempts
    ]


def _discard(piece: str) -> None:
    """Verified output is shown only after its check passes, never as it streams."""


# ------------------------------------------------------------------ one provider call
@dataclass(frozen=True, slots=True)
class _ProviderOutcome:
    completion: Completion | None = None
    attempt: Attempt | None = None
    blocked: EgressBlockedError | None = None
    error: str | None = None
    partial_text: str = ""


def _try_provider(
    config: ProviderConfig,
    messages: Sequence[Message],
    *,
    vault: SecretsVault,
    gate: EgressGate,
    client: httpx.Client,
    on_text: Callable[[str], None],
    extra: Mapping[str, Any] | None = None,
    local_extra: Mapping[str, Any] | None = None,
) -> _ProviderOutcome:
    started_at = time.time()
    started = time.perf_counter()
    emitted = 0

    def forward(piece: str) -> None:
        nonlocal emitted
        emitted += len(piece)
        on_text(piece)

    def attempt(
        kind: str | None, error: str | None, ttft_ms: float | None = None, billed: bool = False
    ) -> Attempt:
        return Attempt(
            provider=config.name,
            model=config.model,
            tier=config.tier,
            started_at=started_at,
            latency_ms=(time.perf_counter() - started) * 1000,
            ttft_ms=ttft_ms,
            error_kind=kind,
            error=error,
            emitted_chars=emitted,
            billed=billed,
        )

    if config.tier is Tier.LOCAL:
        merged = {**(extra or {}), **(local_extra or {})} or None
        return _try_local(config, messages, gate=gate, client=client, on_text=forward,
                          extra=merged, attempt=attempt)  # fmt: skip

    try:
        api_key = vault.require([config.secret_name])[config.secret_name]
    except VaultError as exc:  # includes MissingSecretsError
        message = f"{config.name}: {exc}"
        return _ProviderOutcome(attempt=attempt("missing_secret", message), error=message)

    try:
        completion = stream_chat(
            config, messages, api_key=api_key, gate=gate, client=client, on_text=forward,
            extra=_bounded(config, extra),
        )  # fmt: skip
    except EgressBlockedError as exc:
        # Nothing was sent, so this is not recorded as an attempt.
        return _ProviderOutcome(blocked=exc, error=str(exc))
    except ProviderError as exc:
        return _ProviderOutcome(
            attempt=attempt(exc.kind, str(exc), billed=exc.billed), error=str(exc),
            partial_text=exc.partial_text,
        )  # fmt: skip
    return _ProviderOutcome(completion=completion, attempt=attempt(None, None, completion.ttft_ms))


def _one_system_message(messages: Sequence[Message]) -> list[Message]:
    """Every instruction as one system message, first. Qwen's chat template refuses a second
    ("System message must be at the beginning"), which a hosted model takes without comment: a
    spoken request (the persona, then the spoken rule) answered locally failed with HTTP 500
    (found in W12)."""
    instructions = [m["content"] for m in messages if m["role"] == "system"]
    others = [m for m in messages if m["role"] != "system"]
    if len(instructions) < 2:
        return list(messages)
    return [{"role": "system", "content": "\n\n".join(instructions)}, *others]


def _try_local(
    config: ProviderConfig,
    messages: Sequence[Message],
    *,
    gate: EgressGate,
    client: httpx.Client,
    on_text: Callable[[str], None],
    extra: Mapping[str, Any] | None,
    attempt: Callable[..., Attempt],
) -> _ProviderOutcome:
    """The local rung (core/local_llm.py): started within its memory limits, or refused with
    the reason, one request at a time; nothing it reads leaves the machine. ``config.model``
    names the family (Qwen3.5-2B, or a specialist): another family's server is swapped out."""
    from dataclasses import replace

    from vesper.core import local_llm
    from vesper.safety.secrets import SecretValue

    model = local_llm.shared()
    try:
        with model.serving(config.model) as served:
            label = served.choice.label
            local = replace(config, base_url=served.base_url)
            try:
                completion = stream_chat(
                    local, _one_system_message(messages), api_key=SecretValue("local"), gate=gate,
                    client=client, on_text=on_text, extra=extra,
                )  # fmt: skip
            except EgressBlockedError as exc:  # its ceiling is CRITICAL: kept for completeness
                return _ProviderOutcome(blocked=exc, error=str(exc))
            except ProviderError as exc:
                stopped = model.status().get("last_stop") or ""
                why = f"{exc} ({stopped})" if stopped.startswith("safety stop") else str(exc)
                return _ProviderOutcome(
                    attempt=replace(attempt(exc.kind, why), served_by=label), error=why,
                    partial_text=exc.partial_text,
                )  # fmt: skip
    except local_llm.LocalModelUnavailable as exc:
        message = f"{config.name}: {exc}"
        return _ProviderOutcome(
            attempt=replace(attempt("local_unavailable", message), served_by="not started"),
            error=message,
        )  # fmt: skip
    return _ProviderOutcome(
        completion=completion,
        attempt=replace(attempt(None, None, completion.ttft_ms), served_by=label),
    )
