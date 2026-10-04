# The local web front end — state of the build

*The running handover for branch `ui-frontend`, started 2026-10-04 (checked against the system
clock) from `origin/main` at `ab39439` (the merge of `phase-6`, PR #28). Why this work exists,
what it pulls forward from Phase 10 and what it does not: `documents/ui-frontend-decision.md`.*

## 1. State

| Deliverable | State | Commit |
|---|---|---|
| 0. Decision record and inventory | done | `d5fc9fa` |
| 1. Entry points `ui` and `ui_voice`, their surfaces, every list of a person's entry points | done | (this commit) |
| 2. The server, `vesper ui`, the session thread, the display-driven renderer | | |
| 3. The motion page (spiral, prompt box), measured frame rate | | |
| 4. The colon commands' views: undo, why, ratings, briefing, models, gaps, jobs, triggers | | |
| 5. Voice through the page | | |
| 6. Compare and `:ask` | | |

## 2. Baseline, before any code (2026-10-04, on AC power, 74%)

| Check | Result |
|---|---|
| `pytest -q` | 3063 passed, 4 skipped (all opt-in: 2 live providers, Credential Manager, the real Recycle Bin), 174 s |
| `ruff check .` / `ruff format --check .` | all passed / 366 files formatted |
| `vesper capabilities check` | 50 specs valid |
| `vesper triggers check` | 7 specs: 6 active, 1 planned; valid |
| `vesper eval` | golden set v28, 252 entries: routing 86.9%, recall@1 88.4%, **false dispatch 0.0%, 0 wrong**, refusal 84.1%, route accuracy 84.9%, 15/15 executed and verified, 0 model calls; no held-out slice reported (none drawn yet) |

**The PowerShell parity check.** Every later commit re-runs one script and diffs it against
this baseline: on a **fresh scratch home** (`VESPER_HOME`, `tools/` and `tests/` linked by
junction, a new folder per run that is never deleted, because deleting a folder that holds a
junction can reach the real `tools/`), it runs `vesper --version`, `--help`, bare `vesper`,
`vesper shell`, a real request (`extract the text from report.pdf`), a `--dry-run` and a `--yes`
action (`fs.make_folder` inside the scratch folder), `vesper undo --list` and `undo --yes` (the
folder is made, then gone), `what can you do` (a rule), `vesper ui --help`, `voice check`,
`tray --startup-command`, `jobs`, `triggers`, `trace --stats --no-text`, and a scripted shell
session (`:help`, a request, `:why`, `:undo list`, `:good`, `:exit`). Output is normalised for
ids, timings and dates; two runs of unchanged code are identical. The script lives in the
session's scratchpad; its exact list is above so any session can rebuild it.

Expected differences, accepted by the owner: `vesper --help` gains one line (`ui`), and
`vesper ui --help` prints the new command's help instead of the bare-request parser's (before
this work, `vesper ui` was a request: a free model answered "How can I help you today?").

## 3. Decisions and why

In `documents/ui-frontend-decision.md`: the server (standard library, Server-Sent Events, POST),
the session thread (a subclass of the tray's `RequestRunner`, no line of `overlay.py` changed),
the two entry points and the new `HEARD` surface (the owner's choice), voice captured in the
page and heard on this machine, the launch code and cookie, and what is deliberately left out.

## 4. Deliverables as built

### 4.1 The two entry points (deliverable 1)

- `core/enums.FIXED_ENTRY_POINTS` gains `ui` (typed into the page) and `ui_voice` (spoken into
  it, transcribed on this machine).
- `safety/confirm.Surface` gains one field, `heard` (the words were transcribed, not typed),
  true for `SPOKEN` and the new **`HEARD`** surface: can ask, may **not** confirm what always
  asks, asks at **every** dispatch, answered by a click on the page. `SURFACES["ui"] = WINDOW`
  (its four fields fit exactly: the tray's prompt window and the page are the same kind of
  place), `SURFACES["ui_voice"] = HEARD`. `HEARD_ENTRY_POINTS` (`voice`, `ui_voice`) replaces
  `SPOKEN_ENTRY_POINTS` in exactly one place, the orchestrator's `_worth_reading` (a heard
  request nothing dispatched is always read by the interpreter); `SPOKEN_ENTRY_POINTS` stays
  `{"voice"}` for what is genuinely spoken aloud (short answers, questions put by voice).
- The decline reason for `ui_voice` says what is true there ("a spoken request never runs it:
  send it typed"); `voice` keeps its sentence word for word.
- Every list of a person's entry points names both: `eval/holdout.PERSON` and `_SOURCES`
  (`typed` / `spoken`), `eval/metrics.PERSON`, `memory/corpus/conversations.LIVE_ENTRY_POINTS`.
  A new test (`test_every_person_list_names_the_same_entry_points`) ties them to one rule:
  where a person makes a request is where a person can be asked.
- `cli/ask.latest_by_you` is left alone (it does not include `hotkey` either; widening it would
  change what `vesper rate good` rates in PowerShell).

Tests (`tests/test_ui_entry_points.py`, `tests/test_surfaces.py`): the same words through `cli`
and `ui` give identical decision and execution columns (17 compared) and identical gate
reasons, with only the recorded surface differing (`terminal` / `window`); a `ui_voice` request
asks even when typed it would not, runs once approved, and never runs what always asks (not
even with pre-approval, nobody asked); the interpreter reads every heard request and a typed one
only when something came near.

**Numbers.** pytest 3075 passed, 4 skipped (12 new); `vesper eval` identical to the baseline
line for line apart from latency (resolve p95 0.91 -> 0.92 ms); the parity check identical.

## 5. Mistakes and the guard each now has

- **A scratch home holds a junction to the real `tools/`** (3 GB: LibreOffice, the models,
  llama.cpp). The first draft of the parity script ended each run with `rm -rf` on the scratch
  home; it was caught before it ran a second time, the junction removed with `rmdir` (which
  removes the link, never the target) and `tools/` checked intact. Guard: the script makes a new
  folder per run and contains no delete command at all.

## 6. What only the owner can do

(Filled in as each deliverable lands.)

## 7. What comes next

Deliverable 2: the server, `vesper ui`, the session thread and the display-driven renderer.
