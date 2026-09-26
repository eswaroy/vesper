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

### Phase 3 additions

- **Parameter extractor v1** (`core/extractor.py`): stage 8, after the rules, for `extract: model` properties only. Never a path (validator-enforced), never an ambiguity, never on a dry run, never above NORMAL. Every value grounded in the person's words, and not a file name, not most of the request, not its opening instruction. Measured on `eval/golden/extraction.yaml`; repeat the live run (`vesper eval --live-extraction`) several times, since one clean run hid the whole-request failure.

- **Steps may be TOOLs, MODELs or ACTIONs** (`composite.STEP_CLASSES`); a COMPOSITE is never a step. The runner hands MODEL steps a `ModelRuntime` through `Executor.models`.
- **An ACTION step, mid-chain** (Phase 3, `project.scaffold_docs`): its changes exist only once the steps before it have run, so the runner plans it read-only (`executor.plan_action`), calls `confirm_step(spec, params, action_plan)` with the **exact changes**, and applies exactly that plan through the undo journal **under the request's own trace id** (so `vesper undo` of the request takes the files back). No journal, trace id or `confirm_step`: REFUSED, nothing changed. A plan that cannot be made: FAILED before asking. A no: `CompositeStatus.DECLINED`, the request ends `declined`, and running the task id again resumes at that step. In `run_request`, `confirm_step` is the same gate (`decide` + `settle`, so `--yes` covers a CONFIRM step and never an ALWAYS_CONFIRM one), and every answer is recorded in `side_effect_detail.step_gates`. The upfront gate is told the ACTION steps (`decide(..., step_actions=)`) and says their changes are shown and asked about before they run, instead of "nothing of yours changes".
- **A COMPOSITE is dispatched by the request path** (`run_request`): parameters by rule, then `composite_egress` (each step's egress with inputs filled in, checked against that step's ceiling before anything runs), the gate, the runner. The request row is `route = composite`, `tier` = the highest a step ran at; one child row per step, a model step's provider calls beneath it.
- First one: `deck.compose` (write → build). It was the owner's choice, not a mined chain; the ≥ 5 occurrences rule applies to composites the miner proposes (Phase 7).

### As built (Phase 1 step 6): `core/workspace.py` and `core/composite.py`

- **Artifact types** come from the producing capability's output schema: `file`→FILE, `string`→TEXT, `integer`/`number`→NUMBER, `boolean`→BOOLEAN, `array`/`object`→JSON. A composite input declared `format: file-path` with `must_exist` is a FILE, so it is hashed and a changed input is detected on resume. A `string` parameter accepts a FILE artifact (it receives the path); nothing else converts implicitly.
- **Names are bound once.** Rebinding is refused. A reference is a whole value (`"$name"`); `"costs $5"` or a path containing `$` is left alone.
- **What a step binds:** if the capability has exactly one output field, `produces: [name]` binds it under that name. Otherwise every name in `produces` must *be* an output field name, or `name=field` binds that field under another name (Phase 3: `notes.compose` has two steps whose file is called `artifact`, so the fetched paper is `paper_text=artifact`). A produced name may not shadow a composite input or be produced twice.
- **`plan_composite(spec, registry, sensitivity=)` validates everything before anything runs** and reports every problem together: capabilities exist and are ACTIVE, Phase 1 steps are TOOLs, each step may see the request's sensitivity, every `$ref` resolves to an input or an earlier output of the right type, no step refers to its own output, no cycle, required step parameters present, every composite output produced, and **declared `side_effects` at least the steps' maximum**. A composite may not understate what it does. On any problem, nothing runs and no task directory is created.
- **`CompositeRunner(executor, registry).run(spec, params, task_id=, sensitivity=)`** runs steps in dependency order (not declared order), writes an atomic checkpoint to `data/tasks/<task id>/checkpoint.json` after every step, and verifies the **composite's own `verifier` list** on the final result. Step runs live under the task directory.
- **Resume, never restart:** running the same `task_id` again skips completed steps whose outputs still hash the same. A step whose output file changed or vanished reruns, and so does everything downstream of it. **Resuming is refused** if the call's inputs differ from the task's, or if an input file changed since the task started; both would mix two tasks' results.
- **Sensitivity rises through the chain**: a produced artifact takes the maximum of the request sensitivity and every artifact the step consumed.
- **`deliver(source, destination_dir, name=)`** copies a file to a folder the person chose and **never overwrites**. A taken name becomes `name (1).ext`, and the copy uses exclusive creation, so a file appearing at the same moment is not clobbered. The returned `Delivery` record is what Phase 2's undo journal will reverse.
- **Checkpoints hold real, unredacted values**, since a resumed task needs them. They sit under gitignored `data/tasks/` next to the output files holding the same content. TEXT and JSON values over 256 KB spill to their own files.
- **Traces:** `CompositeRun.as_trace_fields()` fills the parent row with `plan_json` (steps, statuses, reuse, aggregate side effects), and `step_records(parent)` adds one row per step *executed in this run*, with its attempts beneath. Reused steps are not traced again.
- Measured: plan validation p50 0.014 ms, a checkpoint p50 0.85 ms; the runner adds **11 ms** to a two-step composite beyond the steps' own execution. Steps run one at a time. Parallel branches wait for a composite that needs them.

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

### As built (Phase 4, deliverable 2): `core/session.py`

- **No second store.** `load_session(store, session_id, registry)` rebuilds `SessionState` from the trace store: the session's last ten live, top-level requests that dispatched a capability and ended `executed` or `dry_run` (`TraceStore.session_requests`, served by `idx_traces_session`). Artifacts per request come from its spec: inputs from `params_json` (path formats), outputs from the result in `output_text` (`type: file` or a path format; executed requests only), copies from `workspace.deliver` child rows (`delivered_copies`). A copy stands in for the output it copies. `recent_artifacts` is newest first, one per path, at most 20. `forget` of a request removes it from the session; the prompt and one-shot commands share the trace session.
- **Model fallback: not built.** Rules resolve every case measured; the plan's "model fallback" would put a generative model on stage 5 (invariant 5).
- **Level 1** (`_POINTER`: it, this, that, the same, the result, ...): the newest request with anything that fits; its copies, then outputs, then inputs; exactly one → bound; two → question.
- **Level 3** (`_NOUN_PHRASE`: "the/my/that ..." read up to the first word that describes nothing): a file matches when one phrase describes it fully, each word its type (`TYPE_WORDS`, a folder word = a directory) or a word of its name. One match → bound; more → question. The corpus half of level 3 is Phase 5.
- **Level 2** (`_REPEAT`, the whole request, anchored: "do it again", "again", "do the same for X", "do it for X too", "do it" after a dry run): the last request's capability and parameters, X substituted into its single existing-path slot; `ResolutionPath.SESSION`, the resolver is not asked. Questions: nothing to repeat, the capability is not ACTIVE, a stored value was masked (`[REDACTED`, `[PII:`), an input has gone, X is not on disk, or the capability takes more than one file.
- **Level 4 everywhere**: only existing-path parameters whose problem is "the request names no ..." or UNSPECIFIED; a path the person named that is not on disk is never replaced; a path that no longer exists is never offered.
- **The gate**: `decide(..., references=)`; for an ACTION (or `--out`), a value from the session sets `always` and a reason naming it. A TOOL prints "from your session: ..." with its result.
- **Trace**: `decision_detail.references` = `[{parameter, level, rung, from_trace, kind}]` (the value is in `params_json`); stage `5_references`. `vesper replay` skips `session` rows (decided from the session, not the resolver).
- **Measured**: cue check ~17 µs on every request; `load_session` p50 0.80 / p95 1.41 ms among 3,000 rows (battery). Known limit: specs do not declare accepted file types, so "it" can bind a file the capability then refuses with its reason; an `accepts:` property field is the fix if live traces show it.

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
