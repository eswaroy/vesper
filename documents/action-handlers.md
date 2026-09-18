# ACTION handlers, tier 1: the file operations — Phase 2, step 4

*2026-09-18. Code: `src/vesper/capabilities/actions/filesystem.py`, `core/executor.py`
(`plan_action`, the ACTION branch of `execute`), `verify/checks/actions.py`,
`core/orchestrator.py::run_request` (stage 10), `cli/request.py` (display forms).*

With the undo journal (step 2) and the confirmation gate (step 3) in place, the executor
now runs ACTIONs. This step builds the operations `fs.organise` needs — make a folder,
move, rename, send to the Recycle Bin — and the contract every ACTION follows.

## The contract: plan, then apply exactly that plan

| Phase | What it does | Touches the disk? |
|---|---|---|
| `plan_action` (stage 10) | validates parameters and preconditions, calls the handler's `plan(**params)`, returns the exact changes | reads only |
| gate (stage 12) | shows every change (30 at the prompt, all with `--dry-run`) and asks | no |
| `execute(..., journal=, trace_id=, plan=)` (stage 13) | applies *that* plan through the journal, then verifies | yes, journalled |

So what the person confirms is what runs. The executor refuses an ACTION without all
three of journal, trace id and plan. It runs in process (an ACTION needs the real
filesystem), once: no repair retries, because moving files again is not a repair, and no
timeout thread, because a batch stopped halfway would leave a worse state than one that
finishes, and every change is journalled either way. A plan with nothing in it is the
`nothing_to_do` outcome; nothing is asked and nothing runs.

## The operations

`FilePlan` validates each operation against the disk **and against the changes planned
before it**: a folder planned earlier counts as existing, a file planned to move away
counts as gone, a name already claimed counts as taken. Nothing ever overwrites; a clash
is refused while planning, when refusing costs nothing. `apply` makes the changes in
order through the journal primitives, which re-check the disk at that moment: a change
that no longer fits (a file gone, a name taken since) is skipped with its reason and the
rest continue, all undoable.

Refused whatever the request: relative paths, a drive root, `Windows`, `Program Files`,
`ProgramData`, `$Recycle.Bin`, the home folder itself, and vesper's own folder. A path's
folder is resolved, so a junction into a system folder is seen for what it is.

## Verification

Every claim in the result is re-derived, never trusted:

- `changes_are_journalled` — each applied change has its own journal row, `done`, for the
  same target. A missing row is a failure: a change nobody could undo.
- `changes_took_effect` — each change's postcondition holds on the disk now, judging every
  path by the **last** change that touched it (`a → c` then `b → a` legitimately leaves
  `a`).
- `every_planned_change_applied` — a partial run fails verification and says what it left;
  the rest stays done and undoable.

## Measured

| | |
|---|---|
| Plan 306 changes (6 folders, 300 moves) | **478 ms** (was 11.3 s — see below) |
| Apply and verify them | 1,221 ms, verification 120 ms, succeeded |
| `vesper eval` | unchanged: routing 92.7%, false dispatch 0.0%, 14/14 verified, 0 model calls |
| Tests | 1,167 passed |

**The first version planned 306 changes in 11.3 s.** Profiling showed two causes: every
`exists()` check scanned every path vacated so far with `Path.is_relative_to`
(quadratic), and every check resolved the person's home and vesper's home from disk
again. Now a set lookup per ancestor, and the two homes plus each folder resolved once.
A regression test keeps 300 files under 3 s.

## Choices made under the standing rules

- **The operations are handler building blocks, not four new capabilities.** The binding
  swap record says `fs.organise` is the only ACTION in the twelve and anything beyond the
  twelve needs gap-detector evidence; registering `fs.move`, `fs.rename`, `fs.mkdir` and
  `fs.trash` would add four.
- **Two phases instead of one handler call**, so the gate can show the exact changes before
  anything happens, and so what is confirmed is what runs.
- **A change that no longer fits is skipped, not the whole run stopped.** Every change is
  journalled; stopping halfway would leave the same partial state with less done and the
  same undo. The run is reported as failed verification, with the count and first reason.
- **No repairs and no timeout thread for ACTIONs**, for the reasons above.
- **Refused locations are fixed in code**, not configurable.
- **Three new `display:` forms** (`changes`, `skipped`, `hidden`), validated at load like
  the existing three, so the CLI renders an ACTION's result without branching on class
  (invariant 4).
- **A refusal while planning is reported like a tool's precondition failure**
  (`outcome = failed`, `error` says why), consistent with Phase 1.
