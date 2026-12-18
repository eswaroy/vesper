# Understanding, permission and memory: the running handover

The plan is `documents/understanding-permission-memory-plan.md` (the owner asked for it on
2026-12-17: commands said dynamically, "looks personal" refusals even with permission given, and
memory across models). This file is where each step's state is kept. Read the plan first, then
the newest section here.

**Decisions Q1 to Q8 (plan section 8) are unanswered.** Nothing that depends on one is built.
Step 1 depends on none: it only measures.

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
