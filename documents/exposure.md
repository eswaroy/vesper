# The exposure map (signature capability S6)

Built 2026-11-20 on branch `sig-s6-exposure`. The plan is section S6 of
[signature-capabilities-plan.md](signature-capabilities-plan.md).

**The owner's decision Z5 (2026-11-16): Downloads and Documents** are the defaults. Any other
folder is read only when named.

## What it answers

Where on this machine do my identifiers live, and which of those places are risky?

`vesper exposure` (or `--folder DIR`, repeated) lists the files that hold:

- **card** numbers;
- **identity** numbers (Aadhaar, PAN, US SSN);
- **keys** in their known formats;
- **passwords** (a secret-named assignment, a connection string's password).

Each file is listed with how many of each kind it holds, and marked when it sits somewhere risky:

- **synced to the cloud:** inside OneDrive (by its own environment variables), Google Drive,
  Dropbox or iCloud;
- **in Downloads;**
- **in a repository** (a git work tree).

`vesper exposure move N --to DIR` moves one away. It is typed at a terminal, asked first, made
through the undo journal, never over a file, and `vesper undo` takes it back.

## Rules

- **Rules only; no model reads a file.** The egress gate's own detectors (`EgressGate.classify`
  and the redactor) find the kinds. Overlapping finds count once, the longest first:
  `GITHUB_TOKEN=ghp_...` is a key, not also a password, and an Aadhaar-shaped run inside a card
  number is not counted.
- **What is read:**
  - the corpus's readers for PDF, Word, Excel, PowerPoint and notebooks;
  - any other file as text, by its byte-order mark, unless its first 8 KB hold a NUL byte (it is
    binary).
- **Size caps:** 20 MB for documents, 5 MB for text.
- **Unlike the corpus,** files named like credentials (`.env`, key files) and files a
  `.gitignore` hides **are** read: that is where keys and passwords live. Dot-folders such as
  `.aws` and `.ssh` are read too.
- **Never read:**
  - `.git` and the tool folders (`node_modules`, virtual environments, caches);
  - links and junctions (they lead elsewhere);
  - cloud placeholders (opening one would download it);
  - vesper's own folders.
- **Refused as a folder to scan** (the corpus's own refusals): a relative path, a missing folder,
  a drive root, a system folder, the home folder itself, AppData, vesper's own folders.

## Never a value

- A report holds places, kinds with counts, and risks. It is written only to vesper's private
  `data/reports/` (`exposure-<time>.json`).
- The trace row (`exposure.scan`) holds counts only: how many folders, files read, places, places
  per kind and per risk, and reasons for skipping. It never says which folder.
- The page shows the report, never a value.

## On the page

The **Exposure** view (menu > Insight, `:exposure`) shows:

- the latest report, with how many files hold identifiers and how many are in risky places (in
  the warn tone);
- a table of number, kinds, where it is risky, and the file;
- the commands to copy: scan, scan a folder, move a place away.

**The page never scans**, since a scan reads the owner's files (tested). The menu line reads "no
scan yet", "N files hold identifiers", or "N risky places hold identifiers" in the warn tone.

## Evidence

Measured 2026-11-20.

- **"Every kind found at 100% on a planted folder": met.** 20 generated values of each of five
  detector kinds (card, Aadhaar, PAN, SSN, key), each alone in its own file across text, CSV,
  JSON, `.env`, Word and Excel: **100 of 100 found**, each as its own kind. Passwords are found
  in their own fixture (`DB_PASSWORD=...`). Every value is generated (`canaries.generate`):
  synthetic, never real.
- **"0 values in any trace or report": met** (tested on the report file, the trace row and what
  the page is given).
- **"Nothing scanned that you did not name": met.** Only the named folders are read (tested by
  watching every file read); the defaults are exactly Downloads and Documents; refused places are
  refused before anything is read. That test replaces the walker with one that fails, so even a
  broken refusal reads nothing.
- **Tests:** `tests/test_exposure.py`, 16 tests, and a page test in `tests/test_ui_views.py`.
- **Mutation check:** five rules were broken one at a time, and each made a test fail: refused
  places, never-read folders, overlapping finds counted once, never moving over a file, synced
  folders marked. The binary-file rule's own test plants a binary file holding a card number and
  checks it is not reported.
- **Page:** checked live in headless Chrome against a scratch home: the S2 decoy file was found as
  1 card, 3 identity numbers and 1 key (its email and phone are out of the map's scope by design),
  with no console errors.

**An incident during this work, said plainly:** an early version of the mutation check removed the
folder refusal while the refusal test still walked what it was given. For several minutes it read
files under this machine's home folder and drive root in memory, in a test process. Nothing was
written, saved, traced or sent, and the run was stopped by hand. The refusal test now replaces the
walker with one that fails, so this cannot happen again.

**Not checked live:** a scan of the owner's own Downloads and Documents. That is the owner's
command.
