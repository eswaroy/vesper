# vesper — Personal AI Layer

> A personalised capability router over deterministic tools, OS actions, and a tiered model pool, with learned verification and two self-extension loops.

Not a chatbot, not an LLM wrapper, not a model router. Models are one of three execution backends. The system's job is resource allocation, execution, verification, and self-extension.

**Full plan:** `documents/personal-ai-layer-complete-plan.md`
**Skills:** `.claude/skills/` — see `.claude/skills/README.md` for the routing table.

---

## Load `vesper-guardrails` before any substantive work here

It carries the nine invariants, the banned-work list, phase-order discipline, latency budgets, and the stop-and-ask triggers. Then load the task-specific skill from the routing table.

## The short version — nine invariants

1. **Instrument before you build** — untraced code does not ship
2. **Verifier before router** — quality is bounded by verification, not routing
3. **Least powerful sufficient technology** — deterministic > discriminative > small generative > frontier
4. **One contract for everything executable** — classes differ only in their handler
5. **Nothing on the always-run path exceeds 50ms or invokes a generative model**
6. **Every mutation is reversible or confirmed** — no exceptions, no remembered choices for irreversible ops
7. **Generated code is untrusted** until sandboxed, tested, and human-approved
8. **Measure or do not ship** — no change lands without a golden-set number
9. **The factory generates capabilities, never core logic** — permanent boundary

## Environment

- Windows 11, Python 3.12, **orchestrator runs Windows-native** (ACTIONs need COM, app launching, Task Scheduler)
- Docker/WSL2 exists **only** as the sandbox for untrusted code — do not invert this
- SQLite + sqlite-vec + FTS5 for traces, cache, corpus, jobs
- `ruff`, `pytest`, `pre-commit`
- Training on free Kaggle T4 (30 GPU-hr/week); Colab for interactive only
- `data/` is gitignored and stays on local disk: live SQLite files never sit in a Drive- or OneDrive-synced folder (sync corrupts databases mid-write); Drive receives snapshots only. Secrets live in Windows Credential Manager via `keyring`, never in specs, traces, or git

## Repo layout

Fixed in section 37 of the plan: `core/` `capabilities/` `triggers/` `triage/` `safety/` `verify/` `memory/` `jobs/` `factory/` `training/` `eval/` `cli/` `api/`. New subsystems go inside this tree, not beside it.

## Three reflexes

- **Never guess a file path.** Wrong path plus write equals destroyed file. Ask instead.
- **When classifying sensitivity or side effects, over-classify.** The asymmetry is total.
- **Before adding a model call, name the row of the technology decision table that justifies it.** If none does, it is a tool, a rule, or a linear head.
