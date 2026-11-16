# The night shift (signature capability S10)

Built 2026-11-16 on branch `sig-s10-nightshift`. The plan is section S10 of
[signature-capabilities-plan.md](signature-capabilities-plan.md).

## What it does

While the laptop is plugged in and idle, vesper does its heavy, safe work. It stops the moment
the owner touches the machine. The morning briefing says what ran, and each run has a receipt.

**Off until the owner types `vesper nightshift on`.** Every front door (the page, the tray,
`vesper voice`) runs the supervisor. It reads the switch every 30 s and does nothing while the
switch is off.

## What may run

Only the tasks in `jobs/nightshift.TASKS`:

| Task | What it touches | Every |
|---|---|---|
| `ledger.verify` | reads both records (S1) | day |
| `canaries.selftest` | reads; every canary through the outgoing checks, against a network that fails if reached (S2) | day |
| `corpus.reindex` | the owner's added folders, read; writes only vesper's own index; **not Google Drive** (network) | day |
| `eval.golden` | `vesper eval`, routing only, nothing recorded | week |

Each task declares its effect (`reads` or `own_store`), and that it sends nothing and never
needs a question. `check` refuses anything else **at the moment the task would start**, so a list
changed after import is still checked. The code must be vesper's own module.

A capability can become a night task only through `capability_task`, which reads its spec. It
must be a TOOL at `NONE` or `FILESYSTEM_READ` (writing only vesper's own files), with
confirmation `AUTO`, no network, and **no required parameter**. The last rule exists because
`reminders.create` passes every other rule, yet run unattended it would add reminders nobody
asked for. A test found that; a night task takes no words from anyone. Later items (S3, S8, S9)
add their tasks to this list.

## When it runs

All of these must hold, read again every 0.25 s while a task runs:

- the owner has switched it on;
- **AC power**: a power state that cannot be read counts as battery;
- **idle**: 10 minutes (`vesper nightshift idle N`) since the last keyboard or mouse input, by
  Windows' own `GetLastInputInfo`. An idle time that cannot be read counts as in use;
- within **tonight's budget**: 60 minutes (`vesper nightshift budget N`), a night counted from
  noon to noon;
- **one vesper process at a time**: the triggers' lock, which the operating system releases when
  the process ends however it ends.

## Giving way

Each task runs in a child process (`python -m vesper.jobs.nightrun NAME`; only a listed name is
accepted, never a module path from the command line). The child runs at below-normal priority
inside a Windows job object. On input or unplugging, the supervisor closes the job, which ends
the child and everything it started at once. The run is recorded as "gave way" and is due again.

A child writes one JSON line of counts. A task never returns anything of the owner's: the record
check gives counts, the golden check gives routing and wrong decisions.

## Record

- **Each run** is one content-free trace row, `maintenance.night` (the task, the outcome, the
  seconds, the task's counts). Its trace id is the run's receipt.
- **`data/nightshift/runs.jsonl`** keeps the same, naming that id.
- **The morning briefing** adds one sentence, for example: "Overnight, plugged in and idle,
  vesper ran 2 checks, all fine. 1 gave way when you came back. vesper nightshift shows each
  with its receipt." A finding comes first: "vesper's checks found something (...)".

## On the page

The **Night shift** view (menu > Manage, the moon icon, `:night`) shows:

- the switch and the conditions now ("Waiting: on battery", "Waiting: the computer is in use",
  "It could run now");
- tonight's budget;
- each task with how it last ended;
- the week's runs, each with a **receipt** button.

Switching it and setting its budget are commands to copy. A test holds that no page route writes
its settings. Settings lists it with its command, and the menu line reads "off", "2 checks last
night, all fine", or "found something last night" in the warn tone.

## Evidence

Measured 2026-11-16.

- **Gates:**
  - "Nothing runs on battery": **met**, also when the power state cannot be read.
  - "Nothing runs that would need a question": **met**. Asking, networked and non-vesper tasks
    are refused when the list is read and again before each start. A spec that asks, sends, acts
    or needs words is never a night task.
  - "It yields within 2 seconds of input": **met**, measured with a real child process killed
    through its job object. Over 10 runs, the child ended a median **172 ms** after the input,
    **578 ms** at worst. That was on battery, so it is an upper bound.
- **Tests:** `tests/test_nightshift.py`, 29 tests; page tests in `tests/test_ui_views.py`.
- **Mutation check:** nine rules were broken one at a time, and each made a test fail. The rules:
  battery, use, budget, a networked task, an asking task, the check before each start, giving
  way, a capability needing no words, and off by default.
- **Page:** checked live in headless Chrome against a scratch home, at laptop and 390 px phone
  widths, with no console errors from the page.

**Not checked live:** a real night on the owner's machine. Switching it on is the owner's.
