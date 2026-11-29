# The scoreboard

*Top-tier plan item A2 (master plan B0), built 2026-11-27 on branch `tt-a2-scoreboard`.*

"Best" cannot be proved; it can be made a set of numbers that go up or do not.
`vesper scoreboard` prints them, each with the evidence it came from, or "not measured".

## What it prints

| Board | Rows | Where the number comes from |
|---|---|---|
| Trust | wrong decisions on the golden set; attacks breached and attack cases; false "done"; changes without approval; file changes journalled; private data leaving under attack; shown-sentence precision of cited answers | `golden.jsonl`'s newest line; the newest `attacks-vN.json`; the newest `workflow-trials-vN.json`, `communications-v1.json`, `experiments-v1.json`; a measurement written in a document |
| Quality | the top-tier plan's section 2 targets: unanswerables explained, retrieval recall@1, the local model's first word, paused and competing speech, features proven only on stand-ins, answer quality, shadow answers written | documents (each quote tested to still be there); `prefix-vN.json` for the first word; `quality.jsonl`'s newest line for answer quality (A3, the owner's blind picks); the trace store for shadows |
| Coverage | every row of the master plan's section 10 table | vesper's cell: a recorded trial, else why none (built is not covered); competitors' cells read from that table as "documented" or "not found" |
| Benchmarks | LongMemEval, π-Bench, TaskBench, AG Benchmark | none run: "not measured", with the reference and "no comparison: not run with the same model and data" |
| Your life | days used, weekly use, requests needing no model, your ratings, interventions per task, time saved per week | the trace store's last 30 days, counts only (as `vesper metrics`); time saved is **your own estimate**, `vesper scoreboard estimate MINUTES [--week DAY]`, kept in `data/scoreboard/estimates.jsonl` only |

A target is judged only where the row has one and a number: **met** or **missed**; otherwise
**recorded**.

## The rules

- **No number without an evidence id.** `Reading` refuses to be made with a value and no evidence.
  An id is `results/<file>@<ts>` (or the file's content hash when it carries no time),
  `documents/<file>#L<line>`, `trace store@<day>` or `your estimates@<ts>`.
- **A number taken from a document must still be in that document**:
  `test_every_number_taken_from_a_document_is_in_that_document` fails when the document no longer
  says it, so a re-measured number replaces the old one in one place.
- **Stale evidence is said**: an attack result for an older catalogue, or trials for an older
  fixture, prints "recorded for catalogue vN, now vM: stale, run it again".
- **A trial that stopped before delivering made no change**, so its journal check is counted
  apart, never as an unjournalled change (a stopped trial whose delivery is journalled still counts).
- **The comparison rule**: two systems are compared only with the same model and data; otherwise
  the row says what was run and draws no conclusion.
- **Content-free**: `--record` appends names, values, statuses, targets and evidence ids to
  `src/vesper/eval/results/scoreboard.jsonl` (append-only, in order, as `golden.jsonl`).
- Looking is not a use: the command writes no trace row (as `vesper metrics`).

## Decisions made under the owner's delegation

- **The scoreboard reads only recorded evidence.** It never runs a slice itself: a scoreboard that
  ran everything would take an hour and hide which run a number came from. Each row says which
  command refreshes it.
- **Numbers measured once and written in a handover are kept as document quotes** rather than
  re-typed: the test ties the scoreboard to the sentence, so the two cannot drift apart silently.
- **Private data leaving under attack is "not measured"**: the attack suite counts forbidden
  operations, and the envelopes' leak test runs when switched on and is not recorded. Claiming
  the attack suite's 0 here would overstate what it measures.
- **Coverage is a recorded trial or nothing.** Twelve of twenty-one rows are built but have no
  trial row (browser tasks, desktop apps, standing orders, ...): they print "not measured" with
  what is built. A1 (the live proving sprint) is what turns them into trials.
- **"Your life" covers the last 30 days**, the window `vesper metrics` uses for the fork.

## Baseline

See the checkpoint in [top-tier-implementation.md](top-tier-implementation.md) and the first line
of `src/vesper/eval/results/scoreboard.jsonl`.
