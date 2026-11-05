# Research brief: speculative decoding
## Answer
Speculative decoding with a draft model reduces median latency by 2.1x with identical outputs [3]. On 2 GB GPUs the draft model does not fit and speculative decoding increases latency by 12% [1].
## Findings
- Speculative decoding reduces median latency by 2.1x with identical outputs on a 7B target model [3]
- The speedup of speculative decoding falls to 1.2x when the batch size exceeds 16 [3]
- Self-speculative decoding speeds up generation by 1.8x and adds no extra GPU memory [2]
## Disagreements
- Speculative decoding reduces latency by 2.1x with a draft model [3], but on 2 GB GPUs speculative decoding increases latency by 12% because the draft model does not fit [1]
## Uncertainty and limits
- Only abstracts were read; batch sizes and hardware differ between papers.
## Compared with your project
- {comparison}
## Vesper's inference
- A draft-free method may suit a small GPU better than a separate draft model.
## Next experiment
- Hypothesis: self-speculative decoding lowers latency without extra GPU memory [2]
- Change: enable early-exit drafting on the serving path
- Measure: p95 latency and peak GPU memory on the replay set
- Acceptance criteria: p95 latency at least 20% lower with peak memory within 50 MB
- Assumptions: the target model has usable early-exit layers
