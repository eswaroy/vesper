---
name: evaluation
description: The vesper measurement discipline — building and maintaining the golden set with a never-inspected held-out slice, the metric table and which metrics are asymmetric traps, the replay harness for offline policy comparison, capability smoke tests and DEGRADED health handling, and the measure-or-do-not-ship gate that every behavioural change passes. Load before claiming a change is an improvement, before merging anything that alters routing/thresholds/prompts/models, when building anything under eval/, and when asked "did that help?" or "is this better?".
---

# Evaluation

**Invariant 8: measure or do not ship.** No behavioural change lands without a golden-set number.

Public benchmarks are useless here. MMLU tells you nothing about whether the system handles *your* requests.

---

## 1. Golden set

- **200-400 real requests** sampled from your traces, **stratified** across capability classes and task types
- Reference outputs from the best available frontier model, **hand-corrected by you**
- Budget one full day. It is worth it
- **Versioned in git**
- Maintain a **held-out slice you never inspect**, to catch overfitting to the visible set

**Built in two stages** (plan Revision 2), because invariant 8 applies from the first routing decision:

| Stage | When | Size |
|---|---|---|
| Minimal | **Phase 1** | ~50 requests from bootstrap traces, hand-verified. `vesper eval` prints a score from week 5 |
| Full | Phase 6 | 200-400, stratified, with the held-out slice |

Never describe Phase 1-5 routing work as "correct" or "better" without the minimal set's number.

The held-out slice only works if you genuinely never look at it. Looking once converts it into training data permanently. If you need to debug against it, sample new traces instead and grow the set.

Re-sample the golden set when the task distribution shifts (new capabilities in daily use, a change in what you work on). A golden set from month 1 stops describing the system by month 6.

### As built (Phase 6, 2026-10-04)

- **The held-out slice is the owner's, never a session's** (`eval/holdout.py`, `vesper holdout`). About 100 real requests drawn from the trace store (seeded, stratified: live dispatched / model-routed / other, plus imported history; NORMAL only; never a visible entry), labelled by the owner at their terminal with vesper's decision hidden. The file `data/eval/held-out/held-out.json` holds trace ids and labels, no words; words come from the encrypted store at scoring time. **A session never reads that folder, never runs `vesper holdout label`, never looks up its trace ids.**
- **Sealed in code**: a sealed `GoldenSet` gives a sealed `EvalReport`; its only views are `sealed_summary()` and `format_sealed()` (rates, counts, wrong decisions by the kind of outcome expected). `format_report` refuses it. A held-out failure is answered by adding visible entries of that kind, never by looking.
- **The visible set is now a fixing set**: once the held-out slice exists, a wrong decision in the visible set may be fixed by a *structural* rule (trigger, anti-trigger, anti-example), never by copying the entry into a spec.
- **Copies are reported apart.** 66 of the 224 v27 entries are word for word some spec's example or anti-example (they score by memory). `vesper eval` prints "not copied from a spec" beside the headline; `tests/test_golden_copies.py` freezes the list so it only shrinks. Report both numbers.

---

## 2. Metrics

| Metric | Scope | Why |
|---|---|---|
| Capability recall@1 · **false-dispatch rate** | Resolution | **Wrong execution is worse than no match** |
| Parameter validity · slot F1 | Extraction | Invalid params equal failed execution |
| **End-to-end task success** | All | The only metric you feel day to day |
| **Daily invocations** | Usage | Leading indicator of abandonment, from Phase 2. Two falling weeks = stop feature work, fix latency and reliability |
| Cost per request · month-to-date | All | The optimisation target |
| Latency p50 / **p95** | All | p95 determines whether you keep using it |
| **Tool coverage %** | Flywheel A | Share of requests handled with **zero model calls**. **Headline number** |
| Gap closure rate | Flywheel A | Gaps detected -> capabilities shipped |
| Escalation rate by cluster | Flywheel B | Should decline **monotonically** on a fixed distribution |
| Cache hit rate · **false-hit rate** | Cache | Hit rate alone is a vanity metric |
| Verifier precision / recall | Verification | Everything downstream depends on it |
| Calibration error (ECE) | All probabilistic outputs | Thresholding uncalibrated scores is meaningless |
| **Undo rate** | Safety | A high undo rate means the confirmation gate is mis-tuned |
| Trigger precision | Ambient | Fired usefully vs fired noisily |

### The asymmetric traps — never report the naive version alone

| Naive metric | Report instead |
|---|---|
| Cache hit rate | Hit rate **and false-hit rate**. Serving a stale answer is much worse than missing a hit |
| Capability recall | Recall **and false-dispatch rate**. Executing the wrong capability can destroy a file |
| Accuracy on any gated head | Accuracy **and ECE** — the threshold is what ships, not the ranking |
| Cost saved | Cost saved **at fixed quality**, or it is meaningless |
| "It feels faster" | p50 **and p95**. p95 is what makes you abandon the system |

---

## 3. The decisive measurement — tool coverage %

Phase 6 exit criterion. **This is the strategic fork point of the entire project.**

Estimated 25-40% for a technical user with the starter twelve.

| Result | Consequence |
|---|---|
| **Above 40%** | Lean hard into Flywheel A and the capability factory. The model tier becomes a genuine fallback — and that is the more interesting research result |
| 15-40% | Balanced; run both flywheels as planned |
| **Below 15%** | Your mix is dominated by open-ended reasoning; the model tier stays central, and Flywheel B matters more than A |

Either answer redirects months of work. Measure it honestly — counting a cache hit on a model answer as "tool coverage" would flatter the number and misdirect the project.

**Measured (Phase 6, 2026-10-04, `vesper metrics`):** 14.4% of 236 live requests (typed 26.8%, spoken 7.8%), falling week by week; the owner's chat history by today's rules 2.3%. Below the 15% line. "Zero model calls" means none anywhere in the request's tree (the interpreter and extractor count; a capability that ran after one is `assisted`, not covered). Re-measure weekly with `vesper metrics --since <date> --record`; never judge the fork on a window of development and demos alone.

---

## 4. Replay harness

Re-run historical traces against a **candidate policy offline**, before deploying it.

```
vesper replay <id> --policy new_router
vesper replay --last 30d --policy new_router --compare current
```

This is how you evaluate a router change without risking live behaviour, and it is the mechanism behind the off-policy evaluation research direction.

- Replay is **read-only**: no side effects execute. Capabilities run at `FILESYSTEM_READ` level or are simulated from recorded outputs.
- For unbiased comparison you need logged propensities and exploration data — see `ml-training`. Replay without them tells you about the actions you took, not the ones you did not.
- Report the comparison on the golden set **and** on a recent trace window. They answer different questions: the golden set is stable, the trace window is current.

---

## 5. Capability health — capabilities rot silently

LibreOffice updates, a package breaks, Excel changes a COM interface, a path moves.

- Every capability declares a `smoke_test` with a committed fixture and assertions
- Weekly job (Sunday 02:00) runs all smoke tests
- Failure -> `status: DEGRADED`, **resolver excludes it**, notification with the error
- `vesper health` on demand; `vesper health --fix` reinstalls missing binaries where it can
- Runtime precondition failures also mark DEGRADED after **three consecutive** failures

Without this, the resolver confidently dispatches into a broken capability and you debug the router instead of the package.

**As built (Phase 6):** `capabilities/smoke.py` runs one (TOOLs through the `Executor` and sandbox; networked ones against a recorded answer inside the sandbox child; file ACTIONs on scratch copies, then undone; risky ACTIONs `plan_only`; MODEL `skip`; COMPOSITE follows its steps). `capabilities/health.py` keeps DEGRADED as a per-version mark in `data/health/status.json`; the registry applies it as a copy and the resolver answers it as UNAVAILABLE with why. Three *environment* failures in a row (a program, a service, a fixed path) set aside too; a bad input never does. `vesper health` (`--dry-run` changes nothing) and `health.weekly` run `capabilities/checkup.py`. Before trusting a new smoke declaration, run `vesper health --dry-run --only ID`.

---

## 6. Feedback capture

| Signal | Source |
|---|---|
| Explicit | A single keystroke for +1 / -1. Anything longer will not get used |
| Implicit | copied, re-asked, edited, reopened -> `implicit_signals` JSON |
| **Undo** | The strongest free negative label in the system |

Which implicit signals you can collect depends on the primary interface — CLI, tray, editor plugin. That is open question 3 in the plan, and it matters because **implicit feedback is the cheapest training data by an order of magnitude**.

**As built (2026-10-18, `core/feedback.py`):** the single keystroke exists on the page (`+`/`=` good, `-` bad in the empty box, only while nothing is being worked on or asked), beside the turn's buttons, `:good`/`:bad`, `vesper rate` and a few whole spoken words ("good answer", "thumbs down"; never a bare "great" or "right", which mean yes). Every rating keeps its channel (`implicit_signals.rated_via`) and time; `vesper metrics` counts them by channel. A spoken rating rates the conversation's newest request within ten minutes and never while a task runs. Shadow runs, the paired labels, are now countable too: every model answer's row records its draw (`decision_detail.shadow`), so shadows written can be compared with answers sampled. Never prompt the person to rate.

---

## 7. The ship gate

Before merging any change that alters routing, thresholds, prompts, models, chunking, or the cascade:

- [ ] Golden-set run, before and after, same commit of the golden set
- [ ] The headline metric for the affected subsystem reported, plus its asymmetric counterpart
- [ ] p50 **and p95** latency checked against the stage budget (invariant 5)
- [ ] Cost per request checked
- [ ] Result committed to `eval/` alongside the change — **versioned results in git**: `vesper eval --record --note "..."` appends one line to `src/vesper/eval/results/golden.jsonl` (append-only, content-free); commit it with the change. `vesper eval --history` reads it back
- [ ] If a probabilistic output changed: ECE reported and thresholds re-derived
- [ ] If the change touches safety classification: recall on CRITICAL / IRREVERSIBLE confirmed at ~1.0
- [ ] Held-out slice untouched (and `vesper eval` passing: it fails when the held-out slice has more wrong decisions than its last recorded run with the same hash)

**If a number is not available, say so explicitly rather than describing the change as an improvement.** "This should be faster" is a hypothesis; the harness turns it into a result. Being honest that a change is unmeasured is fine — calling an unmeasured change an improvement is not.

---

## 8. Longitudinal measurement (the research payload)

The research value depends on data you can only collect by being disciplined now:

- Escalation rate per cluster, over months, on a **fixed distribution**
- Tool coverage over time as Flywheel A closes gaps
- Gap detected -> capability shipped -> cost curve for that cluster
- Undo rate and trigger precision as autonomy dials promote

These require the trace store, the eval harness and the replay harness to exist and to be stable. **Build the unglamorous infrastructure first, or none of the interesting work is possible.**

---

## 8a. Phase 3: route accuracy (golden set v9)

From version 9 every golden entry the resolver should not dispatch names its **`route`**: `model` (a question or a request for text) or `wish` (an instruction nothing does: never a model). A dispatch entry's route is its capability's class. `vesper eval` prints **route accuracy** (the Phase 3 exit number) with its asymmetric counterpart, **"model answered wrongly"** (a model answering a tool's, an action's or the wish list's request: a regression), and "model's job unanswered" (sent to the wish list: counted, cautious). Asking to clarify stays cautious, never a regression. Scoring the router makes no model call: `core/router.decide_route` is rules. Results: `documents/golden-set-phase-1.md`, version 9.

**Answer cache (Phase 3):** `vesper cache` reports hits with the false-hit rate beside them (a hit then rated bad or re-asked); `vesper eval` gates on a synthetic measure of the staleness rules (`eval/cache.py`: every time-sensitive question refused, every number/quote/identifier look-alike pair told apart). Cache hits are `route = cache`, never counted as tool coverage.

## 9. Guardrails

- No behavioural change ships without a golden-set number
- Never inspect the held-out slice
- Never report a naive metric without its asymmetric counterpart
- Never report p50 without p95
- Never count cached model answers as tool coverage
- Replay is read-only and executes no side effects
- Eval results are versioned in git next to the change
- DEGRADED capabilities are excluded from resolution, not merely flagged
- No dashboards before the queries stabilise — `sqlite3` and a notebook
- An unmeasured change is described as unmeasured, never as an improvement
