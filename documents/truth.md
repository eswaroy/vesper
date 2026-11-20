# Truth maintenance (signature capability S8)

Built 2026-11-20 on branch `sig-s8-truth`. The plan is section S8 of
[signature-capabilities-plan.md](signature-capabilities-plan.md).

## What it gives the owner

When something vesper told the owner stops being true, it says so:

> An answer from 18 Nov drew on plan.md > Plan > Deadline, which has changed since.
> You asked: when is the report due
> That place now reads: The report is due on the 21st of March.

## How

**What an answer stood on is recorded when it is given.**
- **A grounded answer** keeps, in its own trace row (`plan_json.corpus.cited`), each passage of
  the owner's files it actually cited, by the `[n]` in its text: the chunk, the file, the heading
  and a SHA-256 of the passage's text.
- **A library answer** keeps each passage it showed (`plan_json.knowledge.cited`), hashed over the
  whole stored passage, not the cut one shown.
- The hash, never the words, is what is kept.

**The index is a stated query, not a store.** The answers that used a source are found by a query
over the trace store's own rows, so forget and purge reach them with the trace, and nothing new
holds the owner's words.

**The check is a rule, never a model** (`core/truth.check`). For each answer in the owner's
window (30 days; `vesper truth window N`), not rated bad:

- **holds:** the file (or the book) still has a passage with the same text, wherever it now sits.
  A file edited elsewhere, or simply re-indexed, changes nothing.
- **changed:** the file is still indexed but no passage has that text. What the passage under
  the same heading says now is shown on the laptop, never said aloud.
- **removed:** the file is gone from the disk, or the book from the library.
- **not flagged:** a file the owner took out of the index but which is still on the disk. That
  was a choice, not a change in the file.

**"Only answers you kept or rated", interpreted** (the owner delegated design decisions; recorded
here): an answer is watched while it is within the window and not rated bad. A good rating keeps
it watched; a bad one means the owner already set it aside. Nothing else is watched: not ordinary
model answers (they cite nothing), not answers before S8 (see below).

**Answers from before S8 are left alone.** They recorded chunk ids only, and a chunk's id
changes whenever anything in its file changes. Checking them would flag every passage of every
edited file, the noise the plan says to avoid.

## Saying it

- **`vesper truth`** lists what no longer holds, newest first.
- **`vesper truth show N`** shows one: the date, the place, the owner's question, what that place
  says now, and `vesper trace ID` for the answer as given.
- **`vesper truth window [DAYS]`** shows or sets the window.
- **Notices** go through the one attention policy (W08) as the kind `answer.stale`, from a fourth
  source, `attention.truth`. It is **off until the owner types `vesper triggers enable
  attention.truth`** (NOTIFY_ONLY, at most once an hour). A notice says no word of the file:
  "An answer I gave on 18 Nov drew on a passage that has changed since. Type `vesper truth` to
  see it." The same finding is one notice. A notice whose passage was put back, or whose answer
  was forgotten or rated bad, is no longer true and is settled by the policy (`still_relevant`).
- **The night shift** checks it daily (`truth.check`, reads only, counts only). A stale answer
  makes the morning sentence say the night found something.

## On the page

**Answers that changed** (menu > Insight, `:truth`) lists each finding with the commands to copy
(seeing one in full, the window, switching notices on). On the paired phone, the owner's question
and what the file now says are withheld; only where and when are shown. The menu line reads
"every recent answer still holds" or "N answers may no longer hold" in the warn tone.
**Nothing on the page changes the window or switches notices on** (tested).

## Evidence

Measured 2026-11-20, on battery.

- **"On a scratch corpus, every planted change to a cited passage flags its answers and no others":
  met.**
  - Three files indexed by the real indexer: six answers.
  - Planted:
    - one cited passage edited;
    - a passage beside a cited one edited;
    - a file deleted.
  - Exactly the four answers that cited the edited passage, the edited one's neighbour (cited by
    its own answer) or the deleted file were flagged.
  - Not flagged: the answer citing an unchanged passage in the edited file, nor the one citing an
    unchanged passage in the other edited file.
  - Putting the passage back settles it. A file taken out of the index but still on the disk is
    not flagged. The library's passages behave the same way (changed, then removed).
- **"Notices go through the existing attention policy": met.** One notice for a repeated finding,
  no word of the file in it (tested against the file name, the heading, the old and new values
  and the question), settled when it no longer holds.
- **End to end:**
  - the real grounded answer path records the cited passage's hash (`tests/test_grounded.py`),
    and the real library path records each shown passage's whole-text hash
    (`tests/test_knowledge_request.py`);
  - live in a scratch home: a corpus indexed with the real bge-small, a recorded answer, the
    cited passage edited and re-indexed;
  - `vesper truth` and `show` give the line above, and the check takes 18 ms;
  - the page was checked live in headless Chrome, with no console errors.
- **No model is called** (tested: the provider call raises during the check).
- **Tests:** `tests/test_truth.py`, 15 tests, plus page tests.
- **Mutation check:** nine rules were broken one at a time, and each made a test fail:
  - never flag;
  - ignore the hash;
  - an unindexed file counted as removed;
  - no window;
  - bad ratings kept;
  - every excerpt counted as cited;
  - the library never flags;
  - a notice never settles;
  - the phone shown the owner's words.
- **No routing change:** golden v81 957/996, 0 wrong; attack catalogue 24, 0 breached.

**Not built:** the plan's other examples, a brief whose paper has a newer version, a report whose
spreadsheet changed, and an agenda whose event moved. Each needs its own fingerprint at answer time
(an arXiv version, a workbook hash, a Google event `etag`). The same check could carry them.

**Not checked live:** the owner's own answers. None of theirs carry fingerprints yet, so there is
nothing to check until they ask their files something new.
