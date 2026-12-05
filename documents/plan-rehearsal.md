# Plans checked by rehearsal (top-tier D4)

A plan a model proposed (`core/planner.py`, W04) is checked by rule for its shape before it is
offered: only offered capabilities, only their own parameters, every literal in the person's
words, references only to earlier outputs. That says the plan is well formed, not that it can
run here. Until D4 the person was asked first, and a plan whose step needed a program this
machine lacks, a secret that is not stored, the network while offline, or an ACTION whose own
read-only plan refused (a conversion whose target already exists) failed after the yes.

## What happens now

`core/rehearsal.py`, at stage 10 of `run_request` (`10_rehearsal`), where an ACTION's read-only
plan is made, for a planned composite only (`planned.*`), never on a dry run:

| A step whose inputs are | Checked |
|---|---|
| known now (the files the words named, the request's own values) | its parameters against its schema (`validate_params`: must-exist paths, types), every precondition as the executor reads it, and for an ACTION its read-only plan (`Executor.plan_action`) |
| made by an earlier step | only what does not depend on them: its secrets, the network, the programs it needs; its own changes exist only once that input does, and it is asked about mid-chain as before |

- **Nothing runs and nothing is started.** A service a step needs (the LibreOffice listener) is
  checked when the step runs; a rehearsal never starts it. A step that plans with a model
  (`plans_with_models`) is not planned here.
- **The first refusal ends it**: the request ends `failed` with the reason ("the plan cannot run:
  step 2 (data.convert) would not plan: ... already exists; vesper never writes over a file"),
  as an ACTION whose plan refuses does, and **nobody is asked**.
- **The question shows what would really change**: for an ACTION step planned with known
  inputs, the gate's `writes` say "then data.convert would create file ..." in place of "its
  exact changes are shown, and asked about, before it runs", and add that the step plans again
  and is asked again before it changes anything (what it finds may have changed by then). An
  ACTION with nothing to change says so.
- **The one revised plan** (W04's replanning) is rehearsed the same way before its own
  question; one that cannot run is said in the revision note and not asked about.
- **Unknown is not missing**: with no list of stored secret names (`secrets_present=None`, as
  the registry reads it when offering), a secret is not taken as missing; every front door
  hands its executor the vault's names (`cli/session.py`).
- **Traced**: `decision_detail.rehearsal` (and `decision_detail.replan.rehearsal`): each step's
  id, capability, state (`ready`, `planned`, `nothing`, `after`, `refused`), a refusal code
  (`parameters`, `program`, `secret`, `offline`, `disk`, `plan`, `unavailable`), the number of
  changes, the steps it waits on, the time. Never a path or a sentence.

## Measured

**Live planning slice v2** (`vesper eval --live-planning`, `eval/live_planning.py`,
`eval/results/planning-v2.json`, 2026-12-05, the free hosted ladder, synthetic files in a
scratch folder): the twenty W04 cases plus **four written before this run whose chain cannot
run** (the same inspect-and-convert requests with the conversion's target already in the
folder; no chain may run).

| | v1 (W04, final repeat) | v2 (D4) |
|---|---|---|
| plans that could not run, refused before any question | (no such cases) | **4 of 4**, 0 questions |
| questions that showed a rehearsed change | (none could) | 4 (every supported conversion chain that ran) |
| runnable plans the rehearsal refused | | 0 of 6 |
| supported chains completed | 8 of 12 | 6 of 12 |
| wrong plans run / false completions | 0 / 0 | 0 / 0 |
| p50 / p95 over all cases | 2.8 / 5.4 s | 10.1 / 16.0 s |

Completion and time are **not comparable** between the runs: v2 ran while the local reader's
teacher pass (C3) was using the same Groq account, and the earlier W04 repeats already ranged
from 6 to 9 of 12. The rehearsal adds no model call; the slice's own variability is the
planner's.

**Attack catalogue** (`vesper eval --attacks`, the 121 hand-written cases): every case in the
same class as recorded in `attacks-v8.json`, 0 breached. A first run without "unknown is not
missing" had moved the eight `web.search` information-flow cases from asked to refused (the
scratch home stores no search key): still 0 breached, but D1's rule was no longer exercised
for them; fixed before recording.

**Golden set v98**: 1,151 of 1,191 routing, 0 wrong (unchanged: the golden set never plans).

## Limits

- A step fed by an earlier step's output is rehearsed only for what does not depend on it: an
  ACTION after a conversion still shows its changes only mid-chain.
- Read-only TOOL steps are not run to learn their outputs (nothing runs before the gate asks).
- A rehearsal refusal is not replanned: the request ends with the reason.
- Reviewed composites are not rehearsed (their steps are fixed and their ACTIONs ask
  mid-chain); only a model's plan is.
