# Assistant capabilities — state of the build

*The running handover for branch `assistant-capabilities`, started 2026-10-09 (checked against
the system clock) from `origin/main` at `37b1eea` (the merge of `ui-polish`, PR #32).
`origin/capability-expansion` holds nothing `main` lacks, so the branch starts from `main`. Why
this work exists and what it does not do: `documents/capability-expansion.md` (its section
"The owner's assistant capabilities") for `reminders.*` and `web.search`, and
`documents/google-integration-decision.md` for the Google sign-in, `gcal.*` and `gmail.*`.*

## 1. State

| Deliverable | State | Commit |
|---|---|---|
| 0. The decision records and this handover | done | (this commit) |
| 1. `reminders.create`, `.list`, `.complete`, `.cancel` | next | |
| 2. `web.search` (Tavily) | | |
| 3. The shared Google sign-in, and remote undo | | |
| 4. `gcal.create_event`, `.move_event`, `.cancel_event` | | |
| 5. `gmail.search`, `.read`, `.draft`, `.send` | | |
| 6. The recall fix (`core/past.py`'s cues) | | |

## 2. Baseline, before any code (2026-10-09, on AC power, 81%)

| Check | Result |
|---|---|
| `pytest -q` | **3213 passed, 1 failed, 4 skipped** (opt-in), 243 s. The failure is `test_tool_env_diagnose_error.py::...[! [rejected] ...]`, which fails **only in a git worktree** (`.git` is a file there; `documents/local-models-state-of-the-build.md`, section 7) |
| `ruff check .` | all passed |
| `vesper capabilities check` | 50 specs valid |
| `vesper health --dry-run` | 32 passed, 13 skipped, 4 follow their steps, 1 not configured (Bluesky's keys); 21.1 s |
| `vesper eval` | golden set v28, 252 entries: routing 86.9%, recall@1 88.4%, **false dispatch 0.0%**, refusal 84.1%, route accuracy 84.9%; executed 15, 14 verified (`env-08`: the same worktree artifact) |

## 3. How this branch is worked on

In its own git worktree, the sibling folder `../vesper-assistant` (the main tree holds the UI
session's `ui-polish`): a three-line `.venv` whose `.pth` puts the worktree's `src` first and
chains the main `.venv`'s packages (so the sandbox's `python -I` child runs this branch's code),
copies of the pre-commit hook launchers in its `.venv\Scripts`, and `tools/` and `models/` as
junctions to the main tree's. Live checks run against a scratch `VESPER_HOME`, never the owner's
`data/`. Sessions told on 2026-10-09: vesper-db (wrote the brief; no files in flight) and
vesper-7e (the UI session; asked that this branch's CLAUDE.md bullet not sit next to the UI and
local-models bullets, and to be told before a new output display is committed).

## 4. Deliverables as built

## 5. Questions for the owner

Asked 2026-10-09, before any code (verbatim in the records): the search service (**Tavily**),
what may go to the owner's own Google account (**up to HIGH; CRITICAL never**), and how `vesper
undo` reverses a change on Google's servers (**an additive table in the same journal**). Open,
to ask before the owner creates the OAuth client: whether to add `gmail.compose` (drafts need
it), and "Testing" (7-day refresh tokens) or "In production" (unverified, personal use).

## 6. Commands for the next session

From `../vesper-assistant`: `.venv\Scripts\python.exe -m pytest -q`, `.venv\Scripts\ruff.exe
check .`, `.venv\Scripts\python.exe -m vesper.cli.main capabilities check`.
