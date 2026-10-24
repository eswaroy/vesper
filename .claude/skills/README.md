# vesper skills

Thirteen skills covering the build. Each is `.claude/skills/<name>/SKILL.md` and loads on demand when its `description` matches the task at hand.

Beside them, twenty-five third-party skills for the work around vesper (debugging, testing, web pages, ML research), each copied at a pinned commit and held to `.claude/stack.yaml` by `.claude/stack.py check`: see "Third-party skills" below. Vesper's thirteen come first wherever they meet.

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
| A bug, a failing test, anything unexpected | `systematic-debugging` → the skill of the subsystem it is in |
| Implementing anything | `test-driven-development` (with the subsystem's skill) |
| Before saying done, fixed or passing | `verification-before-completion` → `evaluation` when routing or behaviour changed |
| A web page | `frontend-design` (vesper's page: `documents/ui-frontend-decision.md` first) |
| Fine-tuning a model | first the library's skill (`unsloth` / `peft-fine-tuning` / `fine-tuning-with-trl` / `grpo-rl-training`), then `ml-training` when the model is part of vesper → `evaluating-llms-harness` |
| A research idea or a paper | `brainstorming-research-ideas` / `creative-thinking-for-research` → the technique's skill → `ml-paper-writing`, `academic-plotting` |

## Third-party skills

Copied in at a pinned commit, never edited (`.claude/stack.yaml` names each source, commit and licence; each folder's `SOURCE.md` says what was left out and why). Update one only this way: send that source's skill folders to the Recycle Bin, run `.claude/stack.py update SOURCE COMMIT` (it refuses while any of them is still there, and copies only from a checkout that is exactly the commit), then review the diff and run `.claude/stack.py check`.

| Area | Skills | Source |
|---|---|---|
| Working method | `systematic-debugging`, `test-driven-development`, `verification-before-completion` | obra/superpowers |
| Web pages | `frontend-design` | anthropics/skills |
| Fine-tuning and post-training | `unsloth`, `peft-fine-tuning`, `fine-tuning-with-trl`, `grpo-rl-training` | Orchestra AI-Research-SKILLs |
| Evaluation and data | `evaluating-llms-harness`; `huggingface-datasets` | Orchestra; huggingface/skills |
| Emerging techniques | `knowledge-distillation`, `long-context`, `model-merging`, `model-pruning`, `moe-training`, `speculative-decoding` | Orchestra |
| Interpretability | `nnsight-remote-interpretability`, `pyvene-interventions`, `sparse-autoencoder-training`, `transformer-lens-interpretability` | Orchestra |
| Research and papers | `brainstorming-research-ideas`, `creative-thinking-for-research`, `autoresearch`, `ml-paper-writing`, `academic-plotting` | Orchestra |

## Design notes

- **`vesper-guardrails` is the constitution.** Every other skill defers to it. Conflicts resolve in its favour.
- Each skill carries its own **Guardrails** section at the end — the hard rules for that subsystem, stated as prohibitions.
- Skills cross-reference rather than repeat, so a rule lives in exactly one place.
- Sections 0.4 (invariants), 34E (do-not-build) and 39 (risks) of the plan are distributed across the skills as enforcement, not restated as prose.
