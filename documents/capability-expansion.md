# Capability expansion beyond the starter twelve — decision record

*2026-09-25. Owner's written decision, and the first batch it produced. This record
overrides, for the capabilities named here only, the rule in `documents/starter-twelve-swaps.md`
and `capability-authoring` section 7 that a thirteenth capability needs gap-detector
evidence.*

## The decision

While testing vesper on the real machine, the owner listed what they want it to do
(`capabilities_improvements.txt`, untracked): create a folder wherever they ask; write some
text wherever they ask; open Excel and Word and do complete operations in them; and switch
between language-model providers easily.

Three routes were on the table for adding capabilities that the record says wait for the gap
detector (Phase 7): use the live traces as evidence, build only handler building blocks, or
override the record in writing. **The owner chose the third, on the recommendation below.**

| Route | Why not / why |
|---|---|
| Live-trace evidence | Reading the owner's private trace content to prove what the owner has just said they want. It would also count development runs as use |
| Building blocks only | "Create a folder where I ask" is a request a person types, so it has to be resolvable; a block that cannot be reached by a request does nothing |
| **Explicit written override** (chosen) | Keeps the audit trail the swap record has, names exactly what is allowed, and leaves every guardrail in force |

**What the override does not change.** Nothing here relaxes an invariant. Every capability
below is an ACTION that plans, shows the exact change, asks (`CONFIRM`), writes through the
undo journal and is verified from the disk. The autonomy dial stays unbuilt. The starter
twelve is unchanged; this is a separate, named list.

**Limits on the override** (so it cannot become "build 50 capabilities"):

1. **Tier 1 only** of the automation ladder: `pathlib`, `openpyxl`, `python-docx`, the undo
   journal. Tier 2 (COM) needs a written reason why tier 1 cannot do the job; tier 4 is banned.
2. **Each capability lands with its spec, handler, verifier checks, tests and golden-set
   entries in one commit**, measured (`vesper eval`, latency).
3. **A placeholder negative in the golden set flips only with the owner's approval**, and gets
   a replacement that tests a real risk (`neg-14`, "open this document in word", is one:
   see batch 2).
4. New capabilities beyond this record still need the gap detector's evidence or a new
   written decision.

## Batch 1 — `fs.make_folder` and `fs.write_text` (2026-09-25)

| Capability | Does | Refuses |
|---|---|---|
| `fs.make_folder` | Makes one new empty folder at a written path, or a name in a folder the person names ("called Projects on my desktop") | A folder that exists; a missing parent (named, never built); a relative path; system folders, the home folder, drive roots, vesper's own folder |
| `fs.write_text` | Creates a new text file holding exactly the text the person gave (quoted, or after "saying" / "containing") | A file that exists (**never overwrites**); no text (**never an empty file by guess**); programs and scripts (`.exe .bat .cmd .ps1 .vbs .lnk .reg .dll` and the like); a Startup folder; more than 200,000 bytes |

Both are ACTIONs (`FILESYSTEM_WRITE`, reversible, `CONFIRM`). The plan is the exact change,
shown at the gate and by `--dry-run`; `vesper undo` removes what was made (a file only while
unedited, the same rule as every created file).

**What is new in the code**

- `create` operation in `capabilities/actions/filesystem.py` (`FilePlan.create_file`): claims
  the path like a move destination, records the bytes and their sha256 in the result, applies
  through `journal.create_file` (exclusive create).
- `capabilities/actions/create.py`: the two plans and handlers.
- Parameter sources `new_path_in_request` and `content_in_request` (generic, no capability
  id). A location that does not exist yet is either written out in full or a name plus a
  folder the person named; **never the current directory by default**. Two locations, two
  names or two quoted texts are a question. A file name without an extension gets the spec's
  `default_extension` (`.txt`).
- Checks: `folder_created_where_asked` and `text_file_matches_request` (the file is read back
  and must equal the text typed), plus `changes_took_effect` now verifies a created file's
  hash. None is repairable.
- Both specs declare `intent.mood: instruction`: "how do I create a folder in windows" makes
  nothing.

**Measured** (through the executor: plan, journalled apply, verification; 30 runs, scratch
folder): `fs.make_folder` p50 8.6 ms / p95 10.1 ms; `fs.write_text` p50 10.3 ms / p95 12.5 ms.

**Golden set version 4** (65 entries: 48 should dispatch, 17 should not; not like-for-like
with version 3, which had 57). Eight entries added, none of the earlier ones changed:

| | Version 3 | Version 4 |
|---|---|---|
| Routing accuracy | 93.0% (53/57) | 90.8% (59/65) |
| Recall@1 | 95.3% | 93.8% (45/48) |
| **False dispatch** | 0.0% | **0.0%** |
| Refusal accuracy | 85.7% | 82.4% (14/17) |
| Asked to clarify | 5.3% | 7.7% |
| Executed and verified | 14/14 | 14/14 |
| Model calls | 0 | 0 |

`vesper eval` exits 0: 0 wrong, 5 asked instead of deciding (`conv-05`, `neg-03`, `neg-14`,
and the new `wtx-02`, `neg-19`), 1 known miss (`path-03`). The routing figure fell because
eight harder entries were added, and three of them ask; none dispatches wrongly.

**What the eval found, honestly**

- **`neg-19` was written wrong and replaced before it was ever committed.** It expected a
  docx dispatch and failed because `docx.create_from_markdown` and `doc.convert` are ambiguous
  *with each other* for that phrasing, which has nothing to do with `fs.write_text`, so it
  tested nothing about the new capability. It now tests the real risk: an ask to compose text
  and save it ("write a short report … and save it as a text file") must not become a file
  write. It asks (0.776, lead 0.034), so nothing runs unless a person chooses it.
- **A new neighbour crowded an old entry.** `fs.write_text` became the runner-up for `conv-05`,
  cutting its gap from 0.040 to 0.018. The verdict did not change (it already asked). The cure
  was a generic anti-example on the new spec against `doc.convert`, not a threshold change;
  the gap is now 0.035.
- **`wtx-02` asks** (0.779, lead 0.071, short of 0.80). Not tuned: no trigger or example was
  written to make it pass.

## Batch 2 — `app.open` (2026-09-25), and the Office operations that follow

The owner approved, on 2026-09-25: flipping the golden entry `neg-14`, and adding `openpyxl`
as a dependency (wheels only, installed in `.venv/`; `python-docx` was already installed as
a dependency of `pdf2docx` and is declared explicitly, since capabilities now rely on it).

### `app.open`

Opens one file or folder with its default program, or starts Excel, Word, PowerPoint or
Notepad, or opens a file *in* one of them. **Nothing is clicked or typed inside an
application**: what happens after it opens is the person's, or another capability's.

| It opens | It refuses |
|---|---|
| A folder (File Explorer); a file of a listed document, image, audio or video type; Excel, Word, PowerPoint, Notepad by name, found from the registry's App Paths (an absolute path, never `PATH`) | Programs and scripts; macro-enabled Office files (`.docm .xlsm .pptm`); web pages and `.svg` (they can carry script); every type not on the allowlist; web addresses and network shares; a relative path; an application asked for a file it does not handle |

- APP_STATE, `reversible: false`, `CONFIRM` (APP_STATE may never be AUTO). **It cannot be
  undone**, and the gate says so ("close the program yourself") instead of promising
  `vesper undo`. It has its own `opens` line in the plan and an `opened` result display.
- The plan is checked **again at the moment of opening**: the disk can change between the
  person's "y" and the launch.
- "open this document in word" names no file, so it **asks which** rather than starting a
  blank Word. New generic source `existing_path_in_request`; a request that points at "this
  file" without naming one is a question even for an optional value (`UNSPECIFIED`).
- Verifier: `every_planned_change_applied` and `opened_what_was_asked`. **The limit, stated:**
  vesper cannot observe another program opening, so the check re-derives what it can (the
  one thing reported is what was asked for, it is still there, and it is still allowed).
- Measured through the executor with the launch stubbed: p50 0.2 ms, p95 0.3 ms. Windows then
  takes its own time to show the window; that is not vesper's cost.
- Tests never start a program: the launch and the application lookup are stubbed (59 tests).

**Golden set version 5** (69 entries: 52 should dispatch, 17 should not; not like-for-like
with version 4): `neg-14` flipped to expect `app.open` (owner-approved; dispatch only, and
run for real it asks which document); `neg-20` ("how do I open excel from the start menu",
a how-to must not start a program) added in its place; `opn-01..03` added.

| | Version 4 | Version 5 |
|---|---|---|
| Routing accuracy | 90.8% (59/65) | 92.8% (64/69) |
| Recall@1 | 93.8% | 94.2% (49/52) |
| **False dispatch** | 0.0% | **0.0%** |
| Refusal accuracy | 82.4% | 88.2% (15/17) |
| Asked to clarify | 7.7% | 5.8% |
| Executed and verified | 14/14 | 14/14 |
| Model calls | 0 | 0 |

**Found while building it**

- **`neg-14` could not have been a how-to negative:** the first replacement candidate, "how
  do I open a docx file without word", routes to `doc.convert` at 0.819, a pre-existing
  weakness unrelated to `app.open`, so it could not test the risk it was chosen for. `neg-20`
  isolates it.
- **A new neighbour crowded `conv-05` again** (gap 0.035 to 0.008), this time because my own
  example paths carried an incidental word ("notes"). Generic conversion anti-examples were
  added first (the gap barely moved), then the two example paths were changed to neutral
  names (`minutes.docx`, `Backups`), which restored the gap to exactly its baseline, 0.040.
  **That second change was made after seeing the eval**, so it is recorded here rather than
  presented as authoring foresight: the reason is the incidental word, not the score.
- **A control character in a regex.** Editing through a Python heredoc halves doubled
  backslashes, so the regex word-boundary escape written inside a normal (non-raw) string
  became a literal backspace character, and the pattern silently never matched. Found by
  reading the bytes of the file; every file changed since the Phase 2 handover was then
  scanned for control characters (none left). Anything containing backslashes is now
  written with the Edit or Write tool, never through a Python string.

### Excel — `xlsx.create`, `xlsx.set_cell`, `xlsx.read` (2026-09-25)

Built on `openpyxl` (owner-approved). The file is edited **as a file**; Excel never opens. The
limits are enforced in code, not hoped for:

| Capability | Does | Refuses |
|---|---|---|
| `xlsx.create` | One new, empty workbook (one sheet, `Sheet1`), where a path or a name plus a folder says | A name that is taken (never overwrites), a missing folder, a name without `.xlsx` |
| `xlsx.set_cell` | One value or formula in one cell of an existing `.xlsx`, optionally on a named sheet. The plan shows the old and the new value | **A workbook `openpyxl` would damage on saving**: charts, pictures, pivot tables, slicers, embedded objects, links to other workbooks, macros, form controls; `.xls` and `.xlsm`; **a workbook open in Excel** (its `~$` lock file); a protected sheet; a cell inside a merged range; a cell that already holds the value; files over 10 MB |
| `xlsx.read` | The values in a range (or the top left, 20 rows by 15 columns) of a sheet, as a grid, saying when there is more | A range over 2,000 cells; anything that is not `.xlsx`. Read-only, local, nothing written |

- **Every edit is an exact-file edit.** It is planned against the file's SHA-256 and applied
  through the journal's `overwrite` (backup copy first, atomic replace). If the file is any
  other file by then (saved in Excel between the "y" and the write) the edit is **refused and
  their work is untouched**. `vesper undo` restores the previous version *to the exact bytes*
  and refuses to overwrite anything saved since.
- **Verified against the backup, not the plan.** `only_the_asked_cell_changed` reopens the
  edited workbook and the journal's pre-write backup and compares **every cell of every
  sheet**: exactly one differs, and it holds what was asked. It also checks the sheet list
  and the merged ranges. `xlsx_read_matches_the_file` re-reads each reported value cell by
  cell. `new_workbook_opens` checks the new file opens and is empty. None is repairable.
- **A formula is written, not calculated.** Excel calculates it the next time the file opens.
  `xlsx.read` shows such a cell's formula, and counts it as `uncalculated` so a formula is
  never mistaken for its answer.
- New generic parameter sources: `cell_in_request` (not a sheet called `Q1`, not a formula's own
  references, not a file name), `range_in_request`, `sheet_in_request`, `value_in_request`
  (quoted, a formula, or the words after "to"). Two cells, two ranges, two sheets or two values
  are a question. `existing_path_in_request` gained `only: file` and resolves a bare file name
  against a folder the person named ("budget.xlsx on my desktop"), never the current directory.
- New file-layer operation `edit` (`Change.note`, `Change.before_sha256`), a `grid` display, and
  `python-docx` and `openpyxl` declared in `pyproject.toml`.

**Measured** (through the executor, **on battery power with the CPU throttled to about a third
of its clock, so these are conservative**): `xlsx.create` p50 34.4 / p95 45.9 ms;
`xlsx.set_cell` p50 279.7 / p95 315.5 ms (a 500-row, 8-column, 3-sheet workbook; it reopens the
file and the backup to verify, so it grows with the workbook); `xlsx.read` p50 597 / p95 625 ms,
most of it the fresh sandbox process and importing `openpyxl`.

**Golden set version 6** (77 entries: 58 should dispatch, 19 should not; not like-for-like with
version 5): six Excel entries and two negatives added, nothing earlier changed.

| | Version 5 | Version 6 |
|---|---|---|
| Routing accuracy | 92.8% (64/69) | 90.9% (70/77) |
| Recall@1 | 94.2% | 94.8% (55/58) |
| **False dispatch** | 0.0% | **0.0%** |
| Refusal accuracy | 88.2% | 78.9% (15/19) |
| Asked to clarify | 5.8% | 7.8% |
| Executed and verified | 14/14 | 14/14 |
| Model calls | 0 | 0 |

**What the tests and the eval caught**

- **A real false dispatch** (exit 1): "how do I put a formula in a cell in excel" reached
  `xlsx.set_cell` at 0.814 by embedding. `neg-21` was written before the result. Fixed with
  generic how-to anti-examples on the spec, not by touching the resolver; it now asks (0.778,
  lead 0.027) and false dispatch is back to 0.0%. `neg-20` also now asks rather than refuses:
  new Excel neighbours crowd it, and no decision is wrong.
- **A blind spot in the side-effect mood reader, for the owner to decide on.** It treats
  `put =SUM(B2:B10) in B11` as pasted code (its `identifier = value` heuristic) and discards the
  whole clause, so no `intent.mood: instruction` capability is ever offered for a request that
  holds a formula. That module is safety code with its own measurement rules, so it was **not
  touched**. `xlsx.set_cell` instead declares no mood and anchors its triggers to the start of
  the request; its level is unaffected (the effective level is the higher of the spec's and the
  words'), and it always asks. A measured fix to the reader is the proper cure.
- **Unit tests caught four bugs of mine**: the new workbook's sheet was `Sheet`, not the `Sheet1`
  promised (the check now verifies the name); the plan quoted numbers; "sheet on" was read as a
  sheet named "on" (prepositions are no longer sheet names); and tools and actions raise
  different `PreconditionError` classes (a test imported the wrong one).
- **`test_classification_fits_the_stage_4_budget` fails on this machine right now**, and fails
  identically on the previous commit (medians of 21-31 ms against a 10 ms budget). The cause is
  the machine, not the code: it was on battery (54%) with the CPU at 1,006 of 2,918 MHz. It is a
  latency guard and was not loosened; run the suite on AC power.

### Word — `docx.append_text`, `docx.replace_text` (2026-09-25)

Built on `python-docx`. The file is edited **as a file**; Word never opens. Same machinery as
Excel: an exact-file edit through the journal's `overwrite`, verified against the backup.

| Capability | Does | Refuses |
|---|---|---|
| `docx.append_text` | Adds the text as new paragraphs at the end of an existing `.docx`; everything already there is left byte for byte | An empty text; over 20,000 characters |
| `docx.replace_text` | Replaces every occurrence of one piece of text with another in the body and its tables (exact, case-sensitive); names how many places change | A replacement with nothing in it (vesper does not delete text this way); text that is not there; a match that reaches into a picture, a field or a page break |

Both refuse, with the reason: `.doc` and `.docm`; **a document open in Word** (its `~$` lock
file); **tracked changes** (text inside them is invisible to the paragraph API); macros, embedded
objects and ActiveX parts; a file over 10 MB.

- **What vesper does not edit is counted, not skipped in silence.** Text in hyperlinks and text
  boxes is not reached; when the word is also there the plan says "N more sit in places vesper
  does not edit and stay as they are", and a request whose only occurrences are there is refused
  with that reason.
- **A match may span runs** (Word splits a sentence into runs wherever the formatting changes); the
  replacement takes the formatting of the run the match starts in, and no run is added or removed.
  Word's `lastRenderedPageBreak` rendering hint inside a run is allowed (Word recomputes it).
- **Verified against the backup:** `only_the_asked_paragraphs_added` (every original body element
  byte for byte, then exactly the asked paragraphs) and `only_the_asked_text_replaced` (every
  paragraph whose XML changed held the text, its new text equals `str.replace` on the old, no
  run added or removed, and nothing that still holds the text was left untouched).
- New generic sources `appended_text_in_request` (never includes the trailing "at the end of
  x.docx"), `replace_find_in_request` and `replace_with_in_request`. Two replacements in one
  request, or quotation marks that do not pair up, are a question, never a garbled pair.

**Measured** (through the executor, on battery power with the CPU at a third of its clock, so
conservative; a 200-paragraph document with a table): `docx.append_text` p50 290.5 / p95 375.0 ms;
`docx.replace_text` p50 853 / p95 1,018 ms, slower because verification reloads the backup and
compares every paragraph's XML. Both grow with the document.

**Golden set version 7** (83 entries: 62 should dispatch, 21 should not; not like-for-like with
version 6): four Word entries and two negatives added (`neg-23`, a how-to must not edit a
document; `neg-24`, rewriting text is a model's job), nothing earlier changed.

| | Version 6 | Version 7 |
|---|---|---|
| Routing accuracy | 90.9% (70/77) | 91.6% (76/83) |
| Recall@1 | 94.8% | 95.2% (59/62) |
| **False dispatch** | 0.0% | **0.0%** |
| Refusal accuracy | 78.9% | 81.0% (17/21) |
| Asked to clarify | 7.8% | 7.2% |
| Executed and verified | 14/14 | 14/14 |
| Model calls | 0 | 0 |

**What measuring found**

- **A real silent bug in my editor, caught by the verifier.** Merged-cell paragraphs were
  de-duplicated by `id()` of a temporary lxml proxy; Python reuses ids once an object is freed, so
  a different paragraph could look "already seen". On a 10-by-4 table plus 30 paragraphs the old
  walker reached **30 of 69** paragraphs (every table cell skipped) while the fixed one reaches
  all 69. The unit tests passed; it surfaced when the executor's verification refused an edit
  during the latency measurement ("paragraph 221 does not hold exactly the replaced text"), and
  the plan's own count ("1 more sit in places vesper does not edit") had already hinted at it.
  Fixed by holding the elements themselves; two regression tests keep it.
- **The incidental-word crowding again** (`conv-05`'s gap fell to 0.021 because an example file
  was called `notes.docx`, and the golden request mentions `notes.md`). Fixed by renaming two
  example file names to neutral ones (`agenda.docx`, `budget-plan.docx`), which restored the gap
  to exactly its baseline, 0.040. **That rename was made after seeing the eval**, so it is recorded
  here rather than presented as foresight; the lesson is to avoid content words in example paths.

### Not built, deliberately

| Not built | Why |
|---|---|
| Full COM control of a running Excel or Word | Tier 2; needs a written reason that tier 1 cannot do the job (live recalculation, macros, charts) |
| More Excel operations (add a row, add or rename a sheet, formats, charts) and Word formatting, tables and images | Each is its own capability with its own verifier; `openpyxl` also drops charts and images on save, so charts stay in Excel |
| Editing a workbook or document that holds what the library would lose | Refused by design, not a gap: the request is answered with the reason |
| Model-provider switching | Not a capability (see below) |

**Not a capability:** switching model providers. `vesper ask --provider groq "..."` already
exists; what was missing was convenience, and a way to measure quality (added in Batch 3 as
`vesper models` and `vesper compare`, which are commands, not capabilities). Any change of a pinned model stays a measured decision
in `core/provider_config.py`. `gemini-3.5-flash-lite` was chosen for time to first word (1.5 s
against 17-20 s for the full Flash models on the free tier), not for answer quality; a new
measurement on quality as well as latency is the way to change it.

## Batch 3 — the Phase-2 polish: the prompt, the wish list, numbered undo, model choice, slides (2026-09-25)

**The owner's decision.** After the first eight wishes were sorted by phase, the owner said to do
every item tagged Phase 2 and to record the rest in the plan under the phase each belongs to
("once we reach those phases we need to implement those capabilities"). That is the written
approval for `pptx.create_from_markdown` (a capability beyond the starter twelve, under the limits
above) and for the four front-end pieces below, which are commands, not capabilities. The others
are in `documents/personal-ai-layer-complete-plan.md` Revision 4 (Section 33's table): nothing in
this batch pre-builds a Phase 3, 4 or 7 item.

| Item | What it is | Class |
|---|---|---|
| `vesper` (no arguments, at a terminal) and `vesper shell` | An interactive prompt: one request per line, the same `run_request` path, traced as `entry_point = shell`. The embedding model and registry load once (about 0.5 s), every later request is warm. `:undo`, `:gaps`, `:good`, `:bad`, `:ask`, `:models`, `:compare` work in place. A question no tool answers is offered to a model, and **asks first** | Front end |
| `vesper gaps` | The wish list: requests that ended `no_capability` or `unavailable`, grouped by meaning (local embeddings), most-asked first, each with the closest capability and score, whether it wants a TOOL, an ACTION or a model, and whether it is a near miss (improve, do not build). Then the capabilities that stumbled. Reads existing columns; **writes nothing and adds no column**. `--days`, `--all`, `--json`, `--export` (private, under `data/reports/`) | Read-only view |
| `vesper undo --list` / `--nth N` / `:undo N` | The list is numbered, newest first, and says what each task did ("made folder PDF; moved a.pdf"). `--nth 4` undoes that task, whichever it was; later tasks are left alone; when a later task touched the same files the plan says so before asking | Undo journal, unchanged |
| `vesper models`, `vesper compare` | Which models exist and whether each has a key; and a **blind, randomised comparison**: each model answers the same question, the answers are shown as A/B, you pick, and only then are the names and timings shown. The verdict is stored on each answer's trace (`implicit_signals.compare`); `vesper models --results` reads them back. Aliases (`*-latest`) are refused; the same sensitivity gate as `ask` runs before anything leaves; **no pin changes** | Measurement instrument |
| `pptx.create_from_markdown` | A PowerPoint deck from markdown text, one slide per heading. TOOL, tier 1 (pandoc, in `.venv`), `AUTO`, writes only inside vesper's run folder | Capability |

**One front door.** `entry_point` accepts `shell` and `voice` (reserved for Phase 4) beside `cli`,
`hotkey`, `api` and `schedule` (`core/enums.FIXED_ENTRY_POINTS`). The request path, the trace, the
gates and the wish list are the same for every one. `latest_request` is per entry point, so a line
typed at the prompt is never signalled as a follow-up to a one-shot command, and `vesper rate` finds
the latest request from any of them.

**`pptx.create_from_markdown` — what it guarantees, and how it is checked**

- pandoc decides what becomes a slide from the *whole* document (the highest heading level with
  content under it), so an edit at the bottom can change what a heading at the top means. The
  handler reads the markdown once with pandoc's own parser (setext headings, fenced code and a YAML
  title block are understood, as a regex would not), works out the slide level, and passes it as
  `--slide-level=N`. The same text always makes the same deck.
- `pptx_matches_its_markdown` recomputes the plan from the markdown and reads the `.pptx` itself
  (the package's XML, in presentation order; **no python-pptx dependency**): the titled slides must
  be the plan's headings in order, and at least 90% of the source's distinct words must be on the
  slides (speaker notes, images and raw markup are not expected there). A file that is not a
  presentation fails without crashing. None of these failures is repairable: the same source would
  produce the same deck.
- What it does **not** do: write the content. "Make me a presentation about X" needs a model to
  compose the markdown first (Phase 3, a composite over this tool), so it is an anti-example and a
  golden negative (`neg-25`), and it lands on the wish list instead of producing an empty deck. The
  deck is pandoc's plain default template: structure is guaranteed, design is not.
- Like `docx.create_from_markdown`, the `markdown` parameter has no rule-based source in Phase 1, so
  a typed request that does not supply markdown **asks**; model-assisted extraction (Phase 3) fills
  it.

**Measured** (through the executor, 20 runs of a three-slide deck, sandbox and four checks, laptop
**on battery**, so an upper bound): p50 1,942 ms, p95 2,019 ms. Three pandoc launches make up most
of it: one to read the plan, one to write the deck, one for the verifier's own independent read.

**Golden set version 8** (89 entries: 66 should dispatch, 23 should not; not like-for-like with
version 7): four entries (`pp-01..04`, `pp-01` executed end to end) and two negatives (`neg-25`, a
deck about a topic is a model's job; `neg-26`, a how-to must not write a presentation), nothing
earlier changed.

| | Version 7 | Version 8 |
|---|---|---|
| Routing accuracy | 91.6% (76/83) | 92.1% (82/89) |
| Recall@1 | 95.2% | 95.5% (63/66) |
| **False dispatch** | 0.0% | **0.0%** |
| Refusal accuracy | 81.0% | 82.6% (19/23) |
| Executed and verified | 14/14 | 15/15 |
| Model calls | 0 | 0 |

The seven failures are the same seven as version 7 (six "asked instead of deciding", one recorded
known miss); the new capability crowded none of them.

**What building it found**

- **`vesper compare` would have corrupted the re-ask signal.** It asks each model the *same text*,
  and the orchestrator marks an earlier request `re_asked` when the same hash follows within ten
  minutes. Left alone, every comparison would have flagged the first answer as one the person
  rejected. `ask(..., signal_previous=False)` now skips it for the repeats (with a test), and each
  call is flushed so all belong to one session.
- **A typed request that nothing does now says where it went.** The one-shot command and the prompt
  both print that it is noted on the wish list, and a test asks for something on the command line
  and finds it in `vesper gaps --json`.
- **My own test arithmetic was wrong twice, not the code**: a tie in the struggle ranking broken
  alphabetically, and a horizontal rule that makes one extra slide, not two. Both were corrected in
  the tests after checking the behaviour by hand.

### Not built in this batch, on purpose

| Not built | Where it goes |
|---|---|
| Voice (wake word, STT, TTS), hotkey, tray daemon | Phase 4. The entry point `voice` is reserved and the request path is ready for it |
| Model fall-through (the router choosing a model) | Phase 3. Until then the prompt offers one and asks |
| Hugging Face, GitHub and arXiv search; teaching; drafting | Phase 3; downloads and clones Phase 4. Every fetch through `web.get` |
| Publishing to a site; the "make me popular" agent | One-platform, always-confirmed publishing is Phase 4 or later; autonomous multi-site posting is not built (Category E) |
| Tier-2 COM automation of Office, `xlsx.chart`, `xlsx.pivot` | Phase 7, each with a written reason and gap-detector evidence |
| A change of the default model | Only with a measurement, which `vesper compare` now produces |

## Environment note

The repository moved from another user profile to this one, which broke the virtual
environment (it records the interpreter's absolute path). It was rebuilt with
`py -3.12 -m venv .venv --clear` and `pip install -e ".[dev,tools]"`; `data/` and `tools/`
were untouched. The baseline reproduced exactly before anything was changed: 1,412 tests,
ruff clean, 10 specs valid, golden set version 3 at 93.0% / 0.0% false dispatch.

## Phase 4: `pdf.index_and_rename` (2026-09-27)

Not in the starter twelve and not from the gap detector: **the plan names it** as the action of
the Phase 4 exit ("a new PDF in Downloads gets indexed and renamed without you doing anything",
sections 7 and 36; the `downloads.new_pdf` trigger). An ACTION, tier 1 (PyMuPDF reads, the undo
journal renames), FILESYSTEM_WRITE, reversible, CONFIRM. "Indexed" before Phase 5 means
**catalogued** in the trace (title and its source, pages, text-layer size, content hash); the corpus
itself stays Phase 5. Spec, handler, check (`pdf_renamed_intact`), tests, golden v15 entries and a
measurement landed in one commit (`documents/phase-4-state-of-the-build.md` 4.5).

## Phase 4: `hf.download` and `gh.clone` (2026-09-27)

The owner's wish list (plan section 33, rev 4) places Hugging Face downloads and GitHub clones in
Phase 4 as jobs. `hf.download` (TOOL, 4.6) and `gh.clone` (ACTION, 4.7) each landed with spec,
handler, checks, tests, golden entries (v16, v17) and a live measurement.

## Phase 4: `social.post_bluesky` (2026-09-27)

Not a tier-1 expansion: the plan's Revision 4 placed "drafting and one-platform publishing" in
Phase 4 (section 33's table), and the owner chose Bluesky on 2026-09-27. One ACTION, one post, one
platform, one yes each time; never autonomous, never a second site (Category E).

- **IRREVERSIBLE and ALWAYS_CONFIRM.** A public post can be read, copied or indexed the moment it
  exists; deleting it later does not take it back. So nothing pre-approves it: `--yes`, a trigger
  at any autonomy (refused at load, at promotion and at every firing) and a spoken yes
  (`not_by_voice`) are all refused by the gate itself.
- **Exactly the person's words**, from a new rule-only source `post_in_request` (pasted after a
  blank line, the one quoted phrase, or after the colon in "post to bluesky: ..."); never
  `extract: model`. `content_in_request` was not reused: it drops a quoted phrase containing a `/`,
  so a post with a link would have lost its text.
- **The content passes the egress gate at NORMAL** before the gate even asks: a post carrying an
  identifier, a key or a personal matter is refused with the reason. At most 300 characters and
  3,000 bytes, counted by code point (never more than Bluesky's graphemes); never cut.
- **Secrets**: `bluesky_handle` and `bluesky_app_password` (an app password, never the account
  password), vault only, revealed only as the sign-in body; never returned, printed or traced.
  The session now tells the executor which secret **names** exist, so a missing one is refused
  with the command that adds it.
- **Sending**: `web.post_json`, the guarded twin of `web.get` (the egress gate and a public host
  first; a redirect on a send is refused, never followed). Sign in, create the record, read it back;
  `post_is_what_was_confirmed` compares what Bluesky holds with what was confirmed. Never retried
  (a retry could post twice). Links get link facets (UTF-8 byte offsets).
- **Measured**: handler against a mock service p50 6.2 / p95 7.2 ms; bsky.social round trips
  (read-only `describeServer`) 917 ms first, 241 ms after; a post is about 1.4 s plus the service's
  sign-in. Golden set v18: 162 entries, false dispatch 0.0%, 0 wrong; all six new entries passed on
  the first run. Not posted live: that needs the owner's account and would publish.

## The owner's voice request: `ui.click`, `ui.type_text`, `office.new_document` (2026-10-03)

**The written reason tier 2 asked for** (Batch 2, "Not built, deliberately"). The owner, trying
voice: "open excel and select a blank workbook" must work, and vesper must work inside whatever
application it opened. Tier 1 cannot do either: a file written to disk is not the running
application showing a new, unsaved workbook, and no file operation presses a named button in an
arbitrary app. So:

- **Tier 2 (COM)** for exactly one Office operation: a new blank workbook, document or
  presentation (`Workbooks.Add()`, `Documents.Add()`, `Presentations.Add()`; the start screen's
  own "Blank ..." item when it shows). COM is initialised per worker thread; the application is
  left open for the person, never orphaned without a window. Nothing else in Office is driven by
  COM; editing cells and documents stays tier 1 (`xlsx.*`, `docx.*`).
- **Tier 3 (Windows UI Automation)** for pressing a control by its name and typing words where the
  cursor is, in any application. The control is found in the accessibility tree and invoked
  through its own pattern; with no pattern, its own reported rectangle is clicked. **Tier 4
  (screenshots, coordinates) is still banned and not used.**

All three are ACTIONs: APP_STATE, CONFIRM, `reversible: false` (vesper cannot unpress or untype;
the gate's new `acts` line says so). Offered only when the words press, type or name an Office
app (`intent.needs`), after the history showed a look-alike reaching `ui.click` by meaning alone;
measured on the 3,859 distinct imported questions (none reaches them) and golden set v19 (false
dispatch 0.0%, 0 wrong). Dependencies: the optional group `desktop` (`pywin32==311`,
`uiautomation==2.0.29`, `comtypes==1.4.17`). Not yet run against a real app by the owner: the
first live use is the measurement (`phase-4-state-of-the-build.md` section 4.13).

## `ui.act`: acting on what the app shows (2026-10-03, after the owner's first real use)

The owner: vesper "can't select a workspace if we open Excel, and it's not about Excel, it's
about any application: once vesper has seen the interface it should follow my instructions".
`ui.click` needs the control's exact name; a person says what they mean. `ui.act` is the
action-safety skill's "the model plans, it does not click" (section 2): `core/screen.py` reads
the window's real controls (tier 3, UI Automation) and one model call returns a **typed plan
against a fixed vocabulary**: click control number N from the list, type the person's own words
(grounded, never invented), press a key from `screen.KEYS` (no save, close or delete), at most 6
steps. `ui.act` checks that plan and carries it out after the gate (ACTION, APP_STATE, CONFIRM,
not reversible, step-only: reachable only through the interpreter's "screen" verdict). No
vision, no coordinates, no model-written code. Checked live in Excel ("select a workspace" →
Blank workbook; "go to the insert tab"; "press enter"), and in tests with a fake desktop
(`test_interpreter.py`). Handover section 4.14.

## The owner's assistant capabilities: `reminders.*` and `web.search` (2026-10-09)

*The owner's written request of 2026-10-09 (branch `assistant-capabilities`, from `origin/main`
at `37b1eea`): four capabilities and one fix, built in this order: `reminders.*`, `web.search`,
a shared Google sign-in, `gcal.*` and `gmail.*` (those three have their own record,
`documents/google-integration-decision.md`), and a fix to session and past-conversation recall.
The two below fit this record's pattern exactly: capabilities the owner asked for by name, each
landing with its spec, handler, verifier, tests, golden entries and a measurement, and each
reachable from the terminal and the web page alike.*

### `reminders.*`: a plain reminders and task list

`reminders.create` ("remind me to pick up the dry cleaning tomorrow", "add a task: finish the
report by Friday"), `reminders.list` ("what are my reminders"), `reminders.complete` ("mark the
dry cleaning reminder done") and `reminders.cancel` ("cancel the dentist reminder").

**Shaped like the facts memory, on purpose.** `memory.remember` is the precedent for a small
write the owner asks for in so many words: its own store (`data/reminders/reminders.sqlite`,
encrypted with the trace store's key whenever the trace store is, like the facts and the
corpus), the words read **by a rule, never a model** (`reminder_in_request`: everything after
"remind me to", "add a task:", "add ... to my to-do list"; `due_in_request`: a day and a time
the words state, such as "tomorrow", "on friday", "at 5pm", "in 2 hours", "on 12 october"), and
offered only when the words say it (`intent.needs`).

**Classified as the facts memory is, not as a file ACTION** (the brief asked to justify this
rather than default to CONFIRM): every one of the four writes only vesper's own store, never a
file, an application or anything outside the machine, which is exactly `memory.remember`'s shape
(a TOOL, in process, `side_effects: FILESYSTEM_READ` with the written reason "writes only
vesper's own store", `reversible: true`, `confirmation: AUTO`). An ACTION in vesper is a change
to the person's files, applications or the OS, planned and journalled; a row in vesper's own
store has no file to journal. Each is reversible by its opposite: a reminder made is cancelled
(`reminders.cancel`, or `vesper reminders cancel N`), a reminder done or cancelled is reopened
(`vesper reminders reopen N`), and `vesper forget` / `vesper purge` of the request that made one
removes it (its id is in that request's result, as a fact's is). What is kept is printed at
once, with the due time as read, so a wrong reading is seen immediately. A spoken request is
asked anyway (every spoken dispatch asks).

**Never a guess about time.** A time with no am or pm ("at 5") is not set: the result says so.
A numeric date ("10/12") is never read (day-month and month-day disagree). "Next week" and
"later" are kept in the words, not turned into a moment. A time alone that has passed today
means tomorrow; a day with no time is due that day. **No alert fires at the due time**: an alert
is a trigger, and enabling triggers is the owner's decision; the list shows what is due and
overdue first, and the morning briefing counts them.

**As built (deliverable 1, 2026-10-09), three things the first draft did not foresee:**

- **The word "remind" makes the gate ask.** The side-effect rules (v4, `8ba35a5ec401`) read
  "remind ..." as changing system state, that is, setting an alarm, and a request's level is
  never lower than its words' level. vesper sets no alarm, so "remind me to call the bank at
  4pm" asks once, and the gate says why: "your request mentions changing system state;
  reminders.create itself only keeps it in vesper's own store and will not do that". "add a
  task: ...", "todo: ..." and "what are my reminders" ask nothing. Lowering this would be a
  change to versioned safety rules, which needs a new measurement and the owner's yes, so it was
  not made (handover, section 5). Two honest-wording fixes to the gate came with it:
  - When only the words raise the level to APP_STATE, it no longer also says "it changes a
    running application" (the IRREVERSIBLE case already worked this way).
  - A new optional spec field, `undo_note`, is allowed only on a TOOL at NONE or
    FILESYSTEM_READ. It replaces "nothing to undo: it changes nothing" with how to take the
    change back ("vesper reminders cancel N").
- **A reminder the rules cannot place is answered by a rule, not a model.** "cancel the
  reminder" names no reminder, so `reminders.cancel` is not offered. In the manual check a model
  then answered "I cannot manage reminders yet", which is false. `interpreter.reminder_reply`
  (the precedent is `download_reply`) now says what is missing (a number or some of its words),
  and "remind me" with nothing after it asks what to remind.
- **"remind me what the capital of peru is"** is a question, and no reminder rule takes it.
  The mood reader still reads "remind" as an instruction, so it goes to the wish list, not to a
  model: the same limit as `neg-53..56`, recorded as the known miss `neg-82`.

Measured on AC through the Executor (the handler and its checks), 30 runs after 3 warm-up, on a
scratch store of 50 or more open reminders: create p50 7.1-7.6 ms (p95 7.7-8.6), list 5.2-5.7
(5.9-6.6), complete 6.9-7.9 (7.1-9.4), cancel 7.3-7.6 (8.0-8.1), over two runs. The store was
not encrypted; SQLCipher adds about 0.4 ms each time a store is opened.

**`reminders.create` 1.1.0 (2026-10-10, a live miss).** The owner said "Set a reminder at 7am
today that I have a call with Plumber" into the page, and a model answered "I cannot set
reminders yet". The reader wanted "to/for/that" right after "a reminder", so the time in between
made the request unreadable, and `intent.needs` held the capability back.
- The reader now takes a time between the noun and the connector, or before the noun ("set a
  6pm reminder"). What stands there must all be a time, as with "remind me ... to".
- The trigger allows "can/could you" first and a time before the noun.
- `interpreter.reminder_reply` answers an unreadable reminder request by rule. A repeating one
  is said to be not kept yet; it is never denied.
- Golden set v34; the handover's section 4.8.

**`reminders.create` 1.2.0 (2026-10-10, the same morning).** "can you set the reminder at 8.50am
today that ..." still missed on two points:
- "the" before "reminder": the reader and the trigger now take "the" and "my" as they take "a".
- "8.50am", the dot speech-to-text writes: it now reads as 8:50 when am or pm follows. "3.5 pm"
  is still refused, never read as 5 pm.

Golden set v35; the handover's section 4.9.

### `web.search`: a general web search, through Tavily

One TOOL: "search the web for X", "google X", "look up X online" -> up to 10 `{title, url,
detail}` results. **A search API, never browser automation** (tier 4 is banned).

**The provider is the owner's choice (asked 2026-10-09): Tavily.** Checked that day against the
providers' own pages: Brave Search, the brief's first candidate, ended its no-card free tier in
February 2026 (a $5 monthly credit, about 1,000 searches, then $5 per 1,000 billed to a card with
no default cap), and its terms require a plan with storage rights to keep results, which
vesper's trace does. Tavily gives 1,000 free searches a month with no card, and authenticates
with an `Authorization: Bearer` **header** (a POST to `https://api.tavily.com/search`), so the
egress gate's credential-named-parameter rule needs no exception (the Hugging Face exception is
not reopened). One basic search is one credit; vesper asks for basic results only and never for
Tavily's generated answer (`include_answer: false`): the results are pages, not a model's words.

**What leaves**: the search words, to `api.tavily.com`, after they pass the egress gate at
NORMAL as typed (the `_check_words` rule every lookup follows). The key is the vault entry
`tavily_api_key` (`vesper secrets set tavily_api_key`), revealed only as the header. It runs in
process (`sandbox: false`, the written reason: the key is read from the vault in process, as
`social.post_bluesky` reads its own, and never written into a sandbox child's request file).
Classified like the other read-only lookups (`arxiv.search`, `gh.search_repos`): `NETWORK`,
reversible, `AUTO`. Anti-triggers keep a paper, a model or a repository with `arxiv.search`,
`hf.search` and `gh.search_repos`, and keep "search my files" and "what did I ask you" with the
owner's own files and past conversations: those words must never be sent to a search engine.

**As built (deliverable 2, 2026-10-09):**

- **Offered only when the words ask for the web.** `web_query_in_request` is a rule in
  `core/parameters.py`, and the capability needs it (`intent.needs`), so no trigger, ranking or
  model reading can reach it otherwise. It accepts these forms:
  - "search the web, the internet or online for X";
  - "do a web search for X", or "web search: X";
  - "google X";
  - "look up, find or search X online, on the web, or with Google".
- **What it turns down.** "google" followed by one of Google's own products ("google drive is
  not syncing") is not a search. Any mention of the owner's own files, mail, calendar, notes or
  past questions ("my documents", "what did I ask") is never searched. A question that never
  says "the web" is not one either: "cheap flights to delhi" stays on the wish list, and "how do
  web search engines rank pages" goes to a model.
- **Measured routing.** All seven new dispatch entries go by trigger. A paper search stays with
  `arxiv.search`.
- **No change to `web.py` was needed.** `web.post_json` already sends a header on one request,
  and refuses rather than follows a redirect. A test answers with a redirect and checks that
  it is refused and that the key reached only `api.tavily.com`.
- **What comes back.** The results are untrusted. Only `http` and `https` addresses are listed,
  once each. The web page links them with `noopener noreferrer`; `javascript:` is dropped.
- **The check is new.** `web_results_hold` has no fixed host, because results come from
  anywhere: each must be an ordinary address, appear once, carry a title, and answer the words
  asked, with no more results than were asked for.
- **Golden set v30.** `neg-16` was flipped with the owner's approval (asked that day). Its old
  job, keeping a search of the owner's files away from the web, passes to the fresh `neg-87`.
- **Measured live (AC).** Ten searches went through the executor, 3 s apart: 10 of 10
  verified, five results each. p50 was 2,143 ms and the slowest 3,409 ms, and each cost one
  of the free plan's 1,000 credits.

## The owner's awareness request: trigger control, self-knowledge, the views in words (2026-10-10)

*The owner's written request of 2026-10-10 (branch `voice-and-awareness`, from `origin/main` at
`a05b99e`; handover `documents/voice-and-awareness-state-of-the-build.md`), its third part.
Written before any of its code. Like the pieces above: capabilities the owner asked for by name,
each with its spec, handler, verifier, tests, golden entries and a measurement.*

**Trigger control in words.** Today `vesper triggers pause | resume | enable | disable | promote
| demote` are terminal commands only, and nothing in the registry reaches them: "pause my
triggers" said or typed scored `reminders.list` at 0.711 and asked which reminder capability was
meant. They become ACTIONs through the ordinary resolver (invariant 4: one contract for
everything executable): `triggers.pause` and `triggers.resume` (the kill switch, the
`data/triggers/PAUSED` file), `triggers.enable` and `triggers.disable` (one trigger),
`triggers.promote` and `triggers.demote` (one step on NOTIFY_ONLY, CONFIRM, AUTO). Each writes only
vesper's own trigger state, never a person's file, and is reversed by its opposite, as
`app.forget` and `app.allow` are; each is an ACTION because what it changes acts later, unattended,
on the person's files.

- **CONFIRM at least, every time.** The terminal commands ask nothing, so this is never easier
  than typing them; the deferred table of `documents/ui-frontend-decision.md` ("enabling must
  never get easier by accident") stays true: a request in words always meets the gate.
- **Promotion is the one place to be careful.** `triggers.promote` enforces **the same
  earned-promotion criteria the CLI does, from one shared function** (10 firings at the current
  level in 30 days, none failed, declined or undone; `vesper triggers promote`'s own rule, moved
  where both can call it), and the same AUTO refusal for an IRREVERSIBLE or ALWAYS_CONFIRM
  capability, which the bus checks again at every firing. Not yet earned is a refusal in the plan
  that says what is missing ("3 more firings at NOTIFY_ONLY"), never a shortcut. **The owner's
  answer (2026-10-10): a promotion is confirmed by a typed yes only**: `triggers.promote` is
  ALWAYS_CONFIRM, so a spoken yes never promotes (the gate's `not_by_voice`); demoting, pausing,
  enabling and disabling stay CONFIRM, and a spoken yes is enough for those.
- **A folder is never guessed.** A watched-folder trigger is enabled on the folder the words
  name (an existing folder, absolute, through the watcher's own refusals), on the folder
  already recorded for it, or not at all: the plan says which folder and asks.

**As built (2026-10-10):** `capabilities/actions/triggers.py` (the six ACTIONs: a plan whose
changes carry their own `undo` sentence, so the gate never promises `vesper undo` for them),
`triggers/promotion.py` (the rule, now also `vesper triggers promote`'s), `triggers/named.py`
(which trigger the words name: the id's own words, the word "trigger" required, two as likely a
question), `triggers/listing.py` (the rows the page's Triggers view and `triggers.list` share),
`triggers/watchers.folder_for` (the folder rule, now also the CLI's), checks
`trigger_state_as_planned` and `trigger_listing_holds` (each reads the store back). Measured
through the Executor on AC, 30 runs: pause and resume 5-6 ms, enable, disable, promote and demote
21-36 ms p95, the listing 54/67 ms; the first promotion in a process also reads every capability
spec once (~0.5 s). Live on a scratch home, dry runs: each request reached its capability, the
gate showed the change and how to take it back in words, and "automate the downloads trigger"
was refused in the plan: "0 firing(s) at NOTIFY_ONLY in 30 days; 10 are needed to judge it (10
more)". Golden v36: trg-01..09 and neg-200..204.

**Self-knowledge.** "What can you do" (`core/interpreter.capability_summary`, a rule since
2026-10-03) is extended, not replaced: the count read from the registry at the time of asking,
never a number from a document; the triggers and their states; and what each view holds. It
quotes no request of the owner's (the wish list is counted, not read out).

**As built (2026-10-11):** the rule had sat behind stage 7's conditions for a model. So a typed
"what are your capabilities" that nothing came near went to a model's guess, and offline or with
no model the request was never answered. It now runs before stage 7 wherever it is asked
(`orchestrator._what_it_can_do`). The answer keeps its first sentence and adds:

- every category in the table's order (23 of 66 offerable capabilities had none);
- the views that are registered, with how to ask for one;
- the counts read now (`interpreter.state_now`): the wish list's size (`TraceStore.unmet_count`,
  never the words), active jobs, the triggers with how many are enabled and whether the kill
  switch is on, and the models available, with keys by name.

A count that cannot be read is left out. The answer cache never serves a reply a rule wrote.
Measured on battery: ~60 ms warm, ~0.3 s the first time in a session.

**The views in words.** The informational colon commands get a thin TOOL each, calling the very
function the colon command calls, so "what's on my wish list", "what jobs are running", "give me
my briefing" and "which models can you use" dispatch through the resolver: `gaps.list`,
`jobs.list`, `briefing.give`, `models.list`, and `triggers.list` for "what triggers do I have".
The colon commands stay as they are (same function, no new logic). **What a listing may quote**:
a TOOL's result is stored in its request's trace row, so the wish list quotes only requests rated
NORMAL; one rated HIGH or CRITICAL is counted, never copied into a row whose retention would
outlive it.

**As built (2026-10-10):** `capabilities/tools/awareness.py` holds the four handlers. Each calls
the function its colon command calls: `cli/gaps.build_report`, `JobStore.recent`, `cli/briefing`'s
gather, render and mark, and `model_registry.selectable`, with keys read by name. Each has a check
in `verify/checks/awareness.py` that reads the result back. `TraceStore.unmet_requests` now
returns each row's sensitivity.

**Each view needs words that ask for it**, a rule in `core/parameters._ASKED_READERS`:

- `gaps.list`: "wish list" or "couldn't/can't do".
- `briefing.give`: words asking what happened.
- `models.list`: words asking which models vesper has or uses.
- `triggers.list` 1.1.0: "trigger" or "automation".

The rules came from a replay of the owner's store, counts and capability ids only. Meaning alone
had sent questions about choosing a model for a task, and a request for the owner's reminders, to
these views. With the rules, against the branch's base, 0 of 4,274 replayed decisions change.

Measured through the Executor on AC, p50/p95:

- `gaps.list`: 516/569 ms, mostly the local embedder that groups by meaning.
- `jobs.list`: 7/9 ms.
- `briefing.give`: 25/33 ms.
- `models.list`: 3/3 ms.

Golden v37 adds awr-01..08 and neg-205..208.

**Undo, last and with care.** Measured before anything was built: no session cue covers "undo
that", which scored `reminders.cancel` at 0.708 and "undo my last change" at 0.749 (both asked,
neither ran). A wrongly dispatched undo is a real mutation; what is built for it, if anything, is
decided after the rest, with its own measurement.

**Decided (2026-10-11): nothing undoes by words for now.** In the owner's 544 live requests, none
asked vesper in words to undo its own work. The owner typed `vesper undo` 10 times. The one
spoken "undo" clicked an application's own Undo button through the screen route, and it worked;
a vesper "undo that" would compete with it. `vesper undo`, `:undo` and the page's Undo view
remain the way. A typed undo request lands on the wish list, so demand would show there. The
probe also found `triggers.pause`/`.resume` dispatching "pause everything" and "turn everything
back on" without the word "trigger". Both now need it (1.1.0), and golden v38 holds those
phrasings (neg-209..214).

## The knowledge, memory, loops and humanizer plan (2026-11-08)

**The owner approved `documents/knowledge-memory-loops-humanizer-plan.md` (P0-P12) and asked for
all of it to be built.** That plan is the written decision for the capabilities it names
(`knowledge.*`, `humanize.*`, `build.*`, and the self-knowledge answers); section 9 of it maps each
to the rule it lives under. Every other rule stands: each new capability still ships with its spec,
handler, check, tests, golden entries and a measurement, and nothing in it relaxes an invariant.
