# Confirmation gate, dry-run and request outcomes — Phase 2, step 3

*2026-09-18. Code: `src/vesper/safety/confirm.py` (the gate), `core/orchestrator.py::run_request`
(stage 12), `cli/request.py` (`AskToConfirm`, `print_gate`, `--yes`, `--dry-run`),
`memory/schema.py` (migration 4). Rules: `.claude/skills/action-safety` §5.*

Invariant 6 — every mutation is reversible or confirmed. Step 2 built the reversible
half (the undo journal). This step builds the other half, and fixes two Phase 1
findings on the way: the gate decides by **where** a write goes (finding 4), and
`error` holds real failures only (finding 7).

## When vesper asks

The gate runs between parameters (stage 9) and execution (stage 13). It is pure: it
reads the spec, the side-effect assessment (step 1) and the parameters, and decides.

| Situation | Asks? | Can `--yes` pre-approve it? |
|---|---|---|
| Effective level IRREVERSIBLE (declared, or raised by the words) | yes | **never** |
| Spec `confirmation: ALWAYS_CONFIRM` | yes | **never** |
| Spec `confirmation: CONFIRM` | yes | yes |
| APP_STATE | yes | yes |
| FILESYSTEM_WRITE reaching the person's files: an ACTION, or `--out` | yes | yes |
| The words ask for FILESYSTEM_WRITE or more beyond the spec | yes | only below IRREVERSIBLE |
| A TOOL writing only into `data/runs/<run id>/` | **no** | — |

"Never" is enforced in `settle`, in code, not in configuration: a config value that
could disable it eventually would be. With no terminal to ask in (a pipe, a script, a
hook), nothing runs, and the trace says so.

## What it shows

The same plan for a confirmation and for `--dry-run`:

```
doc.convert asks first, because:
  - your request mentions deleting, which always asks first; doc.convert itself only
    does writing new files and will not do that
  reads   C:\...\three_page.pdf
  writes  a new folder of its own under data/runs/ (nothing of yours changes)
  undo    nothing of yours changes; its output stays in vesper's run folder
  cost    about 510 ms (p95 790 ms), on this machine, $0.00
```

- **reads**: every path parameter that must exist, exactly.
- **writes**: vesper's run folder, and the `--out` destination with the rule it follows.
  An ACTION's exact list of changes comes from its handler's plan, which step 4 adds.
- **undo**: `vesper undo` when the journal records it; otherwise what stays untouched.
- **cost**: from the spec's measured `cost_model`, never a guess.
- When the words raise the level, the reason names **only what goes beyond the
  capability**, in plain words, and says the capability will not do it. It does not
  also claim the run "cannot be undone": what runs is the capability, which can.

## Outcomes (finding 7)

`run_request` used to write `error` for "nothing matched", a missing parameter, an
unasked question and a dry run, so any metric computed as `error IS NOT NULL` counted
designed behaviour as failure. The finding was broader than first reported, and
`vesper ask` did the same for an egress refusal and a cancellation.

Migration 4 adds `outcome` and `outcome_reason`. `error` now holds real failures only:
a run that did not work, a result that could not be copied, an undo that left changes.

| Path | Outcomes | `error` set on |
|---|---|---|
| `vesper "…"` | executed, failed, needs_input, ambiguous, no_capability, unavailable, dry_run, declined | failed |
| `vesper ask` | answered, failed, blocked, cancelled | failed |
| `vesper undo` | undone, partly_undone, declined, nothing_to_do | partly_undone |

**Checked against the live store** after the change: every request row written since
migration 4 has an outcome, and none carries `error` on a non-failure outcome (0 rows).
The 18 earlier rows keep `outcome` NULL and the old meaning of `error`. No existing
metric or report queried `error` (checked across `src/`), so nothing had to be
reconciled. `vesper eval` does not read traces and is unchanged.

## Measured

| | |
|---|---|
| `decide` | p50 0.011 ms, max 0.033 ms |
| Golden-set dispatches that would ask | **2 of 41**: `mdocx-03` (always — "…a .docx I can send"), `bundle-01` ("…paste it into a chat") |
| `vesper eval` | unchanged: routing 92.7%, recall@1 95.1%, false dispatch 0.0%, 14/14 verified, 0 model calls |

## Choices made under the standing rules

- **The autonomy dial is not built.** Promoting a capability to run without asking is a
  stop-and-ask item in the guardrails; the gate records every answer (approved,
  rejected, pre_approved, no_terminal, not_asked) in `side_effect_detail.gate`, so a
  dial can be computed from real history when the owner wants one.
- **`--yes` never covers IRREVERSIBLE**, even though it is typed per request: a flag in
  a script or a trigger is exactly the remembered choice invariant 6 forbids.
- **`--out` asks**, as the owner's rule says (a write outside vesper's run folder), and
  `--yes` may pre-approve it: the copy never overwrites and is undoable.
- **The words' raise asks only at FILESYSTEM_WRITE and above.** A pasted traceback
  containing a URL raises a read-only diagnosis to NETWORK; asking for that would be
  noise, and the capability fetches nothing.
- **`reversible` in the decision describes the capability**, not the words: a
  conversion requested alongside "delete" is still a reversible conversion.
- **`vesper ask` got the same `error` rule** as `run_request`, for consistency; the
  owner's list named `run_request` only.
- **A failed `--out` copy after a verified run is a failure** (`outcome = failed`,
  `error` says what was not copied): the person asked for the copy and did not get it.
- **Known quirk, left alone:** under Git Bash, `< /dev/null` is Windows' `NUL`, which
  Python reports as a terminal. The prompt then appears and reads end of input as "no".
  Safe — nothing runs — and the Phase 1 disambiguator behaves the same way.
