# Starter-Twelve Swaps — Decision Record

**Date:** 2026-09-16 · **Authority:** plan Revision 2 — the Phase 0 bootstrap analysis may replace **up to four** of the plan's twelve starter capabilities, each swap naming its cluster. **Swaps change which twelve, never how many.**

**Evidence:** `vesper analyze tasks` over 615 imported questions (`documents/bootstrap-analysis.md`) plus a full read of the private report `data/reports/task-analysis-2026-09-15.md`. This file holds the decision and content-free evidence only; cluster keywords and example questions stay in the private report.

**Three swaps taken, one slot left unused.** A fourth swap was available and deliberately not spent: no remaining candidate met the bar of ≥ 3 separate conversations.

---

## The swaps

| Out | Evidence against | In | Class | Evidence for |
|---|---|---|---|---|
| `pdf.merge_split_rotate` | **Zero** matching questions in 615; no cluster, in any family | **`code.context_bundle`** | TOOL | 7 recurring clusters (C11, C37, C47, C49, C52, C53, C55) whose messages carry Python source in 50–100% of turns, repeatedly re-pasting whole files |
| `xlsx.read_write_formula` | **Zero** matching questions. Spreadsheets appear only inside a *learning* cluster (C28) — being taught the tool, never asked to operate on a file | **`notes.compose`** | COMPOSITE | 6 clusters (C27, C28, C42, C45, C48, C53) spanning 18 months, all of the form "teach me X completely / prepare notes". The single most repeated request shape in the corpus |
| `media.convert` | One conversation in 18 months (C4). Image uploads are numerous but are screenshots pasted for diagnosis, not conversion requests | **`paper.fetch`** | TOOL | C44 (15 questions, 4 conversations) plus C8 and C45: fetching papers, deciding which sections to read, writing from them |

### Kept despite a weak score

- **`pdf.extract_text`** — zero direct matches, but it is a *component* of `paper.fetch` and of the recurring document field-extraction clusters (C19, C23, C29, C33, C34). Dropping it would leave `paper.fetch` with nothing to extract with.
- **`fs.organise`** — no chat evidence, and none is expected: file chores are done in Explorer, never typed into a chat. It is also the Phase 2 exit criterion.
- **`text.diff_and_merge`** — nearest match for C47 at 75% tool-shaped; the "here is the corrected file, what changed" pattern is real.

### Why `paper.fetch` is a TOOL and not a COMPOSITE

Fetching a paper, extracting its text and splitting it into titled sections is deterministic. Only "which sections should I read" needs a model, and that is a plain model answer *over* the tool's output. Invariant 3: the tool tier gets everything that can be decided without a model.

---

## The twelve, after swaps

| # | Capability | Class | Phase |
|---|---|---|---|
| 1 | `doc.convert` | TOOL | 1 |
| 2 | `pdf.extract_text` | TOOL | 1 |
| 3 | **`code.context_bundle`** | TOOL | 1 |
| 4 | `docx.create_from_markdown` | TOOL | 1 |
| 5 | `web.fetch_clean` | TOOL | 1 |
| 6 | `text.diff_and_merge` | TOOL | 1 |
| 7 | `fs.search` | TOOL | 2 |
| 8 | **`paper.fetch`** | TOOL | 2 |
| 9 | `fs.organise` | ACTION | 2 |
| 10 | `app.open` | ACTION | 2 |
| 11 | `project.scaffold_docs` | COMPOSITE | 3 |
| 12 | **`notes.compose`** | COMPOSITE | 3 |

Six pure tools for Phase 1 are rows 1–6.

---

## Re-measurement after the swap (2026-09-16)

`vesper analyze tasks`, same data, same parameters:

| Measure | Before | After |
|---|---|---|
| Tool-shaped share (≥ 0.70 to a starter capability) | 41 (8%) | **81 (16%)** |
| Starter capabilities with zero matches | 3 | **1** (`pdf.extract_text`) |
| Recurring clusters matching no starter capability | 11 of 14 | 6 of 14 |
| Held-out example → own capability, top-1 | 54% | 52% |
| Held-out example → own family, top-1 | 71% | 66% |
| Generic control questions above 0.70 | 0 of 8 (max 0.632) | 0 of 8 (**max 0.676**) |

The coverage estimate doubled, and it is still an estimate — the honest number comes from live usage in Phase 6.

### Two warnings the re-measurement produced

1. **`notes.compose` is a magnet.** It is the nearest starter capability for 9 of the top 14 clusters, including clusters that are plainly code work. Some of that is genuine dominance; much of it is a generic "write about X" intent vector attracting everything. It ships with **mandatory `anti_examples`** and a trigger that requires an artifact word ("notes", "guide", "write it up"), or it will steal dispatches from every other capability.
2. **The generic-question margin shrank from 0.632 to 0.676**, against a 0.70 floor — and the offender is `notes.compose` matching a generic study-planning question. Re-measure this margin whenever its examples change; if it crosses 0.70, the capability, not the threshold, must move.

### Confirmed against the ChatGPT export (2026-09-16)

The swaps were chosen from the Claude corpus alone. Re-running the analysis after importing 3,752 ChatGPT questions — an independent corpus spanning Jan 2024 to Sep 2026 — gives, across 4,154 questions and 139 recurring clusters:

| Family | Tool-shaped questions |
|---|---|
| `notes.compose` | **173** |
| documents | 164 |
| **code** (`code.context_bundle`) | **127** |
| project docs | 58 |
| files | 46 |
| web | 18 |

The two swap-ins are the largest and third-largest tool-shaped families in data they were not chosen from, and **no starter capability now matches nothing** — including `paper.fetch`, which had no match in the Claude-only run. Tool coverage settles at 14% on 6.8× the evidence, consistent with the 16% measured on Claude alone.

Selection accuracy did not improve (52% top-1): three more capabilities in an already crowded space. This changes nothing about the Phase 1 plan — `anti_examples` plus cross-encoder rerank were already mandatory.
