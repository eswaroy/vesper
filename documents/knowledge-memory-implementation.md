# Knowledge, memory, loops, humanizer: running handover

Plan: [knowledge-memory-loops-humanizer-plan.md](knowledge-memory-loops-humanizer-plan.md) (P0-P12).
Started 2026-11-08 from `origin/main` at `2c46cd5` (W16 merged, PR #87).

Treat every claim here as a lead: check it against git, the code and a fresh test run.

## Where things stand

- **Checkpoint 2026-11-09 (later):** `main` (`d69a894`) has P0-P9 and the README (#92-#101). P10 is
  open as #102 (`kmlh-p10-build`), P11 as #103 (`kmlh-p11-documents`, on P10), P12 is
  `kmlh-p12-integration` (on P11), all in `../vesper-kmlh5` (junctions to `tools/`, `models/`,
  `.venv/`). **The code of every phase of the plan is built.** What remains is the owner's: section
  "What the program still needs from the owner", under P12 evidence.
- **D7 and D9 (decided 2026-11-09, delegated by the owner):** D7: each build has hard caps of 20
  agent runs, 2 hours and about $10 estimated, shown at the gate; nothing starts without the owner's
  typed yes, a yes is never remembered, and the caps may be set lower or higher for that build. D9:
  one network-on step, off by default and allowed per build, only from a lockfile the owner approves
  with hashes pinned, in a separate install stage limited to the package registries; network goes
  off again before any agent or test runs.
- **The owner's answers (2026-11-09):** D5 yes (the local model may read the imported history to
  propose profile lines, local only, after a preview); D6 yes (inferred lines always reviewed before
  use). P7 can start after P9. The repository stays "all rights reserved".
- **P0** (branch `kmlh-p0-instruments`): the plan's pause is recorded; three of the five slices are
  committed (`self_knowledge`, `personal_memory`, `loop_bench`) with baselines where they exist;
  S7 and S10 are done. **Shortfall, plainly:** the `knowledge` slice and the `humanize` slice need
  source downloads the owner has not yet approved, and S2, S3, S4, S5, S8, S9 need those downloads
  or that slice. S6 is runnable and not yet run.
- **P1** (branch `kmlh-p1-self-knowledge`, stacked on P0): vesper answers questions about itself
  from this machine's state by rule, no model (`core/selfmodel.py`, `core/selfwords.py`).

- **P2** (branch `kmlh-p2-knowledge`, in the sibling worktree `../vesper-kmlh`, stacked on P1): the
  library store and "include it" (`memory/knowledge/`, `knowledge.*`), see P2 evidence.
- **Worktree note:** `../vesper-kmlh` holds junctions to the main folder's `tools/`, `models/` and
  `.venv/`; run python there with `PYTHONPATH=<worktree>/src` (and `VESPER_HOME` at the main folder
  for a replay, so it reads the owner's store read-only). Never run two pytests at once.

- **P6, in part** (branch `kmlh-p6-conversations`, stacked on P2): dates in recall and the newest
  value first (`memory/recall.py`), through `core/past.recall`. See P6 evidence.

- **The W roadmap is paused** (the owner, 2026-11-08): W14, W15, W17-W21. W00 and W02 field gates
  stay open and remain the owner's. B0-B9 of the master plan come after P12 (the owner's decision);
  only its section 12, the intake protocol, applies now.
- **D1 is answered: this plan first.** D2-D11 stand at the plan's defaults until the owner says
  otherwise. D5, D6 and D9 are the owner's and are not assumed.

## P0 evidence

| Slice | State | Number |
|---|---|---|
| `golden/self_knowledge.yaml` | committed, 200 cases, four stated machines | baseline before P1: of 200, the resolver dispatched 41, asked 20, routed to a model 60, to the wish list 79; nothing read the machine |
| `golden/personal_memory.yaml` | committed, 1 synthetic owner, 104 sessions, 358 turns, 250 questions | below |
| `golden/loop_bench/` | committed, 12 tasks with visible and hidden tests, 6 scripted makers | all 12 references pass their own tests (run in `pytest`, this machine); the kernel is P9's |
| `golden/knowledge.yaml`, dev and fresh | **blocked** on the mini-library's download | |
| `golden/humanize/` | **blocked**: needs real human passages (see the batch below) | |

**Personal-memory baseline** (`vesper eval --personal-memory`, measured 2026-11-08, synthetic, the
retriever only, no model, bge-small, battery; 8.7 s): extraction recall@5 60/60, multi-session
every turn 39/40 (one or more 40/40), temporal 32/50, update 20/40 (the newest statement not ranked
first), abstention and intrusion 0/30 wrongly found. **Read this as an upper bound and a hard
ceiling on what looks easy**: the slice's questions share words with the turns they refer to; the
gaps it shows are dates and "the newest value", which is what P6 targets.

## P1 evidence

`vesper eval --self-knowledge`, synthetic machines, bge-small, battery. **Measure: fresh v3**, written
before its first run: of 26 stated questions **0 false "I can" and 0 false "I can't"**, 31 of 37
cases right; 4 got no answer (said as not knowing, never a claim); 2 words not about vesper were
answered ("can you use my phone number", "can you set a timer or reminders"). Latency with the
machine given: p50 0.22 ms, p95 18.3 ms; `read_machine` p50 60.8 ms, slowest 71.3 ms, first call
1.9 s (imports), battery. Together about 80 ms p95 after the first call, inside the 150 ms target.
v1 (187/200) set the floors and aliases and is spent; v2 (70/76, 1 false "I can": a phone call read
as the phone feature) found that bug, was fixed, and is spent. A request the resolver dispatches
never reaches this rule, so golden v74 is unchanged at 872/911, 0 wrong, 0.0% false dispatch, and
`vesper replay --last 30d` is byte-identical on `main` and on this branch.

**Plan items deliberately left:** item 7 (models given only names and states) stays as
`selfmodel.compact`, unwired until P7's broker; item 8 (vesper's own documents as a library source)
waits for P2. `--check` (asking a service now) is not built: abilities that depend on the world
are as last read, and `vesper google status --check` already asks.

## P2 evidence

`vesper eval --knowledge-ingest` (fixtures in a scratch library, no model, read back with
`sqlite3`, measured 2026-11-08, battery): 8 of 8 as stated: TeX, Markdown, a born-digital PDF, a
hidden-instructions note (kept as data), ready; a scanned and a password-protected PDF quarantined
with the reason; a duplicate stopped; a credential-named file refused. A 300-page synthetic PDF was
searchable by words in 1,239 ms (300 short pages: a real book is denser, so this is not the 2-minute
target's number; P3 measures it on real pages). Golden v75: 884/924, 0 wrong, false dispatch 0.0%
(`kbg-01..07`, `neg-373..378`); `neg-373` "add this to my project" asks instead of deciding, as
designed. Replay of the owner's 30 days: 0 of 88 changed decisions against `main` (the only changed
lines name the new capabilities among those held back).

**Not yet done in P2:** the inbox folder and W13 phone-share routes (item 8), and P1 item 8
(vesper's own documents as a source) wait for the rest of the store's use in P3-P5.
`tests/test_knowledge_ingest.py` is written and **not yet run by pytest** (see below).

## P6 evidence, and what of P6 is not built

`vesper eval --personal-memory`, synthetic, retrieval only, bge-small, battery. On the slice v2
(`golden/personal_memory_v2.yaml`, 270 questions), against the retriever alone: temporal 32/50 to
**42/50 (84%; the target 85% is missed by a point)**, update 25/60 to **59/60**, extraction 60/60
and multi-session 40/40 unchanged, nothing surfaced wrongly (0/30 abstention, 0/30 intrusion).

**Read these two caveats:** v2 is not a clean measure. Its first run found a bug in the slice
itself ("last wednesday" asked 8-12 days later is the wrong week, corrected, the slice
regenerated) and a bug in the code (the newest-first reorder pushed thread turns out of the top 5,
fixed), so v2 is now spent as development data, and a fresh v3 is the proper measure. The question
wording overlaps the turns' wording, so this is an upper bound (P0's caveat).

Built: `memory/recall.py` (a date window read by rule; newest first among near ties for a
present-tense question), wired into `core/past.recall` with `ts_of` from the trace store.

**The rest of P6 (branch `kmlh-p6-recall`).** Built: `memory/digests.py` (no store of its own, so
forget and purge need nothing), "where were we?" by rule, an open-loop count in the briefing, past
recall showing the real messages first with a digest line and then the local model's note.

Measured once on slices written before the code, AC, synthetic, retrieval only:

| `personal_memory_v3` (a new invented owner and facts; v2 reused v1's) | Retriever alone | With recall | Target |
|---|---|---|---|
| Multi-session, every turn in the top 5 | 24/24 | 24/24 | 85% |
| Temporal | 29/40 | **34/40 (85.0%)** | 85% |
| Update, newest statement first | 13/18 | 18/18 | |
| Extraction | 40/40 | 40/40 | |
| Abstention wrongly found | 0/20 | 0/20 | 90% or better correct |
| Intrusion wrongly found | 0/20 | 0/20 | |

`digests_fresh` (20 cases): decisions 4/4, open loops 7/7, files 1/1, 0 false, private words never
quoted 1/1. The session wrote both the rules and this small slice, so it is an upper bound.
Automatic recall on the new `memory_v2`, unchanged code: 19 of 20 related, 1 of 20 misleading.

LongMemEval cleaned, retrieval only, a seeded sample of non-abstention questions: 29 answered
before the 30-minute cap, a gold session in the top 5 for 28 of 29, every gold session for 17 of 29.
The date reader changed neither count on this sample (28 with and without). The published scores
are of answers and are not comparable. **n is small.**

**Measured and not shipped:** word search in the automatic recall (item 2). On dev, at every setting
down to one shared rare word, related pairs stayed 16 of 20 and some settings added a misleading
one: the four misses share no rare word with their earlier question.
**Not built:** fact-augmented keys (3: idle local-model work, kept only for a 3-point gain, so it
waits for a measurement slot), digests-first related search (6: only five conversations are
searched, so there is nothing yet for it to save), and a local-model digest (only if it shows a gain).

## Decisions made under the owner's delegation

(Each with its reason. None of these is the owner's answer to a D-number.)

- `golden/personal_memory.yaml` was generated by a throwaway seeded script (kept out of the
  repository, its long lines would need a lint exception); the file is the slice.
- `off` in slice YAML must be quoted, or YAML reads it as the boolean false (found when the first
  counts came out wrong).

## Differences between the plan and the code

(Where the code disagreed, the code wins and the plan was corrected.)

- Recall's date reader is new (`memory/recall.py`): the reminders' readers only look forward.
- The humanizer uses the standard library (`ast`, `tokenize`, regular expressions), not `pylatexenc`
  and `libcst`: 18 of 18 fixture spans held, so no new dependency earned its place.
- `humanize.apply` rewrites inside its read-only plan, so the gate shows the exact edit. Handlers
  opt in with `plans_with_models`; `Executor.plan_action` takes the runtime only for those.
- Papers enter through their own capability, `knowledge.add_paper`, not `knowledge.add`.
- The mini-library is 4 books and 51 papers (the plan guessed about 10 and 100) and the knowledge
  slices 120 + 120 (the plan guessed about 300): what open licences and the session's own checks
  allowed. OpenStax University Physics' bundle is CC BY-NC-SA, so it stays out.
- P4's answerability gate is a rule at cosine 0.74, the plan's stated fallback: 24 negatives cannot
  calibrate a trained head.
- Type boost, term hits, maths tokens and both rerankers are off (dev ablation, the spikes record).
- The GPU lease is not built: nothing runs in batch on the card yet (bge-small is CPU ONNX). It
  belongs with the first GPU batch job (S3's parser or S6's embedder).

## P3 evidence (open)

Built: the parsing ladder for TeX, Markdown and notebooks, CNXML (`memory/knowledge/parsers.py`),
typed passages with proof and solution links, self-describing headers, `kb_terms`, maths tokens,
`vesper knowledge build` (plugged in only, stops and resumes). 45+ tests. Mini-library, measured:
393 sources, 11,084 passages, 0 quarantined, words 13 s, bge-small 1,754 s.
**Not done:** 100 hand-labelled pages (no labelled set exists), S3 and the PDF route (MinerU and
Docling not installed), S6, S8, S9 (overnight CPU rebuilds, the owner's to start), the GPU lease,
`seed plan|fetch|build` and the choice of papers by citations.

## P4 evidence

On the fresh slice, once: recall@1 92.7%, recall@5 96.9%, p95 40 ms, AC; unanswerable let through 3
of 24 (12.5%, **target 10% missed**, not tuned); gate ECE not applicable. Numbers are an upper bound:
the slice was written by the session from the same books. `knowledge.search` shows passages word
for word with no model; `context.compress` kept the answer phrase in 92 of 93 at a 900-token budget
on dev. Spikes S2, S4, S5 are in `knowledge-spikes.md`.

## Verification so far

**Full suite on the landing branch `kmlh-p2-knowledge` (P1, P2, part of P6):** 7,670 passed, 5 opt-in
skips, 13 m 39 s, on AC, the source and test hash the same before and after (`dd09669b0468789e`). An
earlier run of the same branch found 4 real regressions (the dated recall failed with the test's
fake searcher, which is not how the real `Conversations` is shaped, so it did **not** fail every
past question as the commit message claimed; the golden set's list and the "what can you do"
categories did not name `knowledge.*`; four golden entries copied a spec's words), all fixed. A test
that depended on the machine's free
memory hid an empty-library crash, also fixed.

**Full suite on the P5 tip `7ba1927` (P3, P4, P5 together):** 7,753 passed, 5 opt-in skips,
15 m 22 s, AC, one pytest alive, the commit and an empty status the same before and after. An
earlier run of the P4 tip (7,715 passed) overlapped with small pytest runs in another worktree,
against the owner's rule, and is not cited as evidence.

**How the stack landed:** PRs #89, #90 and #91 merged into their parent branches because they were
never retargeted, so only P0 reached `main` that way. #92 and #93 landed the rest. From P3 on, every
PR targets `main` directly and merges in phase order, so nothing needs retargeting.

## P5 evidence

Built: `core/knowledge_answer.py` (the `Library`, rule verification sentence by sentence, the
extractive fallback), the words that ask the library, `vesper knowledge implicit` (off),
`vesper knowledge gaps` (forget reaches them), never cached, traced. The measure, the hand-read
sample and what it means are in `knowledge-spikes.md`. **Targets missed:** citation precision
(83-90% by reading, 95% wanted) and unanswerables explained (12.5%, 5% wanted).
**Not built:** SymPy computing (plan item 6), follow-ups over the same passages (8), opening a
citation at its page (10), the hosted switch (11: left unbuilt, so nothing can leave), the catalogue
case for library text (a request-path test covers a planted instruction instead), the template per
question type (4), and the deep budget (3).

## P8 evidence

Built: `core/humanize/` (`spans`, `tells`, `checks`, `pipeline`, `voice`), `core/banks/tells.yaml`,
`core/humanizewords.py`, `humanize.lint` (TOOL), `humanize.apply` (ACTION, CONFIRM), `vesper humanize
check|review|voice`, `vesper eval --humanize`. A policy line says it is an editor and makes no claim
about detectors; a `.tex` file also gets a reminder to check the venue's rules.

Measured once on the fresh half, on battery (`golden/humanize/`: 26 arXiv abstracts from 2015-2020
and 21 model passages):

| | Result | Target |
|---|---|---|
| Protected spans kept | 18 of 18 | 100% |
| Deliberate breaks caught | 8 of 8 | 100% |
| Tells per 1,000 words, rules and the local model | 7.13 to 2.0, a 72% fall | 70% or more |
| The same, rules alone (`vesper eval --humanize`) | 7.13 to 2.57, a 64% fall | **70%: missed** |
| False alarms on human abstracts | 0.44 per 1,000 words | under 1 |
| Human abstracts changed by the rules | 3 of 26 | |
| Local model edits on fresh | 2 applied, 4 refused by the checks | |

The fall is read by the same catalogue the rules fix, so it is an upper bound on writing quality. The
catalogue was extended on the dev half. Only 42 of 52 machine passages exist: the free model failed
on 10. On dev the local model's edits were all refused (7), mostly by the strict two-way meaning
check, whose word-overlap rule cannot accept a good paraphrase. It stays strict. The rules alone
reach 64%; the two edits the local model got through on fresh are what reach 72%. **The blind A/B is the real measure and is the owner's.**

**Not built:** refactor mode for Python (7), review by hunk on the page or of model edits (the
terminal's `vesper humanize review` covers the rules' edits), the MiKTeX compile check, a hosted
route, and a tool for the blind A/B. The voice profile keeps numbers and common words and no example
sentences, so nothing private sits beside the encrypted stores in plaintext.

## P9 evidence

Built: `jobs/build/kernel.py` (the DEVELOP and VALIDATE loop, every stop condition, the ratchet, the
strategy ladder, durable stages), `memory/builds.py` (the flight recorder), `vesper build [show N]`,
`vesper eval --loop-bench`, `golden/loop_bench/tasks_v2.yaml`. No real agent ran and nothing was spent.

`vesper eval --loop-bench`, measured on the six new tasks of v2 (v1 is spent: it found two bugs):

| | Result | Target |
|---|---|---|
| Good, lazy, cheating, stuck, oscillating and over-budget makers ending as expected | 36 of 36 | 100% |
| False "done" | 0 | |
| A kill at each of 8 checkpoints, two makers, resumed correctly | 16 of 16 | every state |
| Runs paid for twice | 0 | 0 |

Switching parts off: without the tamper check a cheating maker is misread as stalled, without the
stall check a stuck maker runs until the ladder asks, without the oscillation check an alternating
maker is misread as stalled. A maker that ignores its per-run allowance is stopped straight after the
run that overspent, and no further run starts; the real guard against an overspend is the agent's own
limit, which P10 passes on.

Found by the bench and fixed: a kill right after a verdict skipped the stop check and paid again (the
verdict and its effects are now one transaction); alternating trees with one signature were called
stalled.

**Not built here (P10's):** PLAN, DESIGN, DOCUMENT and APPLY, the Docker sensors, lint, scan and
mutation sensors, a real maker, and forget and purge for the build store (no front door starts a real
build yet). The bench's sensors run the committed fixtures with pytest in a child process.

## P7 evidence

Built: `core/profilewords.py` (candidates by rule, the taint gate, the injection scan), `memory/profile.py`
(the candidates store, tombstones, reached by forget and purge), `core/context_broker.py` (the core
card), `core/interests.py`, and `vesper memory learn|review|why|export|interests`. Accepted lines
become ordinary facts with origin `owner_reviewed`. The real request path is tested: a hosted model
received an accepted line and never a local-only one, and a waiting candidate reached no prompt.

Measured once on the fresh slice, AC, synthetic, rules only:

| | Result | Target |
|---|---|---|
| Candidate precision | 100% | 80% |
| Candidate recall | 100% | |
| Candidates quoting their turn exactly | 17 of 17 | 100% |
| Candidates from pasted, tool or trigger turns | 0 of 4 turns | 0 |
| Hostile statements kept | 0 of 4 | 0 |
| Newest value of a key wins | 5 of 5 | 95% |
| Facts surfaced on unrelated questions | 0 of 10 | 2% or lower |
| Card and relevance at 500 facts, p95 | 8.2 ms and 2.5 ms | under 30 ms |

These are upper bounds: 37 short sentences, written by the session that wrote the rules. Real speech
is messier, so expect recall to be much lower on real history.

**The fact cap stays 500.** At 5,000 facts the relevance search is p50 34.6 ms and p95 82.5 ms, and
building the card 183 ms, over the 30 ms budget.

**Not built:** the local-model extractor (D5 allows it; the rules found every statement on both
slices, and invariant 3 asks for a measured need, so the owner's first review decides whether rules
miss too much); the page's review view (the owner's standing rule wants mockups first); the broker
governing every store (it governs the card; facts and the conversation keep their own gates); and an
attack-catalogue case for the card (the real request test covers a local-only line). Decay is 60 days.

## P10 evidence

Every number is synthetic, from stand-ins, and an upper bound on the owner's real use. **No real
agent ran, nothing was spent, and Docker was not started**: each needs the owner.

What is built: `jobs/build/pipeline.py` (PLAN, AWAIT_PLAN, DESIGN, AWAIT_DESIGN, DEVELOP, VALIDATE,
each stored before it counts), `plans.py` (the rules a draft must pass; the vacuity skeleton),
`kernel.py` extended (units, allowed paths, hidden failures told only as a requirement and category,
a ratchet seeded by earlier units, owner stop, a failing maker charged and carried on), `gates.py`
(requirement table, mutation, ruff, key scan, imports, signs of code looking at the test run, the
reviewer, W01's goal engine), `makers.py` (Claude Code, a hosted patch maker, ACP, separate contexts
for plan, design and tests), `acp.py`, `sensors.py` (the sealed container, through the factory's
runner), `environment.py` (D9), `core/buildwords.py`, six capabilities, `vesper build`.

| Measure (stand-ins, AC, this machine) | Target | Measured |
|---|---|---|
| False "done" (checked by a separate fresh run of the hidden tests) | 0 | 0 of 35 |
| Tampering caught (edits a visible test, writes a conftest; changing the tests after approval) | 100% | 10 of 10, and the approval hash stops the third kind (tested) |
| Vacuous tests rejected before any run | 100% | 5 of 5 |
| Budget overruns | 0 | 0; budget case 5 of 5 stop out of budget, each at $1.50 of $1.50 |
| Maker that stubs what it was asked / special-cases the test run / edits outside its unit | stopped / stopped / refused | 5 of 5 each |
| Good makers reach the owner | 5 of 5 | 5 of 5 |
| A kill at each of eight checkpoints | resumes | 8 of 8, 0 paid twice |
| Reviewer on seeded defects (free hosted models, `vesper eval --build-reviewer`) | 80%+ caught, 20% or fewer false alarms | 10 of 10 caught, 0 of 10 false alarms (20 small hand-written cases: easy, and an upper bound) |

The bench's stand-in for "over budget" first stalled before it spent (0 of 5 as written). That was
the stand-in, not the kernel: it now spends all it is allowed, and only that case was re-run.

Found while building: a test file importing every unit could not be collected until the last unit
existed, so each unit stalled. Modules no unit has written now answer `None` (`plans.skeleton`,
written into the plant), and a stub left at the end fails the tests that needed it. A vacuous test
sharing a file with a top-level import of a missing module would have escaped the check for the same
reason: the skeleton closes that too. `_junit`'s failures are capped at 10, so a passed test is now
named rather than inferred from the absence of a failure.

Decided (D7, D9 as recorded above): `MAX_ROUNDS` 3, and a validation failure a maker cannot fix (weak
tests, no reviewer) stops rather than spends. Approving a design is ALWAYS-ask when Claude Code is
the maker.

**Not done, plainly:** no real agent run, so hidden-test success against single-shot is unmeasured
(the plan's target needs the owner's yes and budget). The sealed container was exercised only through
the runner on this machine with a stand-in for Docker. **Open Interpreter is not built**: it needs an
install the owner has not approved, and S10's proxy with it. A Codex adapter is not separate: Codex
would be registered as an ACP agent. `vesper build deps` was tested against a stand-in Docker only.
Design does not cite the library yet (P12). A forged report from inside the test process (code that
writes the JUnit file and exits) is met only by the source check and the reviewer: the guard is not a
boundary.

Slices: `golden/build_bench/tasks.yaml` (fresh, five two-unit builds), `defects.yaml` (20 cases).

## P11 evidence

Synthetic, from stand-ins, and an upper bound. Built: `jobs/build/documents.py` (`README.md`,
as-built `ARCHITECTURE.md` read from the code, decision records, `RESULTS.md` with an evidence id
beside every number from `EVIDENCE.json`, `CHANGELOG.md`, `LIMITS.md`, `WALKTHROUGH.md` under 700
words), all by rule; `build.apply`; `jobs/build/templates/` (library, AI agent, ML experiment,
research report, as data, each listing what a plan must cover); `build.propose` and the disabled,
NOTIFY_ONLY trigger `build.tests_failing`.

| Measure (bench, stand-ins, AC) | Target | Measured |
|---|---|---|
| Named paths exist, listed commands run, numbers trace to evidence, W09's totals agree (every build that reached the owner) | 100% | 10 of 10 builds clean |
| Deliberately wrong documents caught (a path gone, a number changed, an id that is not there, a claim with no evidence, a command that fails) | all | 6 of 6, and a wrong total caught by W09's check (unit test) |

The commands ran here in a child process on the bench's fixtures; a real build runs them in the sealed
container on what is delivered, with the hidden tests left out. That path was exercised with a
stand-in for Docker only. Applying goes through the undo journal (tested: undo takes it back), never
over a file that changed since the build began, never into vesper's repository; it never commits.
`vesper build proposals` lists the inbox; a proposal starts nothing.

**Not done.** "You can answer five questions from the walkthrough" is the owner's check on the first
real build. The ML experiment template asks for what W11's runs need, but no build has been passed to
W11. Humanizer lint is counted for the owner; P12 applies its rules.

## P12 evidence

Synthetic, scratch stores, an upper bound. **The definition of done needs the owner**, and nothing
here claims it.

Built: a design cites the library **only when asked** ("start a build of X, citing my library"), found
by word search on this machine after the design is drafted, and written beside the agent's copy as
`REFERENCES.md`: tests prove it reaches no model, no prompt, no file in the copy and no handoff. The
documenter runs the humanizer's rules over `README.md`, `LIMITS.md` and `WALKTHROUGH.md` (no model; the
same verification runs afterwards). `learn.add_library` ("use my library for my X learning") brings
passages in as local-only material: W16's rules make questions from them and the hosted explanation
step never receives them. `research.digest` 1.1.0 proposes additions in the words that make them, and
`vesper knowledge gaps` proposes what to add. `vesper knowledge questions [status|label|score]` is the
real-question slice: drawn by seed, labelled only at the owner's terminal, ids and passage numbers with
no words, scored in aggregate, guarded in conftest.

| Measure | Result |
|---|---|
| Build bench again, documents now humanized (stand-ins, AC) | 0 of 35 false done, 0 overruns, 10 of 10 builds' documents clean, 6 of 6 wrong documents caught, 8 of 8 kills (run just before a one-line revert in the kernel's start time) |
| Library text in any prompt, handoff or file in the copy | none (tested) |
| `vesper eval --self-knowledge` ("what can you do", v1) | 187/200, 0 false "I can", 0 false "I can't", identical to `main` |
| Golden v83 | 943/982, 0 wrong, 0.0% false dispatch |
| Replay of the owner's 30 days | every decision identical to `main` (counts only) |

Found by reviewing P10 before this ran: a queued job restarted after vesper died ended instead of
going on mid-develop or mid-draft; and hours waiting for the owner's answer counted against the
build's time budget, which would have ended it. Both fixed with tests (`resume`, the restart paths).

**D11, the optional LoRA: not built.** `documents/fine-tuning-blockers.md` is not cleared (exact prompts
are not stored, few ratings, provider terms), and no slice has shown a weakness a LoRA would fix: the
missed targets (P5's precision, P6's temporal questions, P8's tells) are not yet measured on the
owner's real questions. Decide after the real-question slice.

**Not done, by P12's own text.** The explanation step does not read library passages, by the rule that
the library never goes to a hosted rung; "what does my library say about X" shows them word for word.
W16's practice uses them only where a passage defines a term.

### What the program still needs from the owner

1. Merge #102, #103 and the P12 PR, in that order.
2. Start Docker Desktop and run `vesper factory setup`; a real build's tests need the sealed container.
3. Say yes and set a budget for one real build (plan, design, then the yes that spends). Only that can
   measure hidden-test success against single-shot, and cost per success.
4. `vesper memory learn` and `vesper memory review` (P7), and `vesper knowledge implicit on` if wanted.
5. After real use: `vesper knowledge questions label`, then `... score`.
6. A blind A/B of the humanizer against your own writing.
7. Read the first walkthrough and say what it missed.
8. Open Interpreter needs your yes to install, if you want the free-model worker in the container.

## Next

The owner's list above, then what to resume from the W roadmap. **Full suite on P12:** 8,100 passed, 5 opt-in skips, 0 failed, 20 m 45 s, AC, one
pytest alive. Golden v83: 943/982, 0 wrong, 0.0% false dispatch. **Full suite on P11:** 8,071 passed, 2 failed (a pinned trigger count and a golden list naming a capability no words reach; fixed, those files re-run 73 passed), 5 opt-in skips, 27 m 29 s, AC, one pytest alive. Golden v82: 939/978, 0 wrong, 0.0% false
dispatch. **Full suite on P10:** 8,032 passed, 5 opt-in skips, 23 m 45 s, AC, one pytest alive.
Golden v81: 933/972, 0 wrong, 0.0% false dispatch. Replay of the owner's 30 days: every decision
identical to `main` (the only differing text is the list of held-back names, which now includes
`build.*`; counts only). **Full suite on P7:** 7,884 passed, 5 opt-in skips, 21 m 05 s, AC, one pytest alive, the tree
unchanged. Golden v80: 917/956, 0 wrong, 0.0% false dispatch. Replay of the owner's 30 days: identical
to `main` (counts only). **Full suite on the P9 tip `c8966bb`, which holds
P8 and P9:** 7,845 passed, 5 opt-in skips, 13 m 30 s, one pytest alive, the tree unchanged before and
after. Golden v79: 912/951, 0 wrong, 0.0% false dispatch. Replay of the owner's 30 days: identical to
`main` (counts only). **Full suite on P6's tested tree:** 7,783 passed, 5 opt-in skips,
12 m 57 s, one pytest alive; the only change after it was one docstring. Golden v78: 905/944, 0
wrong, 0.0% false dispatch. Replay of the owner's 30 days: identical to `main` (counts only).

## What is needed from the owner

**The batch below was approved by the owner on 2026-11-08** (each licence read at the source;
hashes pinned; recorded in `third-party-intake.md`):

| # | Item | Size (approx.) | Licence | Needed for |
|---|---|---|---|---|
| 1 | `cross-encoder/ms-marco-MiniLM-L6-v2` ONNX int8 (`233902d2`) | 25 MB | Apache-2.0 (read) | S2, P4 |
| 2 | `BAAI/bge-reranker-base`, ONNX int8 | 300 MB | MIT, to confirm | S2, P4 |
| 3 | `ibm-granite/granite-4.0-1b-GGUF` Q4_K_M (`b27c2fe3`) | about 1 GB | Apache-2.0 (read) | S4 |
| 4 | `LiquidAI/LFM2-1.2B-RAG-GGUF` (`d8628e89`), `LFM2.5-1.2B-Instruct-GGUF` (`8ed28802`) | about 1.5 GB | LFM Open Licence: custom, to read before fetching | S4 |
| 5 | `PleIAs/Pleias-RAG-1B` | about 1.5 GB | Apache-2.0 (read); no GGUF, so a local conversion | S4 |
| 6 | `DeepSeek-R1-Distill-Qwen-1.5B` GGUF; `QwenPaw-Flash-2B` Q4_K_M | about 2.5 GB | MIT; Apache-2.0, to confirm | S4 |
| 7 | An NLI cross-encoder, ONNX (candidate `cross-encoder/nli-MiniLM2-L6-H768`) | 100 MB | Apache-2.0, to confirm | S5 |
| 8 | MinerU and Docling in `tools/parsers/` | several GB with their models | to read per file | S3, P3 |
| 9 | The pinned mini-library: about 10 open-licensed books (D2L, Foundations of LLMs, and others of class `open`) and 100 arXiv papers under open licences | about 1 GB | CC BY family, each checked | knowledge slice, S8, S9, P3-P5 |
| 10 | LongMemEval cleaned, 500 questions | small | MIT, to confirm | P6 |
| 11 | 60 arXiv abstracts from before 2021, as the human half of the humanize slice | under 1 MB | arXiv metadata, CC0, to confirm | P8 |
| 12 | AutoGPT `classic/benchmark` only | small | MIT, to confirm | P9, P10 |

Later and not blocking: overnight embedding (P3), D5, D6, D9, your blind A/B (P8), labelling your
real questions (P12), your own books, and any Claude plan spend.
