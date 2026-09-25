# The daily-use metric — Phase 2 step 8

*2026-09-19. Code: `eval/usage.py` (the metric and the rule), `cli/usage.py`
(`vesper usage`). Counts only; no request text is read.*

## Why it exists

Phase 2 exits when `vesper "organise my downloads by type and date"` works, confirms and is
fully undoable **and vesper is in daily use**. From Phase 2 the guardrails also impose a
**stop rule**: *two consecutive weeks of falling daily invocations means feature work
stops until latency and reliability are fixed.* The realistic way this project fails is
not being wrong but being slower or flakier than typing the request into a chat window,
so it gets abandoned. This metric is how that would show.

## Definition

| Term | Meaning |
|---|---|
| Invocation | a top-level live request: a row of `traces_live` (not imported, not a shadow run) with no parent |
| Day | a local calendar day; days without use count as **zero** |
| Did work | outcome `executed`, `answered`, `undone`, `partly_undone` |
| Stopped by design | any other recorded outcome: a dry run, a question asked, nothing matched, declined, blocked, nothing to do |
| Failed | outcome `failed` (never `error IS NOT NULL`: that column held non-failures before migration 4) |
| Unrecorded | rows from before outcomes existed (migration 4), counted but not classified |
| Week | Monday–Sunday; **mean invocations per day** |
| Judged | only **complete** weeks: the week in progress and a partial first week are shown, never judged |
| Stop | the last three complete weeks fell twice in a row (a < b < c read backwards); flat or one fall does not stop |

Beside each week, what the rule says to fix: the **failure rate** (failed ÷ recorded) and
**p50 / p95 latency** of the requests themselves.

## Using it

```
vesper usage                     the last 14 days and every week since the first live use
vesper usage --since 2026-09-20  count from a date
vesper usage --json              machine-readable
vesper usage --by-capability     each week split by the capability that ran
```

**`--by-capability`** (added 2026-09-19, at the owner's request) makes the Phase 2 exit's
"default tool for conversion and organisation" a count. Per week and capability: uses,
did work, failed, and the days it did work. A request counts for a capability only if it
got past resolution; the resolver records its top candidate even when it asked or
matched nothing, and those count as `(no capability)`. `vesper undo` and `vesper ask`
count under their own names. A last line per week totals **conversion**
(`doc.convert`, `docx.create_from_markdown`, `pdf.extract_text`) and **organisation**
(`fs.organise`) with the days they did work. The pass conditions are in
`documents/phase-2-state-of-the-build.md` section 11.

It exits **3** when the stop rule fires, so a script (later, the trigger layer's daily
job) can notice. Looking at the metric is not a use: the command writes no trace.

## Where it stands (2026-09-19, read-only, counts only)

41 live requests on 3 days (2026-09-15, 18, 19), one incomplete week, not judged. **These
are development runs**, made while building Phase 2 (dry runs, test fetches, undo
checks), not the owner's daily use. The baseline for the stop rule should start after the
guided real-store session: `vesper usage --since <that day>`.

## The window was restarted (2026-09-25)

The move to a new Windows account left vesper unusable on 2026-09-21 to 24, so the first
complete week could not reach the 5 days of 7 the exit needs. The exit window is now the two
complete weeks 2026-09-28 to 2026-10-04 and 2026-10-05 to 2026-10-11, judged on 2026-10-12 with
`vesper usage --since 2026-09-28 --by-capability`. The conditions are unchanged, and the
capabilities added since (`documents/capability-expansion.md`) count as uses but not toward the
conversion and organisation conditions. See `documents/phase-2-state-of-the-build.md`, update.

## Choices made under the standing rules

- Every live request counts, whatever its outcome: a dry run or a question asked is use.
  The outcome split keeps use from being mistaken for usefulness.
- Local days, because "daily" means the owner's day, not UTC's.
- Only complete weeks are judged; the rule needs three of them, so it cannot fire before
  the third full week of use.
- The rule's output is a verdict and an exit code, not an enforcement: stopping feature
  work is the owner's decision, which this number informs.
- Not built: a trend chart (dashboards before data are banned), and the nightly run of
  this check (the trigger layer, Phase 4).
