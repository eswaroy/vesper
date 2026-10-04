# vesper — state of the build during Phase 5

*Started 2026-10-03. Written incrementally, one section per deliverable as it lands, so that a
new session can resume from this file alone. Read it with `CLAUDE.md` (the standing rules,
which win wherever the two differ), `.claude/skills/vesper-guardrails/SKILL.md`,
`.claude/skills/retrieval-corpus/SKILL.md` and `documents/phase-4-state-of-the-build.md`
(everything before Phase 5). Section 9 is a prompt that starts a new session from this file.*

---

## 1. Where Phase 5 stands

**Branch `phase-5`**, created from the **local** `phase-4` at `88f8801`, **not from `main`**.
What was found on 2026-10-03:

- `origin/main` already holds Phase 4: PR #25 was **merged** at `fe0578f` ("Phase 4 exit met").
- Three later commits on `phase-4` were **never pushed** and are in no pull request: `1b67fa1`
  (a schemeless GitHub address; "what can you do" answered by a rule), `bfa8bc7` (every
  installed application openable; `app.forget`/`app.allow`) and `88f8801` (a date correction).
  The Phase 4 handover's assumption that "the PR tracks the branch, so it already carries them"
  did not hold: the PR was merged before they were made.
- So the most advanced commit holding all of Phase 4 is local `88f8801`; `phase-5` starts there
  and its push carries those three commits to `origin` as ancestors. Merging `phase-5` into
  `main` brings them too; **they have not been reviewed in a pull request** (section 9a).

**Goal** (plan section 36): it answers from the owner's own files, the thing no API can do.
**Exit:** "what did I decide about X in that project" returns the right answer from the owner's
own files. **Met (section 4b)**: live on the owner's real index, and measured on the pinned slice: 22 of
31 questions answered from the files with verified citations, 18 citing an excerpt that answers.

| # | Deliverable (plan section 36, Phase 5, with Revision 5) | Status |
|---|---|---|
| 1 | Personal corpus indexer: sources, structure-aware chunking, incremental (mtime + hash), the watcher | **done** (section 4.1) |
| 2 | Cold index run, measured | **done** (section 4.2): the owner's approved folders, 4,174 chunks |
| 3 | Local embeddings for the corpus (EmbeddingGemma-300M, Qwen3-Embedding-0.6B vs bge-small) | **measured, not admitted** (section 4.3): Qwen3-Embedding hybrid recall@1 64.5% (bge-small 48.4%) but 349 ms a question on this CPU and 56-59 ms on the GPU, which cannot also hold the local model; bge-small stays (decided 2026-10-04) |
| 4 | Hybrid retrieval: FTS5 BM25 + sqlite-vec dense, RRF | **done** (section 4.4): recall@5 90.3% on the corpus slice |
| 5 | Reranking (Qwen3-Reranker-0.6B; latency first) | **measured, not admitted** (section 4.5): +12.9 points recall@1, but a median 186 s per question on this CPU |
| 6 | Context assembly: additive only, `local_only` by column read | **done** (section 4.6) |
| 7 | Retrieval-necessity classifier (ablation) | **done as a measured rule** (section 4.7): 23/31 file questions through, 3/51 general ones |
| 8 | Offline mode | **done** (section 4.8) |
| 9 | Taught papers and the owner's own writing in the corpus | **done** (section 4.9); not switched on for the owner's index (section 9a) |
| 10 | Calendar, read-only *(rev 5)* | **done** (section 4.11): `calendar.agenda`; no calendar of the owner's registered yet |
| 11 | A small facts-and-preferences memory *(rev 5)* | **done** (section 4.12): `memory.remember`, `vesper memory` |
| 12 | Passive image Q&A *(rev 5)* | **done** (section 4.13): `image.ask`, Gemini only, asked every time |
| 13 | OCR as a screen-reading fallback *(rev 5)* | **done, off until the owner enables it** (section 4.14): Windows' own OCR, reply-only |
| - | (built early in Phase 4) The local model rung | done, `core/local_llm.py` (Phase 4 handover 4.15) |

## 2. Baseline before any Phase 5 change (2026-10-03, `88f8801`, AC power)

| Check | Result |
|---|---|
| `pytest` | **2,707 passed, 4 skipped** (opt-in), **0 failed** (the stage-4 timing test passed: AC power) |
| `ruff check .`, `ruff format --check .` | clean (303 files) |
| `vesper capabilities check` | 44 specs valid |
| `vesper triggers check` | 7 specs: 5 active, 2 planned; valid |
| `vesper eval` (golden set **v20**) | 186 entries; routing 86.6%, recall@1 89.3%, **false dispatch 0.0%**, refusal 81.5%, route accuracy 83.9%, **0 wrong decisions**, model answered wrongly 2 (the known misses), resolve p50 3.54 / p95 6.36 ms, 15/15 executed and verified, 0 model calls. Matches the Phase 4 handover |
| `vesper secrets list` | `gemini_api_key`, `groq_api_key`, `trace_store_key` (names only) |
| `vesper cost` | $0.00 of $20.00 this month; 137 calls (133 Gemini, 4 local, 2 Groq) |

**Daily use** (`vesper usage --since 2026-09-28 --by-capability`, counts only): the Phase 2
window's first week (2026-09-28 to 2026-10-04) has uses on **one day** (2026-10-03, 167 uses,
1% failed), so its condition 1 (used on 5 of 7 days) can no longer be met for that week. Judged
2026-10-12 as decided; this is recorded, not acted on.

**The Phase 3 triage labelling session** is still the owner's (Phase 3 handover 9a item 4).

**A date fix first** (`a5f38a1`): the Phase 4 "Jarvis" work and Revision 5 were labelled
2026-10-04, a day after git's own timestamps for them; corrected in 25 places (section 5).

## 3. The owner's decisions for Phase 5

| Asked (2026-10-03) | Decision | What it means |
|---|---|---|
| Which folders to index first (previews were counts only, nothing opened) | **Documents + the vesper repository** | The Windows Documents folder and the repository's `documents/` and `src/` (added as two sources, so the owner's four scratch files at the repository's root are never read) |
| Anything local-only? | **Documents local-only** | Its 11 PDFs are the likeliest to be personal; the repository is already public on GitHub |

Still the owner's: admitting any local model (the gate only recommends), and anything near the
three requests Phase 4 handover 4.17 declined or deferred.

## 4. What each deliverable built, and its numbers

### 4.1 The personal corpus indexer (deliverable 1)

*Code: `memory/corpus/store.py` (`CorpusStore`, `store_key`), `memory/corpus/sources.py`
(`check_source`, `walk`), `memory/corpus/chunkers.py` (`chunk_file`, `pack`),
`memory/corpus/indexer.py` (`Indexer`, `IndexReport`, `trace_record`), `cli/corpus.py`
(`vesper corpus`), `capabilities/tools/corpus.py` and `specs/tools/corpus_reindex.yaml`
(`corpus.reindex`), `verify/checks/corpus.py` (`corpus_index_consistent`),
`triggers/specs/corpus_nightly_reindex.yaml` (now active, still disabled), golden set v21.
Tests: `test_corpus_index.py` (36).*

**Decisions (owner's delegation):**

- **Its own store, encrypted like the trace store.** `data/corpus/corpus.sqlite`, opened with
  the trace store's key whenever the trace store is encrypted (the real one is), so the owner's
  file contents are never less protected than their history, and there is no second key to
  lose. A plaintext corpus beside an encrypted trace store is refused (reset and index again).
  A separate file because it is derived data: removing a source or resetting is a deletion
  here only, and the trace store's append-only rules never bend for it.
- **Three tables, one row id, one deletion.** `corpus_chunks` (text, title, locator,
  sensitivity, `local_only`), `corpus_fts` (FTS5 with external content: the text is stored
  once; porter stemming) and `corpus_vec` (sqlite-vec, cosine) share an explicit
  `chunk_no INTEGER PRIMARY KEY` (an implicit rowid may be renumbered by VACUUM). One trigger
  deletes a chunk from all three; another refuses editing a chunk's text in place (the FTS
  index would silently disagree). `CorpusStore.integrity()` counts rows one table has and
  another lacks; the verifier re-reads it after every run.
- **Nothing is indexed that the owner did not add.** Sources are explicit (`vesper corpus
  add`); `never_index` and `local_only` entries apply to folders or files inside a source, and
  update already-stored chunks at once (the flag is a column, read at assembly, never a path
  test at that point). A nested source is walked on its own, so a file belongs to one source.
- **Never read, whatever is added**: vesper's own private folders by absolute path (`data`,
  `exported_data` (the chat exports, never read into a prompt), `tools`, `models`, `.venv`,
  `wakeupword`); hidden folders and build, cache and environment folders; anything a
  `.gitignore` ignores (git's semantics, nested files relative to their folder); files named
  like credentials (`code.context_bundle`'s rules); Office lock and temporary files; cloud
  placeholders (Windows file attributes OFFLINE / RECALL_ON_OPEN / RECALL_ON_DATA_ACCESS:
  opening one downloads it); empty files; size caps (PDF and decks 50 MB, Word 20 MB, Excel and
  notebooks 10 MB, text and code 2 MB). Refused as a source: a drive root, a system folder, the
  home folder itself and AppData. Unsupported types (photos, archives, installers) are passed
  over without a word; supported ones not read are counted with the reason.
- **Chunked by structure, never by window** (`chunkers.py`): Markdown and Word by heading
  path; Python by top-level symbol through `ast` (a class longer than one chunk by method; the
  module's docstring, imports and constants as one more; a syntax error falls back to blocks);
  other code and config by blank-line blocks; PDF by page, then the page's own text blocks; Excel
  by sheet with the header row repeated in every chunk and named ranges listed; PowerPoint by
  slide; notebooks by cell, outputs never indexed. A section over 1,500 characters (about 375
  tokens: inside bge-small's 512 with the title) splits at paragraphs, then sentences, then
  words, never inside a word. Every chunk has a title (`file > heading > ...`, indexed for BM25
  and prepended for the embedding) and a locator (page, heading, symbol and line, sheet and
  rows, slide, cell) so a citation can resolve to a real span.
- **Classified, masked and redacted before storing.** Each chunk goes through the egress
  gate's rules: its level is a column; CRITICAL values are masked (`[PII:...]`) and secrets
  redacted (the vault's values too, when the vault is open) before the text is written, the
  trace store's own rule. A card number in a note is therefore not searchable either. Names
  of people are not detected (the gate has no NER), the same honest limit as everywhere else.
- **Incremental: mtime and size, then the hash.** Unchanged files are not opened; a file whose
  time moved but content did not is "touched" (time updated, nothing read); a changed file's
  chunks are replaced in one transaction; a vanished or newly ignored file loses its chunks.
  Vectors are reused by a hash of the embedded text and the embedder's name, so an unchanged
  section of an edited file is not embedded again. A different embedder (deliverable 3) drops
  every vector and clears every stored hash, so the next run reads every file again.
- **The watcher is the incremental scan on a schedule.** As in Phase 4 (polling, not
  `watchdog`), the run that finds nothing changed is a stat walk (50 ms for 278 files), so a
  short schedule is a watcher. `corpus.nightly_reindex` (the plan's starter, daily 07:00) is
  now active, still disabled and NOTIFY_ONLY; the owner may set `every 30m` for near-live
  updates. Enabling and promoting it is the owner's.
- **Traced (invariant 1).** `vesper corpus index` writes one row: `executed = corpus.index`,
  route tool, `plan_json.corpus` with the counts and per-stage milliseconds, outcome executed,
  cancelled (Ctrl+C: every finished file is kept) or failed; **no path and no word of a file**
  (a test checks). Typed and triggered runs are ordinary `run_request` rows for
  `corpus.reindex`.
- **`corpus.reindex`, a TOOL run in process** (a written reason, as for `env.diagnose_error`):
  the sandbox strips the environment that locates vesper's home and the vault holding the
  index's key. It writes no file output, only counts; it reads only the owner's added folders
  and writes only vesper's own index, so FILESYSTEM_READ, AUTO, reversible (the index is
  derived). `folder` may name one indexed source, nothing else. `mood: instruction`, triggers
  for "reindex ..." and "update/refresh the ... index", anti-examples for `pdf.index_and_rename`,
  `fs.search` and "index" in other senses.

**Measured** (AC power, real bge-small, 2026-10-03; public material only: this repository's
`documents/` and a scratch copy of `src/`, never the owner's files):

| Run | Result |
|---|---|
| Cold, 278 files | **3,682 chunks in 352.6 s**: embedding 345.3 s (**10.7 chunks/s**), classification 3.4 s, hashing 2.5 s, chunking 0.5 s, writing 0.8 s; 35 chunks rated above NORMAL (test card numbers and emails in this repo's own docs and fixtures), masked |
| Nothing changed | **50 ms** (the stat walk) |
| One file edited | 1 file read, 1 chunk embedded, 3 vectors reused, ~120 ms |
| Store | 14.7 MB for 3,682 chunks; integrity all zero (no orphan in any table) |
| Embedder load | 319 ms |

**The plan's sizing does not hold on this CPU.** Section 18 estimates 50-100 chunks/s and
10-15 minutes for 50,000 chunks; measured, bge-small embeds 10.7 chunks of up to 1,500
characters a second (about 3,200 tokens a second), so 50,000 chunks would take about 78
minutes. Still an overnight job, as the plan says; recorded rather than tuned (the embedder's
4 threads leave the machine room to work, and a faster or different embedder is deliverable
3's measurement).

**Golden set v21** (written before the run): `cix-01..03` dispatch to `corpus.reindex`;
`neg-62` (what an index is) and `neg-63` (writing an index of chapters) go to a model. All five
passed on the first run, nothing changed after it: **191 entries, routing 86.9%, false
dispatch 0.0%, route accuracy 84.3%, 0 wrong decisions**, 0 model calls.

**Found by the tests, fixed before committing**: a changed embedder dropped the vectors and reset
only the stored time, so the hash check then judged every file unchanged and left its chunks
with no vector; the hash is now cleared too (tested). An embedder that returns vectors of the
wrong size is refused with a clear error before anything of that batch is stored (tested).

### 4.2 The first real index (deliverable 2, 2026-10-03)

The owner's three sources (section 3), indexed with `vesper corpus index` on the real store,
**on battery** (the times are upper bounds): **295 files, 4,174 chunks in 713.4 s (5.9
chunks/s)**, about half the AC rate of 4.1. 434 chunks are local-only (Documents), 42 rated
above NORMAL by the egress gate (masked before storing). Integrity all zero. The run's trace
row: `corpus.index`, counts only. One file could not be read: a code file holding NUL bytes,
most likely a UTF-16 script (Windows PowerShell's default encoding); **fixed**: text is now read
by its byte-order mark (UTF-16 or UTF-8), and the chunkers carry a version
(`CHUNKER_VERSION`), so a reader fix re-reads every file on the next run while unchanged text
keeps its vector.

### 4.3 Local embedders against bge-small (deliverable 3): measured, not admitted

*Code: `eval/candidates.py` (`GemmaEmbedder`, `QwenEmbedder`: measurement only, each model file
SHA-256-checked before loading, safetensors only, torch and transformers imported lazily and
undeclared), `vesper eval --corpus --embedder embeddinggemma|qwen3-embedding`.*

The owner's two downloaded candidates, each indexing the **pinned slice** (4.10: `49a9e89`'s
tree, 1,975 chunks) from scratch and answering the same 31 questions. BM25 does not depend on
the embedder, so its row is the same in every run.

| Embedder | Mode | recall@1 | recall@5 | MRR@10 | not in the top 5 |
|---|---|---|---|---|---|
| bge-small-en-v1.5 (in use, 384-d) | dense | 41.9% | 80.6% | 0.567 | |
| | **hybrid** | **48.4%** | **90.3%** | **0.646** | dec-22, code-03, code-05 |
| EmbeddingGemma-300M (768-d) | dense | 67.7% | 90.3% | 0.763 | |
| | **hybrid** | **51.6%** | **93.5%** | **0.704** | code-03, code-05 |
| Qwen3-Embedding-0.6B (1024-d) | dense | 67.7% | 87.1% | 0.758 | |
| | **hybrid** | **64.5%** | **96.8%** | **0.762** | code-05 |
| (BM25 alone, any) | | 45.2% | 87.1% | 0.621 | |

| Cost on this CPU (fp32 torch, 4 threads) | bge-small | EmbeddingGemma | Qwen3-Embedding |
|---|---|---|---|
| Indexing the slice | 271 s (battery), 7.3 chunks/s | 1,476 s (AC), 1.34 chunks/s | 5,865 s, **0.34 chunks/s** (battery for part of it, and the full test suite shared the CPU for 10 minutes; ~0.57/s alone on AC) |
| The owner's 4,174-chunk index | 11.9 min measured on battery (4.2), ~6.5 min on AC | ~52 min, by its rate | **~2-3.4 h**, by its rates |
| Embedding one question, p50 / p95 | 5.4 / 6.8 ms | 69 / 82 ms | **349-366 / 462-501 ms** |

**What the numbers say.** Both candidates read meaning far better than bge-small (dense recall@1
42% → 68%). Fused with BM25, Qwen keeps most of that (hybrid recall@1 64.5%, recall@5 96.8%:
only `code-05` missed); EmbeddingGemma's dense lead is mostly lost in the fusion (51.6%), because
reciprocal rank fusion weights both lists equally and BM25's rank 1 is often wrong (45.2%). The
fusion's k is the paper's, deliberately not fitted. Qwen's hybrid is about what the reranker gave
bge-small (4.5: 61.3% / 93.5%), at 1/500th of its cost per question. **31 questions is a small
sample**: Qwen's +16 points at rank 1 is 5 more questions answered first, so it shows a
direction, not a precise size. There is no held-out slice.

**Recommendation (the owner decides; nothing is switched):** keep bge-small in use for now.
**Qwen3-Embedding-0.6B is the one to adopt, and only by a faster route**, because on this CPU it
costs 349 ms on every grounded question (the request's own bge-small vector cannot be reused
with another model's corpus, so the question is embedded twice) and 2-3 hours to rebuild the
owner's index. Before any switch:

1. Serve it from a GGUF through the llama.cpp server vesper already runs on the GPU
   (`llama-server --embedding`; the owner would download a GGUF of it, pinned by SHA-256), and
   measure query time and indexing rate there. A target worth meeting: a question embedded in
   under 50 ms, the index rebuilt in under 30 minutes.
2. Re-run this slice with that route, which must give the same recall as here (a quantisation
   can lose it).
3. Refit the retrieval-necessity gate (4.7): its distances (0.25, and 0.35 with an own-work cue)
   were fitted on bge-small's scale and mean nothing under another model.
4. Then the owner's yes, and `corpus.use_embedder` re-embeds everything once.

EmbeddingGemma is not recommended: a smaller gain once fused, a 13x slower question than
bge-small, and the Gemma Terms of Use carry use restrictions that Qwen3-Embedding's Apache 2.0
licence does not.

**The GPU route, measured, and the decision (2026-10-04; the owner delegated it: "whichever is
good for the system and vesper").** Qwen's own `Qwen3-Embedding-0.6B-Q8_0.gguf` (639 MB, SHA-256
`06507c7b42688469c4e7298b0a1e16deff06caf291cf0a5b278c308249c3e439`, matching the Hub's) in
`models/qwen3-embed-gguf-local/` (local only), served by vesper's own `llama-server` b11371
(`--embedding --pooling last`, the end token appended as Qwen's card says), against the targets
written above **before** measuring; the slice's own questions and chunks, AC power:

| Route | A question, p50 / p95 | Chunks/s (4,174 chunks) | Card memory |
|---|---|---|---|
| GPU, context 8192, batch 2048 | 59.0 / 74.3 ms | 2.22 (~31 min) | 1,883 MiB (92% of the card) |
| GPU, lean: context 2048, batch 512, flash attention | 56.5 / 72.1 ms | 2.34 (~30 min) | 1,193 MiB (58%) |
| CPU (3 threads) | 239.4 / 274.2 ms | 0.53 (~130 min) | none |
| target | **< 50 ms** | **>= 2.3 (< 30 min)** | |

Its vectors are the model's: cosine with the torch measurement's 0.993-0.996 (GPU and CPU, 20
chunks), so the 64.5% recall would hold. **Decision: not adopted; bge-small stays.** The GPU
route misses the question target (56-59 ms) and only ties the rebuild target. Decisively, the
2 GB card cannot hold it **and** the local model at once (1,193 MiB + at least 1,261 MiB for the
smallest local quantisation, against the 80% limit `local_llm.Limits` enforces), and grounded
answers over the owner's Documents folder, which is local-only, are answered by that local
model: an embedding server on the card would push every such answer onto the CPU (11 s instead
of 4.4 s per 786-token prompt) or swap two models per question. The CPU route is no faster than
torch's. Revisit with a larger GPU, or if a smaller embedder with Qwen's quality appears; the
GGUF stays in `models/` for that.

### 4.4 Hybrid retrieval and the corpus slice (deliverable 4)

*Code: `memory/corpus/retrieve.py` (`Retriever`, `Hit`, `Retrieval`, `bm25_query`),
`eval/corpus.py` and `golden/corpus.yaml` (`vesper eval --corpus`), `eval/candidates.py`
(measurement-only wrappers for the downloaded candidates). Tests: `test_corpus_retrieve.py`
(12).*

**The instrument first.** The corpus slice (v1) was written **before any retrieval code ran**:
31 questions phrased as the owner would ask ("what did I decide about ...", "where is the
function that ..."), each checked by phrases that must appear in a retrieved chunk, plus 5
questions nothing in the corpus answers (for deliverable 7). Its corpus is the repository's
**committed** `documents/` and `src/vesper/{core,safety,memory}` at HEAD (`git archive` through
the project-local git; never the local-only `local-models-analysis.md`), indexed into
`data/eval/corpus/` once per commit and embedder. An entry no chunk anywhere answers is a slice
error, reported apart, never a miss: **none** in v1.

**Decisions:** BM25 and dense always run, fused by reciprocal rank with the paper's k = 60 (not
fitted). The BM25 query is the question's words, each quoted (so nothing typed is FTS5 syntax),
stopwords dropped, any may match; a chunk's title counts double. The query is embedded by the
model the corpus was built with, or retrieval refuses (vectors of two models do not compare);
on the request path the request's own stage-6 vector is reused. Retrieval is **not on the
always-run path**: it runs only on the model route or for an explicit search.

**Measured** (`vesper eval --corpus`, bge-small, 1,975 chunks, **battery**):

| Mode | recall@1 | recall@5 | MRR@10 |
|---|---|---|---|
| BM25 alone | 45.2% | 87.1% | 0.621 |
| dense alone | 41.9% | 80.6% | 0.567 |
| **hybrid (RRF)** | **48.4%** | **90.3%** | **0.646** |

Hybrid beats each list alone, as the skill predicts. Missed in the top 5: `dec-22`, `code-03`,
`code-05`. Latency (battery, upper bounds): BM25 p50 1.2 / p95 2.0 ms, query embedding p50
5.4 / p95 6.8 ms, vector scan p50 4.5 / p95 4.9 ms, fusion 0.5 ms: **about 12 ms in all**.

### 4.5 Reranking: measured, not admitted (deliverable 5)

Qwen3-Reranker-0.6B (the owner's download, `models/qwen3-reranker-local`, SHA-256-checked) run by
`eval/candidates.QwenReranker` with its own prompt and its yes/no logits, over the hybrid top 20:

| | recall@1 | recall@5 | MRR@10 |
|---|---|---|---|
| hybrid | 48.4% | 90.3% | 0.646 |
| **hybrid + Qwen3-Reranker-0.6B** | **61.3%** | **93.5%** | **0.748** |

**Latency: a median 186.5 s, p95 227.2 s per question** (20 passages, about 9 s each), PyTorch
fp32 on this CPU, mostly on battery (the laptop also slept for 5.5 hours mid-run; the median, not
the maximum, is reported). The plan expected seconds; it is minutes. **Not admitted, and not
proposed for admission in this form**: it would hold every answer from the files for three
minutes. The quality is real (+12.9 points at rank 1), so the route worth measuring is the same
model on the GPU through llama.cpp (`llama-server --reranking` with a GGUF conversion, which the
owner would have to download): a decision for the owner, not taken here. Retrieval stays hybrid
without a reranker; `Retriever` keeps the slot.

### 4.6 Context assembly and answering from the files (deliverable 6, and the exit)

*Code: `memory/corpus/context.py` (`assemble`, `may_leave`, `citation_problems`, prompt
`ground-1`), `core/grounded.py` (`Corpus`, `needed`, `answer`, `render`),
`core/orchestrator.py` (`_ground`, `run_request(corpus=)`), `cli/session.py` (the corpus opened
once per session, with the trace store's key), `cli/request.py` (the report line),
`memory/explorer.py` (the FILES block). Tests: `test_corpus_context.py` (7), `test_grounded.py`
(8).*

**Decisions (owner's delegation):**

- **Additive only.** The person's words go to the model exactly as typed, in their own message;
  a message before them holds the numbered excerpts with their citations (file, heading path,
  page or line). Nothing rewrites the question and no model shortens anything: over the budget
  (6,000 characters, sized for Groq's free 8,000 tokens a minute and the local model's 4,096),
  the lowest-ranked excerpts are left out whole.
- **What may leave is two column reads**: `local_only` and `sensitivity`. An excerpt whose chunk
  is local-only or rated above NORMAL when indexed is never put in a prompt for a hosted model;
  it is counted and the answer says how many were kept back. The egress gate still checks every
  outgoing prompt inside `stream_chat`.
- **Where it is answered: the top excerpt decides.** If it may not leave, only the local model is
  asked, with every excerpt; otherwise the ordinary ladder with the excerpts that may. Without a
  local model a question whose best excerpt is local-only is answered without its files rather
  than sending them (tested: nothing private in any request).
- **Verified before shown.** One `run_verified` call: every `[n]` must name an excerpt given,
  and an answer must cite at least one or say exactly "I couldn't find that in your files." A bad
  citation is repaired once, then one rung up. Whether the cited excerpt *supports* the claim is a
  groundedness model's question (MiniCheck, `local-models-analysis.md` 3.3), not measured yet.
- **"Not in your files" falls back** to the ordinary answer, so a general question the gate lets
  through costs one more call, never a refusal.
- **Never from the answer cache, never into it**: an answer that depends on files that change is
  not served again later.
- **Traced (invariant 1)**: `decision_detail.corpus` (the gate's verdict and reason, the five
  chunk ids with their ranks and scores, the answer's status, excerpts used and withheld), stages
  `7_retrieval` and `13_grounded`, and a `grounded@ground-1` child row with its provider calls and
  cost. Ids and numbers only, never an excerpt's text (tested). `vesper trace` shows it in a
  FILES block.

### 4.7 The retrieval-necessity gate (deliverable 7)

**What was measured.** For every slice question (31 the files answer) and every general question
(the slice's 5 plus the golden set's 46 model-route requests), the retrieval's own evidence:
the closest chunk's cosine distance, BM25 matches, and whether BM25 and the vectors agree on the
top chunk.

| Rule | File questions through | General questions through |
|---|---|---|
| BM25 and vectors agree on the top chunk | 31/31 | **49/51**: worthless, dropped |
| closest chunk <= 0.22 | 11/31 | 0/51 |
| closest chunk <= 0.25 | 21/31 | 3/51 |
| closest chunk <= 0.28 | 27/31 | 10/51 |
| **<= 0.25, or <= 0.35 when the words point at the person's own work** | **23/31** | **3/51** |

The own-work cue ("did I", "we decided", "my notes", "our project": written before measuring)
matched 6 of 31 file questions and 0 of 51 general ones. **Chosen: the last row.** A general
question let through costs one model call and falls back (4.6); a file question kept out gets a
general answer, which is the worse miss, so the cut leans to letting through. **Honestly: fitted
on slice v1, with no held-out set until Phase 6.** Every distance is in the trace, so live use
can re-measure it; saying "in my files" or "my notes" always reaches the files. The plan's
"logistic-regression head on the query embedding" was not built: 31 positives cannot train or
calibrate one, and the corpus's own distances carry what a query-only head cannot know (what is
in the files).

### 4b. The Phase 5 exit (2026-10-04)

**Live, on the owner's real index** (the real session, the free-tier model, public repository
chunks only): "what did I decide about the resolver's floor threshold in vesper" was answered
"raised from 0.70 to 0.76 on September 18, after measuring 400 random questions ... 18.5%
clarifications at 0.70, 4.2% at 0.76", citing the Phase 0-1 handover and `resolver.py`; "why did
we choose polling instead of watchdog for the folder triggers" and "which platform did I choose
for publishing posts" were answered correctly from `watchers.py`, the plan and the Phase 4
handover. Each about 1.4 s end to end (a cold one-shot: retrieval 68 ms on the encrypted store's
first query, the answer 1.3 s).

**Measured** (`vesper eval --corpus --live`, the slice corpus, Gemini flash-lite, AC power):

| | |
|---|---|
| Questions the files answer | 31 |
| the gate let through | 23 |
| answered from the files, citations verified | **23 of 23** |
| citing an excerpt that holds the answer | **20** |
| answer text holding the exact facts (stricter) | 16 |
| General questions nothing answers | 5: gate let through **0**, answered from the files **0** |
| Time when the files were asked | p50 1.0 s, p95 1.3 s |

Not answered from an answering excerpt: dec-03, dec-04, dec-08, dec-11, dec-19, dec-22, dec-23,
code-02, code-03, code-05, code-06 (eight kept out by the gate, three answered from a nearby
excerpt). The gate is the limit, then retrieval's rank 1 (the reranker would help: 4.5).

**The clean record, on the pinned tree (2026-10-04, 07:15-07:20, AC).** The run above used
`af20e1d`'s tree (1,998 chunks), before the slice was pinned (4.10). Re-run on `49a9e89`'s tree
(1,975 chunks), the same command:

| | unpinned (`af20e1d`) | **pinned (`49a9e89`)** |
|---|---|---|
| gate let through (of 31) | 23 | **23** |
| answered from the files, citations verified | 23 | **22** (1 said "not in your files") |
| citing an excerpt that holds the answer | 20 | **18** |
| answer text holding the exact facts | 16 | **14** |
| general questions answered from the files (of 5) | 0 | **0** |
| failed | 0 | **0** |
| time when the files were asked, p50 / p95 | 1.0 / 1.3 s | **1.16 / 1.65 s** |

Retrieval was identical (hybrid recall@5 90.3% on both); the gate let the same 23 through. The
difference is the free-tier model's answers from run to run: `dec-05` and `dec-20` were now
answered from a nearby excerpt rather than the answering one. **The pinned numbers are the record**:
the exit holds (22 of 31 answered from the files with verified citations, 18 from the excerpt that
answers, none of the 5 general questions), and the variance between two runs is about 2 questions
in 31, the size of difference no single run can resolve.

### 4.8 Offline mode (deliverable 8)

*Code: `core/network.py` (`connected`, `offline_now`), `core/orchestrator.py`
(`run_request(offline=)`), `cli/request.py` (`--offline`), `tests/conftest.py` (online unless a
test says otherwise). Tests: `test_offline.py` (5).*

- **Detected without sending anything**: WinINet's `InternetGetConnectedState`, one local call,
  cached 5 s. It can say "connected" for a network with no internet behind it; that case is
  still caught by the cascade's first-word timeout and failover, so the check only ever saves
  time. Off Windows or on failure: "not known to be offline", never offline by guesswork.
  `--offline` forces it.
- **Offline is a mode**: the resolver leaves out every networked capability (and says when one
  fit best: "it needs the network and vesper is offline"), no model reads the request (stage 7),
  and a model answer goes straight to the local model (no ten-second wait per hosted rung); with
  no local model it says so in one sentence. Tools, actions and the corpus keep working. The row
  records `decision_detail.offline` as `forced` or `detected`.
- Not built: queueing hosted-model work for when the connection returns (the plan's last bullet):
  there is no paid frontier whose work would be worth holding.

### 4.9 Taught papers and the owner's own writing (deliverable 9)

*Code: `memory/corpus/library.py` (`candidates`, `sync`, `forget`), `cli/corpus.py`
(`vesper corpus add --library`, the sync before each index run), `capabilities/tools/corpus.py`
(the same sync for `corpus.reindex`), `safety/retention.py` and `cli/lifecycle.py` (`vesper
forget` reaches the library). Tests: `test_corpus_library.py` (4).*

**Decisions (owner's delegation):**

- **What counts**: the result file (`artifact`) of a request that ran and verified, from the
  owner's own live use (not imported history, not a shadow), at NORMAL, for four capabilities:
  `paper.fetch` (a paper fetched for them, in sections), `notes.compose` (study notes that teach
  one), `doc.compose` and `deck.compose` (documents and decks drafted for them). Files the owner
  already keeps in an indexed folder are indexed there; `project.scaffold_docs` writes into the
  owner's own project, so it needs no library.
- **Copied, not read in place**: run folders are pruned after 90 days and the walker never
  reads vesper's private folders, so each file is copied once into
  `data/corpus/library/<trace id>/` and the library is an ordinary source (`vesper corpus add
  --library`); a copy is never overwritten, the original never changed.
- **Never more than its trace**: `vesper forget` of the request sends its library folder to the
  Recycle Bin and takes its chunks out of the index at once; every sync also removes any folder
  whose trace has gone (forgotten or purged), so retention reaches the library without a second
  rule.
- **Documents, not conversations**: no request's words and no answer to a question enter the
  library. The owner's deferred request for full conversation recall (Phase 4 handover 4.17) is
  not answered by this and stays open.
- **Not switched on for the owner's index**: the real trace store holds one such file today (a
  fetched paper); adding the library is the owner's `vesper corpus add --library` (section 9a).

### 4.10 The slice pinned to its commit

Found while measuring the candidates: the slice's corpus was built from HEAD, and HEAD moved.
The first bge-small numbers came from `49a9e89`'s tree (1,975 chunks); the live exit run came
from `af20e1d`'s (1,998 chunks: `retrieve.py` and this file's sections 4.2/4.4 had been added;
retrieval scores were identical); a third tree would have held this handover's own account of the
slice's answers, so later documents could leak into the instrument. **The slice now names its
commit (`commit: 49a9e89` in `corpus.yaml`)**: every embedder and reranker is measured on the
same files, and nothing written about the slice can enter it.

### 4.11 The calendar, read-only (deliverable 10, Revision 5)

*Code: `capabilities/tools/calendar.py` (`parse`, `agenda`, `window`), spec
`tools/calendar_agenda.yaml`, `verify/checks/calendar.py` (`agenda_matches_calendar`),
`cli/calendar.py` (`vesper calendar add|remove`), the `events` display (`cli/request.py`) and its
spoken form (`core/voice.spoken_result`), fixture `tests/fixtures/calendar/sample.ics`, golden set
v22. Tests: `test_calendar.py` (9).*

**Decisions (owner's delegation):**

- **An `.ics` file, not Windows' own store.** The store is reached through WinRT with an
  app-identity permission prompt; an `.ics` export is the one format every calendar writes, reads
  the same everywhere, and needs no new permission. **No address is fetched**: a calendar's
  subscription address carries a secret token, which the egress gate rightly refuses. The owner
  registers files with `vesper calendar add FILE`; vesper only reads them.
- **Read-only by construction**: there is no code that writes a calendar. `calendar.create_event`
  is a separate decision of the owner's (not built), and an anti-trigger keeps every request that
  would add, book, move or cancel something away from the reader (golden `neg-66` asks instead).
- **RFC 5545's essentials**, tested: folded lines, escapes, all-day events, `DTSTART` as UTC, with a
  `TZID` (IANA, or a Windows name through dateutil) or floating; `DURATION`; `RRULE` expanded by
  `dateutil` (now a declared dependency; it was already installed through trafilatura) with
  `EXDATE`, `RECURRENCE-ID` overrides and `STATUS:CANCELLED`; at most 500 occurrences a series.
- **Which day**: today, tomorrow, the week, or a weekday by name (the next one), read by rule from
  the words (`choice_in_request`). Found while writing the golden entries: before weekdays were
  added, "am I busy on thursday afternoon" would have listed **today's** events, a confident
  answer about the wrong day.
- **Offered only when the words name something a calendar holds** (calendar, agenda, schedule,
  meeting, appointment, event, busy, free, booked): measured, "what should I do today" (0.832),
  "plan my day for me" (0.854) and "what day is it today" (0.828) reached it by meaning alone; an
  anti-trigger matching any request without such a word now holds it back.
- **The check re-reads the files** (`agenda_matches_calendar`): every listed event must be in a
  registered file at that time, under that title, once; an invented appointment fails it.
- Local only (`requires_network: false`, `max_sensitivity: CRITICAL`): event titles can be
  personal and nothing leaves the machine.

**Measured**: a 300-event file with 50 weekly series, 30 runs in process: today (40 events) p50
22.9 / p95 62.9 ms, a week (53) p50 22.9 / p95 28.5 ms, on AC power with another measurement using
the CPU (upper bounds). **Golden set v22** (197 entries, written before the run): `cal-01..03`
dispatch, `neg-64` and `neg-65` go to a model, `neg-66` (a write) asks instead of choosing; routing
86.8%, **false dispatch 0.0%**, route accuracy 84.3%, 0 wrong.

### 4.12 The facts-and-preferences memory (deliverable 11, Revision 5)

*Code: `memory/facts.py` (`FactStore`, `RELEVANT`, `RECALL`), `capabilities/tools/memory.py` and
spec `tools/memory_remember.yaml` (`memory.remember`), `core/parameters.py` (`fact_in_request`,
also an `intent.needs` source), `verify/checks/memory.py` (`fact_is_kept`),
`core/orchestrator.py` (`_remembered`, `_recall`, `remembered=` on both answer paths),
`cli/session.py` (opened once per session), `cli/memory.py` (`vesper memory [forget N]`),
`safety/retention.py` (forget and purge), `eval/facts.py` and `golden/facts.yaml` (`vesper eval
--facts`), golden set v23. Tests: `test_facts.py` (14).*

**Decisions (owner's delegation), inside the plan's boundary:**

- **Written only on an explicit "remember that ..." or "remember: ..."**: the fact is every word
  after it, read by a rule; never a model's reading, never inferred from another request, never a
  summary. `intent.needs: [fact]` hides the capability from any request without those words
  ("do you remember ...", "remember the milk" never reach it: golden `neg-67`, `neg-68`).
- **Not conversation recall.** No request's words and no answer are kept: the owner's separate,
  deferred request (Phase 4 handover 4.17) stays open, and is not answered by this.
- **Refused**: a fact the egress gate rates CRITICAL (a card, an ID number, a key: vesper never
  keeps those, as the trace store never stores them), over 500 characters, past 500 facts. A fact
  already kept is not kept twice.
- **Surfaced as labelled context**, the way the session surfaces "that file": on the model route
  a fact whose cosine to the request (stage 6's bge-small vector, no second embedding) is at least
  `RELEVANT` is added after the persona as "the person asked you to remember", never inside the
  person's words (tested: the user message is exactly the question). A HIGH fact is never put in
  a hosted model's prompt (withheld and counted). An answer built on a fact is never served from,
  or stored in, the answer cache (a fact forgotten later must not live on in a cached answer).
  "What do you remember" is answered from the store by a rule, no model.
- **Removed like everything else**: `vesper memory forget N`; and the fact's id is in the result
  of the request that wrote it, so `vesper forget` of that request and `vesper purge` take the
  fact too (tested).
- Its own small store (`data/memory/facts.sqlite`), encrypted with the trace store's key when the
  trace store is; in process, not sandboxed (the key and vesper's home, as for `corpus.reindex`).

**Measured.** `RELEVANT` on the facts slice (`golden/facts.yaml`: ten invented facts, ten
questions each needs one of them, ten unrelated questions; written before any similarity was
computed), with bge-small:

| Threshold | Own fact surfaced | Wrong (fact, question) pairs | Unrelated questions given a fact |
|---|---|---|---|
| 0.60 | 7/10 | 6 | 1/10 |
| **0.65** | **6/10** | **0** | **0/10** |
| 0.70 | 4/10 | 0 | 0/10 |
| 0.80 (the first guess) | **0/10** | 0 | 0/10 |

Chosen 0.65: the guess would have surfaced nothing at all. Fitted on that synthetic slice with no
held-out set; `decision_detail.facts` keeps the similarities for live re-measure. Latency (AC):
`remember` p50 10.3 / p95 12.5 ms with the embedder loaded (it is cached per process; the first
call loads it, ~320 ms); the relevance scan over 30 facts p50 1.24 / p95 1.47 ms. **Golden set
v23** (201 entries): `mem-01`, `mem-02` dispatch, `neg-67` to a model, `neg-68` to the wish list;
routing 87.1%, **false dispatch 0.0%**, route accuracy 84.6%, 0 wrong.

### 4.13 Passive image Q&A (deliverable 12, Revision 5)

*Code: `capabilities/models/images.py` (`AskImage`, prompt `image-1`, `egress`), spec
`models/image_ask.yaml` (`image.ask`), `core/providers.py` (`message_text`, `images_in`, an image
refused to a model that cannot read it), `core/provider_config.py` (`accepts_images`, Gemini
only), `core/governor.py` (`IMAGE_TOKENS`), `core/executor.py` (a handler that `reads_images`
is given only the rungs that do), golden set v24. Tests: `test_image_ask.py` (9).*

**The boundary, held structurally**: it answers about a picture the person names and never acts.
No composite takes `image.ask` as a step and the screen route never calls it (a test checks
both); an anti-trigger keeps every click/press/type/select/drag/scroll/open request away; the
prompt forbids coordinates and operating steps, and an answer holding coordinates is sent back for
a repair. Acting from pixels stays the banned vision GUI agent (Category E).

**Decisions (owner's delegation):**

- **Consent is the control for what an image shows.** The egress gate reads text, not pixels, so
  an image's content cannot be classified before it leaves. `image.ask` is CONFIRM (asked every
  time; the gate's line names the file, its size, "whatever it shows", and the destination), only
  NORMAL words, and the image goes **only to a model that reads images**: Gemini's free tier
  (`accepts_images`, checked live), never Groq or the local model (no vision projector is
  downloaded for it). `stream_chat` itself refuses an image to any other config before sending
  (defence in depth); the executor leaves those rungs out rather than letting each refuse (a
  refusal would open their circuit breakers).
- **The path never leaves**: in what is sent, the image's full path is replaced by its file name.
- **The egress path changed, narrowly**: text parts of a multi-part message pass the gate exactly
  as before; the governor counts an image as 3,000 tokens (an upper bound over Gemini's 258 a tile),
  not its base64.
- PNG, JPEG and WebP by their bytes, at most 4 MB.

**Measured live** (Gemini flash-lite, a 14 KB image rendered for the test, nothing of the
owner's; the one-shot command end to end, AC): it read "Release checklist / Tests: 2,805 passed /
Golden set: version 23" exactly; 5 runs 1,164-1,814 ms, median 1,433 ms. Found on the way: a
question naming the image by a long absolute path (over 60 characters between "what" and ".png")
missed the trigger and fell below the floor, so the router gave an ordinary answer that could not
see the image; with the file named as a person types it, it dispatches. **Golden set v24** (205
entries): `img-01`, `img-02` dispatch, `neg-69` to the wish list, `neg-70` to a model; false
dispatch 0.0%, route accuracy 84.9%, 0 wrong.

### 4.14 OCR as a screen-reading fallback (deliverable 13, Revision 5)

*Code: `core/ocr.py` (the setting, `read_image`, `read_window`), `capabilities/actions/ocr.py`
(the Windows engine), `capabilities/actions/desktop.py` (`WindowsDesktop.capture`),
`core/screen.py` (`Screen.seen_text`, `read_from_image`, the reply-only rule),
`core/orchestrator.py` (a second guard, `decision_detail.screen.ocr_lines`), `cli/ocr.py`
(`vesper ocr`). Tests: `test_ocr.py` (17); `tests/conftest.py` keeps the owner's setting out of
every test.*

**Where it is used, and only there**: the screen route (Phase 4 handover 4.14), when UI
Automation finds **no named control at all** in the window in front (a canvas, a game, a remote
desktop, an app drawn without accessibility). Then the window's image is read for its lines of
text, and the screen planner is given them under a header saying they are **text read from the
image, not controls**, unnumbered. A window with even one named control is never captured.

**It reads; it never acts.** Three layers, each tested:

1. The engine returns **lines of text and nothing else**: Windows' OCR knows where each word is,
   and the fixed script never prints it (a test checks the script holds no bounding box or
   coordinate), so no position can reach anything that presses.
2. `screen.parse` refuses **every step** (click, type, key) when the screen was read from its
   image, as a repairable answer: the model is told to reply instead, and a second refusal ends
   with nothing to do.
3. The orchestrator drops any steps from an image-read screen again before `ui.act` is reached,
   so a future change to `parse` cannot open the path alone.

So "what does this window say" can be answered; "click Open" in such a window is said to be
impossible rather than guessed at. Tier 4 (acting from pixels) stays banned.

**Decisions (owner's delegation):**

- **Off by default, the owner's to turn on** (`vesper ocr enable windows`; `vesper ocr disable`).
  An OCR engine is a model reading the screen, and admitting one into real use is the owner's
  decision (plan section 28). Nothing is enabled on the owner's machine.
- **Windows' own OCR (`Windows.Media.Ocr`) is the engine built**, not Granite-Docling-258M (the
  plan's candidate): it ships with Windows, runs offline, downloads nothing, and needs no
  admission of a new model file. It is reached through Windows PowerShell 5.1 from
  `KNOWN_BINARIES`, as the toast is: a fixed script passed `-EncodedCommand` (Windows
  PowerShell reads `-Command -` line by line, which broke its multi-line blocks and returned
  nothing), the image's path in an environment variable so nothing passed becomes code. The image
  is written to vesper's own `data/ocr/` for the moment it is read, then removed.
- **What leaves**: the lines read (at most 120) go to the screen planner through the egress gate,
  exactly as control names do; a screen showing personal information is refused to the hosted
  models, and the local model may describe but never plan. The image itself never leaves.
- `WindowsDesktop.capture` draws the window with `PrintWindow` (`PW_RENDERFULLCONTENT`, so a
  covered window is read as drawn, not what lies on top of it), with every Win32 handle typed
  (the shared `windll` functions return a 32-bit int by default, which could cut a 64-bit handle).

**Measured** (2026-10-04, AC; the two rendered images `ocr_window.png`, 978x550, and
`ocr_page.png`, 827x1170, nothing of the owner's):

| What | Result |
|---|---|
| A window rendered for the test (menu, tabs, buttons, 15 known words) | 13 of 15 words read (it missed "Save" and "Cancel", small text in outlined buttons) |
| A page of the repository's fixture PDF at 100 dpi | 12 of 12 known words |
| Recognition alone (inside PowerShell) | 79-98 ms an image |
| **End to end** (`read_lines`, PowerShell starting included), the CPU otherwise idle | **315-502 ms** (3 runs each image; the first is the slowest) |
| End to end while the Qwen3-Embedding run held the CPU (first measurement, committed in `55cdad5`) | 1.8-2.1 s: an upper bound, not the number (mistake 17) |
| `capture` of a real 1299x726 window (Qwen running) | 876 ms the first time (numpy and PyMuPDF imported), then 118-169 ms |
| A real window, captured and read | 13-14 lines (content not printed, stored or sent) |

Most of the cost is Windows PowerShell starting. That is fine for a fallback that runs only when
a window has no named control, after the person asked about it; it is never on the always-run
path. Granite-Docling-258M is compared on the same two images below.

**Granite-Docling-258M, the plan's candidate, on the same two images** (2026-10-04, AC, the CPU
otherwise idle; the owner's download, SHA-256-checked before loading; transformers 5.18, fp32,
4 threads, greedy; `scratchpad` scripts, measurement only, nothing built):

| | Windows OCR | Granite-Docling-258M (CPU) |
|---|---|---|
| Window image | 13/15 words, 315-502 ms | 877 input tokens; **14.8 s to the first token**, then 0.97 s a token |
| Page image | 12/12 words, 315-346 ms | 878 input tokens; **13.4 s to the first token**, then 1.11 s a token |
| A whole read | under half a second | a full read of the window ran **31 minutes without finishing** (cap 1,024 tokens) and was stopped; 1,024 tokens at the measured rate is 17-19 min, and the rate falls as the output grows |

**Words found by Granite: not measured**, because no read finished in a usable time, and a number
from a truncated output would mislead. Its output format (DocTags) also attaches `<loc_...>`
coordinates to what it reads (its card); vesper's Windows script prints none, and a Granite
engine would have to strip them before anything else saw the text. **Decision: Windows OCR stays
the engine; Granite is not built.** On this CPU its first token alone comes 30-45 times later than
Windows' whole answer, and a whole read is over 4,000 times slower, for no measured gain. It could be measured again only on a GPU route (llama.cpp's multimodal server with a GGUF
of it), and for documents, its purpose, not for a screen fallback.

**What this unblocks, not built**: the `screenshots.new_file` trigger (Phase 4's planned starter)
and OCR of scanned PDFs (for the corpus and for `pdf.index_and_rename`'s untitled ones) could use
the same engine. Each is a new decision with its own measurement; none is switched on here.

### 4.15 The review of the three unreviewed Phase 4 commits (2026-10-04, the owner's request)

`1b67fa1`, `bfa8bc7` and `88f8801` reached `origin` only as `phase-5`'s ancestors, never
through a pull request (section 1). Each was read line by line and its claims re-checked on this
machine. Found, fixed and tested (one commit):

| Commit | Found | Fixed |
|---|---|---|
| `1b67fa1` | "what can you do" was matched by its opening words only: "what can you do with report.pdf" got the canned summary instead of being read | The rule is the whole request, with only a short courtesy after it ("for me", ", vesper") |
| `1b67fa1` | The schemeless address rule read `gist.github.com/user/<id>`, `docs.github.com/en/...`, `huggingface.co/datasets/owner/name` and `github.com/orgs/x/...` as repositories | The domain must stand on its own (no subdomain before it) and a reserved first segment is not an owner |
| `1b67fa1` | The capability summary predates Phase 5: it never said vesper answers from your files, reads a calendar, remembers or reads a picture | Four categories added |
| `bfa8bc7` | **`intent.needs` is checked on every request**, and `app.forget`/`app.allow` read the app catalog for it: the first request after the 5-minute cache expired paid the whole Start Menu scan, **252 ms measured, on the always-run path** (invariant 5) | A catalog that exists is never rescanned on a request: an old one is answered at once (32.5 ms the first read, then memoised by file time: 0.08 ms) and refreshed in a background thread (COM initialised for that thread). Only a machine with no catalog at all scans while it waits (1.27 s, once) |
| `bfa8bc7` | **Wrong dispatches the golden set did not cover**: "forget about the word count" dispatched `app.forget` (forget Word) and "add the excel chart back" dispatched `app.allow`, because a catalog name anywhere in the words satisfied the needs; this machine's catalog also holds ordinary words as names (Access, Code, Docs, Slides, Store) | New rule-only source `app_object_in_request`: the application must be the command's **whole object** ("forget about X", "add X back", "let vesper open X again", "don't let vesper open X anymore"), resolved exactly, else nothing is offered. `app.forget`/`app.allow` 1.1.0. Shown dispatching wrongly with the old source, then not: golden set v25 (`neg-71`, `neg-72`) |
| `bfa8bc7` | **53 of this machine's 166 applications** are Start Menu shortcuts with their own arguments (browsers' web apps: Docs, Sheets, Gmail are `chrome_proxy.exe --app-id=...`); only the bare executable was kept, so "open docs" would have opened an empty browser window | Such a shortcut is kept and launched as the shortcut, as the Start menu does; it is refused as the application to open a file with |
| `bfa8bc7` | Uninstallers ("Uninstall Python", `unins000.exe`) were applications `app.open` would start by name | Left out of the catalog |
| `bfa8bc7` | The forgotten list and the catalog were written in place: a crash mid-write read back as empty, and every forgotten application would silently be openable again | Both written atomically (a temporary file, then one rename); a test crashes the rename and finds the old list whole |
| `bfa8bc7` | COM objects were released after `CoUninitialize` ("Win32 exception occurred releasing IUnknown") | The shortcut reading runs in its own frame, released before COM is uninitialised |
| `88f8801` | Three test comments still carried the wrong date 2026-10-05 | Corrected (the calendar fixture's 2026-10-05 week and the daily-use windows are real dates and stay) |

**Golden set v25** (written before the run): 207 entries, routing 87.4%, false dispatch 0.0%,
route accuracy 85.0%, 0 wrong. pytest 2,863 passed, 4 skipped.

### 4.16 The Phase 5 audit (2026-10-04, the owner's request: "make vesper the best in Phase 5")

Every Phase 5 module was read again, line by line, for bugs, privacy, robustness and cost; each
finding below was reproduced or measured before it was fixed, and each fix has a test
(`test_corpus_review.py` and additions to the calendar, library, facts and image tests).

| Where | Found | Fixed |
|---|---|---|
| Walker | **The owner's git-excluded `documents/local-models-analysis.md` was in the index**: 23 chunks, not local-only, so an excerpt could have gone to a hosted model. The walker read `.gitignore` files only from the source down, never the repository's root `.gitignore` above a source nor `.git/info/exclude`. **Checked in the traces: none of its chunks was ever used** (3 grounded answers so far, none from it) | A source inside a git work tree keeps git's own rules: `.git/info/exclude` and every `.gitignore` from the repository's top down. Two guards: a repository at the home folder or above is a dotfiles repository, never a project's; and a source its repository ignores (an export in a data folder) is not held to that repository's rules. On the real index: the file is skipped, 0 chunks |
| Walker | Hidden and system files and folders were read (`desktop.ini` failed as "binary"); a junction (Windows' folder link, not a symlink to Python) was followed, out of the source or in a circle | Both skipped; a hidden file of a supported type is counted as skipped, with its reason |
| Walker | A nested `.gitignore` was rewritten wrongly: `!keep.md` became `sub/!keep.md`, and `*.log` in `sub/` stopped applying below `sub/` | Git's meaning kept: negations stay negations, a slash-less pattern applies at every depth below its folder |
| Chunkers | Code longer than a chunk went through the prose packer: split at sentence ends and **joined with spaces**, so an excerpt shown to a model lost its lines; a long class header kept only its first part; line numbers in citations drifted after a multi-line gap | Code is split between lines (`pack_code`), every header part kept, line numbers read from offsets. `CHUNKER_VERSION` 3 |
| Store | `CHUNKER_VERSION` arrived with version 2, and a populated store without the key was taken as new: **the owner's old readers' failures were never retried** | A store with files and no version is read again |
| Indexer | A file once skipped stayed skipped when its reason went away (an exclusion lifted, a `.gitignore` changed, a cloud file downloaded): same time and size counted as "unchanged". A file that could not be opened (in use) was never tried again | Neither counts as unchanged |
| Indexer | Nothing stopped two runs at once (the tray's nightly trigger and `vesper corpus index`) | `index_lock`: an empty SQLite file held with an exclusive transaction; a second run is refused at once, a dead process releases it, readers are never blocked. The CLI and `corpus.reindex` hold it over the library sync and the run |
| Library | A trace row's result path was copied whatever it named | Only files inside vesper's own run folders are copied; anything else is counted (`outside`), never copied |
| Calendar | A recurring event kept in another zone was expanded in local wall time: a weekly 09:00 New York meeting stayed at 18:30 here after New York's clocks changed (19:30 is right) | Expanded in its own zone, then converted; a rule dateutil cannot read with a zone falls back to local expansion |
| Calendar | One event with an unreadable date raised out of the parser and lost the whole agenda | That event is left out and counted ("1 event(s) could not be read") |
| Facts | Relevance looped in Python over every fact on every model answer: **21.4 ms p50 / 31.2 ms p95** at the 500-fact cap | One matrix product: **2.60 / 3.20 ms**; facts slice unchanged (6/10, 0 wrong pairs) |
| Images | The image's path was removed from the question only when written exactly as stored, so `c:/users/.../x.png` (other slashes or case) left in full | Every spelling of the path, and any other image path, reduced to the file's name |
| Slice | The slice's cached index was keyed by commit and embedder, not by the readers' version: a chunker change would have been measured on the old chunks | The key carries `CHUNKER_VERSION` |

**Measured after the fixes** (pinned slice, bge-small, battery): 1,950 chunks (was 1,975, the
new code splits); **hybrid recall@1 48.4%, recall@5 90.3% (unchanged), MRR 0.666 (was 0.646)**;
BM25 alone 41.9% @1 (was 45.2%), dense alone 38.7% (was 41.9%): each list lost one question at
rank 1, the fused ranking none. The necessity gate on the new chunks: 23/31 file questions
through (unchanged), 2/55 general ones (was 3/55 on the same set). The owner's index re-read with
the fixes: 312 files, 310 indexed, 2 skipped (the analysis document, `desktop.ini`), 0 failed,
4,416 chunks, integrity all zero; 184 s on battery (1,027 chunks embedded, 3,389 reused).

**The exit, live, after the audit** (`vesper eval --corpus --live`, the pinned slice with the new
chunks, Gemini flash-lite, battery): 23 through the gate, **23 answered from the files**, 20
citing an answering excerpt, 17 holding the exact facts, 0 of 5 general questions; p50 1.45 s,
p95 1.91 s. At or above the pinned record (22 / 18 / 14, AC), within the model's run-to-run
variance of about two questions: no regression, not claimed as a gain.

**Measured and not adopted: BGE's query instruction.** bge-small's card advises prefixing a
search query with "Represent this sentence for searching relevant passages: ". On the slice it
made dense retrieval worse (recall@1 41.9% to 38.7%) and left hybrid unchanged (48.4% / 90.3%; MRR
0.646 to 0.660, noise at 31 questions). Not used.

### 4.17 Past conversations, searchable (2026-10-04, the owner's "yes, I want this")

*Code: `memory/corpus/conversations.py` (the index and its sync), `core/past.py` (the rules and
the answer), `core/router.py` (`decide_route(..., text)`), `core/orchestrator.py`
(`_session_recall`, `_recall_past`), `cli/conversations.py` (`vesper conversations`),
`eval/conversations.py` and `golden/conversations.yaml` (`vesper eval --conversations`),
`safety/retention.py` (forget and purge reach it), `memory/traces.TraceStore.session_turns`.
Tests: `test_conversations.py` (37); golden set v26.*

The request Phase 4 handover 4.17 had deferred, decided by the owner: past requests and answers
are searchable. **What counts**: the imported ChatGPT and Claude history and the owner's own
requests to vesper (typed, spoken, hotkey), never vesper's own work or a shadow run.

**Decisions (the owner's delegation, conservative where privacy is concerned):**

- **Its own index, never the files'.** `data/corpus/conversations.sqlite`, the corpus schema,
  encrypted with the trace store's key. A turn is the question then the answer (the answer
  capped at 6,000 characters, past which 10% of imported answers continue), titled by its date,
  where it was asked and how the question began; CRITICAL values masked and secrets redacted
  before storing. Keyed `conversation:<trace id>`: `vesper forget` and `vesper purge` remove a
  turn in the same pass as its trace, and every full sync drops turns whose trace has gone.
- **Nothing in it ever leaves this machine.** Every chunk is `local_only` by column (context
  assembly withholds it from any hosted prompt), and only the local rung is offered them. The
  imported history's rule stands: never sent to any API. When the local model cannot run, the
  matching turns are listed without a model.
- **Searched only when the words ask about the past**, and then answered only from it: a
  question about the past is never a model's guess. Two rules (`core/past.py`): `PAST_CUE`
  ("what did I ask you about", "you told me", "our last conversation") searches the index;
  `SESSION_CUE` ("what was my first question", "what did I just ask", "what have I asked so
  far") reads this conversation's own trace rows (`session_turns`), no model at all. A
  `recall_request` (the words ask for the past, not merely mention it: "forget everything we
  talked about" stays a wish) goes to the model route in the router itself, so the golden set
  and `vesper replay` see the same decision, and skips the interpreter (a peer session's
  review of the owner's transcript found "what is my first question" answered with the current
  sentence by a model's reading).
- **Today's turns are found**: before a past question is searched, the index catches up on
  turns newer than its newest (`sync(..., new_only=True)`); the nightly reindex
  (`corpus.reindex` 1.1.0) and `vesper conversations index` do the full sync.
- **Never cached**: `plan_json.past` keeps every such answer out of the answer cache (see the
  cache fix below).

**Measured** (`vesper eval --conversations`, synthetic slice v1 written before any distance was
computed: 16 turns, 14 recall questions and 6 about things never discussed):

| | |
|---|---|
| Cue on recall questions | 17/20 at first; **20/20** after one refinement ("what did you say about ..." without "me") |
| Cue on the golden set's 207 requests | 2 (`neg-59`, a wish it stays; `neg-67` "do you remember what I asked you yesterday", rightly) |
| Cue on the corpus slice's file questions / the facts slice | 0/36 / 0/20 |
| Retrieval (16 turns) | the turn asked about at rank 1, 14/14 |
| `FOUND_DISTANCE` on the slice | at 0.35: 13/14 answerable found, 0/6 never-discussed wrongly found; at 0.25: 9/14, 0/6 |
| **`FOUND_DISTANCE` on the owner's real index** (4,498 turns, 12,666 chunks; content-free: distances and counts only) | at 0.35, **27 of 30** questions about things never discussed were wrongly found (closest 0.267): the slice's 0.35 was far too loose. At **0.25 (in use)**: 39 of 50 real past questions found (asked as "what did I ask you about" + their first six words; partly self-referential, so an upper bound), **0 of 30** never-discussed; at 0.27, 43/50 and 1/30 |
| On the owner's own phrasing (counts only) | `recall_request` fires on 2 of 4,191 imported questions and 2 of 310 live ones |

The slice was small and synthetic, and the real index showed its threshold wrong before
anything shipped: the real index sets it. `decision_detail.past` keeps every distance for
re-measuring on live use.

**The real build** (2026-10-04, AC, the peer session running beside it): `vesper conversations
index`, 4,498 turns, 12,666 chunks in 2,049 s (12,459 embedded, 207 reused); every chunk
local-only, 52 rated above NORMAL, integrity all zero. A past question: catch-up 424 ms (15
new turns), retrieval 96-154 ms on 12,666 chunks.

**Found on the way: the answer cache served answers built from the owner's own material in a
later session.** Its in-session rule kept a grounded answer and an answer using a remembered
fact out, but the next session's lookup (exact and semantic) treated both as ordinary model
answers: an answer from files could outlive the files, one using a fact could outlive the
fact's forgetting. `_TRUSTED` now excludes `plan_json.corpus`, `plan_json.past` and any
`decision_detail.facts.surfaced`; the three new test cases fail on the old code.

## 5. Mistakes made in Phase 5, and the guard each now has

| # | Mistake | Guard |
|---|---|---|
| 1 | Inherited from Phase 4: the "Jarvis" work and Revision 5 were dated 2026-10-04, a day after git's own commit times; the earlier pass had fixed only 2026-10-05 | Found by checking `date` and `git log --date=iso` before writing anything; fixed in 25 places (`a5f38a1`), keeping the two real week windows. The search is every date later than `date`, not one known-wrong value |
| 2 | The first baseline run used `pytest -x`, which would have stopped at the battery-only timing test and hidden every test after it | Stopped and re-run without `-x` before reading any number |
| 3 | A first draft of `set_local_only` used SQL `LIKE prefix_%`: `_` matches any character, so a sibling folder (`docs2`) would have been marked as inside `docs` | Caught on reading it back; paths are now compared with `Path.is_relative_to`, and a test checks the sibling case |
| 4 | An edit script carried a `\n` inside its anchor (in `indexer.py`) and its assertion refused it | The memory rule held: backslash edits go through the Edit tool; the script's other half had already written cleanly |
| 5 | Then the rule was broken outright: an edit script wiring grounded answers into `orchestrator.py` carried `"\\n"` in its replacement, and a real line break landed inside a string literal. Twice more the same evening, a documentation script held backslashes and its own assertion refused it before writing | The first caught by reading the result (the module would not compile), fixed with the Edit tool; the others stopped by the assertions. The rule stands without exception: **search an edit script for a backslash before running it**, and put anything with one through the Edit tool |
| 6 | `ruff --fix` rewrote the stopword string into a 1,055-character list on one line | Read after the fix; restored as a named text constant split at import. Read what an automatic fix changed before staging it |
| 7 | The slice's corpus followed HEAD, so two measurements ran on different trees and later documents (this handover) could leak the slice's answers into it | Found before comparing embedders; the slice now pins its commit (4.10), and each result names its tree |
| 8 | The live-exit timer first included the pause between questions it said it excluded | Read back before running: the time is taken before the pause |
| 9 | The reranker run was reported as 90 minutes old after one hour; the laptop had slept 5.5 hours on battery mid-run, which only `Get-Date` and the power log showed | Times are read from the clock and the event log, never estimated from the conversation; a sleep mid-measurement is said beside its numbers |
| 10 | The memory's relevance threshold was first written as 0.80 "measured on the facts slice" before the slice existed; measured, 0.80 surfaces nothing | The slice was written, measured and the number replaced (0.65) before any commit; a constant that claims a measurement is checked against one, the same as a cost model |
| 11 | `memory.remember`'s result carried `already: None` where its schema says integer, so every first fact failed the schema check | Caught by the request-path test; empty keys are left out |
| 12 | A `from dataclasses import replace` inside a new branch of `Executor._run_model` made `replace` local to the whole method, so every MODEL capability that did not read images failed (11 tests) | The full suite caught it before any commit; the module's own import is used. A local import never reuses a module-level name |
| 13 | Windows OCR was first described as taking ~150 ms; that was recognition inside PowerShell only | Measured end to end before writing it down: 1.8-2.1 s, almost all PowerShell starting. A latency is stated for the path a caller actually waits on |
| 14 | `WindowsDesktop.capture` first called GDI through the shared `windll` functions, whose default return type is a 32-bit int: a 64-bit handle could be cut short. It worked live, which proved nothing | Found on review before committing; each function is now declared with its types on a private `WinDLL`, and a failed handle raises instead of drawing into nothing |
| 15 | `ocr.disable()` first sent its setting file to the Recycle Bin, which a test calling it would have reached (tests never touch the real Recycle Bin) | Caught while writing the tests; the file is vesper's own one-line setting and is unlinked, with the reason on the line |
| 16 | The first live capture assumed a window in front; from a command run by this session there was none (`foreground()` returned None) | The capture is tested on the window the screen route itself would choose (`working_window`), the same path a request takes |
| 17 | Windows OCR's "1.8-2.1 s end to end" went into the deliverable 13 commit as an upper bound, measured while the Qwen3-Embedding run held the CPU; measured again with the CPU idle it is 315-502 ms | Corrected in 4.14, `CLAUDE.md` and the module docstring in the next commit. An upper bound is not the number: a latency is re-measured on an idle machine before it is the one quoted |
| 18 | Once more, an edit script carried a backslash (`\n` in a Python string, updating the exit numbers) | Its assertion matched and the result was read back byte for byte: correct, LF endings. The rule (mistake 5) stands; this row records that it was broken again, not that it was safe |
| 19 | And again, three times in the audit: `\"` escapes in two edit scripts (the index lock, the CLI), `\\d` in a third (Python warned), and a shell heredoc that turned a test's `\\nas` into `\nas` | Each read back: the code was right, the test data was not (the test caught it). From then on every backslash went through the Edit tool, without exception. Rows 4, 5, 18 and 19 are one habit; the guard is the tool, not attention |
| 20 | The audit's own fix to the walker (a repository's rules from its top down) made the slice index **0 chunks**: the slice's files sit in vesper's `data/`, which the repository ignores | Caught by measuring before committing; a source its repository ignores is not held to that repository's rules, with a test. A change to what is read is measured on the slice before it is trusted |
| 21 | The slice's cache key lacked the readers' version, so a chunker change would have been "measured" on the old chunks | Found when deciding how to measure the chunker change; the key carries `CHUNKER_VERSION` |
| 22 | A new test used this machine's real account path as test data | Caught by the repository's own rule test (`test_precommit_user_paths`); a placeholder (`someone`) is used |
| 23 | Minutes after writing "without exception" into row 19, an edit script carried `\"` escapes again (the session's conversations opener, then the CLAUDE.md bullet for this feature) | Read back: correct. Recorded because the rule failed again, not because harm came of it |
| 24 | The audit (4.16) read the answer cache's rules and did not see that its exclusion of grounded and remembered answers held only within a session | Found while making past-conversation answers uncacheable; the cache's own trust clause now excludes them, with tests that fail on the old code. An exclusion is checked where the data is read, not where it is written |
| 26 | `corpus.reindex`'s new conversations sync read the index's default path, so once the owner's real index existed a test running the reindex reached toward it (stopped only by conftest's `stored_key` guard) | Found by the peer session `vesper-09`; an autouse conftest guard (`never_the_owners_conversations`) gives every test a scratch path, as the voice and OCR settings already had. A new store gets its test guard in the same commit |
| 25 | The recall rule was first placed in `run_request` only; `vesper eval` and `vesper replay` call the router directly and would not have seen it | Moved into `decide_route(..., text)` before the golden entries were run |

## 6. Built, but waiting for data

| Thing | Waiting for |
|---|---|
| The calendar (4.11) | A calendar of the owner's exported as `.ics` and registered: none exists on this machine (searched 2026-10-04) |
| `corpus.nightly_reindex` | **Enabled at AUTO** (2026-10-04, the owner's word): runs at 07:00 while the prompt or the tray is open; a missed run is caught up once |
| OCR in use (4.14) | **On since 2026-10-04** (`vesper ocr enable windows`, the owner's yes); waits for a window with no named control |
| The library in use (4.9) | **A source since 2026-10-04** (the owner's yes): 1 file so far, indexed on every run |

## 7. Deliberately not built in Phase 5 (so far)

| Thing | Why |
|---|---|
| The trace history as a corpus source (plan section 18's table lists it) | It would make past conversations retrievable, which is the owner's **separate, deferred request for full conversation recall** (Phase 4 handover 4.17), not something to build around. Asked, not assumed (section 9a) |
| Downloads as a default source | Installers and one-off files; the owner chooses sources |
| `watchdog` or a Windows change-notification watcher | Phase 4's measured choice: polling, no duplicate events, nothing missed across sleep; the no-change scan is 50 ms |

## 8. Commands added in Phase 5

```powershell
.venv\Scripts\vesper.exe corpus                         # sources and totals (counts only)
.venv\Scripts\vesper.exe corpus preview FOLDER          # what indexing FOLDER would read; opens nothing
.venv\Scripts\vesper.exe corpus add FOLDER [--local-only]
.venv\Scripts\vesper.exe corpus exclude PATH            # never read; removes what was indexed from it
.venv\Scripts\vesper.exe corpus local-only PATH         # keep its text on this machine
.venv\Scripts\vesper.exe corpus remove PATH
.venv\Scripts\vesper.exe corpus index [--source FOLDER] # what changed; Ctrl+C keeps finished files
.venv\Scripts\vesper.exe corpus reset                   # the whole index to the Recycle Bin
.venv\Scripts\vesper.exe "reindex my files"             # corpus.reindex, the same incremental run
.venv\Scripts\vesper.exe corpus add --library           # what vesper fetched and drafted (4.9)
.venv\Scripts\vesper.exe calendar add FILE.ics          # a calendar to read (4.11); vesper calendar
.venv\Scripts\vesper.exe memory [forget N]              # what "remember that ..." kept (4.12)
.venv\Scripts\vesper.exe ocr [enable windows|disable]   # the screen fallback, off by default (4.14)
.venv\Scripts\vesper.exe eval --corpus [--embedder X] [--rerank] [--live]   # the corpus slice
.venv\Scripts\vesper.exe eval --facts                   # the facts slice
.venv\Scripts\vesper.exe "what did I decide about X" --offline   # answered here, nothing sent
```

## 9a. What only the owner can do next

1. **More folders, when you want them.** Your Documents folder (local-only) and the vesper
   repository's `documents/` and `src/` are indexed (section 3, 4.2). Add others with `vesper
   corpus preview <folder>` first (counts only; it opens no file), then `vesper corpus add`.
2. ~~Review the three unreviewed Phase 4 commits~~ **Reviewed and fixed** (section 4.15, the
   owner's go-ahead of 2026-10-04): they reach `main` with `phase-5`, with their fixes.
3. ~~Conversation recall~~ **Built** (4.17, the owner's yes of 2026-10-04): `vesper
   conversations index` once (done for you), then ask "what did I ask you about ...".
4. **A calendar** (4.11): the owner said yes, but **no `.ics` file exists on this machine**
   (searched 2026-10-04). Export yours (Google Calendar: Settings, Import and export, Export;
   Outlook: File, Save Calendar) and run `vesper calendar add FILE`; vesper only reads it.
5. ~~The library~~ **On** (4.9, 2026-10-04): a corpus source, synced on every index run.
6. ~~OCR~~ **On** (4.14, 2026-10-04): `vesper ocr` shows it; `vesper ocr disable` turns it off.
7. ~~The embedder~~ **Decided** (4.3, delegated to this session on 2026-10-04): the GPU route was
   measured and is not adopted; bge-small stays.
8. ~~The nightly reindex~~ **Enabled at AUTO** on the owner's explicit word (2026-10-04, after
   the refusal below). Before that: (decided by this session: AUTO is the right level, since
   `corpus.reindex` reads only the folders you added and writes only vesper's own index, while
   NOTIFY_ONLY would never update it and CONFIRM would need an approval every day). The session's
   permission system refused to set a trigger to AUTO without the promotion record, and that
   was not worked around. Your choice: `vesper triggers enable corpus.nightly_reindex` (it then
   climbs the ladder: `vesper triggers promote corpus.nightly_reindex` after 10 firings, twice),
   or allow a session to set it to AUTO directly. It fires while the prompt or the tray runs;
   a missed 07:00 is caught up once when either starts.

## 10. What the next session builds

Every Phase 5 deliverable is built or measured (section 1), the conversations are searchable
(4.17), and `phase-5` is merged into `main` (with every earlier branch). Next:

1. **Follow-up questions** (a peer session's finding, not built): a model answer is given only
   the current sentence, so "and in python?" after a question has nothing to follow. The fix is
   to pass the last few NORMAL turns of this conversation to the answer model; it changes every
   model answer's input (cost, and whether an answer may be cached), so it needs a measurement
   on the owner's own use before it ships.
2. **Re-measure the recall threshold** (`FOUND_DISTANCE`, fitted on 16 synthetic turns) on live
   rows: `decision_detail.past` keeps every distance.
3. Phase 6 (measurement) from `main`; it needs daily use (the Phase 2 window is judged on
   2026-10-12).

## 9. Starting a new session from this file

> You are continuing **vesper** Phase 5 on branch `phase-5` (Windows 11, Python 3.12, `.venv`).
> Read, in order: `documents/phase-5-state-of-the-build.md` (this file), `CLAUDE.md`, the
> `vesper-guardrails` skill, then `retrieval-corpus` (and the skill the routing table in
> `.claude/skills/README.md` names for the next step). Verify the baseline yourself (`pytest`,
> `ruff check .`, `vesper capabilities check`, `vesper triggers check`, `vesper eval`, golden
> set v24, 205 entries) before changing anything. Section 1's table says what is built; section
> 10 says what is next; section 9a is what only the owner can do: do not wait on it, but never
> index a real folder of the owner's, admit a local model, enable a trigger or build anything
> near the three requests Phase 4 handover 4.17 declined without the owner's yes. Check every
> date you write against `date`. Commit as `eswaroy <rangaeswar890@gmail.com>` with explicit
> paths only, never stage `capabilities_improvements.txt`, `cap's and their (commands)`,
> `run.txt`, `wakeupword/` or `documents/local-models-analysis.md` (local only), no
> `Co-Authored-By` trailer, and push `phase-5` after each deliverable.
