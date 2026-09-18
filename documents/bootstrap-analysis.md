# Bootstrap Task Analysis — Findings

**Updated 2026-09-16** with the ChatGPT export. **Command:** `vesper analyze tasks` · **Data:** claude.ai (144 conversations, Mar 2025 – Sep 2026) **and ChatGPT (430 conversations, Jan 2024 – Sep 2026)**, plus 1 live request.

This document holds **content-free numbers only**. Cluster keywords and example questions are in the private local reports under `data/reports/` (gitignored, never committed).

## Both corpora (2026-09-16) — the numbers that stand

| | Claude only (2026-09-15) | Both (2026-09-16) |
|---|---|---|
| Questions with words | 506 | **4,154** |
| Conversations | 144 | 574 |
| Span | 18 months | **32 months** |
| Clustered | 289 (57%) in 56 clusters | 2,207 (53%) in 469 clusters |
| **Recurring tasks** (≥ 3 conversations) | 14 clusters, 89 questions | **139 clusters, 780 questions** |
| **Tool-shaped share** (≥ 0.70) | 41 (8%) → 81 (16%) after the swaps | 586 (14%) → **678 (16%)** after the fourth swap; ≥ 0.75: 153 (4%) |
| Tool-shaped by family (final twelve) | — | documents 251, notes 169, **code 116**, project docs 59, **environment 43**, files 22, web 18 |
| Starter capabilities with no match at all | 3 → 1 | **none** |
| CRITICAL / HIGH | 2 / 8 of 616 | 25 / 50 of 4,368 |

**The three starter-twelve swaps are confirmed by a second, independent corpus.** `notes.compose` (173) and `code.context_bundle` (127 in the code family) are the two largest tool-shaped families in data the swaps were not chosen from, and `paper.fetch`, which had no match at all in the Claude-only run, now does.

**The fourth and last swap, `app.open` → `env.diagnose_error`, came from this corpus**: 126 questions in 42 separate conversations carry an environment-error signature, a theme no starter capability covered. The embedding count above (43) understates it, because pasted tracebacks embed poorly; deterministic triggers are that capability's primary route. Record: `documents/starter-twelve-swaps.md`.

**Tool coverage settles at 16%**, at the plan's 15% line, on 6.8× the evidence. The selection-bias caveat below is unchanged, and Phase 6 still measures the real number from live use.

CRITICAL content is 0.6% of requests. The Phase 5 gate on the local tier stays shut.

---

## The original Claude-only analysis (2026-09-15)

## Method

- Local only: HDBSCAN over bge-small-en-v1.5 embeddings, class-based TF-IDF keywords, similarity to the starter twelve's intent examples. Nothing was sent to any provider.
- `min_cluster_size=3, min_samples=2`, chosen by sweep as the setting that finds the most clusters spanning ≥ 3 separate conversations (14), with the lowest noise (43%).
- **Recurring = asked in ≥ 3 separate conversations** (the plan's "≥ 3 occurrences"). Message counts mislead: of 56 clusters only 14 recur across conversations; the rest are follow-ups inside one conversation.
- Members with cosine < 0.60 to their cluster centre are returned to noise. HDBSCAN attached unrelated points to clusters in testing, faking recurrence; on this data every real member scored ≥ 0.77, so nothing was removed.

## Results

| | |
|---|---|
| Questions with words | 506 |
| File-only uploads (not clustered) | 110 messages, 244 files |
| Grouped into clusters | 289 (57%) in 56 clusters |
| **One-off questions** | **217 (43%)** |
| **Recurring tasks** | **14 clusters, 89 questions (18%)** |
| **Tool-shaped share** (≥ 0.70 to a starter capability) | **41 (8%)**; ≥ 0.75: 8 (2%) |
| Tool-shaped by family | documents 14, project docs 14, web 6, files 5, media 2 |
| CRITICAL / HIGH requests | 2 (0.3%) / 8 (1.3%) of 616 |

Recurring clusters are dominated by **Python attachments** and answers that needed **`artifacts`, `create_file`, `bash_tool`, `view`** — i.e. code-centred work. 11 of the 14 recurring clusters match **no** starter capability.

## What the catalogue measurement showed (matters for Phase 1)

| Measure (bge-small, starter-twelve examples) | Result |
|---|---|
| Held-out example → its own capability, top-1 | **54%** |
| Held-out example → its own family, top-1 | 71% |
| Held-out example, similarity to own vs closest other capability | 0.748 vs 0.755 (median) |
| Generic questions above 0.70 | 0 of 8 (max 0.632) |

**A bi-encoder alone cannot pick the right starter capability.** The plan's `anti_examples` and cross-encoder rerank of close seconds are required, not optional — otherwise roughly half of dispatches would go to the wrong capability. It *can* tell tool-shaped requests from generic ones.

## Decisions this informs

### 1. Tool coverage outlook — early signal, not the Phase 6 measurement

8% tool-shaped is **below the plan's 15% line**, which points toward "the model tier stays central; Flywheel B matters more than A".

**Strong caveat — selection bias:** this is what you asked a *chat assistant*. File conversions, renames and spreadsheet edits you do directly in apps never appear in a chat export. The real number is measured on vesper usage in Phase 6. Do not re-plan on this estimate alone.

### 2. Starter-twelve swaps (≤ 4, each backed by a named cluster)

**Decided 2026-09-16 — see `documents/starter-twelve-swaps.md` for the record and the re-measurement.** Three of the four allowed swaps were taken: `pdf.merge_split_rotate` → `code.context_bundle`, `xlsx.read_write_formula` → `notes.compose`, `media.convert` → `paper.fetch`. `pdf.extract_text` was kept despite scoring zero, as a component of `paper.fetch`. Tool-shaped share rose from 8% to 16% on the same data.

### 3. Local model tier (Phase 5 gate)

CRITICAL content is 2 of 616 requests (0.3%). **Evidence does not justify building the local tier.** Re-check after Phase 5 with live traces.

## Limits

- English-only embeddings: non-English questions cluster poorly.
- Similarity thresholds are uncalibrated estimates until the Phase 1 resolver is measured on a golden set.
- The ChatGPT export is not included yet; re-run after importing it.
