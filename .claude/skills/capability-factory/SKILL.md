---
name: capability-factory
description: Flywheel A in vesper — detecting capability gaps by clustering unmatched or expensively-handled traces, triaging each cluster to tool/action/model, generating capability code plus tests plus spec with a frontier model, validating in the sandbox against logged failing cases, the quarantine-to-review-to-promote flow with manifests and rollback, and the permanent boundary that the factory never writes core logic. Load before working under factory/, reviewing machine-generated code, promoting a generated capability, or building gap detection and composite mining.
---

# Capability factory (Flywheel A)

```
task arrives, no matching capability
            |
handled ad hoc by frontier model (slow, expensive)
            |
logged as a capability gap        (from Phase 2: the wish list, `vesper gaps`)
            |
gap detector clusters similar gaps  (Phase 7)
            |
cluster >= 3 occurrences
            |
CAPABILITY FACTORY: frontier writes code + tests + spec
            |
sandbox validation against the logged cases
            |
tests pass + YOU approve
            |
registered permanently
            |
that task class costs $0 and 200ms, forever
```

Phase 8. Exit criterion: a capability the system generated, tested and registered itself is in daily use.

---

## 1. Two permanent boundaries

> **Invariant 9: the factory generates capabilities, never core logic.** Nothing under `core/`, `safety/`, `verify/`, or `memory/` is ever machine-written. This boundary never moves.

> **Invariant 7: generated code is untrusted until sandboxed, tested, and human-approved.** Autonomous capability registration is on the banned list. *Generated code promoted to trusted without review is how you get a silent `rm -rf`.*

If a request would cross either boundary, say so and stop. These are not tunable.

---

## 2. Gap detection

**Input:** traces that were unmatched (`resolution_path: none`) or handled expensively (frontier tier, high cost, high latency).
**Output:** clusters ranked by **frequency x cost**, each triaged to a class.

- Arch: **HDBSCAN over trace embeddings** + a small model for naming and triage. HDBSCAN because it does not require choosing k and it leaves genuine one-offs as noise rather than forcing them into a cluster.
- Threshold: **>= 3 occurrences** before a cluster is actionable. Below that it is an anecdote.
- **Count occurrences as distinct conversations, not messages.** In the bootstrap analysis only 14 of 56 clusters spanned ≥ 3 conversations; the rest were follow-ups inside one conversation.
- **Prune far-from-centre members** (cosine < 0.60 to the cluster centroid). HDBSCAN attached unrelated points to a cluster in testing, inflating its conversation count and faking recurrence; its membership probability could not detect this. Implementation: `memory/bootstrap/analysis.py:_prune_outliers` — reuse it in Phase 7.
- **Naming must stay local** while history may be private: class-based TF-IDF keywords, not a hosted model. Content-free summaries for terminals and assistants; keywords and examples only in private reports under `data/reports/`.
- Evaluation is qualitative: **do the clusters name tasks you would actually want automated?** If they do not, the clustering is wrong, not your judgment.

```sql
CREATE TABLE gap_clusters (
  id TEXT PRIMARY KEY, label TEXT, trace_count INTEGER,
  total_cost_usd REAL, recommended_class TEXT,   -- TOOL | ACTION | MODEL
  status TEXT,                                    -- OPEN | IN_PROGRESS | CLOSED
  closed_by TEXT, closed_at REAL
);
```

### Triage — which flywheel handles this cluster

| Cluster property | Route to |
|---|---|
| Deterministic — same input gives same output | **A** (write a tool) |
| Needs a live application | **A** (write an action) |
| Needs judgment, varies with context, but narrow domain | **B** (distil a model — see `ml-training`) |
| Genuinely open-ended reasoning | **Neither** — stays on frontier |

Flywheel A closes faster (one generation vs 500 examples), costs less, and produces inspectable code. Prefer A whenever the cluster's properties allow it.

**Every new capability beyond the starter twelve needs a gap cluster id as its justification.** "I might want this" is not evidence.

**Until the detector exists, the wish list is the input.** `vesper gaps` (`memory/gaps.py`) already groups the requests no capability could do, from every front door, and marks which want a TOOL, an ACTION or a model and which are near misses that need an existing capability improved. The Phase 7 detector clusters the same rows (HDBSCAN, frequency times cost); the factory starts from the top of that ranking. The owner's placed wishes (voice, Hugging Face, GitHub, arXiv teaching, publishing) are in plan Revision 4 under their phases and are not factory work. Autonomous multi-site posting is Category E: never a capability.

---

## 3. Generation contract

The frontier model receives:

- The cluster label and **the actual logged request texts** in it
- The logged inputs/outputs from how those requests were handled ad hoc
- The CapabilitySpec meta-schema (see `capability-authoring`)
- The available library stack and existing capability ids (to avoid duplicating `doc.convert`)
- The banned-call list

It produces **three artifacts, always together**:

1. Handler code
2. `pytest` tests, including edge cases
3. The CapabilitySpec YAML, with verifier list and smoke_test

A generation missing any of the three is rejected without review. Code without tests and a spec is not a capability.

Output lands in `capabilities/generated/` with `status: QUARANTINED`. **Quarantined capabilities are never resolvable** — the registry excludes them from the match index entirely, not merely by score.

---

## 4. Sandbox validation

**Prerequisite:** the Docker sandbox backend, built in Phase 7 (plan Revision 2). It plugs into the existing contract in `src/vesper/safety/sandbox/` as a backend with `isolation = CONTAINER`; generated code is submitted with `trust=CodeTrust.UNTRUSTED` from `capabilities/generated/`, and `select_backend` already refuses to run it anywhere weaker. The pass-through runner used for hand-written tools is never acceptable for generated code. If the Docker backend does not exist yet, the factory does not run.

Runs before a human ever looks at it:

- Docker, **no network**, explicit input/output mount only
- Memory 2GB, CPU 2 cores, wall-clock 120s
- **Static scan for banned calls**: `eval`, `exec`, `compile`, `os.system`, `subprocess(shell=True)`, `socket`, network clients at import time, `__import__` with a computed name, `pickle.loads`, anything writing outside the mounted output path
- Generated tests must pass
- **Re-run against the logged cases from the gap cluster** — the actual requests that motivated it. This is the strongest available signal, and it is free.
- Mutation-score gate on the generated tests (the test generator's own metric). Tests that pass against a mutated implementation are not tests.

A capability that fails sandbox validation goes back for one regeneration attempt with the failure reason attached, then surfaces to you. It does not loop.

---

## 5. Human review checklist

Nothing is promoted without this. Read the code — all of it.

- [ ] Does it do what the cluster actually asked for, or something adjacent?
- [ ] Is it duplicating an existing capability? (`doc.convert` covers a lot)
- [ ] Is it the **lowest ladder tier** that works? (see `action-safety`)
- [ ] `side_effects` and `reversible` declared **honestly** — check against what the code does, not what the spec claims
- [ ] Undo record written before every mutation, if it mutates
- [ ] `send2trash`, not `os.remove`
- [ ] No banned calls; no network unless `requires_network: true` and justified
- [ ] No secrets inline; `requires_secrets` used instead
- [ ] Paths handled with `pathlib`; tested with spaces and non-ASCII
- [ ] Error handling raises `PreconditionError` / `CapabilityError`, never bare or silent
- [ ] Verifier list contains at least one real deterministic check
- [ ] `smoke_test` fixture committed
- [ ] Tests actually assert behaviour, not just "did not raise"
- [ ] `anti_examples` present for near neighbours

**ACTION-class generated code gets the strictest review in the project**, because ACTIONs never run in the sandbox at execution time.

---

## 6. Promotion

```
QUARANTINED -> sandbox validation passes -> human approval
   -> move out of generated/ -> register -> manifest -> re-embed registry
```

Every promotion writes a manifest:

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

- `reason` cites the **gap cluster id**. Traceability from trace to cluster to capability is the longitudinal research data.
- `eval_delta` comes from the golden set (see `evaluation`) — invariant 8 applies to generated capabilities too.
- `approved_by: user` is written by the approval flow, never by the generator.
- Keep the **last three versions**. `vesper rollback capability <id>` restores, re-embeds, and logs.
- Close the gap cluster: `status: CLOSED`, `closed_by` = capability id. **Gap closure rate** is a tracked metric.

---

## 7. Composite mining

The same flywheel, one level up: frequent-sequence mining over plan traces proposes COMPOSITE registration for chains occurring **>= 5 times**.

Promotion eliminates planning cost for that task class permanently. Composites go through the same review and manifest flow. See `orchestration`.

---

## 8. Proactive suggestions

*"You have done this three times — want a capability?"*

- Triggered by a cluster crossing the threshold, never unsolicited spam
- The suggestion shows the cluster's traces and the estimated saving
- Generation starts only on your yes

---

## 9. Guardrails

- The factory writes capabilities, **never** core logic — permanent
- **Never auto-promote.** Human review, every time
- Quarantined code is never resolvable and never runs outside the sandbox
- Generation produces code + tests + spec, or it is rejected
- Validate against the real logged cases from the cluster
- Banned-call scan before any execution
- Mutation-score gate on generated tests
- One regeneration attempt on failure, then surface — never loop
- Manifest with gap cluster id, eval delta, and explicit human approval
- Last three versions retained, rollback tested
- No capability beyond the starter twelve without a gap cluster backing it

---

## 10. As built (2026-10-18, branch `engineer-features`, feature 10; `documents/engineer-features.md` section 10)

- **The Docker backend** (`safety/sandbox/docker.py`, `KNOWN_BINARIES["docker"]`: Docker Desktop's own `docker.exe`): every limit a `docker run` flag (`--network none`, `--read-only`, read-only mounts for the code, inputs and `_child.py`, one writable output, a memory `/tmp`, `--memory`=`--memory-swap`, `--cpus`, `--pids-limit 256`, `--cap-drop ALL`, `no-new-privileges`, user 65534, `--log-driver none`), named and killed at the deadline (`docker kill`: killing the client leaves the container running). The image `vesper-sandbox:<hash>` is built once, offline, from `python:3.12-slim` pinned by digest with pytest and its packages copied from `.venv` (`vesper factory setup` pulls the base, asking first). `available()` is only asked for code that needs a container; reviewed code never asks Docker anything. Conftest's `never_a_real_docker` keeps tests off it; `VESPER_TEST_DOCKER=1` runs the live test.
- **The guard** (`_child.install_guard`, `SandboxRequest.confine_writes`): an audit hook refusing writes outside the run folder and a private temp folder, the network, programs and native code. On for factory code in the container **and after approval** (`core/executor.MADE_PACKAGE`). It is not a boundary against code written to escape it.
- **Where things live**: quarantine `data/factory/proposals/<id>/` (never on vesper's import path, never loaded by the registry); the store `data/factory/factory.sqlite` (encrypted with the trace key); approved code only in `capabilities/made/`, `capabilities/specs/made/`, `tests/made/`, `manifests/capabilities/` (`approve.ALLOWED_PLACES`, checked in code; invariant 9).
- **The detector** (`factory/gaps.py`): the wish list's instructions only (questions go to a model), HDBSCAN `min_samples=3` without the single-cluster option (measured: it merged the slice), a greedy fallback by centre (0.78, every pair 0.70) when HDBSCAN finds nothing, the 0.60 centre prune, conversations counted. Actionable = 3 conversations, TOOL by the side-effect rules' own signals (never NETWORK or ACTION), not a near miss (closest ≥ the floor, 0.76). `vesper eval --factory-gaps`.
- **What the model chooses** (`factory/generate.py`, prompt `factory-1`): words, names, types, code and tests. **What vesper decides** (`build_spec`): class TOOL, side effects from the inputs and outputs, AUTO, no network, a sandboxed handler under the guard, the checks, the cost. Standard library only from `scan.ALLOWED_IMPORTS`.
- **Typed only**: `vesper factory propose N` (shows what leaves, asks), `approve P` (the golden set with and without, then the id typed), `rollback ID`. In words only `factory.proposals` (counts and ids) and a rule reply to "teach yourself to ..." (the resolver offers nothing for those words).
