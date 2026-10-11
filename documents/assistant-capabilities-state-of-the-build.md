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
| 1. `reminders.create`, `.list`, `.complete`, `.cancel` | done | `efc505b` |
| 2. `web.search` (Tavily) | done | `9083ba3` |
| 3. The shared Google sign-in, and remote undo | done | `482f961` |
| 4. `gcal.create_event`, `.move_event`, `.cancel_event` | done | `e95a661` |
| 5. `gmail.search`, `.read`, `.draft`, `.send` | done | `baeffc9` |
| 6. The recall fix (`core/past.py`'s cues) | done | `f954eab` |
| 7. The new capabilities on the web page (the owner's request of 2026-10-09) | done | `81db3e8` (merged: PR #37) |
| 8. Reminders as spoken (a live miss, 2026-10-10), branch `assistant-fixes` | done | `d7c7dc9` (merged: PR #38) |
| 9. "the reminder" and "8.50am" (a second live miss), branch `reminder-phrasing` | done | `d6854b0` (merged: PR #39) |
| 10. Every capability wired: no model denials, spoken mail, the audit, branch `assistant-wiring` | done | `4064b0f` (merged: PR #40) |
| 11. Emails vesper writes, reminders said when due, local readers measured, branch `email-and-alerts` | done | (this commit) |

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

### 4.2 `web.search` (2026-10-09)

What it does, why, and what building it found: `documents/capability-expansion.md`, the
section "`web.search`".

- **The handler** is `capabilities/tools/websearch.py`. It runs in process, reads the key from
  the vault (seam `vault_factory`) and makes one `web.post_json` call. It lists only `http` and
  `https` results, once each, and turns a 401, 403 or 429 answer into a plain sentence.
- **The check** is `web_results_hold`, in `verify/checks/lookup.py`.
- **The spec** is `web_search.yaml` at 1.0.0: `intent.needs: [query]`, two triggers, and one
  anti-trigger for papers, repositories and models.
- **The rule** is `web_query_in_request`, `core/parameters.web_query`. Its source is a
  words-only `needs` source.
- **The smoke test** answers from a recorded file, `tests/fixtures/lookup/tavily_search.json`.
  It passed in 174 ms and sent nothing.
- **No new display**: the existing `results` is used, as vesper-7e was told it would be.
- **The owner's key** is `tavily_api_key`. The owner stored it on 2026-10-09 (the vault list
  shows the name; the value was never seen).
- **The golden set, v30**: 281 entries, routing 88.3%, recall@1 89.2%, false dispatch 0.0%.
  The one wrong entry is `env-08`, the worktree case. The new entries pass, except `neg-87`,
  which asks between `corpus.reindex` and `fs.search`; that is safe, and `web.search` is never
  offered for it. Recorded in `golden.jsonl`.
- **Checked by hand**:
  - **From PowerShell, on the scratch home**, before the key: dispatched, then refused with
    the command that adds the key, and nothing was sent. With the key:
    - "search the web for reviews of the framework laptop 13" returned 5 results, verified,
      in 2,164 ms.
    - "google how long to boil an egg" returned 5, verified, in 1,621 ms.
    - An email in the words was refused (HIGH content, NORMAL ceiling), and nothing was sent.
    - `vesper health --only web.search` passed.
  - **On the page**, in headless Chrome: the `results` component listed five live results,
    with links `noopener noreferrer` in a new tab, and the email request was refused there
    too.
- **Tests**: `tests/test_web_search.py` (27). The full suite: 3314 passed, 4 skipped, 1
  failed (the same worktree-only case); `ruff` is clean and 55 specs are valid.

### 4.3 The shared Google sign-in, and remote undo (2026-10-09)

What was built and checked live: `documents/google-integration-decision.md`, the section
"As built (deliverable 3)". No capability is added, so routing and the golden set are
unchanged (v30, false dispatch 0.0%).

- **Setup**: the owner created the Google Cloud project (Gmail API and Google Calendar API, an
  External consent screen kept in Testing with the owner as test user, and the three scopes on
  the Data Access page) and a Desktop client. The owner stored `google_client_id` and
  `google_client_secret` with `vesper secrets set`; the values were never seen here.
- **The sign-in.** The owner ran `vesper google auth` from this worktree, with `VESPER_HOME`
  set to their real home, so the grant file and the trace row are where the merged code looks.
  Google granted all three scopes. In Testing the sign-in ends around Fri 16 Oct 2026, 20:24;
  `vesper google auth` renews it.
- **The remote undo.** Every existing undo test passes unchanged. `vesper undo`, the shell and
  the page needed no change beyond the command's wording: `Entry.where`, `.label`, and the
  `_VERBS` for remote operations. `run_undo` records a remote undo as IRREVERSIBLE.
- **Tests**:
  - `tests/test_google.py` (26): PKCE; the consent address; the real 127.0.0.1 listener (one
    answer, a 404 for anything else, nothing logged, the wrong state or a refusal storing
    nothing, a time limit); the exchange; token caching and renewal; `invalid_grant` turned
    into "run vesper google auth"; the Bearer header never in an address; a card number
    refused at HIGH before sending; a 401 retried once; error prose dropped; no redirect;
    revoke as a form body; status by name; and the command refusing without a terminal.
  - `tests/test_undo_remote.py` (11).
  - Redaction: 3 new patterns, plus idempotency.
  - A `conftest` guard keeps tests off the owner's grant file.
- **The full suite**: the first run had 2 failures. One was the worktree-only
  `env.diagnose_error` case. The other was a race in the new listener test itself: it read
  the browser's reply before its thread had stored it. The fix joins that thread, and the
  listener tests then passed 12 times in 12. The final run: 3356 passed, 4 skipped, and 1
  failed, the worktree-only case. `ruff` is clean, 55 specs are valid, and the eval is
  unchanged.

### 4.4 `gcal.create_event`, `.move_event`, `.cancel_event` (2026-10-09)

What was built, and what the live check found: `documents/google-integration-decision.md`,
the section "As built (deliverable 4)".

- **New files**: `core/eventwords.py`; `capabilities/actions/gcal.py`;
  `verify/checks/gcal.py`; three specs at 1.0.0; seven parameter sources (three of them
  `needs` sources).
- **Additive changes elsewhere**:
  - `safety/confirm.py`: a planned change's `service` and `notifies`;
  - `safety/undo.py`: the gcal reverser, and the version hand-back;
  - `google.Session.call(headers=)`;
  - `safety/secrets.how_to_add`: a missing `google_refresh_token` now says "sign in with
    `vesper google auth`" in the executor and the resolver;
  - `memory/reminders.names_a_day`.
- **Two fixes beyond gcal, both found by this deliverable's golden entries**:
  - `fs.organise` 1.1.0: a scheduled or recurring request ("schedule a weekly cleanup of my
    downloads folder") no longer dispatches a one-time organise now (`neg-97`).
  - The create rule learnt the calendar verbs "enter", "note down", "pencil in", "jot down"
    and "mark". "Write ... into my calendar" stays a recorded miss (`neg-99`): the mood reader
    reads "write X" as a request for text, which is safety code with its own measurement rules.
- **Found, not fixed (outside this deliverable)**: "delete the old files in my downloads"
  dispatches `fs.make_folder` at 0.862, on `main` too. Nothing is deleted: it asks first, for a
  folder name. The fix would be an anti-trigger on delete words, the `fs.organise` pattern.
- **The golden set, v31**: 298 entries. `neg-66` was flipped with the owner's approval, and
  its old job passed to `neg-99`. Routing 88.6%, recall@1 89.1%, false dispatch 0.0%. The only
  wrong entry is `env-08`, the worktree case; `neg-99` is a known miss. Recorded in
  `golden.jsonl`.
- **Checked by hand, live, on the owner's calendar** (their yes): one owner-only test event,
  created, moved, moved back, cancelled on the page, restored, then cancelled. Nobody was
  notified. The details are in the record.
- **Tests**: `tests/test_gcal.py` (41), with a fake calendar that answers like the API (ids,
  etags, `If-Match` 412, cancelled events, a list with `q` and a time window).
  `tests/test_undo_remote.py` now expects the gcal reverser.
- **The full suite** (on battery, 38-45%): 3396 passed, 4 skipped, 2 failed.
  - One is the worktree-only `env.diagnose_error` case.
  - The other is the repo's known battery-only timing test,
    `test_classification_fits_the_stage_4_budget` (phase-4 handover). It passes alone 3 times
    in 3.
  - Measured on its own text, the gate's classification takes about 4.0 ms with or without
    deliverable 3's three redaction patterns (median of 25, 3 runs each), against its 10 ms
    budget.
- `ruff` is clean and 58 specs are valid.

### 4.5 `gmail.search`, `.read`, `.draft`, `.send` (2026-10-09)

What was built and checked live: `documents/google-integration-decision.md`, the section "As
built (deliverable 5)".

- **New files**: `core/mailwords.py`, `memory/drafts.py`, `capabilities/tools/gmail.py`
  (search, read, draft), `capabilities/actions/gmail.py` (send), `verify/checks/gmail.py`
  (four checks), `cli/drafts.py`, four specs at 1.0.0, and nine parameter sources (four of them
  `needs` sources).
- **Changes elsewhere**:
  - The gate takes a planned change's optional `effect` and `undo` sentences.
  - `retention.purge`/`forget` take `drafts_path`, and the lifecycle commands pass it.
- **The brief's rule on mail and models holds structurally**: no capability passes a tool's
  output to a model, the past-conversations index keeps no tool result, and a test asserts
  that reading mail makes no model call.
- **The golden set, v32**: 311 entries, 13 of them new. Routing 88.7%, recall@1 89.6%, false
  dispatch 0.0%. The only wrong entry is `env-08`. `neg-102` ("send the slides to my manager")
  asks between other capabilities; `gmail.send` is not offered, because no address is
  written. Recorded in `golden.jsonl`.
- **Checked live**: read-only, counts only; one send to the owner's own address (their yes).
  The details are in the record.
- **Tests**: `tests/test_gmail.py` (24), against a fake Gmail. The full suite (on battery):
  3420 passed, 4 skipped, 2 failed. These are the same two as in 4.4: the worktree-only case,
  and the battery-only stage-4 timing test, which passes alone. `ruff` is clean and 62 specs
  are valid.

### 4.6 The recall fix (2026-10-09)

**Diagnosed first, as the brief asked**, on the owner's real store, read-only and
content-free. Only trace ids, routes, outcomes and counts were printed, and never a request's
or a reply's words. Phrasings were tested against candidate patterns, and any that matched none
were shown only as a shape, with every non-cue word replaced by `_`.

- **Of 465 live requests, 11 looked like recall.**
  - **9 fired no cue** and fell to a generic model answer; **7 of those replies claimed "no
    memory"** (Gemini, and the local model once). Vesper's own code never says that: it is a
    model's text on the generic path.
  - The 2 that fired the session cue were answered by rule.
  - 3 other replies claimed no memory on requests that were not about recall.
- **Of the 9, 5 opened "do you remember …".** Three asked whether vesper can remember at all
  (`do you _ _ to remember our _`). One was a statement.

The brief's prediction held: **a cue-coverage gap, not the fallback text.** The fallback text
is unchanged.

**The fix** (`core/past.py`, rules only):
- **`PAST_CUE`** gains "do/can you remember/recall …", but not "… my/me" unless someone asked,
  said or told it. A remembered fact's question, such as "do you remember my name", stays with
  the facts memory. It also gains "remember when/how I …", "you mentioned/said a … last
  week", "our conversation about …" and "I asked about …".
- **`SESSION_CUE`** gains "do you remember my first question" (the brief's own example), "what
  was the first thing I asked you" (it had searched all past conversations instead), "can you
  recall what I just asked" and "do you remember what I said earlier".
- **`MEMORY_QUESTION`** catches "can you remember our conversations?" and "do you have
  memory?". These are **answered truthfully by a rule** (`past.memory`, no model): yes, past
  conversations are searchable on this machine and never sent anywhere, with the phrases that
  use them. Without an index, it says how to build one.
- **"what do you remember"** stays the facts' own list, exactly as before.

**Measured on the 9:** the broadened cues take 4 of the 5 "do you remember" requests, and the
memory rule takes the capability questions. The fifth is a "my …" fact question, left to the
facts path on purpose.

**The golden set, v33**: 320 entries, `rcl-01..08` for exactly the phrasings added plus
`neg-104` (a fact question that must stay outside). Routing 89.1%, false dispatch 0.0%; all
nine pass.

**Tests**: 21 more in `tests/test_conversations.py`, covering the diagnosed shapes, the
regressions avoided, and the rule answer with no model call. The full suite: 3442 passed, 4
skipped, 1 failed (the worktree-only case). `ruff` is clean.

**Also written: `documents/fine-tuning-blockers.md`**, as the brief asked. Its main findings:
- the exact messages a model saw are not stored;
- there are 21 ratings and 0 shadow answers;
- there is no answer-quality eval set;
- `forget` must reach any training rows;
- the owner's mail, calendar and other local data must never be training data;
- provider terms are unchecked;
- the store is not yet encrypted.

### 4.7 The new capabilities on the web page (2026-10-10)

The owner asked for this on 2026-10-09 ("wire them to vesper ui too"). Every request these
deliverables added already worked on the page, because the page calls `run_in_session` like
the prompt, through the same gate. What was missing were the terminal's own commands, so they
were added as views. Each view runs the command's own code, as `:undo` and `:jobs` do.

- **Reminders** (`:reminders`, `:reminders all`, a Reminders button): `vesper reminders
  [--all]`, overdue first. **Done**, **Cancel** and **Reopen** are `POST
  /api/reminders/status`, the same calls as `vesper reminders done|cancel|reopen N`. They are
  reversible and ask nothing, as at the terminal. **Deleting one for good stays a typed
  command** (`vesper reminders delete N`, which asks first); the page shows it to copy.
- **Google** (`:google`, `:drafts`, a Google button): `vesper google status` and `vesper
  drafts`.
  - **The sign-in is shown by name, never a value**: client id and secret "stored" or
    "missing", signed in or not, since when, when Google ends it (Testing: 7 days), and what
    was granted, in words.
  - **Signing in is never a button.** `vesper google auth` is shown as a command to copy, and
    the server has no route that signs in (tested).
  - A draft's body is fetched only when **Show** is pressed (`GET /api/drafts?number=N`).
  - **Send…** types the request "send draft N" into the prompt and sends it, so it takes the
    typed path: `gmail.send` by its trigger, the draft read by rule, and the gate, which always
    asks (tested).
- **Undo on a request's result**: the server now adds `undoable` to every result. It is read
  from the request's own rows in the undo journal (a reversible change that is `done`: a file,
  or an event on Google Calendar), never from which capability ran. The page shows its **undo**
  link when it is set. Before, only a result with a `changes` field showed the link, so a
  calendar event could not be undone from the page.
- **Help**: the page's help lists `:reminders` and `:google, :drafts`. These colon commands
  are the page's only; **the terminal shell's `:help` is unchanged**. vesper-7e asked that
  `cli/shell.py` not change without the owner's brief.

**Two fixes found by the live check:**
- **The question sheet.** It is centred by a transform, and its arrival animation replaced
  that transform. Every question appeared 360 px right of centre for 0.25 s, then jumped
  (measured in headless Chrome; it predates this branch). The sheet now has its own keyframes,
  `sheet-arrive`, and stays centred throughout (measured).
- **An unknown grant.** The sign-in lives in Credential Manager, but its record lives under the
  vesper home's `data/google/grant.json`. A home without the record (any scratch home) listed
  all three permissions as "not granted". `google.status` now returns `recorded`. Both
  `vesper google status` and the page say "not recorded in this vesper home" instead. Tested
  both ways.

**Checked live** (headless Chrome, a scratch `VESPER_HOME`, with the real vault read by name
only):
- Requests: a reminder, with the gate's "Go ahead", and a task, which asks nothing.
- `:reminders`: Done, then the closed reminders shown, then Reopen. Each toast said what
  changed.
- A local draft made by a request, then `:google`: the draft listed, and Show displayed it.
- Send…: the gate showed the email and "This always asks". Answered No, so nothing was sent.
- A folder made by a request: the undo link was on its result, and undo through it put the
  folder back.
- The page's whole HTML held no secret-shaped string (`GOCSPX`, `1//0`, `ya29.`, a client id)
  at any point.

**Not checked live**: the undo link on a calendar event's result. Covered by a test of
`undoable` over a real journal with a `gcal` row. Making one needs a live event on the owner's
calendar, and they approved that only for deliverable 4.

**Tests**: `tests/test_ui_assistant.py` (10), with a temporary `VESPER_HOME` and the
in-memory vault, plus two more assertions in `tests/test_google.py`.

**Parity**: the PowerShell parity check (ui-frontend handover, section 2) was rebuilt from its
listed commands. The original script lived in another session's scratchpad. It was run on
`HEAD` (via `git archive`) and on this commit, each on a fresh scratch home, and the two
outputs are identical except for:
- each run's own folder in a header line;
- `trace --stats`'s latency columns (3,805 against 4,076 ms for the PDF request).

The rebuilt script cannot drive the scripted shell session: with input piped, `vesper shell`
answers "The shell needs a terminal", identically in both runs. That part went unexercised;
`cli/shell.py` is unchanged.

**Full suite**: 3452 passed, 4 skipped, 1 failed. The failure is the worktree-only
`env.diagnose_error` case; it passes from a normal checkout with this branch's code. `ruff` is
clean, and 62 specs are valid.

**After the merge (2026-10-10, the owner's request):** the main folder was switched from
`ui-polish` to `main`, tracking `origin/main`. The old local `main`, which held the history from
before the author rewrite, was kept as `main-old-hashes`. vesper-d2 and vesper-6d confirmed they
had nothing in flight there.

### 4.8 Reminders as spoken (2026-10-10, branch `assistant-fixes`)

**Found live.** The owner said "Set a reminder at 7am today that I have a call with Plumber"
into the page, and a model answered "I cannot set reminders yet". The trace explains why, from
stored columns only:
- `reminders.create` was **not offered**: its `intent.needs` reader (`memory/reminders.asked`)
  found no reminder in the words. Its trigger did fire.
- The reader's "set/add/create a reminder" pattern wanted "to", "for", "that" or a colon
  **right after** the noun, so "at 7am today" in between made the whole request unreadable.
- The interpreter could only choose among what was offered, so its model wrote the denial.

**The fix:**
- **`asked()`** takes a time between the noun and the connector ("set a reminder at 7pm to
  ...") or before the noun ("set a 6pm reminder to ..."). As with "remind me ... to", what
  stands there must all be a time. If it isn't, the next pattern is tried, so "make a task list
  for me" and "a reminder system" are still not reminders.
- **`reminders.create` 1.1.0**: the "set a reminder" trigger allows "can/could/would you" and
  "please" first, and a time before the noun. The reader still gates the capability.
- **`interpreter.reminder_reply`** gains a rule for a reminder request the rules cannot read.
  It says how to put it, and that a repeating reminder ("every monday") is not kept yet. It
  never denies the capability. Questions ("remind me what ...", "remind me how ...") still go
  to a model.

**Measured.**
- **The golden set, v34**: 327 entries. `rem-13..17` dispatch, and `neg-105` (a repeating
  reminder) and `neg-106` ("a reminder system") stay out. Routing went from 285/320 to
  **292/327**, with the same 35 misses as before. False dispatch is 0.0%, and the only wrong
  entry is still `env-08`, the worktree case. Recorded in `golden.jsonl`.
- **The tests**: 16 more in `tests/test_reminders.py`. They cover the found request end to end
  with no model call, the new forms, the look-alikes and the rule replies.
- **The full suite** (on battery, 68%): 3469 passed, 4 skipped, 2 failed. One is the
  worktree-only `env.diagnose_error` case. The other is the battery-only stage-4 timing test,
  which passes alone 3 times in 3. `ruff` is clean, and 62 specs are valid.

**Not built:** repeating reminders, and "10 minutes from now" or "half an hour" as times. Both
get the rule reply, which says what to say instead ("in 10 minutes").

### 4.9 "the reminder" and "8.50am" (2026-10-10, branch `reminder-phrasing`)

**Found live, the same morning.** The owner merged PR #38, but the main folder was never
pulled, so the page still ran the old code. The owner then said "can you set the reminder at
8.50am today that I want to call someone?", and the reply was the old model denial. The folder
was pulled (a fast-forward). On the merged code, the sentence still had two gaps:
- **"the reminder"**: the reader allowed only "a" or "an" before the noun.
- **"8.50am"**, the dot Whisper writes: the time rules read only "8:50". The text "8.50" fell
  to the numeric-date rule, which refuses it ("write the month"), and "50am" was "not a time".

**The fix:**
- The reader and the `reminders.create` trigger (**1.2.0**) take "the" and "my" as they take
  "a".
- `_TIME_12` takes a dot between the hour and the minutes when am or pm follows.
- The numeric-date rule leaves out exactly hour, dot, two-digit minutes and am/pm. "3.5 pm"
  stays unread with its note; a first draft read it as 5 pm, which a test now refuses.

**Measured.**
- **The golden set, v35**: 330 entries. `rem-18..19` dispatch. `neg-107` ("set the reminder
  sound to something softer") is kept from `reminders.create`, but the person is asked:
  `reminders.complete` scores 0.760, at the floor. The code before v35 asks the same
  (measured), so it is recorded as a known miss. Routing is **294/330**, false dispatch
  0.0%. Recorded.
- **The tests**: 7 more cases in `tests/test_reminders.py`. The live-request test also runs
  the second sentence end to end, with no model call.
- **The full suite**: 3477 passed, 4 skipped, 1 failed (the worktree-only case). `ruff` is
  clean, and 62 specs are valid.

### 4.10 Every capability wired (2026-10-10, branch `assistant-wiring`)

**Found live, three times in a row, spoken.** Each of these was answered by a model with "I
cannot send emails yet":
- "Draft an email to run the issue 890 at the rate gmail.com. Say"
- "Send an email to Rangayishwar890 at thereatgmail.com that I have worked today"
- "I mean like sending mail"

The owner asked for every capability to be wired, not one phrase. The traces (ids and scores
only) showed the cause was general, not mail's:
- **A capability held back by `intent.needs` was invisible to the interpreter.** The model saw
  only what was offered, and its instructions said to answer "vesper cannot do it yet".
- **A spoken address is never written.** "at the rate" is how "@" is said in India.

**1. Never a model's denial of something vesper has** (`core/missing.py`).
- The resolver now ranks what it held back for a missing name only (`held_back_matches`,
  `held_back_fired`; ids and scores in `decision_detail.held_back.closest`).
- When the interpreter's model replies with a denial, and the denial (else the request) names
  the subject of such a capability ("emails", "your calendar", "reminders", "Hugging Face"),
  a rule replaces it with what that capability does, what to add, and an example. The page
  says "read by a model, then a rule".
- Every needs source has its sentence (`HINTS`; a test ties them to `NEEDS_SOURCES`).
- **Why after the model, not before** (measured on the golden set's 134 entries the rules do
  not dispatch): a score alone would have answered 14 of them for the wrong capability, among
  them questions such as "how do I recall a sent email in gmail" (0.83 for `gmail.read`).
- A typed request near a held-back capability ("can you send emails?") is now read by the
  interpreter, rather than answered blind.

**2. Mail as it is spoken** (`core/mailwords.py`).
- **Addresses said aloud are written**: "at the rate", "at gmail dot com", even the glued
  "thereatgmail.com". A plain "at" before an ordinary domain counts only after to/from/cc
  ("lunch at olive.com" is not an address).
- **"email me", "send me an email", "to myself"**: the owner's own address, filled in from
  Gmail's profile when it is sent, and never stored. The gate shows the real address.
- A bare "me" after the verb counts only for send/email verbs: "write me an email to my
  landlord" is written *for* the owner, not *to* them.
- "... to X **that** ..." starts the body.
- `gmail.send` and `gmail.draft` 1.1.0 have triggers for these forms; the needs gate still
  reads a real recipient first.
- **Speech mangles unusual names**: "run the issue 890" for the owner's address. That address
  appears in the gate, and the owner says no. "to myself" is the dependable spoken form.

**3. The audit.**
- Every spec's own examples went through the real resolver in four forms: as written, as
  speech-to-text writes them, with "can you" in front, and with "please" in front.
- **Before**: 14 wrong dispatches. Among them, "please forget about discord" **opened
  Discord**, and "can you show my to-do list" ran `reminders.complete`. Also: typed 323/337,
  spoken 317, "can you" 306, "please" 328.
- **After**: **0 wrong**; typed 331, spoken 331, "can you" 331, "please" 332.

The fixes, each at its cause:
- **`core/parameters.courteous`**: "can you", "please" and "hey vesper," are stripped before
  every rule reader. The resolver also matches triggers on the stripped words
  (`Resolver._triggered`).
- **arXiv ids** followed by a sentence's full stop are read; so are `arxiv.org/abs/...`
  addresses without https://.
- **"... /paper.pdf."** with a full stop: `paper.fetch` 1.2.0, `web.fetch_clean` 1.0.1.
- **`app.open` 1.2.0** never takes "forget", "allow" or "add X back".
- **`paper.fetch` 1.2.0** never takes "save it into ...", which is `paper.download`'s.
- **`code.context_bundle` 1.1.0** never takes "document this ...".
- **`reminders.list` 1.1.0**: "can you show my to-do list" is a listing; only capability
  questions ("can you keep a to-do list?") stay out. The reminder reference reader ignores
  listing words.
- **`reminders.create` 1.3.0**: "can you put X on my to-do list".
- **`fs.write_text` 1.2.0**: quoted words written into a named text file.
- **`gmail.read`**: "what does the newest email ... say." with a full stop.
- **Side-effect rules v5** (`b552904a2aa7`; `documents/side-effect-classifier.md`): one
  rule, which only raises a mood, for a request for text that says where it goes. It is
  measured **0 under-classified** on the derived slices and all three private samples, before
  and after, with over-classification unchanged.

What the audit leaves, by design:
- `app.forget`/`app.allow` examples name applications not installed here (only installed
  ones count).
- "download this repo/paper ..." names nothing to download; the rule replies say what is
  needed.
- "document this code project" is a model's answer.

**Measured.**
- **The golden set, v36**: 348 entries, 16 new dispatch entries and 2 that must stay out.
  - **Routing 90.2%** (314/348; v35: 89.1%), recall@1 91.5% (89.9%), route accuracy 88.5%
    (87.3%), "model answered wrongly" 1 (2), **false dispatch 0.0%**.
  - The only wrong entry is still `env-08`, the worktree case.
  - `psd-01` passes and leaves the known misses. Recorded.
- **Replayed on the owner's last 30 days** (407 requests, `--no-text`; it runs and sends
  nothing): against `main`, exactly **3** decisions change.
  - The two spoken mail requests now reach `gmail.draft` and `gmail.send`.
  - One request that named no paper no longer reaches `paper.fetch`.
- **The tests**: `tests/test_missing.py` (27): every needs source has a sentence, every gated
  capability a subject and a reply; the three live denials are replaced; look-alikes are left
  alone; the denial's own subject wins; the resolver's ranking; the typed reading; spoken
  addresses and "me"; a send to myself planned to the address Gmail names.

**The full suite** (AC): 3504 passed, 4 skipped, 1 failed (the worktree-only
`env.diagnose_error` case). `ruff` is clean and formatted, and 62 specs are valid.

**Not measured live**: the model's own replies after the change (`vesper eval
--live-understanding` was not run). The interpreter's prompt is unchanged (`interpret-3`); the
rule only edits a denial after it.

### 4.11 Emails vesper writes, reminders said when due, local readers (2026-10-10, branch `email-and-alerts`)

The owner's request, three parts:
1. "If I say to generate an email (on some context) first it should generate it". Then
   "send it to X" sends it, "save it as a draft" keeps it, a particular draft can be shown, and
   "some changes to it" are made by the local models or the API models.
2. "If I set a reminder at 1pm it should notify me with voice and a notification."
3. "The commands seem hard-coded: if I change the phrase it says it cannot do that. It should
   understand the meaning; use local 1B models for that." Asked how far, the owner chose
   **"Measure, then decide"**: a 1B model may pick what runs only with 0 wrong picks on the
   golden set; Gemini stays first until then.

**1. Emails** (record: `documents/google-integration-decision.md`, "Emails vesper writes").
- **`mail.compose`**: `model.compose_email` writes the email, then `gmail.draft` keeps it on
  this machine, shown in full, with nobody named yet if none was said.
  - It is offered only when the words say "email" and give none of its words
    (`email_brief_in_request`, the same reader as `gmail.draft`/`gmail.send`: the three never
    overlap). "Draft a polite reply declining ..." names no email, so a model answers it
    (`mdl-03` stays a model answer).
- **`mail.revise`**: read the draft, `model.revise_email`, keep it with the earlier version
  beside it (`vesper drafts revert N`).
- **`mail.show_draft`**: shows a draft. **`gmail.send` 1.2.0** sends the draft in focus to
  whoever "send it to X" names. A draft to nobody is refused until someone is named, and the
  gate still always asks, the whole email in view.
- **What the models see**: the words, every address as "the recipient". A personal brief is
  HIGH, so the egress gate gives it to the local model only. Checked live: a personal brief
  reached `127.0.0.1` and no other host.
- **"it" means a draft only in focus** (`core/session.draft_in_focus`): the newest request of
  the conversation wrote, showed or changed it.
  - `core/mailwords.draft_ref`: "it", "this email", an edit opening the request ("change the
    greeting ...", "mention I'll be late"), "show me what you wrote".
  - Never when the words name another thing before the email's own words ("the report", "my
    documents folder", "the meeting"). "change the subject to meeting moved" is still the
    draft, because what follows "subject to" is the new subject.
  - The binding is a reference like a file's (`decision_detail.references`, kind `draft`).
  - Loaded only when the words point back or open with an edit.
- **Triggers that cannot misfire**: `mail.revise` and `mail.show_draft` carry broad triggers
  ("make it shorter", "read it back to me"), because `needs: [which]` hides them, triggers
  included, unless a draft is named or in focus.
  - `gmail.read` 1.1.0 never takes "... back to me".
  - `mail.compose`'s trigger never takes "this/the email".
- **Courtesy** (`parameters.courteous`) now strips "yes", "yeah", "alright" and, with a comma,
  "great," "perfect," "sure," "thanks,", then "now/then/and": "yes send it now" is a send.
  "perfect the essay" keeps its verb.
- **Never the person's facts invented: `email_is_grounded`** (repairable).
  - Found live: the local 2B model wrote "Dr. Smith", "tomorrow at 10:00 AM", "a family
    emergency" and the signature "Alex Johnson" for "write an email to my doctor asking to move
    my appointment".
  - The check reports every time, day, date, number, titled or greeted name, and signed name
    that is not in the person's words. The model is told which, to mark them
    `[to fill in: ...]`.
  - On the eight other live drafts it flagged nothing, and on the doctor draft exactly those
    six.
  - Prose cannot be checked by rules (the local model still added "I have already called the
    technician"). Prompt `email-2` names it; the send gate shows every word.
  - A model's "[Your Name]" becomes a counted `[to fill in: your name]`.
- **`vesper drafts revert N`**; the page's drafts say "to nobody yet", and Send… on such a
  draft types "send draft N to " for the person to finish.
- **Measured live on battery** (synthetic briefs, scratch stores, nothing sent):
  - Gemini, `email-2`: compose 6/6 first time, p50 1,644 ms; change 6/6, p50 1,710 ms.
  - Five personal briefs: 3 written by the local model (2.7-2.8 s warm, 20.1 s with the
    server's start) and 1 rated NORMAL (Gemini). The doctor brief was refused once (it
    invented again after its repair) and passed when re-run.
  - The draft tools: show 24 ms, read 16 ms, update 32 ms (p50, 30 runs).
- **Golden set v37** (`eval/golden.py` entries may now carry `context: {draft_in_focus: N}`,
  passed to the resolver and the extractor as `run_request` does):
  - 381 entries, 24 new dispatch entries, 4 look-alikes and 5 that must stay out.
  - `neg-101` flipped to `mail.compose`, the owner's request exactly; its job went to
    `neg-110`.
  - **Routing 90.8%** (346/381; v36: 90.2%), route accuracy 89.2%, **false dispatch 0.0%**.
    Only `env-08` is wrong (worktree).
  - A draft in focus changes none of the other 348 entries' decisions (checked by re-deciding
    them all with and without one).
- **Replayed on the owner's last 30 days** (437 requests, `--no-text`; it runs and sends
  nothing): against `main`, exactly **8** decisions change.
  - All 8 are the owner's own email requests from the page. By their shape (counts only, no
    words printed): each says "email" or "draft" and gives no words to send. 6 now reach
    `mail.compose`, 2 reach `mail.show_draft`. One of them reached `gmail.draft` on `main`.
  - A ninth, three words long ("email" and "draft" and nothing else), would have had a
    model write an email about nothing. Now `mail.compose` needs at least two words about what
    it is (`MIN_TOPIC_WORDS`). Without them, a model asks what the email is about (`neg-114`).
  - `docx.create_from_markdown` 1.2.0 is never offered a request that says "email": it was
    the only candidate for "draft an email for me".

**2. Reminders said when due** (`core/alarms.py`).
- Once each, when its time comes: a Windows notification, Windows' own voice (SAPI, on this
  machine), and a notice on the page that stays until dismissed. A day with no time is said at
  9:00.
- It runs while `vesper ui`, `vesper tray` or `vesper voice` is open; nothing is registered
  with Windows. A reminder missed while none was open is said on start within 12 hours; older
  ones are left to the briefing.
- **Never twice**: `ReminderStore.claim_due` is one conditional UPDATE per reminder, so two
  open front doors cannot both say one. `alerted_at` is an additive column; reopening clears
  it.
- **Never heard back as a request**: on the page, the alert is spoken through
  `PageVoice.announce`, which mutes the page's microphone while it speaks and drains it after
  the room's echo. A test feeds the spoken reminder into the microphone and the transcriber
  receives nothing, while the control (the same audio from the person) is heard. The tray and
  `vesper voice` speak it through their conversation's own queue.
- **A personal reminder** (HIGH) is said and shown only as "You have a reminder due, number
  N": a notification can show on the lock screen and a voice carries.
- One content-free trace row per alert (`executed = maintenance.reminder_alert`, entry point
  `schedule`, the reminder's number and lateness, never its words), through the front door's
  own writer.
- `vesper reminders alerts [on|off] [--voice on|off]` (`data/reminders/alerts.json`; tests
  never read it). `reminders.create` 1.4.0 says in its result when it will be said.

**3. The local models as readers: measured, none admitted.**
- **What "understand the meaning" is today.** The rules decide first. Anything they do not
  dispatch is read by a model (`core/interpreter.py`, Gemini first). A local reading may answer,
  chat or decline, but **never picks what runs** (`interpreter.DISPATCHING`; 2026-10-03: Qwen 2B
  made 13 wrong picks of 74).
- **How it was measured.** `vesper eval --live-understanding --reader MODEL`.
  - It asks that one model about every golden entry the rules do not dispatch.
  - A local model's pick is kept on the reading (`Interpretation.withheld`, never run) and
    scored as if it had run.
  - Golden v37, as if spoken, on battery, 2026-10-10/11:

| Reader (alone) | Readings | Picks | Right | Wrong | Nothing usable | p50 per reading |
|---|---|---|---|---|---|---|
| Gemma 3 1B | 138 | 71 | 1 | **70** | 25 | 1,931 ms |
| OLMo 2 1B | 138 | 3 | 0 | **3** | 85 | 2,370 ms |
| Qwen 3.5 2B (today's local rung) | 139 | 40 | 9 | **31** | 8 | 2,709 ms |
| The ladder (Gemini first) | 138 | 16 | 15 | **1** | 1 | 1,413 ms |

- **The owner's rule** ("measure, then decide": a 1B model may pick what runs only with 0 wrong
  picks): **no local model is admitted.** Gemini stays first; local models keep writing,
  changing and answering.
- **Gemini's one wrong pick**: "summarise the key points of the slides in deck.pptx" chose
  `image.ask`. Fixed by structure: `image.ask` 1.1.0 is never offered a request that names a
  document or code file.
- **In the ladder run one reading fell to the local rung** (`fsr-02`, a screen reading). That
  never runs on the request path; the measure now scores withheld picks only for a named
  reader.
- **What would change the decision.** A local reader would need 0 wrong on this set before it
  may dispatch. That likely means a model trained for the job (Phase 9's plan: a head on
  bge-small or a fine-tuned small model), not a general 1B chat model.

**The full suite** (battery): 3587 passed, 4 skipped, 1 failed (the worktree-only
`env.diagnose_error` case). `ruff` is clean and formatted; 69 specs are valid. A run that
overlapped the peer session's (both worktrees share `tools/libreoffice`) once failed the
LibreOffice cold-conversion test, which passed alone. The stage-4 timing test fails on battery
on `main` too (17 ms against 10).

## 5. Questions for the owner

Asked 2026-10-09, before any code (verbatim in the records): the search service (**Tavily**),
what may go to the owner's own Google account (**up to HIGH; CRITICAL never**), and how `vesper
undo` reverses a change on Google's servers (**an additive table in the same journal**).

Asked 2026-10-09, during deliverable 2. The answers are in the records:
- **`neg-16` flips** to `web.search`, with a fresh negative in its place (`neg-87`).
- **Drafts are kept on this machine**: no `gmail.compose` scope, and a draft never appears in
  Gmail.
- **The OAuth client stays in "Testing"**, with the owner as test user. "In production" was
  the first answer, but Google required a home page and privacy policy link to publish, and the
  owner has no website. The cost is a weekly `vesper google auth`.
- **"remind me to ..." keeps asking "Go ahead?"** for now. Stopping it would be a change to
  the versioned side-effect rules (section 4.1), with a new measurement of the derived slices
  and the private samples, and that is the owner's call. "add a task: ..." already asks
  nothing.

Asked 2026-10-10, during deliverable 11: **may a local 1B model pick what runs?** The answer
was "measure, then decide". It was measured (section 4.11, part 3), and none qualifies.

Open, the owner's to decide (decided here by the safer default, and easy to change):
- **A personal reminder is said only as "a reminder is due, number N".** A notification can
  show on the lock screen, and a voice is heard by whoever is in the room. Showing its words
  would be a one-line change in `core/alarms.py`.
- **The alarm runs only while `vesper ui`, the tray or `vesper voice` is open.** Saying
  reminders with nothing open would need a program started at sign-in, which is the owner's
  decision (plan: "Nothing registers at sign-in").

## 6. Commands for the next session

From `../vesper-assistant`: `.venv\Scripts\python.exe -m pytest -q`, `.venv\Scripts\ruff.exe
check .`, `.venv\Scripts\python.exe -m vesper.cli.main capabilities check`.
