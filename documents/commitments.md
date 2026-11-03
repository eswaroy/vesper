# W07: commitments, recurrence and realistic day planning

Started 2026-11-03 from `origin/main` at `ed8d671` (W06 merged, PR #79).
Branch: `roadmap-w07-commitments`. Status: implementation complete and verified on synthetic
stores and a synthetic calendar; owner field acceptance is separate (below).

## Contract and boundaries

From the roadmap (section 12): vesper helps deliver work with deadlines and dependencies,
using reminders, projects and calendars as one understandable workflow. The roadmap's example,
typed as written, is the first acceptance case: *"The experiment report is due Friday. I need
results first, then two hours to write it."* Vesper records the dependency, proposes realistic
work blocks, raises a risk if the experiment slips, and never marks the report done because its
reminder was closed.

Boundaries kept (decided under the owner's delegation, recorded here):

- **Rules only.** Every word is read by `core/commitmentwords.py` and `core/recurrence.py`;
  every plan by `core/dayplan.py`. No model is asked anywhere in W07 (the acceptance harness
  asserts zero generative calls, and the request-path tests assert no model request).
- **A deadline never authorizes a calendar change.** Planning reads the calendar and changes
  nothing. Only `commitments.book`, an ACTION at CONFIRM, books, and the gate shows every
  event. It re-reads the calendar at confirm time and refuses a slot the calendar has filled
  since the plan. Asking twice books once, and `vesper undo` takes a booking back through the
  existing gcal journal. A work block has nobody else on it, so nothing tells another person.
- **Ambiguous dates remain questions.** The reminders' time rules are reused unchanged ("next
  friday", "10/12", "at 5" are never guessed), and a commitment whose day they would not read
  is not kept.
- **A commitment is not its reminder.** Closing a linked reminder states its consequence and
  nothing more: done leaves the commitment open, cancelled unlinks it. Finishing the
  commitment closes its reminder; cancelling it cancels the reminder.
- **Candidates are not obligations.** Promises from mail start as candidates, kept once each,
  and appear in no list, plan or risk until the owner accepts one.
- **New notices are off.** The risk alarm ships off (`vesper commitments alerts on` is the
  owner's), reads this machine only, and says each risk once. Current reminder alerts are
  untouched.

Not built (recorded limits): reading meeting notes for promises (W14's meetings); a calendar-
reading risk alarm (W08's proactive work: today's alarm measures time left against working
hours alone, an upper bound); Google Tasks sync of commitments (reminders keep their sync);
a page view of its own (the commitments render through one new display, `commitments`, on the
terminal and the page); trace rows for the owner's typed `vesper commitments done/cancel/reopen`
(the same as `vesper reminders done/cancel`, which have none).

## What is implemented

### The store (`memory/commitments.py`)

Additive tables in the reminders' own file (`data/reminders/reminders.sqlite`, encrypted with the
trace store's key whenever the trace store is), so a commitment and its linked reminder change in
one transaction. The `reminders` table gains no column. Tables: `commitments`,
`commitment_deps`, `commitment_series`, `commitment_history` (content-free: kinds and ids),
`commitment_blocks`, `commitment_candidates`, `commitment_notices`. Ids are AUTOINCREMENT, never
reused after erasure.

- **Fields**: words, project (a registered project, exactly), priority (high/normal/low), effort
  in minutes, earliest start, due (instant or day), the zone it was set in, status
  (open/waiting/done/cancelled), who it waits on (words, and an address when written or one
  exact local contact holds it) and since when, the W06 reply watch it follows, the linked
  reminder, the repeat and occurrence day, closing evidence, sensitivity, source request.
- **Blocked is derived, never stored**: open with any prerequisite not done. A cancelled
  prerequisite still blocks (it will never be done) and the work waiting on it is named.
  Finishing a prerequisite unblocks exactly the work whose every prerequisite is then done.
  A circle is refused when it would be made, and nothing is linked.
- **Repeats** keep exactly one open occurrence: `UNIQUE(series_id, occurrence)` plus a check in
  one IMMEDIATE transaction, so a retry, a second request or a second vesper process never
  makes a second one. Closing it makes the next. Occurrences that passed meanwhile are counted
  and said, never stacked as overdue copies. Skipping one records an exception day, and stopping
  a repeat cancels its open occurrence with its reminder. A repeat with reminders makes one
  reminder per occurrence.
- **Waiting** ends only on the owner's word, kept as evidence. Linking to a W06 watch ("link
  commitment 3 to the replies to draft 2") requires a sent, tracked draft. A reply seen there is
  shown, never taken as the work done, because W06 cannot know that a reply resolves it.

### Time (`core/recurrence.py`)

- **Deadlines are instants**: "due friday at 5pm" set in one zone stays that moment after travel.
  It is shown in the machine's zone, with the zone it was set in when the two differ.
- **Repeats keep wall-clock time** in their zone. `local` (the default) follows the machine,
  so a habit moves with the owner; a named IANA zone stays put (`tzdata` is now declared: Windows
  has no IANA database).
- **Daylight saving**: a wall time that does not exist moves on by the gap and says so; one
  that happens twice is the first, said. Tested on America/New_York's 2026 transitions.
- **Rules read**: every day, every weekday, every monday (and thursday), every other friday,
  every 2 weeks on tuesday, every week on friday, every month on the 15th (a missing 31st is
  skipped, said), every 3 days, daily as the repeat itself ("set a daily reminder", "stretch
  daily"; never "the daily news"). **Questions**: every week, monthly, yearly, a time with no
  am/pm.

### Requests (`core/commitmentwords.py`, one source `commitment_in_request`)

A capability is offered only when the grammar names that very capability: a needs source plus
a trigger gate per capability (`capabilities.spec.TRIGGER_GATES`). Eight capabilities:

| Capability | Class | What it does |
| --- | --- | --- |
| `commitments.create` | TOOL, AUTO | `<thing> is due <when>[. details]`, "add a commitment: ...", "deadline: ...", repeats ("remind me every monday at 9am to ...", "add a recurring commitment: ..."). Details: effort (summed), priority, prerequisites ("I need X first", "after the X is in", "after commitment 3"), a person waited on, a project, an earliest start |
| `commitments.update` | TOOL, AUTO | by number (or "the X commitment"): done, cancel, skip, stop, waiting, not waiting, needs/unneeds, priority, effort, due, remind, watch |
| `commitments.list` | TOOL, AUTO | open, waiting, blocked, candidates |
| `commitments.plan` | TOOL, NETWORK (reads the calendar) | proposals in real free time, what cannot fit and why, conflicts, risks |
| `commitments.book` | ACTION, CONFIRM, reversible | books the newest plan's proposals (or the numbers said); moves a conflicting booked block |
| `commitments.capture` | TOOL, AUTO | the last inbox triage's action items as candidates (no mailbox read) |
| `commitments.decide` | TOOL, AUTO | accept or reject a candidate |
| `reminders.snooze` | TOOL, AUTO | "snooze it for 10 minutes" (the reminder said within the hour), by number or words; said again then |

`reminders.create` 1.6.0 gains anti-triggers for the concrete repeat forms and "commitment N".
Before W07, "remind me to X every monday at 9am" kept one reminder with "every monday" left in
its words. `reminders.complete`/`.cancel` 1.2.0 state the consequence for a linked commitment
(the same in `vesper reminders done/cancel N`). `gcal.create_event` 1.2.0 and `gmail.triage` 1.1.0
leave a plan's suggested blocks and the candidates to W07. `gcalfree.Busy` gains the event id
(additive), so commitments' own blocks are told apart from the owner's events.

### Planning (`core/dayplan.py`)

Earliest deadline first, the textbook rule for meeting deadlines on one worker (Liu & Layland
1973), ties broken by priority then age. Prerequisites come first, and a block starts after its
prerequisites' blocks end. A prerequisite with no planned time leaves the work after it
**tentative**, said. Booked blocks count toward effort. Focus hours are used first, then the
rest of the working day, on working days, blocks of `min_block`-`max_block` minutes on the
quarter hour. What does not fit says how much is missing and how much was free ("it needs 2 h
more and only 30 min is free before Mon 02 Nov 18:00").

Waiting work, work with no effort and work with no deadline are not planned, and each says why.
A booked block that a later event overlaps is a conflict, with the first free slot of its length
before the deadline proposed; booking it moves the event (If-Match). Risks: overdue, a
prerequisite past due, a prerequisite due after the work, a prerequisite finishing after the
deadline, still waiting within two days of the deadline, does not fit.

**Focus preferences** are W05 keyed facts, scoped and correctable as every fact is:
`planning.work_hours`, `planning.focus_hours`, `planning.workdays`, `planning.max_block`,
`planning.min_block`. A commitment's project scope wins over the global value. A value the rules
cannot read keeps the default and is said; ranges are never guessed ("9-5" with no am/pm).

### Risk notices (`core/alarms.CommitmentRiskAlarm`)

Off by default. Every 5 minutes it reads the open commitments on this machine and says each risk
once per commitment, kind and due time (one conditional insert, so two front doors say it once).
Kinds: overdue, prerequisite past due, does not fit in the working time left, waiting near the
deadline. A personal commitment's words never go on a notification or into the voice. One
content-free trace row per notice (`maintenance.commitment_risk`). Started by `start_alarms` with
the others; one that cannot start is said and never stops the front door.

### Privacy, erasure and traces

Commitments are classified by the egress gate. CRITICAL is refused; HIGH stays on this machine,
and only the planning window's times and a booked block's words go to the owner's own Google
Calendar (HIGH ceiling, as `gcal.*`). Every result holds ids: `commitment_ids`, `series_id`,
`candidate_ids`, `reminder_ids`. Every row records its source request, and `vesper forget` /
`vesper purge` of that request remove what it made through `safety/derived.py`: commitments with
their links, history, blocks and linked reminders, repeats, candidates. A booked calendar event
is the owner's calendar's: its row here goes, and `vesper undo` takes the event back. Every
request is traced as any capability is. Verifiers re-read the store after every run:
`commitment_is_kept`, `commitment_changed_as_asked` (including each stated consequence),
`commitments_listing_holds`, `plan_is_consistent`, `commitment_blocks_booked`,
`candidates_are_not_commitments`, `candidate_decided_as_asked`, `reminder_snoozed_as_asked`.

## Owner commands and activation

Examples only; none was run against the owner's stores or calendar during development.

```powershell
vesper "The experiment report is due Friday. I need results first, then two hours to write it."
vesper "add a commitment: grant proposal due friday at 5pm, 3 hours, high priority"
vesper "remind me every monday at 9am to water the plants"
vesper "what am I waiting on"
vesper "plan my week"                      # reads your calendar, changes nothing
vesper "book the suggested blocks"         # asks first; vesper undo takes them back
vesper "commitment 2 is done"              # says what it frees
vesper "turn the action items into commitment candidates"   # after "sort my email"
vesper "accept candidate 1"
vesper "snooze it for 10 minutes"
vesper commitments [--all|done N|cancel N|reopen N|candidates]
vesper commitments alerts on [--voice on]  # risk notices: off until you say
vesper memory keep "Focus 9am-12pm" --key planning.focus_hours
vesper eval --commitments [--json]         # the visible synthetic acceptance below
```

Planning and booking need the existing Google sign-in (`calendar.events`, already granted). No new
scope, no new trigger, no new provider.

## Verification evidence

All on AC power unless said; synthetic stores and calendar; no owner account, store or model.

- **Before W07** (W06's recorded line, `dc73a4b`): golden v67 **740/776**, 0 wrong dispatches.
  The W07 tree before any golden change made **one** wrong decision: `neg-105` ("set a reminder
  every monday at 9am to water the plants", expected the wish list) now dispatched
  `commitments.create`. That is W07's recurrence by design. It was flipped (v68, with its reason
  in the file); its old job is kept by `neg-336` (the weekly report is one reminder) and
  `neg-334` (a question about recurring reminders).
- **Golden v68** (36 new visible entries, written before the run, fresh wording, none a spec's
  example): **775/812** routing, recall@1 **513/533**, **0 wrong dispatches**, false dispatch
  0.0%, 17/17 executions verified, 0 model calls; resolve p50/p95 2.66/4.85 ms. Every new entry
  passes except `neg-334`, which asks rather than routing (designed behaviour, not wrong). The
  failing set of the 776 earlier entries is W06's exactly. Recorded in
  `src/vesper/eval/results/golden.jsonl`.
- **Replay of the owner's 30 days** (`vesper replay --last 30d --no-text --json`, counts only,
  on this branch and on `main` at `ed8d671` against the same store): 466 replayed, **0 decisions
  differ** between the two (the same 62 moves against the stored decisions on both).
- **`vesper eval --commitments`** (v1, 25 cases, `src/vesper/eval/golden/commitments.yaml`):
  **25/25** passed, 0 false completions, 0 unexpected calendar events, 0 untraced requests, 0
  generative calls, $0; synthetic request p50/p95 57/129 ms (battery state recorded per run;
  a busy machine measured 75/207 ms). **Mutation check**: making a closed reminder finish its
  commitment and hiding prerequisites failed exactly the five cases that guard them (20/25).
- **Cost models** through the Executor, 30 runs after 3 warm-up, 40 open commitments: create
  p50 9 / p95 12 ms, update 8/9, list 8/9, snooze 10/11; plan 14/15 ms against the synthetic
  calendar (Google's own read on top; the spec's 600/1,500 ms is an estimate with it).
- **Grammar cost**: `parse` 3 µs for an ordinary request, 74-99 µs for a commitment-shaped one,
  once per request (a per-minute cache serves the eight needs checks).
- **Full suite** (final, frozen tree): **6,730 passed, 5 opt-in skips, 0 failed** in 578 s
  (`.venv/Scripts/python.exe -m pytest -q`); source SHA-256
  `5bc78003330ae38f8b4895034c24fa3dbe21cf85046211cd081792647ac169c1`, tests
  `3a59c73dce1ef4685ce03f280709df1febe145e6a3af40d6f0e21709c4a000c3`, identical before and
  after the run. Ruff check and format, `.claude/stack.py check` and pre-commit on the changed
  paths pass. The first full run (6,729 passed, 1 failed) found
  one failure, `test_every_google_capability_names_the_scopes_it_needs`: `commitments.plan`
  and `.book` had not declared `calendar.events` in `core/connectors.GOOGLE_NEEDS`; fixed.
- **A test-isolation gap found and closed**: `vesper reminders done N` in a test opened the
  owner's reminders store through the command's default path (read-only: the reminder was
  already done, nothing was written). Conftest now makes the reminders' default path and key
  scratch for every test, and the commitments follow it.
- `vesper capabilities check`: **146 specs valid**, triggers do not collide (four collisions
  found on the way were fixed by anti-triggers and narrower examples, never by loosening a
  check).

## Upgrade and rollback

The migration is additive: new tables only, in the reminders' file. A pre-W07 reader ignores
them; its reminders keep working, but it does not apply a linked commitment's consequence and
does not know repeats. **Do not roll back the binary and keep using repeating commitments**: a
pre-W07 vesper never makes their next occurrence, and closing a linked reminder there says
nothing about the commitment. There is no automatic downgrade.
