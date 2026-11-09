# Third-party intake (the master plan's section 12)

Every outside model, dataset or project brought in, and how it passed. Files live outside git
(`models/`, `data/`, `tools/`); this page is the record. The owner approved the batch on
2026-11-08 ("approved", against the list in `knowledge-memory-implementation.md`).

"Licence read" means the licence statement was read at the source that day, not taken from a label
alone. Hashes are SHA-256 at the commit named; a file that differs is not used.

## Models

| Item | Commit | File | Size (bytes) | SHA-256 starts | Licence read | Runs? |
|---|---|---|---|---|---|---|
| `cross-encoder/ms-marco-MiniLM-L6-v2` | `233902d2` | `onnx/model_qint8_avx512_vnni.onnx` | 23,200,716 | `3573b6b9` | Apache-2.0, on its card | S2, CPU, ONNX Runtime |
| `Xenova/bge-reranker-base` | `280bcc27` | `onnx/model_int8.onnx` | 278,825,308 | `2059d8ef` | The weights are `BAAI/bge-reranker-base`'s, MIT on its card; this conversion states no licence of its own | S2, CPU, ONNX Runtime |
| `cross-encoder/nli-MiniLM2-L6-H768` | `b95119ce` | `onnx/model_qint8_avx512_vnni.onnx` | 82,823,065 | `449024a8` | Apache-2.0, on its card | S5, CPU |
| `ibm-granite/granite-4.0-1b-GGUF` | `b27c2fe3` | `granite-4.0-1b-Q4_K_M.gguf` | 1,023,645,440 | `22ec0f9c` | Apache-2.0, on its card | S4, local server under `Limits` |
| `LiquidAI/LFM2-1.2B-RAG-GGUF` | `d8628e89` | `LFM2-1.2B-RAG-Q4_K_M.gguf` | 730,894,048 | `5e4d123c` | LFM Open License v1.0, read in full: personal use free; commercial use only under US$10M revenue | S4 |
| `LiquidAI/LFM2.5-1.2B-Instruct-GGUF` | `8ed28802` | `LFM2.5-1.2B-Instruct-Q4_K_M.gguf` | 730,895,168 | `b1b3de11` | LFM Open License v1.0, as above | S4 |
| `unsloth/DeepSeek-R1-Distill-Qwen-1.5B-GGUF` | `3cb4d155` | `DeepSeek-R1-Distill-Qwen-1.5B-Q4_K_M.gguf` | 1,117,321,312 | `f3bdf9cf` | Apache-2.0, on its card | S4 |
| `agentscope-ai/QwenPaw-Flash-2B-Q4_K_M` | `18f17bf4` | `QwenPaw-flash-2B-20260330-q4.gguf` | 1,560,460,928 | `fb733894` | Apache-2.0, on its card | S4, if it fits `Limits` |
| `PleIAs/Pleias-RAG-1B-gguf` | `443722af` | `Pleias-RAG-1B.gguf` | 2,393,458,272 | `c6e7da82` | Apache-2.0, on its card | S4; too large for the card as fetched, quantized here |

## Data

| Item | Commit or date | Licence read | Used for |
|---|---|---|---|
| `xiaowu0162/longmemeval-cleaned`: `longmemeval_oracle.json`, `longmemeval_s_cleaned.json` | `98d7416c` | MIT, on its dataset card and on `xiaowu0162/LongMemEval` | P6 |
| arXiv descriptive metadata, abstracts included | read 2026-11-08 | CC0 1.0, arXiv's API terms | P8 human passages; choosing papers |
| AutoGPT `classic/benchmark` | to pin when fetched | The root `LICENSE` reads: everything outside `autogpt_platform` is MIT | P9, P10 |

## Ideas reworded under vesper's rules (P8)

| Source | Licence | Used for |
|---|---|---|
| Wikipedia, "Signs of AI writing" | CC BY-SA, page text not copied | The categories in `core/banks/tells.yaml`, rewritten as rules, and the caution that these are only potential signs |
| `blader/humanizer` | MIT, read on GitHub 2026-11-09 | The pattern list, reworded; no code taken |
| arXiv abstracts, 2015-2020 | CC0 1.0 (arXiv metadata) | `golden/humanize/human.yaml`, 52 passages |

**Not fetched from:** shadow libraries, or any site that refuses automated clients. arXiv is read
through `export.arxiv.org`, at least 3 s apart.
