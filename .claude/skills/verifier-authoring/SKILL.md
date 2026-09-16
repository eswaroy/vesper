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

```python
# verify/checks/files.py
from verify.dispatch import check

@check("page_count_matches_source")
def page_count_matches_source(result: dict, params: dict, workspace) -> CheckResult:
    """Deterministic. Returns PASS/FAIL plus a human-readable reason.
    Never raises for a normal failure — a raise means the check itself broke."""
    src = pdf_pages(params["source_path"])
    out = docx_pages(result["artifact"])
    if src != out:
        return CheckResult(False, f"page count {out} != source {src}",
                           score=0.0, repairable=True)
    return CheckResult(True, "page counts match", score=1.0)
```

Rules:

- **A check returns a result; it does not raise.** An exception from a check is a bug in the check, and is reported as such — never silently treated as a failure. Distinguishing "the output is wrong" from "the checker is broken" matters enormously when debugging.
- Every check carries a **reason string**. That string is fed verbatim into repair prompts and is what `vesper trace --explain` prints.
- `repairable` tells the cascade whether a retry with the reason attached has any chance. Format and syntax failures are repairable; "the source file was corrupt" is not.
- Checks are cheap. Budget 5ms-500ms for the whole bundle. A check that needs a model belongs in the learned tier, run only after deterministic checks pass.
- Deterministic checks run **first and in order**; the bundle short-circuits on the first hard failure.

`verifier_score` in the trace is the aggregate; `verifier_detail` is the JSON list of per-check results. Both are written every run, including successes — you need the pass distribution to calibrate anything.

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
