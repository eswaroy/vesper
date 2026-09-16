---
name: verifier-authoring
description: Build and extend the vesper verification engine — deterministic check bundles per execution class, the check function contract, the repair-then-escalate-then-surface cascade, sandboxed code verification, groundedness and learned quality scoring. Load before writing anything under verify/, before adding verifier entries to a capability spec, before touching escalation or repair logic, and whenever routing work is proposed for a capability class that has no verifier yet (invariant 2 blocks it).
---

# Verification

> **System quality is bounded by the verifier, not the router.**

Given a cheap `V(task, output) -> quality in [0,1]`:

| Capability | How V enables it |
|---|---|
| Routing | Try cheap, verify, escalate. **No prediction required** |
| Escalation | Low V is the trigger |
| Caching | V validates whether a cached result still applies |
| Self-improvement | V retroactively labels your entire history |
| Distillation | V filters frontier outputs into a clean training set |
| Router evaluation | V scores both paths offline, giving you the counterfactual |

Without V, all of those are guesswork calibrated against nothing.

**Invariant 2: build verification before routing.** If a capability class has no verifier, do not build routing logic for it. Say so and build the verifier first.

---

## 1. The first verifier is not a model

It is a **dispatcher of deterministic checks**. A model appears only where no deterministic check exists.

Deterministic tools are the easiest thing in the system to verify, which is a further argument for pushing work into them (see `model-tiering`).

**Never gate on a learned score where a deterministic check exists.** If a docx can be opened, opening it is the check — a quality model rating it 0.87 tells you nothing you need.

---

## 2. Check bundles by class

| Class | Checks |
|---|---|
| **TOOL** | Output exists - opens without error - schema conforms - invariants hold (page count, row count, non-empty) - idempotent where claimed |
| **ACTION** | Precondition to postcondition assertion - mtime changed - process running - **undo record written** |
| **MODEL structured** | JSON schema validity - required fields - type and range checks |
| **MODEL code** | Compiles - imports resolve - generated tests pass - no banned calls - runs in sandbox |
| **MODEL grounded** | Every claim entailed by retrieved context (NLI) - citations resolve to real spans |
| **MODEL open-ended** | Learned quality model - self-consistency (hosted/API tier only, k samples) |

---

## 3. Check function contract

Checks are small, named, pure, and registered once. Specs reference them by name.
**Built in Phase 1, step 2:** `src/vesper/verify/` — `contract.py` (the check
contract and registry), `dispatch.py` (bundle execution), `policy.py` (repair /
escalate / surface), `checks/` (the library).

```python
# src/vesper/verify/checks/files.py
from vesper.verify.contract import CheckContext, CheckResult, check

@check("page_count_matches_source")
def page_count_matches_source(result, params, context: CheckContext) -> CheckResult:
    """Deterministic. Returns pass/fail plus a human-readable reason.
    Never raises for a normal failure — a raise means the check itself broke."""
    source = pdf_pages(params["source_path"])
    produced = docx_pages(result["artifact"])
    if source != produced:
        return CheckResult.failed(
            f"page count {produced} != source {source}", repairable=True
        )
    return CheckResult.ok("page counts match")
```

The third argument is a `CheckContext`, carrying `spec` and (from step 6) `workspace`.
Use `context.file_outputs(result)` and `context.input_paths(params)` rather than
naming fields directly: they read the spec's schemas, so a check cannot silently
pass on a capability that called its output something other than `artifact`.
**A check that passes because it found nothing to look at is the worst kind of
vacuous check — one that looks like coverage.**

Rules:

- **A check returns a result; it does not raise.** An exception from a check is a bug in the check, and is reported as such — never silently treated as a failure. Distinguishing "the output is wrong" from "the checker is broken" matters enormously when debugging.
- Every check carries a **reason string**. That string is fed verbatim into repair prompts and is what `vesper trace --explain` prints.
- `repairable` tells the cascade whether a retry with the reason attached has any chance. Format and syntax failures are repairable; "the source file was corrupt" is not.
- Checks are cheap. Budget 5ms-500ms for the whole bundle. A check that needs a model belongs in the learned tier, run only after deterministic checks pass.
- Deterministic checks run **first and in order**; the bundle short-circuits on the first hard failure.

`verifier_score` in the trace is the aggregate; `verifier_detail` is the JSON list of per-check results. Both are written every run, including successes — you need the pass distribution to calibrate anything. `Verification.as_trace_fields()` returns exactly those two columns.

### Outcomes, and why BROKEN is not FAIL

`CheckOutcome` is `PASSED` / `FAILED` / `BROKEN` / `SKIPPED`. A bundle short-circuits on the first `FAILED` and marks the rest `SKIPPED`; a `BROKEN` check does **not** short-circuit, because the remaining checks still say something about the output.

- `Verification.passed` is true only when every check ran and passed. **An inconclusive verification is never a pass** — a false PASS poisons the distillation set, mislabels the success predictor and ships a broken result, while a false FAIL costs one escalation.
- A genuine `FAILED` outranks a `BROKEN` in the aggregate, because it is the outcome that says what to do next.
- An empty bundle aggregates to `BROKEN`, not `PASSED`. (The spec meta-schema already refuses an empty `verifier` list; this is the second line.)

### The check library so far

`file_exists` · `output_non_empty` · `output_newer_than_source` · `output_differs_from_source` · `output_matches_schema`. Each exists because of a specific silent failure: a converter that exits 0 and writes nothing, one that leaves last week's output in place, one that degrades into a copy, a handler that has drifted from its spec.

**A check lands in the same commit as the capability that needs it.** `docx_opens` and `page_count_matches_source` arrive with `doc.convert`, not before.

**Measured (2026-09-16), 2 MB source and 1.2 MB output, 200 runs:** the five-check bundle is **p50 0.48 ms, p95 0.70 ms** — well inside the 500 ms budget. `output_differs_from_source` compares sizes before hashing; without that fast path the same bundle was p50 5.85 ms, because SHA-256 over both files dominated everything else. When sizes do collide it hashes and costs ~6 ms per 3 MB, which is the right trade for catching a conversion that silently copied its input.

`vesper capabilities check` refuses a spec that names a check nothing registers, so a typo in a `verifier` list fails at startup rather than mid-request with the output already written to disk.

---

## 4. The failure cascade

```
verify fails
   -> REPAIR   (feed the specific failure reason back, retry same tier)
   -> ESCALATE (one tier up, see model-tiering)
   -> SURFACE  (to the user, with the diagnosis — never a bare error)
```

- **Repair with the specific reason** is cheap and works well for format and syntax failures. Cap at 2 attempts; a third is a signal, not a fix.
- **Escalate exactly one tier.** Jumping straight to frontier on any failure destroys the cost model and hides which tier was actually insufficient.
- **Surface with a diagnosis.** "doc.convert produced a 0-page docx; soffice exited 0 but the output is empty — LibreOffice may need a restart" is useful. "Error: verification failed" trains the user to stop using the system.
- A `PreconditionError` does **not** escalate. A higher tier will not make a missing file exist. Surface it immediately.
- Record `escalated`, `escalation_reason`, `repaired` in the trace every time — these train the repair-vs-escalate classifier for free.

Later: a GBT on failure-type features decides repair vs escalate directly. Until then, a rules table keyed on check name is correct and sufficient.

**Implemented as `verify.policy.next_action(verification, repairs_so_far=, can_escalate=)`**, returning `Decision(action, reason)` with `action` one of ACCEPT / REPAIR / ESCALATE / SURFACE. The rules:

| Situation | Action |
|---|---|
| Every check passed | ACCEPT |
| Any check BROKEN (and none FAILED) | **SURFACE** — our code failed, not the output; a stronger model cannot fix our bug |
| Every failure `repairable`, fewer than 2 repairs so far | REPAIR, with the reasons attached |
| Repairs exhausted, or any failure not `repairable` | ESCALATE one tier |
| Same, but `can_escalate=False` | SURFACE with the diagnosis |

`can_escalate` is False when nothing sits above the current tier, and for a privacy-CRITICAL request, which is never escalated off-machine. `repair_brief(verification)` is what goes back on a repair attempt: the check reasons **verbatim**, since paraphrasing them is how a repair loop starts fixing the wrong thing. Every decision's `reason` carries the underlying check text — a test enforces it, so no path can surface a bare error.

---

## 5. Sandbox for code verification

**Timing (plan Revision 2):** the sandbox *interface* exists from Phase 0 with a pass-through runner for hand-written tools; the Docker backend is built in Phase 7. **Until the Docker backend exists, generated or model-written code is not executed at all** — not on the host, not "just once to see".

**Implementation (built in Phase 0, Step 7):** `src/vesper/safety/sandbox/`.

| Use | How |
|---|---|
| Run capability code out of process | `run_in_sandbox(SandboxRequest(entrypoint, params, trust, inputs, output_dir, limits))` |
| Trust | `CodeTrust.REVIEWED` (hand-written, approved) or `CodeTrust.UNTRUSTED` (generated). Anything under a `generated` package is treated as untrusted regardless |
| Backend choice | `select_backend` picks the least-isolated backend that is isolated enough, or raises `SandboxRefusedError` **without executing anything** |
| Today's backend | `PassThroughBackend`: separate process, `-I`, minimal environment, allowlisted packages (`vesper.capabilities.` only), real timeout with process-tree kill. **Enforces timeout only** — not memory, CPU, network or filesystem — and every `SandboxResult.enforced` says so |
| Phase 7 | Add a Docker backend with `isolation = CONTAINER` to `default_backends()`; UNTRUSTED requests route to it automatically, callers do not change |

Measured: ~94 ms per pass-through call (37 ms is Python start-up). The child script must stay standard-library only (a test enforces it). Outcomes: `ok`, `raised` (including non-JSON return values), `timeout`, `crashed`.

Generated or model-written code is verified **only inside the sandbox**:

- Docker container, **no network**
- Only an explicit input/output mount
- Memory cap 2GB, CPU cap 2 cores, wall-clock timeout 120s
- Banned-call scan before execution: `eval`, `exec`, `compile`, `os.system`, `subprocess(shell=True)`, `socket`, `requests`/`httpx` at import time, `__import__` with a computed name, `pickle.loads`
- Generated tests must pass, and a **mutation score** gate applies (see `capability-factory`)

ACTIONs are never sandboxed — they need real system access. That is exactly why they get the strictest human review instead.

---

## 6. Learned verification — only where deterministic fails

| Model | Arch | Notes |
|---|---|---|
| Answer quality / reward | MiniLM or DeBERTa-small cross-encoder, **pairwise Bradley-Terry** | Pairwise is far more sample-efficient than absolute scoring. Trains on shadow-run pairs ranked in bulk by a frontier judge, plus your own rankings as gold |
| `would_escalation_help` head | Same backbone, separate head | **Matters more than the quality score.** The question is never "is this good" but "is the expected gain worth the cost" |
| Groundedness | DeBERTa fine-tuned from an MNLI checkpoint | Per-class F1. Every claim entailed by retrieved context; citations resolve to real spans |
| Self-consistency | k samples, pairwise agreement | **Hosted/API tier only** — k local samples do not fit the hardware budget |

All learned verifiers are **calibrated** before any threshold is applied to them. Raw scores are not probabilities. See `ml-training`.

---

## 7. Measuring the verifier itself

Everything downstream depends on the verifier, so it is measured like a first-class model:

- **Verifier precision and recall** against hand-labelled outcomes on the golden set
- A false PASS is far worse than a false FAIL: a false PASS poisons the distillation set, mislabels the success predictor, and ships a broken result. **Tune the threshold for high precision on PASS.**
- Track the pass-rate distribution per capability. A capability at 100% pass forever probably has a vacuous check bundle.

---

## 8. Guardrails

- No routing for a class with no verifier (invariant 2)
- Deterministic checks before learned checks, always
- A check never raises for a normal failure
- Every check returns a reason string, used verbatim in repair and in the explorer
- Repair capped at 2 attempts; escalate exactly one tier
- Preconditions do not escalate
- Never surface a bare error
- Generated code verified only in the sandbox, never on the host
- Calibrate every learned verifier before thresholding it
- Never let a learned score override a failed deterministic check
