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

# The kinds of request a local specialist may be assigned (the owner's four, 2026-10-07).
SPECIALTIES: tuple[str, ...] = ("coding", "math", "summarizing", "teaching")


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
    # Whether the model reads an image in a message (Phase 5, passive image Q&A). Only a rung
    # that says so is ever sent one; stream_chat refuses an image to any other.
    accepts_images: bool = False
    # What a person sees when choosing a model (the web page's picker, `vesper models`).
    label: str = ""
    # The kinds of request this model is meant for (2026-10-07, the owner's assignment;
    # documents/local-models-decision.md). Only a local model declares any: a specialist takes
    # the local rung's place for its specialties, never a hosted rung's.
    specialties: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        if not self.free_tier and self.pricing.free:
            raise ValueError(f"{self.name}: a paid provider needs its prices in `pricing`")
        unknown = set(self.specialties) - set(SPECIALTIES)
        if unknown:
            raise ValueError(f"{self.name}: unknown specialties {sorted(unknown)}")
        if self.specialties and self.tier is not Tier.LOCAL:
            raise ValueError(f"{self.name}: only a local model may be a specialist")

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
    # Reads an image in a message: checked live 2026-10-04 (Phase 5 handover 4.13).
    accepts_images=True,
    label="Gemini 3.5 Flash-Lite (Google, free tier)",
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
    label="GPT-OSS 120B (Groq, free tier)",
)

LOCAL = ProviderConfig(
    name="local",
    # llama.cpp's server on 127.0.0.1; the port is chosen each time it starts (core/local_llm.py)
    base_url="http://127.0.0.1",
    secret_name="",  # nothing to unlock: the model runs on this machine
    # Qwen3.5-2B, Q4_K_M or IQ3_M as the GPU allows (the owner's decision, 2026-10-03); the
    # quantisation that answered is the attempt's model (local/qwen3.5-2b-q4_k_m, ...-iq3_m).
    model="qwen3.5-2b",
    tier=Tier.LOCAL,
    max_sensitivity=Sensitivity.CRITICAL,  # nothing it reads leaves the machine
    free_tier=True,
    # Measured 2026-10-03: an 800-token prompt 4.4 s on the GPU, 11 s on the CPU; 3,000 tokens
    # 12 s and 35 s. The server is started before the call, so this counts the prompt only.
    first_token_timeout_s=90.0,
    # Qwen's recommended settings without thinking; an answer is bounded so a runaway
    # generation cannot hold the machine (core/local_llm.Limits.max_tokens).
    options=MappingProxyType(
        {"max_tokens": 1024, "temperature": 0.7, "top_p": 0.8, "top_k": 20}
    ),  # fmt: skip
    label="Qwen3.5 2B (on this machine)",
)

# The owner's two specialists (2026-10-07; documents/local-models-decision.md). Each is a family
# of core/local_llm.py, served by the same one server (swapped on demand, the same limits), with
# the local rung's ceiling: nothing either reads leaves the machine. Candidates: neither is in
# DEFAULT_ORDER, and a request reaches one only when it is named (`vesper compare --with ...`)
# until the owner admits it for a specialty on the measurements.
LOCAL_GEMMA3 = ProviderConfig(
    name="local-gemma3-1b",
    base_url="http://127.0.0.1",
    secret_name="",
    model="gemma-3-1b-it",
    tier=Tier.LOCAL,
    max_sensitivity=Sensitivity.CRITICAL,
    free_tier=True,
    first_token_timeout_s=90.0,
    # Google's own settings (its generation_config.json: sampling, top_k 64, top_p 0.95, at the
    # default temperature 1.0), bounded like every local answer.
    options=MappingProxyType(
        {"max_tokens": 1024, "temperature": 1.0, "top_p": 0.95, "top_k": 64}
    ),  # fmt: skip
    label="Gemma 3 1B (on this machine)",
    specialties=frozenset({"coding", "summarizing", "teaching"}),
)

LOCAL_OLMO2 = ProviderConfig(
    name="local-olmo2-1b",
    base_url="http://127.0.0.1",
    secret_name="",
    model="olmo-2-0425-1b-instruct",
    tier=Tier.LOCAL,
    max_sensitivity=Sensitivity.CRITICAL,
    free_tier=True,
    first_token_timeout_s=90.0,
    # AllenAI's generation_config.json sets no sampling, so its own default is greedy decoding,
    # which is also how OLMo 2's paper scores its math.
    options=MappingProxyType({"max_tokens": 1024, "temperature": 0.0}),
    label="OLMo 2 1B (on this machine)",
    specialties=frozenset({"math"}),
)

PROVIDERS: Mapping[str, ProviderConfig] = MappingProxyType(
    {
        "gemini": GEMINI,
        "groq": GROQ,
        "local": LOCAL,
        "local-gemma3-1b": LOCAL_GEMMA3,
        "local-olmo2-1b": LOCAL_OLMO2,
    }
)

# Primary first, fallback second (decided 2026-09-15); the local model last, after both
# (the owner, 2026-10-03), and the only one a HIGH or CRITICAL request may reach.
DEFAULT_ORDER: tuple[str, ...] = ("gemini", "groq", "local")
