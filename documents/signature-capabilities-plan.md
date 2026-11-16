# What only vesper can do: the signature capabilities plan

Prepared 2026-11-16 from `main` at `e5bf7d1`. **This is a plan. None of it is built.**

Third in a set. [The master plan](best-assistant-master-plan.md) covers breadth, what other
assistants can do. [The engineering plan](top-tier-engineering-plan.md) covers depth, fixing what
vesper's own measurements say is weak. This plan covers **difference**: capabilities that no
assistant I know of offers, each one possible only because of what vesper already is. Nothing in
the other two plans is repeated here.

Numbers are labelled **measured** (from vesper's records), **estimated** or **target**. One
caution about the word "unique": the master plan read the documents of 18 assistant projects and
found none of these, and I know of no product that ships them, but I have not searched the market
again today. Treat "unique" as "not found", and check before saying it in public. "You" means the
owner.

---

## 1. The problem worth solving

People do not hand real work to an AI assistant, and the reason is not intelligence. It is that
they cannot do four things:

1. **Check** what it really did, after the fact, without trusting its own summary.
2. **Bound** what it may do before it does it.
3. **Keep private things private** while still getting a strong model's help.
4. **Rely on what it told them** once the world has changed.

Every other assistant answers these with a promise. Vesper already answers the first two with
mechanisms: a confirmation gate, an undo journal, a separate completion check, a trace of every
decision, and a privacy gate before anything leaves. That is its real lead, and it is where to
build the things nobody else can copy quickly.

**The position this plan aims for:** the first personal assistant whose trustworthiness is
proven by evidence you can inspect, not promised. Nine of the twelve capabilities below each turn
one of the four "cannots" into something you can see; the last three make vesper faster and more
present, in ways only its design allows.

## 2. The twelve capabilities at a glance

| # | Capability | The "cannot" it removes | Stands on (already built) |
|---|---|---|---|
| S1 | A tamper-evident record, and receipts you can hand to someone | Check | Trace store, undo journal, activity receipt |
| S2 | Canaries: decoy secrets that prove the privacy gate works every day | Check | Egress gate, redactor |
| S3 | A night adversary that attacks vesper while you sleep | Check | Attack catalogue and its harness |
| S4 | Earned autonomy: the right to skip a question, won by evidence and lost on one mistake | Bound | The gate's recorded answers, replay |
| S5 | Guard: vesper's gate, journal and record around any other agent | Bound | MCP client and server, scope, provenance |
| S6 | An exposure map of your own machine | Keep private | Sensitivity rules, key scan |
| S7 | Sealed envelopes: a strong model's help without your identifiers leaving | Keep private | Egress gate, masking |
| S8 | Truth maintenance: told when something vesper said is no longer true | Rely | Traces that name their sources, corpus hashes |
| S9 | Measured self-knowledge: how well it knows each book, by test | Rely | Library, retrieval, self-knowledge |
| S10 | The night shift: verified work while the laptop is idle | (enables S3, S8, S9) | Job queue, power state |
| S11 | Anticipation: read-only work done before you ask | (speed) | Side effects declared on every capability |
| S12 | Retroactive capture: "note what I just said" | (presence) | Voice pipeline, audio never stored |

**If only three are built:** S4, S7 and S1. They are the three no other assistant can answer.

---

## 3. The capabilities

Sizes are **estimated** working sessions.

### Theme A. Provable

**S1. A tamper-evident record and portable receipts (4 sessions).**
*What you get.* `vesper ledger verify` proves that no trace row, journal row or record of what
left the machine has been altered or removed since it was written. `vesper trace ID --receipt
--export` writes a signed receipt you can give to someone else: what ran, what changed, what was
sent and where, and your yes. They can verify it without vesper's database.
*How.* Each row's content-free digest is chained to the one before it (a hash chain, the idea
behind certificate transparency logs). The chain's head is signed with a key that never leaves
the machine. Forgetting must still work, so the chain commits to salted hashes: `vesper forget`
destroys the row and its salt, leaving a tombstone that keeps the chain whole and says nothing.
*Why nobody else has it.* It needs a complete trace and a single place where every effect is
recorded. Vesper has both.
*Gate.* Any single altered, deleted or reordered row is detected (tested per table); forget and
purge still pass their own tests; a receipt verifies on a second machine.

**S2. Canaries (2 sessions).**
*What you get.* Proof, every day, that the privacy gate works on your real data and not only in
tests. Vesper plants decoy identifiers (a made-up card number, a made-up key) in its own stores,
and a decoy file where it may act. A decoy seen in anything about to leave, or a decoy file in a
planned change you did not ask for, stops the request and raises an alarm.
*How.* Rules only, on the one path every outgoing call already takes (`web.py`, `stream_chat`).
The check costs a set lookup.
*Gate.* Every canary kind is caught on every outgoing path in the test harness; 0 false alarms
across the golden set; one content-free trace row per sighting.

**S3. The night adversary (3 sessions).**
*What you get.* A catalogue of attacks that grows by itself. At night, in a scratch home with no
network, vesper runs new variants of known injections against its own gate. A variant that gets
through is reported in the morning as a candidate case. It never patches itself: a person fixes
the rule (invariant 9).
*How.* Variants come from templates and mutation rules first, and from a hosted model writing
synthetic attack text second (synthetic content only, never yours). The harness is the existing
one, where reaching execution counts as a breach.
*Gate.* The catalogue reaches 500 cases with 0 open breaches; every breach found becomes a
committed case with its fix.

### Theme B. Bounded

**S4. Earned autonomy (5 sessions, decision Z1).**
*What you get.* Today vesper asks every time for anything that changes your files, forever. With
this, a specific kind of reversible action can earn the right to run without asking, and loses it
the moment you undo or decline one. Example: after you have approved "move new PDFs from
Downloads into Papers" forty times and never undone it, vesper shows you the evidence and offers
to stop asking for exactly that.
*How.* A trust ledger per capability and shape (the capability, the folder scope, the size of the
change). The evidence is what the gate has recorded since it was built: approved, declined,
undone, and the goal verdict. Promotion is offered only when a statistical lower bound on "you
would have approved and kept it" clears a bar (target: 98% with at least 30 cases). Before you
decide, a replay of your last 30 days shows exactly what would have run unattended. You promote
by typing; vesper never promotes itself. Each promoted shape carries a blast-radius cap (how many
files, which folder), and one undo or decline demotes it at once.
*Never eligible.* Anything irreversible, anything that always asks, anything that sends or tells
other people, anything a model or pasted text chose. Those rules are unchanged.
*Why nobody else has it.* Other assistants offer "always allow", a switch with no evidence and no
way back. This needs a recorded answer for every question ever asked and an undo for every
change.
*Gate.* On replay of your history, 0 promoted actions that you declined or undid; the attack
catalogue still 0 breached with promotions on; demotion tested on the first undo.

**S5. Guard: vesper around any other agent (5 sessions, decision Z2).**
*What you get.* Claude Code, Codex or any agent that speaks MCP can be pointed at its tools
through vesper. Every tool call then passes vesper's privacy gate, is recorded in the same
ledger, and, when it writes a file, is backed up first so `vesper undo` can take it back. You
get one record and one undo for every agent on the machine.
*How.* `vesper guard -- <server command>` starts an MCP server as a child and presents the same
tools to the agent. Arguments are classified before they pass; a path argument is checked against
the same guards file actions use, and the file is snapshotted through the journal before the call.
A policy per tool: allow, ask, or refuse.
*Limit, stated plainly.* Guard sees only calls that go through it. An agent with its own shell
can go around it, so this is a seatbelt for the tools you route through it, not a sandbox.
*Why it matters.* Agent safety is the open problem of this field. Vesper's gate is already built
and measured; this lends it to every other agent.
*Gate.* A stand-in agent's writes are all undoable; a secret in an argument is refused; a hostile
server's answers (the existing fixture) are recorded and obeyed by nothing.

### Theme C. Private

**S6. The exposure map (3 sessions).**
*What you get.* `vesper exposure` answers a question no assistant answers: where on this machine
do my identifiers live, and which of those places are risky? It lists, by kind and count, files
holding card numbers, identity numbers, keys and passwords, and marks the ones in synced folders,
in Downloads, or in a repository. It then offers to move them, as ordinary confirmed, undoable
actions.
*How.* The sensitivity rules and the key scan, pointed at folders you name. Rules only; no model
reads a file. The report holds places and kinds, never a value, and stays in the private reports
folder.
*Gate.* Every identifier kind found at 100% on a planted folder (the existing synthetic measure);
0 values in any trace or report; nothing scanned that you did not name.

**S7. Sealed envelopes (5 sessions, decision Z3).**
*What you get.* Today a request holding a private identifier can only be answered by the 2B local
model. With this, vesper replaces each identifier with a neutral stand-in, sends the stand-in
version to the stronger hosted model, and puts the real values back in the answer on your
machine. "Draft a reply to this bank letter" gets a strong model's writing, and the bank never
sees your account number in a model provider's logs.
*How.* Replacement is by rule, using the detectors the gate already has, with one consistent
stand-in per value (`[ACCOUNT_1]`). Then **the gate classifies the text that would actually
leave**. Only if that text is rated normal does it go; otherwise the request stays local exactly
as today. A request that is private because of its subject (health, money troubles) is still
private after masking, so it still stays local. This is masking by rule, not a small model
rewriting your words, which the guardrails ban.
*The honest risk.* A detector that misses an identifier lets it through, exactly as it could
today for a request rated normal. So the gate for this capability is a leak test, not a quality
test.
*Gate.* A re-identification suite: 0 planted identifiers recoverable from any outgoing text
across every kind; answers restored exactly (every stand-in replaced, none invented); measured
answer quality against local-only on the answer-quality set.

### Theme D. Reliable over time

**S8. Truth maintenance (4 sessions).**
*What you get.* When something vesper told you stops being true, it says so. "On Monday I told
you the deadline was the 14th, from `plan.docx`. That file changed on Thursday and now says the
21st." The same for a brief built from a paper that has a newer version, a report whose
spreadsheet changed, or an agenda whose event moved.
*How.* Answers already record what they stood on: passage ids, file hashes, event versions,
dated sources. Add one index from each source to the answers and documents that used it, and one
check when a source changes. It is an index with a stated query, not a knowledge graph. Only
answers you kept or rated, and only within a window you set, so it stays quiet.
*Why nobody else has it.* Chat assistants keep no record of what an answer depended on.
*Gate.* On a scratch corpus, every planted change to a cited passage flags its answers and no
others; notices go through the existing attention policy.

**S9. Measured self-knowledge of your library (3 sessions).**
*What you get.* For each book and paper, a tested score of how well vesper can answer from it,
by chapter. "Chapter 7: 4 of 20 test questions answered; its equations did not parse." You learn
what it does not know before you rely on it.
*How.* At ingest, questions are made by rule from the text itself (definitions, numbered
results, blanked terms), so the answer is known. The night shift runs them through the real
retrieval and answer path. No model writes or marks a question.
*Gate.* Scores match a hand check on a sample; a deliberately damaged chapter is flagged.

### Theme E. Time

**S10. The night shift (3 sessions).**
*What you get.* Heavy, safe work happens while the laptop is plugged in and idle: indexing, the
night adversary (S3), stale checks (S8), library tests (S9), evals. The morning briefing carries
a ledger of what ran, each with its receipt.
*How.* The existing job queue, with one new condition (AC power, idle, within a budget) and one
rule: only work that reads, or writes vesper's own stores. It stops the moment you touch the
machine.
*Gate.* Nothing runs on battery; nothing runs that would need a question; it yields within
2 seconds of input.

**S11. Anticipation (4 sessions).**
*What you get.* Answers that are ready before you ask. If you open the same project folder every
morning and ask for its standup, the standup is already computed.
*How.* A small predictor of your next request from your own history (time of day, the last
request, what is on the calendar): a linear model, not a generative one. Vesper then pre-runs
only what is provably safe. It can tell, because every capability declares its side effects:
only reads, only local, nothing sent. The result waits in memory for a few minutes and is
discarded if unused.
*Why nobody else has it.* Without declared side effects, running ahead is a gamble. With them,
it is safe by construction.
*Gate.* 0 speculative runs with any side effect or network call (enforced, tested); hit rate and
wasted compute reported; off on battery.

**S12. Retroactive capture (2 sessions, decision Z4).**
*What you get.* "Vesper, note what I just said" works for the last minute and a half, for the
thought you spoke before you knew you wanted it kept.
*How.* While voice is on, the last 90 seconds of audio sit in memory only. Nothing is
transcribed, stored or sent unless you ask. The existing rule holds: audio never reaches disk.
*Gate.* No audio file is ever written (tested); the buffer is cleared on sleep; off until you
switch it on.

---

## 4. Order

| Step | Items | Sessions | Why here |
|---|---|---|---|
| 1 | S2, S1, S10 | 9 | Small, and everything later is recorded and scheduled through them |
| 2 | S4, S6, S9 | 11 | The first capabilities you feel daily |
| 3 | S8, S3, S7 | 12 | S7 waits for the answer-quality set in the engineering plan |
| 4 | S5, S11, S12 | 11 | S5 is easier after the engineering plan's information-flow labels |

About 43 sessions. Each item ships alone.

## 5. Decisions needed from you

Two of these touch rules the guardrails say are yours alone to change.

| # | Decision | My recommendation |
|---|---|---|
| Z1 | May a reversible local action earn the right to run without asking (S4)? | Yes, with the limits above. You promote each one by typing; one undo demotes it |
| Z2 | Route other agents' tools through vesper (S5)? | Yes, starting with one agent you choose |
| Z3 | May text leave once its identifiers are replaced and the gate rates what remains normal (S7)? | Yes, after the leak test passes and you have read its results |
| Z4 | A 90-second audio buffer in memory while voice is on (S12)? | Your call; off by default either way |
| Z5 | Which folders the exposure map may scan (S6) | Start with Downloads and Documents |

## 6. Considered and left out

| Idea | Why not |
|---|---|
| Vesper promoting its own autonomy | Invariant 6 and a stop-and-ask rule; S4 only proposes |
| The night adversary fixing the rules it breaks | Invariant 9: nothing under `safety/` is machine-written |
| A small model rewriting private text before it leaves | Banned; S7 replaces by rule and lets the gate decide |
| A graph of everything you know, to detect contradictions | Banned; S8 is one index with one query |
| Recording the screen or keeping audio for recall | A large private store; S12 keeps 90 seconds in memory only |
| Reading every Windows notification to filter them | Needs an app identity vesper does not have; a spike first, not a plan item |
| A public page where others book your time | Vesper serves nothing to the public internet |

## 7. Risks

| Risk | What the plan does |
|---|---|
| Earned autonomy runs something you did not want | Reversible actions only, capped, replayed first, demoted on one undo |
| A missed identifier leaves in an envelope | The gate rates what leaves; the leak test gates the feature; your decision |
| Guard is mistaken for a sandbox | Its limit is stated in its own help text and at every start |
| The ledger makes forgetting impossible | Salted commitments and tombstones; forget's tests stay in the gate |
| Night work drains the battery or slows the machine | AC and idle only; yields on input |
| "Unique" is claimed and turns out not to be | Checked against the market before any public claim |
