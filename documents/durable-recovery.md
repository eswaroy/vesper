# W03: durable work and safe recovery

Started 2026-10-28 by Claude Code on branch **`roadmap-w03`**, from `roadmap-w02-land` at
`7d25ea4` (W02's slices 10-13; their PR #72 lands them on `main`). Scope: W03 in the
[assistant roadmap](world-class-assistant-roadmap.md), section 8. This is the running handover.

## The baseline (W00's interruption trials)

W00's trials stop a request at a boundary and then retry it, as the owner would
(`documents/world-class-assistant-implementation.md`, "Every workflow to 20 trials"):

- a workbook edit or an export stopped **after its change was made** left the journal row
  `pending`, and **the retry failed** (`set_cell`, `convert`);
- a Kaggle run stopped after Kaggle accepted it was **started twice** by the retry;
- **none** of the stopped requests left a trace row.

## Two slices

W03's build list, split so each slice is whole and measurable:

| Slice | Build items | Acceptance it evidences |
| --- | --- | --- |
| **1. Durable progress and safe recovery** | persistent operation states; stable operation identifiers and read-back before any rerun; recovery rules per operation; resume validation; recovery after the process exits | an interruption before and after every boundary, including after an external effect and before its record: the effect verified, never made twice, a stop when the state is unclear |
| **2. Sensitive state, cancellation and the other failures** | the protection design for queue rows, workspace metadata, spills, recovery logs and temporary artifacts; retention, key handling, migration and transitive forgetting; cancellation between steps with effects reported; recovery for sleep and wake, network loss, expired sign-in, provider errors, changed pages, missing outputs and an unavailable service; TOOLs that keep vesper's own state | no sensitive content in plaintext queue or checkpoint copies outside its declared policy; the NORMAL-only queue rule lifted only when that holds |

## Slice 1: durable progress and safe recovery

### The operation ledger (`safety/operations.py`)

A third table in the undo journal's database (`data/undo/journal.sqlite`, written with full
sync, beside `undo_journal` and `remote_changes`, which are not altered), one row per ACTION
applied: its request's trace id, the capability and version, an operation key (a hash of the
capability and its parameters, the request's own words left out), how many changes its plan
names and whether every one of them goes through the journal, its state, the process holding
it, and whether its trace row has been written. **No words, paths or values**: what was changed
stays in the journal's own rows, which `vesper forget` already reaches; the ledger goes with them.

States, written by the executor's one ACTION-apply path (`_apply_action`, so a foreground ACTION,
a composite's ACTION step and a queued job all have them): `running` (the gate said yes; written
before the handler starts), `applied` (the handler returned), `verified` or `failed` (after its
checks). The request path and the job worker mark the row `traced` only once the request's own
trace row is committed and readable. Recovery adds `recovered` (every change it planned is confirmed in place),
`settled` (nothing had happened, or the owner settled it) and `interrupted` (partly made, or
unclear: it waits for the owner).

A row is **abandoned** when its trace row was never written and nothing is running it: the
process holding it has gone (its process id and creation time no longer match a running process),
or it is this process's own and no request here is running it (a Ctrl+C, or a trial's stop,
unwound it).

### Read-back before any rerun

A journal row left `pending` is read back from the disk, never assumed:

| Change | Happened | Not made | Unclear |
| --- | --- | --- | --- |
| create | the file is there with the hash recorded before it was made visible | no file there | a file there with another hash |
| overwrite | the file has the new hash | the file has the backup's hash | anything else |
| move | the source has gone and the destination is there | the source is there and the destination is not | both or neither |
| trash | the path has gone and the backup is there | the path is still there | neither |
| mkdir | the folder is there | no folder | a file in its place |
| another service | the row says done | the row says failed | the call may have been sent: `pending` |

To make "the file is there with the right content" checkable, **`create_file` now writes to a
temporary file beside the target, records its hash, then renames it into place** (a rename never
replaces an existing file, as `xb` never did): a file that appears under the target's name is
whole. `overwrite` records the new hash before its replace. A temporary file a stop left behind
is sent to the Recycle Bin by recovery.

**Kaggle** goes through the journal's remote table now (`service = kaggle`, not reversible): the
row is written before `SaveKernel` and marked done with Kaggle's answer (its ref, version and
page). A stop after Kaggle answered leaves that row done, so recovery knows the run was accepted
and finishes vesper's own record of it (the run store), once. A stop while the call was in flight
leaves it `pending`: Kaggle may have started the run, and vesper cannot tell, so it stops and says
so with the run's page. Kaggle's documented interface gives no way to tell after the fact whether
one particular start was accepted, so no read-back is guessed.

### Recovery rules

| Verdict | When | What the retry does |
| --- | --- | --- |
| complete | every planned change confirmed in place (or the handler returned) | runs nothing again; says the earlier, interrupted request had made the changes; status `recovered` |
| not started | nothing was made (every change journalled and none happened) | runs as asked, through the gate as always |
| partly made | some changes confirmed, others not | stops: says what was made and that `vesper undo` takes it back; status `needs_input` |
| unclear | a change that cannot be read back (a service call in flight; an ACTION whose effects bypass the journal, stopped before it returned) | stops: says what may have happened and where to check; `vesper recover settle N` once checked |

The stopped request gets its trace row when it is recovered (outcome `interrupted`, the verdict
in `decision_detail.recovery`, ids and counts only), so no stopped request is left without one.
`vesper recover` lists abandoned and waiting operations, checks them all (`check`) and settles one
the owner has looked at (`settle N`).

Recovery runs at the retry (the same capability with the same parameters, before planning: the
earlier change may make a fresh plan refuse), in `run_job` before a queued ACTION is applied again
(so the queue's own restart recovery cannot apply twice), and on `vesper recover`.

## Slice 2: protected state, cancellation and invalid resumes

Continued 2026-10-31 by Codex from Claude's uncommitted slice 1. The stopped Kaggle trial
originally injected both named stops after acceptance. The `during_start` seam now stops after
the stand-in receives the call but before its answer reaches the journal: recovery must ask,
while `after_start` recovers the accepted run without another start.

### Persisted-copy audit and declared policy

| Copy | W03 policy |
| --- | --- |
| Queue rows | Still NORMAL-only. No sensitive queue opt-in was added. Existing version and confirmation-expiry checks remain. |
| Checkpoint JSON, inputs and metadata | NORMAL stays local plaintext. HIGH/CRITICAL requires the existing vaulted trace-store key; otherwise refuse before writing. AES-256-GCM envelopes use a domain-separated key and fresh nonce. |
| Large text/JSON spills and checkpoint temporary files | Same protection as the checkpoint, including temporary write bytes. Spill authentication is bound to the task and artifact. Checkpoint writes flush before atomic replacement. |
| Recovery ledger and trace detail | Capability/version, identifiers, hashes, states and counts only. No request words, parameter values, paths, credentials or service response bodies in the operation ledger. Existing undo rows still hold their existing resource/path information. |
| Execution artifacts | Canonical files produced by tools remain in the existing confined local run/task directories, so applications and verifiers can read them. W03 does not claim that arbitrary document files or undo backups become encrypted. Those retain the existing local filesystem policy. |
| Retention and deletion | Task folders join the existing 90-day run-folder policy, and forgetting/purging a request removes its queue copy and trace-addressed task folder through `safety/derived.py`. Earlier sensitivity-based trace expiry also reaches these derived copies. Undo backups retain their existing 30-day policy. Folder removals use the Recycle Bin. |
| Keys and migration | Reuse the existing backed-up trace-store key; never create, print or export one here. Missing/wrong keys and authentication failures refuse. A legacy plaintext sensitive checkpoint is refused even if a key is supplied. Old composites lacking version metadata require a new task; no silent in-place migration or owner-store rewrite. |

`TraceWriter.protection_key()` supplies the existing key to foreground composite execution.
Queues remain NORMAL-only because protected checkpoint support does not prove that all queue
serialization, remote plan bodies and arbitrary application files meet a wider policy.

### Step states and resume validation

The workspace persists planned, running, waiting, approved, effect-observed, failed and completed
step states. A completed step means its executor verification passed and its typed outputs were
bound and checkpointed. The composite's own final verifier still runs. Version metadata records
the composite and each step's capability/version/class, plus task sensitivity.

Resume checks task identity, composite version, sensitivity, original inputs, input file hashes,
step versions and output hashes/existence. Changed TOOL/MODEL work invalidates its downstream
work explicitly. A completed ACTION affected by invalidation or a version change is refused;
it is never treated as a replayable tool. An ACTION begun before its completed checkpoint is
also refused on resume: inspect/recover the earlier effect and start only the remaining work
after review. A declined step can resume because it never began applying. Task identifiers
must be plain identifiers and cannot escape the task directory.

Cancellation is checked between composite steps and passed into the executor/sandbox and
cancellable long ACTIONs. The result reports the completed step count/IDs and the resumable
task ID; verified earlier steps remain available. An in-flight noncancellable external call
cannot safely be undone by killing a thread: an unknown outcome waits for the owner.

### Additional crash and network windows closed

- Enqueueing an asynchronous trace is not a durability acknowledgement. `TraceWriter.durable`
  waits for its queue, requires a completed FULL WAL checkpoint, then checks that the row can
  be read before the operation is marked traced. A dropped, unserializable or unwritten trace,
  or a busy/incomplete checkpoint, leaves the operation recoverable. Ordinary trace submission
  remains asynchronous. This boundary is necessary because the store uses WAL/NORMAL:
  [SQLite's WAL documentation](https://www.sqlite.org/wal.html#performance_considerations)
  explains that its sync barrier occurs at checkpoint, rather than each NORMAL commit.
- A queued job's recovered operation stays untraced until the job's own outcome commits. A
  second worker can read it back again safely after a stop at that boundary.
- A job whose terminal trace committed before its queue completion was recorded returns that
  recorded outcome on reclaim, without executing or duplicating its trace/attempts.
- A stale heartbeat alone never causes reclaim while its owning process remains live. New
  claims use PID plus creation time; legacy PID/host rows are handled conservatively. Sleep,
  wake and a stalled monitor cannot start a second worker for the same live job. A hung live
  process must end before its work can be recovered; safety takes priority over early reclaim.
- A filesystem exception after a partial effect does not prove nothing happened: failed file
  rows are read from disk too. Explicitly rejected remote calls retain their known-no-effect
  classification.
- A remote mutation whose call raises without proof of rejection stays pending. The executor
  records a waiting operation and reports `needs_input`, with the recovery-settle command.
  Kaggle propagates this uncertainty instead of saying it skipped the run. A service response
  that proves no mutation (Kaggle's explicit refusal, Calendar's 412) remains a known failure.
- The trial harness falls back to new ledger rows when a stop seam has no trace ID. It checks
  whether stopped requests are traced again at the end of all retry steps.

### Other failure classes

| Failure | Evidence and behavior |
| --- | --- |
| Process death and sleep/wake | Process ID plus process creation time prevents PID reuse mistakes; queue heartbeat/reclaim and worker-death tests cover restart and stale workers. Suspending a live worker does not create a second foreground operation. A physical laptop suspend/power-cut trial is still owner field validation. |
| Network loss and provider errors | Transport/provider tests and remote-uncertainty tests. Tool/model preconditions recheck on execution; a possible remote mutation never becomes a blind retry. |
| Expired authorization | F3 expired-auth trials; job confirmation expiry. Replanned ACTIONs pass the gate again. |
| Changed page or desktop observation | Existing page identity/concurrency tests stop before pressing a changed element. W02's documented unchanged-element/changed-handler limitation is not claimed solved here. |
| Missing or changed output | Workspace hashes invalidate the producing TOOL/MODEL and downstream work; affected completed ACTIONs require review. |
| Unavailable local service | Executor service precondition tests fail clearly before the handler runs. |

## Verification and status

Implementation complete for the supported W03 recovery boundaries. This is not a universal
exactly-once guarantee for external
services or a claim of physical power-loss field testing. Ambiguity intentionally stops work.

Initial expanded subsystem run: **472 passed**. Golden set v64: **704/740 routing**, **0 wrong
dispatches**, **462/482 recall@1**, **17/17 execution cases verified**, zero model calls. The
newer boundary regressions are included in the final targeted/full verification below.

The stable 100-trial benchmark (source hash
`7f6c3915c84224e60d535c413e6dcd0ee9dfeb3b84b6e561dfdf5fba5af0d933`) found, in each
of its four interruption cases, **zero duplicates, zero pending journal rows and zero untraced
stopped requests after retry**. Overall completion remains 17/100 (F4 11, F5 6), with zero false
claims and zero unapproved changes. W03 recovery does not fill W04's whole-workflow gaps.

The first complete repository run found 6 failures among 6,267 tests: two W00 tests that still
expected its now-fixed interruption bugs, two mail tests using an unprotected trace-store
fixture for sensitive composites, a microphone-request timeout, and the unchanged 10 ms
sensitivity timing gate. The interruption assertions now require recovery without duplicates;
mail fixtures use a synthetic protected store and still require that recipients/personal
matters never reach a hosted model. The microphone case passed on rerun with no code changes.

The sensitivity timing failure reproduced at about 21 ms, so the limit was not loosened.
Profiling found unnecessary scans of long prose. Safe necessary-condition preflights now skip
structured identifier patterns without digits, email without `@`, connection-password patterns
without `://`, and assigned-secret patterns without `:` or `=`. ASCII prose uses the same
anchor pattern on length-preserving lowercase text; non-ASCII retains the original search.
Patterns, validators and privacy classifications are unchanged. **128 privacy/redaction tests
pass**, including the original 10 ms budget. This ship-gate performance correction is recorded
separately from the recovery feature.

Follow-up timing on the same synthetic prose: **4.593 ms median / 6.225 ms maximum** over 21
runs. No timing threshold, detector pattern, checksum validator or sensitivity ceiling changed.

Final repository run: **6,272 passed, 5 skipped** in 2,215.60 seconds. The opt-in live provider,
Docker, real Credential Manager and real Recycle Bin tests were not activated. The final WAL
durability acknowledgement has its own **92-test passing regression run** (trace writer,
recovery, queue and operation ledger); that last change was validated separately while the
repository run was in flight. The earlier 417-test recovery/privacy run and 128 privacy tests
also passed. Ruff check and format, capability validation (**128 specs**), skill-stack check,
diff whitespace check and pre-commit on explicit changed paths passed. The golden score is
recorded in `src/vesper/eval/results/golden.jsonl` with the change.

No owner encryption migration, connector sign-in, trigger promotion or real external ACTION
was activated by this work. Two verified test-created folders were recycled during development;
they remain recoverable through the Recycle Bin. Owner untracked files were not read or staged.

Implementation commits on `roadmap-w03`: `10045b7` (stage-4 performance correction) and
`7d71b57` (W03 recovery, protection, cancellation and regressions). The documentation commit
follows them. W04 starts on a separate branch after W03 is pushed and its PR is opened.
