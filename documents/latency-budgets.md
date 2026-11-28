# The latency budgets, held

*Top-tier plan item G2, built 2026-11-28 on branch `tt-g2-budgets`.*

Invariant 5: nothing on the always-run path exceeds its budget (vesper-guardrails section 4).
The budgets had been checked by hand. Now every `vesper eval` measures them, the gate fails a
change that breaks one, and `--record` keeps the numbers as the next baseline.

## How it measures (`eval/budgets.py`)

- **What runs.** A seeded sample of 400 golden requests, each through the real `run_request` as a
  dry run in a scratch home: offline, no model, nothing executed.
  - No ACTION is planned: planning reads this machine (the files, the app catalogue, the window
    in front) and is not on the always-run path.
  - A test fails if anything reaches the real planner.
- **What counts.** Each budgeted stage's time per request is the sum of its parts, as
  `latency_by_stage` names them. Stage 3 is `3_embedding`, `3_triage` and `3_side_effects`.
- **Warm-up, then repeats.** The sample is run once untimed, then three times. For each request,
  each stage's fastest run is kept. Both were needed (measured on AC):
  - **The first pass in a process is cold.** In one process, stage 6's p95 went 29.6, 18.9, then
    5.9 ms over three consecutive passes, as the CPU's clock and the caches warmed up.
  - **Other programs' load only ever adds time.** One pass under load doubled every stage,
    including the sensitivity gate, whose code had not changed.
  - **With both, two runs agree within 0.2 ms.**
- **Scope.** This is a warm process: the page, the tray, voice. A one-shot terminal command's
  cold start is not judged here.

## The gate

- **AC power.** A stage over its budget fails `vesper eval`. A stage that was already over at
  the last record on the same power fails only if its p95 grows by more than 20% (and by at
  least 1 ms).
- **Battery or unknown power.** Nothing fails; every time is an upper bound and is reported.
  A GitHub runner reports unknown power, so CI shows the numbers but does not judge them.
- **Stage 10 (plan validation) is not measured, and the board says so.** The only stage-10 time
  recorded, `10_plan`, is an ACTION's read-only planning.
- **Stage 2 (cache lookup) and 11 (cost check)** are not reached by a dry run: they belong to a
  model's route.

## What the first measurement found, and what was fixed

All of these are measured on AC, and none of the fixes changed a decision. The checks:

- all 1,174 golden decisions are identical with the fixes on and off, in one process;
- all 198 replayed requests of the owner's last 30 days are identical with the fixes on and off;
- the ranking is tested identical to the old loop over 300 random queries;
- the attack suite (500 cases with its variants) still has 0 breached, with the same counts per
  class as its recorded run.

1. **Stage 6 included the request's embedding.** The guardrails place the one bge-small pass in
   stage 3. It is now its own time (`3_embedding`). Rows from before 2026-11-28 hold it inside
   `6_resolution`.
2. **Stage 6 was over its 10 ms budget** (p95 15.6 ms cold). Profiled over the golden set:
   - Trigger patterns outnumber `re`'s 512-entry cache, so thousands were recompiled per
     request. They are now compiled once.
   - Each rule grammar read the same words once per capability that needs it: the GitHub grammar
     about 46 times a request. Now there is **one reading per resolution**
     (`parameters.one_reading`). It is kept only while one decision is made, because some
     readers look at the disk (whether a named path exists), so a later request must read afresh.
   - The triggers ran twice on the same words (as typed, and in their courteous form). They now
     run once within the reading.
   - The ranking looped over capabilities in Python. It is now two `reduceat` calls, which give
     the same float32 maxima, the same tie-breaking and the same order.
   - The A/B in one process: resolve p50 12.5-13.0 ms became 5.4-5.9 ms. The golden set's own
     resolve latency went from p50 14.3 / p95 23.8 ms to 3.2 / 6.1 ms.
3. **Stage 5 grew with the session's length.** The session index covered `session_id` alone, so
   SQLite read and sorted the whole session to find its newest ten requests: p50 1.8 ms in a
   session's first quarter, 4.7 ms in its last. Migration 13 adds `idx_traces_session_ts` on
   `(session_id, ts)`, and stage 5 is now flat at about 0.7 ms.
4. **Replay counted 54 false changes.** A `vesper mcp serve` call is a preset (the other agent
   named the tool), and replaying its words was counted as a decision changing. Such calls are
   now left out, as ambient triggers already were. On the owner's 30 days, 6 of 144 decisions
   differ from when they were made. All 6 come from the earlier GitHub and document branches,
   and none from this one.

## The baseline (golden line at `97d79de`, AC)

| Stage | p50 | p95 | Budget |
|---|---|---|---|
| 3 triage (with the embedding) | 4.1 ms | 5.4 ms | 20 ms |
| 4 sensitivity gate | 0.07 ms | 0.11 ms | 10 ms |
| 5 session | 0.70 ms | 0.98 ms | 5 ms |
| 6 capability resolution | 3.9 ms | 5.5 ms | 10 ms |

`vesper eval` takes about 50 s longer with the budgets; `--no-budgets` skips them. The
scoreboard's "Always-run stages within budget" row reads the newest line: 4 of 4.
