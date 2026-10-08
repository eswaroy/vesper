---
name: trace-instrumentation
description: The vesper trace store — schema, async write path, per-stage field population, secret redaction, bootstrap imports, shadow execution, and the vesper trace --explain explorer. Load before adding any new code path, stage, capability class, or entry point (invariant 1 says it must be logged before it ships), before changing memory/traces.py or the traces schema, before writing anything that reads trace history for training or gap detection, and when building or extending observability and the trace explorer.
---

# Trace store and instrumentation

The trace store is **the substrate everything learned sits on. Build it first, before anything else.**

Every model in the catalogue, both flywheels, the gap detector, the eval harness and the replay harness read from this table. A missing column is a capability you cannot build for months, because you cannot retroactively collect the data.

Invariant 1: **if a code path is not traced, it does not ship.**

---

## 1. Schema

```sql
CREATE TABLE traces (
  id                TEXT PRIMARY KEY,
  parent_id         TEXT,                  -- for steps within a plan
  session_id        TEXT,
  ts                REAL,
  entry_point       TEXT,                  -- cli | shell | voice | hotkey | ui | ui_voice | trigger:<id> | api | schedule | import:<source>
  raw_text          TEXT,
  text_hash         TEXT,
  is_bootstrap      INTEGER DEFAULT 0,     -- imported history, excluded from cost metrics
  is_shadow         INTEGER DEFAULT 0,     -- shadow run: excluded from success/latency metrics, counted in cost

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
  propensity         REAL,   -- P(chosen action) under the policy; 1.0 if deterministic
  resolution_path    TEXT,   -- cache | trigger | embedding | rerank | model | planner | clarify | unavailable | none

  -- execution
  plan_json         TEXT,
  executed          TEXT,                  -- capability id or model id
  tier              TEXT,   -- tool | action | local | hosted | specialist | frontier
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

**Properties: append-only. Async writes. Embedding computed on the background thread.**

---

## 2. The write path — never in the latency path

```
handler returns
    -> trace record assembled in memory (cheap, no I/O)
    -> pushed to a queue.Queue
    -> background writer thread:
         redact -> INSERT -> embed(raw_text) -> INSERT into trace_vec
```

Rules:

- **The request never waits on a trace write.** Stage 17 has a 0ms budget.
- **Never compute the embedding on the request thread.** bge-small is ~15ms; that is three times the entire cache-lookup budget.
- Append-only. No `UPDATE` for corrections — write a new row with `parent_id`. Exceptions: `undone`, `explicit_feedback` and `implicit_signals`, which arrive after the fact by design.
- The writer must survive a crash mid-queue. Flush on shutdown; accept losing the tail rather than blocking.
- A failing trace write **must never fail the user's request**. Log the failure and continue.

---

## 3. What each stage must populate

| Stage | Fields |
|---|---|
| 1 Intake | `id`, `session_id`, `ts`, `entry_point`, `raw_text`, `text_hash` |
| 2 Cache | cache hit/miss and best score into `latency_by_stage` / `resolution_path` |
| 3 Triage | `task_type`, `domain`, `complexity`, `side_effect_level` |
| 4 Sensitivity | `sensitivity`, `retention_class` |
| 6-7 Resolution | `matched_capability`, `match_score`, `match_runner_up`, `match_gap`, `resolution_path`, `propensity` |
| 8 Extraction | `params_json` |
| 9 Planning | `plan_json`, planner cost into `cost_usd` |
| 13 Execution | `executed`, `tier`, `tokens_in/out`, `cost_usd`, `latency_ms_total`, `latency_by_stage` |
| 14 Verify | `verifier_score`, `verifier_detail` |
| 15 Repair/escalate | `escalated`, `escalation_reason`, `repaired` |
| 16 Response | `output_hash`, `output_preview` |
| post-hoc | `undone`, `explicit_feedback`, `implicit_signals` |

**`match_runner_up` and `match_gap` are not optional.** They are the only way to evaluate resolution quality offline, and they cost nothing to record. The same applies to `latency_by_stage` — without per-stage numbers you cannot find which stage blew the budget.

Plan steps are separate rows with `parent_id` set to the parent trace. One row per step, so per-capability statistics work.

---

## 4. Redaction — runs on every write

Before any row is inserted:

1. Match against **known secret values** pulled from the vault (exact string match on every value).
2. Match common patterns: API key formats, bearer tokens, private key headers, connection strings.
3. Replace with `[REDACTED:<name>]`.

This runs in the writer thread, on `raw_text`, `params_json`, `output_preview`, `error`, and `verifier_detail`. `error` is the one people forget — stack traces carry arguments.

See `privacy-egress` for the vault, sensitivity classes, and retention.

---

## 5. `is_bootstrap` — imported history

Cold-start bootstrap imports ChatGPT/Claude conversation exports as synthetic traces with `is_bootstrap = 1`.

**Bootstrap traces are excluded from every cost, latency and escalation metric.** They have no execution data. They are label sources and gap evidence only. Every aggregate query must carry `WHERE is_bootstrap = 0` unless it is explicitly a label-mining query.

Their purpose: seed triage training labels, run the gap detector on day one to find real recurring tasks, size the golden set, and estimate tool coverage before writing a single capability. This converts a month of cold start into an afternoon of parsing.

---

## 6. Shadow execution

On a **sampled 5%** of requests, also run the next tier up and log both outcomes.

At personal scale this costs a few dollars a month and yields honest counterfactual labels — the exact data commercial routers cannot cheaply obtain. It feeds the reward model, off-policy evaluation, and the `would_escalation_help` head.

- **Starts in Phase 3, the day the cascade exists** — not in Phase 9 when the reward model first needs it. Counterfactuals cannot be collected retroactively.
- Shadow runs are logged as separate rows with `parent_id` set and `is_shadow = 1`. Exclude them from task-success and latency aggregates (`WHERE is_shadow = 0`); include them in cost.
- **Propensity** is written on every routed decision from the same day: the probability the policy assigned to the action it took (1.0 for deterministic decisions). IPS and off-policy evaluation are impossible without it.
- **Shadow runs never execute side effects.** Sample only where `side_effects <= NETWORK`, or run the shadow at `FILESYSTEM_READ` level.
- Shadow cost counts against the budget. The governor must know about it.

---

## 7. Free training signals — capture all of them

| Signal | Trains |
|---|---|
| Successful execution | Parameter extractor, capability matcher |
| Escalation | Success predictor, distillation set |
| **Undo** | Success predictor (strong negative), confirmation classifier, autonomy dial |
| Follow-up correction | Ambiguity detector |
| Copy / re-ask / edit | Quality model, style model |
| Shadow-run pairs | Reward model, off-policy evaluation |
| Cache re-ask after N days | Staleness predictor |

**Undo is the most underrated.** An unambiguous, unsolicited negative label, free, from a subsystem you are building anyway. Make sure `undone` is actually written back to the originating trace — it is easy to journal the undo and forget to update the trace.

---

## 8. Trace explorer — `vesper trace <id> --explain`

Not a dashboard. A CLI that replays one decision. **Build this at Phase 4, not month nine.** Debugging a multi-stage system blind is miserable.

```
REQUEST  "convert the contract to word and pull out the dates"
ENTRY    cli - session 4a1f - 2026-03-14 09:22:11

TRIAGE                                                        18ms
  task_type      DOCUMENT_PROCESSING   0.91
  domain         LEGAL                 0.74
  complexity     0.62
  sensitivity    HIGH  -> egress ceiling: hosted_small
  side_effects   FILESYSTEM_WRITE
  cache          MISS (best 0.71, below 0.95)

SESSION                                                        4ms
  "the contract" -> C:/docs/acme_msa.pdf  (recent_artifacts[1])

RESOLUTION                                                     9ms
  1  doc.convert            0.83
  2  pdf.extract_text       0.71
  3  contract.analyse       0.68
  multi-strong -> PLANNER

PLANNER                                        frontier   3.2s  $0.0041
  4 steps - est $0.008 - est 9s - FILESYSTEM_WRITE

CONFIRM  auto (autonomy score 0.94, no undos in 23 runs)

EXECUTION
  s1 doc.convert          TOOL     2.1s   $0      PASS
  s2 pdf.extract_text     TOOL     0.6s   $0      PASS
  s3 model.extract_dates  HOSTED   1.9s   $0.0018 PASS (schema valid, 7 dates)
  s4 xlsx.from_json       TOOL     0.3s   $0      PASS

VERIFY   all deterministic checks passed
TOTAL    8.1s - $0.0059 - undo available (2 files)
```

The design goal: **every number on this screen comes from a column, never from a re-computation.** If the explorer has to re-run anything to explain a decision, a field is missing from the schema.

Also: `vesper trace --failures --last 7d`, `vesper trace --capability doc.convert --stats`, `vesper replay <id> --policy new_router`.

**Built in Phase 4, deliverable 1** (`memory/explorer.py`, `cli/trace.py`, `eval/replay.py`, `cli/replay.py`, `:why` at the prompt):

- Opens the store **read-only** (`db.connect(read_only=True)`): no migration, no trace written. Works on rows of every migration; a row from before migration 10 is explained from its columns and says the verdict was not kept.
- **Migration 10, `decision_detail`**, was the first column the explorer demanded: the resolver's verdict and reason, its top five candidates with scores, the thresholds in force, triggers fired, capabilities held back by `intent.mood` or `intent.needs`, and the router's rule (`route_reason`). Written by `run_request` at decision time (`Resolution.as_decision_detail`); `vesper ask` rows say a model was asked directly. Ids, numbers and fixed wording only.
- **`decision_detail.model_choice`** (2026-10-07, branch `local-models`): when the person picked the answering model on the web page (`run_request(model=...)`, `ui`/`ui_voice` only): `{picked, by: "person", route, refused}`, written at decision time; the explorer prints "model  <id>, picked by the person"; `memory/cache.py` never serves such a row. A JSON field inside an existing column: no migration.
- **The gate's surface** (Phase 4, deliverable 10): `side_effect_detail.gate.surface` names where the question was put (`terminal`, `window`, `spoken`, `nobody`: `safety/confirm.SURFACES`), written at decision time; the explorer prints it. A JSON field inside an existing column, so no migration; rows from before it simply lack it.
- `--no-text` hides the request, parameter values, error text and quoted reasons, keeping ids, numbers, verdicts and check names: **the view for the real store**. `--json` prints stored columns and refuses `--no-text`.
- Stats read `traces_live`, count a use only when `resolution_path` dispatched (trigger, embedding, rerank, model), use nearest-rank percentiles of stored values, and **take the person's time at the gate (`12_confirmation`) out of capability latency**.
- `vesper replay` decides stored requests again with the current code (side-effect rules, resolver, router only), using the **stored vector** when the same model made it, and reports what would change. Nothing runs, no model is called, nothing is written. The candidate policy is the checkout; the golden set remains the gate.

---

## 9. Implementation (built in Phase 0, Step 2)

| Need | Use |
|---|---|
| Record a trace | `TraceRecord(...)` then `TraceWriter.submit(record)`. Never write to `traces` any other way |
| Post-hoc feedback | `TraceWriter.record_feedback(trace_id, undone=, explicit_feedback=, implicit_signals=)` (signals merge) |
| Read one trace / plan steps | `TraceStore.get(id)`, `TraceStore.children(id)` |
| Similar traces | `TraceStore.nearest(vector, k)` |
| Missing embeddings | `TraceStore.embed_pending(embedder)` |
| Delete (forget) | `TraceStore.forget(id)` — also removes descendants, vectors, embedding metadata |
| **Aggregates** | Query the views: **`traces_live`** (success, latency, escalation) and **`traces_costed`** (cost). Never aggregate over `traces` directly |

Modules: `src/vesper/memory/schema.py` (columns, migrations, append-only trigger), `memory/traces.py`, `memory/sqlite.py`, `safety/redaction.py`, `core/enums.py`.

Measured (10k realistic records): `submit()` p50 1.3 µs, p99 3.9 µs; 5,649 traces/s durable without embedding.

Added in Step 4:

- **Migration 2**: `output_text` (full answer, redacted, capped at 200k chars) — golden-set references and distillation examples need full answers, which cannot be collected later. Also `idx_traces_requests`, a partial index for `TraceStore.latest_request`.
- **Capability executions** follow the same layout: `Execution.as_trace_fields()` fills the parent (`executed = <id>@<version>`, `tier = tool`, `params_json`, `verifier_score`, `verifier_detail` as a structure, `repaired`, `escalated = false`, `error` = the diagnosis, and the result as `output_text`), and `Execution.attempt_records(parent)` adds **one child row per attempt**, whose `params_json` holds the attempt's metadata (`attempt`, `status`, `backend`, `timeout_enforced`) rather than the call's parameters. JSON columns take structures, never pre-encoded strings — the store encodes them, and a string would be stored double-encoded.
- **Trace layout for a request**: parent row = request + outcome (tokens, cost, `output_text`, signals); **one child row per provider attempt** (executed, latency, error — no tokens or cost). **Request metrics filter `parent_id IS NULL`**; summing cost over all rows is safe because only parents carry cost.
- **Implicit signals written by `vesper ask`**: `next_request_after_s` and `re_asked` on the previous request (30-minute session gap, 10-minute re-ask window), `cancelled` on Ctrl+C. Explicit: `vesper rate good|bad` → `explicit_feedback`.
- `TraceStore` holds one connection opened at construction: a lazy first open inside stage 5 cost 17-30 ms; eager open measures 0.3-0.5 ms.

Added in Step 5 (bootstrap import, `src/vesper/memory/bootstrap/`):

- `vesper import claude` parses the export (pure, `claude.py`), then writes traces (`importer.py`): parent rows with `entry_point = import:claude`, `is_bootstrap = 1`, `session_id` per conversation, final reply as `output_text`; **one child row per tool the assistant used** (`executed = claude/tool/<name>`, error flag only).
- **Trace ids are `uuid5` of the export's own message ids** — re-importing (or a ChatGPT export later) never duplicates. A new source adds a parser that yields `ImportedRequest`; the importer is shared.
- Signals come from the conversation **tree** (`parent_message_uuid`): `regenerated` (answer rejected), `edited` + `edited_after_s` (wording replaced), `unanswered`, `next_request_after_s`, `re_asked`. Same names as live `vesper ask` signals.
- Never kept: `thinking` blocks, tool inputs/outputs, attachment contents, file names, conversation titles. Attachments become `[attached: N files: <types>]`.
- CRITICAL values are masked in question **and** answer by the egress gate, locally; stored vault secrets are redacted exactly.
- Embeddings: `src/vesper/triage/embed.py`, bge-small-en-v1.5 pinned to revision `5c38ec7c…`, SHA-256/blob-hash verified, in `tools/models/`. `trace_embeddings.model` records the revision. **English-only**: non-English text clusters poorly.
- First real import (2026-09-15): 144 conversations → 615 questions + 922 tool rows; signals edited 80, re_asked 9, regenerated 3, unanswered 30; 616 embedded in ~85 s (~7 texts/s — real messages are long).

Lesson: **derive signals from the user's words, never from synthetic text.** File-only messages share an identical `[attached: …]` note; comparing that note flagged 73 false re-asks out of 82.

Gotchas already hit:

- **Never JOIN against `trace_vec`** (vec0 virtual table): LEFT JOIN silently returns wrong rows. Use `trace_embeddings` for membership.
- **`cursor.rowcount` is -1 for statements starting with `WITH`** — put the CTE inside `DELETE ... WHERE id IN (WITH ... SELECT)`.
- **A new column needs a new migration** that also recreates `traces_append_only`; `test_every_other_column_is_append_only` fails if you forget.
- **Enums are stored verbatim** — add members, never rename them.

## 10. Guardrails

- Never block a request on a trace write, an embedding, or a redaction pass
- Never write an unredacted secret; `error` and `params_json` are the common leaks
- Never `UPDATE` a trace except `undone`, `explicit_feedback`, `implicit_signals`
- Never let bootstrap rows into cost, latency or escalation aggregates
- Never let a shadow run perform a side effect
- Never ship the model cascade without shadow sampling and `propensity` logging — neither can be backfilled
- Never add a code path, stage, entry point or capability class without deciding which columns it populates
- Every front door (one-shot command, the `vesper` prompt, voice, hotkey, the web page) calls `run_request` with its own `entry_point` (`core/enums.FIXED_ENTRY_POINTS`); a new surface is one more value there, never a second request path. `latest_request` is per entry point, so signals never cross surfaces
- **A new entry point lands in every list of "where a person makes a request"** (the web page, 2026-10-04, added `ui` and `ui_voice`): `core/enums.FIXED_ENTRY_POINTS`, `safety/confirm.SURFACES` (and `HEARD_ENTRY_POINTS` follows from its surface's `heard`), `eval/holdout.PERSON` and `_SOURCES`, `eval/metrics.PERSON`, `memory/corpus/conversations.LIVE_ENTRY_POINTS`. `tests/test_surfaces.py::test_every_person_list_names_the_same_entry_points` fails when one is missed. `cli/ask.latest_by_you` (what `vesper rate` with no id rates) is deliberately narrower: widening it changes a PowerShell command
- **The wish list reads columns, it adds none**: `TraceStore.unmet_requests` (outcome `no_capability` or `unavailable`) and `capability_outcomes` back `vesper gaps`. A request that ends without a capability must therefore keep writing `outcome`, `matched_capability` and `match_score`; do not stop recording them on a refusal path
- A command that asks the same question of several models on purpose (`vesper compare`) passes `signal_previous=False` to `ask`, so its repeats are not recorded as `re_asked`, and writes its verdict to `implicit_signals.compare`
- Never drop or repurpose a column — add a new one; old traces are irreplaceable
- **A queued request is traced once, when its job ends** (Phase 4, `orchestrator.run_job`): `run_request` writes no row for status `queued`; the worker writes the request's own row (same id) with the execution, `13_queue_wait` and `plan_json.job`, plus its attempt rows. Never write a placeholder row for a queued request: the row is append-only and its outcome would be wrong forever
- **The explorer never recomputes a decision** (Phase 4): if `vesper trace --explain` cannot say why from the row, a column is missing; add it by migration (as migration 10 did for `decision_detail`). A new stage or rule that decides something writes its reason into the row at decision time
- **Shadows and propensity are live (Phase 3, `core/shadow.py`, `core/policy.py`):** every model answer records `propensity` (ε-greedy 0.05 over which production model answers first; tool/action/model routing stays deterministic at 1.0) and `plan_json = {order, explored, epsilon}`. 5% of model answers get a shadow row one rung up (`is_shadow = 1`, `parent_id`, `params_json = {shadow_of, rung_above, sample_rate}`). A shadow's governor and breaker checks run on the request thread (the store is single-thread); only its network call is backgrounded; `drain()` before the writer closes. Tests are deterministic via `tests/conftest.py`
- **Answer cache (Phase 3):** a hit is its own top-level row, `route = cache`, `resolution_path = cache`, `executed = cache`, `plan_json.cache = {tier, source, similarity, age_s, answered_by}`, `output_hash` only: **never the served text**, so forgetting the source leaves no copy. Migration 8 adds `idx_traces_answers` and `idx_traces_cache_hits` (indexes only). A cache lookup that built the semantic index records `2_cache_load` beside `2_cache`
- **Migration 6 (Phase 3):** `route` (`core/enums.Route`: what the router *decided*, recorded even when nothing ran; `tier` says what *ran*) and `cost_detail` (the governor's verdict: estimates, month-to-date, caps, refusals, cached input tokens; numbers only). `propensity` is the probability of the recorded `route` choice. Month-to-date spend is `TraceStore.spend_since` over `traces_costed`: only rows that made a call carry `cost_usd`
