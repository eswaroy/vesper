# Knowledge spikes (P0 of the knowledge-memory plan)

Throwaway measurements that settle a design question before the design depends on it. Each row is
a number and a decision. **Measured** means on this laptop, with the power state stated. Spike
scripts are not kept in the repository.

| # | Question | State | Result | Decision |
|---|---|---|---|---|
| S1 | How large can the context be? | done (before P0) | 4,096 / 6,144 fit `Limits`, 8,192 does not (plan section 8) | Default 4,096, deep mode 6,144 |
| S2 | Which reranker fits on the CPU? | **done** | below: neither raises recall@1 | None adopted; hybrid search alone |
| S3 | Which parser keeps maths? | not run (MinerU and Docling not installed) | | P3; no PDF in the mini-library yet |
| S4 | Which model of at most 2B is most faithful? | **done** | below: incumbent 43% of sentences supported | Keep Qwen; P5 extractive fallback |
| S5 | What decides if a passage supports a sentence? | **done** (no labelled paraphrases) | below | The rule; NLI not adopted |
| S6 | Do GPU and CPU vectors agree? | not run yet (needs a GGUF embedder; bge-small runs on the CPU) | | P3 |
| S7 | Encrypted store at 150,000 chunks | **done** | below | Encrypted store, RAM matrix: as planned |
| S8 | Which embedder and dimension? | not run (each candidate is a long CPU rebuild: overnight, the owner's to start) | bge-small kept | P3, P4 |
| S9 | What chunk size? | not run (a rebuild per size, same reason) | 350 tokens kept | P3 |
| S10 | Can a sealed worker reach only vesper's proxy? | **done** | below | Internal network plus a relay |

## S7. Encrypted store at 150,000 chunks

Measured 2026-11-08, **battery**, synthetic: SQLCipher, 150,000 chunks of about 170 words drawn from
a 30,000-word vocabulary with Zipf weights, 150,000 x 1,024 float32 vectors as BLOBs.

| What | Result | Bar |
|---|---|---|
| Build, one transaction per 2,000 | 43.9 s, 976 MiB on disk | |
| Load the whole matrix into RAM | **3.83 s**, 0.55 GiB of free RAM used | under 10 s: pass |
| Dense search, top 60, in RAM | p50 12.7 ms, p95 15.1 ms (30 queries) | |
| FTS5 BM25, top 60, under SQLCipher | **p50 5.1 ms, p95 25.1 ms**, max 35.4 ms (40 OR queries of 2-5 terms) | p95 under 300 ms: pass |

Free RAM was 4.06 GiB before the load and 3.53 GiB after, so the plan's 1.5 GiB guard has room.
Random text is not a book: real term distributions will differ, so P4 measures on real chunks.

## S10. Can a sealed worker reach only vesper's model proxy?

Measured 2026-11-08 with the `vesper-sandbox` image and stand-ins: a listener on the host's
127.0.0.1 (standing for the proxy that will call `core/providers.stream_chat`), a Docker
`--internal` network, a small TCP relay container on both that network and the default bridge
forwarding to `host.docker.internal`, and a worker on the internal network only, with
`--cap-drop ALL`, `--read-only`, `no-new-privileges` and user 65534.

| From the worker | Result |
|---|---|
| The relay's address | reached the stand-in (`proxy-ok`) |
| `host.docker.internal` directly | refused |
| 1.1.1.1:443 | refused |
| A DNS name on the internet | refused (no resolution) |

Decision: P10's free-model worker gets an internal network and a relay as its one way out. The key
stays on the host, because the worker only ever speaks to the proxy. The real proxy is P10's work,
and it must still check every request as `stream_chat` does.

## S2. Does a CPU cross-encoder help? (2026-11-09)

Dev slice, 96 answerable questions over the books-only mini-library (393 sources, 11,084 passages).
Measured on AC, with another job on the GPU, so the times are upper bounds. Top 30 reranked to 8.

| Variant | recall@1 | recall@5 | recall@8 | Retrieval p50 / p95 ms |
|---|---|---|---|---|
| BM25 | 81.2% | 92.7% | 96.9% | 27 / 39 |
| Dense | 85.4% | 96.9% | 97.9% | 8 / 11 |
| **BM25 + dense (RRF)** | **87.5%** | **96.9%** | **97.9%** | 44 / 59 |
| + maths tokens | 87.5% | 96.9% | 97.9% | 42 / 60 |
| + term hits | 82.3% | 96.9% | 97.9% | 49 / 62 |
| + ms-marco-MiniLM-L6-v2 | 87.5% | 96.9% | 99.0% | 872 / 1,029 |
| + bge-reranker-base | 87.5% | 99.0% | 100% | 2,784 / 3,800 |

20 passages: ms-marco p50 536 ms, bge-reranker-base 1,847 ms (the 1.5 s bar). **Neither is adopted**:
no gain at rank 1, and the one gain at rank 5 costs more than the bar allows. `rerank.py` stays a
measurement tool. **Maths tokens were not really tested**: no dev question carries `$...$`. A first
S2 run reported a .812 baseline; that run had the type boost on by mistake (the eval's default), the
table above is the corrected one.

## S4. Which local model of at most 2B cites best? (2026-11-09)

30 dev cases, the top passages from the hybrid search, 220 tokens (DeepSeek 900), GPU, AC. Card peaks
927-1,461 MiB, all inside `Limits`. Every reply is kept for audit in the session's scratch folder.

`sentences` = sentences of 4 words or more. `cited` = with a citation that names a passage given.
`rule` = cited and `evidence.supports` holds (60% of content words in the named passages).

| Model | Sentences | Cited | Supported by the rule | Share of all |
|---|---|---|---|---|
| **qwen3.5-2b** (incumbent) | 80 | 62 | 34 | **43%** |
| qwenpaw-flash-2b | 81 | 20 | 13 | 16% |
| lfm2-1.2b-rag | 88 | 26 | 13 | 15% |
| gemma-3-1b | 99 | 20 | 5 | 5% |
| deepseek-r1-qwen-1.5b | 158 | 16 | 7 | 4% |
| granite-4.0-1b | 93 | 4 | 3 | 3% |

Lfm2.5 abstained on 13 and Pleias (own citation format; 2.4 GB at Q8 did not fit the card, Q4 did)
wrote nothing the judge could read; OLMo .25 on an earlier run. **The zeros of the first run were
mostly missing citations, not the judge**: Granite left 95 of 99 sentences without one.

**Result, plainly: citation fidelity from a model of at most 2B fails the plan's target by a wide
margin.** The incumbent stays (no candidate beats it). P5 uses the plan's extractive fallback: the
passages are shown word for word, always; a model sentence is shown only when it passes the check;
when too little passes, the passages alone are the answer.

## S5. Is an NLI model a useful second judge? (2026-11-09)

`cross-encoder/nli-MiniLM2-L6-H768`, int8 ONNX, CPU. Against a whole passage as premise it scored a
near-verbatim sentence 0.05, so long premises do not work. With the passage split into sentences
(the maximum over them): 118 of 118 sentences matched their own passage and 0 of 118 another
passage's; the rule was also 118 and 0. Those are verbatim copies, an easy case, and say nothing of
paraphrase. On S4's replies the incumbent's 62 cited sentences: rule 34, NLI 15, either 36, both 13.
**Not adopted**: it adds 2 sentences of 80 for about 216 ms a sentence. The rule alone judges.

## P4 measure on the fresh slice (2026-11-09, once, nothing changed after reading it)

`knowledge_fresh.yaml` over the same library, hybrid search, AC, 96 answerable and 24 unanswerable
questions. Written by the session from the same books, so an upper bound and never the owner's rate.

| | Result | Target |
|---|---|---|
| recall@1 | **92.7%** | 60% |
| recall@5 | **96.9%** | 90% |
| recall@8 | 99.0% | |
| Retrieval p50 / p95 | 25 ms / 40 ms | p95 under 2.0 s |
| Answerable kept by the rule at cosine 0.74 | 84 of 96 (87.5%) | |
| Unanswerable let through | **3 of 24 (12.5%)** | **10% or fewer: missed** |
| Gate ECE | not applicable | 0.05 or less |

The gate is a rule over the nearest passage's cosine, as `core/grounded.needed` is, because 24
negatives cannot calibrate the plan's trained head (the plan's own stated fallback). Its ECE is
not defined. The miss stands, not tuned: 0.74 was fitted on dev only.

## P5 measure on the fresh slice (2026-11-09, once, nothing changed after reading it)

The real Qwen3.5-2B on the GPU, AC, model warm after the first call, the same library and slice.

| | Result | Target |
|---|---|---|
| Answerable questions with an explanation shown | 56 of 96 | |
| Answerable, passages alone (too little held) | 28 of 96 | |
| Answerable, stopped by the gate | 12 of 96 | |
| Explanation holds every answer phrase | 49 of 96 | |
| Model sentences that passed the rule | 189 of 327 (58%) | |
| Citation precision of what is shown, by reading | **25 of 30 confirmed (83%); 90% at best** | **95%: missed** |
| Unanswerable that got an explanation | **3 of 24 (12.5%)** | **5%: missed** |
| Finding the passages, p95 | 40 ms (P4) | evidence under 2.5 s |
| Whole answer p50 / p95 | 6.0 s / 10.9 s | 15 s / 35 s |

**How precision was judged.** A kept sentence passes the rule by construction, so the rule cannot
grade itself. The session read a seeded sample of 30 kept sentences beside the passages they cite:
25 hold; 1 is wrong (minibatch stated as batch gradient descent); 2 invent a reason the passage does
not give; 2 could not be confirmed from the text read. Not independent, and a small sample.

**What this means.** The passages, shown word for word, are the dependable answer. The explanation
is a checked extra: a word-overlap rule cannot see a swapped term or an invented cause, so it can
still be wrong, and it should be read beside the passages. Several kept sentences are true and do
not answer the question.
