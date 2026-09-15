"""Provider fallback for plain model answers (Phase 0 form of the plan's cascade).

Rules:
- Try providers in order. Fail over on any failure *before the first word is shown*.
- Never fail over once text has been streamed: printed words cannot be taken back,
  and a second answer spliced onto the first would be worse than an honest error.
- Each provider applies its own sensitivity ceiling (the gate runs inside the client),
  so a fallback can never receive content its primary refused.

Phase 3 extends this with verification, repair, escalation and circuit breakers.
"""

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import httpx

from vesper.core.enums import Tier
from vesper.core.provider_config import ProviderConfig
from vesper.core.providers import Completion, Message, ProviderError, stream_chat
from vesper.safety.secrets import SecretsVault, VaultError
from vesper.safety.sensitivity import EgressBlockedError, EgressGate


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


def run_cascade(
    providers: Sequence[ProviderConfig],
    messages: Sequence[Message],
    *,
    vault: SecretsVault,
    gate: EgressGate,
    client: httpx.Client,
    on_text: Callable[[str], None],
) -> CascadeResult:
    attempts: list[Attempt] = []
    errors: list[str] = []
    blocked: EgressBlockedError | None = None

    for config in providers:
        outcome = _try_provider(
            config, messages, vault=vault, gate=gate, client=client, on_text=on_text
        )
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
) -> _ProviderOutcome:
    started_at = time.time()
    started = time.perf_counter()
    emitted = 0

    def forward(piece: str) -> None:
        nonlocal emitted
        emitted += len(piece)
        on_text(piece)

    def attempt(kind: str | None, error: str | None, ttft_ms: float | None = None) -> Attempt:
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
        )

    try:
        api_key = vault.require([config.secret_name])[config.secret_name]
    except VaultError as exc:  # includes MissingSecretsError
        message = f"{config.name}: {exc}"
        return _ProviderOutcome(attempt=attempt("missing_secret", message), error=message)

    try:
        completion = stream_chat(
            config, messages, api_key=api_key, gate=gate, client=client, on_text=forward
        )
    except EgressBlockedError as exc:
        # Nothing was sent, so this is not recorded as an attempt.
        return _ProviderOutcome(blocked=exc, error=str(exc))
    except ProviderError as exc:
        return _ProviderOutcome(
            attempt=attempt(exc.kind, str(exc)), error=str(exc), partial_text=exc.partial_text
        )
    return _ProviderOutcome(completion=completion, attempt=attempt(None, None, completion.ttft_ms))
