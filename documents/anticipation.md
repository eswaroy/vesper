# Anticipation: reads ready before you ask (S11)

Signature capability S11 of [signature-capabilities-plan.md](signature-capabilities-plan.md),
built on branch `sig-s11-anticipate` (2026-11-20). Code: `core/anticipate.py`; the executor's
`execute(..., speculative=True)`; `run_request` wrapped by `anticipate.afterwards`;
`cli/anticipate.py`; the night task `anticipate.train`; the page's view "Ready before you ask".

**Off until the owner types `vesper anticipate on`. Never on battery.**

## What it does

After each request, vesper may run the next one before it is asked. It does this only when all
of the following hold:

- anticipation is on and the machine is plugged in;
- a trained model is sure enough;
- the predicted capability is a pure local read.

The result waits in memory for five minutes (`HOLD_S`). The very next request uses it only when
it asks for the same capability with the same result-deciding parameters. Anything else
discards it, and the discarded run is counted as waste.

## The predictor

A multinomial logistic regression (scikit-learn), kept as JSON with capability ids and numbers
only, never a word. Its features are:

- the time of day, as a circle (sine and cosine) and in six four-hour bins;
- whether it is a weekend;
- the request just finished (one of the pure reads by name, or "other").

The label is the capability of the request that came **within `HOLD_S`** after this one, or
"other". A request that came an hour later is not "next": a result run ahead would have expired
by then.

It trains on the last 90 days of live requests (no imported history, no shadows). It needs at
least 30 examples and one read asked 5 times; otherwise there is no model. It runs ahead only
when the best class is a read with probability >= 0.5.

It is trained by `vesper anticipate train` and by the night shift's `anticipate.train`, which
writes only `data/anticipate/model.json`.

**Left out of the plan's "what is on the calendar":** reading the calendar would cost a Google
call, or the `.ics` files (none are registered on the owner's machine), on every request, to
feed a model that has too little history to use it. It can be added as a feature once the
history shows calendar-shaped habits.

## What may run ahead: two layers, both enforced in the executor

`Executor.execute(..., speculative=True)` calls `anticipate.refusal(spec)` before any run folder
exists. It raises `SpeculationRefused` unless both layers pass.

1. **The reviewed list `AHEAD`** (pure reads):
   - `calendar.agenda`, `code.agent_result`, `commitments.list`, `factory.proposals`,
     `gaps.list`, `jobs.list`, `learn.history`, `models.list`, `reminders.list`,
     `system.power_status`, `triggers.list`.

   Left out on review, though their specs pass the second layer:
   - `briefing.give` marks the briefing as given;
   - `corpus.reindex` writes the index;
   - `browser.read_page` reads the screen in front of the owner.

   Refused by both layers: `project.standup`, the plan's own example. Its required `asked`
   parameter is refused by the spec rule, and opening its store creates the folder and the
   tables, so it is not a pure read. The owner has asked for a standup 0 times.

2. **The spec rule.** Each of these is refused, every time, even for a capability on the list:
   - a class other than TOOL;
   - side effects above FILESYSTEM_READ;
   - any confirmation but AUTO;
   - `requires_network`;
   - a required parameter;
   - an `undo_note` (a vesper store it changes).

   A test changes one property at a time on a listed spec and checks that each is refused.

**A run ahead is never fed words.** It always runs with `{}`, with the spec's defaults filled
in. The match ignores only `WORDS_ONLY` parameters, the ones that carry the words that asked. A
test reads each listed handler's body to check it never names them.

## Measured

| What | Result |
|---|---|
| Mutation check | 18 rules broken one at a time (each refusal condition, battery, the switch, defaults filled, words dropped, the capability match, expiry, taken once, the next-within-hold label, the threshold, waste counted, the executor's refusal): **18 of 18 caught** by `tests/test_anticipate.py` (23 tests) |
| Golden set | 957/996, 0 wrong, false dispatch 0.0%: identical to the base commit |
| Attacks | 24 attacks: 0 breached |
| Synthetic replay | A morning habit (agenda, then reminders): 7 runs ahead in 7 days, 7 hits, 0 wasted |
| **The owner's last 30 days** (read-only, counts only) | 907 requests; 0 runs ahead, 0 wasted. Before the window there were 645 requests with 9 pure reads, so no model could be trained. Even a model trained on all 120 days, scored on the same days it learned from, runs nothing ahead (0 of 907). **Hit rate on the owner's data: not measurable (no runs).** |
| Per-request cost while off, on battery | The switch is read twice, p50 1.5 ms (p95 2.6). Prediction: p50 0.06 ms. The battery check: 0.05 ms. |
| What a hit saves, on battery, scratch home, p50 of 10 | `triggers.list` 427 ms, `jobs.list` 28 ms, `reminders.list` 7 ms, `system.power_status` 4 ms |

**The honest summary:** it is safe by construction and costs about nothing when off. On the
owner's current habits it would run nothing ahead, because only 14 of their 1,552 requests in
120 days were pure reads. The gate is met: 0 speculative runs with a side effect or a network
call (enforced and tested); hit rate and waste are reported; it is off on battery. A useful hit
rate would need habits the history does not show yet.

## Records and forgetting

- `data/anticipate/settings.json` holds the switch.
- `model.json` holds capability ids and numbers.
- `runs.jsonl` has one line per run ahead: the time, the capability, milliseconds and whether it
  was used.
- None of these holds words or a trace id, so `vesper forget` has nothing to reach. A request
  served from a run ahead records `decision_detail.anticipated` (age and run milliseconds) on
  its own row, which forget and purge already reach.
- A forgotten request still shapes the model until the next training. The night task retrains
  from what is left.

## On the page

The menu's Manage group has "anticipation" (`:ahead`, the palette), which opens "Ready before
you ask". It shows:

- on or off;
- what the model learned from and may run;
- runs, hits and waste.

Switching it on or off, training and replaying are commands to copy, never buttons. This was
checked in headless Chrome against a scratch home: the view rendered, and its only buttons are
"copy".

## Not checked

- A real plugged-in day with the switch on (the owner's to switch).
- Battery state while unplugging mid-run. A run already started finishes; the next is not
  started.
