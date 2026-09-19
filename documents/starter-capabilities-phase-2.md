# The Phase 2 starter capabilities — step 5

*2026-09-18. The four capabilities that complete the starter twelve
(`documents/starter-twelve-swaps.md`): `fs.organise`, `fs.search`, `web.fetch_clean`,
`paper.fetch`. Each section is written when its capability lands.*

## `fs.organise` — the Phase 2 exit criterion

*Spec `capabilities/specs/actions/fs_organise.yaml`; handler
`capabilities/actions/organise.py`; check `organised_by_rule`.*

Moves the files at the top of a folder into subfolders by fixed rules — **by type**
(extension → Documents, Images, Spreadsheets, Presentations, Audio, Video, Archives,
Installers, Code, Other), **by date** (`YYYY-MM` of the modification time), or **by type
and date** (`<category>/<YYYY-MM>`). Left alone, always: subfolders (so a project folder
on the desktop is never touched), hidden and system files, downloads still in progress,
Office lock files. A taken name gets a number (`report (1).pdf`), never an overwrite;
existing category folders are reused. An ACTION (step 4): read-only plan, the gate
shows every move and always asks (`confirmation: CONFIRM`), every move journalled,
`vesper undo` reverses the request.

**From the request.** Two new extractor sources, both generic (no capability id):

- `folder_in_request` — a written folder path, or a Windows known folder named in words
  ("my downloads", "desktop", "my documents", …), located by `SHGetKnownFolderPath`, which
  follows redirection (OneDrive, another drive). Never assumed to be `~/Downloads`. Two
  folders, or one Windows cannot locate, is a question.
- `choice_in_request` — an enum value written as words: "by type and date" is one choice
  (`type_and_date`), "by date and type" too; the longest phrase wins.

**Only for instructions.** The spec declares `intent.mood: instruction`, and the resolver
then offers `fs.organise` only when the request contains an instruction clause (step 1's
mood reader). "how should I organise my downloads folder" matched by trigger *and* scored
0.945 by embedding; it now matches nothing. Both the trigger and the embedding route are
covered: fixing the regex alone would have left the embedding to dispatch it.

**Measured.** A 50-file folder by type and date, 20 runs through the executor (plan,
journalled apply, verification): p50 188 ms, p95 213 ms. 306 changes: plan 0.48 s, apply
1.2 s. On a scratch copy of the fixture (a path with a space and "ñ"): dry run, confirmed
run, verified, and `vesper undo` put back 16 of 16 changes.

**The golden set, version 2.** `neg-13` ("organise my downloads folder by type and date")
expected no capability because `fs.organise` did not exist; the owner approved flipping it
to a dispatch (dispatch only, never executed) and adding `neg-15` ("how should I organise
my downloads folder", expects no capability). Version 2: routing 92.9% (52/56), recall@1
95.2% (40/42), false dispatch 0.0%, refusal 85.7% (12/14). Not like-for-like with
version 1 (`documents/golden-set-phase-1.md`).

**Found while building it, fixed:**

- **Ambiguity fell back to the default.** "by type or date" names two choices, and the
  extractor applied the default whenever no single value was found. A default now applies
  only when the request says nothing; two values are asked about (every source).
- **The undo preview said "cannot" for steps that then succeeded** — a folder vesper made
  is empty by the time it is removed, once the moves out of it are reversed. The preview
  now accounts for the steps before each one.
- **Change lists repeated the full folder path on every line.** The gate and the result now
  name the folder once and write each change relative to it — the same exact files.
- **A trigger for a written path.** A long quoted path pushed the folder word out of reach
  of the first trigger and diluted the embedding (like `path-03`); "organise" followed by a
  drive path now triggers directly.
- **`capabilities/actions/ruff.toml`**, which `pyproject.toml` asked for once the folder
  existed: it lifts only the Windows-module bans (probed both ways).

**Choices made under the standing rules:**

- The rules are fixed in code (categories, month granularity, what is left alone), not
  configurable, so the same folder always gets the same plan.
- Only top-level files move: organising a folder never reaches into its subfolders.
- `neg-15`'s phrasing is the owner's: the history has no how-to about organising a folder
  (4 questions mention organising files or folders; none asks how), and inventing one
  labelled as sourced would break the golden set's provenance rule.
- The real exit test on the owner's Downloads is the owner's to run: a dry run would print
  private file names into the session, and a real run moves their files.

## `fs.search` — which files are called this, and which mention it

*Spec `capabilities/specs/tools/fs_search.yaml`; handler `capabilities/tools/files.py`;
check `search_results_hold`.*

A read-only TOOL. One search, two answers, both from ripgrep: files whose **names**
contain the term (`rg --files`), and **lines** that contain it (`rg --json`, fixed string,
case-insensitive, at most 3 per file). ripgrep's defaults decide what is searched —
hidden files, `.gitignore`d files and binary files are skipped. Results are capped at 50,
and a capped result says so. Nothing is written, not even into the run folder. The result
can hold lines from private files; it stays local (no network, `max_sensitivity:
CRITICAL`). The check re-derives every claim from the disk: each named file exists and
carries the term, each quoted line is that line of that file and contains the term.

**ripgrep** is the official prebuilt 15.1.0 release in `tools/ripgrep/`, verified against
its published SHA-256 (`SOURCE.txt`), resolved through `KNOWN_BINARIES`. The PyPI package
has no Windows wheel: pip tried to build it from source, which pulled a Rust toolchain
into a cache outside the repo and failed; nothing was installed that way.

**From the request.** The folder is `folder_in_request` (a path or a known folder). The
term is a new generic source, `term_in_request`: a quoted phrase, or the words after the
**last** marker ("mentions", "containing", "named", "called", "about", "for", …), stopping
before "in <folder>"; leading filler ("the", "word") is dropped. "search my files for the
one that mentions the invoice" looks for "invoice" — and asks which folder, because "my
files" names none vesper can locate. No term, or no folder, is a question.

**Not restricted to instructions**, unlike `fs.organise`: "which file mentions the
invoice?" is a request to search, and answering it means looking. A question *about*
searching ("how do I search inside files on windows") falls below the floor through an
anti-example.

**Measured.** Sandboxed and verified through the executor, a 500-file tree (~500 KB of
text in 10 folders, 72 files matching, capped at 50), 20 runs: p50 228 ms, p95 321 ms.

**The golden set, version 3** (owner-approved). `neg-12` now expects `fs.search` (dispatch
only). Its replacement negative, `neg-16` ("search the web for the latest python release
notes", from a real "@Web search" request), tests the risk `fs.search` introduces: a web
search must not become a search of the owner's files. The first candidate, "how do I find
the file path of the jdk" (the history's only how-to about finding files), was rejected by
the owner: it passed only by scoring 0.675, under the floor, and the design does not
require refusing it. Version 3: routing 93.0% (53/57), recall@1 95.3% (41/43), false
dispatch 0.0%, refusal 85.7% (12/14).

**Choices made under the standing rules:** both answers from one tool rather than two
capabilities (the twelve holds one `fs.search`); ripgrep's own skip rules rather than
custom ones; three lines per file; a cap that is reported, not hidden.
