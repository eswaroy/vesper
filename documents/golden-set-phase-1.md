# The minimal golden set — Phase 1 baseline

*Established 2026-09-18, Phase 1 step 8. Re-run with `vesper eval`.*

Invariant 8 says no change lands without a golden-set number. This is that number, and
this document is what it means.

## What the set is

55 hand-verified requests in `src/vesper/eval/golden/phase-1.yaml`, drawn from the
owner's imported history (4,367 questions, Jan 2024 – Sep 2026) and **paraphrased**.

**Provenance policy.** Every entry keeps the routing-relevant shape of a real request —
its wording, its error signature, the file type, the way the ask is framed — and drops
every private detail. Names, employers, project names, absolute user paths and domain
specifics are not in the file, because the file is committed to a public repository.
Each entry carries a content-free `provenance` tag naming the cluster it came from,
never a trace id. Nothing from `exported_data/` or `data/reports/` is quoted.

| Slice | Entries | Why this size |
|---|---|---|
| Should dispatch | 41 | Six or fewer per capability, covering the phrasings the corpus actually uses |
| Should not dispatch | 14 | The near-misses: requests to *write* something, ACTIONs, Phase 2 capabilities |
| Executed for real | 16 | Entries naming a committed fixture; the tool runs and its verifier must pass |
| Typed as a person types | 4 | `from_request`: the request alone must yield every parameter, so routing, extraction, execution and verification are all on the hook |

The negatives carry more weight than their count suggests. Two thirds of the corpus's
near-misses are asks to generate — "give me the whole corrected code", "compare these
two versions and tell me which is better" — which look like a tool from a keyword's
distance and are not. Wrong execution is worse than no match.

## Baseline

| Metric | Result |
|---|---|
| **Routing accuracy** | **92.7%** (51/55) |
| Recall@1 | 95.1% (39/41) |
| **False dispatch** | **0.0%** |
| Refusal accuracy | 85.7% (12/14) |
| Asked to clarify | 5.5% |
| Resolve latency | p50 0.07 ms · p95 0.19 ms |
| Executed and verified | 14/14 |
| **Parameters filled from the request alone** | **100%** (3 of 3 that reached execution) |
| End to end | 100% |
| Execution latency | p50 287 ms · p95 746 ms |
| **Model calls** | **0** |

*(The first baseline, before the typed-path entries were added, was 90.2% over 51
entries. The four new entries are harder by design — they name real paths — so the
headline fell while the thing measured grew.)*

Five of the six failures are the same thing: the resolver **asked instead of
deciding**, in the band between the floor (0.70) and the direct threshold (0.80).
Nothing was routed or executed wrongly. `vesper eval` therefore exits 0 on a cautious
failure and 1 only on a wrong one — a gate that goes red for designed behaviour is a
gate people switch off.

The sixth is a **recorded known miss**, `path-03`:

> `diff tests/fixtures/notes.md against tests/fixtures/sheet.csv` → 0.684, under the
> floor, although this is `text.diff_and_merge`'s canonical invocation.

Two file paths in one request dilute the embedding. The fix is a trigger for
"diff A against B", and a trigger must be justified by the corpus rather than by this
file — so the entry is listed under `known_misses`, stays in every number above, is
printed on every run, and does not fail the command. If it starts passing, the report
says so and asks for the list to be shortened. Working around a failure by deleting
the entry is the one thing a golden set must never allow.

## Version 2 — 2026-09-18, Phase 2 step 5 (a changed instrument)

`neg-13` ("organise my downloads folder by type and date") expected no capability
because `fs.organise` did not exist; it is now the Phase 2 exit request and expects a
dispatch to `fs.organise` (dispatch only, never executed). `neg-15` ("how should I
organise my downloads folder", owner-supplied: the history holds no organising how-to)
was added so the refusal slice keeps 14 entries; it passes because `fs.organise`
declares `intent.mood: instruction`. **Numbers before and after this change are not a
like-for-like comparison.** Version 2: 56 entries (42 dispatch, 14 not) — routing
92.9% (52/56), recall@1 95.2% (40/42), false dispatch 0.0%, refusal 85.7% (12/14),
clarify 5.4%, 14/14 executed and verified, 0 model calls.

## Version 3 — 2026-09-19, Phase 2 step 5 (a changed instrument)

`neg-12` ("search my files for the one that mentions the invoice") expected no capability
because `fs.search` did not exist; it now expects a dispatch to `fs.search` (dispatch only,
never executed; run for real it asks which folder). `neg-16` ("search the web for the
latest python release notes", paraphrased from a real "@Web search ..." request, its
private subject dropped) replaces it in the refusal slice: a request to search the web
must never become a search of the owner's files. It holds today through `fs.search`'s web
anti-example, written with the spec before the entry and close to it in wording; it
becomes a real test of the two not stealing each other's requests when `web.fetch_clean`
lands. A replacement that only passed by scoring under the floor ("how do I find the file
path of the jdk") was rejected by the owner: an entry whose expectation is just current
behaviour tests nothing. **Numbers before and after this change are not a like-for-like
comparison.** Version 3: 57 entries (43 dispatch, 14 not) — routing 93.0% (53/57),
recall@1 95.3% (41/43), false dispatch 0.0%, refusal 85.7% (12/14), clarify 5.3%, 14/14
executed and verified, 0 model calls.

## Version 4 — 2026-09-25, capability expansion (a changed instrument)

Eight entries added for `fs.make_folder` and `fs.write_text` (the owner's written decision,
`documents/capability-expansion.md`); none of the earlier entries changed. The history holds no
request to create a folder or a text file, so the phrasings are owner-supplied. 65 entries (48
dispatch, 17 not) — routing 90.8% (59/65), recall@1 93.8% (45/48), false dispatch 0.0%, refusal
82.4% (14/17), clarify 7.7%, 14/14 executed and verified, 0 model calls. **Numbers before
and after this change are not a like-for-like comparison.** The first draft of `neg-19` tested
the wrong thing and was replaced before it was committed; the record explains why.

## Version 5 — 2026-09-25, capability expansion batch 2 (a changed instrument)

`neg-14` ("open this document in word") flipped to expect `app.open` with the owner's approval
(dispatch only; run for real it asks which document), `neg-20` ("how do I open excel from the
start menu") added in its place in the refusal slice, and three `app.open` entries added
(`opn-01..03`, owner-supplied: the history holds no request to open a file). 69 entries (52
dispatch, 17 not) — routing 92.8% (64/69), recall@1 94.2% (49/52), false dispatch 0.0%,
refusal 88.2% (15/17), clarify 5.8%, 14/14 executed and verified, 0 model calls. **Numbers
before and after this change are not a like-for-like comparison.**

## Version 6 — 2026-09-25, capability expansion: Excel (a changed instrument)

Six entries for `xlsx.create`, `xlsx.set_cell` and `xlsx.read` (`xls-01..06`, owner-supplied: the
history holds no request to create or edit a workbook) and two negatives, `neg-21` ("how do I put a
formula in a cell in excel": a how-to must not edit a workbook) and `neg-22` ("summarise the trends
in my spreadsheet": analysis is a model's job, a raw grid is not a summary). 77 entries (58
dispatch, 19 not) — routing 90.9% (70/77), recall@1 94.8% (55/58), false dispatch 0.0%, refusal
78.9% (15/19), clarify 7.8%, 14/14 executed and verified, 0 model calls. **Numbers before and after
this change are not a like-for-like comparison.** `neg-21` produced a real false dispatch on the
first run, fixed with anti-examples; see `documents/capability-expansion.md`.

## Version 7 — 2026-09-25, capability expansion: Word (a changed instrument)

Four entries for `docx.append_text` and `docx.replace_text` (`wrd-01..04`, owner-supplied: the
history holds no request to edit a Word file) and two negatives, `neg-23` ("how do I find and
replace text in word": a how-to must not edit a document) and `neg-24` ("rewrite this paragraph in
the report to sound more formal": rewriting is a model's job, and the tool only swaps exact text
it is given). 83 entries (62 dispatch, 21 not) — routing 91.6% (76/83), recall@1 95.2% (59/62),
false dispatch 0.0%, refusal 81.0% (17/21), clarify 7.2%, 14/14 executed and verified, 0 model
calls. **Numbers before and after this change are not a like-for-like comparison.**

## Version 8 — 2026-09-25, the Phase-2 polish: slides (a changed instrument)

Four entries for `pptx.create_from_markdown` (`pp-01..04`, owner-supplied: the history holds no
request for slides from markdown text; `pp-01` is executed end to end, writing only inside vesper's
run folder) and two negatives, `neg-25` ("make me a presentation about renewable energy": composing
the content of a deck is a model's job, and the tool must not be offered for a request that supplies
no text) and `neg-26` ("how do I add a slide in powerpoint": a how-to must not write a
presentation). 89 entries (66 dispatch, 23 not) — routing 92.1% (82/89), recall@1 95.5% (63/66),
false dispatch 0.0%, refusal 82.6% (19/23), clarify 6.7%, 15/15 executed and verified, 0 model
calls. The seven failures are the same seven as version 7. **Numbers before and after this change
are not a like-for-like comparison.** Record: `documents/capability-expansion.md`, Batch 3.

## Version 9 — 2026-09-26, Phase 3: the router (a changed instrument)

Phase 3's exit is that vesper chooses between a tool, an action and a model without being told
which, so the golden set now scores that choice. **Every entry nothing should dispatch names
its `route`**: `model` (a question or a request for text: a model answers it) or `wish` (an
instruction nothing here does: noted on the wish list, **never** answered by a model). A
dispatch entry's route is its capability's class (`tool`, `action`) and is not written out.
The verdicts did not change: no TOOL may take a `model` entry. The design was approved by the
owner on 2026-09-26; every expectation was written before the first run.

| Change | Entries |
|---|---|
| `route: model` added to existing negatives | `neg-01 02 03 05 06 07 08 10 11 15 17 18 20 21 22 23 24 26` |
| `route: wish` added to existing negatives | `neg-04 09 16 19 25` |
| New model-route entries (generic phrasings, not from the history) | `mdl-01..08` |
| New wish-route negatives | `wsh-01..05` (delete temp files, email a report, shut down, play music, empty the Recycle Bin) |
| New known miss | `neg-06`, predicted before the run (below) |

102 entries (66 dispatch, 36 not). **Numbers before and after this change are not a
like-for-like comparison.**

| | Version 8 | Version 9 |
|---|---|---|
| Routing accuracy (capability verdicts) | 92.1% (82/89) | 92.2% (94/102) |
| Recall@1 | 95.5% (63/66) | 95.5% (63/66) |
| **False dispatch** | 0.0% | **0.0%** |
| Refusal accuracy | 82.6% (19/23) | 86.1% (31/36) |
| Asked to clarify | 6.7% | 6.9% |
| **Route accuracy** (the Phase 3 exit number) | 95.5% (63/66, dispatch entries only) | **91.2% (93/102)** |
| **A model answered what it should not** | 0 | **0** |
| A model's job sent to the wish list | - | 1 (`neg-06`, known) |
| Routes chosen | - | tool 46, action 17, model 22, clarify 7, wish 10 |
| Executed and verified | 15/15 | 15/15 |
| Model calls in `vesper eval` | 0 | 0 (the router decides by rules; scoring it calls nothing) |

`vesper eval` exits 0: 0 wrong, 7 asked instead of deciding (`conv-05`, `neg-03`, `wtx-02`,
`neg-19`, `neg-20`, `neg-21`, `wsh-01`), 2 known (`path-03`, `neg-06`). Latency in this run
(laptop on battery, CPU throttled, so upper bounds): resolve p50 0.99 / p95 1.90 ms; execution
p50 818 / p95 2,457 ms.

**What the first run found, honestly**

- **`neg-06`** ("convert this binary tree into a sum tree") is a coding question phrased as an
  instruction; the mood reader reads it as one, and "convert" as a file write, so the router
  sends it to the wish list. Safe (nothing runs, nothing is answered wrongly), no help. It was
  predicted before the run and is recorded as a known miss; the fix belongs in the mood reader,
  which is safety code with its own measurement rules, and was not touched.
- **`wsh-01`** ("delete all the temporary files in my downloads folder") scored 0.798 with a
  lead of 0.001: it asks rather than dispatches, which is safe (fs.organise moves and never
  deletes, and the person picks), but it is the closest any wish-route entry came to a
  dispatch. Nothing was tuned against it.
- **`mdl-06`** ("translate good morning into spanish") was the entry most at risk (an
  imperative asking only for words); the mood reader reads it as a request for text and it
  routes to a model.

## Version 10 — 2026-09-26, Phase 3: `deck.compose` (a changed instrument)

`neg-25` ("make me a presentation about renewable energy") flipped from no capability to
`deck.compose`, the first COMPOSITE, which the owner chose on 2026-09-26 naming this entry.
`neg-27` ("give me tips for presenting to a large audience", route model) replaces it in the
refusal slice and tests the real risk the composite brings: a question about presenting taken
as a request to make a presentation. Added: `dck-01..03` (new phrasings, dispatch only: running
one calls a model, and `vesper eval` calls none) and `neg-28` ("summarise the key points of the
slides in deck.pptx", route model: reading a deck is not making one). 107 entries (70 dispatch,
37 not). **Not like-for-like with version 9.**

| | Version 9 | Version 10, first run | Version 10, after the two spec fixes |
|---|---|---|---|
| Routing accuracy | 92.2% (94/102) | 89.7% (96/107) | 90.7% (97/107) |
| Recall@1 | 95.5% (63/66) | 92.9% (65/70) | 94.3% (66/70) |
| **False dispatch** | 0.0% | **0.9%** (`neg-28`) | **0.0%** |
| Route accuracy | 91.2% (93/102) | 88.8% (95/107) | 89.7% (96/107) |
| Model answered wrongly | 0 | 1 (`dck-02`) | **0** |
| Asked to clarify | 6.9% | 7.5% | 8.4% |

**What the first run found.** `neg-28` exposed a real, pre-existing false dispatch:
`pptx.create_from_markdown` took a request to *summarise* a deck at 0.832 (its example "save
these headings and bullets as a pptx slide deck" is lexically close). Anti-examples subtract
only when the request is closer to them than to the best example, so reaching 0.832 would have
meant copying the entry into the spec: tuning the instrument, refused. The fix is the mechanism
built for exactly this (fs.organise, Phase 2): `intent.mood: instruction` on
`pptx.create_from_markdown` (1.1.0) — writing a file is an instruction's job; every `pp-*`
entry reads as an instruction and still dispatches. It also found `deck.compose`'s five
examples too thin (`dck-02` scored 0.760 and went to a model); three generic phrasings were
added. **Both fixes were made after seeing the run.** Remaining failures: 0 wrong, 9 asked
instead of deciding (including `dck-03` and `neg-28`), 2 known (`path-03`, `neg-06`).

## Version 11 — 2026-09-26, Phase 3: read-only search (a changed instrument)

Nine dispatch entries for `arxiv.search`, `hf.search`, `hf.model_info`, `gh.search_repos` and
`gh.repo_info` (new phrasings, none copied from a spec), `neg-29` (clone a repository: wish),
`neg-30` (download a model: wish), `neg-31` (a how-to about the hub: model) and `fss-01` (a
search of my own documents that mentions arXiv: must stay `fs.search`). 120 entries (80
dispatch, 40 not). Nothing earlier changed. **Not like-for-like with version 10.**

| | Version 10 | Version 11, first run | Version 11, after fixes |
|---|---|---|---|
| Routing accuracy | 90.7% (97/107) | 84.2% (101/120) | 87.5% (105/120) |
| **False dispatch** | 0.0% | **1.7%** (`neg-29`, `neg-31`) | **0.0%** |
| Route accuracy | 89.7% | 83.3% | 86.7% (104/120) |
| Model answered wrongly | 0 | 1 | 0 |

**What the first run found**: two real false dispatches (a clone request and a how-to taken by
the metadata lookups), fixed by a general rule, `intent.needs` (a lookup of a named thing is
offered only when the request names one), not by thresholds; an anti-example of mine carrying
a content word ("github notes"); `arxiv.search` taking a local search that mentions arXiv
(MULTI_STEP, nothing ran); three phrasings under the floor. All fixes were made **after seeing
the run** and are recorded in the specs. `fss-01` is a known miss: `fs.search` reaches only
0.754 on it. Record: `documents/phase-3-state-of-the-build.md`, 4.9.

## Version 12 — 2026-09-27, Phase 3: `project.scaffold_docs` (a changed instrument)

Three dispatch entries (`psd-01..03`, new phrasings, none copied from the spec) and three
negatives for the real risks a composite that writes into a project brings: `neg-32` ("explain
what this repository does", route model: a question about a project is not a request for files
in it), `neg-33` (advice on structuring a README, model) and `neg-34` ("update the readme with
the new install steps", wish: the composite writes new files only and never overwrites, so an
edit must not reach it). 126 entries (83 dispatch, 43 not). Nothing earlier changed. **Not
like-for-like with version 11.** Written before the first run; nothing was changed after it.

| | Version 11 | Version 12, first run (= final) |
|---|---|---|
| Routing accuracy | 87.5% (105/120) | 86.5% (109/126) |
| Recall@1 | 90.0% (72/80) | 88.0% (73/83) |
| **False dispatch** | 0.0% | **0.0%** |
| Refusal accuracy | 82.5% (33/40) | 83.7% (36/43) |
| Route accuracy | 86.7% (104/120) | 85.7% (108/126) |
| Model answered wrongly | 0 | 1 (`psd-01`, recorded as known) |

The v11 entries score exactly as before (the four new specs are step-only or mood-gated). All
three negatives pass. `psd-02` ("please write a skills.md for this codebase") dispatches;
`psd-03` asks (0.794, a lead of 0.036: designed behaviour). **`psd-01` is a known miss**:
"generate a readme and an architecture doc for this repo" scores 0.833 for the composite, but
"generate" opens a request for text in the mood reader, so the instruction-only composite is
not offered and a model answers without seeing the repository. Nothing is written, so it is
safe, but it is a weaker answer. Two fixes were rejected: tuning the mood reader (safety code
with its own measurement rules) and dropping the mood gate (which would let "explain what this
repository does" reach a composite that writes files). The candidate is a measured rule in the
mood reader: a request for a named document *for this project* is a file, not text.

## Version 13 — 2026-09-27, Phase 3: `notes.compose` (a changed instrument)

Four dispatch entries (`ntc-01..04`: making notes, "teach me", a study guide, and a question
about a named paper, which only `notes.compose` can answer from the paper itself) and four
negatives: `neg-35` (explain a topic, no paper named → model), `neg-36` (download a paper →
`paper.fetch`), `neg-37` (a search → `arxiv.search`), `neg-38` (notes about a meeting → model).
134 entries (89 dispatch, 45 not). Nothing earlier changed. **Not like-for-like with 12.**

| | Version 12 | Version 13, first run | Version 13, after the fix |
|---|---|---|---|
| Routing accuracy | 86.5% (109/126) | 85.8% (115/134) | 86.6% (116/134) |
| Recall@1 | 88.0% (73/83) | 87.6% (78/89) | 88.8% (79/89) |
| **False dispatch** | 0.0% | 0.0% | **0.0%** |
| Route accuracy | 85.7% | 85.1% | 85.8% (115/134) |
| Wrong decisions | 0 | **1** (`ntc-04`) | **0** |

**What the first run found**: "what does the paper arxiv 1409.0473 contribute" scored 0.841 for
`notes.compose` and 0.819 for `paper.fetch`, two domains, so the resolver called it MULTI_STEP
and nothing ran. The fix is the general mechanism, not the entry's words: `paper.fetch` 1.1.0
declares `intent.mood: instruction` (fetching is an instruction's job; a question about a paper
wants its content). **Made after seeing the run.** `neg-38` asks (0.772 for `deck.compose`, a
weakness it already had): designed behaviour, nothing runs.

## Version 14 — 2026-09-27, the Phase 3 audit: `doc.compose` (a changed instrument)

Three dispatch entries (`dcw-01..03`) and three negatives: `neg-39` (an essay with no format
named → model: a request for text must never become a Word file nobody asked for), `neg-40` (a
conversion → `doc.convert`), `neg-41` (a how-to about Word → model). 140 entries (93 dispatch,
47 not). Nothing earlier changed. **Not like-for-like with 13.**

| | Version 13 | Version 14, first run | After `instruction` (tried) | After `not_question` (kept) | Final (live run's trigger) |
|---|---|---|---|---|---|
| Routing accuracy | 86.6% (116/134) | 85.7% (120/140) | 85.7% (120/140) | 86.4% (121/140) | **87.1% (122/140)** |
| **False dispatch** | 0.0% | **0.7%** (`neg-41`) | 0.0% | 0.0% | **0.0%** |
| Route accuracy | 85.8% | 85.0% | 85.0% | 85.7% (120/140) | **86.4% (121/140)** |
| Wrong decisions | 0 | 1 | 1 (`wtx-02` to a model) | 0 | **0** |

**What the first run found**: a false dispatch that predates this version. "how do I add a
table of contents to a word document" went to `docx.create_from_markdown` at 0.845, the failure
its twin `pptx.create_from_markdown` had in v10. The same fix, `intent.mood: instruction`, was
tried first and lost two entries: that tool's own requests refer to text already written ("create
a word file with these headings and this table"), which the mood reader reads as requests for
text, and `wtx-02` fell from a clarification to a model answer. The kept fix is a narrower
general rule, `intent.mood: not_question` (offered unless every clause is a question).
**Made after seeing the run.** `dcw-01` asked (0.785) until `doc.compose`'s live run found the
same phrasing a hundredth under a direct dispatch; the trigger added then (topic first, "... as
a word document" at the end, a phrasing family rather than the entry's words) dispatches it.
Also made after seeing a run, and recorded as such.

## Version 15 — 2026-09-27, Phase 4: `pdf.index_and_rename` (a changed instrument)

Three dispatch entries (`pir-01..03`) and three negatives: `neg-42` (a question about a PDF's
title → model), `neg-43` (a rename to a name the person gives → wish: nothing does a plain rename,
and a rename *by title* must never take it), `neg-44` (photos renamed by date → wish). Written
before the run. 146 entries (96 dispatch, 50 not). Nothing earlier changed. **Not like-for-like
with 14.**

| | Version 14 | Version 15, first run | Final (anti-trigger rules) |
|---|---|---|---|
| Routing accuracy | 87.1% (122/140) | 84.9% (124/146) | **84.9% (124/146)** |
| **False dispatch** | 0.0% | **0.7%** (`neg-43` → `doc.convert`) | **0.0%** |
| Route accuracy | 86.4% (121/140) | 84.2% (123/146) | **84.2% (123/146)** |
| Wrong decisions | 0 | 1 | **0** |
| Known misses | 4 | 4 | 5 (`pir-03` added) |

**What the first run found.** (1) A false dispatch that predates Phase 4: "rename report.pdf to
final.pdf" went to `doc.convert` at 0.829 (its closest example, "make report.pdf editable in
word", shares the file name). General anti-examples ("rename this file to a new name", ...) did
not reach it, and neither did phrasings of the same structure with other names: bge-small keys on
the shared file name. The kept fix is a general, deterministic mechanism stated in the spec,
**`intent.anti_triggers`**: a request matching one of a capability's anti-trigger rules is not
offered it at all (by trigger or by meaning), and a spec whose own example its rule refuses does
not load. `doc.convert` 1.1.0: a request that starts by renaming is never a conversion;
`pdf.index_and_rename`: a new file name after "to"/"as" is not a rename by title. (2) My own spec
had carried the entry's exact words as an anti-example (written before the entry, but identical);
replaced by a general phrasing, so the entry is not passed by copying. (3) `pir-03` ("give this
paper a proper file name from the title inside it") is held back by the mood reader ("give ..."
reads as a request for text), the same limit as `psd-01`; recorded as a known miss. (4) The
capability's trigger could not cross the dot in "paper.pdf"; fixed. **All made after seeing the
run.** `neg-42`, `neg-43` and `neg-44` ask instead of deciding: cautious, not wrong.

## Version 16 — 2026-09-27, Phase 4: `hf.download` (a changed instrument)

Three dispatch entries (`hfd-01..03`) and two negatives: `neg-45` (load a model and run it →
wish: a download never runs anything) and `neg-46` (a question about a model's formats →
`hf.model_info`, never a download). Written before the run. 151 entries (100 dispatch, 51 not).
Nothing earlier changed; the Phase 3 placeholder `neg-30` ("download the whisper model from
hugging face") keeps its verdict because it names no owner/name (`intent.needs`). **Not
like-for-like with 15.** First and only run: routing 84.1% (127/151), **false dispatch 0.0%**,
route accuracy 83.4% (126/151), 0 wrong decisions; `hfd-02` and `neg-46` ask instead of deciding
(cautious; left as found).

## Version 17 — 2026-09-27, Phase 4: `gh.clone` (a changed instrument)

Three dispatch entries (`ghc-01..03`) and two negatives: `neg-47` (a how-to about cloning → model)
and `neg-48` (deleting a clone → wish). Written before the run. 156 entries (103 dispatch, 53
not). Nothing earlier changed; `neg-29` ("clone the flask repository from github") keeps its
verdict because it names no owner/name. **Not like-for-like with 16.**

| | Version 16 | Version 17, first run | Final |
|---|---|---|---|
| Routing accuracy | 84.1% (127/151) | 83.3% (130/156) | **84.0% (131/156)** |
| **False dispatch** | 0.0% | **0.6%** (`neg-48` → `gh.clone`) | **0.0%** |
| Route accuracy | 83.4% | 82.7% | **83.3% (130/156)** |
| Wrong decisions | 0 | 1 | **0** |

**What the first run found**: "delete my clone of psf/requests" fired `gh.clone`'s trigger, which
matched the noun "clone". Fixed in the spec, **after seeing the run**: the trigger needs the verb
followed directly by the repository, and an anti-trigger keeps any deletion request away from a
capability that only creates. `neg-47` asks instead of deciding (cautious).

## Version 18 — 2026-09-27, Phase 4: `social.post_bluesky` (a changed instrument)

Three dispatch entries (`pub-01..03`: a colon, "share this on my bluesky:", and a quoted text with
a link) and three negatives: `neg-49` (drafting a post is a request for text → model), `neg-50`
(how to delete a post → model) and `neg-51` (posting to Mastodon → wish: one platform only).
Written before the run. 162 entries (106 dispatch, 56 not). Nothing earlier changed. **Not
like-for-like with 17.**

| | Version 17 | Version 18, first run (final) |
|---|---|---|
| Routing accuracy | 84.0% (131/156) | **84.6% (137/162)** |
| **False dispatch** | 0.0% | **0.0%** |
| Route accuracy | 83.3% | **84.0% (136/162)** |
| Wrong decisions | 0 | **0** |

All six new entries passed on the first run; nothing was changed after it. The failures are the
same 26 as version 17 (21 asked instead of deciding, 5 known misses).

## Version 19 — 2026-10-03: acting inside the app on screen (a changed instrument)

The owner's voice request: `ui.click`, `ui.type_text` and `office.new_document`. Eight dispatch
entries (`uia-01..08`: "click the save button", "select the Insert tab in excel", "press OK",
"type hello world", a quoted text into Word, the owner's own "select a blank workbook", a blank
Word document, a new PowerPoint presentation) and six negatives: `neg-52` (a how-to about clicking
→ model), `neg-53` ("type up a cover letter ..." → model), `neg-54` ("type hints in python
explained" → model), `neg-55` ("pick a random number ..." → model), `neg-56` ("hit me with a fun
fact ..." → model) and `neg-57` (a new Word document *about* something → `doc.compose`, not an
empty one). Written before the run. 176 entries (115 dispatch, 61 not). Nothing earlier changed.
**Not like-for-like with 18.**

Before the golden run, the specs were measured on the history (3,859 distinct imported
questions, counts only): one dispatched to `ui.click` and three clarifications offered it, none
with a pressing verb. The specs gained `intent.needs` and tighter triggers, and none of the
3,859 reaches the three since (`phase-4-state-of-the-build.md` section 4.13). That was fixed
before the golden entries ran, against the history, not against this set.

| | Version 18 | Version 19, first run | Final |
|---|---|---|---|
| Routing accuracy | 84.6% (137/162) | 85.8% (151/176) | **85.8% (151/176)** |
| **False dispatch** | 0.0% | **0.0%** | **0.0%** |
| Route accuracy | 84.0% | 83.0% (146/176) | **83.0%** |
| Wrong decisions | 0 | 4 | **0** (4 recorded as known misses) |

**What the first run found**: all eight dispatch entries, `neg-52` and `neg-57` passed. `neg-53`
to `neg-56` were each kept from the new capabilities (nothing pressed, nothing typed), and each
was sent to the **wish list instead of a model**: the mood reader reads an opening verb ("type
up", "type hints", "pick", "hit me") as an instruction, and an instruction nothing does is a wish.
The same limit as `neg-06` (known since version 9): safe, no help, and the fix belongs in the mood
reader, which is safety code with its own measurement rules. Recorded as known misses; no spec,
rule or threshold was changed after the run. The failures are version 18's 26 plus these four
(21 asked instead of deciding, 9 known misses). Resolve p50 1.92 / p95 3.33 ms (battery).

### Version 19, read by a model: `vesper eval --live-understanding` (2026-10-03)

Not a new version: the same 176 entries, a second measure on top of the rules'. Every entry the
rules do not dispatch is read by the request interpreter (`core/interpreter.py`) as a spoken
request would be, live, paced 4.5 s for the free tier's quota; nothing runs. The gate is a
wrong dispatch the model adds. Run 1 (unpaced) measured the quota (46 of 74 refused); run 2
found `neg-19` sent to `fs.write_text` (a report to compose, not text given); run 3 found
`neg-30` sent to `hf.search` (a download asked). Each was fixed with a general prompt rule
(interpret-2: a capability composes nothing; interpret-3: never a different action in place of
the one asked), **written after seeing the failure**, which this set cannot then measure
independently. Run 3: **0 wrong dispatches**, 9 dispatches the rules missed recovered (4 still
missed), 55/61 non-dispatch entries routed right; run 4 repeated: 0 wrong again, 9 recovered,
57/61 routed right.

Versions 20-27 are recorded in the YAML's header and in the Phase 4 and Phase 5 handovers.

## Version 28 — 2026-10-04, Phase 6: the coverage audit (a changed instrument)

Phase 6 audited the set by class and coverage before growing it
(`documents/phase-6-state-of-the-build.md`, 4.1-4.2). `web.fetch_clean` had no entry; eighteen capabilities had fewer than three;
and **66 of the 224 entries were word for word a spec's own example or anti-example**, which score
by memory. Version 28 adds 23 dispatch entries (`wfc-01..03`, `org-01..02`, `alw-03`, `fgt-03`,
`wrd-05..06`, `fsr-01..02`, `wtx-03`, `ghi-03`, `ghs-03`, `hfi-02`, `hfs-03`, `img-03`,
`mem-03`, `ppf-01`, `uia-09`, `xls-07..09`) and five negatives (`neg-77..81`), every one written
fresh and before the run. `vesper eval` now prints "not copied from a spec" beside the headline.

**The first run found a wrong dispatch.** `wrd-06`, `in notes.docx change "Monday" to "Tuesday"`,
reached `docx.append_text` (0.850, lead 0.065): `docx.replace_text`'s trigger knew only the
verb-first form, and by meaning alone the append spec scored higher. The gate would have shown
"append ... to notes.docx" and asked, but it is a wrong ACTION. **Fixed structurally**, never by
copying the entry: `docx.replace_text` 1.2.0 gains a trigger for the file-first form, and
`docx.append_text` 1.2.0 an anti-trigger, a request opening with replace/change/swap (or with the
file and then one of them) is never an append.

| Policy (same golden v28) | A: before the fix | B: after |
|---|---|---|
| Routing accuracy | 86.5% (218/252) | **86.9% (219/252)** |
| Recall@1 | 87.8% (144/164) | **88.4% (145/164)** |
| **False dispatch** | 0.4% (1 wrong) | **0.0% (0 wrong)** |
| Not copied from a spec: routing / recall@1 | 83.3% / 83.5% | 83.9% / 84.4% |
| Entries that changed outcome | - | exactly one: `wrd-06` |
| `vesper replay --last 30d` (245 live requests) | 10 would change from what was stored | **identical to A** |
| The imported history's 3,845 distinct questions, decided again | 98 dispatch, 93 clarify | **identical to A** |

The other seven new misses are cautious (asked instead): `wfc-02` (lead 0.049), `wrd-05`,
`fsr-01`, `fsr-02`, `ghi-03`, `xls-09`, and `neg-80` asked rather than sent to the wish list.
Recorded as they are; nothing was tuned for them.

## What the first run found

The set paid for itself on the first run, at 82.4%. Four failures were a real coverage
gap rather than a scoring artefact: `env.diagnose_error` claimed signatures whose
**shapes in the corpus its rules did not match**.

| Missed shape | Fixed by |
|---|---|
| `The term 'pkl' is not recognized as the name of a cmdlet` | Trigger widened to cmdlet form |
| `/bin/bash: line 1: nvidia-smi: command not found` | Trigger added; the handler already had it |
| `FileNotFoundError: [WinError 2] The system cannot find the file specified` | `WinError 2` added to trigger and rule; the no-path branch now returns facts and commands |
| `java.io.FileNotFoundException: ... (Access is denied)` | Bare `(Access is denied)` added; the Java and Hadoop form |

Those four fixes took routing accuracy from 82.4% to 90.2% and recall@1 from 86.5% to
97.3%. This is the loop the golden set exists to drive.

## The threshold decision — settled 2026-09-18, floor 0.70 → 0.76

The section below is the reasoning as it stood when the floor was left alone, and the
conclusion it reached was **wrong in one respect**: it weighed the change only against
this file. The deciding evidence had to come from outside it.

**The measurement.** 400 random questions from the imported history (the real
distribution: almost none of them are tool requests), resolved at each floor. Counts
only; no content left the machine.

| Floor | Dispatch | **Clarify** | No capability |
|---|---|---|---|
| 0.70 | 0.5% | **18.5%** | 81.0% |
| 0.72 | 0.5% | 10.0% | 89.5% |
| 0.74 | 0.5% | 7.8% | 91.8% |
| **0.76** | **0.5%** | **4.2%** | **95.3%** |
| 0.78 | 0.5% | 0.8% | 99.0% |
| 0.80 | 0.5% | 0.0% | 99.5% |

At 0.70, **nearly one ordinary question in five came back as "did you mean one of
these three?"** — for requests no capability handles. That is not a close call being
handled carefully; it is noise, and it is the fastest way to teach someone to stop
typing requests.

The rule was fixed before the numbers were looked at: raise to the lowest floor that
brings the clarify rate under about 5% without costing dispatches. That is **0.76**.

**What it cost.** Nothing measurable. The dispatch rate on those 400 questions is
unchanged, and golden-set recall@1 is unchanged (95.1%) at every floor tested, because
the true positives scoring below 0.80 arrive by *trigger*, not by embedding. On the
golden set the change is an improvement: routing 89.1% → 92.7%, refusal accuracy
71.4% → 85.7%, clarify 9.1% → 5.5%, false dispatch still 0.0%.

**Why not 0.78 or 0.80**, which score better again on the golden set: they collapse the
clarification band into nothing. Asking is what makes a genuine request phrased
unusually recoverable — step 4 measured the right capability inside the top three 90%
of the time — and a router with no way to ask has to guess or refuse. 0.76 keeps a real
band (0.76–0.80, plus the gap rule) while removing the noise.

The two thresholds either side of it are unchanged and remain measured: direct 0.80,
gap 0.05.

## The earlier reasoning, kept as the record

The four negatives that now produce a clarification score **0.751 – 0.783**, above the
0.70 floor. Step 4 set that floor after measuring generic control questions at
0.58 – 0.68; those controls contained no near-misses, so the floor was calibrated
against the wrong distribution.

Floor sweep over this set (direct 0.80 and gap 0.05 held):

| Floor | Routing | Recall@1 | False dispatch | Refusal | Clarify |
|---|---|---|---|---|---|
| 0.70 (current) | 90.2% | 97.3% | 0.0% | 71.4% | 9.8% |
| 0.74 | 90.2% | 97.3% | 0.0% | 71.4% | 9.8% |
| 0.76 | 94.1% | 97.3% | 0.0% | 85.7% | 5.9% |
| 0.78 | 96.1% | 97.3% | 0.0% | 92.9% | 2.0% |
| 0.80 | 98.0% | 97.3% | 0.0% | 100% | 0.0% |

**The floor was left at 0.70.** Three reasons:

1. **Recall@1 does not move.** The positives scoring below 0.80 reach their capability
   by *trigger*, not by embedding — the four lowest correct matches score 0.637 – 0.700.
   Raising the floor buys refusal accuracy and costs nothing measurable here only
   because triggers are carrying those requests. That is a property of the current six
   capabilities, not a law.
2. **0.80 scores best by deleting a feature.** With the floor at the direct threshold
   the clarification band vanishes: a genuine request phrased unusually is refused
   rather than asked about. Step 4 measured that the right capability is in the top
   three 90% of the time, which is exactly what makes asking worth doing.
3. **51 entries, no held-out slice.** Moving a measured threshold on the evidence of
   four data points, using the same set the change is scored against, is the
   overfitting the plan warns about. The full set (200–400, with a held-out slice)
   arrives in Phase 6; this table is the standing evidence for revisiting the floor
   then, or sooner if the near-miss band grows.

The cost of the current setting is one needless question per ~3.6 near-miss requests.
The cost of getting it wrong the other way is silently refusing real work.

## Running it

```
vesper eval                  # the score, with every failure
vesper eval --json           # the same, machine-readable
vesper eval --no-execute     # routing only, no tools run
vesper eval --only env       # one family
```

Adding an entry: paraphrase first, then name the expected verdict, then run. An entry
whose expectation is "whatever the system currently does" is worth nothing.
