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
| 0. The decision records and this handover | done | `3d14fb3` |
| 1. `reminders.create`, `.list`, `.complete`, `.cancel` | done | (this commit) |
| 2. `web.search` (Tavily) | next | |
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

### 4.1 `reminders.*` (2026-10-09)

What it does and why it is classified as it is: `documents/capability-expansion.md`, section
"The owner's assistant capabilities".

- **The rules** live in `memory/reminders.py`, along with the store:
  - `read_due` reads a stated day and time. Anything it cannot read for sure comes back as a
    note, never as a moment.
  - `asked` reads the words of the reminder itself. "remind me what/how ..." and anything
    naming a calendar are left out.
  - `reference` reads which reminder is meant: `#N`, or some of its words.
  - `ReminderStore` is encrypted with the trace key, as `facts.sqlite` is.
- **The handlers** are `capabilities/tools/reminders.py`, and **the checks**
  `verify/checks/reminders.py`: `reminder_is_kept`, `reminder_closed_as_asked` and
  `reminders_listing_holds`, each reading the store back. There are four specs, at 1.0.0.
- **The command**: `vesper reminders`. `delete` asks first; the others are reversible.
- **Elsewhere**: the briefing counts what is due today or overdue. `purge` and `forget` remove
  the reminder a request made, keyed by `reminder_id`, which only a create result carries.
- **The display**: `reminders`, the 16th display, rendered in `app.js` and in `cli/request.py`
  with the same words. vesper-7e (the UI session) reviewed it and asked for nothing to change.
  It will add the display to the UI handover's inventory once this reaches `main`, and asked
  that this branch leave `cli/pill.py` and `documents/ui-frontend-state-of-the-build.md` alone.
- **On the gate**: `spec.undo_note`, the APP_STATE wording, and `interpreter.reminder_reply`
  (the record explains why).
- **The golden set, v29**: 17 new entries (`rem-01..12`, `neg-82..86`), plus the four ids in its
  capability list. After the change: 269 entries, routing 87.7%, recall@1 89.2%, false dispatch
  0.0%. There is 1 wrong, `env-08`, which fails only in a worktree; known misses now include
  `neg-82`. Spec copies stay at 66; two anti-examples were reworded when
  `test_golden_copies` caught them. Recorded in `golden.jsonl`.
- **Checked by hand** on a scratch `VESPER_HOME`, with `tools/` and `tests/` as junctions.
  - **From PowerShell**:
    - `--dry-run` shows the gate.
    - With no terminal, nothing runs (exit 2); `--yes` keeps the reminder (due Sat 10 Oct
      09:00, read correctly on Fri 9 Oct).
    - "add a task: ..." asks nothing. "todo: book the vet at 5" keeps the words and says why
      no time was set.
    - The list, done, cancel by number and by words all work. "cancel the reminder" got the
      model's false denial, and was then fixed by the rule (exit 0, "read by a rule").
    - `vesper reminders --all` and `vesper briefing` ("1 reminder(s) due today or overdue")
      both work.
  - **On the page**: the real `vesper ui` (`--port 0 --no-pill --no-browser`) in headless
    Chrome, driven over the DevTools protocol with a throwaway profile. The gate shows its
    reason, undo and cost, and "Go ahead" ran it. The `reminders` component rendered for a
    create, a task and the list, and the rule answered "cancel the reminder". No JavaScript
    exception.
- **Tests**: `tests/test_reminders.py` (71), plus 2 in `test_confirm.py`. The full suite:
  3287 passed, 4 skipped (opt-in), 1 failed, the worktree-only
  `test_tool_env_diagnose_error` case from the baseline; `ruff` is clean and 54 specs are
  valid.

## 5. Questions for the owner

Asked 2026-10-09, before any code (verbatim in the records): the search service (**Tavily**),
what may go to the owner's own Google account (**up to HIGH; CRITICAL never**), and how `vesper
undo` reverses a change on Google's servers (**an additive table in the same journal**). Open,
to ask before the owner creates the OAuth client: whether to add `gmail.compose` (drafts need
it), and "Testing" (7-day refresh tokens) or "In production" (unverified, personal use).

Open from deliverable 1, and left as it is meanwhile: **should "remind me to ..." stop asking
"Go ahead?"** It asks because side-effect rules v4 read "remind" as setting an alarm (section
4.1). Making it stop means changing those versioned safety rules, with a new measurement of
the derived slices and the private samples. That is the owner's call, not this branch's.
"add a task: ..." already asks nothing.

## 6. Commands for the next session

From `../vesper-assistant`: `.venv\Scripts\python.exe -m pytest -q`, `.venv\Scripts\ruff.exe
check .`, `.venv\Scripts\python.exe -m vesper.cli.main capabilities check`.
