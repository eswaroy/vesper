---
name: model-tiering
description: Decide whether a vesper task needs a model at all, and if so which tier — the least-powerful-sufficient-technology rule, the technology decision table, the local/hosted-small/specialist/frontier ladder, the model cascade and circuit breaker, hardware limits on local inference, and the cost governor with budget caps and prompt caching. Load whenever a design would add an LLM call, pick a model or tier, set a tier_hint, write a prompt, touch core/cascade.py or core/governor.py, or when asked how to make something cheaper or faster.
---

# Model tiering and cost

**Governing rule: the least powerful technology that clears the quality bar.**

Invariant 3. The most common architectural mistake in systems like this is **using generation where a function call would do**.

---

## 1. First question: does this need a model at all?

| Task | Correct level | Why not higher |
|---|---|---|
| Format conversion, file ops, media, archives | **TOOL** | Deterministic. A model is slower, costlier, and can fail |
| Launching apps, scheduling, notifications | **ACTION-1** | It is an OS API call |
| Spreadsheet / document manipulation | **ACTION-1** file-level | Never open the app when you can edit the file |
| Normalisation, hashing, dedup, format checks | **Rules** | Deterministic problems have deterministic solutions |
| Input token / cost estimation | **Rules** | Tokenizers count exactly. Predicting a computable number is absurd |
| Structured PII | **Rules + off-the-shelf NER** | Regex for card numbers is 100% precise |
| Capability selection | **Bi-encoder + rules** | 200 descriptions, one matmul. An LLM here is absurd |
| Triage, complexity, risk, format | **Frozen embeddings + linear heads** | The embedding already encodes the semantics |
| Success prediction, staleness, length | **GBT + calibration** | Tabular, mixed features, thousands of rows. GBTs dominate this regime |
| Semantic similarity, cache, retrieval | **Off-the-shelf embeddings** | Solved problem |
| Reranking | **Off-the-shelf cross-encoder** | bge-reranker is strong and free |
| Answer quality scoring | **Small fine-tuned cross-encoder** | Needs joint attention, but it is scoring not generation; 22-100M suffices |
| Groundedness | **Fine-tuned NLI** | Purpose-built, tiny, fast |
| Parameter extraction, query rewriting | **LoRA 1.5B + grammar constraints** | Generative but narrow and short |
| Domain-specialised generation | **LoRA 1.5-3B, hosted** | Where distillation pays off |
| Planning, tool-code generation, hard reasoning | **Frontier** | What they are for. One-time generation cost amortises forever |

**The heuristic:**
- Discriminative task (classify, score, rank, match) -> small model on frozen features
- Generative task -> small LLM minimum
- Deterministic task -> **no model at all**

---

## 2. The economic insight that drives everything

Moving a task from the model tier to the tool tier improves **cost, latency, reliability, reproducibility and privacy simultaneously**. There is no trade-off to manage.

That is why routing order is:

```
cache -> tool -> action -> local model -> hosted small -> your specialist -> frontier
```

Tools and actions jump ahead of every model. When a recurring task could be a tool, the right answer is almost never "route it to a cheaper model" — it is "write the tool" (see `capability-factory`).

**Tool coverage %** — the share of requests handled with zero model calls — is the project's headline metric, not cost saved.

---

## 3. The model tier ladder

| Tier | Model | Cost | Speed | Use for |
|---|---|---|---|---|
| **Local** (built 2026-10-03, `core/local_llm.py`) | Qwen3.5-2B GGUF, Q4_K_M (IQ3_M when the GPU limit is reached), llama.cpp CUDA on the MX450 | $0 | GPU: 40 tok/s, 263 tok/s prefill; CPU: 14 tok/s, 88 tok/s prefill | The backup after the hosted rungs; the only tier for HIGH/CRITICAL; answers, never dispatches |
| **Hosted small** | Llama-3.1-8B / Qwen2.5-7B on Groq, Together, DeepInfra | ~$0.10-0.30/M tok | 20-100x the laptop | General cheap tier, extraction, disambiguation, plan drafting |
| **Your specialist** | LoRA adapters on hosted base models | near base price | same | Distilled domain tasks |
| **Frontier** | Claude / GPT class | $3-15/M tok | 1-5s TTFT | Hard reasoning, long context, planning, capability generation |

### Local inference is capped at 1.5B — this is hardware, not preference

| Constraint | Number |
|---|---|
| Memory bandwidth (LPDDR4X-4266, dual channel) | ~68 GB/s theoretical, 35-45 usable |
| Qwen2.5-1.5B Q4 | 1.0 GB, 18-25 tok/s, ~2-3s prefill on 1K |
| Qwen2.5-3B Q4 | 2.0 GB, 9-14 tok/s, 4-7s prefill — marginal |
| Qwen2.5-7B Q4 | 4.7 GB, 4-6 tok/s — pushes 16GB into swap |
| Usable RAM after Windows + browser | ~6-7 GB |
| Sustained load | Thin chassis throttles after 60-90s |

**Prefill, not generation, is the bottleneck. Keep local prompts under ~800 tokens.** Anything needing long context goes hosted. A local 3B/7B general tier is on the banned list.

**The owner's measured exception (2026-10-03):** Qwen3.5-2B resident on the MX450's 2 GB of VRAM, not in RAM: Q4_K_M peaks at 1,459 MiB, IQ3_M at 1,261 MiB, 4.4-5.2 s for a 786-token prompt; on the CPU alone 11 s. Allowed only inside `core/local_llm.Limits` (80% of the card, 256 MiB left, a 92%/87 C/1 GB-RAM watchdog, a job-object memory cap). The 1.5B cap stands for anything RAM-resident.

### The local tier (plan Revision 2 gated it to Phase 5; built 2026-10-03 by the owner's decision)

- **`core/local_llm.py`**, rung 3 after the two free hosted models; started on demand, unloaded when idle, bounded by `Limits`; every limit tested live (handover 4.15).
- **A HIGH or CRITICAL request that needs a model is answered locally**: the egress gate refuses it to each hosted rung before anything is sent, and the cascade goes on to the local one. When the local rung cannot run safely now, it is refused with a clear message, never escalated off-machine.
- **It answers; it never dispatches.** Measured as the interpreter alone on the golden set: 13 wrong dispatches in 74 readings (Gemini 0), so its choice of a capability or a screen action is never followed.
- **Specialists (2026-10-07, branch `local-models`, `documents/local-models-decision.md`).** Gemma 3 1B-it (coding, summarizing, teaching) and OLMo 2 1B (math) are `local_llm.Family`s of the same one server, **swapped on demand** (never two models on the card), each pinned with its own measured footprint, under the same `Limits`; providers `local-gemma3-1b` / `local-olmo2-1b` with declared `specialties`. A specialist may only take the local rung's place for its specialty, after measurement and the owner's yes; until then a candidate, reached by name only. Everything above (ceiling CRITICAL, never dispatches, never a shadow, never explored first) holds for them by tier.
- **The CPU mode runs llama.cpp's CPU-only build** (`tools/llama.cpp-cpu`): the CUDA build with the GPU hidden crashed in 15 of 39 measured CPU runs.

**Unaffected by any of this:** every discriminative model runs comfortably on CPU — bge-small embedding ~15ms, MiniLM cross-encoder ~25ms, GBT/LR heads <1ms, small NLI ~30ms. The infrastructure that makes this project interesting is not GPU-bound.

---

## 4. Cascade and circuit breaker

```
try tier N -> verify -> pass? done
                     -> fail, repairable? repair once or twice at tier N
                     -> fail? escalate to tier N+1
                     -> exhausted? surface with diagnosis
```

- **Escalate exactly one tier at a time.** Jumping to frontier on any failure destroys the cost model and hides which tier was actually sufficient.
- **Circuit breaker per provider:** consecutive failures or timeouts open the breaker, the provider is skipped for a cooldown, and the cascade drops to the next available tier. A dead provider must degrade the system, not hang it.
- Every escalation writes `escalated` and `escalation_reason` to the trace. This is free training data for the success predictor and the distillation set.
- Escalation rate per cluster should **decline monotonically** on a fixed distribution as Flywheel B runs. If it does not, the specialist is not helping — see `evaluation`.

### The sensitivity ceiling overrides the ladder

The sensitivity gate sets a **maximum egress tier** for the request. The cascade may never escalate past it, even if every tier below fails. On exhaustion at the ceiling, surface the result with a note — never silently escalate off-machine. See `privacy-egress`.

---

## 5. Cost governor — prediction without enforcement is not a budget

```yaml
budget:
  monthly_usd_cap: 20.00
  per_request_usd_cap: 0.15
  warn_at_pct: 70
  hard_stop_action: LOCAL_ONLY      # LOCAL_ONLY | ASK | REFUSE
  per_capability_caps:
    model.generate_docs: 0.30
    planner.frontier: 0.05
  reset_day: 1
```

- Pre-flight check at stage 11, using the **output-length predictor** (a GBT with free labels from traces).
- Warning at 70%. Degraded mode at 100%: frontier disabled; tools, actions, local and hosted-small keep working. A large share of the capability set is unaffected — surface that rather than failing.
- `vesper cost` shows month-to-date by capability, tier and day. Every call writes to `budget_ledger`.
- Shadow-execution spend counts against the budget.

### Enable prompt caching on day one of frontier usage

Both major providers support it. Repeated system prompts and capability catalogues — which is most planner traffic — get **50-90% discounts for near-zero implementation effort**. Structure prompts so the stable prefix (system prompt, capability catalogue) comes first and the variable part last.

For current model IDs, pricing, caching semantics and parameters, **load the `claude-api` skill rather than answering from memory** — that information changes.

---

## 6. Prompt construction rules

- **Additive context only.** Add what the API cannot know: retrieved corpus chunks, stated preferences, active project state, prior decisions, extracted constraints.
- **Never rewrite the user's words with a small model before sending to a frontier model.** Frontier models handle messy input well; a 1.5B rewrite drops implicit context, commits to one interpretation, and invents requirements. This is on the banned list.
- When you must compress to fit context, compression is **extractive** (sentence scoring and budgeted selection), because extractive compression cannot hallucinate.
- Constrain output structurally wherever possible: JSON schema / grammar constraints, not "please respond in JSON". For local models use **GBNF grammar-constrained decoding** so malformed JSON is structurally impossible.
- Prompts are versioned code, stored with the handler. A prompt change is a capability version bump and needs a golden-set number like any other change.

---

## 7. Offline mode

Explicit mode, not per-request failures.

- Auto-detect network loss; also `vesper --offline`
- Registry filters out `requires_network: true` capabilities
- Cascade drops to the local rung (`core/local_llm.py`) when it can run safely; otherwise model-requiring requests are queued or refused with a clear message
- Corpus retrieval, all tools and all actions continue working normally
- On invoking an unavailable capability: say clearly that it needs network, and offer the nearest offline alternative
- Queue frontier-requiring jobs for when connectivity returns

---

## 8. Implementation (built in Phase 0, Step 4)

| Piece | Where | Rule |
|---|---|---|
| Provider config | `core/provider_config.py` | Exact model ids, measured (`documents/provider-benchmarks.md`). No httpx import, so the CLI stays fast |
| Streaming client | `core/providers.py:stream_chat` | The only way to call a provider. Runs the egress gate first; shows only `delta.content`, never `reasoning` |
| Fallback | `core/cascade.py:run_cascade` | Fail over on any error before the first word, including the 10 s first-word timeout. **Never after text was shown** |
| Request lifecycle | `core/orchestrator.py:ask` | Stages 1, 4, 5, 13, 16, 17; parent trace + one child row per attempt |

Measured realities that shaped this — do not "simplify" them away:

- On the free tier, `gemini-3.8-flash` and `gemini-3.5-flash` take **17-20 s to the first word** even with `reasoning_effort=none`. The first-word timeout exists because of this.
- Models appear in `/models` that are not usable (`gemini-2.5-flash` → 404). Verify with a real request before configuring a model.
- `tokens_out = total_tokens - prompt_tokens`: hidden reasoning is billed as output and must be counted.
- Provider failover is **not** escalation: `escalated` stays empty. Escalation means a quality-driven move up a tier (Phase 3).
- Phase 0 cost is `0.0` because both providers are free tiers. Before any paid key is used, add pricing to `ProviderConfig` and the Phase 3 governor.

### Phase 3 additions

| Piece | Where | Rule |
|---|---|---|
| Pricing | `ProviderConfig.pricing` (`Pricing`: input, cached input, output, $/M tokens) | Both providers are `FREE`. A paid provider with no prices is refused at construction |
| Cost governor | `core/governor.py`, stage 11 of `orchestrator.ask` | Runs before every model call. Input estimate = UTF-8 bytes + 8/message (an upper bound: byte-level BPE), output = the call's `max_tokens` or 2,048. Month-to-date = `TraceStore.spend_since` over `traces_costed` (one ledger, no second table). `LOCAL_ONLY` at 100% turns paid providers off; `REFUSE` stops all model calls; `ASK` is not built. Verdict in `cost_detail`. **Caps are cumulative in ladder order** (a fallback or escalation spends on top of the rungs before it). **A call that failed after its provider accepted it is billed** (`Attempt.billed`, charged at its estimate); `costs_by_model` itemises every row's cost into `cost_detail.by_model`, which `vesper cost` groups by. A streamed answer sends the output bound as `max_tokens` to paid providers only (second Phase 3 audit, 2026-09-27) |
| Prompt caching | `Completion.cached_tokens_in`, from `usage.prompt_tokens_details.cached_tokens` | The providers cache prefixes themselves; vesper orders prompts stable-first and bills cached tokens at the cached price |
| `vesper cost` | `cli/cost.py` | Month-to-date by tier, model and day; read-only, counts and dollars only |
| Model registry | `core/model_registry.py` (`MODELS`, `ladder`, `next_rung`) | One record per model: rung, evidence grade, status. Pins stay in `provider_config.py`; `check_consistent()` keeps them in step. Ladder: flash-lite (1), gpt-oss-120b (2) |
| Admission gate | `model_registry.admit` | The owner's `vesper compare` verdicts: ≥ 20 decided head-to-head, one-sided sign test p ≤ 0.05, median time ≤ 2× the incumbent's. **Recommends only**; the owner changes the pin |
| Circuit breaker | `cascade.TraceBreaker` | 3 consecutive failed calls → skipped for 120 s, then half-open. Memory = attempt rows (`error_kind` in `params_json`), so it survives between one-shot commands |
| Verified cascade | `cascade.run_verified(ladder, messages, check)` | For output a program uses: nothing shown until `check` passes; repair once at the same rung, then escalate exactly one rung; transport failures are failover, not escalation |

**The router** (`core/router.py`, Phase 3) is where a typed request becomes a model call at all: only a question or a request for text that no capability takes, at level NETWORK or below. An instruction nothing does is never answered by a model. The model path is `orchestrator._answer_with_model`, shared by `vesper ask`, the one-shot request and the shell, so every model answer passes the same sensitivity refusal, governor, breaker, policy and shadow sampling.

**Owner's decision (2026-09-26): no paid frontier yet.** The Phase 3 cascade is the two free models, `gemini-3.5-flash-lite` escalating one rung to `openai/gpt-oss-120b`. A paid frontier is added only when escalation data shows the free upper tier falls short, and needs the owner's yes.

## 9. Guardrails

- No generative model on stages 1-6 or 10-11 of the lifecycle (invariant 5)
- No RAM-resident local model above 1.5B (the GPU-resident Qwen3.5-2B inside `local_llm.Limits` is the owner's measured exception, 2026-10-03)
- No prompt rewriting before a frontier call
- No multi-agent debate, no default ensembles
- Escalate one tier at a time, never straight to frontier
- Never escalate past the sensitivity ceiling
- Circuit-break failing providers rather than hanging
- Enforce the budget, do not merely predict it
- Prompt caching on from the first frontier call
- Before adding any model call, state which row of the decision table justifies it. If no row does, it is a tool, a rule, or a linear head
