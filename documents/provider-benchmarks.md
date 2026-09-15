# Provider Benchmarks and Decisions

**Date:** 2026-09-15 · **Accounts:** Google AI Studio (free tier), Groq (free tier)
**Method:** OpenAI-compatible streaming chat completions, prompt *"In two sentences, what is a B-tree and why do databases use it?"*, mean of 2 runs per model. Small samples: re-measure before relying on differences under ~0.5 s.

## Models available to these keys

Listed via each provider's `/models` endpoint. **Listed does not mean usable** — `gemini-2.5-flash` is listed but returns *"no longer available to new users"*.

## Time to first word

| Provider | Model | Setting | First word | Total | Verdict |
|---|---|---|---|---|---|
| Gemini | gemini-3.8-flash | reasoning_effort=low | 17.5 s | 18.0 s | ❌ unusable interactively |
| Gemini | gemini-3.8-flash | reasoning_effort=none | 20.2 s | 32.7 s | ❌ |
| Gemini | gemini-3.5-flash | reasoning_effort=none | 20.0 s | 20.3 s | ❌ |
| Gemini | gemini-3.1-flash-lite | — | 7.7 s | 7.9 s | ❌ too slow |
| Gemini | gemini-2.5-flash | reasoning_effort=none | — | — | ❌ 404, unavailable |
| **Gemini** | **gemini-3.5-flash-lite** | — | **1.5 s** | **1.8 s** | ✅ **primary** |
| **Groq** | **openai/gpt-oss-120b** | **reasoning_effort=low** | **1.3 s** | **1.4 s** | ✅ **fallback** |
| Groq | openai/gpt-oss-20b | reasoning_effort=low | 1.7 s | 1.7 s | ✅ spare |

The 17–20 s delays on full Flash models persisted with thinking disabled, so the cause is the free tier's handling of those models, not hidden reasoning.

## Decisions

- **Primary `gemini-3.5-flash-lite`, fallback `openai/gpt-oss-120b`** (Groq, `reasoning_effort=low`). Configured in `src/vesper/core/provider_config.py`.
- **Exact model ids, never aliases** such as `gemini-flash-latest`: an alias silently changes which model answers and corrupts comparisons across months of traces.
- **10 s first-word timeout per provider.** If the primary produces no answer text in 10 s, vesper switches to the fallback while nothing has been printed. It never switches after text was shown.
- Groq's measured first word is slightly faster; Gemini stays primary as decided. Revisit with more samples once real traces exist (`latency_by_stage.13_first_word` on attempt rows).

## Stream format observed

| | Gemini | Groq |
|---|---|---|
| Answer text | `choices[].delta.content` | `choices[].delta.content` |
| Internal fields (never shown) | `extra_content` | `reasoning`, `channel` |
| Usage | final `usage` with `stream_options.include_usage` | `usage` and `x_groq.usage` |
| Hidden reasoning tokens | `total_tokens − prompt − completion` | `completion_tokens_details.reasoning_tokens` |

`tokens_out` is recorded as `total_tokens − prompt_tokens`, so hidden reasoning — billed as output — is counted.

## Data-use terms (why both are NORMAL-only)

From the Gemini API terms for **unpaid** services, fetched 2026-09-15:

> "Google uses the content you submit to the Services and any generated responses to provide, improve, and develop Google products and services and machine learning technologies"
>
> "human reviewers may read, annotate, and process your API input and output"
>
> "Do not submit sensitive, confidential, or personal information to the Unpaid Services."

Groq's terms have not been reviewed, so Groq is also treated as NORMAL-only. The Phase 0 egress gate (`src/vesper/safety/sensitivity.py`) refuses CRITICAL and HIGH content before any network call, with no override.
