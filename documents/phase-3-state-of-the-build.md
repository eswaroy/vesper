# vesper — state of the build during Phase 3

*Started 2026-09-26. Written incrementally, one section per deliverable as it lands, so that a
new session can resume from this file alone. Read it with `CLAUDE.md` (the standing rules,
which win wherever the two differ), `.claude/skills/vesper-guardrails/SKILL.md`, and
`documents/phase-2-state-of-the-build.md` (everything before Phase 3). Section 9 is a prompt
that starts a new session from this file.*

---

## 1. Where Phase 3 stands

**Branch `phase-3`**, created from `origin/main` at `8b435ee` (PR #15 had already merged
`assistant-core`, and with it `startup-latency`, into `main`; the trees were identical). It is
**based on `main`**; nothing needs reconciling. Pushed to `origin` after each deliverable.

| # | Deliverable (build plan, Phase 3, with Revision 4) | Status |
|---|---|---|
| 1 | Cost governor, pricing, prompt-cache accounting, `vesper cost` | **done** (section 4.1) |
| 2 | Model registry + admission gate; circuit breaker + one-rung escalation | **done** (section 4.2) |
| 3 | Propensity + shadow execution | **done** (section 4.3) |
| 4 | Golden set v9 (`route`) + typed requests fall through to a model | **done** (section 4.4) |
| 5 | Two-stage answer cache, staleness rules, false-hit tracking | **done** (section 4.5) |
| 6 | Parameter extractor v1 (hosted small, schema-checked) | **done** (section 4.7) |
| 7 | `deck.compose`: MODEL class in the executor; first COMPOSITE with a model step | **done** (section 4.6) |
| 8 | Read-only `arxiv.search`, `hf.search`, `hf.model_info`, `gh.search_repos`, `gh.repo_info` | **done** (section 4.9) |
| 9 | Triage bundle pipeline (built and tested on synthetic data; no history read) | **done, waiting for labels** (section 4.8) |
| 10a | `project.scaffold_docs` (starter twelve #11); ACTION steps inside a composite | **done** (section 4.10) |
| 10b | `notes.compose` teaching mode (starter twelve #12) | **done** (section 4.11) |
| 10c | Drafting from the owner's own work | **deferred to Phase 5** (section 10): it needs the corpus |
| 11 | The Phase 3 audit; `doc.compose` (the plan's Word composite) | **done** (section 4.12) |
| 12 | The second Phase 3 audit: every deliverable against the code, and run live again | **done** (section 4.13), on branch `phase-4`: six defects fixed |

**Exit criterion:** the system chooses correctly between tool, action and model without being
told which, **as measured on the golden set**; shadow runs and propensities are being logged.

**Phase 2's exit is still open.** The Phase 2 handover said not to start Phase 3 until the
owner declared Phase 2 passed; on 2026-09-26 the owner instructed Phase 3 to begin. The
daily-use window (2026-09-28 to 2026-10-11, judged 2026-10-12) is unchanged, and nothing in
Phase 3 changes how it is judged (`eval/usage.py`'s `CONVERSION` and `ORGANISATION` are
untouched).

## 1a. State at the end of the first Phase 3 session (2026-09-26, `e63915a`)

| Check | Result |
|---|---|
| `pytest` | 1,994 passed, 4 skipped; the stage-4 sensitivity timing test fails **on battery only** (it passed on AC earlier the same day); no `safety/` code changed |
| `ruff check .`, pre-commit | clean |
| `vesper capabilities check` | **26 specs valid** (19 + `model.compose_slides`, `deck.compose`, five search tools) |
| `vesper eval` (golden set **v11**) | 120 entries; routing 87.5%, recall@1 90.0%, **false dispatch 0.0%**, **route accuracy 86.7% (104/120)**, 0 requests wrongly answered by a model, 0 wrong decisions, 15/15 executed and verified, **0 model calls**; cache rules 20/20 and 8/8; extraction slice rules 3/10, 0 wrong values; exit 0 |
| Live measurements (scratch `VESPER_HOME`, never the real store) | model route answers; 5/5 verified decks; extraction 10/10 with 0 wrong values in 8 of 8 repeated runs (after fitting); 25/25 verified searches |
| Spend | $0.00 (both providers free tiers) |

Commits on `phase-3`, one per deliverable: `65db468` (1), `a7498de` (2), `aee978f` (3),
`5af01ca` (4), `45752c7` (5), `327b774` (7), `5304db1` (6), `dfbf631` (9), `e63915a` (8).

**The exit, honestly.** "The system chooses correctly between tool, action and model without
being told which, as measured on the golden set; shadow runs and propensities are being
logged." The router exists and is measured (route accuracy 86.7%, 0 wrong decisions, the misses
all cautious or recorded), and shadows and propensities are written from the first model answer.
Whether 86.7% with 0 wrong decisions passes the exit is the owner's judgement, and **no live
traffic has flowed through Phase 3 code on the real store yet**: every live number above comes
from a scratch home. The real store gains migrations 6-9 (columns and indexes only) the first
time the owner runs this branch.

## 1b. State after the Phase 3 audit (2026-09-27)

| Check | Result |
|---|---|
| `pytest` | all passing, 4 skipped (the count is in the audit commit's message) |
| `ruff check .`, `ruff format --check .` | clean |
| `vesper capabilities check` | **34 specs valid** (26 + `code.outline`, `model.compose_project_docs`, `fs.write_files`, `project.scaffold_docs`, `model.teach_paper`, `notes.compose`, `model.compose_document`, `doc.compose`) |
| `vesper eval` (golden set **v14**) | 140 entries; routing 87.1%, **false dispatch 0.0%**, route accuracy 86.4% (121/140), 0 wrong decisions, known misses `path-03`, `neg-06`, `fss-01`, `psd-01`; 15/15 executed and verified; 0 model calls; exit 0 |
| Live (scratch home) | `project.scaffold_docs` 5/5 (4.10); `notes.compose` 5/5 (4.11); `doc.compose` 6/6 (4.12); extraction slice 10/10, 0 wrong values, three runs |
| Spend | $0.00 |

Section 1a is the state to reproduce with these changes on top; this table wins where they
differ.

## 2. Baseline before any Phase 3 change (2026-09-26, `8b435ee`, laptop on battery)

| Check | Result |
|---|---|
| `pytest` | 1,781 passed, 4 skipped (opt-in), **0 failed** (the stage-4 timing test passed this time) |
| `ruff check .` | clean |
| `vesper capabilities check` | 19 specs valid |
| `vesper eval` (golden set v8) | 89 entries; routing 92.1% (82/89), recall@1 95.5% (63/66), **false dispatch 0.0%**, refusal 82.6% (19/23), clarify 6.7%, 15/15 executed and verified, parameters from text 100%, **0 model calls**; resolve p50 0.25 / p95 0.54 ms |
| `vesper secrets list` | `gemini_api_key`, `groq_api_key`, `trace_store_key` present |
| `vesper models --results` | **0 comparisons recorded**: there is no preference evidence yet |

## 3. The owner's decisions for Phase 3 (2026-09-26)

| Question | Decision | What it means |
|---|---|---|
| Frontier tier | **Free models only for now** | The cascade is `gemini-3.5-flash-lite`, escalating one rung to `openai/gpt-oss-120b`; $0 spend. The governor, pricing and prompt-cache accounting are built and tested so a paid frontier is one config entry, added when escalation data shows the free upper tier falls short. Both stay NORMAL-only |
| Triage labels | **Build the pipeline, label later** | Hash split, NORMAL filter, label schema, head training and calibration, tested on synthetic data. **Stop before reading any history text.** The owner schedules the labelling session (still never through Gemini or Groq, per 2026-09-19) |
| Golden set v9 | **Approved as proposed** | A `route` expectation (tool, action, model, clarify, wish). Existing "write/explain something" and how-to negatives keep `verdict: no_capability` and gain `route: model`; new model-route entries; instructions nothing does get `route: wish` (never a model) |
| First COMPOSITE | **`deck.compose` first** | "Make me a presentation about X": a model writes the markdown, `pptx.create_from_markdown` builds the deck, the verifier checks it; only the typed topic leaves the machine. Covers `neg-25`. `project.scaffold_docs` second |

Standing from earlier sessions and still binding: history is never labelled through Gemini or
Groq; a placeholder negative flips only with the owner's approval and gets a replacement that
tests a real risk; no session runs anything on the real trace store beyond ordinary requests
and read-only counts; pins change only in `core/provider_config.py`, with a measurement.

## 4. What each deliverable built, and its numbers

### 4.1 Cost governor (deliverable 1)

*Code: `core/governor.py`, `core/provider_config.py` (`Pricing`), `core/providers.py`
(`cached_tokens_in`, per-call `extra`), `memory/schema.py` (migration 6),
`memory/traces.py` (`spend_since`), `cli/cost.py`. Tests: `test_governor.py`,
`test_cli_cost.py`, additions to `test_providers.py`, `test_trace_schema.py`,
`test_orchestrator.py`.*

- **Stage 11 runs before every model call** in `orchestrator.ask`, after the sensitivity
  refusal and before the cascade. It estimates each provider's cost for this call, reads
  month-to-date spend, and removes what the budget does not allow. Nothing allowed means
  `outcome = blocked` with the reason, and nothing is sent.
- **Estimates bound from above, never predict**: input tokens are the UTF-8 byte count plus 8
  per message (every tokenizer in use is byte-level BPE, so a token is at least one byte);
  output is the call's `max_tokens` or 2,048. An over-estimate is the safe direction.
- **One ledger**: month-to-date spend is `SUM(cost_usd)` over `traces_costed` (live and shadow
  rows, never imported), `TraceStore.spend_since`. No `budget_ledger` table (plan §38): a
  second record of spend could drift from the traces. Consequence, accepted: `purge` or
  `forget` of a costed row this month lowers the month's figure.
- **Budget** (plan §41 q5): $20/month, $0.15/request, warn at 70%, `LOCAL_ONLY` at 100% (paid
  off; free tiers, tools, actions on). `REFUSE` stops all model calls. The plan's `ASK` is not
  built. Reset on day 1, local midnight.
- **Pricing on `ProviderConfig`**; both providers are `FREE`. A paid provider without prices
  is refused at construction. A paid call whose provider reports no usage is charged its
  estimate, never zero.
- **Prompt caching**: Gemini and Groq cache repeated prefixes on their own; `stream_chat` now
  reads `usage.prompt_tokens_details.cached_tokens` into `Completion.cached_tokens_in`, it is
  recorded in `cost_detail.cached_tokens_in`, and `Pricing.cost` bills it at the cached price.
  vesper's part is prompt order: stable instructions first, the request last.
- **Migration 6** adds `route` (the Phase 3 decision; `core/enums.Route`: tool, action,
  composite, model, cache, clarify, wish) and `cost_detail` (numbers and provider ids only).
  `vesper ask` rows now carry `route = model`.
- **`vesper cost`** (`--json`): month-to-date against the budget, by tier, model and day; read
  only, no text, writes no trace.

**Measured**: the check's median is well under the 1 ms stage budget (test asserts < 1 ms over
200 runs, three providers). Golden set: unchanged (the governor changes no routing): v8 as in
section 2. Cost to date: $0.00 (both free tiers).

### 4.2 Model registry, admission gate, circuit breaker, verified escalation (deliverable 2)

*Code: `core/model_registry.py`, `core/cascade.py` (`TraceBreaker`, `run_verified`, `Check`),
`memory/schema.py` (migration 7, an index), `memory/traces.py`
(`recent_provider_attempts`), `core/orchestrator.py` (attempt rows carry `error_kind`),
`cli/models.py`. Tests: `test_model_registry.py`, additions to `test_cascade.py` and
`test_orchestrator.py`.*

- **The registry** holds one `ModelRecord` per model: executed id, rung, evidence grade and
  where it comes from, status, terms. The pins stay in `provider_config.py`;
  `check_consistent()` (tested) fails if the two disagree, if the ladder's order differs from
  `DEFAULT_ORDER`, or if two production models share a rung. **The ladder**: rung 1
  `gemini/gemini-3.5-flash-lite`, rung 2 `groq/openai/gpt-oss-120b`, nothing above (no paid
  frontier). Both are graded **moderate**: vesper measured their first-word latency, not their
  answers; **no model is graded strong**, because no quality slice has been measured.
- **The admission gate** (`admit(candidate, incumbent, verdicts)`) reads the owner's
  `vesper compare` verdicts: compatibility (exact id, known provider) → at least **20 decided
  head-to-head verdicts** (ties set aside) and a **one-sided sign test at p ≤ 0.05** → median
  answer time at most **2×** the incumbent's (else `experimental`) → the lost comparisons listed
  for reading → `production`, `experimental`, `reject`, or `insufficient`. **It recommends;
  it never changes a pin**: the owner applies a verdict in `provider_config.py`.
  `as_manifest()` is what `manifests/models/<id>.json` records when that happens.
  `vesper models` shows rung, status and evidence; `vesper models --results` adds the gate's
  verdict for every model that could take the first rung.
- **Today the gate says `insufficient` for everything: 0 comparisons exist.** So the cascade
  order stays as measured on latency (2026-09-15), and says so. The first 20 `vesper compare`
  picks are what can change it.
- **Circuit breaker** (`TraceBreaker`): a provider whose last **3** calls all failed is skipped
  for **120 s** after the latest failure, then tried once (half-open). Its memory is the
  provider's attempt rows (`TraceStore.recent_provider_attempts`, served by the new partial
  index `idx_traces_executed`, migration 7), so a one-shot command learns what the last one
  saw. A missing key and a skip are not counted as provider failures. A skip is an attempt row
  with `error_kind = circuit_open`, nothing sent. Attempt rows now carry
  `params_json = {error_kind, emitted_chars}`, like a tool attempt's metadata (and, from 4.11,
  `check`: what that output's check found, so a repair's reason is in the trace).
- **Verified output** (`run_verified`) is the cascade for output a program uses (parameters,
  a document's markdown): nothing is shown until a `Check` passes; a repairable failure is
  repaired **once at the same rung** with the reason fed back; any other failure **escalates
  exactly one rung** with the reason recorded; a transport failure moves on without counting
  as an escalation; exhaustion surfaces every model's verdict. Streamed plain answers keep the
  old rule: fail over only before the first word, never escalate after text was shown.

**Measured**: no routing change; golden set v8 unchanged. The breaker's lookup uses the index
(asserted by a query-plan test).

### 4.3 Propensity and shadow execution (deliverable 3)

*Code: `core/policy.py`, `core/shadow.py`, `core/orchestrator.py` (`ask(..., policy=,
shadow=)`), `cli/ask.py` (`policy_factory`, `shadow_rate`, `shadow_runner`), `cli/shell.py`
(one runner for the shell's life). Tests: `test_policy_shadow.py`, additions to
`test_cli_ask.py`; `tests/conftest.py` makes every test deterministic unless it opts in.*

Built **before** the router can send anything to a model, because neither can be backfilled.

- **Propensity on every model answer**, written at decision time: `ModelPolicy` is
  epsilon-greedy over *which production model answers first*, **ε = 0.05**: greedy
  propensity 0.95, an explored rung 0.05 (split evenly when there are more rungs); 1.0 with
  one provider or ε = 0. `plan_json` records the order tried, `explored`, and ε.
- **Exploration is confined to that one choice** (both models free, both in production, the
  person gets an answer either way). Tool-versus-action-versus-model is deterministic,
  propensity 1.0: exploring it would mean executing the wrong thing on purpose.
- **Shadow execution**, `ShadowRunner`, **5%** of model answers: the model one rung above the
  one that answered is asked the same messages, off the request thread, never shown. Its row:
  `is_shadow = 1`, `parent_id` = the answer, `route = model`, full `output_text`, tokens,
  cost, latency; `params_json = {shadow_of, rung_above, sample_rate}`. Out of `traces_live`,
  in `traces_costed`. **The governor and the breaker are consulted on the request thread**
  (they read the trace store, which is single-thread); only the network call runs in the
  background. A refused or failed shadow is a row with an `error`, never an error the person
  sees. Nothing above the top rung, so an answer from gpt-oss-120b has no shadow.
- **Never a side effect**: only plain model answers (level NONE) are sampled; tool and action
  requests never are.
- **Wiring**: `vesper ask` makes a runner per command and drains it before the trace writer
  closes; the shell keeps one for its life and drains on exit, so a shadow never delays the
  prompt. `vesper compare` does neither (it already asks every model, blind, on purpose).

**Measured**: exploration rate over 20,000 seeded draws within 800-1,200 of the expected
1,000 (test). No routing change; golden set v8 unchanged.

### 4.4 The router and golden set v9 (deliverable 4) — the Phase 3 exit measurement

*Code: `core/router.py` (`decide_route`), `core/orchestrator.py` (`ModelAnswerer`,
`_answer_with_model` and `_submit_answer` shared by `ask` and `run_request`; `run_request(...,
answerer=)`), `cli/session.py` (`model_answerer`, one client and one shadow runner per
session), `cli/request.py` (`_report_model`), `cli/shell.py` (the offer-and-ask step removed),
`memory/gaps.py` (wording), `eval/golden.py` (`route`), `eval/runner.py` and `eval/report.py`
(route accuracy and its counterparts), `eval/golden/phase-1.yaml` (v9). Tests: `test_router.py`,
additions to `test_eval_runner.py`, `test_eval_golden.py`, `test_shell.py`.*

**The rule** (rules only, deterministic, propensity 1.0; no model on the always-run path):
dispatch → the capability's class; clarify → the person picks; unavailable → wish; nothing
fits and the words are an instruction (or unclear grammar) → **wish, never a model**; nothing
fits and the words are a question or a request for text at level NETWORK or below → **model**;
a request for text that would also write a file → wish. The grammar comes from the side-effect
mood reader.

**On the request path**: the route is recorded on every request (`route`, migration 6), even
when nothing runs. A model route goes through exactly the path `vesper ask` takes (sensitivity
refusal, governor, breaker, cascade, attempt rows, 5% shadow), streams the answer, and records
the resolver's candidates too (`matched_capability`, `match_score`): those rows calibrate the
thresholds later. Its vector is stored with the row. With the vault locked, a model route ends
`no_capability` and says why. `--dry-run` says a model would answer and sends nothing. A HIGH
or CRITICAL question keeps `route = model` and ends `blocked`; nothing leaves. `vesper gaps`
stops listing questions a model answered (their outcome is `answered`).

**Measured** (golden set v9, full table in `documents/golden-set-phase-1.md`): **route
accuracy 91.2% (93/102)**, **0 requests answered by a model that should not have been**, false
dispatch 0.0%, 1 model's job sent to the wish list (`neg-06`, known, predicted before the run),
7 ask instead of deciding, 15/15 executed and verified, 0 model calls in `vesper eval`.
Router decision well under 1 ms (test). **Live check** on a scratch home (`VESPER_HOME`, the
real store untouched): `vesper "what is the time complexity of binary search"` streamed from
`gemini-3.5-flash-lite`, first word 1.4 s, $0.00; the row carries `route = model`,
`propensity = 0.95` (greedy), `cost_detail` and the order tried; `--dry-run` sent nothing;
"install pandas for me" went to the wish list and sent nothing. Warm decision time ~80 ms per
one-shot command (first embedding in a fresh process, on battery).

**Exit status**: the golden-set half of the Phase 3 exit ("chooses correctly between tool,
action and model, as measured on the golden set") now has its number; shadow runs and
propensities are logged from the first model answer. Whether 91.2% (0 wrong, 7 cautious, 2
known) is good enough to call the exit met is the owner's judgement.

### 4.5 The two-stage answer cache (deliverable 5)

*Code: `memory/cache.py` (`AnswerCache`, `volatile`, `salient`, `stats`), `memory/schema.py`
(migration 8: two partial indexes), `core/orchestrator.py` (stage 2 on the model route,
`_serve_from_cache`), `cli/request.py` (`--fresh`, the session's one cache), `cli/session.py`,
`cli/cache.py` (`vesper cache`), `eval/cache.py` (the synthetic measure in `vesper eval`).
Tests: `test_cache.py`.*

- **Model answers only, and only after the router chose `model`**: a cached answer can never
  stand in for a tool or an action.
- **No table of its own**: the cache is a query over answered model rows already in `traces`,
  so `forget`, `purge` and retention remove an entry exactly when they remove the answer. A
  hit is its own row (`route = cache`, `resolution_path = cache`, `plan_json.cache = {tier,
  source, similarity, age_s, answered_by}`) holding the answer's **hash, never its text**: a
  test forgets the source and finds the words nowhere.
- **Exact tier**: the normalised, redacted words' hash, served by `idx_traces_answers`.
  **Semantic tier**: cosine ≥ **0.95** over an **in-memory index** of the last 30 days'
  eligible answers (built on the first semantic lookup, kept for the session, extended as
  answers arrive; every candidate's row is re-checked in the store before serving). Only for
  requests with no pasted material, ≤ 300 characters, and **identical salient tokens**
  (numbers, quoted text, code- and path-like words).
- **Eligible**: route model, answered, live (not imported, not shadow), NORMAL, ≤ 30 days old,
  not rated bad, not re-asked, not cancelled, and not the source of a **false hit** (a hit that
  was then rated bad or re-asked). **Never served**: time-sensitive words (`volatile`: latest,
  today, next, price, weather, news, a year...). **Bypassed**: `--fresh`, and asking the same
  words again at once (the person just turned that answer down).
- `vesper cache`: hits, and the **false-hit rate beside them**, by tier.

**Measured**: exact lookup 0.03 ms; a sqlite-vec KNN over all 5,000 trace vectors took ~30 ms
(over stage 2's 5 ms budget, and wasted on imported history that can never be served), which
is why the semantic tier uses the in-memory index: **median lookup under 5 ms** with 2,500
eligible answers among 5,000 traces (test), building the index ~110 ms once for 500 answers
(recorded as its own stage, `2_cache_load`). **Synthetic rules measure, gating `vesper eval`**:
time-sensitive never served **20/20**, look-alikes told apart **8/8**, timeless still cacheable
10/10. Its first run caught a real miss ("when is the next full moon": the rule knew "next
week" but not a bare "next"); fixed before commit, so that item is now after fitting. **Live**
(scratch home): "what is the time complexity of a binary search" was served from the earlier
answer to "... of binary search" by the semantic tier at 0.9966, in 0.9 ms, nothing sent.
Golden set v9 unchanged (the cache sits after the router's decision; `vesper eval` calls no
model).

### 4.6 `deck.compose`: MODEL capabilities and the first COMPOSITE with a model step (deliverable 7)

*Code: `core/model_runtime.py` (`ModelRuntime`), `core/executor.py` (the MODEL branch,
`Executor.models`), `core/cascade.py` (`Check.final`), `core/composite.py` (MODEL steps,
`composite_egress`, `attempt_records`), `core/orchestrator.py` (COMPOSITE and MODEL dispatch,
`_model_runtime`), `capabilities/models/slides.py`, `capabilities/loader.py` (a MODEL handler
is checked by its contract), `capabilities/spec.py` (`intent.step_only`, source
`topic_in_request`), `capabilities/registry.py` and `core/resolver.py` (step-only never
offered), `core/parameters.py` (`_topic`), `verify/checks/presentations.py`
(`slide_outline_is_usable`), specs `models/model_compose_slides.yaml` and
`composites/deck_compose.yaml`; `pptx_create_from_markdown.yaml` 1.1.0. Tests:
`test_deck_compose.py`, updated `test_composite.py` and `test_executor.py`.*

- **A MODEL capability differs from a TOOL only in its handler** (invariant 4): an object with
  `messages(params)` (stable instructions first, the request's part last, for the prompt
  caches), `parse(text, params)` (`ValueError` is repairable) and `max_tokens`. The executor
  supplies a `ModelRuntime` (governor, then `run_verified`: the ladder, the egress gate in every
  call, the breaker) and **the spec's own verifier list is the cascade's check**: repairable →
  repaired once at the same rung; otherwise escalate exactly one rung; a BROKEN check stops
  (`Check.final`), never escalates. One child row per provider call, as for `vesper ask`, so the
  breaker learns from them. Without a runtime a MODEL is refused.
- **`intent.step_only`**: reachable only as a composite's step, never offered to a request
  (not resolvable, not in `available()`, never "the unavailable best match", no triggers
  allowed). `model.compose_slides` is step-only so it can never take a plain writing request
  from the router.
- **`model.compose_slides`** (MODEL, NETWORK, NORMAL-only, prompt version `slides-1`): the
  markdown for a 5-8 slide deck. Checked by `slide_outline_is_usable`: pandoc's own reading
  gives a title and 3-12 slides, and the topic's own words appear. Egress: the topic and fixed
  instructions, to the ladder's hosts.
- **`deck.compose`** (COMPOSITE): `write` (model.compose_slides) → `build`
  (pptx.create_from_markdown); `topic` from `topic_in_request` (quoted, else after
  "about/covering/regarding/...", else "on"; where to save it and "please" are not the topic;
  none found is a question). Composites now run **TOOL and MODEL steps** (ACTION steps came
  later, in 4.10). A composite's **egress is its steps'**
  (`composite_egress`, inputs filled in), shown by the gate and checked against each step's
  ceiling **before the first step runs**: a personal topic ("... about my divorce settlement")
  ends `blocked` and nothing is sent. The request row: `route = composite`, `tier = hosted`
  (the highest tier a step ran at); each step a child row, the model step's provider calls
  beneath it.
- **Why a model here** (plan §35): composing prose about an open topic is generation; nothing
  lower writes it. The deck itself is still pandoc's (a tool), and the verifier still reads it.

**Golden set v10** (107 entries; full table in `documents/golden-set-phase-1.md`):
`neg-25` flipped to `deck.compose` (owner-approved when choosing it), `neg-27` replaces it in
the refusal slice, `dck-01..03` and `neg-28` added. **The first run found a real,
pre-existing false dispatch**: `neg-28` ("summarise the key points of the slides in deck.pptx")
went to `pptx.create_from_markdown` at 0.832. Anti-examples could not reach it without copying
the entry (they subtract only when closer than the best example), so the fix is the existing
mechanism for exactly this: **`intent.mood: instruction`** on `pptx.create_from_markdown`
(1.1.0): writing a file is an instruction's job, and every `pp-*` entry is one. It also found
`deck.compose`'s five examples too thin (`dck-02` fell under the floor and went to a model);
three more generic phrasings were added. **Both changes were made after seeing the run**, and
are recorded as such. Result: **false dispatch 0.0%, 0 model misroutes, 0 wrong decisions**,
route accuracy 89.7% (96/107), 9 ask instead of deciding (`dck-03`, `neg-28` among them), 2
known misses.

**Live** (scratch home, 5 requests, free tier, on battery): **5/5 verified decks** (6-8
slides), no repair, no escalation; end to end p50 6,984 ms, slowest 9,021 ms; the model step
p50 4,879 ms (slowest 6,582), pandoc ~2.0 s; $0.00. With n = 5 the "p95" in the specs is the
maximum.

### 4.7 Parameter extractor v1 (deliverable 6)

*Code: `core/extractor.py`, `core/orchestrator.py` (stage 8 in `run_request`,
`_with_model_values`, `_extraction_records`), `capabilities/spec.py` (`extract: model`
validation), specs opted in (`fs.write_text` content, `docx.append_text` text,
`docx.replace_text` find and replace, `xlsx.set_cell` value, `deck.compose` topic; each a minor
version up), `eval/extraction.py`, `eval/golden/extraction.yaml`, `cli/eval.py`
(`--live-extraction`). Tests: `test_extractor.py`.*

- **After the rules, never instead of them**: only when a capability was dispatched and a
  parameter is still missing, only for properties the spec opts in (`extract: model`), only
  the ones the rules found **nothing** for (two candidates stay a question for the person),
  never on `--dry-run` (it would send the words), never for words above NORMAL.
- **Never a path, a folder or an address**: the spec validator refuses `extract: model` on any
  path or URL format or path source, and `model_extractable` refuses them again at run time.
  **`fs.search` is deliberately not opted in**: its spec promises the search stays on this
  machine, so its words must not go to a free-tier model to recover a search term.
- **Grounded or not used**: every string must be in the request's own words (case and spacing
  aside), numbers must be written there, enums must be members; and (added after measuring,
  below) a value may not carry a file name or path from the request, may not be ≥ 80% of the
  request, and may not be the request's opening instruction words. A failure is repairable
  (the model is told which value and why), then one rung up, then the parameter stays missing
  and the person is asked. **Known limit, stated in a test**: instruction words wrapped around
  a value mid-request ("put the line X in it") pass these rules; every opted-in capability but
  the deck's topic is a CONFIRM action, so the exact text is shown before anything is written.
- **Traced**: stage `8_extraction` on the request row; a child row `executed =
  extractor@extract-2`, `route = model`, `params_json = {asked, found, answered_by}`, tokens,
  cost, `cost_detail`, escalation; one grandchild per provider call (the breaker reads those).
  The notes say "read by a model from your words; nothing else was sent".
- Why a model (plan §35): parameter extraction is the table's narrow generative row; its Phase 9
  form is the LoRA with grammar constraints, its Phase 3 form the hosted small model with the
  answer checked (build plan Phase 3 item 4).

**Measured** on the extraction slice (10 entries, written before the extractor ran on them):
**rules alone 3/10** (offline, in every `vesper eval`); **rules then model**
(`vesper eval --live-extraction`, free tier, $0): the first live run 10/10 with 0 wrong
values, but **repeat runs found wrong values in 4 of 5**: the model sometimes returned the
whole request as "the text to write" (which is trivially "in the request's words"), and once
the instruction's opening words ("make a new text file") where nothing should have been found.
Both are now grounding rules and the prompt is `extract-2`; **after that, 8 of 8 live runs:
10/10, 0 wrong values, the one `null` entry correctly left for the person.** The slice is
**after fitting** from here: the next honest number needs new entries.

### 4.8 The triage pipeline, built and waiting for labels (deliverable 9)

*Code: `triage/labels.py` (schema), `triage/pool.py` (pool and split), `triage/heads.py`
(training, calibration, metrics, bundle), `cli/triage.py` (`vesper triage pool | batch | train
| status`), `memory/schema.py` (migration 9, `triage_detail`), `core/orchestrator.py` (stage 3),
`cli/session.py` (loads an installed bundle once). Tests: `test_triage.py` (synthetic only).*

**Owner's decision (2026-09-26): build the pipeline, label later.** Nothing here has read the
imported history: every test is synthetic, and `vesper triage pool` has **not** been run on the
real store. The next step is the owner's labelling session.

- **Heads with labels**: `task_type`, `domain`, `complexity` (ordinal → a number in [0, 1]),
  `needs_retrieval`, `expected_format` (`triage/labels.py`, schema `triage-labels-1`). The plan's
  other two stay rules (sensitivity; side effects), and `needs_capability` is the router's own
  decision. **The vocabulary is a proposal**: kept small so the rarest class can reach ~50
  examples without over-labelling; the owner may change it before the first label, after which
  a change is a new schema version.
- **The pool** (`vesper triage pool`): imported questions only, **NORMAL only** (the sensitivity
  gate, locally), exact repeats dropped, and **split by the text hash with a frozen salt before
  any text is read**: train 60 / dev 15 / calibration 15 / held-out 10. Each split is ordered
  into **batches of 200**. The manifest (`data/triage/pool.json`) holds ids, hashes, splits and
  batches, never text; the command prints totals.
- **Labelling** (`vesper triage batch train 1`): writes one batch's questions to a private file
  under `data/triage/` for the session; labels go in `data/triage/labels*.jsonl` as
  `{text_hash, labels}`, validated against the schema. **Never through Gemini or Groq**
  (2026-09-19). Held-out labels are set aside by `train`, never used.
- **Training** (`vesper triage train`): per head a multinomial logistic regression on the frozen
  bge-small vectors already in the store (no re-embedding), class-balanced; **temperature
  scaling** fitted on the calibration split; reported on dev: accuracy, **macro-F1, ECE before
  and after calibration**, and the rarest class's count against the minimum of 50; plus a
  **learning curve** of dev macro-F1 by training batches, the signal to stop labelling.
  `--install` saves `data/triage/heads.json`: **plain JSON weights, never a pickle** (loading
  runs no code), with the schema, a hash of the labels and the commit.
- **Stage 3**: with a bundle installed, every request records `task_type`, `domain`,
  `complexity` and `triage_detail` (every head's label and calibrated probability, the schema,
  the labels hash) from the vector already computed for routing. **Nothing routes on them**
  until a measurement shows they help; without a bundle the columns stay empty, not guessed.

**Measured** (synthetic, the only data allowed so far): a head separates four clusters at
macro-F1 > 0.8, calibration never makes ECE worse, prediction well under 1 ms for all heads,
save and load give the same predictions. **No real number exists yet**; it arrives with the
first labelled batches.

**What the owner's labelling session needs to do** (in order): `vesper triage pool` (totals
only); agree or change the vocabulary in `triage/labels.py`; `vesper triage batch train 1`
(and dev 1, calibration 1); label in session (not through Gemini or Groq), hand-correct;
`vesper triage train`; repeat by batches until the dev learning curve flattens and every rarest
class reaches 50; then `--install`; score the held-out split once, at the end.

### 4.9 Read-only search and metadata: arXiv, Hugging Face, GitHub (deliverable 8)

*Code: `capabilities/tools/lookup.py`, specs `arxiv_search`, `hf_search`, `hf_model_info`,
`gh_search_repos`, `gh_repo_info`, `verify/checks/lookup.py` (`listing_holds`,
`record_is_the_one_asked`), `core/parameters.py` (sources `query_in_request`,
`repo_id_in_request`; `named_in_request`), `capabilities/spec.py` (`intent.needs`, display
`results`), `core/resolver.py` (the needs gate), `cli/request.py` (the `results` display).
Fixtures `tests/fixtures/lookup/` (synthetic, in each API's format). Tests:
`test_tool_lookup.py`.*

- **The owner's wish list placed these in Phase 3** (plan §33, rev 4; the Batch 3 instruction
  to build each wish when its phase arrives). Read-only TOOLs, NETWORK, `AUTO`, NORMAL-only. No
  account and no key. Downloads and clones stay Phase 4 jobs.
- **Every fetch through `web.get`**: the whole address through the egress gate on every hop,
  public addresses only, 2 MB cap, no cookies, a User-Agent with no contact. **And the typed
  words are checked before they become an address** (`_check_words`): turning a query into
  search terms would otherwise split an email into innocent-looking pieces (found by a test).
  The `huggingface_hub` client is not used (its own HTTP stack would bypass the gate).
- `hf.model_info` reports **weight formats** (safetensors, pickle `.bin/.pt/.ckpt`, gguf,
  onnx): the admission gate's first question. GitHub's unauthenticated limit (about ten
  searches a minute) comes back as a sentence, not a stack trace.
- **Checks**: a listing is well formed, no longer than asked, every link on the source's own
  host; a metadata record is **the one asked for** (a renamed repository fails loudly rather
  than answering for another name).
- **`intent.needs`** (new, general): a capability is offered only when the request names what
  a words-only parameter reads (`repo_id_in_request`, `url_in_request`). `gh.repo_info` and
  `hf.model_info` need an `owner/name`.

**Golden set v11** (120 entries; `documents/golden-set-phase-1.md`): nine dispatch entries,
`neg-29` (a clone), `neg-30` (a download), `neg-31` (a how-to), `fss-01` (a search of my own
documents that mentions arXiv). **The first run found two real false dispatches**: "clone the
flask repository from github" → `gh.repo_info` (0.827) and "how do I publish my model on
hugging face" → `hf.model_info` (0.857). Fixed by `intent.needs` (a named-thing lookup is not
offered without a name), not by thresholds. It also found my own anti-example carrying a content
word ("github **notes**" pushing down "note taking apps"), `arxiv.search` taking a local search
that mentions arXiv (0.844; MULTI_STEP, so nothing ran), and three phrasings under the floor.
Fixes (all **after seeing the run**, recorded in the specs): the anti-example reworded,
local-search anti-examples and more phrasings on `arxiv.search`, two more examples on
`hf.model_info`. `fss-01` stays a **known miss**: `fs.search` reaches only 0.754 on it, short of
a dispatch whatever else changes. Result: **false dispatch 0.0%, route accuracy 86.7%
(104/120), 0 model misroutes, 0 wrong decisions**; exit 0.

**Live** (scratch home, 5 runs each through the executor, 3 s apart): **25/25 verified**;
p50 / slowest: `arxiv.search` 1,780 / 3,167 ms, `hf.search` 2,148 / 2,302,
`hf.model_info` 2,160 / 2,213, `gh.search_repos` 1,828 / 2,764, `gh.repo_info` 1,975 / 2,089.
**Known over-ask**: "search github for markdown to pdf **converters**" asks first, because the
side-effect rules read "converters" as converting files (their designed over-classification;
the safety rules were not changed).

### 4.10 `project.scaffold_docs`: an ACTION step inside a composite (deliverable 10a)

*Code: `core/composite.py` (ACTION steps), `core/orchestrator.py` (`confirm_step`,
`_action_steps`, `side_effect_detail.step_gates`), `safety/confirm.py` (`decide(step_actions=)`),
`capabilities/tools/code.py` (`outline`), `capabilities/models/project_docs.py`,
`capabilities/actions/create.py` (`plan_write_files`, `write_files`),
`capabilities/actions/filesystem.py` (`FilePlan.left_alone`), `verify/checks/authoring.py`
(`project_docs_are_grounded`), `verify/checks/actions.py` (`written_files_match_request`). Specs
`code_outline`, `model_compose_project_docs`, `fs_write_files`, `project_scaffold_docs`. Tests:
`test_project_scaffold_docs.py` (33).*

**Decisions made in this session under the owner's delegation** ("if there are any decisions
need to make, do it by yourself to make vesper the best"), each recorded in the specs:

- **An ACTION step inside a composite** (the design the first session left for the owner): the
  runner plans it read-only once the steps before it have run, shows the **exact changes**
  through the same gate (`decide` + `settle`), and applies exactly that plan through the undo
  journal **under the request's own trace id**, so `vesper undo` of the request reverses it.
  No journal, trace id or confirmation: REFUSED before anything runs. A plan that cannot be
  made: FAILED before asking. A no: the request ends `declined`, nothing is changed, and the
  task resumes at that step. The upfront gate is told there is an ACTION step and says the
  files are asked about later, instead of "nothing of yours changes". Every step answer is in
  `side_effect_detail.step_gates`. `--yes` covers a CONFIRM step, never an ALWAYS_CONFIRM one.
- **Privacy**: the first session's handover wrote "limit it to repositories the owner confirms
  are public" as the owner's answer; it was an option I had offered, not an answer, and is
  corrected here. The decision: **no source code leaves at all**. The model sees an
  **outline** (`code.outline`: file paths, top-level Python names and signatures, first
  docstring lines, the project's name and description, the README's opening; the same skip
  rules and redactor as `code.context_bundle`, so `.env` and credential files are never read),
  the gate shows exactly that as what leaves, CONFIRM upfront, NORMAL ceiling. That makes it
  safe for private projects without a public/private list to maintain.
- **Writes new files only** (`fs.write_files`: `.md .txt .rst`, plain names in the one folder,
  at most 10). A document that already exists is **left alone and listed**, never overwritten
  (an existing README is the common case: the other two are still written).
- **The folder is the working directory** (source `working_directory`, as for
  `code.context_bundle`). Not a guessed path: the mid-chain gate shows every full path before
  anything is written, and every write is undoable.
- **Why a model** (plan §35): prose explaining a codebase is generation. Everything around it is
  deterministic: the outline is a tool, the files are written by an ACTION, and the check
  `project_docs_are_grounded` refuses a document that names a file the project does not have
  (repairable: the model is told which). Output is `<<<FILE name>>> ... <<<END>>>` blocks, not
  JSON, because long markdown inside JSON strings is where small models break escaping.
- `intent.mood: instruction` (writing into a project is an instruction's job); the three steps
  are step-only; trigger for an explicit "create/generate/write/make ... skills.md".

**Live** (scratch home, the real front door `vesper --yes "create skills.md for this project"`,
five public packages copied out of `.venv` as projects: send2trash, platformdirs, keyring,
httpx, trafilatura; 25 s apart). **The first run found two real faults**, both fixed before
the numbers below:

| | First run (prompt `project-docs-1`) | After the fixes (`project-docs-2`) |
|---|---|---|
| Executed and verified | **2 of 5** | **5 of 5** |
| Repaired / escalated | 5 of 5 repaired, 3 escalated | **0 / 0** (one model call each) |
| End to end (request row) | 25.5 and 28.1 s where it worked | p50 15.5 s, slowest 16.7 s |
| Steps | | outline 161-510 ms, draft 12.9-16.2 s, write 60-92 ms |
| Cited paths not in the real file tree (independent re-check) | | **0 of 233** |

1. **The grounding check was too strict**: writers name files by their last parts (`_urls.py`
   for `httpx/_urls.py`), and the check called real files invented. Every run was sent back to
   repair a correct document. Fix: a cited path is known if it is in the outline or is the
   **tail of a path that is** (`is_known`); a name that ends no path still fails (tests for
   both). The prompt also asks for paths as the file list writes them (`project-docs-2`).
2. **The outline could not fit rung 2**: at 60,000 characters (the first limit) plus 3,500
   output tokens, Groq's free tier refused the escalation outright (HTTP 413, 10,310 tokens
   against an 8,000-a-minute limit) or rate-limited it (429). Fix: a 16,000-character budget
   (`MAX_OUTLINE_CHARS`): the About section and file list first, symbols fill the rest, and
   the outline says how many it left out (tested on a 1,441-symbol project).

The re-check reads each document's cited paths against the project's **real** file tree, not
the outline the check used. One `skills.md` was read by me for quality (keyring's: where things
live, the backend class hierarchy, what to check before changing code; every claim traceable to
the outline). **Not measured**: on the owner's own projects (the real store is untouched), and
the known miss `psd-01` below.

**Golden set v12** (126 entries; `documents/golden-set-phase-1.md`): three dispatch entries,
`neg-32` (explain what this repository does → model), `neg-33` (advice on a README → model),
`neg-34` (update the readme → wish: an edit must never reach a composite that only writes new
files). Written before the run, nothing changed after it. **False dispatch 0.0%**, route
accuracy 85.7% (108/126), 0 wrong decisions, the v11 entries unchanged. **Known miss `psd-01`**:
"generate a readme and an architecture doc for this repo" scores 0.833, but "generate" opens a
request for text in the mood reader, so a model answers without seeing the repository. Safe, but
weaker; the fix belongs in the mood reader, with its own measurement.

### 4.11 `notes.compose`: teaching mode (deliverable 10b)

*Code: `capabilities/models/teaching.py` (`extract`, `TeachPaper`, `citation_problems`),
`verify/checks/authoring.py` (`notes_cite_the_paper`), `core/composite.py` (`produces:
[name=field]`), `core/parameters.py` and `capabilities/spec.py` (`paper_in_request` as an
`intent.needs` source), `capabilities/tools/paper.py` (file names at most 40 characters),
`core/executor.py` (each provider call's check in its trace row). Specs `model_teach_paper`,
`notes_compose`, `paper_fetch` 1.1.0. Tests: `test_notes_compose.py` (25), a stand-in
`paper.fetch` in `executor_tools.fake_paper` (no network in tests).*

"make study notes from arXiv 1512.03385" → `paper.fetch` (the paper, split into sections) →
`model.teach_paper` (step-only MODEL: *In short*, *Key findings*, *Techniques*, *Limitations*,
*Glossary*; **every bullet cites a section** as `[§ Title]`) → `docx.create_from_markdown` (a
Word document in the run folder; `--out` copies it, undoably). The *In short* paragraph is
printed at once, so a question about a paper gets its answer on screen too.

**Decisions** (owner's delegation, recorded in the specs):

- **A matching magnet, gated three ways**: `intent.needs: [paper]` (offered only when the
  request names a paper: an arXiv id or address, or a PDF's address; `paper_in_request` joins
  the words-only needs sources, read by `_papers_in` in `parameters.py`, so the resolver
  imports nothing new), anti-examples for every neighbour, and a trigger only for an
  instruction naming the artifact ("make/write/give me ... notes / a study guide ... arXiv",
  "teach me ... arXiv").
- **What leaves is an extract**, not the paper: each section's opening sentences, a share of
  a 19,000-character budget in proportion to the section's length (at least 350 characters
  each), so prompt plus notes fit the smallest rung (Groq's 8,000 tokens a minute, learned in
  4.10). Extractive, so it cannot invent (model-tiering §6). **Any line the egress gate rates
  above NORMAL is left out** and counted: author emails are on most first pages, and the gate
  would otherwise refuse the whole call. The notes end with how much of the paper they were
  written from.
- **The check** (`notes_cite_the_paper`, repairable): every claim cites a section, and every
  cited section exists (case, numbering and spacing ignored; a section's own number, `§ 4.1`,
  counts). It does **not** prove a claim is in the section it cites: that is Phase 5's
  groundedness model (NLI), and the notes say so ("check the claims that matter").
- **`paper.fetch` 1.1.0**: `intent.mood: instruction` (a question about a paper wants its
  content: offered both, the resolver saw two strong fits in two domains and nothing ran), its
  trigger no longer fires on a request for notes (two firing triggers are a bug in the specs),
  and file names are at most 40 characters (below).
- **`produces: [name=field]`** (general, `core/composite.py`): two steps may both call their
  file `artifact`; the fetched paper is bound as `paper_text=artifact`.
- AUTO, like `deck.compose`: nothing of the person's changes, and what leaves is a public
  paper's reference and extract.

**Live** (scratch home, `vesper "make study notes from arXiv <id>"`, five public papers: ResNet
1512.03385, the Transformer 1706.03762, RAG 2005.11401, chain-of-thought 2201.11903, Bahdanau
attention 1409.0473; 25 s apart). **Three faults found and fixed before the final run**:

1. **Windows' 260-character path limit**: inside a composite the run folder is nested under the
   task's, and a long title as the PDF's name broke 3 of 5 fetches on the scratch home ("could
   not write the paper"). `paper.fetch` names are now at most 40 characters. On the real home
   the path is ~170 characters, so this would have been rare there, and baffling.
2. **A repair's reason was not in the trace**: the cascade kept each output's check verdict
   (`VerifiedResult.checks`) but the executor never wrote it, so 2 repairs could not be
   explained afterwards (an invariant-1 gap from deliverable 2). Each provider call's row now
   holds `params_json.check` ("pass" or the reason, at most 300 characters), tested.
3. **Citations by section number** (`§ 4.1` for "4.1. ImageNet Classification") were refused,
   costing a repair on 2 of 5 papers; the number of a real section now counts, and a number
   that is no section still fails (tested both ways).

| Final run (after the fixes) | |
|---|---|
| Executed and verified | **5 of 5** |
| Repairs / escalations | 1 repair (an uncited claim written as "[§ Not stated ...]": a fair catch), 0 escalations; 1 failover (Gemini's 10 s first-word timeout; Groq wrote those notes, so the extract fits rung 2) |
| End to end (request row) | p50 **9.7 s**, slowest 15.8 s; fetch 0.8-1.2 s, notes 6.2-14.2 s, document 0.35-0.42 s |
| Extract | 10-39% of each paper's text (17-39 sections); 0-8 contact lines left out |
| Citations (independent re-check against each fetched paper) | **49, all naming a real section** |

One set of notes was read for quality (Bahdanau et al.: the attention mechanism, the
bidirectional encoder, the BLEU comparison with Moses, long-sentence behaviour, each with its
section). **Not measured**: whether each claim is true of its section (Phase 5), and papers
with no text layer (refused by `paper.fetch`, OCR is Phase 4).

**Golden set v13** (134 entries; `documents/golden-set-phase-1.md`): four dispatch entries
(`ntc-01..04`, including a question about a paper), four negatives (`neg-35` no paper named →
model, `neg-36` download a paper → `paper.fetch`, `neg-37` a search → `arxiv.search`, `neg-38`
notes about a meeting → model). The first run found `ntc-04` going MULTI_STEP (the mood fix
above, made **after seeing the run**). Result: **false dispatch 0.0%**, route accuracy 85.8%
(115/134), 0 wrong decisions; `neg-38` asks (0.772 for `deck.compose`, a weakness it already
had).

### 4.12 The Phase 3 audit (2026-09-27), and `doc.compose`

The owner asked for all of Phase 3 to be checked and made right. The audit read every Phase 3
module against the plan's Phase 3 table and against its own claims, then fixed what it found.
Each fix has a test; the live runs are on a scratch home only.

**Faults found and fixed:**

| # | Where | Fault | Fix |
|---|---|---|---|
| 1 | `core/executor.py` (MODEL), `core/orchestrator.py` (extraction rows) | Only the *accepted* output was charged: a repaired or escalated call's rejected outputs were billed by the provider and never counted, and a call where nothing passed recorded $0. Free today, but the first paid model would have under-counted spend and under-protected the budget | `run_verified` keeps every output (`VerifiedResult.outputs`); cost (`governor.verified_cost`) and tokens (`VerifiedResult.tokens()`) are summed over all of them |
| 2 | `core/governor.py`, `core/model_runtime.py` | The governor budgeted one call, but a verified call can make two on the same provider (the answer, then a repair carrying the rejected answer), so the per-request cap could be overrun by a repair | `check(..., calls_per_provider=)`; `ModelRuntime` budgets `REPAIRS + 1` calls, each repair's input bounded with the rejected answer and the reason |
| 3 | `core/composite.py` | A no at a mid-chain confirmation wrote its refusal into `error`, so failure metrics would have counted declines (migration 4: `error` holds real failures only) | `error` is empty for `DECLINED`; the outcome says declined |
| 4 | `core/composite.py` | The request row of a composite said `repaired = false` and `escalated = false` even when its model step repaired or escalated (those happen inside the cascade, not as attempts) | Both read each step's model record; `escalation_reason` names the step |
| 5 | `core/orchestrator.py` | The extractor's provider-call rows lacked the check verdict (fixed for MODEL steps in 4.11, missed here), so an extraction repair could not be explained | `cascade.attempts_with_checks`, one helper for both |
| 6 | `core/extractor.py` | A number was "written in the request" by substring, so a model's `1` passed on "10" or "report1" | A number must stand on its own; tested |
| 7 | `verify/checks/authoring.py` (`docx_matches_its_markdown`, Phase 1) | pandoc's smart typography turns `'` into `’`, `--` into a dash; the check compared headings literally, so **every heading with an apostrophe failed**, in `docx.create_from_markdown` and every composite that uses it. Found by `doc.compose`'s live run ("Our Team's Sales") | Both sides mapped to one plain form; tested with quotes, dashes and an ellipsis |
| 8 | `docx.create_from_markdown` (Phase 1) | "how do I add a table of contents to a word document" dispatched it at 0.845: a false dispatch, found by golden v14's new negative | `intent.mood: not_question` (below), 1.1.0 |
| 9 | Docs | CLAUDE.md said only `fs.organise` declares `mood: instruction`; the starter-twelve table described #11 and #12 as planned, not as built; `orchestrator.py`'s docstring said "Phase 0 subset"; the router's table omitted MULTI_STEP; the shadow docstring claimed level NONE only | Corrected |

**`intent.mood: not_question`** (new, general, `core/resolver.py`): offered unless every
clause of the request is a question. `instruction` was tried first on `docx.create_from_markdown`
and was too blunt: that tool's own requests refer to text already written ("make a docx out of
the notes above", "create a word file with these headings and this table"), which the mood
reader rightly reads as requests for text, and two golden entries were lost (`mdocx-04`, and
`wtx-02` fell from a clarification to a model answer). `not_question` keeps them and still
refuses the how-to.

**`doc.compose`: the missing Office composite.** The plan's Phase 3 table lists "Office
composites (a model writes the markdown, a tool writes the file)"; only the slides one existed.
"write a report on X as a Word document" → `model.compose_document` (step-only MODEL, prompt
`document-2`; `document_draft_is_usable`: a title, 2-10 sections, at least 150 words, the
topic's own words; repairable) → `docx.create_from_markdown`. Decisions (owner's delegation):

- **Offered only when the words name Word or `.docx`**: `intent.needs: [target_format]`, with
  `format_in_request` now a words-only needs source (a file the request names is its source,
  not the format asked for: "summarise report.docx" does not ask for a Word document). "write
  me an essay about X" stays a model's text answer.
- **Never invents the person's own facts**: the model cannot see their files or data, so where
  a topic needs them ("our team's sales last quarter") it writes `[to fill in: ...]`, counted
  in `placeholders` and shown with the result. Prompt `document-2` limits the mark to the
  reader's own facts; an uncertain public detail is left out.
- Two triggers (format first, or topic first and "as a word document" last); the topic reader
  now drops a trailing "as a word document / as a powerpoint", which also helps `deck.compose`.
- `produces` and the Markdown clean-up (`capabilities/models/markdown.py`: `unfence`,
  `spaced`) are shared with `notes.compose`.

**Live** (scratch home, the front door, 25 s apart): the first run found fault 7 and the
topic-first phrasing one hundredth under a direct dispatch (fixed by the second trigger), and
placeholders used for public facts the model was unsure of (prompt `document-2`). Final: **6 of
6 verified**, 0 repairs, 0 escalations (Gemini's first-word timeout twice, Groq answered: a
failover); the report on "our team's sales last quarter" came back with **9 placeholders and
no invented money or percentage figures**; end to end p50 10.5 s, slowest 15.3 s.

**Golden set v14** (140 entries): `dcw-01..03`, `neg-39` (an essay, no format named → model),
`neg-40` (a conversion → `doc.convert`), `neg-41` (a how-to about Word → model). The first run
found fault 8 (a false dispatch that predates this work); after the fix and the live run's
second trigger: **false dispatch 0.0%**, routing 87.1% (122/140), route accuracy 86.4%
(121/140), 0 wrong decisions.

**Re-measured after the audit**: the extraction slice live, three runs, **10/10 with 0 wrong
values each** (after the stricter number rule).

**Checked and found sound**: the cost governor's bounds and period, the circuit breaker, the
cascade's failover and escalation, the propensity policy and shadow runner (thread safety,
spend, never a side effect), the router's rules, the answer cache (eligibility re-checked
before every hit, false hits disqualify their source), the admission gate's sign test (9-14
over 23 gives p = 0.895, as `vesper models --results` prints), the triage heads' temperature
scaling and ECE, and the search tools' egress (words checked before they become an address).

### 4.13 The second Phase 3 audit (2026-09-27, on `phase-4`)

**How.** Every line of the plan's Phase 3 table checked against the code; every Phase 3 module
read (`governor`, `cascade`, `providers`, `policy`, `shadow`, `router`, `extractor`,
`model_registry`, `model_runtime`, `composite`, `memory/cache`, `triage/*`, `tools/lookup`, the
five MODEL handlers, the Phase 3 CLI commands); and **every Phase 3 feature run live again** on a
scratch home with today's pinned models, because a retired or changed free model is the one
failure no unit test can see.

**Live, 2026-09-27 (scratch home, public topics, free tiers, $0.00):** the model route answered
(first word 1.1-1.2 s); arXiv, Hugging Face info, GitHub search and repository info verified;
`deck.compose` (7 slides, 5.2 s), `doc.compose` (654 words, 3 placeholders, 9.3 s),
`notes.compose` (6 headings, 9.7 s) and `project.scaffold_docs` (2 new files, the existing README
left alone, 29.8 s) all verified; the extraction slice **10/10, 0 wrong values**; `vesper cost`,
`cache`, `models`, `models --results`, `compare --history` and `triage pool` all ran. Two things
looked wrong and were not: an identical question asked again at once was answered afresh, not
from the cache, which is the re-ask rule working (an immediate repeat means the answer did not
do); and every search tool returned results but one (below).

**Found and fixed** (tests in `test_phase3_audit.py`, 17):

| # | Defect | Fix |
|---|---|---|
| 1 | A provider that failed **after accepting** a call (HTTP 200: a stream that broke, a timeout mid-answer, an answer of hidden reasoning only) had generated and billed tokens; vesper charged it $0, in the streamed, verified and shadow paths alike. Harmless on free tiers; an under-count on the first paid rung | `ProviderError.billed` and `Attempt.billed` (set once the provider answered 200); `governor.costs_by_model` charges such a call at its estimate (an upper bound: a broken stream rarely reports usage); every model row's cost is the sum |
| 2 | The extractor accepted **any enum member**, even one the request never names: a choice made by the model, not a value read (latent: no opted-in property is an enum today) | A member must also be written in the request, as a word (`power_point` matches "power point") |
| 3 | The per-request cap and the month were checked **per provider**, so a request that fails over or escalates could spend nearly twice the $0.15 cap across two paid rungs (latent: no paid rung) | `Governor.check` budgets cumulatively in the order providers may be tried; a rung that could take the request over is refused, and the reason says what the rungs before it may already have spent |
| 4 | A streamed answer sent **no `max_tokens`**, so the governor's 2,048-token output bound was not enforced: on a paid provider the estimate was not an upper bound (latent) | `run_cascade(..., paid_max_tokens=)` sends the bound to paid providers only; free tiers are sent nothing, so their answers are unchanged |
| 5 | **`hf.search` found nothing** for "search hugging face for sentence embedding models": the Hub matches model *names*, and no id contains "models" (found live) | `hf.search` 1.1.0 drops words that only name what is searched ("model(s)", "hugging face", fillers), then backs off one word at a time (at most 3 more searches) and says in `matched` which words the results match. Live: 3 results for that query |
| 6 | **`vesper cost` "by model"** listed `model.compose_slides@1.0.0` and the other model steps as models: their rows record the capability as `executed`, so spend could not be attributed to the model paid (found live) | Every model row stores `cost_detail.by_model` (`governor.by_model_detail`); `vesper cost` groups by it, rows from before fall back to `executed`; a row paid to two models keeps its tokens in the totals rather than guessing a split |
| - | Hardening: the cache's false-hit exclusion (`id NOT IN (subquery)`) would exclude **every** answer if the subquery ever returned a NULL | The subquery keeps only rows that name their source |

**Checked and sound** (no change): the seven triage heads (five learned and calibrated, saved as
JSON; sensitivity and side effects stay rules; `needs_capability` is the resolver's decision), the
hash split before any text is read; propensity on every routed decision (resolver, router, cache
1.0; the model choice multiplied in); shadows (governor and breaker on the request thread, never a
side effect); the router's table; the cache's volatile and salient-token rules; the registry and
the admission gate (exact ids, sign test, recommends only); the composite runner (whole-plan
validation, resume with staleness, ACTION steps planned, confirmed and journalled mid-chain); the
teaching extract (gated lines left out, every claim cited); costs counted once per call (a
composite's parent row carries none of its steps' cost).

**Numbers at the audit's commit:** suite 2,383 passed, 4 skipped, 1 failed: the stage-4 timing
test, under full-suite load on battery (it passed run alone straight after; nothing under
`safety/` changed; never loosened). `vesper eval` unchanged (golden v18: 162 entries, routing
84.6%, false dispatch 0.0%, route accuracy 84.0%, 0 wrong). `vesper capabilities check`: 38
specs valid (`hf.search` now 1.1.0).

**Still open, as before** (section 10 and 9a): the admission gate needs 20 `vesper compare`
picks; the triage heads need the owner's labelling session; drafting from the owner's own work
waits for Phase 5's corpus; `notes.compose` does not prove a claim is *in* its section (Phase 5
NLI); `psd-01` stays a known miss until the mood reader is measured again.

## 5. Mistakes made in Phase 3, and the guard each now has

| # | Mistake | Guard |
|---|---|---|
| 1 | The first shadow runner called the governor and the circuit breaker from its background thread; both read the trace store, which is single-thread, so every background shadow would have failed | Caught in review before any test ran: the checks moved to the request thread; `test_a_background_shadow_never_touches_the_store_from_its_thread` |
| 2 | Randomised front doors (exploration, shadow sampling) would have made existing CLI tests fail 5% of the time | `tests/conftest.py` autouse fixture: deterministic unless a test opts in |
| 3 | Edited `cli/request.py` through a Python string in a shell heredoc: four `\n` escapes became real line breaks inside string literals (the exact failure the Phase 2 record warns about) | Found by a control-character and literal scan straight after; fixed with the Edit tool. Rule restated: **anything with a backslash is written with the Edit or Write tool** |
| 5 | The first semantic tier used sqlite-vec KNN over every trace vector: ~30 ms, six times stage 2's budget, most of it imported history the cache can never serve | Caught by the budget test written with it; in-memory index of eligible answers, re-checked in the store before serving |
| 6 | The first cache design copied the served answer into the hit's row, so the text would have survived `vesper forget` of its source | Caught in review before any test ran; the row holds the hash and a reference only; a test forgets the source |
| 7 | Backslashes in a Python string again (a Windows path in a document edit became a vertical-tab character) | The edit's own assertion refused it before anything was written; the path was edited with the Edit tool |
| 8 | Two more heredoc edit scripts failed on shell quoting before running | Larger edits now go through a script file written with the Write tool |
| 9 | Grounding a model's value as "in the request's words" alone: the whole request passes that test, so a file could have been written holding the request itself | Found by repeating the live extraction measurement (the first run was clean); three structural rules and a test per rule; the live measure is now repeated, not run once |
| 10 | A search handler turned the query into terms before any check, so an email's pieces could have left without the gate seeing an email | Found by a test; the typed words pass the gate first (`_check_words`) |
| 11 | Two metadata lookups were offered for requests that named nothing to look up (a clone, a how-to): false dispatches in golden v11's first run | `intent.needs`, a general rule, not a threshold |
| 12 | `project_docs_are_grounded` first required a cited path to be written in full, so a real file named by its last parts (`_urls.py`) counted as invented: 3 of 5 live runs failed correct documents | Found by the first live run on real packages; a path is known if it ends a path in the outline (`is_known`), tested both ways; live measurement repeated |
| 13 | The outline's first size limit (60,000 characters) could never fit rung 2: Groq's free tier refuses more than 8,000 tokens a minute, so every escalation failed | Found by the same run; a 16,000-character budget sized to the smallest rung, symbols last and counted |
| 14 | Python `write_text` in edit scripts wrote CRLF line endings into five files; and a Windows path (`.venv\Scripts\vesper.exe`) inside a Python string became `\S` and a vertical tab, three times | Caught by git's line-ending warning and by each script's own assertion before it wrote anything; files restored byte for byte; backslash edits through the Edit tool, script edits read and write bytes |
| 15 | Nested composite run folders plus a 60-character paper name broke Windows' 260-character path limit on 3 of 5 live fetches | Found by the live run; names at most 40 characters; the real home's paths are shorter still |
| 16 | The executor dropped each model output's check verdict, so a repair could not be explained from the trace (since deliverable 2) | Found when the live run's repairs could not be explained; `params_json.check` on every provider-call row, tested |
| 17 | A model call's cost counted only the accepted output, and the governor budgeted one call where a verified call may make two (since deliverables 2 and 7) | Found by the audit; every output counted, repairs budgeted, tests with a paid-priced provider |
| 18 | `docx_matches_its_markdown` compared headings literally, so pandoc's curly apostrophe failed every heading with one (since Phase 1) | Found by `doc.compose`'s live run; typography-insensitive comparison, tested |
| 19 | The first audit counted a verified call's rejected outputs but not a call that failed *after* its provider accepted it, budgeted each rung alone, and trusted an output bound that a streamed answer never sent: three ways the first paid rung would under-count (all latent on free tiers) | Found by the second audit reading the whole model path, not the part being changed; `test_phase3_audit.py` pins each. Lesson: a budget's promise ("never under-count") is checked against every path money can leave by, not only the one being built |
| 20 | Two defects only a live run could show: a search that silently returned nothing for an ordinary query, and a cost report naming capabilities as models | Found by re-running every Phase 3 feature live; the audit now includes a live pass, and so should the next |
| 4 | `run_request` already had a local `answer` (the confirmation gate's reply); the model answer reused the name and broke 36 tests | Renamed `model_answer`; the suite caught it before commit |

## 6. Built, but waiting for data

| Thing | Waiting for |
|---|---|
| The degraded mode ever firing | A paid provider (none configured, by decision) |
| ~~The admission gate saying anything but `insufficient`~~ | **Done 2026-09-27**: 23 picks; the gate rejects gpt-oss-120b for rung 1 (section 9a item 3) |
| A live false-hit rate for the answer cache | Cache hits in real use (`vesper cache`) |
| Any real triage number | The owner's labelling session (section 4.8) |

## 7. Deliberately not built in Phase 3

| Thing | Why |
|---|---|
| A paid frontier tier | Owner's decision 2026-09-26: free models only until escalation data says otherwise |
| `budget_ledger` table | One ledger: spend is read from the traces (section 4.1) |
| Governor `ASK` hard-stop | Nothing on the model path asks about money yet; `LOCAL_ONLY` and `REFUSE` cover the need |
| Output-length predictor | A GBT on traces; there are too few model traces to train it. The bound is `max_tokens` |

## 8. Commands added in Phase 3

```powershell
.venv\Scripts\vesper.exe "what is a b-tree"      # no tool does it: a model answers (the router)
.venv\Scripts\vesper.exe "make me a presentation about the water cycle"   # deck.compose
.venv\Scripts\vesper.exe "search github for note taking apps"             # read-only search
.venv\Scripts\vesper.exe "create skills.md for this project"   # in a code project: new README, ARCHITECTURE, skills.md
.venv\Scripts\vesper.exe "make study notes from arXiv 1706.03762"   # teaching notes, each claim citing a section
.venv\Scripts\vesper.exe "write a report on time zones as a word document"   # doc.compose
.venv\Scripts\vesper.exe compare --history --last 10   # past comparisons: question, both answers, who wrote which, your pick
.venv\Scripts\vesper.exe eval --live-extraction  # also score the extractor live (free tier)
.venv\Scripts\vesper.exe triage pool             # the labelling pool, totals only (owner)
.venv\Scripts\vesper.exe cost            # model spend this budget month, against the budget
.venv\Scripts\vesper.exe cache           # answer-cache hits, and the false hits beside them
.venv\Scripts\vesper.exe --fresh "..."   # ask a model again instead of reusing an earlier answer
```

## 9a. What only the owner can do next

1. **Decide whether to merge `phase-3`** (it is based on `main`; nothing to reconcile). Running
   it the first time applies trace-store migrations 6-9 to the real store (new columns and
   indexes, nothing rewritten); the recovery file should be current before that.
2. **Phase 2's exit is still open**: the daily-use window is 2026-09-28 to 2026-10-11, judged on
   2026-10-12 (`vesper usage --since 2026-09-28 --by-capability`). From this branch, questions
   typed to `vesper` are answered by a model, which counts as use.
3. ~~Make 20 `vesper compare` picks~~ **Done by the owner (2026-09-27): 23 blind comparisons.**
   `gemini-3.5-flash-lite` preferred 14 times, `gpt-oss-120b` 9, no ties. The admission gate
   **rejects** moving gpt-oss-120b to rung 1 (it does not beat flash-lite: one-sided p = 0.895).
   Flash-lite's own lead is not significant either (p = 0.20), so the evidence says "no
   measurable difference in quality, the incumbent stays". The order is unchanged: flash-lite
   answers first, gpt-oss-120b takes the failovers and escalations. One thing worth knowing: in
   those comparisons gpt-oss-120b's median answer took **6.0 s, half flash-lite's 12.1 s**; the
   gate does not promote on speed alone, but if speed matters more to you than a 14-9 lean, that
   is a pin change you can make in `core/provider_config.py` (the gate only recommends). The
   registry's evidence notes now cite these picks. More picks sharpen it; `vesper models
   --results` recomputes it every time.
4. **The triage labelling session** (section 4.8's list): `vesper triage pool`, agree or change
   the label vocabulary, label batches in session (never through Gemini or Groq), `vesper triage
   train`, stop when the learning curve flattens.
5. ~~Say whether to add a paid frontier tier~~ **Answered 2026-09-27: free models only for now**
   (Gemini `gemini-3.5-flash-lite`, then Groq `openai/gpt-oss-120b`); a frontier model may be
   added later, as a new rung with its `Pricing`, when the owner asks. Nothing is built for it
   until then (the governor and pricing are ready).
6. Optional: new extraction-slice entries (the current ten are after fitting), and new golden
   entries in your own words for the search tools and `deck.compose`.

## 10. What the next session builds

Every deliverable of the Phase 3 build list is done or deliberately deferred. What remains is
the **exit judgement**, which is the owner's (section 9a), and work that waits for evidence:

- **Drafting from the owner's own work** (plan §33 rev 4) is **deferred to Phase 5**: a draft
  "in my voice, from what I have written" needs the corpus and retrieval (Phase 5's exit), and
  without it a model would write generically while claiming otherwise. Never published by
  vesper (Category E).
- **The mood reader** reading "generate a readme for this repo" as a request for a file
  (`psd-01`): safety code, changed only with its own measurement.
- **Runs on the owner's own material** once this branch is in use: `project.scaffold_docs` on
  their projects, `notes.compose` on papers they read. Every live number so far is from a
  scratch home and public material.
- **Phase 5 groundedness**: `notes.compose` checks that each claim cites a real section, not
  that the section says it; an NLI check is the named next step.

## 9. Starting a new session from this file

> You are continuing **vesper** Phase 3 on branch `phase-3` (Windows 11, Python 3.12, `.venv`).
> Read, in order: `documents/phase-3-state-of-the-build.md` (this file: what is done, the
> owner's four Phase 3 decisions, what is next), `CLAUDE.md`, the `vesper-guardrails` skill,
> then the skill the routing table in `.claude/skills/README.md` names for the next
> deliverable. Verify the baseline yourself (`pytest`, `ruff check .`, `vesper capabilities
> check`, `vesper eval`) before changing anything, and continue with the first deliverable in
> section 1 not marked done (section 10 says what it needs, and what to ask the owner first;
> when every one is done or deferred, section 10 lists what waits for evidence).
> Section 1b is the state to reproduce; section 9a is what only the owner can do, so do not wait
> on it. Commit as `eswaroy <rangaeswar890@gmail.com>` with explicit paths
> only, never stage `capabilities_improvements.txt`, `cap's and their (commands)`, `run.txt` or
> `wakeupword/`, no `Co-Authored-By` trailer, and push `phase-3` after each deliverable.
