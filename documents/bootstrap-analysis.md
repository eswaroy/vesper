# Bootstrap Task Analysis — Findings

**Date:** 2026-09-15 · **Command:** `vesper analyze tasks` · **Data:** claude.ai export (144 conversations, March 2025 – September 2026) plus 1 live request

This document holds **content-free numbers only**. Cluster keywords and example questions are in the private local report `data/reports/task-analysis-2026-09-15.md` (gitignored, never committed).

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
