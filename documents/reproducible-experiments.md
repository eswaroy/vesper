# W11: reproducible experiments and validated coding delegation

Started 2026-11-06 from merged W10 (`origin/main` `114dde0`, PR #83).
Branch `roadmap-w11-experiments`. Status: implemented and verified; owner review remains.
Review: [PR #84](https://github.com/eswaroy/vesper/pull/84). The owner merges.

## Contract and implementation order

1. Validate immutable experiment manifests and capture code/data hashes, intended configuration,
   seed, exact Python/package requirements, evaluation protocol, metric direction/tolerance,
   comparison target, hardware and compute budget. Store provenance before adding dispatch.
2. Record submitted payload separately from intended configuration, then accept only bounded,
   owner-selected result receipts tied to that submission. Verify local artifact/checkpoint
   bytes; retain failures, negative results and runner-reported actual environment/hardware.
3. Compare only compatible runs. Name confounders and variability. A single observed delta is
   not an improvement claim. Produce pinned reproduction recipes and a bounded next proposal.
4. Add an approved Kaggle Python training harness with a wall-clock deadline, structured metric
   and checkpoint receipts, input hash checks and compatible checkpoint resume. Preserve W03
   uncertain-effect recovery, fresh quota checks and the existing completed/NaN alarms.
5. Capture an owner-selected coding acceptance plan separately from the agent's editable copy.
   Validate a frozen snapshot with trusted tests in the existing container sandbox. Bind the
   report to code, patch, base commit and test-plan hashes. Apply through the existing owner
   gate and journal only after applicable acceptance checks; reject stale evidence.
6. Add traced capabilities and owner commands; measure visible synthetic acceptance and golden
   before/after, test interruption/adverse cases and privacy/erasure, run required verification,
   review the diff, commit explicit paths, push and open a PR. The owner merges.

## Scope decisions

- No new model, provider or training of Vesper itself (W20). Rules and recorded evidence first.
- Remote compute is submitted only through the existing Kaggle session, confirmation gate and
  operation ledger. Registration, comparison, recipe generation and coding validation submit
  no training. A proposal never authorizes the next run or a publication/deployment/merge.
- Checkpoint execution uses an explicit cooperative Python-script contract. Existing notebook
  runs keep their behavior; arbitrary framework state is never guessed or unpickled locally.
- Remote outputs that Kaggle exposes only through signed storage URLs are not automatically
  downloaded: the existing network boundary remains. The owner selects a downloaded receipt
  and its artifacts. A runner receipt is evidence about that run, not a cryptographic remote
  attestation or proof of scientific validity.
- Coding validation starts with Python/pytest using the existing pinned container image and
  offline dependencies. Unsupported toolchains/dependencies report unavailable or failed acceptance.
  Nothing generated is run on the owner's host merely to obtain a test result.
- W00/W02 owner field gates remain open. No live account, training job or paid agent invocation
  is part of development verification without an explicit session instruction to perform it.

## Owner commands

These commands go through the same resolver, executor, verifier, privacy label and trace writer
as a typed request. Registering records inputs; it does not submit a job. Starting always shows
the selected run, deadline and account before spending quota. Paths below are examples: choose
your own existing files, never substitute an inferred path.

```text
vesper experiments register "D:/study/manifest.json"
vesper experiments start 1
vesper experiments record 1 "D:/study/downloaded/receipt.json"
vesper experiments compare 1,2,3 4,5,6
vesper experiments recipe 1
vesper experiments validate-code 2 --acceptance "D:/study/acceptance.json"
```

Equivalent requests: `start experiment 1`, `compare experiments 1,2,3 against 4,5,6`,
`reproduce experiment 1`, and `validate agent changes 2 using "D:/study/acceptance.json"`.
The grammar accepts one explicit operation. Missing ids, duplicated comparison ids, compound
requests and an unnamed path never authorize a guessed run. Recipe generation uses a composite:
`experiments.recipe_packet` reads the private store, then `experiments.write_recipe` writes a
JSON artifact in the ordinary reviewed-code sandbox. The resulting artifact follows the normal
`--out`/undo delivery path. Private composite checkpoints require the existing protected store
key; there is no plaintext downgrade when it is unavailable.

## Experiment manifest, version 1

```json
{
  "version": 1,
  "hypothesis": "Reducing the learning rate improves the fixed evaluation score",
  "source": "D:/study/train.py",
  "configuration": {"learning_rate": 0.01},
  "seed": 17,
  "datasets": [{
    "path": "D:/study/train.csv",
    "runtime_path": "/kaggle/input/my-pinned-data/train.csv",
    "version": "dataset-version-3"
  }],
  "environment": {"python": "3.12", "packages": {"numpy": "1.26.4"}},
  "hardware": "cpu",
  "budget_seconds": 600,
  "metric": {
    "name": "score", "direction": "max", "tolerance": 0.001,
    "practical_delta": 0.01, "protocol": "fixed-evaluation-v1", "units": "fraction"
  },
  "comparison_target": null,
  "change": "configuration.learning_rate"
}
```

Registration captures the original manifest fingerprint, exact source bytes and SHA-256,
repository HEAD when available (never an invented revision), data SHA-256/size/version/runtime
mounts, intended configuration, seed, environment, hardware, metric contract and budget. A
changed input requires a fresh record. The schema refuses unknown fields, nonfinite JSON,
version ranges, relative/network paths, symlinks, junctions and cloud placeholders. Limits:
1 MiB manifest, 2 MiB source, 1–16 datasets, 8 GiB per dataset, 32 KiB configuration, 50 package
pins, 32-bit seed, 1–21,600 seconds, and 500 retained experiment records. Dataset hashing reads
the selected bytes; large inputs are deliberately outside the always-run routing path.

The selected dataset must already be attached to the private Kaggle kernel with the declared
mount. Existing `kernel-metadata.json` supplies Kaggle dataset/kernel sources. W11 never uploads
an arbitrary local dataset or installs packages to make a run pass. The worker refuses a
different mount hash or Python/package version. It captures the actual Python patch version,
selected installed package versions and observed device separately from the intended settings.
Packages omitted from the manifest are not a complete dependency lock; pin all dependencies
relevant to your experiment. A framework is responsible for deterministic operations beyond
the Python RNG; record those choices in configuration and the evaluation protocol.

## Cooperative script and checkpoints

The approved remote script receives a `vesper` context. It can read `vesper.configuration`
and `vesper.seed`, call `vesper.metric("score", value)`, register a result or weight file with
`vesper.artifact(path)`, and persist finite structured state:

```python
step, state = vesper.resume_state()
counter = state.get("counter", 0)
for index in range(step, 10):
    counter += 1
    vesper.checkpoint(index + 1, {"counter": counter})
vesper.metric("score", counter / 10)
```

For real training, register model/optimizer files as hashed artifacts and put the framework's
explicit restore metadata in structured state. W11 verifies these files before returning the
checkpoint state; it does not deserialize Python pickle, guess optimizer state, or claim that
restoring a counter restores a whole model. Checkpoints retain identity, step, JSON state,
Python random state and registered artifact hashes. Keep the downloaded folder structure when
attaching these files to the next Kaggle run.

To resume, add this optional manifest field and register a new experiment:

```json
"resume": {
  "path": "D:/study/downloaded/checkpoint.json",
  "runtime_path": "/kaggle/input/previous-run/checkpoint.json",
  "parent": 1
}
```

The parent must have an imported failed/interrupted/timed-out receipt naming that checkpoint.
Code, data, configuration, seed, environment, hardware and metric identity must match. The new
record has its own approval and budget; it never silently continues spending the old budget.
The worker verifies mounted checkpoint bytes, identity and referenced artifact hashes before
returning state. A completed resumed receipt must say that the checkpoint was loaded.

The supervisor launches a separate Linux process group with a fixed argument list, inherits
stdout (preserving existing completion/NaN train-log signals), and stops that group at the
approved wall-clock deadline. It writes a timed-out receipt and retains the latest atomic
checkpoint. This bounds cooperative scripts and their normal descendants; it is not a security
sandbox against an intentionally escaping training program, nor does it cap Kaggle queue/startup
time. No sweep, subsequent experiment, paid service, publication or deployment is automatic.

## Submission, evidence and comparison

There are three distinct records:

- **Intended:** immutable local packet, before any network request.
- **Submitted:** nonce, exact payload hash, source trace, local Kaggle run id and provider
  version. A durable claim is written before the one `SaveKernel` call. Unknown outcomes stay
  uncertain and cannot be resubmitted automatically. W03 recovery can finish either local
  record after a confirmed remote response, including a stop between the two stores.
- **Observed:** one selected receipt tied to that nonce/identity/code/configuration/data/seed,
  plus finite metrics, actual environment/hardware, timing, failure type and artifact manifest.
  The import rehashes every selected artifact and refuses substitutions and path traversal.

The local experiment store follows the trace store's encryption choice. Its origin,
submission and result trace ids support erasure; comparison/resume ancestry is propagated to
derived traces. `forget` also removes descendant packets even after an interrupted trace write.
Content-free submission tombstones remain to prevent a delayed worker repeating an effect.
Neither forgetting nor retention deletes the owner's original manifests, data or downloads.

Source text is classified before it can be persisted, then checked again at submission.
Generated SHA-256/Git hashes and nonces can happen to contain digit sequences resembling an
identity number. Only already verified generated provenance values receive typed handling in
these checks; free text is checked independently, and credential-pattern/exact-vault checks
still examine the entire original payload. This changes no global detector or destination
ceiling, and sends no redacted substitute for private content.
On the wire, only computed hashes, nonces and file sizes use a digit-free spelling, restored
to their exact original values before the worker checks inputs or writes receipts. Source,
configuration and resource paths remain plain text. The ordinary HTTP privacy gate is unchanged
and still checks the complete outgoing body; this avoids accidental identity-number matches
inside computed provenance rather than bypassing that gate. Receipt and comparison checks also
preserve JSON types: a boolean cannot impersonate an integer configuration value.
The authenticated account prefix in Kaggle's routing fields is bound to the selected account,
as in the existing client, rather than classified as uploaded prose. The full vault-aware
content check still covers titles, source, configuration and remaining resource names, and
runs again immediately before submission. An account name appearing in free text is not exempt.

Receipt import verifies consistency of the selected evidence, **not independent remote
attestation**: an owner can edit a downloaded JSON receipt. Failed and negative results remain
visible. A receipt never becomes evidence that a hypothesis is scientifically true.

Comparison requires matching datasets/versions, metric units/protocol/direction/tolerance,
environment and requested/observed hardware; uniform code/configuration within each group;
exactly one declared changed code/configuration factor; and distinct matched seeds. Failed,
unobserved, missing-metric and unknown-device runs prevent an improvement claim. It reports
the signed paired mean, paired standard deviation, failures and confounders. At least three
matched seeds are required for the conservative paired lower bound (4.303 standard errors).
An improvement is supported only when that bound exceeds tolerance plus practical delta.
This assumes appropriate independent repeats and the declared protocol; it does not correct
selection bias, multiple hypothesis searches or an invalid evaluation dataset. A single delta,
negative result or wide variance produces a bounded next proposal, never an automatic job.

Reproduction recipes retain pinned inputs, producing-run evidence, tolerance and explicit
project-local command argument lists. They do not install, execute or promise deterministic
GPU kernels. A fresh run is separately registered, approved and compared to the recorded metric.

## Coding acceptance contract, version 1

Before delegating, commit owner-authored tests that express the intended behavior. Select them
in a separate JSON file:

```json
{
  "version": 1,
  "allowed_paths": ["src/*", "tests/*"],
  "tests": ["checks/test_acceptance.py"],
  "min_passed": 3,
  "timeout_s": 120,
  "constraints": ["Preserve the public API", "No new dependencies or network calls"]
}
```

`code.delegate` accepts this optional `acceptance` parameter through its typed contract. It
captures tests from the selected base commit, not the agent's editable test files, and adds the
owner's constraints to the agent's system context without rewriting the task. The original
agent tools, denied paths, hook/MCP restrictions and isolated clone remain in force. You can
also select an acceptance contract when validating a completed modern handoff. Tests must exist
at that handoff's base commit; a legacy handoff without recorded git-control provenance requires
fresh delegation. Agent completion is reported as pending acceptance and handed over for review.

Validation refuses changed git controls, nested repositories, links/junctions, paths outside
the allowed patterns, modified trusted tests, a changed kept patch, special files or oversized
copies (5,000 entries, 500 MiB total, 20 MiB per file). It stages an immutable candidate snapshot
whose files must exactly match the staged Git tree: ignored inputs that would not be applied
cannot contribute to a passing test result. The candidate and separate trusted test files
live in Vesper's owned agent folder. Only the pinned offline Docker
backend may execute it, with CPU/memory/deadline/network/filesystem limits and the existing audit
guard. No host fallback, dependency installation or project-defined pytest config/conftest/plugin
autoload is permitted. Unsupported dependencies fail rather than being silently installed.

A report records exact tree/patch/base/test-contract bindings, sandbox run id, enforcement and
passed/failed/skipped/collected counts. Exit 0 with zero tests or only skipped tests fails. A
passed report is required both when planning and applying changes, and is invalidated by later
edits or a changed acceptance contract. Applying still checks owner conflicts and uses the undo
journal; **every patch asks for fresh owner confirmation**, with no remembered approval. A
rejected patch leaves the owner's tree unchanged. Validation snapshots are inside the handoff's
owned folder, so its existing forget/purge cleanup reaches them.

Passing selected tests is bounded evidence of tested behavior. Arbitrary prose constraints
are instructions for the agent and reviewer, not a formal proof; path restrictions are enforced.
Tests inside one untrusted process cannot establish security against deliberately adversarial
test-result forgery. The container protects the host; owner diff review remains mandatory.

## Verification and references

`vesper eval --experiments --json` runs 20 visible synthetic cases through real request,
verification, confirmation and trace paths. Kaggle and container transports are stand-ins,
parent sockets are refused, stores are scratch, and the private recipe checkpoint is encrypted
with a synthetic test key. It covers approval/decline, changed inputs/quota, corrupt receipts,
resume, comparisons/variance/negative results, reproduction tolerance, untested/zero-test/
unavailable/stale agent work and rejected application. Focused tests also verify RNG restore,
cross-store recovery, transitive erasure and stale patch bindings. The W00 notebook trials keep
their historical unsupported comparison/resume results; they are not rewritten as W11 success.
Malformed numeric experiment comparisons remain instructions rather than falling through to a
model that cannot inspect those records. Ordinary experiment questions and advice remain text.

Context7 was unavailable in this agent session. The implementation uses the official
[pytest API reference](https://docs.pytest.org/en/stable/reference/reference.html) for the test
adapter and [PyTorch device-name reference](https://docs.pytorch.org/docs/2.15/generated/torch.cuda.get_device_name.html)
for optional hardware observation when the training script has already imported PyTorch.
No new model/provider, dependency or system-wide tool was installed.

Baseline: golden v70 **812/851**, zero false dispatches. W11 golden v71 **822/861**, zero false
dispatches; the ten new visible cases account for the increase in correct outcomes. The retained
v70 slice is the like-for-like regression comparison. The final golden command exited 0,
with zero new wrong decisions, route accuracy **815/861**, **23/23** verified executions,
and non-copied routing accuracy **95.2%** on 795 cases. Resolve p95 was **36.28 ms** on battery.

The frozen full suite passed **7,053 tests**, with **5 opt-in skips**, in 832.87s (0:13:52).
Final synthetic acceptance passed **20/20**, with zero untraced requests, unapproved compute
or changed owner-source fixtures. Evidence is in `src/vesper/eval/results/experiments-v1.json`
and `golden.jsonl`; source and test hashes stayed unchanged throughout the full run.

- Source SHA-256: `c522a9d875ec98bc4ee9796b30ee509a1a5704a00f74eb94a8032f050a4ca993`.
- Test SHA-256: `fdac2be7b18b99fdd621f4d035345b868df557cfdb64e30c64cd9642f48f5c97`.

Ruff lint/format, 163 capability contracts, the skill stack and explicit-file pre-commit
checks are required at handoff. Docker Desktop was stopped during the availability probe;
real container execution, live training and paid coding-agent quality were not exercised.

## Migration, rollback and continuation

`AgentStore` adds two JSON columns with empty defaults; old rows remain readable. Experiment
tables are additive and separate from existing Kaggle runs. `code.apply_agent_changes` moves to
2.0.0 because applying untested historical work is intentionally refused. Existing `kaggle.run`
and notebook behavior remain available, with an idempotent recovery extension for W11 metadata.

Rollback must not restore an apply path that bypasses acceptance. Disable W11 specs and leave
their data/tombstones intact, or revert the W11 implementation only with explicit owner review
of the resulting older safety posture. Do not drop stores, overwrite owner work, merge a PR,
sign in, enable alerts or launch training as a rollback convenience. W12 is a separate scope.
