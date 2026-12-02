# B2: the reranker download batch, for the owner's approval (Q3: a list first)

*Top-tier plan item B2, "retrieval in two stages", prepared 2026-12-02. Nothing below downloads
until the owner approves this list. Anything not on it needs a new list.*

**Approved by the owner on 2026-12-02: all three.** Measured in [reranking.md](reranking.md).

## Why

Today the owner's files are searched with bge-small (BM25 plus dense, fused); recall@1 is 48.4%
on the pinned corpus slice.

- B2 adds a second stage for questions that reach the files: a cross-encoder reranks the top 20.
- The plan's gate:
  - recall@1 of 65% or better;
  - p95 added time under 1.5 s **on battery**;
  - general questions wrongly sent to the files no more than today (3 of 51).
- The reranker measured before (Qwen3-Reranker-0.6B, fp32 torch) took 186 s a question.
- Every candidate below is ONNX on onnxruntime's CPU provider, already installed, as B1's NLI
  models are, so no package is new.

## The candidates

Each is pinned to the commit read on 2026-12-02. Sizes are in bytes; SHA-256 is given for large
(LFS) files, the git blob id for the small ones.

### 1. `cross-encoder/ms-marco-MiniLM-L12-v2` (Apache-2.0): small and fast

Commit `7b0235231ca2674cb8ca8f022859a6eba2b1c968`.

| File | Size | Hash |
|---|---|---|
| `onnx/model_qint8_avx512_vnni.onnx` | 34,311,898 | sha256 `148a402605f68037609b081d3f4e85154f49cd89f9e93990cfbe8120ae34410c` |
| `tokenizer.json` | 711,396 | blob `688882a79f44442ddc1f60d70334a7ff5df0fb47` |
| `config.json` | 791 | blob `bbc41782cb3876f78241487991bd9c17fb7aa1b4` |

This is the int8 build for this CPU's AVX-512 VNNI, the same family and build as the B1 base
checker. It was trained on MS MARCO web-search pairs, English only.

### 2. `mixedbread-ai/mxbai-rerank-base-v1` (Apache-2.0): larger, stronger on published benchmarks

Commit `800f24c113213a187e65bde9db00c15a2bb12738`.

| File | Size | Hash |
|---|---|---|
| `onnx/model_quantized.onnx` | 244,290,378 | sha256 `4c2b8acf7c8053c4a1cc0f5625c45939affbd912eedf19998ff8e5c56770858e` |
| `tokenizer.json` | 8,649,139 | blob `32f09d02dcb997643f7f1388eb7d695de0d95bef` |
| `config.json` | 967 | blob `4335ace9f28f73fee50b48a5b142efae33688a48` |

### 3. `BAAI/bge-reranker-base` (MIT): the plan's named candidate

Commit `2cfc18c9415c912f9d8155881c133215df768a70`.

| File | Size | Hash |
|---|---|---|
| `onnx/model.onnx` | 1,112,459,588 | sha256 `15b9a8c3da82eddf263df571281166e00e9308fe19d077084b642ebfcaf06d2b` |
| `tokenizer.json` | 17,098,107 | sha256 `9eb652ac4e40cc093272bbbe0f55d521cf67570060227109b5cdc20945a4489e` |
| `config.json` | 799 | blob `ff248a5f7d76e27b10778b3c593c9fba1df4c448` |

BAAI publishes no int8 file. The plan's "int8 ONNX on the CPU" therefore means quantizing the
fp32 file here:

- onnxruntime's dynamic quantization (**correction, 2026-12-02:** it needs the `onnx` package, which
  is not installed; nothing was added, and bge was measured as its fp32 graph);
- the result's hash is recorded and pinned like a download;
- the fp32 file is kept, never deleted (the owner deletes).

## Left out

- **`Xenova/bge-reranker-base`:** it has int8 files, but no licence is stated.
- **`*.bin` weights:** pickle, which vesper refuses.
- **The GGUF reranker on the GPU:** it waits for B3, the GPU arbiter, and needs its own list.

## What happens after approval

1. Fetch through vesper's pinned path (`hf.download` with ONNX allowed, as approved for B1).
2. Measure all three on the pinned corpus slice and the 51 general questions:
   - recall@1 and @5;
   - added time p50/p95, on AC and on battery;
   - general questions sent wrongly.
3. Admit at most one, and only if it meets the gate. Refit the necessity gate as a calibrated
   linear head with a held-out split.
