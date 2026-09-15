# vesper skills

Thirteen skills covering the build. Each is `.claude/skills/<name>/SKILL.md` and loads on demand when its `description` matches the task at hand.

Source of truth for all of them: `documents/personal-ai-layer-complete-plan.md`.

## Routing table

| Skill | Load when | Plan sections |
|---|---|---|
| **vesper-guardrails** | **Any vesper work.** Invariants, banned list, phase order, latency budgets, stop-and-ask | 0.4, 34E, 36, 39 |
| **capability-authoring** | Adding/editing a CapabilitySpec or handler; versioning; status changes | 1, 10, 13, 15, 33 |
| **action-safety** | Anything mutating files, apps, or OS state; shell; COM | 11, 22 |
| **trace-instrumentation** | New code paths, trace schema, logging, `vesper trace`, observability | 14, 26, 29 |
| **verifier-authoring** | Checks, repair/escalate, sandboxed code verification, groundedness | 2, 21 |
| **trigger-authoring** | File watchers, schedules, hotkeys, webhooks, autonomy promotion | 7 |
| **model-tiering** | "Should this be a model?", tier choice, cascade, budget, prompts, offline | 3, 12, 23, 27, 35 |
| **privacy-egress** | PII, secrets, retention, encryption, egress, purge/forget | 22 |
| **orchestration** | Workspace, session, references, extraction, planner, composites | 8, 13, 16, 17, 19 |
| **retrieval-corpus** | Indexing, chunking, hybrid search, reranking, context assembly | 18 |
| **ml-training** | Any head, LoRA, calibration, IPS, T4, quantization, export | 30, 31 |
| **evaluation** | Golden set, metrics, replay, health checks, "did it help?" | 25, 32 |
| **capability-factory** | Gap detection, code generation, promotion, rollback, composite mining | 4, 28, 33 |

## Load order for common tasks

| Task | Skills, in order |
|---|---|
| New TOOL capability | `vesper-guardrails` → `capability-authoring` → `verifier-authoring` |
| New ACTION capability | `vesper-guardrails` → `action-safety` → `capability-authoring` → `verifier-authoring` |
| New trigger | `vesper-guardrails` → `trigger-authoring` → (`action-safety` if it mutates) |
| Adding an LLM call | `vesper-guardrails` → `model-tiering` → (`privacy-egress` if data leaves the machine) |
| New COMPOSITE | `vesper-guardrails` → `orchestration` → `capability-authoring` |
| Training a head | `vesper-guardrails` → `ml-training` → `evaluation` |
| Shipping any behaviour change | `evaluation` |

## Design notes

- **`vesper-guardrails` is the constitution.** Every other skill defers to it. Conflicts resolve in its favour.
- Each skill carries its own **Guardrails** section at the end — the hard rules for that subsystem, stated as prohibitions.
- Skills cross-reference rather than repeat, so a rule lives in exactly one place.
- Sections 0.4 (invariants), 34E (do-not-build) and 39 (risks) of the plan are distributed across the skills as enforcement, not restated as prose.
