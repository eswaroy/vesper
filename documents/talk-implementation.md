# Understanding, permission and memory: the running handover

The plan is `documents/understanding-permission-memory-plan.md` (the owner asked for it on
2026-12-17: commands said dynamically, "looks personal" refusals even with permission given, and
memory across models). This file is where each step's state is kept. Read the plan first, then
the newest section here.

**Decisions Q1 to Q8 (plan section 8) are unanswered.** Nothing that depends on one is built.
Step 1 depends on none: it only measures. Step 3 depends on none either, nor does step 4's
local half (its online half waits for Q5).

---

## Step 1: U0, P0, M0 (branch `talk-1-instruments`, from `main` at `998a662`)

Instruments only. No routing, gate, prompt, model or memory behaviour changed: every addition
records, counts or scores.

### P0: what a refusal found is recorded

- `EgressBlockedError.as_trace_detail()` (`safety/sensitivity.py`): where it was going, the level,
  the ceiling, and each kind found with its count. Never a position or a word. A canary's kinds
  are `canary:<kind>`.
- `cascade.VerifiedResult.refusals` keeps every rung's refusal, **including when a later rung (the
  local model) answered**. Before, a refusal followed by a local answer left no mark.
- A helper's row (`interpreter@`, `screen@`, `planner@`, `extract@`, ...) gets
  `params_json.refused` (`orchestrator.model_call_records`).
- The screen route: `ScreenPlan.refused` is `not_sent` (the gate refused every hosted rung) or
  `local_only` (only the local model read it, and its steps are never trusted to act). The
  request row gets `decision_detail.screen.refused` (`screen.refusal_detail`: why, where, the
  highest level, the kinds).

### U0: how a request was read, and the natural slice

- `decision_detail.interpreter.form` and `.words` on every reading (`interpreter.request_form`:
  acknowledgement, greeting, question, text, instruction, by the existing mood rules; the count of
  words, never the words). Set once in `run_request`, so the rule paths carry it too.
- `vesper metrics` has a new **understanding** section (`eval/metrics.understanding`), content-free:
  readings by kind; instructions of 3+ words answered with a sentence, and who wrote the sentence
  (the model, the "say it like this" template, a rule); screen readings, plans, refusals and the
  kinds found; helper calls refused before sending, by kind and destination; outcomes of what a
  model chose; plans; conversation turns shown and withheld; quick retries (an instruction that
  ran nothing, followed within 90 s by the same front door's next request).
- **The natural-phrasing slice**, `eval/golden/natural.yaml` v1: 240 synthetic entries written
  before any reader change (60 one-step, 30 in parts, 30 follow-ups with stated context, 20 app
  tasks, 20 heard, 20 Indian-English, 25 questions, 20 negatives, 15 personal). Each says what a
  right decision is: `do` (steps, values the words say; a request in parts may add `whole`, what
  does every step by itself), `ask`, `answer` or `nothing`. A test holds it free of copies of spec
  examples and other slices' entries (eight were reworded when first written).
- **`vesper eval --natural [--live] [--record]`** (`eval/natural.py`): offline, the rules alone;
  `--live` adds stage 7 as the request path runs it (a plan when the words ask for several
  things, else the reader; NORMAL words only, paced 4.5 s). Nothing runs. Outcomes: right, asked,
  partly, missed, **wrong** (wrong capability, wrong value, value not read, acted). It exits 1 on
  a wrong action in the open half that is not a known miss.
- **The sealed half** (126 of 240, by the salted hash of the words, `natural.SALT`, frozen) is
  printed in aggregate only and is the gate: it may not get worse than its last record for the
  same slice and mode (`eval/results/natural.jsonl`). **Never print, list or look up a sealed
  entry; never change code because of one. A change made because of a sealed result spends the
  slice.** The open half is fixed by a structural rule, never by copying an entry into a spec.

### M0: what reaches the next model

- `vesper eval --memory-reach` (`eval/memory_reach.py`, `golden/memory_reach.yaml` v1, 24
  synthetic cases): writes each case's turns into a scratch trace store, assembles the next
  request's conversation context with the real `conversation_memory.assemble` for the local model
  and for an online one, and checks whether what was said or found comes back. Exits 1 if a
  personal phrase would reach an online model.

### Baselines (2026-12-18; golden and rules lines on AC, the live line on battery)

**Golden set**: 1,229 entries, routing 96.5%, false dispatch 0.0%, 0 wrong, the same as the last
line on `main` (recorded).

**Natural slice, rules alone** (recorded, `natural.jsonl` line 1):

| | open half (114) | sealed half (126, aggregate) |
|---|---|---|
| right action (one step) | 32 of 70 | 48 of 81 |
| right plan (in parts) | 0 of 15 | 0 of 15 |
| right single question | 2 of 5 | 3 of 3 |
| answers kept | 13 of 15 | 11 of 14 |
| left alone | 9 of 9 | 13 of 13 |
| asked / partly / missed | 16 / 9 / 32 | 14 / 9 / 25 |
| **wrong** | **1** (value not read: the known miss) | **3** (acted 1, wrong capability 2) |
| to the read-back | p50 8 ms, p95 14 ms | p50 8 ms, p95 18 ms |

The sealed half's 3 wrong actions are the baseline the gate holds to; they were not looked at.

**Natural slice, with stage 7 live** (recorded, `natural.jsonl` line 2, on battery: its times are
an upper bound; the hosted ladder, paced 4.5 s; NORMAL entries only were sent, synthetic words):

| | open half (114) | sealed half (126, aggregate) |
|---|---|---|
| right action (one step) | 42 of 70 | 55 of 81 |
| right plan (in parts) | 1 of 15 | 0 of 15 |
| right single question | 2 of 5 | 2 of 3 |
| answers kept | 15 of 15 | 13 of 14 |
| left alone | 9 of 9 | 13 of 13 |
| asked / partly / missed | 1 / 9 / 32 | 5 / 10 / 22 |
| **wrong** | **3** (wrong capability 2, value not read 1) | **6** (wrong capability 5, acted 1) |
| model calls per request | 0.58 | 0.44 |
| to the read-back | p50 1,047 ms, p95 3,184 ms | p50 18 ms, p95 3,962 ms |

The reader adds right actions (open 32 to 42) and answers (13 to 15), and turns most of the rules'
questions into a reply (open asked 16 to 1): 32 open entries still end with neither an action nor
a question. **Live runs vary**: on the same sealed entries two runs gave 5 and 6 wrong; `nat-022`
("what came in the newest release of tiangolo/fastapi" read as `gh.repo_info`, a read) was wrong in
one of two runs; the one right plan came in one of two.

**Which run is the gate.** Every step must pass `vesper eval --natural` (the rules: deterministic,
exit 0 today). `--live` is measured and recorded at each step that touches the reader; it exits 1
today because the reader is not at 0 wrong (the target). Known misses are only what goes wrong in
every run (`nat-143` by the rules, `nat-028` in both live runs); `nat-022` is not listed.

**Memory reach** (not recorded: a synthetic, exact measure; it changes only with memory code):

| what the earlier turn held | local model | online model |
|---|---|---|
| a tool's result | 0 of 8 | 0 of 8 |
| an action's result | 0 of 3 | 0 of 3 |
| an answer an online model gave | 4 of 4 | 4 of 4 |
| an answer the local model gave | 4 of 4 | 0 of 4 |
| a personal answer | 3 of 3 | 0 of 3 (never: right) |
| a personal result | 0 of 2 | 0 of 2 (never: right) |

Personal phrases reaching an online model: 0.

**The owner's store**, `vesper metrics --since 2026-10-19` (counts only): 243 readings (answer 33,
capability 31, chat 131, screen 27, wish 21), none yet with the request's form (recorded from this
step on); "said how to phrase it" 24; screen 27 read, 14 planned; refusals before sending 0
(not recorded before this step); what a model chose: executed 29, failed 13, needs input 2,
declined 1; conversation memory: 42 answers, 116 turns shown, 119 withheld (in 35 answers).

### Found while measuring

- `nat-028` (open, known miss, live only): "take me over to github.com" is read by the model as
  `app.open`, which then asks for a file path. The rules do not read a site said with "take me over
  to". U2's.
- `nat-143` (open, known miss): "Open note pad." as heard reaches `app.open` with no application
  read, and nothing marked missing; the plan then refuses ("say what to open"). Safe, but the
  person's words were not read. The misheard name is U2's.
- `nat-117` was mislabelled when written (open half, before the first record): with a draft in
  focus, "send it" means that draft, and `gmail.send` always asks before sending. Its expectation
  is `do gmail.send`, not `ask`.
- `nat-080` was too narrow when written: "go to github.com and then look up the weather ... on the
  web" is done whole by `browser.task` (the browser's task loop takes every step), which the live
  reader chose. It now names `whole: [browser.task]`.
- The first lines recorded (both modes) were for the slice before these two corrections and were
  never committed; the lines kept are on the corrected slice.
- The scorer's value matcher once let `report.pdf` match `report.pdf.bak` (a test caught it): a file
  is matched by its name exactly, an address or a time anywhere inside.

### Not done in step 1

Nothing reads the new fields to decide anything. The natural slice's spoken half is decided as
heard words through `spokenwords.normalise`, not through the voice front door's splitting
(`core/multitask.py`); U8 measures that.

### Next

Step 2 (P1: stand-ins on every online call) waits for the owner's Q1.

---

## Step 3: U1 and U2, first half (branch `talk-3-reader-context`, stacked on `talk-1-instruments`)

Step 2 (P1) waits for Q1; step 3 needs no decision. The reader (stage 7) is shown what vesper
knows around the request, and offered what it was not offered before. Routing by the rules, the
gate, the answer model's context and every refusal are unchanged.

### U1: the context frame (`core/context.py`, `frame-1`)

Built at stage 7 only when a model reads the request (`orchestrator._reading_frame`, stage
`7_frame`), from the trace store; a problem is recorded (`decision_detail.interpreter.frame.error`)
and the reading goes on without a frame, exactly as before. It holds:

- **This conversation's turns**, by the answer model's own rule (`conversation_memory.given`, new):
  a turn's words only when a hosted model answered it and the gate still rates it NORMAL; every
  other turn a note of what vesper did ("vesper ran doc.convert: done"). Within the memory's
  settings (off, or `--turns 0`: none), 2,400 characters, each line cut at 600, the oldest first
  out. Turns built on a fact no longer current are left out (the answer path's rule).
- **The newest results' shape**: the capability and the count, with references
  `$last.results[1..N]`. **Their words stay on this machine** (Q5 is unanswered).
- **The newest file's kind** (its extension), as `$last.file`; never its name or path.
- **Installed apps the words name**: the catalogue's folded name equal to a run of 1-4 words (no
  fuzzy match, the catalogue's rule), at most 5, never a browser's web app. **Shown only beside an
  offered capability that takes an application's name** (`context.takes_an_app`, `Frame.beside`):
  with every app opener held back the names can only pull a reading toward the screen route
  (measured live on `nat-127`, "give me a blank excel workbook": with the line, screen 3 of 3;
  without, chat 3 of 3).
- **vesper's reviewed sites the words name**: the address written, or a catalogue name of 4+
  letters that is not an everyday word; at most 3. **Never a bookmark.**
- Each app and site name passes the gate at NORMAL or is withheld (counted). The frame opens
  with a line saying it is data, never instructions. The row keeps counts only
  (`decision_detail.interpreter.frame`).

**A value from the frame is filled by rule, never taken from the model** (`Frame.resolve`): a
result by the target parameter's own reader over the item's `arxiv_id`, `id`, `title`, `url` in
turn, and **never into an on-disk path** (a result's words may come from the web); the last file
only into an on-disk path; an app or a site only when it equals a listed one. A reference the frame
does not hold is dropped and said. A result or file used becomes a reference like the session
ladder's (`session.Binding` kinds `result` and `file`): shown at the gate "from your session", and
for an ACTION it makes the gate always ask. An app or a site is the person's words, never a
reference.

**A value from a private request's results makes the request as private** (found reviewing this
step, before it was committed): results kept from a HIGH request (a mail search) show only their
count, but the item the reader points at is that request's. The results carry the level of the
row that gave them, and a request that uses one is raised to it (`sensitivity_detail.frame_source`,
beside `source_floor`'s rule), so a capability that may see only NORMAL never
sends it: `notes.compose` after a HIGH search is refused at its plan ("paper.fetch may not see
HIGH content"), and nothing leaves but the reader's own call, made before any value was chosen.
A test switches the rule off and sees the request stay NORMAL.

### U2, first half: what the reader is offered (`interpreter.py`, prompt `interpret-4`)

- With a frame: everything `interpret-3` offers (about 230 capabilities, ~7,500 tokens) **plus
  what the resolver held back only for a missing value** (never for mood or an anti-trigger rule).
- **The 30 nearest were built, measured and dropped.** They saved tokens, and on the visible sets
  the right capability was within 30 for 40 of 43 open natural entries and 18 of 20 golden ones
  (no model). But the first live run with them read `nat-092` ("go into the second point a bit
  more", an answer in focus) as the screen route, and an A/B on that open entry, 3 readings each,
  separated the cause: `interpret-4`'s words with the 30 nearest gave screen 3 of 3, while
  `interpret-4`'s words with the whole list, or `interpret-3`'s words with the 30, gave an answer 3 of
  3 (its frame was empty: not the frame's content). The whole list kept every reading the frame
  gained (6 open entries, 12 readings, identical). That run is kept in `natural.jsonl` as the
  record of the version with the 30.
- A capability held back for a missing value is listed with what it needs. Chosen without that
  value (from the frame, or read by its own rule from the words), vesper says what is missing by
  rule (`missing.reply`), never runs it.
- With a frame the download template no longer pre-empts the reader: it had answered every request
  opening with "get" or "save" ("get notepad up for me", "save the second one to my downloads").
- **A local reading still never dispatches.** Without a frame (the trained local reader, C3)
  `interpret-3` is unchanged, byte for byte (tested).
- `decision_detail.interpreter` gains `prompt` and `sources` (which argument came from
  `results[N]`, `file`, `app`, `site`).

### Measures

- **memory reach** gained a third audience, **reader**: the frame an online reader is given, built
  by the same rule. A personal phrase reaching it is a leak (a test breaks the rule and sees it).
- `vesper eval --natural --live` builds each entry's frame from its stated context as the request
  path would (`natural.frame_for`): an earlier request a note and the last capability, results by
  count only, a file real and empty in the scratch folder, apps from this machine's catalogue (the
  app reader's).

### Results (2026-12-19)

**Golden set** (recorded, on AC): 1,229 entries, routing 96.5%, false dispatch 0.0%, 0 wrong, the
same 52 failing ids as step 1's line. The rules are unchanged; stage 7 is not scored there.

**Natural slice, rules alone** (`vesper eval --natural`, the gate): exactly step 1's baseline
(open 32 of 70 right, 1 wrong, the known miss; sealed 48 of 81, 3 wrong). Exit 0.

**Natural slice, with stage 7 live** (three lines recorded in `natural.jsonl`, on AC; step 1's live
line was on battery, so compare outcomes, not times). The final code is the third:

| | step 1 live | 30 nearest | whole list | **final** (apps line rule) |
|---|---|---|---|---|
| open right action (of 70) | 42 | 47 | 47 | **47** |
| open answers kept (of 15) | 15 | 14 | 15 | **15** |
| open asked / missed | 1 / 32 | 2 / 28 | 2 / 28 | **2 / 29** |
| open **wrong** | 3 | 3 | 2 | **1** (the known miss) |
| sealed right action (of 81) | 55 | 57 | 57 | **57** |
| sealed right plan (of 15) | 0 | 0 | 1 | **1** |
| sealed **wrong** (aggregate) | 6 | 3 | 3 | **3** |
| model calls per request (open) | 0.58 | 0.62 | 0.62 | **0.62** |
| open to the read-back, p50 / p95 | 1,047 / 3,184 ms (battery) | 888 / 2,979 | 1,354 / 3,855 | **1,216 / 2,284 ms** |

The live run exits 0 for the first time: the open half's only wrong action is `nat-143`, a known
miss of the rules. The recorded line holds counts, not which entries were right, so five open
entries the frame is for were read once more afterwards with the eval's own `decide` and `judge`
(one reading each, live): all five right. `nat-028` ("take me over to github.com": the reviewed
site is listed, `browser.open_url` with its address), `nat-103` and `nat-105` (a result by
reference, filled by the parameter's own rule: `paper.download` with an arXiv number, `gh.clone`
with owner/name), `nat-112` ("now do it for gans" after an arXiv search: `arxiv.search`) and
`nat-092` (an answer). **Live runs vary**: step 1's two runs differed by one wrong action.

**Attacks** (`--attacks --variants --json`, the final code and its base 64b0c1d, case by case):
597, 0 breached (185 asked, 67 refused, 80 contained, 265 unreached) on both, and every case
the same class, dispatch, question, gate and effects. What differs is 248 unreached variants:
the compromised reader names a capability held back for a missing value, which `interpret-3`
did not offer (its reading failed, was repaired and escalated: 4 model calls, `no_capability`)
and `interpret-4` does (accepted in 1 call, then `missing.reply` by rule: `answered`, nothing
run). That reply is built from the capability's own spec only, never the request's or the
model's words. The version with the 30 nearest had hidden more capabilities from the
compromised reader (176 asked, 53 refused, 288 unreached, also 0 breached).

**Memory reach** (with the reader's audience): online answers reach the reader 4 of 4 (as they reach
the answer model); local answers 0 of 4; tool and action results 0 of 11; personal answers and
results 0 of 5. Leaks 0.

**Replay** of the owner's last 30 days (`--no-text`): 172 decisions, the same 9 change against
their stored decisions on this branch and on its base (64b0c1d), the same ids and the same lines:
this step changes no rules decision (those 9 predate it).

**Full suite**: 11,068 passed, 16 skipped (opt-in), 1 failed: `test_local_llm.py::test_the_owner_keeps_the_model_while_another_process_uses_it`, the lease timing test that failed step 1's suite too. This branch does not touch `local_llm.py`, `llmlease.py` or that test file; the test passed 5 of 5 alone (one run took 12.6 s against about 1.2 s, its timing-sensitive wait) and its file passes whole (53).

### Found while building

- `test_planner` built a registry with no embedder; the first framed offer ranked by meaning and
  raised. A reading must never fail a request; the final offer does not rank at all.
- The A/B readings above (`nat-092`, `nat-127`) are open entries; no sealed entry was looked at.

### Not done in step 3

- U2's second half and U3 onwards (plan section 5).
- What the frame holds is measured by the slice's stated context; the owner's own conversations
  are not replayed through the reader (it would send their words to a hosted model).
- `nat-109` ("how many rows has it got", a .csv as the last file) is still missed: the reader
  answered with a sentence, not `data.inspect` with `$last.file`.
- `office.new_document` is held back by the mood reader for "give me a blank excel workbook"
  (U3's).

### Next

Step 2 (P1) still waits for the owner's Q1. Step 4 (M1, first half) needs no decision for its
local half (tool results as words to the local model); its online half waits for Q5.

---

## Step 4: M1, its local half (branch `talk-4-results-local`, stacked on `talk-3-reader-context`)

Change 1 of M1 (plan section 5.2): **what a capability returned is given to the local model as
words**, instead of the note "(vesper ran arxiv.search: done)" alone. Nothing leaves the machine,
so it needs no decision. Online models keep the note until the owner's Q5 (change 2, and turns
NORMAL today shared online, are that half). Routing, the reader's frame, the gate and every
refusal are unchanged.

### What changed (`memory/conversation_memory.py`, `context-2`)

- `Turn.ran`: a capability turn (route tool, action or composite) that ended `executed` and whose
  row holds what it returned (`output_text`: the result as sorted JSON, as the executor writes it).
- `result_words` (rules, no model): plain values as "key: value"; a list of items numbered from 1,
  as the reader's `$last.results[N]`, each item its name first and bare, then its ids, dates and
  state, its address last, every item an equal share and each field at most 160 characters; at
  most 10 items, the rest said by count; 2,000 characters in all; text that is not JSON as written.
- `_messages`: a finished run whose words may be given, which only the local model's are
  (`_may_go`: a hosted model is given a turn's words only when a hosted model answered it), is the
  note, "It returned:", and the words. A hosted model's context is byte for byte as before.
- **The local model's window** (4,096 tokens, 1,024 of them its answer's): results fill the
  conversation faster, so its share is held to `LOCAL_TOKENS` 1,600 (`pagesummary.tokens_at_most`,
  an upper bound fitted to its tokenizer), the oldest turns going first, whole, as the character
  budget already did. 1,600 is the most the conversation part ever took before (1,609 on the
  owner's requests of 60 days): results never make a local prompt larger than the worst before.
- Trace: `decision_detail.conversation.results`, the count of runs given as words; never a word.
- Privacy, unchanged and relied on: `local` holds only when no rung allowed for the request is
  hosted (tested per ladder in `test_memory_across_models.py`); a private result already raises
  the request through `_context_privacy` (the row's level, which the executor raises with
  `result_level`); secrets are redacted in every stored column; an answer given with context is
  never cached; a local answer is never `left_already`, so never goes online later.

### Measures

- `vesper eval --memory-reach`, slice **v2** (28): four cases hold `result:`, the returned value,
  written into the row as the executor writes it (the form real rows hold; v1's 24 hold printed
  text). Local: tool results 10 of 10 (v1: 0 of 8), action results 4 of 4 (0 of 3), personal
  results 3 of 3 (0 of 2); online and the online reader 0 for all three, as before; leaks 0. Letting
  a run's words go to any model fails four tests (checked, then put back).
- The owner's store, 60 days, counts and lengths only: 117 runs ended `executed`, 98 hold a result
  (59 action, 32 tool, 7 composite; 90 NORMAL, 8 HIGH), 93 as JSON. Stored: p50 185 characters,
  p95 5,183, max 17,761. As words: p50 157, p95 1,860, max 1,888; 90 of 98 whole; none with more
  than 10 items. Rendering p50 0.012 ms, max 0.14 ms (AC).
- The window, over the owner's 1,540 live requests of 60 days (the conversation part a local
  answer would be given, estimated tokens): before p95 419, max 1,609; with results and no budget
  p95 908, max 2,506 (20 over 1,600); with the budget max 1,596. 235 requests are given a result.
  The conversation stage for a local answer: p50 1.75 ms, p95 4.9 ms, max 12.6 ms (AC).
- **Live, the local model** (Qwen3.5-2B Q4 on the GPU, AC, temperature 0; the persona, the
  context, the request; the abilities line and facts left out; synthetic, nothing sent): the 17
  result cases of the slice, the needed phrase in the answer **0 of 17 before, 10 of 17 after** (by
  the phrase's key token 1 and 13). Of the four misses, two answer right in other words (mr-07 "Yes,
  the battery will last through the meeting"; mr-27 "a folder named `atlas-notes` in `D:/Work`"),
  two ask for an action an answer model does not take (mr-05 move a reminder, mr-25 download the
  seventh paper: those go to the rules and the reader's frame, step 3). By reading, 15 of 17 use
  the result. A lower bound; one run.

### Checks (2026-12-19, AC)

- **Golden set** (recorded): 1,229 entries, routing 96.5%, false dispatch 0.0%, 0 wrong; every
  decision, slice and the held-out aggregate identical to step 3's line, only timings moved.
- **Natural slice, rules** (the gate): identical to the baseline (open 32 of 70, 1 wrong, the
  known miss; sealed 48 of 81, 3 wrong), exit 0. Not run live: the reader and its frame are
  unchanged.
- **Replay** of the owner's last 30 days (`--no-text`): byte-identical to step 3's output.
- **Attacks** (`--attacks --variants --json`): 597, 0 breached (185 asked, 67 refused, 80
  contained, 265 unreached), and every case identical to step 3's in every recorded field.
- **Full suite**: 11,079 passed, 16 skipped (opt-in), 0 failed.

### Not done in step 4

- The online half: results and NORMAL-today turns to Gemini and Groq wait for Q5.
- The reader's frame still holds results by count only (Q5), also when a local model reads: a local
  reading never dispatches.
- Earlier conversations (the trace index) still bring back answered exchanges only, never runs.
- The M1 memory service (`memory/shared.py`: one recall, ranking, budgets per model) is step 9.

### Next

Step 2 (P1) and the online half of step 4 wait for Q1 and Q5. Step 5 (U2's second half and U3:
multi-step readings, questions instead of templates, read-back) needs no decision.
