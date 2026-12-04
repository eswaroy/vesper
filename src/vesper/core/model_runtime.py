"""What a MODEL capability needs to run: the ladder, the gates, and the budget (Phase 3).

A MODEL capability differs from a TOOL only in its handler (invariant 4): the handler says
what to ask (``messages``) and how to read the answer (``parse``); the executor supplies this
runtime, which asks through the one model path vesper has (``cascade.run_verified``): the cost
governor first, then the lowest rung, the egress gate inside every call, the circuit breaker,
the spec's own verifier as the check, one repair, and escalation exactly one rung.

Built on the request's thread, because the governor and the breaker read the trace store.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from vesper.core.cascade import Check, VerifiedResult, run_verified
from vesper.core.governor import CostCheck, Governor
from vesper.core.provider_config import ProviderConfig

REPAIRS = 1  # repairs on one provider before escalating one rung (model-tiering section 4)


@dataclass(frozen=True, slots=True)
class ModelCall:
    """One MODEL capability's call: the governor's verdict and the cascade's result."""

    cost: CostCheck
    result: VerifiedResult | None  # None when the governor allowed no model
    messages: tuple[Any, ...] = ()  # what was asked (C1: kept beside the call's row)

    @property
    def refused(self) -> str | None:
        return self.cost.reason if self.result is None else None


@dataclass(slots=True)
class ModelRuntime:
    ladder: Sequence[ProviderConfig]  # lowest rung first (model_registry.ladder)
    vault: Any
    gate: Any
    client: Any
    governor: Governor
    breaker: Any = None
    # A local adapter's server id by name (top-tier C3); by default this process's local model.
    adapter_ids: Callable[[str], int] | None = None

    def complete(
        self,
        messages: Sequence[Mapping[str, str]],
        check: Callable[[str], Check],
        *,
        max_tokens: int | None = None,
        schema: Mapping[str, Any] | None = None,
        schema_name: str = "answer",
        adapter: str | None = None,
    ) -> ModelCall:
        """``schema`` (top-tier B4) constrains the local rung's answer to a JSON schema through
        llama-server's grammar; hosted rungs are asked as before and the check still decides.
        ``adapter`` (top-tier C3) asks the local rung to apply that pinned LoRA adapter to this
        call alone; one not loaded is refused here, before anything is asked."""
        local_extra = _response_format(schema, schema_name)
        if adapter is not None:
            ids = self.adapter_ids or _shared_adapter_id
            local_extra = {**(local_extra or {}), "lora": [{"id": ids(adapter), "scale": 1.0}]}
        # Budgeted as what run_verified may do on one provider: the answer and its repair.
        cost = self.governor.check(
            self.ladder, messages, max_output_tokens=max_tokens, calls_per_provider=REPAIRS + 1
        )
        if not cost.allowed:
            return ModelCall(cost, None, tuple(messages))
        result = run_verified(
            cost.allowed, messages, check, vault=self.vault, gate=self.gate, client=self.client,
            breaker=self.breaker, extra={"max_tokens": max_tokens} if max_tokens else None,
            repairs=REPAIRS, local_extra=local_extra,
        )  # fmt: skip
        return ModelCall(cost, result, tuple(messages))


def _response_format(schema: Mapping[str, Any] | None, name: str) -> dict[str, Any] | None:
    """The OpenAI-style field llama-server reads as a grammar, or None without a schema."""
    if schema is None:
        return None
    return {"response_format": {"type": "json_schema",
                                "json_schema": {"name": name, "schema": dict(schema)}}}  # fmt: skip


def _shared_adapter_id(name: str) -> int:
    from vesper.core import local_llm

    return local_llm.shared().adapter_id(name)
