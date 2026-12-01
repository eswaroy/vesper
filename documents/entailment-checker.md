# B1: an entailment checker for cited answers, measured and not admitted

*Top-tier plan item B1, built and measured 2026-12-01 on branch `tt-b1-entailment`. The owner approved
the download list on 2026-11-29 ([b1-download-batch.md](b1-download-batch.md)).*

## What was built

- **`verify/entailment.py`**: the owner's two approved NLI models, each pinned by commit, size and
  hash, so a file that doesn't match is never loaded.
  - Each model's own "entailment" column is read from its hash-checked `config.json`; the two
    models order their labels differently.
  - A passage is judged in windows of two sentences, because spike S5 found a whole passage fails
    as a premise.
  - It runs on onnxruntime's CPU provider.
- **`vesper entailment [setup base|large|all]`**: fetches exactly the approved files through
  `web.download`; with no word after it, it reports each model's state.
- **`knowledge_answer.verify(..., entails=, threshold=)`**: an optional second check after the
  rule. **Nothing passes it**: the measurement did not admit a checker.
- **`eval/entailment_bench.py`**: collect, label, score, measure. The threshold is chosen on dev
  only; fresh is measured once.

## How it was measured

1. **The library:** the pinned mini-library was rebuilt into a scratch store, as P3 did: 444
   sources and 13,473 passages, none held back.
2. **The answers:** every question of `knowledge_dev.yaml` and `knowledge_fresh.yaml` went
   through `knowledge_answer.answer` with the real Qwen3.5-2B on the GPU, on AC. That gave 659
   cited sentences, 420 of them kept by the rule.
3. **The labels:** each kept sentence was read beside the passages it cites and marked as holding
   or not, before any checker score existed (`labelled_by: claude`). 361 hold. Most of the 58 that
   don't are:
   - a role swapped (the encoder called the conditional language model);
   - a cause reversed;
   - a quiz question's option stated as fact;
   - a property of one thing given to another (Self-RAG's to all RAG).
4. **The scoring:** each checker scored every kept sentence, and the time was taken.

## Results (`eval/results/entailment-v1.json`)

| Fresh slice, threshold from dev | Precision of shown sentences | Unanswerables explained | Answerable explained | ms per sentence, p50 / p95 |
|---|---|---|---|---|
| The rule alone (today) | 84.8% (178/210) | 3/24 (12.5%) | 65/96 | — |
| + base (threshold 0.15) | 85.9% (164/191) | 3/24 | 60/96 | 515 / 2,656 |
| + large (threshold 0.95) | **88.4% (76/86)** | **1/24 (4.2%)** | 35/96 | 1,257 / 7,174 |

- **On dev,** the rule alone gives 88.0%. The base model's best is 88.9%; the large model's best
  is 94.3%, at its strictest threshold.
- **The rule alone reproduces P5's measurement:** 83-90% precision and 12.5% unanswerables. That
  agreement is evidence the labels are sound.

**Why neither helps enough:** wrong sentences score almost as high as right ones.

| Model | Median score, wrong sentences | Median score, right sentences |
|---|---|---|
| base | 0.992 | 0.995 |
| large | 0.895 | 0.951 |

The local model's mistakes reuse the passage's own words with a relation changed, and NLI models
trained on MNLI-style data read such word-overlapping sentences as entailed.

## Verdict: not admitted

- **Precision on the fresh slice:** 88.4% at best, short of the 95% target.
- **Unanswerables:** the large model meets the target (4.2%), but only by halving the answers
  that get any explanation.
- **Time:** it adds 1.3-7.2 s per sentence, so a several-sentence explanation would take tens of
  seconds.
- **What stays:** the passages, shown word for word, remain the dependable answer, and the rule
  alone decides what explanation is shown, as before.

## What could work instead (not built)

- A claim-level checker trained for grounded-generation errors (the MiniCheck family). The
  published weights are pickle-only, which vesper refuses; a safetensors or ONNX release would
  need a new download list.
- Constraining the local model to copy whole passage sentences, which removes the paraphrase where
  the errors come from. This is B4's territory.
- A stronger answer model for library explanations: B6, the owner's paid-model decision.
