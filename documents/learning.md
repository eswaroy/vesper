# W16: personal learning and practice

Started 2026-11-08 from merged W13 (`main` `a31ed6d`, PR #86). Branch `roadmap-w16-learning`, open as
[PR #87](https://github.com/eswaroy/vesper/pull/87). The owner asked for W16 directly after W13; its dependencies (W05, W07, W09, W10) are merged, so W14
and W15 stay next in the roadmap's order. Status: implemented and verified on synthetic evidence
and two live checks (the Docker sandbox, the free models). The owner merges.

**The owner's answers (2026-11-08):** all four topics: math for ML, Python and DSA coding, ML and
LLM concepts, and a language (Telugu first). Materials: both: the owner's own files and papers
when given, cited; generated otherwise, and said to be generated.

## 1. What changed for the person

- **Set a goal**: "I want to learn linear algebra, 2 hours a week", "start learning python at
  intermediate level", "set a learning goal: telugu, 30 minutes a day". The topic picks the
  track (math, code, concepts, language), the level and time are kept, a check-in every two
  weeks unless said.
- **Practise**: "quiz me on probability", "give me 3 python exercises", "practice telugu", "next
  question". Each question says where it came from: made by vesper's rules, vesper's reviewed
  bank (with its source), or **your own materials** (with the excerpt).
- **Answer**: "answer: 3/4", "answer 12: [1, 2, 3]", "my answer is ...", or "answer:" and code on
  the next lines. Feedback says the right answer, the worked solution, and the usual mistake when
  the rules know it; for code, the first failing test with its input, the expected answer and
  what your code returned.
- **See progress**: "how am I doing in python". Each skill's state names the answers it rests on.
- **Correct a mark**: "attempt 5 was right because 0.5 is 1/2". Kept beside the checker's.
- **Pace and level changes are proposed, never made**: "accept learning change 2" or "decline".
- **Plan and schedule**: "make a study plan for python"; "schedule my python practice every
  monday and thursday at 7pm" makes a repeating W07 commitment, so "plan my week" and booking
  work as for any commitment.
- **Learn from your own material**: "use D:\notes\algebra for my linear algebra learning", "add
  arXiv 1706.03762 to my transformers learning", then "explain eigenvalues from my learning
  materials": an explanation that cites your excerpts.
- **`vesper learn`**: the goals; `progress`, `history`, `correct`, `delete N` (asked first).

## 2. Practice, made by rules (`core/practice.py`, `core/banks/`)

**No model makes or marks practice** (the least powerful sufficient technology, and an answer is
learning history, which never reaches a hosted model).

| Track | Skills (beginner / intermediate / advanced) | Questions | Checked by |
|---|---|---|---|
| math | vectors, dot products, matrix products, power rule, probability, mean / matrix-vector, determinant, chain rule, expectation, Bayes, variance / eigenvalues, inverse, MSE gradient, binomial, softmax, entropy | generated from a seed (18 generators) | `core/numbers` (never `eval`), exactly, or within the places stated |
| code | lists, strings, dictionaries / two pointers, stacks, binary search, sorting / recursion, dynamic programming, graphs | 17 reviewed exercises, `banks/code.yaml` | hidden tests in the Docker sandbox only |
| concepts | learning basics, neural networks / training, transformers / LLM techniques | 18 cited questions, `banks/concepts.yaml`, plus definitions in the owner's materials | the rubric (section 3) |
| language | everyday words, numbers, greetings / questions, days and time / sentences | 50 Telugu entries, both directions, `banks/telugu.yaml` | the script or a listed romanisation; a sentence with the right words otherwise is partly right |

- **Math is right by construction, twice**: each generator states its answer, and `recompute`
  works it out again by a second path (Laplace expansion, the characteristic polynomial, the
  derivative's definition as an exact central difference). Every skill, every level, 25 seeds
  each, in the tests. Each question also knows its usual mistakes by value ("the exponent was not
  brought down", "that is P(positive | condition)"), so a wrong answer that is one of them is named.
- **Code**: an answer is parsed first (a syntax error or a missing function is said without
  running anything), then run by `core/practicerun.py` in the Docker sandbox (no network,
  read-only, capped, the guard on), two seconds a test. **Without Docker the answer is unchecked,
  never guessed**, and "check attempt N again" checks it later. Every reference solution passes
  its own tests (tested).
- **Concepts from the owner's own materials**: a sentence that defines a term ("Self-attention is
  a mechanism that ...") becomes "According to notes.md > Attention, what is self-attention?",
  with that definition as its rubric, cited. An excerpt that defines nothing makes no question.
- **The Telugu bank was written by the assistant from standard usage and has not been reviewed
  by a native speaker.** The owner's corrections are kept, and the bank is theirs to fix.

## 3. The rubric and its calibration (`practice.check_rubric`, `eval/golden/learning_rubrics*.yaml`)

An open answer makes a point when most of the point's own content words (the question's left out)
are the answer's, at least one of them a word no other point has, each half of a two-part point is
made, and no clause saying the point adds a negation. Enough points is right, some is partly
right, none is wrong. Partly right never counts as right for progress.

Calibrated against learner-style answers labelled by hand before each run (synthetic: written by
the assistant, so an upper bound):

| Slice | Agree | False credit | Missed credit | Status |
|---|---|---|---|---|
| v1 | 48/54 then | 1 (Adam: one sentence counted for two overlapping points) | 0 | seen: the overlapping-points rule went in because of it |
| v2 | 51/54 then | 1 (cross-entropy: half of a two-part point) | 0 | seen: the two-part and negation-scope rules went in because of it |
| **v3 (the measure)** | **50/54 (92.6%)** | **1** | **2** | fresh; 17 marked right, 16 of them labelled right |

The v3 false credit is half of the cross-entropy rubric's two-claim point ("high when the model is
confident and wrong"), and the two missed credits are the negation rule reading "without" and
"could not" as unsaying a point. **The marker was not changed after v3**: a further change needs
a v4 written first. `vesper eval --learning` exits 1 while false credit is above 0, so this
stays visible. What protects against a false mastery claim is section 4's rule: one false credit
cannot make a skill demonstrated on its own.

## 4. Progress from answers only (`core/progress.py`)

A skill's state is a rule over its **checked** answers, the owner's correction taking the
checker's place; unchecked answers and time spent count for nothing:

- **demonstrated**: the last 3 checked answers right, on at least 2 different questions;
- **mixed**: right and not-right answers among the last 5, never demonstrated (the roadmap's
  "conflicting evidence does not produce a false mastery claim");
- **struggling**: at least 3 checked and at most one right among the last 5;
- **practising** or **not started** otherwise.

Each state says the attempts it rests on and whether the owner corrected any. A level's
checkpoint is every skill demonstrated. **Proposals** (level up at the checkpoint; level down at
two right of the last six; a lighter pace after 14 days without practice) are kept, said, and
changed only by "accept learning change N". Practice goes to a skill whose latest answer was
wrong first, then the first not yet shown.

## 5. The one model step: explanations (`capabilities/models/explain.py`, prompt `learn-1`)

`learn.explain` = `learn.excerpts` (rules, this machine: the goal's excerpts nearest the
question by rare shared words) -> `model.explain_concept`. **The prompt holds the question, a
level word and the excerpts that may leave; never an answer, a mark, a correction or a
progress state** (tested on the model's real request, end to end). With excerpts, every sentence
must cite one and say what it says (`core/evidence.supports`, W10's rule), else it is dropped
and counted; with none, it is generated, cites nothing, and ends "Not from your materials:
written by a model from the question alone."

## 6. Privacy, retention, deletion

- `data/learning/learning.sqlite`, encrypted with the trace store's key whenever the trace store
  is. Goals, materials, excerpts, items, attempts (with the owner's correction kept beside the
  checker's verdict) and proposals.
- **Materials are read by the corpus's own readers and rules**: credential-named files, git-
  ignored ones, vesper's private folders, system folders and AppData are never read; the owner's
  corpus `never_index` and `local_only` entries hold. Each excerpt is classified by the egress
  gate, CRITICAL masked and keys redacted; one that is not NORMAL, or under a local-only source,
  never goes in a hosted prompt.
- A CRITICAL request ("answer: <a card number>") is refused before any handler (the capabilities'
  ceiling is HIGH); were one to reach the answer handler, it keeps the answer masked.
- **Learning history is kept until the owner deletes it**: `vesper learn delete N` (asked first)
  removes a goal and everything under it; `vesper forget` / `vesper purge` of a request remove
  what that request made (`safety/derived.py`: a goal with its history, else its questions,
  answers and materials). A scheduled practice is a commitment, removed as commitments are.
- The rows of a learning request in the trace store hold the words as typed, like any request;
  conversation memory passes a tool's turn to a model only as a content-free note.

## 7. Evidence

**Acceptance** (`vesper eval --learning`, `golden/learning.yaml` v1): **22 of 22**, through the
real request path in a scratch home with every socket refused, judged from outside vesper (the
store read with `sqlite3`, answers recomputed, the progress rule applied again, the scripted
model's requests read back). Practice matches goal, track and level on every track and level;
wrong answers get the right one (every math skill, 5 seeds each, and through the request path);
known mistakes named; a failing test shown; no sandbox is unchecked; a wrong Telugu word gets the
right one; a restated question earns nothing; progress names its attempts; unanswered practice is
not progress; a recent wrong answer is mixed and a correction is said; answers and private
material never reach the model; generated explanations say so and grounded ones cite; a change
waits for the owner; a schedule is a repeating commitment; forget removes the history; a card
number is never kept. Two deliberate breaks are each caught (`tests/test_eval_learning.py`).
Code answers here are run by the practice runner in-process, a stand-in for the container.

**Live, the Docker sandbox** (battery): 6 exercises, a reference solution and a wrong one each:
12 of 12 marked right; an answer reaching the network, writing outside its folder or starting a
program raised inside the container and was marked wrong, nothing written on the disk; an endless
loop stopped (7.6 s once the remaining tests are not run after one runs out of time; 11.5 s
before); a check p50 1.4-1.5 s.

**Live, the free models** (battery, synthetic notes, a scratch home): 5 explanations, all from
the notes and cited, 2 with unsupported sentences dropped; 0.7-11.5 s each (startup subtracted;
two at once, three near 11 s, a repair or the next rung).

**Measured** through the executor, handler and checks, 30 runs, battery: every `learn.*` TOOL
39-104 ms p50 (16-50 ms on AC); `learn.add_material` 97 ms for 10 small files.

**Golden v74**: 872/911, false dispatch 0.0%, 0 wrong (v73: 844/883; `lrn-01..20`,
`neg-365..372`, written before the run). One fix came from it: `learn.goal`'s trigger now matches
"studying" as its grammar does. **Replay of the owner's 30 days against `main`: 0 of 420
decisions change.** **Full suite on a frozen tree: 7,589 passed, 5 opt-in skips**, the source and
test hash the same before and after.

## 8. The owner's procedure

1. "I want to learn <topic>, <time> a week" for each of the four tracks you want.
2. "quiz me on <topic>", answer, and "how am I doing in <topic>" after a few.
3. For code answers, start Docker Desktop first (the sandbox image is built here).
4. Point it at your notes or a paper, then ask "explain X from my learning materials".
5. Review `src/vesper/core/banks/telugu.yaml`: correct anything as "attempt N was right because
   ..." when you meet it, and tell vesper what to change in the bank.
6. "schedule my <topic> practice every <days> at <time>" when the pace feels right.

## 9. Rollback

No migration: a new store (`data/learning/`) and new rows in the commitments store only when a
practice is scheduled. Rolling back the code leaves the store unread; delete `data/learning/` to
remove it, and stop any scheduled practice as a commitment first.

## 10. Limits

- **Every number is synthetic** except the two live checks; never the owner's answers.
- The rubric is lexical: it misses paraphrases far from the bank's words (missed credit) and can
  credit half of a two-claim point (section 3). The owner's correction is the remedy.
- Material questions need a sentence that defines a term; prose without one makes none.
- The Telugu bank is the assistant's, not yet a native speaker's; other languages have no bank.
- Spoken answers are read as typed words ("three quarters" is unchecked, not 3/4).
- Code checking needs Docker Desktop running and the sandbox image built.
- A code answer pasted on the page counts as pasted material, so by W02's rule for what a paste
  chooses the gate should ask once before it is checked (reasoned from that rule; not tried).
