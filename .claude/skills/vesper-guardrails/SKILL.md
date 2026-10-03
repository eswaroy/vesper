---
name: vesper-guardrails
description: The non-negotiable constitution of the vesper personal AI layer — nine design invariants, the banned-work list, phase-order discipline, latency budgets, and stop-and-ask triggers. Load this FIRST before writing or changing any vesper code, capability spec, trigger, model, prompt, or plan. Load it again whenever a request would add a model to a path, add a capability, automate a GUI, auto-promote generated code, skip instrumentation, skip evaluation, or build something from a later phase than the current one.
---

# vesper — Guardrails and Constitution

`vesper` is a **personalised capability router over deterministic tools, OS actions, and a tiered model pool, with learned verification and two self-extension loops.**

It is **not** a chatbot, an LLM wrapper, or a model router. Models are one of three execution backends. The system's job is *resource allocation, execution, verification, and self-extension*.

Full context: `documents/personal-ai-layer-complete-plan.md`. This skill is the enforcement layer.

---

## 1. The nine invariants — violating any of these is how the project fails

| # | Invariant | What it means when you are about to write code |
|---|---|---|
| 1 | **Instrument before you build** | If a code path is not written to the trace store, it does not ship. No exceptions for "I will add logging later." |
| 2 | **Verifier before router** | Never build routing logic for a capability class that has no verifier. System quality is bounded by verification, not routing. |
| 3 | **Least powerful sufficient technology** | Deterministic > discriminative model > small generative > frontier. See `model-tiering`. |
| 4 | **One contract for everything executable** | TOOL, ACTION, MODEL and COMPOSITE differ **only** in their `handler` block. Class-conditional branching anywhere outside executor dispatch is a design failure. |
| 5 | **Nothing on the always-run path exceeds 50ms or invokes a generative model** | Budgets in section 4 below. |
| 6 | **Every mutation is reversible or confirmed** | No exceptions. No "remember my choice" for irreversible operations, ever. |
| 7 | **Generated code is untrusted** until sandboxed, tested, and human-approved | See `capability-factory`. |
| 8 | **Measure or do not ship** | No behavioural change lands without a golden-set number. See `evaluation`. |
| 9 | **The factory generates capabilities, never core logic** | Permanent boundary. Nothing under `core/`, `safety/`, `verify/`, or `memory/` is ever machine-written and auto-promoted. |

---

## 2. Banned work — do not build, do not propose

If asked for one of these, say so plainly, give the reason, offer the sanctioned alternative. If the user reaffirms after hearing the reason, it is their call — proceed and note the decision.

| Banned | Reason | Sanctioned alternative |
|---|---|---|
| Vision / coordinate GUI automation (tier 4) | Breaks on resolution, theme, app version, window position | Automation ladder tiers 1-3, see `action-safety` |
| Autonomous capability registration | Generated code promoted without review is how you get a silent `rm -rf` | Quarantine, tests, human approval |
| Self-modifying orchestrator core | Invariant 9 | Factory writes capabilities only |
| General workflow DSL | You will rebuild LangGraph, worse | Plan DAG + COMPOSITE specs |
| Knowledge graph | Extraction unreliable, schemas drift, maintenance continuous | Hybrid retrieval, see `retrieval-corpus` |
| Episodic/semantic/procedural memory taxonomy | Cognitive vocabulary, not an engineering spec | Four named stores, each with a stated query |
| Memory consolidation / learned forgetting | Solves a scale problem single-user volume will not reach | TTL + explicit delete |
| Continual / online weight learning | Silent corruption with weeks-long detection lag | Batch retrain behind an eval gate |
| Custom embedding model, tokenizer, or reranker | Months of work to underperform off-the-shelf | bge-small, bge-reranker-base |
| Building 50 capabilities up front | Unfalsifiable busywork | Build 12, let the gap detector pick the rest |
| Multi-agent debate / default ensembles | 3-5x cost, marginal inconsistent gains, hard to debug | Single call + verifier + escalation |
| Dashboards before data | Query patterns are not stable yet | `sqlite3` and a notebook |
| Local 3B/7B general tier | 16GB LPDDR4X at ~40GB/s usable; 7B Q4 runs 4-6 tok/s and swaps | Local capped at 1.5B in RAM, hosted small above that; the owner's exception: Qwen3.5-2B resident on the GPU, measured and memory-bounded (2026-10-03, `core/local_llm.py`) |
| Prompt rewriting before frontier calls | A weak model rewriting input for a strong one is net-negative: drops implicit context, invents requirements | Additive context assembly only |
| Multi-user / team features | Single-user overfitting is the entire research advantage | Stay N-of-1 |

**"Do not build 50 capabilities up front" and "do not build the router first" are the two most likely ways this project dies.** Both feel productive. Both are unfalsifiable without traces.

---

## 3. Phase discipline

Ten phases, each with an **exit criterion**. Work does not advance to phase N+1 until phase N's exit criterion is demonstrably met.

Phase plan as of **Revision 2** of the plan (section 36):

| Phase | Weeks | Exit criterion |
|---|---|---|
| Week 0 Decisions + spike | 2 days | Five open questions answered in writing; every starter binary has converted a real file |
| 0 Foundation and evidence | 1-2 | Every request is logged **and** a ranked list of real task clusters exists |
| 1 Capability spine | 3-5 | `vesper "convert report.pdf to word"` works end to end, verified, **zero model calls** — and `vesper eval` prints a golden-set score |
| 2 Safety and actions | 6-8 | `vesper "organise my downloads"` works, confirms, is fully undoable — and vesper is in daily use for those tasks |
| 3 Intelligence layer | 9-12 | System chooses tool vs action vs model, **measured on the golden set**; shadow runs and propensities are being logged |
| 4 Ambient and async | 13-16 | New PDF in Downloads handled unattended; any decision is explainable |
| 5 Corpus and retrieval | 17-20 | "What did I decide about X" answers from your own files |
| 6 Measurement | 21-23 | **Tool coverage % measured** — the strategic fork point |
| 7 Planner and gaps | Mo 6-7 | Gap detector proposes the next five capabilities and they are wanted |
| 8 Capability factory | Mo 8 | A self-generated capability is in daily use (Flywheel A closed) |
| 9 Model training | Mo 9-10 | Escalation rate on the largest cluster measurably drops (Flywheel B closed) |
| 10 Research and release | Mo 11-12 | Paper draft, OSS release |

**Before substantial work, establish the current phase** from `git log` and what exists under `core/`, `capabilities/`, `memory/`.

**When asked to build from a later phase:** name the phase it belongs to, the exit criterion not yet met, and the prerequisite. Then build the prerequisite, or build the thing under an explicitly stated assumption. Do not silently build ahead — the phase order exists because later components need earlier components' *data*, not just their code. A router trained on synthetic labels because the trace store was not ready yet is the canonical failure.

Legitimate exceptions: spikes explicitly labelled throwaway, and reading/learning work.

### Scheduling rules added in Revision 2

- **Time-dependent data starts on schedule, not on demand.** Shadow runs (`is_shadow`) and `propensity` start the day the model cascade exists (Phase 3). Implicit feedback signals start in Phase 0. None of these can be backfilled — refuse to defer them.
- **The golden set exists from Phase 1** (~50 requests), growing to 200-400 in Phase 6. Invariant 8 is enforceable from week 5.
- **No generated or untrusted code executes until the Docker sandbox backend exists (Phase 7).** The sandbox *interface* exists from Phase 0 with a pass-through runner for hand-written tools only.
- **The local tier was gated to Phase 5; the owner built it early (2026-10-03, `core/local_llm.py`, Qwen3.5-2B on the GPU within measured limits).** A privacy-CRITICAL request that needs a model is answered locally; when the local model cannot run safely, it is refused with a clear message — never escalated off-machine. Its readings never dispatch.
- **Starter twelve: at most four bootstrap swaps**, each backed by a named cluster. Swaps change which twelve, never how many.
- **Daily-use stop rule from Phase 2:** two consecutive weeks of falling daily invocations means feature work stops until latency and reliability are fixed.

---

## 4. Latency budgets (invariant 5)

| Stage | Budget | Implementation |
|---|---|---|
| 1 Intake | 1ms | Rules |
| 2 Cache lookup | 5ms | SQLite + sqlite-vec |
| 3 Triage | 20ms | One bge-small ONNX pass, seven linear heads |
| 4 Sensitivity gate | 10ms | NER + regex + calibrated head |
| 5 Session resolution | 5ms | Rules, model fallback |
| 6 Capability resolution | 10ms | Registry index, 200x384 matmul |
| 7 Disambiguation | 25ms-2s | Cross-encoder or small model — **not** always-run |
| 10 Plan validation | 5ms | Rules |
| 11 Cost check | 1ms | Governor |
| 17 Trace write | 0ms | Async background writer |

**A generative model on stages 1-6 or 10-11 is a bug.** If a stage needs judgment it cannot afford, the answer is a better rule or a cheaper discriminative head — never a small LLM.

**Guard p95 ruthlessly.** The realistic failure mode is not that vesper is wrong; it is that it is slower than typing the request into a frontier API directly, so it gets abandoned.

Fast paths worth protecting: cache hit exits at stage 2 (~5ms). Exact-trigger tool with all parameters present exits at stage 13 (~300ms). Neither touches a model.

---

## 5. The five components most tempting to skip, most damaging to skip

1. Trace store
2. Eval harness
3. Deterministic verifier
4. Undo journal
5. Trace explorer

None produce a visible feature. All are load-bearing. If a plan defers one of these to "after the interesting part", push back once with the reason.

---

## 6. Stop and ask the user

Do not guess on these. Ask one clear question.

- A file path is ambiguous and the operation writes or deletes. **Never guess a path.** Wrong path plus write equals destroyed file.
- A capability's `side_effects` level is genuinely unclear. **Over-classify** and flag it; never under-classify.
- An operation would be irreversible and no undo record is possible.
- A change alters routing behaviour and no golden-set number is available.
- The request requires promoting generated code, setting an autonomy dial to AUTO, or disabling a safety gate.
- The request conflicts with an invariant or a banned item above.

---

## 7. Repo conventions

- Windows-native Python 3.12, `ruff`, `pytest`, `pre-commit`. The orchestrator is **not** in WSL — ACTIONs need COM, app launching, and Task Scheduler. Docker/WSL2 exists **only** as the sandbox for untrusted code. Do not invert this.
- Specs are code: versioned in git, reviewed, tested, deprecated deliberately.
- `data/` is gitignored and stays on local disk: live SQLite files never sit in a synced folder (sync corrupts databases mid-write); Drive receives snapshots only. Secrets never enter git, specs, or traces.
- Layout is fixed in section 37 of the plan. New subsystems go inside the existing tree, not beside it. Python code lives under `src/vesper/` (src layout); create a section 37 folder only when the current phase needs it.
- Lint bans in `pyproject.toml` and the pre-commit hooks enforce parts of this constitution mechanically. Do not weaken them, and never add a `noqa` without a written reason on the same line.
- CLI surface is `vesper`: `trace`, `undo`, `jobs`, `cost`, `health`, `purge`, `forget`, `export`, `rollback`, `triggers`, `secrets`, `replay`.

---

## 8. Which skill to load next

| Task | Skill |
|---|---|
| Adding or editing a capability spec or handler | `capability-authoring` |
| Anything mutating filesystem, apps, or OS state | `action-safety` |
| Logging, trace schema, observability, `vesper trace` | `trace-instrumentation` |
| Writing checks, repair/escalate logic | `verifier-authoring` |
| File watchers, schedules, hotkeys, webhooks | `trigger-authoring` |
| "Should this be a model?", cascade, budget, cost | `model-tiering` |
| PII, secrets, retention, egress, encryption | `privacy-egress` |
| Workspace, session, references, planner, composites | `orchestration` |
| Corpus indexing, chunking, hybrid search, context assembly | `retrieval-corpus` |
| Training any head, LoRA, calibration, quantization | `ml-training` |
| Golden set, metrics, replay, "did it help?" | `evaluation` |
| Gap detection, code generation, promotion, rollback | `capability-factory` |
