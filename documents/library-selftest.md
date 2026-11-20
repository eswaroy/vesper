# The library's measured self-knowledge (signature capability S9)

Built 2026-11-20 on branch `sig-s9-selftest`. The plan is section S9 of
[signature-capabilities-plan.md](signature-capabilities-plan.md).

## What it gives the owner

For each book and paper in the knowledge library, a tested score of how well vesper can answer
from it, chapter by chapter:

> Linear Algebra > Chapter 7: 4 of 20 test questions answered; its equations did not parse (5 of 6).

The owner learns what vesper does not know before relying on it. An answer drawn from a flagged
chapter says so beneath the passages.

## How questions are made: by rule, never by a model

When a source is added (and again before a run, if a source has none), questions are made from
the stored text itself, so each answer is known.

| Kind | From | Question | Its answer |
|---|---|---|---|
| definition | "A matrix is defined as ...", "... is called orthogonal when ...", "... is known as an invertible matrix", "we define ...", "... refers to", a term the parser saw defined | "What is a matrix?" (a term with an article); "What does orthogonal mean?" (a bare term) | the defining sentence |
| result | a sentence opening "Theorem 2.1", "Lemma 3", "Equation 4", ... | "What does Theorem 2.1 say?" | that sentence |
| blank | a plain sentence of 8-35 words, no formula or digits | the sentence with its rarest word of seven letters or more hidden | the sentence |

- Pronouns are never a term ("It is defined as ..."). Sentences under six words make no
  definition or result question.
- At most 20 questions a chapter: definitions and results first (at most 12), and blanks fill the
  rest. They are chosen by a generator seeded with the source and chapter, so the same text
  always gives the same questions.
- A chapter is the first heading below the work's title. A book added as one file per chapter
  gets one chapter per source.

## How they are marked: the answer path, then a rule

Each question goes through the library's own path: `Library.find` (the same search an answer
uses: words, and meaning when the embedder is loaded), then `knowledge_answer.shown_passages`.
That is the very function `answer()` now calls to choose and cut the passages it shows.

**A question passes only when the shown passages hold the sentence it came from** (whitespace
and case folded). No model writes, answers or marks a question (tested: the provider call raises
during a whole run).

These questions are easier than the owner's, since their words are the book's own. **A low score
is a sure sign of trouble; a high one is not proof.** The page and the command say this every
time.

## Text health: what the score cannot see

A question made from damaged text still finds that damaged text. So the score alone does not see
a bad parse; only a broken index or missing passages lower it. Each chapter's stored text is
therefore also read by rule:

- **broken words**, as the share of letters in words a bad parse breaks:
  - one or two letters that are not a word ("de ned", from a lost ligature);
  - a word over 20 letters (a run of words with the spaces lost);
  - a word met once that splits into two words the chapter uses elsewhere ("variableis");
  - garbled characters;
- **formulas that did not parse:** a formula with a garbled character, unbalanced braces, or no
  maths in it.

Code spans, code chunks and formulas are not judged as words.

**A chapter is flagged when:**
- its broken-word share exceeds **8%** (at least 50 words judged);
- a third or more of its formulas did not parse (at least 3 formulas);
- under half of its questions were answered (at least 5 questions);
- fewer than 5 questions could be made from 300 words or more.

## Where it lives and what reaches it

- **Questions and scores** live in the library's own encrypted store:
  - `kb_tests`: the question, its answer and its last result;
  - `kb_test_scores`: each chapter's latest score and text health.
- **Removal:** two triggers remove them when a passage or a source is removed. So
  `vesper knowledge remove N`, and forget or purge of the request that added a source (through
  `remove_by_traces`), take them too (tested).
- **The night shift** runs them as the task `knowledge.selftest` (writes vesper's own store,
  daily, plugged in and idle, gives way like every task). It loads bge-small for the meaning
  search. Its counts go to the run's row; a flagged chapter makes the morning sentence say it
  found something.
- **`vesper knowledge selftest`** shows the scores; **`vesper knowledge selftest run`** runs them
  now and writes one content-free row (`knowledge.selftest`: sources, chapters, questions,
  answered, flagged).
- **An answer from the library** carries, beneath its passages, each flagged chapter it drew
  from, with its score (written answers only; at most two).

## On the page

The **Library** space (menu > Knowledge > Library) shows how well vesper answers from each
chapter:
- flagged chapters first, in the warn tone, each as the line above;
- the note that these questions are easier than real ones;
- the command to run them, to copy.

The menu line reads "no library yet", "not tested yet", "N chapters tested, none flagged" or
"K of N chapters flagged" (warn).

**The page never runs the questions** (tested: no `selftest.run(` in the server, views or
spaces).

## Evidence

Measured 2026-11-20, on battery (timings are upper bounds).

- **"Scores match a hand check on a sample": met, 30 of 30.**
  - Six of the repository's committed documents (ledger, canaries, night shift, autonomy,
    exposure, durable recovery) were put in a scratch library with the real bge-small embedder.
    That gave 117 questions, 111 answered.
  - I read what was shown for 20 sampled blank questions and for all 10 definition and result
    questions (the documents have few, so these came from the synthetic test book). I judged
    each by whether the question can be answered from that alone.
  - My reading agreed with the rule on all 30 (29 answered, 1 not). The one not answered showed
    the neighbouring "Rollback" paragraph, but not the sentence asked about.
- **"A deliberately damaged chapter is flagged": met.**
  - A three-chapter book with one chapter damaged as a bad PDF parse leaves it (ligatures lost,
    spaces run together): only that chapter is flagged ("its text looks damaged (29% of words
    broken)"), and the clean two are not.
  - The damaged chapter still answered its own 5 questions. That is why text health exists.
  - A chapter whose search index lost its rows scores 0 and is flagged; the others are not.
  - Formulas replaced by junk are counted as not parsed, 6 of 6.
- **The bar was set from clean text, not from the test.** Across all committed documents (654
  chapters of 50 words or more), the broken-word share was at most **5.4%** (median about
  0.25%). 0 of them would be flagged at 8%.
- **Cost:** 56 ms a question through find and show with bge-small (6.6 s for 117).
- **Tests:** `tests/test_library_selftest.py`, 19 tests, and the page's in
  `tests/test_ui_spaces.py`.
- **Mutation check:** eight rules were broken one at a time, and each made a test fail. The
  rules: the mark, text health, the caveat, the stop, the seeded choice, the source trigger, the
  pronoun rule, and formula parsing. The pronoun rule was caught only after its test was
  lengthened: the first sentences were too short to make a question at all.
- **No routing change:** golden v81 957/996 routing, 0 wrong (as on S4). Attack catalogue: 24
  attacks, 0 breached.
- **Page:** checked live in headless Chrome against a scratch home (laptop width and 390 px), with
  no console errors. The flagged chapter is first, in the warn tone.

**Limits, stated:**
- The broken-word rule knows no dictionary: it reads only what the chapter itself uses. A
  chapter damaged throughout, with every word broken the same way, can look whole.
- Scripts other than Latin were not measured.
- Definitions written other ways ("Let X denote ...", "X: a ...") make no definition question.

**Not checked live:** the owner's own library. A run there is the owner's command, or the night
shift's once they switch it on.
