# C5: preference tuning, the pairs and a reward head

Top-tier engineering plan, item C5: "Blind `compare` picks and ratings become pairwise preferences
for the reward model the original plan calls for. It needs a few hundred pairs; today there are 23
picks and 24 ratings. C1 makes them accrue. No date is promised." The owner handed C5 over on
2026-12-06 with the rest of horizon 4. Built 2026-12-09 on branch `tt-c5-preferences`.
**Built, not trained: the owner has 38 pairs of the 300 it needs.**

## 1. Where the pairs come from

Every pair is a decision the owner made, never a model's (`training/preferences.py`):

| Source | A pair is | Never |
|---|---|---|
| `vesper compare` | the picked answer over each one not picked, from a judged comparison | a tie |
| the answer-quality set (A3) | its **open** part's pick, a or b, **made by the owner** | "about the same", "both bad", a skipped question, **the sealed part** (A3's gate: never training data), **a pick someone else made for the owner** (`labelled_by` other than `owner`) |
| ratings | a model answer rated good over one rated bad, **to the same question** (text hash) | a rating alone (counted, not paired) |

Only NORMAL rows, only the owner's own (`traces_live`: no shadow, no imported history). The same two
answers from two places count once. A pair's question is its text hash; that is the split's key.

**A pick made for the owner is not the owner's preference.** On 2026-12-01 the owner delegated A3's
judging, and all 150 of its pairs carry `labelled_by: claude`. A reward head of the owner's taste
must not learn Claude's, so those picks are left out and `vesper preferences` counts them apart
("Left out: N answer-quality picks made for you by someone else"). A pick with no mark is the
owner's, as `eval/quality.py` reads it. The first draft of C5 counted them (52 of 90 pairs); the
same day's review found it and dropped them (tested).

## 2. The reward head

Following the training skill's default (frozen embeddings and a linear head; no fine-tune before
the ablation says so): the bge-small vector of "question, blank line, answer" for the chosen answer
minus the rejected one's, then a logistic regression with no intercept on both orders (a
Bradley-Terry model). Seconds on the CPU; **nothing leaves the laptop**.

- **Refused until 300 pairs** (`ENOUGH`, the plan's "a few hundred"), and again if fewer than 300
  still have both answers' words (a forgotten answer drops its pair).
- **Split by the question** with a frozen salt (`SALT`), one question in five dev: a question is
  never on both sides (tested).
- **Reported beside a trivial rule it must beat**: the longer answer wins.
- **Kept as JSON**, `data/training/preferences/reward.json`: the weights, the embedder's name, the
  report, the salt, and the trace ids of the answers it learnt from (never words; never a pickle).
  `vesper preferences` says when any of those answers has since been forgotten: the head is then
  stale and should be trained again (a weight vector cannot be made to unlearn one answer).
- **Not admitted** (`"admitted": false`): nothing reads it. Admitting it, and what it would decide
  (re-ranking two drafts, a shadow's verdict, the cascade's escalation), is a later decision with
  its own measurement on A3's sealed part.

`vesper preferences` prints counts only (pairs by source, ratings, how far from 300, the kept head);
`vesper preferences train` trains and writes one content-free trace row (`preferences.train`,
counted apart as vesper's own command).

## 3. Measured on the owner's data (2026-12-09, counts only)

- **38 pairs**: 24 from compare, 14 from ratings (21 good and 10 bad model answers), 0 from the
  quality set (its 100 open picks were made by Claude under the owner's delegation: left out).
- The chosen answer was the longer one in 39.5% of pairs: the owner does not simply prefer longer
  answers.
- A one-off check of the method on those 38 (5-fold, folds by question; not kept): the head was
  right on 34.2%, a 95% interval of about 19-49%. **No signal at 38 pairs**, as the plan expected;
  that is the reason for the 300-pair floor, not a verdict on the method. Pairs grow with each
  judged `vesper compare` and each pair of ratings to one question.

## 4. What is not done

- No head is trained on the owner's data (38 < 300).
- Nothing uses a head; admission is the owner's, with a measurement.
- Fine-tuning a generator on the pairs (DPO and its kin) is not built: it needs far more pairs,
  and the blockers in `documents/fine-tuning-blockers.md`.
