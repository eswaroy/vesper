# A stronger model for hard requests (top-tier B6)

Built 2026-12-07 on branch `tt-b6-strong`. **Off until the owner stores a key and chooses a model.
No paid model has been asked anything yet, so which one is better is not known.**

The owner's Q2 (2026-11-27): yes to a paid model, with a low hard cap, NORMAL content only, the
provider chosen by measurement, its key the owner's to store.

## What it does

Say "think hard" and the question goes to a model. Once a stronger model is chosen, it answers
first and the free models stay behind it.

- **The words** (`core/strongmodel.read`, a rule, no model): think or reason hard, carefully,
  deeply, step by step or it through; take your time; use your best model. At the start ("think
  hard: ...", "take your time and compare ...", "think carefully about ...") or the end ("...,
  think hard").
- **The route** (`core/router.THINK_REASON`): the cue alone reads as an instruction, so these
  requests used to end on the wish list. Now what follows the cue is judged alone. A question, a
  request for text, a topic or a word problem goes to a model. An instruction never does, also
  when the side-effect rules see no effect in it ("think hard and email bob the notes"). A
  dispatch, a close call and an unavailable capability are decided as before. Stage 7's reader
  is skipped: the person has already said what they want.
- **The choice** (`vesper models strong NAME`): typed at a terminal, refused without the model's
  key in the vault, kept in `data/models/strong.json`. `vesper models strong off` works anywhere.

## When the stronger model is asked

All of these must hold: one is chosen; the words ask to think hard; the route is a model's; the
request came from a person's own front door (never a trigger, a schedule, MCP or the API); online;
the words are NORMAL; it does not follow a personal answer; nobody picked a model on the page. The
answer is never cached, shadowed or used for exploration. The trace says
`model_choice.by = think_hard`, and `vesper trace --explain` says it in words.

A paid model can also be picked by name on the page, with `vesper ask --provider` or in `vesper
compare --with`, once its key is stored. The same caps apply.

## The candidates

Prices in US dollars per million tokens, from each vendor's list on 2026-12-06.

| Name | Model | In | Cached | Out | The vendor's terms |
|---|---|---|---|---|---|
| `gemini-paid` | `gemini-4-neon` | 3.00 | 0.15 | 15.00 | Paid content is not used to improve its products |
| `openai` | `gpt-6.2-sol` | 2.00 | 0.10 | 10.00 | Not used for training unless opted in; abuse logs up to 30 days |
| `anthropic` | `claude-sonnet-5-5` | 2.00 | 0.10 | 10.00 | Not used for training by default |

`anthropic` goes through Anthropic's OpenAI-compatible layer, which Anthropic offers for testing
and comparing, not for production. It is here to be measured; admitting it needs a native adapter
in `core/providers.py`.

## The cap

The governor's limits are unchanged: $20 a month and $0.15 a request, checked before every call.
An answer is bounded at 6,144 tokens, thinking included (`ProviderConfig.answer_tokens`). The
governor prices that bound and `cascade._bounded` sends it on every path. A full-length answer
costs at most $0.092 on `gemini-paid` and $0.061 on the others, plus the prompt. A prompt too long
for the rest of the $0.15 drops the paid model, and the free ones answer.

## Measured (AC)

| | |
|---|---|
| Golden v100 | 1,210 entries, 0 wrong, false dispatch 0.0%; `thk-01..07` and `neg-452..454` pass |
| First run of v100 | `thk-04` (a word problem) and `thk-07` (a question holding the word "split") failed; fixed by the rule above, not by their words |
| The owner's last 30 days | 184 requests decided again, 0 changed by this rule |
| The reader | p50 6.4 us, p95 11.1 us a request |
| Answer quality, delay and real cost | **not measured**: no key is stored |

## The owner's steps

1. Make a paid API key with one vendor, with a spending limit in the vendor's own console too.
   `gemini-paid` is the simplest start: the same account and host as today's free model.
2. `vesper secrets set gemini_paid_api_key`
3. `vesper compare --with gemini-paid --with gemini "..."` on questions that matter; 20 decided
   picks are what the admission gate needs.
4. `vesper models strong gemini-paid`, and `vesper cost` to watch the spend.

## Not built

- The stronger model for multi-step plans, build loops and long documents (the plan names them):
  each needs its own measurement, and none can be taken without a key.
- `reasoning_effort`: each model's own default is used. "High" could spend the whole answer bound
  on thinking.
