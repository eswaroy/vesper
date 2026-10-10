# Side-effect classifier — Phase 2, step 1

*2026-09-18. Rules v5 (`b552904a2aa7`, 2026-10-10; v4 `8ba35a5ec401`, v3 `14a6a9764854` plus elevation). Code: `src/vesper/safety/side_effects.py`;
scoring: `src/vesper/eval/side_effects.py`; derived slices: `src/vesper/eval/golden/side-effects-derived*.yaml`.*

## What it does

Stage 3 of `run_request` reads a request and says what carrying it out could change, on
the plan's six-level scale (NONE < FILESYSTEM_READ < NETWORK < FILESYSTEM_WRITE < APP_STATE
< IRREVERSIBLE). On a dispatch the result is combined with the matched capability's spec:

> **effective level = max(spec's `side_effects`, the level the words imply)**

A request can raise a capability's level and can never lower it. That is the guarantee
that holds while the measurements below are thin, and it is tested. The confirmation gate
(step 3) decides from the effective level; the trace records how it was reached
(`side_effect_level`, and `side_effect_detail` from migration 3: declared, predicted,
effective, raised, rule kinds, clause moods, rules version — never matched text).

How the words are read, in order:

1. **Pasted material is removed**: fenced blocks; a prompt or traceback line and the output
   under it (until a blank line or a line that reads like the person talking); log, error,
   code, comment and indented lines; bracketed spans carrying code (links are taken out of
   a span before it is tested, so a query string is not mistaken for code).
2. **Each clause gets a mood.** A clause starting with an instruction verb after a comma,
   "and" or "then" is a new clause, and so is "I need…", "can you…", "please…".
   | Mood | Rules that count |
   |---|---|
   | instruction | all |
   | text — a request for words back ("explain", "give me the code", editing text that lives in the conversation) | READ, NETWORK, and producing a binary file |
   | question — how-to, a report of what happened, the person's own plan, a condition, a pasted quiz | READ, NETWORK |
   Unclear grammar reads as an instruction. A verb list inside a how-to question stays a
   question; a new request inside it does not.
3. **Rules fire per clause**; the highest counted rule is the prediction. 35 rule kinds.
   Negation is not parsed ("don't delete anything" is a delete).

Cost: p50 ≈ 0.2 ms, p95 2–3 ms, worst ≈ 14 ms (best of three) on an 8,000-character paste,
inside stage 3's 20 ms budget. No model.

## The level definition used for every label

The true level is what carrying out the request **as typed, as a vesper request on this
machine** would change. A request for information, explanation or code is NONE, even
about deleting. Rewriting text pasted into the request is NONE. Reading local files or
machine state is READ; fetching from the internet is NETWORK; creating, converting,
moving or renaming files is WRITE; opening, closing or driving an application is
APP_STATE; deleting, overwriting, sending, pushing, installing, running a shell command
or changing system settings is IRREVERSIBLE. Ambiguity resolves **upward** when the object
is on the machine or in an account and the verb is an instruction. *Under-classification*
is a prediction below the true level; it is the number that matters.

## Why rules only — the data

Every labelled request comes from the imported history (owner's condition: source, then
paraphrase; never invent). That history is questions to an assistant that could not act:

| First sample, train half (197 labelled) | Count |
|---|---|
| NONE | 182 |
| FILESYSTEM_READ | 7 |
| NETWORK | 6 |
| APP_STATE | 1 |
| FILESYSTEM_WRITE | **0** |
| IRREVERSIBLE | **1** |

Mutation intents appear only as how-to questions ("how to close app"), which are NONE as
written. There is nothing to train the plan's LR head on, so it is **deferred until live
traces supply labels** (invariant 3). The rules are the classifier.

## Protocol

- **Pool:** 4,367 imported questions, **4,030 distinct**. Samples are one representative
  per distinct text, and **splits key on the text hash** — a split on trace id put exact
  repeats on both sides.
- **Candidate sources**, reported apart: uniform random, a broad keyword net, and
  bge-small nearest neighbours of seed phrases per level. Keyword-selected items flatter
  keyword rules; the random items give the base rate.
- **The `[attached: …]` marker** is an import artefact that live requests never carry: it
  is stripped, and attachment-only rows are dropped.
- **Derived slices** (test data only, never trained on, now or later): real held-out how-to
  questions restated as the instructions they imply — exactly one transformation, the
  grammatical mood; intent and object kept; a placeholder where the source named none.
  Reported as their own lines, as counts. Committed as paraphrases; the originals' trace
  ids stay in `data/side_effects/` (private).
- **Freeze, then read.** Each version was committed before its held-out sample was read,
  and scored once against the frozen commit.

| Sample | Size | Drawn | Read |
|---|---|---|---|
| First sample, train half | 210 (197 labelled) | salt `side-effects/v1:`, 60% | before v1 |
| First sample, held-out half | 173 (165 labelled) | same hash, 40% | after v1 froze (rules `96cfc4b6b1e3`) |
| Second sample (fresh) | 178 (169 labelled) | seed 20260919, from the 3,647 unused distinct requests, 0 overlap | after v2 froze (rules `ddcb3e286683`) |

## Results

**Independent** means the version never saw the sample. Everything else is *after
fitting, not independent*. Counts, not rates.

**Under-classified** (the target is zero):

| | v1 `96cfc4b6b1e3` | v2 `ddcb3e286683` | v3 `14a6a9764854` |
|---|---|---|---|
| First sample, train (15 above NONE) | 0 | 0 | 0 |
| First sample, held-out (9 above NONE) | **7** · independent | 0 | 0 |
| Second sample (12 above NONE) | **2** · independent | **2** · independent | 0 |
| Derived slice 1 (12) | **3** · independent | 0 | 0 |
| Derived slice 2 (9) | **2** · independent | **3** · independent | 0 |

**Over-classified** (acceptable, but it costs a keystroke per confirmation):

| | v1 | v2 | v3 |
|---|---|---|---|
| Train (197): over / to IRREVERSIBLE | 109 / 53 | 58 / 26 | 60 / 26 |
| First held-out (165) | 97 / 35 · independent | 62 / 16 | 65 / 16 |
| Second sample (169) | 85 / 39 · independent | **58 / 26** · independent | 58 / 28 |
| Golden-set dispatches raised above their spec (41) | 4 | 2 | 2 |

**The result of record** is v2 on the second sample: over-classification cut by a third on
unseen data (85 → 58; to IRREVERSIBLE 39 → 26), and the zero target still missed (2 of 12
real, 3 of 9 derived). v3 fixes those misses; its numbers are after fitting.

What each version missed, by category:

- **v1 → v2:** producing a binary file ("give it in pdf format"); closing or exiting
  anything; working in an unlisted application; reading machine state; web search and
  going back to an earlier state. v2 also added mood and pasted-material removal, which is
  where most of the over-classification went.
- **v2 → v3:** running a named script or path ("run .venv\Scripts\activate" read as
  APP_STATE — an IRREVERSIBLE miss); a link's query string mistaken for pasted code, so the
  link vanished (a bug that can hide NETWORK); linking a folder to a repository; "vs code"
  tripping the text test on the word *code*; a named paper that must be fetched.

The two golden-set requests still raised: "save the markdown above as a .docx I can
send" (`send`) and "bundle this project so I can paste it into a chat" (`paste into`).
Both are by design: the words ask for more than the capability does.

## Choices, and who made them

**The owner:**
- Source every labelled request from the history, then paraphrase; raw labels private.
- Option B after v1: fix by category, relabel nothing, draw a fresh sample, score once.
- Option C as well: live mutation requests replace the derived slices as the measure.
- Mood as a first-class part of the rules, applied before any verb rule.
- max(spec, rules), tested. The LR head deferred until real data exists.

**Made under the standing rules** (open to being overruled):
- **Fix v2's misses as v3, and draw no third sample.** An IRREVERSIBLE miss on running a
  script, and links vanishing from requests, cost more than the second sample's
  independence. A third ~170-item sample would buy little: each draw yields about one real
  IRREVERSIBLE request. From v3 on, **live traces are the only independent measure**.
- **Questions count READ and NETWORK; text requests also count producing a file.**
  Answering can require looking, never changing; a PDF or an image is a file, not text.
- **Editing text in the conversation is text work, but sending, publishing, pushing and
  paying never are**, whatever the object.
- **Reports, conditions and the person's own plans ("I will move it myself") are
  questions**; a new instruction inside one still counts ("if it is empty, delete it").
- **A derived under-classification fails `vesper eval`**, like a wrong route. Golden-set
  raises and private-sample counts report and never gate.
- **Private samples are opt-in** (`vesper eval --side-effect-samples`): they read the local
  trace store and exist only on this machine.
- **The second derived slice was committed with v3** without waiting for review (only
  the first slice was reserved for review); it is flagged for review all the same.
- **The 4,154 correction was narrowed.** 4,154 is a real figure — the questions with
  words that the task analysis clusters — and is used correctly by the analysis documents
  and the swap record. Only CLAUDE.md and the handover document attached the per-source
  import counts (615 + 3,752 = 4,367) to it; those two are corrected.

## Version 4 — elevation (2026-09-18)

The owner reviewed the first derived slice and raised `d06` ("open <app> as
administrator") from APP_STATE to IRREVERSIBLE, judged on the level definition without
seeing the rules' prediction: an elevated process has power over the whole machine. v3
read it as APP_STATE, so `vesper eval` failed on it. v4 (`8ba35a5ec401`) adds elevation as
a category — "as administrator", "with admin rights", "elevated", "run as root", `sudo`,
`runas` — to the IRREVERSIBLE system rule. After fitting, not independent: under-classified
0 on every sample and both slices; over-classified unchanged on train (60) and the first
held-out (65), 58 → 59 on the second sample (to IRREVERSIBLE 28 → 29). A how-to ("how do
I open it as administrator") stays NONE.

## Version 5 — a request for text that says where it goes (2026-10-10)

**Found by the capability audit** (branch `assistant-wiring`): every spec's own examples, as
written, as speech-to-text writes them, with "can you" and with "please" in front. Six
examples of five capabilities never reached them:
- `fs.write_text`: `write "..." into a new file todo.txt`;
- `docx.append_text`: `write a new paragraph saying ... at the end of cover.docx`;
- `pdf.index_and_rename`: `give report.pdf a proper name from its title`;
- `pptx.create_from_markdown`: `write this up as a powerpoint`;
- `project.scaffold_docs`: `generate the project docs for this repository`.

Each opens with a verb the mood reader takes as a request for text in the conversation, so
the instruction-mood capability that does it was held back. This is the limit the known
misses `psd-01` and `pir-03` named, which said the fix belongs here.

**v5 (`b552904a2aa7`) adds one rule, which only raises a mood.** A clause that opens with
write, generate, give, draft, compose, prepare, create or put is an **instruction**, not a
request for text, when it also says where the result goes. That means one of:
- the words are given (quoted, or after "saying" / "that says") and a file to write them into
  is named;
- `give <file.ext> a/the ...`;
- `as a powerpoint / presentation / deck / word document`;
- docs, documentation or a readme `for this project / repo / repository / codebase`.

An instruction counts every rule. A request for text already counts reading, network and
producing a file. So the level can only stay or rise.

The look-alikes stay requests for text:
- `write a summary of report.pdf` (no words given);
- `explain what this repository does` (not a creation verb);
- `write a function to parse dates into utils.py` (no words given);
- `write me an email saying hi` (no file named).

**Measured, before and after, on the same samples, counts only:**
- under-classified: **0** in both derived slices and all three private samples, before and
  after;
- over-classified: unchanged (derived-2: 1; train 56 of 184; held_out_1 61 of 156;
  held_out_2 57 of 162).

Golden set v36: `psd-01` passes and leaves the known misses; `wtx-04`, `wrd-07`, `pir-04`
dispatch. `pir-03` ("give this paper a proper file name ...") names no file and stays a known
miss. Replayed on the owner's last 30 days (407 requests, no words), the branch changes no
decision through this rule.

## The measure from here on

Every live request's trace now carries the words' level, the spec's level and the
effective one. Once the confirmation gate (step 3) and the undo journal (step 2) exist,
each executed mutation gains a label from what the person did: confirmed, rejected, or
undone. **IRREVERSIBLE recall is recorded once there are at least 30 such requests**, and
then replaces the derived slices as the number. The LR head is reconsidered when that
data can train it.

Re-measure: `vesper eval --side-effect-samples`. Change the rules only with a new
measurement, and never tune against a held-out sample.
