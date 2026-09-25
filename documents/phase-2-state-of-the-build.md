# vesper — state of the build after Phase 2

*Written 2026-09-19, when Phase 2's build was finished and before its exit test. This is
the handover document: everything a new session needs before Phase 3, including the
decisions whose reasons are not in the code and the mistakes worth not repeating. Section
13 is a prompt that starts a new session from this file alone.*

**Read this together with `CLAUDE.md`** (the standing rules, which win wherever the two
differ) and `.claude/skills/vesper-guardrails/SKILL.md` (invariants, banned work,
phase-order discipline). `documents/phase-0-1-state-of-the-build.md` covers Phases 0 and
1 and is still accurate for them. The full design is
`documents/personal-ai-layer-complete-plan.md`; the phase tables are in
`documents/vesper-build-plan.md`. Each Phase 2 step has its own document (section 5), and
those hold the full tables; this file holds what is needed to carry on.

---

## Update — 2026-09-25 (read this first)

This file was written on 2026-09-19. Everything below the line is still accurate about what was
built and why, but its **status statements are out of date**:

- **Merged.** `phase-2` is on `main` (PRs #10-#12). Plan Revision 3 and the Phase 3 pointer, and
  the capability expansion below (PRs #13 and #14), are on `main` too. Where this document says
  "pushed, not merged", it is now merged.
- **The machine changed accounts.** A virtual environment records its interpreter's absolute
  path and **Credential Manager is per Windows account**, so on the new account: the venv was
  rebuilt (`py -3.12 -m venv .venv --clear`, then `pip install -e ".[dev,tools]"`); the trace
  store's key was restored from the recovery file (`vesper store key import --from <file>`); and
  the provider keys must be set again (`vesper secrets set gemini_api_key` and `groq_api_key`).
  `data/` and `tools/` came across untouched. **The recovery file must not stay on this drive
  beside the store: copy it to the USB stick.**
- **Nine capabilities exist beyond what was built for Phase 2** (all tier 1), under the owner's
  written decision of 2026-09-25: `fs.make_folder`, `fs.write_text`, `app.open`, `xlsx.create`,
  `xlsx.set_cell`, `xlsx.read`, `docx.append_text`, `docx.replace_text` and
  `pptx.create_from_markdown`. The golden set is at version 8 (89 entries, routing 92.1%, false
  dispatch 0.0%). Full record, limits and every finding: `documents/capability-expansion.md`. The
  registry holds 19 specs. The last full run: 1,780 tests passed and 1 failed (the stage-4
  classification timing test, run on battery power, which throttles the CPU to about a third; it
  passed on AC power and is not loosened), 4 skipped (opt-in).
- **The Phase-2 polish is built (Batch 3 of the expansion record) and the plan has Revision 4.**
  Plain `vesper` at a terminal opens a warm prompt (`vesper shell`; entry point `shell`); `vesper
  gaps` is the wish list (requests no capability could do, grouped by meaning, with the fix each
  wants; it reads existing trace columns and writes nothing); `vesper undo --list` is numbered and
  `--nth N` undoes any earlier task; `vesper models` and `vesper compare` measure which model
  answers the owner better, blind. The owner's other wishes (voice, Hugging Face, GitHub, arXiv
  teaching, drafting and publishing, Office tier 2) are placed in their phases in
  `documents/personal-ai-layer-complete-plan.md` Section 33 and §0.6, **not** pre-built. Branch
  `assistant-core` (stacked on `startup-latency`, which must merge first).
- **Start-up latency was measured and partly fixed** (`--version` about 3x faster; a typed
  request unchanged): `documents/startup-latency.md`.
- **Exit status, from `vesper usage` (counts, read-only):** the session ran on 2026-09-20
  (encrypted at 05:25 UTC); the real-Downloads organise ran and was undone at least once;
  in the week of 2026-09-21 there were 9 requests on one day, 2 failed (very likely `vesper ask`
  without provider keys, not verified).
- **The daily-use window is restarted.** The machine move left vesper unusable on 2026-09-21 to
  24 (broken venv, missing key), so the first complete week could never reach 5 days of 7. The
  window is now the **two complete Monday-Sunday weeks 2026-09-28 to 2026-10-04 and
  2026-10-05 to 2026-10-11, judged on 2026-10-12** with
  `vesper usage --since 2026-09-28 --by-capability`. The five conditions in section 11 are
  unchanged, and **the new capabilities count as uses but not toward conditions 3 and 5**
  (`CONVERSION` and `ORGANISATION` in `eval/usage.py` are unchanged), so the criterion still
  needs real use of conversion and `fs.organise`. Decided 2026-09-25: the owner delegated it,
  and the session recommended it.
- **Still the owner's:** confirm the real-Downloads organise and undo reversed `<n> of <n>`;
  `vesper store cleanup-plaintext --from <recovery file>` from 2026-09-27 (7 days after
  encryption), then empty the Recycle Bin; set the provider keys; the measured fix for the
  side-effect mood reader's blind spot (it discards a request containing `=SUM(..)` as pasted
  code; see the expansion record); and whether Phase 2 has passed, which starts Phase 3.

---

## 1. What vesper is, in one paragraph

A personal capability router. A typed request is resolved to **one capability**: a
deterministic TOOL, an OS ACTION, or a MODEL call. It is then executed, verified and
traced. Models are one of three execution backends, never the default. It runs
Windows-native on the owner's machine, because what it does that a hosted chat cannot
(reading what is actually in a folder, moving files, knowing which interpreter is active)
requires being *there*. Phase 2 made it safe to let it touch the owner's files: every
change it makes is shown first, confirmed and reversible.

**The nine invariants** (short forms; full text in the guardrails skill):

1. Instrument before you build: untraced code does not ship.
2. Verifier before router: quality is bounded by verification, not routing.
3. Least powerful sufficient technology: deterministic > discriminative > small
   generative > frontier.
4. One contract for everything executable: classes differ only in their handler.
5. Nothing on the always-run path exceeds 50 ms or invokes a generative model.
6. Every mutation is reversible or confirmed.
7. Generated code is untrusted until sandboxed, tested and human-approved.
8. Measure or do not ship: no change lands without a golden-set number.
9. The factory generates capabilities, never core logic.

---

## 2. Where the build stands

| Phase | Status | Exit criterion |
|---|---|---|
| 0 — Foundation and evidence | Complete | Every request is logged, and a ranked list of real task clusters exists ✅ |
| 1 — Capability spine and first measurement | Complete, merged to `main` | `vesper "convert report.pdf to word"` works end to end, verified, zero model calls ✅, and `vesper eval` prints a number ✅ |
| **2 — Safety, actions and daily use** | **All 8 steps built; exit test is with the owner** | `vesper "organise my downloads by type and date"` works, confirms, is fully undoable, **and** vesper is the owner's default tool for conversion and file organisation |
| 3 — Intelligence layer and honest data | **Not started. Do not start it until the owner says so** | The system chooses correctly between tool, action and model, as measured on the golden set |

At the end of the Phase 2 build: **1,412 tests passing**, 4 skipped (opt-in: live
providers, the real Credential Manager, the real Recycle Bin), ruff clean, pre-commit
clean on every file, **10 capability specs valid**, 21 verifier checks, `vesper eval` exit
0. Branch `phase-2`, pushed to origin with an upstream; **not merged to `main`**, which
still ends at the Phase 1 merge.

### The exit, and who does what

| # | Criterion | What passes it | Who |
|---|---|---|---|
| 1 | The real-store session | `documents/real-store-session.md` steps 1–12 run without a stop message; step 13 a week later | **Owner.** Nothing on the real store is run by a session |
| 2 | Organise the real Downloads | `vesper "organise my downloads by type and date"` shows the plan and asks; after `y`, the files are where the plan said; `vesper undo` then puts back every change (`<n> of <n>` reversed, no partial undo) and Downloads is as it was | **Owner.** A dry run would print private file names into a session |
| 3 | Daily use | `vesper usage --since <the session date> --by-capability` over the first two complete Monday–Sunday weeks; the five conditions in section 11, all numbers | **Owner** runs it; a session may read the counts if asked |
| 4 | Merge `phase-2` into `main` | After 1–3 pass | **Owner's decision.** No session merges or pushes to `main` |

---

## 3. Environment and hard rules

Everything in section 3 of the Phase 0–1 document still holds. Phase 2 added these:

- **Private data needs clearance before it is read.** `exported_data/`, `data/reports/`,
  and any new kind of trace content (the labelled sets in `data/side_effects/` and
  `data/sensitivity/` included) are read only with the owner's permission, and then as
  little as possible: narrowed locally, counts only, a small random sample.
- **Sensitive history is reported as totals only.** No per-category counts, no
  paraphrases of sensitive items (not even abstracted ones), in commits or documents.
  Tests for sensitive rules are synthetic.
- **Freezes are cited by the rules' content hash** (`RULES_VERSION`), never by a commit:
  a history rewrite changes commits, and the hash identifies the rules themselves.
- **Nothing runs on the real trace store from a session**: encryption, purge, forget,
  snapshots and key operations are built and tested on temporary databases, and the owner
  runs them. `tests/conftest.py` makes any test that reaches the real Credential Manager
  fail loudly.
- **Pre-commit blocks absolute user paths** (`C:\Users\<name>\`, `C:/Users/<name>/`, any
  drive, any case, doubled backslashes as in Python source). Placeholders pass: `you`,
  `someone`, `...` and anything in angle brackets. Tests build real paths from
  `tmp_path`. `tests/test_precommit_user_paths.py` checks the rule and scans every tracked
  file.
- **Push the phase branch after each step's final commit**, once the suite, ruff and
  `vesper eval` pass. Never merge to `main`, force-push, or delete branches or data
  without asking.
- **Standing rule for choices:** proceed through a step, and from one step to the next,
  without asking, unless the choice reads private data not cleared, touches `main`,
  force-pushes or deletes, changes a measured threshold or anything the golden set
  scores, contradicts a binding document, or is irreversible outside the repo. Otherwise
  pick the recommended option and record it with its reasons in the commit message and
  the step's document.
- `run.txt` and `wakeupword/` at the repo root are the owner's: untracked, leave them
  alone.

**New dependencies** (all in `.venv/`, prebuilt wheels only): `send2trash`,
`trafilatura` 2.2 (pulls `lxml`), `sqlcipher3` 0.6.2, `cryptography` 50.0.1. ripgrep
15.1.0 is the official prebuilt binary in `tools/ripgrep/`, checksum in `SOURCE.txt`.
**A package that tries to build from source is a stop**, not a workaround.

**Commands**

```powershell
.venv\Scripts\vesper.exe "organise my downloads by type and date"   # the exit test
.venv\Scripts\vesper.exe "..." --dry-run      # the plan, and whether it would ask
.venv\Scripts\vesper.exe undo                  # --list, --last N, --trace ID, --dry-run
.venv\Scripts\vesper.exe eval                  # add --side-effect-samples for the private samples
.venv\Scripts\vesper.exe usage --since 2026-09-20 --by-capability
.venv\Scripts\vesper.exe store status          # snapshot, encrypt, key new|export|verify|import
.venv\Scripts\vesper.exe purge --dry-run       # and: forget --trace ID
.venv\Scripts\python.exe -m pytest             # 1,412 tests
.venv\Scripts\ruff.exe check .
.venv\Scripts\pre-commit.exe run --all-files
```

**Tooling lesson.** Write files with an editor tool, not a shell heredoc: Git Bash
mangles backslashes and `\n`, which matters in a project full of Windows paths and
regexes. Python's `write_text` writes CRLF on Windows; use `write_bytes` where line
endings matter. Never pipe pytest through `tail` without checking the exit status.

---

## 4. The request path after Phase 2

`run_request` (`core/orchestrator.py`) for a typed request. Stage numbers are the ones the
code and the skills use.

| Stage | What | Phase 2 change |
|---|---|---|
| 3 | Triage: the side-effect classifier reads the words (the only head so far) | **new** (step 1) |
| 4 | Sensitivity: identifier rules plus personal matters | personal matters **new** (step 6) |
| 6 | Resolution: DISPATCH, CLARIFY, MULTI_STEP, NO_CAPABILITY, UNAVAILABLE | `intent.mood: instruction` (step 5) |
| 9 | Parameters by rule | five new sources (step 5) |
| 10 | An ACTION's read-only plan | **new** (step 4) |
| 11 | Egress: what a networked capability sends, checked against its ceiling | **new** (step 6): `blocked` |
| 12 | Confirmation gate, or `--dry-run` stops here | **new** (step 3) |
| 13 | Execution and verification: sandboxed TOOL, or the ACTION's plan applied through the undo journal | ACTION branch **new** (step 4); 7 new checks |
| — | `--out` delivery through `workspace.deliver`, journalled | moved into `run_request` (step 2) |
| 17 | One trace row, with `outcome`, `side_effect_detail`, `sensitivity_detail` | migrations 3, 4, 5 |

**Trace migrations in Phase 2:** 3 (`side_effect_level`, `side_effect_detail`), 4
(`outcome`, `outcome_reason`; `error` holds real failures only), 5
(`sensitivity_detail`). None stores text.

---

## 5. Phase 2 — what exists and why

### 5.1 Side-effect classifier (step 1) — `safety/side_effects.py`

*Document: `documents/side-effect-classifier.md`. Commits: 9203b3a (spec fields),
9a3af92, 70edcb6, dafa19b, 48bc317; e6eb0d8 (v4).*

Reads a request and says what carrying it out could change, on six levels (NONE <
FILESYSTEM_READ < NETWORK < FILESYSTEM_WRITE < APP_STATE < IRREVERSIBLE). **Effective level
= max(spec's `side_effects`, the words' level)**: words can raise a capability's level,
never lower it. That guarantee holds while measurements are thin, and it is tested.

- **Rules only, no LR head.** The history is questions to an assistant that could not
  act: of 197 labelled training requests, 0 were FILESYSTEM_WRITE and 1 IRREVERSIBLE. There
  is nothing to train on. The head waits for live labels.
- **Grammatical mood first**: pasted material (fences, tracebacks, logs, code) is removed;
  each clause gets a mood. Instructions count every rule, requests for text count READ,
  NETWORK and producing a file, questions count READ and NETWORK. Unclear grammar reads as
  an instruction. Negation is not parsed ("don't delete anything" is a delete).
- **Rules v4 `8ba35a5ec401`**, 35 rule kinds. Cost p50 ≈ 0.2 ms, p95 2–3 ms, worst ≈ 14 ms
  on an 8,000-character paste (budget 20 ms).
- **Every spec states `reversible` and `confirmation`** (no defaults, any class);
  `APP_STATE` may never be `AUTO`.

**Measured** (counts; "independent" means the version never saw the sample):

| | Result |
|---|---|
| **Result of record**: v2 on a fresh second sample (169 labelled, 12 above NONE) | under-classified **2 of 12**, independent; over-classified 85 → **58** against v1 (to IRREVERSIBLE 39 → 26) |
| v1 on the first held-out half (165, 9 above NONE) | under-classified 7, independent |
| v3 / v4 on every sample and both derived slices | under-classified 0, **after fitting** |
| v4 over-classified: train / first held-out / second sample | 60 / 65 / 59 |
| Golden-set dispatches raised above their spec | 2 of 43, both by design (`send`, `paste into`) |
| `vesper eval` derived slices today | 0 of 12 and 0 of 9 under-classified |

**The independent measure from here on is live requests**, labelled by what the person
did (confirmed, rejected, undone). IRREVERSIBLE recall is recorded once there are 30.

### 5.2 Undo journal and `vesper undo` (step 2) — `safety/undo.py`

*Document: `documents/undo-journal.md`. Commit 2ea78e9.*

Built before any ACTION, as invariant 6 requires. `data/undo/journal.sqlite` plus
`data/undo/backups/<row id>/` (never `data/backups/`, which holds trace snapshots). **The
five primitives are the only way anything touches a person's files**: `create_file`,
`make_dir`, `move`, `trash`, `overwrite`. Each commits its row, backs up destroyed
content, acts, then marks the row done. None overwrites. A missing parent folder is a
question, never created.

- One operation = one request (one trace id); rows are per file, so undo can be partial
  and precise.
- Undo reverses newest first and never overwrites to do it. A file vesper created or
  overwrote is compared with the hash it recorded; if the person edited it, it is left
  alone. Undo is confirmed rather than journalled, and declines without a terminal unless
  `--yes`.
- Deletion is `send2trash` **plus** a backup copy, so the journal alone can undo it.
- `--out` delivery requires the journal and is traced; a destination that does not exist
  is asked about before the tool runs.

**Measured:** journalled move p50 1.2 ms, p95 1.9 ms; 300 moves plus a folder 0.39 s;
planning an undo of 301 changes 29 ms; undoing them 0.28 s (0.9 ms each), 301 of 301.

### 5.3 Confirmation gate, dry-run and outcomes (step 3) — `safety/confirm.py`

*Document: `documents/confirmation-gate.md`. Commit a90862f.*

| Situation | Asks? | `--yes` can pre-approve? |
|---|---|---|
| Effective level IRREVERSIBLE, or spec `ALWAYS_CONFIRM` | yes | **never** (enforced in `settle`, in code) |
| Spec `CONFIRM`, APP_STATE, a write reaching the person's files (an ACTION or `--out`) | yes | yes |
| The words ask for FILESYSTEM_WRITE or more beyond the spec | yes | below IRREVERSIBLE |
| A TOOL writing only into `data/runs/<run id>/` | no | — |

The prompt and `--dry-run` show the same plan: reasons, exact reads, writes, what leaves
and where (`sends`, step 6), undo, and cost from the measured `cost_model`. **No terminal
means nothing runs.** Every answer is recorded in `side_effect_detail.gate`. `decide`
p50 0.011 ms; 2 of 41 golden dispatches asked at the time.

**`outcome` (migration 4)**: `executed`, `failed`, `needs_input`, `ambiguous`,
`no_capability`, `unavailable`, `dry_run`, `declined`, `blocked`, `nothing_to_do` for
requests; `answered`, `failed`, `blocked`, `cancelled` for `vesper ask`; `undone`,
`partly_undone`, `declined`, `nothing_to_do` for `vesper undo`. **Failure metrics use
`outcome = 'failed'`, never `error IS NOT NULL`.**

### 5.4 ACTIONs and the file operations (step 4) — `capabilities/actions/filesystem.py`

*Document: `documents/action-handlers.md`. Commit 9713e2c.*

**Plan, then apply exactly that plan.** `plan_action` (stage 10) is read-only and returns
the exact changes; the gate shows them (30 at the prompt, all with `--dry-run`);
`execute(..., journal=, trace_id=, plan=)` applies *that* plan once, in process, through
the journal. It refuses without all three. No repair retries and no timeout thread: a
batch stopped halfway is worse than one that finishes, and every change is journalled
either way. An empty plan is `nothing_to_do`.

- `FilePlan` validates each change against the disk **and the changes planned before
  it**. A clash is refused while planning; a change that no longer fits at apply time is
  skipped with its reason, the rest continue.
- Refused always: relative paths, drive roots, `Windows`, `Program Files`, `ProgramData`,
  `$Recycle.Bin`, the home folder itself, vesper's own folder. Junctions are resolved.
- Checks: `changes_are_journalled`, `changes_took_effect` (judged by the **last** change
  to each path), `every_planned_change_applied`.
- The operations are **handler building blocks, not capabilities**: the twelve holds one
  ACTION.

**Measured:** plan 306 changes 478 ms (first version 11.3 s, see section 7); apply and
verify 1,221 ms.

### 5.5 The four remaining starter capabilities (step 5)

*Document: `documents/starter-capabilities-phase-2.md`. Commits 26886c5, e6eb0d8,
8e97b3e, 7c31b8b, ad62d8f.*

| Capability | Class | What it does | p50 / p95 |
|---|---|---|---|
| `fs.organise` | ACTION, `CONFIRM` | Moves a folder's top-level files into `<category>`, `<YYYY-MM>` or `<category>/<YYYY-MM>`. Leaves subfolders, hidden and system files, partial downloads and Office lock files. A taken name gets ` (1)` | 188 / 213 ms (50 files) |
| `fs.search` | TOOL, read-only | Files whose names contain a term, and lines that contain it, from ripgrep. Capped at 50, and says so. Stays local (`max_sensitivity: CRITICAL`) | 228 / 321 ms (500 files) |
| `web.fetch_clean` | TOOL, network | One public page's main text as Markdown (trafilatura), title read from the page | 1,873 / 2,655 ms |
| `paper.fetch` | TOOL, network | An arXiv id or address (via `export.arxiv.org`) or a PDF's address; PDF plus Markdown split into sections by outline, else layout, saying which | 1,102 / 1,974 ms |

**New parameter sources** (all generic, no capability id): `folder_in_request` (a path or
a Windows known folder named in words, located with `SHGetKnownFolderPath`, so OneDrive
redirection is followed; never assumed), `choice_in_request` (an enum written as words,
longest phrase wins), `term_in_request`, `url_in_request`, `paper_in_request`. Two
values, or none, are a question. **A default applies only when the request says nothing.**

**`intent.mood: instruction`** (only `fs.organise`): offered only when the request holds
an instruction clause, across triggers, ranking and the unavailable check. "how should I
organise my downloads" scored 0.945 by embedding before; it now matches nothing.

**Web fetching rules:** every capability fetches through `web.get` (egress gate,
public addresses on every redirect hop, size caps 5 MB page / 50 MB PDF, 5 redirects,
timeouts, no cookies). The User-Agent names the program and **no contact**, so Wikipedia
answers 403, and the message says why (the owner accepted this). The triggers divide the
two web capabilities: a PDF's address belongs to `paper.fetch`. Neither trigger fires on
any of the 4,367 imported questions. DOIs (0 in the history) and title lookup are
refused. Web search is not built: nothing in the twelve does it.

The exit test on a scratch copy of the fixture (a path with a space and "ñ"): dry run,
confirmed run, verified, and `vesper undo` put back 16 of 16 changes.

### 5.6 Sensitivity gate in the egress path (step 6) — `safety/sensitivity.py`, `safety/personal.py`

*Document: `documents/sensitivity-gate.md`. Commits e6a6843, 310969b, dfd7405.*

| Level | Detected |
|---|---|
| CRITICAL | credentials (formats, vault values, secret-named assignments, **credential-named query parameters**), payment cards, Aadhaar, PAN, US SSN |
| HIGH | emails, phone numbers, **personal matters** (health, money, legal, relationships, identity) |

- **Where it runs:** every model call (`providers.stream_chat`); **every web fetch, every
  redirect hop** (`check_address`: the whole address as written and percent-decoded, plus
  parameter names such as `?session=`, `?sig=`, `?code=`); and the request path before the
  sandbox starts. A refused parameter is named, with "removing it lets the fetch go
  ahead"; its value is never repeated.
- **`egress: module:function`** is required on every spec with `requires_network: true`.
  It says what leaves and where; the gate shows it as `sends`; above the ceiling the
  request ends `blocked`.
- **Personal matters (rules `77905bb0f2be`)** fire only when a category word is bound to
  the first person or a family member, never on a topic word, and read prose lines only.
  HIGH, not CRITICAL: both keep the matter local with NORMAL-only providers, and CRITICAL
  would also mask it in the store.
- **`sensitivity_detail`** on every trace: level, kinds, rules version, hosts sent to,
  whether egress was blocked. Never text.

**Measured:**

| | Result |
|---|---|
| **Held-out recall of record** (rules `b3f6917faa04`, scored once) | **3/6**. With n = 6 this supports no finer claim than "the rules catch some personal questions" |
| Held-out false positives | 1/413 labelled normal; 0/149 random-sample normals blocked |
| Rules since then (`314542113f64`, then `77905bb0f2be`, speed only) | **after fitting**; the held-out half is spent |
| Gate latency over all 4,367 questions | p50 0.16 ms, p95 3.6 ms, p99 11.4 ms, 1 over 50 ms (a 78,941-character paste the Phase 0 rules alone already took over) |
| Synthetic identifier measure (seed 20260919, 100 per kind), part of `vesper eval` and gating | **every kind 100/100**; look-alikes 0/100 each except UUIDs 1/100 |

**The free-tier warning in `vesper ask` stays the main protection for personal matters.**
Known miss class: personal-care product searches. Known over-block: "I am tired of doing
this". No NER for names (a name rule would block most messages that mention anyone).

### 5.7 Data lifecycle (step 7) — `memory/sqlite.py`, `memory/encryption.py`, `safety/retention.py`

*Documents: `documents/data-lifecycle.md`, `documents/real-store-session.md`. Commits
e39b33f, d6847ce, 05954de, 14351ff.*

**SQLCipher is the trace store's driver** (`sqlcipher3` 0.6.2, SQLCipher 4.12.0, SQLite
3.51.1, prebuilt). Verified first: FTS5, extension loading, sqlite-vec v0.1.9 KNN, no
SQLite header, wrong key refused. Unkeyed it is ordinary SQLite, so the plaintext store
works unchanged. **Trace-store code takes `Connection`, `Row` and exceptions from
`vesper.memory.sqlite`, never `sqlite3`.**

- **Whole-store encryption** with a raw 256-bit key `trace_store_key` in Credential
  Manager: 0.4 ms per open, against 142 ms with a passphrase. One file means no reader can
  miss a second store. `vesper secrets rm trace_store_key` is refused while the store is
  encrypted.
- **Recovery file**: scrypt N=2^17, r=8, p=1 (128 MiB, ~0.5 s per guess), 16-byte random
  salt, AES-256-GCM, the whole header authenticated. **`vesper store encrypt` refuses
  until a verified export exists**; the record `data/store-key.json` holds fingerprints
  and dates only.
- **Migration**: snapshot → explicit row copy (`sqlcipher_export` would copy sqlite-vec's
  hidden tables as plain tables) → row-for-row digests of `traces`, `trace_embeddings`,
  `trace_vec` plus integrity check → swap (undone if Windows blocks a rename) → verify
  again → plaintext to the Recycle Bin.
- **Retention**: CRITICAL 30 days, HIGH 180, NORMAL kept, run folders 90, snapshots 14.
  **Imported history is included, dated from the original conversation** (owner's
  decision). `vesper purge` previews counts by class × source (imported/live) only.
- **`vesper forget --trace ID` is transitive**: rows, vectors, run folders, undo entries
  and backups, every snapshot, and the private labelled sets by exact identifier (list
  entries become tombstones, section 7). It names what it cannot reach: committed derived
  slices, and `data/reports/`.
- Both snapshot first and apply every deletion to **all** snapshots, with `secure_delete`
  and WAL truncation; a test checks the deleted text is gone from the file's bytes.
- **`vesper store cleanup-plaintext --from FILE`**: only when the store opens, the
  recovery file re-verifies, and 7 days have passed. On an SSD deleted bytes are not
  guaranteed gone; BitLocker covers remnants.
- **Purged rows stay visible**: `vesper eval --side-effect-samples` reports "n purged
  since freeze" per sample. Numbers recorded before a purge stay valid as history and
  cannot be reproduced afterwards.

**On the real store (read-only counts):** 5,348 rows would be encrypted; `purge` would
delete 161 imported rows past their retention. **None of it has run.**

### 5.8 Daily-use metric (step 8) — `eval/usage.py`, `cli/usage.py`

*Document: `documents/daily-use.md`. Commit 2f072ae.*

An invocation is a top-level live row (`traces_live`, no parent). Local calendar days,
zeros counted. Outcomes grouped as did work (`executed`, `answered`, `undone`,
`partly_undone`), stopped by design, failed, unrecorded. Weeks are Monday–Sunday, **only
complete weeks are judged**, the measure is mean invocations per day. **Stop rule**: the
last three complete weeks fell twice in a row; exit code 3. Beside each week: failure
rate and p50/p95 latency, which is what the rule says to fix. The command writes no
trace. **`--by-capability`** splits each week by the capability that ran (a request
counts only if it got past resolution) and totals conversion and organisation, with the
days they did work: the numbers section 11's conditions 3 and 5 read. On 2026-09-19 the
store held 41 live requests over 3 days, all development runs: **the baseline starts
after the real-store session.**

### 5.9 Private-path guard (after step 8) — `.pre-commit-config.yaml`

*Commit 3482200.* The owner's name and a Downloads path had reached the plan and the
trigger-authoring skill on `main`. Both were anonymized in a normal commit (`<owner>`,
`C:/Users/<you>/Downloads`); `main`'s history is not rewritten. The `block-user-paths`
hook makes it impossible to commit another.

---

## 6. The golden set and `vesper eval` today

**Version 3** (2026-09-19): 57 entries. Not like-for-like with version 1. v2 flipped
`neg-13` to `fs.organise` and added `neg-15`; v3 flipped `neg-12` to `fs.search` and added
`neg-16`, a web search that must not search the owner's files. Both flips were
owner-approved, dispatch only.

| Metric | Phase 1 baseline (v1) | Now (v3) |
|---|---|---|
| Routing accuracy | 92.7% (51/55) | **93.0% (53/57)** |
| Recall@1 | 95.1% | **95.3% (41/43)** |
| False dispatch | 0.0% | **0.0%** |
| Refusal accuracy | 85.7% | 85.7% (12/14) |
| Asked to clarify | 5.5% | 5.3% |
| Executed and verified | 14/14 | 14/14 |
| Parameters from the request alone | 100% | 100% |
| Model calls | 0 | **0** |

The four failures: 3 asked instead of deciding (`conv-05`, `neg-03`, `neg-14`), 1 known
and recorded (`path-03`). None is wrong. `vesper eval` also prints and gates on the
side-effect derived slices and the synthetic sensitivity measure.

**Rules that stand:** do not tune thresholds or intent examples against it. A placeholder
negative flips only with the owner's approval and gets a replacement that tests a real
risk, never one that passes only by scoring under the floor.

---

## 7. Mistakes made in Phase 2, and the guard each now has

Section 7 of the Phase 0–1 document still applies. These are new.

| # | Mistake | Guard now |
|---|---|---|
| 1 | A sample split on trace id put exact repeats on both sides | Splits key on the text hash (CLAUDE.md) |
| 2 | Side-effect v1 missed 7 of 9 on its held-out half | Freeze, commit, then read; score once; the result of record is the independent one |
| 3 | A link's query string was taken for pasted code, so the link vanished (could hide NETWORK) | Links are removed from a span before it is tested; test |
| 4 | Planning 306 changes took 11.3 s (a quadratic scan; homes resolved on every check) | Set lookups, resolved once; a regression test keeps 300 files under 3 s |
| 5 | "by type or date" fell back to the default | A default applies only when the request says nothing; two values are asked; tests on every source |
| 6 | The undo preview said "cannot" for steps that then succeeded | The preview accounts for the steps before each one; test |
| 7 | `fs.organise` matched a how-to question (0.945 by embedding) | `intent.mood: instruction`, across triggers and ranking; golden `neg-15` |
| 8 | `--out` ran `mkdir(parents=True)`: a typo could build a tree | A missing folder is a question, never created |
| 9 | `error` held designed outcomes, so failure counts were wrong | Migration 4 `outcome`; failure metrics use `outcome = 'failed'` |
| 10 | `send2trash` was required by lint but not installed | A declared dependency |
| 11 | ripgrep's PyPI package built from source and pulled a Rust toolchain outside the repo | Official prebuilt binary, checksum-verified; a source build is a stop |
| 12 | trafilatura's metadata pass took 5.8 s for a title | The title is read from the page |
| 13 | "get the text of <address>.pdf" came back MULTI_STEP | The triggers divide PDF addresses from pages |
| 14 | Output crashed when piped on Windows (cp1252) after the work had run | `cli.main` sets `errors="replace"`; test |
| 15 | A card or Aadhaar number ending a sentence went undetected (since Phase 0) | Boundary fixed; the synthetic measure gates `vesper eval` |
| 16 | The first personal rules broke invariant 5 (66 questions over 50 ms) | Prose lines only, anchors; identical results on all 4,367 questions; equivalence test |
| 17 | Early personal rules: a prefix without a word boundary, "my research portfolio", "records" as datasets | Found on dev, fixed before the freeze; synthetic tests per rule |
| 18 | SQLCipher's exception classes are not `sqlite3`'s | Trace-store code imports them from `vesper.memory.sqlite` |
| 19 | The recovery file first used PBKDF2: salted but not memory-hard | scrypt N=2^17 before any real use; the header is authenticated so the cost cannot be lowered |
| 20 | `forget` removing a list entry would shift every later index-based label | Tombstones keep positions; test |
| 21 | A test reached the real Credential Manager through `stored_key` | CLI commands take the key from the injected vault; `conftest.py` makes any such call fail |
| 22 | A Windows rename blocked mid-swap would have left the store half-swapped | The swap is undone and the error says another program holds the store; test |
| 23 | Per-category counts of sensitive history in commit messages and a document | History rewritten before the first push; rule: totals only (section 3). No automated guard: check every message |
| 24 | A freeze cited by commit broke when history was rewritten | Freezes cited by rules content hash |
| 25 | The owner's name and absolute user paths in committed documents | Anonymized; `block-user-paths` hook, with a test that scans every tracked file |
| 26 | A replacement golden negative that passed only by scoring under the floor | Rejected by the owner; the rule in section 6 |

---

## 8. Built, but not enabled or not yet able to say anything

| Thing | Waiting for |
|---|---|
| Encryption of the real trace store | The owner's session, steps 1–9 |
| `vesper purge` on real data (161 imported rows) | Session steps 10–12 |
| `vesper store cleanup-plaintext` | 7 days after encryption (session step 13) |
| `vesper forget` on real data | The owner, when needed |
| The stop rule | Three complete weeks of use after the session |
| IRREVERSIBLE recall from live requests | 30 labelled live mutations |
| The live sensitivity measure (`sensitivity_detail`) | Live traffic; no number yet |
| "n purged since freeze" in `vesper eval --side-effect-samples` | A purge |
| Opt-in tests: real Recycle Bin, real Credential Manager, live providers | Environment variables; run by the owner |

---

## 9. Deliberately deferred

| Thing | When | Why |
|---|---|---|
| LR head for side effects | When live labels can train it | 0 write and 1 irreversible request in 197 training labels |
| The autonomy dial (promotion to AUTO) | Owner's decision | Every answer is recorded in `side_effect_detail.gate`, so it can be computed later |
| ACTION tier 1 beyond `fs.*` (`app.open`, `xlsx.*`, `clipboard.*`, `notify.*`) | Gap-detector evidence | `app.open` and `xlsx.*` were swapped out of the twelve; the twelve holds one ACTION |
| Session sensitivity ratchet | When multi-turn sessions exist (Phase 4 session layer) | No sessions on the request path yet |
| NER for names | Not planned | A name is not a personal matter; the rule would block most messages |
| `vesper purge --topic` | Designed with the owner | Deletes on a similarity score; needs a review step |
| Nightly retention and usage checks | Phase 4 trigger layer | Run by hand until then |
| Encrypting the undo journal | Owner: may stay unbuilt | It copies the owner's own files, no more sensitive than the originals |
| DOI and title lookup in `paper.fetch` | History evidence | 0 DOIs in 4,367 questions; a title lookup is a search |
| Web search | Not in the twelve | Gap evidence first |
| Per-class database files | Not planned | Whole-store encryption chosen instead |
| DNS answer changing between check and connection | Accepted | The tool fetches addresses its owner typed |
| Carried from Phase 1: trace explorer (5), Docker sandbox (7), OCR (4), model parameter extraction (3), held-out golden slice (6), propensity as a probability (3) | As listed | Unchanged |

**Known and accepted (owner, 2026-09-19):** `src/vesper/memory/bootstrap/__init__.py`
builds imported trace ids from a UUID namespace string that contains the owner's public
GitHub username, on their own repository. It stays: changing it would re-key every
imported trace and every private label that refers to them, for no privacy gain.

---

## 10. Every Phase 2 choice made under the standing rules

Each step's document lists its choices with reasons; the ones that shape Phase 3:

- **Rules before models everywhere Phase 2 decided something** (side effects, personal
  matters, parameters): the history holds too little of each to train on, and stages 3–4
  have 20 ms and 10 ms. Live traces now collect the labels.
- **Measurements are counts, freezes are hashes, a held-out half is scored once.** After
  that, numbers are "after fitting" and say so.
- **Over-classify** when unsure: side effects resolve upward, sensitivity labels upward,
  an innocent `?code=` link is refused.
- **What leaves the machine is declared** (`egress:`) and shown before it leaves.
- **Deterministic plans**: `fs.organise`'s rules are fixed in code, so the same folder
  always gets the same plan; the ACTION contract applies exactly what was confirmed.
- **Whole-store encryption and export-before-encrypt**: a lost key loses everything, so
  a proven recovery file comes first.

---

## 11. What counts as passing the daily-use criterion

*Decided by the owner, 2026-09-19.*

"vesper is the owner's default tool for conversion and organisation", judged with

```powershell
vesper usage --since <the day after the session> --by-capability
```

over **the first two complete Monday–Sunday weeks** from that date. The stop rule needs
three complete weeks, so within two weeks it **cannot fire**: "no stop rule firing" is
true by construction, and the conditions below stand in for it. Passing means all five,
every one of them read off that command's output:

| # | Condition | Where it is read |
|---|---|---|
| 1 | **Daily**: used on at least 5 of 7 days in each week | the per-day rows (`--days 14`) |
| 2 | **Not collapsing**: week 2's mean requests per day is **at least 80% of week 1's**. A single quiet week must not fail the phase | the week rows, `per day` |
| 3 | **Useful, not just used**: at least 10 "did work" requests in each week, **at least 5 of them conversion or organisation** | the day rows; the `conversion and organisation` line of `--by-capability` |
| 4 | **Reliable**: failure rate at most 5% in each week, and each failure explained (a correct refusal, or a bug fixed) | the week rows, `fail`; `failed` per capability |
| 5 | **The default**: conversion and organisation did work on **at least 3 different days in each week** | the `conversion and organisation` line: `did work on N day(s)` |

**Conversion** is `doc.convert`, `docx.create_from_markdown` and `pdf.extract_text`;
**organisation** is `fs.organise` (fixed in `eval/usage.py`, `CONVERSION` and
`ORGANISATION`). A request counts for a capability only if it got past resolution: the
resolver records its top candidate even when it asked or matched nothing, and those
requests are counted as `(no capability)`. `vesper undo` and `vesper ask` are counted
under their own names.

What no number can see is a conversion done outside vesper. If one happens in the two
weeks, it is not a failure of the criterion; it is gap evidence, and worth a note.

After the exit, the stop rule itself is judged from the third complete week on.

---

## 12. Phase 3 — what it needs first

From `documents/vesper-build-plan.md`:

| # | Deliverable | Detail |
|---|---|---|
| 1 | Triage bundle | bge-small ONNX + seven heads; labels from bootstrap, **frontier-label 1,000, hand-correct** |
| 2 | Two-stage cache | Exact → semantic, staleness rules, false-hit tracking |
| 3 | Model cascade + circuit breaker | Hosted small + frontier. Local deferred |
| 4 | Parameter extractor v1 | Hosted small, schema-constrained |
| 5 | Cost governor | Budget caps, degraded mode, prompt caching from the first frontier call |
| 6 | Shadow execution (5%) | Run the next tier up, log both, never a side effect |
| 7 | Propensity logging | One float per routed decision, from day one of the cascade |
| 8 | First COMPOSITE | `project.scaffold_docs` |

**Exit:** the system chooses correctly between tool, action and model, **as measured on
the golden set**.

**The plan has changed since Phase 2 was planned: Revision 3** (2026-09-19, commit
cf0dbe6; "No phase, exit criterion or built component changes"). Seven additions on
models and adapters, marked *(rev 3)* in `documents/personal-ai-layer-complete-plan.md`
(Sections 12, 28, 31, 34 and 35), with the reasoning in `documents/vesper-build-plan.md`
Part A, A9–A15:

| Addition | Where | What it means for Phase 3 |
|---|---|---|
| Model and adapter registry | §28 | Every model or adapter vesper uses is a registry entry, pinned; defined before the cascade adds one |
| Admission gate | §28 | A model or adapter must beat the tier it would displace **on vesper's own golden slice**, not merely its bare base |
| Third-party adapter policy | §28 | Exact base revision, safetensors only, base and training-data licences, hash-pinned; model-card numbers graded weak |
| Decision-table rows | §35 | Tasks that tempt an adapter (constrained decoding, the resolver, Python/SymPy, scanners, execute-and-verify, a hosted vision model) already have a lower level that clears the bar |
| Specialist venue | §12 | A paid multi-LoRA host within the budget cap, or local at ≤ 1.5B, decided when the first specialist qualifies; otherwise not built |
| Hardware trigger | §12 | Local 3B/7B models are revisited only with a GPU of ≥ 12 GB VRAM |
| Drive as cold storage | §31 | Drive holds snapshots; nothing runs from it |

**Before any Phase 3 code:**

1. **Phase 2's exit passes and the owner merges it.** The real store should be encrypted
   before Phase 3 starts writing model output into it.
2. **Labelling the history (owner's decision, 2026-09-19): never through Gemini or
   Groq.** They are free tiers that may train on and human-review what they receive,
   which is exactly what the binding rule exists to prevent. Instead:
   - run the Phase 2 sensitivity gate over the history first, and **label only the items
     it rates NORMAL**; HIGH and CRITICAL items are excluded from labelling entirely;
   - label **in session**, under the same conditions as the side-effect work: the hash
     split fixed before anything is read, raw labels only in `data/`, no per-category
     counts, nothing sensitive paraphrased into git;
   - **label no more than the heads need.** The plan's 1,000 is a ceiling, not a target.
     The heads are linear on frozen bge-small vectors, calibrated; the working estimate
     is **at least 50 examples of the rarest class of each head**, plus a calibration
     slice. Label in batches of about 200 and stop when a learning curve on the dev
     half flattens. The first Phase 3 session reports the NORMAL count, the rarest class
     per head, and the number actually needed, as totals.
3. **Golden set version 4 comes first in Phase 3, before anything can route to a model**
   (invariant 8; owner's decision, 2026-09-19). Every existing "asks to write something"
   negative stays, as a guard that no TOOL may take it; new entries are added whose
   correct verdict is a model tier. Each flip or addition follows the existing rule: the
   owner's approval, and a replacement negative that tests a real risk (section 6).
4. **Propensity and shadow execution land with the cascade, not after it.** The shadow
   must never perform a side effect: it runs only NONE/READ capabilities or model calls,
   and it passes the same egress gate.
5. **Lifting the executor's refusal of MODEL and COMPOSITE is a deliberate change**, like
   ACTIONs in Phase 2: gate, `egress:` declaration, sensitivity ceiling and trace fields
   first.
6. **Every model call through `providers.stream_chat`.** With the step 6 gate, personal
   matters are HIGH, so a request that needs a model and carries one is refused (no local
   tier). Say so to the owner rather than relaxing a ceiling.
7. **Parameter extraction by model only where the rules fail** (invariant 3), and the
   extractor's input passes the gate like any other egress.
8. **Cost governor before the first frontier call.**

---

## 13. Starting a new session from this file

Paste this as the first message of a new chat:

> You are continuing **vesper**, a personal capability router in this repository
> (Windows 11, Python 3.12, `.venv`). Read these first, in order:
> `documents/phase-2-state-of-the-build.md` (this handover), `CLAUDE.md` (standing rules;
> they win), `.claude/skills/vesper-guardrails/SKILL.md`, then the skill the routing table
> in `.claude/skills/README.md` names for the task.
>
> **State:** Phases 0 and 1 are merged to `main`. Phase 2's eight steps are built on
> branch `phase-2` (pushed, not merged): 1,412 tests pass, `vesper eval` exits 0 (golden
> set v3: routing 93.0%, false dispatch 0.0%, 0 model calls). The exit test is the
> owner's: the real-store session (`documents/real-store-session.md`), organising the real
> Downloads and undoing it, and two complete weeks of `vesper usage` passing the
> definition in section 11. Merging to `main` is the owner's decision.
>
> **Rules that bind every step:**
> - Never read `exported_data/`, `data/reports/`, the labelled sets in `data/`, or any
>   new kind of trace content without asking first. Never commit private details: names,
>   employers, project names, absolute user paths. `run.txt` and `wakeupword/` are the
>   owner's; leave them untracked.
> - Never run anything on the real trace store (encrypt, purge, forget, snapshot, key
>   operations). Build and test on temporary databases.
> - Secrets only through `SecretsVault.require`, `.reveal()` only at the HTTP boundary;
>   never from env vars, files or arguments; never ask for a key in chat. Every model
>   call goes through `core/providers.stream_chat`.
> - Sensitive history: totals only, no paraphrases, synthetic tests. Freezes cited by
>   rules hash. Fix a held-out half by hash before reading; score it once.
> - Proceed without asking except for: private data not cleared; merging or pushing to
>   `main`, force-pushing, deleting branches or data; changing a measured threshold or
>   anything the golden set scores; contradicting a binding document (`CLAUDE.md`,
>   `documents/starter-twelve-swaps.md`, the guardrails skill); an irreversible action
>   outside the repo. Otherwise pick the recommended option and record it with reasons in
>   the commit message and the step's document.
> - Push the working branch after each step's final commit, after the suite, ruff and
>   `vesper eval` pass. Check every commit message for per-category counts and private
>   details.
>
> **Do not start Phase 3 until the owner says Phase 2 has passed its exit.** When they
> do, section 12 lists what comes first, and records two decisions already made: the
> history is **never** labelled through Gemini or Groq (only items the gate rates NORMAL,
> labelled in session, no more than the heads need), and **golden set v4 with model-tier
> entries comes before anything can route to a model**. Begin by telling the owner what
> you read and what you propose for golden set v4.
>
> **Before proposing anything that involves a model** (a tier, a provider, the cascade,
> the triage heads, an adapter, a prompt), read **plan Revision 3**: the *(rev 3)*
> sections of `documents/personal-ai-layer-complete-plan.md` (12, 28, 31, 34, 35) and
> A9–A15 in `documents/vesper-build-plan.md`, summarised in section 12 of this file. A
> proposal that adds a model must name its decision-table row and say how it passes the
> admission gate.

---

## 14. Repo map (changes since Phase 1 in bold)

```
src/vesper/
  capabilities/   spec.py loader.py registry.py index.py errors.py
                  specs/tools/*.yaml   (9)   specs/actions/fs_organise.yaml
                  tools/     documents pdf authoring text code environment
                             **files (fs.search) web (web.fetch_clean, web.get) paper**
                  **actions/   filesystem.py organise.py known_folders.py ruff.toml**
  core/           resolver executor parameters orchestrator workspace composite services
                  office_client binaries cascade providers provider_config enums paths
  verify/         contract dispatch policy checks/*.py   (21 checks; **actions files
                  search web paper** new)
  eval/           golden runner report **side_effects sensitivity usage**
                  golden/phase-1.yaml (v3) **side-effects-derived*.yaml**
  memory/         traces schema (migrations to 5) sqlite (**SQLCipher driver**)
                  **encryption** bootstrap/*
  safety/         redaction secrets sensitivity **personal side_effects undo confirm
                  retention** sandbox/*
  triage/         embed.py
  cli/            main request eval capabilities ask analyze importer office secrets
                  console **undo store lifecycle usage**
tests/            64 files, 1,412 tests; conftest.py guards the real Credential Manager
documents/        + side-effect-classifier, undo-journal, confirmation-gate,
                  action-handlers, starter-capabilities-phase-2, sensitivity-gate,
                  data-lifecycle, real-store-session, daily-use, this file
.claude/skills/   13 skills; action-safety, privacy-egress, capability-authoring and
                  trigger-authoring updated in Phase 2
```

**Skills to load:** `vesper-guardrails` first; `model-tiering` and `ml-training` for
Phase 3's cascade and triage heads; `privacy-egress` for anything that leaves the
machine; `action-safety` for anything that mutates; `evaluation` for golden set v4;
`orchestration` for the first COMPOSITE; `trace-instrumentation` for propensity and
shadow rows.
