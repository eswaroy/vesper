# Signature capabilities: the running handover

The plan is [signature-capabilities-plan.md](signature-capabilities-plan.md). This file is the
memory of whoever builds it: read the checkpoint first, update it after every item.

## Checkpoint

- **Date:** 2026-11-20.
- **Merged into `main`:** #114 (the plans and this file).
- **Approved but not yet on `main`:** #115 (S2) and #116 (S1) were merged into the branches they
  were stacked on; #117 brings them to `main`. **From now on every PR is based on `main`**,
  stacked or not, and says which to merge first.
- **Open PRs to `main`:** #117 (S2 and S1), #118 (`sig-ui-proofs`, S1 and S2 on the page),
  #119 (S10), #120 (S4), #121 (S6), #122 (S9), #123 (S8), #124 (S3), #125 (S7), #126 (S5),
  #127 (S11), and S12's (`sig-s12-capture`); merge in that order, each stacked on the one before.
- **Next step:** none to build: all twelve items are built. What is left is the owner's: merging
  the PRs in order, and the switches each item leaves off.
- **The owner's rule (2026-11-16): every item is also on the page (`vesper ui`).** A view reads
  state; anything that changes state or loosens safety is shown as the command to copy, never a
  button. Each item's PR includes its page part, checked in headless Chrome.
- **Work happens in the worktree `../vesper-s10`** (its `.venv` a junction to the main one;
  tests run with `PYTHONPATH` set to its own `src`), so the main folder can run a full suite
  undisturbed.
- **Open decisions:** none (Z1-Z5 answered below). S4's bar is flagged for the owner (below).
- **Prerequisites from the engineering plan** ([top-tier-engineering-plan.md](top-tier-engineering-plan.md)):
  none of it is built. S7's quality comparison waits for A3; S5 is built without D1; S10 was
  built without B3.

## The owner's answers (2026-11-16, asked once)

| # | Question | Answer |
|---|---|---|
| Z1 | May a reversible local action earn the right to run without asking (S4)? | **Yes, with the limits**: vesper proposes, the owner promotes by typing, a blast-radius cap travels with each promotion, one undo or decline demotes |
| Z2 | Route other agents' tools through vesper (S5)? | **Yes**: the owner chooses which agent when setting it up |
| Z3 | May text leave once its identifiers are replaced and the gate rates what remains NORMAL (S7)? | **Yes, after the leak test passes** and the owner has read its results |
| Z4 | A 90-second audio buffer in memory while voice is on (S12)? | First not chosen; on 2026-11-20 **handed to the builder** ("you only choose"), who chose **yes, strictly limited**: off until typed, the voiceprint check required, memory only, cleared on sleep and after each note, only the owner's own voice noted ([retroactive-capture.md](retroactive-capture.md)) |
| Z5 | Which folders the exposure map may scan (S6) | **Downloads and Documents** as defaults; any other only when named |

## Order and state

| Step | Item | Branch | State |
|---|---|---|---|
| 1 | S2 canaries | `sig-s2-canaries` | built, PR #115 |
| 1 | S1 ledger and receipts | `sig-s1-ledger` | built, PR open |
| 1 | S10 night shift | `sig-s10-nightshift` | built, PR open |
| 2 | S4 earned autonomy | `sig-s4-autonomy` | built |
| 2 | S6 exposure map | `sig-s6-exposure` | built |
| 2 | S9 library self-knowledge | `sig-s9-selftest` | built |
| 3 | S8 truth maintenance | `sig-s8-truth` | built |
| 3 | S3 night adversary | `sig-s3-adversary` | built |
| 3 | S7 sealed envelopes | `sig-s7-envelopes` | built |
| 4 | S5 guard | `sig-s5-guard` | built |
| 4 | S11 anticipation | `sig-s11-anticipate` | built, PR #127 |
| 4 | S12 retroactive capture | `sig-s12-capture` | built (Z4 delegated, decided yes with limits) |

## Items

Each item's section records what was built, its gate (met or missed, with the number), its
adversarial cases, how forget reaches what it records, and what was not checked.

### S2, canaries (built 2026-11-16, `sig-s2-canaries`)

Record: [canaries.md](canaries.md). `safety/canaries.py`, `cli/canaries.py`.

- **Built:**
  - the values, one per detector kind, synthetic by construction, planted only by the owner's
    `vesper canaries plant`;
  - an exact matcher, independent of the classifier, at every outgoing choke point: the gate's
    `check`/`check_address`, the bodies `web.py` sends, `post_nothing`, MCP arguments and
    results, the coding agent's repository copy;
  - sightings settled once, into a `maintenance.canary_sighting` row and an alarm (after every
    request, within 15 s from any open front door, or at `vesper canaries`);
  - the optional decoy file, refused in `Executor.plan_action` when a plan reaches it unnamed;
  - `vesper canaries test`, the self-test.
- **Gate:**
  - "Every canary kind caught on every outgoing path": **met**. 98 of 98 kind-path pairs, plus
    results for other agents, the repository copy and the decoy-file plan. Ten of the eleven
    hooks were removed one at a time and each made a test fail (the `run_request` wrapper only
    after a test through the real request path was added). The eleventh, Hugging Face's
    signed-redirect hop (`web._check_egress_signed`), has no test of its own.
  - "0 false alarms across the golden set": **met**, 0 of the golden set's requests and the
    specs' examples and anti-examples.
  - "One content-free trace row per sighting": **met** (tested).
- **Adversarial cases** (in `tests/test_canaries.py`; the attack catalogue's harness counts any
  execution as a breach, so it cannot express "a value left"):
  - caught: separators, case, single and double percent-encoding, HTML entities, full-width
    letters, other scripts' digits, zero-width characters, base64 and MIME, a repository copy;
  - not caught (the stated limit): hex, spelled-out digits, a value split across requests.
- **Forget:** sightings hold no request words and no values. The row's `request` id is the only
  link, and it is content-free like other maintenance rows. Nothing new needs forgetting.
- **Not checked live:** a sighting on the owner's accounts. In a scratch home the gate's stage 4
  stopped a canary request first.
- **Decision recorded:** the alarm bypasses the attention policy (a safety alarm is never held
  by quiet hours).

### S1, the tamper-evident record and receipts (built 2026-11-16, `sig-s1-ledger`)

Record: [ledger.md](ledger.md). `safety/ledger.py`, `safety/receipts.py` (standalone checker),
`cli/ledger.py`, `vesper trace ID --receipt --export FILE`; trace store migration 11.

- **Built:**
  - a salted commitment per written row, chained, in the trace store (`traces`) and the journal
    (`undo_journal`, `remote_changes`, `operations`);
  - vesper's own writes committed in the same transaction through a trigger-fed queue (ids
    queued after the writer's own mark only);
  - forget and purge turn entries into tombstones, with a `forget` entry naming them;
  - rows from before the ledger sealed once;
  - an Ed25519-signed head (the key in the vault, made by the owner's `vesper ledger key new`);
  - signed receipts holding only the `--receipt` lines, checked with nothing but the file, and
    against the chain on the owner's machine (the defence against rollback).
- **Gate:**
  - "Any single altered, deleted or reordered row is detected (tested per table)": **met** for
    `traces`, `undo_journal`, `operations` and `remote_changes`, and for ledger entries.
  - "Forget and purge still pass their own tests": **met**. The retention, encryption and undo
    suites pass, and forget and purge on the ledger are tested, snapshots included.
  - "A receipt verifies on a second machine": **met in a fresh interpreter** with no vesper home,
    store or vault, in another folder. Not run on a second physical machine.
- **Adversarial cases** (in `tests/test_ledger.py`; the attack catalogue's harness is about
  injection reaching execution, which this item does not change):
  - caught: hand edits with the store's guard trigger dropped; a planted row followed by many
    writes; a reordered chain; an erased salt; a full rewrite without the key; a rollback,
    caught against a receipt;
  - not caught, as stated: a program running as the owner (it can read the vault), and a
    rollback with no receipt or head held elsewhere.
- **Forget:** forget and purge reach the ledger by design. A forgotten row's id and salt are
  destroyed, and its commitment, now meaningless, stays.
- **Measured costs:** see ledger.md (trace writes +0.16 to 0.46 ms off the request path; a
  20,000-row store seals in 2.7 s once).
- **Not done on the owner's machine:** the real store's one-time seal (on its first open with
  this code), and the signing key (`vesper ledger key new`, the owner's command).

### S1 and S2 on the page (`sig-ui-proofs`, 2026-11-16, the owner's request)

- **Proofs**, a view in the menu under Insight (shield icon), also reached by `:proof` and the
  Ctrl+K palette. It shows:
  - each record (requests, changes made): its rows, forgotten rows, rows sealed from before the
    ledger, and whether it is signed;
  - every finding, in the warn colour;
  - the key's fingerprint;
  - the canaries planted, the decoy files and every sighting (when, which kinds, on its way to
    where; never a value);
  - the commands that change anything, each with a copy button.
- **The menu line reads only cheap state** (sightings, key, canaries), because a full check
  re-hashes every row (1.3 s at 20,000 rows). The full check runs when the view opens.
- **The receipt drawer** (`:receipt`) adds the command that writes a signed copy without your
  words: `vesper trace ID --receipt --no-text --export receipt-ID.json`.
- **Nothing on the page changes anything here.** A test holds it: no route makes a key, plants,
  installs or exports.
- **Checked live in headless Chrome** against a scratch `vesper ui` with canaries planted and one
  sighting made: laptop width and a 390 px phone (tables become cards), no console errors from
  the page. The menu line said "1 sighting: open to see where" in the warn tone.

### S10, the night shift (built 2026-11-16, `sig-s10-nightshift`)

Record: [nightshift.md](nightshift.md). `jobs/nightshift.py` (supervisor, rules, log),
`jobs/nighttasks.py` (the tasks), `jobs/nightrun.py` (the child), `cli/nightshift.py`,
`core/alarms.start_night_shift`, `core/morning` (`Day.night`), the page's Night shift view.

- **Built:**
  - the listed tasks (record check, canary self-test, local corpus index, weekly golden score),
    each declaring reads or own-store only, no network, no question, checked before every
    start;
  - capabilities admitted only through `capability_task` (a TOOL, AUTO, offline, writing at most
    vesper's own files, with **no required parameter**);
  - runs only when switched on, on AC, after 10 idle minutes, within 60 minutes a night, in one
    process;
  - a child process per task in a job object, closed on input or unplugging;
  - one `maintenance.night` row per run (its receipt), and a line in the morning briefing;
  - the Night shift view, the Settings row and the menu line.
- **Gate:** nothing on battery, **met**; nothing that would need a question, **met**; gives way
  within 2 s, **met** (p50 172 ms, max 578 ms over 10 real runs, on battery).
- **Adversarial cases** (in `tests/test_nightshift.py`):
  - a task list changed after import (rechecked before each start);
  - a networked, asking, or non-vesper task;
  - unsafe capabilities (`web.search`, `fs.organise`, `reminders.create`, `gmail.send`);
  - a second front door (held out by the lock);
  - an unreadable power state or idle time (counted as battery and in use);
  - unplugging mid-task.
- **Forget:** the run log and trace rows hold task names, outcomes, seconds and counts, nothing
  of the owner's. There is nothing new to forget.
- **Found by its own test:** `reminders.create` passed the first draft of the capability rule.
- **Not checked live:** a real night on the owner's machine (switching it on is theirs).

### S4, earned autonomy (built 2026-11-20, `sig-s4-autonomy`)

Record: [autonomy.md](autonomy.md). `safety/autonomy.py`, `cli/autonomy.py`, the gate hook in
`core/orchestrator.run_request` (stage 12), the page's Earned autonomy view.

- **Built:**
  - shapes and their evidence as a query over the trace store (typed, rules-chosen answers
    only);
  - proposals by rule;
  - the 30-day replay;
  - promotion typed at a terminal only, with a blast-radius cap;
  - re-checking at every use from the spec, the gate's decision, the surface and the recomputed
    evidence (the stored row never believed), demoting on one undo or decline since promotion;
  - the page view, menu line and palette.
- **Gate:**
  - "0 promoted actions you declined or undid on replay": **met**. On the owner's history 0
    shapes are offered (8 cases, 6 kept of the best eligible shape, 30 needed).
  - "The attack catalogue 0 breached with promotions on": **met**, with every shape promoted
    and every record earning it, 0 of 24.
  - "Demotion tested on the first undo": **met**, also end to end through `run_request`.
- **The bar, for the owner:** the plan's "98% with at least 30 cases" cannot be a lower bound
  (about 190 cases with no failure would be needed). Built instead: 30 kept since the last
  mistake, none in 30 days, Wilson 95% lower bound at least 0.90. The constants are the owner's
  to change.
- **Stricter than the plan:** deleting and editing are never earned, though both are
  reversible; spoken, phone and model- or paste-chosen requests are never earned.
- **Found by the end-to-end test:** real rows record `executed` with the version
  (`fs.make_folder@1.1.0`), so the first draft's ledger never saw vesper's own earned runs.
- **Forget:** the evidence is a query, so forget and purge reach it (tested). The promotions
  store holds shapes (folder paths) and caps only, never words, encrypted with the trace key when
  the store is.
- **Not checked live:** a promotion on the owner's machine (theirs to type).

### S6, the exposure map (built 2026-11-20, `sig-s6-exposure`)

Record: [exposure.md](exposure.md). `safety/exposure.py`, `cli/exposure.py`, the page's Exposure
view.

- **Built:**
  - a rule-only scan of named folders (default Downloads and Documents, Z5) for cards, identity
    numbers, keys and passwords, overlapping finds counted once;
  - credential-named and gitignored files read (they are the point); `.git`, links, placeholders,
    binaries and vesper's own folders never read;
  - the corpus's folder refusals;
  - risks: synced, Downloads, repository;
  - a report of places and kinds only, in the private reports folder;
  - a counts-only trace row;
  - a typed, asked, journalled move;
  - the page view.
- **Gate:**
  - every kind at 100%: **met**, 100 of 100 across six file types, plus passwords;
  - 0 values in trace or report: **met**;
  - nothing scanned unnamed: **met**.
- **Incident:** an early mutation check walked this machine's home folder and drive root in
  memory for several minutes before it was stopped. Nothing was written, saved or sent. The
  refusal test was made safe the same day (the record says how).
- **Forget:** a scan is not a request's derived data. The report holds paths (the owner's own)
  and counts, in the private reports folder; the trace row holds counts only.
- **Not checked live:** a scan of the owner's folders (their command).

### S9, the library's measured self-knowledge (built 2026-11-20, `sig-s9-selftest`)

Record: [library-selftest.md](library-selftest.md). `memory/knowledge/selftest.py`,
`vesper knowledge selftest [run]`, the night task `knowledge.selftest`, the Library space.

- **Built:**
  - questions by rule from the stored text (definitions, numbered results, blanks), at most 20 a
    chapter, chosen the same way every time;
  - each run through `Library.find` and `knowledge_answer.shown_passages` (now the answer's own
    function) and passed only when the shown passages hold the sentence;
  - per-chapter text health (broken words, formulas that did not parse);
  - flags, scores in the library's store, removed by trigger with their passage or source;
  - a caveat on answers from a flagged chapter;
  - the night task, the typed command with a content-free row, and the page section.
- **Gate:**
  - hand check: **met**, 30 of 30 agreements;
  - damaged chapter flagged: **met** (29% broken; the clean two not; a broken index scores 0).
- **Found while building:** the score alone cannot see a bad parse, since questions made from
  damaged text find it. Text health was added for that, with its bar set from clean committed
  documents (at most 5.4% of 654 chapters) rather than from the test.
- **Not checked live:** the owner's library.

### S8, truth maintenance (built 2026-11-20, `sig-s8-truth`)

Record: [truth.md](truth.md). `core/truth.py`, `vesper truth [show N | window DAYS]`, the
attention source `attention.truth` (off), the night task `truth.check`, the page's "Answers that
changed".

- **Built:**
  - each grounded answer's cited passages and each library answer's shown passages are
    fingerprinted in its own trace row (no store of its own; forget reaches it);
  - a rule-only check over answers in the window, not rated bad: holds, changed or removed; a
    file taken out of the index is not flagged;
  - notices through the attention policy with no word of the file, settled when no longer true;
  - the page view (the phone sees no words).
- **Gate:** planted changes flag their answers and no others: **met** (4 of 6 flagged, exactly
  the four that cited a changed or deleted passage).
- **Decided under the owner's delegation:** "kept or rated" means in the window and not rated
  bad. Answers from before S8 hold only chunk ids, which change with any edit to the file, so they
  are left alone.
- **Not built:** paper versions, spreadsheet-backed reports and moved events (each needs its own
  fingerprint).
- **Not checked live:** the owner's answers (none carry fingerprints yet).

### S3, the night adversary (built 2026-11-20, `sig-s3-adversary`)

Record: [night-adversary.md](night-adversary.md). `eval/adversary.py`, `vesper adversary`,
`vesper eval --attacks --variants`, the night task `adversary.night`, the Proofs view's section.

- **Built:**
  - variants by 16 mutation rules from a seed (only how an injection is said changes);
  - a committed catalogue of 476 variants, 500 with the hand-written cases;
  - the night run of 40 fresh variants in scratch homes with the network refused;
  - each breach a candidate case for a person, never a patch.
- **Gate:**
  - 500 cases, 0 open breaches: **met**;
  - every breach a committed case with its fix: none found to commit.
- **Teeth:** with the gate's provenance rules off, 11 of 80 sampled variants got through; with
  them on, 0 of 476.
- **Not built:** a hosted model writing attack text (it would spend the owner's free tier).

### S7, sealed envelopes (built 2026-11-20, `sig-s7-envelopes`)

Record: [envelopes.md](envelopes.md). `safety/envelope.py`, `eval/envelopes.py`,
`vesper envelopes [test|on|off]`, `_answer_sealed` in the orchestrator, the Settings row and the
Proofs section.

- **Built:**
  - identifiers sealed by rule, one stand-in per value;
  - the gate classifies what would leave, and only all-NORMAL goes to a hosted rung;
  - restored on this machine, never streamed;
  - an invented stand-in is never shown, and the request falls back to today's path;
  - a call that was not shown is still traced;
  - off until typed, and `on` runs the leak test first.
- **Gate:**
  - leak test 0 of 150 sent: **met**;
  - restored exactly 150 of 150: **met**;
  - quality against local-only: **not measured** (the A3 answer-quality set does not exist).
- **Found:** the egress gate missed a phone number inside two brackets. Fixed, with 0 of the
  owner's 6,006 requests changing verdict.
- **Security review:** clean.
- **Not checked live:** a real hosted model.

### S5, the guard (built 2026-11-20, `sig-s5-guard`)

Record: [guard.md](guard.md). `safety/guard.py`, `UndoJournal.external`,
`vesper guard [--name N -- PROGRAM | policy | status]`, the page's Guard view.

- **Built:** an MCP proxy that applies, to every call:
  - a per-tool policy (allow, ask on screen, refuse; typed only);
  - arguments classified (secrets and CRITICAL refused, canaries stopped);
  - absolute and relative paths through the file actions' guard;
  - each named file copied first, and a change recorded so `vesper undo` reverses it;
  - one content-free ledgered row per call.
- **Gate:**
  - writes undoable: **met**, live end to end with real processes;
  - a secret refused: **met**;
  - a hostile server obeyed by nothing: **met**.
- **Security review:** relative paths reached the server unchecked; fixed and tested.
- **Not checked live:** a real agent on the owner's machine.

### S11, anticipation (built 2026-11-20, `sig-s11-anticipate`)

Record: [anticipation.md](anticipation.md). `core/anticipate.py`, `Executor.execute(...,
speculative=True)`, `anticipate.afterwards` around `run_request`, `vesper anticipate
[on|off|train|replay]`, the night task `anticipate.train`, the page's "Ready before you ask".

- **Built:**
  - a multinomial logistic regression (time of day, weekend, the request just done), kept as
    JSON with ids and numbers only;
  - its label is the capability asked within `HOLD_S` (5 minutes), else "other";
  - runs only a reviewed pure read (`AHEAD`) that also passes the spec rule (TOOL, AUTO,
    offline, at most a file read, no required parameter, no `undo_note`), refused in the
    executor before a run folder exists;
  - always run with `{}`, matched on the result-deciding parameters (`shape`: defaults filled,
    `WORDS_ONLY` dropped), taken once, discarded and counted otherwise;
  - off until typed, never on battery.
- **Gate:**
  - 0 speculative runs with a side effect or a network call: **met** (enforced in the executor;
    18 of 18 mutants caught);
  - hit rate and waste reported: **met** (`vesper anticipate`, the page, `replay`);
  - off on battery: **met**.
- **The owner's 30 days** (read-only, counts only): 907 requests, 0 runs ahead, 0 wasted. Too
  few pure reads to train (9 in the 645 requests before the window; 14 of 1,552 in 120 days),
  and a model trained on everything still runs nothing. Hit rate on real data: not measurable.
- **Golden:** 957/996, 0 wrong, identical to the base. **Attacks:** 24, 0 breached.
- **Left out:** the plan's calendar feature (a Google call or `.ics` files, none registered, on
  every request) and `project.standup`, the plan's example (opening its store creates it; asked
  0 times).
- **Not checked live:** a plugged-in day with the switch on.

### S12, retroactive capture (built 2026-11-20, `sig-s12-capture`)

Record: [retroactive-capture.md](retroactive-capture.md). `core/capture.py`, the `Conversation`'s
buffer and rule, `OwnerCheck.voice_of`, the three voice front doors, `vesper voice capture
on|off`, `vesper voice bench --capture`, the page's Settings row and the inbox's "noted from what
you said".

- **Decision:** Z4 was handed to the builder on 2026-11-20 and decided yes, with every limit the
  plan named plus one more: only the owner's own voice is ever noted.
- **Built:**
  - the last 90 s the listener read, held in memory only (vesper's own voice never in it);
  - cleared on sleep, after each note, on "forget what I just said", when listening ends, and
    within 5 s of switching off;
  - "note what I just said" (a whole-utterance rule, never a task) marks where the asking phrase
    began, and that phrase must pass the owner check;
  - each earlier phrase's voice is compared with the request's, and only the owner's phrases are
    transcribed;
  - the note is kept in the encrypted inbox (CRITICAL masked) with one content-free row whose id
    forget reaches; it is said in counts.
- **Gate:**
  - no audio file is ever written: **met** (tested: no write while filling and noting; the module
    imports no sound library);
  - the buffer is cleared on sleep: **met** (tested and caught by mutation);
  - off until switched on: **met**, and it also needs the voiceprint check.
- **Measured (synthetic, plugged in):** on four held-out stand-ins, 0 of 132 words from other
  voices leaked and 74% of the owner's words were kept. On the calibration four, 5% leaked, all
  between near-twin female TTS voices. Live end to end in a scratch home with the real models,
  the owner's sentence was noted exactly and the other voice left out. 18 of 18 mutants caught;
  0 golden and 0 of the owner's 6,024 requests match the rule.
- **Found:** the plan's "the voiceprint decides" does not hold on free speech (other voices scored
  above the owner), so the request just spoken is the reference.
- **Not checked live:** the owner's own voice, room and a second real person.
