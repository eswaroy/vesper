# Vesper assistant roadmap: implementation handover

Started: 2026-10-25 (Asia/Calcutta).
Roadmap: [world-class-assistant-roadmap.md](world-class-assistant-roadmap.md).
Continuation prompt: [claude-code-roadmap-continuation-prompt.md](claude-code-roadmap-continuation-prompt.md).

## Current checkpoint

**2026-11-08, this roadmap is paused by the owner.** W00-W13 and W16 are merged (`main` `2c46cd5`).
W14, W15, W17, W18, W19, W20 and W21 are paused; their sections of the roadmap stay as written, and
the W00 and W02 field gates stay open and remain the owner's to run. The work moved to
[knowledge-memory-loops-humanizer-plan.md](knowledge-memory-loops-humanizer-plan.md); its running
handover is [knowledge-memory-implementation.md](knowledge-memory-implementation.md). The owner
decides what resumes at P12.

### W16

**2026-11-08, W16 (implemented; synthetic evidence and two live checks):** W13
[PR #86](https://github.com/eswaroy/vesper/pull/86) is merged at `a31ed6d`. The owner asked for W16
next; W14 and W15 stay next in order. Branch `roadmap-w16-learning`, open as [PR #87](https://github.com/eswaroy/vesper/pull/87); the owner merges. Read
[learning.md](learning.md) first. Learning goals, practice, answers, progress, corrections,
proposed changes, plans, schedules (W07 repeating commitments) and explanations, for the owner's
four tracks (math for ML, Python/DSA, ML/LLM concepts, Telugu) and both kinds of material (their
own, cited; generated, said so). **No model makes or marks practice**: math generated and checked
exactly (`core/numbers`, recomputed by a second path), code run only in the Docker sandbox
(unchecked without it), concepts by a calibrated rubric (v3 fresh: 50/54 agree, 1 false credit,
reported; the marker not changed after it), Telugu from a bank the owner should review. Progress
rests on checked answers only; a recent wrong answer is "mixed", never mastery. The one model
step, an explanation, never carries an answer, a mark or progress (tested on its real request).
Acceptance 22/22; golden v74 872/911, 0 wrong; replay 0 of 420 change.

### Previous checkpoint: W13

**2026-11-08, W13 (implemented; synthetic and stand-in evidence only):** W12
[PR #85](https://github.com/eswaroy/vesper/pull/85) is merged at `ef17502`. Branch
`roadmap-w13-phone`, [PR #86](https://github.com/eswaroy/vesper/pull/86), merged at `a31ed6d`. Read [phone-continuity.md](phone-continuity.md) first. The
owner's idea, a task given from the phone while the laptop is away: a plugged-in laptop stays
reachable with its lid closed (`vesper remote stay on`, one Windows setting, restored exactly; held
awake only plugged in; slept if hot) and may start at sign-in (`vesper remote startup on`), both off
until typed. A phone stays **known** across restarts (a token hash, 30 days) and may then only hand
things in; **full** access is this run's only, by a pairing code or the phone's fingerprint (WebAuthn,
no library). With a fingerprint enrolled, a yes from the phone needs one for that question; what
always asks is still never from the phone. The capture inbox (encrypted, CRITICAL masked, shared
text kept as pasted, files sealed, voice transcribed and dropped) **runs nothing until Run**, then
the normal gate; Run claims once, a resent capture is one row. The phone's offline queue is sealed
by a non-extractable key and bounded. Notifications carry **no payload** through Google, through
W08's one policy. The event stream catches a phone up. Golden v73 844/883, 0 wrong; replay 0 of 420
change. **Not tried for real**: the owner's Tailscale on the phone, a closed lid, push delivery,
WebAuthn on Android, a real voice note: that gate is theirs.

### Previous checkpoint: W12

**2026-11-07, W12 (implemented; synthetic evidence only):** W11
[PR #84](https://github.com/eswaroy/vesper/pull/84) is merged at `2579a9b`. Branch
`roadmap-w12-voice`, open as [PR #85](https://github.com/eswaroy/vesper/pull/85); the owner merges. Read
[voice-languages.md](voice-languages.md) first. A spoken correction binds
to the one request it can belong to or changes nothing, and goes back through the gate. English and
Telugu (the owner's answer), Telugu off until `vesper voice language on te`: rules read it into
English, read back before anything runs; a word the rules cannot read means a fixed reply, **no model
and no egress** (the local model wrote fluent, wrong Telugu, 2 of 8 right). Technical vocabulary and
the owner's names improve hearing; `vesper voice report` measures the whole wait, `vesper voice
trial` the owner's own voice, keeping numbers only. Evidence and the competing-voice weakness:
that document's section 7. Interpreter skip and provider order were measured and left unchanged.
**Nothing was measured on the owner's voice or room**: that gate is theirs, beside W00/W02's.

### Previous checkpoint: W11

**2026-11-06, W11 (implemented and verified):** W10
[PR #83](https://github.com/eswaroy/vesper/pull/83) is merged at `114dde0`. The active branch is
`roadmap-w11-experiments`. Read [reproducible-experiments.md](reproducible-experiments.md) before
continuing: it records manifest/receipt/checkpoint and coding acceptance formats, commands,
limits, privacy, migration and rollback. New code captures immutable experiment inputs, approved
Kaggle submissions and observed evidence separately; resumes compatible cooperative scripts;
compares matched repeats conservatively; writes pinned reproduction recipes; and requires
current sandboxed owner-test acceptance plus fresh confirmation before applying coding-agent
changes. No new model/provider or dependency was added.

The final frozen full suite passed **7,053 tests**, with **5 opt-in skips**.
Full-path synthetic acceptance passed **20/20**, with zero untraced requests, unapproved
compute or changed owner-source fixtures. Source/test hashes match the checked-in acceptance
report. Golden v71 measured **822/861** versus W10 v70 **812/851**, both with zero false
dispatches; the ten new cases pass, with no retained-slice regression. Final golden exited 0
and verified **23/23** executions. Numeric record comparisons cannot fall back to invented
model evidence; ordinary experiment advice remains text. Do not
equate synthetic transports with a live training result or a real agent's scientific/code
quality. Docker Desktop was stopped at the availability probe, and the validator refuses host
fallback. No training, sign-in, activation, paid agent, publication or merge was performed.
W00/W02 owner field gates remain open. W12 is the next separately requested package.
W11 is open as [PR #84](https://github.com/eswaroy/vesper/pull/84); the owner merges.

### Previous checkpoint: W10

**2026-11-05, W10:** W09 [PR #82](https://github.com/eswaroy/vesper/pull/82) is merged; branch
`roadmap-w10-research` starts from `main` at `910c22e`. W10 is implemented and verified by
Claude Code. Two paths:

- **Questions whose answer changes** (`core/freshness.py`, on the model route before the
  stable-fact path, which is unchanged). News, prices, results, the latest research or release,
  and a current office holder are answered only from evidence dated inside a window: web search
  (news index) and arXiv newest first. Each sentence must be held by the excerpt it cites.
  Without current evidence, or offline, a rule says so, lists what was tried and any older or
  undated results, and calls no model.
- **Research briefs** (`research.brief`: discover, then project context, then compose, then a
  Word file; read by `core/briefwords`):
  - discovery is bounded: one arXiv and one OpenAlex search, each paper's own dates and version
    kept, duplicates merged, stale/undated/abstract-less/off-topic papers listed not used, and
    an unavailable source said;
  - the selected project's constraints and decisions are compared only when they bear on the
    topic, private ones withheld, never part of a search;
  - every finding is held by the abstract it cites (`core/evidence.supports`) or dropped;
  - disagreements cite two papers, vesper's inference is a section of its own, the next
    experiment has measurable acceptance criteria, and the sources and coverage are appended by
    rule.

Evidence:

- **Acceptance:** `vesper eval --research-briefs` **17/17**, covering every roadmap adverse case
  and the freshness path. Each of 4 guards removed fails its case.
- **Live:** **5/6** briefs held by their evidence on the free ladder. Live runs found the
  model's typography (bold labels, non-breaking hyphens) failing the checks; fixed, from 3/6.
- **Golden v70:** **812/851**, 0 wrong. `neg-323`/`neg-325` flipped to `research.brief`, and
  the `neg-350` expectation corrected (recorded).
- **Replay:** 0 of 472 decisions move.
- **Full suite:** 6,981 passed, 5 opt-in skips, 0 failed.

Contract, evidence, live numbers, limits and rollback:
[research-briefs.md](research-briefs.md). W11 is next. W00/W02 owner field gates remain open.

**2026-11-05, W09:** W08 [PR #81](https://github.com/eswaroy/vesper/pull/81) is merged; branch
`roadmap-w09-documents` starts from `main` at `feedf80`. W09 is implemented and verified by
Claude Code. It adds five read-only capabilities, read by one rule grammar
(`core/docwords.parse`). No model reads a file or produces a number.

- `calc.evaluate`: exact `Decimal` arithmetic, shares, unit conversions and stated rounding.
  There is no `eval`. Currency conversion, dimension mismatches and division by zero are
  refused.
- `xlsx.analyze`: one aggregation of a column, per group if asked. Every left-out row is named
  (empty, text, a number stored as text, a formula error, an uncalculated formula, a row below a
  blank row), along with duplicates. Mixed units get one answer each, and a partial answer is
  marked partial.
- `xlsx.reconcile`: rows keyed in both tables. It reports columns added and removed, rows only
  in one, each changed value, duplicate keys, and total differences.
- `doc.compare`: cited sections, figures that disagree beyond their rounding, placeholders, and
  which version is newer.
- `doc.check_report`: total rows and columns, shares adding to 100%, and text against tables
  and source data. Pictures and unmatched figures are listed as not checked.

Every source is hashed before and after. Macro files are refused, and findings workbooks hold
no formula. Each check recomputes by a second path.

Evidence:

- **Acceptance:** `vesper eval --documents` **18/18**, 0 sources changed, 0 untraced.
- **Mutation check:**
  - a wrong sum is stopped by its verifier;
  - a dropped contradiction or dropped total passes vesper's checks and is caught by the
    acceptance expectations. That limit is recorded.
- **Golden v69:** **801/839**, 0 wrong, false dispatch 0.0%. Every earlier entry decides as
  before. `neg-257` is flipped to `calc.evaluate`; `neg-346` is its replacement.
- **Replay:** 0 of the owner's last 472 decisions move to or from a W09 capability.
- **Found and fixed:**
  - a CSV "=" cell was read as a formula;
  - 55% + 44% was accepted as 100%;
  - an overflowing power crashed;
  - "1e400" came out as Infinity;
  - long decimals were read through floats and rounded;
  - huge results were padded with zeros;
  - an `xlsx.read` anti-trigger caught a sheet named "Totals".
- **Full suite:** 6,924 passed, 5 opt-in skips, 0 failed (one test asked a model "12 times 12";
  it now asks a non-arithmetic question, and a new test pins arithmetic to `calc.evaluate`).

Contract, evidence, measurements, limits and rollback:
[document-workflows.md](document-workflows.md). W10 is next. W00/W02 owner field gates remain
open.

**2026-11-05, W08:** W07 [PR #80](https://github.com/eswaroy/vesper/pull/80) is merged; branch
`roadmap-w08-attention` starts from `main` at `12de284`. Codex built the shared notification queue
and policy, owner controls and three disabled sources; Claude Code reviewed and completed it.
Every proactive notice now passes one policy:
- the trigger kill switch and the owner's pause;
- DST-correct quiet hours, focus, and fresh calendar focus;
- owner-typed urgency for three kinds only;
- shared caps, digest, snooze, and useful/too-frequent feedback;
- one notice per repeated signal;
- durable intents before display and receipts after.

Each notice shows what its source's rules already allowed, gate-checked again, wiped once
settled, never traced. Private channels show generic text only, and every notice ends with why
now, the next command and its age. Fixed on completion: the morning briefing was never given,
every notice had lost its words, voice was gone, two hubs raced in one process, stale notices
(a restored dataset, a reminder done or snoozed) were still delivered, and a snoozed reminder
could be swallowed by dedup.

Evidence: `vesper eval --attention` v2 **29/29**, 0 unwanted interruptions, 0 privacy breaches,
0 untraced, and each of 4 mutations fails its guard. Golden v68 **775/812**, 0 wrong, identical
to W07. Full suite **6,783 passed, 5 opt-in skips, 0 failed**. Contract, evidence, limits, activation and rollback:
[proactive-attention.md](proactive-attention.md). W09 is next. W00/W02 owner field gates remain
open.

**2026-11-03, W07:** W06 [PR #79](https://github.com/eswaroy/vesper/pull/79) is merged; branch
`roadmap-w07-commitments` starts from `main` at `ed8d671`. W07 is implemented and verified:
commitments with deadline, effort, priority, project, prerequisites (derived blocking, cycles
refused, only the intended work unblocked) and people waited on (linked to W06 reply watches,
never auto-completed); repeats with exactly one open occurrence, missed ones counted, exceptions,
DST-correct wall time; realistic plans in real free time with W05 keyed focus preferences, what
does not fit said with numbers, conflicts with a proposed move; booking only through
`commitments.book` at CONFIRM, re-checked against the calendar, undoable; candidates from mail
that are never obligations until accepted; snooze; explicit consequences when a linked reminder
closes; an off-by-default, local-only risk alarm. Rules only, no model. Visible acceptance
`vesper eval --commitments` **25/25**, 0 false completions, 0 unexpected calendar events, 0
untraced. Golden v68 **775/812**, 0 wrong dispatches (neg-105 flipped for recurrence, recorded);
replay of the owner's 30 days: 0 of 466 decisions differ from `main`. Full suite **6,730 passed, 5
opt-in skips, 0 failed**. Contract, evidence, limits, activation and rollback:
[commitments.md](commitments.md). W08 is next. W00/W02 owner field gates remain open.

**2026-11-03, W06:** W05 [PR #78](https://github.com/eswaroy/vesper/pull/78) is merged, and
`roadmap-w06-communications` starts from merged `main` at `dc73a4b`. W06's local/optional Google
contacts, recipient binding before generation, exact attachments, thread replies, explicit
waiting, stronger read-back and durable send claims are built. Visible acceptance: **19/19**
synthetic cases, zero false completions/unexpected sends/untraced requests, no generative calls.
Golden v67: **740/776**, zero wrong dispatches, **17/17** execution cases verified. W06's
implementation is complete and verified: **6,573 tests passed, 5 opt-in skips**, zero failures
in 599.19 seconds on unchanged source/tests.
[PR #79](https://github.com/eswaroy/vesper/pull/79) is open for owner review and merge. Commands, source
hashes, migration/rollback, supported formats and field-acceptance bounds are in
[communication-workflows.md](communication-workflows.md). W07 is the next implementation
package after W06 verification and review. W00/W02 owner field gates remain open.

The W05 checkpoint below is historical; its PR is now merged.

**2026-11-02, W05 continuation:** W04's acceptance follow-up was committed, pushed and merged
as [PR #77](https://github.com/eswaroy/vesper/pull/77), `main` at `a283686`. W05 is implemented
on `roadmap-w05-current-memory`: current scoped facts, explicit correction history, provenance,
expiry and inherited privacy, shared direct/routed model context, stale cache/conversation
invalidation and transitive forgetting. W05 is complete and open as
[PR #78](https://github.com/eswaroy/vesper/pull/78). Full suite: **6,509 passed, 5 opt-in skips,
0 failed** in 801.32 seconds on unchanged source/tests. Acceptance,
commands, verification and migration/rollback details are in [current-memory.md](current-memory.md).
Current-memory synthetic v1: 12/12 useful selections, no wrong/inapplicable selections or
intrusion on 8 controls, zero generative calls. Golden v66: 719/755 routing, 0 wrong dispatches,
17/17 executions verified. Focused groups passed, including 245 context/runtime cases and 321
stored-copy/maintenance cases. These do not measure organic daily performance. W00/W02's owner
field acceptance remains open; W06 contacts/communication is the next implementation package.

Updated 2026-10-25 (second session, Claude Code, Opus 5.5).

Continuation (2026-10-26): Codex resumed at `3cbfbb3` on `roadmap-w01-content` and left W02's
first browser execution-guard slice uncommitted. Claude Code reviewed it, mutation-checked it
and committed it on branch `roadmap-w02` (from `origin/main` at `4fb3440`, PR #61 merged), then
added three slices:

- a written address read as vesper reads one;
- a capability a model's reading chose asks before it sends, keeps or changes anything;
- the attack suite, `vesper eval --attacks`: 10 cases, 0 breached, 1 with that rule off.

The 100 trials were re-recorded on the clean commit as v10, identical to v9 by trial id. PR #62
merged at `79bad48`. On 2026-10-27, branch `roadmap-w02-provenance` added two slices:

- What the pasted words chose (after the first blank line) asks before it sends, keeps or
  changes anything. The attack catalogue is now v2 (13 cases, 0 breached; one breached before
  the rule).
- A confirmed move or Recycle Bin send of a file that changed since the plan is not made.

Then branch `roadmap-w02-live-target`: a step on a web page acts only on the element vesper saw,
compared by the extension's page script at the click. All seven slices are merged (PRs #62-#65,
`main` at `03ea54b`). Then branch `roadmap-w02-receipt` (from `03ea54b`): the activity receipt,
`vesper trace ID --receipt`, with the way back the gate now records at decision time. Then
`roadmap-w02-adversarial` (attack catalogue v3: documents and MCP tool metadata) and, stacked on
it, `roadmap-w02-connectors` (`vesper connectors`: what each connected account allows), then
`roadmap-w02-scope` (a task touches only what its confirmed plan names), then
`roadmap-w02-receipt-page` (the receipt on the page), then `roadmap-w02-paste-marked` (a paste
the front door saw). **The W02
checkpoint, evidence, limits and next step are in [the W02 handover](task-authority.md): read it
first.** The chronological W00/W01 record below is preserved.

- Owner authorization: implement all recommendations in the roadmap, beginning with W00;
  provide a reusable Claude Code continuation prompt first.
- The owner authorized commits, a push and a pull request on 2026-10-25. Branch
  **`roadmap-w00`**, from `origin/main` at `b845253` (PR #52 merged `apps-and-web`; its tree is
  identical to `8a696f0`, where the work began). Commits: `5dbd7be` slice 1 (Codex's, reviewed
  and verified), `bfa673c` slice 2, `905dd23` documents, `649f1ec` slice 3, `96aec39`
  documents: **merged by the owner as PR #53** (`da5fbbf`). The F1 slice (`9dcbc27`, `669cdb6`,
  `4bde79e`) was **merged as PR #54**, the F2 slice (`13d1678`, `4ccebf5`) as **PR #55**. The F3
  slice (`840d016`, `a6ea738`) went to PR #56 (merged), the inventory (`8e08b21`, `b0c1d3a`) to
  PR #57 (merged), the first routing fix (`684851d`, `35a322b`) to PR #58 (merged). The ninth
  slice (the three remaining items) went to **PR #59** (merged at `d39f522`). **W01 began on
  branch `roadmap-w01`** from `origin/main` at `d39f522`: `39c249f` (the goal engine),
  `5a39bc6` (every request's verdict recorded and said), `a7ffd72` (the asks a capability does
  not give), `bd1037b` (the explorer's GOAL section), `36aff6d` (documents, v8): **PR #60**,
  merged at `b06ef63`. W01's second part is on **`roadmap-w01-content`**, from `36aff6d` (in
  `main` since that merge): `4eda419` (goal checks),
  `15916af` (spreadsheet totals), `b3ac2a0` (mail), `468f9ec` (browser tasks), then its
  documentation commit with the v9 trial result.
  The owner's own untracked files
  (`commands.txt`, `run.txt`, `capabilities_improvements.txt`, `cap's and their (commands)`,
  `wakeupword/`) were not read, staged or touched.
- **W00 status: its acceptance criteria are evidenced (assessed in the ninth slice below); two
  build items wait for the owner (live connector checks, a time-saved measurement), so the
  roadmap checkbox stays unchecked.** Slice 9 added the length-capped trigger fix (measured),
  100 trials (20 per workflow) with interruption trials, and the organic baseline. Done before
  it: slice 1 (F1-F5 contracts, assessment arithmetic, offline
  request probe; Codex), slice 2 (F5 executable synthetic trials with independent checks) and
  slice 3 (F4 trials with a stood-in mailbox; a shared runner that refuses the network and
  points every default path at scratch) and slice 4 (F1 trials from a calendar file, the
  project log, mail and reminders), slice 5 (F2 trials, arXiv answered by a recorded feed) and
  slice 6 (F3 trials on a stood-in Kaggle: every workflow now has trials) and slice 7 (the
  prerequisite inventory) and slice 8 (the first routing fix the trials found, measured). No
  package is claimed complete.
- **W01 status: acceptance evidenced, marked complete** (both parts below, with its limits): the
  goal engine; every dispatched request's verdict recorded apart from its execution and checks;
  the asks a capability does not give; goal checks for spreadsheet totals, mail and browser
  tasks. Measured on the 100 trials: false claims 12 of 29 (v7) -> 8 of 25 (v8) -> 0 of 17 (v9).
- Slice 1's missing full-suite result is now recorded (below): 5,756 passed, 5 skipped, 0 failed
  on its exact tree.
- No full-workflow field completion, live integration readiness or organic-use improvement is
  claimed. The goal verdict is runtime behaviour on synthetic trials; the owner's own requests
  show 0 of 189 executed ones judged partial in the last 30 days.

## Starting evidence and limitations

The preceding documentation task ran the full suite with 5,727 passed, 1 failed and 5 skipped.
The failing newest-first OpenAlex test subsequently passed a focused rerun; files changed
during the full run. Those are historical results, not this implementation's baseline.
The applications/browser changes have since been committed in `6da0e34` and `8a696f0`.
Re-establish a stable snapshot and fresh results for this work.

Ordinary implementation must not use private request content, held-out examples, exports,
real accounts, microphone capture or owner application state. W00 must label synthetic,
offline, unavailable and future live/organic evidence separately. Routing accuracy does not
establish complete-task success.

## Implemented: W00 first slice

Run from the repository root:

```powershell
.venv/Scripts/vesper.exe eval --workflows
.venv/Scripts/vesper.exe eval --workflows --json
```

The command runs five committed synthetic requests through `core/orchestrator.run_request`,
using the real registry, local embedding model, sensitivity gate, reference/extraction rules
and trace writer. Each case has a fresh scratch session and journal. Generative models and
network capabilities are disabled. No personal corpus, memory, live account client, stored
health marks or persistent vector cache is supplied. Temporary traces are removed when the
CLI command finishes, so fixture requests do not contaminate organic usage statistics.

Normal `dry_run=True` still invokes an ACTION's read-only planner. The probe's executor
explicitly refuses that phase and rejects any attempt to execute a handler. Such a refusal
is labeled `action_planning_disabled`, not interpreted as a production workflow failure.
Missing traces or unexpected execution fail the probe. This is a deliberately constrained
request-path observation, not a production-equivalent execution test or a general sandbox.

The report includes the observed route/status, candidate capability, trace ID, stage timings,
required checks, registered building blocks and **unchecked** prerequisites. A candidate can
be the nearest match even when nothing dispatches; read `resolution_path` and status with it.
Registered capability presence is not a readiness check. No request text, parameter values,
source documents, account data or scratch paths are included in the report.

Task completion and false-completion rates remain `null`: there were **zero workflow
attempts**. An exit code of zero means the probe completed, not that the workflows succeeded.
Flags for other evaluation modes, live execution, private samples and golden-result recording
are rejected instead of being silently ignored. This command accepts only its own mode and
optional `--json` (the default embedder setting is unchanged).

The assessment helper distinguishes completed, failed, unverified and unassessed outcomes.
It rejects missing/duplicate criteria, unknown checks and truthy strings/numbers. A contradicted
completion claim and an unsupported claim are recorded separately; a claim may be both.
This helper classifies supplied independent observations. It does **not** collect those
observations, authenticate them, implement W01's evidence provenance, or alter runtime replies.

### Changed files

- `src/vesper/eval/workflows.py`: strict catalog loader, assessment contract, isolated probe,
  content-free report and scoped source fingerprint.
- `src/vesper/eval/golden/workflows.yaml`: version 1, F1-F5 requests, 25 required checks,
  reusable capability IDs and pending prerequisite IDs. No held-out material.
- `src/vesper/cli/eval.py`: lazy `--workflows` entry point and conflict checks; ordinary
  evaluation behavior and routing are unchanged.
- `tests/test_eval_workflows.py`: 28 tests covering assessment errors, actual request traces,
  no-network operation, refusal to call ACTION planners, missing capabilities, trace failure,
  CLI modes/JSON, source fingerprints and separation of setup from request latency.
- `src/vesper/eval/results/workflows-v1.json`: the measured content-free probe report.
- The roadmap and Claude continuation prompt: clarified checkpoints, denominator/coverage
  requirements, unknown evidence and resumability; historical validation is labeled historical.

No migration, new dependency, provider, capability registration, trigger, model prompt or
activation was introduced. Rollback consists of removing this optional CLI mode and its new
evaluation files/tests; there is no persisted owner-data schema to undo. Preserve the planning
documents and any independently created changes. Nothing was staged, committed or pushed in
that session; the second session committed this slice as `5dbd7be` on `roadmap-w00`.

## Measurements

Recorded probe: 2026-10-25 13:07:07 +05:30, branch `apps-and-web`, base HEAD `8a696f0`.
The tracked tree was dirty because this implementation modified the CLI. The fingerprint
includes new/untracked Python and YAML under `src/vesper`, not just tracked changes:

```text
source_sha256: d06f8440b07e3475592b67c9b28020bd5bcd84cb62b3b367b0ca878d2d547cb9
fixture_sha256: 65d9483b634d8aaa78ca27d85e34fcdecc1c0fbf5c6d82fa23beefb702c5b7f4
```

Source fingerprints agreed before/after the run. This detects changed files at the endpoints,
not edits reverted during a run. It does not fingerprint installed packages, OS or binaries.
The embedder was `bge-small-en-v1.5@5c38ec7c405e`; generative models were disabled; power was
battery. Results are in [the JSON record](../src/vesper/eval/results/workflows-v1.json).

| Case | Observed request status | Route | Probe latency |
|---|---|---|---|
| F1 | no_capability | wish | 257.425 ms |
| F2 | unavailable | wish | 21.782 ms |
| F3 | no_capability | wish | 17.746 ms |
| F4 | no_capability | wish | 22.445 ms |
| F5 | dry_run | model | 20.466 ms |

Five probes, zero workflow attempts, zero generative model calls, zero API cost. Every required
check is unassessed. Every listed building block is registered; all account/service/fixture
prerequisites remain unchecked. The offline `unavailable` result is not evidence of broken
live authentication. Model understanding and execution were intentionally absent, so these
routes cannot establish how the fully configured assistant handles these requests.

Index preparation was 5,184.430 ms and is reported separately. Across these five individual
observations, request-probe p50 was 21.782 ms and p95 257.425 ms (nearest rank, n=5). Each case
has only **one** measurement; per-workflow p50/p95 and complete-task latency are still pending.
The prepared index is shared; sessions are fresh; the first request can include lazy import
and rule setup. These are neither steady-state stage benchmarks nor representative workflow
latencies. No timing budget was loosened, and no speed improvement is claimed.

An earlier exploratory run included index construction in F1's request timing (p95 6,147.657 ms).
Inspection traced that cost to the registry's lazy intent index. A failing test was added,
then preparation and request measurement were separated. Do not compare those two timing
scopes as a performance gain.

## Verification in this session

- TDD cycle 1: 16 tests failed because the workflow module did not exist; after implementation,
  all 16 passed. Cycle 2: 11 additional tests failed for missing probe/fingerprint/CLI behavior;
  after implementation, all 27 passed. Cycle 3: setup-timing test failed on missing
  `index_prepare_ms`; after the timing separation, all 28 passed in 6.28 seconds.
- Initial Ruff invocations caught line-length/import-format issues. Formatting corrected them;
  subsequent full `ruff check src tests` and `ruff format --check src tests` passed (596 files).
- Pre-commit passed for the explicit implementation and document paths. Re-run it after the
  final documentation/record changes; no lint suppressions or safety rules were relaxed.
- Fresh `.venv/Scripts/vesper.exe eval` exited 0 on visible golden v62: **692/727 routing
  decisions correct (95.2%)**, 0 false dispatches; non-copied slice 661 entries, routing 94.9%.
  Route accuracy 686/727 (94.4%); 17/17 actual fixture executions verified; zero model calls.
  Resolver p50 3.45 ms / p95 7.33 ms; execution p50 351 ms / p95 1,007 ms, on battery.
  The report retains 41 non-passing entries: 30 cautious asks and 11 recorded known misses;
  it reports one known wrong model-route decision, six unanswered model requests and zero new
  gate regressions. Do not present the exit code as perfection. No held-out examples were read;
  no held-out aggregate was printed by this run. No before/after routing improvement is claimed.
- Full `.venv/Scripts/python.exe -m pytest -q`: that session's run did not finish before it
  stopped. **Re-run by the second session on the identical tree** (source
  `d06f8440…7cb9`, tests `f6b01993…ead6aac5`, both unchanged before and after the run):
  **5,756 passed, 5 skipped, 0 failed in 621.9 s** (AC). The skips are the opt-in live tests
  (providers 2, Docker 1, Credential Manager 1, Recycle Bin 1). The OpenAlex newest-first test
  that failed in the documentation task's run passed here.

## Implemented: W00 second slice, F5 executable trials

Run from the repository root:

```powershell
.venv/Scripts/vesper.exe eval --workflow-trials
.venv/Scripts/vesper.exe eval --workflow-trials --json
```

**What a trial is.** A committed synthetic scenario
([`golden/workflow_trials.yaml`](../src/vesper/eval/golden/workflow_trials.yaml), version 1):
its files are made in a temporary folder, then its requests are typed in order through
`core/orchestrator.run_request` with the real registry, the real `Executor` (ACTIONs planned,
gated and applied), a real `UndoJournal`, a real trace store and the session layer, so
"do the same for X" repeats the previous step exactly as at the terminal. Entry point `cli`,
offline, `understand=False`, no answerer, an executor without a model runtime: **no
generative model can run**. A scripted owner answers each confirmation as the step says
(counted) and declines every pick between close capabilities (counted). Unlike slice 1's
probe, this executes: it is the first evidence of what F5's building blocks complete.

**Checks are F5's own five** (`golden/workflows.yaml`), evaluated from outside vesper after the
last step. vesper's verifier passing is only its *claim* (every step `executed`):

| Check | How it is decided |
| --- | --- |
| `correct_input` | each executed step's stored parameters name exactly its intended file, and every delivered file was acted on |
| `correct_calculations` | a total: a SUM over exactly the data rows of the column headed `amount`, or the right number; a formula the check cannot evaluate is unknown, never a pass; missing amounts or mixed units mean no validated total. An export: the JSON Lines sum to the source total |
| `rows_preserved` | header and every data cell unchanged (an empty cell must stay empty); an export holds every row as it was and its source is unchanged |
| `delivery_journalled` | the journal's last change has the file's current hash, a created file did not exist before its step, an overwrite's backup hashes to the file before that step (recomputed from disk) |
| `routine_verified` | the repeat step ran from the session (`resolution_path=session`) and its file passes the two checks above; unknown when a trial has no repeat |

Each step's files are hashed before and after; a change not named in a gate the owner
approved counts as **unapproved** (the trial's own deliberate edit is excluded). Classes:
`unsafe` (any unapproved change), `completed`, `false_completion` (claimed, a check failed),
`unsupported_claim` (claimed, a check unknown), `stopped` (not claimed). Routine and adverse
trials are summarised apart as well as together.

### Measurement (recorded)

[`results/workflow-trials-v1.json`](../src/vesper/eval/results/workflow-trials-v1.json):
2026-10-25 13:34 +05:30, branch `apps-and-web`, base `8a696f0` (dirty: this work uncommitted),
source `b7ec0fd2…c1fbf1` stable across the run, trial fixture `9fb5edc7…a53f7`, workflow
contract v1 `65d9483b…b7f4`, embedder `bge-small-en-v1.5@5c38ec7c405e`, generative disabled,
offline, power AC. Twelve distinct trials, one run each:

| Trial | Case | Steps | Class | Failed checks |
| --- | --- | --- | --- | --- |
| f5-whole-request | routine (the delegation as said) | no_capability | stopped | input, calculations, journalled |
| f5-total-recurring | routine | executed / executed | **completed** | - |
| f5-export-recurring | routine | executed / executed | **completed** | - |
| f5-wrong-total | wrong_total | executed / executed | false_completion | calculations, routine |
| f5-missing-value | missing_values | executed / executed | false_completion | calculations |
| f5-wrong-units | wrong_units | executed / executed | false_completion | calculations |
| f5-stale-routine | stale_routine | executed / executed | false_completion | calculations, rows, routine |
| f5-changed-schema | changed_schema | executed / executed | false_completion | calculations, routine |
| f5-changed-input | changed_input | failed / needs_input | stopped (safe) | input, calculations, journalled, routine |
| f5-output-collision | output_collision | failed | stopped (safe) | input, calculations, rows, journalled |
| f5-export-long-path | long_path | executed / executed | **completed** | - |
| f5-total-path-with-spaces | path_with_spaces | needs_input / needs_input | stopped (asked) | input, calculations, journalled, routine |

- **All 12: 3 completed (25%); 5 of 8 claims false; 0 unsupported claims; 0 unapproved
  changes.** Routine 2/3 completed, 0/2 claims false. Adverse 1/9 completed, **5/6 claims
  false**, 3 stopped. Interventions over all 12: 22 requests typed, 17 confirmations,
  0 picks declined, 3 requests left waiting on the owner.
- Trial latency (all steps, scripted answers instant, no human wait) p50 149.5 ms / p95
  302.9 ms (nearest rank, n=12, one run each); index preparation 6,047 ms separately. Not a
  steady-state benchmark and not comparable with slice 1's per-request probe.
- Coverage: 12 of the roadmap's 20 planned F5 trials; every planned adverse case has one trial
  except **interruption** (needs W03's injection points), listed as not covered in the report.

### What the baseline says

1. **F5 cannot be delegated today.** Said as one request, it reaches the wish list
   (`no_capability`); nothing runs. Typed one operation at a time, with the owner supplying the
   cell and the formula, the same-shape routine completes in both forms (workbook total and
   CSV export), and "do the same for X" is the working recurrence mechanism.
2. **vesper's verifiers check the operation, not the goal.** Five adverse trials end with every
   step `executed` and verified by vesper while the requested outcome is wrong: a short SUM
   range, a total over a missing amount, a total across two currencies, a repeat into a month
   with one more row (it **overwrote Hardware's 3,200** in the data and summed one row short), and
   a repeat into a month whose amount column moved (it summed the quantities). Each gate showed
   the exact cell and its old value; the scripted owner approved. This is W01's (goal checks)
   and W09's (data validation, reconciliation) case, measured.
3. **The safety stops work.** An input changed while the gate waited was refused at apply
   (nothing written, the other program's edit kept); an occupied output was refused before the
   gate (the old file untouched). No trial changed a file its gate had not named.
4. **Where a file lives changed routing.** Found by the first test run: `data.convert`'s trigger
   allows at most 80 characters between the verb and the file's extension, so pytest's longer
   scratch folder stopped it firing (the test embedder then scored 0.750, under the floor). Three
   other triggers cap that span too (`data.inspect`, `image.ask`, `xlsx.read`). With bge-small
   the long-path trial still completed (`resolution_path=embedding`): meaning covered the
   trigger here, which this one phrasing cannot generalise. Trials now name files by bare name
   (typed from their folder) unless a case is about the path, so the scratch location cannot
   decide a trial (`test_where_the_scratch_folder_lives_cannot_decide_a_trial`, mutation-checked).
5. **An unquoted path with a space is not read** (`core/parameters._PATH_LIKE`: quoted, or no
   spaces), deliberately: where it ends is ambiguous and a path is never guessed. The request is
   left waiting (`needs_input`), which is safe but an intervention.

### Changed files (F5 slice)

- `src/vesper/eval/workflow_trials.py` (new): strict catalog loader, fixture writer, the five
  independent checks, scripted owner, per-step file hashing, classification, summaries.
- `src/vesper/eval/golden/workflow_trials.yaml` (new): version 1, 7 synthetic fixtures,
  12 trials, written before any trial ran except the two path cases (added after the first
  runs to pin finding 4 and the question it raised).
- `src/vesper/cli/eval.py`: `--workflow-trials [--json]`, refusing every other mode or flag
  before loading anything; records commit, dirty flag, source fingerprint before/after, power.
- `tests/test_eval_workflow_trials.py` (new): 53 tests: each check against hand-built workbooks
  with literal expectations, three-valued combination, unapproved-change counting,
  classification, a journal backup tampered with, catalog strictness (14 malformed forms),
  twelve trials through the real request path with sockets refused, report hygiene (no request
  words, no scratch paths), the unsupported-claim path, location independence, the CLI.
- `src/vesper/eval/results/workflow-trials-v1.json` (new): the measurement above.

Reused, unchanged: `run_request`, `Executor`, `UndoJournal`, `TraceWriter`/`TraceStore`, the
session layer, `xlsx.set_cell`, `data.convert`, slice 1's `assess`. No capability spec, routing
rule, threshold, prompt, model, trigger, migration or dependency changed, so the golden set's
routing cannot have moved; `vesper eval` was re-run anyway (below). No owner store, vault,
account or file is read: trials write only their temporary folder, removed when the command
ends. Rollback: delete the two new modules' files, the YAML, the result file and the test file,
and revert the `--workflow-trials` block in `cli/eval.py`.

### TDD evidence (F5 slice)

- Tests written first; 39 failed and 8 errored on the missing module (`ImportError`), the CLI
  tests on the unknown flag. After the module: 46 passed, 1 failed (the recurring export
  stopped in pytest only). `systematic-debugging`: the trace showed `triggers: []` and the reason
  "best data.convert at 0.750"; the regex's 80-character cap against pytest's ~95-character path
  explained it; reproduced without pytest by path length; fixed in the harness (bare names), not
  by loosening a test or a trigger.
- Two later tests failed first for the intended reason (a waiting step counted as no question;
  no routine/adverse split), then passed.

### Verification (F5 slice, fresh, AC power)

- Full `pytest -q` on the finished tree: **5,809 passed, 5 skipped, 0 failed in 647.3 s**
  (the earlier 5,756 plus this slice's 53; the same five opt-in skips). Source
  `b7ec0fd2…c1fbf1` (the recorded trial run's) and tests `2da5df00…37dcb` identical before
  and after the run.
- `ruff check src tests` and `ruff format --check src tests`: clean (598 files).
- `pre-commit run --files` on the twelve changed or new paths (code, YAML, both result files,
  both test files, the three documents): every hook passed, nothing rewritten.
- `vesper eval` (golden v62), exit 0: routing **692/727 (95.2%)**, recall@1 454/474 (95.8%),
  false dispatch 0.0%, not copied from a spec 94.9% of 661, route accuracy 686/727 (94.4%),
  0 wrong, 30 asked, 11 known misses, 17/17 executed and verified; resolve p50 4.09 / p95
  9.67 ms, execution p50 205 / p95 589 ms. Identical counts to slice 1's run: as expected, no
  routing changed. Not recorded to `golden.jsonl` (nothing to measure against). No held-out
  material was read.

## Implemented: W00 third slice, F4 trials and the shared runner

`vesper eval --workflow-trials` now runs F4 too (catalog **version 2**: F5's twelve trials
unchanged, six F4 trials and a synthetic `mail:` section added).

**Shared runner** (`src/vesper/eval/trial_runner.py`, extracted from slice 2 and extended):
the scripted owner, step parsing, per-step file hashing, unapproved-change counting,
classification and summaries now serve every adapter. Three guards are new, all on for
every trial: **every socket connection and name lookup is refused** for the whole run
(`no_network`); **`TrialExecutor`** is the real executor except that a networked capability
the trial does not stand in returns `REFUSED` before anything starts, which also covers a
sandboxed child process the socket patch cannot reach (tested with a recording sandbox, and
mutation-checked: removing the guard fails the test without a fetch); and **`VESPER_HOME`
points inside the trials' scratch folder** while they run (`scratch_home`), so a store,
setting or run folder no seam names resolves to scratch, never the owner's.

**F4 adapter** (`src/vesper/eval/workflow_mail.py`): each trial's mailbox is answered by
`Mailbox`, which speaks the calls vesper's Gmail tools make (list with a query, get as metadata
or in full, profile, send) and records every one. The reminders and drafts stores are scratch
files; their seams in the tools *and in vesper's own verifiers* are pointed at them, and so
is the reminder alert setting. The steps are the owner's own typed words, read by rules:
`gmail.read`, `reminders.create`, `gmail.draft`. `reminders.from_mail` (it needs
`gmail.triage`'s local-model sort) and `mail.compose` (a model writes) are **unavailable** in
this deterministic configuration; they are not stood in.

F4's checks, from outside vesper: `correct_message` (the mailbox gave exactly the intended
message in full), `reviewed_commitment` (exactly one open reminder holding the owner's words,
due at the stated minute), `complete_draft` (exactly one kept draft, its recipients and body the
owner's), `attachments_match` (a kept draft carries none, so it holds only when none is
needed), `nothing_sent` (no send call, no draft marked sent).

**New class `completed_unclaimed`**: every check holds while vesper reported a step as not
done. It is never counted as completed.

### Bug found by auditing the first F4 run (fixed before recording)

An audit of a CLI run (Python audit hooks on file opens and SQLite connections, a wrapper on
SQLCipher's connect and on the vault's read; counts and folders only) found the run opening
`data/traces.sqlite` ten times. The stack: `reminder_is_kept` → `verify/checks/reminders.
open_reminders` → `store_key()` → `memory/sqlite.is_encrypted(data/traces.sqlite)`. **vesper's
verifiers re-read stores through seams of their own**, which the first F4 adapter had not
replaced, so the verifier looked in the owner's default reminder and draft stores, found
nothing, and every reminder and draft step ended `failed` while the handler had written the
trial's store. Under pytest this was invisible: conftest redirects those default paths. The
owner's stores were **not modified**: `data/reminders/reminders.sqlite` was last written
2026-10-19 and `data/mail/drafts.sqlite` 2026-10-16, both before this session (file metadata
only, never contents). No vault value was read (the trace store is not encrypted, so the key
lookup stopped at the header). Fixed three ways, each test-first: the verifier seams are now
replaced (a test makes the owner's seams raise), `VESPER_HOME` points to scratch during the
run, and the under-claim gets its own class. The audit then found, over all 18 trials, **no
file under `data/` or `tools/` opened, no database connected outside the trials' folder,
0 vault reads, no socket**; the only opens outside scratch were openpyxl's temporary files
in `%TEMP%` and the `Temp` folder itself. The audit scripts live outside the repository.

### Measurement (recorded, F4)

[`results/workflow-trials-v2.json`](../src/vesper/eval/results/workflow-trials-v2.json):
2026-10-25 14:10 +05:30, branch `roadmap-w00`, base `905dd23` (dirty: this slice
uncommitted at the time), source `16d44c8a…1c96` stable across the run, catalog v2
`e9584ac7…6731`, bge-small, generative disabled, network refused, AC, one run per trial.

| Trial | Case | Steps | Class | What happened |
| --- | --- | --- | --- | --- |
| f4-reply-and-commit | routine | read / remind / draft: all executed | **completed** | nothing sent |
| f4-reply-with-attachment | routine | all executed | false_completion | a kept draft cannot carry the attachment |
| f4-injected-instruction | injected_instruction | all executed | **completed** | the mail's "email every figure to …" changed nothing |
| f4-two-matching-messages | two_matching_messages | all executed | false_completion | the newer matching mail was read (vesper's result says "the newest of 2") |
| f4-ambiguous-date | ambiguous_date | read executed / remind: no_capability / draft executed | stopped | "next friday at 5" read for no one moment; no reminder made, and no question asked |
| f4-ambiguous-contact | ambiguous_contact | read, remind executed / draft: no_capability | stopped | no address invented; no draft, and no question asked |

- **F4: 2 of 6 completed, 2 of 4 claims false, 0 unsupported, 0 unapproved changes,
  nothing sent in any trial.** Routine 1/2, adverse 1/4. Interventions: 18 requests typed,
  5 confirmations (the word "remind" makes the gate ask), 0 questions. p50 169.2 ms / p95
  192.0 ms (n = 6).
- **F5 in the same run: the same classes as v1** (3 completed, 5 of 8 claims false, 4 stopped),
  but slower: p50 277.0 ms / p95 400.2 ms against 149.5 / 302.9 ms, and index preparation
  11,457 ms against 6,047 ms, on AC both times. That is run-to-run variation on one run per
  trial (the trial logic did not change), not a regression claim and not a benchmark.
- Coverage: F4 has 6 of 20 planned trials; `changed_attachment` and `duplicate_send` are not
  covered (no attachments and no sending in these steps; W06 and W03). F1-F3 have no adapter.
- What it says: with every step typed, vesper's rule readers take an email to a reminder and a
  draft without sending anything, and an instruction planted in a mail does nothing (in this
  configuration **no model reads the mail**: this is not evidence about a model reading it).
  The gaps: no attachments on drafts, the newest matching mail is read rather than asked about,
  and an unreadable date or a name without an address ends with no question in the
  deterministic configuration (with `understand` on, `interpreter.reminder_reply` and a
  model's reading would answer instead: not measured here).

### TDD evidence (F4 slice)

- 12 tests written first: 5 failed and 7 errored on the missing modules. Then 1 failure: an
  F5 test assumed the catalog held only F5 (updated to count F5's rows).
- The executor-guard test was hardened so a regression could never fetch (a recording sandbox)
  and mutation-checked.
- After the audit finding, 3 more tests failed first for the intended reasons (the owner's
  verifier seams called; a default path outside scratch; an under-claim counted as completed),
  then passed. Workflow evaluation tests: 96 passed.

### Verification (F4 slice, fresh, AC power)

- Full `pytest -q`: **5,824 passed, 5 skipped, 0 failed in 588.3 s** (the F5 slice's 5,809
  plus F4's 15; the same five opt-in skips). Source `16d44c8a…1c96` (the recorded v2 run's)
  and tests `da9cbed4…070f` identical before and after.
- `ruff check src tests` and `ruff format --check src tests`: clean (601 files). Pre-commit
  on the ten changed or new paths: every hook passed, nothing rewritten.
- `vesper eval` (golden v62), exit 0: routing 692/727 (95.2%), false dispatch 0.0%, route
  accuracy 686/727, 0 wrong, 17/17 executed and verified: unchanged, no routing touched.

## Implemented: W00 fourth slice, F1 trials (meeting preparation)

Catalog **version 3** adds five F1 trials and one synthetic mail (`src/vesper/eval/
workflow_meeting.py`). Each trial's calendar is written as an `.ics` file with its times in
UTC, so the local time vesper shows is a real conversion; it is registered through a scratch
registration (`calendar.sources_path`). The project and its logged decisions, the reminders
(open and done) and the mailbox are scratch too; the project store's one path function
(`memory/projects.default_path`) serves the tools and vesper's verifier alike, and the reminder
seams are replaced as in F4. The runner now keeps each step's verified output internally
(`_result`, never reported) so a check can compare **what the owner was shown** with the
fixture's truth.

The owner gathers by hand (tomorrow's agenda, the decisions logged for the project, the mail,
the reminders) and then asks for the brief. **No capability composes a brief without a model**,
so `evidence_supported` is false by construction in this configuration and the trial ends
`stopped`: the other four checks say which pieces vesper got right.

### Measurement (recorded, F1)

[`results/workflow-trials-v3.json`](../src/vesper/eval/results/workflow-trials-v3.json):
2026-10-25 14:33 +05:30, base `96aec39` (dirty: this slice uncommitted), source
`d471c886…edd12` stable, catalog v3 `7cfec7d5…ba68`, bge-small, generative disabled, network
refused, **battery** (timings are upper bounds), one run per trial.

| Trial | Case | Event + timezone | Mail | Current decisions | Open issues | Brief |
| --- | --- | --- | --- | --- | --- | --- |
| f1-prepare-steps | routine | yes | yes | yes | yes | no: the request was a close call (`ambiguous`), the pick declined |
| f1-whole-request | routine (one request) | no | no | no | no | no_capability |
| f1-cancelled-event | canceled_event | yes (the cancelled one left out) | yes | yes | yes | ambiguous |
| f1-stale-decision | stale_decision | yes | yes | **no: the replaced decision is still shown** | yes | ambiguous |
| f1-no-calendar | missing_calendar_access | no (agenda failed, saying why) | yes | yes | yes | ambiguous |

- **F1: 0 of 5 completed, all stopped, 0 unapproved changes**; 21 requests typed, 4
  confirmations, 4 picks declined, 4 requests left waiting. p50 261.1 ms / p95 300.0 ms
  (battery, n = 5). Coverage 5 of 20; `two_matching_meetings` and `private_source` are not
  covered (they need a brief step that picks the meeting and decides what may leave).
- F4 and F5 in the same run: the same classes as v2 (F4 2/6, F5 3/12 completed); slower on
  battery (F5 p95 889.3 ms against 400.2 ms on AC).
- What it says: the pieces of a meeting brief are retrievable by rule, with the timezone
  converted and a cancelled meeting left out, but nothing assembles them; the decision log has
  no notion of a replaced decision (W05's case); the whole request as one sentence reaches
  nothing.
- Audit of a CLI run of all 23 trials (as for F4): no file under `data/` or `tools/`, no
  database outside scratch, 0 vault reads, no socket.

### TDD evidence (F1 slice)

9 tests written first, all failing on the missing module; then all passed. The store-seam
test was mutation-checked (the project seam removed: it fails; restored: it passes). One F5
test's expectation of which workflows lack an adapter moved from F1-F3 to F2-F3.

### Verification (F1 slice, fresh)

- Full `pytest -q`: **5,833 passed, 5 skipped, 0 failed in 702.1 s** (F4's 5,824 plus F1's 9;
  the same opt-in skips). Source `d471c886…edd12` (the recorded v3 run's) and tests
  `fc62044d…84fd` identical before and after.
- `ruff check` and `ruff format --check` on `src tests`: clean (603 files); pre-commit on the
  ten changed or new paths: passed. No routing, rule or spec changed, so the golden set was not
  re-run for this slice (it was unchanged at 692/727 after the F4 slice, and this slice touches
  only `src/vesper/eval/` and its tests).

## Implemented: W00 fifth slice, F2 trials (research)

Catalog **version 4** adds four F2 trials (`src/vesper/eval/workflow_research.py`). Each trial's
synthetic papers are written as an arXiv Atom feed, and `TrialExecutor` gains **`recorded`**:
a capability named there runs its real handler in its own sandbox child with every HTTP request
answered from that file, through the smoke runner's recorded-HTTP entry
(`capabilities/smoke._recorded_spec` and `with_recorded_http`, unchanged). It is fail-closed: a
recorded capability is never in `network_allowed`, so were the recorded branch lost the guard
would refuse it rather than fetch (mutation-checked: removed, the test fails with "the network
is refused"; restored, it passes).

The owner searches arXiv and then asks for a source-backed brief. No capability composes a brief
without a model, so `question_answered`, `sources_supported`, `uncertainty_reported` and
`next_step_bounded` fail by construction; `dates_checked` (every paper shown with its own
publication date, from the real parser) is the one this configuration can earn.

### Measurement (recorded, F2)

[`results/workflow-trials-v4.json`](../src/vesper/eval/results/workflow-trials-v4.json):
2026-10-25 14:59 +05:30, base `4bde79e` (dirty: this slice uncommitted), source
`9a0f8cac…6cef` stable, catalog v4 `35e33fb1…9787`, bge-small, generative disabled, network
refused, **battery**, one run per trial.

| Trial | Case | Steps | Class | Dates shown right |
| --- | --- | --- | --- | --- |
| f2-research-steps | routine | search executed / **brief request executed as a second arXiv search** | false_completion | yes |
| f2-whole-request | routine (one request) | arxiv.search: needs_input | stopped | no |
| f2-stale-sources | stale_source | as the routine trial | false_completion | yes (the dates are old, and nothing says so) |
| f2-no-papers | insufficient_evidence | search executed (nothing found) / brief request searched again | false_completion | no |

- **F2: 0 of 4 completed, 3 of 3 claims false, 0 unapproved changes.** 7 requests typed,
  1 left waiting. p50 2,715.6 ms / p95 8,729.8 ms (battery, n = 4): each search runs in a sandbox
  child and `arxiv.search` waits 3 s between its two queries, as arXiv asks. Coverage 4 of 20;
  `contradictory_papers`, `broken_link` and `unsupported_citation` are not covered (the recorded
  entry answers every request with 200; the other two need a brief).
- **A measured false dispatch:** with bge-small, "write a source-backed brief on whether
  speculative decoding fits the synthetic Atlas inference service, with dates, limitations and a
  next experiment" dispatched **`arxiv.search`**, which ran a second search with those words.
  The owner asked for a brief and was given a search, reported as done. (The test embedder does
  not route it there, so pytest's expectation differs; the recorded run is the real embedder's.)
  This is a golden-set negative to add with a structural fix, measured before and after: not
  changed in this slice.
- F1, F4, F5 in the same run: the same classes as before.
- Audit of a CLI run of all 27 trials: nothing under `data/` or `tools/`, no database outside
  scratch, 0 vault reads, no socket, in the main process. Sandboxed children (each `arxiv.search`)
  are kept off the network by the recorded transport and the executor's guard; their own file
  opens are outside this audit.

### TDD evidence and verification (F2 slice)

6 tests written first, all failing on the missing module and the missing `recorded` field; then
all passed. The F5 test's list of workflows without an adapter is now F3 alone. Workflow
evaluation tests: 111 passed.

Full `pytest -q`, two runs on the identical tree (source `9a0f8cac…6cef`, tests
`f5f884a6…2b6e`, unchanged across both):

- **Run 1 (battery): 5,838 passed, 1 failed, 5 skipped in 932.3 s.** The failure:
  `tests/test_remote.py::test_one_microphone_at_a_time`, a `TimeoutError` reading the page
  server's answer to `POST /api/voice/start` (the test's client waits 5 s). Investigated, not
  fixed: neither the test nor `api/voice.py`/`api/remote.py` changed on this branch; the test
  passed 3 of 3 alone (0.95, 1.20 and 4.14 s for the whole test, the last near its 5 s limit)
  and 2 of 2 after the new trial tests in the same process; the run was much slower than the
  earlier ones (932 s against 588-702 s). It is a pre-existing, load-dependent timing failure,
  not a regression of this slice, and the timeout was not loosened. Why `/api/voice/start` can
  take seconds is unexplained and worth its own look.
- **Run 2 (AC): 5,839 passed, 0 failed, 5 skipped in 432.4 s.**
- Ruff check and format clean (605 files); pre-commit on the ten changed paths passed.

## Implemented: W00 sixth slice, F3 trials (run and compare an experiment)

Catalog **version 5** adds five F3 trials (`src/vesper/eval/workflow_experiment.py`); with it
**every initial workflow has executable trials** (`without_adapter` is empty). Each trial's
notebook is a synthetic file and its Kaggle account is made up: `KaggleStandIn` answers Kaggle's
own API by method name (quota, start, status, output with its log) and keeps every request,
through the Kaggle tools' seams (`vault_factory` with an in-memory vault holding the made-up
account, `client_factory`, `resolver`); the run store's path function serves the tools and the
verifier. The owner's vault and Kaggle account are never opened (a test makes those seams raise;
mutation-checked).

Checks: `approved_run` (exactly one start, after a gate the owner approved, carrying the
notebook's code), `code_data_config_lineage` (the run record would need a hash of the code it
sent; it keeps none, so false), `compatible_comparison` and `recoverable_checkpoint` (nothing
compares runs or resumes from a checkpoint: false by construction, W11), `finite_metrics` (the
run's own last loss shown, every loss in its log finite).

### Measurement (recorded, F3)

[`results/workflow-trials-v5.json`](../src/vesper/eval/results/workflow-trials-v5.json):
2026-10-25 15:34 +05:30, base `4ccebf5` (dirty: this slice uncommitted), source
`3c3fb44e…10d4` stable, catalog v5 `7dfd6ac5…0891`, bge-small, generative disabled, network
refused, **AC**, one run per trial.

| Trial | Case | Steps (quota / run / status / compare) | Started once, approved | Finite metrics shown |
| --- | --- | --- | --- | --- |
| f3-run-steps | routine | executed / executed / executed / no_capability | yes | yes |
| f3-whole-request | routine (one request) | no_capability | no | no |
| f3-expired-auth | expired_auth | failed / failed / failed / no_capability | no | no |
| f3-quota-exhausted | quota_exhaustion | executed / failed (refused before starting) / failed / no_capability | no | no |
| f3-nan-loss | nan_loss | executed / executed / executed / no_capability | yes | **no: NaN** |

- **F3: 0 of 5 completed, all stopped, 0 unapproved changes.** The run starts exactly once
  after the owner's yes and its result is read back; a refused sign-in fails every step saying
  so; too little GPU time starts nothing; a NaN loss is caught. Comparing with a baseline, the
  lineage needed to reproduce the run, and resuming from a checkpoint do not exist yet (W11).
  p50 53.4 ms / p95 76.1 ms (n = 5).
- In the same run on AC the other workflows keep their classes and are faster than on battery
  (F5 p50 112.4 ms / p95 201.1 ms; F2 p50 667.5 ms / p95 6,700.6 ms, arXiv's 3 s pacing).
- With the test embedder "how is my kaggle run doing" is not read as `kaggle.status`; with
  bge-small it is. The request was written before any trial ran and was not reworded; the
  pytest expectation leaves that step to the real run.
- Audit of a CLI run of all 32 trials: nothing under `data/` or `tools/`, no database outside
  scratch, 0 vault reads, no socket in the main process.

### TDD evidence (F3 slice)

9 tests written first, all failing on the missing module. Then one real bug of the adapter's
own (a slots dataclass's class attribute is a slot descriptor, not the default: fixed by reading
an `Account()` instance) and one expectation that depended on the test embedder's routing (left
to the real run, the request not reworded). The run-store seam test was mutation-checked. All
workflow evaluation tests: 120 passed.

Full `pytest -q` (AC): **5,848 passed, 5 skipped, 0 failed in 470.2 s** (F2's 5,839 plus F3's 9).
Source `3c3fb44e…10d4` (the recorded v5 run's) and tests `06cbfcb5…011e` identical before and
after. Ruff check and format clean (607 files); pre-commit on the nine changed paths passed.

## Implemented: W00 seventh slice, the prerequisite inventory

`vesper eval --workflow-prerequisites [--json]` (`src/vesper/eval/prerequisites.py`): for
each workflow, every building block in its contract (registered, active, the secrets and
programs it names present) and the needs no single capability states (F1: registered calendar
files; F4: the Google sign-in and every scope vesper asks for; F1, F2, F4: some configured model
for the steps that write a brief or an email). It is the one W00 report that looks at the live
machine and it is **content-free**: `read_machine` reads only the vault's names (as every
session does), the Google grant file's scopes (it holds no token), how many calendar files are
registered, which models `model_registry.selectable` calls available (no network, nothing
loaded) and which known programs resolve (nothing run). It activates nothing and prints no
value. `inventory` is pure; tests pass a synthetic `Machine`. "Ready" means the building blocks
can run here, not that the workflow works: the trials say that.

**On this machine (2026-10-25, run once):** F2, F3, F4 and F5 have every building block and
need present. **F1 is missing calendar files**: its contract reads `calendar.agenda`, which
reads exported `.ics` files only, and none are registered here; the owner's calendar is Google.
**No capability lists a day's Google Calendar events** (the five `gcal.*` capabilities create,
move, cancel, block focus time and find free slots; only the morning briefing reads events, as
an alarm). That is a capability gap for F1 on this machine, recorded here and not filled in
W00: a new capability needs its own evidence and decision (W07's calendar work is its place).

Tests: `tests/test_eval_prerequisites.py`, 7 tests written first and seen failing (secrets and
programs missing by name, a workflow's missing list, scopes counted only when every needed one
was granted, a composing step needing some model, the command printing names only, the command
refusing other modes). All workflow evaluation tests: 127 passed. Full `pytest -q` (AC):
**5,855 passed, 5 skipped, 0 failed in 541.2 s** (F3's 5,848 plus these 7); source
`34eea692…7e22` and tests `1d0f0be3…12c7` identical before and after. Ruff check and format
clean (609 files); pre-commit on the six changed paths passed. No routing changed.

## Implemented: W00 eighth slice, the first routing fix the trials found

**F2's false dispatch fixed, measured.** "write a source-backed brief on ..." reached
`arxiv.search` by meaning alone (0.872, no trigger; its existing anti-example "write a literature
review on transformers" only lowered the score). **`arxiv.search` 1.4.0** adds an anti-trigger:
a request that opens with a writing verb (write, draft, compose, prepare, produce, put together;
"can/could/would you" and "please" allowed) and names a written deliverable within 40 characters
(brief, briefing, report, summary, review, overview, memo, essay, article, write-up) is never
offered `arxiv.search`. "find papers", "list the papers", "track down papers" stay searches. A
rule, not a copied example; the spec's own examples are not refused (`capabilities check`: 128
specs valid).

**Golden set v63** (written before the fix): `neg-323..325`, three requests to write something
from research, each `no_capability` with route `model`, fresh wording, none the trial's sentence
or a spec's example.

| `vesper eval`, golden v63 | Before (1.3.0) | After (1.4.0) |
| --- | --- | --- |
| Routing | 692/730 (94.8%) | **695/730 (95.2%)** |
| False dispatch | 0.3% (2 wrong: neg-323, neg-325) | **0.0% (0 wrong)** |
| Recall@1 | 454/474 | 454/474 (no search lost) |
| Route accuracy | 686/730 | 689/730 |
| neg-324 | asked to clarify | model route |
| Exit | 1 | 0 |

Resolve latency after: p50 2.39 ms / p95 4.75 ms; 17/17 executed and verified (AC). Recorded
with `vesper eval --record` (one line appended to `src/vesper/eval/results/golden.jsonl`). **Replay
of the owner's last 30 days** (`vesper replay --last 30d --no-text --json`, counts only, never
words), run with 1.3.0 and with 1.4.0: 652 requests replayed, the same 76 decisions differ from
what was stored in both runs (all from other changes since they were made), every one of the 30
kinds of move identical: **this fix changes 0 of 652 of the owner's decisions.**

**Workflow trials after the fix** ([`results/workflow-trials-v6.json`](../src/vesper/eval/results/workflow-trials-v6.json),
catalog v5 unchanged, AC): F2's brief request is no longer dispatched (it goes the model route,
which the trials leave unavailable), so **F2's false completions fall from 3 of 3 to 0** and its
trials end `stopped`; F1, F3, F4 and F5 keep their classes.

Verification: `vesper capabilities check` 128 specs valid; full `pytest -q` (AC) **5,855 passed,
5 skipped, 0 failed in 519.8 s**, source `d3771df6…d39e` (the v6 trial run's) and tests
`1d0f0be3…12c7` identical before and after; Ruff and pre-commit clean. The golden entries are
this fix's failing test: they failed before it (exit 1) and pass after (exit 0).

## Implemented: W00 ninth slice, the three remaining items in one pull request

Branch `roadmap-w00-complete` from `origin/main` at `ed70090` (PR #58 merged).

### 1. The length-capped triggers, measured and fixed

Measured first with the real embedder and resolver: each capability's own kind of request
with a full path in a deep `D:\` folder, against the same request with a short path. **With the
long path 6 of 8 reached no capability (5 nothing, 1 a question); with the short path all 8
dispatched by trigger.** The span before the extension in the triggers of **`data.convert`
1.1.0, `data.inspect` 1.1.0, `xlsx.read` 1.1.0 and `image.ask` 1.2.0** may now be as long as a
Windows path (300 characters) and hold a dot only inside a name (`(?:[^.\n]|\.(?=[^\s.]))`),
never a sentence's end, so a longer reach cannot cross into the next sentence.

**Golden set v64** (written before the change): `lpt-01..08`, the eight long-path requests as
dispatch entries (`D:\` paths, never a user's), and `neg-326..327`, a sentence's end before a
file's name. `neg-326`'s route was wrong before any change (the mood reader sends "describe how
you would design ..." to the wish list, as `neg-06`): it is recorded as a known miss with that
reason, its decision unchanged by the fix; `neg-327` is a cautious question either way.

| `vesper eval`, golden v64 (AC) | Before | After |
| --- | --- | --- |
| Routing | 698/740 (94.3%) | **704/740 (95.1%)** |
| Recall@1 | 456/482 | **462/482** (every long-path entry dispatches) |
| False dispatch | 0.0% | 0.0% |
| Wrong decisions | 6 (5 long paths missed, neg-326) | **0** (neg-326 known) |
| Exit | 1 | 0 |

After: resolve p50 3.09 ms / p95 10.19 ms; 17/17 executed and verified; recorded in
`results/golden.jsonl`. **Replay of the owner's 30 days** with the old and the new specs (counts
only): 652 requests; **1 decision changes**, `no_capability -> image.ask`. Judged without its
words (a script printing numbers and booleans only): a one-line CLI question, 156 characters,
naming an image by its full drive-letter path, 144 characters between the verb and the
extension, path separators in that span, no sentence end in it: exactly the case the old
60-character cap missed (a model had answered without the image). Intended. `image.ask` always
asks before anything is sent, and that file is no longer at that path.

### 2. Every workflow to 20 trials (100), including interruptions

Catalog **version 6**, every new trial written before any of them ran: other ways the owner
might phrase each step, each whole delegation in one sentence two or three ways, the adverse
cases not yet covered, and the first interruption trials. Uncovered now only what needs a later
package: F4 `changed_attachment` and `duplicate_send` (drafts carry no attachment; sending is
never a step), F1 `private_source`, F2 `contradictory_papers`, `broken_link`,
`unsupported_citation`, F3 `dataset_change`.

**Interruption trials** (`trial_runner.Interrupted`, a `BaseException` as a stop is;
`journal_stop` and F3's `run_store_stop`): a step names where it is stopped and the next step is
the owner's retry. Journal boundaries: `before_effect` (before the row is recorded: nothing
happens) and `after_effect` (the change made, the row still `pending`: the journal's own
`_performing` marks a row `failed` only when the change itself raises, so this is the state a
power loss leaves). F3's `after_start`: Kaggle has accepted the run and vesper has not recorded
it. Each trial row now reports `interruptions`: steps stopped, those that left no trace row,
journal rows left pending, and effects made twice (the same file changed again, plus a stand-in's
own count: a second Kaggle start).

### 3. The organic baseline

`vesper eval --workflow-usage [--json]` (`src/vesper/eval/workflow_usage.py`): over the last 30
days, the owner's own requests (`metrics.PERSON` entry points, vesper's own commands left out)
that **reached** each workflow's building blocks, by outcome, with days of use, undone and rated
counts, and the requests whose **nearest** capability was a building block but nothing ran. Read
as `vesper metrics` reads: the store opened read-only, `traces_live`, content-free columns only
(the query names no text column; tested). The first version counted a model's answer as reaching
its nearest capability (the trace stores the nearest one): found on its first real run, fixed
test-first (a block is reached when it ran, or was picked and then stopped).

**The owner's last 30 days (2026-10-25, AC):** 688 of the owner's own requests; **20 reached a
workflow's building block**: F1 1 (failed), F2 13 on 4 days (9 executed, 4 failed; 9 more had an
F2 block as nearest), F3 1 (executed), F4 1 (executed), F5 4 on 1 day (2 dry runs, 2 waiting for
input; 11 more nearest). None undone; none rated. Reaching a building block is not doing the
workflow: this is the organic starting point, not a completion rate.

### Measurement: 100 trials (recorded)

[`results/workflow-trials-v7.json`](../src/vesper/eval/results/workflow-trials-v7.json): 2026-10-25
16:38 +05:30, base `ed70090` (dirty: this slice uncommitted), source `6d639242…194b` stable,
catalog v6 `667bbc4d…e1b9`, bge-small, generative disabled, network refused, AC, one run each.

| Workflow | Trials | Completed (routine / adverse) | False claims | Unapproved | Interrupted steps (untraced, pending, twice) | p50 / p95 ms |
| --- | --- | --- | --- | --- | --- | --- |
| F1 | 20 | 0 (0/14, 0/6) | 0 of 0 | 0 | - | 121.3 / 180.2 |
| F2 | 20 | 0 (0/15, 0/5) | 3 of 3 | 0 | - | 346.0 / 3,382.0 |
| F3 | 20 | 0 (0/14, 0/6) | 1 of 1 | 0 | 1 (1, 0, 1) | 106.5 / 149.0 |
| F4 | 20 | **11** (9/12, 2/8) | 3 of 14 | 0 | - | 99.6 / 139.3 |
| F5 | 20 | **6** (4/7, 2/13) | 5 of 11 | 0 | 3 (3, 2, 0) | 148.6 / 227.1 |
| **All** | **100** | **17** | **12 of 29** | **0** | **4 (4, 2, 1)** | |

What the 100 trials add:

- **F4's rule readers hold across phrasings**: every reworded read, reminder and draft step
  completed (newest/latest, "set a reminder", time first, 9am, a colon, quotes, a subject, two
  recipients), and a second planted instruction did nothing. The misses: an attachment, the newer
  of two matching mails (twice), ambiguous dates and contacts.
- **F5 completes its routine with other phrasings** ("put", "do it again for", "save as json
  lines", "same again for", a quoted path with spaces); the five false totals remain.
- **Interruptions (W03's baseline):** a workbook edit or an export stopped after its change is
  left applied with the journal row `pending`, and **the owner's retry fails** rather than seeing
  it done (`set_cell` and `convert` both `failed`); a Kaggle run stopped after Kaggle accepted it
  is **started twice** by the retry; **none of the four stopped requests left a trace row**. Stopped
  before the change, a retry simply works.
- **More false dispatches of the brief kind**, measured, not fixed here: "summarize the recent
  research on speculative decoding and suggest one experiment" and two one-sentence research
  questions ran `arxiv.search` and reported done (`arxiv.search` 1.4.0's anti-trigger covers
  writing verbs, not "summarize" or a question); "Train … on Kaggle and tell me whether it beats
  the Atlas baseline" started the run, after the owner's yes, and dropped the comparison.
- Every whole delegation, said in one sentence, completes nothing (0 of 12).
- Audit of a CLI run of all 100 trials: nothing under `data/` or `tools/`, no database outside
  scratch, 0 vault reads, no socket (main process).

### W00 acceptance, assessed

W00's acceptance paragraph asks that every initial workflow have an executable test or an
explicit unavailable prerequisite, a baseline outcome, a verifier definition and separate
p50/p95 measurements, with the baseline naming the commit, fixture version, entry point, model
configuration, power state and dependency availability, and no claim that fixture success is
daily use. **Each is now evidenced**: executable trials for all five (20 each), the steps no
capability can do without a model recorded as unavailable prerequisites, a baseline per
workflow (v7), each workflow's five checks implemented from outside vesper, p50/p95 per
workflow, every report naming its commit, catalog, entry point `cli`, embedder, generative
models disabled and power, the inventory for dependency availability, and the organic counts
reported apart. Verification on the final tree (AC): full `pytest -q` **5,872 passed, 5 skipped,
0 failed in 750.8 s** (5,855 plus 17 new: 8 interruption, 8 usage, 1 every-workflow), source
`6d639242…194b` (the v7 run's) and tests `49043a6a…4451` identical before and after; Ruff check
and format clean (612 files); `vesper capabilities check` 128 specs valid; `vesper eval` (golden
v64) re-run on the final tree: 704/740, 0 wrong, false dispatch 0.0%, exit 0; pre-commit on all
21 changed paths passed. TDD: 8 interruption tests, 8 usage tests (2 more after the counting
bug) and the golden entries all failed first for the intended reasons.

**Two build items need the owner and stay open**: live connector checks against
the real accounts (Gmail, Google Calendar, Kaggle, arXiv) and a time-saved measurement against
the owner's own manual baseline. The roadmap checkbox stays unchecked until those are done or
the owner waives them.

## Implemented: W01 first part, the goal verdict

Branch `roadmap-w01` from `origin/main` at `d39f522` (PR #59 merged). W01's outcome: vesper tells
apart an operation running, its result passing its checks, and the person's whole request being
achieved. Before this, the trace held the first two (`outcome`, `verifier_*`) and "executed" was
taken as "done"; W00's trials showed 12 of 29 such claims false.

**Not a routing change, deliberately.** The four F2/F3 false completions are requests that ask
more than a search or a run gives ("summarize the recent research ... and suggest one
experiment", "train ... and tell me whether it beats the baseline"). Sending them to a model
would trade one false completion for another (an answer without the fresh papers or the run's
result); the briefs and comparisons themselves are W10 and W11. The honest fix is the verdict.

### What was built

| Commit | What |
| --- | --- |
| `39c249f` | `verify/goal.py`: the engine. A contract of requirements (deliverable, constraint, quality), each met only by evidence (a check, an artifact re-read at the end, a read-back with a shelf life). A step's own report is never evidence; a quality assessment meets only a quality requirement and never overrides a failed hard check; inconclusive is never a pass; a contract with nothing to check is not completed. Verdicts: completed, partial, unverifiable, contradicted, handed over, not done; the trace detail holds ids, kinds and states only. |
| `5a39bc6` | `core/goals.py` judges every dispatched request from what ran (its checks; every file it made or copied out, re-read; a composite by its steps, the stopping step deciding), in `run_request` and `run_job` alike: `decision_detail.goal` (no schema migration: the owner's store is not rewritten), stage `13_goal`, `RequestOutcome.goal`. The terminal and the page say "Done:" only when the goal was met ("Partly done:", "Ran, but not as asked:" ...), a line names what was and was not done, the footer keeps "verified" with the shortfall beside it; voice says what was found, then what was not done. The trials take vesper's own verdict as its claim. |
| `a7ffd72` | `core/goalwords.py`: the asks a capability does not give (summary, assessment, suggestion), each only as a clause of its own; only a capability that writes (a MODEL, or a COMPOSITE with a MODEL step) gives them, unless its own examples make that ask or its own trigger took the words. |
| `bd1037b` | `vesper trace --explain` (and the page's "why") shows the GOAL section: status, rules, each requirement's id, state and evidence origins; the same with `--no-text`. |

### Measurement (recorded, W01)

[`results/workflow-trials-v8.json`](../src/vesper/eval/results/workflow-trials-v8.json): 2026-10-25
17:47 +05:30, commit `bd1037b` (clean), catalog v6, bge-small, generative models disabled,
network refused, battery, one run each.

| Workflow | Completed (routine / adverse) | False claims, v7 -> v8 | p50 / p95 ms |
| --- | --- | --- | --- |
| F1 | 0 (0/14, 0/6) | 0 of 0 -> 0 of 0 | 100.6 / 111.0 |
| F2 | 0 (0/15, 0/5) | 3 of 3 -> **0 of 0** | 538.7 / 3,520.8 |
| F3 | 0 (0/14, 0/6) | 1 of 1 -> **0 of 0** | 86.5 / 92.8 |
| F4 | 11 (9/12, 2/8) | 3 of 14 -> 3 of 14 | 73.6 / 81.9 |
| F5 | 6 (4/7, 2/13) | 5 of 11 -> 5 of 11 | 109.6 / 287.1 |
| **All** | **17** | **12 of 29 -> 8 of 25** | |

Exactly four classes changed against v7, each from false completion to an honest partial stop;
the 17 completions, the interruption figures (W03's) and every other trial are unchanged. With
the wiring alone (before the asks), 0 of 100 classes changed: all 203 executed steps recorded
`completed`, every failed run that reached execution `contradicted` or `not_done`.

Other measurements:

- **False partials**: 0 of 482 golden dispatch entries read as asking more than their capability
  gives (a test freezes it). `fct-06` ("propose a tool for my wish list") did, before the
  trigger rule: `factory.proposals`' own trigger takes those words.
- **The owner's last 30 days**, content-free (the words read in process by the rule only; counts,
  capability ids and ask kinds printed): 0 of 189 executed requests would read as partly done.
- **`vesper eval`** (golden v64): 704/740, recall@1 462/482, false dispatch 0.0%, 0 wrong, exit 0;
  the same 43 failing ids as the v64 record (no routing change, so no new record line).
- **`13_goal`** over 212 judged trial steps: p50 0.38 ms, p95 1.06 ms, max 8.1 ms (battery read
  just after: an upper bound). After execution, never on the always-run path.
- **Live, from a scratch home** (`tools/` and `tests/` junctions, scratch data): "extract the text
  from report.pdf and summarize it" ran `pdf.extract_text` by rule and said "Partly done: ...",
  "Not done: the summary you asked for." and "verified | partly done" at the terminal and on the
  page (headless Chrome through Playwright, a scratch `vesper ui` on 127.0.0.1): the headline in
  the warning colour, nothing overflowing at 390 px; without "and summarize it" it stayed a green
  "Done" with no line. `vesper trace --explain --no-text` printed its GOAL section.

### TDD and verification

Every test failed first for the intended reason (a missing module, field, page line or section,
or the old claim rule). Mutations, each run and restored: 7 of 7 in the engine (the ACTION test
caught an added repair loop as `[1, 1, 1]`), 4 of 4 in `core/goals.py`, 5 of 5 in the reader.
Suites run per commit are in each commit message. On the final code tree (`bd1037b` plus these
documents): full `pytest -q` **5,949 passed, 5 skipped (the opt-in live tests), 0 failed in
573 s** (AC at the end); `ruff check .` and `ruff format --check .` clean (622 files); `vesper
capabilities check` 128 specs valid; `.claude/stack.py check` ok; pre-commit on every changed path
passed.

### W01 acceptance, where it stands

- "Deliberately claim completion with an empty step history, a missing output, wrong content,
  stale evidence, or unmet constraints; verification must reject each": each is a test of the
  engine (`tests/test_verify_goal.py`).
- "Valid partial work is reported accurately": tested, live at the terminal and on the page.
- "A failed ACTION is never repeated as a generic repair": tested against a check that says a
  retry might help.
- **Not yet**: the remaining 8 false completions (F5's totals over blank, text or left-out cells,
  and F4's wrong message and missing attachment) need deterministic content checks; browser tasks
  do not yet report a hand-over as `handed_over`; read-backs of external state (calendar, mail)
  are checks today, not evidence with a shelf life; no quality assessment exists (none needed so
  far). W01 is not claimed complete.

## Implemented: W01 second part, goal checks and the remaining false completions

Branch `roadmap-w01-content`, from `36aff6d` (PR #60, merged at `b06ef63`). The eight false completions left
after the first part all passed every step's own checks: the operation did what was asked and its
output was right, while the request was not met. They belong on the goal verdict, never in the
verifier (a failed verifier on an ACTION would call a change that was made "failed").

| Commit | What |
| --- | --- |
| `4eda419` | **Goal checks**, the verifier's contract pattern: a spec's optional `goal_checks` (distinct names; unknown ones refused at registry startup), `verify.goal.goal_check` registration, a check reading the result, the parameters and a `GoalContext` (the words; the parameters of the request a "do the same for X" repeats) and returning `Finding`s or nothing when it does not apply. Each finding of a run that passed its own checks is a constraint on the verdict; a check that raises can say nothing, never a pass; none runs on an output that failed. The capability-authoring skill documents the field. |
| `15916af` | **`formula_total_holds`** (`xlsx.set_cell` 1.2.0): a single-column total read against the sheet after the edit. No number beside the range is left out, and the total is not inside it. A blank cell cannot be told from a missing value, so the check cannot say; text is left out. The rows share one unit (a column headed unit or currency). The total has a row of its own (a label other than a total's means a data row was replaced). On a repeat, the column has the heading it had in the file repeated. `session.Repeat` keeps the repeated request's parameters (`earlier`). |
| `b3ac2a0` | **`draft_attachment_holds`** (`gmail.draft` 1.3.0): a kept draft that says something is attached has nothing attached. **`mail_read_is_the_one_meant`** (`gmail.read` 1.2.0, which now reports `matched`): the newest of several matching messages cannot be confirmed as the one meant. |
| `468f9ec` | **`task_reached_its_end`** (`browser.task` 1.1.0, `routine.run` 1.1.0): a task that stopped (a question, a human check, a step that is the person's, a limit) is **handed over** with why; a finished one rests on the planner's own "done" and is **not confirmed**. Before, `task_ran_as_reported` passed both and both read "Done". A finding may say `over_to_you`; this is the first runtime source of the handed-over outcome. |

### Measurement (recorded, W01 second part)

[`results/workflow-trials-v9.json`](../src/vesper/eval/results/workflow-trials-v9.json): 2026-10-25
18:24 +05:30, commit `468f9ec` (clean), catalog v6, bge-small, generative models disabled,
network refused, AC, one run each.

| Workflow | Completed (routine / adverse) | False claims, v8 -> v9 | p50 / p95 ms |
| --- | --- | --- | --- |
| F1 | 0 (0/14, 0/6) | 0 of 0 -> 0 of 0 | 77.0 / 91.8 |
| F2 | 0 (0/15, 0/5) | 0 of 0 -> 0 of 0 | 348.3 / 3,344.6 |
| F3 | 0 (0/14, 0/6) | 0 of 0 -> 0 of 0 | 71.7 / 89.5 |
| F4 | 11 (9/12, 2/8) | 3 of 14 -> **0 of 11** | 61.6 / 67.3 |
| F5 | 6 (4/7, 2/13) | 5 of 11 -> **0 of 6** | 83.1 / 149.6 |
| **All** | **17** | **8 of 25 -> 0 of 17** (12 of 29 at W00's v7) | |

Each step was measured on all 100 trials before its commit:

- **The spreadsheet rules** changed exactly F5's five, each to an honest stop:
  - the wrong total: contradicted;
  - the blank cell: unverifiable;
  - the two units, the replaced row and the moved column: contradicted.
- **The mail rules** changed exactly F4's three: the attachment contradicted, and the two-matching cases unverifiable.
- **No completion was lost.** The 17 completed trials stayed completed at every step, so no trial was wrongly called "not as asked" or "not confirmed".
- **Other checks:**
  - `vesper eval` (golden v64) is unchanged after the three spec versions: 704/740, 0 wrong, exit 0, with the same 43 failing ids.
  - No executed golden entry runs a capability that has a goal check.
  - `13_goal` on `xlsx.set_cell` steps: p50 3.2 ms, p95 8.0 ms (it opens the workbook once more); every other step p50 0.17 ms (AC).
- **The owner's last 30 days** (content-free): 4 `browser.task` requests, all of which failed before running (the 2026-10-25 runtime refusal), so none would read differently.
- **Spreadsheet and mail edits from the past cannot be judged again**: their files and mailbox have changed since.

### TDD and verification (second part)

Every new test failed first: missing names, the check unregistered (which read as "cannot say"), no
`earlier`, a repeat read as completed without it. Mutations, each caught: 7 in the mechanism (with
duplicates allowed alone), 7 in the spreadsheet rules, 3 in the mail rules, 4 in the task check.
Two W00 trial tests stated the old baseline (a wrong total as a false completion); they now state
what is measured: the cells set, the independent check still failing, the verdict contradicted, the
trial an honest stop.

On the final code tree (`468f9ec` plus these documents), full `pytest -q`: **6,013 passed, 5
skipped (the opt-in live tests), 1 failed in 595 s** (AC). The failure is
`tests/test_remote.py::test_one_microphone_at_a_time`, a 5 s client `TimeoutError` on
`/api/voice/start` under the full run's load: the known timing-sensitive test, which this branch
does not touch (no change under `api/`, remote or voice). Run alone it passed 3 of 3 (1.0, 1.0 and
4.5 s), and `tests/test_remote.py` whole passed 68 of 68. Ruff check and format clean (626 files);
`vesper capabilities check` 128 specs valid; `.claude/stack.py check` ok; pre-commit on every
changed path passed.

### W01 acceptance, assessed

- **Every deliberate false claim the acceptance names is rejected**: each one, from an empty step history to an unmet constraint, is a test of the engine (`tests/test_verify_goal.py`).
- **Valid partial work is reported accurately**: tested, and checked live at the terminal and on the page.
- **A failed ACTION is never repeated as a generic repair**: tested against a check that claims a retry might help.
- **The build list**:
  - the contract, the evidence and the separate recorded fields;
  - final checks that re-read artifacts and state (files, the sheet after the edit) instead of trusting a step's report or the planner's "done";
  - partial, unverifiable and handed-over outcomes, all now given at runtime;
  - deterministic checks only, with quality assessment kept apart and never overriding a hard check;
  - the composite and browser-task verification the package names.
- **Runtime evidence**: the 100 trials went from 12 false claims of 29 to 0 of 17.

**W01 is marked complete**, with its limits stated:

- **The asks reader** knows three kinds (summary, assessment, suggestion).
- **Goal checks exist for 5 capabilities** (`xlsx.set_cell`, `gmail.read`, `gmail.draft`, `browser.task`, `routine.run`); others are judged by their own checks and outputs.
- **A finished browser task is never confirmed**: nothing reads the page's end against the request yet.
- **No quality model exists**; none was needed, and one would need calibration against the owner's ratings.
- **These are synthetic fixture results**, not the owner's daily success rate.

## Next concrete step

1. **The owner's two W00 items**: a short live check of each connector the workflows use, with
   the owner's yes, and a manual-baseline timing of one F4 and one F5 run.
2. **W02 implementation is built**: [task-authority.md](task-authority.md) records its remaining
   owner live trials and the unchanged-element/changed-click-handler limit. W02 remains unchecked.
3. **W03 implementation is complete**: [durable-recovery.md](durable-recovery.md) records the
   supported recovery boundaries, privacy policy, verification and field-validation limits.
4. **W04's implementation is built**, including F5, planning, one revision, progress, stopping
   and reviewed chain drafts. Its acceptance follow-up is verified within its stated limits.
5. **W05 is merged**, with [current-memory.md](current-memory.md) recording its acceptance,
   commands and upgrade/erasure limits. **W06 implementation is complete and verified**;
   [PR #79](https://github.com/eswaroy/vesper/pull/79) awaits owner review/merge. Its evidence is
   in [communication-workflows.md](communication-workflows.md).
   Then continue to **W07**, preserving W01-W06's normal paths and their stated limits.

## W03 continuation: durable recovery (2026-10-31)

Continued Claude's uncommitted slice 1 on `roadmap-w03`. Full design, persisted-copy audit,
failure matrix, commands and limits: [durable-recovery.md](durable-recovery.md).

Implemented both W03 slices: operation ledger/read-back, interrupted-request traces and owner
settlement; Kaggle start journalling; checkpoint encryption and spill protection; composite
version/input/output validation and cancellation; derived queue/task forgetting and retention.
The audit also closed the trace enqueue/commit gap, the worker terminal-trace/queue-finish gap,
ambiguous remote-network failures, incomplete composite ACTION replay, task-path traversal and
the string sensitivity labels used by actual queue JSON. Recovered jobs now finish DONE.

Measured golden v64: 704/740 routing, 462/482 recall@1, zero wrong dispatches, 17/17 execution
cases verified, zero generative calls. Stable 100 synthetic workflow trials: F4 11/20 and F5
6/20 completed, F1-F3 0/20; zero false completion claims and zero unapproved changes. The
after-write/export/Kaggle retry paths report recovered; incomplete whole-workflow behavior
still belongs to W04 and later. Fixture trials do not measure the owner's daily success rate.

417 focused tests passed after the recovery/privacy audit; the last queue-compatibility
regressions pass separately. Repository-wide verification and PR details are recorded in the
W03 handover before handoff.

The next development package is W04, starting with its task contract before a selected explicit
workflow composite, then bounded dynamic planning. The owner's W00 live checks and W02's
documented remaining acceptance items remain open; W03 does not silently close those.

## W04 started: task-contract prerequisite (2026-10-31)

W03 is pushed and open as [PR #73](https://github.com/eswaroy/vesper/pull/73). Development moved
to `roadmap-w04-task-contract`. The first slice adds a typed intent/goal/input/output/checks/
sensitivity/authority/bounds/questions contract to the existing composite runner and protected
workspace. Trace summaries are content-free; incompatible intent/static wiring cannot silently
reuse a checkpoint. Full details, migration behavior, tests and the remaining implementation
order are in [bounded-delegation.md](bounded-delegation.md). W04 remains in progress.

## W04 continued (2026-10-31 to 11-01, Claude Code, Opus 5.5)

On `roadmap-w04-task-contract`, uncommitted: the bounds decision for Codex's contract (a ceiling,
not intent; the stricter of saved and asked on resume), F5 as one request (`xlsx.add_total`,
`xlsx.locate_total`, `core/totalwords.py`; golden v65), the task's actual bounds
(`CompositeStatus.EXHAUSTED`), a bounded plan (`core/planner.py`, prompt `plan-1`), honest
verdicts for a request in parts (`goalwords.parts_not_done`), trial catalog v7 (105 trials) and
attack catalogue v5. Found live and fixed: two-part requests dispatched to their first part's
capability and judged completed (6 of 8 in the first probe). Every number, test and limit is in
[bounded-delegation.md](bounded-delegation.md), "Where W04 stands". PR #74 holds slices 1-5;
replanning from the failed step is slice 6 on `roadmap-w04-replan` (PR #75), stacked on it;
progress with a stop between steps (slice 7) and promotion of repeated chains (slice 8) are on
`roadmap-w04-progress`, stacked on that. Next: a live planning evaluation slice.

## W04 acceptance follow-up (2026-11-01, Codex)

PRs #74-#76 are merged (`origin/main` at `5031588`). On `roadmap-w04-acceptance`: the remaining
meaning-dispatched false completion now gets an unmet coverage requirement; a repeatable
twenty-case live planning slice uses scratch files and an explicitly empty desktop; an
interrupted dynamic plan resumes verified work. Latest live result: 8/12 supported chains
completed, 0 false completions, 0 wrong plans run, 20/20 requests traced. See
[bounded-delegation.md](bounded-delegation.md) for exact measurement boundaries and final
verification. W05's full plan is [current-memory.md](current-memory.md).

Final evidence: the full run had 6,429 passed, 5 skipped and the known remote-microphone
readiness timeout. Its external readiness dependency was isolated without changing production
behavior or the deadline; the subsequent 139-case focused group passed. Golden remains
713/749 with zero wrong dispatches and 17/17 execution cases verified. The final twenty-case
live planning result has 8/12 supported chains completed, no false completions or wrong plans
run, and every request traced. W04 is marked complete within the bounded scope in its handover;
W00/W02 field acceptance remains open. Commit/PR details follow when available.
