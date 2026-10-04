# vesper — state of the build during Phase 6

*Started 2026-10-04 (checked against the system clock). Written incrementally, one section per
deliverable as it lands, so a new session can resume from this file alone. Read it with
`CLAUDE.md` (the standing rules, which win wherever the two differ), the `vesper-guardrails`
and `evaluation` skills, and `documents/phase-5-state-of-the-build.md` (everything before
Phase 6). Section 9 is a prompt that starts a new session from this file.*

---

## 1. Where Phase 6 stands

**Branch `phase-6`**, created 2026-10-04 from **`origin/main` at `f95fb48`** ("Merge branch
'phase-5': golden set v27 ..."), never from this machine's local `main`. Earlier the same day
the owner had every company-authored commit rewritten to `eswaroy <rangaeswar890@gmail.com>`
and force-pushed (file trees byte-identical, hashes changed). What was found before branching:

- `origin/main` = `f95fb48`, `origin/phase-5` = `1f3d259`; this machine's local `main`
  (`ced0220`) and `phase-5` (`e44b60f`) still hold the old hashes and diverge from `origin` at
  every commit. **Their trees are identical** to `origin/main`'s (`c8ec232`, checked tree hash by
  tree hash), so creating `phase-6` changed no file. Neither local branch was checked out,
  reset or pushed; cleaning them up is the owner's (or the session coordinating it).
- No uncommitted change and no stash; the owner's four files untracked, as always. A peer
  session (`vesper-2d`, the one that did the rewrite) was told which files this session touches
  and confirmed it had nothing in progress.

**Goal** (plan section 36): the number that redirects the next six months. **Exit:** you can
answer "did that change help?" with a number, and you know your tool coverage %.

| # | Deliverable (plan section 36, Phase 6) | Status |
|---|---|---|
| 1 | Golden set to 200-400, stratified, with a held-out slice | **done, waiting for the owner's labels** (4.1, 4.2): visible set v28, 252 entries; the held-out slice (~100) is labelled by the owner |
| 2 | Eval harness: automated scoring, versioned results in git | **done** (4.3): `vesper eval --record`, `--history`, the held-out gate |
| 3 | Replay harness: offline policy comparison | **used** (4.2): two policies compared on the golden set, the live window and the imported history; no named-policy registry needed |
| 4 | Feedback capture: explicit, implicit, undo-as-label | not started |
| 5 | Capability health: smoke tests, weekly job, DEGRADED | **done** (4.4): 32 smoke tests pass here; `vesper health`, the weekly job and three-in-a-row set aside and take back; `health.weekly` disabled until the owner enables it |
| 6 | First metrics report and **tool coverage %** | not started |

## 2. Baseline before any Phase 6 change (2026-10-04, `f95fb48`, on battery, 90%)

| Check | Result |
|---|---|
| `pytest` | **2,981 passed, 4 skipped, 1 failed**: the known battery-only `test_classification_fits_the_stage_4_budget` (median 15.66 ms against 10 ms; 8 min 53 s run). Not loosened |
| `ruff check .`, `ruff format --check .` | clean (352 files) |
| `vesper capabilities check` | 50 specs valid |
| `vesper triggers check` | 7 specs: 6 active, 1 planned; valid |
| `vesper eval` (golden set **v27**) | 224 entries; routing 88.4%, recall@1 90.8%, **false dispatch 0.0%**, refusal 84.3%, clarify 9.8%, route accuracy 86.2%, **0 wrong**, model answered wrongly 2, unanswered 5, 15/15 executed and verified, resolve p50 2.97 / p95 7.34 ms (battery: upper bounds). **Matches the number this phase was briefed with** |
| `vesper secrets list` | `gemini_api_key`, `groq_api_key`, `trace_store_key` (names only) |
| `vesper cost` | $0.00 of $20.00 this month; 187 calls (180 Gemini, 4 local, 3 Groq) |
| Real store (counts only) | schema 10; 5,937 rows, 5,079 imported, 0 shadow; **358 live top-level requests** (172 typed, 154 spoken, 32 by trigger), 2026-09-15 to 2026-10-04; 1 explicit rating, 8 undone, 24 re-asked, 48 `vesper compare` rows |

**Daily use** (`vesper usage --by-capability`, counts only): uses on five days only (09-25,
09-26, 09-27, 10-03, 10-04); one complete week, so the stop rule has nothing to judge. The
Phase 2 window (2026-09-28 to 2026-10-11) is judged 2026-10-12.

**Two corrections to the brief this phase started from**, found by reading the code: `vesper
rate` **does** exist (`cli/ask.py`, beside `:good`/`:bad`); and only **36 of the 50** specs
declare a `smoke_test` (the 14 without one include `system.power_status`, `gh.clone`, every
MODEL and every COMPOSITE), and none had ever been run.

## 3. The owner's decisions for Phase 6

| Asked (2026-10-04) | Decision | What it means |
|---|---|---|
| Where the held-out slice comes from | **The owner labels it; no session ever sees it** | `vesper holdout label` draws about 100 of the owner's real requests and shows them only at the owner's terminal; the file holds trace ids and labels, never words, and stays in `data/` (4.1) |
| A frontier model for golden references | **Not used** (decided by this session without spending: the alternative needs no yes) | Golden entries are verdicts (a capability, a model, the wish list, a question), written by hand as all of them have been; nothing is scored by a model as judge |

## 4. What each deliverable built, and its numbers

### 4.1 The held-out slice, and the audit of the visible set (deliverable 1, part 1)

*Code: `eval/holdout.py` (draw, file, labelling, `to_golden`), `cli/holdout.py` (`vesper
holdout label|status|reset`), `eval/golden.py` (`GoldenSet.sealed`), `eval/runner.py`
(`EvalReport.sealed`, `sealed_summary`, `copied_from_specs`, `fresh_metrics`),
`eval/report.py` (`format_sealed`; `format_report` refuses a sealed report), `cli/eval.py`
(`_held_out`), `cli/lifecycle.py` (`vesper forget` reaches the slice), `tests/conftest.py`
(`never_the_owners_held_out_slice`). Tests: `test_holdout.py` (15), `test_golden_copies.py` (2).*

**The held-out slice, as the owner chose it.** A slice catches overfitting only if whoever tunes
vesper never sees it, and the tuner is a session like this one. So:

- **Drawn from the trace store, seeded and stratified** (`STRATA`, seed `20261004`): 30 live
  requests vesper dispatched, 20 it routed to a model, 15 it did neither with (wish list,
  questions back), and 35 from the imported chat history, the real distribution of what the
  owner asks. A live stratum short of its share leaves the rest to the history. Only rows rated
  NORMAL (an unrated row is left out), typed or spoken by the person (never a trigger, a
  `vesper compare` row or vesper's own commands), one per distinct text hash, and never a
  request the visible set already holds (compared by hash: drawing reads no words). Pools on
  the real store (counts only): 207 distinct live requests, 3,859 imported.
- **Labelled by the owner at their own terminal**: each request shown with only where it came
  from (typed, spoken, imported), never what vesper did with it, so the answer is not
  anchored; one key or a capability's id; saved after every answer; `q` stops, `b` goes back.
  It refuses without a terminal, so a session's shell cannot run it by accident.
- **No words in the file.** `data/eval/held-out/held-out.json` keeps trace ids, text hashes and
  labels. The words are read from the encrypted trace store when it is scored, so the slice is
  never less protected than the history; `vesper forget` leaves a tombstone in its place (its
  folder is one of the private sets `forget` cleans) and a purged trace is counted as gone.
  Never committed.
- **Aggregate only, in code.** A sealed `GoldenSet` gives a sealed `EvalReport`, whose
  `as_dict()` is `sealed_summary()` (counts and rates, wrong decisions by the kind of outcome
  expected) and which `format_report` refuses; `vesper eval` prints `format_sealed`. Tests check
  that no entry id or word reaches the text or the JSON. **A wrong decision there is fixed by
  sampling new visible entries of that kind, never by looking.**
- Its identity is `slice_hash`: the labelled entries and their labels, not the file's layout. A
  label added, changed or forgotten is a new slice, and numbers compare only within one.
- **Scored, not gated, in this commit**: the gate against a recorded baseline arrives with the
  versioned results (deliverable 2).

**The audit of the visible set (v27, 224 entries)**, by class and coverage:

| Expected | Entries |
|---|---|
| TOOL | 78 |
| ACTION | 46 |
| COMPOSITE | 15 |
| MODEL (`image.ask`) | 2 |
| a model's answer (`route: model`) | 55 |
| the wish list (`route: wish`) | 28 |

- **`web.fetch_clean` had no entry at all**; eighteen other capabilities had fewer than three
  (`fs.organise` one). Version 28 fills them (4.2).
- **66 of the 224 entries (29%) are word for word a spec's own intent example or anti-example**:
  49 of the 141 dispatch entries, 17 of the negatives. They score by memory (the embedding of an
  example matches itself), so they flatter recall. They stay, because removing them would break
  every comparison with earlier versions; `vesper eval` now reports the others apart, and
  `test_golden_copies.py` freezes the list so it can only shrink (a new entry copying a spec, or
  a new example copying an entry, fails it).
- 73 entries are tagged synthetic (`phase-3-synthetic`, `phase-4-synthetic`); 71 are
  `owner-supplied`; the rest carry history-cluster tags.

**Measured** (golden set v27, unchanged; battery): routing 88.4%, recall@1 90.8%, false dispatch
0.0%, 0 wrong, exactly as before. **Not copied from a spec: routing 85.4%, recall@1 87.0% (of
92), false dispatch 0.0% (158 entries).** That is the visible set's honest generalisation
number; the held-out slice will be the independent one.

### 4.2 Golden set v28, the wrong dispatch it found, and the first policy comparison (deliverables 1 and 3)

*Code: `eval/golden/phase-1.yaml` (v28), `specs/actions/docx_replace_text.yaml` and
`docx_append_text.yaml` (1.2.0). Record: `documents/golden-set-phase-1.md`, Version 28.*

**Version 28** fills the audit's gaps, every entry written fresh and before the run: 23 dispatch
entries (three for `web.fetch_clean`, and at least three for every capability), five negatives
beside them (a how-to about web pages, a question about a folder, a question about the Hub, a
chart nothing draws, a web search for prices). 252 entries: 164 should dispatch, 88 should not.

**Its first run found a wrong decision**: `wrd-06`, `in notes.docx change "Monday" to "Tuesday"`,
dispatched `docx.append_text` (0.850, lead 0.065). `docx.replace_text`'s trigger knew only the
verb-first form; with the file named first no trigger fired, and by meaning the append spec won.
The gate would have shown "append ... to notes.docx" and asked first, so nothing would have been
changed unseen, but it is a wrong ACTION on a document. **Fixed by structure, not by the entry**:
`docx.replace_text` 1.2.0 adds a trigger for the file-first form; `docx.append_text` 1.2.0 adds
an anti-trigger (a request opening with replace/change/swap, or with the file and then one of
them, is never an append). The loader checks that no append example is refused by it and that
the new trigger fires on no other capability's example.

**The comparison (deliverable 3's first real use).** Two policies, A (before) and B (after), on
the same instruments:

| | A | B |
|---|---|---|
| Golden v28: routing / recall@1 | 86.5% / 87.8% | **86.9% / 88.4%** |
| Golden v28: false dispatch | 0.4% (1 wrong) | **0.0% (0 wrong)** |
| Golden v28: not copied from a spec, routing / recall@1 | 83.3% / 83.5% | 83.9% / 84.4% |
| Entries whose outcome changed | | exactly one, `wrd-06` |
| `vesper replay --last 30d --json` (245 live requests) | 10 would change from what was stored | **identical** |
| The imported history, decided again (3,845 distinct NORMAL questions, stored vectors, counts only) | 98 dispatch, 93 clarify, 1 multi-step | **identical** |

So the fix moves only the phrasing it targets, which no real request has used yet: a measured
gain on the instrument and no change on real traffic. The seven other new misses are cautious
(asked instead of deciding: `wfc-02`, `wrd-05`, `fsr-01`, `fsr-02`, `ghi-03`, `xls-09`, and
`neg-80` asked rather than going to the wish list); nothing was tuned for them.

**Replay needs no named-policy registry for this.** The candidate policy is the checkout (the
Phase 4 design): run before, change, run after. The history comparison used a measurement script
(not shipped) over `eval/replay.replay`, the same function `vesper replay` uses, on the imported
rows' stored vectors (3.5 minutes on battery). Whether to ship it as `vesper replay --history`
is decided with deliverable 6, which needs the same projection.

**Found on the way, for deliverable 6**: decided by today's rules alone, the owner's imported
history (what they ask chat assistants) goes **2,634 of 3,845 (68.5%) to the wish list**, 1,025
(26.7%) to a model, 98 (2.5%) to a capability, 93 (2.4%) to a question back. Most of what the
owner asks is phrased as an instruction ("write ...", "fix ..."), which the mood reader treats as
an instruction nothing does; in live use the interpreter (stage 7, a model call) reads such a
request before the wish list does, which a replay cannot see. The golden set's known misses
`neg-06` and `neg-53..56` are this same limit.

### 4.3 Versioned results in git (deliverable 2)

*Code: `eval/results.py` (`build_line`, `append`, `read`, `held_out_regression`,
`format_history`), `cli/eval.py` (`--record [--note]`, `--history`, the held-out gate),
`tests/conftest.py` (`never_the_committed_results`). The history:
`src/vesper/eval/results/golden.jsonl`. Tests: `test_eval_results.py` (11).*

**What it adds beyond the version comment in the golden YAML.** Twenty-seven versions left their
numbers in commit messages and handover prose, so finding "what was recall@1 at v19" meant reading
history. Now `vesper eval --record --note "..."` appends one line to a committed, append-only
JSONL: the golden set's version and content hash (line endings folded), every headline number
with its counterpart (routing, recall@1, false dispatch, refusal, clarify, route accuracy, model
answered wrongly, unanswered, the uncopied subset), the ids of the visible entries that failed
(so a diff shows which flipped), execution and resolve p50/p95, the other slices' wrong counts,
the held-out slice's aggregates and hash, the commit the tree sat on and whether it differed, and
whether the laptop was on battery. **`git log -p src/vesper/eval/results/golden.jsonl` is the
measurement history**; `vesper eval --history` prints it as a table.

**Decisions:**

- **Append-only, in order, content-free**: a line older than the last is refused; nothing
  rewrites the file; ids and numbers only (the held-out slice's words never, and only its
  aggregates). Written as bytes, LF on every platform.
- **The commit recorded is the one the working tree sat on** (`git rev-parse` through the
  project's own MinGit), with `dirty` saying it had changes: the line is committed together with
  the change it measures, so the commit that adds the line is the one measured.
- **The held-out gate is relative, never absolute.** The slice is real requests labelled by the
  owner and will never be perfect, so `vesper eval` fails only when the held-out slice, *with the
  same hash*, has more wrong decisions than its last record. A new slice (labels added or
  forgotten) has no baseline until a run is recorded. A failure names the kind of outcome expected
  where it went wrong, never the entry.
- `--record` measures the shipped golden set whole (refused with `--golden` or `--only`). Tests
  can never append to the committed file (conftest points it at a scratch one).

**The rule from here on** (evaluation skill's ship gate, `CLAUDE.md`): a commit that changes
routing, thresholds, prompts, models or the golden set records a line with it.

### 4.4 Capability health: smoke tests that run, DEGRADED that persists (deliverable 5)

*Code: `capabilities/smoke.py` (running one smoke test), `capabilities/health.py` (the marks,
three in a row), `capabilities/checkup.py` (one whole run, `--fix`'s repairs),
`capabilities/spec.py` (`SmokeTest`, `_smoke_rules`), `capabilities/registry.py` (`health=`,
`refresh_health`, `declared`, `degraded_reason`; matches mapped to current specs),
`capabilities/loader.py` (recorded answers are fixtures too), `core/resolver.py` (a set-aside
capability is UNAVAILABLE, with why), `core/executor.py` (`unmet_conditions`,
`Execution.environment`, `ActionPlan.environment`), `core/orchestrator.py` (the refresh, and
`_environment_failure`), `memory/traces.py` (`TraceStore.environment_failures`),
`cli/session.py`, `cli/health.py` (`vesper health`), `cli/eval.py` (a note when marks exist),
`triggers/maintenance.py` and `triggers/specs/health_weekly.yaml`, every spec's `smoke_test`,
`tests/fixtures/budget.xlsx` (`make_fixtures.budget_xlsx`). Tests: `test_capability_health.py`
(22); `tests/conftest.py`'s `never_the_owners_health_marks`.*

**What was there.** `Status.DEGRADED` existed and the registry's filter excluded it, but nothing
ever set it: status was read once from YAML. 36 of 50 specs declared a `smoke_test`, and **none
could ever have run**: the field held a fixture and assertions, never the call. Four expectations
were wrong as well (`pdf.extract_text` compared a list to 1; `pdf.index_and_rename` and
`fs.organise` named output fields that do not exist; `xlsx.read` pointed at a folder with no
workbook), the networked tools named their recorded answer as the fixture with no way to serve it,
and the weekly trigger only re-checked that specs load.

**A smoke test now states its call** (`params`, with `{fixture}`, `{fixture_text}`, `{scratch}`,
`{scratch_dir}`), what the result must hold (`expect`: equality, or `name_at_least` on a number or
a list), and for a networked capability a recorded answer (`http`); or `skip` with the reason it
cannot run offline. All 50 specs declare one. It runs **on the path a request takes**:

| Kind | How | Specs |
|---|---|---|
| Local TOOL | the `Executor`: preconditions, the sandbox, an attempt folder in a scratch run root, the spec's verifier | 12 |
| Networked TOOL | the same, entered through `smoke.with_recorded_http` inside the sandbox child: every request answered with the recorded fixture by an in-memory transport, every host resolved to a fixed public address. **Nothing leaves the machine** | 7 |
| File ACTION | read-only plan, then applied **to scratch copies only** through a scratch undo journal, verified by the spec's checks, undone | 8 |
| Plan-only ACTION | the plan, never applied (an app, a post, a download, or vesper's own lists) | 5 (social.post_bluesky is *not configured* until its keys exist) |
| `skip`, with the reason printed | `calendar.agenda`, `corpus.reindex`, `memory.remember` (the owner's own data), `gh.clone`, `hf.download` (no recorded-answer seam / several pinned files), `ui.act`, `ui.click`, `ui.type_text` (their plan needs a window on screen: unattended, a check would set a working capability aside), the 5 MODELs (an answer needs a model) | 13 |
| A COMPOSITE | follows its steps: the registry sets it aside when a step is | 4 |

**Decisions (owner's delegation):**

- **The safety boundary is in the spec validator, not in good intentions**: an applied ACTION
  smoke test must use `{scratch}`/`{scratch_dir}` for every path and never `{fixture}`; an
  APP_STATE, IRREVERSIBLE or networked ACTION must be `plan_only`; MODEL and COMPOSITE may only
  `skip`. A capability whose key is absent is *not configured*, never failed.
- **Where DEGRADED lives**: `data/health/status.json`, one mark per capability *and version*
  (`since`, source `smoke` or `preconditions`, reason, trace ids). Not an in-memory change to the
  loaded spec (it would not survive a reload) and not the YAML (that is the declaration, in git).
  The registry hands out a `dataclasses.replace` copy with status DEGRADED, so every reader of
  status sees it with no code of its own; a mark names its version, so a fixed capability (a new
  version) is ACTIVE until checked. An unreadable file sets nothing aside (health only restricts).
- **It reaches a running prompt or tray**: `run_request` calls `registry.refresh_health()`
  first (one `stat`; measured **43 µs p50 / 58 µs p95**, re-applying after a change 0.39 ms, on
  battery). Found by the tests: the same state object that writes a mark (the three-in-a-row
  rule) must still be applied, so the registry tracks what it applied apart from what the state
  read. Also: the intent index keeps the spec objects it was built from, so `Registry.match` hands
  each match the current spec (else a capability taken back could be dispatched stale and refused).
- **Set aside is said, never routed around**: the resolver treats a DEGRADED best match like an
  offline one: UNAVAILABLE, "it is set aside on this machine: <why> (`vesper health` checks it
  again)". Its exact trigger still fires for that purpose.
- **Three in a row counts the machine, never the input**: only `binary_available`,
  `service_available` and a path the spec names outright (no `{parameter}`) count. The row
  records `plan_json.preconditions.environment` (labels only); on a failure the last two
  requests that reached the capability are read from the traces (`TraceStore.environment_failures`,
  so a restart forgets nothing); the third sets it aside and the reply says so. A missing key,
  being offline or a full disk never counts. Conservative by construction: an unflushed earlier
  row is not counted, so a burst can only fail to set aside, never set aside wrongly.
- **The weekly job writes marks at any autonomy level**: setting a broken capability aside only
  *restricts* what vesper offers (fail closed), the next passing check undoes it, and the
  notification says what happened. `health.weekly` stays **disabled**: enabling it is the owner's.
- **`vesper health --fix` repairs only what vesper can repair itself, safely**: a LibreOffice
  that will not start listening (a corrupt profile, its usual cause) by sending
  `tools/libreoffice-profile` to the Recycle Bin (it makes a fresh one; restorable), after
  asking. It never fetches a program: GitHub's release files come through a signed redirect the
  egress gate refuses, and loosening that is the owner's call; it prints where each missing
  program comes from (its `SOURCE.txt`) and its checksum. Checking whether LibreOffice starts
  does start the listener, as any conversion would. **Not run for real** (the owner's yes).
- `vesper eval` measures the policy without this machine's marks (the golden set stays
  comparable), and notes any. `vesper health --dry-run` checks without setting anything aside.

**Measured** (this machine, battery 38%, `vesper health --dry-run`, the first time any smoke
test ever ran): **32 passed, 0 failed**, 13 skipped with a reason, 1 not configured, 4 composites
following their steps; **9.9 s** for the whole run. Slowest: `web.fetch_clean` 1.07 s,
`pptx.create_from_markdown` 0.87 s, `doc.convert` 0.84 s (the LibreOffice listener).

## 5. Mistakes made in Phase 6, and the guard each now has

| # | Mistake | Guard |
|---|---|---|
| 1 | The brief said `vesper rate` did not exist and that ~50 specs declare a smoke test; neither held | Read the code before planning; both corrected in section 2 |
| 2 | The `CLAUDE.md` edit for 4.1 went through a Python heredoc carrying `\"` escapes, the exact habit the owner's memory note and Phase 5's mistakes 4, 5, 18, 19 and 23 forbid | Read back byte for byte: no backslash, no control character, LF only. Recorded because the rule failed, not because harm came of it; every later edit holding a backslash goes through the Edit tool |
| 3 | The first run of golden v28 found a **wrong dispatch**: `in notes.docx change "Monday" to "Tuesday"` reached `docx.append_text` (0.850) | Not tuned away, and not committed with a failing gate: the instrument (v27) landed first; v28 lands with the structural fix and its replay comparison (4.2) |
| 4 | Again, during deliverable 2: an edit script carried `\"` and `\n` escapes (`eval/results.py`, its tests). Strictly, every earlier script in this phase that used `\n` in a Python string broke the rule's letter too | Each file read back: parses, no control character, LF only. **From here on every in-place edit uses the Edit tool**, whatever it holds; scripts only append or create |
| 5 | 36 smoke tests had been declared since Phase 1 and none could ever run (no call stated), four with wrong expectations; nothing checked them | A smoke test states its call or says why it cannot run; the validator enforces the shape and the scratch-only boundary; `test_every_real_capability_declares_a_smoke_test_or_why_not`; the weekly job now runs them |
| 6 | Two skip reasons first named test files that do not exist (`tests/test_ui_screen.py`, "its tests") | Checked with `ls`/`grep` before committing; each reason now names the file that covers it |

## 6. Built, but waiting for data

| Thing | Waiting for |
|---|---|
| The held-out slice (4.1) | **The owner's labelling session**: `vesper holdout label` (about 30-45 minutes; resumable) |

## 7. Deliberately not built in Phase 6 (so far)

| Thing | Why |
|---|---|
| Golden reference *outputs* from a frontier model | The golden set scores decisions, not answers; no model-as-judge exists to use them, and the no-paid-frontier decision stands |

## 8. Commands added in Phase 6

```powershell
.venv\Scripts\vesper.exe holdout label           # you, at your terminal: label your drawn requests
.venv\Scripts\vesper.exe holdout status          # counts only
.venv\Scripts\vesper.exe eval                    # now also: the held-out slice, in aggregate
.venv\Scripts\vesper.exe eval --record --note "what changed"   # append to eval/results/golden.jsonl
.venv\Scripts\vesper.exe eval --history          # every recorded run, oldest first
.venv\Scripts\vesper.exe health                  # every smoke test now; set aside / take back
.venv\Scripts\vesper.exe health --dry-run        # the same, changing nothing
.venv\Scripts\vesper.exe health --list           # what is set aside, and why
.venv\Scripts\vesper.exe health --fix            # repair what vesper can, after asking
```

## 9a. What only the owner can do next

1. **Label the held-out slice**: `vesper holdout label` at your own terminal. About 100 of your
   requests, one at a time; type what vesper should do (a capability's id or its start, `m` a
   model answers, `w` the wish list, `c` it should ask which, `s` skip). What vesper actually
   did is not shown, on purpose. `q` stops; running it again carries on.
2. **The weekly health check, if you want it**: `vesper triggers enable health.weekly` (Sundays
   02:00, while the prompt or tray runs). It sets aside what stops working and takes it back
   when it works again; it sends nothing anywhere. `vesper health` does the same on demand.
3. **`vesper health --fix`** is yours to run: today it can only offer a fresh LibreOffice
   profile (to the Recycle Bin, restorable) when LibreOffice will not start. Nothing needs it now.

## 10. What the next session builds

Deliverables 2-6, in order (section 1).

## 9. Starting a new session from this file

> You are continuing **vesper** Phase 6 on branch `phase-6` (Windows 11, Python 3.12, `.venv`).
> Read, in order: `documents/phase-6-state-of-the-build.md` (this file), `CLAUDE.md`, the
> `vesper-guardrails` skill, then `evaluation`. Verify the baseline yourself (`pytest`, `ruff
> check .`, `vesper capabilities check`, `vesper triggers check`, `vesper eval`) before changing
> anything. **Never read `data/eval/held-out/`, never run `vesper holdout label`, never look up
> the slice's trace ids, and never change code because of a held-out number** except by adding
> visible entries of the failing kind. Section 1's table says what is built; section 10 what is
> next; section 9a what only the owner can do. Check every date you write against `date`.
> Commit as `eswaroy <rangaeswar890@gmail.com>` with explicit paths only, never stage
> `capabilities_improvements.txt`, `cap's and their (commands)`, `run.txt`, `wakeupword/` or
> `documents/local-models-analysis.md`, no `Co-Authored-By` trailer, and push `phase-6` after
> each deliverable.
