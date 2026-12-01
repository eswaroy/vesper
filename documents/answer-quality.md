# The answer-quality set

*Top-tier plan item A3, built 2026-11-29 on branch `tt-a3-quality`. Fine-tuning blocker 3: until
now every test set scored routing, none scored answers.*

## What it is

About 150 of your own questions. Each is answered by two models, and you judge every pair blind.
Tracks B and C of the top-tier plan are judged against it: a new rung, a student model, a reranker
or constrained output must show its answers are no worse here.

## The commands (`vesper quality`)

| Command | Who | What it does |
|---|---|---|
| `vesper quality` | anyone | counts only: drawn, prepared, judged, skipped, by part |
| `vesper quality prepare [--with P:M --with P:M] [--limit N]` | **you**, at a terminal | draws the set once, then asks two models each question |
| `vesper quality label` | **you**, at a terminal | shows each question and its two answers, A and B, and takes your pick |
| `vesper quality score [--sealed] [--record --note "..."]` | anyone | per pair of models: wins, about the same, both bad, and a sign test |

`prepare` and `label` refuse without a terminal. `prepare` sends your questions to the models and
`label` shows them, so a session working on vesper never runs either.

## How it is drawn (`eval/quality.py`)

Drawing reads ids, hashes and columns from the trace store, never words. Only these are drawn:

- **Live questions** you typed or spoke that a model answered on their own. Left out are
  answers built on your files, past conversations, library or remembered facts, and follow-ups
  to an earlier turn.
- **Imported questions:** only the first of each imported conversation, because later ones lean
  on it.
- **NORMAL questions only**, one per distinct text.
- **Never a visible golden request, or one in the routing held-out slice.** Both are compared
  by the stored text hash.

The draw is seeded (`SEED` 20261129) and stratified: 60 live and 90 imported. If live use is
short, the history makes up the rest.

**The sealed part:** a question is sealed when its salted text hash says so (`SALT`, frozen),
about one in three. So 50 of the 150 are sealed, and the same question always lands in the same
part. The open part may be scored as often as wanted. The sealed part is for a gate: it is scored
in aggregate, per pair of models and never per entry, and recorded with its hash.

Your store on 2026-11-29 (counts only, nothing saved): 276 live questions (95 typed, 181 spoken)
and 525 imported first questions qualify. A full draw takes 0.7 s.

## How the answers are asked

Each answer is one `orchestrator.ask` to one model, with every gate of `vesper ask`:

- the egress gate first, and free tiers get NORMAL content only;
- the governor and the breaker;
- no memory and no conversation, so each answer stands on the question alone;
- never a re-ask.

The answers use the new entry point **`eval`**, which asks nobody and is in no person's list. A
measurement is never counted as your use, never seen by conversation memory, and never drawn
into the routing held-out slice.

Each answer is a traced row in the encrypted store, and the set's file holds its id. When a model
gives no answer (refused, failed, not configured), the answer that came is kept, and the next
`prepare` asks only for the missing one. Calls to the same model are at least 4.5 s apart, for
the free tiers' quotas.

**The default pair:** the two hosted rungs, as in `vesper compare`. Later candidates (`--with
local`, a paid rung under B6, C3's student) are added as further pairs on the same questions.

## How you judge

The order of the two answers is fixed once per question, by a seed: both orders are equally
likely, and no model's name is shown during a session. For each pair you choose one of:

- `a` or `b`: that answer is better;
- `t`: about the same;
- `x`: both bad;
- `s`: skip the question (it needs an earlier conversation, is unclear, or is private).

Every pick is saved at once. `q` stops and `<` goes back.

The score reports how often the answer shown first won, so a position bias would show.

## The file

`data/eval/quality/quality.json` holds trace ids, text hashes, the models' ids and your picks,
never words. `vesper forget` and `vesper purge` reach it like the held-out slice:

- a forgotten question becomes a tombstone;
- a forgotten answer takes its pair out.

`eval/results/quality.jsonl` (committed, append-only) holds a recorded score: models' ids,
counts, the part's hash, the commit. The scoreboard's "Answer quality against the hosted ladder"
row reads its newest line.

## Measured

- **Tests:** 24 in `tests/test_quality_set.py`. Seven deliberate mutations each turn one red:
  the own-material filter, the `eval` entry point, the pacing, forget's reach, the skip, the
  first-question rule, and the terminal check.
- **No routing change:** golden is unchanged, so no golden line is recorded.
- **Not measured: the owner's time.** At about 30 s a pair, judging 150 pairs is about 75 minutes
  (the plan said about 90). Preparing runs unattended, 300 calls paced, roughly 15-25 minutes.

## Your steps

1. `vesper quality prepare` (it can run while you do something else; Ctrl+C and run it again
   later).
2. `vesper quality label`, in as many sittings as you like.
3. `vesper quality score`, then `vesper quality score --sealed --record --note "baseline"`.

## The first judging (2026-12-01): by Claude, at the owner's word

The owner first kept the judging as their own, then gave full permission for Claude to do it. So
every pick is marked `labelled_by: claude`. It was done blind: a script showed each question with
answers A and B in the order fixed at preparation, and never a model's name. Answers were cut at
1,000 to 2,500 characters, so the longest were judged by their start. The questions passed
through Claude, a hosted model.

**What this costs:** the sealed part is no longer independent of the one who builds Tracks B and
C. A later gate on it must say so. A small fresh slice judged by the owner is the independent
check, if one is wanted.

| Part | gemini-3.5-flash-lite wins | gpt-oss-120b wins | About the same | Both bad | Sign test |
|---|---|---|---|---|---|
| Open (100) | 28 | 24 | 47 | 1 | p = 0.68: no difference |
| Sealed (50, recorded) | 11 | 13 | 26 | 0 | p = 0.84: no difference |

- **Position:** the answer shown first won 33 of the 76 decided pairs (43%), within chance.
- **The two hosted rungs are level** on the owner's own questions, as the owner's 23
  `vesper compare` picks found in 2026-09.
- **About half the pairs were genuinely level:** short replies, or both answers asking for an
  attachment that was not there.
- **What decided the rest, most often:**
  - correctness: outdated APIs, a wrong output format, an invented fact or detail;
  - claims about vesper itself, such as "I am GPT-4", "I have no memory" or abilities it lacks;
  - invented specifics in a request for text (an email's time and place).

The recorded sealed line is `eval/results/quality.jsonl` (part `db622316e062`). The scoreboard's
row reads it.
