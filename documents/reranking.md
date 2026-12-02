# B2: a second retrieval stage, measured and not admitted

*Top-tier plan item B2, built and measured 2026-12-02 on branch `tt-b2-rerank`. The owner approved
the three rerankers of [b2-download-batch.md](b2-download-batch.md) the same day.*

## What was built

- **`memory/corpus/rerank.py`**: the three approved cross-encoders as ONNX graphs.
  - Each is pinned by commit, size and hash; a file that does not match is never loaded.
  - It runs on onnxruntime's CPU provider.
  - It fits the retriever's own `Reranker` protocol (`model_name`, `score`), so
    `Retriever(..., reranker=)` reorders its fused top hits with it.
- **`vesper rerank [setup minilm|mxbai|bge|all]`**: fetches exactly the approved files through
  `web.download`; with no word after it, it reports each model's state.
- **`vesper eval --corpus --rerank minilm|mxbai|bge [--rerank-top N]`**: measures a reranker on
  the pinned slice. With no word after `--rerank`, it measures the earlier Qwen reranker as before.
- **`speech.verify_models(..., setup=)`**: a missing file now names the command that fetches it
  (this command, or `vesper entailment setup`, never `vesper voice setup`).
- **Nothing on the request path uses a reranker.** The measurement did not admit one.

## A correction to the approved list

The list said making bge-reranker-base's int8 graph needed no new package. That was wrong:
onnxruntime's quantizer needs the `onnx` package, which is not installed.

- The setup now refuses in words.
- bge was measured as its verified fp32 graph instead.
- No package was added.

## Results (`eval/results/rerank-v1.json`; the pinned slice, 31 questions)

| Stage | recall@1 | recall@5 | Rerank p50 / p95 | Power |
|---|---|---|---|---|
| First stage only (today) | 48.4% | 90.3% | — | — |
| + MiniLM-L12 int8 (top 20) | 64.5% | **96.8%** | 1.73 / 1.96 s | AC |
| + mxbai-base int8 (top 20) | 64.5% | 87.1% | 10.7 / 30.9 s | battery |
| + bge-base fp32 (top 20) | 51.6% | 93.5% | 8.4 / 31.2 s | AC |

MiniLM reading fewer of the first stage's hits (on AC; **this choice is fitted on the slice**):

| Candidates | recall@1 | recall@5 | Rerank p50 / p95 |
|---|---|---|---|
| 20 | 20/31 | 30/31 | 1.90 / 2.15 s |
| 10 | **21/31 (67.7%)** | 29/31 | **0.93 / 1.07 s** |
| 5 | 20/31 | 28/31 | 0.45 / 0.57 s |

## Verdict: not admitted

- **At the plan's 20 candidates,** no reranker reaches 65% recall@1. MiniLM is one question short,
  and its p95 is 2.0 s on AC against 1.5 s on battery.
- **Ten candidates clear both on AC,** but that number was chosen on the very slice that would
  judge it, and the gate is timed on battery, where this laptop runs 2-4x slower.
- **What decides it:**
  1. a fresh slice of file questions, written before any run;
  2. `vesper eval --corpus --rerank minilm --rerank-top 10` on battery.
- **The necessity gate** reads the first stage's distances, so a reranker does not change which
  questions reach the files (3 of 51 general). Its refit as a calibrated head needs a held-out
  split the repository does not have yet.
- **mxbai and bge** are slower and no better here. Their files stay on disk; the owner deletes.
