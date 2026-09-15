---
name: orchestration
description: How work flows between vesper capabilities — the typed workspace and artifact contract, step checkpointing, cross-task session state and the reference-resolution ladder (never guess a path), parameter extraction, the plan JSON format, plan validation rules, DAG execution with repair-and-replan, and promoting frequent chains to COMPOSITE capabilities. Load before touching core/workspace.py, session.py, executor.py, planner.py or validator.py, before writing a COMPOSITE spec, and when handling references like "that file", "it", or "do it again".
---

# Orchestration — workspace, session, planning

Everything here is about **passing typed values between capabilities safely**, and about turning a request into a validated DAG.

---

## 1. Workspace — task-scoped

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

**Rule: artifacts are typed and schema'd. Passing bare strings between steps is how multi-step systems silently corrupt data.**

- Steps declare what they consume (`$artifact_name`) and what they produce.
- The executor **resolves references, type-checks, and checkpoints after each step**, so a failure resumes rather than restarts.
- `sensitivity` propagates: an artifact derived from a CRITICAL source is CRITICAL. The egress gate reads this (see `privacy-egress`).
- Large artifacts hold a path, not bytes. A 200MB dataframe in the workspace will not survive checkpointing gracefully.

---

## 2. Session — cross-task

Without this, "do that again with the other file" fails and you retype paths constantly.

```python
@dataclass
class SessionState:
    session_id: str
    recent_artifacts: deque[Artifact]      # last 20, newest first
    recent_capabilities: deque[str]        # last 10
    entity_bindings: dict[str, Any]        # "the report" -> C:/.../q3.pdf
    active_project: str | None
    last_plan: Plan | None
    turn_count: int
    started_at: datetime
```

### Reference resolution ladder

| Level | Handles | Method |
|---|---|---|
| 1 | "it", "that", "this file", "the same" | Rules over `recent_artifacts` |
| 2 | "again", "do it for X too" | Replay `last_plan` with substituted params |
| 3 | "the report", "my slides" | Fuzzy match over `entity_bindings` + corpus index |
| 4 | Ambiguous, or nothing matches | **Ask one clarifying question** |

> ### NEVER GUESS A PATH.
> A wrong path plus a write operation equals a destroyed file. If level 4 is reached and the operation has side effects at `FILESYSTEM_WRITE` or above, asking is mandatory, not preferred.

Resolution is rules-first with a model fallback, budgeted at 5ms (invariant 5). Resolved references are recorded in the trace so `vesper trace --explain` can show `"the contract" -> C:/docs/acme_msa.pdf (recent_artifacts[1])`.

---

## 3. Memory stores — four, each with a stated query

| Store | Contents | Query it answers |
|---|---|---|
| Conversation buffer | Last N turns + rolling summary | "What were we just doing?" |
| Preference store | Structured KV of stated preferences | "How does he like output formatted?" |
| Project state | Per-project facts, decisions, paths, conventions | "What are the constraints on this project?" |
| Trace index | Embedded history | "Have I asked something like this before?" |

**If you cannot state the query a store serves, it is not a component.** Episodic/semantic/procedural taxonomies, memory consolidation, learned forgetting and knowledge graphs are all on the banned list for exactly this reason.

**Forgetting is TTL plus explicit delete.** That is the real requirement (privacy) and it needs no model.

---

## 4. Parameter extraction

Natural language in, typed function call out. One of the best small-model fits in the system.

- **Input:** request text + session artifacts + target JSON Schema
- **Output:** valid JSON instance
- **Model:** LoRA on Qwen2.5-1.5B with **GBNF grammar-constrained decoding**, so malformed JSON is structurally impossible
- **Fallback:** hosted small model after two invalid attempts
- **Training data:** free — every successful execution yields a `(text, schema, params)` triple. Bootstrap from frontier extractions

**Rules that run before the model:**

- File paths mentioned literally -> extract by regex, **verify existence**
- Artifact references (`$name`, "that file") -> resolve from session, **never generate**
- Defaults present in schema -> do not ask the model
- Required parameter missing with no default -> **ask one clarifying question**

A path the model invented is the single most dangerous output in the system. Paths come from the request, the session, or the user — never from generation.

---

## 5. Plan format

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

### Validation before execution — rules, not a model

Every one of these, every time:

- [ ] Every capability exists at the declared version and is `ACTIVE`
- [ ] All required params present and type-correct
- [ ] Every `$artifact` reference resolves to something a prior step produces
- [ ] DAG is acyclic
- [ ] Preconditions satisfiable
- [ ] **Aggregate side-effect level computed** — the max across steps, which drives the confirmation gate
- [ ] Estimated cost within budget

A plan that fails validation is never partially executed. Reject, repair, re-plan.

### Execution

Topological sort, **parallel independent branches**, checkpoint the workspace after each step.

**On failure: repair the failed node, then replan from that node. Never restart from zero.** Re-running `s1` and `s2` because `s3` failed wastes money and, if `s1` had side effects, does damage.

---

## 6. Staged planner implementation

| Stage | Approach |
|---|---|
| 1 | Frontier only. Full capability catalogue in the prompt, constrained JSON output |
| 2 | **Plan cache keyed by request template.** Most multi-step tasks repeat verbatim |
| 3 | Benchmark **native function calling** (hand the catalogue to the frontier model as tools, let it orchestrate) head-to-head against the custom planner. Less code, less control, better on novel compositions. **Pick on measured results, not preference** |
| 4 | Distil the planner to a hosted small model on cached frontier plans |
| 5 | **Promote frequent plans to COMPOSITE capabilities** — planning eliminated for those |

Stage 3 is a real fork and it is easy to skip out of attachment to the custom planner. Run the benchmark on the golden set; let the number decide.

---

## 7. COMPOSITE capabilities

A named, versioned chain registered as **one match target**. Same spec contract as any capability, with `steps` instead of `handler`:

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

**Promotion criteria:** the composite miner proposes registration for chains occurring **>= 5 times** in plan traces. Promotion eliminates planning cost for that task class permanently.

Composites are where the two flywheels converge: discovered in traces, promoted to code, then verified like any other capability.

---

## 8. Guardrails

- Typed artifacts only; never pass bare strings between steps
- Checkpoint after every step; resume, never restart
- Sensitivity propagates through derived artifacts
- **Never guess a path** — ask at ladder level 4 when side effects are involved
- Paths come from the request, session, or user; never from generation
- Plan validation is rules-only and runs before any execution
- Aggregate side-effect level drives the gate — compute it, do not assume the max step
- Repair and replan from the failed node
- No memory store without a stated query
- Composites need >= 5 observed occurrences, not a hunch
