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

## Batch 2 — proposed, not built: Office files and opening things

The owner's other requests, with what each needs before it can land:

| Request | Tier-1 design | Before building |
|---|---|---|
| Work in Excel files (read, write cells, formulas, sheets) | `openpyxl`, an ACTION that plans cell/sheet changes; existing files go through `journal.overwrite` (backup first) | `openpyxl` is not a dependency yet (wheels only, in `.venv/`). A fixed operation vocabulary, not free-form |
| Work in Word files (append, replace text, headings, tables) | `python-docx` (already installed), same journal path | Same. Formatting-preserving replace is the hard part; state the limits |
| "Open Excel / Word / this file" | `os.startfile`, an APP_STATE ACTION, `CONFIRM`, Windows-only code in `capabilities/actions/` | **Needs the owner's approval to flip `neg-14`** ("open this document in word", which expects no capability because `app.open` was swapped out), and a replacement negative that tests a real risk |
| Full COM control of a running Excel/Word | Tier 2 | Only with a written reason tier 1 cannot do it (live recalculation, macros, charts) |

**Not a capability:** switching model providers. `vesper ask --provider groq "..."` already
exists; what is missing is convenience (a way to list and choose models). It is a CLI change,
not a capability, and any change of a pinned model stays a measured decision in
`core/provider_config.py`. The note that `gemini-3.5-flash-lite` "is not that efficient"
is fair: it was chosen for time to first word (1.5 s against 17–20 s for the full Flash models
on the free tier), not for answer quality. A new measurement, on quality as well as latency,
is the way to change it.

## Environment note

The repository moved from another user profile to this one, which broke the virtual
environment (it records the interpreter's absolute path). It was rebuilt with
`py -3.12 -m venv .venv --clear` and `pip install -e ".[dev,tools]"`; `data/` and `tools/`
were untouched. The baseline reproduced exactly before anything was changed: 1,412 tests,
ruff clean, 10 specs valid, golden set version 3 at 93.0% / 0.0% false dispatch.
