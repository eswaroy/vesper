# B1: the download batch, for your approval

*Top-tier plan item B1, the entailment checker for cited answers. Your Q3 answer was "a list
first: nothing downloads until you approve it". This is that list. Prepared 2026-11-29, from
Hugging Face's public API (each file's size and LFS hash at a pinned commit).*

## What B1 needs

A second check on a cited answer. A local model's sentence is shown only when its cited passage
**entails** it, by an off-the-shelf NLI model run with ONNX on the CPU. The plan's gate is 95%
precision and at most 5% unanswerables explained on a fresh slice, with the checker's time
reported. These downloads are what that measurement needs. Each model is admitted only if it
meets the gate.

## The list: two candidates, both measured, the better one kept

| # | Repository @ commit | File | Bytes | SHA-256 (LFS) | Licence |
|---|---|---|---|---|---|
| 1 | `cross-encoder/nli-deberta-v3-base` @ `6c749ce3425cd33b46d187e45b92bbf96ee12ec7` | `onnx/model_qint8_avx512_vnni.onnx` | 244,422,413 | `cc4ef779fe3cb1906559e3dbf389469cd5f914c6497484dccf954a82e94b8a56` | Apache-2.0 |
| | | `tokenizer.json` | 8,656,624 | (git blob, checked as `hf.download` does) | |
| | | `spm.model` | 2,464,616 | `c679fbf93643d19aab7ee10c0b99e460bdbc02fedf34b92b05af343b4af586fd` | |
| | | `config.json`, `tokenizer_config.json`, `special_tokens_map.json`, `added_tokens.json`, `README.md` (the licence notice) | 1,052 + 1,346 + 301 + 26 + 2,856 | (git blobs) | |
| 2 | `MoritzLaurer/DeBERTa-v3-large-mnli-fever-anli-ling-wanli` @ `b3546ea6b0346eb6f8d5d68b13c7dc6d0376b3d7` | `onnx/model_quantized.onnx` | 642,587,601 | `2eb57451c9d94a868c3468182177ce75f20ca80cfa41f851af1d7e7e4dc57228` | MIT |
| | | `tokenizer.json` | 8,648,889 | (git blob) | |
| | | `spm.model` | 2,464,616 | `c679fbf93643d19aab7ee10c0b99e460bdbc02fedf34b92b05af343b4af586fd` | |
| | | `config.json`, `tokenizer_config.json`, `special_tokens_map.json`, `added_tokens.json`, `README.md` | 1,056 + 395 + 156 + 18 + 7,580 | (git blobs) | |

**Totals:** candidate 1 is about 255.5 MB, candidate 2 about 653.9 MB; together 909.4 MB. That is
under `hf.download`'s 5 GB cap, and nothing goes on the GPU.

- **Candidate 1 is the small, fast one:** DeBERTa-v3-base trained on SNLI and MultiNLI,
  quantised to int8. Your CPU (i7-1195G7, Tiger Lake) has AVX-512 VNNI, which this file is
  built for. In the API's listing its bytes are the same as the other qint8 files.
- **Candidate 2 is the large, stronger one:** DeBERTa-v3-large trained on MNLI, FEVER, ANLI,
  LingNLI and WANLI (FEVER is fact verification, the task nearest to "does this passage support
  this sentence"), int8. It is slower, and the measurement decides whether that time is worth it.

## What vesper changes to take them (part of B1 after your yes)

- **`hf.download` takes only safetensors weights today**, and skips every other format. An
  `.onnx` file is a graph in protobuf, not pickle: loading it runs no Python. B1 would add ONNX
  as an allowed weights format, under the same rules as safetensors:
  - pinned to the commit, every file hashed against the Hub;
  - no `.py` files;
  - gated repositories refused.

  onnxruntime would then be refused any graph that uses a custom operator domain, or that keeps
  its weights in an external data file. Both candidates are single files.
- **Nothing new is installed:** `onnxruntime` 1.30.0 and `tokenizers` 0.23.2 are already in
  `.venv`.
- `vesper models install TRACE` copies the verified files to `tools/models/hf/...` as a candidate;
  nothing uses them until the measurement admits one.

## Considered and left out

| Model | Why not |
|---|---|
| `lytang/MiniCheck-Flan-T5-Large`, `-RoBERTa-Large`, `-DeBERTa-v3-Large` (MIT) | weights only as pickle (`pytorch_model.bin`): loading can run code, so vesper refuses them |
| `vectara/hallucination_evaluation_model` (HHEM-2.1, Apache-2.0) | needs its own Python modelling code to load (`trust_remote_code`); vesper downloads no code |
| `bespokelabs/Bespoke-MiniCheck-7B` | 7B parameters: a larger general model is banned work |

## Your answer

Approve candidates 1 and 2 (recommended: both, because the measurement picks one), only 1, or
neither.
