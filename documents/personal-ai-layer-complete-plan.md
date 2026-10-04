# Vesper — Personal AI Layer · Complete Project Plan

**Name:** `vesper` — the project, the AI model, and the CLI command
**Owner:** <owner>
**Hardware:** i7-1195G7 (4 cores/8 threads) · 16GB RAM · NVIDIA MX450 2GB + Intel Iris Xe · Windows 11. Updated 2026-10-03: the machine changed (`documents/phase-2-state-of-the-build.md`'s account move) from the original ASUS Zenbook Duo UX482 (i7-1165G7, Iris Xe only, no discrete GPU) this header named through Revision 4; the discrete GPU is why Section 12's local tier could run faster than the original plan assumed (Section 36, Phase 5, *(rev 5)*)
**Compute:** Free Google Colab (T4) + Kaggle (30 GPU-hr/week) · 400GB Google Drive
**Horizon:** 12 months, part-time (~10–15 hrs/week)
**Revision:** 5 (2026-10-03) — the owner's "make vesper feel like Jarvis" recommendations, placed in Section 36: built now, in Phase 4 (one voice across every model answer, the laptop's power state shown before a slow capability runs on battery, a morning briefing read or spoken, the on-screen pill showing the plan before "Go ahead?", a stale speech backlog cleared on cancel or sleep) and the local model rung the owner built early on the same day (Phase 5, moved out of its *(rev 2)* gate: `core/local_llm.py`, llama.cpp's own server, measured and memory-bounded on the real GPU); four items placed in Phase 5 for when it starts (calendar read-only, a small facts-and-preferences memory, passive image Q&A, OCR as a reading fallback) from the already-catalogued local models (`documents/local-models-analysis.md`); one item recorded as open rather than built (continuous wake-word listening during vesper's own speech, for true mid-sentence barge-in), because shipping it unmeasured risks the tuned false-wake rate. Revision 4 (2026-09-25) — the four principles of a great assistant (new Section 0.6) and the owner's capability wish list placed in its phases (Sections 4, 14, 33, 34, 36), marked *(rev 4)*: one front door, warm and fast, verified and honest, learns from you; the wish list (`vesper gaps`) as Flywheel A's first input; voice, model choice, Hugging Face, GitHub, arXiv and publishing each given a phase and a boundary. Revision 3 (2026-09-19) — seven additions on models and adapters, to Sections 12, 28, 31, 34 and 35, marked *(rev 3)*: model & adapter registry, admission gate, community-adapter policy, technology rows, specialist serving, hardware trigger, Drive's role. Revision 2 (2026-09-15) — eight corrections to Sections 12, 14, 22, 27, 30, 32, 33, 36, 39 and 41. Rationale for both in `documents/vesper-build-plan.md`, Part A

---

## Contents

**Part 0 — Orientation**
- 0.1 What this is
- 0.2 The real problem
- 0.3 Honest motivation
- 0.4 Design invariants
- 0.5 How to read this
- 0.6 What makes it a great assistant *(rev 4)*

**Part I — Core Concepts**
- 1. The Capability abstraction
- 2. The verifier principle
- 3. The three execution classes
- 4. The two flywheels

**Part II — Architecture**
- 5. System map
- 6. Request lifecycle
- 7. Ambient trigger layer
- 8. Workspace and session state
- 9. Platform layout

**Part III — Execution Classes**
- 10. TOOL
- 11. ACTION and the automation ladder
- 12. MODEL and the tier ladder
- 13. COMPOSITE

**Part IV — Subsystems**
- 14. Trace store
- 15. Capability registry and resolution
- 16. Parameter extraction
- 17. Planner
- 18. Personal corpus index
- 19. Memory, session and reference resolution
- 20. Cache
- 21. Verification
- 22. Safety
- 23. Cost governor
- 24. Async job queue
- 25. Capability health
- 26. Trace explorer and observability
- 27. Offline degradation
- 28. Versioning and rollback
- 29. Cold-start bootstrap

**Part V — Learning**
- 30. Custom models catalogue
- 31. Training infrastructure
- 32. Evaluation framework

**Part VI — Build**
- 33. Capability catalogue
- 34. Priority categories
- 35. Technology decision table
- 36. Implementation plan
- 37. Repository structure
- 38. Data schemas
- 39. Risks
- 40. Research directions
- 41. Open questions

---

# PART 0 — ORIENTATION

## 0.1 What this is

A personal AI system that decides, for every request or event, **which piece of intelligence should handle it** — deterministic code, a local operating-system action, a small local model, a cheap hosted model, your own fine-tuned specialist, or a frontier API — and then executes, verifies, and learns from the outcome.

It is not a chatbot, an LLM wrapper, or a model router. Models are one of three execution backends. The system's job is resource allocation, execution, and self-extension.

One sentence for the README:

> *A personalised capability router over deterministic tools, OS actions, and a tiered model pool, with learned verification and two self-extension loops.*

## 0.2 The real problem

> **Given a task, choose among resources with wildly different cost/quality profiles, without ever observing the counterfactual.**

When you route to a cheap resource and the output looks fine, you don't know whether an expensive one would have been better. Every decision destroys the information needed to evaluate it. Formally this is **learning to defer under partial feedback** — a contextual bandit, not a classification problem.

Most people build a classifier, train it on proxy labels, ship it, and never discover it's wrong. This plan is structured specifically to avoid that.

**Closest prior art:** FrugalGPT (cascades), RouteLLM / Not Diamond (learned routing), the learning-to-defer literature (Madras et al., Mozannar & Sontag), selective prediction and conformal prediction, off-policy evaluation for contextual bandits.

## 0.3 Honest motivation

At ~100 requests/day you spend $25–60/month on frontier APIs. Aggressive routing saves maybe $20/month. You will spend hundreds of hours here. **Cost savings does not justify this project.** The valid justifications, ranked:

1. **Learning and portfolio surface.** Classification, calibration, distillation, retrieval, code generation, evaluation, bandits, MLOps, systems engineering — in one coherent project.
2. **Capability you cannot buy.** Deterministic tools and OS actions do things no API can do at any price. Local execution keeps sensitive data on your machine.
3. **Ambient operation.** A system that runs on file events and schedules works when you aren't there.
4. **Provider independence.** Models get deprecated, priced up, or restricted.
5. **Research contributions.** Section 40 lists six, at least two of which are genuinely unexplored.

Cost reduction is a side effect, and most of it comes from caching and tool substitution — the least intellectually interesting parts. Know that going in.

## 0.4 Design invariants

Nine rules. Violating any of them is how this project fails.

| # | Invariant |
|---|---|
| 1 | **Instrument before you build.** Nothing gets built before the trace store logs it |
| 2 | **Verifier before router.** System quality is bounded by verification, not routing |
| 3 | **Least powerful sufficient technology.** Deterministic > discriminative model > small generative > frontier |
| 4 | **One contract for everything executable.** Tools, actions and models differ only in their handler |
| 5 | **Nothing on the always-run path exceeds 50ms or invokes a generative model** |
| 6 | **Every mutation is reversible or confirmed.** No exceptions, no "remember my choice" for irreversible ops |
| 7 | **Generated code is untrusted until sandboxed, tested, and human-approved** |
| 8 | **Measure or don't ship.** No change lands without a golden-set number |
| 9 | **The factory generates capabilities, never core logic.** This boundary is permanent |

## 0.5 How to read this

Parts 0–II are the design and should be read in order. Parts III–V are reference — read the section you're currently building. Part VI is the work plan; Section 36 is what you follow week to week.

## 0.6 What makes it a great assistant *(rev 4)*

Four principles. Each is a way of using the machinery in this plan, not new machinery, and each already has a number to be held to.

| # | Principle | What it means here | Where it lives |
|---|---|---|---|
| 1 | **One front door** | A typed line, a spoken sentence and a hotkey take the same path: the same resolver, the same gates, the same trace. What differs is `entry_point` and how a question is put to the person (a prompt, a read-back). No surface has powers another lacks, and there is no command to remember: you say what you want | `vesper` opens a prompt (Phase 2, built); voice and hotkey arrive on the same path in Phase 4 |
| 2 | **Warm and fast** | Loading the embedding model and the registry costs about half a second and is paid once, not on every request. The always-run path keeps its 50 ms budget (invariant 5). A process that stays loaded is the fix for start-up, not a cleverer start-up | The prompt is the warm process (Phase 2, built); the tray daemon that also listens for the wake word is the same idea, permanent (Phase 4) |
| 3 | **Verified, and honest about it** | It proves what it did (the verifier), asks rather than guesses on a close call, says "nothing here does that" when nothing does, and **remembers that it could not**: every such request is noted so the next thing to build is a list, not a memory | Verifier, resolver clarify band, and the wish list (Phase 2, built) |
| 4 | **Learns from you** | Every request, rating, undo and comparison is recorded, and the model that answers is chosen by *your* verdicts on *your* questions, not by a benchmark or one fast afternoon | Trace store and `vesper compare` (Phase 2, built); distillation and the success predictor (Phases 7 and 9) |

### The wish list *(rev 4)*

A request that ends `no_capability` or `unavailable` is a capability someone wanted and vesper did not have. Those rows already carry everything needed (the words, the entry point, the closest capability and its score), so **the wish list adds no column and writes nothing**: `vesper gaps` reads `traces_live`, groups requests by meaning on this machine, and says for each group what kind of fix it wants:

- **do** — an instruction with no capability: a TOOL or an ACTION to build, with the suggested class taken from what the words would change;
- **ask** — a question or a request for text: a model's job (Phase 3), not a tool;
- **blocked** — a capability fits but cannot run here now (offline, sensitivity, a missing key);
- a **near miss** (the closest capability scored just under the floor) means *improve that capability*, not *build a new one*;
- **capabilities that stumbled** (failed, needed more from the person, were undone, or were confused with another) are listed after it: those are the improvements.

Typed at a prompt, spoken (Phase 4) or sent from anywhere else, the request lands in the same place, tagged by `entry_point`. This is Flywheel A's input in its plainest form: the owner can read it from day one, Phase 7's gap detector clusters the same rows with HDBSCAN and ranks them by frequency times cost, and Phase 8's factory starts from the top of that ranking. `vesper gaps --export` writes it under `data/reports/` (private, never committed).

---

# PART I — CORE CONCEPTS

## 1. The Capability abstraction

Everything executable implements one contract. This is the single most important decision in the project: get it right and the system extends for years; get it wrong and you write special cases forever.

```yaml
# capabilities/specs/tools/pdf_to_docx.yaml
id: pdf.to_docx
version: 1.2.0
class: TOOL                      # TOOL | ACTION | MODEL | COMPOSITE
status: ACTIVE                   # ACTIVE | DEGRADED | DEPRECATED | QUARANTINED

intent:
  description: Convert a PDF file into an editable Word document
  examples:                      # embedded for semantic matching
    - convert this pdf to word
    - make report.pdf editable
    - turn the pdf into a docx
  triggers:                      # exact rules, checked first
    - regex: 'convert .*\.pdf.*(docx|word)'
  anti_examples:                 # reduces false dispatch
    - extract the text from this pdf
    - summarise this pdf

input_schema:
  type: object
  required: [source_path]
  properties:
    source_path:  {type: string, format: file-path, must_exist: true}
    output_path:  {type: string, default: '<source>.docx'}
    preserve_layout: {type: boolean, default: true}

output_schema:
  type: object
  properties:
    artifact:   {type: file, mime: application/vnd.openxmlformats-officedocument.wordprocessingml.document}
    page_count: {type: integer}

preconditions:
  - file_exists: '{source_path}'
  - binary_available: soffice
  - disk_free_mb: 100

side_effects: FILESYSTEM_WRITE   # NONE | FILESYSTEM_READ | NETWORK
                                 # | FILESYSTEM_WRITE | APP_STATE | IRREVERSIBLE
reversible: true
confirmation: AUTO               # AUTO | CONFIRM | ALWAYS_CONFIRM
requires_network: false
requires_secrets: []

cost_model:
  money_usd: 0.0
  latency_ms_p50: 2200
  latency_ms_p95: 6000
  runs_local: true

verifier:
  - file_exists
  - docx_opens
  - page_count_matches_source
  - output_non_empty

smoke_test:                      # weekly health check
  fixture: tests/fixtures/three_page.pdf
  assert: {output_exists: true, page_count: 3}

handler:
  type: python
  entrypoint: capabilities.tools.documents:pdf_to_docx
  sandbox: true
  timeout_s: 120
```

**Why each field earns its place:**

| Field | Purpose |
|---|---|
| `intent` | Makes selection a retrieval problem. Adding a capability means adding a file, never editing the router |
| `anti_examples` | Cheapest possible fix for the most damaging failure — dispatching the wrong capability |
| `input_schema` | The target for parameter extraction. Natural language in, typed call out |
| `preconditions` | Fail fast with a useful message instead of a stack trace |
| `side_effects` / `reversible` / `confirmation` | The safety boundary |
| `cost_model` | Puts tools, actions and models on one comparable scale so the router needs no special cases |
| `verifier` | Lets one verification engine cover all three classes |
| `smoke_test` | Capabilities rot. This catches it before you do |
| `handler` | The only field that differs by class |

## 2. The verifier principle

> **System quality is bounded by the verifier, not the router.**

Given a cheap `V(task, output) → quality ∈ [0,1]`:

| Capability | How V enables it |
|---|---|
| Routing | Try cheap, verify, escalate. No prediction required |
| Escalation | Low V is the trigger |
| Caching | V validates whether a cached result still applies |
| Self-improvement | V retroactively labels your entire history |
| Distillation | V filters frontier outputs into a clean training set |
| Router evaluation | V scores both paths offline, giving you the counterfactual |

Without V, all of those are guesswork calibrated against nothing.

**Build verification before routing.** And the first verifier is not a model — it is a dispatcher of deterministic checks. Deterministic tools are the easiest thing in the system to verify, which is a further argument for pushing work into them.

## 3. The three execution classes

| Class | What | Cost | Latency | Verifiable | Private |
|---|---|---|---|---|---|
| **TOOL** | Deterministic code, built once, reused forever | $0 | 50ms–5s | Almost always | Fully |
| **ACTION** | OS and application operations | $0 | 100ms–10s | Usually (pre/post conditions) | Fully |
| **MODEL** | Local 1.5B / hosted small / your LoRA / frontier | $0–$0.05 | 1–20s | Sometimes | Varies |

**Routing order:** cache → tool → action → local model → hosted small → your specialist → frontier.

Tools and actions jump ahead of every model. Moving a task from the model tier to the tool tier improves cost, latency, reliability, reproducibility and privacy **simultaneously**. There is no trade-off to manage. This is the core economic insight of the whole design.

## 4. The two flywheels

### Flywheel A — Capability acquisition

```
task arrives, no matching capability
            ↓
handled ad hoc by frontier model (slow, expensive)
            ↓
logged as a capability gap        (from Phase 2: the wish list, `vesper gaps`)
            ↓
gap detector clusters similar gaps  (Phase 7; by hand from the wish list until then)
            ↓
cluster ≥ 3 occurrences
            ↓
CAPABILITY FACTORY: frontier writes code + tests + spec
            ↓
sandbox validation against the logged cases
            ↓
tests pass + you approve
            ↓
registered permanently
            ↓
that task class costs $0 and 200ms, forever
```

### Flywheel B — Model distillation

```
request escalates to frontier
            ↓
output passes verification
            ↓
added to distillation set for that task cluster
            ↓
cluster reaches ~500 verified examples
            ↓
LoRA fine-tune on Kaggle (1.5–3B)
            ↓
deployed as hosted adapter
            ↓
escalation rate on that cluster drops
            ↓
remaining escalations are by definition harder
```

### Triage between them

| Cluster property | Route to |
|---|---|
| Deterministic — same input gives same output | **A** (write a tool) |
| Needs a live application | **A** (write an action) |
| Needs judgment, varies with context, but narrow domain | **B** (distil a model) |
| Genuinely open-ended reasoning | Neither — stays on frontier |

Flywheel A closes faster (one generation vs. 500 examples), costs less, and produces inspectable code. Flywheel B handles what code cannot. Running both, with a shared trace store, is what makes this system self-extending in two independent directions.

---

# PART II — ARCHITECTURE

## 5. System map

```
┌─────────────────────────────────────────────────────────────────────┐
│  ENTRY POINTS                                                        │
│  CLI · hotkey overlay · file watcher · scheduler · webhook · API     │
└───────────────────────────────┬─────────────────────────────────────┘
                                ▼
┌─────────────────────────────────────────────────────────────────────┐
│  TRIAGE  (<50ms, parallel, no generative model)                      │
│  cache lookup · PII/sensitivity · task type · domain · complexity    │
│  side-effect risk · needs_capability · needs_retrieval               │
└───────────────────────────────┬─────────────────────────────────────┘
                                ▼
┌─────────────────────────────────────────────────────────────────────┐
│  SESSION LAYER — reference resolution ("that file", "do it again")   │
└───────────────────────────────┬─────────────────────────────────────┘
                                ▼
┌─────────────────────────────────────────────────────────────────────┐
│  CAPABILITY RESOLUTION                                               │
│  1 exact triggers (rules)   2 bi-encoder match   3 threshold logic   │
└───────────────────────────────┬─────────────────────────────────────┘
             ┌──────────────────┼──────────────────┐
   confident │        multi-step│           no match│
             ▼                  ▼                   ▼
     PARAM EXTRACTION       PLANNER            MODEL CASCADE
     (1.5B → schema)     (frontier → DAG)     (plain answer)
             └──────────────────┼──────────────────┘
                                ▼
┌─────────────────────────────────────────────────────────────────────┐
│  COST GOVERNOR — budget check, per-request cap, degrade if exceeded  │
└───────────────────────────────┬─────────────────────────────────────┘
                                ▼
┌─────────────────────────────────────────────────────────────────────┐
│  CONFIRMATION GATE — if side_effects ≥ WRITE. Dry-run available      │
└───────────────────────────────┬─────────────────────────────────────┘
                                ▼
┌─────────────────────────────────────────────────────────────────────┐
│  EXECUTOR            sync ──────────────┐   async ──► JOB QUEUE      │
│  ┌────────┬─────────┬────────┐          │                            │
│  │  TOOL  │ ACTION  │ MODEL  │          │                            │
│  └────┬───┴────┬────┴───┬────┘          │                            │
│       └────────┼────────┘               │                            │
│         SHARED WORKSPACE (typed artifacts)                           │
│         UNDO JOURNAL (written before every mutation)                 │
└───────────────────────────────┬─────────────────────────────────────┘
                                ▼
┌─────────────────────────────────────────────────────────────────────┐
│  VERIFIER — deterministic checks first, learned quality model second │
│  fail → REPAIR → ESCALATE → frontier                                 │
└───────────────────────────────┬─────────────────────────────────────┘
                                ▼
                     RESPONSE + ARTIFACTS
                                │
                                ▼
┌─────────────────────────────────────────────────────────────────────┐
│  TRACE STORE  (every decision, score, cost, latency, outcome)        │
└───────────────┬─────────────────────────────────┬───────────────────┘
                ▼                                 ▼
      CAPABILITY GAP DETECTION            DISTILLATION DATASET
                ▼                                 ▼
        CAPABILITY FACTORY                  LoRA SPECIALIST
        (Flywheel A)                        (Flywheel B)

  SUPPORTING SERVICES (always running)
  personal corpus index · capability health checks · retention/purge
  secrets vault · offline detector · observability
```

## 6. Request lifecycle

Numbered so trace records can reference stages directly.

| # | Stage | Budget | Implementation |
|---|---|---|---|
| 1 | Intake — normalise text, attach entry-point metadata | 1ms | Rules |
| 2 | Cache lookup — exact hash, then semantic kNN | 5ms | SQLite + sqlite-vec |
| 3 | Triage — one embedding pass, seven linear heads | 20ms | bge-small ONNX + LR/GBT |
| 4 | Sensitivity gate — sets max egress tier | 10ms | NER + regex + classifier |
| 5 | Session resolution — resolve "that", "it", "again" | 5ms | Rules, model fallback |
| 6 | Capability resolution — triggers, bi-encoder, thresholds | 10ms | Registry index |
| 7 | Disambiguation — rerank or ask, if scores are close | 25ms–2s | Cross-encoder or small model |
| 8 | Parameter extraction — fill input schema | 200ms–2s | LoRA 1.5B, grammar-constrained |
| 9 | Planning — only when multi-step | 2–8s | Frontier, cached, later distilled |
| 10 | Plan validation — schema, DAG, preconditions, side effects | 5ms | Rules |
| 11 | Cost check — budget, per-request cap | 1ms | Governor |
| 12 | Confirmation — if required; dry-run offered | user | Gate |
| 13 | Execution — sync or dispatched to job queue | varies | Executor |
| 14 | Verification — deterministic then learned | 5ms–500ms | Verifier |
| 15 | Repair / escalate — on failure | varies | Cascade |
| 16 | Response + artifact presentation | 5ms | Formatter |
| 17 | Trace write — async, never blocks | 0ms | Background writer |

**Fast paths:** cache hit exits at stage 2 (~5ms). Exact-trigger tool with all parameters present exits at 13 (~300ms). Neither touches a model.

## 7. Ambient trigger layer

The system must act on events, not only on typed requests. This is what separates a system you live with from a tool you open.

### Trigger specification

```yaml
# triggers/downloads_pdf.yaml
id: downloads.new_pdf
source: FILE_WATCH               # FILE_WATCH | SCHEDULE | HOTKEY | WEBHOOK | MANUAL
enabled: true

config:
  path: C:/Users/<you>/Downloads
  patterns: ['*.pdf']
  events: [created]
  debounce_ms: 3000              # wait for the write to finish
  ignore_if_locked: true

conditions:                      # rules only, no models
  - file_size_mb: {lt: 100}
  - filename_not_matches: '^~\$'

action:
  capability: pdf.index_and_rename
  params:
    source_path: '{event.path}'

autonomy: AUTO                   # NOTIFY_ONLY | CONFIRM | AUTO
rate_limit:
  max_per_hour: 20
  max_per_day: 100
loop_guard:
  max_depth: 2                   # trigger-caused work may not re-trigger indefinitely
  ignore_self_writes: true
on_failure: NOTIFY               # NOTIFY | SILENT | DISABLE_TRIGGER
```

### Sources

| Source | Library | Use |
|---|---|---|
| File watch | `watchdog` | New downloads, screenshot folder, project directories, inbox folders |
| Schedule | Windows Task Scheduler via `schtasks`, or in-process APScheduler | Nightly corpus reindex, weekly health checks, daily digest, retention purge |
| Hotkey | `keyboard` / AutoHotkey bridge | Global capture: "run capability on clipboard", "explain selection" |
| Webhook | Local FastAPI on 127.0.0.1 | Editor plugins, phone access over Tailscale |
| Manual | CLI | Everything else |

### Mandatory safety properties

Ambient automation that misbehaves does so repeatedly and while you're asleep.

1. **Loop guard.** A trigger-initiated action writes a marker into the trace; work produced by a trigger cannot re-trigger beyond `max_depth`. Also ignore writes made by the system's own process ID.
2. **Rate limits per trigger**, enforced before the action fires.
3. **Global kill switch.** `vesper triggers pause` stops everything. A tray icon shows active/paused state.
4. **Autonomy defaults to NOTIFY_ONLY** for every new trigger. You promote to AUTO only after watching it behave.
5. **No trigger may fire an IRREVERSIBLE capability in AUTO mode.** Enforced by the registry, not by convention.
6. **Every triggered run is traced identically to a typed request**, with `entry_point: trigger` and the trigger id.

### Starter triggers

| Trigger | Action |
|---|---|
| New PDF in Downloads | Extract text, index into corpus, rename by title |
| New file in `~/Screenshots` | OCR, index, rename by content |
| Daily 07:00 | Corpus incremental reindex |
| Weekly Sunday 02:00 | Capability smoke tests + health report |
| Daily 23:00 | Retention purge, budget rollup |
| Hotkey `Ctrl+Alt+Space` | Capability prompt on clipboard contents |
| Project folder change | Regenerate project docs if stale (NOTIFY_ONLY) |

**Built (Phase 4, deliverable 4, 2026-09-26):** `triggers/` and `vesper triggers`. Deviations, each with its reason (detail in `documents/phase-4-state-of-the-build.md`): the file watch **polls** with the standard library instead of `watchdog` (no duplicate events, nothing missed across sleep, no dependency); schedules run in-process with one catch-up of a missed run, and the `schtasks` command is only shown (registering an OS task is the owner's decision); the webhook uses the standard library's HTTP server, not FastAPI; an action carries `request`, the words as typed, and fires through the ordinary request path with its capability preset (never re-resolved). Of the seven starters, all **disabled** and NOTIFY_ONLY: three are active (weekly health: the spec checks, since the smoke tests of Section 25 are not in Phase 4; nightly retention and budget: read-only reports, the purge itself stays the owner's command; project docs: the owner names the folder), four are planned (new PDF: deliverable 5; screenshots: OCR is not built; reindex: Phase 5; hotkey: deliverable 8).

## 8. Workspace and session state

### Workspace — task-scoped

```python
@dataclass
class Artifact:
    name: str                  # "source_pdf", "summary", "dates_xlsx"
    type: ArtifactType         # FILE | TEXT | JSON | DATAFRAME | IMAGE | APP_HANDLE
    value: Any                 # path, string, dict, handle
    schema: dict | None
    produced_by: str           # capability id
    step_id: str
    size_bytes: int
    sensitivity: str

@dataclass
class Workspace:
    task_id: str
    artifacts: dict[str, Artifact]
    checkpoints: list[str]     # after each step, for resume-on-failure
```

Steps declare what they consume (`$artifact_name`) and produce. The executor resolves references, type-checks, and checkpoints after each step so a failure resumes rather than restarts.

**Rule: artifacts are typed and schema'd.** Passing bare strings between steps is how multi-step systems silently corrupt data.

### Session — cross-task

Without this, "do that again with the other file" fails and you retype paths constantly.

```python
@dataclass
class SessionState:
    session_id: str
    recent_artifacts: deque[Artifact]      # last 20, newest first
    recent_capabilities: deque[str]        # last 10
    entity_bindings: dict[str, Any]        # "the report" → C:/.../q3.pdf
    active_project: str | None
    last_plan: Plan | None
    turn_count: int
    started_at: datetime
```

**Reference resolution ladder:**

| Level | Handles | Method |
|---|---|---|
| 1 | "it", "that", "this file", "the same" | Rules over `recent_artifacts` |
| 2 | "again", "do it for X too" | Replay `last_plan` with substituted params |
| 3 | "the report", "my slides" | Fuzzy match over `entity_bindings` + corpus index |
| 4 | Ambiguous or nothing matches | Ask one clarifying question. Never guess a file path |

**Never guess a path.** A wrong path plus a write operation equals a destroyed file.

**Built (Phase 4, deliverable 2, 2026-09-26):** `core/session.py`. The session is **read from the trace store** rather than kept in a second store (a request's rows already hold what it read, made and copied), so the prompt and one-shot commands share it and `forget` removes from it. Levels 1-3 are rules; the corpus half of level 3 waits for Phase 5; the model fallback is not built (it would put a generative model on stage 5). A value taken from the session makes an ACTION ask every time. Detail in `documents/phase-4-state-of-the-build.md`.

## 9. Platform layout

```
WINDOWS NATIVE                    DOCKER DESKTOP / WSL2        KAGGLE + COLAB
┌────────────────────────────┐   ┌──────────────────────┐    ┌────────────────┐
│ orchestrator (Python 3.12) │   │ SANDBOX              │    │ LoRA training  │
│ capability registry        │──►│ generated tool code  │    │ cross-encoders │
│ triage (ONNX, CPU)         │   │ untrusted execution  │    │ GBT retraining │
│ ACTION handlers            │   │ no network           │    │ dataset gen    │
│   pywin32 / COM / xlwings  │   │ mounted I/O only     │    │ eval batches   │
│ trigger bus (watchdog)     │   │ mem/CPU/time caps    │    └───────┬────────┘
│ job queue + workers        │   └──────────────────────┘            │
│ llama.cpp (Vulkan → Xe)    │                                       │
│ SQLite: traces, cache,     │◄────── GOOGLE DRIVE (400GB) ◄─────────┘
│   corpus index, jobs       │        traces export, datasets,
│ FastAPI (127.0.0.1)        │        GGUF weights, checkpoints,
└────────────────────────────┘        capability code, manifests
```

**Orchestrator is Windows-native** because ACTIONs need COM automation, app launching and Task Scheduler. Docker/WSL2 exists solely as the sandbox for untrusted code. Do not invert this.

---

# PART III — EXECUTION CLASSES

## 10. TOOL

Deterministic code with a typed signature. No model involvement. Built once, versioned, reused forever.

**Properties:** zero marginal cost · 10–1000× faster than a model · fully reproducible · trivially verifiable · completely private · works offline.

### Stack

| Domain | Packages |
|---|---|
| PDF | `pypdf`, `pdfplumber`, `PyMuPDF`, `pdf2docx` |
| Office | `python-docx`, `openpyxl`, `python-pptx` |
| Universal conversion | **LibreOffice headless** (`soffice --headless --convert-to`), `pandoc` |
| Data | `pandas`, `polars`, `duckdb` |
| Media | `ffmpeg`, `Pillow` |
| OCR | `pytesseract` or `PaddleOCR` |
| Web | `httpx`, `trafilatura`, `beautifulsoup4`, `playwright` (heavier) |
| Archives | `py7zr`, `zipfile`, `tarfile` |
| Files | `pathlib`, `shutil`, `watchdog`, `send2trash` |
| Text | `regex`, `difflib`, `rapidfuzz` |
| Code | `ast`, `libcst`, `ruff`, `pytest` |

**LibreOffice headless is the single highest-value install.** One binary covers pdf↔docx↔odt↔xlsx↔pptx↔html↔rtf↔csv conversion more robustly than most Python libraries. Wrap it once as `doc.convert` and roughly fifteen of your intended features exist immediately.

**Week 0 spike correction (2026-09-15, `documents/week0-spike-results.md`):** two measured exceptions. (1) **PDF → DOCX via LibreOffice loses tables** — PDF import yields positioned text boxes, not editable content. Use `pdf2docx` for that direction (table preserved, p50 ≈ 2.0 s). (2) **Per-call LibreOffice startup costs ~4.9 s** of a ~6.5 s conversion, so `doc.convert` runs against **one persistent headless LibreOffice process**, never a new process per call.

**`send2trash` over `os.remove`** for every delete. Recoverable by default.

## 11. ACTION and the automation ladder

The most dangerous and least reliable class. Governed by a strict ladder.

### The ladder — always prefer the lowest tier

| Tier | Method | Reliability | Use when |
|---|---|---|---|
| **1 — File level** | `openpyxl`, `python-docx`, `pandas`. App never opens | Very high | **Default.** Covers ~80% of "do this in Excel" |
| **2 — Application API** | COM via `pywin32` / `xlwings`. App runs, fully scripted | High | Live recalculation, macros, charts, or the app must stay open |
| **3 — Accessibility tree** | `pywinauto` UIA backend. Real UI elements | Medium | No API exists and the task is genuinely interactive |
| **4 — Vision / coordinates** | Screenshot, click (x,y) | Low | **Banned.** Breaks on resolution, theme, version, window position |

### Worked example

> *"Open Excel and calculate month-over-month growth for column B"*

| Tier | Implementation | Result |
|---|---|---|
| **1 ✅** | `openpyxl` writes formulas to column C, saves, `os.startfile()` opens it | 300ms, verifiable, no app dependency |
| 2 | `xlwings` attaches to running Excel, writes via COM, forces recalc | 2–4s. Only if you need live values |
| 3 | `pywinauto` locates the grid and types | 15s, breaks on the next Excel update |
| 4 | Screenshot the ribbon, click | Don't |

### The model plans, it does not click

A model choosing steps is correct. A model emitting free-form GUI instructions or arbitrary VBA is not. The model outputs a **typed call against a fixed operation vocabulary**:

```json
{
  "capability": "excel.apply_formula_column",
  "params": {
    "workbook": "$source_xlsx",
    "sheet": "Sheet1",
    "target_column": "C",
    "formula_template": "=(B{row}-B{row_prev})/B{row_prev}",
    "start_row": 3,
    "header": "MoM Growth",
    "number_format": "0.00%"
  }
}
```

Roughly 30 tested Excel operations, each an individually verified tool, with the model selecting and parameterising. That is reliable.

### Handler inventory

| Capability | Tier | Method |
|---|---|---|
| `app.open`, `app.open_with` | 1 | `os.startfile`, `subprocess` |
| `fs.move`, `fs.rename`, `fs.organise` | 1 | `pathlib`, `shutil` + undo journal |
| `fs.delete` | 1 | `send2trash` |
| `fs.search` | 1 | `pathlib` + `ripgrep` |
| `excel.read/write/formula/format/chart/pivot` | 1–2 | `openpyxl`, `xlwings` |
| `word.read/write/replace/style` | 1–2 | `python-docx`, COM |
| `clipboard.get`, `clipboard.set` | 1 | `pyperclip` |
| `screenshot.capture` | 1 | `mss` |
| `notify.toast` | 1 | `win11toast` |
| `schedule.create`, `schedule.list` | 1 | `schtasks` |
| `browser.open_url` | 1 | `webbrowser` |
| `shell.run` | 1 | `subprocess` — **allowlist only, always confirm** |

### Hard rules

- Every ACTION declares `side_effects` and `reversible` honestly
- Irreversible actions always confirm; the autonomy dial never applies to them
- `shell.run` uses a command allowlist. Never pass model-generated shell strings unfiltered
- Every destructive file operation writes an undo record **before** acting
- ACTIONs never run in the sandbox (they need real system access), so they get the strictest code review

## 12. MODEL and the tier ladder

| Tier | Model | Cost | Speed | Use for |
|---|---|---|---|---|
| **Local** | Qwen2.5-1.5B-Instruct Q4_K_M, llama.cpp + Vulkan | $0 | 18–25 tok/s, 2–3s prefill on 1K | Privacy-CRITICAL only; parameter extraction; short rewriting |
| **Hosted small** | Llama-3.1-8B / Qwen2.5-7B on Groq, Together, DeepInfra | ~$0.10–0.30/M tok | 20–100× your laptop | General cheap tier, extraction, disambiguation, plan drafting |
| **Your specialist** | LoRA adapters — **where they run is decided when the first one qualifies** *(rev 3)* | see below | see below | Distilled domain tasks |
| **Frontier** | Claude / GPT class | $3–15/M tok | 1–5s TTFT | Hard reasoning, long context, planning, capability generation |

**What actually happened** *(rev 5, 2026-10-03)*: this table and the reasoning below it were written for the original laptop (Iris Xe only, no discrete GPU). The machine changed; the real one has an NVIDIA MX450, and on it the owner built and measured a **2B** local model (Qwen3.5-2B, not 1.5B), through llama.cpp's own server, at **40 tok/s** — Section 36, Phase 5. The 1.5B figure and the bandwidth table below are kept as the reasoning record for a laptop with no discrete GPU, which is still the right analysis for *that* case (and for anyone building this plan on different hardware); they are not this machine's numbers any more. `core/model_registry.py`'s admission gate, not this document, is where a local candidate is actually judged against the tier it would displace.

### Why local generation is capped at 1.5B

| Constraint | Number |
|---|---|
| Memory bandwidth (LPDDR4X-4266, dual channel) | ~68 GB/s theoretical, 35–45 usable |
| Qwen2.5-1.5B Q4 | 1.0 GB, 18–25 tok/s, ~2–3s prefill on 1K |
| Qwen2.5-3B Q4 | 2.0 GB, 9–14 tok/s, 4–7s prefill — marginal |
| Qwen2.5-7B Q4 | 4.7 GB, 4–6 tok/s — pushes 16GB into swap |
| Usable RAM after Windows + browser | ~6–7 GB |
| Sustained load | Thin chassis throttles after 60–90s |

**Prefill, not generation, is the bottleneck.** Keep local prompts under ~800 tokens. Anything needing long context goes to a hosted tier.

**When to build the local tier (rev 2).** Not in Phase 3. Its only unique job is privacy-CRITICAL requests that need a model, and you do not know that volume until the bootstrap analysis and a few months of traces exist. Decide in Phase 5: build it if CRITICAL model-needing requests show up in real numbers; otherwise skip it and let hosted small + frontier cover everything else. **Until a local tier exists, a CRITICAL request that needs a model is refused with a clear message — it is never escalated off-machine.** Tools, actions and retrieval still serve CRITICAL data normally.

**Unaffected by all of this** — every discriminative model runs comfortably on CPU: bge-small embedding ~15ms, MiniLM cross-encoder ~25ms, GBT/LR heads <1ms, small NLI ~30ms. The infrastructure that makes this project interesting is not GPU-bound.

### Where the specialist tier runs *(rev 3)*

The table above once said "LoRA adapters on hosted base models, near base price". That assumed a paid host the budget never provided for: **the free tiers vesper uses (Google AI Studio, Groq) do not serve custom LoRA adapters.** A specialist therefore runs in one of two places, chosen when the first one qualifies (≥ 500 verified examples in one cluster, Section 30 item 14) — not before:

| Venue | Condition | Notes |
|---|---|---|
| **Paid multi-LoRA host** | Its *measured* cost for the specialist's real traffic fits inside the $20/month cap alongside everything else | Adapters on a shared base are cheap to serve; the base's hourly or per-token price is what counts |
| **Local** | The base is ≤ 1.5B (3B only if marginal latency is acceptable) on this hardware | Same limits as the local tier above; merged-and-quantized via the export pipeline (Section 31) |

If neither holds, the specialist is **not built**: hosted small and frontier keep the task, and the training data is kept for when one does. A specialist is admitted only through the admission gate (Section 28).

### When to revisit local models and adapters *(rev 3)*

The 1.5B cap is a fact about **this laptop**, not a design preference. Revisit the local tier — a 7–14B base, several LoRA adapters hot-swapped on one base, and third-party adapters as candidates — when **a GPU with ≥ 12 GB of VRAM becomes available** (desktop or external GPU). At that point, and only then:

- measure load time, adapter-switch time, tokens/s and RAM against the per-stage latency budgets (Section 6);
- choose one base per model family and keep adapters referencing it, never a copy of the base per adapter;
- run every candidate through the admission gate (Section 28), against the tier it would displace.

Until then, **specialisation comes from tools, rules, retrieval and constrained decoding** (Section 35), and model quality from the hosted tiers.

## 13. COMPOSITE

A named, versioned chain of capabilities registered as one match target.

```yaml
id: project.scaffold_docs
class: COMPOSITE
intent:
  description: Generate skills.md, README and structure docs for a code project
  examples: ['create skills.md for this project', 'generate project docs']

input_schema:
  required: [repo_path]
  properties:
    repo_path: {type: string, format: dir-path, must_exist: true}
    include: {type: array, default: ['skills.md', 'README.md', 'ARCHITECTURE.md']}

steps:
  - id: s1
    capability: fs.scan_repo
    params: {path: '$repo_path', max_depth: 4}
    produces: repo_tree
  - id: s2
    capability: code.extract_symbols
    params: {path: '$repo_path'}
    produces: symbols
  - id: s3
    capability: model.generate_docs
    params: {tree: '$repo_tree', symbols: '$symbols', targets: '$include'}
    produces: doc_contents
    tier_hint: frontier
  - id: s4
    capability: fs.write_files
    params: {base: '$repo_path', files: '$doc_contents'}
    produces: written_paths
  - id: s5
    capability: verify.markdown_valid
    params: {paths: '$written_paths'}

side_effects: FILESYSTEM_WRITE
reversible: true
```

Composites are how the two flywheels converge: frequently co-occurring chains discovered in traces get promoted to composites, eliminating planning cost for that task class permanently.

---

# PART IV — SUBSYSTEMS

## 14. Trace store

The substrate everything learned sits on. **Build it first, before anything else.**

```sql
CREATE TABLE traces (
  id                TEXT PRIMARY KEY,
  parent_id         TEXT,                  -- for steps within a plan
  session_id        TEXT,
  ts                REAL,
  entry_point       TEXT,                  -- cli | shell | voice | hotkey | trigger:<id> | api | schedule | import:<source>  (rev 4)
  raw_text          TEXT,
  text_hash         TEXT,
  is_bootstrap      INTEGER DEFAULT 0,     -- imported history, excluded from cost metrics
  is_shadow         INTEGER DEFAULT 0,     -- shadow run (rev 2): excluded from success/latency metrics, counted in cost

  -- triage
  task_type         TEXT,
  domain            TEXT,
  complexity        REAL,
  sensitivity       TEXT,
  side_effect_level TEXT,

  -- resolution
  matched_capability TEXT,
  match_score        REAL,
  match_runner_up    TEXT,
  match_gap          REAL,
  propensity         REAL,                 -- rev 2: P(chosen action) under the policy, written at decision time
  resolution_path    TEXT,                 -- trigger | embedding | rerank | model | planner | none

  -- execution
  plan_json         TEXT,
  executed          TEXT,                  -- capability id or model id
  tier              TEXT,                  -- tool | action | local | hosted | specialist | frontier
  params_json       TEXT,
  tokens_in         INTEGER,
  tokens_out        INTEGER,
  cost_usd          REAL,
  latency_ms_total  INTEGER,
  latency_by_stage  TEXT,                  -- JSON

  -- outcome
  verifier_score    REAL,
  verifier_detail   TEXT,
  escalated         INTEGER,
  escalation_reason TEXT,
  repaired          INTEGER,
  error             TEXT,
  undone            INTEGER DEFAULT 0,

  -- feedback
  explicit_feedback INTEGER,               -- -1 / 0 / +1
  implicit_signals  TEXT,                  -- JSON: copied, re-asked, edited, reopened

  output_hash       TEXT,
  output_preview    TEXT,
  retention_class   TEXT
);

CREATE VIRTUAL TABLE trace_vec USING vec0(trace_id TEXT, embedding FLOAT[384]);
CREATE INDEX idx_traces_ts ON traces(ts);
CREATE INDEX idx_traces_cap ON traces(matched_capability);
```

**Properties:** append-only, async writes (never in the latency path), embedding written on the background thread, `is_bootstrap` so imported history never pollutes cost and latency metrics.

**Shadow execution:** on a sampled 5% of requests, also run the next tier up and log both. At personal scale this costs a few dollars a month and gives you honest counterfactual labels — the exact data commercial routers cannot cheaply obtain.

**Time-dependent data — collect on schedule (rev 2).** Two kinds of data cannot be backfilled, so they start the day the model cascade exists (Phase 3), not when a model first needs them:

- **Shadow runs** — written as separate rows with `parent_id` set and `is_shadow = 1`. Sample only requests whose side effects are `NETWORK` or lower, or run the shadow at `FILESYSTEM_READ` level. A shadow run never mutates anything. Its spend counts against the budget.
- **Propensity** — the probability the routing policy gave to the action it actually took, written at decision time. Deterministic decisions record 1.0. Off-policy evaluation and IPS weighting (Sections 30, 40) are impossible without it, and it cannot be reconstructed afterwards.

A model trained late is fine. A counterfactual collected late does not exist.

## 15. Capability registry and resolution

### Registry

Loads all YAML specs at startup, validates against the meta-schema, checks handler entrypoints resolve, computes and caches embeddings for `description` + `examples` + `anti_examples`, builds the trigger regex table, and exposes filtered views (by `requires_network`, `status`, `sensitivity` ceiling).

Rebuilt on spec change via file watcher. Specs are code: they live in git, get reviewed, and have tests.

### Resolution — three stages

**Stage 1 — exact triggers** (rules, <1ms). High precision, low recall.

**Stage 2 — bi-encoder match** (<10ms). Embed query with bge-small, cosine against the capability index. At 200 capabilities this is a 200×384 matmul.

**Stage 3 — thresholds**

| Condition | Action |
|---|---|
| top > 0.80 and gap to #2 > 0.15 | Dispatch directly |
| top > 0.80, close second | Cross-encoder rerank top-3 (~25ms) |
| 0.55 ≤ top ≤ 0.80 | Hosted small model picks from top-5 with descriptions |
| top < 0.55 | No capability → planner or plain model answer |
| several strong, different domains | Likely multi-step → planner |

> **Measured amendment (2026-09-16, Phase 1 step 4).** With bge-small these numbers do not hold. Generic questions score 0.58–0.68, so the 0.55 floor never fires; a right top-1 leads by a median 0.054 and a wrong one never exceeded 0.081, so a 0.15 gap almost never fires. The implemented resolver uses **floor 0.70, direct 0.80, gap 0.05**, and resolves close calls by **asking the person to pick from the top three** (right one present 90% of the time) instead of a model — keeping Phase 1 at zero model calls. A cross-encoder or hosted-model disambiguator is added only when it beats asking on the golden set. Details: `.claude/skills/capability-authoring/SKILL.md` §2 and `src/vesper/core/resolver.py`.

`anti_examples` are embedded and subtracted from the score. This is the cheapest available fix for the most damaging failure mode — executing the wrong capability.

## 16. Parameter extraction

Turning natural language into a typed function call. One of the best small-model fits in the whole system.

- **Input:** request text + session artifacts + target JSON Schema
- **Output:** valid JSON instance
- **Model:** LoRA on Qwen2.5-1.5B with **GBNF grammar-constrained decoding** in llama.cpp, so malformed JSON is structurally impossible
- **Fallback:** hosted small model after two invalid attempts
- **Training data:** free — every successful execution yields a (text, schema, params) triple. Bootstrap from frontier extractions

**Rules that come before the model:**
- File paths mentioned literally → extract by regex, verify existence
- Artifact references (`$name`, "that file") → resolve from session, never generate
- Defaults present in schema → don't ask the model
- Required parameter missing with no default → **ask one clarifying question**

## 17. Planner

When no single capability matches but several partially do.

### Plan format

```json
{
  "goal": "summarise contract and extract key dates to a spreadsheet",
  "steps": [
    {"id":"s1","capability":"pdf.extract_text",
     "params":{"source_path":"contract.pdf"},
     "produces":"contract_text","depends_on":[]},
    {"id":"s2","capability":"model.summarise",
     "params":{"text":"$contract_text","max_words":300},
     "produces":"summary","depends_on":["s1"],"tier_hint":"hosted"},
    {"id":"s3","capability":"model.extract_structured",
     "params":{"text":"$contract_text","schema":"date_obligations"},
     "produces":"dates","depends_on":["s1"],"tier_hint":"hosted"},
    {"id":"s4","capability":"xlsx.from_json",
     "params":{"data":"$dates","output":"contract_dates.xlsx"},
     "produces":"dates_xlsx","depends_on":["s3"]}
  ],
  "estimated_cost_usd": 0.008,
  "estimated_latency_ms": 9000,
  "aggregate_side_effects": "FILESYSTEM_WRITE"
}
```

### Staged implementation

| Stage | Approach |
|---|---|
| 1 | Frontier only. Full capability catalogue in the prompt, constrained JSON output |
| 2 | Plan cache keyed by request template. Most multi-step tasks repeat verbatim |
| 3 | Benchmark **native function calling** (hand the catalogue to the frontier model as tools and let it orchestrate) against the custom planner. Less code, less control, better on novel compositions. Pick on measured results, not preference |
| 4 | Distil the planner to a hosted small model on cached frontier plans |
| 5 | Promote frequent plans to COMPOSITE capabilities — planning eliminated for those |

### Validation before execution (rules, not a model)

Every capability exists at the declared version and is ACTIVE · all required params present and type-correct · artifact references resolve · DAG is acyclic · preconditions satisfiable · aggregate side-effect level computed · estimated cost within budget.

### Execution

Topological sort, parallel independent branches, checkpoint the workspace after each step. On failure: repair the failed node, then replan from that node, never restart from zero.

## 18. Personal corpus index

Retrieval is meaningless without something to retrieve from. This is what makes the system personal rather than generic, and it is the one thing no API can replicate.

### Sources

| Source | Notes |
|---|---|
| Documents folder | pdf, docx, xlsx, pptx, md, txt |
| Code repositories | Respect `.gitignore`; index by symbol, not by line |
| Notes | Obsidian vault, markdown directories |
| Trace history | Your own past requests and outputs |
| Screenshots | Via OCR |
| Bookmarks / saved articles | Optional |

### Pipeline

```
file event or nightly scan
        ↓
  changed-file detection (mtime + content hash)
        ↓
  extract text (per-type tool)
        ↓
  structure-aware chunking
    markdown → by heading
    code     → by function/class (ast / libcst)
    pdf      → by page, then by paragraph
    xlsx     → by sheet + named range
        ↓
  embed (bge-small ONNX, batched, CPU)
        ↓
  store: sqlite-vec (dense) + FTS5 (BM25)
        ↓
  index manifest: path, hash, chunk count, indexed_at, sensitivity
```

### Sizing on your machine

| Quantity | Estimate |
|---|---|
| 50,000 chunks × 384 dims × 4 bytes | ~77 MB |
| bge-small throughput, batched, CPU | 50–100 chunks/sec |
| Full cold index of 50k chunks | 10–15 minutes |
| Incremental nightly | Seconds |

Entirely comfortable. Run the cold index once overnight.

### Retrieval

Hybrid always: BM25 (FTS5) and dense (sqlite-vec) in parallel, reciprocal rank fusion, then `bge-reranker-base` cross-encoder on the top 20 → top 5. **Do not train your own reranker.** BM25 alone beats dense alone more often than people expect, which is why you run both.

### Access control

Directories can be marked `never_index` or `local_only`. `local_only` chunks may be retrieved but never included in a prompt sent off-machine. Enforced in context assembly, not by convention.

### Context assembly (additive only)

The valuable operation is **adding** what the API cannot know: retrieved corpus chunks, your stated preferences, active project state, prior decisions on this topic, extracted constraints.

**Do not rewrite the user's words with a small model before sending to a frontier model.** Frontier models handle messy input well; a 1.5B rewrite drops implicit context, commits to one interpretation, and invents requirements. Compression when you must exceed context limits should be **extractive** (sentence scoring and selection), because extractive compression cannot hallucinate.

## 19. Memory, session and reference resolution

Three stores, each with a defined query it serves. Nothing else.

| Store | Contents | Query it answers |
|---|---|---|
| **Conversation buffer** | Last N turns + rolling summary | "What were we just doing?" |
| **Preference store** | Structured KV of stated preferences | "How does he like output formatted?" |
| **Project state** | Per-project facts, decisions, paths, conventions | "What are the constraints on this project?" |
| **Trace index** | Embedded history | "Have I asked something like this before?" |

Deliberately excluded: episodic/semantic/procedural memory taxonomies, memory consolidation, learned forgetting, knowledge graphs. Each is cognitive vocabulary without an engineering specification. If you cannot state the query a store serves, it is not a component.

**Forgetting is TTL plus explicit delete.** That is the real requirement (privacy), and it needs no model.

Reference resolution ladder as in Section 8.

## 20. Cache

| Tier | Method | Threshold |
|---|---|---|
| 1 | Exact hash on normalised text | exact |
| 2 | Semantic kNN over query embeddings | start 0.95, tune on traces |
| 3 | Cross-encoder confirmation for the 0.88–0.95 grey zone | — |

**Staleness is the hard part.** "Current price of X" must never hit cache; "explain how B-trees work" can hit forever. Start with rules over temporal markers, entity types and task type; upgrade to a learned volatility predictor once traces accumulate.

**Measure false-hit rate, not just hit rate.** Serving a stale answer is much worse than missing a hit. The loss is asymmetric and the metric must reflect that.

Cache tool outputs too, keyed on input file hash plus parameters. Converting the same PDF twice should be free.

## 21. Verification

| Class | Checks |
|---|---|
| **TOOL** | Output exists · opens without error · schema conforms · invariants hold (page count, row count, non-empty) · idempotent where claimed |
| **ACTION** | Precondition→postcondition assertion · mtime changed · process running · undo record written |
| **MODEL — structured** | JSON schema validity · required fields · type and range checks |
| **MODEL — code** | Compiles · imports resolve · generated tests pass · no banned calls · runs in sandbox |
| **MODEL — grounded** | Every claim entailed by retrieved context (NLI) · citations resolve to real spans |
| **MODEL — open-ended** | Learned quality model · self-consistency (API tier only, k samples) |

**On failure:** repair with the specific failure reason fed back (cheap, works well for format and syntax) → escalate one tier → surface to you with the diagnosis, never a bare error.

**Sandbox for code execution:** Docker container, no network, only an explicit input/output mount, memory cap 2GB, CPU cap 2 cores, wall-clock timeout 120s.

## 22. Safety

### Side-effect classification

| Level | Examples | Default gate |
|---|---|---|
| `NONE` | classify, summarise, compute | none |
| `FILESYSTEM_READ` | read pdf, list dir, search | none |
| `NETWORK` | fetch URL, API call | PII gate only |
| `FILESYSTEM_WRITE` | create docx, save xlsx | confirm if overwriting |
| `APP_STATE` | open Excel, modify open workbook | confirm |
| `IRREVERSIBLE` | delete outside trash, overwrite without backup, send email, git push, shell command | **always confirm, never remembered** |

A calibrated classifier predicts the level during triage, so the gate can fire before resolution completes. Rules cover clear cases. **Bias hard toward over-classification.**

### Confirmation gate and dry-run

Show the plan, the exact files touched, estimated cost, and what is reversible. For multi-step plans offer `--dry-run`: execute everything at `FILESYSTEM_READ` level and report what *would* happen.

### Autonomy dial

Static confirmation gates become either annoying or unsafe. Learn per-capability thresholds from your approve/reject history:

```python
autonomy_score[capability] = f(
    approvals, rejections, undos, verifier_pass_rate, executions
)
# promote AUTO when approvals ≥ 10, rejections = 0, undos = 0
# demote to CONFIRM on any undo or rejection
```

**The dial never applies to `IRREVERSIBLE`.** That level always confirms, permanently, regardless of history.

### Undo journal

```sql
CREATE TABLE undo_journal (
  id INTEGER PRIMARY KEY,
  trace_id TEXT, ts REAL,
  operation TEXT,          -- write | overwrite | move | rename | delete | app_state
  target_path TEXT,
  backup_path TEXT,        -- copy taken before mutation
  prior_state TEXT,        -- JSON, for non-file state
  reversible INTEGER,
  reversed INTEGER DEFAULT 0
);
```

Written **before** every mutation. `vesper undo` reverses the last operation; `vesper undo --last 5` reverses five; `vesper undo --trace <id>` reverses one task. Backups garbage-collect after 30 days.

This is roughly 80 lines of code and it will save you at least once.

### Sandboxing

- Generated code: Docker, no network, mounted I/O only, resource caps
- **Timing (rev 2):** the sandbox *interface* exists from Phase 0 and hand-written tools dispatch through a pass-through runner. The Docker backend is built in Phase 7, before the capability factory. **No generated or untrusted code executes anywhere until the Docker backend exists** — not even "just to try it"
- Registered tools: outside the sandbox only after tests pass **and** you approve
- ACTIONs: never sandboxed (they need real access), therefore strictest review
- `shell.run`: allowlist of permitted commands, never raw model output

### Secrets vault

Capabilities need credentials. Never in spec files, never in traces, never in git.

- Storage: Windows Credential Manager via `keyring`
- Reference in specs: `requires_secrets: [openai_api_key]`, injected at handler invocation
- **Redaction filter on every trace write**, matching known secret values and common patterns (API key formats, bearer tokens)
- `vesper secrets set/list/rm`; `list` shows names only

### Data lifecycle

Your privacy story is incomplete if you gate egress carefully and then store everything in plaintext forever.

| Sensitivity | Retention | Storage | Drive sync |
|---|---|---|---|
| CRITICAL | 30 days | Encrypted (SQLCipher, key in Credential Manager) | Never |
| HIGH | 180 days | Encrypted | Never |
| NORMAL | Indefinite | Plaintext | Yes |
| Artifacts | 90 days then prune large files | As above | Selective |

Commands: `vesper purge --before <date>`, `vesper purge --topic <query>` (semantic match), `vesper export --format jsonl`, `vesper forget --trace <id>` (removes trace, embedding, cache entries and derived training rows).

Nightly retention job runs from the trigger layer.

### Sensitivity / PII gate

NER (`presidio` or spaCy) + regex for structured PII (emails, phones, IDs, card numbers, API keys) + a calibrated topical classifier (health, finance, legal, personal).

- **Recall on CRITICAL must approach 1.0.** Precision is secondary. A false negative is permanent and unrecoverable
- **Redaction is not a substitute for local execution.** Placeholder substitution leaks structure and is frequently reversible from context
- The gate lives in the egress path itself, not in the router, so no routing bug can bypass it
- Per-session sensitivity accumulation: individually innocuous turns can become identifying together

## 23. Cost governor

Prediction without enforcement is not a budget.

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

- Pre-flight check at stage 11 using the output-length predictor
- Warning at 70%, degraded mode at 100% (frontier disabled, tools/actions/local/hosted-small still work)
- `vesper cost` shows month-to-date by capability, tier and day
- **Frontier prompt caching:** both major providers support it. Repeated system prompts and capability catalogues (which is most of your planner traffic) get 50–90% discounts for near-zero implementation effort. Enable it on day one of frontier usage

## 24. Async job queue

Video conversion, corpus reindexing, paper drafting and batch operations take minutes. Blocking on them makes the system unusable.

```sql
CREATE TABLE jobs (
  id TEXT PRIMARY KEY, trace_id TEXT, created_at REAL, started_at REAL, finished_at REAL,
  state TEXT,              -- PENDING | RUNNING | DONE | FAILED | CANCELLED
  capability TEXT, params_json TEXT, plan_json TEXT,
  progress_pct REAL, progress_msg TEXT,
  result_json TEXT, error TEXT, priority INTEGER DEFAULT 5
);
```

- SQLite-backed, 2 worker threads (your CPU has 8 logical cores; leave headroom)
- Capabilities declare `async_threshold_ms`; anything predicted above it auto-queues
- `vesper jobs`, `vesper jobs --watch`, `vesper cancel <id>`
- Toast notification on completion via `notify.toast`
- Jobs survive restart: PENDING and RUNNING states are recovered on startup

**Built (Phase 4, deliverable 3, 2026-09-26):** `jobs/queue.py`, `jobs/workers.py`, `vesper jobs` (`--watch`, `cancel`, `work`; the command is `vesper jobs cancel <id>` rather than `vesper cancel`). The table is as above plus `heartbeat_at`, `attempts`, `cancel_requested`, `owner` and `record_json` (the request's trace record at confirmation). The default threshold is 30 s, above every capability measured so far, so nothing built earlier changes behaviour; only NORMAL requests are queued (the job row is plaintext), and an ACTION waits for a journalled-job design (deliverable 6). A job's trace row is the request's own, written when it ends, with `13_queue_wait`. Cancelling a running job kills its sandboxed process tree. Detail in `documents/phase-4-state-of-the-build.md`.

## 25. Capability health

Capabilities rot silently. LibreOffice updates, a package breaks, Excel changes a COM interface, a path moves.

- Every capability declares a `smoke_test` with a fixture and assertions
- Weekly job (Sunday 02:00) runs all smoke tests
- Failure → `status: DEGRADED`, resolver excludes it, notification with the error
- `vesper health` runs on demand; `vesper health --fix` reinstalls missing binaries where it can
- Precondition failures at runtime also mark DEGRADED after three consecutive failures

Without this, the resolver confidently dispatches into a broken capability and you debug the router instead of the package.

**Built (Phase 6, 2026-10-04):** a smoke test now states its call (`params`, a recorded answer for a networked capability, `plan_only` for an ACTION) or `skip` with its reason; the 36 declared before had never been runnable. It runs on the request's own path, nothing leaves the machine, and an ACTION is applied only to scratch copies. DEGRADED is a per-version mark in `data/health/status.json` that the registry applies as a copy (re-read once per request, 43 µs), so a set-aside capability is answered as unavailable, never silently routed around; three *environment* failures in a row (a missing program or service, never a bad input) set one aside too, read from the traces. `vesper health` (`--dry-run`, `--list`, `--fix`: a fresh LibreOffice profile only) and the weekly trigger run the same check. First run on the owner's machine: 32 passed, 13 skipped with a reason, 9.9 s. Detail in `documents/phase-6-state-of-the-build.md` 4.4.

## 26. Trace explorer and observability

Not a dashboard. A CLI that replays one decision.

```
$ vesper trace 8f3a2b --explain

REQUEST  "convert the contract to word and pull out the dates"
ENTRY    cli · session 4a1f · 2026-03-14 09:22:11

TRIAGE                                                        18ms
  task_type      DOCUMENT_PROCESSING   0.91
  domain         LEGAL                 0.74
  complexity     0.62
  sensitivity    HIGH  → egress ceiling: hosted_small
  side_effects   FILESYSTEM_WRITE
  cache          MISS (best 0.71, below 0.95)

SESSION                                                        4ms
  "the contract" → C:/docs/acme_msa.pdf  (recent_artifacts[1])

RESOLUTION                                                     9ms
  1  doc.convert            0.83
  2  pdf.extract_text       0.71
  3  contract.analyse       0.68
  multi-strong → PLANNER

PLANNER                                        frontier   3.2s  $0.0041
  4 steps · est $0.008 · est 9s · FILESYSTEM_WRITE

CONFIRM  auto (autonomy score 0.94, no undos in 23 runs)

EXECUTION
  s1 doc.convert          TOOL     2.1s   $0      PASS
  s2 pdf.extract_text     TOOL     0.6s   $0      PASS
  s3 model.extract_dates  HOSTED   1.9s   $0.0018 PASS (schema valid, 7 dates)
  s4 xlsx.from_json       TOOL     0.3s   $0      PASS

VERIFY   all deterministic checks passed
TOTAL    8.1s · $0.0059 · undo available (2 files)
```

`vesper trace --failures --last 7d`, `vesper trace --capability doc.convert --stats`, `vesper replay <id> --policy new_router` for offline policy comparison.

Build this at Phase 4, not month nine. Debugging a multi-stage system blind is miserable.

**Built (Phase 4, deliverable 1, 2026-09-26):** `vesper trace` with `--explain`, `--failures`, `--stats` and `--capability`, `:why` at the prompt, and `vesper replay` (the candidate policy is the code being run; nothing executes). Building it found the first missing column: the resolver's verdict, full ranking, thresholds in force, held-back capabilities and the router's rule were not stored, so **migration 10 adds `decision_detail`**. Capability latency is reported without the person's time at the confirmation gate. Detail in `documents/phase-4-state-of-the-build.md`.

## 27. Offline degradation

Explicit mode rather than per-request failures.

- Auto-detect network loss; also `vesper --offline`
- Registry filters out `requires_network: true` capabilities
- Cascade drops to the local 1.5B tier if it has been built (Section 12); if not, model-requiring requests are queued or refused with a clear message
- Corpus retrieval, all tools and all actions continue working normally
- On invocation of an unavailable capability: state clearly that it needs network and offer the nearest offline alternative
- Queue frontier-requiring jobs for when connectivity returns

A meaningful share of your capability set works fully offline. That is worth surfacing rather than hiding.

## 28. Versioning and rollback

Every promotion — a capability, a spec change, a model adapter — writes a manifest:

```json
{
  "artifact": "capability:doc.convert",
  "from_version": "1.1.0",
  "to_version": "1.2.0",
  "promoted_at": "2026-04-02T14:11:00",
  "reason": "generated by factory, gap cluster #17",
  "eval_delta": {"success_rate": "+0.04", "latency_p50": "-180ms"},
  "approved_by": "user",
  "previous_artifact_path": "capabilities/.versions/doc.convert-1.1.0/"
}
```

`vesper rollback capability doc.convert` restores the previous version, re-embeds the registry, and logs the rollback. Same for model adapters. Keep the last three versions of everything.

### Model and adapter registry *(rev 3)*

Section 31 ends with "register in model registry"; this is that registry. One record per model or adapter vesper can call — a hosted model, a local GGUF, your own LoRA, or a third-party one — so every tier is tracked the same way, and the provider pins now in `core/provider_config.py` move into it when the first model artifact lands.

```yaml
id: extractor-lora-v2
kind: adapter                       # model | adapter
base: Qwen/Qwen2.5-1.5B-Instruct    # adapters only
base_revision: <exact commit hash>  # an adapter on the wrong base fails silently
source: own                         # own | third_party | provider
format: gguf-q4_k_m                 # safetensors | gguf-<quant> | hosted
size_bytes: 986000000
requires: {ram_gb: 1.5, vram_gb: 0}
license: {weights: apache-2.0, training_data: own-traces}
evidence: strong                    # strong | moderate | weak | unknown
eval:                               # vesper's own golden slice, never the card's numbers
  slice: param-extraction-v1
  against: hosted-small             # the tier it would displace
  delta: {accuracy: "+0.06", p95_ms: "-900", cost_per_1k: "-$0.20"}
status: production                  # candidate | experimental | production | retired
manifest: manifests/extractor-lora-v2.json
```

> **Implemented (Phase 3, 2026-09-26).** `src/vesper/core/model_registry.py` holds one record per pinned model (the pins themselves stay in `core/provider_config.py`, and a test keeps the two in step). For hosted models the gate's "golden slice" is the owner's own blind `vesper compare` verdicts: at least 20 decided head-to-head picks against the incumbent, a one-sided sign test at p ≤ 0.05, and a median answer time no worse than 2× the incumbent's. The gate recommends; the owner changes the pin. Details: `documents/phase-3-state-of-the-build.md` §4.2.

**Evidence grades** say how far a number can be trusted: *strong* — measured by vesper on its golden set; *moderate* — reproducible but self-reported; *weak* — model-card claims; *unknown* — nothing. Only *strong* can reach `production`.

### The admission gate for models and adapters *(rev 3)*

Nothing reaches `production` because it looks promising. Every model and adapter — your own or third-party — passes, in order:

```text
compatibility   exact base revision loads; tokenizer and chat template match
      ↓
golden slice    beats THE TIER IT WOULD DISPLACE on vesper's own slice
      ↓         (not merely the bare base: beating a 1.5B base is easy, beating
      ↓          the hosted tier that already serves the task is the bar)
latency/memory  within the stage budget (Section 6) and the RAM left after Windows
      ↓
failures        every miss on the slice read and classified
      ↓
decision        production | experimental | reject, written to the manifest
```

For your own LoRAs the parity check (Section 31) still runs after merging and quantizing — it answers "did quantization hurt?", the gate answers "was it worth having?". Both are required.

### Third-party adapters *(rev 3)*

Published adapters (Hugging Face, GitHub, paper releases) are **untrusted until proven**, in the spirit of invariant 7, and enter only as `candidate`:

- **Exact base match.** The base model *and revision* must be the ones the adapter was trained on.
- **safetensors only.** Pickle-format weights can run code when loaded; they are refused.
- **Licenses checked twice** — the base model's and the training data's. Adapters often inherit non-commercial or use-restricted terms.
- **Benchmarks are author claims** (`evidence: weak` at best) until vesper measures them. Public text-to-SQL, coding and tool-use scores carry benchmark-leakage risk; only the golden slice decides.
- **Pinned by content hash**, like every other artifact, so an upstream change cannot alter what runs.
- **Obsolescence is expected.** Base families turn over roughly twice a year and adapters do not transfer between bases; a third-party adapter is retired, not ported, when its base is.

**Adapters are never the default for general work.** They earn a place only for a narrow, repeated task with a fixed output format, and on this hardware only through the specialist venues in Section 12.

## 29. Cold-start bootstrap

The system is uselessly generic for its first month. Fix that on day one by importing history.

1. Export your existing ChatGPT / Claude conversation history (both support JSON export)
2. Parse into synthetic traces with `is_bootstrap = 1`
3. Embed and store
4. Use them to: seed triage training labels (frontier-label 1000, hand-correct), run the gap detector immediately to find your real recurring tasks, size the golden set, and estimate tool coverage before writing a single capability

**Critical:** bootstrap traces are excluded from cost, latency and escalation metrics. They have no execution data. They are label sources and gap evidence only.

This converts a month of cold-start into an afternoon of parsing, and it tells you which twelve capabilities to actually build.

---

# PART V — LEARNING

## 30. Custom models catalogue

Ranked by (value × feasibility) ÷ effort. Every one runs on CPU at inference; every one trains within free-tier limits.

**1. Capability Matcher** — most-invoked model in the system
- In: query → Out: ranked capability ids with scores
- Arch: bge-small bi-encoder over spec text; MiniLM cross-encoder rerank on top-3
- Train: none initially. Fine-tune the bi-encoder on confirmed matches after ~2K traces
- Eval: recall@1, recall@3, **false-dispatch rate** (weight heavily — wrong capability executing is worse than no match)
- Latency: <10ms

**2. Parameter Extractor** — the natural-language → function-call bridge
- In: request + session + JSON Schema → Out: valid JSON instance
- Arch: LoRA on Qwen2.5-1.5B, GBNF grammar-constrained decoding
- Train: free triples from every successful execution; bootstrap from frontier
- Eval: schema validity rate, slot F1, end-to-end execution success

**3. Side-Effect / Risk Classifier** — safety-critical
- In: request + candidate capability → Out: level, reversibility, confirm decision
- Arch: rules + calibrated logistic regression on embeddings
- Eval: **recall on IRREVERSIBLE ≈ 1.0**. Precision secondary

**4. Triage Bundle** — one embedding pass, seven heads
- Heads: task_type, domain, complexity, sensitivity, needs_capability, needs_retrieval, expected_format
- Arch: bge-small (frozen) → calibrated LR/GBT per head
- Train: 1000 frontier-labelled traces, hand-corrected. ~4 hours of work, the highest-leverage manual labour in the project
- Eval: per-head macro-F1, expected calibration error, end-to-end ablation
- **Why frozen embeddings over fine-tuned DeBERTa:** 5× cheaper training, 5× cheaper inference, instant retraining, interpretable coefficients, and only 2–4% accuracy behind. Fine-tune a head only when it demonstrably plateaus

**5. Sensitivity / PII Classifier** — NER + regex + topical head, high-recall thresholding. Recall on CRITICAL ≈ 1.0

**6. Per-Capability Success Predictor**
- In: query embedding + capability + params + context → Out: calibrated P(success)
- Arch: LightGBM per capability + isotonic calibration
- Train: execution outcomes. **Requires ε-greedy exploration and IPS weighting** — you only observe outcomes for capabilities you chose, so naive self-training reinforces blind spots invisibly. This is the most commonly botched part of self-improving routers. IPS needs the `propensity` column, which is logged from Phase 3 (rev 2)
- Eval: AUC, ECE, Brier; ultimately cost saved at fixed quality vs. always-frontier

**7. Capability Gap Detector** — drives Flywheel A and generates your roadmap
- In: unmatched or expensively-handled traces → Out: clusters ranked by frequency × cost, each triaged to tool / action / model
- Arch: HDBSCAN over embeddings + small model for naming and triage
- Eval: qualitative — do the clusters name tasks you'd actually want automated?

**8. Answer Quality / Reward Model**
- In: (query, answer, context) → Out: quality + dimensions + `would_escalation_help`
- Arch: MiniLM or DeBERTa-small cross-encoder, pairwise Bradley-Terry objective
- Train: shadow-run pairs ranked by a frontier judge in bulk, plus your own rankings as gold. Pairwise is far more sample-efficient than absolute scoring
- The `would_escalation_help` head matters more than the quality score: the question is never "is this good" but "is the expected gain worth the cost"

**9. Plan Validity Predictor** — rules for structure, GBT on plan features for success probability. Catches bad plans before they touch the filesystem

**10. Groundedness Scorer** — DeBERTa fine-tuned from an MNLI checkpoint. Per-class F1

**11. Cache Staleness Predictor** — GBT regression on volatility features. Asymmetric loss (false hits cost much more than misses)

**12. Ambiguity Detector** — classifier plus entropy over k sampled interpretations. Free weak labels from traces where you followed up with a correction. **Weight precision over recall** — asking unnecessarily is expensive

**13. Composite Miner** — frequent-sequence mining over plan traces; proposes COMPOSITE registration for chains occurring ≥5 times

**14. Domain-Distilled Specialist** — LoRA 1.5–3B. Needs ≥500 verified examples in one cluster. Runs on a paid multi-LoRA host within the budget cap, or locally at ≤ 1.5B; if neither fits, it is not built (Section 12, *rev 3*). Ships only through the admission gate (Section 28)

**15. Retrieval-Necessity Classifier** — LR on embeddings, trained on ablation runs. Skips retrieval on the majority of requests

**16. Extractive Context Compressor** — cross-encoder sentence scorer plus budgeted greedy selection. Cannot hallucinate by construction

**17. Repair-vs-Escalate Classifier** — GBT on failure-type features. Cheap wins on format and syntax failures

**18. Output-Length Predictor** — GBT, free labels from traces. Powers cost prediction and async thresholds

**19. Output Format Classifier** — linear head; feeds verifier and prompt constraints

**20. Test Generator** — LoRA on a small code model; mutation score as the metric. Makes the capability factory safe

**21. Personal Style Model** — score first, generate only if scoring proves useful. Trains on your accepted-vs-edited outputs

**22. Self-Consistency Scorer** — k samples, pairwise agreement. **Hosted/API tier only** on your hardware

### Free training signals you already collect

| Signal | Trains |
|---|---|
| Successful execution | Parameter extractor, capability matcher |
| Escalation | Success predictor, distillation set |
| **Undo** | Success predictor (strong negative), confirmation classifier, autonomy dial |
| Follow-up correction | Ambiguity detector |
| Copy / re-ask / edit | Quality model, style model |
| Shadow-run pairs | Reward model, off-policy evaluation |
| Cache re-ask after N days | Staleness predictor |

Undo is the most underrated of these. It is an unambiguous, unsolicited negative label, and you get it for free from a subsystem you're building anyway.

## 31. Training infrastructure

### Where things run

| Job | Platform | Time |
|---|---|---|
| Linear/GBT heads | Laptop CPU | seconds |
| Cross-encoder (22–100M) | Kaggle T4 | 20–40 min |
| NLI fine-tune | Kaggle T4 | 30–60 min |
| LoRA 1.5B | Kaggle T4 | 30–60 min per 1–2K examples |
| QLoRA 3B, 1024 ctx | Kaggle T4 | 1–2 hr per 1K examples |
| Anything larger | Rented GPU | $0.30–0.80/hr |

**Use Kaggle for batch training**, not free Colab: 30 GPU-hours/week, 9-hour sessions, and background execution that survives closing the tab. Free Colab caps around 4 hours with idle disconnects. Use Colab for interactive exploration.

### T4-specific gotchas that will break your first run

| Issue | Fix |
|---|---|
| Turing has **no bf16**; Qwen2.5/Llama-3 are bf16-trained → NaN loss in fp16 | NF4 4-bit base weights, LoRA params in fp32 |
| **No FlashAttention-2** (needs sm_80+) | `attn_implementation="sdpa"` or xformers; cap seq len at 1024 |
| Drive mount I/O is slow | Copy datasets to local Colab disk at job start |
| Session preemption | Checkpoint every N steps to Drive; resume on restart |

### Job harness (mandatory)

Deterministic seeds · checkpoint-to-Drive every N steps · resume-from-checkpoint · run manifest recording dataset version, hyperparameters, git SHA, resulting metrics. Preemption is the normal case on free tiers, not an edge case.

### Model export pipeline (mandatory)

```
LoRA adapter (Kaggle)
    → merge into base
    → convert to GGUF (llama.cpp convert script)
    → quantize Q4_K_M
    → PARITY CHECK against fp16 on a held-out set
    → version + manifest + push to Drive
    → register in model registry
```

**The parity check is not optional.** Without it you will ship a quantization that silently degraded output quality and spend a week blaming the router.

### What Google Drive is for *(rev 3)*

Drive (400 GB) is **cold storage**: training checkpoints, run manifests, archived weights and adapters, and trace-store snapshots. **Nothing runs from it.** Inference loads weights from the laptop's local disk into RAM, and live SQLite files never sit in a synced folder (sync corrupts a database mid-write). So the constraint that shapes the model ecosystem is **compute and local disk, not Drive capacity** — 400 GB would hold dozens of 7B models this laptop cannot run usefully (Section 12).

Storage rules: one base per model family, with adapters referencing it rather than a copy of the base each; the last three versions of everything (Section 28) and nothing older; quantized variants kept only if they passed the parity check; a local disk budget checked before any download, since the SSD, not Drive, fills first.

## 32. Evaluation framework

Public benchmarks are useless here. MMLU tells you nothing about whether the system handles your requests.

### Golden set

200–400 real requests sampled from your traces, stratified across capability classes and task types. Reference outputs from the best available frontier model, hand-corrected by you. Budget one full day. Version it in git. Maintain a **held-out slice you never inspect** to catch overfitting.

**Built in two stages (rev 2).** Invariant 8 applies from the first routing decision, so a golden set cannot wait until Phase 6:

| Stage | When | Size | Purpose |
|---|---|---|---|
| Minimal | Phase 1 | ~50 requests from bootstrap traces, hand-verified | Lets `vesper eval` score every change from week 5; makes Phase 3's "chooses correctly" measurable |
| Full | Phase 6 | 200–400, stratified, with held-out slice | Tool coverage %, replay comparisons, the strategic fork |

### Metrics

| Metric | Scope | Why |
|---|---|---|
| Capability recall@1 · **false-dispatch rate** | Resolution | Wrong execution is worse than no match |
| Parameter validity · slot F1 | Extraction | Invalid params equal failed execution |
| **End-to-end task success** | All | The only metric you feel day to day |
| **Daily invocations** (rev 2) | Usage | Leading indicator of abandonment, tracked from Phase 2. Floor and stop rule in Section 39 |
| Cost per request · month-to-date | All | The optimisation target |
| Latency p50 / **p95** | All | p95 determines whether you keep using it |
| **Tool coverage %** | Flywheel A | Share of requests handled with zero model calls. **Headline number** |
| Gap closure rate | Flywheel A | Gaps detected → capabilities shipped |
| Escalation rate by cluster | Flywheel B | Should decline monotonically on a fixed distribution |
| Cache hit rate · **false-hit rate** | Cache | Hit rate alone is a vanity metric |
| Verifier precision / recall | Verification | Everything downstream depends on it |
| Calibration error (ECE) | All probabilistic outputs | Thresholding uncalibrated scores is meaningless |
| **Undo rate** | Safety | High undo rate means the confirmation gate is mis-tuned |
| Trigger precision | Ambient | Fired usefully vs. fired noisily |

### Replay harness

Re-run historical traces against a candidate policy offline before deploying it. This is how you evaluate a router change without risking live behaviour, and it is the mechanism behind the off-policy evaluation research direction.

---

# PART VI — BUILD

## 33. Capability catalogue

### Starter set — build exactly these twelve

Resist building more until the gap detector has evidence.

**Bootstrap swaps (rev 2).** These twelve are a strong default, not a fixed list. If the Phase 0 bootstrap analysis shows a real recurring task cluster the list misses, it may replace a starter capability you never actually do — **up to four swaps, each backed by a named cluster**. Never more: the "build 50 capabilities" trap starts as "but my task mix is special." Swaps change *which* twelve, never *how many*.

| # | Capability | Class | Stack |
|---|---|---|---|
| 1 | `doc.convert` — universal format conversion | TOOL | LibreOffice headless (persistent process) + pandoc + `pdf2docx` for PDF → DOCX. **Highest value per hour in the entire project** |
| 2 | `pdf.extract_text` | TOOL | `pdfplumber` / `PyMuPDF` |
| 3 | `pdf.merge_split_rotate` | TOOL | `pypdf` |
| 4 | `fs.organise` — move/rename by pattern, date, type | ACTION-1 | `pathlib`, `shutil`, undo journal |
| 5 | `fs.search` — name, content, date | TOOL | `pathlib` + `ripgrep` |
| 6 | `app.open` / `app.open_with` | ACTION-1 | `os.startfile` |
| 7 | `xlsx.read` / `write` / `apply_formula` | ACTION-1 | `openpyxl` |
| 8 | `docx.create_from_markdown` | TOOL | `pandoc` |
| 9 | `web.fetch_clean` — URL to clean text | TOOL | `httpx` + `trafilatura` |
| 10 | `project.scaffold_docs` — skills.md, README, architecture | COMPOSITE | scan → model → write → verify |
| 11 | `media.convert` — image/audio/video | TOOL | `ffmpeg`, `Pillow` |
| 12 | `text.diff_and_merge` | TOOL | `difflib` |

Your two named examples: **PDF→DOC** is #1, pure tool, zero model, ~2s, verified by opening the output and comparing page counts. **skills.md generation** is #10, a composite where all three classes cooperate through the workspace.

### Second wave (gap-detector-driven, roughly months 3–6)

`pdf.ocr` · `xlsx.pivot` · `xlsx.chart` · `word.find_replace_styled` · `code.extract_symbols` · `fs.dedupe` · `fs.batch_rename_pattern` · `web.monitor_page` · `email.draft` · `calendar.create_event` · `git.summarise_diff` · `data.clean_csv` · `notes.append` · `screenshot.ocr_index`

### Owner-requested capabilities, placed in their phases *(rev 4)*

The owner's wish list (2026-09-25) gave every item a phase, a class and a boundary. **Built** means done, verified and measured; the rest are commitments to implement *when that phase arrives*, not before. Each still lands the usual way: spec, handler, checks, tests, golden entries and a measurement in one commit, under the written exception in `documents/capability-expansion.md` or on the gap detector's evidence.

| Wish | Phase | Class and tier | Boundary |
|---|---|---|---|
| **Switch models easily; the current one is not efficient enough** | 2 *(built)*: `vesper models`, `vesper compare`, `vesper ask --provider`. 3: the model registry and admission gate (Section 28) read your verdicts, and the cascade order comes from measured preference | Rules over the pins in `core/provider_config.py`; MODEL backends behind `core/providers.stream_chat` | A pin changes only in `provider_config.py`, with a new measurement, and never to an alias. `compare` shows answers blind and in a random order, refuses `*-latest`, and runs the same sensitivity gate as `ask` |
| **System tasks anywhere: folders, opening Word and Excel, writing text where I say** | 2 *(built)*: `fs.make_folder`, `fs.write_text`, `app.open`, `xlsx.create` / `set_cell` / `read`, `docx.append_text` / `replace_text`, `pptx.create_from_markdown` | ACTION-1 and TOOL, file level (openpyxl, python-docx, pandoc) | "Master of Word, Excel and PowerPoint" is a direction, not a deliverable: each operation is a capability with its own number. Tier 4 (vision GUI) stays banned |
| …the same, in plain words, and composing content | 3: model-assisted parameter extraction (ranges, sheets, paragraph targets); composites where a model writes the markdown and the tool writes the deck or document | COMPOSITE over the Phase 2 tools | The model proposes parameters; the rule-based path still runs first, and the verifier still checks the file |
| …what files cannot do (running workbook, charts, pivots) | 7 | ACTION tier 2 (COM / xlwings); second wave `xlsx.chart`, `xlsx.pivot`, `word.find_replace_styled` | Each needs a written reason and gap-detector evidence; COM is not used where file editing works |
| **Stop typing `& $vesper ...`** | 2 *(built)*: plain `vesper` opens a prompt; every request after the first starts warm | The one front door (Section 0.6) | Non-terminal use still prints help; nothing here is a second path around the gates |
| **Voice: say "convert this pdf to word"** | 4 | Front end, not a capability: wake word → STT → the ordinary request path → TTS | Everything local. Wake word: the owner's `.onnx` models ("vesper", "hey vesper") in a separate always-on listener, off the request path, with its battery and CPU cost measured. STT: local (candidates such as faster-whisper `small.en`, measured on the golden set spoken). TTS: Windows SAPI first, a neural voice only if measured better. Entry point `voice`; low recognition confidence reads back before acting; **IRREVERSIBLE and ALWAYS_CONFIRM are never confirmed by voice alone** (typed or hotkey). Audio is never stored or sent |
| **Hugging Face: search the hub, inspect metadata, download public models and adapters** | 3: read-only `hf.search`, `hf.model_info`. 4: downloads as jobs | TOOL (NETWORK), fetching through `web.get`; downloads through the job queue | The `huggingface_hub` client has its own HTTP stack, so it is wrapped or a written exception is made: never called around the egress gate. Anything downloaded lands in `tools/models/` only through the admission gate (Section 28): safetensors, hash-pinned, exact base revision, never executed on download. **Built (Phase 4, 2026-09-27):** `hf.download` as a job (exact commit, safetensors only, every hash checked, no code) and `vesper models install`; large files wait for the owner's decision on signed CDN redirects (the egress gate refuses them) |
| **GitHub: search public repos, read metadata, clone or download** | 3: read-only `gh.search_repos`, `gh.repo_info`. 4: clone and download as jobs | TOOL (NETWORK) via `web.get`; clone is an ACTION into a folder the person chose, undoable | `git` resolved through `KNOWN_BINARIES`, never `PATH`. Repository contents are untrusted input: never executed, never installed, never followed into an instruction. **Built (Phase 4, 2026-09-27):** `gh.clone`, a queued ACTION: MinGit from `tools/git` clones into vesper's run folder with the network locked to the one checked address, then one journalled move places it |
| **A PR agent that posts my work and makes me popular** | Split. Drafting: 3. Publishing to one platform: 4 or later. The rest: never | Drafting is a model composite grounded in *your own* artifacts and traces (citations to what you actually did; groundedness check from Phase 5). Publishing is an ACTION, **ALWAYS_CONFIRM**, irreversible | The draft shows exactly what it will say and where. The token lives in the vault; content is NORMAL-sensitivity only. **Autonomous posting to many sites to gain reach is not built** (Section 34, Category E): irreversible, public, against most platforms' terms, and it manufactures the appearance of interest rather than the substance |
| **arXiv: search, download, summarise and teach the important findings** | 2 *(built)*: `paper.fetch`. 3: `arxiv.search` and the teaching mode of `notes.compose`. 5: taught papers enter the corpus | TOOL (NETWORK, `export.arxiv.org` as arXiv asks programs) and a COMPOSITE (fetch → sectioned text → model lesson → grounding check) | The lesson covers findings, techniques, limitations and a glossary, and each claim is tied to a section of the paper, so a claim with no source is caught. Summarising is a model's job; fetching and sectioning are not |
| **Undo the first of ten tasks, not only the last** | 2 *(built)*: `vesper undo --list` (numbered, with what each did), `--nth N`, `:undo N` at the prompt | The undo journal, unchanged | Undoing an early task leaves later ones alone and never overwrites; when a later task touched the same files it says so first |
| **Note what it cannot do, from PowerShell or voice** | 2 *(built)*: `vesper gaps`. 4: voice requests included. 7: the gap detector. 8: the factory starts from the top of the ranking | Reads existing trace columns; no new column | Section 0.6 |

### Large composites (month 6+)

**`research.write_paper`** — `retrieval.search` → `model.outline` → `model.draft_sections` → `tool.bibtex_format` → `tool.latex_compile` → `verify.compiles` → `model.review_pass`. Build after the composite machinery is proven on something simpler.

**`project.weekly_digest`** — scheduled trigger → `git.summarise_diff` → `trace.summarise_week` → `model.write_digest` → `notify.toast`.

## 34. Priority categories

### CATEGORY A — CORE

Trace store · capability registry + spec loader · resolver · tool execution layer · shared workspace · session state + reference resolution · side-effect classifier · confirmation gate · undo journal · sandbox · secrets vault · deterministic verifier suite · sensitivity/PII gate · two-stage cache · triage bundle · model cascade + circuit breaker · parameter extractor · cost governor · **trigger bus** · **job queue** · **personal corpus index** · **data lifecycle + encryption** · starter twelve capabilities · eval harness + golden set · feedback capture · trace explorer · **cold-start bootstrap**

### CATEGORY B — HIGH VALUE

Planner + validator + plan cache · native function-calling benchmark · capability gap detector · per-capability success predictor · capability health checks · hybrid retrieval + reranking · context assembly · ambiguity detector · preference and project state · failure clustering · distillation pipeline · composite miner · autonomy dial · version rollback · offline mode · citation/groundedness verification · ACTION tier 2 (COM/xlwings) · **voice front end: local wake word, STT and TTS** *(rev 4)* · **read-only Hugging Face, GitHub and arXiv search** *(rev 4)*

### CATEGORY C — ADVANCED

Capability factory · learned answer quality model · parameter-extractor LoRA · first domain specialist · plan distillation · active learning loop · conformal escalation thresholds · dry-run simulation for multi-step plans · speculative parallel execution · proactive capability suggestions · phone access (FastAPI + Tailscale) · **publishing to a single platform, always confirmed** *(rev 4)*

### CATEGORY D — RESEARCH

Deterministic-vs-learned allocation prediction · dual-flywheel longitudinal measurement · off-policy evaluation of capability routing · personalised reward modelling · value-of-information escalation · unbiased self-improving routing with IPS correction · learned capability composition

### CATEGORY E — DO NOT BUILD

| Idea | Why not |
|---|---|
| **Vision-based GUI agent** | Tier 4 automation. Breaks on resolution, theme, version, window position. Every hour here is wasted |
| **Autonomous capability registration** | Generated code promoted to trusted without review is how you get a silent `rm -rf` |
| **Self-modifying orchestrator core** | The factory generates capabilities, never core logic. Permanent boundary |
| **General workflow DSL** | You will rebuild LangGraph worse |
| **Knowledge graph** | Extraction unreliable, schemas drift, maintenance continuous. Hybrid retrieval answers the queries you'd actually pose |
| **Episodic/semantic memory taxonomy** | Cognitive vocabulary, not an engineering spec |
| **Memory consolidation / learned forgetting** | Solves a scale problem you won't have. TTL and explicit delete cover the real need |
| **Continual / online weight learning** | Silent corruption with weeks-long detection lag |
| **Custom embedding model, tokenizer, or reranker** | Months of work to underperform off-the-shelf. Never |
| **Building 50 capabilities up front** | Build 12, log traffic, let the gap detector pick the rest |
| **Multi-agent debate / default ensembles** | 3–5× cost, marginal inconsistent gains, hard to debug |
| **Dashboards before data** | sqlite3 and a notebook until the queries stabilise |
| **Local 3B/7B general tier** | Hardware. See Section 12, which also says when to revisit it *(rev 3)* |
| **Adapters as the default for general work** *(rev 3)* | On this hardware they would run on a weaker base than the free hosted tier: lower quality *and* higher latency. Adapters are for narrow, repeated, fixed-format tasks only, through the admission gate (Section 28) |
| **A catalogue of third-party adapters** *(rev 3)* | Surveying adapters by domain goes stale within months and invites trusting model-card numbers. Candidates enter one at a time, when a specific task and a golden slice exist |
| **Prompt rewriting before frontier calls** | A weak model rewriting input for a strong one is usually net-negative |
| **Autonomous multi-site publishing to gain reach** *(rev 4)* | Posts are public and cannot be recalled, most platforms forbid automated promotion, and it produces the look of interest rather than the substance. What is built instead: drafts grounded in your own work (Phase 3) and publishing to one platform, one confirmed post at a time (Phase 4 or later) |
| **Multi-user / team features** | Single-user overfitting is your entire advantage. Don't dilute it |

## 35. Technology decision table

**Governing rule: the least powerful technology that clears the quality bar.**

| Task | Level | Why not higher |
|---|---|---|
| Format conversion, file ops, media, archives | **TOOL** | Deterministic. A model is slower, costlier, and can fail |
| Launching apps, scheduling, notifications | **ACTION-1** | An OS API call |
| Spreadsheet / document manipulation | **ACTION-1** (file-level) | Never open the app when you can edit the file |
| Normalisation, hashing, dedup, format checks | **Rules** | Deterministic problems have deterministic solutions |
| Input token / cost estimation | **Rules** | Tokenizers count exactly. Predicting a computable number is absurd |
| Structured PII | **Rules + off-the-shelf NER** | Regex for card numbers is 100% precise |
| Capability selection | **Bi-encoder + rules** | 200 descriptions, one matmul. An LLM here is absurd |
| Triage, complexity, risk, format | **Frozen embeddings + linear heads** | The embedding already encodes semantics |
| Success prediction, staleness, length | **GBT + calibration** | Tabular, mixed features, thousands of rows. GBTs dominate this regime |
| Semantic similarity, cache, retrieval | **Off-the-shelf embeddings** | Solved problem |
| Reranking | **Off-the-shelf cross-encoder** | bge-reranker is strong and free |
| Answer quality scoring | **Small fine-tuned cross-encoder** | Needs joint attention, but it's scoring not generation — 22–100M suffices |
| Groundedness | **Fine-tuned NLI** | Purpose-built, tiny, fast |
| Parameter extraction, query rewriting | **LoRA 1.5B + grammar constraints** | Generative but narrow and short |
| Domain-specialised generation | **LoRA 1.5–3B** (venue: Section 12) | Where distillation pays off — on your own verified data |
| Planning, tool-code generation, hard reasoning | **Frontier** | What they're for. One-time generation cost amortises forever |

**Tasks that tempt an adapter and should not get one** *(rev 3)* — each already has a lower level that clears the bar:

| Task | Level | Why not an adapter |
|---|---|---|
| Structured output (JSON, YAML, typed plans, tool arguments) | **Constrained decoding** — JSON Schema / GBNF, native structured output | Malformed output becomes impossible, not just less likely |
| Choosing which tool to call | **Bi-encoder + rules** (the resolver) | vesper's tool choice is deterministic; the model never picks tools |
| Arithmetic, algebra, statistics | **Python / SymPy as a tool** + a reasoning model | A computed answer is exact; a tuned model is only likelier to be right |
| Code security review | **Semgrep / Bandit / pip-audit**; a model only triages findings | Deterministic scanners are precise and explain themselves |
| Text-to-SQL | **Execute, check against the schema, repair** | The database is the verifier; public SQL-adapter scores carry benchmark-leakage risk |
| Data analysis, notebooks | **Sandboxed Python loop** (run → observe → repair) | The work is execution, not a style of text |
| Screenshot or mock-up → frontend code | **Hosted vision model** | Needs a multimodal model this laptop cannot run; a text-only LoRA cannot see |
| Teaching, explanations | **Prompting + retrieval** | Tone is cheap to prompt; an adapter adds a model to maintain |

**The heuristic:** discriminative task (classify, score, rank, match) → small model on frozen features. Generative task → small LLM minimum. Deterministic task → no model at all. The most common architectural mistake in systems like this is using generation where a function call would do.

## 36. Implementation plan

Assumes 10–15 hrs/week. Each phase has an exit criterion; do not advance without meeting it.

> **Revision 2 (2026-09-15) — eight corrections applied.** Rationale for each is in `documents/vesper-build-plan.md`, Part A. Changed rows are marked *(rev 2)*.
>
> A1 minimal golden set moves to Phase 1 · A2 shadow execution starts in Phase 3 · A3 propensity logging starts in Phase 3 · A4 sandbox *interface* stays in Phase 0, Docker backend moves to Phase 7 · A5 local 1.5B deferred to Phase 5 and evidence-gated · A6 bootstrap analysis moves to the front of Phase 0 · A7 daily-use gate from Phase 2 · A8 Week 0 decisions and environment spike

### Week 0 — Two days · Decisions and environment spike *(rev 2)*

| Deliverable | Detail |
|---|---|
| Answer the open questions | Section 41. Question 3 (primary interface) is the most urgent: it fixes which implicit feedback signals the trace store must capture from day one |
| Environment spike | Convert a real file with each binary: `soffice --headless` (3-page PDF with a table), `pandoc`, `ffmpeg`, `tesseract`, `ripgrep`. Confirm `sqlite-vec` and FTS5 load in your Python build. Record measured p50 latencies as the first `cost_model` values |
| Deliberately not installed | llama.cpp / Vulkan — see Phase 5 |

**Exit:** the five open questions have written answers, and every binary the starter twelve depends on has converted a real file.

### Phase 0 — Weeks 1–2 · Foundation and evidence

| Deliverable | Detail |
|---|---|
| Repo scaffold | Windows-native Python 3.12, venv, ruff, pytest, pre-commit, git |
| **Trace store** | SQLite + sqlite-vec, full schema (Section 14) including `propensity` and `is_shadow`, async writer |
| Instrumentation wrapper | Wrap whatever API you use today. Start logging by day 2 |
| **Cold-start bootstrap** | Import ChatGPT/Claude history, embed, mark `is_bootstrap` |
| **Bootstrap analysis** *(rev 2)* | Cluster the bootstrap traces into a ranked list of real task clusters. Decides the starter-twelve swaps (Section 33) and whether the local tier has any work (Phase 5) |
| Secrets vault | `keyring` → Windows Credential Manager, redaction filter on trace writes |
| Sandbox interface *(rev 2)* | Executor contract plus a pass-through runner for hand-written tools. The Docker backend lands in Phase 7 |

**Exit:** every request you make from now on is logged, **and** you have a ranked list of your real task clusters.

Do the bootstrap analysis before Phase 1. It tells you your real task mix and which capabilities to prioritise.

### Phase 1 — Weeks 3–5 · Capability spine and first measurement

| Deliverable | Detail |
|---|---|
| CapabilitySpec schema + loader | YAML, meta-schema validation, entrypoint resolution |
| Registry | Embedding index, trigger table, filtered views, hot reload |
| Verifier engine | Per-capability check bundles. Build before the resolver (invariant 2) |
| Resolver | Triggers → bi-encoder → thresholds → disambiguation |
| Tool execution layer | Typed I/O, dispatch through the sandbox interface, timeout, structured errors |
| Shared workspace | Typed artifacts, `$ref` resolution, step checkpoints |
| Capabilities #1, 2, 3, 5, 9, 12 | The six pure tools, subject to bootstrap swaps (Section 33) |
| **Minimal golden set + eval runner** *(rev 2)* | ~50 real requests from bootstrap traces, hand-verified; `vesper eval` prints a score. Grows to 200–400 in Phase 6 |

Build order inside the phase: verifier → registry → resolver → executor.

**Exit:** `vesper "convert report.pdf to word"` works end to end, verified, with zero model calls — **and `vesper eval` prints a number.**

### Phase 2 — Weeks 6–8 · Safety, actions and daily use

| Deliverable | Detail |
|---|---|
| Side-effect classifier | Rules + LR head |
| Confirmation gate + dry-run | Plan display, file list, cost, reversibility |
| **Undo journal** | Backup-before-mutation, `vesper undo`. Lands before the first ACTION handler ships |
| ACTION handlers tier 1 | `fs.*`, `app.open`, `xlsx.*`, `clipboard.*`, `notify.*` |
| Capabilities #4, 6, 7, 8, 11 | Remaining starter set |
| Sensitivity / PII gate | NER + regex + topical head, egress-path enforcement |
| **Data lifecycle** | Retention classes, SQLCipher for CRITICAL/HIGH, `vesper purge`, `vesper forget` |
| **Daily-use metric** *(rev 2)* | Daily invocation count, tracked from here on. Floor and stop rule in Section 39 |
| **The prompt, the wish list, numbered undo, model choice** *(rev 4)* | Built. `vesper` opens a warm prompt (no command to type); `vesper gaps` notes what it could not do; `vesper undo --nth N` reaches any earlier task; `vesper models` and `vesper compare` measure which model answers you better. The tier-1 tools and actions added on the owner's expansion decision are in Section 33 |

**Exit:** `vesper "organise my downloads by type and date"` works, confirms, and is fully undoable — **and vesper is your default tool for file conversion and file organisation.**

### Phase 3 — Weeks 9–12 · Intelligence layer and honest data

| Deliverable | Detail |
|---|---|
| Triage bundle | bge-small ONNX + seven heads; labels from bootstrap traces, hand-corrected |
| Two-stage cache | Exact → semantic, staleness rules, false-hit tracking |
| Model cascade + circuit breaker *(rev 2)* | Hosted small + frontier. Local 1.5B deferred to Phase 5 (Section 12) |
| Parameter extractor v1 | Hosted small model, schema-constrained |
| **Cost governor** | Budget caps, degraded mode, prompt caching enabled |
| **Shadow execution** *(rev 2)* | Sampled 5%: also run the next tier up and log both (`is_shadow = 1`). Never performs side effects; spend counts against the budget |
| **Propensity logging** *(rev 2)* | Record the probability of the chosen action on every routed decision, from the first day of the cascade. Cannot be reconstructed later |
| Capability #10 | First COMPOSITE — proves all three classes cooperate |
| **Typed requests fall through to a model** *(rev 4)* | Until here the prompt *offers* a model for a question no tool answers, and asks first. From here the router makes that choice, measured on the golden set, and `vesper gaps` stops listing the requests a model now answers. **Built 2026-09-26** (`core/router.py`; golden set v9: route accuracy 91.2%, 0 requests wrongly answered by a model) |
| **Model registry, admission gate, your verdicts** *(rev 4)* | Section 28. The cascade order comes from `vesper compare` picks, not from one afternoon's latency |
| **Read-only search and metadata** *(rev 4)* | `arxiv.search`, `hf.search`, `hf.model_info`, `gh.search_repos`, `gh.repo_info`: TOOLs (NETWORK), every fetch through `web.get`. **Built 2026-09-26** (golden v11; live 25/25 verified) |
| **Teaching and drafting composites** *(rev 4)* | `notes.compose` teaching mode for papers (findings, techniques, limitations, glossary, each claim tied to a section); Office composites (a model writes the markdown, a tool writes the file); content drafts from your own work, never published; model-assisted parameter extraction for Office requests |

**Exit:** the system chooses correctly between tool, action and model without you specifying which, **as measured on the golden set**.

**Audited twice (2026-09-27):** every deliverable checked against the code and run live again; the second audit fixed six defects (billed failures and cumulative caps in the cost governor, an output bound never sent to paid providers, enum values a model chose rather than read, an empty `hf.search` for ordinary words, `vesper cost` attributing spend to capabilities) and recorded what stays open (the owner's compare picks and triage labels; drafting from the owner's work and NLI groundedness wait for Phase 5). Detail in `documents/phase-3-state-of-the-build.md` section 4.13.

### Phase 4 — Weeks 13–16 · Ambient and async

| Deliverable | Detail |
|---|---|
| **Trigger bus** | File watch, schedule, hotkey, webhook; loop guard, rate limits, kill switch |
| Starter triggers | The seven in Section 7, all starting at NOTIFY_ONLY |
| **Job queue** | SQLite-backed, 2 workers, progress, cancel, restart recovery, toast on completion |
| **Session layer** | Recent artifacts, entity bindings, reference resolution ladder |
| **Trace explorer** | `vesper trace --explain`, failure views, per-capability stats |
| **Voice** *(rev 4)* | Wake word (the owner's `.onnx` models), local STT, local TTS, entry point `voice`. Spoken read-back for anything that asks; **IRREVERSIBLE and ALWAYS_CONFIRM are never confirmed by voice alone** |
| **Tray daemon and hotkey** *(rev 4)* | The warm process made permanent: the prompt and the listener without opening a terminal |
| **Downloads and clones as jobs** *(rev 4)* | Hugging Face models and adapters (through the admission gate, Section 28) and GitHub repositories, on the job queue: progress, cancel, restart recovery |
| **Publish to one platform** *(rev 4)* | An ACTION, ALWAYS_CONFIRM, showing the exact text and destination. Nothing autonomous, nothing to more than one site |

**Exit:** a new PDF in Downloads gets indexed and renamed without you doing anything, you can explain exactly why any decision was made, **and a spoken request does what the same typed one does** *(rev 4)*.

**Status (2026-10-03), the owner's "make it feel like Jarvis" list** *(rev 5)*: five more items landed on this branch, each small, each measured against the existing suite rather than against a new one, none changing which capability or model is chosen. **One voice**: every model answer (`vesper ask`, the shell, the router's model route, the interpreter's own small-talk and wish-list replies) now opens with one short, constant persona preamble (`core/persona.py`) naming traits, not a character to imitate, so the same question reads the same way whichever free model answered. **The laptop's power state**: `core/power.py` reads Windows' battery status (one ctypes call); the confirmation gate's cost line names it when a capability's measured p95 is slow enough to matter, never changing what runs. **A morning briefing**: `vesper briefing` (counts only, like `vesper usage` and `vesper cost`, never like `vesper gaps`) reads what happened since it was last given from the stores that already exist (requests, jobs, trigger firings, model spend), reachable typed, at the shell's `:briefing`, printed once unprompted when the shell or tray opens, and spoken on request in a voice conversation ("give me a briefing", "what did I miss"). **The on-screen pill shows the plan**: a new "confirming" state names the plan in a few words right as the gate is about to ask "Go ahead?" (`cli/indicator.py`), using the hook `ConversationConfirm` already had and nothing used. **A stale backlog is cleared**: saying "cancel" or "go to sleep" now drops whatever status lines were still queued but not yet spoken (`SpeechQueue.interrupt`), so the person is not held through several sentences that no longer matter. **Declined, and recorded as open**: true barge-in — listening for the wake word *during* vesper's own speech, so saying "vesper" mid-sentence would interrupt it — because that means scoring the wake-word model on vesper's own voice coming back through the microphone, a path the tuned false-wake rate has never been run against; it needs the owner's own live measurement first, not a guess. Separately, and on the same day, the owner built the local model rung early (below, Phase 5).

**Status (2026-09-27):** the first two parts are built and demonstrated on a scratch folder: `pdf.index_and_rename` ("indexed" before Phase 5 means catalogued in the trace: title, pages, text layer, content hash; the corpus is Phase 5) fired by `downloads.new_pdf`, renamed unattended at AUTO, journalled and undone, explained by `vesper trace`. On the owner's machine the trigger is disabled and NOTIFY_ONLY until the owner enables it and promotes it on its record. The spoken part is built (`vesper voice`): wake word, local speech-to-text and SAPI speech, the owner's models pinned by hash, audio never stored or sent; a spoken IRREVERSIBLE or ALWAYS_CONFIRM request is declined by the gate itself, and **every spoken dispatch asks with the heard words read back**, because measurement showed a mis-heard request can route elsewhere without the transcription's confidence saying so. Measured on synthetic speech; the owner's own voice is theirs to try. The tray and hotkey are built (`vesper tray`): one warm process with a prompt window, the kill switch in its menu, voice on demand, and the Ctrl+Alt+Space hotkey through Windows' `RegisterHotKey` (never a keyboard hook), registered only by the tray and only once the owner enables it; the clipboard is read only when the key is pressed. Publishing is built for one platform, Bluesky (the owner's choice): `social.post_bluesky`, IRREVERSIBLE and ALWAYS_CONFIRM, the exact words and destination shown, the content through the egress gate at NORMAL, nothing autonomous and no second site. The confirmation surface is one declared table per entry point (terminal, window, spoken, nobody; unknown entry points fail closed). All ten deliverables are built; the exit's last steps are the owner's (promoting the Downloads trigger on its record, trying voice in their own voice). Detail in `documents/phase-4-state-of-the-build.md`.

### Phase 5 — Weeks 17–20 · Corpus and retrieval

| Deliverable | Detail |
|---|---|
| **Personal corpus indexer** | Sources, structure-aware chunking, incremental via file watcher |
| Cold index run | Overnight, 10–15 min for ~50k chunks |
| Hybrid retrieval | FTS5 BM25 + sqlite-vec dense, RRF fusion |
| Reranking | `bge-reranker-base` cross-encoder, top-20 → top-5 |
| Context assembly | Additive only; `local_only` enforcement |
| Retrieval-necessity classifier | Skip retrieval where it doesn't help |
| **Taught papers and your own writing** *(rev 4)* | What you asked vesper to teach, and what you drafted, become retrievable from the corpus |
| **Offline mode** | Auto-detect, registry filtering, clear messaging |
| ~~Local 1.5B tier (rev 2, gated)~~ — **built early** *(rev 5, 2026-10-03)* | The owner's decision: Qwen3.5-2B, not Qwen2.5-1.5B, answers after Gemini and Groq and is the only rung that may answer a HIGH/CRITICAL request (nothing it reads leaves the machine). `core/local_llm.py` runs llama.cpp's own `llama-server` as a separate, SHA-256-verified process on the real GPU (an NVIDIA MX450, found after Section 36's header was written against the original laptop): Q4_K_M first, IQ3_M when the GPU limit is reached, the CPU below that, refused outright under 1.5 GB of free RAM; a watchdog stops it on memory, temperature or an unreadable GPU and the next start steps down; a Windows job object caps its committed memory and kills it with vesper. Measured 40 tok/s on the GPU. A local reading never dispatches; a local screen plan never acts |
| **Calendar, read-only** *(rev 5)* | A local calendar read (Windows' own store, or an ICS file), NORMAL sensitivity, no write. The foundation for anything that reads as proactive ("you have a 2pm with X"); `calendar.create_event` (the plan's second wave, Section 33) stays a later, separately-gated write |
| **A small facts-and-preferences memory** *(rev 5)* | Additive-only, written only on an explicit "remember that…", surfaced the way the session layer surfaces "that file." Not the corpus (which indexes files you already have) and not an inference the model draws on its own — only what you said to remember, the same way `vesper forget` already reaches everything else |
| **Passive image Q&A** *(rev 5)* | Answer a question about a picture you hand it (a screenshot, a photo of a whiteboard) through the free tier's own vision support or a locally downloaded vision model. Categorically not the banned vision-GUI-agent (Category E): it never drives a click from a pixel, only answers about an image given to it |
| **OCR as a reading fallback for the screen route** *(rev 5)* | **Built (Phase 5, deliverable 13) with Windows' own OCR (`Windows.Media.Ocr`: offline, nothing downloaded, nothing to admit), off until the owner enables it; the screen planner may only reply from what it read.** The plan's candidate was Granite-Docling-258M (already downloaded and hashed, `documents/local-models-analysis.md`), used only when UI Automation's accessibility tree returns nothing useful for the app in front. Still never acts from a coordinate: tier 3 (named controls) stays the only way `ui.act` presses or types; this only helps vesper *read* a label it could not otherwise see. The same engine unblocks the planned `screenshots.new_file` trigger and untitled scanned PDFs (`documents/local-models-analysis.md` §3.5) |
| Local embeddings and reranking, if the corpus wants them *(rev 5, evidence first)* | EmbeddingGemma-300M or Qwen3-Embedding-0.6B measured against `bge-small` on a corpus golden slice before either replaces it (invariant 8); Qwen3-Reranker-0.6B for "top 20 → top 5," with its latency measured before it is trusted (seconds, not the always-run path's milliseconds). Candidates and numbers already catalogued, nothing admitted yet (`documents/local-models-analysis.md` §3.1–3.2, §4) |

**Exit:** "what did I decide about X in that project" returns the right answer from your own files.

**Progress (2026-10-03), branch `phase-5`** (running handover `documents/phase-5-state-of-the-build.md`): the corpus indexer is built (deliverable 1): its own store, encrypted like the trace store; chunks, BM25 and vectors deleted together; structure-aware chunking for Markdown, Word, PDF, Excel, PowerPoint, notebooks and code; CRITICAL values masked and secrets redacted before storing; mtime then hash; sources only the owner adds; `vesper corpus`, `corpus.reindex`, and `corpus.nightly_reindex` now active (still disabled). **Measured sizing**: bge-small embeds **10.7 chunks/s** on this CPU (3,682 chunks in 352.6 s), not 50-100/s, so 50,000 chunks is about 78 minutes, not 10-15; an unchanged run is 50 ms. The owner chose Documents (local-only) and this repository; 4,174 chunks indexed. **Hybrid retrieval** (BM25 + dense, RRF): recall@5 90.3% on the corpus slice; **the reranker** (Qwen3-Reranker-0.6B) adds 12.9 points at rank 1 but costs a median 186 s per question on this CPU, so it is measured and not admitted; **context assembly** is additive with `local_only` by column; **the necessity gate** is a measured rule (23/31 file questions, 3/51 general); **offline mode** is detected by Windows' own answer. **The exit is met**: "what did I decide about X" answered correctly from the project's own files, live; on the pinned slice 22 of 31 answered from the files with verified citations, 18 citing an answering excerpt, no general question answered from them. **Then (2026-10-04)**: what vesper fetched and drafted can join the corpus (`vesper corpus add --library`); a calendar is read, never written (`calendar.agenda`, an `.ics` the owner registers); facts are kept only on an explicit "remember that" (`memory.remember`); `image.ask` answers about a picture and never acts; and the screen route can read a window with no named control through Windows' own OCR, off until the owner enables it, reply-only. Local embedders are measured, not admitted: Qwen3-Embedding-0.6B lifts hybrid recall@1 from 48.4% to 64.5% on the slice but costs 349 ms a question on this CPU, so it is recommended only through a GPU route and the owner's yes; EmbeddingGemma-300M gains less once fused.


### Phase 6 — Weeks 21–23 · Measurement

| Deliverable | Detail |
|---|---|
| **Golden set** *(rev 2)* | Grow the Phase 1 set to 200–400 real requests, stratified, hand-verified, with a held-out slice |
| Eval harness | Automated scoring, versioned results in git |
| Replay harness | Offline policy comparison |
| Feedback capture | Explicit keystroke + implicit signals + undo-as-label |
| **Capability health checks** | Smoke tests, weekly job, DEGRADED status handling |
| First metrics report | Baseline for everything that follows |

**Exit:** you can answer "did that change help?" with a number, and **you know your tool coverage %**.

> **This is the decisive measurement of the project.** Estimated 25–40% for a technical user with the starter twelve. Above 40% → lean hard into Flywheel A and the capability factory; the model tier becomes a genuine fallback and that is the more interesting result. Below 15% → your mix is dominated by open-ended reasoning and the model tier stays central. Either answer redirects months of work.

**Progress (2026-10-04), branch `phase-6`** (running handover `documents/phase-6-state-of-the-build.md`): **the held-out slice is the owner's** (their decision): `vesper holdout label` draws about 100 of their real requests (live and imported, stratified, seeded) and shows them only at their own terminal; the file keeps trace ids and labels, never words; `vesper eval` scores it in aggregate only, enforced in code. No frontier model drafts references: entries are verdicts, written by hand. **The audit of the visible set**: `web.fetch_clean` had no entry, eighteen capabilities fewer than three, and **66 of the 224 entries were word for word a spec's own example or anti-example** (scoring by memory); `vesper eval` now reports the rest apart (v27: routing 85.4%, recall@1 87.0% against the headline's 88.4% / 90.8%). **Built since**: golden set v28 (252 entries; its first run found a wrong dispatch, fixed by structure and compared as two policies with `vesper replay` and the history); versioned results in git (`vesper eval --record`, a relative held-out gate); capability health (section 25); feedback analysis and the score's reliability; and **the fork: tool coverage 14.4% of 236 live requests (21.8% of those handled; typed 26.8%, spoken 7.8%), and 2.3% of the owner's chat history by today's rules: below 15%. The model tier stays central; Flywheel B matters more than A.** Nine days of mostly development and demonstration is a thin window, so it is re-measured weekly before Phases 7-10 are re-planned (the owner's decision). The exit is met in substance; the independent held-out number waits for the owner's labels.

### Phase 7 — Months 6–7 · Planner and gap detection

| Deliverable | Detail |
|---|---|
| Planner v1 | Frontier, full catalogue, constrained JSON |
| Plan validator | Schema, DAG, preconditions, side-effect aggregation, cost |
| Plan cache | Template-keyed |
| Native function-calling benchmark | Head-to-head against the custom planner on the golden set |
| **Capability gap detector** | HDBSCAN, frequency × cost ranking, tool/action/model triage. *(rev 4)* Starts from the wish list's rows (`vesper gaps`, typed and spoken alike) rather than from scratch |
| **Office automation tier 2** *(rev 4)* | COM (xlwings / pywin32) for what file editing cannot do — a running workbook, charts, pivots. Each operation needs a written reason and gap-detector evidence |
| Per-capability success predictor | GBT + calibration + ε-greedy exploration, IPS-weighted with the propensities logged since Phase 3 |
| **Composite miner** | Frequent-chain detection, promotion proposals |
| **Autonomy dial** | Learned per-capability thresholds; IRREVERSIBLE exempt |
| **Version rollback** | Manifests, `vesper rollback`, last three versions retained |
| **Docker sandbox backend** *(rev 2)* | No network, mounted I/O, 2GB/2core/120s caps. Prerequisite for Phase 8 — no generated code executes before it exists |

**Exit:** the gap detector proposes your next five capabilities and they're ones you actually want.

### Phase 8 — Month 8 · Capability factory (Flywheel A closes)

| Deliverable | Detail |
|---|---|
| Generator | Frontier writes tool code + tests + spec from gap cluster evidence. *(rev 4)* The first inputs are the top clusters of the wish list |
| Sandbox validation | Run against the logged failing cases |
| Test generator | Auto-generate edge cases; mutation score gate |
| Promotion flow | Quarantine → tests pass → your review → register → manifest |
| Proactive suggestions | "You've done this three times — want a capability?" |

**Exit:** a capability the system generated, tested and registered itself is in daily use.

### Phase 9 — Months 9–10 · Model training (Flywheel B closes)

| Deliverable | Detail |
|---|---|
| Job harness | Seeds, checkpoint-to-Drive, resume, manifests |
| Export pipeline | merge → GGUF → quantize → **parity check** → version |
| Parameter extractor LoRA | Qwen2.5-1.5B on Kaggle, grammar-constrained. ~60 min. *(rev 5)* FunctionGemma-270M (already downloaded, Gemma terms) is the closer-fitting candidate found since: a fifth of the size, trained only for function calling, but its card says it needs fine-tuning on vesper's own capabilities and traces first — not a dialogue model as downloaded (`documents/local-models-analysis.md` §3.7) |
| Distillation pipeline | Filter escalations by verifier score, dedupe, cluster, format |
| First domain specialist | Largest cluster with ≥500 verified examples |
| Answer quality model | Cross-encoder on shadow-run pairs (collected since Phase 3) + your rankings |
| Conformal escalation thresholds | Distribution-free coverage guarantees |

**Exit:** escalation rate on your largest cluster measurably drops after deploying a specialist.

### Phase 10 — Months 11–12 · Research and release

| Deliverable | Detail |
|---|---|
| Off-policy evaluation | IPS / doubly-robust estimators over logged traces and propensities |
| Longitudinal analysis | Both flywheels, six months of data, fixed-distribution escalation curve |
| Deterministic-vs-learned study | The novel question (Section 40) |
| Speculative execution | Parallel tool+model on uncertain matches, first verified wins |
| Phone access | FastAPI + Tailscale, read-only + job queueing |
| Paper draft | Workshop target |
| Open-source release | Docs, install, capability authoring guide |

### Milestone summary

| Week | Milestone |
|---|---|
| 0 | Open questions answered; binaries verified *(rev 2)* |
| 2 | Everything logged; historical requests imported and clustered into a ranked task list |
| 5 | First tool works end to end, verified, zero models; **golden-set score exists** *(rev 2)* |
| 8 | Actions work safely and are undoable; **vesper is in daily use** *(rev 2)* |
| 12 | System routes correctly across all three classes; **shadow and propensity data accumulating** *(rev 2)* |
| 16 | Runs on its own via triggers; long jobs are async |
| 20 | Retrieves from your own files |
| 23 | **Tool coverage % measured — strategic fork point** |
| Mo 7 | Multi-step planning; gap detector proposing work; Docker sandbox ready |
| Mo 8 | Flywheel A closed — system writes its own capabilities |
| Mo 10 | Flywheel B closed — system trains its own specialists |
| Mo 12 | Paper draft and public release |

## 37. Repository structure

**Implementation note (2026-09-15):** the Python folders below live under `src/vesper/` (src layout), so imports are `vesper.core`, `vesper.memory`, and so on — generic top-level names like `core` or `cli` would collide with other packages. `tests/`, `data/` and `manifests/` stay at the repository root. Folders are created only when their phase begins.

```
vesper/
├── core/
│   ├── orchestrator.py       # request lifecycle, stages 1–17
│   ├── resolver.py           # triggers → embedding → thresholds
│   ├── workspace.py          # typed artifacts, checkpoints
│   ├── session.py            # cross-task state, reference resolution
│   ├── executor.py           # dispatch by class, sync/async
│   ├── planner.py            # DAG generation
│   ├── validator.py          # plan validation
│   ├── cascade.py            # model tier fallback + repair
│   └── governor.py           # cost budget enforcement
│
├── capabilities/
│   ├── specs/
│   │   ├── tools/            # YAML CapabilitySpec
│   │   ├── actions/
│   │   └── composites/
│   ├── tools/
│   │   ├── documents.py      # doc.convert, docx.*, pdf.*
│   │   ├── media.py
│   │   ├── web.py
│   │   ├── data.py
│   │   └── text.py
│   ├── actions/              # Windows-native
│   │   ├── filesystem.py
│   │   ├── apps.py
│   │   ├── office.py         # openpyxl + COM
│   │   └── system.py         # clipboard, notify, schedule
│   ├── generated/            # factory output, quarantined
│   ├── .versions/            # previous versions for rollback
│   ├── registry.py
│   └── health.py             # smoke tests, DEGRADED handling
│
├── triggers/
│   ├── specs/                # YAML TriggerSpec
│   ├── bus.py                # dispatch, loop guard, rate limits
│   ├── watchers.py           # watchdog
│   ├── scheduler.py          # schtasks / APScheduler
│   └── hotkeys.py
│
├── triage/
│   ├── embed.py              # bge-small ONNX
│   └── heads/                # one module per classifier
│
├── safety/
│   ├── side_effects.py
│   ├── confirm.py            # gate, dry-run, autonomy dial
│   ├── undo.py               # journal + reversal
│   ├── sensitivity.py        # PII egress gate
│   ├── secrets.py            # keyring wrapper, redaction
│   ├── retention.py          # lifecycle, purge, encryption
│   └── sandbox/              # Docker runner
│
├── verify/
│   ├── dispatch.py
│   └── checks/               # file, schema, code, citation, quality
│
├── memory/
│   ├── traces.py             # SQLite + sqlite-vec
│   ├── cache.py              # exact + semantic + staleness
│   ├── corpus/               # personal index
│   │   ├── indexer.py
│   │   ├── chunkers.py
│   │   └── retrieve.py       # hybrid + rerank
│   ├── preferences.py
│   └── projects.py
│
├── jobs/
│   ├── queue.py
│   └── workers.py
│
├── factory/
│   ├── gap_detector.py
│   ├── generator.py
│   ├── test_gen.py
│   └── promote.py
│
├── training/                 # Kaggle/Colab notebooks + scripts
│   ├── jobs/
│   ├── harness.py
│   └── export.py             # merge → GGUF → quantize → parity
│
├── eval/
│   ├── golden/
│   ├── replay.py
│   └── report.py
│
├── cli/
│   ├── main.py               # vesper
│   ├── trace.py              # vesper trace --explain
│   └── admin.py              # health, cost, purge, rollback, triggers
│
├── api/
│   └── server.py             # FastAPI 127.0.0.1
│
├── data/                     # gitignored, local disk only; snapshots copied to Drive
├── manifests/                # version records
└── tests/
```

## 38. Data schemas

Beyond the trace, undo and job tables already given:

```sql
CREATE TABLE capability_versions (
  capability_id TEXT, version TEXT, promoted_at REAL, reason TEXT,
  eval_delta TEXT, approved_by TEXT, artifact_path TEXT, active INTEGER,
  PRIMARY KEY (capability_id, version)
);

CREATE TABLE corpus_chunks (
  id TEXT PRIMARY KEY, source_path TEXT, source_hash TEXT,
  chunk_index INTEGER, text TEXT, chunk_type TEXT,
  indexed_at REAL, sensitivity TEXT, local_only INTEGER
);
CREATE VIRTUAL TABLE corpus_vec USING vec0(chunk_id TEXT, embedding FLOAT[384]);
CREATE VIRTUAL TABLE corpus_fts USING fts5(chunk_id, text);

CREATE TABLE budget_ledger (
  ts REAL, trace_id TEXT, capability TEXT, tier TEXT,
  tokens_in INTEGER, tokens_out INTEGER, cost_usd REAL, cached INTEGER
);

CREATE TABLE gap_clusters (
  id TEXT PRIMARY KEY, label TEXT, trace_count INTEGER,
  total_cost_usd REAL, recommended_class TEXT,   -- TOOL | ACTION | MODEL
  status TEXT,                                    -- OPEN | IN_PROGRESS | CLOSED
  closed_by TEXT, closed_at REAL
);

CREATE TABLE trigger_runs (
  id TEXT PRIMARY KEY, trigger_id TEXT, ts REAL, event_json TEXT,
  trace_id TEXT, outcome TEXT, depth INTEGER
);
```

## 39. Risks

| Risk | Mitigation |
|---|---|
| **Building the router first, on synthetic labels, with no traces** | Most likely failure. Feels productive, unfalsifiable. Follow the phase order strictly |
| **Building 50 capabilities up front** | Same trap. Twelve, then let the gap detector decide |
| **Ambient trigger loop** | Loop guard, rate limits, ignore self-writes, global kill switch, NOTIFY_ONLY default |
| **Generated code causes damage** | Sandbox + tests + human approval. Never auto-promote. Factory never touches core |
| **ACTION destroys files** | Undo journal before every mutation; `send2trash` over `os.remove`; IRREVERSIBLE always confirms |
| **GUI automation rabbit hole** | Tier ladder enforced; tier 4 banned |
| **Silent capability rot** | Weekly smoke tests, DEGRADED status, resolver exclusion |
| **Secrets leak into traces** | Redaction filter on every write; never in specs or git |
| **Plaintext trace store as a privacy hole** | Retention classes, encryption for CRITICAL/HIGH, purge commands |
| **Policy-induced bias in routing data** | ε-greedy exploration + IPS weighting, using propensities logged at decision time from Phase 3. Naive self-training reinforces blind spots invisibly |
| **Time-dependent data collected too late** (rev 2) | Shadow runs and propensities start the day the cascade exists (Phase 3). Neither can be backfilled; a counterfactual collected late does not exist |
| **Uncalibrated confidence** | Calibrate every probabilistic output. Raw scores are not probabilities |
| **Quantization silently degrades a model** | Parity check in the export pipeline, always |
| **Free-tier preemption loses runs** | Checkpoint-to-Drive + resume from day one; Kaggle over Colab for batch |
| **fp16 NaN on T4** | NF4 base + fp32 LoRA params |
| **Spec sprawl** | Specs are code: versioned, reviewed, tested, deprecated deliberately |
| **You stop using it** | The real killer. If p95 latency beats calling the API directly, you abandon it. Guard latency budgets ruthlessly. **Rev 2 stop rule:** daily invocations are tracked from Phase 2; if usage falls for two consecutive weeks, stop feature work and fix latency and reliability until it recovers |

**The five components you'll be most tempted to skip and most damaged by skipping:** trace store, eval harness, deterministic verifier, undo journal, trace explorer.

## 40. Research directions

### The asymmetry you have

> **A single-user distribution, and permission to overfit to it completely.**

Commercial routers must generalise across millions of users and optimise an average. Averages are exactly where specialisation loses. You optimise one distribution: your domains, your files, your recurring tasks, your quality bar. Overfitting is a failure mode when you need generalisation. **You don't need generalisation.** Almost nobody explores this, because almost nobody has both the data and the reason to.

Three exploitable consequences: you can afford shadow execution (a few dollars a month for honest counterfactual labels); you can personalise the reward model (yours trains on your edits and rejections, not aggregate preference); and you can do real longitudinal evaluation (same user, stable distribution, months of data — commercial systems can't isolate this).

### Practical engineering (useful, not novel)

Provider abstraction · capability contract · two-stage caching · deterministic verification with escalation · privacy-gated egress · undo journal · ambient triggers · cost governance · personal eval harness

### Candidate contributions

| Direction | Claim | Why unexplored |
|---|---|---|
| **Deterministic-vs-learned capability allocation** ★ | Given a recurring task cluster, cluster properties (output variance, schema regularity, context-dependence) predict whether writing code or training a model gives better long-run value per unit effort | **Nobody has a code-generation flywheel sitting next to a distillation flywheel with a shared trace store.** This is the most novel item here |
| **Dual-flywheel longitudinal measurement** | Escalation rate declines monotonically on a fixed distribution under closed-loop self-extension; tool coverage rises | Requires long-horizon single-user data |
| **N-of-1 reward modelling** | A personal reward model beats an aggregate one for deferral on that user's distribution | Nobody has both the personal data and the motivation |
| **Routing as active learning** | Deliberately escalating for training value beats pure cost-minimisation on long-run total cost | Reframes the objective; commercial routers have no reason to |
| **Unbiased self-improving routing** | IPS/exploration correction measurably beats naive self-training | Widely ignored; naive versions fail silently |
| **Value-of-information escalation** | Predicting *quality gain from escalating* beats predicting *quality of the current answer* | Subtle, and likely the correct formulation |

Every one of these requires the trace store, the eval harness and the replay harness to be testable. **Build the unglamorous infrastructure first, or none of the interesting work is possible.**

**Realistic targets:** workshop papers at NeurIPS/ICML/ICLR (efficient ML, personalisation, agents), or arXiv preprint plus a strong open-source release. A single-author main-conference systems paper from a fresh graduate is hard; a workshop paper backed by six months of real longitudinal data is achievable and rare.

## 41. Open questions

1. **Your real task mix.** Answered in Phase 0 by clustering imported history. Determines tool coverage, whether the local 1.5B has work to do, and which capabilities follow the starter twelve.
2. **Windows-only, or Linux/WSL portability required?** Determines how much of the ACTION layer is throwaway if you change machines.
3. **Primary interface** — CLI, tray + hotkey, editor plugin, or all three? Barely changes the intelligence layer, but determines which implicit feedback signals you can collect, and implicit feedback is your cheapest training data by an order of magnitude.
4. **Dominant motivation** — portfolio, privacy, daily utility, or research output? Research-first means trace store, shadow execution and eval harness come earliest and caching work thins out.
5. **Monthly budget ceiling** for hosted and frontier inference. Sets the governor defaults and how aggressively Flywheel B needs to run.

**Decided (2026-09-15).** All five recommended defaults accepted. Plain-language explanations are in `documents/vesper-build-plan.md`, Part B.

| # | Decision |
|---|---|
| 1 | Not a choice — export your ChatGPT and Claude history and let the Phase 0 bootstrap answer it |
| 2 | **Windows-first, portable core.** Windows-only code lives only under `capabilities/actions/`; everything else avoids `pywin32` and uses `pathlib` |
| 3 | **CLI first, hotkey overlay in Phase 4.** Log implicit signals the CLI can see from day one: re-asks, follow-up corrections, undo, output opened |
| 4 | **Daily utility first, research second.** Portfolio and research both depend on months of real usage data |
| 5 | **$20/month hard cap, $0.15 per request, warn at 70%.** Revisit after the first full month of `vesper cost` data |
| + | **AI providers:** Google AI Studio (Gemini API) primary, Groq fallback, both free tier to start. Free-tier terms that allow training or human review make them NORMAL-sensitivity only — see `documents/week0-spike-results.md` |
