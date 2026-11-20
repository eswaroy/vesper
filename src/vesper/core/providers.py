"""Streaming chat completions over the OpenAI-compatible APIs of hosted providers.

Every call passes the egress gate *before* any network I/O: this module is the
egress path, so no caller can reach a provider without the check.
"""

import json
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import httpx

from vesper.core.enums import Tier
from vesper.core.provider_config import ProviderConfig
from vesper.safety.secrets import SecretValue
from vesper.safety.sensitivity import EgressGate

Message = Mapping[str, str]
_FIXED_FIELDS = frozenset({"model", "messages", "stream", "stream_options"})


class ProviderError(Exception):
    """A provider call failed. ``partial_text`` is whatever was already streamed."""

    def __init__(
        self, provider: str, kind: str, message: str, *, partial_text: str = "",
        billed: bool = False,
    ) -> None:  # fmt: skip
        super().__init__(f"{provider}: {message}")
        self.provider = provider
        # http_<status> | timeout | connection | stream_error | bad_response | empty_response
        self.kind = kind
        self.partial_text = partial_text
        # The provider had accepted the request (HTTP 200) before it failed, so it generated,
        # and billed, tokens: a stream that broke, timed out or produced only hidden reasoning.
        # The cost governor charges such a call (governor.billed_failures).
        self.billed = billed


@dataclass(frozen=True, slots=True)
class Completion:
    provider: str
    model: str
    text: str
    tokens_in: int | None
    tokens_out: int | None  # includes hidden reasoning tokens, which are billed as output
    ttft_ms: float | None
    total_ms: float
    finish_reason: str | None
    # Input tokens served from the provider's prompt cache (part of ``tokens_in``), from
    # ``usage.prompt_tokens_details.cached_tokens``; None when the provider does not say.
    cached_tokens_in: int | None = None


def message_text(message: Mapping[str, Any]) -> str:
    """A message's text: its content, or the text parts of a multi-part content (an image's
    part has no text)."""
    content = message.get("content", "")
    if isinstance(content, str):
        return content
    return "\n".join(
        str(part.get("text", "")) for part in content if isinstance(part, Mapping)
        and part.get("type") == "text"
    )  # fmt: skip


def images_in(messages: Sequence[Mapping[str, Any]]) -> int:
    """How many image parts the messages carry."""
    return sum(
        1
        for message in messages
        if not isinstance(message.get("content", ""), str)
        for part in message["content"]
        if isinstance(part, Mapping) and part.get("type") == "image_url"
    )


def stream_chat(
    config: ProviderConfig,
    messages: Sequence[Message],
    *,
    api_key: SecretValue,
    gate: EgressGate,
    client: httpx.Client,
    on_text: Callable[[str], None],
    extra: Mapping[str, Any] | None = None,
) -> Completion:
    """Stream one completion, calling ``on_text`` for each piece of answer text.

    ``extra`` adds request fields for one call (``max_tokens``, ``response_format``); it
    can never replace the model, the messages or streaming.

    Raises EgressBlockedError (nothing sent) or ProviderError.
    """
    # Every text part passes the gate. An image's pixels cannot be read by it: an image goes
    # only to a model that says it reads them, and only after the person agreed to send it
    # (the capability that attaches one asks first: capabilities/models/images.py).
    if images_in(messages) and not config.accepts_images:
        raise ProviderError(
            config.name, "unsupported_input", f"{config.executed_id} does not read images"
        )
    # The local rung runs on this machine: a planted canary in its prompt is not leaving (S2).
    gate.check(
        "\n".join(message_text(message) for message in messages),
        destination=config.executed_id,
        ceiling=config.max_sensitivity,
        **({"leaves": False} if config.tier is Tier.LOCAL else {}),
    )
    body = {
        "model": config.model,
        "messages": [dict(message) for message in messages],
        "stream": True,
        "stream_options": {"include_usage": True},
        **config.options,
        **{k: v for k, v in (extra or {}).items() if k not in _FIXED_FIELDS},
    }
    timeout = httpx.Timeout(connect=5.0, read=config.first_token_timeout_s, write=10.0, pool=5.0)
    started = time.perf_counter()
    pieces: list[str] = []
    ttft_ms: float | None = None
    usage: Mapping[str, Any] | None = None
    finish_reason: str | None = None
    accepted = False  # the provider answered 200: from here on, a failure was billed

    def fail(kind: str, message: str) -> ProviderError:
        return ProviderError(
            config.name, kind, message, partial_text="".join(pieces), billed=accepted
        )

    try:
        with client.stream(
            "POST",
            f"{config.base_url}/chat/completions",
            json=body,
            headers={"Authorization": f"Bearer {api_key.reveal()}"},
            timeout=timeout,
        ) as response:
            if response.status_code != 200:
                raise fail(
                    f"http_{response.status_code}",
                    f"HTTP {response.status_code}: {_error_detail(response)}",
                )
            accepted = True
            for line in response.iter_lines():
                waited = time.perf_counter() - started
                if ttft_ms is None and waited > config.first_token_timeout_s:
                    raise fail("timeout", f"no answer within {config.first_token_timeout_s:g} s")
                if not line.startswith("data:"):
                    continue  # blank separators and ": keep-alive" comments
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                try:
                    event = json.loads(payload)
                except json.JSONDecodeError:
                    raise fail("bad_response", "unreadable stream event") from None
                if event.get("error"):
                    raise fail("stream_error", _message_of(event["error"]))
                for choice in event.get("choices") or ():
                    # Only `content` is the answer. `reasoning`, `channel` and
                    # `extra_content` are internal and are never shown or stored as it.
                    piece = (choice.get("delta") or {}).get("content")
                    if piece:
                        if ttft_ms is None:
                            ttft_ms = (time.perf_counter() - started) * 1000
                        pieces.append(piece)
                        on_text(piece)
                    finish_reason = choice.get("finish_reason") or finish_reason
                usage = event.get("usage") or (event.get("x_groq") or {}).get("usage") or usage
    except httpx.TimeoutException:
        raise fail("timeout", f"timed out after {time.perf_counter() - started:.1f} s") from None
    except httpx.HTTPError as exc:
        raise fail("connection", f"connection failed ({type(exc).__name__})") from None

    text = "".join(pieces)
    if not text:
        raise fail("empty_response", f"no answer text (finish_reason={finish_reason})")
    tokens_in, tokens_out = _token_counts(usage)
    cached = ((usage or {}).get("prompt_tokens_details") or {}).get("cached_tokens")
    return Completion(
        provider=config.name,
        model=config.model,
        text=text,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        ttft_ms=ttft_ms,
        total_ms=(time.perf_counter() - started) * 1000,
        finish_reason=finish_reason,
        cached_tokens_in=cached if isinstance(cached, int) and cached >= 0 else None,
    )


def _token_counts(usage: Mapping[str, Any] | None) -> tuple[int | None, int | None]:
    if not usage:
        return None, None
    prompt = usage.get("prompt_tokens")
    total = usage.get("total_tokens")
    if isinstance(prompt, int) and isinstance(total, int) and total >= prompt:
        return prompt, total - prompt  # counts hidden reasoning tokens as output
    completion = usage.get("completion_tokens")
    return (prompt if isinstance(prompt, int) else None), (
        completion if isinstance(completion, int) else None
    )


def _error_detail(response: httpx.Response) -> str:
    raw = response.read().decode("utf-8", errors="replace")
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return raw[:200].strip() or response.reason_phrase
    if isinstance(parsed, list) and parsed:  # Gemini wraps errors in a list
        parsed = parsed[0]
    if isinstance(parsed, dict) and "error" in parsed:
        return _message_of(parsed["error"])
    return raw[:200].strip()


def _message_of(error: Any) -> str:
    if isinstance(error, dict):
        return str(error.get("message") or error.get("status") or error)[:300]
    return str(error)[:300]
