# B4: the local model's structured answers, held to a schema

*Top-tier plan item B4, built and measured 2026-12-01/02 on branch `tt-b4-constrained`.*

## What changed

llama-server turns a request's `response_format` JSON schema into a grammar. Under that grammar,
the local model can only write an answer of that shape.

**The schema reaches the local rung only:**

- `cascade.run_verified(..., local_extra=)` and `_try_provider` merge the extra fields into the
  local request alone.
- Gemini and Groq are asked exactly as before.
- The checks still decide what is accepted. A schema makes an answer well formed, not right.

**Who asks with a schema:**

- **`ModelRuntime.complete(..., schema=, schema_name=)`** is the single place a schema enters.
- **The interpreter's reading** uses `interpreter.reading_schema(choices)`, which allows exactly
  the readings `parse` accepts:
  - a capability, only one of those offered (with none offered, that kind is left out);
  - `screen` or `answer`;
  - `chat` or `wish` with a non-empty reply;
  - nothing else.
- **A MODEL capability** may declare `schema(params)` and `schema_name`, which the executor hands
  on (`executor._constraints`).
  - **The mail sort** (`model.triage_mail`, local only) declares one: an object of `items`, one per
    message, numbered only as the messages are. A newsletter's item holds a summary; a mail's
    holds an action and a deadline, each a string or null.
- **Extraction** uses `extractor.extraction_schema`: every asked parameter, of its own type (one
  of its enum) or null, and nothing else.
- **The planner is left as it is:** it asks hosted rungs only, so it has no local call to
  constrain.

## Measured (`eval/results/constrained-v1.json`, AC, the real Qwen3.5-2B on the GPU)

**The interpreter**, on the first 139 golden entries the rules leave undispatched, read by the
local model alone:

| | First answer passed | Repaired | Nothing usable | p50 / p95 |
|---|---|---|---|---|
| Before | 124 | 15 | 11 | 2.65 / 4.54 s |
| After | **139** | **0** | **0** | **2.04 / 3.61 s** |

**The mail sort** on its synthetic slice (3 batches, read 3 times each):

| | Read | Repaired | Asks found | False asks | Deadlines | Newsletters | p50 |
|---|---|---|---|---|---|---|---|
| Before | 7 of 9 | 2 | 17/27 | 0/18 | 8/18 | 14/18 | 8.0 s |
| After | **9 of 9** | **0** | **25/27** | 0/18 | 10/18 | **18/18** | 7.7 s |

- **Before:** the two readings lost were JSON the parser could not read.
- **After:** grounding still drops what the mail does not hold (8 items before, 9 after). No
  false ask was added.

## What it does not change

- **A local reading still never dispatches.** On 2026-10-11, 31 of 40 of the 2B model's picks
  were wrong; a schema makes the pick a real choice, not a right one. C3 is the gate that may
  change this.
- **Extraction was not measured live.** The hosted rungs answer it first, and its schema is held
  by tests.
- **A hosted request is byte for byte what it was** (tested).
