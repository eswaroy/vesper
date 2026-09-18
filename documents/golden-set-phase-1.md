# The minimal golden set — Phase 1 baseline

*Established 2026-09-18, Phase 1 step 8. Re-run with `vesper eval`.*

Invariant 8 says no change lands without a golden-set number. This is that number, and
this document is what it means.

## What the set is

55 hand-verified requests in `src/vesper/eval/golden/phase-1.yaml`, drawn from the
owner's imported history (4,367 questions, Jan 2024 – Sep 2026) and **paraphrased**.

**Provenance policy.** Every entry keeps the routing-relevant shape of a real request —
its wording, its error signature, the file type, the way the ask is framed — and drops
every private detail. Names, employers, project names, absolute user paths and domain
specifics are not in the file, because the file is committed to a public repository.
Each entry carries a content-free `provenance` tag naming the cluster it came from,
never a trace id. Nothing from `exported_data/` or `data/reports/` is quoted.

| Slice | Entries | Why this size |
|---|---|---|
| Should dispatch | 41 | Six or fewer per capability, covering the phrasings the corpus actually uses |
| Should not dispatch | 14 | The near-misses: requests to *write* something, ACTIONs, Phase 2 capabilities |
| Executed for real | 16 | Entries naming a committed fixture; the tool runs and its verifier must pass |
| Typed as a person types | 4 | `from_request`: the request alone must yield every parameter, so routing, extraction, execution and verification are all on the hook |

The negatives carry more weight than their count suggests. Two thirds of the corpus's
near-misses are asks to generate — "give me the whole corrected code", "compare these
two versions and tell me which is better" — which look like a tool from a keyword's
distance and are not. Wrong execution is worse than no match.

## Baseline

| Metric | Result |
|---|---|
| **Routing accuracy** | **89.1%** (49/55) |
| Recall@1 | 95.1% (39/41) |
| **False dispatch** | **0.0%** |
| Refusal accuracy | 71.4% (10/14) |
| Asked to clarify | 9.1% |
| Resolve latency | p50 0.07 ms · p95 0.19 ms |
| Executed and verified | 14/14 |
| **Parameters filled from the request alone** | **100%** (3 of 3 that reached execution) |
| End to end | 100% |
| Execution latency | p50 287 ms · p95 746 ms |
| **Model calls** | **0** |

*(The first baseline, before the typed-path entries were added, was 90.2% over 51
entries. The four new entries are harder by design — they name real paths — so the
headline fell while the thing measured grew.)*

Five of the six failures are the same thing: the resolver **asked instead of
deciding**, in the band between the floor (0.70) and the direct threshold (0.80).
Nothing was routed or executed wrongly. `vesper eval` therefore exits 0 on a cautious
failure and 1 only on a wrong one — a gate that goes red for designed behaviour is a
gate people switch off.

The sixth is a **recorded known miss**, `path-03`:

> `diff tests/fixtures/notes.md against tests/fixtures/sheet.csv` → 0.684, under the
> floor, although this is `text.diff_and_merge`'s canonical invocation.

Two file paths in one request dilute the embedding. The fix is a trigger for
"diff A against B", and a trigger must be justified by the corpus rather than by this
file — so the entry is listed under `known_misses`, stays in every number above, is
printed on every run, and does not fail the command. If it starts passing, the report
says so and asks for the list to be shortened. Working around a failure by deleting
the entry is the one thing a golden set must never allow.

## What the first run found

The set paid for itself on the first run, at 82.4%. Four failures were a real coverage
gap rather than a scoring artefact: `env.diagnose_error` claimed signatures whose
**shapes in the corpus its rules did not match**.

| Missed shape | Fixed by |
|---|---|
| `The term 'pkl' is not recognized as the name of a cmdlet` | Trigger widened to cmdlet form |
| `/bin/bash: line 1: nvidia-smi: command not found` | Trigger added; the handler already had it |
| `FileNotFoundError: [WinError 2] The system cannot find the file specified` | `WinError 2` added to trigger and rule; the no-path branch now returns facts and commands |
| `java.io.FileNotFoundException: ... (Access is denied)` | Bare `(Access is denied)` added; the Java and Hadoop form |

Those four fixes took routing accuracy from 82.4% to 90.2% and recall@1 from 86.5% to
97.3%. This is the loop the golden set exists to drive.

## The threshold finding, and why nothing was changed

The four negatives that now produce a clarification score **0.751 – 0.783**, above the
0.70 floor. Step 4 set that floor after measuring generic control questions at
0.58 – 0.68; those controls contained no near-misses, so the floor was calibrated
against the wrong distribution.

Floor sweep over this set (direct 0.80 and gap 0.05 held):

| Floor | Routing | Recall@1 | False dispatch | Refusal | Clarify |
|---|---|---|---|---|---|
| 0.70 (current) | 90.2% | 97.3% | 0.0% | 71.4% | 9.8% |
| 0.74 | 90.2% | 97.3% | 0.0% | 71.4% | 9.8% |
| 0.76 | 94.1% | 97.3% | 0.0% | 85.7% | 5.9% |
| 0.78 | 96.1% | 97.3% | 0.0% | 92.9% | 2.0% |
| 0.80 | 98.0% | 97.3% | 0.0% | 100% | 0.0% |

**The floor was left at 0.70.** Three reasons:

1. **Recall@1 does not move.** The positives scoring below 0.80 reach their capability
   by *trigger*, not by embedding — the four lowest correct matches score 0.637 – 0.700.
   Raising the floor buys refusal accuracy and costs nothing measurable here only
   because triggers are carrying those requests. That is a property of the current six
   capabilities, not a law.
2. **0.80 scores best by deleting a feature.** With the floor at the direct threshold
   the clarification band vanishes: a genuine request phrased unusually is refused
   rather than asked about. Step 4 measured that the right capability is in the top
   three 90% of the time, which is exactly what makes asking worth doing.
3. **51 entries, no held-out slice.** Moving a measured threshold on the evidence of
   four data points, using the same set the change is scored against, is the
   overfitting the plan warns about. The full set (200–400, with a held-out slice)
   arrives in Phase 6; this table is the standing evidence for revisiting the floor
   then, or sooner if the near-miss band grows.

The cost of the current setting is one needless question per ~3.6 near-miss requests.
The cost of getting it wrong the other way is silently refusing real work.

## Running it

```
vesper eval                  # the score, with every failure
vesper eval --json           # the same, machine-readable
vesper eval --no-execute     # routing only, no tools run
vesper eval --only env       # one family
```

Adding an entry: paraphrase first, then name the expected verdict, then run. An entry
whose expectation is "whatever the system currently does" is worth nothing.
