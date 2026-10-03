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
own files. **Met (section 4b)**: live on the owner's real index, and measured on the slice: 23 of
31 questions answered from the files with verified citations, 20 citing an excerpt that answers.

| # | Deliverable (plan section 36, Phase 5, with Revision 5) | Status |
|---|---|---|
| 1 | Personal corpus indexer: sources, structure-aware chunking, incremental (mtime + hash), the watcher | **done** (section 4.1) |
| 2 | Cold index run, measured | **done** (section 4.2): the owner's approved folders, 4,174 chunks |
| 3 | Local embeddings for the corpus (EmbeddingGemma-300M, Qwen3-Embedding-0.6B vs bge-small) | not started |
| 4 | Hybrid retrieval: FTS5 BM25 + sqlite-vec dense, RRF | **done** (section 4.4): recall@5 90.3% on the corpus slice |
| 5 | Reranking (Qwen3-Reranker-0.6B; latency first) | **measured, not admitted** (section 4.5): +12.9 points recall@1, but a median 186 s per question on this CPU |
| 6 | Context assembly: additive only, `local_only` by column read | **done** (section 4.6) |
| 7 | Retrieval-necessity classifier (ablation) | **done as a measured rule** (section 4.7): 23/31 file questions through, 3/51 general ones |
| 8 | Offline mode | **done** (section 4.8) |
| 9 | Taught papers and the owner's own writing in the corpus | not started |
| 10 | Calendar, read-only *(rev 5)* | not started |
| 11 | A small facts-and-preferences memory *(rev 5)* | not started |
| 12 | Passive image Q&A *(rev 5)* | not started |
| 13 | OCR as a screen-reading fallback *(rev 5)* | not started |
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

## 5. Mistakes made in Phase 5, and the guard each now has

| # | Mistake | Guard |
|---|---|---|
| 1 | Inherited from Phase 4: the "Jarvis" work and Revision 5 were dated 2026-10-04, a day after git's own commit times; the earlier pass had fixed only 2026-10-05 | Found by checking `date` and `git log --date=iso` before writing anything; fixed in 25 places (`a5f38a1`), keeping the two real week windows. The search is every date later than `date`, not one known-wrong value |
| 2 | The first baseline run used `pytest -x`, which would have stopped at the battery-only timing test and hidden every test after it | Stopped and re-run without `-x` before reading any number |
| 3 | A first draft of `set_local_only` used SQL `LIKE prefix_%`: `_` matches any character, so a sibling folder (`docs2`) would have been marked as inside `docs` | Caught on reading it back; paths are now compared with `Path.is_relative_to`, and a test checks the sibling case |
| 4 | An edit script carried a `\n` inside its anchor (in `indexer.py`) and its assertion refused it | The memory rule held: backslash edits go through the Edit tool; the script's other half had already written cleanly |
| 5 | Then the rule was broken outright: an edit script wiring grounded answers into `orchestrator.py` carried `"\\n"` in its replacement, and a real line break landed inside a string literal. Twice more the same evening, a documentation script held backslashes and its own assertion refused it before writing | The first caught by reading the result (the module would not compile), fixed with the Edit tool; the others stopped by the assertions. The rule stands without exception: **search an edit script for a backslash before running it**, and put anything with one through the Edit tool |
| 6 | `ruff --fix` rewrote the stopword string into a 1,055-character list on one line | Read after the fix; restored as a named text constant split at import. Read what an automatic fix changed before staging it |

## 6. Built, but waiting for data

| Thing | Waiting for |
|---|---|
| The corpus on the owner's own files | The owner's yes on which folders (section 9a item 1) |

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
```

## 9a. What only the owner can do next

1. **Which folders to index first.** Nothing of yours has been read. Run `vesper corpus preview
   <folder>` on candidates (counts by type, skip reasons, size; it opens no file), then tell this
   session which to add, and which (if any) should be `--local-only` (searched here, never sent
   to a hosted model). The plan's starting list (section 18): your documents folder, your code
   projects, and a notes folder.
2. **Review the three unreviewed Phase 4 commits** (`1b67fa1`, `bfa8bc7`, `88f8801`, section 1):
   they will reach `main` with `phase-5`.
3. **Conversation recall** (Phase 4 handover 4.17): whether past requests and answers should
   ever be searchable is still your open decision; this phase does not index the trace history.

## 10. What the next session builds

Deliverable 3 (EmbeddingGemma-300M and Qwen3-Embedding-0.6B against bge-small on the slice:
`vesper eval --corpus --embedder embeddinggemma`), then 9 (taught papers and the owner's own
writing), then the four rev-5 items (calendar read-only, the facts-and-preferences memory,
passive image Q&A, OCR as a screen-reading fallback).

## 9. Starting a new session from this file

> You are continuing **vesper** Phase 5 on branch `phase-5` (Windows 11, Python 3.12, `.venv`).
> Read, in order: `documents/phase-5-state-of-the-build.md` (this file), `CLAUDE.md`, the
> `vesper-guardrails` skill, then `retrieval-corpus` (and the skill the routing table in
> `.claude/skills/README.md` names for the next step). Verify the baseline yourself (`pytest`,
> `ruff check .`, `vesper capabilities check`, `vesper triggers check`, `vesper eval`, golden
> set v21, 191 entries) before changing anything. Section 1's table says what is built; section
> 10 says what is next; section 9a is what only the owner can do: do not wait on it, but never
> index a real folder of the owner's, admit a local model, enable a trigger or build anything
> near the three requests Phase 4 handover 4.17 declined without the owner's yes. Check every
> date you write against `date`. Commit as `eswaroy <rangaeswar890@gmail.com>` with explicit
> paths only, never stage `capabilities_improvements.txt`, `cap's and their (commands)`,
> `run.txt`, `wakeupword/` or `documents/local-models-analysis.md` (local only), no
> `Co-Authored-By` trailer, and push `phase-5` after each deliverable.
