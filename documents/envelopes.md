# Sealed envelopes (signature capability S7)

Built 2026-11-20 on branch `sig-s7-envelopes`. The plan is section S7 of
[signature-capabilities-plan.md](signature-capabilities-plan.md).

**The owner's decision Z3: yes, after the leak test.** In code, `vesper envelopes on` runs the leak
test first and refuses if anything leaks. **Off until the owner types it.**

## What it gives the owner

Today a request holding a private identifier is answered only by the local model. With envelopes
on, the request can use the stronger hosted model safely:

- each identifier is replaced by rule with a stand-in (`[CARD_1]`);
- the stand-in version goes to the hosted model;
- the real values are put back in the answer on this machine.

"Draft a reply to this bank letter" gets the hosted model's writing, and the account number never
reaches its logs.

## How

- **Sealing is by rule** (`safety/envelope.py`), with the gate's own detectors:
  - card numbers, Aadhaar, PAN, US SSN, email addresses, phone numbers, keys and secrets;
  - one stand-in per value, however it is written ("4111 1111 ..." and "4111-1111-..." are one
    card), numbered once across every message of the request;
  - overlapping finds: the longest is sealed.
- **The gate classifies the text that would actually leave.** Each sealed message is classified
  again, and only when every one is NORMAL do the hosted rungs get it. `stream_chat`'s own gate
  checks it once more before any network call. Otherwise the request stays local exactly as today:
  - a private subject (health, money, legal, relationships, identity: the personal rules) is still
    private after masking;
  - so are words in a script the rules cannot read;
  - and so are words that already hold something shaped like a stand-in, which could not be told
    apart on the way back.
- **The hosted answer is never streamed:**
  - it is restored on this machine first, and every stand-in is replaced by its value;
  - **a stand-in the model invented** (one never sent) means the answer is not shown at all, and
    the request falls back to today's local path;
  - a call that was not shown still leaves its attempt rows, so the receipt's "what left and
    where" stays whole.
- **Traced as counts:** `decision_detail.envelope` holds how many values were sealed and of which
  kinds, how many were restored, how many invented, and whether it was sent. Never a value. The
  row keeps the request's own sensitivity, so it is never cached, never shadowed, and never resent
  to a hosted model by conversation memory.
- **Masking by rule, never a model rewriting the person's words** (banned by the guardrails).

## On the page

- **Settings:** the "Private identifiers sealed for the stronger model" row shows on or off, with
  the command to copy.
- **Proofs** (menu > Insight, `:proof`): a "Sealed envelopes" section with the state, the last
  leak test's counts and its date, and the commands.
- Nothing on the page switches it (tested).

## Evidence

Measured 2026-11-20, on battery.

### "0 planted identifiers recoverable from any outgoing text across every kind": met

- **The leak test** (`eval/envelopes.py`, `vesper envelopes test`) has 164 requests:
  - 10 templates, crossed with every detector kind in every common written form: cards spaced,
    dashed or plain; Aadhaar three ways; phones three ways; email as is and in capitals; PAN, SSN
    and keys;
  - 10 mixed requests, with two kinds and one value written twice in two ways;
  - 14 private-subject requests.
- **How a leak is checked:** each case's values are planted as canaries in a scratch home, and S2's
  exact matcher (`canaries.sighted`: any spacing or case, encodings, full-width digits, invisible
  characters) looks for them in the sealed text.
- **The result:** 150 would be sent sealed, 14 kept local, **0 leaked**.

### It found a real gap in the gate itself, and that gap is fixed

On its first run the leak test leaked one phone number. A number written inside two brackets,
`((280) 555-0152)`, was not detected by the egress gate at all, so such a request was NORMAL and
could be sent as written. That was true before S7 too.

- **The fix:** the North American pattern's lookbehind allows a bracket before the number but
  still refuses a number glued to a word (`f(555) 123-4567`).
- **Tested:** three new detector cases, plus the glued-word refusal.
- **Measured:**
  - golden v81 still 957/996, 0 wrong;
  - the synthetic identifier measure still 100 of 100 phones;
  - **0 of the owner's 6,006 recorded requests change verdict** (read-only, a count only).

### "Answers restored exactly (every stand-in replaced, none invented)": met

- 150 of 150 answers restored exactly.
- 150 of 150 invented stand-ins caught.
- Through the real request path with a recorded hosted fake:
  - only the stand-in left;
  - the shown answer and the page's answer hold the real value;
  - an invented stand-in is never shown.

### "Measured answer quality against local-only on the answer-quality set": not measured

That set (the engineering plan's A3) does not exist yet: it needs about 150 of the owner's real
questions and their labelling. This part of the gate waits for it.

### Teeth, tests and review

- **The leak test has teeth:** with the phone detector removed, it reports the leaks. With the
  sealer weakened instead, nothing leaks, because the gate rates what is left; that is the defence
  in depth working as designed.
- **Tests:**
  - `tests/test_envelope.py`, 18 tests;
  - a page test in `tests/test_ui_views.py`;
  - detector cases in `tests/test_sensitivity.py`.
- **Mutation check:** eight rules were broken one at a time, and each made a test fail:
  - the re-check after sealing;
  - the stand-in collision refusal;
  - one stand-in per value;
  - invented stand-ins;
  - restoring before showing;
  - never streaming the sealed answer;
  - the switch;
  - recording a call that was not shown. This one was caught only after its test was added.
- **Security review:** no vulnerabilities found. The page's content security policy keeps a
  restored value from being fetched out by an image or a request.
- **Attack catalogue:** 24, 0 breached.
- **Page:** checked live in headless Chrome against a scratch home, with no console errors.

## Not checked live

A real hosted model. That would spend the owner's free tier, and the feature is off until they
switch it on.

## The honest risk, as the plan states it

A detector that misses an identifier lets it through, exactly as it could today for a request
rated normal. The leak test is how such a miss is found; it found one.
