# The triage labelling session

*Top-tier plan item C2, built 2026-11-29 on branch `tt-c2-triage`. The pipeline itself (the pool,
the heads, stage 3) was built in Phase 3, and its design is recorded in
[phase-3-state-of-the-build.md](phase-3-state-of-the-build.md) section 4.8. It has never been run
on real data. This item makes the owner's labelling a session that takes a minute to start.*

## The session: `vesper triage label`

It is yours, at a terminal: it shows your own imported questions, so it refuses without one and
a session working on vesper never runs it. The first time, it builds the pool. The pool reads
the imported questions locally through the sensitivity gate (NORMAL only) and writes ids, hashes
and splits, never words.

For each question you type five keys, one per head, in this order:

```
  task              1 explain  2 write  3 code  4 debug  5 convert  6 analyze  7 plan  8 lookup  9 other
  about             1 programming  2 data_ml  3 writing  4 office_docs  5 system_os  6 academic  7 general
  difficulty        1 simple  2 moderate  3 hard
  needs your files  1 no  2 yes
  answer's shape    1 short_answer  2 prose  3 list  4 code  5 table  6 file
```

For example, `8 1 1 1 1` is a quick lookup about programming that needs none of your files and
has a short answer. The other keys are `s` to skip, `<` to go back, `?` to show the list and `q`
to stop (everything given so far is kept).

- **The order lets the heads train early:** train batch 1, dev batch 1, calibration batch 1,
  then further train batches. `vesper triage train` reads whatever exists, and its dev learning
  curve says when more labels stop helping. The Phase 3 rule is "label no more than the heads
  need": a rarest class of about 50 per head.
- **The held-out split is never offered.** It is labelled once, at the end, for a final score.
- **The split and batch are never shown**, so they cannot sway a label.
- **One ordered log:** `data/triage/labels-session.jsonl` holds a label or a skip per line, with
  the text hash, the schema (`triage-labels-1`) and the day; never words. The latest word on a
  question wins, so going back and skipping withdraws a label. `train` and `status` read only
  the latest.
- **The vocabulary is Phase 3's proposal, kept as it is.** Changing it is a new schema version,
  and it must happen before the first label is written.

## Found on the way, fixed

- **`vesper forget` did not reach `data/triage/`.** Its batch files hold question words, and its
  label log and pool hold hashes and ids. The folder is now one of `lifecycle.PRIVATE_SETS`, and
  forget's cleaner reads `.jsonl` files too: it had read only `.json`, `.txt` and `.tsv`, so no
  label line could ever have been removed. No other private folder holds a `.jsonl` file.
- **A pool that forget had touched could not be read.** A tombstone has no split, and
  `vesper triage batch` failed with a `KeyError`. Every reader now passes tombstones over.

## Measured

- **Tests:** 24 in `tests/test_triage_session.py`, plus the Phase 3 ones. Each fix has a test
  that failed first.
- **Not measured: your time.** At about 10 seconds a question, one batch of 200 takes about 35
  minutes. The first three batches, which make the heads trainable and scorable, take about
  1 h 45 min.
- No routing change: the heads record verdicts only, and nothing routes on them.

## The first labels (2026-12-01): labelled by Claude, at the owner's word

The owner delegated this labelling to Claude on 2026-12-01. The answer-quality judging stays the
owner's, because that set grades Claude's own later work. So:

- **The questions passed through Claude**, a hosted model: NORMAL only, read from the store by
  the pool, each shown cut to 300 characters, and never the held-out split.
- **Every line is marked `labelled_by: claude`**, in its own file,
  `data/triage/labels-claude.jsonl`. A label the owner gives later in `vesper triage label`
  replaces Claude's for that question, because the latest word wins.
- **The batches done:** train 1, dev 1 and calibration 1. That is 600 questions: 547 labelled
  and 53 skipped as fragments that need an earlier turn ("continue", "17", "not working").

`vesper triage train` gave this, with 187 train labels and 186 dev labels:

| Head | Dev accuracy | Dev macro-F1 | ECE before calibration | ECE after | Rarest class |
|---|---|---|---|---|---|
| needs_retrieval | 0.688 | 0.686 | 0.122 | 0.049 | 87 |
| complexity | 0.640 | 0.612 | 0.165 | 0.103 | 21 |
| domain | 0.586 | 0.513 | 0.321 | 0.084 | 4 |
| task_type | 0.548 | 0.443 | 0.348 | 0.095 | 1 |
| expected_format | 0.478 | 0.402 | 0.172 | 0.089 | 0 |

**The heads are not installed.** Only `needs_retrieval` reaches the minimum of 50 examples in its
rarest class, and the learning curve has one point. Phase 3's rule is to label more train
batches until the curve flattens. Calibration cut every head's ECE, by between 0.06 and 0.25.
Nothing routes on these heads, so there is no golden change.

## Your steps

1. `vesper triage label`, in as many sittings as you like.
2. `vesper triage train` after a batch or so: per head, dev macro-F1, ECE and the rarest class's
   count, and the learning curve.
3. `vesper triage train --install` once the curve flattens: every request then records
   `task_type`, `domain` and `complexity`.
