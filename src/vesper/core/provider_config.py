"""Hosted model providers: which model, which key, which sensitivity ceiling.

Kept free of heavy imports so the CLI can list providers without loading httpx.
Model choices were measured on this account's free tiers, not assumed —
see documents/provider-benchmarks.md. Pin exact model ids: aliases such as
``gemini-flash-latest`` change silently and corrupt comparisons across traces.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from vesper.core.enums import Sensitivity, Tier


@dataclass(frozen=True, slots=True)
class Pricing:
    """US dollars per million tokens, from the provider's price list, never estimated.

    ``cached_input`` is what a prompt-cache hit costs per input token (both major providers
    discount a repeated prefix by 50-90%). A free tier is all zeros, and says so.
    """

    input: float = 0.0
    cached_input: float = 0.0
    output: float = 0.0

    def __post_init__(self) -> None:
        if min(self.input, self.cached_input, self.output) < 0:
            raise ValueError("prices cannot be negative")

    @property
    def free(self) -> bool:
        return self.input == self.cached_input == self.output == 0.0

    def cost(self, tokens_in: int, tokens_out: int, cached_in: int = 0) -> float:
        """Dollars for one call. Cached input tokens are part of ``tokens_in``."""
        cached_in = min(max(cached_in, 0), tokens_in)
        fresh = tokens_in - cached_in
        return (
            fresh * self.input + cached_in * self.cached_input + tokens_out * self.output
        ) / 1_000_000


FREE = Pricing()


@dataclass(frozen=True, slots=True)
class ProviderConfig:
    name: str
    base_url: str  # OpenAI-compatible root, without a trailing slash
    secret_name: str  # vault entry holding the API key
    model: str
    tier: Tier
    # The most sensitive content this destination may receive. Free tiers whose terms
    # allow training or human review are NORMAL-only (privacy-egress skill).
    max_sensitivity: Sensitivity
    free_tier: bool
    # No first word within this many seconds -> fail over while nothing is printed yet.
    first_token_timeout_s: float = 10.0
    options: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    # What a call costs. A paid provider must state real prices before its first call: the
    # cost governor refuses a provider that is not free and has no prices (Phase 3).
    pricing: Pricing = FREE

    def __post_init__(self) -> None:
        if not self.free_tier and self.pricing.free:
            raise ValueError(f"{self.name}: a paid provider needs its prices in `pricing`")

    @property
    def executed_id(self) -> str:
        """Value written to ``traces.executed``."""
        return f"{self.name}/{self.model}"


GEMINI = ProviderConfig(
    name="gemini",
    base_url="https://generativelanguage.googleapis.com/v1beta/openai",
    secret_name="gemini_api_key",  # noqa: S106 - vault entry name, not a secret
    # Measured 2026-09-15: first word 1.5 s. gemini-3.8-flash / 3.5-flash took 17-20 s
    # on the free tier regardless of reasoning_effort; 2.5-flash is unavailable.
    model="gemini-3.5-flash-lite",
    tier=Tier.HOSTED,
    max_sensitivity=Sensitivity.NORMAL,  # unpaid terms: used for training, human review
    free_tier=True,
)

GROQ = ProviderConfig(
    name="groq",
    base_url="https://api.groq.com/openai/v1",
    secret_name="groq_api_key",  # noqa: S106 - vault entry name, not a secret
    # Measured 2026-09-15: first word 1.3 s with reasoning_effort=low.
    model="openai/gpt-oss-120b",
    tier=Tier.HOSTED,
    max_sensitivity=Sensitivity.NORMAL,  # terms not yet reviewed: treat as NORMAL-only
    free_tier=True,
    options=MappingProxyType({"reasoning_effort": "low"}),
)

PROVIDERS: Mapping[str, ProviderConfig] = MappingProxyType({"gemini": GEMINI, "groq": GROQ})

# Primary first, fallback second (decided 2026-09-15).
DEFAULT_ORDER: tuple[str, ...] = ("gemini", "groq")
