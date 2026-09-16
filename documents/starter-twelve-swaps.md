# Starter-Twelve Swaps — Decision Record

**Date:** 2026-09-16 · **Authority:** plan Revision 2 — the Phase 0 bootstrap analysis may replace **up to four** of the plan's twelve starter capabilities, each swap naming its cluster. **Swaps change which twelve, never how many.**

**Evidence:** `vesper analyze tasks` over the imported history (`documents/bootstrap-analysis.md`) plus full reads of the private reports `data/reports/task-analysis-2026-09-15.md` (Claude, 615 questions) and `task-analysis-2026-09-16.md` (Claude and ChatGPT, 4,154 questions). This file holds the decisions and content-free evidence only; cluster keywords and example questions stay in the private reports.

**All four allowed swaps are spent.** Three were taken from the Claude corpus; the fourth was held back until the ChatGPT export arrived and a candidate cleared the bar by a wide margin. From here, a new capability needs gap-detector evidence (Phase 7).

---

## The swaps

| Out | Evidence against | In | Class | Evidence for |
|---|---|---|---|---|
| `pdf.merge_split_rotate` | **Zero** matching questions in 615; no cluster, in any family | **`code.context_bundle`** | TOOL | 7 recurring clusters (C11, C37, C47, C49, C52, C53, C55) whose messages carry Python source in 50–100% of turns, repeatedly re-pasting whole files |
| `xlsx.read_write_formula` | **Zero** matching questions. Spreadsheets appear only inside a *learning* cluster (C28) — being taught the tool, never asked to operate on a file | **`notes.compose`** | COMPOSITE | 6 clusters (C27, C28, C42, C45, C48, C53) spanning 18 months, all of the form "teach me X completely / prepare notes". The single most repeated request shape in the corpus |
| `media.convert` | One conversation in 18 months (C4). Image uploads are numerous but are screenshots pasted for diagnosis, not conversion requests | **`paper.fetch`** | TOOL | C44 (15 questions, 4 conversations) plus C8 and C45: fetching papers, deciding which sections to read, writing from them |
| `app.open` | **Zero genuine matches in 4,154 questions.** Its nearest-match clusters in the combined run are "how do I download this" and "how do I run this in VS Code" questions, not requests to open anything | **`env.diagnose_error`** | TOOL | **126 questions across 42 separate conversations** carry an environment-error signature, over 32 months and every project. The strongest evidence behind any swap — see *The fourth swap* below |

### Kept despite a weak score

- **`pdf.extract_text`** — zero direct matches, but it is a *component* of `paper.fetch` and of the recurring document field-extraction clusters (C19, C23, C29, C33, C34). Dropping it would leave `paper.fetch` with nothing to extract with.
- **`fs.organise`** — no chat evidence, and none is expected: file chores are done in Explorer, never typed into a chat. It is also the Phase 2 exit criterion.
- **`text.diff_and_merge`** — nearest match for C47 at 75% tool-shaped; the "here is the corrected file, what changed" pattern is real.

### Why `paper.fetch` is a TOOL and not a COMPOSITE

Fetching a paper, extracting its text and splitting it into titled sections is deterministic. Only "which sections should I read" needs a model, and that is a plain model answer *over* the tool's output. Invariant 3: the tool tier gets everything that can be decided without a model.

---

## The twelve, after all four swaps

| # | Capability | Class | Phase |
|---|---|---|---|
| 1 | `doc.convert` | TOOL | 1 |
| 2 | `pdf.extract_text` | TOOL | 1 |
| 3 | **`code.context_bundle`** | TOOL | 1 |
| 4 | `docx.create_from_markdown` | TOOL | 1 |
| 5 | **`env.diagnose_error`** | TOOL | 1 |
| 6 | `text.diff_and_merge` | TOOL | 1 |
| 7 | `fs.search` | TOOL | 2 |
| 8 | `web.fetch_clean` | TOOL | 2 |
| 9 | **`paper.fetch`** | TOOL | 2 |
| 10 | `fs.organise` | ACTION | 2 |
| 11 | `project.scaffold_docs` | COMPOSITE | 3 |
| 12 | **`notes.compose`** | COMPOSITE | 3 |

Six pure tools for Phase 1 are rows 1–6. **`env.diagnose_error` takes Phase 1's fifth slot and `web.fetch_clean` moves to Phase 2.** The new tool has the strongest evidence of any capability; `web.fetch_clean` is the weakest family (18 matches) and is mainly a dependency of `paper.fetch`, which is Phase 2 anyway. Build order follows evidence.

`fs.organise` is now the only ACTION in the twelve, and it is the Phase 2 exit criterion. `app.open` is not banned: the Phase 2 ACTION handler work can add it in an hour if live traces ask for it.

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

---

## The fourth swap (2026-09-16, from the combined corpus)

### `app.open` → `env.diagnose_error`

The combined corpus has a theme no starter capability covered: **pasting a terminal error about the environment, not the code.** A module "not found" although it is installed; a command "not recognized"; pip installing into a different interpreter; a port already taken; a push rejected; a Windows path breaking a string literal; Java, Hadoop and Hive setup failures. It spans 32 months and every project in the history.

| Measure | Result |
|---|---|
| Recurring clusters of this shape (≥ 3 conversations each) | 13 |
| Questions in all environment-error clusters | 207 |
| **Questions matched by deterministic error-signature triggers** | **126, across 42 separate conversations** |
| Where the trigger hits land: environment-error clusters / one-off tracebacks / code-logic clusters | 71 / 37 / **1** |
| Matched by the bi-encoder at ≥ 0.70 | 43 |
| Closest generic control question ("debug this segmentation fault…") | 0.588, under the 0.70 floor |

Why this, and why a TOOL:

- **It is the thing a chat API structurally cannot do.** A hosted model cannot see which Python is active, whether a package is installed *in that interpreter*, what `PATH` resolves a command to, which process holds a port, or whether the local branch is behind. vesper runs Windows-native on the machine where the error happened — the plan's own thesis.
- **The core is deterministic.** Classify the error signature by rule, collect local facts read-only, return a structured diagnosis and the exact fix commands. A model is needed only for a signature no rule recognises, and even then it works from the collected facts.
- **It is verifiable.** Every claim in a diagnosis ("pandas is not installed in `.venv\Scripts\python.exe`") is a fact the verifier can re-check.
- It targets the loop behind several of the corpus's frustration clusters: the same error pasted again and again.

### Spec rules for `env.diagnose_error` (binding when the spec is written)

- **Triggers first.** Pasted tracebacks embed far from short phrasings — 43 embedding matches against 126 trigger matches — so stage-1 error-signature regexes are the primary route. Each must pass `conflicting_triggers` against every other capability's examples.
- **Diagnose, never fix.** Read-only facts only: interpreter, venv, `pip show`, `where`, `PATH`, port owner, `git status -sb`. It *returns* fix commands; it never runs `pip install`, never edits `PATH`, never runs `git fetch`. Running a fix is ACTION work behind a confirmation gate.
- `side_effects: FILESYSTEM_READ`, `requires_network: false`, `max_sensitivity: CRITICAL` — tracebacks carry usernames and paths, so this stays local.
- `handler.sandbox: false`, with the reason written in the spec: the pass-through sandbox strips the environment, and the environment is the thing being diagnosed. External programs are resolved to absolute paths, never run by bare name (ruff S607).

### Example refinements to existing capabilities (not swaps)

Reading the combined report showed three capabilities whose examples did not describe how they are actually asked for:

| Capability | Added examples reflect | Evidence |
|---|---|---|
| `text.diff_and_merge` | Comparing an old and new version of a script; merging a corrected file back | Two recurring "compare these two versions" clusters (6 and 8 conversations) and two "give the complete corrected file" clusters (3 each) |
| `pdf.extract_text` | Form fields and their values, and which pages hold them | A current, concentrated run of certificate and form PDFs: 5 recurring clusters since August 2026 |
| `code.context_bundle` | Loading every file of a project before the task is given | "Go through this code until I give the task" and multi-file objective checks (3–5 conversations each) |

`notes.compose` was deliberately **not** given more examples. It is already the matching magnet, and more positive examples would widen its pull; it gets `anti_examples` in its spec instead.

### Re-measurement with the final twelve

| Measure | Before the fourth swap | After |
|---|---|---|
| Held-out example → own capability, top-1 | 52% | **61%** |
| Held-out example → own family, top-1 | 66% | 70% |
| Held-out recall at 0.70 | 84% | 82% |
| Generic control questions above 0.70 | 0 of 8 (max 0.676) | 0 of 8 (max 0.676) |
| Tool-shaped share, 4,154 questions | 586 (14%) | **678 (16%)** |
| Tool-shaped at ≥ 0.75 | 118 (3%) | 153 (4%) |
| `files` family | 46 | 22 — `app.open`'s matches were spurious |
| Starter capabilities matching nothing | none | none |

Selection accuracy rose nine points without touching the resolver: `app.open` was a vague neighbour to several capabilities, and sharper examples separate better.

---

## What the combined corpus says that is *not* a capability

Recorded so nobody builds a capability for it:

1. **Conversation control is still the largest recurring behaviour** — "do it", "continue from where you stopped", "next step", "yes", "generate all", "which phase are we in": roughly eleven recurring clusters and sixty conversations. That is session and project state (Phase 4), not a tool.
2. **Exam and interview preparation from your own PDFs** — "answer these from the lecture PDFs I gave you", "guess the probable questions". That is grounded retrieval over a personal corpus (Phase 5), and strong evidence for building it.
3. **Image generation** — several clusters. vesper has no image-generation tier and the plan does not add one; these requests stay with a hosted product.

## Watch list for the gap detector (no swaps remain)

Ranked by evidence. None is built now; each is the first thing Phase 7 should check live traces against.

| Candidate | Class | Evidence | Why it is tool-shaped |
|---|---|---|---|
| `web.check_links` | TOOL | "The link is not working" is a recurring cluster in 6 separate conversations, plus 3 or more clusters asking for direct or official links | Whether a URL resolves is deterministic; handing over unchecked links is what produced the cluster |
| `sql.run_scratch` | COMPOSITE | About 9 SQL-practice clusters, ~22 conversations: "create the tables and sample rows for this query", "explain what this query returns" | Running the query against generated sample data in DuckDB shows the real result instead of a described one |
| `math.compute` | COMPOSITE | About 6 clusters, ~15 conversations of interest, profit-and-loss, modular arithmetic and colour-conversion problems | A model translates the word problem; the arithmetic is computed exactly, which is precisely where language models slip |
