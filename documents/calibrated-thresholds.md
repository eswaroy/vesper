# Calibrated thresholds (top-tier C4): measured, not admitted

The plan's item C4 ([top-tier-engineering-plan.md](top-tier-engineering-plan.md)): the
resolver's score is a cosine, not a probability (`vesper eval` printed ECE 0.262 were it read as
one), and its cut-offs were measured by hand (`core/resolver.Thresholds`: dispatch at 0.80 with a
lead of 0.05, ask from 0.76). Calibrate it on live outcomes (confirmed, declined, undone, asked
again: never the golden set or the held-out slice) and set the asking band by conformal
prediction, so that it carries a stated error rate instead of a fitted cut. *Gate:* fewer needless
questions at 0 wrong dispatches on golden, and no worse on held-out.

**Result: the gate is not met, and no threshold changes.** The owner's live outcomes certify no
rule looser than today's. Today's rule is the one the evidence supports, so the thresholds stay.
The instrument stays too, and is run again as live outcomes accrue.

```text
vesper calibrate                 labels from what you did, each request decided again by today's
                                 resolver on its stored vector; calibration error before and after
                                 Platt scaling; what the dispatch rule promises at what confidence;
                                 what the asking band catches and how many questions were needless
vesper calibrate --record        appends the numbers to eval/results/calibration.jsonl
vesper eval                      now prints "needless questions" (the gate's own number), and
                                 keeps it in golden.jsonl
```

## What was built

| Part | Where | What it does |
|---|---|---|
| The lead, kept | `core/resolver.py` (`Resolution.lead`, `decision_detail.lead`), `memory/explorer.py` | The top candidate's lead over the runner-up in the whole ranking. An asked request keeps only the candidates above the floor, so its runner-up's score had been lost (found here: every one-candidate question). `vesper trace --explain` prints it. |
| Labels | `eval/calibration.labels` | The rules below; columns only, never words. The visible golden set's and the held-out slice's text hashes are kept out, as A3 does: the held-out file is read by code and never shown. |
| Deciding again | `eval/calibration.decide`, `points_from_store` | Today's resolver on the stored vector, embedded afresh when none was stored, as `vesper replay` does. Runs nothing, calls no model, writes nothing. A trigger's decision and an empty ranking are not the score's. |
| Calibration | `eval/calibration.Platt`, `cross_fitted`, `ece` | A logistic regression on the score and the lead (Newton's method, numpy; the discriminative row, invariant 3). Its error is cross-fitted, five folds. |
| The promise | `eval/calibration.upper_bound`, `certify` | The exact one-sided Clopper-Pearson bound on the wrong share of what a rule dispatches by score. Looser rules are tested in an order fixed before any data was read: today's first, then the direct cut down to 0.76, and the gap down to 0. This is Learn then Test with fixed-sequence testing, the two paths sharing the error budget. A rule is certified only while it and every rule before it hold the bound under `alpha` (5%). |
| The asking band | `eval/calibration.conformal_floor` | Split conformal over the wanted capability's score: the lowest floor that keeps a new request's wanted capability at or above it with probability at least 1 - `miss` (10%). |
| Needless questions | `eval/runner.EvalReport.questions`, `report.py`, `results.py` | A question whose top candidate was the one expected, or asked when nothing should run. An entry that expects a question is not counted. Printed for the visible set and the sealed held-out slice (a count), and recorded. |
| The command | `cli/calibrate.py` | Read-only, numbers only, writes no trace row, changes nothing. |

### How an outcome becomes a label

- **The capability was wanted:** it ran (outcome `executed`) and was not undone, not rated bad and not asked again.
- **Nothing was wanted:** a plain answer or a wish-list entry that was not asked again. This counts **only when today's top candidate was ranked then too**. A capability built later would otherwise read every earlier answer as a refusal of it: a first draft without this rule counted 7 "wrong" dispatches today that were questions asked before those capabilities existed.
- **The capability was not wanted:** the person declined it or undid it.
- **Not used:** anything else (a failure, a dry run, `needs_input`, vesper's own commands, triggers, shadows, the imported history).

## Measured (2026-12-04, AC)

**Live outcomes** (`eval/results/calibration.jsonl`): 439 labelled requests, 34 with the top
candidate right, 358 wanting nothing.

| | |
|---|---|
| Top candidate right, by band | >= 0.80: 14/19; 0.76-0.80: 9/32; 0.70-0.76: 9/117; < 0.70: 2/271 |
| Calibration error | the cosine read as a probability 0.605; **Platt on score and lead 0.019** (cross-fitted) |
| Today's rule | 14 dispatched by score, 1 wrong: **at most 25.1% at 90% confidence** |
| Looser rules | none certified at 5% (direct 0.79: 5 wrong of 19; gap 0.04: 3 of 16) |
| Asking band | **32 of 36 questions needless** (the top was right 10, nothing was wanted 22) |
| The floor 0.76 | catches 30 of 81 wanted capabilities; to promise all but 10% it would start at 0.613 |

**Golden v98** (unchanged: 1,191 entries, routing 96.6%, false dispatch 0.0%, 0 wrong): **31 of 39
questions needless** (the top was the one expected 11, nothing should have run 20). The held-out
slice's count is recorded beside it, in aggregate only.

## What it means

- **The score separates nothing in the asking band.** The lead does not. Neither does the words'
  mood, tried as a third feature and dropped. Below 0.80 the top is right about one time in four.
  Dispatching there would run the wrong capability far more often than it saves a question.
- **Most questions are needless, and the cure is not a threshold.** Dropping the band (sending
  it to no capability) would turn golden's 8 useful questions into misses, which `vesper eval`
  counts as wrong. On the live path, a question first goes to the model reading
  (`core/interpreter.py`, a hosted reading, 0 wrong dispatches measured), and the person is asked
  only when the reading cannot settle it. That is where the needless questions are already mostly
  absorbed.
- **The floor does not catch most wanted capabilities, by design.** The 51 of 81 below 0.76 are
  caught by the same reading (typed requests from 0.70, every spoken one). A conformal floor that
  promised 90% would ask about hundreds of requests that wanted nothing.
- **The promise grows with use.** 14 dispatches by score bound the wrong share at 25%. About 60
  more, with none wrong, would bound it under 5% at 90% confidence. `vesper calibrate --record`
  each month says when a looser rule can be certified. A certified rule is then a proposal that
  goes through `vesper eval` like any routing change. Nothing here moves a threshold by itself
  (no online learning).

## Not built

- **The calibrated probability on the request path.** Recording it would cost nothing, but no
  decision reads it until a rule built on it is certified.
- **Prediction sets over the top three with a "none" class.** There are too few positives (34) to
  give per-candidate probabilities any meaning.
