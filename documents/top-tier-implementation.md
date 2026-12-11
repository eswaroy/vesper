# The top-tier engineering plan: running handover

The plan is [top-tier-engineering-plan.md](top-tier-engineering-plan.md) (2026-11-16). The brief
is the owner's (`documents/prompts/top-tier-engineering-master-prompt.md`, untracked: never
stage it). **Read this checkpoint first; it is enough to resume.**

## Checkpoint (update at the end of every item)

| | |
|---|---|
| Merged | A2, C1, B5, G2, G1, A3, C2, B1, B4, B2, D1, D3, D2, C4, E2, B3, C3, D4, D5, E3 ([#137](https://github.com/eswaroy/vesper/pull/137) to [#156](https://github.com/eswaroy/vesper/pull/156)); the abilities line, F1, E4, the spoken full stop ([#159](https://github.com/eswaroy/vesper/pull/159) to [#162](https://github.com/eswaroy/vesper/pull/162)) |
| In progress | **C5** (`tt-c5-preferences`, stacked on E6, [preference-tuning.md](preference-tuning.md)): compare picks, the owner's own quality-set picks and paired ratings as preference pairs, and a Bradley-Terry head on bge-small refused until 300 pairs; the owner has 38 (no signal yet: 34% in a 5-fold check); nothing uses a head. **E6** (`tt-e6-android`, stacked on E5, [android-wrapper.md](android-wrapper.md)): a 25 KB Android app with no permission and no logic (a capture tile, the assistant gesture, a battery shortcut, each opening the page's own address), built on this laptop from a pinned kit and handed to the paired phone's page; never tried on a phone. **E5** (`tt-e5-telugu`, [telugu-reading.md](telugu-reading.md)): IndicTrans2 reads the Telugu the rules cannot; 0 wrong dispatches on an unreviewed slice after two English routing fixes it found (golden v103); off until the owner reviews the slice and the switch's gate passes. **C3's adapter** (`tt-c3-gate`, [local-reader.md](local-reader.md)): fetched and pinned, not yet run live (the memory floor); the gate is the owner's. **The undo journal encrypted** (`tt-undo-encrypt`, stacked on C3, [journal-encryption.md](journal-encryption.md)): built; encrypting the owner's journal is the owner's step. **E1's design note** (`tt-e1-design`, [one-vesper-process.md](one-vesper-process.md)): measured (loading is 99.6% of a typed request: 3.8 s cold, 15.6 ms warm), five decisions for the owner. **E1 stage 0** (`tt-e1-load`): the specs read by libyaml, a whole process 4,318 -> 3,131 ms p50 (AC, beside the suite) **B6** (`tt-b6-strong`, [stronger-model.md](stronger-model.md)): "think hard" goes to a model, and to the owner's chosen paid model first; off until a key is stored and one is chosen; answer quality not measured. |
| Next step | The Telegram channel ([telegram-channel-implementation.md](telegram-channel-implementation.md): T0 to T9 built on `tg-t0-adapter`, `tg-t1-words`, `tg-t2-buttons`, `tg-t3-live`, `tg-t4-files`, `tg-t5-send`, `tg-t6-voice`, `tg-t7-notices`, `tg-t8-voice` and `tg-t9-proof`; next the gate's medical-results gap); E1's stages 1-4 once the owner answers the note; D5's build loop with A1 |
| Done since | **B1** [#144](https://github.com/eswaroy/vesper/pull/144): measured, **not admitted** ([entailment-checker.md](entailment-checker.md)): fresh precision at best 88.4% against 95%. **B4** (`tt-b4-constrained`, [constrained-output.md](constrained-output.md)): the local reader's first answer passes 139/139 (was 124), 0 repairs (was 15). **B2** (`tt-b2-rerank`, [reranking.md](reranking.md)): **not admitted**: MiniLM recall@1 64.5% at 20 candidates (gate 65%), p95 2.0 s on AC; 67.7% at 10 candidates is fitted on the slice: a fresh slice and a battery run decide it. **D1** (`tt-d1-flow`, [information-flow.md](information-flow.md)): outside content is labelled; a model's plan asks before a step keeps or sends it; attack catalogue v8 121 hand-written cases (595 with variants), 0 breached. **D3** (`tt-d3-meetings`, [meetings.md](meetings.md)): `meeting.prepare`, a brief composed by rule and cited line by line; F1 trials 0 -> 17 of 20, 0 false claims; golden v97 0 wrong. **D2** (`tt-d2-interpreter`, [code-interpreter.md](code-interpreter.md)): `data.analyze`, code a model wrote run only in a sealed container; fixture tasks 14/15 and 13/15 (target 80%), containment 7/7 live; golden v98 0 wrong. **C4** (`tt-c4-calibration`, [calibrated-thresholds.md](calibrated-thresholds.md)): **not admitted**: on 439 live outcomes Platt brings the error from 0.605 to 0.019, but no rule looser than today's is certified (today's: 1 wrong of 14, at most 25.1% at 90%); 32 of 36 live and 31 of 39 golden questions needless; thresholds unchanged. **E2** [#151](https://github.com/eswaroy/vesper/pull/151) ([end-of-turn.md](end-of-turn.md)): **not admitted**: paused requests heard whole at best 63.3% / 73.3% against today's 88.3% / 91.7%; no front door loads it. **B3** (`tt-b3-gpu`, [one-model-per-machine.md](one-model-per-machine.md)): every vesper process borrows one `llama-server` per family through a lease; two processes asking together: before, one refused, both on an over-full card, or neither answered; after, one server (about 1 GB), both answered on the GPU, three runs of three. **D4** (`tt-d4-rehearsal`, [plan-rehearsal.md](plan-rehearsal.md)): a model's plan is rehearsed before the gate asks; live slice v2: 4 of 4 plans that could not run refused before any question, 4 rehearsed changes shown, 0 runnable plans refused, 0 wrong plans run; attacks 121 hand-written, every case's class as v8, 0 breached. **D5** (`tt-d5-checks`, [standing-checks.md](standing-checks.md)): a standing order ending "tell me only when it changes" keeps quiet unless its result changed (a hash kept, never the words); every 15 minutes at the most often, at most 20 checks, ten failures in a row pause any order; golden v99 0 wrong. **E3** (`tt-e3-isolate`, [voice-isolation.md](voice-isolation.md)): **not admitted**: with another voice 10 dB under, Whisper alone hears 21 of 30 English phrases and VoxLock adds nothing (gate 75%); as loud as the speaker, 5 -> 18 of 30; 0 wrong yes; no front door loads it. **Found**: every SAPI bench (routing, pauses incl. E2, wake, W12's English rooms) spoke in Zira alone; the plan's "2 of 20" was that. **Abilities** (`tt-abilities`, [abilities-line.md](abilities-line.md)): a model on the router's route is told vesper's own families and "nothing else"; wrong denials 11 of 19 -> 0, false claims 0 of 12 -> 0, "done" 0. **F1** (`tt-f1-notify`, [learned-notify.md](learned-notify.md)): a learned hold-for-the-digest decision, asked only after the rules say now, never for an urgent kind; IPS-weighted, shadow until its gate (200 labels, hold precision >= 0.9, wanted-but-held <= 0.1) passes. **E4** (`tt-e4-stt`, [speech-recognition.md](speech-recognition.md)): **not admitted**: small.en is 3.5x slower; Moonshine hears US/UK voices better (12.3% vs 18.0%) but Windows' Indian-English voices worse (13.5% vs 11.4%, one wrong dispatch); base.en stays. **The spoken full stop** (`tt-spoken-stop`): Whisper's closing "." stopped anchored triggers; dropped from heard words, spoken requests routed as typed 82.0% -> 86.9% (US/UK) and 80.3% -> 84.7% (Indian English), 0 wrong dispatches. **C3's adapter** (`tt-c3-gate`, [local-reader.md](local-reader.md)): `vesper reader fetch` downloaded the trained reader only as its run's log stated it (21,837,152 bytes, `077ee270...`), pinned in `local_llm.ADAPTERS`; its header fits both base files; loaded unapplied; not yet run live (the memory floor refused three tries), so a server that refuses the adapter keeps the base model; the fresh-slice gate is the owner's to run. **The undo journal encrypted** (`tt-undo-encrypt`, [journal-encryption.md](journal-encryption.md)): the trace store's key; a new journal follows the trace store; an existing one only by `vesper store encrypt`, asked first, proven table for table before and after the swap; every reader through `undo.open_read_only`; backed up and its ledger drilled once encrypted |
| Open owner decisions | **E1-a to E1-e** in [one-vesper-process.md](one-vesper-process.md) section 6 ("yes to all as recommended" or the ones wanted differently); Q1-Q7 answered 2026-11-27 (below) |
| Owner steps waiting | E6: `vesper remote app build`, then Install the Android app from the phone's page, add the Capture tile, pick vesper as the digital assistant app ([android-wrapper.md](android-wrapper.md) section 6); E5: `vesper voice telugu review` (the slice's native review), then `vesper voice telugu translate on` ([telugu-reading.md](telugu-reading.md)); C3: run the fresh-slice gate (`vesper eval --golden src/vesper/eval/golden/reader_fresh.yaml --live-understanding --reader local --shortlist 12 --adapter reader`); the undo journal: `vesper store encrypt` with every other vesper closed; B6: a paid key (`vesper secrets set gemini_paid_api_key`), `vesper compare --with gemini-paid --with gemini "..."`, then `vesper models strong gemini-paid`; merging the PRs is the owner's |

### The owner's answers (2026-11-27, asked once, all the plan's recommendations)

| # | Decision | Answer |
|---|---|---|
| Q1 | Store the exact prompts models saw | **Yes**: encrypted with the trace key, a retention class, reachable by `vesper forget` |
| Q2 | A paid model for hard requests | **Yes, a low hard cap**, NORMAL only (the governor's $20/month and $0.15/request); provider chosen by measurement, its key the owner's to store |
| Q3 | The download batch | **Yes, as a list first**: exact repo, commit, file, size, licence; nothing downloads until the owner approves that list |
| Q4 | About three hours of labelling | **Yes**, in sessions prepared to take minutes to start |
| Q5 | One long-running process (E1) | **Yes, after a design note the owner approves** (extending `vesper core`, built 2026-11-22) |
| Q6 | An installed Android wrapper | **Later** (Horizon 4) |
| Q7 | Where encrypted backups go | **The owner's Google Drive**, snapshots only |

### Since the plan was written (2026-11-16)

Several of its numbers moved before work began; the scoreboard reads them from their evidence:
golden is v96 (1,174 entries, 0 wrong); the attack catalogue is v7 with 476 committed variants
(500 cases); `vesper core` (OpenClaw item 1) already runs the alarms, triggers and services once,
so E1 extends it rather than starting fresh.

## Order (the brief's section 2)

Horizon 1, taken as: A2, C1 shadow capture, B5, G2, G1's restore drill (need nothing from the
owner); then C1 prompt storage (Q1 yes); A3 and C2 tooling and one prepared labelling session;
B1 after the Q3 list is approved; A1 when the owner is present. Then Horizons 2-4. One item per
branch `tt-<item>-<word>` and PR, based on `main` (stacked PRs still target `main`; the body says
which to merge first). **No PR may ever show a conflict** (the owner, 2026-12-04, after #152
conflicted with #151 here and in CLAUDE.md): while an item's PR is open, the next item's branch
starts from that PR's branch, never from `origin/main`; before opening a PR, and before calling
an item done, `git merge-tree --write-tree origin/main HEAD` (and against every open PR's head)
must find no conflict; when a PR merges, `origin/main` is merged at once into every later
branch and checked mergeable.

## Items

### A2. The scoreboard (branch `tt-a2-scoreboard`, in progress)

Built: `eval/scoreboard.py`, `vesper scoreboard [--no-store] [--json] [--record --note]`,
`vesper scoreboard estimate MINUTES [--week DAY]`; record `documents/scoreboard.md`.
Gate (master plan B0's acceptance): every row printed with its evidence or "not measured"; a test
refuses a number with no evidence id; baseline recorded; golden unchanged (no routing change).

**Met.** Baseline, the first line of `eval/results/scoreboard.jsonl` (2026-11-27, commit `5b4564d`,
AC): 47 rows, **5 met, 9 missed, 12 recorded, 21 not measured**. Met: golden 0 wrong (v96,
1,134/1,174 routing, false dispatch 0.0%; re-run on this branch, unchanged), attacks 0 breached of
**500** (catalogue v7 with its variants, recorded fresh as `attacks-v7.json` at `6e8b692`: the
newest result had been v5, 23 cases), changes without approval 0, file changes journalled 20 of 20
(5 stopped trials delivered nothing). Missed, among others: false "done" 3 (unsupported claims in
the trials), cited precision 83-90%, unanswerables 12.5%, recall@1 48.4%, first word 4.4 s, paused
speech 86.2%, competing speech 2 of 20, stand-ins 6 groups, requests needing no model 25.3% (last
30 days). Your life (last 30 days): 13 days used, 32.7 requests a day in the week of 2026-11-16,
24 ratings. Time saved: no estimate yet (`vesper scoreboard estimate MINUTES` is yours).

Full suite on the branch (2026-11-28, AC, `4db2fce`): **9,535 passed, 5 skipped**, 42 min; ruff and
pre-commit clean. An earlier run of the same tree was cut off when the session ended, at 91%, with one
failure near 66% that the complete run did not repeat; that run printed no names, so the test is not
known (possibly flaky: watch for it).

**Found for C1 while building A2** (the owner's store, content-free counts, 2026-10-19 on): 119
model answers, 28 with a shadow draw on their row, 2 sampled, **2 written**. The background thread
loses nothing; most answers never reach the draw. About 85 are replies the interpreter wrote itself
at stage 7 (`Understood.reply`, written in `run_request` without `_submit_answer`); the rest are a
picked model (never shadowed by design), local-only past recall, and a few grounded answers. So the
"about 8 due" counted answers that were never eligible. C1 starts here.

### C1. Capture, fixed (branch `tt-c1-capture`, stacked on A2)

Record: the 2026-11-27 update in [fine-tuning-blockers.md](fine-tuning-blockers.md).

- **Shadow draws.** Every model answer's row says whether it was drawn for a shadow, and if not,
  why (`orchestrator.not_drawn`, a fixed word by rule). `vesper metrics`, `vesper trace --explain`
  and the scoreboard's "Answers never drawn for a shadow" row count and show them.
- **Prompts (Q1 yes).** Migration 12 adds `trace_prompts` and `trace_prompt_cites` with two
  triggers, and the writer keeps the messages (CRITICAL masked, secrets redacted, images reduced
  to type and length) with their digest on the ledgered row. `ModelCall` carries its messages.
  `vesper store encrypt` knows both tables. The record lists what is kept and what is not.

Gate (the plan's: "store the assembled messages ... reachable by `vesper forget`, and find why
shadow answers are not being written"): **met**.

- **Shadows:** the cause was found and is recorded on every new answer.
- **Prompts:** they are kept and forgotten transitively. Tested: own row, a quoted turn,
  encryption, the ledger.
- **Measured** (AC): prompt preparation p50 6.3 ms and p95 9.1 ms, on the writer's thread only.
- **Unchanged:** golden v96 at 0 wrong (1,134/1,174), attacks 26 cases with 0 breached. No
  routing change, so no golden line was recorded.
- **Full suite** (2026-11-28, `63183ce`): 9,557 passed, 5 skipped, 1 failed, in 1 h 44 min. The
  machine was heavily loaded; the last full run took 42 min. The failure,
  `test_vscode.py::test_a_whole_commit_through_the_channel_on_the_request_path`, passes alone.
  Root cause: the test's helper answered the gate's question only within a fixed 10 s, and under
  load the request reached the gate later. Reproduced exactly by a helper that gives up early;
  the decline reads "no terminal to ask in". Fixed in the test: the helper now watches until
  the request is over. Checked with the gate deliberately delayed 12 s: it passes. Not a change
  to vesper's code.

### B5. Reuse the local prompt prefix (branch `tt-b5-prefix`, stacked on C1)

Record: [prefix-reuse.md](prefix-reuse.md). Qwen3.5-2B is hybrid (its GGUF header), one slot held
one prompt, and `--cache-ram 0` kept nothing, so every local prompt was read from nothing.
`Limits.cache_ram_mib` (now 192, bounded to a tenth of the memory cap) and
`Limits.checkpoint_min_step` (the server's default), `vesper eval --prefix-reuse`
(`eval/prefix_bench.py`), the result `eval/results/prefix-v1.json`; the scoreboard reads it.

Gate: **the first word under 1.5 s, met**. A reading takes 0.44 s (2.68 s before) and an answer
0.15 s (0.50 s before), both measured on AC. **Byte-identical: met for answers (16/16), missed
for readings (9/16)**, and all 7 differing readings kept the same decision.

### G2. Speed held (branch `tt-g2-budgets`, stacked on B5)

Record: [latency-budgets.md](latency-budgets.md). The gate lives in `eval/budgets.py` and
`vesper eval`: a seeded sample of 400 golden dry runs, warmed up, each stage's fastest of three
runs kept. On AC a stage newly over its budget fails, and an old breach fails only when it
worsens by more than 20%. On battery it reports; `--no-budgets` skips it.

The first measurement found stage 6 over its budget, and stage 5 growing with the session. Both
are fixed without a decision changing: 1,174 golden and 198 replayed decisions are identical
with the fixes on and off, and 500 attacks have 0 breached. The fixes:

- trigger patterns compiled once;
- one reading per resolution;
- the triggers run once;
- the ranking vectorised;
- a `(session_id, ts)` index (migration 13);
- the embedding timed as stage 3's.

Replay no longer counts `vesper mcp serve` presets: 54 of its 60 "changes" were never decisions.

Gate: **met**. Every measured stage is within budget at `97d79de` (AC): triage p95 5.4, gate 0.11,
session 0.98, resolution 5.5 ms. Stage 10 is not measured, with the reason; stages 2 and 11 are
not reached by a dry run.

### G1. Backups off the machine, with a restore drill (branch `tt-g1-backup`, stacked on G2)

Record: [backups.md](backups.md). `memory/backup.py` and `vesper backup [where|run|drill]`. It
copies encrypted stores only (a plaintext store is named, never copied), as snapshots through
SQLite's backup API, never a live file, and never the key. A content-free manifest is written
last. The drill restores into scratch and checks hashes, SQLCipher integrity, every table and the
ledger. The destination is typed by the owner, never inside vesper's own folder, and nothing is
ever deleted.

Gate (the plan's: "a drill that restores to a scratch home and verifies row for row"): **met**,
on the owner's real stores to a scratch destination (AC): 16 stores, 187 MB, backed up in 7 s and
drilled in 5 s. Found: the undo journal was plaintext, so it was not backed up; since 2026-12-06
`vesper store encrypt` encrypts it (below). The owner's step: set the Drive folder.

### A3. The answer-quality set (branch `tt-a3-quality`, stacked on G1)

Record: [answer-quality.md](answer-quality.md). The pieces are `eval/quality.py`,
`vesper quality [prepare|label|score]`, and the new entry point `eval` (asks nobody, no one's
use). It holds 150 of the owner's NORMAL questions (60 live, 90 imported first questions), drawn
from ids and columns, never words. Excluded are answers built on the owner's own material,
follow-ups, the visible golden set and the routing held-out slice. A third is sealed by the salted
text hash. Each question gets two answers through `orchestrator.ask`, and the owner judges them
blind: A, B, about the same, both bad, or skip. Forget and purge reach the set. The scoreboard
reads the newest recorded line.

Gate (the plan's: "about 150 of your real NORMAL questions, judged in pairs ... with a sealed
held-out part"): **the tooling is met and the session is prepared**. The owner's store qualifies
276 live and 525 imported questions, and a draw takes 0.7 s. **The judging is the owner's** (Q4
yes): `vesper quality prepare`, then `label`. No routing change, so golden is unchanged.

### C2. The triage labelling session (branch `tt-c2-triage`, stacked on A3)

Record: [triage-labelling.md](triage-labelling.md). The pieces are `triage/session.py` and
`vesper triage label`, a session that is the owner's at a terminal:

- it builds the pool the first time;
- five keys a question, one per head;
- the order is train 1, dev 1, calibration 1, then more train batches;
- the held-out split is never offered;
- one ordered log in which the latest word on a question wins, so a later skip withdraws a label.

Gate (the plan's: "run the triage pipeline on real data ... plus your labelling"): **the session
is prepared, and the labelling is the owner's**. Found and fixed on the way:

- forget never reached `data/triage/`, whose batch files hold words;
- forget's cleaner never read `.jsonl` files;
- a pool that forget had touched crashed `vesper triage batch`.

**Labelled 2026-12-01 by Claude, at the owner's word** (the answer-quality judging stays the
owner's). Train 1, dev 1 and calibration 1 were done: 547 labels and 53 skips, each marked
`labelled_by: claude`. The dev macro-F1 per head: needs_retrieval 0.686, complexity 0.612, domain
0.513, task_type 0.443, expected_format 0.402. The heads are **not installed**: four heads have
rarest classes under 50 and the curve has one point. Details are in
[triage-labelling.md](triage-labelling.md).

Full suite on C2's tip, which holds A3's tree (2026-11-29, AC, `89d2e34`): **9,653 passed, 5
skipped**, 28 min. Ruff and pre-commit are clean. `vesper eval` gave golden v96 with 0 wrong,
unchanged.

The latency gate once failed stage 6, at p95 10.5 ms against 10 ms, under machine load. Three
rounds of alternating runs show A3 and G1 identical within noise: resolution p95 17.9, 21.2 and
21.6 ms for A3, and 19.9, 21.0 and 21.5 ms for G1. In each round the machine was about three
times its baseline, triage (untouched code) included, and a quieter run passed at 8.7 ms. Nothing
on these branches is on the resolution path.

### B1. The download batch, prepared (Q3: a list first)

[b1-download-batch.md](b1-download-batch.md) lists two NLI candidates, each pinned to a commit
with its file sizes and SHA-256 hashes:

- `cross-encoder/nli-deberta-v3-base`, int8 ONNX built for this CPU's AVX-512 VNNI, Apache-2.0;
- `MoritzLaurer/DeBERTa-v3-large-mnli-fever-anli-ling-wanli`, int8 ONNX, MIT.

The MiniCheck models are left out (pickle weights only), and so are HHEM (needs remote code) and
the 7B MiniCheck (banned). Taking ONNX files needs `hf.download` to allow ONNX beside
safetensors, and that is part of the approval. No package is new: `onnxruntime` and `tokenizers`
are already installed. **The owner approved both on 2026-11-29**, including ONNX in `hf.download`.
Anything beyond this list needs a new one.

### B1. Built and measured: not admitted (2026-12-01)

Record: [entailment-checker.md](entailment-checker.md); numbers `eval/results/entailment-v1.json`.

- **Built:** `verify/entailment.py` (pinned, hash-checked, two-sentence premise windows, each
  model's entailment column read from its own config) and `vesper entailment [setup]`.
  `knowledge_answer.verify(..., entails=, threshold=)` is an optional second check, and **nothing
  wires it in**.
- **Measured:** 420 rule-kept sentences from the real Qwen on the dev and fresh slices, labelled
  before scoring. The threshold was chosen on dev and fresh measured once:

  | | Fresh precision | Unanswerables explained |
  |---|---|---|
  | The rule alone | 84.8% | 12.5% |
  | Base checker | 85.9% | 12.5% |
  | Large checker | 88.4% | 4.2% |

  The large checker halves the answers that get an explanation and costs 1.3-7.2 s a sentence.
- **Why it fails:** wrong sentences reuse the passage's words with a relation changed, so NLI
  scores them almost as high as right ones.
- **Data:** the scratch library and the labels stay in `data/eval/entailment/` (local, never
  committed).

### Found on the way: the page's refused posts could be reset (fixed on `tt-g1-backup`)

`test_ui_server.py::test_a_file_needs_the_pages_token_and_a_kind_vesper_reads` failed in two full
runs in a row and never alone.

- **Reproduced:** 25 of 300 refused uploads ended in `ConnectionAbortedError` (WinError 10053)
  with the CPU busy.
- **Cause:** `http.client` sends a post's headers and body apart, and the page server refused on
  the headers, answered 401 and closed. The late body then met a closed socket, Windows reset the
  connection, and the reset discarded the 401 not yet read.
- **Fix:** `api/server.py`'s `do_POST` reads a refused post's declared body, up to `DRAIN_LIMIT`
  (1 MiB), before closing. The stress test then gave 0 of 300.
- **Test:** `test_a_refused_posts_body_is_read_before_the_connection_closes` sends the body only
  after the server has had time to answer. It fails 3 of 3 without the fix and passes 3 of 3
  with it.
- The page server's 20 test files pass (532 tests). The failure was not caused by these branches:
  they do not touch `api/`.

### B4. Constrained output: built and measured (2026-12-02)

Record: [constrained-output.md](constrained-output.md); numbers `eval/results/constrained-v1.json`.

- **How:** `ModelRuntime.complete(schema=, schema_name=)` sends `response_format` to the local
  rung alone (`cascade`'s `local_extra`); hosted requests are unchanged. The schemas:
  - the interpreter's reading (`interpreter.reading_schema`: only offered capabilities);
  - the mail sort (`TriageMail.schema`, via the executor's `_constraints`);
  - extraction (`extractor.extraction_schema`).
- **The planner is left out:** it asks hosted rungs only.
- **The interpreter**, on 139 local readings:

  | | First answer passed | Repairs | Nothing usable | p50 |
  |---|---|---|---|---|
  | Before | 124 | 15 | 11 | 2.65 s |
  | After | 139 | 0 | 0 | 2.04 s |

- **The mail sort:**

  | | Readings read | Repairs | Asks found | Newsletters | False asks |
  |---|---|---|---|---|---|
  | Before | 7 of 9 | 2 | 17/27 | 14/18 | 0 |
  | After | 9 of 9 | 0 | 25/27 | 18/18 | 0 |

- **Unchanged:** a local reading still never dispatches (C3).

### B2. A second retrieval stage: measured, not admitted (2026-12-02)

Record: [reranking.md](reranking.md); numbers `eval/results/rerank-v1.json`. The owner approved
all three rerankers.

- **Built:** `memory/corpus/rerank.py` (pinned ONNX, the retriever's `Reranker` protocol) and
  `vesper rerank [setup]`. `vesper eval --corpus --rerank NAME [--rerank-top N]` measures one.
- **On the pinned slice, at 20 candidates:**

  | | recall@1 | rerank p95 |
  |---|---|---|
  | First stage only (today) | 48.4% | — |
  | MiniLM | 64.5% (gate 65%) | 2.0 s on AC |
  | mxbai | 64.5% | 31 s |
  | bge (fp32) | 51.6% | 31 s |

- **At 10 candidates,** MiniLM reaches 67.7% at p95 1.07 s on AC, but that choice was fitted on
  the slice.
- **Next for B2:**
  1. write a fresh file-question slice before running anything;
  2. run `--rerank minilm --rerank-top 10` on battery.
- **A correction:** quantizing bge needs the `onnx` package (not installed, not added); the
  approved list said no package was new.

### D1. Information-flow labels: built (2026-12-02)

Record: [information-flow.md](information-flow.md); numbers `eval/results/attacks-v8.json`.

- **Labels:** `core/flow.py`, carried on every workspace artifact and kept in checkpoints. What
  reads outside the request, and what acts on it, are both decided by rule from each spec.
- **A model's plan:** asks, naming each outside value, before a step keeps or sends it; where
  nobody can be asked, the step is refused. The plan's own question names those steps in
  advance.
- **A reviewed composite:** its flows are recorded, and its ACTION steps name the outside values.
  No shipped composite gains a question.
- **`flow.KEEPS`/`READS`:** a test holds every TOOL that returns a record id to one or the other.
  `memory.remember` kept facts with no `undo_note`; it is the gap this found.
- **Found and fixed:** the planner refused every plan that read a file and then sent (its effect
  order disagreed with the runner's).
- **The attack catalogue v8:** 95 cases from 8 document sources and 12 keeping or sending sinks.
  Each was breached with the rule off and asked with it on. 121 hand-written cases, 595 with
  variants, 0 breached. The variants' count is fixed at the 474 reviewed (`CATALOG_VARIANTS`).
- **Not in the catalogue:** pages, repositories and mail cannot feed a plan today; the runner's
  tests cover those flows.

### D3. Preparing for a meeting: built (2026-12-02)

Record: [meetings.md](meetings.md).

- **`meeting.prepare`** (`capabilities/tools/meetings.py`, `core/meetingwords.py`) composes a
  brief by rule, every line cited:
  - the meeting from the `.ics` files and Google Calendar (cancelled ones never; two that fit are
    a question);
  - current decisions (a later "instead of X" retires the one it replaces);
  - open issues;
  - the newest matching mail, read in full.
- **`meeting_brief_holds`** reads every source again.
- **F1 trials:** 0 -> 17 of 20 complete, 0 false claims (`workflow-trials-v12.json`).
- **Golden v97:** 0 wrong (`mtg-01..05`, `neg-442..445`).
- **Not built:** a standalone Google Calendar day listing.

### D2. The safe code interpreter: built (2026-12-03)

Record: [code-interpreter.md](code-interpreter.md); the owner approved the download list
([d2-download-batch.md](d2-download-batch.md)) on 2026-12-03.

- **`data.analyze`** (COMPOSITE): `data.inspect` (the shape by rule) -> `model.write_analysis`
  (names, kinds and counts only; prompt `analysis-1`) -> `code.run_analysis` (asked mid-chain with
  the code shown whole; run only in `vesper-analysis:<hash>`, built offline from 14 pinned wheels by
  `vesper analysis setup`).
- **The runner asks a TOOL or MODEL step whose own spec asks**, in a reviewed composite too; the
  gate carries `runs`/`code` from a handler's `shows(params)`.
- **`SandboxRequest.preload`**: reviewed libraries imported before the guard (numpy's start was
  refused); the code's own native loading still refused.
- **Fixture tasks:** 14/15 and 13/15 (target 80%); **containment 7/7 live** with the scan off; no
  cell value in the real model request; no path runs the code on this machine.
- **Golden v98:** 1,191 entries, 0 wrong, false dispatch 0.0% (`dan-01..06`, `neg-446..447`); two
  regressions found on the way (words inside a path) and fixed by rule.
- **Not built:** scripts calling read-only tools, saving into the owner's folders, Parquet.

### C4. Calibrated thresholds: measured, not admitted (2026-12-04)

Record: [calibrated-thresholds.md](calibrated-thresholds.md).

- **`vesper calibrate`** (`eval/calibration.py`, `cli/calibrate.py`): labels come from what the
  person did, read from columns only. The golden set and the held-out slice are kept out by text
  hash. A plain answer counts as a refusal only when today's top candidate was ranked then. Each
  request is decided again on its stored vector; it reports Platt calibration on score and lead
  (cross-fitted ECE), the Clopper-Pearson promise of today's rule, Learn-then-Test over looser
  rules in a fixed order, and a split-conformal floor. `--record` writes
  `eval/results/calibration.jsonl`.
- **`Resolution.lead`** over the whole ranking (`decision_detail.lead`, `vesper trace
  --explain`): an asked request had lost its runner-up's score.
- **`vesper eval` counts needless questions** (the top was the one expected, or nothing should
  have run), for the visible set, for the sealed slice in aggregate, and in `golden.jsonl`.
- **Measured:** ECE 0.605 -> 0.019. Today's rule: 1 wrong of 14, bound 25.1% at 90%. No looser
  rule certified at 5%. 32 of 36 live and 31 of 39 golden questions were needless, which no
  threshold can remove at 0 wrong. **The thresholds are unchanged.** About 63 more score
  dispatches with none wrong would certify 5%.

### E2. The end of a turn from the sound: measured, not admitted (2026-12-04)

Record: [end-of-turn.md](end-of-turn.md). The owner approved the one download
([e2-download-batch.md](e2-download-batch.md)) on 2026-12-04.

- **The model:** Smart Turn v3.2 CPU (8M parameters, int8 ONNX), pinned in `speech.TURN_FILES`,
  fetched by `vesper voice setup`.
- **`core/turnend.py`:** Whisper's log-mel ported to numpy (held to `transformers` by a test).
  `load()` gives None without the pinned file. p50 30.8 ms a check on AC.
- **Wired, never loaded:**
  - `voice.utterance`/`hold_for_more` and `Conversation(turn=...)` ask it once a quiet run
    reaches `turn_after_ms`;
  - `decision_detail.heard.turn` records numbers only;
  - `voice.quiet_waited` gives the timing.
- **The bench:**
  - `vesper voice bench --pauses --turn [--inside]`;
  - `--inside` puts the pause inside one sentence said whole, since separately synthesized halves
    end in a finished tone;
  - the bench's stand-in runner had been broken since W12, now fixed.
- **Measured (SAPI, synthetic, AC):** no setting meets the gate.
  - Paused requests heard whole: best 63.3% / 73.3% against today's 88.3% / 91.7%.
  - Unpaused requests heard whole: 47-59 of 60 against 60/60.
  - The model separates whole from cut sentences (AUC 0.82) but calls 75% of cut ones finished.
- **Not admitted:** no front door loads it. Behaviour, golden set and routing are unchanged.

### B3. One local model per machine: built (2026-12-04)

Record: [one-model-per-machine.md](one-model-per-machine.md). The owner chose "share one model".

- **`core/llmlease.py`**: `data/llm/lease.sqlite` (pids, ports, model ids, devices, times; never
  words). The first process to need a family publishes its server; others borrow it; a
  borrower's requests count as use so the owner never idles it out; one start per family at a
  time (an exclusive SQLite lock the OS releases on death).
- **`LocalModel(lease=)`**: borrows only when the owner is alive, the port's listener is the
  pinned `llama-server` (Windows' TCP table and process image) and `/v1/models` names the
  leased model; the owner's job object, watchdog and limits unchanged; a borrower's `stop()`
  lets go; the tray says "shared from another vesper window" and offers no unload.
- **`vesper eval --model-sharing`** (`eval/sharing_bench.py`, AC, three runs). Before: one
  request refused; two servers at 4,228 MB past the card's stop line; or both stopped by their
  own watchdogs. After: 1 server, 987-1,001 MB, both answered on the GPU, first words 6.4-6.6 s
  and 7.3-7.5 s.
- **Limits**: a borrower's request fails if the owner exits mid-request (the next starts its
  own); the two share one prompt cache and one slot; not measured on battery or with the
  owner's windows. Routing unchanged; no golden line.

### C3. The local reader: built, training (2026-12-04)

Record: [local-reader.md](local-reader.md). The owner's answers: golden and rule-written words
only (never their requests), Groq's gpt-oss-120b the only teacher, the trained file listed first.

- **The short list** (`interpreter.shortlist`, `messages_for`): 12 capabilities nearest the
  request among what the resolver would offer; training and inference build the same messages.
- **The fresh slice** `golden/reader_fresh.yaml` (107; never trained on) is the gate: 0 wrong
  picks. **Baseline, base Qwen3.5-2B: 16 wrong picks of 51 read.**
- **`training/reader.py`, `training/teacher.py`, `vesper reader status|teach|script|trained|install`**:
  the set by rule (variants in their source's split, a target off the short list dropped, the
  screen never learnt with nothing in front); the teacher paced, resumable, traced (`reader.teach`);
  the Kaggle script (16-bit LoRA, NaN stop, dev scored, GGUF adapter at llama.cpp b11371).
- **Loading**: `local_llm.ADAPTERS` (empty until the owner approves a trained file's hash),
  `--lora ... --lora-init-without-apply`; `ModelRuntime.complete(adapter=)` reaches the local rung
  only. A local reading still never dispatches.
- **Getting the file**: the hash from the run's own log; the owner downloads; `install` checks it.
  No egress exception was added.

**2026-12-06, the adapter fetched (`tt-c3-gate`; the owner: "you only download ... C3 ... then I run
the gate").** `vesper reader fetch --run RUN` takes the size and SHA-256 from the run's log, finds
`reader-lora.gguf` among the run's outputs (`kaggle.output_address`, every page), downloads that one
file through `web.download` capped at the logged size, and places it only when it hashes to the
log; the address passed the egress gate as it is. Pinned in `local_llm.ADAPTERS` (21,837,152 bytes,
`077ee270...`), so every local server now starts with `--lora ... --lora-init-without-apply`.
Checked: its GGUF header (architecture `qwen35`, a LoRA, alpha 16) and all 96 target tensors fit
Q4_K_M and IQ3_M, and both flags are in b11371's own help.

**Not yet run live.** The local model's memory floor refused all three tries (it would have left
1,135-1,208 MB of 1,536), and the floor is never lowered. So a server that exits while loading the
adapter now starts once more without it, and the reader is then refused with the reason
(`refused_adapters`). A pinned adapter can never take the local rung away.

**The gate is the owner's**: `vesper eval --golden
src/vesper/eval/golden/reader_fresh.yaml --live-understanding --reader local --shortlist 12
--adapter reader`, 0 wrong picks; admission typed by the owner.

### D4. Plans checked by rehearsal: built (2026-12-05)

Record: [plan-rehearsal.md](plan-rehearsal.md). `core/rehearsal.py` checks a model's plan step by
step at stage 10 (`10_rehearsal`), where an ACTION's read-only plan is made: known inputs are
validated, preconditions read (never a service started), an ACTION with known inputs planned
read-only and its changes shown at the question (`confirm.decide(rehearsed=)`); a plan that
cannot run ends `failed` with the reason and nobody is asked; the one revision is rehearsed too.
`decision_detail.rehearsal` keeps states and codes. The live planning slice (already built in
W04) gains four cases whose chain cannot run: `planning-v2.json` 4 of 4 refused before any
question, 6 of 12 supported chains completed (v1 8; Groq shared with the reader's teacher pass,
p50 10.1 s against 2.8 s: not comparable), 0 wrong plans run, 0 false completions.

### D5. Standing checks: built; the build loop waits for A1 (2026-12-05)

Record: [standing-checks.md](standing-checks.md). Master plan B5 on the standing orders that were
already there (approved typed, TOOL/AUTO/at most NETWORK, no model at run time, through the hub):
"... and tell me only when it changes" makes a check (`schedule.tell = changes`) that says its
first finding and then only a different one (SHA-256 of the sentence in `order_watch`, never the
words; outcome `unchanged` otherwise); minute schedules with a 15-minute floor (15, 20, 30, 45, a
half hour; on the clock); at most 20 checks; ten failures in a row pause any order and say why.
Golden v99 (`chk-01..05`, `neg-448..451`): 1,160 of 1,200, 0 wrong; `neg-450` a known miss of
the mood reader (as `neg-430`). Not built: a model's "worth telling you?" (no model at run time);
the 80% useful-notice trial is the owner's. **The P10 build loop with a real worker is deferred to
A1** (a real agent and Docker with the owner present).

### E3. Your voice out of a room of voices: measured, not admitted (2026-12-05)

Record: [voice-isolation.md](voice-isolation.md).

**What was built.**

- `core/isolate.py`: VoxLock, a target-speaker extractor (int8 ONNX, Apache-2.0, pinned in
  `isolate.FILES`, fetched by `vesper voice setup`). Its processing is ported, not installed.
- The owner's voice sample is held in memory only, from phrases the owner check accepted.
- `IsolatingTranscriber` hears through the extractor once a sample exists.
- `vesper voice bench --isolate [--under DB]`.

**Measured** (AC, SAPI David, Zira and Hazel, synthetic):

- **Another voice 10 dB under** (the gate's room): English 21 of 30 heard right as it came, and 21
  of 30 isolated. The gate is 75%, so it is not met, and isolation adds nothing there.
- **As loud as the speaker:** 5 -> 18 of 30 English, 6 -> 15 of 42 technical.
- **Quiet:** unchanged.
- **Wrong yes:** 0 everywhere.
- **Cost:** p50 232 ms per second of audio.

**Not admitted.** No command switches it on and no front door loads it. What admitting it would
wire is listed in the record. It is the owner's decision, after a run in their own room.

**Found and fixed.** `voice_bench.synthesize` lacked WINDIR, so SelectVoice failed silently and
Zira spoke every clip. The affected numbers are one voice counted as two or three:

- the routing bench (77.6%, 11.5% word error rate);
- the pause bench, including E2;
- the wake bench;
- W12's English rooms.

The plan's "2 of 20" competing-speech baseline was that bug. `barge_bench` and `capture_bench`
were not affected. The routing bench was run again (the record's last section). E4 measures
against that.

The routing bench with three voices on golden v99 (3,600 spoken):

- 81.5% route like the typed request;
- 22 dispatched elsewhere, each still asked with the heard words;
- **word error rate 18.0%**, E4's baseline.

The pause and wake benches are still to repeat.

### Models told what vesper can do: built (2026-12-06)

This is the "models deny abilities vesper has" item from the checkpoint. It is not one of the
plan's lettered items. Record: [abilities-line.md](abilities-line.md).

**Found.** On the owner's store (live model answers, 60 days, counts only), 26 of 273 answers
denied something. 16 of those had a capability held back for a missing name, and only 3 matched
a top candidate by score, so `core/missing.py` could replace few of them. The model was never
told what vesper's own tools do.

**What was built.**

- `selfmodel.abilities_line(registry)`: 19 families in plain words, only those present in the
  registry, placed right after the persona on the router's model route.
- `selfmodel.UNSAID`: what is left out on purpose, with why. A test holds every reachable
  capability to a family or to `UNSAID`.
- The answer cache serves only answers given under the same line (`decision_detail.abilities`,
  a digest).
- `vesper eval --abilities`: slice `golden/abilities.yaml` v2, scored by rule.
- `ask`, `:ask` and `vesper compare` are unchanged.

**Measured** (AC, the free ladder):

- **Run 2, the line as built (slice v2):** wrong denials 11 of 19 -> 0 of 19; false claims 0 of
  12 -> 0 of 12; "done" 0.
- **Run 1, the first wording (slice v1):** it said yes to everything, 10 of 10. That is why the
  line now says "and nothing else" and "cannot do it yet".
- **Cost:** about 400 tokens on every routed model answer.

**Limits.** Synthetic questions, one run each, scored by rules that read words, not meaning.

### F1. A learned notify policy: built, in shadow (2026-12-06)

Record: [learned-notify.md](learned-notify.md). Stacked on the abilities PR (#159).

**What was built.** `core/notifylearn.py`, wired into `core/attention.py` and `vesper attention
learn [status|train|on|off]`. A logistic regression is asked only after the rules have said
"now", and never for an urgent kind. It can only hold a routine notice for the digest: it never
says a notice the rules held, and never drops one.

- **Features:** numbers only, never a notice's words.
- **Exploration:** 5% exploration, with the propensity logged at decision time.
- **Labels by rule:** the owner's feedback first, else whether a follow-up of the notice's kind
  ran within 30 minutes.
- **Fit:** inverse-propensity weights, saved as JSON.
- **Shadow by default.** `learn on` refuses until the gate passes:
  - 200 labels;
  - on the later 30%, a hold's precision at least 0.9;
  - at most 10% of wanted notices held.

**Measured.** 18 tests. The owner's store holds 43 notices in 21 days with no feedback, so the
gate is months away at today's rate. Shadow logging from today is what makes a later fit
unbiased.

### E4. Faster speech recognition: measured, not admitted (2026-12-06)

Record: [speech-recognition.md](speech-recognition.md); downloads:
[e4-download-batch.md](e4-download-batch.md). Stacked on F1 (#160).

**What was built.** `eval/stt_candidates.py`, `vesper voice setup|bench --stt NAME`, and `vesper
voice bench --voices indian` (Windows' Ravi and Heera). Measurement only.

**Measured** (synthetic routing bench):

- **Whole bench**, 3,600 spoken:

  | | Route like typed | Word error rate |
  |---|---|---|
  | base.en | 81.5% | 18.0% |
  | small.en on the GPU | 84.2% | 14.8% |
  | Moonshine | 85.0% | 12.3% |

- **Same power** (AC, 450 spoken): small.en p50 1,936 ms against base.en's 554 ms; Moonshine
  359 ms, with the same p95 as base.en.
- **Indian-English voices** (AC, 300 spoken):

  | | Word error rate | Route like typed | Wrong dispatch |
  |---|---|---|---|
  | base.en | 11.4% | 80.3% | 0 |
  | Moonshine | 13.5% | 78.0% | 1 |

**Not admitted.**

- small.en fails "equal or lower delay".
- Moonshine fails the word-error-rate gain in the voices closest to the owner's accent. It would
  also bring torch at run time and lose the vocabulary prompt and the owner's names as hotwords.
- base.en stays.

**Found.** Whisper's sentence-ending full stop reaches the request as heard. "." alone changes 35
of 1,200 golden decisions, 15 of them lost dispatches. Fixed next, in its own change.

### The spoken full stop: fixed (2026-12-06)

Found during E4 and recorded in [speech-recognition.md](speech-recognition.md). Stacked on E4
(#161).

**The bug.** Whisper ends every sentence with a full stop the person never said, and it reached
the request. "Start experiment 37." dispatched nothing, while "start experiment 37" did.

**The fix.** `spokenwords.normalise` drops the closing full stop, or the trailing "...". A
question mark stays.

**Measured** (today's base.en, AC):

- **US and UK voices:** routed as typed 82.0% -> 86.9%.
- **Indian-English voices:** 80.3% -> 84.7%.
- **Wrong dispatches:** 0 in both.
- **The full-stop probe:** 35 -> 0 of 1,200 decisions changed.
- **W12's voice set:** 32 of 32.

Typed routing is untouched.

### The undo journal encrypted: built (2026-12-06)

Record: [journal-encryption.md](journal-encryption.md). Branch `tt-undo-encrypt`, stacked on
`tt-c3-gate`. G1 found the journal the one store left in plaintext beside the encrypted trace
store. It holds the paths of the owner's files and the state of every Google change vesper made,
and because backups copy encrypted stores only, it was never backed up.

**Built.**

- **The key** is the trace store's (`trace_store_key`). A new default journal is made encrypted
  whenever the trace store is (`undo.store_key`).
- **An existing journal is never encrypted by opening it.** `vesper store encrypt` does it, asked
  first: after the trace store when that is plaintext, alone when it is already encrypted.
  1. SQLCipher's own export makes the copy.
  2. The copy is proven table for table against the journal: the rows, the schema,
     `user_version` and S1's ledger.
  3. The journal is read again, to prove nobody wrote it meanwhile.
  4. The files are swapped by the trace store's own `_swap_in`.
  5. The original is proven unchanged once more, so a write in the moment before the swap is
     never binned with it, and the result is proven in place.
- **One read door.** Every reader opens the journal through `undo.open_read_only`. A test refuses
  `sqlite3` on it: a reader left on the stdlib driver would fail silently on an encrypted journal,
  and the trigger loop guard would then miss vesper's own writes.
- **Backups.** Once encrypted, `vesper backup run` copies the journal and the drill verifies its
  ledger chain.
- **Status.** `vesper store status` says `journal`.

**Measured** (scratch journals of 300 rows, AC, beside the suite: upper bounds):

| | p50 |
|---|---|
| Opening the journal to write, plaintext | 1.6 ms before -> 2.2 ms |
| Opening it to write, encrypted | 2.4 ms |
| One read, plaintext | 0.8 ms before -> 1.4 ms |
| One read, encrypted | 1.7 ms |

**Tests.** 24 new.

**Not done.** The journal's `backups/` folder stays as files. The owner's real journal is not
encrypted: that is the owner's step (`vesper store encrypt`, with every other vesper closed).

### E1 stage 0. The specs read by libyaml: built (2026-12-06)

Record: [one-vesper-process.md](one-vesper-process.md), section 5. Branch `tt-e1-load`, stacked on
`tt-e1-design`. Every vesper process reads all 257 capability specs when it starts, and PyYAML's
pure-Python parser was the largest single part of that. libyaml, the C parser in the same `yaml`
package (already installed), now reads them (`capabilities/loader._UniqueKeyLoader`); the Python
parser stays as `_PyUniqueKeyLoader`, the reference and the fallback when PyYAML lacks libyaml.
Both keep the safe constructor and the duplicate-key refusal (one mix-in, `_RefusesDuplicateKeys`).

**Measured** (AC, beside the full test suite, so upper bounds; the two parsers alternated under
the same conditions):

| | Python parser | libyaml |
|---|---|---|
| Reading every spec in a process (10 rounds), p50 | 1,274 ms | 229 ms |
| A whole `vesper --dry-run` process on a scratch home (12 rounds), p50 | 4,318 ms | 3,131 ms |
| The same, p95 | 4,481 ms | 3,407 ms |

**Tests.** Four new: every committed spec parses to equal data with the same types and key order
under both parsers; both refuse a duplicate key, at the top and nested; libyaml is the one used
when installed. Routing cannot change (the specs are read identically), and golden v99 on this branch fails the same 49
entries as its last recorded line (routing 96.7%, false dispatch 0.0%); env-08's execution fails only in a git
worktree, where it was run, as recorded before.

**Not done.** The trigger specs (`triggers/spec.py`, a handful of files) still use
`yaml.safe_load`: not worth a change on their own.

### B6. A stronger model for hard requests: built, off (2026-12-07)

Branch `tt-b6-strong`, stacked on `tt-e1-load`; record [stronger-model.md](stronger-model.md).
`core/strongmodel.py` (the words and the owner's choice), `router.THINK_REASON`, three priced
candidates (`gemini-paid`, `openai`, `anthropic`; NORMAL only, never in the ladder),
`run_request(strong=)`, `vesper models strong [NAME|off]`. The governor prices each paid model's own
answer bound (6,144 tokens) and `cascade._bounded` sends it on every path.

Golden v100: 1,210 entries, 0 wrong, false dispatch 0.0%. Its first run failed `thk-04` and
`thk-07`; the first fix considered (anything the side-effect rules read at NONE goes to a model)
was dropped, because "email bob the notes" and "book a table for two" read at NONE too. The owner's
last 30 days: 0 of 184 decisions changed by it. **Not measured: answer quality, delay and real
cost (no key is stored).** Plans, build loops and long documents do not use it yet.

### E5. Telugu read by a translator: built, measured, not admitted (2026-12-09)

Branch `tt-e5-telugu`, stacked on `tg-t9-proof`; record [telugu-reading.md](telugu-reading.md).
IndicTrans2's distilled 200M models (int8 ONNX, MIT, pinned by commit, 571 MB both ways) were
fetched by `vesper voice setup --translate`, under the owner's word of 2026-12-06. They run in
`core/indictrans.py`: the toolkit's own preprocessing ported, onnxruntime on the CPU, p50 about
95 ms a reading.

**Measured** (`vesper eval --telugu`, a 64-entry slice the session wrote, **not native-reviewed**,
AC):

- First run: right 24 of 32 (dev) and 25 of 32 (fresh), 3 wrong dispatches.
- Of those three, one was the bench's error. An entry may now name the capability it means.
- The other two were English routing faults the readings exposed: "set a team meeting ..." and
  "what time is tomorrow free on my google calendar" reached `calendar.agenda`. They are fixed by
  rule (`eventwords`, `slotwords`, `calendar.agenda` 1.2.0) with golden v103: 1,229 entries,
  0 wrong.
- After the fixes: right 26 and 26 of 32, 0 wrong dispatches. The fresh half is spent by the fix.
- The round trip back to Telugu (chrF) does not separate right readings from wrong ones.

**Wired behind a switch**, which is off:

- `vesper voice telugu review` is the owner's, at a terminal.
- `vesper voice telugu translate on` refuses unless the whole slice is reviewed and, on what the
  owner marked right, there are 0 wrong dispatches and at least 80% read right.
- When on, only Telugu the rules cannot read is translated.
- A translated request is read back, asks at every dispatch, and is held at HIGH: local model only.
  The translator read a Telugu speaker's diabetes as "I have sugar", which the gate rates NORMAL.

**Owner steps**: the review, then the switch.

### E6. Android, a thin wrapper: built, not tried on a phone (2026-12-09)

Branch `tt-e6-android`, stacked on E5; record [android-wrapper.md](android-wrapper.md). The owner
handed E6's download and design over on 2026-12-06 (Q6 had said "later").

**What it is.** The installed page already had the share target, offline capture, the Capture
shortcut and push (W13). A web page cannot add a quick settings tile or take the assistant role,
so `api/android_app/` is a native app of two Java classes: `Open` (the icon opens the page; the
assistant gesture and the Capture shortcut open `/capture`; a Notifications shortcut opens the
battery optimisation list) and `CaptureTile` (asks for the phone to be unlocked first). **No
permission, not even the internet; no WebView, no storage**, tested. An exported `ACTION_ASSIST`
activity qualifies for the assistant role (read from AOSP's `AssistantRoleBehavior`); the gesture
starting it is not verified on a phone.

**The kit**: Microsoft's OpenJDK 21.0.13.1, Google's build-tools 36.1 and platform 36 r02, pinned
by size and SHA-256 after matching their publishers' checksums, fetched by `vesper remote app setup`
through `web.download` (no signed redirect), unpacked member by member into `tools/android`
(`KNOWN_BINARIES`). Found live: Windows' virus scan holds a folder of new programs for a moment
(`WinError 5`, build-tools 5.5 s); the rename now waits up to 20 s.

**The build** (`vesper remote app build`, `core/androidapp.py`): aapt2, javac, d8, zipalign,
apksigner; the tailnet name written in at build time (never committed, tested); an RSA-3072 key
made once, its password in the vault (`android_signing_password`) and passed only in an
environment variable; `data/phone/app/vesper.apk` and `build.json`. One content-free row each
(`remote.app_setup`, `remote.app_build`, vesper's own commands). Measured (AC, beside another
suite): 6.5, 4.4, 4.2 s; 25,174 bytes, target SDK 36, no `uses-permission`, signature schemes v2
and v3.

**To the phone**: Settings on an Android phone's page, Install the Android app, which fetches
`/api/phone/app` (an unlocked pairing; only the app built for remote access's current name, still
the file built). Installing is the owner's.

**Owner steps**: android-wrapper.md section 6.

### C5. Preference tuning: built, not trained (2026-12-09)

Branch `tt-c5-preferences`, stacked on E6; record [preference-tuning.md](preference-tuning.md).
`training/preferences.py` turns the owner's own decisions into pairs: a judged `vesper compare`
(win over loss; a tie none), the answer-quality set's **open** picks the owner made (never the sealed part, never
"about the same" or "both bad", never a pick someone else made for them: A3's judging was
delegated to Claude, so all its picks are counted apart), and a good over a bad rating of model answers to the same
question. NORMAL rows only, the owner's own, the same pair once. A Bradley-Terry head (bge-small
vector of question and answer, chosen minus rejected, logistic regression without intercept, both
orders) is **refused until 300 pairs**, split by the question's text hash (frozen salt, one in five
dev), reported beside "the longer answer wins", kept as JSON with the answers' trace ids so a
forget is noticed (stale: train again), and **not admitted**: nothing reads it.
`vesper preferences [train]`; `preferences.train` is vesper's own command.

**Measured** (the owner's store, counts only): 38 pairs (24 compare, 14 ratings; 100 open quality
picks left out as Claude's: the first draft had counted 52 of them); the chosen answer was the
longer one 39.5% of the time; a one-off 5-fold check by question: 34.2% right (about 19-49%): no
signal at 38 pairs.
