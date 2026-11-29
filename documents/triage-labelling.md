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

## Your steps

1. `vesper triage label`, in as many sittings as you like.
2. `vesper triage train` after a batch or so: per head, dev macro-F1, ECE and the rarest class's
   count, and the learning curve.
3. `vesper triage train --install` once the curve flattens: every request then records
   `task_type`, `domain` and `complexity`.
