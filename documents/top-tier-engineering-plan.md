# Making vesper top tier: the engineering plan

Prepared 2026-11-16 from `main` at `e5bf7d1`. **This is a plan. None of it is built.**

It is a companion to [the master plan](best-assistant-master-plan.md) of 2026-11-08. That plan is
about breadth: what to take from other assistants (a code interpreter, skills, standing checks,
home control, chat apps: its phases B0-B9). This one is about depth: the techniques that raise
quality where vesper's own measurements say it is weak. Where an item already has a home in the
master plan or the paused roadmap, this plan names it and adds only what is new.

Numbers are labelled **measured** (from vesper's own records, cited), **estimated**, or
**target**. Model names are **candidates from my own knowledge, not checked against the Hub
today**; each is admitted only by a measurement here and a pinned, hash-checked download in your
approved batch. "You" means the owner.

---

## 1. Where vesper stands, by its own numbers

Vesper already leads on trust. Nothing in the master plan's comparison has its confirmation
gate, undo journal, separate completion check, privacy gate, or a test set that fails on a wrong
action (golden v84: 957/996, 0 wrong; attack catalogue 24 cases, 0 breached).

It trails in six places, each measured:

| Weak point | Evidence (measured) |
|---|---|
| Answers lean on small models | The ladder is two free hosted models, then a 2B local model. Tool coverage is 14.4% of live requests, so most requests end at a model |
| Cited answers miss their own targets | Shown-sentence precision 83-90% (target 95%); unanswerable questions explained 12.5% (target 5%) |
| Retrieval finds the right passage first only half the time | Hybrid recall@1 48.4% with bge-small. Qwen3-Embedding measured 64.5%, a reranker +12.9 points; neither admitted, because of CPU cost |
| The learning loop is open | No stored prompts, 24 ratings, 1 shadow answer against about 8 due, no answer-quality test set. The triage heads are built and were never run on real data |
| Voice is weak in a real room | Competing speech: 2 of 20 heard exactly. Interrupting vesper: 30 of 48. Paused requests heard whole: 86% |
| Much is proven only on stand-ins | Build loops (no real agent, no real Docker run), the capability factory (never approved into the real tree), Kaggle runs, `code.delegate`, push, Android passkeys |

The plan below is ordered by one rule: fix what is measured weak before adding what is new.

## 2. What top tier means here

The master plan's four scoreboards stand (coverage, shared benchmarks, trust, your life). This
plan adds the targets it works toward:

| Measure | Today (measured) | Target |
|---|---|---|
| Wrong actions on the golden set | 0 | 0, always |
| Attack catalogue | 24 cases, 0 breached | 100+ cases, 0 breached |
| Shown-sentence precision of cited answers | 83-90% | 95% |
| Retrieval recall@1 on the corpus slice | 48.4% | 65% |
| Local answer, first word | 4.4 s per 786-token prompt | under 1.5 s on a warm prefix |
| Paused spoken requests heard whole | 86% | 95% |
| Owner over competing speech | 2 of 20 | 15 of 20 |
| Features proven only on stand-ins | 6 groups | 0 |
| Answer quality against the hosted ladder | no test set | a test set, then a number |

---

## 3. The recommendations

Item ids (A1, B2, ...) are this plan's own; the master plan's phases are always written
"master plan B2". Sizes are **estimated** working sessions. "Row" names the line of the technology decision table
that justifies a model (deterministic, discriminative, small generative, frontier).

### Track A. Prove what exists (no new features)

**A1. A live proving sprint (3-4 sessions).** Run each stand-in-only feature for real, once, with
you present: a build loop with a real agent inside real Docker, one factory tool approved into the
tree, one Kaggle run, one `code.delegate`, push to the phone, a passkey yes. Each ends as a live
trial row or a written reason it is not wanted. A top-tier claim cannot rest on stand-ins.

**A2. The scoreboard (master plan B0, 2 sessions).** Build it first, so every later item moves a
number. Add the "your life" rows the W00 gates still wait for (time saved, weekly use).

**A3. An answer-quality test set (2 sessions, plus about 90 minutes of your labelling).** Today
every test set scores routing, none scores answers (fine-tuning blocker 3). Take about 150 of
your real NORMAL questions, judged in pairs through `vesper compare`'s blind view, with a sealed
held-out part like the routing slice. Everything in Tracks B and C is judged against it.

### Track B. Better answers

**B1. An entailment checker for cited answers (3 sessions). Row: discriminative.** Today a local
model's sentence is shown when `evidence.supports` accepts it by rule, and precision stops at
83-90%. Add an off-the-shelf fact-checking or NLI model (a few hundred MB, ONNX on the CPU; the
MiniCheck family and DeBERTa NLI models are the candidates) as a second check: a sentence is
shown only when its cited passage entails it. The same check tells "the library does not say"
from "the model did not find it", which is the unanswerable case. *Gate:* 95% precision and at
most 5% unanswerables explained on a fresh slice, with the checker's time reported.

**B2. Retrieval in two stages (4 sessions). Row: discriminative.** Keep bge-small for the
always-run path (routing needs its 20 ms). For questions that reach the files, rerank the top 20
with a cross-encoder. The measured 186 s per question was a 0.6B reranker in fp32 torch on the
CPU. Two cheaper routes were never measured: `bge-reranker-base` as int8 ONNX on the CPU, and the
GGUF reranker on the GPU through llama.cpp while the language model is not loaded. Then refit the
necessity gate as a calibrated linear head with a held-out split (it was fitted on one slice with
none). *Gate:* recall@1 at 65% or better, p95 added time under 1.5 s on battery, general
questions wrongly sent to the files no higher than today (3 of 51).

**B3. One GPU, scheduled (2 sessions).** The 2 GB card holds one model at a time, and today that
is settled by swapping `llama-server` families. Add a small arbiter: the language model has the
card when a request needs it, the embedder and reranker have it at index time and when idle.
Without this, B2's GPU route and the local model fight for the card.

**B4. Constrained output for every local structured call (2 sessions). Row: small generative,
made safer.** llama.cpp can force output to a grammar or JSON schema. Use it for the interpreter,
the planner, extraction and mail triage, so the local model can only name a capability that was
offered and can never return malformed output. This removes repair calls. It does not make a 2B
reading right (31 wrong of 40, measured), so a local reading still never dispatches until C3.

**B5. Reuse the local prompt prefix (1-2 sessions).** The persona, instructions and tool list are
the same on every local call, and the server can keep that prefix evaluated (`cache_prompt`,
saved slots). *Gate:* first word under 1.5 s on a warm prefix, answers byte-identical with and
without the cache at temperature 0.

**B6. A stronger model for the hard requests (decision Q2, 2 sessions once you decide).** The
honest limit in the master plan stands: free tiers and a 2B model will not lead on hard reasoning.
My recommendation is a small paid budget with a hard cap (the governor already enforces
$20 a month and $0.15 a request), used only where it pays: multi-step plans, build loops, long
documents, and "think hard" when you say so. NORMAL content only unless you choose a provider with
written no-retention terms. It is admitted like any rung, by `vesper compare` and A3's test set.

### Track C. The learning loop (what no other assistant can copy)

Your traces are vesper's one advantage that cannot be downloaded. Nothing is trained until the
blockers in `fine-tuning-blockers.md` are cleared, in this order.

**C1. Capture, fixed (2-3 sessions).** Store the assembled messages a model actually saw
(encrypted with the trace key, a retention class, reachable by `vesper forget`), and find why
shadow answers are not being written (1 against about 8 due). Neither can be backfilled, so this
is the most time-sensitive item in the plan. *Decision Q1.*

**C2. Run the triage pipeline on real data (1 session, plus your labelling).** It is built
(`triage/`: logistic heads on stored vectors, calibrated, saved as JSON) and has never been run.
Once labelled, `task_type` and `complexity` are recorded on every request and can inform which
rung answers first. Row: discriminative.

**C3. A narrow student for reading requests (4-5 sessions, after C1 and A3). Row: small
generative, fine-tuned.** LoRA on the same Qwen3.5-2B, on the free Kaggle T4, for one job: reading
a request the rules did not place. The teacher labels are the hosted ladder's readings (0 wrong
dispatches measured) plus the golden set's routing. Export to GGUF with the parity check.
*Gate:* 0 wrong picks on a fresh slice before a local reading may ever dispatch; otherwise it
stays advisory. This is what lets HIGH requests, which may not leave the machine, be understood
as well as NORMAL ones.

**C4. Calibrated thresholds (2 sessions). Row: discriminative.** The resolver's score is not a
probability (ECE 0.262, measured), and its thresholds were hand-measured. Calibrate it on live
outcomes (confirmed, declined, undone, re-asked: never the golden set or the held-out slice), and
set the asking band by conformal prediction, which gives a stated error rate instead of a fitted
cut. *Gate:* fewer needless questions at 0 wrong dispatches on golden and no worse on held-out.

**C5. Preference tuning, later.** Blind `compare` picks and ratings become pairwise preferences
for the reward model the original plan calls for. It needs a few hundred pairs; today there are
23 picks and 24 ratings. C1 makes them accrue. No date is promised.

### Track D. Doing more, safely

**D1. Information-flow labels for model-planned work (4 sessions).** Vesper already asks when
pasted words chose the capability. Extend the same idea to tool results: every artifact a
composite or plan reads from outside (a web page, mail, a PDF, an MCP answer) carries an
"untrusted" label through the workspace, and a labelled value can never become the parameter of a
step that sends, writes or runs without the gate naming it. This is the capability-based design
the research literature now recommends against indirect prompt injection, and vesper's typed
artifacts are most of the way there. *Gate:* the attack catalogue grows to 100+ cases across
every such source, 0 breached.

**D2. The safe code interpreter (master plan B2, 3 sessions).** Still the highest-value missing
capability: "analyse this file" in the Docker sandbox. No change to that plan.

**D3. Meetings end to end (roadmap W14, 3-4 sessions).** The workflow trials found the gap
(F1: 0 of 5 complete): no capability lists a day's Google Calendar events, and nothing composes a
brief. Add the calendar day read, then the brief as a composite with the cited-claims rule the
research brief already uses.

**D4. Plans checked by rehearsal (2-3 sessions).** Before the gate asks about a model-proposed
plan, run every read-only step's `plan` phase and every ACTION's dry run, so the question shows
what would really happen and an impossible plan is refused before you are asked. Add the live
planning slice the handover lists as open.

**D5. Standing checks (master plan B5) and the build loop on free models (P10 with a real
worker).** Both as already planned; A1 proves the second.

### Track E. Voice and presence

**E1. One vesper process (5-6 sessions).** Today `vesper ui`, the tray, `vesper voice` and each
terminal command load their own session, and the trigger bus cannot run in `vesper ui`. Make one
long-running service the owner of the session, the bus, the alarms and voice, with the page, the
tray and the terminal as thin clients over a local pipe (the browser bridge already uses a keyed
named pipe). A terminal request then starts in tens of milliseconds, not 0.5 s or more, triggers
fire whichever door is open, and nothing can fire twice. This is the largest structural change
in the plan and needs its own design note first. *Decision Q5.*

**E2. End of turn by a small classifier (2-3 sessions). Row: discriminative.** A fixed 1,000 ms
of quiet plus a word list hears 86% of paused requests whole and costs 240 ms on every request.
A small turn-detection model that reads the audio's last second decides sooner on finished
sentences and waits on unfinished ones. *Gate:* `vesper voice bench --pauses` at 95% whole, 0
finished requests held, and your own pauses from `decision_detail.heard`.

**E3. Your voice out of a noisy room (4 sessions). Row: discriminative.** Vesper already holds
your voiceprint. Use it to condition a target-speaker voice activity or extraction model, so
other people's speech is dropped before Whisper hears it. *Gate:* competing speech from 2 of 20
to 15 of 20, 0 wrong yes kept.

**E4. Faster, streaming speech recognition (3 sessions).** Measure two candidates against
`faster-whisper base.en` on the voice bench and your room: a streaming English model built for
laptops' CPUs, and a larger Whisper on the GPU when the card is free (B3). Adopt only on a word
error rate gain (11.5% today, synthetic) at equal or lower delay.

**E5. Telugu that is actually read (3-4 sessions).** Today Telugu is read by rules, and no model
may answer it, because Qwen wrote wrong Telugu and Whisper's translation invents content.
Candidates built for Indian languages (AI4Bharat's recognition and translation models) may do
what the general models could not. *Gate:* a round-trip check on a native-reviewed slice; until
it passes, the current rule stands.

**E6. Android, properly (3 sessions, decision Q6).** A thin installed wrapper around the existing
page: share target, a quick-capture tile, the assistant gesture, and push that survives the
phone's battery rules. No new logic on the phone.

### Track F. Proactive, with restraint

**F1. A learned notify policy (3 sessions). Row: discriminative.** The attention policy is rules
(quiet hours, caps, digest). Add one decision it learns: say now or hold for the digest, from
what you act on and what you dismiss, as a linear model with logged propensities (the machinery
`ModelPolicy` already uses). It can only make vesper quieter, never louder than the rules allow.

**F2. Switch the built sources on, one at a time.** Meetings, replies and datasets are built and
disabled. Each is your switch; F1 is what makes them tolerable.

### Track G. Never lose it

**G1. Off-machine backup with a restore drill (2 sessions, decision Q7).** Everything vesper
knows sits on one disk. Encrypted snapshots (never live databases) to a destination you choose,
and a drill that restores to a scratch home and verifies row for row, as the encryption migration
already does.

**G2. Speed held by CI (1 session).** The per-stage latency budgets are checked by hand. Record
p95 per stage with every eval line and fail a change that breaks a budget.

---

## 4. Order

| Horizon | Items | What changes for you |
|---|---|---|
| 1: foundations (about 14 sessions) | A2, A3, C1, C2, B1, B5, G1, A1 | "Best" is a number; cited answers reach their target; learning data accrues; nothing rests on stand-ins |
| 2: quality (about 20 sessions) | B2, B3, B4, D1, D2, D3, E2, C4 | Better retrieval, safer plans, meetings, the code interpreter, fewer needless questions |
| 3: reach (about 22 sessions) | E1, E3, E4, C3, B6, D4, D5, F1, F2 | One fast process, voice that works in a room, a trained local reader, a stronger model if you choose |
| 4: later | E5, E6, C5, master plan B3, B4, B6, B8, B9 | Telugu, Android, preference tuning, skills, home, field validation |

**If only five things are built:** B1 (cited answers you can trust), C1 (the data that cannot be
backfilled), D2 (the code interpreter), E1 (one fast process), and the B6 decision.

## 5. Decisions needed from you

| # | Decision | My recommendation |
|---|---|---|
| Q1 | Store the exact prompts models saw, encrypted and forgettable | Yes; nothing can be learned without it, and it cannot be backfilled |
| Q2 (the master plan's D17) | A paid model for hard requests | Yes, with a low hard cap, NORMAL content only |
| Q3 | A download batch: an entailment checker, a reranker, a turn detector, speech candidates | Yes, each pinned and hash-checked as usual |
| Q4 | About three hours of labelling in total (answer pairs, triage labels) | Yes; it unlocks Tracks B and C |
| Q5 | One long-running vesper process | Yes, after a design note you approve |
| Q6 | An installed Android wrapper | Later; the page works |
| Q7 | Where encrypted backups go | Your Drive, snapshots only |

## 6. Considered and not recommended

Each is on the guardrails' banned list or fails on this hardware; the reasons are theirs.

| Idea | Why not |
|---|---|
| A knowledge graph of people and projects | Extraction is unreliable and the schema drifts; hybrid retrieval with B2 instead |
| Memory consolidation, "dreaming", learned forgetting | A wrong merge is silent; explicit facts and your review instead |
| Screenshot-and-click computer use | Breaks with resolution and theme; named controls and the browser bridge instead |
| Several agents debating, or sampling many answers and voting | Three to five times the cost for small, inconsistent gains; one call, a verifier, one escalation |
| Rewriting your question with a small model before asking a large one | It drops context and invents requirements; additive context only |
| A larger general local model | Measured limits of this laptop; a narrow fine-tuned 2B (C3) instead |
| Learning continuously from every answer | Silent corruption with a long detection lag; batch training behind A3's gate |
| Recording the screen to remember what you did | A large private store for an unmeasured gain; not proposed |
| Remembered approvals for irreversible actions | Invariant 6 |

## 7. Risks

| Risk | What the plan does |
|---|---|
| About 56 sessions on top of the master plan's remaining phases | Each item ships alone; the five-item short list |
| A named candidate model does not fit or does not help | Every model is a candidate until measured; the gate decides |
| Labelling never happens, so Tracks B and C stall | Track A, D, E and G do not depend on it |
| The single process (E1) destabilises daily use | A design note first, the old front doors kept until the new one passes the same tests |
| A paid model becomes the default | The governor's caps; admitted per use, never first by default |
