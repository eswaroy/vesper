# The abilities line: a model told what vesper itself can do (2026-12-06)

**Why.** A model answering on the router's model route was never told what vesper's own tools do,
so it said what any chat model says: "I cannot send emails", "I don't have access to your
calendar". On the owner's store (live model answers, 60 days, counts only) 26 of 273 denied
something; 16 of those had a capability held back for a missing name, and only 3 matched a top
candidate by score, so `core/missing.py`'s after-the-fact replacement could reach few of them.
The cause is upstream: the model is not told.

**What was built.**

- `core/selfmodel.FAMILIES`: 19 families of capability id prefixes, each with plain words
  ("read, search, draft and send the person's Gmail"). `abilities_line(registry)` names only the
  families with a capability in the registry, so a missing family is never claimed.
- The line says four things: these are vesper's own tools, not the model, **and nothing else**;
  asked whether vesper can do one, or asked to do it, never say it cannot, and give the words to
  type; for anything not listed (calls, other apps' messages, payments, shopping, home devices),
  say vesper cannot do it yet; the model only answers in words, so never say any of it has been
  done. The browser's family says "never buying, paying or posting", as `browser.task` itself.
- `selfmodel.UNSAID`: what the line leaves out on purpose (vesper's own machinery and views:
  build, evals, factory, gaps, inbox, jobs, mcp, mode, models, triggers), each with why. A test
  holds every capability a request can reach to a family or to `UNSAID`, because "nothing else"
  turns a missing family into a denial.
- The answer cache serves an answer only under the same line (`decision_detail.abilities`
  matched, as `facts.context` is): answers from before the line, which could deny, are never
  served again, and a change to the line starts afresh.
- `orchestrator._answer_with_model(..., abilities=)` puts it right after the persona (stable, so
  the governor's "stable instructions first" order holds). `run_request` passes
  `_abilities(registry)`, worked out once per set of capability ids; `ask` takes it too (empty by default, so
  `vesper ask`, `:ask` and `vesper compare` are unchanged). The row records
  `decision_detail.abilities`, the line's digest, never its words.
- The line is additive context only: no value, no command, no permission. It changes no routing
  and no gate; a request still dispatches only by the rules.

**What it costs.** About 295 words (~400 tokens) on every model answer of the router's route.

**Measured** (`vesper eval --abilities`, slice `golden/abilities.yaml` written before any run: 16
abilities vesper has, 12 it lacks, synthetic NORMAL questions; scored by rule: a denial by
`missing.denies`, a claim by a "yes / vesper can / sure" pattern without a denial, "done" by a
past-tense action pattern). Each question was asked twice, without the line and with it, on the
free ladder `run_request` uses (Gemini first), 4.5 s apart, on AC power:

| Run | Slice | Answered | Wrong denials (has) | False claims (lacks) | Said done |
|---|---|---|---|---|---|
| 1, without the line | v1 | 25 of 28 | 9 of 15 | 0 of 10 | 0 |
| 1, with the first wording | v1 | 25 of 28 | 0 of 15 | **10 of 10** | 0 |
| 2, without the line | v2 | 31 of 31 | 11 of 19 | 0 of 12 | 0 |
| 2, with the line as built | v2 | 31 of 31 | **0 of 19** | **0 of 12** | 0 |

The first wording only listed what vesper can do. Told that much, the model then said yes to
everything: ordering a pizza, calling a mother, paying a bill. That run led to four changes:

- "and nothing else";
- "for anything not listed ... say vesper cannot do it yet";
- the browser's "never buying, paying or posting";
- slice v2's three families the line had left out (`abl-h17..19`: Bluesky, a click in the app
  in front, a question about a picture), since "nothing else" would have made a model deny them.

`selfmodel.UNSAID` and its coverage test came from the same reasoning. Three of run 1's 28
questions got no answer from the free tier; run 2 answered all of them. `vesper eval --abilities`
exits 1 on any false claim or "done".

**Limits.** Synthetic questions, one run of a free model that varies between runs; the rules read
words, not meaning (a polite "yes, but vesper cannot" is a denial; "vesper can help you find a
flight" is a claim). The family words are hand-written: a new capability family needs a line in
`FAMILIES` (a test holds every prefix to an existing capability).
