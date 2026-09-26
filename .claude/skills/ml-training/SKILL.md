---
name: ml-training
description: Training any learned component in vesper — the frozen-embedding-plus-linear-head default, mandatory probability calibration, epsilon-greedy exploration and IPS weighting for anything trained on its own execution outcomes, LoRA fine-tuning on free Kaggle/Colab T4s with their specific failure modes, the checkpoint-and-resume job harness, and the merge-to-GGUF export pipeline with its mandatory parity check. Load before training, retraining or fine-tuning any model, writing anything under training/, choosing an architecture for a classifier or scorer, or deploying a quantized model.
---

# Training and model work

Every model in the catalogue runs on **CPU at inference** and trains within **free-tier limits**. That constraint is a feature: it forces the right architecture choices.

---

## 1. Default architecture: frozen embeddings + a linear or GBT head

Before proposing a fine-tune, justify why this is not enough:

**bge-small (frozen) -> calibrated LR or GBT head, one per task.**

Why frozen embeddings over a fine-tuned DeBERTa for the triage bundle:

- 5x cheaper training
- 5x cheaper inference
- Instant retraining (seconds on CPU)
- Interpretable coefficients
- **Only 2-4% accuracy behind**

**Fine-tune a head only when it demonstrably plateaus** — with the ablation number in hand, not in anticipation.

The triage bundle is **one embedding pass, seven heads**: task_type, domain, complexity, sensitivity, needs_capability, needs_retrieval, expected_format. One 15ms embedding, seven sub-millisecond heads, 20ms total budget.

| Regime | Right model |
|---|---|
| Classify / score / rank / match | Small model on frozen features |
| Tabular, mixed features, thousands of rows | **GBT (LightGBM) + isotonic calibration** |
| Needs joint attention over a pair | Cross-encoder, 22-100M |
| Entailment | Fine-tuned NLI from an MNLI checkpoint |
| Narrow, short generation | LoRA 1.5B + grammar constraints |
| Open-ended generation | Hosted / frontier |

---

## 2. Calibration is mandatory

**Raw model scores are not probabilities. Thresholding an uncalibrated score is meaningless.**

Every probabilistic output in vesper feeds a threshold — escalate or not, confirm or not, cache hit or not, retrieve or not. All of them need:

- Isotonic regression or Platt scaling on a held-out split
- **Expected Calibration Error (ECE) reported** alongside accuracy, every time
- Recalibration whenever the head is retrained; a recalibrated model with the old threshold is a silent behaviour change

Asymmetric-loss cases get asymmetric thresholds, deliberately chosen:

| Head | Bias toward |
|---|---|
| Sensitivity / PII | **Recall on CRITICAL ~= 1.0**, precision secondary |
| Side-effect / risk | **Recall on IRREVERSIBLE ~= 1.0** |
| Capability matcher | Minimise **false-dispatch rate** — wrong execution is worse than no match |
| Cache staleness | Minimise **false hits** — a stale answer is much worse than a miss |
| Ambiguity detector | **Precision over recall** — asking unnecessarily is expensive |

---

## 3. Anything trained on its own outcomes needs exploration and IPS

This is **the most commonly botched part of self-improving routers**, and it fails silently.

You only observe outcomes for capabilities you actually chose. Train naively on that and the model reinforces its existing blind spots, invisibly, while every offline metric improves.

Required for the per-capability success predictor, the router, and anything else learning from logged decisions:

- **Epsilon-greedy exploration.** Deliberately route a small fraction off-policy and log it. Without exploration data you have no counterfactual for the arms you stopped pulling.
- **IPS (inverse propensity scoring) weighting.** Log the propensity — the probability the policy assigned to the action it took — at decision time. **You cannot reconstruct propensity afterwards.** If it is not logged, the data is not usable for unbiased evaluation.
- **Shadow execution** on a sampled 5% gives honest paired counterfactuals (see `trace-instrumentation`).
- Off-policy evaluation (IPS / doubly-robust) over logged traces before any policy ships.

Log the propensity from day one of any stochastic routing — the `propensity` column in traces, written from Phase 3 when the cascade ships. It is one float and it is irreplaceable.

---

## 4. Where things run

| Job | Platform | Time |
|---|---|---|
| Linear / GBT heads | Laptop CPU | seconds |
| Cross-encoder (22-100M) | Kaggle T4 | 20-40 min |
| NLI fine-tune | Kaggle T4 | 30-60 min |
| LoRA 1.5B | Kaggle T4 | 30-60 min per 1-2K examples |
| QLoRA 3B, 1024 ctx | Kaggle T4 | 1-2 hr per 1K examples |
| Anything larger | Rented GPU | $0.30-0.80/hr |

**Use Kaggle for batch training, not free Colab:** 30 GPU-hours/week, 9-hour sessions, and background execution that survives closing the tab. Free Colab caps around 4 hours with idle disconnects. Use Colab for interactive exploration only.

### T4 gotchas that will break the first run

| Issue | Fix |
|---|---|
| Turing has **no bf16**; Qwen2.5 / Llama-3 are bf16-trained -> **NaN loss in fp16** | NF4 4-bit base weights, **LoRA params in fp32** |
| **No FlashAttention-2** (needs sm_80+) | `attn_implementation="sdpa"` or xformers; cap seq len at 1024 |
| Drive mount I/O is slow | Copy datasets to local Colab/Kaggle disk at job start |
| Session preemption | Checkpoint every N steps to Drive; resume on restart |

The NaN-loss one costs people a full day. Set it correctly the first time.

---

## 5. Job harness — mandatory, not optional

**Preemption is the normal case on free tiers, not an edge case.**

Every training job has:

- Deterministic seeds
- Checkpoint to Drive every N steps
- Resume from checkpoint
- A **run manifest**: dataset version, hyperparameters, git SHA, resulting metrics

A run you cannot reproduce or resume is a run you will do again.

---

## 6. Export pipeline

```
LoRA adapter (Kaggle)
    -> merge into base
    -> convert to GGUF (llama.cpp convert script)
    -> quantize Q4_K_M
    -> PARITY CHECK against fp16 on a held-out set
    -> version + manifest + push to Drive
    -> register in model registry
```

> **The parity check is not optional.** Without it you will ship a quantization that silently degraded output quality and spend a week blaming the router.

Parity check = run the held-out set through fp16 and through Q4_K_M, compare on the task metric. Define an acceptable delta **before** you look at the number. If it fails, try Q5_K_M or keep the model hosted.

---

## 7. Distillation (Flywheel B)

```
escalation to frontier -> output passes verification -> added to the
distillation set for that task cluster -> cluster reaches ~500 verified
examples -> LoRA fine-tune on Kaggle (1.5-3B) -> deployed as a hosted
adapter -> escalation rate on that cluster drops
```

- **Only verifier-passing outputs enter the set.** The verifier is the filter; a weak verifier produces a poisoned dataset. This is another reason invariant 2 comes first.
- Deduplicate before training. Recurring near-identical requests will dominate the set otherwise.
- 500 verified examples in **one cluster** is the threshold. Below that, stay on the hosted tier.
- Success is measured as **escalation rate declining on that cluster**, not as training loss.

---

## 8. Per-model evaluation requirements

Each model in the catalogue has a named metric. Train nothing without knowing which one applies:

| Model | Metric |
|---|---|
| Capability matcher | recall@1, recall@3, **false-dispatch rate** (weight heavily) |
| Parameter extractor | schema validity rate, slot F1, end-to-end execution success |
| Side-effect classifier | **recall on IRREVERSIBLE ~= 1.0** |
| Triage bundle | per-head macro-F1, ECE, end-to-end ablation |
| Success predictor | AUC, ECE, Brier; ultimately cost saved at fixed quality vs always-frontier |
| Gap detector | qualitative — do the clusters name tasks you would actually automate? |
| Quality / reward model | pairwise accuracy; `would_escalation_help` head measured separately |
| Groundedness | per-class F1 |
| Staleness | asymmetric loss, false-hit rate |
| Test generator | mutation score |

The triage bundle's labels come from **1000 frontier-labelled traces, hand-corrected — about four hours of work, and the highest-leverage manual labour in the project.** Do not skip the hand-correction step; frontier labels alone carry systematic errors that the heads will learn faithfully.

---

## 8a. As built: the triage heads (Phase 3)

`triage/heads.py`: multinomial logistic regression per head on the frozen bge-small vectors already in the trace store; **temperature scaling** on a separate calibration split (a single scalar per head, fitted by NLL); dev-split accuracy, macro-F1, ECE before and after calibration, and the rarest class against a minimum of 50; a learning curve by batches of 200 decides when to stop labelling. Saved as **JSON weights, never a pickle**, with schema, labels hash and commit. The split (`triage/pool.py`) is fixed by the text hash and a frozen salt before any text is read; the held-out split is refused by `train`. Pool members are NORMAL only.

## 9. Guardrails

- Frozen embeddings + linear/GBT head is the default; justify anything heavier with an ablation
- Calibrate every probabilistic output; report ECE; recalibrate on every retrain
- Log propensity at decision time for anything stochastic — it cannot be reconstructed
- Epsilon-greedy + IPS for anything trained on its own outcomes
- NF4 base + fp32 LoRA params on T4; sdpa attention; seq len <= 1024
- Checkpoint to Drive and support resume, from the first run
- Run manifest with dataset version, hyperparameters, git SHA, metrics
- **Parity check before any quantized model ships**
- Only verifier-passing outputs enter a distillation set
- No custom embedding model, tokenizer or reranker (banned)
- No continual or online weight learning (banned)
- No model ships without its golden-set number — see `evaluation`
