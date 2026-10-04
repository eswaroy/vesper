---
name: retrieval-corpus
description: The vesper personal corpus index and retrieval stack — source selection, incremental change detection, structure-aware chunking per file type, bge-small embedding into sqlite-vec plus FTS5, hybrid BM25 and dense retrieval with reciprocal rank fusion and cross-encoder reranking, retrieval-necessity gating, and additive-only context assembly with local_only enforcement. Load before writing anything under memory/corpus/, changing chunking or indexing, building or tuning retrieval, or assembling context for a model call.
---

# Personal corpus and retrieval

Retrieval is meaningless without something to retrieve from. **This is what makes the system personal rather than generic, and it is the one thing no API can replicate.**

Phase 5. Exit criterion: *"what did I decide about X in that project"* returns the right answer from your own files.

---

## 1. Sources

| Source | Notes |
|---|---|
| Documents folder | pdf, docx, xlsx, pptx, md, txt |
| Code repositories | **Respect `.gitignore`**; index by symbol, not by line |
| Notes | Obsidian vault, markdown directories |
| Trace history | Your own past requests and outputs |
| Screenshots | Via OCR |
| Bookmarks / saved articles | Optional |

Directories can be marked `never_index` or `local_only`. See `privacy-egress` — the flags are enforced at index time and again at context-assembly time.

---

## 2. Pipeline

```
file event or nightly scan
        |
  changed-file detection (mtime + content hash)
        |
  extract text (per-type tool)
        |
  structure-aware chunking
    markdown -> by heading
    code     -> by function/class (ast / libcst)
    pdf      -> by page, then by paragraph
    xlsx     -> by sheet + named range
        |
  embed (bge-small ONNX, batched, CPU)
        |
  store: sqlite-vec (dense) + FTS5 (BM25)
        |
  index manifest: path, hash, chunk count, indexed_at, sensitivity
```

**Change detection is mtime *and* content hash.** mtime alone re-indexes everything after a sync or a backup restore; hash alone is slow. Check mtime first, hash only when mtime moved.

```sql
CREATE TABLE corpus_chunks (
  id TEXT PRIMARY KEY, source_path TEXT, source_hash TEXT,
  chunk_index INTEGER, text TEXT, chunk_type TEXT,
  indexed_at REAL, sensitivity TEXT, local_only INTEGER
);
CREATE VIRTUAL TABLE corpus_vec USING vec0(chunk_id TEXT, embedding FLOAT[384]);
CREATE VIRTUAL TABLE corpus_fts USING fts5(chunk_id, text);
```

Deleting a source must delete its chunks from **all three** tables. An orphaned vector that still retrieves is a silent correctness bug and a privacy one.

---

## 3. Chunking — structure-aware, never fixed-size

Fixed 512-token windows split a function in half and merge two unrelated headings. Use the document's own structure:

| Type | Boundary | Notes |
|---|---|---|
| Markdown | Heading | Carry the heading path into the chunk text so the chunk is self-describing |
| Code | Function / class via `ast` or `libcst` | Include the signature and docstring; carry module path |
| PDF | Page, then paragraph | Keep the page number for citation resolution |
| XLSX | Sheet + named range | Include headers |
| Plain text | Paragraph, with a size cap | Fall back to sentence boundaries, never mid-word |

- Every chunk carries enough context to stand alone — a chunk reading "it depends on the caller" retrieves and helps nobody.
- Keep `source_path` and enough positional information (`chunk_index`, page) that a **citation resolves to a real span**. The groundedness verifier needs this (see `verifier-authoring`).
- Overlap is a blunt instrument; prefer carrying structural headers over overlapping windows.

---

## 4. Sizing — comfortable on this hardware

| Quantity | Estimate |
|---|---|
| 50,000 chunks x 384 dims x 4 bytes | ~77 MB |
| bge-small throughput, batched, CPU | 50-100 chunks/sec |
| Full cold index of 50k chunks | 10-15 minutes |
| Incremental nightly | Seconds |

Run the cold index once overnight. Batch the embedding calls — per-chunk calls are ten times slower for no reason.

---

## 5. Retrieval — hybrid, always

```
query
  |-- BM25 over FTS5      ---.
  |                          |--> reciprocal rank fusion --> top ~20
  '-- dense over sqlite-vec -'
                                        |
                          bge-reranker-base cross-encoder
                                        |
                                     top 5
```

- **Run both. Always.** BM25 alone beats dense alone more often than people expect — exact names, error strings, identifiers, rare tokens. That is precisely the vocabulary of a personal corpus.
- RRF needs no score normalisation and no tuning, which is why it is the right fusion method here.
- Rerank top-20 to top-5 with `bge-reranker-base` (~25ms).
- **Do not train your own reranker or embedding model.** Banned. Months of work to underperform off-the-shelf.

### Retrieval-necessity gating

A logistic-regression head on the query embedding, trained on ablation runs, decides whether retrieval helps at all. It skips retrieval on the majority of requests — which saves latency on the always-run path and, more importantly, stops irrelevant chunks from degrading answers.

Retrieval that hurts is a real and common outcome. Measure it by ablation, not by assumption.

---

## 6. Context assembly — additive only

The valuable operation is **adding what the API cannot know**: retrieved corpus chunks, your stated preferences, active project state, prior decisions on this topic, extracted constraints.

Hard rules:

- **Do not rewrite the user's words with a small model before sending to a frontier model.** It drops implicit context, commits to one interpretation, and invents requirements. Banned.
- When you must compress to fit a context limit, compression is **extractive** — cross-encoder sentence scoring plus budgeted greedy selection. Extractive compression **cannot hallucinate by construction**. That is the entire argument for it.
- **`local_only` enforcement happens here**, by reading the column on each chunk before it enters an off-machine prompt. Not by path prefix, not by convention. Dropped chunks are noted in the response.
- Include the citation handle with each chunk so the groundedness verifier can resolve it.
- Order matters for prompt caching: stable prefix (system prompt, catalogue) first, variable context last. See `model-tiering`.

---

## 7. Guardrails

- Respect `.gitignore`, `never_index`, `local_only`
- mtime + hash change detection, never mtime alone
- Structure-aware chunking; never fixed-size windows
- Chunks self-describing and citable to a real span
- Deleting a source removes it from `corpus_chunks`, `corpus_vec` and `corpus_fts`
- Hybrid BM25 + dense + RRF + rerank — never dense alone
- Never train a custom embedder, tokenizer or reranker
- Additive context only; no small-model rewriting before a frontier call
- Compression is extractive
- `local_only` enforced at assembly by column read
- Retrieval necessity measured by ablation before being assumed
- Batch embedding work; keep it off the request thread

## 8. As built (Phase 5, deliverable 1, 2026-10-03)

- **Code:** `memory/corpus/store.py`, `sources.py`, `chunkers.py`, `indexer.py`; `cli/corpus.py`
  (`vesper corpus preview|add|exclude|local-only|remove|index|reset`); `corpus.reindex` (TOOL, in
  process); `verify/checks/corpus.py`. Handover: `documents/phase-5-state-of-the-build.md` 4.1.
- **Store:** `data/corpus/corpus.sqlite`, its own file, **encrypted with the trace store's key
  whenever the trace store is**. The section 2 schema, with an explicit `chunk_no INTEGER
  PRIMARY KEY` shared by `corpus_chunks`, `corpus_fts` (FTS5, external content, porter) and
  `corpus_vec` (vec0, cosine, rowid = `chunk_no`): an implicit rowid can be renumbered by VACUUM.
  One trigger deletes from all three; editing a chunk's text in place is refused.
- **Before storing**, every chunk passes the egress gate: its sensitivity is a column, CRITICAL
  values are masked and secrets redacted (the trace store's rule). `local_only` is a column set
  from the source entries and updated at once when they change.
- **Sizing on this machine, measured (supersedes section 4's estimate):** bge-small embeds
  **10.7 chunks/s** of up to 1,500 characters (3,682 chunks, 352.6 s, AC power): 50,000 chunks is
  about 78 minutes. An unchanged run is 50 ms (the stat walk); one edited file ~120 ms.
- **Not a source without the owner's decision:** the trace history (it would answer the deferred
  conversation-recall request, Phase 4 handover 4.17).
- **Retrieval as built:** BM25 + dense, RRF k = 60, no reranker (Qwen3-Reranker-0.6B measured:
  +12.9 points recall@1 but a median 186 s per question on this CPU; not admitted). Slice v1
  (`vesper eval --corpus`): hybrid recall@5 90.3%, recall@1 48.4%.
- **Context assembly as built** (`memory/corpus/context.py`, prompt `ground-1`): the person's words
  untouched in their own message; excerpts numbered with citations; over budget, whole excerpts
  dropped; `may_leave` = not `local_only` and sensitivity NORMAL, read from the columns; every
  `[n]` checked against the excerpts given before anything is shown.
- **Retrieval necessity as built** (`core/grounded.needed`): a measured rule over the retrieval's
  own distances plus an own-work cue, not an LR head (31 positives cannot train one). Fitted on
  slice v1 without a held-out set: re-measure on live rows (`decision_detail.corpus`).
- **Screenshots via OCR: not built.** Phase 5's OCR (deliverable 13, `core/ocr.py`, Windows' own
  engine, off until the owner enables it) serves only the screen route's fallback, reply-only.
  Reading screenshots or scanned PDFs into the corpus with it is a separate decision with its own
  measurement (handover 4.14).
- **Local embedders, measured on the pinned slice (deliverable 3, handover 4.3), not admitted:**
  hybrid recall@1 / @5: bge-small 48.4% / 90.3%, EmbeddingGemma-300M 51.6% / 93.5%,
  Qwen3-Embedding-0.6B 64.5% / 96.8%. On this CPU Qwen costs 349 ms a question and 2-3 h to
  rebuild the owner's index. Switching needs a faster route (GGUF on the GPU), a re-run of the
  slice, the necessity gate refitted (its distances are bge-small's) and the owner's yes.
- **Measured and decided (2026-10-04):** Qwen3-Embedding's GPU route (llama.cpp, Q8_0 GGUF) runs
  56-59 ms a question and cannot share the 2 GB card with the local model: not adopted. BGE's
  query instruction made dense retrieval worse on the slice: not used.
- **Walker rules added by the audit (handover 4.16):** inside a git work tree, git's own rules from
  the repository's top (`.git/info/exclude` included), never a repository at or above home, never
  when the repository ignores the source itself; hidden/system files and junctions are not read;
  long code is split between lines (`CHUNKER_VERSION` 3); one index run at a time (`index_lock`).
- **Past conversations (2026-10-04, handover 4.17):** a separate index of the same schema
  (`memory/corpus/conversations.py`), every chunk `local_only`, read only by the local model and
  only for a `recall_request` (`core/past.py`); never mixed into the files' index, so file
  questions and their gate are unaffected. The answer cache never serves an answer built from
  the corpus, the past or a remembered fact (`plan_json.corpus` / `.past`, `facts.surfaced`).
